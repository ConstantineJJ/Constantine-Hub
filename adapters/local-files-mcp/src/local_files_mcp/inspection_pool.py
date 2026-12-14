"""Per-stdio-process inspection state. Only the most recent response is replayable."""

from __future__ import annotations

import asyncio
import atexit
import errno
import hashlib
import json
import os
import secrets
import subprocess
import sys
import threading
import time
from collections import deque
from dataclasses import dataclass
from pathlib import Path

from .policy import AccessDenied, check_config
from .inspection import (
    Failure,
    dumps,
    error,
    failure_code,
    require,
    revision,
    safe_path,
    sidecars,
)


def job_object(opts):
    import win32job as j

    handle = j.CreateJobObject(None, "")
    info = j.QueryInformationJobObject(handle, j.JobObjectExtendedLimitInformation)
    basic = info["BasicLimitInformation"]
    basic["LimitFlags"] = (
        j.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        | j.JOB_OBJECT_LIMIT_PROCESS_MEMORY
        | j.JOB_OBJECT_LIMIT_JOB_MEMORY
        | j.JOB_OBJECT_LIMIT_ACTIVE_PROCESS
    )
    basic["ActiveProcessLimit"] = opts.workers
    info["ProcessMemoryLimit"] = opts.process_mib << 20
    info["JobMemoryLimit"] = opts.total_mib << 20
    j.SetInformationJobObject(handle, j.JobObjectExtendedLimitInformation, info)
    return handle


@dataclass(eq=False)
class Session:
    signature: str
    revision: str
    started: float
    ttl: int
    request_id: str | None
    proc: subprocess.Popen | None = None
    token: str | None = None
    previous: str | None = None
    last: dict | None = None
    other_revision: str | None = None
    busy: bool = True
    expires: float = 0


