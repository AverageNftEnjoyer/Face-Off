#!/usr/bin/env python3
"""
notes_api.py -- the on-demand matchup notes endpoint: GET /api/notes_api.
A Vercel Python serverless function (the `handler` class below) and, with
--serve, the same handler on localhost for development. Stdlib only.

Contract and the decision to serve notes on request (not pre-rendered):
docs/site/notes-contracts.md section 4. In short:

  GET /api/notes_api?v=<inputs_version>&a=<team>&b=<team>&asof=<YYYY-MM-DD|latest>
                     [&day=<YYYY-MM-DD>][&event=<name>][&limit=1..24]
  GET /api/notes_api?v=<inputs_version>&team=<team>&asof=...[&day=...][&event=...]

The body is insights/notes.py's tool output (get_notes / team_notes) plus
`asof_resolved` and `inputs_version`. The engine is the same one the CLI, the
tests and the future chatbot call: this file only parses, validates, caches
and sets HTTP headers.

SNAPSHOT
  viewer/notes-inputs.json, written by viewer/build_bundle.py at build time and
  shipped with the function (vercel.json `includeFiles`). Fallback when it is
  not in the function bundle: the static copy the page build publishes,
  public/notes/<v>/core.json and the quarter shards its index names, fetched
  once from this deployment and joined (all or nothing). Loaded once per
  warm instance; a request for another version gets 409 STALE_VERSION.

CACHING
  200 responses: CDN for a day (the URL carries v, so a new snapshot is a new
  URL; nothing stale is served), browsers for 5 minutes. A small LRU inside
  the warm instance. Errors: short or none (section 4 table).

USAGE (local):  python api/notes_api.py --serve [--port 8787]
"""
import argparse
import json
import os
import re
import sys
import threading
import time
import traceback
from collections import OrderedDict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402

import notes as NT  # noqa: E402

SNAPSHOT = os.path.join(paths.VIEWER, "notes-inputs.json")
MAX_PARAM = 80          # longest team / event name accepted
LRU_SIZE = 512
_DAY = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_VER = re.compile(r"^[0-9a-f]{12}$")

STATUS = {"BAD_REQUEST": 400, "BAD_DATE": 400, "SAME_TEAM": 400, "UNKNOWN_TEAM": 404,
          "STALE_VERSION": 409, "MISSING_FIELDS": 503, "BAD_SCHEMA": 503, "UNAVAILABLE": 503}
# (browser, CDN). The CDN serves a day-old answer at once for up to a week while it fetches a
# fresh one (stale-while-revalidate), so no visitor waits on a cold function; the page asks
# with its data version (v=), so a new build never reads another build's notes.
CACHE_OK = ("public, max-age=300", "max-age=86400, stale-while-revalidate=604800")
CACHE_SHORT = ("public, max-age=60", "max-age=300")
CACHE_NONE = ("no-store", "no-store")

_state = {"bundle": None, "version": None}
_lru = OrderedDict()
_lock = threading.Lock()      # the local server is threaded; Vercel runs one request at a time


def _load_local(path=None):
    path = path or SNAPSHOT
    if not os.path.exists(path):
        return None
    with open(path, encoding="utf-8") as f:
        return json.load(f)


# Per file: the build refuses any published notes file over 500 KB (notes_data.write_shards);
# the core is ~125 KB and each quarter shard at most 39 KB on 2026-10-28 (growth: notes.shard_inputs)
REMOTE_MAX_BYTES = 1024 * 1024
REMOTE_WORKERS = 8                    # shards fetched in parallel (4 a year of history)


REMOTE_DEADLINE = 8.0       # seconds for the whole fallback load: under the function's maxDuration (10 s)


def _fetch_json(host, path, deadline):
    import netsafe          # only this rare fallback needs it
    left = deadline - time.monotonic()
    if left <= 0.5:
        raise OSError("notes snapshot fallback out of time")
    with netsafe.open(f"https://{host}/notes/{path}", {host}, timeout=min(8, left),
                      max_bytes=REMOTE_MAX_BYTES) as r:
        return json.loads(r.read().decode("utf-8"))


