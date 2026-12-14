"""Write side of archive_extract. The decoder only sends names and blocks."""

from __future__ import annotations

import base64
import hashlib
import os
import shutil
import stat
from pathlib import Path

from .inspection import Failure, open_checked, require, revision, safe_path
from .receipts import fingerprint
from .security import is_reparse_point
from .streams import check_member


def rename_directory(handle, destination):
    """Rename exactly the pinned directory, without replacing an existing target."""
    import ctypes as c
    from ctypes import wintypes as w

    name = str(destination).encode("utf-16-le")

    class RenameInfo(c.Structure):
        _fields_ = [
            ("ReplaceIfExists", w.BOOL),
            ("RootDirectory", w.HANDLE),
            ("FileNameLength", w.DWORD),
            ("FileName", c.c_byte * (len(name) + 2)),
        ]

    info = RenameInfo()
    info.FileNameLength = len(name)
    c.memmove(c.addressof(info) + RenameInfo.FileName.offset, name, len(name))
    rename = c.WinDLL("kernel32", use_last_error=True).SetFileInformationByHandle
    rename.argtypes = [w.HANDLE, c.c_int, c.c_void_p, w.DWORD]
    rename.restype = w.BOOL
    if not rename(int(handle), 3, c.byref(info), c.sizeof(info)):  # FileRenameInfo
        error = c.get_last_error()
        if error in (80, 183):
            raise Failure("destination_exists")
        raise c.WinError(error)


class Extraction:
    def __init__(self, settings, args):
        self.cfg = settings
        self.dest = safe_path(settings, args["destination"], True)
        self.source = args["path"]
        self.revision = args["source_revision"]
        self.stage = None
        self.handles = {}
        self.files = {}
        self.created_dirs = {}
        self.out = None
        self.total = 0

    def pin(self, path):
        import win32file as w

        if path in self.handles:
            return
        # Only the stage itself needs DELETE for the final handle-based rename.
        access = 0x80 | (0x10000 if path == self.stage else 0)
        h = w.CreateFile(str(path), access, 3, None, 3, 0x02200000, None)
        self.handles[path] = h
        attributes = w.GetFileInformationByHandle(h)[0]
        require(attributes & 16 and not attributes & 0x400, "unsafe_member")
        require(
            Path(w.GetFinalPathNameByHandle(h, 0).removeprefix("\\\\?\\")) == path, "unsafe_member"
        )

    def start(self):
        require(os.name == "nt", "backend_unavailable")
        for p in reversed(self.dest.parents):
            self.pin(p)
        safe_path(self.cfg, str(self.dest), True)
        stage = self.dest.parent / (
            ".inspection-" + fingerprint(os.path.normcase(str(self.dest)))[:32]
        )
        require(not is_reparse_point(stage) and not stage.exists(), "recovery_required")
        self._create_stage(stage)

    def _create_stage(self, stage):
        stage.mkdir()
        self.stage = stage
        self._remember_directory(stage)

    def _remember_directory(self, directory):
        self.created_dirs[directory] = directory.lstat()
        self.pin(directory)

    def write(self, event):
        opts = self.cfg.inspection
        if "open" in event:
            if self.out:
                self.out.close()
            parts = check_member(event["open"])
            self.cfg.policy.member(event["open"])
            self.cfg.policy.check(self.dest.joinpath(*parts))
            directory = self.stage
            for part in parts[:-1]:
                directory /= part
                if directory not in self.handles:
                    require(len(self.handles) <= opts.entry_count, "entry_limit")
                    directory.mkdir()
                    self._remember_directory(directory)
            path = directory / parts[-1]
            require(len(self.files) < opts.entry_count, "entry_limit")
            self.out = path.open("xb")
            self.digest = hashlib.sha256()
            self.files[path] = (os.fstat(self.out.fileno()), self.digest)
            return
        data = base64.b64decode(event["chunk"], validate=True)
        self.total += len(data)
        require(
            self.total <= opts.extract_bytes
            and self.out.tell() + len(data) <= self.cfg.limits.max_write_bytes,
            "extract_limit",
        )
        require(
            shutil.disk_usage(self.stage).free >= opts.reserve_bytes + len(data), "disk_reserve"
        )
        self.out.write(data)
        self.digest.update(data)

    def verify_stage(self, publish):
        # Never recurse into an unexpected entry, even when removing our own files.
        expected = set(self.created_dirs) | set(self.files)
        expected.remove(self.stage)
        for directory, original in self.created_dirs.items():
            current = directory.lstat()
            require(
                stat.S_ISDIR(current.st_mode) and not is_reparse_point(directory)
                and os.path.samestat(original, current), "recovery_required"
            )
            for child in directory.iterdir():
                require(child in expected, "recovery_required")
                expected.remove(child)
        require(not expected, "recovery_required")
        remaining = self.total
        for path, (original, digest) in self.files.items():
            info = path.lstat()
            require(
                stat.S_ISREG(info.st_mode) and not is_reparse_point(path)
                and info.st_nlink == 1 and os.path.samestat(original, info),
                "recovery_required",
            )
            if publish:
                self.cfg.policy.check(self.dest / path.relative_to(self.stage))
                require(info.st_size <= remaining, "recovery_required")
                with open_checked(path) as stream:
                    require(os.path.samestat(original, os.fstat(stream.fileno())), "recovery_required")
                    check = hashlib.sha256()
                    while block := stream.read(min(65536, remaining + 1)):
                        remaining -= len(block)
                        require(remaining >= 0, "recovery_required")
                        check.update(block)
                    require(check.digest() == digest.digest(), "recovery_required")
        if publish:
            require(remaining == 0, "recovery_required")

    def _close_pin(self, path):
        handle = self.handles.pop(path, None)
        if handle is not None:
            handle.Close()

    def finish(self, publish=False):
        try:
            if self.out:
                self.out.close()
            if self.stage is None:
                return
            self.verify_stage(publish)
            if publish:
                require(self.files, "empty_selection")
                for directory in reversed(self.created_dirs):
                    if directory != self.stage:
                        self._close_pin(directory)
                safe_path(self.cfg, str(self.dest), True)
                source = safe_path(self.cfg, self.source)
                require(revision(source.stat()) == self.revision, "source_changed")
                rename_directory(self.handles[self.stage], self.dest)
            else:
                for path in self.files:
                    path.unlink()
                for directory in reversed(self.created_dirs):
                    self._close_pin(directory)
                    directory.rmdir()
            self.stage = None
        finally:
            # A failed publication is rolled back by Pool while the parents are pinned.
            if not publish or self.stage is None:
                for directory in reversed(list(self.handles)):
                    self._close_pin(directory)
