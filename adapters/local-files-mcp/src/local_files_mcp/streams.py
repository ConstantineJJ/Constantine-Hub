"""Bounded block readers. A None event offers a safe pagination boundary."""

from __future__ import annotations

import base64
import stat
import struct
import zipfile

from .inspection import Failure, require, reserved

BLOCK = 32768
ZSTD = b"\x28\xb5\x2f\xfd"


def detect(src, structured=False):
    signature = src.read(4)
    src.seek(0)
    if signature == ZSTD or 0x184D2A50 <= int.from_bytes(signature, "little") <= 0x184D2A5F:
        src.format = "jsonl.zst" if structured else "zst"
    elif structured:
        require(src.path.suffix.lower() not in (".zst", ".zstd"), "corrupt")
        require(
            src.args.get("format") in ("jsonl", "ndjson")
            or src.path.suffix.lower() in (".jsonl", ".ndjson"),
            "unsupported_format",
        )
        src.format = "jsonl"
    elif not structured:
        from .file_reader import identify

        src.format = identify(src.read(512))
        src.seek(0)
        if src.format is None and src.path.suffix.lower() == ".tar":
            src.format = "tar"
        if src.format not in ("zip", "tar", "gz", "bz2", "xz", "rar4", "rar5", "7z"):
            raise Failure(
                "corrupt"
                if src.path.suffix.lower() in (".zip", ".7z", ".rar", ".gz", ".xz", ".bz2")
                else "unsupported_format"
            )
    else:
        raise Failure(
            "corrupt" if src.path.suffix.lower() in (".zip", ".zst") else "unsupported_format"
        )
    fmt = src.args.get("format")
    require(
        not fmt or fmt == src.format or (fmt == "ndjson" and src.format == "jsonl"),
        "format_mismatch",
    )


def zblocks(src):
    try:
        from compression import zstd
    except ImportError:
        from backports import zstd
    decoder = None
    data = b""
    try:
        while True:
            if decoder is None or decoder.needs_input:
                data = data or src.read(BLOCK)
                if not data:
                    require(decoder is None, "corrupt")
                    return
            if decoder is None:
                decoder = zstd.ZstdDecompressor(
                    options={zstd.DecompressionParameter.window_log_max: 25}
                )
            chunk = decoder.decompress(data, max_length=BLOCK)
            data = b""
            if decoder.eof:
                data = decoder.unused_data
                decoder = None
            src.decoded(len(chunk))
            yield chunk
    except zstd.ZstdError:
        raise Failure("corrupt_or_dictionary_required") from None


def blocks(src, stream=None):
    if stream is None and src.format.endswith("zst"):
        yield from zblocks(src)
        return
    while chunk := (stream or src).read(BLOCK):
        if not getattr(stream, "counted", False):
            src.decoded(len(chunk))
        yield chunk


def lines(src, stream=None):
    pending = bytearray()
    large = False
    number = 0
    for block in blocks(src, stream):
        pos = 0
        while pos < len(block):
            end = block.find(b"\n", pos)
            final = end >= 0
            if not final:
                end = len(block)
            if len(pending) + end - pos > src.options.record_bytes:
                large = True
            if not large:
                pending.extend(block[pos:end])
            if final:
                number += 1
                yield number, None if large else bytes(pending).rstrip(b"\r")
                pending.clear()
                large = False
            pos = end + 1
        yield None
    if pending or large:
        yield number + 1, None if large else bytes(pending)


def zip_index(src):
    # Preflight the central directory before zipfile constructs its in-memory index.
    src.seek(max(0, src.size - 65557))
    tail = src.read()
    end = tail.rfind(b"PK\x05\x06")
    require(end >= 0 and end + 22 <= len(tail), "corrupt")
    disk, start, here, count, size, offset, comment = struct.unpack_from("<4H2IH", tail, end + 4)
    require(not disk and not start and here == count, "unsupported_multivolume")
    require(end + 22 + comment == len(tail), "corrupt")
    absolute = src.size - len(tail) + end
    if (
        (end >= 20 and tail[end - 20 : end - 16] == b"PK\x06\x07")
        or count == 65535
        or size == 0xFFFFFFFF
    ):
        require(absolute >= 76, "corrupt")
        src.seek(absolute - 76)
        record = src.read(76)
        require(record[:4] == b"PK\x06\x06" and record[56:60] == b"PK\x06\x07", "corrupt")
        count, size, offset = struct.unpack_from("<QQQ", record, 32)
        absolute -= 76
    require(
        size <= src.options.directory_bytes and count <= src.options.entry_count, "directory_limit"
    )
    require(offset + size == absolute, "corrupt")
    src.seek(offset)
    directory = src.read(size)
    at = 0
    for _ in range(count):
        require(at + 46 <= size and directory[at : at + 4] == b"PK\x01\x02", "corrupt")
        lengths = struct.unpack_from("<HHH", directory, at + 28)
        require(lengths[0] <= 2048, "unsafe_member")
        at += 46 + sum(lengths)
    require(at == size, "corrupt")
    archive = zipfile.ZipFile(src)
    require(len(archive.filelist) == count, "corrupt")
    src.total = count
    return archive


