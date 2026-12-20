"""Run via python -B -m unittest discover -s adapters/Reapers-office -p test_gateway.py."""
import http.client
import json
import unittest

import gateway


class GatewayTests(unittest.TestCase):
    def setUp(self):
        self.lines = []
        self.server = gateway.start_server(self.lines.append)
        self.port = self.server.server_port
        self.token = self.server.session.header
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def send(self, method, params):
        body = json.dumps({"jsonrpc": "2.0", "id": 9, "method": method, "params": params})
        status, data = gateway.request(self.port, "/mcp", body, self.token)
        self.assertEqual(status, 200)
        return json.loads(data)

    def test_discovery(self):
        self.assertTrue(gateway.local_check(self.server))
        self.assertEqual(self.lines, [])
        self.assertEqual(gateway.request(self.port, "/mcp")[0], 405)
        for path in ("/.well-known/oauth-protected-resource/mcp", "/.well-known/oauth-protected-resource"):
            status, body = gateway.request(self.port, path)
            self.assertEqual(status, 404)
            self.assertEqual(json.loads(body), {"error": "not_found"})
        self.assertEqual(gateway.request(self.port, "/mcp", '{"jsonrpc":"2.0","method":"notifications/initialized"}', self.token)[0], 202)
        self.assertEqual(self.send("tools/list", {})["result"]["tools"], [gateway.TOOL, *gateway.TOOLS])
        self.assertEqual(self.lines, ["LIST"])

    def test_boundaries(self):
        for bad in (None, "bogus"):
            self.assertEqual(gateway.request(self.port, "/mcp", "{}", bad)[0], 403)
        self.assertEqual(gateway.request(self.port, "/mcp", "x" * 32769, self.token)[0], 413)
        self.assertEqual(gateway.request(self.port, "/mcp", "{", self.token)[0], 400)
        for header in ({"Origin": "https://example.org"}, {"Host": "example.org"}):
            conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=2)
            try:
                conn.request("POST", "/mcp", "{}", {"X-Reaper-Local": self.token, **header})
                self.assertEqual(conn.getresponse().status, 403)
            finally:
                conn.close()
        self.assertEqual(self.lines, [])

    def test_correlate_without_grants(self):
        def probe(session):
            meta = {"openai/session": session, "openai/organization": "example-org",
                    "openai/subject": "example-user"}
            result = self.send("tools/call", {"name": gateway.NAME, "_meta": meta})["result"]["structuredContent"]
            self.assertIn(result["receipt"], self.lines[-1])
            self.assertTrue(self.lines[-1].endswith("111"))
            self.assertFalse(result["office_access"])
            self.assertEqual(result["origin"], "unverified")
            for v in meta.values():
                self.assertNotIn(v, str(self.lines) + str(result))
            return result
        a, b, c = probe("session-alpha"), probe("session-alpha"), probe("session-beta")
        self.assertEqual(a["process_local_marker"], b["process_local_marker"])
        self.assertNotEqual(a["receipt"], b["receipt"])
        self.assertNotEqual(a["process_local_marker"], c["process_local_marker"])
        result = self.send("tools/call", {"name": gateway.NAME})["result"]["structuredContent"]
        self.assertIsNone(result["process_local_marker"])
        self.assertTrue(self.lines[-1].endswith("000"))

    def test_refuse_commands(self):
        for method, params in [("events/subscribe", {}),
                               ("tools/call", {"name": "show_dialogue"}),
                               ("tools/call", {"name": gateway.NAME, "arguments": {"dot_id": "untrusted"}})]:
            self.assertIn("error", self.send(method, params))
        self.assertEqual(self.lines, ["ROUTEFAIL", "DENIED"])

    def test_independent_health_evidence(self):
        obj = {"control_plane_tunnel_id": "tid", "mcp_server_url": "target",
               "raw_http_logging_enabled": False,
               "channels": [{"name": "main", "enabled": True, "probe_status": "ok"}]}
        def status(ready=200, at=100, tid="tid", target="target"):
            return gateway.inspect_status(obj, b"commands_poll_last_successful_timestamp_seconds 98\n",
                                          ready, tid, target, at)
        self.assertEqual(status(), "POLL")
        self.assertEqual(status(503), "WAIT")
        self.assertEqual(status(at=140), "POLL")
        self.assertEqual(status(at=149), "WAIT")
        timeout = (b'commands_poll_last_successful_timestamp_seconds 0\n'
                   b'commands_poll_errors_total{error_kind="timeout",otel_scope_name="controlplane"} 8\n')
        self.assertEqual(gateway.inspect_status(obj, timeout, 200, "tid", "target", 10), "NETWORK")
        recovered = timeout.replace(b"seconds 0", b"seconds 95")
        self.assertEqual(gateway.inspect_status(obj, recovered, 200, "tid", "target", 100), "POLL")
        self.assertEqual(status(tid="other"), "MISMATCH")
        self.assertEqual(status(target="other"), "MISMATCH")
        obj["tunnel_metadata_error"] = "connectex: access forbidden"
        self.assertEqual(status(503), "BLOCKED")
        obj["tunnel_metadata_error"] = "HTTP 403"
        self.assertEqual(status(503), "AUTH")
        obj["channels"][0]["enabled"] = False
        self.assertEqual(status(), "PROBE")


if __name__ == "__main__":
    unittest.main()
