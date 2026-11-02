#!/usr/bin/env python3
"""
live_engine.py -- the always-on Live Edge engine (Sub-prompts D and E; docs/live-edge/d-engine.md).

Owner decision 2026-11-02: Polymarket prices are shown to every visitor in the matchup's Market
tab, kept fresh by this one process. It:
  1. reads the mapped markets from Neon `market_map` (queries.market_engine_targets) every
     DB_ACTIVE_MIN minutes while a market is within 24 h of its start or in play, every
     DB_IDLE_MIN otherwise; the refreshes keep writing the mapping (edge/market_record.py);
  2. polls CLOB /books for the due markets in one batched request (edge/polymarket.py, through
     collectors/netsafe.py), by tier (engine/live_state.py): every 12 s from T-15 min through play
     to T+4 h, every 5 min from T-24 h, every 30 min from T-14 d; nothing when no market is near;
  3. queues every changed book as a market_prices `book` row (thinned per tier, live_state
     WRITE_GAP) and writes the queue in the same database cycle, insert-only
     (queries.market_prices_insert), plus one heartbeat row in market_record_runs (mode 'engine',
     migration 0013); the connection is opened per cycle and closed, so Neon can suspend between;
  4. serves the snapshot from memory (engine/live_http.py): no Neon read per request.

WHY POLLING, NOT THE WEBSOCKET (plan section 8 prefers a subscription): the stdlib has no
websocket client, and a hand-written RFC 6455 client would need a raw TLS socket outside
collectors/netsafe.py (checks/header_trust.py rule 6 forbids one) plus framing, masking, ping
and reconnect code to keep safe. One batched /books request covers up to 500 tokens, so polling
every 12 s costs 5 requests a minute however many matches are live, 0.17% of Polymarket's
/books limit, and its book (bid, ask, depth) is exactly what the tab shows. A websocket can
replace the hot tier later without changing the state, the writes or the endpoint.

REQUEST BUDGET (plan section 8; Polymarket's docs: CLOB /books 500 requests per 10 s, 500
tokens a request; back-off with jitter on 429 / 5xx, 3 tries, in polymarket.py; requests are
sequential). Every due market of every tier goes in the same request, so the rate is set by the
fastest tier present, not by the number of markets:
  peak (any market in play or within 15 min):  1 /books per 12 s = 5 a minute, 300 an hour
  only warm markets (T-24 h .. T-15 min):      1 per 5 min = 12 an hour
  only far markets (T-14 d .. T-24 h):         1 per 30 min = 48 a day
  nothing mapped near:                         0
  per match: its hot window (4 h 15 min) is ~1,275 polls, shared with every match live at the
  same time; per day of a tournament with matches over ~10 h: ~3,000 + ~150 + ~48 = ~3,200.
  After three failed requests in a row (each already retried 3 times) the poller backs off
  (FAIL_BACKOFF, doubling to 10 min) and every price is served marked stale.

NEON (0.25 CU, scale-to-zero after 5 min). Reads: one indexed mapping read per cycle (rows per
upcoming mapped match). Writes: the queued book rows (500-row inserts) and one heartbeat row per
cycle. A 10-minute cycle keeps the compute awake about half the time while matches are near (up
to ~$10 a month if that were all month; FACEOFF_ENGINE_DB_MINUTES=15 cuts it to about a third);
idle, one hourly cycle (~$1.6 a month). Growth: book rows per mapped market ~0.5k to 1.3k
(live_state), ~525 markets a month: ~0.3 to 0.7M rows, ~100 to 230 MB a month; heartbeats ~4.4k
rows a month. d-engine.md has the arithmetic.

RUN (repo root):
  python engine/live_engine.py                   DATABASE_URL (the writer role, pooler URL)
  python engine/live_engine.py --dry-run --map-file PATH [--port 8080] [--once]
      no database: the mapping from a JSON file (rows shaped like market_engine_targets, read
      again each cycle), the queued rows are counted and dropped; --once: one poll, print, exit
Env: DATABASE_URL, FACEOFF_SITE_ORIGIN (CORS origin, default https://faceoffcs.com), PORT
(default 8080), FACEOFF_HOST (default 127.0.0.1: only Caddy reaches it), FACEOFF_PROXY=caddy
(rate-limit by the address Caddy accepted), FACEOFF_ENGINE_DB_MINUTES.
Supervision: each loop runs in a thread the main loop restarts when it dies (backoff); the main
loop exits non-zero when a loop dies MAX_RESTARTS times in 10 minutes, so the host restarts the
process (systemd Restart=always, engine/deploy/faceoff-live.service). SIGTERM / SIGINT: stop polling, write the queue and a
last heartbeat, exit 0. Logs: one line per cycle, counts only; never the URL (pgconn.redact),
never a caller. Stdlib only (+ psycopg through db/pgconn.py).
"""
import argparse
import json
import os
import signal
import sys
import threading
import time
import traceback
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402,F401  (puts every code folder on sys.path)

