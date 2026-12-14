import asyncio
import json
import sys
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from local_files_mcp import __version__


def test_stdio_initialize_and_list_tools(tmp_path: Path) -> None:
    root = tmp_path / "allowed"
    root.mkdir()
    config = tmp_path / "config.json"
    config.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "allowed_roots": [
                    {
                        "path": str(root),
                        "permissions": ["read", "write", "delete"],
                    }
                ],
                "audit_log": str(tmp_path / "audit.jsonl"),
            }
        ),
        encoding="utf-8",
    )

    async def run() -> None:
        params = StdioServerParameters(
            command=sys.executable,
            args=["-m", "local_files_mcp.server"],
            env={"CONSTANTINE_FILES_CONFIG": str(config)},
        )
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                init = await session.initialize()
                assert init.server_info.version == __version__ != ""
                info = await session.call_tool("files_server_info", {})
                assert not info.is_error
                assert json.loads(info.content[0].text)["version"] == init.server_info.version
                result = await session.list_tools()
                read_only = {
                    "files_server_info", "files_roots", "files_exists", "files_stat",
                    "files_list", "files_read_text", "files_search_names", "files_search_text",
                }
                additive = {"files_create_directory", "files_append_text"}
                destructive = {
                    "files_write_text", "files_edit_text", "files_copy", "files_move", "files_delete",
                }
                read_only.update({
                    "file_inspect","file_read","file_compare","file_hash",
                    "archive_inspect",
                    "archive_read_text",
                    "archive_search",
                    "archive_test",
                    "sqlite_inspect",
                    "sqlite_read_rows",
                    "sqlite_query",
                    "sqlite_search_text",
                    "sqlite_integrity_check",
                    "data_inspect",
                    "data_read",
                    "data_search",
                })
                additive.add("archive_extract")
                assert {tool.name for tool in result.tools} == read_only | additive | destructive
                for tool in result.tools:
                    assert tool.annotations is not None, tool.name
                    hints = tool.annotations.model_dump(by_alias=True)
                    assert hints["readOnlyHint"] is (tool.name in read_only), tool.name
                    assert hints["destructiveHint"] is (tool.name in destructive), tool.name
                    assert hints["openWorldHint"] is False, tool.name

    asyncio.run(run())
