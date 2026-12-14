"""Content probes, streaming comparisons and digests. Never execute the input."""

from __future__ import annotations

import base64
import codecs
import hashlib
import json
import os

from .inspection import open_checked, require, revision, safe_path

MAGIC = (
    (b"SQLite format 3\0", "sqlite"),
    (b"\x89PNG\r\n\x1a\n", "png"),
    (b"\xff\xd8\xff", "jpeg"),
    (b"%PDF-", "pdf"),
    (b"\x7fELF", "elf"),
    (b"MZ", "dos_or_pe"),
    (b"GIF87a", "gif"),
    (b"GIF89a", "gif"),
    (b"PK\x03\x04", "zip"),
    (b"PK\x05\x06", "zip"),
    (b"7z\xbc\xaf\x27\x1c", "7z"),
    (b"Rar!\x1a\x07\x01\0", "rar5"),
    (b"Rar!\x1a\x07\0", "rar4"),
    (b"\x28\xb5\x2f\xfd", "zst"),
    (b"\x1f\x8b", "gz"),
    (b"BZh", "bz2"),
    (b"\xfd7zXZ\0", "xz"),
)


def identify(buf):
    for magic, kind in MAGIC:
        if buf.startswith(magic):
            return kind
    if len(buf) >= 512 and buf[257:262] == b"ustar":
        return "tar"
    return None


def encoding(buf, complete):
    for sig, codec in (
        (codecs.BOM_UTF32_LE, "utf-32-le"),
        (codecs.BOM_UTF32_BE, "utf-32-be"),
        (codecs.BOM_UTF16_LE, "utf-16-le"),
        (codecs.BOM_UTF16_BE, "utf-16-be"),
        (codecs.BOM_UTF8, "utf-8-sig"),
    ):
        if buf.startswith(sig):
            return codec, "bom"
    if not buf or any(c < 9 or 13 < c < 32 for c in buf):
        return None, "unknown"
    try:
        codecs.getincrementaldecoder("utf-8")().decode(buf, final=complete)
        return ("ascii" if buf.isascii() else "utf-8"), "compatible"
    except UnicodeError:
        return None, "unknown"


def probe(src):
    buf = src.read(min(src.options.input_bytes, 16384))
    mode = src.args["mode"]
    codec, confidence = encoding(buf, len(buf) == src.size)
    kind = identify(buf)
    if not kind and codec:
        text = buf.decode(codec, "ignore").lstrip("\ufeff \r\n\t")
        kind = "text"
        if text.startswith("<?xml"):
            kind = "xml"
        elif text.startswith(("[", "{")) and len(buf) == src.size:
            try:
                json.loads(text)
                kind = "json"
            except ValueError:
                pass
    src.format = kind or ("unknown" if buf else "empty")
    item = {"size": src.size, "sample_bytes": len(buf)}
    if mode != "identify":
        item.update(encoding=codec, confidence=confidence)
    if mode != "encoding":
        suffix = src.path.suffix.lower().lstrip(".")
        expected = {
            "sqlite": ["db", "sqlite", "sqlite3"],
            "rar4": ["rar"],
            "rar5": ["rar"],
            "jpeg": ["jpg", "jpeg"],
            "gz": ["tgz", "gz"],
            "zst": ["zstd", "zst"],
        }.get(kind, [kind])
        item.update(extension=suffix, detected=src.format)
        if suffix and kind and kind not in ("text", "dos_or_pe", "zip") and suffix not in expected:
            src.warn("extension_mismatch")
    yield item


def file_read(src):
    a = src.args
    offset, length = a["offset"], a["length"]
    require(0 < length <= 16384 and 0 <= offset <= src.size)
    if a["mode"] != "range":
        require(not offset)
    start = max(0, src.size - length) if a["mode"] == "tail" else offset
    src.seek(start)
    raw = src.read(length)
    rep = a["representation"]
    if rep == "text":
        require(
            a["encoding"]
            in ("ascii", "utf-8", "utf-8-sig", "utf-16-le", "utf-16-be", "cp1251", "cp1252")
        )
        value = raw.decode(a["encoding"])
        require("\0" not in value, "binary_data")
    elif rep == "hex":
        value = raw.hex()
    else:
        value = base64.b64encode(raw).decode("ascii")
    # Keep wire pages bounded even for escaped Unicode. Each segment is self-contained.
    width = max(1, (src.options.page_bytes - 2048) // 64)
    if rep != "text":
        width = max(4, width * 4)
    for i in range(0, max(1, len(value)), width):
        yield {
            "offset": start,
            "bytes": len(raw),
            "size": src.size,
            "representation": rep,
            "character_offset": i,
            "content": value[i : i + width],
            "more_bytes": src.tell() < src.size,
            "next_offset": src.tell() if src.tell() < src.size else None,
        }


def compare(src):
    a = src.args
    path = safe_path(src.settings, a["other_path"])
    other = path.stat()
    rev = revision(other)
    require(rev == a["_other_revision"], "source_changed")
    result = {"other_revision": rev, "equal": None, "first_difference": None}
    if a["mode"] != "content":
        result.update(
            metadata_equal=(src.size, src.path.stat().st_mtime_ns)
            == (other.st_size, other.st_mtime_ns),
            sizes=[src.size, other.st_size],
            modified_ns=[src.path.stat().st_mtime_ns, other.st_mtime_ns],
        )
    if a["mode"] != "metadata":
        shared = min(src.size, other.st_size)
        while src.tell() < shared:
            # Release the second file before yielding a cursor, too.
            with open_checked(path) as right:
                require(revision(os.fstat(right.fileno())) == rev, "source_changed")
                right.seek(src.tell())
                while src.tell() < shared:
                    pos = src.tell()
                    n = min(65536, shared - pos, (src.options.input_bytes - src.raw) // 2)
                    require(n > 0, "input_limit")
                    left = src.read(n)
                    b = right.read(n)
                    src.raw += len(b)
                    src.raw_total += len(b)
                    require(len(left) == len(b) == n, "source_changed")
                    if left != b:
                        result["first_difference"] = pos + next(
                            i for i in range(n) if left[i] != b[i]
                        )
                        break
                    if src.near_limit():
                        break
            require(revision(path.stat()) == rev, "source_changed")
            if result["first_difference"] is not None:
                break
            if src.tell() < shared:
                yield None
        if result["first_difference"] is None and src.size != other.st_size:
            result["first_difference"] = shared
        result["equal"] = result["first_difference"] is None
    yield result


def rows(src):
    src.format = "bytes"
    if src.name == "file_inspect":
        yield from probe(src)
    elif src.name == "file_read":
        yield from file_read(src)
    elif src.name == "file_compare":
        yield from compare(src)
    else:
        algo = src.args["algorithm"]
        require(algo in ("sha256", "sha512", "blake2b"))
        digest = hashlib.new(algo)
        while src.tell() < src.size:
            n = min(65536, src.options.input_bytes - src.raw)
            require(n > 0, "input_limit")
            chunk = src.read(n)
            require(chunk, "source_changed")
            digest.update(chunk)
            if src.tell() < src.size and src.near_limit():
                yield None
        yield {"size": src.size, "algorithm": algo, "digest": digest.hexdigest()}
