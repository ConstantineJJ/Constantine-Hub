"""PASS 3 uses synthetic names only. No user profile is scanned."""
import asyncio
import errno
import json
import os
import sys
import zipfile
from pathlib import Path

import pytest
from mcp import ClientSession,StdioServerParameters
from mcp.client.stdio import stdio_client
from test_core import code,make_pool,run

from local_files_mcp.config import ConfigError,load_settings
from local_files_mcp.inspection_pool import Pool
from local_files_mcp.policy import AccessDenied
from local_files_mcp.service import LocalFilesService

windows=pytest.mark.skipif(sys.platform!="win32",reason="Windows integration")


def configure(root, deny=(), components=()):
    config=root/"settings.json"
    rules=[{"path":str(root),"permissions":["read","write","delete"]}]
    rules.extend({"path":str(p),"permissions":["read","write","delete"]} for p in deny if p.is_dir())
    config.write_text(json.dumps({"schema_version":1,"allowed_roots":rules,"audit_log":str(root/"change.log"),
                         "deny_paths":[str(p) for p in deny],"deny_components":list(components)}))
    return load_settings(config)


def test_all_tools_over_stdio(tmp_path):
    root=tmp_path
    denied=root/"vault-marker"
    denied.mkdir()
    target=denied/"data.txt"
    target.write_text("fixture-content")
    protected=root/"auth.json"
    protected.write_text("fixture-content")
    config=configure(root,[denied],["*.private"])
    (root/"more.private").write_text("fixture-content")
    visible=root/"visible.txt"
    visible.write_text("safe")
    dest=root/"out"
    p=str(target)
    rootstr=str(root)
    cases={
        "files_server_info":{}, "files_roots":{},
        "files_exists":{"path":p},"files_stat":{"path":p},"files_read_text":{"path":p},
        "files_list":{"path":rootstr,"recursive":True},
        "files_search_names":{"root":rootstr,"query":"marker"},
        "files_search_text":{"root":rootstr,"query":"fixture"},
        "files_create_directory":{"path":str(denied/"subdir")},
        "files_write_text":{"path":p,"content":"replacement","overwrite":True},
        "files_edit_text":{"path":p,"old_text":"fixture","new_text":"new"},
        "files_append_text":{"path":p,"content":"bad"},
        "files_copy":{"source":p,"destination":str(dest)},
        "files_move":{"source":str(visible),"destination":p,"overwrite":True},
        "files_delete":{"path":p},
        "archive_inspect":{},"archive_read_text":{},"archive_search":{"query":"safe"},
        "archive_test":{},"archive_extract":{"source_revision":"mock","destination":str(dest),"all":True},
        "sqlite_inspect":{},"sqlite_read_rows":{"table":"t"},"sqlite_query":{"sql":"select 1"},
        "sqlite_search_text":{"tables":["t"],"columns":["x"],"query":"safe"},
        "sqlite_integrity_check":{},"data_read":{},"data_inspect":{},"data_search":{"query":"safe"},
        "file_inspect":{},"file_hash":{},"file_read":{},
        "file_compare":{"path":str(visible),"other_path":p},
    }
    async def verify():
        params=StdioServerParameters(command=sys.executable,args=["-I","-B","-m","local_files_mcp.server"],
                                      env={"CONSTANTINE_FILES_CONFIG":str(config.config_path)})
        async with stdio_client(params) as (read,write), ClientSession(read,write) as session:
            await session.initialize()
            assert set(cases)=={tool.name for tool in (await session.list_tools()).tools}
            for name,args in cases.items():
                if not name.startswith("files_"):
                    args.setdefault("path",p)
                result=await session.call_tool(name,args)
                wire=result.model_dump_json()
                assert not any(bad in wire for bad in ("fixture-content","vault-marker","auth.json",
                                           "more.private","settings.json","change.log")), (name,wire[:160])
                if name in ("files_server_info","files_roots","files_list","files_search_names","files_search_text"):
                    assert not result.is_error
                    obj=json.loads(result.content[0].text)
                    assert obj["scope"]=="authorized_visible_only"
                    if name=="files_list":
                        assert [i["name"] for i in obj["entries"]]==["visible.txt"]
                    if name=="files_roots":
                        assert len(obj["roots"])==1
                    if name.startswith("files_search"):
                        assert not obj["results"]
                elif name.startswith("files_"):
                    assert result.is_error and ("access denied" in wire or "Error executing tool" in wire),(name,wire[:200])
                else:
                    assert code(json.loads(result.content[0].text))=="denied",name
    asyncio.run(asyncio.wait_for(verify(),timeout=30))
    assert visible.read_text()=="safe" and target.read_text()=="fixture-content" and not dest.exists()
    assert not (denied/"subdir").exists()
    log=config.audit_log.read_text()
    assert not any(n in log for n in ("vault-marker","fixture-content","auth.json"))
    assert [json.loads(row)["status"] for row in log.splitlines()].count("error")==8