def _load_remote(version):
    """The page build's static copy of the snapshot, from this deployment: https to the host
    Vercel's environment names, no redirect off it, each body capped (collectors/netsafe.py).
    The copy is notes/<version>/core.json plus the quarter shards its index names
    (notes.shard_inputs); all of them or nothing: a missing, foreign or altered shard makes
    the whole load fail (partial history would silently change notes), and the joined
    snapshot must hash to `version`."""
    from concurrent.futures import ThreadPoolExecutor
    deadline = time.monotonic() + REMOTE_DEADLINE     # one budget for every host and file
    for host in (os.environ.get("VERCEL_URL"), os.environ.get("VERCEL_PROJECT_PRODUCTION_URL")):
        if not host:
            continue
        try:
            core = _fetch_json(host, f"{version}/core.json", deadline)
            names = core.get("shards")
            if (core.get("inputs_version") != version or not isinstance(names, list)
                    or not all(isinstance(n, str) and NT.SHARD_NAME.match(n) for n in names)):
                continue
            with ThreadPoolExecutor(max_workers=REMOTE_WORKERS) as ex:
                got = list(ex.map(lambda n: _fetch_json(host, f"{version}/{n}.json", deadline), names))
            sec = NT.join_shards(core, dict(zip(names, got)))
            if NT.snapshot_version(sec) == version:
                return sec
        except (OSError, ValueError, KeyError, TypeError, IndexError):   # NetRefused is a ValueError
            continue
    return None


def snapshot(version):
    """-> (bundle dict {"notes": section}, its version) or raises NT.NotesError."""
    if _state["bundle"] is None:
        sec = _load_local()
        if sec is None and version:
            sec = _load_remote(version)
        if sec is None:
            raise NT.NotesError("UNAVAILABLE", "The notes snapshot could not be loaded.")
        sec = NT.unpack_inputs(sec)     # the file packs series and lineups (notes_data.write_inputs)
        _state["bundle"], _state["version"] = {"notes": sec}, sec.get("inputs_version")
    if version and version != _state["version"]:
        raise NT.NotesError("STALE_VERSION", "This page was built from another data snapshot; reload it.",
                            requested=version, current=_state["version"])
    return _state["bundle"], _state["version"]


PARAMS = {"v", "team", "a", "b", "asof", "day", "event", "limit"}   # the page's nxUrl sends only these


def _param(q, k, required=False):
    v = (q.get(k) or [None])[0]
    if v is not None:
        v = v.strip()
        if not v or len(v) > MAX_PARAM:
            raise NT.NotesError("BAD_REQUEST", f"Parameter {k!r} must be 1-{MAX_PARAM} characters.", field=k)
    elif required:
        raise NT.NotesError("BAD_REQUEST", f"Missing parameter {k!r}.", field=k)
    return v


def answer(query):
    """Query string -> (HTTP status, body dict, (browser, CDN) cache headers).
    Every failure is the structured error contract, never an exception."""
    with _lock:
        return _answer(query)


