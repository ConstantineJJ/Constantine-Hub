from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
import sys
import tempfile

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

EXPECTED_TOOLS = {
    "godot_status", "godot_get_scene_tree", "godot_inspect_node", "godot_create_node",
    "godot_set_node_property", "godot_delete_node", "godot_attach_script", "godot_save_scene",
    "godot_open_scene", "godot_list_project_files", "godot_read_project_file", "godot_write_project_file",
    "godot_run_project", "godot_stop_project", "godot_get_output", "godot_get_errors",
    "godot_capture_game", "godot_send_input_action", "godot_call_node_method", "godot_git_status",
    "godot_git_diff", "godot_git_log", "godot_git_commit", "godot_git_push",
    "godot_extended_catalogue", "godot_extended_call", "godot_list_skills", "godot_read_skill",
    "godot_get_skill_context",
}

# Minimal stand-in for Tools_C mcp_runtime: same context() shape, no budget logic.
STUB_RUNTIME = """
def route_task(task, *, root):
    task = task.strip()
    if task.startswith(("godot-", "verification")):
        return [task]
    return ['godot-gameplay-implementation', 'godot-runtime-evidence']

def context(root, task, max_chars=60000, known_documents=None, requested_documents=()):
    owners = route_task(task, root=root)
    rows, seen = [], set()
    for name in owners:
        paths = ['docs/foundation.md', 'skills/%s/SKILL.md' % name]
        if name == owners[0]:
            paths += list(requested_documents)
        parts = []
        for path in paths:
            if path in seen:
                continue
            seen.add(path)
            parts.append('SOURCE: ' + path + chr(10) + chr(10) + (root / path).read_text(encoding='utf-8'))
        rows.append(dict(name=name, ok=True, content=(chr(10) * 2).join(parts), missing_documents=[], document_paths=paths))
    documents = [dict(path=p, sha256='0' * 64, characters=1, status='delivered') for p in sorted(seen)]
    return dict(ok=True, task=task, skills=rows, documents=documents, missing_documents=[],
                conditional_documents=[], receipts={}, routing=dict(owners=owners), error=None)
"""

def make_fixture(root: Path) -> tuple[Path, dict[str, str]]:
    project = root / "project"
    tools_c = root / "Tools_C"
    project.mkdir(parents=True)
    (project / "project.godot").write_text('[application]\nconfig/name="CI Godot Fixture"\n', encoding="utf-8")
    (project / "hello.txt").write_text("hello godot mcp\n", encoding="utf-8")
    (project / "large.txt").write_text("\x01" * 300_000, encoding="utf-8")
    (tools_c / "docs").mkdir(parents=True)
    (tools_c / "docs" / "foundation.md").write_text("# foundation\nCI contract\n", encoding="utf-8")
    skills = ("godot-project", "godot-asset-integration", "godot-gameplay-implementation",
              "godot-runtime-evidence", "verification")
    (tools_c / "manifest.json").write_text(json.dumps({
        "version": "4.4.5",
        "skills": [{"id": name, "path": f"skills/{name}/SKILL.md"} for name in skills]
    }), encoding="utf-8")
    (tools_c / "tools").mkdir()
    (tools_c / "tools/mcp_runtime.py").write_text(STUB_RUNTIME, encoding="utf-8")
    for name in skills:
        skill_dir = tools_c / "skills" / name
        skill_dir.mkdir(parents=True)
        (skill_dir / "SKILL.md").write_text(f"# {name}\nCI skill\n", encoding="utf-8")
    config = root / "godot-mcp.json"
    config.write_text(json.dumps({
        "schema_version": 1, "project_root": str(project),
        "editor_host": "127.0.0.1", "editor_port": 6262,
        "runtime_host": "127.0.0.1", "runtime_port": 6263,
        "godot_executable": None, "tools_c_root": str(tools_c), "max_file_bytes": 2000000,
    }), encoding="utf-8")
    env = os.environ.copy()
    env["CONSTANTINE_GODOT_MCP_CONFIG"] = str(config)
    env["TOOLS_C_ROOT"] = str(tools_c)
    return project, env

