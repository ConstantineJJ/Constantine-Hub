from __future__ import annotations

import base64
import bz2
import gzip
import hashlib
import io
import lzma
import sys
import tarfile

import pytest
from test_core import code, make_pool, run, zstd

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows Job Objects")


@pytest.mark.parametrize(
    ("suffix", "text", "field", "value"),
    [
        ("json", '[{"x":1},{"x":2}]', "/x", 1),
        ("yaml", "x: 2\n", "/x", 2),
        ("toml", '[config]\nx="yes"', "/config/x", "yes"),
        ("ini", "[config]\nx=100%", "/config/x", "100%"),
        ("xml", '<root><item code="one">hello</item></root>', "/attributes/code", "one"),
        ("csv", 'id,x\r\n1,"a,b\r\nc"\r\n', "/x", "a,b\nc"),
        ("tsv", "id\tx\n1\tok\n", "/x", "ok"),
    ],
)
def test_data(pool, tmp_path, suffix, text, field, value):
    p = tmp_path / ("doc." + suffix)
    p.write_bytes(text.encode())
    r = run(pool, "data_read", p, fields=[field], where=[])
    assert r["items"] and r["items"][0]["fields"][field] == value, r
    r = run(pool, "data_inspect", p, mode="validate")
    assert r["items"][0]["valid"], r
    r = run(
        pool,
        "data_search",
        p,
        scope="values",
        query=str(value),
        fields=[field],
        return_fields=[field],
    )
    assert r["items"][0]["fields"][field] == value, r


@pytest.mark.parametrize(
    ("suffix", "data", "error"),
    [
        ("yaml", b"data: !!python/object:dummy {}", "yaml_tag"),
        ("yaml", b"x: &ref [1]\ny: *ref", "yaml_alias"),
        ("yaml", b"x: 1\nx: 2", "duplicate_key"),
        ("xml", b'<!DOCTYPE a [<!ENTITY x SYSTEM "urn:forbidden">]><a>&x;</a>', "xml_forbidden"),
        ("xml", b"<a><b></a>", "invalid_xml"),
        ("ini", b"nope", "invalid_ini"),
        ("toml", b"bad=", "invalid_toml"),
        ("csv", b"duplicate,duplicate\n1,2", "invalid_header"),
        ("json", b'{"x":1,"x":2}', "duplicate_key"),
        ("json", b"[1,2,", "invalid_json"),
    ],
)
def test_invalid(pool, tmp_path, suffix, data, error):
    p = tmp_path / ("doc." + suffix)
    p.write_bytes(data)
    r = run(pool, "data_inspect", p, mode="validate")
    assert code(r) == error, r


def make_tar(data, kind=tarfile.REGTYPE):
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w") as tf:
        m = tarfile.TarInfo("doc.txt")
        m.size = len(data)
        m.type = kind
        tf.addfile(m, io.BytesIO(data))
    return out.getvalue()


@pytest.mark.parametrize(
    ("suffix", "codec"),
    [
        ("gz", gzip.compress),
        ("xz", lzma.compress),
        ("bz2", bz2.compress),
        ("tar", bytes),
        ("tar.gz", gzip.compress),
        ("tar.zst", zstd.compress),
        ("tar.xz", lzma.compress),
        ("tar.bz2", bz2.compress),
    ],
)
def test_compressed(pool, tmp_path, suffix, codec):
    p = tmp_path / ("file." + suffix)
    tar = suffix.startswith("tar")
    data = b"marker\nsecond"
    p.write_bytes(codec(make_tar(data) if tar else data))
    listing = run(pool, "archive_inspect", p, mode="list", prefix="")
    assert listing["format"] == suffix and listing["status"] == "ok", listing
    r = run(pool, "archive_read_text", p, member_id=0 if tar else None)
    assert [i["text"] for i in r["items"]] == ["marker", "second"], r
    r = run(pool, "archive_search", p, query="MARKER", scope="text", case_sensitive=False, glob="*")
    assert len(r["items"]) == 1, r
    assert run(pool, "archive_test", p)["status"] == "ok"
    target = tmp_path / "target"
    r = run(
        pool,
        "archive_extract",
        p,
        all=True,
        destination=str(target),
        source_revision=listing["source_revision"],
    )
    assert r["status"] == "ok", r
    assert (target / ("doc.txt" if tar else "payload")).read_bytes() == data
    if suffix != "tar":
        p.write_bytes(p.read_bytes()[:-3])
        assert run(pool, "archive_test", p)["status"] == "error"


