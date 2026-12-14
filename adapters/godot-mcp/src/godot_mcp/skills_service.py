from __future__ import annotations

import json
from pathlib import Path
import re
import subprocess
import sys
from typing import Any

from .config import GodotSettings

PROJECT = "godot-project"
ASSET = "godot-asset-integration"
GAME = "godot-gameplay-implementation"
RUNTIME = "godot-runtime-evidence"
VERIFY = "verification"
LEGACY_SKILLS = (PROJECT, ASSET, VERIFY)

# Minimum Godot owners a manifest of a given Tools_C version must declare. This is a
# floor used to detect a truncated or downgraded catalog, never the catalog source:
# the catalog is always read from manifest.json, so future godot-* owners appear.
REQUIRED_SINCE: tuple[tuple[tuple[int, ...], frozenset[str]], ...] = (
    ((4, 4, 5), frozenset({PROJECT, ASSET, GAME, RUNTIME, VERIFY})),
    ((0,), frozenset({PROJECT, ASSET, VERIFY})),
)
MAX_CONTEXT_CHARS = 200_000
MAX_RESULT_BYTES = 1_048_576
CONTEXT_TIMEOUT = 30

# The configured Tools_C checkout is trusted operator configuration and supplies the
# executable router. It runs isolated (-I -S): no user site, no PYTHONPATH, no CWD
# imports. The request travels as JSON on stdin; no path or code comes from the client.
_CONTEXT = r"""
import json, sys
from pathlib import Path
root = Path(sys.argv[1])
sys.path.insert(0, str(root / "tools"))
request = json.loads(sys.stdin.read())
import mcp_runtime
try:
    result = mcp_runtime.context(
        root, request["task"], max_chars=request["max_chars"],
        known_documents=request["known_documents"] or None,
        requested_documents=tuple(request["requested_documents"] or ()),
    )
except ValueError as exc:
    print(json.dumps({"__tools_c_error__": "E_REQUEST", "message": str(exc)}, ensure_ascii=False))
    sys.exit(2)
print(json.dumps(result, ensure_ascii=False))
"""


class ToolsCError(RuntimeError):
    """A configured Tools_C installation is broken; never hidden behind legacy mode."""


def _version(text: Any) -> tuple[int, ...] | None:
    if not isinstance(text, str) or not re.fullmatch(r"\d+(?:\.\d+){0,3}", text.strip()):
        return None
    return tuple(int(x) for x in text.strip().split("."))


def required_for(version: tuple[int, ...] | None) -> frozenset[str]:
    for floor, names in REQUIRED_SINCE:
        if version is not None and version >= floor:
            return names
    return REQUIRED_SINCE[-1][1]


