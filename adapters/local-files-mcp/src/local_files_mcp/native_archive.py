"""Win64 libarchive reader. No DLL search path, archive path, filter program or native writer."""

from __future__ import annotations

import ctypes as c
from contextlib import contextmanager

from .inspection import Failure, require

P = c.c_void_p
I = c.c_int
L = c.c_int64
READ = c.CFUNCTYPE(c.c_ssize_t, P, P, c.POINTER(P))
SEEK = c.CFUNCTYPE(L, P, P, L, I)


def library():
    try:
        # GetSystemDirectoryW is independent of the current folder and environment.
        folder = c.create_unicode_buffer(32768)
        require(
            0 < c.windll.kernel32.GetSystemDirectoryW(folder, len(folder)) < len(folder),
            "backend_unavailable",
        )
        lib = c.CDLL(folder.value + "\\archiveint.dll", winmode=0x800)
        signatures = {
            "read_new": (P,),
            "read_free": (I, P),
            "read_support_filter_none": (I, P),
            "read_support_format_7zip": (I, P),
            "read_support_format_rar": (I, P),
            "read_support_format_rar5": (I, P),
            "read_set_seek_callback": (I, P, SEEK),
            "read_open2": (I, P, P, P, READ, P, P),
            "read_next_header": (I, P, c.POINTER(P)),
            "read_data": (c.c_ssize_t, P, P, c.c_size_t),
            "entry_filetype": (c.c_uint, P),
            "entry_size": (L, P),
            "entry_pathname_utf8": (c.c_char_p, P),
            "entry_pathname_w": (c.c_wchar_p, P),
            "entry_symlink": (P, P),
            "entry_hardlink": (P, P),
            "entry_sparse_count": (I, P),
            "entry_is_encrypted": (I, P),
            "version_number": (I,),
            "error_string": (c.c_char_p, P),
        }
        for name, (result, *args) in signatures.items():
            f = getattr(lib, "archive_" + name)
            f.argtypes = args
            f.restype = result
        require(lib.archive_version_number() >= 3008008, "backend_unavailable")
        return lib
    except (AttributeError, OSError) as exc:
        raise Failure("backend_unavailable") from exc


class Reader:
    def __init__(self, src):
        self.src = src
        self.lib = library()
        self.a = self.lib.archive_read_new()
        require(self.a, "resource_limit")
        self.block = c.create_string_buffer(32768)
        self.failure = None
        self.read_cb = READ(self.get_block)
        self.seek_cb = SEEK(self.seek)

    def get_block(self, archive, client, out):
        try:
            data = self.src.read(len(self.block))
            c.memmove(self.block, data, len(data))
            out[0] = c.addressof(self.block)
            return len(data)
        except Exception as exc:  # noqa: BLE001 - never cross a native callback with an exception
            self.failure = exc
            return -1

    def seek(self, archive, client, offset, whence):
        try:
            self.src.tick()
            require(whence in (0, 1, 2), "corrupt")
            pos = self.src.seek(offset, whence)
            require(0 <= pos <= self.src.size, "corrupt")
            return pos
        except Exception as exc:  # noqa: BLE001
            self.failure = exc
            return -30

    def check(self, code):
        if self.failure:
            raise self.failure
        if code < 0:
            text = (self.lib.archive_error_string(self.a) or b"").lower()
            if b"encrypt" in text or b"passphrase" in text:
                raise Failure("encrypted")
            if b"volume" in text or b"split" in text:
                raise Failure("unsupported_multivolume")
            if b"support" in text or b"method" in text:
                raise Failure("unsupported_codec")
            raise Failure("corrupt")
        return code

    def start(self):
        lib = self.lib
        self.check(lib.archive_read_support_filter_none(self.a))
        codec = {"7z": "7zip", "rar4": "rar", "rar5": "rar5"}[self.src.format]
        self.check(getattr(lib, "archive_read_support_format_" + codec)(self.a))
        self.check(lib.archive_read_set_seek_callback(self.a, self.seek_cb))
        self.check(lib.archive_read_open2(self.a, None, None, self.read_cb, None, None))

    def read(self, n):
        data = c.create_string_buffer(n)
        size = self.check(self.lib.archive_read_data(self.a, data, n))
        return data.raw[:size]

    def entries(self):
        lib = self.lib
        entry = P()
        while True:
            status = self.check(lib.archive_read_next_header(self.a, c.byref(entry)))
            if status == 1:
                return
            require(status == 0 and entry.value, "corrupt")
            require(not lib.archive_entry_is_encrypted(entry), "encrypted")
            kind = lib.archive_entry_filetype(entry)
            require(
                kind in (0o100000, 0o040000)
                and not lib.archive_entry_symlink(entry)
                and not lib.archive_entry_hardlink(entry)
                and not lib.archive_entry_sparse_count(entry),
                "unsafe_member",
            )
            raw = lib.archive_entry_pathname_utf8(entry)
            name = raw.decode("utf8") if raw else lib.archive_entry_pathname_w(entry)
            require(name and len(name) <= 1024, "unsafe_member")
            size = lib.archive_entry_size(entry)
            require(size >= 0, "corrupt")
            yield name, size, kind == 0o040000, self


@contextmanager
def members(src):
    reader = Reader(src)
    try:
        reader.start()
        yield reader.entries()
    finally:
        reader.lib.archive_read_free(reader.a)
        reader.read_cb = reader.seek_cb = None
