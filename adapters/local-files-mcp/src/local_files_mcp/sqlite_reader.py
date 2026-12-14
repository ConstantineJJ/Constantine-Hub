"""SQLite over one OS-locked main file. No filesystem access via database names."""

from __future__ import annotations

import math
import time
from contextlib import closing

import apsw as db
from apsw.ext import query_info

from .inspection import Failure, require


class Pages:
    def __init__(self, src):
        self.src = src

    def xRead(self, amount, offset):
        self.src.seek(offset)
        return self.src.read(amount)

    def xFileSize(self):
        return self.src.size

    def xDeviceCharacteristics(self):
        return db.SQLITE_IOCAP_IMMUTABLE

    def xFileControl(self, *args):
        return False

    def xSectorSize(self):
        return 4096

    def xClose(self):
        pass


class OnlyMain(db.VFS):
    def __init__(self, src):
        super().__init__("inspection", "")
        self.src = src

    def xOpen(self, name, flags):
        require(flags[0] & db.SQLITE_OPEN_MAIN_DB and flags[0] & db.SQLITE_OPEN_READONLY, "denied")
        flags[1] = db.SQLITE_OPEN_READONLY
        return Pages(self.src)

    def xAccess(self, *args):
        return False

    def xDelete(self, *args):
        raise Failure("denied")

    def xFullPathname(self, name):
        return "inspection.db"


SAFE_FUNCS = frozenset(
    [
        "count",
        "sum",
        "min",
        "max",
        "avg",
        "total",
        "length",
        "typeof",
        "lower",
        "upper",
        "coalesce",
        "nullif",
        "ifnull",
        "abs",
        "round",
        "substr",
        "substring",
        "instr",
        "like",
        "glob",
        "trim",
        "ltrim",
        "rtrim",
        "date",
        "time",
        "datetime",
        "strftime",
        "julianday",
        "unixepoch",
    ]
)
OPS = {"eq": "=", "ne": "!=", "lt": "<", "gt": ">", "le": "<=", "ge": ">="}


def quote(name):
    return '"' + name.replace('"', '""') + '"'


def scalar(v):
    require(v is None or type(v) in (str, int, float, bool))
    return v


def filters(conditions, allowed):
    clauses, values = [], []
    require(len(conditions) <= 32)
    for cond in conditions:
        col = cond["field"]
        require(col in allowed, "denied")
        field, op, val = quote(col), cond["op"], cond.get("value")
        if op == "in":
            require(isinstance(val, list) and 1 <= len(val) <= 32)
            clauses.append(field + " IN (" + ",".join("?" for _ in val) + ")")
            values.extend(map(scalar, val))
        elif op == "exists":
            clauses.append(field + (" IS NULL" if val is False else " IS NOT NULL"))
        elif op == "contains":
            clauses.append(f"instr({field}, ?) > 0")
            values.append(scalar(val))
        elif val is None and op in ("eq", "ne"):
            clauses.append(field + (" IS NULL" if op == "eq" else " IS NOT NULL"))
        else:
            clauses.append(field + " " + OPS[op] + " ?")
            values.append(scalar(val))
    return (" WHERE " + " AND ".join(clauses) if clauses else ""), values


def cell(v):
    if isinstance(v, bytes):
        return {"blob_bytes": len(v)}
    if isinstance(v, float) and not math.isfinite(v):
        return {"number": str(v)}
    return v


