"""C3: headless imports and automation runs must not fight for the bridge ports.

A user's open editor owns 6262 and a running game owns 6263. A headless import,
parse gate or scripted scenario started beside them used to log
"failed to listen" as ERROR, which Tools_C engine_check correctly reports as a
failed import. These tests hold both ports, run real Godot headless and require
a clean log and an unchanged project.godot.
"""
from pathlib import Path
import hashlib
import os
import re
import shutil
import socket
import subprocess
import tempfile
import unittest

ADDON = Path(__file__).resolve().parents[1] / "project-addon" / "addons" / "constantine_mcp"
GODOT = os.environ.get("GODOT_EXECUTABLE")
PROJECT = """config_version=5

[application]

config/name="ConHub C3 fixture"
run/main_scene="res://main.tscn"

[autoload]

ConstantineMCPRuntime="*res://addons/constantine_mcp/runtime_bridge.gd"

[editor_plugins]

enabled=PackedStringArray("res://addons/constantine_mcp/plugin.cfg")
"""
PROBE = """extends SceneTree
var frames := 0
func _process(_delta):
    frames += 1
    if frames == 30:
        print("C3_PROBE_DONE")
        quit(0)
    return false
"""


if os.environ.get("REQUIRE_GODOT") and not GODOT:
    raise RuntimeError("REQUIRE_GODOT is set but GODOT_EXECUTABLE is missing; engine tests must not be skipped")


def hold(port):
    sock = socket.socket()
    if os.name == "nt":
        # SO_REUSEADDR on Windows would let Godot bind the same port; hold it exclusively.
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
    else:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        sock.bind(("127.0.0.1", port))
    except OSError:
        sock.close()
        return None  # Already owned by something else: the condition under test holds anyway.
    sock.listen(1)
    return sock


@unittest.skipUnless(GODOT, "set GODOT_EXECUTABLE for engine regression")
class HeadlessLaunchModeTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="conhub-c3-")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        shutil.copytree(ADDON, self.root / "addons" / "constantine_mcp",
                        ignore=shutil.ignore_patterns("*.bak-*", "*.uid"))
        (self.root / "project.godot").write_text(PROJECT, encoding="utf-8")
        (self.root / "main.tscn").write_text('[gd_scene format=3]\n\n[node name="Main" type="Node2D"]\n', encoding="utf-8")
        (self.root / "probe.gd").write_text(PROBE, encoding="utf-8")
        self.godot(["--headless", "--editor", "--import"])  # Build the import cache with free ports.
        for port in (6262, 6263):
            sock = hold(port)
            if sock is not None:
                self.addCleanup(sock.close)

    def godot(self, args):
        return subprocess.run([GODOT, *args, "--path", str(self.root)], capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=180)

    def assert_clean(self, result):
        output = result.stdout + "\n" + result.stderr
        self.assertEqual(result.returncode, 0, output[-2000:])
        errors = re.findall(r"(?m)^.*(?:SCRIPT ERROR:|\bERROR:).*$", output)
        self.assertEqual(errors, [], output[-2000:])
        self.assertNotIn("Constantine MCP", output)  # Headless runs do not even try to listen.

    def project_hash(self):
        return hashlib.sha256((self.root / "project.godot").read_bytes()).hexdigest()

    def test_headless_import_with_occupied_ports_is_clean_and_keeps_settings(self):
        before = self.project_hash()
        self.assert_clean(self.godot(["--headless", "--editor", "--import"]))
        self.assertEqual(self.project_hash(), before)

    def test_headless_import_does_not_register_the_autoload(self):
        text = PROJECT.replace('[autoload]\n\nConstantineMCPRuntime="*res://addons/constantine_mcp/runtime_bridge.gd"\n\n', "")
        (self.root / "project.godot").write_text(text, encoding="utf-8")
        before = self.project_hash()
        self.assert_clean(self.godot(["--headless", "--editor", "--import"]))
        self.assertEqual(self.project_hash(), before)

    def test_headless_script_run_with_runtime_autoload_is_clean(self):
        result = self.godot(["--headless", "--script", "res://probe.gd"])
        self.assert_clean(result)
        self.assertIn("C3_PROBE_DONE", result.stdout)

    def test_headless_runtime_opt_in_reports_a_busy_port_as_warning(self):
        env = dict(os.environ, CONSTANTINE_MCP_RUNTIME_HEADLESS="1")
        result = subprocess.run([GODOT, "--headless", "--script", "res://probe.gd", "--path", str(self.root)],
                                capture_output=True, text=True, encoding="utf-8", errors="replace",
                                timeout=180, env=env)
        output = result.stdout + "\n" + result.stderr
        self.assertEqual(result.returncode, 0, output[-2000:])
        self.assertNotRegex(output, r"(?m)^.*\bERROR:.*Constantine")
        self.assertRegex(output, r"WARNING: Constantine MCP runtime bridge is inactive: 127\.0\.0\.1:6263")


class LaunchModeSourceTests(unittest.TestCase):
    """Static guards so a later edit cannot silently restore the old behaviour."""

    def test_bridges_never_report_port_failures_as_errors(self):
        for name in ("editor_bridge.gd", "runtime_bridge.gd"):
            text = (ADDON / name).read_text(encoding="utf-8")
            self.assertNotIn("push_error(\"Constantine MCP", text, name)
            self.assertIn("LaunchMode.", text, name)

    def test_plugin_skips_bridge_and_autoload_outside_interactive_editor(self):
        text = (ADDON / "constantine_mcp_plugin.gd").read_text(encoding="utf-8")
        guard = text.index("editor_bridge_allowed()")
        self.assertLess(guard, text.index("EDITOR_BRIDGE.new()"))
        self.assertLess(guard, text.index("add_autoload_singleton"))
        mode = (ADDON / "launch_mode.gd").read_text(encoding="utf-8")
        self.assertIn('DisplayServer.get_name() == "headless"', mode)
        self.assertIn('has("--import")', mode)


if __name__ == "__main__":
    unittest.main()