import live_http  # noqa: E402
import live_state as LS  # noqa: E402
import pgconn  # noqa: E402
import polymarket as PM  # noqa: E402
import queries  # noqa: E402

DB_ACTIVE_MIN = float(os.environ.get("FACEOFF_ENGINE_DB_MINUTES") or 10)
DB_IDLE_MIN = 60
DB_RETRY_S = (30, 60, 120, 300)          # a failed cycle is retried after these waits
FAIL_BACKOFF = 60                        # seconds after 3 failed polls in a row, doubling, at most 600
POLL_DEAD_S = 180                        # /health is 503 when the poller has not run for this long
MAX_RESTARTS = 5
TABLES = ("market_map", "market_prices", "market_record_runs")


def now_utc():
    return datetime.now(timezone.utc)


def log(msg):
    print(f"{now_utc().strftime('%Y-%m-%dT%H:%M:%SZ')} {pgconn.redact(msg)}", flush=True)


class Engine:
    def __init__(self, dry_run=False, map_file=None):
        self.state = LS.State()
        self.state.started = now_utc()
        self.dry_run, self.map_file = dry_run, map_file
        self.stop = threading.Event()
        self.poll_beat = time.monotonic()
        self.db_wake = threading.Event()
        self.poll_wake = threading.Event()     # set by a new mapping and on stop
        self.run_warned = False

    # ---- mapping and writes ----
    def _targets(self, conn):
        if self.map_file:
            with open(self.map_file, encoding="utf-8") as f:
                return json.load(f)
        return queries.market_engine_targets(conn=conn)

    def db_cycle(self, final=False):
        """One database cycle: read the mapping (unless final), write the queue, a heartbeat.
        -> True when it succeeded."""
        rows = self.state.take_pending()
        s = {"markets": len(self.state.markets), "rows": len(rows), "written": 0,
             "requests": PM.REQUESTS[0], "pending_dropped": self.state.dropped, "final": final}
        conn = None
        try:
            if self.dry_run:
                if not final:
                    s["markets"] = self.state.set_targets(self._targets(None), now_utc())
                self.poll_wake.set()
                self.state.db_ok_at, self.state.db_error = now_utc(), None
                log(f"dry run: {'final write' if final else 'mapping read'}, {s['markets']} markets; "
                    f"{len(rows)} book rows would be written")
                return True
            conn = pgconn.connect(timeout=15, retry_wait=5)     # a waking Neon compute gets one retry
            missing = queries.missing_tables(TABLES, conn)
            conn.commit()
            if missing:
                raise pgconn.DBError(f"tables missing: {', '.join(missing)} (migrations not applied)")
            if not final:
                s["markets"] = self.state.set_targets(self._targets(conn), now_utc())
                conn.commit()
                self.poll_wake.set()
            if rows:
                s["written"] = queries.market_prices_insert(rows, conn)
                conn.commit()
                self.state.counts["rows_written"] += s["written"]
            rows = []
            self.state.db_ok_at, self.state.db_error = now_utc(), None
            self._heartbeat(conn, True, s, None)
            log(f"{'final cycle' if final else 'cycle'}: {s['markets']} markets mapped; {s['rows']} book rows, {s['written']} new; "
                f"Polymarket requests {PM.REQUESTS[0]}")
            return True
        except (pgconn.DBError, OSError, ValueError) as e:
            if rows:
                self.state.put_back(rows)
            self.state.db_error = pgconn.redact(f"{type(e).__name__}: {e}")[:300]
            log(f"database cycle failed ({self.state.db_error}); {len(self.state.pending)} rows queued; "
                "serving the last mapping")
            if conn is not None:
                self._heartbeat(conn, False, s, self.state.db_error)
            return False
        finally:
            if conn is not None:
                try:
                    conn.close()
                except Exception:  # noqa: BLE001
                    pass

    def _heartbeat(self, conn, ok, s, error):
        try:
            conn.rollback()
            queries.market_record_run_insert("engine", ok, s, error, None, conn)
            conn.commit()
        except pgconn.DBError as e:
            try:
                conn.rollback()
            except Exception:  # noqa: BLE001
                pass
            if not self.run_warned:      # e.g. migration 0013 not applied yet: prices are still written
                log(f"heartbeat not written ({e}); is migration 0013 applied?")
                self.run_warned = True

    def db_loop(self):
        fails = 0
        while not self.stop.is_set():
            ok = self.db_cycle()
            fails = 0 if ok else fails + 1
            if ok:
                wait = 60 * (DB_ACTIVE_MIN if self.state.active(now_utc()) else DB_IDLE_MIN)
            else:
                wait = DB_RETRY_S[min(fails, len(DB_RETRY_S)) - 1]
            self.db_wake.wait(wait)
            self.db_wake.clear()

    # ---- polling ----
    def poll_once(self):
        now = now_utc()
        toks, keys = self.state.due_tokens(now)
        if not toks:
            return 0
        was_active = self.state.active(now)
        try:
            books = PM.books(toks)
        except PM.PolymarketError as e:
            self.state.poll_failed(keys, now, str(e)[:300])
            log(f"poll failed ({e}); {self.state.poll_fail} in a row")
            return -1
        q = self.state.apply_books(keys, books, now_utc())
        if not was_active and self.state.active(now):
            self.db_wake.set()
        return q

    def poll_loop(self):
        backoff = FAIL_BACKOFF
        while not self.stop.is_set():
            self.poll_beat = time.monotonic()
            r = self.poll_once()
            if r == -1 and self.state.poll_fail >= 3:
                self.stop.wait(backoff)
                backoff = min(600, backoff * 2)
                continue
            backoff = FAIL_BACKOFF
            self.poll_wake.wait(self.state.next_due_in(now_utc()))
            self.poll_wake.clear()

    def alive(self):
        return (time.monotonic() - self.poll_beat) < POLL_DEAD_S and not self.stop.is_set()

    # ---- supervision ----
    def supervise(self, port):
        srv = live_http.serve(self.state, self.alive, host=os.environ.get("FACEOFF_HOST") or "127.0.0.1", port=port)
        log(f"serving on :{port}; {'dry run, mapping from ' + self.map_file if self.dry_run else 'Neon mapping'}")
        loops = {"db": self.db_loop, "poll": self.poll_loop}
        threads, deaths = {}, []

        def start(name):
            def run():
                try:
                    loops[name]()
                except Exception:  # noqa: BLE001  (logged, the supervisor restarts it)
                    log(f"{name} loop crashed:\n" + traceback.format_exc(limit=5))
            t = threading.Thread(target=run, name=name, daemon=True)
            t.start()
            threads[name] = t

        for n in loops:
            start(n)
        code = 0
        while not self.stop.is_set():
            self.stop.wait(5)
            for n, t in list(threads.items()):
                if not t.is_alive() and not self.stop.is_set():
                    deaths.append(time.monotonic())
                    deaths[:] = [d for d in deaths if time.monotonic() - d < 600]
                    if len(deaths) >= MAX_RESTARTS:
                        log(f"{n} loop died {len(deaths)} times in 10 minutes; exiting for the host to restart")
                        self.stop.set()
                        self.poll_wake.set()
                        code = 1
                        break
                    time.sleep(min(30, 2 ** len(deaths)))
                    log(f"restarting the {n} loop")
                    start(n)
        srv.shutdown()
        self.db_wake.set()
        for t in threads.values():
            t.join(timeout=20)
        self.db_cycle(final=True)      # the queue and a last heartbeat
        log("stopped")
        return code


