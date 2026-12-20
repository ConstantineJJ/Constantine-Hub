"""Black-box stdio tests. Metadata and identifiers are synthetic."""
from pathlib import Path
import json
import subprocess
import sys

ROOT = Path(__file__).parent / "reaper-mcp"
conf = json.loads((ROOT / "mcp.json").read_text(encoding="utf-8"))["mcpServers"]["reaper-mcp"]
endpoint = [sys.executable] + [s.replace("\x24{PLUGIN_ROOT}", str(ROOT)) for s in conf["args"]]


def call(method, params=None, n=1):
    req = dict(jsonrpc="2.0", method=method, params=params or {})
    if n is not None:
        req["id"] = n
    return json.dumps(req)


def run():
    data = {"openai/session": "chat-a", "openai/organization": "org-private", "openai/subject": "subject-private"}
    args = {"name": "reaper_probe", "arguments": {}, "_meta": data}
    batch = [call("tools/list"), call("initialize", {"protocolVersion": "2025-11-25"}),
             call("notifications/initialized", n=None), call("tools/list"),
             call("tools/call", {"name": "reaper_probe"}),
             call("tools/call", args), call("tools/call", args),
             call("tools/call", dict(args, _meta=dict(data, **{"openai/session": "chat-b"}))),
             call("tools/call", dict(args, _meta=dict(data, **{"openai/organization": "org-b"}))),
             call("tools/call", dict(args, arguments={"dot_id": "forged"})),
             call("tools/call", dict(args, name="show_dialogue")), call("events/subscribe"),
             "{", "!" * 17000, call("ping")]
    result = subprocess.run(endpoint, input="\n".join(batch)+"\n", text=True, capture_output=True,
                            timeout=5, check=True, cwd=ROOT)
    assert not result.stderr and not any(v in result.stdout for v in [*data.values(), "forged", "chat-b", "org-b"])
    out = [json.loads(v) for v in result.stdout.splitlines()]
    assert len(out) == 14 and out[0]["error"]["code"] == -32002
    assert out[1]["result"]["protocolVersion"] == "2025-11-25"
    assert [t["name"] for t in out[2]["result"]["tools"]] == ["reaper_probe"]
    info = [r["result"]["structuredContent"] for r in out[3:8]]
    assert info[0]["origin"] == "incomplete" and info[0]["process_local_marker"] is None
    assert info[1] == info[2] and len({d["process_local_marker"] for d in info[2:]}) == 3
    assert all(not d["office_access"] for d in info)
    assert [r["error"]["code"] for r in out[8:13]] == [-32602, -32602, -32601, -32700, -32700]
    assert out[-1]["result"] == {}
    return info[1]["process_local_marker"]


if __name__ == "__main__":
    assert run() != run()
    print("PASS Reaper MCP: two fresh stdio processes, 28 responses, no durable identifiers, no effects")