@windows
def test_policy_is_additive(tmp_path):
    settings=configure(tmp_path,components=["*.private"])
    proposal=json.loads((Path(__file__).parents[1]/"DENY-PROPOSAL.json").read_text())
    for name in proposal["deny_components"]:
        assert settings.policy.blocked(tmp_path/name.replace("*","sample"))
    for name in ("tokenizer.json","config.toml","config.json","session_index.jsonl"):
        assert not settings.policy.blocked(tmp_path/name)
    for path in (settings.config_path, settings.audit_log,tmp_path/"settings.json.bak",tmp_path/"local-files-extract-receipts"):
        assert settings.policy.blocked(path)
    for path in proposal["deny_paths"]:
        # Pure path comparison only. The real filesystem is never consulted.
        if "ConstantineHub" not in path:
            assert settings.policy.blocked(Path(path))


def test_tree_preflight(tmp_path):
    src=tmp_path/"tree"
    src.mkdir()
    (src/"first.txt").write_text("ok")
    (src/"third.env.private").write_text("fixture")
    service=LocalFilesService(configure(tmp_path,components=["*.private"]))
    for fn in (service.copy,service.move):
        with pytest.raises(AccessDenied):
            fn(str(src),str(tmp_path/"out"))
        assert not (tmp_path/"out").exists()
    with pytest.raises(AccessDenied):
        service.delete(str(src),recursive=True)
    assert len(list(src.iterdir()))==2
    (src/"third.env.private").unlink()
    service.copy(str(src),str(tmp_path/"copy"))
    service.move(str(tmp_path/"copy"),str(tmp_path/"moved"))
    assert (tmp_path/"moved"/"first.txt").read_text()=="ok"
    service.delete(str(tmp_path/"moved"),recursive=True)
    assert not (tmp_path/"moved").exists()


def test_mapped_and_backup_paths(tmp_path):
    src=tmp_path/"tree"
    src.mkdir()
    leaf=src/"a.txt"
    leaf.write_text("before")
    out=tmp_path/"out"
    service=LocalFilesService(configure(tmp_path,[out/"a.txt"],["*.bak-*"]))
    for fn in (service.copy,service.move):
        with pytest.raises(AccessDenied):
            fn(str(src),str(out))
    assert not out.exists()
    with pytest.raises(AccessDenied):
        service.write_text(str(leaf),"changed",overwrite=True,backup=True)
    assert leaf.read_text()=="before" and len(list(src.iterdir()))==1


@windows
def test_change_invalidates_cached_page(tmp_path):
    p=tmp_path/"data.jsonl"
    p.write_text("{}\n"*5)
    pool=Pool(LocalFilesService(configure(tmp_path)))
    args={"where":[],"limit":1,"request_id":"replay"}
    try:
        page=run(pool,"data_read",p,**args)
        assert page["next_cursor"]
        configure(tmp_path,[p])
        assert code(run(pool,"data_read",p,**args))=="denied"
        assert not pool.sessions
        with pytest.raises(AccessDenied):
            pool.service.roots()
    finally:
        pool.close()


