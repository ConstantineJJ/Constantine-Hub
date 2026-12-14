"""C4: verify_install.py exit codes and robustness on a redirected Windows console."""
import os
from pathlib import Path
import subprocess
import sys
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / "verify_install.py"


class VerifyInstallTests(unittest.TestCase):
    def run_script(self, *args, encoding="cp1252"):
        env = dict(os.environ, PYTHONIOENCODING=encoding,
                   CONSTANTINE_GODOT_MCP_CONFIG=str(Path(__file__).parent / "absent.json"))
        env.pop("TOOLS_C_ROOT", None)
        return subprocess.run([sys.executable, "-B", str(SCRIPT), *args], capture_output=True, env=env, timeout=120)

    def test_unconfigured_machine_is_not_a_regression(self):
        result = self.run_script()
        self.assertEqual(result.returncode, 3, result.stdout + result.stderr)

    def test_cyrillic_acceptance_output_survives_an_ansi_console(self):
        root = os.environ.get("TEST_TOOLS_C_ROOT")
        if not root:
            self.skipTest("Set TEST_TOOLS_C_ROOT for the acceptance prompt")
        result = self.run_script("--tools-c-root", root, "--acceptance")
        self.assertEqual(result.returncode, 0, (result.stdout + result.stderr).decode("utf-8", "replace"))
        self.assertIn("Добавь".encode("utf-8"), result.stdout)

    def test_unexpected_failure_is_exit_5_not_regression(self):
        result = self.run_script("--tools-c-root", str(SCRIPT))  # a file, not a directory
        self.assertEqual(result.returncode, 3, result.stdout + result.stderr)
        code = ("import importlib.util,sys; s=importlib.util.spec_from_file_location('v', sys.argv[1]);"
                "m=importlib.util.module_from_spec(s); s.loader.exec_module(m);"
                "m.verify=lambda *a, **k: 1/0; sys.exit(m.main([]))")
        broken = subprocess.run([sys.executable, "-B", "-c", code, str(SCRIPT)], capture_output=True, timeout=120)
        self.assertEqual(broken.returncode, 5, broken.stdout + broken.stderr)


if __name__ == "__main__":
    unittest.main()
