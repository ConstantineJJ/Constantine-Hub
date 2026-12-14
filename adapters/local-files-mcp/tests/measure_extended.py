"""Run with the isolated Windows test Python. Synthetic sources only."""

import asyncio
import gzip
import hashlib
import json
import random
import shutil
import tempfile
import time
from pathlib import Path

import psutil
import win32job
from test_core import make_pool


async def test_one(folder, name, path, **params):
    pool = make_pool(folder)
    try:
        started = time.perf_counter()
        pages = raw = decoded = 0
        rss = 0
        cursor = None
        while True:
            result = await pool.call(name, dict(path=str(path), cursor=cursor, limit=32, **params))
            assert result["status"] == "ok", result
            pages += 1
            raw += result["bytes_processed"]
            decoded += result["decoded_bytes"]
            cursor = result["next_cursor"]
            if not cursor:
                break
            rss = max(
                rss,
                sum(psutil.Process(s.proc.pid).memory_info().rss for s in pool.sessions if s.proc),
            )
        info = win32job.QueryInformationJobObject(
            pool.job, win32job.JobObjectExtendedLimitInformation
        )
        print(
            name,
            path.suffix,
            {
                "bytes": path.stat().st_size,
                "pages": pages,
                "input": raw,
                "decoded": decoded,
                "elapsed_ms": round(1000 * (time.perf_counter() - started)),
                "peak_commit": info["PeakJobMemoryUsed"],
                "rss_between_pages": rss,
            },
        )
        return result["items"]
    finally:
        pool.close()


async def main(folder):
    h = hashlib.sha256()
    p = folder / "hash.bin"
    rand = random.Random(222)
    with p.open("wb") as w:
        for _ in range(64):
            chunk = rand.randbytes(1024 * 1024)
            h.update(chunk)
            w.write(chunk)
    other = Path(shutil.copyfile(p, folder / "copy.bin"))
    assert (await test_one(folder, "file_hash", p, algorithm="sha256"))[0][
        "digest"
    ] == h.hexdigest()
    assert (await test_one(folder, "file_compare", p, other_path=str(other), mode="both"))[0][
        "equal"
    ]
    doc = folder / "data.json"
    csv = folder / "data.csv"
    with doc.open("wb") as js, csv.open("wb") as tab:
        js.write(b"[")
        tab.write(b"id,text\n")
        for i in range(65536):
            text = rand.randbytes(96).hex()
            js.write((b"," if i else b"") + json.dumps({"id": i, "text": text}).encode())
            tab.write(f"{i},{text}\n".encode())
        js.write(b"]")
    for path in (doc, csv):
        r = await test_one(folder, "data_inspect", path, mode="validate")
        assert r[0]["valid"] and r[0]["records"] == 65536, r
    gz = folder / "data.gz"
    with gzip.open(gz, "wb", compresslevel=1) as out, doc.open("rb") as f:
        shutil.copyfileobj(f, out)
    assert (await test_one(folder, "archive_test", gz))[0]["decoded"]
    for file in ("lzma2.7z", "rar5-solid.rar"):
        src = Path(
            shutil.copyfile(Path(__file__).parent / "fixtures" / "containers" / file, folder / file)
        )
        assert (await test_one(folder, "archive_test", src))[0]["decoded"]


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(dir=".") as d:
        asyncio.run(main(Path(d).resolve()))
