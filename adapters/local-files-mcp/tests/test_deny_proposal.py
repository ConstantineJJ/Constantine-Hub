"""PASS 3 design tests only. No configuration is loaded by the MCP server."""

import fnmatch
import json
from pathlib import Path, PureWindowsPath

import pytest

RULES = json.loads((Path(__file__).parents[1] / "DENY-PROPOSAL.json").read_text(encoding="utf-8"))


def denied(path):
    value = PureWindowsPath(path)
    if any(value.is_relative_to(PureWindowsPath(root)) for root in RULES["deny_paths"]):
        return True
    return any(
        fnmatch.fnmatchcase(part.rstrip(" .").casefold(), name.casefold())
        for part in value.parts
        for name in RULES["deny_components"]
    )


@pytest.mark.parametrize(
    "name",
    [
        "AUTH.JSON",
        "auth.json.bak",
        ".env.local",
        "a/.ssh/config",
        "example.PFX",
        "nested/Cookies-wal",
        "cert.key",
        "tokens.json",
        "Local State",
        "credentials.json",
        "id_ed25519",
        "token.json. ",
    ],
)
def test_precedence(name):
    # Synthetic lexical paths only. Never resolve or open a profile in these tests.
    parent = PureWindowsPath(r"Z:\fixture")
    child = parent / "allowed"
    item = child / name
    roots = [parent, child]
    assert any(item.is_relative_to(root) for root in roots)
    assert denied(item)
    assert denied(name)


def test_draft():
    assert RULES["status"] == "proposed_only"
    assert denied(RULES["deny_paths"][0])
    assert not denied("sessions/session.jsonl.zst")
    assert not denied("assets/tokenizer.json")
    assert not denied("tests/keymap.py")
