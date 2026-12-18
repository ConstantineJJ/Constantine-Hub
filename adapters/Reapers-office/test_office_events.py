"""No cloud calls. Exercise the real gateway and a synthetic Standard Webhooks receiver."""
import base64
import hashlib
import hmac
import json
import os
import socket
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

import gateway
import office_events as oe

META = dict(zip(oe.KEYS, ("subject-x", "org-x", "session-x")))
OTHER = {**META, oe.KEYS[-1]: "session-y"}
KEY = base64.b64encode(b"k" * 32).decode()
URL = "https://chatgpt.com/fixture/secret-path"


class EventTests(unittest.TestCase):
    def setUp(self):
        self.lines, self.events, self.checks = [], [], []
        self.codes = [202]
        self.office = oe.Office(self.lines.append, transport=self.receive)
        self.office.enabled = True
        self.office.control("FLAGS 110")
        self.addCleanup(self.office.close)
        self.session = gateway.Session(self.lines.append, self.office)
        self.rpc = lambda m, p: self.session.dispatch({"jsonrpc": "2.0", "id": 8, "method": m, "params": p})
        self.probe = lambda m: self.rpc("tools/call", {"name": gateway.NAME, "_meta": m})
        self.tested = threading.Event()

    def receive(self, url, body, headers, allowed):
        self.assertTrue(allowed())
        self.assertEqual(url, URL)
        item = json.loads(body)
        mid = headers["webhook-id"]
        payload = (mid + "." + headers["webhook-timestamp"] + ".").encode() + body
        signature = base64.b64encode(hmac.digest(b"k" * 32, payload, hashlib.sha256)).decode()
        self.assertIn("v1," + signature, headers["webhook-signature"].split())
        self.assertTrue(headers["X-MCP-Subscription-Id"].startswith("sub_"))
        if item.get("type") == "verification":
            self.checks.append(item["challenge"])
            return 200, json.dumps({"challenge": item["challenge"]}).encode()
        self.assertEqual(mid, item["eventId"])
        self.events.append(item)
        self.tested.set()
        return self.codes.pop(0), b""

    def bind(self):
        p = self.probe(META)["result"]["structuredContent"]
        self.assertNotIn("route", p)
        self.probe(OTHER)  # Interleaved call cannot replace the owner's choice.
        self.office.control("BIND " + p["receipt"])
        self.assertIn("BOUND", self.lines)
        d = self.probe(META)["result"]["structuredContent"]
        self.assertEqual(d["origin"], "paired_session")
        self.args = {"question_id": "question123", "correlation_id": "correlation123", "generation": d["generation"]}
        self.params = {"arguments": {"route": d["route"]}, "name": oe.NAMES[0],
                       "delivery": {"mode": "webhook", "url": URL, "secret": "whsec_" + KEY}}

    def tool(self, args=None, meta=META, name="show_dialogue"):
        return self.rpc("tools/call", {"name": name, "_meta": meta, "arguments": args or self.args})

    def wait_for(self, msg):
        for _ in range(100):
            if msg in self.lines:
                return
            time.sleep(.025)
        self.fail(str(self.lines))

    def test_isolation_and_binding(self):
        self.assertIn("events", self.rpc("initialize", {"protocolVersion": "2025-11-25"})["result"]["capabilities"])
        self.assertEqual(len(self.rpc("events/list", {})["result"]["events"]), 2)
        self.office.control("BIND 00000000")
        self.assertFalse(self.office.owner)
        self.bind()
        for meta in (OTHER, {}, {**META, oe.KEYS[0]: "other"}, {**META, oe.KEYS[1]: "other"}):
            self.assertEqual(self.probe(meta)["error"]["message"], "DENIED")
            self.assertEqual(self.tool(meta=meta)["error"]["message"], "DENIED")
        for p in ({**self.params, "_meta": OTHER}, {**self.params, "arguments": {}},
                  {**self.params, "arguments": {"route": "a" * 32}}):
            self.assertEqual(self.rpc("events/subscribe", p)["error"]["message"], "DENIED")
        self.assertFalse(self.checks)
        self.assertFalse(self.office.question)
        self.assertFalse(self.office.subs)
        self.assertNotIn("route", str(self.lines))

    def test_answer_ack_and_revoke(self):
        self.bind()
        call = self.rpc("events/subscribe", self.params)["result"]
        self.assertEqual(call["id"], self.rpc("events/subscribe", self.params)["result"]["id"])
        self.assertEqual(len(self.checks), 1)
        self.assertIn("error", self.tool({**self.args, "generation": "expired"}))
        for _ in range(2):
            self.assertEqual(self.tool()["result"]["structuredContent"]["status"], "accepted")
        self.assertEqual(self.lines.count("QUESTION question123"), 1)
        self.assertIn("error", self.tool({**self.args, "correlation_id": "conflict"}))
        self.office.control("A question123")
        self.office.control("B question123")
        self.wait_for("ACCEPTED 0")
        self.assertEqual(len(self.events), 1)
        ev = self.events[0]
        self.assertEqual(ev["data"], {"question_id": "question123", "correlation_id": "correlation123", "choice": "A"})
        self.assertNotIn("type", ev)
        args = {"event_id": ev["eventId"]}
        self.assertIn("error", self.tool(args, OTHER, "reaper_ack"))
        self.assertNotIn("ACK 0", self.lines)
        for _ in range(2):
            self.assertIn("result", self.tool(args, META, "reaper_ack"))
        self.assertEqual(self.lines.count("ACK 0"), 1)
        self.assertIn("error", self.rpc("events/unsubscribe", {**self.params, "_meta": OTHER}))
        self.assertTrue(self.office.active(oe.NAMES[0]))
        for _ in range(2):
            self.assertEqual(self.rpc("events/unsubscribe", self.params)["result"], {})
        self.assertFalse(self.office.subs)
        for sensitive in [KEY, URL, self.office.route, self.office.generation, "session-x"]:
            self.assertNotIn(sensitive, str(self.lines))

    def test_verification_and_rotation(self):
        self.bind()
        for key in ["whsec_YWJj", "whsec_x", KEY]:
            invalid = {**self.params, "delivery": {**self.params["delivery"], "secret": key}}
            self.assertIn("error", self.rpc("events/subscribe", invalid))
        with patch.object(self.office, "transport", return_value=(200, b'{"challenge":"wrong"}')):
            self.assertEqual(self.rpc("events/subscribe", self.params)["error"]["code"], -32015)
        self.assertFalse(self.office.subs)
        self.rpc("events/subscribe", self.params)
        new = base64.b64encode(b"b" * 32).decode()
        rotated = {**self.params, "delivery": {**self.params["delivery"], "secret": "whsec_" + new}}
        self.assertIn("result", self.rpc("events/subscribe", rotated))
        self.assertEqual(len(set(self.checks)), 2)
        self.assertEqual(self.office.subs[oe.NAMES[0]]["key"], new)

    def test_expired_pair_and_stale_question(self):
        data = self.probe(META)["result"]["structuredContent"]
        with patch.object(time, "monotonic", return_value=time.monotonic() + 121):
            self.office.control("BIND " + data["receipt"])
        self.assertIsNone(self.office.owner)
        self.bind()
        self.rpc("events/subscribe", self.params)
        self.tool()
        self.office.control("B wrong-id")
        self.assertIsNotNone(self.office.question)
        self.office.control("CANCEL")
        self.office.control("A question123")
        self.assertFalse(self.events)
        self.assertEqual(self.tool()["result"]["structuredContent"]["status"], "cancelled")

    def test_no_redirect_or_callback_takeover(self):
        self.bind()
        with patch.object(self.office, "transport", return_value=(302, b"")) as send:
            self.assertEqual(self.rpc("events/subscribe", self.params)["error"]["code"], -32015)
            send.assert_called_once()
        self.rpc("events/subscribe", self.params)
        other = {**self.params["delivery"], "url": URL + "2"}
        self.assertIn("error", self.rpc("events/subscribe", {**self.params, "delivery": other}))
        self.assertEqual(self.office.subs[oe.NAMES[0]]["url"], URL)
        self.assertEqual(len(self.checks), 1)

    def test_413_no_retry_and_no_replay(self):
        self.bind()
        self.codes = [413]
        self.rpc("events/subscribe", {**self.params, "name": oe.NAMES[1]})
        self.office.control("DEADLINE")
        self.wait_for("SENDFAIL")
        self.assertEqual(len(self.events), 1)
        self.assertIn("error", self.tool({"event_id": self.events[0]["eventId"]}, META, "reaper_ack"))

    def test_subscription_capability_and_missing_tool_context(self):
        self.bind()
        self.assertIn("result", self.rpc("events/subscribe", self.params))
        self.assertIn("error", self.tool(meta={}))
        self.assertIn("error", self.tool(meta={"openai/subject": META["openai/subject"]}))
        self.assertIsNone(self.office.question)
        self.assertIn("error", self.rpc("events/subscribe", {**self.params, "_meta": OTHER}))
        self.assertIn("error", self.rpc("events/subscribe", {**self.params, "ttlMs": -1}))
        self.assertIn("error", self.rpc("events/subscribe", {**self.params, "cursor": 42}))

    def test_quiet_expiry_and_stop(self):
        self.bind()
        self.rpc("events/subscribe", self.params)
        self.tool()
        self.office.control("FLAGS 111")
        self.assertIsNone(self.office.question)
        self.office.control("A question123")
        self.assertFalse(self.events)
        self.office.subs[oe.NAMES[0]]["expiry"] = time.time() - 1
        self.office.tick()
        self.assertFalse(self.office.subs)
        self.office.close()
        self.assertIn("error", self.tool())
        self.assertIn("error", self.rpc("events/subscribe", self.params))

    def test_deadline_retry_and_410(self):
        self.bind()
        self.params["name"] = oe.NAMES[1]
        self.rpc("events/subscribe", self.params)
        self.codes = [503, 410]
        self.office.control("DEADLINE")
        self.wait_for("SENDFAIL")
        self.assertEqual(len(self.events), 2)
        self.assertEqual(self.events[0], self.events[1])
        self.assertFalse(self.office.subs)

    def test_stop_cancels_retry(self):
        self.bind()
        self.rpc("events/subscribe", {**self.params, "name": oe.NAMES[1]})
        self.codes = [503, 200]
        self.office.control("DEADLINE")
        self.assertTrue(self.tested.wait(1))
        self.office.control("UNLINK")
        self.wait_for("CANCELLED")
        self.assertEqual(len(self.events), 1)
        self.assertFalse(self.office.live())

    def test_private_targets_rejected(self):
        for url in ["http://chatgpt.com/path", "https://chatgpt.com@localhost", "https://localhost",
                    "https://chatgpt.com.evil.example", "https://chatgpt.com:8443", "https://openai.com/#secret"]:
            with self.assertRaises(ValueError):
                oe.endpoint(url)
        for ip in ["127.0.0.1", "10.0.0.1", "::1", "169.254.169.254", "::ffff:127.0.0.1", "224.1.1.1"]:
            with patch.object(socket, "getaddrinfo", return_value=[(2, 1, 6, "", (ip, 443))]):
                with self.assertRaises(ValueError):
                    oe.post(URL, b"{}", {}, lambda: True)

    @unittest.skipUnless(os.name == "nt", "Windows DPAPI")
    def test_dpapi_dormant_restart(self):
        with tempfile.TemporaryDirectory() as root:
            self.bind()
            vault = self.office.vault = oe.Vault(root, "fixture")
            self.assertIn("result", self.rpc("events/subscribe", self.params))
            self.assertNotIn(URL.encode(), vault.path.read_bytes())
            self.assertNotIn(KEY.encode(), vault.path.read_bytes())
            fresh = oe.Office(self.lines.append, vault, self.receive)
            self.assertFalse(fresh.owner or fresh.subs)
            fresh.enabled = True
            fresh.probe(oe.fingerprint(OTHER), "00112233")
            fresh.control("BIND 00112233")
            self.assertFalse(fresh.owner)
            fresh.probe(oe.fingerprint(META), "ABCD1234")
            fresh.control("BIND ABCD1234")
            self.assertFalse(fresh.subs)
            self.assertNotEqual(fresh.generation, self.office.generation)
            fresh.event("events/subscribe", self.params)
            self.assertTrue(fresh.subs)
            fresh.control("UNLINK")
            self.assertFalse(vault.path.exists())
