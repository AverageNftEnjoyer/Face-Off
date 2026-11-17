#!/usr/bin/env python3
"""
live_http.py -- the live engine's public JSON endpoint (Live Edge D/E; docs/live-edge/d-engine.md).

Served from memory only (engine/live_state.State): a request never reads Neon and never calls
Polymarket. Plain HTTP on 127.0.0.1 behind Caddy on the same Lightsail instance (engine/deploy/Caddyfile:
automatic HTTPS for live.faceoffcs.com, reverse proxy to this port).

  GET /v1/m/<match_key>   one mapped match: per market (series, map1..) and side best bid / ask,
                          the ask net of the taker fee, spread, depth, last check, stale flag
                          (live_state.State.match), and per side of the series market its rating, estimate, range,
                          points, EV, limit at this moment, stake guide and reason (live_ev); 404 when not held
  GET /v1/h/<key>/<kind>  one market's chart points (live_state HIST_MAX at most)
  GET /v1/board           every held match's series prices and best rating, for the tab's list of other matches
  GET /v1/matches         the held matches (keys, teams, start, state, kinds), at most MAX_MATCHES
  GET /v1/oddslog         GATED (beta key in Authorization, api/_beta.py; private, no-store): the props odds log's aggregate
                          summary.json from the same box (props/props_oddslog.py). Called by api/oddslog_api.py (Vercel), which
                          forwards the visitor's key; no CORS header allows Authorization, so a browser cannot call it here
  GET /health             200 while the poller is alive, else 503; counts only (no-store)
  GET /                   what this is

Rules (CLAUDE.md, the same as api/: checks/header_trust.py checks engine/ too):
  * no request header decides anything. The only header read is X-Faceoff-Client-IP, and only
    when FACEOFF_PROXY=caddy and the connection comes from loopback (our own Caddy, which
    overwrites any value a client sent with the address it accepted the connection from:
    header_up in engine/deploy/Caddyfile), and only to pick a rate-limit bucket; a wrong value
    could only spread one caller over more buckets, and the global cap still bounds the total;
  * the one gated route (/v1/oddslog) trusts only the beta key in Authorization (_beta.check, fails closed with no
    FACEOFF_BETA_KEYS in the environment), answers private, no-store, and serves aggregates only;
  * Access-Control-Allow-Origin is fixed: FACEOFF_SITE_ORIGIN (default https://faceoffcs.com),
    never echoed; no credentials, no cookies;
  * bounded: GET / HEAD / OPTIONS only, no request body read, a 10 s socket timeout, at most
    MAX_CONNS requests at once, responses capped (MAX_BODY), a per-IP token bucket (RATE_PER_S,
    BURST) and a global one (GLOBAL_PER_S), the bucket table capped (MAX_BUCKETS);
  * anti-framing and nosniff headers on every response (as vercel.json);
  * no access log: the handler logs no IP, path or header. Rate-limit buckets live in memory for
    BUCKET_IDLE_S at most and are never written anywhere (Privacy Policy, Section 2).
Stdlib only.
"""
import ipaddress
import json
import os
import re
import sys
import threading
import time
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402,F401  (puts every code folder on sys.path)

import _beta  # noqa: E402  (api/_beta.py: the beta-key gate)

SITE_ORIGIN = os.environ.get("FACEOFF_SITE_ORIGIN", "https://faceoffcs.com")
PROXY = os.environ.get("FACEOFF_PROXY", "")             # "caddy": the client IP comes from our Caddy
MAX_CONNS = 64
MAX_BODY = 256 * 1024          # a match is a few KB; /v1/matches at MAX_MATCHES is ~80 KB; /v1/board at MAX_MATCHES is
                               # ~100 KB (a red match carries only the word; green and amber are ~250 bytes more, and few)
RATE_PER_S, BURST = 1.0, 20    # per caller: the tab asks once per 5 s from T-15 min through play
GLOBAL_PER_S, GLOBAL_BURST = 200.0, 400
MAX_BUCKETS = 20_000
BUCKET_IDLE_S = 120
ODDS_DIR = os.environ.get("FACEOFF_ODDS_DIR") or "/var/lib/faceoff-oddslog"   # the odds logger's store (same box)
ODDS_TTL_S = 30
_odds = {"at": 0.0, "doc": None}
KEY = re.compile(r"^/v1/m/([0-9a-f]{16})$")
HIST = re.compile(r"^/v1/h/([0-9a-f]{16})/(series|map[1-9])$")


class Bucket:
    __slots__ = ("tokens", "at")

    def __init__(self, burst, now):
        self.tokens, self.at = float(burst), now

    def take(self, rate, burst, now):
        self.tokens = min(float(burst), self.tokens + (now - self.at) * rate)
        self.at = now
        if self.tokens >= 1:
            self.tokens -= 1
            return True
        return False


class Limiter:
    """Per-caller and global token buckets, in memory only."""

    def __init__(self):
        self.lock = threading.Lock()
        self.buckets = {}
        self.all = Bucket(GLOBAL_BURST, time.monotonic())
        self.swept = time.monotonic()

    def allow(self, who):
        now = time.monotonic()
        with self.lock:
            if now - self.swept > 30:
                for k in [k for k, b in self.buckets.items() if now - b.at > BUCKET_IDLE_S]:
                    del self.buckets[k]
                self.swept = now
            if not self.all.take(GLOBAL_PER_S, GLOBAL_BURST, now):
                return False
            b = self.buckets.get(who)
            if b is None:
                if len(self.buckets) >= MAX_BUCKETS:
                    return False             # the table is full: refuse rather than grow
                b = self.buckets[who] = Bucket(BURST, now)
            return b.take(RATE_PER_S, BURST, now)


