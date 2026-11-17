#!/usr/bin/env python3
"""
oddslog_api.py -- GET /api/oddslog_api: the beta-only odds-log summary for the #beta page's Odds log panel.

WHERE THE DATA IS: the props odds forward log runs on the Lightsail box (props/props_oddslog.py) and writes an
aggregate-only summary.json there. Vercel functions are stdlib only with no database driver and the plan bans a Neon
query per request (docs/live-edge/a-beta-gating.md), so the summary does not go through Neon. The live engine on the
same box serves it at GET /v1/oddslog behind the same beta check (engine/live_http.py); this function is the gated
api/ endpoint the page calls. It checks the visitor's key itself (_beta.check, 401 and no data without one), then
relays the engine's answer, forwarding the same `Authorization: Bearer <key>` so the box checks it again (its own
FACEOFF_BETA_KEYS). The engine host is fixed (netsafe: https, this host only, no redirect elsewhere, capped body).

Responses are never cached by a browser or the CDN (no-store, Vary: Authorization), only the site's own origin may call
it from a browser (FACEOFF_SITE_ORIGIN), and it never takes a flag, id or plan from the request.

USAGE (repo root):  python api/oddslog_api.py --serve [--port 8789]   a local server (calls the live engine)
"""
import argparse
import json
import os
import sys
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402,F401

import _beta  # noqa: E402

ORIGIN = os.environ.get("FACEOFF_SITE_ORIGIN", "https://faceoffcs.com")
ENGINE_HOST = "live.faceoffcs.com"
ENGINE_URL = f"https://{ENGINE_HOST}/v1/oddslog"
MAX_BYTES = 256 * 1024
DENIED = {"ok": False, "error": {"code": "BETA_ONLY", "message": "This endpoint is for beta testers only."}}
FAILED = {"ok": False, "error": {"code": "UNAVAILABLE", "message": "The service had an error; try again shortly."}}


def _log_crash():
    """The current exception to stderr (Vercel's logs) as its frames and type only: the message
    can quote a request value, so it is never logged."""
    t, _, tb = sys.exc_info()
    print("Traceback (most recent call last):\n" + "".join(traceback.format_tb(tb))
          + f"{t.__module__}.{t.__qualname__} (message not logged)", file=sys.stderr)


def _fetch(auth):
    """The engine's JSON object (parsed, capped), or None when it cannot be had. `auth` is the visitor's own
    Authorization header value, forwarded as is."""
    import netsafe
    try:
        with netsafe.open(ENGINE_URL, {ENGINE_HOST}, headers={"Authorization": auth, "Accept": "application/json",
                                                              "User-Agent": "faceoff-oddslog-api"},
                          timeout=8, max_bytes=MAX_BYTES) as r:
            doc = json.loads(r.read())
    except Exception:  # noqa: BLE001  (network, HTTP status, JSON: the page shows its no-data state)
        return None
    return doc if isinstance(doc, dict) and doc.get("ok") is True else None


def answer(headers, fetch=_fetch):
    """(status, body) for a GET with these request headers."""
    if _beta.check(headers) is None:
        return 401, DENIED
    got = fetch(headers.get("Authorization") or headers.get("authorization") or "")
    if got is None:
        return 502, FAILED
    return 200, {"ok": True, "summary": got.get("summary")}


class handler(BaseHTTPRequestHandler):
    """Vercel's Python runtime calls this class (its name is the contract)."""

    def _cors(self):
        self.send_header("Access-Control-Allow-Origin", ORIGIN)
        self.send_header("Vary", "Origin, Authorization")

    def _send(self, status, body):
        raw = json.dumps(body, separators=(",", ":")).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "private, no-store")
        self.send_header("Vercel-CDN-Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        if status == 401:
            self.send_header("WWW-Authenticate", 'Bearer realm="faceoff-beta"')
        self._cors()
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(raw)

    def do_GET(self):
        try:
            status, body = answer(self.headers)
        except Exception:   # a bug: traceback to stderr (Vercel's logs), a generic body to the client
            _log_crash()
            status, body = 503, FAILED
        self._send(status, body)

    do_HEAD = do_GET

    def do_OPTIONS(self):
        self.send_response(204)
        self._cors()
        self.send_header("Access-Control-Allow-Methods", "GET, HEAD, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Authorization")
        self.send_header("Access-Control-Max-Age", "86400")
        self.end_headers()

    def do_POST(self):
        self._send(405, {"ok": False, "error": {"code": "BAD_REQUEST", "message": "Use GET."}})

    def log_message(self, fmt, *args):   # quiet locally; Vercel logs requests itself
        pass


def main(argv=None):
    ap = argparse.ArgumentParser(description="Serve the beta odds-log endpoint on localhost.")
    ap.add_argument("--serve", action="store_true", help="run a local server")
    ap.add_argument("--port", type=int, default=8789)
    a = ap.parse_args(argv)
    if not a.serve:
        ap.print_help()
        return 0
    srv = ThreadingHTTPServer(("127.0.0.1", a.port), handler)
    print(f"odds log endpoint on http://127.0.0.1:{a.port}/api/oddslog_api (Ctrl+C to stop)")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