class Pool:
    def __init__(self, service):
        self.service = service
        self.settings = service.settings
        self.opts = self.settings.inspection
        self.lock = threading.RLock()
        self.sessions = []
        self.history = deque()
        self.reserved_ms = 0
        self.job = None
        self.stop = threading.Event()
        self.thread = None

    def close(self):
        self.stop.set()
        atexit.unregister(self.close)
        with self.lock:
            for s in list(self.sessions):
                self.drop(s)
            if self.job:
                self.job.Close()
                self.job = None

    def drop(self, s):
        if s in self.sessions:
            self.sessions.remove(s)
        if s.proc:
            proc, s.proc = s.proc, None
            if proc.poll() is None:
                proc.kill()
            proc.wait(timeout=2)
            try:
                proc.stdin.close()
            except BrokenPipeError:
                pass
            except OSError as exc:
                # After wait(), Windows may report EINVAL when close retries a buffered write.
                if sys.platform != "win32" or exc.errno != errno.EINVAL:
                    raise
            finally:
                proc.stdout.close()

    def check_policy(self):
        try:
            check_config(self.settings)
        except AccessDenied:
            with self.lock:
                for session in list(self.sessions):
                    self.drop(session)
            raise

    def expire(self):
        now = time.monotonic()
        for s in list(self.sessions):
            if not s.busy and now >= s.expires:
                self.drop(s)

    def reap(self):
        while not self.stop.wait(0.5):
            with self.lock:
                try:
                    self.check_policy()
                except AccessDenied:
                    continue
                self.expire()

    def launch(self, s):
        require(os.name == "nt", "backend_unavailable")
        import win32job

        if not self.job:
            self.job = job_object(self.opts)
        if not self.thread:
            self.thread = threading.Thread(target=self.reap, daemon=True)
            self.thread.start()
            atexit.register(self.close)
        package = str(Path(__file__).resolve().parents[1])
        site = str(Path(sys.prefix) / "Lib" / "site-packages")
        code = (
            "import sys,site;site.addsitedir(sys.argv[2]);sys.path.insert(0,sys.argv[1]);"
            "from local_files_mcp.inspection_worker import main;main()"
        )
        proc = subprocess.Popen(
            [sys._base_executable, "-I", "-S", "-B", "-c", code, package, site],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        s.proc = proc
        win32job.AssignProcessToJobObject(self.job, int(proc._handle))

    def reserve(self, timeout):
        now = time.monotonic()
        while self.history and now - self.history[0][0] >= 60:
            self.history.popleft()
        used = sum(ms for _, ms in self.history)
        require(
            used + self.reserved_ms + timeout <= self.opts.active_ms_per_minute, "time_capacity"
        )
        self.reserved_ms += timeout

    def acquire(self, args, cursor, request_id, cancel, rev, timeout):
        now = time.monotonic()
        sig = hashlib.sha256(
            dumps({k: v for k, v in args.items() if k != "_other_revision"}).encode()
        ).hexdigest()
        self.expire()
        if cursor or request_id:
            for s in self.sessions:
                matched = cursor in (s.previous, s.token) if cursor else s.request_id == request_id
                if not matched:
                    continue
                require(sig == s.signature, "cursor_mismatch")
                if cancel:
                    self.drop(s)
                    return {"status": "cancelled", "next_cursor": None}
                if rev != s.revision or s.other_revision != args.get("_other_revision"):
                    self.drop(s)
                    raise Failure("source_changed")
                require(not s.busy, "busy")
                if cursor == s.previous:
                    return s.last
                require(cursor and cursor == s.token, "stale_cursor")
                require(sum(x.busy for x in self.sessions) < self.opts.parallel, "busy")
                self.reserve(timeout)
                s.busy = True
                return s
            require(not cursor and not cancel, "cursor_expired")
        require(not cancel)
        require(sum(x.busy for x in self.sessions) < self.opts.parallel, "busy")
        require(
            sum(x.proc is not None for x in self.sessions) < self.opts.workers, "cursor_capacity"
        )
        ttl = self.opts.sqlite_ttl_s if args["name"].startswith("sqlite") else self.opts.ttl_s
        s = Session(sig, rev, now, ttl, request_id, other_revision=args.get("_other_revision"))
        # Reserve a minimum startup allowance as well as the aggregate kernel cap.
        live = sum(x.proc is not None for x in self.sessions)
        require(
            (live + 1) * 24 <= self.opts.total_mib and self.opts.process_mib >= 24,
            "memory_capacity",
        )
        self.reserve(timeout)
        self.sessions.append(s)
        try:
            self.launch(s)
        except Exception:
            self.reserved_ms -= timeout
            self.drop(s)
            raise
        return s

    def exchange(self, proc, args, cursor, target):
        if cursor:
            message = b"next\n"
        else:
            cfg = {
                "roots": [
                    (str(r.path), sorted(r.permissions)) for r in self.settings.allowed_roots
                ],
                "limits": vars(self.settings.limits),
                "deny_paths":[str(p) for p in self.settings.policy.paths],
                "deny_components":list(self.settings.deny_components),
                "inspection": vars(self.opts),
            }
            message = dumps([cfg, args]).encode() + b"\n"
            require(len(message) <= 131072, "request_limit")
        proc.stdin.write(message)
        proc.stdin.flush()
        while True:
            data = proc.stdout.readline(self.opts.page_bytes + 65536)
            require(data.endswith(b"\n"), "worker_stopped")
            result = json.loads(data)
            if target is None or "status" in result or "done" in result:
                return result
            target.write(result)

    def finish(self, s, cursor, result):
        require(s in self.sessions, "cancelled")
        if result.get("status") == "error":
            result["source"]=""
            self.drop(s)
            return result
        require(result.get("source_revision") == s.revision, "source_changed")
        if result["truncated"]:
            s.token = secrets.token_urlsafe(24)
            result["next_cursor"] = s.token
            result["ttl_s"] = min(
                s.ttl, max(0, int(s.started + self.opts.lifetime_s - time.monotonic()))
            )
        else:
            self.drop(s)
            s.token = None
            if not cursor and not s.request_id:
                return result
            # A bounded final-page replay cache has no worker/file handles.
            completed = [x for x in self.sessions if x.proc is None]
            if len(completed) >= self.opts.workers:
                self.drop(completed[0])
            self.sessions.append(s)
        s.expires = min(time.monotonic() + s.ttl, s.started + self.opts.lifetime_s)
        s.last, s.previous, s.busy = result, cursor, False
        return result

    async def call(self, name, params):
        args = dict(params, name=name)
        for key in ("params", "order_by", "where"):
            if key in args and args[key] is None:
                args[key] = []
        cursor = args.pop("cursor", None)
        request_id = args.pop("request_id", None)
        cancel = args.pop("cancel", False)
        path = args.get("path", "")
        write = name == "archive_extract"
        s = target = task = receipt = None
        start = time.monotonic()
        try:
            require(
                len(dumps(args)) < 65536 and (request_id is None or 1 <= len(request_id) <= 128)
            )
            require(cursor is None or 1 <= len(cursor) <= 128)
            self.check_policy()
            if write:
                paths=[]
                self.service.audit.write(name, status="started", paths=paths)
            if name in ("data_search", "archive_search"):
                require(bool(args.get("query")))
            if name == "archive_read_text":
                require(args.get("start_line", 1) >= 1)
            source = safe_path(self.settings, path)
            rev = revision(source.stat())
            if name.startswith("sqlite_"):
                # Recheck sidecars even for replay of a completed page.
                try:
                    sidecars(source, self.settings.policy)
                except (Failure, OSError):
                    with self.lock:
                        for session in list(self.sessions):
                            if session.revision == rev:
                                self.drop(session)
                    raise
            if write:
                dest=safe_path(self.settings,args["destination"],True,allow_existing=True)
                paths=[str(source),str(dest)]
            if write and request_id:
                from .receipts import Receipt

                require(args["source_revision"] == rev, "source_changed")
                receipt = Receipt(self.settings, request_id, args)
                replay = receipt.replay(source, rev)
                if replay:
                    self.service.audit.write(name, status="replayed", paths=paths)
                    return replay
                request_id = None
            if name == "file_compare":
                other = safe_path(self.settings, args["other_path"])
                args["_other_revision"] = revision(other.stat())
            timeout = self.opts.timeout_ms
            if name.startswith("sqlite_"):
                timeout = min(timeout, self.opts.sql_ms)
            with self.lock:
                s = self.acquire(args, cursor, request_id, cancel, rev, timeout)
                if isinstance(s, dict):
                    return s
            if write:
                from .extraction import Extraction

                target = Extraction(self.settings, args)
                if receipt:
                    receipt.reserve()
                target.start()
            task = asyncio.create_task(
                asyncio.to_thread(self.exchange, s.proc, args, cursor, target)
            )
            remaining = (
                min(start + timeout / 1000, s.started + self.opts.lifetime_s) - time.monotonic()
            )
            result = await asyncio.wait_for(asyncio.shield(task), timeout=remaining)
            self.check_policy()
            require(revision(safe_path(self.settings,path).stat()) == rev, "source_changed")
            if name == "file_compare":
                require(revision(safe_path(self.settings,args["other_path"]).stat()) == args["_other_revision"], "source_changed")
            if write:
                if "errors" in result:
                    raise Failure(result["errors"][0]["code"])
                require(result["source_revision"] == rev, "source_changed")
                if receipt:
                    with receipt.prepare(target, result["format"]):
                        target.finish(True)
                else:
                    target.finish(True)
                stats = {"files": len(target.files), "bytes": target.total}
                target = None
                with self.lock:
                    self.drop(s)
                result.update(
                    status="ok",
                    source=path,
                    returned_items=stats["files"],
                    total_items=stats["files"],
                    truncated=False,
                    next_cursor=None,
                    warnings=[],
                    errors=[],
                    elapsed_ms=int((time.monotonic() - start) * 1000),
                )
                try:
                    self.service.audit.write(name, status="ok", paths=paths, details=stats)
                except OSError:
                    result.update(
                        status="partial", warnings=[{"code": "audit_failed_after_publish"}]
                    )
                return result
            result["elapsed_ms"] = int((time.monotonic() - start) * 1000)
            require(len(dumps(result)) + 128 <= self.opts.page_bytes, "result_limit")
            with self.lock:
                return self.finish(s, cursor, result)
        except (Exception, asyncio.CancelledError) as exc:
            code = (
                "timeout"
                if isinstance(exc, asyncio.TimeoutError)
                else "cancelled"
                if isinstance(exc, asyncio.CancelledError)
                else failure_code(exc)
            )
            with self.lock:
                if isinstance(s, Session):
                    self.drop(s)
            if task:
                # A dead worker closes the pipe. Join the writer before removing staging files.
                await asyncio.gather(task, return_exceptions=True)
            if target:
                try:
                    target.finish()
                    if receipt:
                        receipt.abort()
                except (Failure, AccessDenied, FileNotFoundError):
                    code = "recovery_required"
                except Exception:  # noqa: BLE001 - never disclose host errors over MCP
                    code = "cleanup_failed"
            if write:
                try:
                    self.service.audit.write(
                        name, status="error", paths=[], details={"code": code}
                    )
                except OSError:
                    pass
            if isinstance(exc, asyncio.CancelledError):
                raise
            return error(code, "", int((time.monotonic() - start) * 1000))
        finally:
            if isinstance(s, Session):
                with self.lock:
                    self.reserved_ms -= timeout
                    now = time.monotonic()
                    self.history.append((now, max(1, int((now - start) * 1000 + 0.999))))