def oddslog_summary(now=None):
    """The odds logger's summary.json (aggregates only, ~10 KB), re-read at most every ODDS_TTL_S; None when it is
    missing, unreadable, over MAX_BODY or not the expected shape (the page then says there is no summary yet)."""
    now = time.monotonic() if now is None else now
    if _odds["doc"] is None or now - _odds["at"] > ODDS_TTL_S:
        doc = None
        try:
            with open(os.path.join(ODDS_DIR, "summary.json"), "rb") as f:
                raw = f.read(MAX_BODY + 1)
            doc = json.loads(raw) if len(raw) <= MAX_BODY else None
        except (OSError, ValueError):
            doc = None
        _odds["doc"] = doc if isinstance(doc, dict) and doc.get("v") == 1 else None
        _odds["at"] = now
    return _odds["doc"]


def _ip(text):
    try:
        return str(ipaddress.ip_address(str(text or "").strip()))
    except ValueError:
        return None


class Handler(BaseHTTPRequestHandler):
    server_version = "faceoff-live"
    sys_version = ""
    timeout = 10                       # a slow client is dropped (StreamRequestHandler)

    def version_string(self):
        return self.server_version

    def log_message(self, format, *args):  # noqa: A002  (no access log: nothing about the caller is kept)
        pass

    def _caller(self):
        peer = self.client_address[0] if self.client_address else "?"
        if PROXY == "caddy" and peer in ("127.0.0.1", "::1"):
            via = _ip(self.headers.get("X-Faceoff-Client-IP"))
            if via:
                return via
        return peer

    def _send(self, code, obj, cache):
        body = b"" if obj is None else json.dumps(obj, separators=(",", ":"), ensure_ascii=True).encode("ascii")
        if len(body) > MAX_BODY:
            code, body, cache = 503, b'{"ok":false,"error":"response too large"}', "no-store"
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", cache)
        self.send_header("Access-Control-Allow-Origin", SITE_ORIGIN)
        self.send_header("Access-Control-Allow-Methods", "GET, HEAD, OPTIONS")
        self.send_header("Access-Control-Max-Age", "86400")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Content-Security-Policy", "default-src 'none'; frame-ancestors 'none'")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Strict-Transport-Security", "max-age=63072000")
        self.end_headers()
        if self.command != "HEAD" and body:
            self.wfile.write(body)

    def _route(self):
        if not self.server.limiter.allow(self._caller()):
            return self._send(429, {"ok": False, "error": "rate limited"}, "no-store")
        path = self.path.split("?", 1)[0]
        state, now = self.server.state, datetime.now(timezone.utc)
        m = KEY.match(path)
        if m:
            snap = state.match(m.group(1), now)
            if snap is None:
                return self._send(404, {"ok": False, "error": "no market held for this match"}, "public, max-age=60")
            live = any(x["tier"] == "hot" for x in snap["markets"])
            # shorter than the tab's 5 s refresh, so a refresh never gets the browser's previous copy
            return self._send(200, snap, "public, max-age=2" if live else "public, max-age=30")
        m = HIST.match(path)
        if m:
            pts = state.history(m.group(1), m.group(2))
            if pts is None:
                return self._send(404, {"ok": False, "error": "no market held"}, "public, max-age=60")
            return self._send(200, {"v": 1, "points": pts}, "public, max-age=60")
        if path == "/v1/oddslog":
            if _beta.check(self.headers) is None:
                return self._send(401, {"ok": False, "error": "beta key required"}, "private, no-store")
            return self._send(200, {"ok": True, "summary": oddslog_summary()}, "private, no-store")
        if path == "/v1/board":
            return self._send(200, {"v": 1, "matches": state.board(now)}, "public, max-age=10")
        if path == "/v1/matches":
            return self._send(200, {"v": 1, "now": now.strftime("%Y-%m-%dT%H:%M:%SZ"), "matches": state.matches(now)},
                              "public, max-age=30")
        if path == "/health":
            h = state.health(now)
            alive = self.server.alive()
            return self._send(200 if alive else 503, dict(h, ok=alive), "no-store")
        if path == "/":
            return self._send(200, {"service": "Faceoff live market prices (Polymarket; not affiliated)",
                                    "endpoints": ["/v1/m/<match_key>", "/v1/h/<match_key>/<market>", "/v1/board", "/v1/matches", "/health"]}, "public, max-age=3600")
        return self._send(404, {"ok": False, "error": "not found"}, "public, max-age=3600")

    def do_GET(self):  # noqa: N802
        self._route()

    def do_HEAD(self):  # noqa: N802
        self._route()

    def do_OPTIONS(self):  # noqa: N802
        self._send(204, None, "public, max-age=86400")

    def _refuse(self):
        self._send(405, {"ok": False, "error": "method not allowed"}, "no-store")

    do_POST = do_PUT = do_DELETE = do_PATCH = _refuse     # noqa: N815  (no request body is ever read)


class Server(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = MAX_CONNS
    allow_reuse_address = True

    def __init__(self, addr, state, alive):
        super().__init__(addr, Handler)
        self.state, self.alive, self.limiter = state, alive, Limiter()
        self.slots = threading.BoundedSemaphore(MAX_CONNS)

    def process_request(self, request, client_address):
        if not self.slots.acquire(blocking=False):      # too many at once: drop the connection
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except Exception:
            self.slots.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.slots.release()

    def handle_error(self, request, client_address):     # never print the caller's address
        print("live_http: a request failed", file=sys.stderr)


def serve(state, alive, host="127.0.0.1", port=8080):
    """Start the server in a daemon thread. -> the Server (call .shutdown() to stop it)."""
    srv = Server((host, port), state, alive)
    threading.Thread(target=srv.serve_forever, name="http", daemon=True).start()
    return srv
