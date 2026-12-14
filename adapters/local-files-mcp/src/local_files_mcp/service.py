from __future__ import annotations

import fnmatch
import stat
from contextlib import contextmanager
import os
import shutil
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from . import __version__
from .audit import AuditLogger
from .config import Settings
from .security import AccessDenied, AccessGuard, is_reparse_point, pinned
from .inspection import Failure, open_checked


# Constant for every request. It must not signal whether anything was hidden.
_SCOPE = "authorized_visible_only"


class LocalFilesService:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.guard = AccessGuard(settings)
        self.audit = AuditLogger(settings.audit_log)

    @staticmethod
    def _iso_mtime(timestamp: float) -> str:
        return datetime.fromtimestamp(timestamp, timezone.utc).isoformat()

    @staticmethod
    def _size_utf8(text: str) -> int:
        return len(text.encode("utf-8"))

    def _bounded_results(self, requested: int | None) -> int:
        if requested is None:
            return self.settings.limits.max_results
        if requested <= 0:
            raise ValueError("max_results must be positive")
        return min(requested, self.settings.limits.max_results)

    def _entry_dict(self, path: Path) -> dict[str, Any]:
        info = path.lstat()
        reparse = is_reparse_point(path)
        if reparse:
            kind = "reparse"
        elif path.is_dir():
            kind = "directory"
        elif path.is_file():
            kind = "file"
        else:
            kind = "other"
        return {
            "path": str(path),
            "name": path.name,
            "type": kind,
            "size": info.st_size if kind == "file" else None,
            "mtime_utc": self._iso_mtime(info.st_mtime),
            "reparse_point": reparse,
        }

    def _walk_safe(self, root: Path, max_depth: int) -> Iterator[tuple[Path, int]]:
        stack: list[tuple[Path, int]] = [(root, 0)]
        while stack:
            directory, depth = stack.pop()
            try:
                if not self.guard.visible(directory):
                    continue
                with pinned(directory):
                    entries = sorted(directory.iterdir(), key=lambda item: item.name.casefold())
            except OSError:
                continue
            child_dirs: list[Path] = []
            for entry in entries:
                if not self.guard.visible(entry):
                    continue
                yield entry, depth + 1
                if depth < max_depth and entry.is_dir() and not is_reparse_point(entry):
                    child_dirs.append(entry)
            for child in reversed(child_dirs):
                stack.append((child, depth + 1))

    def _preflight(self,root,permission,destination=None):
        """Mutations need a complete, unfiltered traversal before the first change."""
        check = self.guard.authorize_existing
        pending=[root]
        manifest=[]
        if destination and (root in destination.parents or destination == root):
            raise AccessDenied()
        if permission=="delete":
            self.guard.assert_not_root(root)
            if any(rule.is_relative_to(root) for rule in self.settings.policy.paths):
                raise AccessDenied()
        while pending:
            current=pending.pop()
            check(str(current),permission)
            if destination is not None:
                check(str(current),"read")
                mapped=destination/current.relative_to(root)
                self.guard.authorize_target(str(mapped),"write")
            else:
                mapped=None
            info=current.lstat()
            directory=stat.S_ISDIR(info.st_mode)
            manifest.append((current,mapped,directory,info))
            if directory:
                with pinned(current):
                    for child in current.iterdir():
                        if len(pending)+len(manifest)>=self.settings.limits.max_tree_entries:
                            raise AccessDenied()
                        pending.append(child)
        return manifest

    def _make_directories(self,target):
        missing=[]
        while not target.exists():
            missing.append(target)
            target=target.parent
        for child in reversed(missing):
            with pinned(child.parent):
                self.guard.authorize_target(str(child),"write")
                child.mkdir()
                self.guard.authorize_existing(str(child),"write")

    def _read_utf8(self,path,limit):
        try:
            with open_checked(path) as handle:
                data=handle.read(limit+1)
        except Failure as exc:
            raise AccessDenied() from exc
        if len(data)>limit:
            raise ValueError("read limit exceeded")
        return data.decode("utf-8").replace("\r\n","\n").replace("\r","\n")

    @contextmanager
    def _new_file(self,path,overwrite):
        """Publish staged bytes in the verified parent without following a replaced leaf."""
        with pinned(path.parent):
            self.guard.authorize_target(str(path),"write")
            fd,name=tempfile.mkstemp(prefix=".inspection-write-",dir=path.parent)
            temp=Path(name)
            try:
                with os.fdopen(fd,"wb") as stream:
                    yield stream
                    stream.flush()
                    os.fsync(stream.fileno())
                    info=os.fstat(stream.fileno())
                self.guard.authorize_target(str(path),"write")
                if not os.path.samestat(info,temp.lstat()) or temp.lstat().st_nlink!=1:
                    raise AccessDenied()
                if overwrite:
                    os.replace(temp,path)
                elif os.name=="nt":
                    temp.rename(path)
                else:
                    os.link(temp,path)
                    temp.unlink()
            finally:
                temp.unlink(missing_ok=True)

    def _copy_file(self,src,dst,overwrite=False):
        self.guard.policy.check(src)
        info=src.stat()
        try:
            with open_checked(src) as inp,self._new_file(dst,overwrite) as out:
                shutil.copyfileobj(inp,out,length=65536)
                if os.name=="nt":
                    import msvcrt
                    import win32file
                    with_timestamp=win32file.GetFileTime(msvcrt.get_osfhandle(inp.fileno()))
                    win32file.SetFileTime(msvcrt.get_osfhandle(out.fileno()),None,*with_timestamp[1:])
                elif os.utime in os.supports_fd:
                    os.utime(out.fileno(),ns=(info.st_atime_ns,info.st_mtime_ns))
        except Failure as exc:
            raise AccessDenied() from exc

    def _ensure_parent_for_target(self, target: Path, create_parents: bool) -> None:
        parent = target.parent
        if not parent.exists():
            if not create_parents:
                raise FileNotFoundError(f"parent directory does not exist: {parent}")
            # The unresolved target was already allowlist-checked. Create parents,
            # then strictly re-check the final parent so a junction cannot redirect it.
            self._make_directories(parent)
        authorized_parent = self.guard.ensure_parent(target, "write")
        if not authorized_parent.path.is_dir():
            raise NotADirectoryError(str(authorized_parent.path))

    def _atomic_write(self, path: Path, text: str,overwrite=True) -> None:
        data = text.encode("utf-8")
        if len(data) > self.settings.limits.max_write_bytes:
            raise ValueError(
                f"write exceeds max_write_bytes={self.settings.limits.max_write_bytes}"
            )
        with self._new_file(path,overwrite) as stream:
            stream.write(data)

    @staticmethod
    def _backup_name(path: Path) -> Path:
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        return path.with_name(f"{path.name}.bak-{stamp}")

    def _audit_error(self, operation: str, paths: list[str], exc: Exception) -> None:
        try:
            self.audit.write(
                operation,
                status="error",
                paths=[],
                details={"error": type(exc).__name__},
            )
        except OSError:
            pass

    def server_info(self) -> dict[str, Any]:
        self.guard.current()
        return {
            "name": "Constantine Local Files MCP",
            "version": __version__,
            "config_path": "[protected]",
            "audit_log": "[protected]",
            "capabilities": [
                "read",
                "search",
                "create",
                "write",
                "edit",
                "append",
                "copy",
                "move",
                "delete",
                "file_inspection",
                "archive_inspection",
                "archive_extract",
                "sqlite_readonly",
                "structured_data",
            ],
            "scope": _SCOPE,
            "shell_execution": False,
        }

    def roots(self) -> dict[str, Any]:
        self.guard.current()
        return {
            "scope": _SCOPE,
            "roots": [
                {"path": str(rule.path), "permissions": sorted(rule.permissions)}
                for rule in self.settings.allowed_roots if not self.guard.policy.blocked(rule.path)
            ]
        }

    def exists(self, path: str) -> dict[str, Any]:
        target = self.guard.authorize_target(path, "read").path
        return {"path": str(target), "exists": target.exists()}

    def stat(self, path: str) -> dict[str, Any]:
        target = self.guard.authorize_existing(path, "read").path
        result = self._entry_dict(target)
        result["canonical_path"] = str(target)
        return result

    def list_directory(
        self,
        path: str,
        *,
        recursive: bool = False,
        max_depth: int = 2,
        pattern: str = "*",
    ) -> dict[str, Any]:
        directory = self.guard.authorize_existing(path, "read").path
        if not directory.is_dir():
            raise NotADirectoryError(str(directory))
        if max_depth < 0 or max_depth > 32:
            raise ValueError("max_depth must be between 0 and 32")
        if not pattern:
            pattern = "*"

        entries: list[dict[str, Any]] = []
        limit = self.settings.limits.max_tree_entries
        if recursive:
            iterator = self._walk_safe(directory, max_depth=max_depth)
        else:
            iterator = ((entry, 1) for entry in sorted(directory.iterdir(), key=lambda p: p.name.casefold()))

        truncated = False
        for entry, depth in iterator:
            if not self.guard.visible(entry) or not fnmatch.fnmatch(entry.name, pattern):
                continue
            item = self._entry_dict(entry)
            item["depth"] = depth
            entries.append(item)
            if len(entries) >= limit:
                truncated = True
                break

        self.guard.current()
        return {
            "path": str(directory),
            "recursive": recursive,
            "pattern": pattern,
            "scope": _SCOPE,
            "entries": entries,
            "truncated": truncated,
            "limit": limit,
        }

    def read_text(
        self,
        path: str,
        *,
        start_line: int = 1,
        end_line: int | None = None,
    ) -> dict[str, Any]:
        target = self.guard.authorize_existing(path, "read").path
        if not target.is_file():
            raise IsADirectoryError(str(target))
        size = target.stat().st_size
        if size > self.settings.limits.max_read_bytes:
            raise ValueError(
                f"file is {size} bytes; max_read_bytes={self.settings.limits.max_read_bytes}"
            )
        if start_line < 1:
            raise ValueError("start_line must be >= 1")
        if end_line is not None and end_line < start_line:
            raise ValueError("end_line must be >= start_line")

        try:
            text = self._read_utf8(target,self.settings.limits.max_read_bytes)
        except UnicodeDecodeError as exc:
            raise ValueError("files_read_text reads UTF-8 text files only") from exc

        lines = text.splitlines(keepends=True)
        start_index = start_line - 1
        end_index = end_line if end_line is not None else len(lines)
        selected = "".join(lines[start_index:end_index])
        actual_end = min(end_index, len(lines))
        return {
            "path": str(target),
            "start_line": start_line,
            "end_line": actual_end,
            "total_lines": len(lines),
            "size_bytes": size,
            "content": selected,
        }

    def search_names(
        self, root: str, query: str, *, max_results: int | None = None
    ) -> dict[str, Any]:
        directory = self.guard.authorize_existing(root, "read").path
        if not directory.is_dir():
            raise NotADirectoryError(str(directory))
        if not query:
            raise ValueError("query must not be empty")
        limit = self._bounded_results(max_results)
        needle = query.casefold()
        results: list[dict[str, Any]] = []
        for entry, _ in self._walk_safe(directory, max_depth=32):
            if needle in entry.name.casefold():
                results.append(self._entry_dict(entry))
                if len(results) >= limit:
                    break
        self.guard.current()
        return {
            "root": str(directory), "query": query, "results": results, "limit": limit,
            "scope": _SCOPE, "limit_reached": len(results) >= limit,
        }

    def search_text(
        self,
        root: str,
        query: str,
        *,
        file_glob: str = "*",
        case_sensitive: bool = False,
        max_results: int | None = None,
    ) -> dict[str, Any]:
        directory = self.guard.authorize_existing(root, "read").path
        if not directory.is_dir():
            raise NotADirectoryError(str(directory))
        if not query:
            raise ValueError("query must not be empty")
        limit = self._bounded_results(max_results)
        needle = query if case_sensitive else query.casefold()
        results: list[dict[str, Any]] = []
        skipped_large = 0
        skipped_binary = 0

        for entry, _ in self._walk_safe(directory, max_depth=32):
            if len(results) >= limit:
                break
            if is_reparse_point(entry) or not entry.is_file():
                continue
            if not fnmatch.fnmatch(entry.name, file_glob):
                continue
            try:
                size = entry.stat().st_size
            except OSError:
                continue
            if size > self.settings.limits.max_search_file_bytes:
                skipped_large += 1
                continue
            try:
                text = self._read_utf8(entry,self.settings.limits.max_search_file_bytes)
            except (ValueError, OSError):
                skipped_binary += 1
                continue
            for line_number, line in enumerate(text.splitlines(), start=1):
                haystack = line if case_sensitive else line.casefold()
                if needle in haystack:
                    results.append(
                        {
                            "path": str(entry),
                            "line": line_number,
                            "text": line[:500],
                        }
                    )
                    if len(results) >= limit:
                        break

        self.guard.current()
        return {
            "root": str(directory),
            "query": query,
            "scope": _SCOPE,
            "limit_reached": len(results) >= limit,
            "file_glob": file_glob,
            "results": results,
            "limit": limit,
            "skipped_large_files": skipped_large,
            "skipped_non_utf8_files": skipped_binary,
        }

    def create_directory(
        self, path: str, *, parents: bool = True, exist_ok: bool = False
    ) -> dict[str, Any]:
        operation = "create_directory"
        try:
            target = self.guard.authorize_target(path, "write").path
            if target.exists():
                if exist_ok and target.is_dir():
                    return {"path": str(target), "created": False}
                raise FileExistsError(str(target))
            if parents:
                self._make_directories(target)
            else:
                self.guard.ensure_parent(target, "write")
                with pinned(target.parent):
                    target.mkdir()
            canonical = target.resolve(strict=True)
            self.guard.authorize_existing(str(canonical), "write")
            self.audit.write(operation, status="ok", paths=[str(canonical)])
            return {"path": str(canonical), "created": True}
        except Exception as exc:
            self._audit_error(operation, [path], exc)
            raise

    def write_text(
        self,
        path: str,
        content: str,
        *,
        overwrite: bool = False,
        create_parents: bool = False,
        backup: bool = False,
    ) -> dict[str, Any]:
        operation = "write_text"
        backup_path: Path | None = None
        try:
            target = self.guard.authorize_target(path, "write").path
            existed = target.exists()
            if existed and target.is_dir():
                raise IsADirectoryError(str(target))
            if existed and not overwrite:
                raise FileExistsError(f"target exists; set overwrite=true: {target}")
            self._ensure_parent_for_target(target, create_parents)
            if existed:
                target = self.guard.authorize_existing(str(target), "write").path
            if backup and existed:
                backup_path = self._backup_name(target)
                self._copy_file(target,backup_path)
            self._atomic_write(target, content,overwrite)
            target = self.guard.authorize_existing(str(target), "write").path
            details = {
                "bytes": self._size_utf8(content),
                "overwrote": existed,
                "backup": str(backup_path) if backup_path else None,
            }
            self.audit.write(operation, status="ok", paths=[str(target)], details=details)
            return {"path": str(target), **details}
        except Exception as exc:
            self._audit_error(operation, [path], exc)
            raise

    def edit_text(
        self,
        path: str,
        old_text: str,
        new_text: str,
        *,
        expected_replacements: int = 1,
        backup: bool = True,
    ) -> dict[str, Any]:
        operation = "edit_text"
        try:
            if old_text == "":
                raise ValueError("old_text must not be empty")
            if expected_replacements <= 0:
                raise ValueError("expected_replacements must be positive")
            target = self.guard.authorize_existing(path, "write").path
            if not target.is_file():
                raise IsADirectoryError(str(target))
            if target.stat().st_size > self.settings.limits.max_read_bytes:
                raise ValueError("file exceeds max_read_bytes for text editing")
            try:
                current = self._read_utf8(target,self.settings.limits.max_read_bytes)
            except UnicodeDecodeError as exc:
                raise ValueError("files_edit_text edits UTF-8 text files only") from exc
            count = current.count(old_text)
            if count != expected_replacements:
                raise ValueError(
                    f"replacement precondition failed: expected {expected_replacements}, found {count}"
                )
            updated = current.replace(old_text, new_text, expected_replacements)
            backup_path: Path | None = None
            if backup:
                backup_path = self._backup_name(target)
                self._copy_file(target,backup_path)
            self._atomic_write(target, updated)
            details = {
                "replacements": expected_replacements,
                "bytes": self._size_utf8(updated),
                "backup": str(backup_path) if backup_path else None,
            }
            self.audit.write(operation, status="ok", paths=[str(target)], details=details)
            return {"path": str(target), **details}
        except Exception as exc:
            self._audit_error(operation, [path], exc)
            raise

    def append_text(self, path: str, content: str) -> dict[str, Any]:
        operation = "append_text"
        try:
            target = self.guard.authorize_existing(path, "write").path
            if not target.is_file():
                raise IsADirectoryError(str(target))
            existing_size = target.stat().st_size
            append_size = self._size_utf8(content)
            if existing_size + append_size > self.settings.limits.max_write_bytes:
                raise ValueError("result would exceed max_write_bytes")
            with pinned(target.parent):
                self.guard.authorize_existing(str(target),"write")
                info=target.lstat()
                fd=os.open(target,os.O_APPEND|os.O_WRONLY|getattr(os,"O_BINARY",0))
                with os.fdopen(fd,"ab") as handle:
                    actual=os.fstat(fd)
                    if actual.st_nlink!=1 or not os.path.samestat(actual,info):
                        raise AccessDenied()
                    if actual.st_size+append_size>self.settings.limits.max_write_bytes:
                        raise ValueError("result would exceed max_write_bytes")
                    handle.write(content.encode("utf8"))
                    handle.flush()
                    os.fsync(fd)
            self.audit.write(
                operation,
                status="ok",
                paths=[str(target)],
                details={"appended_bytes": append_size},
            )
            return {"path": str(target), "appended_bytes": append_size}
        except Exception as exc:
            self._audit_error(operation, [path], exc)
            raise

    def copy(self, source: str, destination: str, *, overwrite: bool = False) -> dict[str, Any]:
        operation = "copy"
        try:
            src = self.guard.authorize_existing(source, "read").path
            dst = self.guard.authorize_target(destination, "write").path
            if dst.exists():
                if src.is_dir():
                    raise FileExistsError("directory destination must not already exist")
                if not overwrite:
                    raise FileExistsError(f"destination exists; set overwrite=true: {dst}")
            self._ensure_parent_for_target(dst, create_parents=False)
            manifest=self._preflight(src,"read",dst)
            for original,mapped,directory,info in manifest:
                with pinned(original.parent,mapped.parent):
                    self.guard.authorize_existing(str(original),"read")
                    self.guard.authorize_target(str(mapped),"write")
                    if not os.path.samestat(info,original.lstat()):
                        raise AccessDenied()
                    if directory:
                        mapped.mkdir()
                    else:
                        self._copy_file(original,mapped,overwrite and original==src)
            canonical_dst = self.guard.authorize_existing(str(dst), "write").path
            self.audit.write(operation, status="ok", paths=[str(src), str(canonical_dst)])
            return {"source": str(src), "destination": str(canonical_dst)}
        except Exception as exc:
            self._audit_error(operation, [source, destination], exc)
            raise

    def move(self, source: str, destination: str, *, overwrite: bool = False) -> dict[str, Any]:
        operation = "move"
        try:
            src_read = self.guard.authorize_existing(source, "read").path
            src_delete = self.guard.authorize_existing(str(src_read), "delete").path
            self.guard.assert_not_root(src_delete)
            dst = self.guard.authorize_target(destination, "write").path
            if dst.exists():
                if src_delete.is_dir() or dst.is_dir():
                    raise FileExistsError("directory overwrite is not supported")
                if not overwrite:
                    raise FileExistsError(f"destination exists; set overwrite=true: {dst}")
            self._ensure_parent_for_target(dst, create_parents=False)
            with pinned(src_delete.parent,dst.parent):
                manifest=self._preflight(src_delete,"delete",dst)
                if src_delete.stat().st_dev!=dst.parent.stat().st_dev:
                    self.copy(str(src_delete),str(dst),overwrite=overwrite)
                    self._remove_manifest(manifest)
                elif overwrite:
                    os.replace(src_delete,dst)
                else:
                    os.rename(src_delete,dst)
            canonical_dst = self.guard.authorize_existing(str(dst), "write").path
            self.audit.write(operation, status="ok", paths=[str(src_delete), str(canonical_dst)])
            return {"source": str(src_delete), "destination": str(canonical_dst)}
        except Exception as exc:
            self._audit_error(operation, [source, destination], exc)
            raise

    def _remove_manifest(self,manifest):
        for path,_,directory,info in reversed(manifest):
            with pinned(path.parent):
                self.guard.authorize_existing(str(path),"delete")
                if not os.path.samestat(info,path.lstat()):
                    raise AccessDenied()
                if directory:
                    path.rmdir()
                else:
                    path.unlink()

    def delete(self, path: str, *, recursive: bool = False) -> dict[str, Any]:
        operation = "delete"
        try:
            target = self.guard.authorize_existing(path, "delete").path
            self.guard.assert_not_root(target)
            if target.is_dir() and not recursive:
                with pinned(target.parent):
                    target.rmdir()
            else:
                self._remove_manifest(self._preflight(target,"delete"))
            self.audit.write(
                operation,
                status="ok",
                paths=[str(target)],
                details={"recursive": recursive},
            )
            return {"path": str(target), "deleted": True, "recursive": recursive}
        except Exception as exc:
            self._audit_error(operation, [path], exc)
            raise
