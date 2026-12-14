"""NTFS publication, handles and process lifetime. Run only on a disposable test root."""
import sys
import time
import zipfile
from pathlib import Path

import pytest
from test_core import code, run, sample_db
from test_pass3 import configure

from local_files_mcp.extraction import Extraction
from local_files_mcp.inspection import revision
from local_files_mcp.inspection_pool import Pool
from local_files_mcp.policy import AccessDenied
from local_files_mcp.service import LocalFilesService

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="NTFS and Job Objects")


@pytest.mark.parametrize("event", ["source", "destination", "extra", "modified", "policy", "parent"])
def test_before_publish(tmp_path, monkeypatch, event):
    parent = tmp_path / "parent"
    parent.mkdir()
    dest = parent / "output"
    archive = tmp_path / "fixture.zip"
    with zipfile.ZipFile(archive, "w") as z:
        z.writestr("sub/item.txt", "fixture")
    pool = Pool(LocalFilesService(configure(tmp_path)))
    original = Extraction.finish
    observed = []

    def boundary(self, publish=False):
        if publish:
            self.out.close()
            if event == "source":
                archive.write_bytes(b"changed")
            elif event == "destination":
                dest.mkdir()
                (dest / "unowned").write_bytes(b"preserve")
            elif event == "extra":
                (self.stage / ".env").write_bytes(b"preserve")
            elif event == "modified":
                (self.stage / "sub" / "item.txt").write_bytes(b"changed")
            elif event == "policy":
                configure(tmp_path, [dest])
            else:
                with pytest.raises(OSError):
                    parent.rename(tmp_path / "moved")
            observed.append(event)
        return original(self, publish)

    monkeypatch.setattr(Extraction, "finish", boundary)
    try:
        result = run(pool, "archive_extract", archive, request_id="fixture", all=True,
                     destination=str(dest), source_revision=revision(archive.stat()))
        assert observed == [event], result
        if event == "parent":
            assert result["status"] == "ok", result
            assert (dest / "sub" / "item.txt").read_bytes() == b"fixture"
        else:
            assert code(result) == {
                "source": "source_changed", "destination": "destination_exists",
                "extra": "recovery_required", "modified": "recovery_required", "policy": "denied",
            }[event], result
            assert not (dest / "sub").exists()
            if event == "destination":
                assert (dest / "unowned").read_bytes() == b"preserve"
            else:
                assert not dest.exists()
            if event == "extra":
                assert next(parent.glob(".inspection-*/.env")).read_bytes() == b"preserve"
        assert not pool.sessions and not pool.reserved_ms
        parent.rename(tmp_path / "after")
    finally:
        pool.close()


def test_junction_parent(tmp_path):
    import _winapi

    real = tmp_path / "real"
    real.mkdir()
    link = tmp_path / "junction"
    source = tmp_path / "fixture.zip"
    with zipfile.ZipFile(source, "w") as z:
        z.writestr("item.txt", "fixture")
    service = LocalFilesService(configure(tmp_path, [real]))
    pool = Pool(service)
    _winapi.CreateJunction(str(real), str(link))
    try:
        with pytest.raises(AccessDenied):
            service.list_directory(str(link))
        result = run(pool, "archive_extract", source, destination=str(link / "dest"),
                     all=True, source_revision=revision(source.stat()), request_id="junction")
        assert code(result) == "denied"
        assert not list(real.iterdir())
    finally:
        pool.close()
        link.rmdir()


@pytest.mark.parametrize("end", ["cancel", "expire", "worker_exit", "sidecar"])
def test_sqlite_release(tmp_path, pool, end):
    import pywintypes
    import win32file as w

    p = tmp_path / "snapshot.sqlite"
    sample_db(p)
    before = p.read_bytes()
    options = dict(table="events", columns=["id"], where=[], order_by=[], limit=1, request_id="one")
    page = run(pool, "sqlite_read_rows", p, **options)
    token = page["next_cursor"]
    assert token and page["ttl_s"] == 5
    with pytest.raises(pywintypes.error) as error:
        w.CreateFile(str(p), 0x40000000, 7, None, 3, 0, None)
    assert error.value.winerror == 32
    if end == "expire":
        time.sleep(6.2)
        assert not pool.sessions
        assert code(run(pool, "sqlite_read_rows", p, cursor=token, **options)) == "cursor_expired"
    elif end == "worker_exit":
        proc = pool.sessions[0].proc
        proc.kill()
        proc.wait(timeout=3)
        assert run(pool, "sqlite_read_rows", p, cursor=token, **options)["status"] == "error"
    elif end == "sidecar":
        companion = Path(str(p) + "-wal")
        companion.touch()
        assert code(run(pool, "sqlite_read_rows", p, **options)) == "wal_snapshot_required"
        companion.unlink()
    else:
        assert run(pool, "sqlite_read_rows", p, cursor=token, cancel=True, **options)["status"] == "cancelled"
    assert not pool.sessions and not pool.reserved_ms
    w.CreateFile(str(p), 0x40000000, 7, None, 3, 0, None).Close()
    assert p.read_bytes() == before
    restarted = run(pool, "sqlite_read_rows", p, **(options | {"request_id": "new"}))
    assert restarted["source_revision"] == page["source_revision"]
    assert restarted["items"] == page["items"] and restarted["next_cursor"] != token


def test_native_exports():
    from local_files_mcp.native_archive import library
    assert library().archive_version_number() >= 3008008