async def main() -> None:
    with tempfile.TemporaryDirectory(prefix="constantine-godot-ci-") as tmp:
        project, env = make_fixture(Path(tmp))
        # SMOKE_SERVER_COMMAND runs a delivered copy the standard way (run_godot_mcp.cmd);
        # SMOKE_EXPECT_ADAPTER_ROOT then proves which copy actually answered.
        command = os.environ.get("SMOKE_SERVER_COMMAND")
        params = (StdioServerParameters(command=command, args=[], env=env) if command
                  else StdioServerParameters(command=sys.executable, args=["-m", "godot_mcp.server"], env=env))
        async with stdio_client(params) as (read_stream, write_stream):
            async with ClientSession(read_stream, write_stream) as session:
                await session.initialize()
                tools = await session.list_tools()
                names = {tool.name for tool in tools.tools}
                missing = sorted(EXPECTED_TOOLS - names)
                assert not missing, f"Missing MCP tools: {missing}"
                skill_result = await session.call_tool("godot_list_skills", {})
                assert not skill_result.is_error, skill_result
                assert json.loads(skill_result.content[0].text)["verified"] is True, skill_result
                context = await session.call_tool("godot_get_skill_context", {"task": "Test a jump in Godot."})
                assert not context.is_error, context
                for name in ("godot-gameplay-implementation", "godot-runtime-evidence"):
                    assert name in skill_result.content[0].text
                    assert f"skills/{name}/SKILL.md" in context.content[0].text
                    direct = await session.call_tool("godot_read_skill", {"name": name})
                    assert not direct.is_error and f"# {name}" in direct.content[0].text
                list_result = await session.call_tool("godot_list_project_files", {"path": "res://", "recursive": False})
                assert not list_result.is_error, list_result
                oversized = await session.call_tool("godot_read_project_file", {"path": "res://large.txt"})
                assert oversized.is_error and "budget" in oversized.content[0].text, oversized
                after_error = await session.call_tool("godot_status", {})
                assert not after_error.is_error, after_error
                identity = json.loads(after_error.content[0].text)["adapter"]
                assert set(identity["features"]) >= {"manifest-catalog", "central-context", "headless-safe-addon"}, identity
                expected_root = os.environ.get("SMOKE_EXPECT_ADAPTER_ROOT")
                if expected_root:
                    for key in ("package_file", "skills_service_file"):
                        loaded = Path(identity[key]).resolve()
                        assert loaded.is_relative_to(Path(expected_root).resolve() / "src"), (key, loaded)
                    print("Delivered adapter answered from:", identity["package_file"])
                # Concurrent protocol traffic must keep request IDs/framing intact
                # while a normal tool error remains local to its own response.
                results = await asyncio.gather(
                    *(session.list_tools() for _ in range(40)),
                    session.call_tool("godot_inspect_node", {"node_path": ""}),
                )
                assert all({tool.name for tool in result.tools} >= EXPECTED_TOOLS for result in results[:-1])
                assert results[-1].is_error
                assert (await session.list_tools()).tools

        if os.environ.get("SMOKE_EXPECT_ADAPTER_ROOT"):
            sys.path.insert(0, str(Path(os.environ["SMOKE_EXPECT_ADAPTER_ROOT"]) / "src"))
        from godot_mcp.config import GodotSettings
        from godot_mcp.project_service import ProjectService
        service = ProjectService(GodotSettings(project_root=project))
        try:
            service.res_to_path("res://../escape.txt")
        except ValueError:
            pass
        else:
            raise AssertionError("res:// path traversal was not blocked")
        print(f"PASS: {len(EXPECTED_TOOLS)} Godot MCP tools registered; stdio initialize/list/call, 40 concurrent requests and post-error recovery succeeded.")

if __name__ == "__main__":
    asyncio.run(main())
