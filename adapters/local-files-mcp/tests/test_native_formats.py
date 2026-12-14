"""Synthetic fixtures, generated without distributing the archiver executables."""

import hashlib
import shutil
import sys
from pathlib import Path

import pytest
from test_core import code, run

SAMPLE = "8bad9cc14e710cacc459476dad23d93bc4271311908daaabb6c6dfc9d9c0b272"
SECOND = "49ec6a5a40689341917e75e07d70473999277e8946b1f483433735b7889f30aa"
FOLDER = Path(__file__).parent / "fixtures" / "containers"
NAMES = [
    f"{method}.7z" for method in ("store", "lzma1", "lzma2", "deflate", "bzip2", "ppmd", "zstd")
]
NAMES += [f"rar{v}-m{m}.rar" for v in (4, 5) for m in range(6)]
NAMES += ["rar4-solid.rar", "rar5-solid.rar"]


@pytest.mark.skipif(sys.platform != "win32", reason="System libarchive")
@pytest.mark.parametrize("filename", NAMES)
def test_native_codec(tmp_path, pool, filename):
    src = Path(shutil.copyfile(FOLDER / filename, tmp_path / filename))
    before = hashlib.sha256(src.read_bytes()).digest()
    info = run(pool, "archive_inspect", src, mode="list", prefix="")
    if filename == "rar4-solid.rar" and info["status"] == "error":
        assert code(info) == "unsupported_codec"
        return
    assert info["status"] == "ok", info
    assert run(pool, "archive_test", src)["status"] == "ok"
    target = tmp_path / "result"
    r = run(
        pool,
        "archive_extract",
        src,
        all=True,
        destination=str(target),
        source_revision=info["source_revision"],
    )
    assert r["status"] == "ok", r
    expected = {"sample.txt": SAMPLE}
    if "solid" in filename:
        expected["second.txt"] = SECOND
    assert {
        p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in target.iterdir()
    } == expected
    assert hashlib.sha256(src.read_bytes()).digest() == before


@pytest.mark.skipif(sys.platform != "win32", reason="System libarchive")
@pytest.mark.parametrize("filename", ["rar4-encrypted.rar", "rar5-encrypted.rar"])
def test_encrypted(tmp_path, pool, filename):
    src = Path(shutil.copyfile(FOLDER / filename, tmp_path / filename))
    result = run(pool, "archive_inspect", src, mode="list", prefix="")
    assert code(result) == "encrypted" and result["decoded_bytes"] == 0


@pytest.mark.skipif(sys.platform != "win32", reason="System libarchive")
@pytest.mark.parametrize("filename", ["lzma2.7z", "rar5-solid.rar"])
def test_native_cursor(tmp_path, pool, filename):
    src = Path(shutil.copyfile(FOLDER / filename, tmp_path / filename))
    args = {
        "query": "marker",
        "case_sensitive": True,
        "scope": "text",
        "glob": "sample.txt",
        "limit": 2,
    }
    page = run(pool, "archive_search", src, **args)
    assert page["next_cursor"], page
    second = run(pool, "archive_search", src, cursor=page["next_cursor"], **args)
    assert [item["line"] for item in second["items"]] == [3, 4], second
    assert run(pool, "archive_search", src, cursor=page["next_cursor"], **args) == second
    assert (
        run(pool, "archive_search", src, cursor=second["next_cursor"], cancel=True, **args)[
            "status"
        ]
        == "cancelled"
    )
