"""Synthetic acceptance of all 32 current tools over the real SDK's stdio transport."""

import asyncio
import hashlib
import json
import sqlite3
import os
import tempfile
import zipfile
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from local_files_mcp import __version__

try:
    from compression import zstd
except ImportError:
    from backports import zstd


def snap(root):
    return {
        f.name: (f.stat().st_mtime_ns, hashlib.sha256(f.read_bytes()).digest())
        for f in root.iterdir()
        if f.is_file()
    }


def sample_db(p):
    c = sqlite3.connect(p)
    c.executescript("""
        create table events(id integer primary key, msg text, data blob);
        create index ix_msg on events(msg);
        insert into events values (1,'one',x'1234'),(2,'two',null),(3,'three',null);
        create view v as select msg from events;
    """)
    c.close()


def verify(home, launcher="run_local_files_mcp.cmd"):
    if not __debug__:
        raise RuntimeError("Run verification without Python optimization")
    with tempfile.TemporaryDirectory(dir=home) as t:
        temp = Path(t)
        root = temp / "sandbox"
        root.mkdir()
        config = temp / "config.json"
        config.write_text(
            json.dumps(
                {
                    "schema_version": 1,
                    "allowed_roots": [
                        {"path": str(root), "permissions": ["read", "write", "delete"]}
                    ],
                    "audit_log": str(temp / "test.log"),
                }
            )
        )
        db = root / "test.sqlite"
        sample_db(db)
        doc = root / "doc.jsonl.zst"
        doc.write_bytes(zstd.compress(b'{"id":1,"msg":"one"}\n{"id":2,"msg":"two"}\n'))
        arc = root / "test.zip"
        with zipfile.ZipFile(arc, "w") as z:
            z.writestr("a.txt", "marker")
        hello = root / "hello.txt"
        hello.write_text("hello")

        async def run():
            p = StdioServerParameters(
                command=os.environ["COMSPEC"],
                args=["/d", "/c", launcher],
                cwd=str(home),
                env={"CONSTANTINE_FILES_CONFIG": str(config)},
            )
            async with stdio_client(p) as (read, write), ClientSession(read, write) as s:
                init = await s.initialize()
                assert init.server_info.version == __version__, "Unexpected MCP handshake version"
                tools = {t.name: t for t in (await s.list_tools()).tools}
                assert (
                    len(tools) == 32
                    and sum(t.annotations.read_only_hint for t in tools.values()) == 24
                )
                calls = set()

                async def call(n, **kw):
                    r = await s.call_tool(
                        n, {k: str(v) if isinstance(v, Path) else v for k, v in kw.items()}
                    )
                    assert not r.is_error, (n, r.content[0].text[:300])
                    d = json.loads(r.content[0].text)
                    assert d.get("status", "ok") == "ok", (n, d)
                    calls.add(n)
                    return d

                before = snap(root)
                assert (await call("files_server_info"))["version"] == init.server_info.version
                roots = (await call("files_roots"))["roots"]
                assert len(roots) == 1 and Path(roots[0]["path"]) == root.resolve()
                assert not (await call("files_server_info"))["shell_execution"]
                await call("files_exists", path=hello)
                await call("files_stat", path=hello)
                await call("files_list", path=root)
                assert (await call("files_read_text", path=hello))["content"] == "hello"
                await call("files_search_names", root=root, query="hello")
                await call("files_search_text", root=root, query="hello", file_glob="*.txt")
                await call("file_inspect", path=hello)
                await call("file_read", path=hello)
                await call("file_hash", path=hello)
                await call("file_compare", path=hello, other_path=doc)
                info = await call("archive_inspect", path=arc)
                await call("archive_read_text", path=arc, member_id=0)
                await call("archive_search", path=arc, query="marker", scope="text")
                await call("archive_test", path=arc)
                await call("sqlite_inspect", path=db, mode="schema")
                await call("sqlite_read_rows", path=db, table="events")
                await call("sqlite_query", path=db, sql="SELECT id FROM events")
                await call(
                    "sqlite_search_text",
                    path=db,
                    tables=["events"],
                    columns=["msg"],
                    query="one",
                )
                await call("sqlite_integrity_check", path=db)
                await call("data_inspect", path=doc)
                kw = {"path": doc, "fields": ["/id"], "limit": 1, "request_id": "first"}
                page = await call("data_read", **kw)
                assert page == await call("data_read", **kw)
                page2 = await call("data_read", cursor=page["next_cursor"], **kw)
                assert page2["items"][0]["fields"]["/id"] == 2
                await call("data_read", cursor=page2["next_cursor"], **kw)
                await call(
                    "data_search", path=doc, query="one", fields=["/msg"], return_fields=["/id"]
                )
                assert calls == {n for n, t in tools.items() if t.annotations.read_only_hint}
                assert snap(root) == before and not (temp / "test.log").exists()
                d = root / "work"
                await call("files_create_directory", path=d)
                await call("files_write_text", path=d / "x", content="abc")
                await call(
                    "files_edit_text",
                    path=d / "x",
                    old_text="abc",
                    new_text="123",
                    backup=False,
                )
                await call("files_append_text", path=d / "x", content="4")
                await call("files_copy", source=d / "x", destination=d / "y")
                await call("files_move", source=d / "y", destination=d / "z")
                assert (d / "z").read_text() == "1234"
                await call("files_delete", path=d / "z")
                await call(
                    "archive_extract",
                    path=arc,
                    destination=d / "new",
                    all=True,
                    source_revision=info["source_revision"],
                )
                assert (d / "new" / "a.txt").read_text() == "marker"
                assert calls == set(tools)
                assert len((temp / "test.log").read_text().splitlines()) == 9

        asyncio.run(asyncio.wait_for(run(), timeout=45))


if __name__ == "__main__":
    verify(Path(__file__).resolve().parent)
    print(f"Local Files MCP {__version__} verified over stdio: 24 Read + 8 Write on a disposable root.")