def _answer(query):
    try:
        q = parse_qs(query or "", keep_blank_values=True)
        extra = sorted(set(q) - PARAMS)
        if extra:       # junk query strings would each miss the CDN cache and run the function
            raise NT.NotesError("BAD_REQUEST", f"Unknown parameter {extra[0][:20]!r}.", field="query")
        v = _param(q, "v")
        if v is not None and not _VER.match(v):
            raise NT.NotesError("BAD_REQUEST", "v must be the 12-hex inputs_version.", field="v")
        team, a, b = _param(q, "team"), _param(q, "a"), _param(q, "b")
        if not team and not (a and b):
            raise NT.NotesError("BAD_REQUEST", "Pass a and b (a matchup) or team.", field="a")
        asof = _param(q, "asof") or "latest"
        if asof != "latest" and not _DAY.match(asof):
            raise NT.NotesError("BAD_DATE", "asof must be YYYY-MM-DD or latest.", field="asof", value=asof)
        day, event = _param(q, "day"), _param(q, "event")
        lim = _param(q, "limit")
        if lim is not None:
            if not (lim.isascii() and lim.isdigit()):   # str.isdigit alone admits '²', which int() rejects
                raise NT.NotesError("BAD_REQUEST", "limit must be an integer from 1 to 24.", field="limit")
            lim = int(lim)
        if day is not None and not _DAY.match(day):
            raise NT.NotesError("BAD_DATE", "day must be YYYY-MM-DD.", field="day", value=day)
        bundle, ver = snapshot(v)
        key = (ver, team, a, b, asof, day, event, lim)
        if key in _lru:
            _lru.move_to_end(key)
            return _lru[key]
        out = (NT.team_notes(team, asof, bundle, day, event, lim) if team
               else NT.get_notes(a, b, asof, bundle, match_day=day, event=event, limit=lim))
        if out["ok"]:
            out["asof_resolved"] = bundle["notes"]["live_cutoff"] if asof == "latest" else asof
            out["inputs_version"] = ver
            res = (200, out, CACHE_OK)
        else:
            res = (STATUS.get(out["error"]["code"], 400), out, CACHE_SHORT)
        _lru[key] = res
        if len(_lru) > LRU_SIZE:
            _lru.popitem(last=False)
        return res
    except NT.NotesError as e:
        code = STATUS.get(e.code, 400)
        return code, NT._fail(e), (CACHE_NONE if code >= 409 else CACHE_SHORT)
    except Exception:   # a bug, not a bad request: log it, answer the contract, cache nothing
        return _internal_error()


def _log_crash():
    """The current exception to stderr (Vercel's logs) as its frames and type only: the message
    can quote a query value (a team name, a key), so it is never logged."""
    t, _, tb = sys.exc_info()
    print("Traceback (most recent call last):\n" + "".join(traceback.format_tb(tb))
          + f"{t.__module__}.{t.__qualname__} (message not logged)", file=sys.stderr)


def _internal_error():
    """The generic answer to an unexpected exception: the traceback goes to stderr (Vercel's
    logs) without the exception's message, the body names no exception, message or path, and
    nothing caches it."""
    _log_crash()
    return 503, NT._fail(NT.NotesError("UNAVAILABLE", "The notes service had an error; try again shortly.")), CACHE_NONE


class handler(BaseHTTPRequestHandler):
    """Vercel's Python runtime calls this class (its name is the contract)."""

    def _send(self, status, body, cache):
        raw = json.dumps(body, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", cache[0])
        self.send_header("Vercel-CDN-Cache-Control", cache[1])
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(raw)

    def do_GET(self):
        try:
            status, body, cache = answer(urlparse(self.path).query)
        except Exception:   # answer() catches its own; this covers the request parsing around it
            status, body, cache = _internal_error()
        self._send(status, body, cache)

    do_HEAD = do_GET

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, HEAD, OPTIONS")
        self.send_header("Access-Control-Max-Age", "86400")
        self.end_headers()

    def do_POST(self):
        self._send(405, NT._fail(NT.NotesError("BAD_REQUEST", "Use GET.")), CACHE_NONE)

    def log_message(self, fmt, *args):   # quiet locally; Vercel logs requests itself
        pass


def main(argv=None):
    ap = argparse.ArgumentParser(description="Serve the notes endpoint on localhost.")
    ap.add_argument("--serve", action="store_true", help="run a local server")
    ap.add_argument("--port", type=int, default=8787)
    a = ap.parse_args(argv)
    if not a.serve:
        ap.print_help()
        return 0
    if not os.path.exists(SNAPSHOT):
        print(f"no snapshot at {SNAPSHOT}: run python viewer/build_bundle.py first")
        return 1
    srv = ThreadingHTTPServer(("127.0.0.1", a.port), handler)
    print(f"notes endpoint on http://127.0.0.1:{a.port}/api/notes_api (Ctrl+C to stop)")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