def run_central_context(root: Path, task: str, *, max_chars: int = 60_000,
                        known_documents: dict[str, str] | None = None,
                        requested_documents: list[str] | tuple[str, ...] | None = None) -> dict:
    request = json.dumps({"task": task, "max_chars": max_chars,
                          "known_documents": known_documents or {},
                          "requested_documents": list(requested_documents or ())}, ensure_ascii=False)
    try:
        result = subprocess.run(
            [sys.executable, "-I", "-B", "-S", "-X", "utf8", "-c", _CONTEXT, str(root)],
            input=request, encoding="utf-8", capture_output=True, timeout=CONTEXT_TIMEOUT,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise ToolsCError(f"Tools_C context process failed: {exc}") from exc
    try:
        payload = json.loads(result.stdout) if result.stdout.strip() else None
    except ValueError:
        payload = None
    if isinstance(payload, dict) and payload.get("__tools_c_error__") == "E_REQUEST":
        raise ValueError(f"Tools_C rejected the context request: {payload.get('message')}")
    if result.returncode != 0 or not isinstance(payload, dict):
        tail = (result.stderr or result.stdout or "").strip().splitlines()[-3:]
        raise ToolsCError("Tools_C context failed (exit %s): %s. Check tools_c_root and run check.bat --self."
                          % (result.returncode, " | ".join(tail) or "no output"))
    for key, kind in (("ok", bool), ("skills", list), ("documents", list), ("routing", dict)):
        if not isinstance(payload.get(key), kind):
            raise ToolsCError(f"Invalid Tools_C context result: field {key!r}")
    return payload


def _bounded(result: dict) -> dict:
    size = len(json.dumps(result, ensure_ascii=False).encode("utf-8"))
    if size > MAX_RESULT_BYTES:
        raise ToolsCError(f"Skill context result is {size} bytes, above the 1 MiB MCP budget; "
                          "lower max_chars and continue with receipts")
    return result


class GodotSkillsService:
    def __init__(self, settings: GodotSettings) -> None:
        self.root = settings.tools_c_root

    def _require_root(self) -> Path:
        if self.root is None or not self.root.is_dir():
            raise RuntimeError("Tools_C canonical root was not found. Configure tools_c_root.")
        return self.root.resolve()

    @staticmethod
    def _catalog(root: Path) -> dict[str, Any]:
        """Godot owners plus verification from manifest.json, or an explicit legacy mode."""
        manifest = root / "manifest.json"
        if not manifest.is_file():
            return {"mode": "legacy", "version": None,
                    "skills": {n: root / "skills" / n / "SKILL.md" for n in LEGACY_SKILLS},
                    "required": frozenset(LEGACY_SKILLS)}
        try:
            data = json.loads(manifest.read_text(encoding="utf-8-sig"))
            entries = data["skills"]
            if not isinstance(entries, list):
                raise TypeError("skills is not a list")
        except (OSError, ValueError, KeyError, TypeError) as exc:
            raise ToolsCError(f"Tools_C manifest.json is unreadable or malformed: {exc}") from exc
        skills: dict[str, Path] = {}
        for item in entries:
            if not isinstance(item, dict) or not isinstance(item.get("id"), str):
                raise ToolsCError(f"Invalid Tools_C skill entry: {item!r}")
            name = item["id"]
            if name != VERIFY and not name.startswith("godot-"):
                continue
            if (not re.fullmatch(r"[a-z0-9-]+", name) or name in skills
                    or item.get("path") != f"skills/{name}/SKILL.md"):
                raise ToolsCError(f"Invalid or duplicate Tools_C skill entry: {name}")
            path = root / item["path"]
            if not path.resolve().is_relative_to(root):
                raise ToolsCError(f"Skill outside Tools_C root: {name}")
            skills[name] = path
        version = _version(data.get("version"))
        return {"mode": "manifest", "version": data.get("version"), "skills": skills,
                "required": required_for(version)}

    def list_skills(self) -> dict:
        root = self._require_root()
        catalog = self._catalog(root)
        skills = catalog["skills"]
        items = []
        for name, file in skills.items():
            exists = file.is_file()
            items.append({"name": name, "file": str(file), "exists": exists,
                          "size_bytes": file.stat().st_size if exists else 0})
        foundation = root / "docs/foundation.md"
        router = (root / "tools/mcp_runtime.py").is_file()
        problems = []
        if not foundation.is_file():
            problems.append("docs/foundation.md is missing")
        missing_entries = sorted(catalog["required"] - skills.keys())
        if missing_entries:
            problems.append("manifest lacks required Godot owners for Tools_C %s: %s"
                            % (catalog["version"], ", ".join(missing_entries)))
        missing_files = sorted(i["name"] for i in items if not i["exists"])
        if missing_files:
            problems.append("SKILL.md missing for: " + ", ".join(missing_files))
        if catalog["mode"] == "manifest" and not router:
            problems.append("tools/mcp_runtime.py is missing; this Tools_C version requires its router")
        if catalog["mode"] == "legacy":
            problems.append("legacy installation without manifest.json; catalog completeness cannot be verified")
        return {
            "canonical_root": str(root),
            "catalog_source": catalog["mode"],
            "tools_c_version": catalog["version"],
            "foundation_contract": str(foundation),
            "foundation_exists": foundation.is_file(),
            "skills": items,
            "expected_minimum": sorted(catalog["required"]),
            "router_available": router,
            "problems": problems,
            "verified": not problems,
        }

    @staticmethod
    def _legacy_content(root: Path, skills: dict[str, Path], names: list[str]) -> str:
        blocks = []
        for path in dict.fromkeys([root / "docs/foundation.md", *(skills[n] for n in names)]):
            if not path.is_file():
                raise FileNotFoundError(f"Canonical Tools_C document is missing: {path.relative_to(root).as_posix()}")
            blocks.append(f"SOURCE: {path.relative_to(root).as_posix()}\n\n{path.read_text(encoding='utf-8')}")
        return "\n\n".join(blocks)

    def _scoped_catalog(self) -> tuple[Path, dict[str, Any]]:
        root = self._require_root()
        catalog = self._catalog(root)
        if catalog["mode"] == "manifest" and not (root / "tools/mcp_runtime.py").is_file():
            raise ToolsCError("Tools_C manifest present but tools/mcp_runtime.py is missing; "
                              "refusing to fall back to legacy routing")
        return root, catalog

    def read_skill(self, name: str) -> dict:
        root, catalog = self._scoped_catalog()
        skills = catalog["skills"]
        if name not in skills:
            raise ValueError(f"Unknown Godot skill: {name}")
        if not skills[name].is_file():
            raise FileNotFoundError(f"Canonical Tools_C skill is missing: {name}")
        with_verify = name in (PROJECT, ASSET) and VERIFY in skills and skills[VERIFY].is_file()
        if catalog["mode"] == "legacy":
            names = [name, VERIFY] if with_verify else [name]
            return {"name": name, "canonical_root": str(root), "router": "legacy",
                    "content": self._legacy_content(root, skills, names)}
        extra = ["skills/verification/SKILL.md"] if with_verify else []
        central = run_central_context(root, name, max_chars=MAX_CONTEXT_CHARS, requested_documents=extra)
        return _bounded({
            "name": name, "canonical_root": str(root), "router": "Tools_C",
            "ok": central["ok"], "content": self._joined(central),
            "documents": central["documents"], "missing_documents": central.get("missing_documents", []),
            "conditional_documents": central.get("conditional_documents", []),
        })

    @staticmethod
    def _joined(central: dict) -> str:
        # Tools_C already emits each shared document once across owners; keep that order.
        return "\n\n".join(row["content"] for row in central["skills"]
                           if isinstance(row, dict) and row.get("content"))

    def context_for_task(self, task: str, max_chars: int = 60_000,
                         known_documents: dict[str, str] | None = None,
                         requested_documents: list[str] | None = None) -> dict:
        if not isinstance(task, str) or not task.strip():
            raise ValueError("task must be a non-empty string")
        max_chars = max(1, min(int(max_chars), MAX_CONTEXT_CHARS))
        root, catalog = self._scoped_catalog()
        skills = catalog["skills"]
        text = task.strip().casefold()
        if catalog["mode"] == "legacy":
            selected = [text] if text in skills else []
            if not selected and any(t in text for t in ("glb", "asset", "import", "skeleton", "animation", "material", "mesh")):
                selected.append(ASSET)
            names = list(dict.fromkeys([*selected, PROJECT, VERIFY]))
            return _bounded({"task": task, "skills": names, "canonical_root": str(root), "router": "legacy",
                             "ok": True, "status": "LEGACY",
                             "warning": "Legacy Tools_C without manifest.json; routing is the old keyword fallback",
                             "content": self._legacy_content(root, skills, names)})
        # Requests sent straight to the Godot bridge carry an implied engine scope.
        # Prefix only; negations and explicit owner IDs stay untouched.
        scoped = task if text in skills or re.search(r"godot|годот|gdscript|\btscn\b", text) else "Godot " + task
        central = run_central_context(root, scoped, max_chars=max_chars, known_documents=known_documents,
                                      requested_documents=requested_documents)
        routing = central["routing"]
        owners = [o for o in routing.get("owners", []) if isinstance(o, str)]
        delivered = [row["name"] for row in central["skills"] if isinstance(row, dict) and isinstance(row.get("name"), str)]
        if not owners:
            status = "NO_ROUTE"
        elif central["ok"]:
            status = "COMPLETE"
        else:
            status = "INCOMPLETE"
        result: dict[str, Any] = {
            "task": task, "routed_task": scoped, "canonical_root": str(root), "router": "Tools_C",
            "tools_c_version": catalog["version"],
            "ok": central["ok"], "status": status,
            "skills": delivered,
            "godot_scope": [o for o in owners if o in skills],
            "handoff_owners": [o for o in owners if o not in skills],
            "skill_rows": [{k: row.get(k) for k in ("name", "ok", "missing_documents", "document_paths")}
                           for row in central["skills"] if isinstance(row, dict)],
            "routing": routing,
            "documents": central["documents"],
            "missing_documents": central.get("missing_documents", []),
            "conditional_documents": central.get("conditional_documents", []),
            "receipts": central.get("receipts", {}),
            "error": central.get("error"),
            "content": self._joined(central),
        }
        for key in ("candidates", "clarify", "status_scope", "execution_status", "acceptance_status",
                    "receipt_scope", "delivery", "skill_usage", "verification_mode"):
            if key in central:
                result[key] = central[key]
        if result["handoff_owners"]:
            result["handoff_note"] = ("Owners outside the Godot bridge scope were routed by Tools_C. "
                                      "Their stages are not executed here; continue them with their own tools.")
        if status == "NO_ROUTE":
            # Orientation only: ok stays false and candidates are not loaded skills.
            reference = run_central_context(root, PROJECT, max_chars=max_chars)
            result["fallback_reference"] = [PROJECT]
            result["content"] = self._joined(reference)
            result["reference_documents"] = reference["documents"]
        return _bounded(result)
