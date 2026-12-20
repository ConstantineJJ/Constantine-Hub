"""C0 only. Local operator controls a finite, two-event diagnostic."""
import base64
import ctypes
import datetime
import hashlib
import hmac
import http.client
import ipaddress
import json
import os
from pathlib import Path
import re
import secrets
import socket
import ssl
import threading
import time
from urllib.parse import urlsplit

NAMES = ("user.reply", "test.deadline_reached")
KEYS = ("openai/subject", "openai/organization", "openai/session")
ROUTE = {"type": "string", "pattern": "^[0-9a-f]{32}$",
         "description": "Use route from a fresh paired reaper_tunnel_probe. Keep it private."}
IDENT = {"type": "string", "pattern": "^[a-zA-Z0-9_-]{1,64}$"}


def schema(**fields):
    return {"type": "object", "properties": fields, "required": list(fields), "additionalProperties": False}


EVENTS = [
    {"name": name, "delivery": ["webhook"], "inputSchema": schema(route=ROUTE),
     "description": desc, "payloadSchema": payload}
    for name, desc, payload in [
        (NAMES[0], "One A/B test answer from Reaper Office, without question text.",
         schema(question_id=IDENT, correlation_id=IDENT, choice={"type": "string", "enum": ["A", "B"]})),
        (NAMES[1], "A synthetic deadline triggered manually in Reaper Office.", schema(correlation_id=IDENT))
    ]
]
TOOLS = [
    {"name": name, "description": desc, "inputSchema": args,
     "annotations": {"readOnlyHint": False, "openWorldHint": False, "destructiveHint": False, "idempotentHint": True}}
    for name, desc, args in [
        ("show_dialogue", "Request the fixed A/B diagnostic in the paired Office after user.reply subscription. "
         "Generate fresh unique question_id and correlation_id. Use generation from the paired probe.",
         schema(generation={**ROUTE, "description": "Use generation from the paired probe, not route."}, question_id=IDENT, correlation_id=IDENT)),
        ("reaper_ack", "Acknowledge an actual received Reaper event using its eventId in the paired chat.",
         schema(event_id=IDENT))
    ]
]


class Fault(Exception):
    def __init__(self, message="DENIED", code=-32000, reason=None):
        self.detail = {"code": code, "message": message}
        if reason:
            self.detail["data"] = {"reason": reason}


def endpoint(url):
    if (not isinstance(url, str) or not re.fullmatch(r"[!-~]{1,4096}", url)
            or "\\" in url or "#" in url):
        raise ValueError()
    u = urlsplit(url)
    if (u.scheme != "https" or not re.fullmatch(
            r"(?:[a-z0-9-]+\.)*(?:chatgpt\.com|openai\.com)(?::443)?", u.netloc.lower())):
        raise ValueError()
    return u


def post(url, body, headers, allowed):
    """Connect to a validated numeric address, with original DNS name for SNI/certificate verification."""
    u = endpoint(url)
    addresses = socket.getaddrinfo(u.hostname, 443, type=socket.SOCK_STREAM)
    for _, _, _, _, addr in addresses:
        ip = ipaddress.ip_address(addr[0])
        if (not ip.is_global or ip.is_multicast or ip.is_reserved or ip.is_link_local
                or (ip.version == 6 and (ip.ipv4_mapped or ip.sixtofour or ip.teredo
                                          or ip not in ipaddress.ip_network("2000::/3")))):
            raise ValueError()
    if not addresses:
        raise ValueError()
    family, kind, proto, _, addr = min(addresses, key=lambda x: x[0] != socket.AF_INET)
    conn = http.client.HTTPConnection(u.hostname, 443, timeout=5)
    try:
        with socket.socket(family, kind, proto) as raw:
            raw.settimeout(5)
            raw.connect(addr)
            conn.sock = ssl.create_default_context().wrap_socket(raw, server_hostname=u.hostname)
            if not allowed():
                raise Fault()
            conn.request("POST", (u.path or "/") + ("?" + u.query if u.query else ""), body, headers)
            reply = conn.getresponse()
            return reply.status, reply.read(4097) if headers["webhook-id"].startswith("msg_") else b""
    finally:
        conn.close()


def signed(s, data, mid, allowed, transport):
    body = json.dumps(data, separators=(",", ":"), allow_nan=False).encode()
    stamp = str(int(time.time()))
    keys = [s["key"]]
    if s.get("rotate_until", 0) > time.time():
        keys.append(s["old"])
    payload = (mid + "." + stamp + ".").encode() + body
    signatures = ["v1," + base64.b64encode(hmac.digest(base64.b64decode(k), payload, "sha256")).decode() for k in keys]
    return transport(s["url"], body, {
        "Content-Type": "application/json", "webhook-id": mid, "webhook-timestamp": stamp,
        "webhook-signature": " ".join(signatures), "X-MCP-Subscription-Id": s["id"]
    }, allowed)


