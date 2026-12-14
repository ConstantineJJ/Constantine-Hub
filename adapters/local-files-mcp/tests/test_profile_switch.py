"""Synthetic Windows profiles only. Never open the operator's real profile."""
import importlib.util
import json
from pathlib import Path
import sys

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows profile switch")
spec = importlib.util.spec_from_file_location(
    "switch_tool", Path(__file__).resolve().parents[1] / "migration" / "switch_local_files.py"
)
tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tool)


@pytest.fixture()
def pair(tmp_path, monkeypatch):
    monkeypatch.setattr(tool, "port_open", lambda port: False)
    first = tmp_path / "previous" / "run_local_files_mcp.cmd"
    second = tmp_path / "installed" / "run_local_files_mcp.cmd"
    for launcher in (first, second):
        launcher.parent.mkdir()
        launcher.write_text("rem fixture")
    return tmp_path / "constantine-files.yaml", first, second


@pytest.mark.parametrize("quote", ["plain", "single", "double"])
@pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig"])
def test_round_trip(pair, quote, encoding):
    profile, first, second = pair
    value = {"plain": first.as_posix(), "single": f"'{first.as_posix()}'",
             "double": json.dumps(str(first))}[quote]
    tpl = ("tunnel_id: unchanged\r\nmcp:\r\n  command: %s  # keep\r\n"
           "listen_addr: 127.0.0.1:8081\r\nother: synthetic-private-value\r\n")
    before = (tpl % value).encode(encoding)
    profile.write_bytes(before)
    tool.switch(profile, second.parent)
    tool.switch(profile, second.parent)
    assert profile.read_bytes() == (tpl % json.dumps(second.as_posix(), ensure_ascii=False)).encode(encoding)
    assert "synthetic-private-value" not in profile.with_suffix(".previous-command.json").read_text()
    tool.switch(profile, second.parent, rollback=True)
    assert profile.read_bytes() == before


def test_reject_ambiguous_live_or_changed(pair, monkeypatch):
    profile, first, second = pair
    text = f"command: {first.as_posix()}\nlisten_addr: 127.0.0.1:8081\n"
    profile.write_text(text + "command: other")
    with pytest.raises(ValueError):
        tool.switch(profile, second.parent)
    profile.write_text(text)
    monkeypatch.setattr(tool, "port_open", lambda port: True)
    with pytest.raises(TimeoutError):
        tool.switch(profile, second.parent, wait=0)
    assert profile.read_text() == text

    def changed(port):
        profile.write_text(text + "# updated")
        return False

    monkeypatch.setattr(tool, "port_open", changed)
    with pytest.raises(ValueError, match="changed"):
        tool.switch(profile, second.parent)
    assert profile.read_text() == text + "# updated"


def test_reject_unavailable_launcher(pair):
    profile, first, second = pair
    text = f"command: {first.as_posix()}\nlisten_addr: 127.0.0.1:8081\n"
    profile.write_text(text)
    with pytest.raises(ValueError, match="does not exist"):
        tool.switch(profile, second.parent / "missing")
    assert profile.read_text() == text


def test_local_listener_transition():
    with tool.socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
        listener.listen()
        assert tool.port_open(port)
    assert not tool.port_open(port)
