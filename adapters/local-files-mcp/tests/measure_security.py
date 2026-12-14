"""Isolated Windows PASS 3. No access to user datasets."""
import asyncio
import hashlib
import shutil
import tempfile
import time
from pathlib import Path

import psutil
from test_core import code,make_pool


def peak(pool):
    import win32job
    return win32job.QueryInformationJobObject(pool.job,win32job.JobObjectExtendedLimitInformation)["PeakJobMemoryUsed"]


def file_state(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return path.stat().st_mtime_ns, digest.digest()


async def benchmark(folder):
    source=folder/"a.bin"
    digest=hashlib.sha256()
    block=bytes(range(256))*4096
    with source.open("wb") as file:
        for _ in range(64):
            file.write(block)
            digest.update(block)
    other=shutil.copyfile(source,folder/"b.bin")
    original = {p: file_state(p) for p in (source, other)}
    for budget in (None,8<<20,32<<20,64<<20):
        for name,options in (("file_hash",{"algorithm":"sha256"}),("file_compare",{"other_path":str(other),"mode":"both"})):
            pool=make_pool(folder,digest_input_bytes=budget)
            try:
                start=time.monotonic()
                cursor=None
                pages=raw=0
                while True:
                    r=await pool.call(name,dict(path=str(source),cursor=cursor,limit=1,**options))
                    assert r["status"]=="ok",r
                    pages+=1
                    raw+=r["bytes_processed"]
                    assert r["bytes_processed"]<=(budget or 2_000_000)
                    cursor=r["next_cursor"]
                    if not cursor:
                        break
                assert raw==source.stat().st_size*(2 if name=="file_compare" else 1)
                item=r["items"][0]
                assert item["equal"] if name=="file_compare" else item["digest"]==digest.hexdigest()
                print(name,budget,pages,round(1000*(time.monotonic()-start)),peak(pool))
            finally:
                pool.close()

    pool=make_pool(folder)
    try:
        p=psutil.Process()
        counts=[]
        start=time.monotonic()
        for i in range(12):
            async def submit(j,**params):
                return await pool.call("file_hash",dict(path=str(source),algorithm="sha256",limit=1,request_id=f"{i}-{j}",**params))
            a,b,c=await asyncio.gather(submit(0),submit(1),submit(2))
            assert code(c)=="busy"
            d,e=await asyncio.gather(submit(2),submit(3))
            assert code(await submit(4))=="cursor_capacity"
            for j,page in enumerate((a,b,d,e)):
                assert page["next_cursor"] and page==await submit(j)
                assert (await submit(j,cursor=page["next_cursor"],cancel=True))["status"]=="cancelled"
            assert not pool.sessions and not pool.reserved_ms
            handles = p.num_handles() if hasattr(p, "num_handles") else p.num_fds()
            counts.append((handles, len(p.children())))
            assert counts[-1][1] == 0, (i, counts)

        print("12 waves (48 workers) ms, peak job, handles + children",round((time.monotonic()-start)*1000),peak(pool),counts)
    finally:
        pool.close()
    assert {p: file_state(p) for p in folder.iterdir()} == original, "Read changed test inputs"
    print("Read inputs unchanged, no remaining children")


if __name__=="__main__":
    with tempfile.TemporaryDirectory(dir=".") as d:
        asyncio.run(benchmark(Path(d).resolve()))
