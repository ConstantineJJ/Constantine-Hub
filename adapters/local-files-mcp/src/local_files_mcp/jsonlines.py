from __future__ import annotations

import json
import math
import operator
from collections import Counter

from .inspection import Failure, require
from .streams import detect, lines

MISSING = object()
OPS = {
    "eq": operator.eq,
    "ne": operator.ne,
    "lt": operator.lt,
    "le": operator.le,
    "gt": operator.gt,
    "ge": operator.ge,
    "contains": operator.contains,
}


def pointer(record, path):
    require(isinstance(path, str) and path.startswith("/") and path.count("/") <= 32)
    value = record
    for part in path[1:].split("/"):
        key = part.replace("~1", "/").replace("~0", "~")
        if isinstance(value, dict) and key in value:
            value = value[key]
        elif (
            isinstance(value, list)
            and key.isascii()
            and key.isdigit()
            and len(key) <= 9
            and int(key) < len(value)
        ):
            value = value[int(key)]
        else:
            return MISSING
    return value


def matches(record, condition):
    v = pointer(record, condition["field"])
    op = condition["op"]
    value = condition.get("value")
    if op == "exists":
        return (v is not MISSING) == bool(condition.get("value", True))
    if v is MISSING:
        return False
    if op == "in":
        require(isinstance(value, list) and len(value) <= 32)
        return v in value
    try:
        return OPS[op](v, value)
    except TypeError:
        return False


def contains(v, needle, keys, depth=0):
    require(depth < 64, "depth_limit")
    if isinstance(v, dict):
        return any(
            (keys and needle in k.casefold()) or contains(x, needle, keys, depth + 1)
            for k, x in v.items()
        )
    if isinstance(v, list):
        return any(contains(x, needle, keys, depth + 1) for x in v)
    return not keys and v is not MISSING and needle in str(v).casefold()


def number(text):
    v = float(text)
    if not math.isfinite(v):
        raise ValueError
    return v


def records(src):
    from .structured import READERS

    a = src.args
    fmt = a.get("format") or src.path.suffix.lower().lstrip(".")
    fmt = {"yml": "yaml"}.get(fmt, fmt)
    if fmt in READERS:
        src.format = fmt
        yield from READERS[fmt](src)
        return
    detect(src, True)
    for entry in lines(src):
        if entry is None:
            yield None
            continue
        line, raw = entry
        try:
            if raw is None:
                raise ValueError
            record = json.loads(
                raw.decode("utf-8-sig" if line == 1 else "utf-8"),
                parse_constant=number,
                parse_float=number,
            )
        except (ValueError, RecursionError) as exc:
            code = (
                "record_limit"
                if raw is None
                else "invalid_encoding"
                if isinstance(exc, UnicodeError)
                else "invalid_record"
            )
            if a.get("on_error") == "stop":
                raise Failure(code) from None
            src.warn(code, line=line)
            yield line, MISSING
            continue
        yield line, record


def rows(src):
    a = src.args
    inspect = src.name == "data_inspect"
    search = src.name == "data_search"
    fields = a.get("fields") or []
    output = a.get("return_fields") if search else fields
    require(len(fields) <= 64 and len(output or []) <= 64 and len(a.get("where", [])) <= 32)
    count = invalid = 0
    stats = Counter()
    for entry in records(src):
        if entry is None:
            yield None
            continue
        line, record = entry
        if record is MISSING:
            invalid += 1
            continue
        count += 1
        if a.get("selector"):
            record = pointer(record, a["selector"])
            if record is MISSING:
                continue
        if inspect:
            if a["mode"] != "validate":
                for k, v in record.items() if isinstance(record, dict) else [("", record)]:
                    if len(k) <= 128 and len(stats) < 128:
                        stats[(k, type(v).__name__)] += 1
                    else:
                        src.warn("field_limit")
                        break
            if a["mode"] == "structure":
                break
            continue
        if search:
            needle = a["query"].casefold()
            target = {p: pointer(record, p) for p in fields} if fields else record
            if not contains(target, needle, a["scope"] == "keys"):
                continue
        elif not all(matches(record, cond) for cond in a["where"]):
            continue
        if output:
            result = {p: value for p in output if (value := pointer(record, p)) is not MISSING}
            yield {"line": line, "fields": result}
        else:
            yield {"line": line, "record": record}
    if not inspect or a["mode"] != "structure":
        src.total = count + invalid
    if inspect:
        yield {
            "records": count,
            "invalid": invalid,
            "sampled": a["mode"] == "structure",
            "valid": invalid == 0 if a["mode"] == "validate" else None,
            "fields": [{"field": k, "type": t, "count": n} for (k, t), n in stats.items()],
        }