def test_link_tar(pool, tmp_path):
    p = tmp_path / "t.tar"
    p.write_bytes(make_tar(b"", tarfile.SYMTYPE))
    assert code(run(pool, "archive_test", p)) == "unsafe_member"


def test_file_ops(tmp_path):
    p = tmp_path / "source.txt"
    data = bytes(range(256)) * 2048
    p.write_bytes(data)
    q = tmp_path / "other"
    q.write_bytes(data[:-1] + b"0")
    pool = make_pool(tmp_path, input_bytes=180000)
    try:
        for n, args in [
            ("file_hash", {"algorithm": "sha256"}),
            ("file_compare", {"other_path": str(q), "mode": "both"}),
        ]:
            cur = None
            calls = 0
            while True:
                result = run(pool, n, p, **args, cursor=cur)
                calls += 1
                assert result["status"] == "ok" and result["bytes_processed"] <= 180000, result
                cur = result["next_cursor"]
                if not cur:
                    break
            assert calls > 1
            if n == "file_hash":
                assert result["items"][0]["digest"] == hashlib.sha256(data).hexdigest()
            else:
                assert result["items"][0]["first_difference"] == len(data) - 1
        for mode, offset, rep, expected in [
            ("tail", 0, "hex", data[-12:].hex()),
            ("range", 10, "base64", base64.b64encode(data[10:22]).decode()),
        ]:
            r = run(pool, "file_read", p, mode=mode, offset=offset, length=12, representation=rep)
            assert r["items"][0]["content"] == expected, r
        p.write_bytes(b"\x89PNG\r\n\x1a\n")
        r = run(pool, "file_inspect", p, mode="both")
        assert r["items"][0]["detected"] == "png" and r["warnings"]
        p.write_bytes(b"\xef\xbb\xbfhello")
        assert run(pool, "file_inspect", p, mode="both")["items"][0]["encoding"] == "utf-8-sig"
        assert code(
            run(pool, "file_compare", p, other_path=str(tmp_path.parent / "outside"), mode="both")
        ) in ("denied", "not_found")
    finally:
        pool.close()


def test_handles(pool, tmp_path):
    import win32file as w

    p = tmp_path / "active.jsonl"
    p.write_bytes(b'{"id":1}\n' * 12)
    args = {"where": [], "fields": [], "limit": 2}
    cur = run(pool, "data_read", p, **args)["next_cursor"]
    assert cur
    # Exclusive open must succeed while a reader is idle on a page boundary.
    w.CreateFile(str(p), 0x80000000, 0, None, 3, 0, None).Close()
    assert run(pool, "data_read", p, **args, cursor=cur)["items"][0]["line"] == 3
    p.rename(tmp_path / "renamed")


def test_compare_changed(pool, tmp_path):
    p = tmp_path / "a.bin"
    q = tmp_path / "b.bin"
    p.write_bytes(b"a" * 1100000)
    q.write_bytes(p.read_bytes())
    args = {"other_path": str(q), "mode": "both"}
    result = run(pool, "file_compare", p, **args)
    assert result["next_cursor"]
    q.write_bytes(b"changed")
    assert (
        code(run(pool, "file_compare", p, **args, cursor=result["next_cursor"])) == "source_changed"
    )
    assert not pool.sessions


def test_bad_tar(pool, tmp_path):
    p = tmp_path / "bad.tar"
    raw = bytearray(make_tar(b"one"))
    raw[1024:1028] = b"oops"
    p.write_bytes(raw)
    assert code(run(pool, "archive_test", p)) == "corrupt"
    p.write_bytes(raw[:1024])
    assert code(run(pool, "archive_test", p)) == "corrupt"


def test_sql_handle(pool, tmp_path):
    import pywintypes
    import win32file as w
    from test_core import sample_db

    p = tmp_path / "test.sqlite"
    sample_db(p)
    args = {"table": "events", "columns": ["id"], "order_by": [], "where": [], "limit": 1}
    r = run(pool, "sqlite_read_rows", p, **args)
    assert r["next_cursor"]
    with pytest.raises(pywintypes.error) as exc:
        w.CreateFile(str(p), 0x40000000, 7, None, 3, 0, None)
    assert exc.value.winerror == 32
    run(pool, "sqlite_read_rows", p, **args, cursor=r["next_cursor"], cancel=True)
    w.CreateFile(str(p), 0x40000000, 7, None, 3, 0, None).Close()
