"""Internal JSON pipe protocol. The parent assigns the Job before sending any data."""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

from .config import Inspection, Limits, RootRule, Settings
from .inspection import Source, dumps, error, failure_code, require


def send(obj):
    sys.stdout.buffer.write(dumps(obj).encode("ascii") + b"\n")
    sys.stdout.buffer.flush()


def pages(src, iterator):
    pending = None
    opts = src.options
    limit = min(src.settings.limits.max_results, src.args["limit"])
    require(limit > 0)
    while True:
        src.reset()
        src.check()
        result = error("", str(src.path))
        result.update(status="ok", errors=[], source_revision=src.rev)
        # Reserve space for the envelope, MCP's structured/text copies and escaping.
        room = (opts.page_bytes - 2048) // 4
        used = 0
        more = True
        while len(result["items"]) < limit:
            src.tick()
            if pending is None:
                try:
                    pending = next(iterator)
                except StopIteration:
                    more = False
                    break
            if pending is None:
                if src.near_limit():
                    break
                continue
            cost = len(dumps(pending)) + 1
            if cost > room and src.name in ("data_read", "data_search"):
                src.warn("item_too_large", line=pending["line"])
                pending = None
                continue
            require(cost <= room, "item_too_large")
            if used + cost > room:
                break
            result["items"].append(pending)
            pending = None
            used += cost
            if src.name in ("file_hash","file_compare"):
                more=False
                break
        src.check()
        src.tick()
        result.update(
            status="partial" if src.warnings else "ok",
            format=src.format,
            warnings=src.warnings,
            truncated=more,
            total_items=src.total,
            returned_items=len(result["items"]),
            bytes_processed=src.raw,
            decoded_bytes=src.out,
            elapsed_ms=int((time.monotonic() - src.start) * 1000),
        )
        yield result
        if not more:
            return


def main():
    src = None
    args = {}
    try:
        cfg, args = json.loads(sys.stdin.buffer.readline(131072))
        settings = Settings(
            Path("."),
            tuple(RootRule(Path(p), frozenset(rights)) for p, rights in cfg["roots"]),
            Limits(**cfg["limits"]),
            Path("."),
            Inspection(**cfg["inspection"]),
            deny_paths=tuple(Path(p) for p in cfg["deny_paths"]),
            deny_components=tuple(cfg["deny_components"]),
        )
        src = Source(settings, args)
        if src.sql:
            from .sqlite_reader import rows
        elif src.name.startswith("file_"):
            from .file_reader import rows
        elif src.name.startswith("data_"):
            from .jsonlines import rows
        else:
            from .streams import archive as rows
        iterator = rows(src)
        if src.name == "archive_extract":
            for event in iterator:
                src.tick()
                send(event)
            src.check()
            send(
                {
                    "done": True,
                    "format": src.format,
                    "bytes_processed": src.raw,
                    "decoded_bytes": src.out,
                    "source_revision": src.rev,
                }
            )
        else:
            for result in pages(src, iterator):
                if not src.sql:
                    pos = src.tell()
                    src.file.close()
                send(result)
                if not result["truncated"]:
                    break
                if sys.stdin.buffer.readline(8) != b"next\n":
                    break
                if not src.sql:
                    from .inspection import open_checked, safe_path

                    src.file = open_checked(safe_path(settings, args["path"]))
                    src.seek(pos)
        iterator.close()
    except Exception as exc:  # noqa: BLE001 - emit only classified diagnostics
        result = error(failure_code(exc), args.get("path", ""))
        if src:
            result.update(format=src.format, bytes_processed=src.raw, decoded_bytes=src.out)
        send(result)
    finally:
        if src:
            src.file.close()


if __name__ == "__main__":
    main()
