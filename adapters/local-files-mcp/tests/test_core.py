from __future__ import annotations

import asyncio
import hashlib
import json
import sqlite3
import sys
import time
import zipfile

import pytest

from local_files_mcp.config import Inspection, Limits, RootRule, Settings
from local_files_mcp.inspection_pool import Pool
from local_files_mcp.service import LocalFilesService

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows Job Objects")
try:
    from compression import zstd
except ImportError:
    from backports import zstd


def make_pool(root, **kw):
    settings = Settings(
        root / "test.json",
        (RootRule(root.resolve(), frozenset({"read", "write"})),),
        Limits(),
        root / "audit.jsonl",
        Inspection(**kw),
    )
    return Pool(LocalFilesService(settings))


def run(pool, name, path, **params):
    return asyncio.run(pool.call(name, {"path": str(path), "limit": 50} | params))


def code(result):
    return result["errors"][0]["code"]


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


def test_db(pool, tmp_path):
    p = tmp_path / "db"
    sample_db(p)
    before = snap(tmp_path)
    assert run(pool, "sqlite_inspect", p, mode="info")["items"][0]["readonly"]
    schema = run(pool, "sqlite_inspect", p, mode="schema")
    assert "index_xinfo" in str(schema)
    assert len(run(pool, "sqlite_inspect", p, mode="tables")["items"]) == 2
    params = {
        "table": "events",
        "columns": ["msg", "data"],
        "where": [{"field": "id", "op": "le", "value": 2}],
        "order_by": [{"field": "id", "direction": "asc"}],
        "limit": 1,
    }
    first = run(pool, "sqlite_read_rows", p, **params)
    assert first["items"][0]["values"] == ["one", {"blob_bytes": 2}]
    second = run(pool, "sqlite_read_rows", p, cursor=first["next_cursor"], **params)
    assert second["items"][0]["values"][0] == "two"
    run(pool, "sqlite_read_rows", p, cursor=second["next_cursor"], cancel=True, **params)
    assert run(pool, "sqlite_query", p, sql="select count(*) from events where id>?", params=[1])[
        "items"
    ][0]["values"] == [2]
    assert run(pool, "sqlite_search_text", p, tables=["events"], columns=["msg"], query="two")[
        "items"
    ][0]["values"] == ["two"]
    assert run(pool, "sqlite_integrity_check", p, level="full")["items"][0]["integrity_ok"]
    for statement in [
        "update events set msg='x'",
        "drop table events",
        "attach ':memory:' as x",
        "detach main",
        "pragma journal_mode=WAL",
        "vacuum into 'no-file'",
        "select load_extension('never')",
        "select randomblob(10000000)",
        "select 1; select 2",
        "with x as (select 1) delete from events",
        "select * from pragma_database_list",
    ]:
        r = run(pool, "sqlite_query", p, sql=statement, params=[])
        assert code(r) in ("denied", "sql_error"), (statement, r)
    assert before == snap(tmp_path)


def test_wal_and_lock(pool, tmp_path):
    p = tmp_path / "db"
    sample_db(p)
    writer = sqlite3.connect(p)
    try:
        writer.execute("begin exclusive")
        assert code(run(pool, "sqlite_inspect", p, mode="info")) == "busy"
        writer.rollback()
        writer.execute("pragma journal_mode=wal")
        writer.execute("insert into events values(4,'wal',null)")
        writer.commit()
        before = snap(tmp_path)
        assert code(run(pool, "sqlite_inspect", p, mode="info")) == "wal_snapshot_required"
        assert before == snap(tmp_path)
    finally:
        writer.close()
    before = snap(tmp_path)
    assert code(run(pool, "sqlite_inspect", p, mode="info")) == "wal_snapshot_required"
    assert before == snap(tmp_path)


def test_stream(pool, tmp_path):
    p = tmp_path / "test.jsonl.zst"
    p.write_bytes(
        zstd.compress(b'{"id":1,"a":{"b":"HEL') + zstd.compress(b'LO"}}\nbad\n{"id":2}\n{"id":3}\n')
    )
    before = snap(tmp_path)
    params = {"fields": ["/id"], "where": [], "limit": 1, "request_id": "retry"}
    first = run(pool, "data_read", p, **params)
    assert first["items"] == [{"line": 1, "fields": {"/id": 1}}], first
    assert run(pool, "data_read", p, **params) == first
    token = first["next_cursor"]
    assert (
        code(run(pool, "data_read", p, cursor=token, fields=["/a"], where=[])) == "cursor_mismatch"
    )
    second = run(pool, "data_read", p, cursor=token, **params)
    assert second["items"][0]["line"] == 3 and second["status"] == "partial"
    assert run(pool, "data_read", p, cursor=token, **params) == second
    assert (
        run(pool, "data_read", p, cursor=second["next_cursor"], cancel=True, **params)["status"]
        == "cancelled"
    )
    assert not pool.sessions
    result = run(
        pool,
        "data_search",
        p,
        scope="values",
        query="hello",
        fields=["/a/b"],
        return_fields=["/id"],
    )
    assert result["items"] == first["items"]
    assert run(pool, "data_inspect", p, mode="validate")["items"][0]["valid"] is False
    assert run(pool, "archive_test", p)["items"][0]["decoded"]
    assert snap(tmp_path) == before
    p.write_bytes(p.read_bytes()[:-2])
    assert code(run(pool, "archive_test", p)) == "corrupt"