@pytest.mark.parametrize("operation",["archive_inspect","archive_read_text","archive_search","archive_test","archive_extract"])
@windows
def test_blocked_member(tmp_path,operation):
    archive=tmp_path/"example.zip"
    with zipfile.ZipFile(archive,"w") as z:
        z.writestr("safe.txt","hello")
        z.writestr("nested/CREDENTIALS.json","fake-payload")
    pool=make_pool(tmp_path)
    try:
        from local_files_mcp.inspection import revision
        result=run(pool,operation,archive,mode="list",member_id=1,scope="text",query="fake",
                   destination=str(tmp_path/"out"),source_revision=revision(archive.stat()),all=True)
        assert code(result)=="denied",result
        assert "credentials" not in str(result).lower() and "fake-payload" not in str(result)
        assert not (tmp_path/"out").exists() and not list(tmp_path.glob(".inspection-*"))
    finally:
        pool.close()


@windows
def test_destination_subtree_and_receipt(tmp_path):
    archive=tmp_path/"data.zip"
    with zipfile.ZipFile(archive,"w") as z:
        z.writestr("a.txt","ok")
    dest=tmp_path/"out"
    pool=Pool(LocalFilesService(configure(tmp_path)))
    try:
        info=run(pool,"archive_inspect",archive,mode="info")
        args={"source_revision":info["source_revision"],"destination":str(dest),"all":True,"request_id":"unique"}
        assert run(pool,"archive_extract",archive,**args)["status"]=="ok"
    finally:
        pool.close()
    pool=Pool(LocalFilesService(configure(tmp_path,[dest/"a.txt",tmp_path/"next"/"a.txt"])))
    try:
        assert code(run(pool,"archive_extract",archive,**args))=="request_conflict"
        args.update(destination=str(tmp_path/"next"),request_id="new")
        assert code(run(pool,"archive_extract",archive,**args))=="denied"
        assert not (tmp_path/"next").exists()
    finally:
        pool.close()


@pytest.mark.parametrize(
    "platform,err,expected",
    [
        ("win32", errno.EINVAL, None),
        ("win32", errno.EPIPE, None),
        ("win32", errno.EIO, OSError),
        ("linux", errno.EINVAL, OSError),
    ],
)
def test_drop_exited_worker(pool, monkeypatch, platform, err, expected):
    from types import SimpleNamespace
    from unittest.mock import Mock

    from local_files_mcp import inspection_pool

    monkeypatch.setattr(inspection_pool, "sys", SimpleNamespace(platform=platform))
    proc = Mock()
    proc.poll.return_value = 1
    proc.stdin.close.side_effect = OSError(err, "worker pipe")
    session = SimpleNamespace(proc=proc)
    pool.sessions.append(session)
    if expected:
        with pytest.raises(expected) as caught:
            pool.drop(session)
        assert caught.value.errno == err
    else:
        pool.drop(session)
    pool.drop(session)
    proc.wait.assert_called_once_with(timeout=2)
    proc.stdin.close.assert_called_once_with()
    proc.stdout.close.assert_called_once_with()
    assert session.proc is None and not pool.sessions


def test_hard_links_and_aliases(tmp_path):
    service=LocalFilesService(configure(tmp_path))
    p=tmp_path/"auth.json"
    p.write_text("inert")
    alias=tmp_path/"alias.txt"
    os.link(p,alias)
    for name in ("AUTH.JSON","AuTh.JsOn. ","alias.txt","AUTH~1.JSO","normal:stream","../no"):
        with pytest.raises(AccessDenied):
            service.exists(str(tmp_path/name))
    assert not service.list_directory(str(tmp_path))["entries"]


@pytest.mark.parametrize("field,value",[("deny_paths",["relative"]),("deny_components","*.key"),
                                      ("deny_components",["a/b"]),("deny_paths",["C:\\a\\..\\b"])])
def test_bad_policy(tmp_path,field,value):
    p=configure(tmp_path).config_path
    data=json.loads(p.read_text())
    data[field]=value
    p.write_text(json.dumps(data))
    with pytest.raises(ConfigError):
        load_settings(p)
