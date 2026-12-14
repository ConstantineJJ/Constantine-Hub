"""Single compressed streams, TAR compositions, and native containers."""

from __future__ import annotations

import bz2
import fnmatch
import itertools
import lzma
import tarfile
import zlib
from contextlib import contextmanager

from .inspection import Failure, require
from .streams import BLOCK, check_member, consume, zblocks


def decompress(src, kind):
    if kind == "zst":
        yield from zblocks(src)
        return
    if kind == "tar":
        while chunk := src.read(BLOCK):
            src.decoded(len(chunk))
            yield chunk
        return
    chunk = b""
    try:
        while True:
            chunk = chunk or src.read(BLOCK)
            if not chunk:
                return
            if kind == "gz":
                decoder = zlib.decompressobj(31)
            elif kind == "bz2":
                decoder = bz2.BZ2Decompressor()
            else:
                decoder = lzma.LZMADecompressor(format=lzma.FORMAT_XZ, memlimit=64 << 20)
            while True:
                data = decoder.decompress(chunk, BLOCK)
                src.decoded(len(data))
                yield data
                if decoder.eof:
                    chunk = decoder.unused_data
                    break
                if kind == "gz":
                    chunk = decoder.unconsumed_tail
                    need = not chunk
                else:
                    chunk = b""
                    need = decoder.needs_input
                if need:
                    chunk = src.read(BLOCK)
                    require(chunk, "corrupt")
    except (zlib.error, lzma.LZMAError, OSError, EOFError) as exc:
        raise Failure("corrupt_or_codec_limit") from exc


class Buffered:
    """A forward-only adapter for TAR and line readers. Charge each decoded byte once."""

    counted = True

    def __init__(self, src, iterator):
        self.src = src
        self.iterator = iterator
        self.pending = bytearray()
        self.pos = self.last_nonzero = 0

    def read(self, n):
        require(0 <= n <= max(BLOCK, self.src.options.directory_bytes), "directory_limit")
        while len(self.pending) < n:
            part = next(self.iterator, None)
            if part is None:
                break
            self.pending.extend(part)
        data = bytes(self.pending[:n])
        del self.pending[:n]
        nonzero = len(data.rstrip(b"\0"))
        if nonzero:
            self.last_nonzero = self.pos + nonzero
        self.pos += len(data)
        return data


@contextmanager
def tar_members(src, stream):
    def entries(tar):
        for item in tar:
            require(
                (item.isdir() or item.isreg())
                and not item.issparse()
                and item.type != tarfile.GNUTYPE_SPARSE,
                "unsafe_member",
            )
            require(item.size >= 0 and len(item.name) <= 1024, "corrupt")
            if item.isdir():
                require(item.size == 0, "corrupt")
                yield item.name, 0, True, None
            else:
                file = tar.extractfile(item)
                require(file is not None, "corrupt")
                with file:
                    file.counted = True
                    yield item.name, item.size, False, file
            tar.members.clear()
        # Force the outer codec through EOF, including its trailer.
        while stream.read(BLOCK):
            src.tick()
        # tarfile can treat a damaged later header as EOF. Accept only the standard
        # two zero blocks and zero padding after the last recognised member.
        require(stream.pos >= tar.offset + 1024 and stream.last_nonzero <= tar.offset, "corrupt")

    try:
        with tarfile.open(fileobj=stream, mode="r|", bufsize=BLOCK) as tar:
            yield entries(tar)
    except (tarfile.TarError, EOFError, ValueError) as exc:
        raise Failure("corrupt") from exc


def selected(src, entries):
    a = src.args
    inspect = src.name == "archive_inspect"
    search = src.name == "archive_search"
    extracting = src.name == "archive_extract"
    member = a.get("member_id")
    if src.name == "archive_read_text":
        require(member is not None, "member_required")
    ids = a.get("member_ids") or ([member] if member is not None else [])
    wanted = set(ids)
    require(len(wanted) == len(ids) and all(i >= 0 for i in ids))
    expanded = count = 0
    for i, (name, size, directory, stream) in enumerate(entries):
        src.settings.policy.member(name)
        count = i + 1
        require(count <= src.options.entry_count, "entry_limit")
        expanded += size
        if extracting:
            check_member(name.removesuffix("/"))
        match = not wanted or i in wanted
        if search:
            match = fnmatch.fnmatchcase(name, a["glob"])
            if a["scope"] == "names":
                match &= (
                    a["query"] in name
                    if a["case_sensitive"]
                    else a["query"].casefold() in name.casefold()
                )
        if (inspect and a["mode"] == "list" and name.startswith(a["prefix"])) or (
            search and match and a["scope"] == "names"
        ):
            yield {"name": name, "member_id": i, "size": size, "directory": directory}
        if directory:
            require(member != i, "directory")
            continue
        if match and not inspect and not (search and a["scope"] == "names"):
            yield from consume(src, stream, i, name)
        # Sequential containers cannot seek across unknown data safely. Count skipped bytes.
        from .streams import blocks

        for _ in blocks(src, stream):
            if not extracting:
                yield None
        if member == i and src.name == "archive_read_text":
            return
    require(all(i < count for i in ids), "member_not_found")
    src.total = count
    if inspect and a["mode"] == "info":
        yield {"kind": "container", "entries": count, "size": src.size, "expanded": expanded}


def extended(src):
    if src.format in ("rar4", "rar5", "7z"):
        from .native_archive import members

        with members(src) as entries:
            yield from selected(src, entries)
        return
    chunks = decompress(src, src.format)
    prefix = bytearray()
    while len(prefix) < 512:
        part = next(chunks, None)
        if part is None:
            break
        prefix.extend(part)
    stream = Buffered(src, itertools.chain([bytes(prefix)], chunks))
    if (
        src.format == "tar"
        or prefix[257:262] == b"ustar"
        or src.path.name.lower().endswith(
            (".tar.gz", ".tgz", ".tar.zst", ".tzst", ".tar.xz", ".tar.bz2")
        )
    ):
        if src.format != "tar":
            src.format = "tar." + src.format
        with tar_members(src, stream) as entries:
            yield from selected(src, entries)
        return
    a = src.args
    require(a.get("member_id") is None and not a.get("member_ids"), "single_stream")
    if src.name == "archive_inspect":
        yield {"kind": "stream", "size": src.size, "entries": None}
    else:
        require(a.get("scope") != "names", "single_stream")
        yield from consume(src, stream, None, "payload")