def test_zip(pool, tmp_path):
    p = tmp_path / "a.zip"
    with zipfile.ZipFile(p, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("a/b.txt", "hello\nworld")
        z.writestr("bad", b"\xff")
        z.writestr("../outside", "no")
    before = snap(tmp_path)
    info = run(pool, "archive_inspect", p, mode="list")
    assert info["total_items"] == 3, info
    assert run(pool, "archive_read_text", p, member_id=0)["items"][1]["text"] == "world"
    assert code(run(pool, "archive_read_text", p, member_id=1)) == "invalid_encoding"
    assert (
        run(
            pool,
            "archive_search",
            p,
            scope="text",
            query="HELLO",
            glob="*.txt",
            case_sensitive=False,
        )["items"][0]["line"]
        == 1
    )
    assert len(run(pool, "archive_test", p)["items"]) == 3
    assert before == snap(tmp_path)
    output = tmp_path / "out"
    a = {"destination": str(output), "source_revision": info["source_revision"]}
    fail = run(pool, "archive_extract", p, all=True, member_ids=None, **a)
    assert code(fail) == "unsafe_member", fail
    assert not output.exists() and not (tmp_path / "outside").exists()
    assert not list(tmp_path.glob(".inspection-*"))
    ok = run(pool, "archive_extract", p, all=False, member_ids=[0], **a)
    assert ok["status"] == "ok", ok
    assert (output / "a/b.txt").read_bytes() == b"hello\nworld"
    assert (
        code(run(pool, "archive_extract", p, all=False, member_ids=[0], **a))
        == "destination_exists"
    )
    assert [
        json.loads(row)["status"] for row in (tmp_path / "audit.jsonl").read_text().splitlines()
    ] == ["started", "error", "started", "ok", "started", "error"]
    p.write_bytes(p.read_bytes()[:-12])
    assert code(run(pool, "archive_test", p)) == "corrupt"


def test_limits(tmp_path):
    p = tmp_path / "s.ndjson"
    p.write_bytes(b'{"v":123}\n' * 100)
    pool = make_pool(tmp_path, workers=1, ttl_s=1, lifetime_s=2)
    a = {"where": [], "fields": [], "limit": 2}
    try:
        r = run(pool, "data_read", p, **a)
        assert r["next_cursor"]
        assert code(run(pool, "data_read", p, **a)) == "cursor_capacity"
        time.sleep(1.7)
        assert not pool.sessions
        assert code(run(pool, "data_read", p, cursor=r["next_cursor"], **a)) == "cursor_expired"
        token = run(pool, "data_read", p, **a)["next_cursor"]
        p.write_bytes(b"{}\n")
        assert code(run(pool, "data_read", p, cursor=token, **a)) == "source_changed"
        assert code(run(pool, "data_read", tmp_path / "../no", **a)) == "denied"
    finally:
        pool.close()
    pool = make_pool(tmp_path, timeout_ms=1)
    try:
        assert code(run(pool, "data_read", p, **a)) == "timeout"
        assert not pool.sessions
    finally:
        pool.close()


def test_aggregate_capacity(tmp_path):
    p = tmp_path / "input.jsonl"
    p.write_bytes(b'{"x":0}\n' * 10)
    a = {"path": str(p), "where": [], "limit": 1}
    pool = make_pool(tmp_path, total_mib=55, process_mib=40)
    try:
        pages = [run(pool, "data_read", p, where=[], limit=1) for _ in range(3)]
        assert all(r["next_cursor"] for r in pages[:2])
        assert code(pages[-1]) == "memory_capacity"
        assert len(pool.sessions) == 2
        assert (
            run(
                pool, "data_read", p, where=[], limit=1, cursor=pages[0]["next_cursor"], cancel=True
            )["status"]
            == "cancelled"
        )
        assert run(pool, "data_read", p, where=[], limit=1)["next_cursor"]
    finally:
        pool.close()
    pool = make_pool(tmp_path, active_ms_per_minute=5000, timeout_ms=5000)

    async def parallel():
        return await asyncio.gather(pool.call("data_read", a), pool.call("data_read", a))

    try:
        one, two = asyncio.run(parallel())
        assert one["next_cursor"] and code(two) == "time_capacity"
        assert pool.reserved_ms == 0
        assert code(asyncio.run(pool.call("data_read", a))) == "time_capacity"
    finally:
        pool.close()


def test_cancel_inflight(tmp_path):
    p = tmp_path / "input.jsonl"
    p.write_bytes(b'{"x":0}\n' * 1024)
    pool = make_pool(tmp_path)

    async def cancel():
        task = asyncio.create_task(
            pool.call("data_read", {"path": str(p), "limit": 1, "where": []})
        )
        await asyncio.sleep(0)
        assert len(pool.sessions) == 1
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert not pool.sessions and pool.reserved_ms == 0

    try:
        asyncio.run(cancel())
    finally:
        pool.close()


def test_blob(pool, tmp_path):
    p = tmp_path / "db"
    sample_db(p)
    c = sqlite3.connect(p)
    c.execute("update events set data=zeroblob(4000000) where id=1")
    c.commit()
    c.close()
    r = run(pool, "sqlite_read_rows", p, table="events", columns=["data"], where=[], order_by=[])
    assert r["items"][0]["values"] == [{"blob_bytes": 4000000}], r
    assert r["bytes_processed"] < 100000
    assert (
        code(run(pool, "sqlite_query", p, sql="SELECT data FROM events", params=[]))
        == "resource_limit"
    )


def test_replay_final_and_large_record(pool, tmp_path):
    p = tmp_path / "test.jsonl"
    p.write_bytes(b'{"row":1}\n{"row":2}\n{"large":"' + b"a" * 25000 + b'"}\n')
    kw = {"fields": [], "where": [], "limit": 2}
    first = run(pool, "data_read", p, **kw)
    second = run(pool, "data_read", p, cursor=first["next_cursor"], **kw)
    assert second["warnings"][0]["code"] == "item_too_large"
    assert not second["truncated"]
    assert second == run(pool, "data_read", p, cursor=first["next_cursor"], **kw)
    assert all(s.proc is None for s in pool.sessions)


def test_archive_quotas_and_denied_destination(tmp_path):
    p = tmp_path / "z.zip"
    with zipfile.ZipFile(p, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("a.txt", b"a" * 200000)
    pool = make_pool(tmp_path)
    try:
        assert code(run(pool, "archive_test", p)) == "expansion_limit"
        info = run(pool, "archive_inspect", p, mode="info")
        kw = {"source_revision": info["source_revision"], "all": True, "member_ids": None}
        assert (
            code(
                run(pool, "archive_extract", p, destination=str(tmp_path.parent / "outside"), **kw)
            )
            == "denied"
        )
    finally:
        pool.close()
    pool = make_pool(tmp_path, extract_bytes=4)
    try:
        with zipfile.ZipFile(p, "w") as z:
            z.writestr("a.txt", b"12345")
        kw["source_revision"] = run(pool, "archive_inspect", p, mode="info")["source_revision"]
        assert (
            code(run(pool, "archive_extract", p, destination=str(tmp_path / "out"), **kw))
            == "extract_limit"
        )
        assert not (tmp_path / "out").exists() and not list(tmp_path.glob(".inspection-*"))
    finally:
        pool.close()


def test_zip_crc_encryption_and_stream(pool, tmp_path):
    p = tmp_path / "test.zip"
    with zipfile.ZipFile(p, "w", zipfile.ZIP_STORED) as z:
        z.writestr("a.txt", b"1234marker")
    raw = p.read_bytes()
    p.write_bytes(raw.replace(b"1234marker", b"1234broken"))
    assert code(run(pool, "archive_test", p)) == "corrupt"
    flags = bytearray(raw)
    flags[6] |= 1
    flags[raw.index(b"PK\x01\x02") + 8] |= 1
    p.write_bytes(flags)
    assert code(run(pool, "archive_read_text", p, member_id=0)) == "encrypted"
    stream = tmp_path / "stream.zst"
    stream.write_bytes(zstd.compress(b"hello world"))
    rev = run(pool, "archive_inspect", stream, mode="info")["source_revision"]
    assert (
        run(
            pool,
            "archive_extract",
            stream,
            destination=str(tmp_path / "new"),
            source_revision=rev,
            member_ids=None,
            all=True,
        )["status"]
        == "ok"
    )
    assert (tmp_path / "new" / "payload").read_bytes() == b"hello world"


def test_restricted_root_and_io_budget(tmp_path):
    allowed = tmp_path / "allowed"
    allowed.mkdir()
    p = tmp_path / "outside.jsonl"
    p.write_bytes(b'{"x":0}\n')
    pool = make_pool(allowed, input_bytes=128)
    try:
        assert code(run(pool, "data_read", p, where=[])) == "denied"
        q = allowed / "inside.jsonl"
        q.write_bytes(p.read_bytes() * 10000)
        r = run(pool, "data_read", q, where=[])
        assert code(r) == "input_limit" and r["bytes_processed"] <= 128
    finally:
        pool.close()


@pytest.mark.parametrize("name", ["../n", "C:/n", "/n", "a:b", "CON", "a\\..\\b", "a. ", "a//b"])
def test_member_policy(name):
    from local_files_mcp.inspection import Failure
    from local_files_mcp.streams import check_member

    with pytest.raises(Failure, match="unsafe_member"):
        check_member(name)