def protect(data, decrypt=False):
    # Current Windows user only. Never fall back to plaintext.
    class Blob(ctypes.Structure):
        _fields_ = [("length", ctypes.c_uint32), ("data", ctypes.c_void_p)]
    buf = ctypes.create_string_buffer(data)
    source, target = Blob(len(data), ctypes.addressof(buf)), Blob()
    crypt = ctypes.windll.crypt32
    fn = crypt.CryptUnprotectData if decrypt else crypt.CryptProtectData
    if not fn(ctypes.byref(source), None, None, None, None, 1, ctypes.byref(target)):
        raise OSError("DPAPI")
    try:
        return ctypes.string_at(target.data, target.length)
    finally:
        ctypes.windll.kernel32.LocalFree(ctypes.c_void_p(target.data))


class Vault:
    def __init__(self, root, tunnel):
        self.path = Path(root) / "ConstantineHub" / "Reaper-C0" / (hashlib.sha256(tunnel.encode()).hexdigest() + ".bin")

    def read(self):
        if not self.path.exists():
            return {}
        if self.path.stat().st_size > 65536:
            raise ValueError()
        return json.loads(protect(self.path.read_bytes(), True))

    def save(self, data):
        if not data:
            self.path.unlink(missing_ok=True)
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix("." + secrets.token_hex(8))
        try:
            tmp.write_bytes(protect(json.dumps(data).encode()))
            tmp.replace(self.path)
        finally:
            tmp.unlink(missing_ok=True)


