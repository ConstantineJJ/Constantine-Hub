from __future__ import annotations

from typing import Literal

from .inspection_pool import Pool


def register(mcp, service, read, additive):
    pool = Pool(service)

    @mcp.tool(annotations=read)
    async def file_inspect(
        path: str,
        mode: Literal["identify", "encoding", "both"] = "both",
        limit: int = 50,
        cursor: str | None = None,
        request_id: str | None = None,
        cancel: bool = False,
    ) -> dict:
        """Probe signatures and probable text encoding from a bounded sample.
        Repeat arguments with next_cursor as cursor. Use request_id for retries or cancel=true to release.
        """
        return await pool.call("file_inspect", {k: v for k, v in locals().items() if k != "pool"})

    @mcp.tool(annotations=read)
    async def file_read(
        path: str,
        mode: Literal["head", "tail", "range"] = "head",
        offset: int = 0,
        length: int = 2048,
        representation: Literal["hex", "base64", "text"] = "hex",
        encoding: str = "utf-8",
        limit: int = 50,
        cursor: str | None = None,
        request_id: str | None = None,
        cancel: bool = False,
    ) -> dict:
        """Read up to 16384 bytes. Concatenate content segments by character_offset.
        Repeat arguments with next_cursor as cursor. Use request_id for retries or cancel=true to release.
        """
        return await pool.call("file_read", {k: v for k, v in locals().items() if k != "pool"})

    @mcp.tool(annotations=read)
    async def file_hash(
        path: str,
        algorithm: Literal["sha256", "sha512", "blake2b"] = "sha256",
        limit: int = 50,
        cursor: str | None = None,
        request_id: str | None = None,
        cancel: bool = False,
    ) -> dict:
        """Stream a file digest. Follow next_cursor until the final digest.
        Repeat arguments with next_cursor as cursor. Use request_id for retries or cancel=true to release.
        """
        return await pool.call("file_hash", {k: v for k, v in locals().items() if k != "pool"})

    @mcp.tool(annotations=read)
    async def file_compare(
        path: str,
        other_path: str,
        mode: Literal["metadata", "content", "both"] = "both",
        limit: int = 50,
        cursor: str | None = None,
        request_id: str | None = None,
        cancel: bool = False,
    ) -> dict:
        """Compare two readable files. Follow next_cursor until equal or first_difference.
        Repeat arguments with next_cursor as cursor. Use request_id for retries or cancel=true to release.
        """
        return await pool.call("file_compare", {k: v for k, v in locals().items() if k != "pool"})

    @mcp.tool(annotations=read)
    async def archive_inspect(
        path: str,
        mode: Literal["info", "list"] = "info",
        prefix: str = "",
        limit: int = 50,
        cursor: str | None = None,
        request_id: str | None = None,
        cancel: bool = False,
    ) -> dict:
        """Inspect a ZIP, TAR, 7Z, RAR container or compressed stream without extraction.
        Repeat arguments with next_cursor as cursor. Use a unique request_id for
        first-page retries or cancel=true with the same arguments and cursor.
        """
        return await pool.call(
            "archive_inspect", {k: v for k, v in locals().items() if k != "pool"}
        )

    @mcp.tool(annotations=read)
    async def archive_read_text(
        path: str,
        member_id: int | None = None,
        encoding: str = "utf-8",
        start_line: int = 1,
        limit: int = 50,
        cursor: str | None = None,
        request_id: str | None = None,
        cancel: bool = False,
    ) -> dict:
        """Read lines in a a container member by numeric ID or a single compressed stream.
        Repeat arguments with next_cursor as cursor. Use a unique request_id for
        first-page retries or cancel=true with the same arguments and cursor.
        """
        return await pool.call(
            "archive_read_text", {k: v for k, v in locals().items() if k != "pool"}
        )

    @mcp.tool(annotations=read)
    async def archive_search(
        path: str,
        query: str,
        scope: Literal["names", "text"] = "names",
        glob: str = "*",
        case_sensitive: bool = False,
        limit: int = 50,
        cursor: str | None = None,
        request_id: str | None = None,
        cancel: bool = False,
    ) -> dict:
        """Search member names or text in archives and compressed streams.
        Repeat arguments with next_cursor as cursor. Use a unique request_id for
        first-page retries or cancel=true with the same arguments and cursor.
        """
        return await pool.call("archive_search", {k: v for k, v in locals().items() if k != "pool"})

    @mcp.tool(annotations=read)
    async def archive_test(
        path: str,
        member_id: int | None = None,
        limit: int = 50,
        cursor: str | None = None,
        request_id: str | None = None,
        cancel: bool = False,
    ) -> dict:
        """Check archive entries or compressed streams until EOF. Follow all pages.
        Repeat arguments with next_cursor as cursor. Use a unique request_id for
        first-page retries or cancel=true with the same arguments and cursor.
        """
        return await pool.call("archive_test", {k: v for k, v in locals().items() if k != "pool"})

    @mcp.tool(annotations=additive)
    async def archive_extract(
        path: str,
        destination: str,
        source_revision: str,
        member_ids: list[int] | None = None,
        all: bool = False,
        request_id: str | None = None,
    ) -> dict:
        """Extract selected archive members or a compressed payload into a NEW directory. No overwrite.
        Supply a unique request_id for persistent retry protection. Repeat it with identical arguments.
        """
        return await pool.call(
            "archive_extract", {k: v for k, v in locals().items() if k != "pool"}
        )

    @mcp.tool(annotations=read)
    async def sqlite_inspect(
        path: str,
        mode: Literal["info", "tables", "schema"] = "info",
        table: str | None = None,
        limit: int = 50,
        cursor: str | None = None,
        request_id: str | None = None,
        cancel: bool = False,
    ) -> dict:
        """Inspect a standalone SQLite snapshot. WAL requires a separate snapshot.
        Repeat arguments with next_cursor as cursor. Use a unique request_id for
        first-page retries or cancel=true with the same arguments and cursor.
        """
        return await pool.call("sqlite_inspect", {k: v for k, v in locals().items() if k != "pool"})

    @mcp.tool(annotations=read)
    async def sqlite_read_rows(
        path: str,
        table: str,
        columns: list[str] | None = None,
        where: list[dict] | None = None,
        order_by: list[dict] | None = None,
        limit: int = 50,
        cursor: str | None = None,
        request_id: str | None = None,
        cancel: bool = False,
    ) -> dict:
        """Read SQLite rows. Filters use field/op/value. Order uses field/direction.
        Repeat arguments with next_cursor as cursor. Use a unique request_id for
        first-page retries or cancel=true with the same arguments and cursor.
        """
        return await pool.call(
            "sqlite_read_rows", {k: v for k, v in locals().items() if k != "pool"}
        )

    @mcp.tool(annotations=read)
    async def sqlite_query(
        path: str,
        sql: str,
        params: list[str | int | float | bool | None] | None = None,
        limit: int = 50,
        cursor: str | None = None,
        request_id: str | None = None,
        cancel: bool = False,
    ) -> dict:
        """Run one restricted read-only SQLite statement with positional parameters.
        Repeat arguments with next_cursor as cursor. Use a unique request_id for
        first-page retries or cancel=true with the same arguments and cursor.
        """
        return await pool.call("sqlite_query", {k: v for k, v in locals().items() if k != "pool"})

    @mcp.tool(annotations=read)
    async def sqlite_search_text(
        path: str,
        tables: list[str],
        columns: list[str],
        query: str,
        limit: int = 50,
        cursor: str | None = None,
        request_id: str | None = None,
        cancel: bool = False,
    ) -> dict:
        """Search literal text in selected SQLite columns.
        Repeat arguments with next_cursor as cursor. Use a unique request_id for
        first-page retries or cancel=true with the same arguments and cursor.
        """
        return await pool.call(
            "sqlite_search_text", {k: v for k, v in locals().items() if k != "pool"}
        )

    @mcp.tool(annotations=read)
    async def sqlite_integrity_check(
        path: str,
        level: Literal["quick", "full"] = "quick",
        table: str | None = None,
        limit: int = 50,
        cursor: str | None = None,
        request_id: str | None = None,
        cancel: bool = False,
    ) -> dict:
        """Run a bounded SQLite integrity check on a standalone snapshot.
        Repeat arguments with next_cursor as cursor. Use a unique request_id for
        first-page retries or cancel=true with the same arguments and cursor.
        """
        return await pool.call(
            "sqlite_integrity_check", {k: v for k, v in locals().items() if k != "pool"}
        )

    @mcp.tool(annotations=read)
    async def data_inspect(
        path: str,
        mode: Literal["structure", "validate", "summary"] = "structure",
        selector: str | None = None,
        format: Literal[
            "jsonl", "ndjson", "jsonl.zst", "json", "yaml", "toml", "xml", "csv", "tsv", "ini"
        ]
        | None = None,
        limit: int = 50,
        cursor: str | None = None,
        request_id: str | None = None,
        cancel: bool = False,
    ) -> dict:
        """Sample, validate or summarize structured data (JSON[L], JSONL.ZST, CSV/TSV, YAML, TOML, XML, INI).
        Repeat arguments with next_cursor as cursor. Use a unique request_id for
        first-page retries or cancel=true with the same arguments and cursor.
        """
        return await pool.call("data_inspect", {k: v for k, v in locals().items() if k != "pool"})

    @mcp.tool(annotations=read)
    async def data_read(
        path: str,
        fields: list[str] | None = None,
        where: list[dict] | None = None,
        selector: str | None = None,
        format: Literal[
            "jsonl", "ndjson", "jsonl.zst", "json", "yaml", "toml", "xml", "csv", "tsv", "ini"
        ]
        | None = None,
        on_error: Literal["stop", "skip"] = "skip",
        limit: int = 50,
        cursor: str | None = None,
        request_id: str | None = None,
        cancel: bool = False,
    ) -> dict:
        """Read structured records with JSON Pointer projections and field/op/value filters.
        Repeat arguments with next_cursor as cursor. Use a unique request_id for
        first-page retries or cancel=true with the same arguments and cursor.
        """
        return await pool.call("data_read", {k: v for k, v in locals().items() if k != "pool"})

    @mcp.tool(annotations=read)
    async def data_search(
        path: str,
        query: str,
        scope: Literal["keys", "values"] = "values",
        fields: list[str] | None = None,
        return_fields: list[str] | None = None,
        selector: str | None = None,
        format: Literal[
            "jsonl", "ndjson", "jsonl.zst", "json", "yaml", "toml", "xml", "csv", "tsv", "ini"
        ]
        | None = None,
        on_error: Literal["stop", "skip"] = "skip",
        limit: int = 50,
        cursor: str | None = None,
        request_id: str | None = None,
        cancel: bool = False,
    ) -> dict:
        """Search structured data using JSON Pointer fields and return only return_fields if specified.
        Repeat arguments with next_cursor as cursor. Use a unique request_id for
        first-page retries or cancel=true with the same arguments and cursor.
        """
        return await pool.call("data_search", {k: v for k, v in locals().items() if k != "pool"})
