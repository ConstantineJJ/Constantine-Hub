"""Verify the Godot MCP adapter copy a user actually receives.

Run it from the delivered (unpacked or installed) adapter directory:

    python -I -B verify_install.py [--tools-c-root PATH] [--acceptance] [--self-test] [--json]

It imports godot_mcp only from the adjacent src directory, proves that path by
module __file__ (an editable install, CWD or PYTHONPATH cannot substitute another
copy), checks the adapter capabilities and bundled Godot addon, then checks the
configured Tools_C catalog through this exact copy. No network, Git or test
checkout is needed.

Exit codes keep a detected rollback apart from a machine that is not configured:
  0  OK
  1  ADAPTER_REGRESSION   stale or substituted adapter/addon (the updater rolls back)
  3  TOOLS_C_NOT_CONFIGURED  adapter OK; no Tools_C root to check against
  4  TOOLS_C_INCOMPLETE   adapter OK; the configured Tools_C catalog or router is broken
  5  VERIFY_ERROR         the check itself failed unexpectedly (never reported as a regression)
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parent
REQUIRED_FEATURES = {"manifest-catalog", "central-context", "headless-safe-addon"}
MIN_ADDON_VERSION = (0, 2, 0)
ADDON_FILES = ("plugin.cfg", "constantine_mcp_plugin.gd", "editor_bridge.gd", "runtime_bridge.gd",
               "launch_mode.gd", "bridge_transport.gd", "variant_codec.gd")
ACCEPTANCE_TASK = "Добавь действие прыжка в Godot и проверь сценарием"
ACCEPTANCE_SOURCES = ("skills/godot-gameplay-implementation/SKILL.md", "skills/godot-runtime-evidence/SKILL.md")


def _version(text: str | None) -> tuple[int, ...] | None:
    if not text or not re.fullmatch(r"\d+(?:\.\d+)*", text):
        return None
    return tuple(int(x) for x in text.split("."))


def _configured_tools_c(explicit: str | None) -> tuple[Path | None, str]:
    if explicit:
        return Path(explicit).expanduser().resolve(), "argument"
    config = Path(os.environ.get("CONSTANTINE_GODOT_MCP_CONFIG")
                  or Path(os.environ.get("APPDATA", Path.home())) / "ConstantineHub" / "godot-mcp.json")
    if config.is_file():
        try:
            value = json.loads(config.read_text(encoding="utf-8-sig")).get("tools_c_root")
        except (OSError, ValueError, AttributeError):
            value = None
        if value:
            return Path(value).expanduser().resolve(), f"config {config}"
    if os.environ.get("TOOLS_C_ROOT"):
        return Path(os.environ["TOOLS_C_ROOT"]).expanduser().resolve(), "TOOLS_C_ROOT"
    return None, "not configured"


def verify(tools_c_root: str | None = None, acceptance: bool = False) -> dict:
    report: dict = {"adapter_root": str(ROOT), "checks": [], "status": "OK"}

    def check(name: str, ok: bool, detail: str) -> bool:
        report["checks"].append({"check": name, "ok": ok, "detail": detail})
        return ok

    src = ROOT / "src"
    sys.path.insert(0, str(src))
    try:
        import godot_mcp  # noqa: PLC0415
        from godot_mcp import skills_service  # noqa: PLC0415
    except Exception as exc:  # A broken copy is a regression, never a pass.
        check("import", False, f"{type(exc).__name__}: {exc}")
        report["status"] = "ADAPTER_REGRESSION"
        return report
    package_file = Path(godot_mcp.__file__).resolve()
    service_file = Path(skills_service.__file__).resolve()
    report.update(package_file=str(package_file), skills_service_file=str(service_file),
                  adapter_version=getattr(godot_mcp, "__version__", None))
    ok = check("module_path", package_file.is_relative_to(src) and service_file.is_relative_to(src),
               f"godot_mcp={package_file}; skills_service={service_file}; expected under {src}")
    features = set(getattr(godot_mcp, "FEATURES", ()))
    ok &= check("features", REQUIRED_FEATURES <= features,
                f"present={sorted(features)}; missing={sorted(REQUIRED_FEATURES - features)}")
    addon = ROOT / "project-addon" / "addons" / "constantine_mcp"
    missing = [n for n in ADDON_FILES if not (addon / n).is_file()]
    cfg = (addon / "plugin.cfg").read_text(encoding="utf-8") if (addon / "plugin.cfg").is_file() else ""
    match = re.search(r'(?m)^\s*version\s*=\s*"([^"]+)"', cfg)
    addon_version = _version(match.group(1) if match else None)
    report["addon_version"] = match.group(1) if match else None
    ok &= check("addon", not missing and addon_version is not None and addon_version >= MIN_ADDON_VERSION,
                f"version={report['addon_version']}; missing={missing}")
    if not ok:
        report["status"] = "ADAPTER_REGRESSION"
        return report

    root, source = _configured_tools_c(tools_c_root)
    report["tools_c_root"] = str(root) if root else None
    report["tools_c_source"] = source
    if root is None or not root.is_dir():
        check("tools_c", False, f"Tools_C root not available ({source})")
        report["status"] = "TOOLS_C_NOT_CONFIGURED"
        return report
    from godot_mcp.config import GodotSettings  # noqa: PLC0415
    service = skills_service.GodotSkillsService(GodotSettings(ROOT, tools_c_root=root))
    try:
        listed = service.list_skills()
    except Exception as exc:
        check("catalog", False, f"{type(exc).__name__}: {exc}")
        report["status"] = "TOOLS_C_INCOMPLETE"
        return report
    names = sorted(row["name"] for row in listed["skills"])
    report.update(tools_c_version=listed.get("tools_c_version"), skills=names)
    if not check("catalog", listed["verified"],
                 f"skills={names}; expected_minimum={listed.get('expected_minimum')}; problems={listed.get('problems')}"):
        report["status"] = "TOOLS_C_INCOMPLETE"
        return report
    if acceptance and set(ACCEPTANCE_SOURCES) <= {f"skills/{n}/SKILL.md" for n in names}:
        try:
            content = service.context_for_task(ACCEPTANCE_TASK)["content"]
        except Exception as exc:
            content = ""
            check("acceptance", False, f"{type(exc).__name__}: {exc}")
        else:
            absent = [s for s in ACCEPTANCE_SOURCES if f"SOURCE: {s}" not in content]
            check("acceptance", not absent, f"task={ACCEPTANCE_TASK!r}; missing SOURCE blocks={absent}")
        if not report["checks"][-1]["ok"]:
            report["status"] = "TOOLS_C_INCOMPLETE"
    return report


EXIT = {"OK": 0, "ADAPTER_REGRESSION": 1, "TOOLS_C_NOT_CONFIGURED": 3, "TOOLS_C_INCOMPLETE": 4, "VERIFY_ERROR": 5}


def _utf8_streams() -> None:
    # A redirected Windows console defaults to the ANSI code page (cp1252), which
    # cannot print the Russian acceptance prompt. Never let output encoding decide a verdict.
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="backslashreplace")
        except (AttributeError, ValueError):
            pass


def main(argv: list[str] | None = None) -> int:
    _utf8_streams()
    try:
        return _main(argv)
    except SystemExit:
        raise
    except BaseException as exc:  # noqa: BLE001 - exit 1 is reserved for a detected regression
        print(f"VERIFY_ERROR {type(exc).__name__}: {exc}", file=sys.stderr)
        return EXIT["VERIFY_ERROR"]


def _main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--tools-c-root")
    parser.add_argument("--acceptance", action="store_true", help="also require both Godot profile documents for the jump prompt")
    parser.add_argument("--self-test", action="store_true", help="then run the bundled unit tests against this copy")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    report = verify(args.tools_c_root, args.acceptance)
    code = EXIT[report["status"]]
    if args.self_test and code in (0, 3):
        import unittest  # noqa: PLC0415
        if args.tools_c_root:
            os.environ.setdefault("TEST_TOOLS_C_ROOT", str(Path(args.tools_c_root).resolve()))
        suite = unittest.defaultTestLoader.discover(str(ROOT / "tests"), pattern="test_*.py", top_level_dir=str(ROOT / "tests"))
        result = unittest.TextTestRunner(stream=sys.stderr, verbosity=1).run(suite)
        report["self_test"] = {"run": result.testsRun, "failures": len(result.failures), "errors": len(result.errors),
                               "skipped": len(result.skipped)}
        if not result.wasSuccessful():
            report["status"], code = "ADAPTER_REGRESSION", 1
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        for row in report["checks"]:
            print(("PASS " if row["ok"] else "FAIL ") + row["check"] + ": " + row["detail"])
        print("STATUS " + report["status"])
    return code


if __name__ == "__main__":
    sys.exit(main())
