"""Portable synthetic tests. The Windows worker launcher is never changed here."""
import base64
import os
import random
from pathlib import Path
from types import SimpleNamespace

import pytest
from test_core import code, run, zstd
from test_pass3 import configure

from local_files_mcp.config import ConfigError, load_settings
from local_files_mcp.extraction import Extraction
from local_files_mcp.inspection import Failure, Source, dumps, revision
from local_files_mcp.inspection_worker import pages
from local_files_mcp.jsonlines import rows
from local_files_mcp.native_archive import library
from local_files_mcp.receipts import Receipt
from local_files_mcp.service import LocalFilesService


def test_proposal_and_visible_scope(tmp_path):
    settings = configure(tmp_path)
    proposal = Path(__file__).parents[1] / "DENY-PROPOSAL.json"
    with pytest.raises(ConfigError):
        load_settings(proposal)
    for name in ("src/token/module", "docs/credentials/readme", ".env.example",
                 "public.pem", ".npmrc", ".codex/.credentials", "token.json"):
        assert settings.policy.blocked(tmp_path / name)
    for name in ("sessions", "archived_sessions", "memories", "session_index.jsonl",
                 "state.sqlite", "config.toml", "tokenizer.json", "vault.kdbx"):
        assert not settings.policy.blocked(tmp_path / ".codex" / name)
    service = LocalFilesService(settings)
    (tmp_path / "visible.txt").write_text("yes")
    (tmp_path / ".env").write_text("private-marker")
    for lookup in (service.search_names, service.search_text):
        hidden = lookup(str(tmp_path), "private-marker")
        assert hidden["scope"] == "authorized_visible_only"
        assert not hidden["results"] and not hidden["limit_reached"]
        assert lookup(str(tmp_path), "e", max_results=1)["limit_reached"]


