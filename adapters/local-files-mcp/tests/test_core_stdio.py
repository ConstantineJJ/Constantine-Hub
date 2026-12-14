"""Run the bundled acceptance check using the test environment's interpreter."""
import runpy
import sys
from pathlib import Path

import pytest


@pytest.mark.skipif(sys.platform != "win32", reason="Windows launcher")
def test_cmd(tmp_path):
    home = Path(__file__).resolve().parents[1]
    verify = runpy.run_path(str(home / "verify_install.py"))["verify"]
    package = tmp_path / "Hub installation"
    package.mkdir()
    launcher = (home / "run_local_files_mcp.cmd").read_text()
    launcher = launcher.replace(r"%HERE%.venv\Scripts\python.exe", sys.executable)
    launcher = launcher.replace("%~dp0src", str(home / "src"))
    (package / "run_local_files_mcp.cmd").write_text(launcher)
    verify(package)
