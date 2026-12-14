"""Crash injection runs only in a synthetic, expendable server process."""

from __future__ import annotations

import subprocess
import sys
import zipfile

import pytest
from test_core import code, make_pool, run

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows Job Objects")

CRASH = """
import os, sys
from pathlib import Path
sys.path.insert(0,str(Path('tests').resolve()))
from test_core import make_pool,run
from local_files_mcp.extraction import Extraction
phase,folder,revision=sys.argv[1:]
p=Path(folder)
pool=make_pool(p)
if phase=="writing":
    original=Extraction.write
    def write(self,event):
        original(self,event)
        if 'chunk' in event:
            self.out.flush()
            os._exit(73)
    Extraction.write=write
else:
    original=Extraction.finish
    def finish(self,publish=False):
        original(self,publish)
        if publish:
            os._exit(74)
    Extraction.finish=finish
run(pool,'archive_extract',p/'test.zip',request_id='one',source_revision=revision,all=True,destination=str(p/'out'))
"""


@pytest.mark.parametrize("phase", ["writing", "published", "lost_reply"])
def test_crash(tmp_path, phase):
    p = tmp_path / "test.zip"
    payload = b"fixture" * 70000
    with zipfile.ZipFile(p, "w") as archive:
        archive.writestr("a.txt", payload)
    pool = make_pool(tmp_path)
    dest = tmp_path / "out"
    try:
        rev = run(pool, "archive_inspect", p, mode="info")["source_revision"]
        args = {"source_revision": rev, "destination": str(dest), "all": True, "request_id": "one"}
        if phase == "lost_reply":
            assert run(pool, "archive_extract", p, **args)["status"] == "ok"
            pool.close()
            pool = make_pool(tmp_path)
        else:
            crash = subprocess.run(
                [sys.executable, "-B", "-I", "-c", CRASH, phase, str(tmp_path), rev],
                timeout=15,
                check=False,
            )
            assert crash.returncode == (73 if phase == "writing" else 74)
        if phase == "writing":
            assert not dest.exists()
            orphan = list(tmp_path.glob(".inspection-*"))
            assert len(orphan) == 1
            for key in ["one", "two", None]:
                r = run(pool, "archive_extract", p, **(args | {"request_id": key}))
                assert code(r) == "recovery_required", r
            assert not dest.exists() and list(tmp_path.glob(".inspection-*")) == orphan
        else:
            output = dest / "a.txt"
            before = output.stat()
            assert output.read_bytes() == payload
            r = run(pool, "archive_extract", p, **args)
            assert r["replayed"] and r["bytes_processed"] == 0 and not pool.sessions
            assert (output.stat().st_ino, output.stat().st_mtime_ns) == (
                before.st_ino,
                before.st_mtime_ns,
            )
            unkeyed = run(pool, "archive_extract", p, **(args | {"request_id": None}))
            assert code(unkeyed) == "destination_exists"
            args["destination"] = str(tmp_path / "different")
            assert code(run(pool, "archive_extract", p, **args)) == "request_conflict"
            assert not (tmp_path / "different").exists()
            assert not list(tmp_path.glob(".inspection-*"))
    finally:
        pool.close()
