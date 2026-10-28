#!/usr/bin/env python3
"""
edge_api.py -- GET /api/edge_api: the beta-only market comparison endpoint (Live Edge plan;
docs/live-edge/a-beta-gating.md).

Sub-prompt A ships only the gate: a request without a valid beta key (api/_beta.py,
`Authorization: Bearer <key>`) gets 401 and no data; a beta request gets an empty
comparison ("edges": []). No market data, model-vs-market gap or +EV figure exists until
Sub-prompts B to F produce it, and nothing is shown to anyone before the Terms gate passes.

Responses are never cached by a browser or the CDN (no-store, Vary: Authorization), and
only the site's own origin may call it from a browser (FACEOFF_SITE_ORIGIN).

USAGE (repo root):  python api/edge_api.py --serve [--port 8788]   a local server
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
DENIED = {"ok": False, "error": {"code": "BETA_ONLY", "message": "This endpoint is for beta testers only."}}
FAILED = {"ok": False, "error": {"code": "UNAVAILABLE", "message": "The service had an error; try again shortly."}}


def _log_crash():
    """The current exception to stderr (Vercel's logs) as its frames and type only: the message
    can quote a request value, so it is never logged."""
    t, _, tb = sys.exc_info()
    print("Traceback (most recent call last):\n" + "".join(traceback.format_tb(tb))
          + f"{t.__module__}.{t.__qualname__} (message not logged)", file=sys.stderr)


def answer(headers):
    """(status, body) for a GET with these request headers."""
    if _beta.check(headers) is None:
        return 401, DENIED
    return 200, {"ok": True, "edges": [], "status": "no market data yet"}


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
    ap = argparse.ArgumentParser(description="Serve the beta edge endpoint on localhost.")
    ap.add_argument("--serve", action="store_true", help="run a local server")
    ap.add_argument("--port", type=int, default=8788)
    a = ap.parse_args(argv)
    if not a.serve:
        ap.print_help()
        return 0
    srv = ThreadingHTTPServer(("127.0.0.1", a.port), handler)
    print(f"edge endpoint on http://127.0.0.1:{a.port}/api/edge_api (Ctrl+C to stop)")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