def main(argv=None):
    ap = argparse.ArgumentParser(description="Faceoff live market engine (Live Edge D/E).")
    ap.add_argument("--dry-run", action="store_true", help="no database: --map-file gives the mapping")
    ap.add_argument("--map-file", help="JSON list of mapping rows (queries.ENGINE_TARGET_KEYS)")
    ap.add_argument("--port", type=int, default=int(os.environ.get("PORT") or 8080))
    ap.add_argument("--once", action="store_true", help="dry run: one mapping read and one poll, print, exit")
    a = ap.parse_args(argv)
    if a.dry_run != bool(a.map_file):
        ap.error("--dry-run and --map-file go together")
    eng = Engine(dry_run=a.dry_run, map_file=a.map_file)
    if a.once:
        eng.db_cycle()
        n = eng.poll_once()
        now = now_utc()
        print(json.dumps({"queued": n, "health": eng.state.health(now),
                          "matches": [eng.state.match(m["match_key"], now) for m in eng.state.matches(now)]},
                         indent=1, default=str))
        return 0

    def stop(signum, frame):
        log(f"signal {signum}: stopping")
        eng.stop.set()
        eng.db_wake.set()
        eng.poll_wake.set()
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    return eng.supervise(a.port)


if __name__ == "__main__":
    sys.exit(main())
