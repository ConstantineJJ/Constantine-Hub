"""Opt-in Windows test of the installed OpenAI client with synthetic, loopback-only traffic."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch

import gateway
from office_events import NAMES
import base64


class Fixture(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def send_json(self, value):
        body = json.dumps(value).encode("ascii")
        try:
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass  # The client closes its last poll on shutdown.

    def do_GET(self):
        if "/poll" not in self.path:
            return self.send_json({"id": self.server.tid, "name": "local fixture"})
        # A six-second client timeout used to discard a healthy, idle first poll.
        time.sleep(8 if self.server.sent == 0 else 0.25)
        commands = []
        with self.server.lock:
            i = self.server.sent
            if i < len(self.server.script) and i == len(self.server.replies):
                method, params = self.server.script[i]
                cid = f"request-{i}"
                commands.append({
                    "command_type": "jsonrpc", "request_id": cid, "shard_token": cid,
                    "jsonrpc": {"jsonrpc": "2.0", "method": method, "params": params, "id": i + 1},
                    "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                })
                self.server.sent += 1
        self.send_json({"commands": commands})

    def do_POST(self):
        data = self.rfile.read(int(self.headers["Content-Length"]))
        with self.server.lock:
            self.server.replies.append(data)
        self.send_json({})


@unittest.skipUnless(os.name == "nt" and os.environ.get("REAPER_TEST_CLIENT"), "set REAPER_TEST_CLIENT to the official client executable")
class TransportTests(unittest.TestCase):
    def test_roundtrip(self):
        messages = []
        server = gateway.start_server(messages.append)
        office = server.session.office
        office.enabled = True
        def verify(url, body, headers, allowed):
            self.assertTrue(allowed())
            return 200, json.dumps({"challenge": json.loads(body)["challenge"]}).encode()
        office.transport = verify
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        control = ThreadingHTTPServer(("127.0.0.1", 0), Fixture)
        control.tid = "tunnel_" + "0" * 32
        control.sent, control.replies, control.lock = 0, [], threading.Lock()
        control.script = [
            ("initialize", {"protocolVersion": "2025-11-25", "clientInfo": {"name": "fixture", "version": "1"}, "capabilities": {}}),
            ("tools/list", {}),
            ("tools/call", {"name": gateway.NAME, "arguments": {}, "_meta": {
                "openai/session": "test-session", "openai/subject": "test-subject", "openai/organization": "test-org"}}),
            ("events/list", {}),
        ]
        threading.Thread(target=control.serve_forever, daemon=True).start()
        self.addCleanup(control.server_close)
        self.addCleanup(control.shutdown)
        with tempfile.TemporaryDirectory() as tmp:
            health = Path(tmp) / "url"
            args = gateway.tunnel_args(os.environ["REAPER_TEST_CLIENT"], control.tid, server, health)
            args[args.index("--control-plane.base-url") + 1] = f"http://127.0.0.1:{control.server_port}"
            with patch.dict(os.environ, {"REAPER_CONTROL_PLANE_API_KEY": "synthetic-only"}):
                env = gateway.child_env(server)
            with subprocess.Popen(args, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                  stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW) as child:
                try:
                    state = None
                    for _ in range(90):
                        time.sleep(0.25)
                        self.assertIsNone(child.poll())
                        if len(control.replies) >= 4 and len(control.script) == 4:
                            office.control("BIND " + messages[1].split()[1])
                            self.assertIsNotNone(office.route)
                            sub = {"name": NAMES[1], "arguments": {"route": office.route},
                                   "delivery": {"url": "https://chatgpt.com/synthetic", "mode": "webhook",
                                                "secret": "whsec_" + base64.b64encode(b"x" * 32).decode()}}
                            control.script.extend([("events/subscribe", sub), ("events/unsubscribe", sub)])
                        if len(control.replies) < 6 or not health.exists():
                            continue
                        address = health.read_text().strip().rstrip("/")
                        self.assertTrue(address.startswith("http://127.0.0.1:"))
                        port = int(address.split(":")[-1])
                        state = gateway.inspect_status(
                            json.loads(gateway.request(port, "/api/status")[1]), gateway.request(port, "/metrics")[1],
                            gateway.request(port, "/readyz")[0], control.tid, f"http://127.0.0.1:{server.server_port}/mcp", time.time())
                        if state == "POLL":
                            break
                    self.assertEqual(state, "POLL")
                    self.assertEqual(len(control.replies), 6)
                    self.assertEqual(messages[0], "LIST")
                    self.assertRegex(messages[1], r"^CALL [0-9A-F]{8} 111$")
                    self.assertIn(messages[1].split()[1].encode(), control.replies[2])
                    self.assertNotIn(b"test-session", control.replies[2])
                    self.assertIn(b"test.deadline_reached", control.replies[3])
                    self.assertIn(b"refreshBefore", control.replies[4])
                    self.assertEqual(messages[-2:], ["SUB 01", "SUB 00"])
                    self.assertFalse(office.subs)
                finally:
                    if child.poll() is None:
                        child.terminate()


if __name__ == "__main__":
    unittest.main()