def utc(at):
    return datetime.datetime.fromtimestamp(at, datetime.timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def fingerprint(meta):
    if not isinstance(meta, dict) or not all(isinstance(meta.get(k), str) and 0 < len(meta[k].strip()) <= 1024 for k in KEYS):
        return None
    return hashlib.sha256(json.dumps([meta[k] for k in KEYS]).encode()).hexdigest()


class Office:
    def __init__(self, report, vault=None, transport=post, seconds=900):
        self.report, self.vault, self.transport = report, vault, transport
        self.lock = threading.RLock()
        self.closed = threading.Event()
        self.end = time.monotonic() + seconds
        self.candidates, self.subs, self.history, self.outbox = {}, {}, {}, {}
        self.owner = self.route = self.generation = self.question = None
        self.enabled = False
        self.allow_questions = self.allow_deadlines = False
        self.blocked = False
        self.listed = False
        self.last_deadline = float("-inf")
        self.dormant = {}
        self.saved = vault.read() if vault else {}
        if self.saved and self.saved["expiry"] <= time.time():
            vault.save({})
            self.saved = {}

    def live(self):
        return self.enabled and not self.closed.is_set() and time.monotonic() < self.end

    def close(self):
        self.closed.set()
        with self.lock:
            self.owner = self.route = self.generation = self.question = None
            self.candidates.clear()
            self.subs.clear()
            self.dormant.clear()
            self.outbox.clear()
            self.history.clear()

    def deny(self):
        self.report("DENIED")
        raise Fault()

    def check(self, who):
        if not self.live() or not self.owner or who != self.owner:
            self.deny()

    def probe(self, who, receipt):
        with self.lock:
            if self.owner:
                self.check(who)
                return {"origin": "paired_session", "route": self.route, "generation": self.generation,
                        "events": "diagnostic", "subscriptions": [n for n in NAMES if self.active(n)]}
            if who and self.live() and len(self.candidates) < 24:
                if receipt in self.candidates:
                    self.candidates.pop(receipt)
                    self.deny()
                self.candidates[receipt] = (who, time.monotonic() + 120)
            return {"origin": "unverified", "events": "disabled"}

    def persist(self):
        if self.vault:
            data = {}
            records = {**self.dormant, **self.subs}
            if records:
                data = {"owner": self.owner, "route": self.route, "subs": records,
                        "expiry": max(s["expiry"] for s in records.values())}
            self.vault.save(data)
            self.saved = data

    def active(self, name):
        s = self.subs.get(name)
        return bool(s and s["expiry"] > time.time())

    def status(self):
        self.report("SUB " + "".join("1" if self.active(n) else "0" for n in NAMES))

    def tick(self):
        with self.lock:
            for n in list(self.subs):
                if not self.active(n):
                    self.remove(n)
            if self.question and self.question[2] <= time.monotonic():
                self.cancel()
            if self.saved and self.saved["expiry"] <= time.time() and self.vault:
                self.vault.save({})
                self.saved = {}

    def cancel(self):
        if self.question:
            self.history[self.question[0]]["status"] = "cancelled"
            self.question = None
            self.report("CLEAR")

    def remove(self, name):
        self.subs.pop(name, None)
        self.dormant.pop(name, None)
        if name == NAMES[0]:
            self.cancel()
        self.status()
        self.persist()

    def control(self, line):
        with self.lock:
            if line == "UNLINK":
                self.close()
                if self.vault:
                    self.vault.save({})
                self.saved = {}
                self.report("UNLINKED")
                return
            if re.fullmatch(r"FLAGS [01]{3}", line):
                self.allow_questions, self.allow_deadlines, self.blocked = [c == "1" for c in line[6:]]
                if not self.allow_questions or self.blocked:
                    self.cancel()
                return
            if not self.live():
                return self.report("REJECT")
            if line.startswith("BIND "):
                who, expiry = self.candidates.pop(line[5:], (None, 0))
                if self.owner or not who or expiry <= time.monotonic():
                    return self.report("REJECT")
                if self.saved and self.saved["expiry"] > time.time() and self.saved["owner"] != who:
                    return self.report("CONFLICT")
                self.owner, self.generation = who, secrets.token_hex(16)
                self.route = secrets.token_hex(16)
                if self.saved and self.saved["expiry"] > time.time():
                    # Preserve identity for refresh, never auto-enable a saved callback.
                    self.route = self.saved["route"]
                    self.dormant = {k: v for k, v in self.saved["subs"].items() if v["expiry"] > time.time()}
                self.candidates.clear()
                self.report("BOUND")
                return
            self.tick()
            if not self.owner or self.blocked:
                return self.report("REJECT")
            if line == "CANCEL" and self.question:
                self.cancel()
                return
            if line == "DEADLINE" and self.allow_deadlines and time.monotonic() - self.last_deadline >= 10:
                self.queue(NAMES[1], {"correlation_id": secrets.token_hex(12)})
                self.last_deadline = time.monotonic()
            elif self.question and line in ("A " + self.question[0], "B " + self.question[0]) and self.allow_questions:
                qid, cid, _ = self.question
                self.queue(NAMES[0], {"question_id": qid, "correlation_id": cid, "choice": line[0]})
                self.history[qid]["status"] = "recorded"
                self.question = None
                self.report("CLEAR")
            else:
                self.report("REJECT")

    def event(self, method, params):
        if method == "events/list":
            if not self.listed:
                self.listed = True
                self.report("CATALOG")
            return {"events": EVENTS}
        with self.lock:
            name, args, delivery = params.get("name"), params.get("arguments"), params.get("delivery")
            meta = params.get("_meta", {})
            # Events may omit tool metadata. Require the paired capability in every case.
            if (not self.live() or not self.owner or not isinstance(meta, dict)
                    or (any(k in meta for k in KEYS) and fingerprint(meta) != self.owner)
                    or not isinstance(args, dict) or set(args) != {"route"}
                    or not isinstance(args["route"], str)
                    or not hmac.compare_digest(args["route"].encode(), self.route.encode())):
                self.report("ROUTEFAIL")
                raise Fault()
            if (name not in NAMES or not isinstance(delivery, dict) or delivery.get("mode") != "webhook"
                    or params.get("cursor") is not None):
                raise Fault("Invalid params", -32602)
            url = delivery.get("url")
            try:
                endpoint(url)
            except ValueError:
                self.report("URLFAIL")
                raise Fault("CallbackEndpointError", -32015, "invalid_url")
            old = self.subs.get(name)
            if not old:
                old = self.dormant.get(name)
            if old and old["expiry"] <= time.time():
                old = None
            if old and old["url"] != url:
                self.deny()
            if method == "events/unsubscribe":
                if old:
                    self.remove(name)
                return {}
            ttl, key = params.get("ttlMs"), delivery.get("secret")
            if ttl is not None and (type(ttl) is not int or ttl <= 0):
                raise Fault("Invalid ttlMs", -32602)
            try:
                if (not isinstance(key, str) or not key.startswith("whsec_") or len(key) > 96
                        or not 24 <= len(base64.b64decode(key[6:], validate=True)) <= 64):
                    raise ValueError()
            except ValueError:
                raise Fault("Invalid signing secret", -32602)
            identity = json.dumps([self.owner, url, name, args], sort_keys=True).encode()
            sub = {"id": "sub_" + hashlib.sha256(identity).hexdigest(), "url": url, "key": key[6:]}
            if old and old["key"] != sub["key"]:
                sub.update(old=old["key"], rotate_until=time.time() + 30)
            elif old and old.get("rotate_until", 0) > time.time():
                sub.update(old=old["old"], rotate_until=old["rotate_until"])
            cached = (old and old is self.subs.get(name) and old["key"] == sub["key"]
                      and old["checked"] + 120 > time.time())
            generation = self.generation
        if not cached:
            challenge = secrets.token_hex(24)
            start = time.monotonic()
            try:
                status, body = signed(sub, {"type": "verification", "challenge": challenge},
                                      "msg_" + secrets.token_hex(16),
                                      lambda: self.live() and self.generation == generation, self.transport)
                echoed = json.loads(body)["challenge"]
                if not (200 <= status < 300 and len(body) <= 4096 and time.monotonic() - start < 10
                        and isinstance(echoed, str) and hmac.compare_digest(challenge.encode(), echoed.encode())):
                    raise ValueError()
            except (OSError, ValueError, KeyError, TypeError, RecursionError, http.client.HTTPException) as e:
                self.report("VERIFYFAIL")
                raise Fault("CallbackEndpointError", -32015, "timeout" if isinstance(e, TimeoutError) else "challenge_failed")
        with self.lock:
            if not self.live() or generation != self.generation:
                self.deny()
            now = time.time()
            sub.update(checked=old["checked"] if cached else now,
                       expiry=now + min(min(ttl or 900000, 900000) / 1000, self.end - time.monotonic()))
            self.subs[name] = sub
            self.dormant.pop(name, None)
            try:
                self.persist()
            except (ValueError, OSError):
                self.subs.pop(name, None)
                self.status()
                self.report("STOREFAIL")
                raise Fault("UNAVAILABLE")
            self.status()
            return {"id": sub["id"], "refreshBefore": utc(sub["expiry"]), "cursor": None, "truncated": False}

    def tool(self, name, args, meta):
        with self.lock:
            self.check(fingerprint(meta))
            if not isinstance(args, dict) or not all(isinstance(v, str) and re.fullmatch(IDENT["pattern"], v)
                                                     for v in args.values()):
                raise Fault("Invalid params", -32602)
            if name == "reaper_ack" and set(args) == {"event_id"}:
                entry = self.outbox.get(args["event_id"])
                if not entry or not entry["accepted"]:
                    raise Fault("UNKNOWN")
                if not entry["ack"]:
                    entry["ack"] = True
                    self.report("ACK " + str(NAMES.index(entry["name"])))
                return {"status": "acknowledged"}
            if name != "show_dialogue" or set(args) != {"generation", "question_id", "correlation_id"}:
                raise Fault("Invalid params", -32602)
            if args["generation"] != self.generation:
                self.deny()
            self.tick()
            qid, cid = args["question_id"], args["correlation_id"]
            if qid in self.history:
                if self.history[qid]["correlation_id"] != cid:
                    raise Fault("DUPLICATE_CONFLICT")
                return self.history[qid]
            if self.question or len(self.history) >= 16:
                raise Fault("BUSY")
            if self.blocked or not self.active(NAMES[0]) or not self.allow_questions:
                raise Fault("UNAVAILABLE")
            self.question = (qid, cid, time.monotonic() + 90)
            self.history[qid] = {"status": "accepted", "correlation_id": cid}
            self.report("QUESTION " + qid)
            return self.history[qid]

    def queue(self, name, data):
        if not self.active(name) or len(self.outbox) >= 32:
            raise Fault("UNAVAILABLE")
        mid = "evt_" + secrets.token_hex(16)
        event = {"name": name, "eventId": mid, "data": data, "timestamp": utc(time.time()), "cursor": None}
        self.outbox[mid] = {"name": name, "accepted": False, "ack": False}
        self.report("QUEUED")
        threading.Thread(target=self.deliver, args=(self.subs[name], event), daemon=True).start()

    def deliver(self, original, event):
        name = event["name"]

        def allowed():
            with self.lock:
                return (self.live() and self.owner and self.active(name) and not self.blocked
                        and original is self.subs.get(name)
                        and (self.allow_questions if name == NAMES[0] else self.allow_deadlines))
        for delay in (0, 1, 2):
            if self.closed.wait(delay) or not allowed():
                return self.report("CANCELLED")
            try:
                status, _ = signed(original, event, event["eventId"], allowed, self.transport)
            except (OSError, http.client.HTTPException):
                status = 503
            except (Fault, ValueError):
                break
            if 200 <= status < 300:
                with self.lock:
                    if not self.closed.is_set():
                        self.outbox[event["eventId"]]["accepted"] = True
                        self.report("ACCEPTED " + str(NAMES.index(name)))
                return
            if status == 410:
                with self.lock:
                    if original is self.subs.get(name):
                        self.remove(name)
            if status not in (408, 429) and not 500 <= status < 600:
                break
        self.report("SENDFAIL")
