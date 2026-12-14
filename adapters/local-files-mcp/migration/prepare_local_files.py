"""Prepare the installed package without changing the existing profile or file rules."""
import argparse
from pathlib import Path
import subprocess
import sys


def running_package():
    # Windows PowerShell is used only to look up the running application's location.
    query = (
        "[Console]::OutputEncoding=[Text.Encoding]::UTF8; "
        "Get-Process -Name ConstantineHub -ErrorAction SilentlyContinue | "
        "Select-Object -ExpandProperty Path"
    )
    paths = subprocess.check_output(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", query],
        encoding="utf-8-sig",
    ).splitlines()
    if len(paths) != 1 or not Path(paths[0]).is_file():
        raise SystemExit("Start exactly one ConHub instance first.")
    return Path(paths[0]).parent / "adapters" / "local-files-inspection"


def prepare(package, rollback):
    python = package / ".venv" / "Scripts" / "python.exe"
    if not rollback:
        for name in ("verify_install.py", "run_local_files_mcp.cmd", "pyproject.toml"):
            if not (package / name).is_file():
                raise SystemExit("Install ConHub 0.7.0 or later first.")
        print("Preparing the bundled Local Files package. Keep the existing bridge running.", flush=True)
        if not python.is_file():
            subprocess.run([sys.executable, "-I", "-m", "venv", package / ".venv"], check=True)
        base = [python, "-B", "-I"]
        subprocess.run(base + ["-c", "import struct,sys; sys.exit(0 if sys.version_info >= (3,10) and struct.calcsize('P') == 8 else 1)"], check=True)
        subprocess.run(base + ["-m", "pip", "--disable-pip-version-check", "install", "-e",
                               str(package) + "[inspection]"], check=True)
        subprocess.run(base + ["-m", "pip", "check"], check=True)
        subprocess.run(base + [package / "verify_install.py"], check=True, timeout=100)
    tool = Path(__file__).with_name("switch_local_files.py")
    subprocess.run([python, "-I", "-B", tool, package] + (["--rollback"] if rollback else []), check=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--rollback", action="store_true")
    args = parser.parse_args()
    try:
        prepare(running_package(), args.rollback)
    except (OSError, subprocess.SubprocessError) as exc:
        raise SystemExit(f"Local Files preparation stopped: {exc}") from None
