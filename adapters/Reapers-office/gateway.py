"""Private Reaper transport. Only the local parent can pair or trigger test events."""
import hashlib
import hmac
import http.client
import json
import os
import re
import secrets
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
if sys.flags.isolated:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
from office_events import Office, Vault, Fault, fingerprint, TOOLS

VERSIONS = ("2025-11-25", "2025-06-18", "2025-03-26")
NAME = "reaper_tunnel_probe"
TOOL = {
    "name": NAME,
    "description": "Get a pairing receipt. After local confirmation call again for private route and generation. Never display route or generation.",
    "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    "annotations": {"readOnlyHint": True, "openWorldHint": False, "destructiveHint": False},
}
LIMIT = 32768
# Allow a full idle long poll plus transport latency. A local status sample
# every second must not shorten the independent control-plane request.
POLL_TIMEOUT_SECONDS = 45
POLL_FRESH_SECONDS = POLL_TIMEOUT_SECONDS + 5


class Session:
    def __init__(self, report, office=None):
        self.report = report
        self.office = office or Office(report)
        self.key = secrets.token_bytes(32)
        self.header = secrets.token_hex(32)
        self.listed = False
        self.calls = 0

    def dispatch(self, request):
        rid = None

        def error(code, message):
            return {"jsonrpc": "2.0", "id": rid, "error": {"code": code, "message": message}}

        if not isinstance(request, dict) or request.get("jsonrpc") != "2.0":
            return error(-32600, "Invalid Request")
        method = request.get("method")
        if not isinstance(method, str):
            return error(-32600, "Invalid method")
        if "id" not in request:
            return None
        if type(request["id"]) not in (str, int):
            return error(-32600, "Invalid id")
        rid = request["id"]
        params = request.get("params", {})
        if not isinstance(params, dict):
            return error(-32602, "Invalid params")
        if method == "initialize":
            version = params.get("protocolVersion")
            if not isinstance(version, str):
                return error(-32602, "Missing protocol version")
            result = {"protocolVersion": version if version in VERSIONS else VERSIONS[0],
                      "capabilities": {"tools": {}, "events": {}},
                      "serverInfo": {"name": "reaper-tunnel", "version": "0.3.0"}}
        elif method in ("events/list", "events/subscribe", "events/unsubscribe"):
            try:
                result = self.office.event(method, params)
            except Fault as fault:
                return {"jsonrpc": "2.0", "id": rid, "error": fault.detail}
        elif method == "ping":
            result = {}
        elif method == "tools/list":
            if not self.listed:
                self.listed = True
                self.report("LIST")
            result = {"tools": [TOOL, *TOOLS]}
        elif method == "tools/call":
            meta = params.get("_meta", {})
            if params.get("name") in ("show_dialogue", "reaper_ack"):
                if set(params) - {"name", "arguments", "_meta"}:
                    return error(-32602, "Invalid params")
                try:
                    data = self.office.tool(params["name"], params.get("arguments"), meta)
                    return {"jsonrpc": "2.0", "id": rid, "result": {
                        "content": [{"type": "text", "text": json.dumps(data)}], "structuredContent": data}}
                except Fault as fault:
                    return {"jsonrpc": "2.0", "id": rid, "error": fault.detail}
            if (params.get("name") != NAME or params.get("arguments", {}) != {}
                    or not isinstance(meta, dict) or set(params) - {"name", "arguments", "_meta"}):
                return error(-32602, "Only the empty diagnostic is supported")
            keys = ("openai/subject", "openai/organization", "openai/session")
            flags = [isinstance(meta.get(k), str) and 0 < len(meta[k].strip()) <= 1024 for k in keys]
            marker = None
            if all(flags):
                payload = json.dumps([meta[k] for k in keys]).encode("ascii")
                marker = hmac.new(self.key, payload, hashlib.sha256).hexdigest()[:16]
            if self.calls >= 24:
                return error(-32000, "Diagnostic limit reached")
            code = secrets.token_hex(4).upper()
            try:
                binding = self.office.probe(fingerprint(meta), code)
            except Fault as fault:
                return {"jsonrpc": "2.0", "id": rid, "error": fault.detail}
            self.calls += 1
            self.report("CALL " + code + " " + "".join("1" if f else "0" for f in flags))
            data = {"receipt": code, "metadata_present": dict(zip(keys, flags)),
                    "process_local_marker": marker, "office_access": False, **binding}
            result = {"content": [{"type": "text", "text": json.dumps(data)}], "structuredContent": data}
        else:
            return error(-32601, "Method not found")
        return {"jsonrpc": "2.0", "id": rid, "result": result}