def check_member(name):
    parts = name.split("/")
    require(1 <= len(parts) <= 32 and len(name) <= 1024, "unsafe_member")
    for p in parts:
        require(
            p not in ("", ".", "..")
            and not p.endswith((" ", "."))
            and not any(ord(c) < 32 or c in '\\:*?"<>|' for c in p)
            and not reserved(p),
            "unsafe_member",
        )
    return parts


def member_ok(item):
    require(not item.flag_bits & 1, "encrypted")
    require(item.compress_type in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED), "unsupported_codec")
    mode = stat.S_IFMT(item.external_attr >> 16)
    require(
        mode in (0, stat.S_IFREG, stat.S_IFDIR) and not item.external_attr & 0x400, "unsafe_member"
    )
    require(item.filename == item.orig_filename, "unsafe_member")


def consume(src, stream, index, name):
    args = src.args
    if src.name == "archive_test":
        for chunk in blocks(src, stream):
            yield None
        yield {
            "member_id": index,
            "decoded": True,
            "check": "crc32" if src.format == "zip" else "decode_and_available_checksums",
        }
        return
    if src.name == "archive_extract":
        yield {"open": name}
        for chunk in blocks(src, stream):
            if chunk:
                yield {"chunk": base64.b64encode(chunk).decode("ascii")}
        return
    encoding = args.get("encoding", "utf-8").lower()
    require(encoding in ("utf-8", "utf-8-sig", "cp1251", "cp1252", "ascii"))
    for line in lines(src, stream):
        if line is None:
            yield None
            continue
        number, raw = line
        if number < args.get("start_line", 1):
            continue
        if raw is None:
            src.warn("record_limit", line=number, member_id=index)
            continue
        try:
            text = raw.decode(encoding)
            if "\0" in text:
                raise UnicodeError
        except UnicodeError:
            if src.name == "archive_read_text":
                raise Failure("invalid_encoding")
            src.warn("binary_or_invalid_encoding", member_id=index)
            return
        if src.name == "archive_search":
            query = args["query"]
            found = (
                text.find(query)
                if args["case_sensitive"]
                else text.casefold().find(query.casefold())
            )
            if found < 0:
                continue
            text = text[max(0, found - 96) : found + 256]
        yield {"member_id": index, "name": name, "line": number, "text": text}


def archive(src):
    import fnmatch
    import zlib

    detect(src)
    a = src.args
    inspect = src.name == "archive_inspect"
    search = src.name == "archive_search"
    extracting = src.name == "archive_extract"
    member = a.get("member_id")
    if extracting:
        require(a["source_revision"] == src.rev, "source_changed")
        require(bool(a["all"]) != bool(a.get("member_ids")))
    if src.format != "zip":
        from .containers import extended

        yield from extended(src)
        return
    try:
        with zip_index(src) as z:
            items = z.infolist()
            for item in items:
                src.settings.policy.member(item.orig_filename)
            if inspect and a["mode"] == "info":
                yield {
                    "kind": "container",
                    "size": src.size,
                    "entries": len(items),
                    "encrypted": sum(bool(i.flag_bits & 1) for i in items),
                    "expanded": sum(i.file_size for i in items),
                }
                return
            if src.name == "archive_read_text":
                require(member is not None, "member_required")
            ids = a.get("member_ids") or ([member] if member is not None else range(len(items)))
            require(len(set(ids)) == len(ids) and all(0 <= i < len(items) for i in ids))
            for i in ids:
                item = items[i]
                name = item.filename
                if inspect or search and a["scope"] == "names":
                    if not name.startswith(a.get("prefix", "")):
                        continue
                    if search and (
                        not fnmatch.fnmatchcase(name, a["glob"])
                        or (
                            a["query"] not in name
                            if a["case_sensitive"]
                            else a["query"].casefold() not in name.casefold()
                        )
                    ):
                        continue
                    yield {
                        "member_id": i,
                        "name": name,
                        "size": item.file_size,
                        "compressed": item.compress_size,
                        "directory": item.is_dir(),
                        "encrypted": bool(item.flag_bits & 1),
                        "method": item.compress_type,
                    }
                    continue
                if search and not fnmatch.fnmatchcase(name, a["glob"]):
                    continue
                member_ok(item)
                if extracting:
                    check_member(name.removesuffix("/"))
                if item.is_dir():
                    require(member is None, "directory")
                    continue
                require(
                    item.file_size <= max(65536, item.compress_size * src.options.ratio),
                    "expansion_limit",
                )
                with z.open(item) as stream:
                    yield from consume(src, stream, i, name)
    except (zipfile.BadZipFile, EOFError, zlib.error, struct.error):
        raise Failure("corrupt") from None
    except NotImplementedError:
        raise Failure("unsupported_codec") from None
