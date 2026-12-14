from __future__ import annotations

import json
from pathlib import Path
import re
import subprocess
import sys

from .config import GodotSettings

PROJECT = "godot-project"
ASSET = "godot-asset-integration"
VERIFY = "verification"

# The trusted, configured Tools_C checkout uses top-level sibling imports.
# Isolate its module search path and cache from the long-lived MCP server.
_ROUTE = """
import json, sys
from pathlib import Path
root = Path(sys.argv[1])
sys.path.insert(0, str(root / "tools"))
from mcp_runtime import route_task
print(json.dumps(route_task(sys.stdin.read(), root=root)))
"""


def _route(root: Path, task: str) -> list[str]:
    try:
        result = subprocess.run(
            [sys.executable, "-I", "-B", "-S", "-X", "utf8", "-c", _ROUTE, str(root)],
            input=task, encoding="utf-8", capture_output=True, timeout=15, check=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        owners = json.loads(result.stdout)
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        raise RuntimeError("Tools_C routing failed. Check tools_c_root and run check.bat --self.") from exc
    if not isinstance(owners, list) or not all(isinstance(s, str) for s in owners):
        raise RuntimeError("Invalid Tools_C routing result")
    return owners


class GodotSkillsService:
    def __init__(self, settings: GodotSettings) -> None:
        self.root = settings.tools_c_root

    def _require_root(self) -> Path:
        if self.root is None or not self.root.is_dir():
            raise RuntimeError("Tools_C canonical root was not found. Configure tools_c_root.")
        return self.root.resolve()

    @staticmethod
    def _catalog(root: Path) -> dict[str, Path]:
        manifest = root / "manifest.json"
        if not manifest.is_file():
            # Legacy standalone skill folders and old adapter fixtures.
            return {n: root / "skills" / n / "SKILL.md" for n in (PROJECT, ASSET, VERIFY)}
        entries = json.loads(manifest.read_text(encoding="utf-8-sig"))["skills"]
        skills = {}
        for item in entries:
            name = item["id"]
            if name != VERIFY and not name.startswith("godot-"):
                continue
            if (not re.fullmatch(r"[a-z0-9-]+", name) or name in skills
                    or item["path"] != f"skills/{name}/SKILL.md"):
                raise ValueError(f"Invalid Tools_C skill entry: {name}")
            path = root / item["path"]
            if not path.resolve().is_relative_to(root):
                raise ValueError(f"Skill outside Tools_C root: {name}")
            skills[name] = path
        return skills

    def list_skills(self) -> dict:
        root = self._require_root()
        skills = self._catalog(root)
        items = []
        for name, file in skills.items():
            exists = file.is_file()
            items.append({"name": name, "file": str(file), "exists": exists,
                          "size_bytes": file.stat().st_size if exists else 0})
        foundation = root / "docs/foundation.md"
        return {
            "canonical_root": str(root),
            "foundation_contract": str(foundation),
            "foundation_exists": foundation.is_file(),
            "skills": items,
            "router_available": (root / "tools/mcp_runtime.py").is_file(),
            "verified": foundation.is_file() and {PROJECT, ASSET, VERIFY} <= skills.keys()
                        and all(item["exists"] for item in items),
        }

    @staticmethod
    def _content(root: Path, skills: dict[str, Path], names: list[str]) -> str:
        paths = [root / "docs/foundation.md"]
        for name in names:
            if name not in skills:
                raise ValueError(f"Unknown Godot skill: {name}")
            file = skills[name]
            paths.append(file)
            if name.startswith("godot-"):
                paths.extend(sorted((file.parent / "references").glob("*.md")))
        blocks = []
        for path in dict.fromkeys(paths):
            if not path.resolve().is_relative_to(root):
                raise ValueError("Document outside Tools_C root")
            blocks.append(f"SOURCE: {path.relative_to(root).as_posix()}\n\n{path.read_text(encoding='utf-8')}")
        return "\n\n".join(blocks)

    def read_skill(self, name: str) -> dict:
        root = self._require_root()
        skills = self._catalog(root)
        names = [name]
        if name in (PROJECT, ASSET) and VERIFY in skills and skills[VERIFY].is_file():
            names.append(VERIFY)
        return {"name": name, "canonical_root": str(root), "content": self._content(root, skills, names)}

    def context_for_task(self, task: str) -> dict:
        root = self._require_root()
        skills = self._catalog(root)
        text = task.strip().casefold()
        if (root / "tools/mcp_runtime.py").is_file():
            # Supply the engine scope for requests made directly to this bridge.
            scoped = task if text in skills or re.search(r"godot|годот|gdscript|\btscn\b", text) else "Godot " + task
            owners = _route(root, scoped)
            selected = [s for s in owners if s in skills]
            router = "Tools_C"
        else:
            # Only installations without the canonical router use the old fallback.
            selected = [text] if text in skills else []
            if not selected and any(t in text for t in ("glb", "asset", "import", "skeleton", "animation", "material", "mesh")):
                selected.append(ASSET)
            router = "legacy"
        names = list(dict.fromkeys([*selected, PROJECT, VERIFY]))
        return {"task": task, "skills": names, "canonical_root": str(root), "router": router,
                "content": self._content(root, skills, names)}
