"""Common budgets and source validation for the inspection tools only."""

from __future__ import annotations

import hashlib
from dataclasses import replace
import json
import os
import stat
import time
from pathlib import Path, PureWindowsPath

from .security import AccessDenied, AccessGuard


class Failure(Exception):
    pass


def require(condition, code="invalid_arguments"):
    if not condition:
        raise Failure(code)


def dumps(obj):
    return json.dumps(obj, ensure_ascii=True, allow_nan=False, separators=(",", ":"))


def error(code, path="", elapsed=0):
    return {
        "status": "error",
        "source": path,
        "format": None,
        "total_items": None,
        "returned_items": 0,
        "truncated": False,
        "next_cursor": None,
        "warnings": [],
        "errors": [{"code": code}],
        "bytes_processed": 0,
        "decoded_bytes": 0,
        "elapsed_ms": elapsed,
        "items": [],
    }


def reserved(name):
    if hasattr(os.path, "isreserved"):
        return os.path.isreserved(name)
    return PureWindowsPath(name).is_reserved()


def safe_path(settings, raw, write=False, *, allow_existing=False):
    require(isinstance(raw, str) and 0 < len(raw) <= 1024, "denied")
    p = Path(raw)
    require(
        p.is_absolute()
        and not raw.startswith(("\\\\", "//"))
        and "%" not in raw
        and "\0" not in raw,
        "denied",
    )
    for part in p.parts[1:]:
        require(
            part not in (".", "..")
            and ":" not in part
            and not part.endswith((" ", "."))
            and not reserved(part),
            "denied",
        )
    guard=AccessGuard(settings)
    if write:
        target = guard.authorize_target(raw, "write").path
        guard.ensure_parent(target)
        require(allow_existing or not target.exists(), "destination_exists")
        return target
    path = guard.authorize_existing(raw, "read").path
    require(stat.S_ISREG(path.stat().st_mode), "denied")
    return path


def revision(s):
    values = (s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns)
    return hashlib.sha256(repr(values).encode()).hexdigest()[:32]


def sidecars(path,policy):
    for suffix in ("-wal", "-shm", "-journal"):
        try:
            companion=Path(str(path)+suffix)
            if policy.blocked(companion):
                raise Failure("wal_snapshot_required")
            companion.lstat()
        except FileNotFoundError:
            continue
        raise Failure("wal_snapshot_required")


def open_checked(path, exclusive=False):
    if os.name != "nt":
        require(not exclusive, "snapshot_lock_unavailable")
        return open(path, "rb", buffering=0)
    import msvcrt

    import pywintypes
    import win32file as w

    share = 1 if exclusive else 7
    try:
        h = w.CreateFile(str(path), 0x80000000, share, None, 3, 0x00200000, None)
    except pywintypes.error as exc:
        raise Failure("busy" if exc.winerror in (32, 33) else "denied") from None
    try:
        actual = w.GetFinalPathNameByHandle(h, 0).removeprefix("\\\\?\\")
        info=w.GetFileInformationByHandle(h)
        require(Path(actual) == path and not info[0]&0x400 and info[7]==1, "denied")
        fd = msvcrt.open_osfhandle(h.Detach(), os.O_RDONLY | os.O_BINARY)
        return os.fdopen(fd, "rb", buffering=0)
    finally:
        if int(h):
            h.Close()


class Source:
    def __init__(self, settings, args):
        self.settings = settings
        self.options = settings.inspection
        self.args = args
        self.name = args["name"]
        if self.name in ("file_hash","file_compare") and self.options.digest_input_bytes:
            self.options=replace(self.options,input_bytes=self.options.digest_input_bytes)
        self.sql = self.name.startswith("sqlite_")
        self.path = safe_path(settings, args["path"])
        if self.sql:
            sidecars(self.path,self.settings.policy)
        self.rev = revision(self.path.stat())
        self.file = open_checked(self.path, self.sql)
        try:
            self.check()
        except Exception:
            self.file.close()
            raise
        self.size = os.fstat(self.file.fileno()).st_size
        self.format = None
        self.total = None
        self.raw_total = self.out_total = 0
        self.reset()

    def check(self):
        require(
            revision(os.fstat(self.file.fileno())) == self.rev
            and revision(self.path.stat()) == self.rev,
            "source_changed",
        )
        if self.sql:
            sidecars(self.path,self.settings.policy)

    def reset(self):
        self.raw = self.out = 0
        self.warnings = []
        self.start = time.monotonic()
        ms = self.options.timeout_ms
        if self.sql:
            ms = min(ms, self.options.sql_ms)
        self.deadline = self.start + ms / 1000

    def warn(self, code, **where):
        if len(self.warnings) < 8:
            self.warnings.append(dict(code=code, **where))

    def tick(self):
        require(time.monotonic() < self.deadline, "timeout")

    def read(self, n=-1):
        self.tick()
        if n < 0:
            n = max(0, self.size - self.tell())
        require(
            min(n, max(0, self.size - self.tell())) <= self.options.input_bytes - self.raw,
            "input_limit",
        )
        data = self.file.read(min(n, max(0, self.size - self.tell())))
        self.raw += len(data)
        self.raw_total += len(data)
        return data

    def decoded(self, n):
        self.out += n
        self.out_total += n
        require(self.out <= self.options.decoded_bytes, "decoded_limit")
        require(
            self.out_total <= max(65536, self.raw_total * self.options.ratio), "expansion_limit"
        )

    def tell(self):
        return self.file.tell()

    def seekable(self):
        return True

    def seek(self, pos, whence=0):
        return self.file.seek(pos, whence)

    def near_limit(self):
        return (
            self.raw + 65536 >= self.options.input_bytes
            or self.out + 65536 >= self.options.decoded_bytes
            or time.monotonic() + 0.05 >= self.deadline
        )


def failure_code(exc):
    if isinstance(exc, Failure):
        return str(exc)
    if isinstance(exc, (AccessDenied, PermissionError)):
        return "denied"
    if isinstance(exc, FileNotFoundError):
        return "not_found"
    if isinstance(exc, (MemoryError, RecursionError)):
        return "resource_limit"
    if isinstance(exc, (ImportError, ModuleNotFoundError)):
        return "backend_unavailable"
    if isinstance(exc, UnicodeError):
        return "invalid_encoding"
    if isinstance(exc, (ValueError, KeyError, TypeError, OverflowError)):
        return "invalid_arguments"
    if isinstance(exc, OSError):
        return "io_error"
    return "internal_error"
