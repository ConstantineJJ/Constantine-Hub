"""Reaper C0 diagnostic only. No Office state, storage, network or command execution."""
import hashlib
import hmac
import json
import secrets
import sys

MAX_LINE = 16384
VERSIONS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
KEYS = ("openai/subject", "openai/organization", "openai/session")
TOOL = {
    "name": "reaper_probe",
    "description": "Check for ChatGPT context metadata. No access to the desktop, messages or files. Never grants access.",
    "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    "annotations": {"readOnlyHint": True, "openWorldHint": False, "destructiveHint": False},
}


class Probe:
    def __init__(self):
        self.key = secrets.token_bytes(32)
        self.initialized = False
        self.ready = False

    def inspect(self, meta):
        fields = {}
        for key in KEYS:
            value = meta.get(key)
            fields[key] = isinstance(value, str) and 0 < len(value.strip()) <= 1024
        # The comparison expires with this process. Never emit raw IDs or a stable hash.
        marker = None
        if all(fields.values()):
            data = json.dumps([meta[k] for k in KEYS], ensure_ascii=True).encode("ascii")
            marker = hmac.new(self.key, data, hashlib.sha256).hexdigest()[:24]
        return {
            "metadata_present": fields, "process_local_marker": marker,
            "origin": "unverified" if marker else "incomplete",
            "office_access": False, "events": "unavailable_over_stdio",
        }

    def dispatch(self, req):
        def error(code, message):
            return {"jsonrpc": "2.0", "id": request_id, "error": {"code": code, "message": message}}

        request_id = None
        if not isinstance(req, dict) or req.get("jsonrpc") != "2.0" or not isinstance(req.get("method"), str):
            return error(-32600, "Invalid Request")
        method = req["method"]
        if "id" not in req:
            if method == "notifications/initialized" and self.initialized:
                self.ready = True
            return None
        if type(req["id"]) not in (str, int):
            return error(-32600, "Invalid id")
        request_id = req["id"]
        params = req.get("params", {})
        if not isinstance(params, dict):
            return error(-32602, "Invalid params")
        if method == "initialize":
            if self.initialized:
                return error(-32600, "Already initialized")
            version = params.get("protocolVersion")
            if not isinstance(version, str):
                return error(-32602, "Missing protocol version")
            self.initialized = True
            result = {"protocolVersion": version if version in VERSIONS else VERSIONS[0],
                      "capabilities": {"tools": {}},
                      "serverInfo": {"name": "reaper-mcp", "version": "0.1.0"}}
        elif method == "ping":
            result = {}
        elif not self.ready:
            return error(-32002, "Not initialized")
        elif method == "tools/list":
            result = {"tools": [TOOL]}
        elif method == "tools/call":
            meta = params.get("_meta", {})
            if (params.get("name") != TOOL["name"] or params.get("arguments", {}) != {}
                    or not isinstance(meta, dict) or set(params) - {"name", "arguments", "_meta"}):
                return error(-32602, "Invalid tool or arguments")
            data = self.inspect(meta)
            result = {"content": [{"type": "text", "text": json.dumps(data)}], "structuredContent": data}
        else:
            return error(-32601, "Method not found")
        return {"jsonrpc": "2.0", "id": request_id, "result": result}


def main():
    server = Probe()
    while line := sys.stdin.buffer.readline(MAX_LINE + 1):
        try:
            if len(line) > MAX_LINE:
                while line and not line.endswith(b"\n"):
                    line = sys.stdin.buffer.readline(MAX_LINE + 1)
                raise ValueError()
            reply = server.dispatch(json.loads(line.decode("utf-8")))
        except (ValueError, RecursionError):
            reply = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}}
        if reply is not None:
            print(json.dumps(reply, ensure_ascii=True, separators=(",", ":")), flush=True)


if __name__ == "__main__":
    main()