class Loopback(HTTPServer):
    def handle_error(self, request, client_address):
        pass  # Avoid capturing untrusted headers, paths, or callback data.


class Handler(BaseHTTPRequestHandler):
    timeout = 2

    def log_message(self, *args):
        pass

    def reply(self, status, value=None):
        data = b"" if value is None else json.dumps(value, separators=(",", ":")).encode()
        self.send_response(status)
        if data:
            self.send_header("Content-Type", "application/json")
        if status == 405:
            self.send_header("Allow", "POST")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        if data:
            self.wfile.write(data)

    def do_GET(self):
        # tunnel-client treats an empty metadata response as a failed discovery.
        # Return an explicit 404 for this diagnostic's absent OAuth metadata.
        if self.path == "/mcp":
            return self.reply(405)
        self.reply(404, {"error": "not_found"})

    do_DELETE = do_GET

    def do_POST(self):
        server = self.server
        if self.path != "/mcp":
            return self.reply(404)
        if (self.headers.get_all("Host") != [f"127.0.0.1:{server.server_port}"]
                or "Origin" in self.headers or len(self.headers.get_all("X-Reaper-Local", [])) != 1
                or not hmac.compare_digest(self.headers["X-Reaper-Local"].encode(), server.session.header.encode())):
            return self.reply(403)
        if self.headers.get_content_type() != "application/json":
            return self.reply(415)
        if "Transfer-Encoding" in self.headers or len(self.headers.get_all("Content-Length", [])) != 1:
            return self.reply(400)
        size = self.headers["Content-Length"]
        if not re.fullmatch(r"[0-9]{1,5}", size) or not 0 < int(size) <= LIMIT:
            return self.reply(413)
        try:
            data = self.rfile.read(int(size))
            if len(data) != int(size):
                return self.reply(400)
            response = server.session.dispatch(json.loads(data.decode("utf-8")))
        except (ValueError, RecursionError):
            return self.reply(400)
        self.reply(202 if response is None else 200, response)


def start_server(report, office=None):
    server = Loopback(("127.0.0.1", 0), Handler)
    server.session = Session(report, office)
    threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.1}, daemon=True).start()
    return server


def request(port, path, body=None, token=None):
    client = http.client.HTTPConnection("127.0.0.1", port, timeout=2)
    try:
        headers = {"Content-Type": "application/json"}
        if token:
            headers["X-Reaper-Local"] = token
        client.request("GET" if body is None else "POST", path, body, headers)
        res = client.getresponse()
        return res.status, res.read(131072)
    finally:
        client.close()


def local_check(server):
    body = b'{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-11-25"}}'
    status, data = request(server.server_port, "/mcp", body, server.session.header)
    return status == 200 and json.loads(data)["result"]["serverInfo"]["name"] == "reaper-tunnel"


def tunnel_args(tc, tid, server, health):
    if not re.fullmatch(r"tunnel_[a-f0-9]{32}", tid):
        raise ValueError("Invalid tunnel ID")
    return [tc, "run", "--control-plane.tunnel-id", tid,
            "--control-plane.base-url", "https://api.openai.com",
            "--mcp.server-url", f"http://127.0.0.1:{server.server_port}/mcp",
            "--mcp.extra-headers", "X-Reaper-Local: env:REAPER_LOCAL",
            "--mcp.discovery-extra-headers", "X-Reaper-Local: env:REAPER_LOCAL",
            "--health.listen-addr", "127.0.0.1:0", "--health.url-file", str(health),
            "--control-plane.poll-timeout", f"{POLL_TIMEOUT_SECONDS}s",
            "--log.format", "json", "--log.level", "warn"]


def child_env(server):
    env = {k: os.environ[k] for k in ("SystemRoot", "TEMP", "TMP", "USERPROFILE", "APPDATA",
                                      "LOCALAPPDATA", "PATH") if k in os.environ}
    env["CONTROL_PLANE_API_KEY"] = os.environ.get("REAPER_CONTROL_PLANE_API_KEY") or os.environ["CONTROL_PLANE_API_KEY"]
    env["REAPER_LOCAL"] = server.session.header
    return env


def classify(error):
    s = str(error).lower()
    if "connectex" in s and ("forbidden" in s or "10013" in s):
        return "BLOCKED"
    if re.search(r"\b(401|403)\b|unauthorized", s):
        return "AUTH"
    if re.search(r"\b404\b", s):
        return "UNKNOWN"
    if "certificate" in s or "tls" in s:
        return "TLS"
    if "no such host" in s or "dial tcp" in s or "timeout" in s:
        return "NETWORK"
    return "WAIT"


