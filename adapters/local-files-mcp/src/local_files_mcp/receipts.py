"""Write-only operation receipts beside the trusted audit log. No source content."""

from __future__ import annotations

import errno
import hashlib
import json
import os
from contextlib import contextmanager

from .inspection import Failure, dumps, require, revision, safe_path
from .security import check_components, internal_file, is_reparse_point


def fingerprint(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def identity(path):
    st = path.stat()
    return [st.st_dev, st.st_ino, getattr(st, "st_birthtime_ns", None)]


@contextmanager
def _capacity_lock(folder):
    # All writers use the same persistent inode. Closing it releases the lock,
    # including on process exit. Never unlink the lock file between requests.
    with internal_file(folder / ".capacity.lock", "a+b") as lock:
        lock.seek(0)
        try:
            if os.name == "nt":
                import msvcrt

                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            if exc.errno in (errno.EACCES, errno.EAGAIN, errno.EDEADLK):
                raise Failure("busy") from None
            raise
        yield


class Receipt:
    """Reserve a key before staging and fsync the stage identity BEFORE the atomic rename.

    After a crash the destination's directory identity distinguishes an already
    published result from an incomplete operation. Never retry an uncertain write.
    """

    def __init__(self, settings, request_id, args):
        folder = settings.audit_log.parent / "local-files-extract-receipts"
        require(not is_reparse_point(folder), "denied")
        check_components(folder)
        self.settings = settings
        self.folder = folder
        self.path = folder / (fingerprint(request_id) + ".json")
        self.dest = safe_path(settings, args["destination"], True, allow_existing=True)
        self.signature = fingerprint(
            dumps(
                {
                    k: args.get(k)
                    for k in ("path", "source_revision", "destination", "member_ids", "all")
                } | {"policy":settings.policy.version, "configuration":settings.config_digest}
            )
        )
        self.claimed = False

    def replay(self, source, rev):
        require(not is_reparse_point(self.path), "denied")
        if not self.path.exists():
            return None
        try:
            with internal_file(self.path,"rb") as f:
                raw = f.read(4097)
            require(len(raw) <= 4096, "recovery_required")
            saved = json.loads(raw)
        except (ValueError, OSError) as exc:
            raise Failure("recovery_required") from exc
        require(
            isinstance(saved, dict) and saved.get("signature") == self.signature, "request_conflict"
        )
        require(
            self.dest.is_dir() and saved.get("directory") == identity(self.dest),
            "recovery_required",
        )
        safe_path(self.settings, str(self.dest), True, allow_existing=True)
        count = saved.get("files")
        require(type(count) is int and 0 < count <= self.settings.inspection.entry_count, "recovery_required")
        require(saved.get("format") in (
            "zip", "rar4", "rar5", "7z", "tar", "gz", "bz2", "xz", "zst",
            "tar.gz", "tar.bz2", "tar.xz", "tar.zst",
        ), "recovery_required")
        require(revision(safe_path(self.settings, str(source)).stat()) == rev, "source_changed")
        return {
            "source": str(source),
            "source_revision": rev,
            "format": saved.get("format"),
            "status": "ok",
            "replayed": True,
            "published": True,
            "total_items": count,
            "returned_items": count,
            "bytes_processed": 0,
            "decoded_bytes": 0,
            "elapsed_ms": 0,
            "warnings": [],
            "errors": [],
            "truncated": False,
            "next_cursor": None,
        }

    def reserve(self):
        self.folder.mkdir(exist_ok=True)
        require(not is_reparse_point(self.folder), "denied")
        # Serialize just the quota check and reservation, never the extraction.
        with _capacity_lock(self.folder):
            with os.scandir(self.folder) as entries:
                count = 0
                for entry in entries:
                    if entry.name != ".capacity.lock":
                        count += 1
                        require(count < 4096, "receipt_capacity")
            try:
                with internal_file(self.path, "xb") as f:
                    self.claimed = True
                    self.reservation = os.fstat(f.fileno())
                    f.write(dumps({"signature": self.signature}).encode())
                    f.flush()
                    os.fsync(f.fileno())
            except FileExistsError as exc:
                raise Failure("request_in_progress") from exc

    @contextmanager
    def prepare(self, target, fmt):
        """Keep the original reservation open across the publication boundary."""
        value = {
            "signature": self.signature,
            "directory": identity(target.stage),
            "files": len(target.files),
            "format": fmt,
        }
        require(not is_reparse_point(self.path), "denied")
        with internal_file(self.path,"r+b") as f:
            require(os.path.samestat(self.reservation, os.fstat(f.fileno())), "recovery_required")
            require(
                f.read(4097) == dumps({"signature": self.signature}).encode(), "recovery_required"
            )
            f.seek(0)
            f.write(dumps(value).encode())
            f.truncate()
            f.flush()
            os.fsync(f.fileno())
            yield

    def abort(self):
        if self.claimed and not self.dest.exists():
            check_components(self.path)
            require(os.path.samestat(self.reservation,self.path.lstat()),"recovery_required")
            self.path.unlink()
