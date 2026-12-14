"""Switch just the command scalar of the existing Local Files tunnel on Windows."""

import argparse
import ctypes
import json
import os
from pathlib import Path
import re
import socket
import stat
import tempfile
import time

import yaml


def scalar(text, name):
    lines = list(re.finditer(r"(?m)^[ \t]*" + name + r"[ \t]*:[ \t]*", text))
    if len(lines) != 1:
        raise ValueError(f"Expected a single {name} field.")
    start = lines[0].end()
    # Restrict edits to one unambiguous, single-line scalar. Never dump a profile.
    tokens = [t for t in yaml.scan(text) if isinstance(t, yaml.ScalarToken)
              and t.start_mark.index == start]
    if len(tokens) != 1 or tokens[0].style not in (None, "'", '"'):
        raise ValueError(f"Unsupported {name} field.")
    token = tokens[0]
    if token.start_mark.line != token.end_mark.line:
        raise ValueError(f"Multiline {name} is unsupported.")
    return start, token.end_mark.index, token.value


def port_open(port):
    with socket.socket() as sock:
        # A closed Windows loopback port can take ~2 s to return WSAECONNREFUSED.
        sock.settimeout(6)
        try:
            sock.connect(("127.0.0.1", port))
        except ConnectionRefusedError:
            return False
    return True


def replace_profile(profile, before, after):
    # ReplaceFileW preserves the original DACL. Do not retain a credential-bearing backup.
    with tempfile.NamedTemporaryFile(dir=profile.parent, delete=False) as f:
        temp = Path(f.name)
    try:
        temp.write_bytes(after)
        if profile.read_bytes() != before:
            raise ValueError("Profile changed during setup. Retry.")
        replace = ctypes.WinDLL("kernel32", use_last_error=True).ReplaceFileW
        replace.argtypes = [ctypes.c_wchar_p] * 3 + [ctypes.c_ulong, ctypes.c_void_p, ctypes.c_void_p]
        replace.restype = ctypes.c_int
        if not replace(str(profile), str(temp), None, 0, None, None):
            raise ctypes.WinError(ctypes.get_last_error())
    finally:
        temp.unlink(missing_ok=True)


def switch(profile, package, rollback=False, wait=300):
    if (profile.name.lower() != "constantine-files.yaml" or
            profile.lstat().st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT):
        raise ValueError("Expected the existing constantine-files.yaml profile.")
    before = profile.read_bytes()
    text = before.decode("utf-8-sig")
    start, end, command = scalar(text, "command")
    address = scalar(text, "listen_addr")[2]
    if not re.fullmatch(r"127\.0\.0\.1:[1-9][0-9]{0,4}", address):
        raise ValueError("Expected a loopback listener.")
    port = int(address.split(":")[1])
    target = package / "run_local_files_mcp.cmd"
    current = Path(command)
    record = profile.with_suffix(".previous-command.json")
    if not re.fullmatch(r"[a-zA-Z]:[\\/][^\r\n]*", command) or current.name.lower() != target.name:
        raise ValueError("Unrecognized Local Files command.")
    if rollback:
        old = json.loads(record.read_text(encoding="utf-8"))
        if current != target or old["target"] != target.as_posix():
            raise ValueError("Profile does not match the recorded switch.")
        replacement = old["scalar"]
        if not isinstance(replacement, str) or len(replacement.splitlines()) != 1:
            raise ValueError("Invalid rollback scalar.")
        previous = scalar("command: " + replacement, "command")
        if previous[1] != len("command: " + replacement):
            raise ValueError("Invalid rollback record.")
        expected = Path(previous[2])
    else:
        if current == target:
            print("Already using the bundled launcher.")
            return
        if not current.is_file():
            raise ValueError("Original launcher is missing. Cannot guarantee rollback.")
        expected = target
        replacement = json.dumps(target.as_posix(), ensure_ascii=False)
        old = {"scalar": text[start:end], "target": target.as_posix()}
    if (not re.fullmatch(r"[a-zA-Z]:[\\/][^\r\n]*", str(expected)) or
            expected.name.lower() != target.name or not expected.is_file()):
        raise ValueError("Requested launcher does not exist.")
    updated = text[:start] + replacement + text[end:]
    if Path(scalar(updated, "command")[2]) != expected:
        raise ValueError("Could not verify the new command.")
    encoding = "utf-8-sig" if before.startswith(b"\xef\xbb\xbf") else "utf-8"
    if port_open(port):
        print("READY. In ConHub stop ONLY Local Files MCP. Waiting up to five minutes.", flush=True)
        deadline = time.monotonic() + wait
        while port_open(port):
            if time.monotonic() >= deadline:
                raise TimeoutError("Local Files is still running. No switch made.")
            time.sleep(0.5)
    if not rollback:
        if record.exists():
            if json.loads(record.read_text(encoding="utf-8")) != old:
                raise ValueError("Existing rollback record differs. Inspect it first.")
        else:
            with record.open("x", encoding="utf-8") as f:
                json.dump(old, f)
    if port_open(port):
        raise ValueError("Listener restarted. No switch made.")
    replace_profile(profile, before, updated.encode(encoding))
    print("Previous launcher restored." if rollback else "Bundled Local Files selected.")
    print("Start Local Files MCP in ConHub now.")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("package", type=Path)
    parser.add_argument("--rollback", action="store_true")
    args = parser.parse_args()
    base = Path(os.environ.get("TUNNEL_CLIENT_PROFILE_DIR") or Path(os.environ["APPDATA"]) / "tunnel-client")
    profile = Path(os.environ.get("TUNNEL_CLIENT_PROFILE_FILE") or base / "constantine-files.yaml")
    if not args.rollback:
        from local_files_mcp.config import load_settings

        settings = load_settings()
        print(f"Configuration valid. Existing roots: {len(settings.allowed_roots)}.")
    switch(profile, args.package, args.rollback)


if __name__ == "__main__":
    try:
        main()
    except yaml.YAMLError:
        raise SystemExit("Cannot parse profile. No profile contents logged.") from None
    except (UnicodeError, json.JSONDecodeError):
        raise SystemExit("Cannot decode profile or rollback record.") from None
    except (ValueError, KeyError, OSError) as exc:
        raise SystemExit(f"Local Files switch stopped: {exc}") from None