def inspect(src, con):
    a = src.args
    con.config(db.SQLITE_DBCONFIG_DEFENSIVE, 1)
    con.config(db.SQLITE_DBCONFIG_TRUSTED_SCHEMA, 0)
    con.config(db.SQLITE_DBCONFIG_ENABLE_LOAD_EXTENSION, 0)
    con.config(db.SQLITE_DBCONFIG_NO_CKPT_ON_CLOSE, 1)
    con.enable_load_extension(False)
    con.set_busy_timeout(100)
    con.set_progress_handler(lambda: time.monotonic() >= src.deadline, 1000)
    for kind, n in {
        "LENGTH": 1_048_576,
        "SQL_LENGTH": 16384,
        "COLUMN": 256,
        "EXPR_DEPTH": 64,
        "COMPOUND_SELECT": 8,
        "VARIABLE_NUMBER": 128,
        "ATTACHED": 0,
        "VDBE_OP": 50000,
        "LIKE_PATTERN_LENGTH": 1024,
    }.items():
        con.limit(getattr(db, "SQLITE_LIMIT_" + kind), n)
    for pragma in ("temp_store=MEMORY", "cache_size=-2048", "mmap_size=0", "query_only=ON"):
        list(con.execute("PRAGMA " + pragma))
    require(con.readonly("main") and con.pragma("query_only"), "denied")
    tables = {}
    for schema, name, kind, n, wr, strict in con.execute("PRAGMA main.table_list"):
        require(len(tables) < src.options.entry_count, "limit_exceeded")
        if (
            schema == "main"
            and kind in ("table", "view")
            and not name.lower().startswith("sqlite_")
        ):
            tables[name] = {
                "name": name,
                "type": kind,
                "columns": n,
                "without_rowid": bool(wr),
                "strict": bool(strict),
            }
    table = a.get("table")
    if table is not None:
        require(table in tables, "denied")
    if src.name == "sqlite_inspect":
        mode = a["mode"]
        if mode == "info":
            yield {
                "size": src.size,
                "tables": len(tables),
                "page_size": con.pragma("page_size"),
                "pages": con.pragma("page_count"),
                "user_version": con.pragma("user_version"),
                "sqlite_version": db.sqlitelibversion(),
                "readonly": True,
            }
        elif mode == "tables":
            src.total = len(tables)
            yield from tables.values()
        else:
            require(mode == "schema")
            for t in [table] if table else tables:
                for kind in ("table_xinfo", "index_list", "foreign_key_list"):
                    for row in con.execute(f"PRAGMA main.{kind}({quote(t)})"):
                        yield {"table": t, "kind": kind, "values": list(row)}
                        if kind == "index_list":
                            for item in con.execute(f"PRAGMA main.index_xinfo({quote(row[1])})"):
                                yield {
                                    "table": t,
                                    "kind": "index_xinfo",
                                    "index": row[1],
                                    "values": list(item),
                                }
        return
    if src.name == "sqlite_integrity_check":
        check = {"quick": "quick_check", "full": "integrity_check"}[a["level"]]
        suffix = "(" + quote(table) + ")" if table else ""
        for row in con.execute("PRAGMA main." + check + suffix):
            yield {"level": a["level"], "integrity_ok": row[0] == "ok", "result": row[0]}
        return

    def columns(t):
        require(t in tables, "denied")
        return [r[1] for r in con.execute(f"PRAGMA main.table_xinfo({quote(t)})") if r[6] != 1]

    queries = []
    if src.name == "sqlite_query":
        params = [scalar(v) for v in a["params"]]
        queries.append((None, a["sql"], params))
    elif src.name == "sqlite_read_rows":
        names = columns(table)
        selected = a["columns"] or names
        require(selected and set(selected) <= set(names), "denied")
        where, values = filters(a["where"], names)
        order = []
        for term in a["order_by"]:
            require(term["field"] in names and term["direction"] in ("asc", "desc"))
            order.append(quote(term["field"]) + " " + term["direction"])
        suffix = " ORDER BY " + ",".join(order) if order else ""
        # Ask SQLite for BLOB length only, never materialize it in Python.
        require(len(selected) <= 128, "column_limit")
        fields = ",".join(
            f"CASE WHEN typeof({q})!='blob' THEN {q} END,"
            f"CASE WHEN typeof({q})='blob' THEN length({q}) END"
            for q in map(quote, selected)
        )
        queries.append((table, f"SELECT {fields} FROM main.{quote(table)}{where}{suffix}", values))
    else:
        require(
            a["query"]
            and a["tables"]
            and a["columns"]
            and len(a["tables"]) * len(a["columns"]) <= 64
        )
        for t in a["tables"]:
            require(set(a["columns"]) <= set(columns(t)), "denied")
            for col in a["columns"]:
                field = quote(col)
                query = (
                    f"SELECT substr({field},1,256) FROM main.{quote(t)} "
                    f"WHERE typeof({field})='text' AND instr({field},?)>0"
                )
                queries.append((t, query, [a["query"]]))

    def authorizer(action, arg1, arg2, database, origin):
        if action == db.SQLITE_SELECT:
            return db.SQLITE_OK
        if (
            action == db.SQLITE_READ
            and arg1 in tables
            and (database == "main" or (database is None and arg2 == ""))
        ):
            return db.SQLITE_OK
        if action == db.SQLITE_FUNCTION and (arg2 or "").lower() in SAFE_FUNCS:
            return db.SQLITE_OK
        return db.SQLITE_DENY

    con.authorizer = authorizer
    for i, (t, sql, bindings) in enumerate(queries):
        require("\0" not in sql and len(sql) <= 16384)
        details = query_info(con, sql, bindings)
        require(
            not details.query_remaining
            and details.is_readonly
            and details.description
            and not details.is_explain,
            "denied",
        )
        names = [c[0] for c in details.description]
        if src.name == "sqlite_search_text":
            names = [a["columns"][i % len(a["columns"])]]
        for row in con.execute(sql, bindings, can_cache=False):
            if src.name == "sqlite_read_rows":
                values = [
                    cell(v) if n is None else {"blob_bytes": n} for v, n in zip(row[::2], row[1::2])
                ]
                yield {"table": t, "columns": selected, "values": values}
            else:
                yield {"table": t, "columns": names, "values": [cell(v) for v in row]}


def rows(src):
    src.format = "sqlite"
    header = src.read(100)
    require(header.startswith(b"SQLite format 3\0") and len(header) == 100, "corrupt")
    require(header[18:20] == b"\1\1", "wal_snapshot_required")
    vfs = OnlyMain(src)
    try:
        with closing(
            db.Connection(
                "inspection.db",
                flags=db.SQLITE_OPEN_READONLY,
                vfs="inspection",
                statementcachesize=0,
            )
        ) as con:
            yield from inspect(src, con)
    except db.AuthError:
        raise Failure("denied") from None
    except db.InterruptError:
        raise Failure("timeout") from None
    except (db.TooBigError, db.NoMemError):
        raise Failure("resource_limit") from None
    except (db.CorruptError, db.NotADBError):
        raise Failure("corrupt") from None
    except db.Error:
        raise Failure("sql_error") from None
    finally:
        vfs.unregister()