def inspect_status(obj, metrics, ready, tid, local_url, now):
    if (obj.get("control_plane_tunnel_id") != tid or obj.get("mcp_server_url") != local_url
            or obj.get("raw_http_logging_enabled") is not False):
        return "MISMATCH"
    main = next((c for c in obj.get("channels", []) if c.get("name") == "main"), {})
    if not main.get("enabled") or main.get("probe_status") != "ok":
        return "PROBE"
    # A running child or /healthz alone is not proof of an accepted cloud poll.
    match = re.search(rb"^commands_poll_last_successful_timestamp_seconds(?:\{[^}]*\})?\s+([0-9.eE+-]+)", metrics, re.M)
    if ready == 200 and match and float(match[1]) > 0 and 0 <= now - float(match[1]) <= POLL_FRESH_SECONDS:
        return "POLL"
    reason = classify(obj.get("tunnel_metadata_error", ""))
    if reason == "WAIT" and re.search(
            rb'^commands_poll_errors_total\{[^}]*error_kind="timeout"[^}]*\}\s+[1-9]', metrics, re.M):
        return "NETWORK"
    return reason


def supervise(tc, tid, seconds, stop, report, office):
    server = start_server(report, office)
    try:
        if not local_check(server):
            return "LOCAL_FAIL"
        report("LOCAL")
        if not Path(tc).is_file():
            return "CLIENT"
        if not (os.environ.get("REAPER_CONTROL_PLANE_API_KEY") or os.environ.get("CONTROL_PLANE_API_KEY")):
            return "KEY"
        with tempfile.TemporaryDirectory(prefix="reaper-health-") as tmp:
            health = Path(tmp) / "url"
            target = f"http://127.0.0.1:{server.server_port}/mcp"
            args = tunnel_args(tc, tid, server, health)
            with subprocess.Popen(args, env=child_env(server), stdin=subprocess.DEVNULL,
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                  creationflags=subprocess.CREATE_NO_WINDOW) as child:
                try:
                    deadline = time.monotonic() + seconds
                    last = None
                    failures = 0
                    while time.monotonic() < deadline and not stop.wait(1):
                        if child.poll() is not None:
                            return "EXIT"
                        try:
                            url = health.read_text(encoding="ascii").strip()
                            match = re.fullmatch(r"http://127\.0\.0\.1:([1-9][0-9]{0,4})/?", url)
                            if not match or int(match[1]) > 65535:
                                return "MISMATCH"
                            port = int(match[1])
                            status, data = request(port, "/api/status")
                            if status != 200:
                                raise ValueError()
                            current = inspect_status(json.loads(data), request(port, "/metrics")[1],
                                                     request(port, "/readyz")[0], tid, target, time.time())
                            if current == "MISMATCH":
                                return current
                            if current == "POLL" and not local_check(server):
                                return "LOCAL_FAIL"
                            failures = 0
                        except (OSError, ValueError, http.client.HTTPException):
                            failures += 1
                            current = "WAIT"
                            if failures >= 8:
                                return "HEALTH"
                        office.enabled = current == "POLL"
                        office.tick()
                        if last != current:
                            report(current)
                            last = current
                        if current in {"BLOCKED", "AUTH", "UNKNOWN", "TLS"}:
                            return "STOP"
                    return "STOP" if stop.is_set() else "EXPIRED"
                finally:
                    office.close()
                    if child.poll() is None:
                        child.terminate()
                        try:
                            child.wait(timeout=2)
                        except subprocess.TimeoutExpired:
                            child.kill()
    finally:
        server.shutdown()
        server.server_close()


def main():
    # EOF on the parent pipe or the hard deadline ends this session.
    stop = threading.Event()

    def watch():
        try:
            for raw in sys.stdin.buffer:
                try:
                    office.control(raw.decode("ascii").strip())
                except Fault:
                    report("REJECT")
                if office.closed.is_set():
                    break
        except (OSError, ValueError):
            report("STOREFAIL")
        finally:
            office.close()
            stop.set()

    output = threading.Lock()

    def report(line):
        with output:
            print(line, flush=True)

    try:
        office = Office(report, Vault(os.environ["LOCALAPPDATA"], sys.argv[2]))
        threading.Thread(target=watch, daemon=True).start()
        report(supervise(sys.argv[1], sys.argv[2], 900, stop, report, office))
    except Exception:
        report("FAILED")
    # Avoid interpreter shutdown contention with a pending pipe read on Windows.
    os._exit(0)


if __name__ == "__main__":
    main()