@pytest.mark.parametrize("compressed", [False, True])
@pytest.mark.parametrize("first", [False, True])
@pytest.mark.parametrize("delta", [-1, 0, 1])
def test_record_limit(tmp_path, compressed, first, delta):
    settings = configure(tmp_path)
    size = settings.inspection.record_bytes + delta
    path = tmp_path / ("doc.jsonl.zst" if compressed else "doc.jsonl")
    msg = b'"payload":{"role":"user","content":[{"text":"fixture"}]}'
    prefix, suffix = (b'{' + msg + b',"padding":"', b'"}') if first else (
        b'{"padding":"', b'",' + msg + b'}')
    # Deterministic non-repeating padding stays within the expansion budget.
    n = size - len(prefix) - len(suffix)
    padding = random.Random(42).randbytes((n+1)//2).hex()[:n].encode()
    line = prefix + padding + suffix
    assert len(line) == size
    data = line + b'\n{"payload":{"content":[{"text":"tail"}]}}\n'
    path.write_bytes(zstd.compress(data) if compressed else data)
    key = "/payload/content/0/text"
    src = Source(settings, dict(path=str(path), name="data_read", limit=1, fields=[key], where=[]))
    try:
        replies = list(pages(src, rows(src)))
    finally:
        src.file.close()
    assert not replies[-1]["truncated"]
    assert all(len(dumps(page)) < settings.inspection.page_bytes for page in replies)
    result = [row["fields"][key] for page in replies for row in page["items"]]
    assert result == (["tail"] if delta > 0 else ["fixture", "tail"])
    warnings = [w for page in replies for w in page["warnings"]]
    assert warnings == ([{"code": "record_limit", "line": 1}] if delta > 0 else [])
    assert all(page["status"] == "partial" for page in replies if page["warnings"])


@pytest.mark.parametrize("compressed", [False, True])
@pytest.mark.parametrize("delta", [-1, 0, 1])
def test_wire_room(tmp_path, compressed, delta):
    settings = configure(tmp_path)
    path = tmp_path / ("sample.jsonl.zst" if compressed else "sample.jsonl")
    room = (settings.inspection.page_bytes - 2048) // 4
    overhead = len(dumps({"line": 1, "fields": {"/text": ""}})) + 1
    text = "a" * (room - overhead + delta)
    raw = (dumps({"text": text}) + '\n{"text":"tail"}\n').encode()
    path.write_bytes(zstd.compress(raw) if compressed else raw)
    src = Source(settings, dict(path=str(path), name="data_read", fields=["/text"], where=[], limit=1))
    try:
        replies = list(pages(src, rows(src)))
    finally:
        src.file.close()
    values = [row["fields"]["/text"] for page in replies for row in page["items"]]
    assert values == (["tail"] if delta > 0 else [text, "tail"])
    assert replies[0]["warnings"] == ([{"code":"item_too_large", "line":1}] if delta > 0 else [])
    assert replies[0]["status"] == ("partial" if delta > 0 else "ok")


def extraction_args(root):
    source = root / "sample.zip"
    source.write_bytes(b"synthetic")
    return dict(path=str(source), destination=str(root / "output"),
                source_revision=revision(source.stat()), all=True)


def test_same_content_receipt_replacement(tmp_path):
    settings = configure(tmp_path)
    args = extraction_args(tmp_path)
    receipt = Receipt(settings, "fixture", args)
    receipt.reserve()
    original = receipt.path.read_bytes()
    receipt.path.rename(tmp_path / "moved")
    receipt.path.write_bytes(original)
    target = SimpleNamespace(stage=tmp_path, files=["test"])
    with pytest.raises(Failure, match="recovery_required"):
        with receipt.prepare(target, "zip"):
            pytest.fail("publication was reached")
    with pytest.raises(Failure, match="recovery_required"):
        receipt.abort()
    assert receipt.path.read_bytes() == original


@pytest.mark.parametrize("change", ["extra", "modified", "replaced", "linked", "missing"])
def test_verify_stage(tmp_path, change):
    target = Extraction(configure(tmp_path), extraction_args(tmp_path))
    stage = tmp_path / ".inspection-fixture"
    stage.mkdir()
    target.stage = stage
    target.created_dirs[stage] = stage.lstat()
    target.write({"open": "doc"})
    target.write({"chunk": base64.b64encode(b"fixture").decode()})
    target.out.close()
    target.verify_stage(True)
    doc = stage / "doc"
    if change == "extra":
        (stage / ".env").write_bytes(b"unowned")
    elif change == "modified":
        doc.write_bytes(b"changed")
    elif change == "replaced":
        doc.rename(tmp_path / "moved")
        doc.write_bytes(b"fixture")
    elif change == "linked":
        os.link(doc, tmp_path / "alias")
    else:
        doc.unlink()
    with pytest.raises(Failure, match="recovery_required"):
        target.verify_stage(True)
    assert not target.dest.exists()


@pytest.mark.parametrize("suffix", ["-wal", "-shm", "-journal"])
def test_sidecar_before_cached_response(tmp_path, pool, suffix):
    path = tmp_path / "snapshot.sqlite"
    path.write_bytes(b"dummy")
    Path(str(path) + suffix).touch()
    response = run(pool, "sqlite_inspect", path, mode="info", request_id="retry")
    assert code(response) == "wal_snapshot_required" and not pool.sessions


def test_missing_archive_backend(monkeypatch):
    import ctypes
    monkeypatch.delattr(ctypes, "windll", raising=False)
    with pytest.raises(Failure, match="backend_unavailable"):
        library()


def test_receipt_replay_and_conflict(tmp_path):
    settings = configure(tmp_path)
    args = extraction_args(tmp_path)
    source, dest = Path(args["path"]), Path(args["destination"])
    receipt = Receipt(settings, "fixture", args)
    receipt.reserve()
    stage = tmp_path / ".inspection-fixture"
    stage.mkdir()
    (stage / "item").write_bytes(b"fixture")
    with receipt.prepare(SimpleNamespace(stage=stage, files=["item"]), "zip"):
        stage.rename(dest)
    (dest / "item").write_bytes(b"new")
    retry = Receipt(settings, "fixture", args)
    assert retry.replay(source, args["source_revision"])["replayed"]
    assert (dest / "item").read_bytes() == b"new"
    for overrides in ({"all": False, "member_ids": [0]}, {"destination": str(tmp_path / "other")}):
        with pytest.raises(Failure, match="request_conflict"):
            Receipt(settings, "fixture", args | overrides).replay(source, args["source_revision"])
    dest.rename(tmp_path / "previous")
    dest.mkdir()
    with pytest.raises(Failure, match="recovery_required"):
        retry.replay(source, args["source_revision"])


def test_same_request_in_two_processes(tmp_path):
    import subprocess
    import sys

    settings = configure(tmp_path)
    args = extraction_args(tmp_path)
    receipt = Receipt(settings, "fixture", args)
    receipt.reserve()
    before = receipt.path.read_bytes()
    check = """
import sys
from pathlib import Path
from local_files_mcp.config import load_settings
from local_files_mcp.receipts import Receipt
from local_files_mcp.inspection import Failure
p = Path(sys.argv[1])
r = Receipt(load_settings(p), 'fixture', {'destination': str(p.parent/'output')})
try:
    r.reserve()
except Failure as exc:
    assert str(exc) == 'request_in_progress'
else:
    raise AssertionError('duplicate reservation')
"""
    subprocess.run([sys.executable, "-B", "-I", "-c", check, str(settings.config_path)],
                   timeout=15, check=True)
    assert receipt.path.read_bytes() == before
    receipt.abort()
    assert not receipt.path.exists()


def test_capacity_does_not_evict(tmp_path):
    receipt = Receipt(configure(tmp_path), "fixture", extraction_args(tmp_path))
    receipt.folder.mkdir()
    for i in range(4096):
        (receipt.folder / str(i)).touch()
    with pytest.raises(Failure, match="receipt_capacity"):
        receipt.reserve()
    assert not receipt.path.exists()
    assert {p.name for p in receipt.folder.iterdir()} == {str(i) for i in range(4096)} | {".capacity.lock"}


def test_last_receipt_slot_across_processes(tmp_path, monkeypatch):
    """Stop the first reservation after counting, just before exclusive creation."""
    import subprocess
    import sys
    from contextlib import contextmanager
    from local_files_mcp import receipts

    settings = configure(tmp_path)
    args = extraction_args(tmp_path)
    first = Receipt(settings, "first", args)
    second = Receipt(settings, "second", args)
    first.folder.mkdir()
    for i in range(4095):
        (first.folder / str(i)).touch()

    child = """
import sys
from pathlib import Path
from local_files_mcp.config import load_settings
from local_files_mcp.receipts import Receipt
from local_files_mcp.inspection import Failure
p = Path(sys.argv[1])
r = Receipt(load_settings(p), 'second', {'destination': str(p.parent/'other')})
try:
    r.reserve()
except Failure as exc:
    print(str(exc))
else:
    print('reserved')
"""
    real_open = receipts.internal_file
    outcomes = []

    @contextmanager
    def pause(path, mode):
        if path == first.path and mode == "xb":
            result = subprocess.run(
                [sys.executable, "-B", "-I", "-c", child, str(settings.config_path)],
                timeout=15, check=True, capture_output=True, text=True,
            )
            outcomes.append(result.stdout.strip())
        with real_open(path, mode) as stream:
            yield stream

    monkeypatch.setattr(receipts, "internal_file", pause)
    first.reserve()
    assert outcomes == ["busy"]
    assert first.path.exists() and not second.path.exists()
    with pytest.raises(Failure, match="receipt_capacity"):
        second.reserve()
    first.abort()
    second.reserve()
    assert second.path.exists() and not first.path.exists()


def test_receipt_lock_released_on_process_exit(tmp_path):
    import subprocess
    import sys

    receipt = Receipt(configure(tmp_path), "after-crash", extraction_args(tmp_path))
    receipt.folder.mkdir()
    child = """
import os, sys
from pathlib import Path
from local_files_mcp.receipts import _capacity_lock
with _capacity_lock(Path(sys.argv[1])):
    os._exit(73)
"""
    result = subprocess.run(
        [sys.executable, "-B", "-I", "-c", child, str(receipt.folder)], timeout=15,
    )
    assert result.returncode == 73
    receipt.reserve()
    assert receipt.path.is_file()
    receipt.abort()
