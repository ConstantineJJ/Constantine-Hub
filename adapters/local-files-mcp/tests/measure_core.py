"""Opt-in PASS 1 synthetic Windows measurements, run from adapter directory."""

import asyncio
import hashlib
import json
import random
import shutil
import sqlite3
import tempfile
import time
from pathlib import Path

import psutil
import win32job
from test_core import make_pool, zstd


def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest(), path.stat().st_mtime_ns


def measure(pool):
    j = win32job.QueryInformationJobObject(pool.job, win32job.JobObjectExtendedLimitInformation)
    mem = [psutil.Process(s.proc.pid).memory_info().rss for s in pool.sessions if s.proc]
    print(
        {
            "job_peak_commit": j["PeakJobMemoryUsed"],
            "process_peak_commit": j["PeakProcessMemoryUsed"],
            "rss": mem,
            "sum_rss": sum(mem),
            "clients": len(pool.sessions),
        }
    )


async def main(folder):
    root = Path(folder).resolve()
    assert shutil.disk_usage(root).free > 3 * 1024**3
    stream = root / "messages.jsonl.zst"
    rand = random.Random(123)
    with zstd.open(stream, "wb") as w:
        for i in range(131072):
            text = rand.randbytes(96).hex() + " abcdefghij" * 75
            if i == 131071:
                text += " NEEDLE"
            w.write(json.dumps({"id": i, "text": text}).encode() + b"\n")
    print("ZST", stream.stat().st_size)
    before = digest(stream)
    pool = make_pool(root, input_bytes=32 << 20, decoded_bytes=64 << 20)
    try:
        args = {"path": str(stream), "fields": ["/id"], "where": [], "limit": 2}

        async def read(**kw):
            return await pool.call("data_read", args | kw)

        pages = await asyncio.gather(read(), read(), read())
        assert pages[2]["errors"][0]["code"] == "busy", pages[2]
        pages = pages[:2] + list(await asyncio.gather(read(), read()))
        print("first_ms", [x["elapsed_ms"] for x in pages])
        print("fifth", (await read())["errors"])
        assert all(x["next_cursor"] for x in pages), pages
        measure(pool)
        start = time.monotonic()
        await asyncio.sleep(90)
        for p in pages:
            b = await read(cursor=p["next_cursor"])
            assert [r["fields"]["/id"] for r in b["items"]] == [2, 3], b
            assert b == await read(cursor=p["next_cursor"])
            assert (await read(cursor=b["next_cursor"], cancel=True))["status"] == "cancelled"
        print("idle_resume_replay_cancel_s", round(time.monotonic() - start, 3))
        measure(pool)

        async def search():
            q = {
                "path": str(stream),
                "fields": ["/text"],
                "return_fields": ["/id"],
                "limit": 10,
                "scope": "values",
                "query": "NEEDLE",
            }
            pages = []
            cursor = None
            while True:
                result = await pool.call("data_search", dict(q, cursor=cursor))
                assert result["status"] == "ok", result
                pages.append(
                    [result[k] for k in ("elapsed_ms", "bytes_processed", "decoded_bytes")]
                )
                cursor = result["next_cursor"]
                if not cursor:
                    assert result["items"] == [{"line": 131072, "fields": {"/id": 131071}}], result
                    return pages

        print("dual search", await asyncio.gather(search(), search()))
        measure(pool)
        assert before == digest(stream)
        db = root / "events.sqlite"
        c = sqlite3.connect(db)
        c.execute("create table events(id integer primary key, msg text, padding blob)")
        c.executemany(
            "insert into events values(?,'ok',zeroblob(65536))", ((i,) for i in range(13250))
        )
        c.commit()
        c.close()
        before = digest(db)
        print("DB", db.stat().st_size)
        for n, params in [
            ("sqlite_inspect", {"mode": "schema"}),
            (
                "sqlite_read_rows",
                {"table": "events", "columns": ["id", "msg"], "order_by": [], "where": []},
            ),
        ]:
            r = await pool.call(n, dict(path=str(db), limit=3, **params))
            assert r["status"] == "ok", r
            print(n, r["elapsed_ms"], r["bytes_processed"], r["returned_items"])
            if r["next_cursor"]:
                await pool.call(
                    n, dict(path=str(db), limit=3, cursor=r["next_cursor"], cancel=True, **params)
                )
        assert before == digest(db)
        measure(pool)
        print("PASS")
    finally:
        pool.close()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(dir=".") as d:
        asyncio.run(main(d))
