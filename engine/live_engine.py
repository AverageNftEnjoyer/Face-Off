#!/usr/bin/env python3
"""
live_engine.py -- the always-on Live Edge engine (Sub-prompts D and E; docs/live-edge/d-engine.md).

Owner decision 2026-11-02: Polymarket prices are shown to every visitor in the matchup's Market
tab, kept fresh by this one process. It:
  1. reads the mapped markets from Neon `market_map` (queries.market_engine_targets) every
     DB_ACTIVE_MIN minutes while a market is within 24 h of its start or in play, every
     DB_IDLE_MIN otherwise; the refreshes keep writing the mapping (edge/market_record.py);
  2. polls CLOB /books for the due markets in one batched request (edge/polymarket.py, through
     collectors/netsafe.py), by tier (engine/live_state.py): every 5 s from T-15 min through play
     to T+4 h, every 5 min from T-24 h, every 30 min from T-14 d; nothing when no market is near;
  3. queues every changed book as a market_prices `book` row (thinned per tier, live_state
     WRITE_GAP) and writes the queue in the same database cycle, insert-only
     (queries.market_prices_insert), plus one heartbeat row in market_record_runs (mode 'engine',
     migration 0013); the connection is opened per cycle and closed, so Neon can suspend between;
  4. serves the snapshot from memory (engine/live_http.py): no Neon read per request, with the per-play
     ratings computed here (engine/live_ev.py), from the live book, the situation and the site's published call
     (mkt-calls.json, read whether or not a webhook is set; no call means no model input);
  5. rate loop, every ALERT_PASS_S: queues the fixed ev_moments rows (written in the database cycle), and posts the
     alerts when a webhook is set (engine/live_alerts.py).
  6. results posts, in the database cycle when a webhook is set (results_pass): a match's result as soon as Polymarket
     says it is over, by its sports feed (the event ended with a finished series score) or its settlement, never a
     price (held while our own result, Neon series / maps, names the other winner), then one correction if
     Polymarket's settlement or our result, once in, names the other winner (engine/live_alerts.py settled_result,
     check_post; docs/live-edge/g-market-tab.md); then one graded post per Live Call on the match (never a Monitor;
     grades_pass: held for our map data up to live_alerts.GRADE_HOLD_H after the results post). The history loop's results_watch (every RESULT_WATCH_S, Gamma only) wakes the database cycle the
     moment a match in play ends, so a post goes out ~4 to 5 minutes after the last map, not on the next cycle.

WHY POLLING, NOT THE WEBSOCKET (plan section 8 prefers a subscription): the stdlib has no
websocket client, and a hand-written RFC 6455 client would need a raw TLS socket outside
collectors/netsafe.py (checks/header_trust.py rule 6 forbids one) plus framing, masking, ping
and reconnect code to keep safe. One batched /books request covers up to 500 tokens, so polling
every 5 s costs 12 requests a minute however many matches are live, 0.4% of Polymarket's
/books limit, and its book (bid, ask, depth) is exactly what the tab shows. A websocket can
replace the hot tier later without changing the state, the writes or the endpoint.

REQUEST BUDGET (plan section 8; Polymarket's docs: CLOB /books 500 requests per 10 s, 500
tokens a request; back-off with jitter on 429 / 5xx, 3 tries, in polymarket.py; requests are
sequential). Every due market of every tier goes in the same request, so the rate is set by the
fastest tier present, not by the number of markets:
  peak (any market in play or within 15 min):  1 /books per 5 s = 12 a minute, 720 an hour
  only warm markets (T-24 h .. T-15 min):      1 per 5 min = 12 an hour
  only far markets (T-14 d .. T-24 h):         1 per 30 min = 48 a day
  nothing mapped near:                         0
  (the ratings and ev_moments add no Polymarket request: they read the polled books; mkt-calls.json is one small
  GET to our own site every 10 minutes.)
  chart history (CLOB /prices-history): at most 3 per market, once per run, SEED_PER_PASS markets
  per HIST_PASS_S (~36 markets: ~110 requests over 90 s after a restart);
  volumes and game starts (Gamma /markets, open markets): 1 per 100 markets, every VOLUME_ACTIVE_S while a
  market is near, else hourly; results (Gamma /markets?closed=true): 1 per 100 markets of the unconfirmed matches of
  the last 48 h, plus 1 open read per 100 of the unposted ones not settled, once a database cycle (results_pass);
  the results watch (Gamma /markets, open): 1 per RESULT_WATCH_S while a series market is in play with no results
  post yet (~120 an hour at most, 0 otherwise), plus one extra database cycle per match end;
  per match: its hot window (4 h 15 min) is ~3,060 polls, shared with every match live at the
  same time; per day of a tournament with matches over ~10 h: ~7,200 + ~150 + ~48 = ~7,400.
  After three failed requests in a row (each already retried 3 times) the poller backs off
  (FAIL_BACKOFF, doubling to 10 min) and every price is served marked stale.

NEON (0.25 CU, scale-to-zero after 5 min). Reads: one indexed mapping read per cycle (rows per
upcoming mapped match). Writes: the queued book rows (500-row inserts) and one heartbeat row per
cycle. A 10-minute cycle keeps the compute awake about half the time while matches are near (up
to ~$10 a month if that were all month; FACEOFF_ENGINE_DB_MINUTES=15 cuts it to about a third);
idle, one hourly cycle (~$1.6 a month). Growth: book rows per mapped market ~0.5k to 1.3k
(live_state), ~525 markets a month: ~0.3 to 0.7M rows, ~100 to 230 MB a month; heartbeats ~4.4k
rows a month; ev_moments ~750 rows a month. d-engine.md has the arithmetic.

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

import live_alerts  # noqa: E402
import live_ev  # noqa: E402
import live_http  # noqa: E402
import live_state as LS  # noqa: E402
import market_queries as MQ  # noqa: E402
import pgconn  # noqa: E402
import polymarket as PM  # noqa: E402
import queries  # noqa: E402

DB_ACTIVE_MIN = float(os.environ.get("FACEOFF_ENGINE_DB_MINUTES") or 10)
DB_IDLE_MIN = 60
DB_RETRY_S = (30, 60, 120, 300)          # a failed cycle is retried after these waits
FAIL_BACKOFF = 60                        # seconds after 3 failed polls in a row, doubling, at most 600
HIST_PASS_S = 15                 # the history / volume loop's pace
SEED_PER_PASS = 6                # markets whose chart history is read per pass
VOLUME_ACTIVE_S, VOLUME_IDLE_S = 600, 3600
ALERT_PASS_S = 15
RESULT_WATCH_S = 30              # results_watch's pace: a match's end wakes the results pass within this (+ Gamma's lag)
RESULT_SETTLE_MIN = 20           # no match is over this soon after its start (results_candidates' settle_min)
CALLS_S = 600                    # how often the site's published calls are re-read
CALLS_KEEP_S = (live_alerts.RESULT_HOLD_H + 24) * 3600   # a call is kept this long after it was last published
POLL_DEAD_S = 180                        # /health is 503 when the poller has not run for this long
MAX_RESTARTS = 5
TABLES = ("market_map", "market_prices", "market_record_runs")
OPTIONAL_TABLES = ("ev_moments",)        # migration 0014: until it is applied the rows wait in the (capped) queue


def now_utc():
    return datetime.now(timezone.utc)


def log(msg):
    print(f"{now_utc().strftime('%Y-%m-%dT%H:%M:%SZ')} {pgconn.redact(msg)}", flush=True)


class Engine:
    def __init__(self, dry_run=False, map_file=None):
        self.state = LS.State()
        self.state.started = now_utc()
        self.dry_run, self.map_file = dry_run, map_file
        self.result_hook = os.environ.get("FACEOFF_DISCORD_WEBHOOK") or ""
        self.alert_hook = os.environ.get("FACEOFF_DISCORD_LIVE_WEBHOOK") or self.result_hook
        self.calls_at = 0.0
        self.raised = None              # (match_key, side, rule) already posted; read once from Neon
        self.entry_rating = {}          # (match_key, side) -> the rating its one play posted at (this process only)
        self.alert_times = []
        self.result_times = []
        self.calls_seen = {}            # match_key -> (call, when read): a call stays after mkt-calls.json drops it
        self.results_ok = set()         # match_keys whose (earlier) results post the confirmed result agrees with
        self.result_why = {}            # match_key -> why its result is not posted yet (logged when it changes)
        self.result_woken = set()       # match_keys results_watch has woken the database cycle for (once each)
        self.grades_done = set()        # match_keys with no Live Call grade left to post (grades_pass)
        self.stop = threading.Event()
        self.poll_beat = time.monotonic()
        self.db_wake = threading.Event()
        self.poll_wake = threading.Event()     # set by a new mapping and on stop
        self.run_warned = False
        self.ev_warned = False

    # ---- mapping and writes ----
    def _targets(self, conn):
        if self.map_file:
            with open(self.map_file, encoding="utf-8") as f:
                return json.load(f)
        return queries.market_engine_targets(hours_back=int(LS.IN_PLAY.total_seconds() // 3600), conn=conn)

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
                ev = self.state.take_ev()
                log(f"dry run: {'final write' if final else 'mapping read'}, {s['markets']} markets; "
                    f"{len(rows)} book rows and {len(ev)} ev_moments rows would be written")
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
            s["ev_rows"] = self._write_moments(conn)
            if not final:
                self._results(conn)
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

    def _write_moments(self, conn):
        """The queued ev_moments rows. A missing table or a failed write never stops the cycle: the prices and the
        heartbeat go on, the rows go back in the queue (capped), and it is logged once. -> rows inserted."""
        rows = self.state.take_ev()
        if not rows:
            return 0
        try:
            missing = queries.missing_tables(OPTIONAL_TABLES, conn)
            conn.commit()
            if missing:
                raise pgconn.DBError(f"tables missing: {', '.join(missing)}")
            n = queries.ev_moments_insert(rows, conn)
            conn.commit()
            self.state.counts["ev_rows_written"] += n
            return n
        except pgconn.DBError as e:
            self.state.put_back_ev(rows)
            try:
                conn.rollback()
            except Exception:  # noqa: BLE001
                pass
            if not self.ev_warned:
                log(f"ev_moments not written ({type(e).__name__}); is migration 0014 applied?")
                self.ev_warned = True
            return 0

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

    # ---- chart history and volume: slow, and never in the way of the prices ----
    def seed_one(self, key, token, start):
        """One market's chart history: hourly to 24 h ago, 5-minute to 6 h ago, then 1-minute.
        At most 3 requests a market, once per run (at most ~1,000 points: live_state.HIST_MAX)."""
        now = int(time.time())
        begin = int(start.timestamp()) - 14 * 86400 if start else now - 14 * 86400
        spans = [(begin, now - 86400, 60), (max(begin, now - 86400), now - 6 * 3600, 5),
                 (max(begin, now - 6 * 3600), now, 1)]
        points = {}
        for a, b, fidelity in spans:
            if a < b:
                points.update(PM.price_history(token, a, b, fidelity))
        self.state.seed_history(key, sorted(points.items()))

    def hist_loop(self):
        volumes_at = watch_at = 0.0
        while not self.stop.is_set():
            now = now_utc()
            for key, token, start in self.state.seed_due(now, SEED_PER_PASS):
                self.state.seed_tried(key, now)
                try:
                    self.seed_one(key, token, start)
                except PM.PolymarketError as e:
                    log(f"chart history not read for {key[1]} ({str(e)[:120]}); will try again")
            gap = VOLUME_ACTIVE_S if self.state.active(now) else VOLUME_IDLE_S
            ids = self.state.volume_ids(now)
            if ids and time.monotonic() - volumes_at >= gap:
                volumes_at = time.monotonic()
                try:
                    self.state.set_gamma(PM.market_status(ids))
                except PM.PolymarketError as e:
                    log(f"volumes and game starts not read ({str(e)[:120]})")
            if time.monotonic() - watch_at >= RESULT_WATCH_S:
                watch_at = time.monotonic()
                self.results_watch(now)
            self.stop.wait(HIST_PASS_S)

    def results_watch(self, now):
        """Wake the database cycle (and its results_pass) the moment Polymarket says a match is over, instead of up to
        DB_ACTIVE_MIN (or DB_IDLE_MIN) later. Every RESULT_WATCH_S: one open Gamma /markets read (per 100) of the series
        markets in play and RESULT_SETTLE_MIN past their start whose match has no results post yet; a market whose
        event the feed has ended with a finished series (live_alerts.feed_winner), or that is no longer open (settled),
        wakes the cycle once per match. Only wakes: the post is decided in results_pass, from Neon and Gamma again.
        No Neon read here. Only with a webhook and results posts on, never in a dry run."""
        if not (self.result_hook and live_alerts.RESULTS) or self.dry_run:
            return
        posted = {k for k, _s, r in list(self.raised or ()) if r == "result"}
        watch = {str(i): k for k, i in self.state.in_play_series(now, RESULT_SETTLE_MIN * 60) if k not in posted}
        self.result_woken &= set(watch.values())
        ids = [i for i, k in watch.items() if k not in self.result_woken]
        if not ids:
            return
        try:
            got = PM.market_status(ids)
        except PM.PolymarketError as e:
            log(f"results watch not read ({str(e)[:120]})")
            return
        due = [watch[i] for i in ids if i not in got or live_alerts.feed_winner(got[i], None)[0]]
        if due:
            self.result_woken.update(due)
            log(f"results watch: {len(due)} match(es) over; waking the database cycle")
            self.db_wake.set()

    # ---- the published calls: the model's input to the pre-match estimate, webhook or not ----
    def read_calls(self):
        if self.calls_at and time.monotonic() - self.calls_at < CALLS_S:
            return
        self.calls_at = time.monotonic()
        try:
            got = live_alerts.read_calls()
        except Exception as e:  # noqa: BLE001  (the last calls stay; no call means no model input, not an error)
            log(f"published calls not read ({type(e).__name__})")
            return
        self.state.set_calls(got)
        t = time.time()
        for k, c in got.items():         # the results post names the call the page published before the match,
            self.calls_seen[k] = (c, t)  # which mkt-calls.json drops once the match is over
        for k in [k for k, (_c, at) in self.calls_seen.items() if t - at > CALLS_KEEP_S]:
            del self.calls_seen[k]

    # ---- Discord alerts (live_alerts): only with a webhook, and never in a dry run ----
    def alert_pass(self, now):
        if self.raised is None:
            self.raised = queries.edge_alerts_raised()      # before anything posts: a restart never repeats one
        self.alert_times = [t for t in self.alert_times if time.time() - t < 3600]
        for b in self.state.board(now):
            snap = self.state.match(b["k"], now)
            for play in live_alerts.plays(snap, now, live_ev.bar(getattr(self.state, "table", None))) if snap else []:
                key = (b["k"], play["side"], play["rule"])
                pk = key[:2]
                if len(self.alert_times) >= live_alerts.MAX_PER_HOUR:
                    continue
                if pk in live_alerts.played(self.raised):
                    # one play per match, market and side: a later rating is never a second play; only amber -> green
                    # posts one short note (only when this process posted the amber: after a restart, nothing)
                    if not live_alerts.upgrade_due(self.raised, pk, self.entry_rating.get(pk), play):
                        continue
                    call = (self.calls_seen.get(b["k"]) or (None, 0))[0]   # the site's chance for the match, if any
                    row, text = live_alerts.upgrade_row(play, snap, now), live_alerts.upgrade_message(
                        play, snap, call, getattr(self.state, "table", None))
                else:
                    call = (self.calls_seen.get(b["k"]) or (None, 0))[0]   # the site's chance and reasons, if any
                    row, text = live_alerts.row(play, snap, now), live_alerts.message(
                        play, snap, now, call, getattr(self.state, "table", None))
                    self.entry_rating[pk] = play["rate"]["rating"]
                row["rules_version"] = live_ev.rules_version(getattr(self.state, "table", None))
                queries.edge_alert_insert(row)   # logged first: at most one post
                self.raised.add((pk[0], pk[1], row["rule"]))
                self.alert_times.append(time.time())
                ok = live_alerts.send(self.alert_hook, text)
                self.state.alert_moment(key[0], key[1], key[2], now, self.raised)
                log(f"alert {row['rule']} {key[0]} {key[1]}: {'posted' if ok else 'NOT posted'}")

    def _results(self, conn):
        """The results posts, inside the database cycle (no extra Neon wake-up). Never fails the cycle."""
        if not (self.result_hook and live_alerts.RESULTS) or self.dry_run:
            return
        for name, step in (("results", self.results_pass), ("grades", self.grades_pass)):
            try:
                step(conn, now_utc())
            except (pgconn.DBError, PM.PolymarketError, OSError, ValueError, KeyError, TypeError) as e:
                try:
                    conn.rollback()
                except Exception:  # noqa: BLE001
                    pass
                log(f"{name} pass failed ({pgconn.redact(type(e).__name__)})")

    def _ours(self, c, conn):
        ours = live_alerts.our_result(queries.our_series_result(c["team_a"], c["team_b"], c["start"], conn=conn),
                                      c["team_a"], c["team_b"], c["bo"])
        conn.commit()
        return ours

    def _why(self, k, why):
        if self.result_why.get(k) != why:
            self.result_why[k] = why
            log(f"result {k}: {why}")

    def results_pass(self, conn, now):
        """One post per match as soon as Polymarket says it is over (live_alerts.settled_result: its sports feed's
        finished series on the series market's event, or its settlement of the series market; never a price; held only
        while our match data, when already in, names the other winner). A posted match is then checked until our match
        data is in (live_alerts.check_post): meanwhile against Polymarket's settlement, then against our data; the
        first naming the other winner gets one correction (rule "correction"). Right after a correction, the Live Calls
        on the match get their grades ("playcorrection" for a grade that named the other result, "playresult" for one
        still held), counted in the same hourly cap; after a first results post they wait in grades_pass. Up to RESULT_HOLD_H after the start. Logged in edge_alerts
        first, like the alerts. Runs in every database cycle; results_watch wakes the cycle the moment a match ends.
        Requests: one Gamma /markets?closed=true read per 100 markets of the matches not confirmed yet, plus one open
        read per 100 markets of the unposted matches Polymarket has not settled, per cycle."""
        if self.raised is None:
            self.raised = queries.edge_alerts_raised(conn=conn)
        self.result_times = [t for t in self.result_times if time.time() - t < 3600]
        cands = live_alerts.candidates(queries.results_candidates(hours_back=live_alerts.RESULT_HOLD_H,
                                                                  settle_min=RESULT_SETTLE_MIN, conn=conn))
        conn.commit()
        todo = [c for k, c in cands.items() if k not in self.results_ok and not live_alerts.posted_results(self.raised, k)[1]]
        if not todo:
            return
        new = [c for c in todo if not live_alerts.posted_results(self.raised, c["k"])[0]]
        ids = [c["pm_market_id"] for c in todo] + [mm["pm_market_id"] for c in new for mm in c["maps"].values()]
        gamma = PM.market_status(ids, closed=True) if ids else {}   # settled markets: an unsettled one is absent
        # the unposted matches' markets Polymarket has not settled yet: the open read carries its feed's "ended" score
        rest = [i for c in new for i in [c["pm_market_id"]] + [mm["pm_market_id"] for mm in c["maps"].values()]
                if str(i) not in gamma]
        for i, v in (PM.market_status(rest) if rest else {}).items():
            gamma.setdefault(i, v)
        for c in todo:
            k = c["k"]
            if len(self.result_times) >= live_alerts.RESULTS_PER_HOUR:
                return
            sides, _fixed = live_alerts.posted_results(self.raised, k)
            g = gamma.get(str(c["pm_market_id"])) or {}
            if sides:
                ours = self._ours(c, conn)
                state, side = live_alerts.check_post(sides, ours, c["team_a"], c["team_b"])
                if state == live_alerts.WAIT:
                    # our data not in yet: Polymarket's settlement, once in, checks a post read from its feed
                    pm = live_alerts.settled_result(c, gamma, None) if g.get("settled_token") else None
                    if not (pm and pm["ok"] and pm["side"] not in sides):
                        self._why(k, "posted; our match data not in yet")
                        continue
                    got = pm
                elif state == "ok":
                    self.results_ok.add(k)
                    continue
                else:
                    got = {"side": side, "winner": ours["winner"], "loser": c["team_b"] if side == "a" else c["team_a"],
                           "score": ours.get("score"), "checked": True, "maps": ours.get("maps")}
            else:
                # our data read once Polymarket has ended or settled the series
                ended = g.get("settled_token") or live_alerts.feed_winner(g, c["bo"])[0]
                ours = self._ours(c, conn) if ended else None
                got = live_alerts.settled_result(c, gamma, ours)
                if not got["ok"]:
                    self._why(k, f"not posted ({got['state']}): {got['why']}")
                    continue
            start = LS._aware(g.get("game_start")) or LS._aware(c["start"])
            close, why = live_alerts.pre_start_price(queries.pre_start_rows(k, start, conn=conn), start)
            conn.commit()
            if close is None:
                log(f"result {k}: no price line ({why})")
            r = {"k": k, "mid": c["mid"], "event": c["event"], "a": c["team_a"], "b": c["team_b"], "side": got["side"],
                 "winner": got["winner"], "loser": got["loser"], "score": got["score"], "close": close,
                 "checked": got["checked"], "maps": got.get("maps")}
            call = (self.calls_seen.get(k) or (None, 0))[0]
            # no call held: the page had none if this process read the calls while the match was listed (it was up
            # before the start); a correction falls back to the call the earlier post was logged with
            if call is None and sides:
                call = live_alerts.call_from_post(queries.result_posts(k, conn=conn), c)
                conn.commit()
            r["call_known"] = call is not None or (self.state.started is not None and self.state.started <= LS._aware(c["start"]))
            # after a correction, the Live Calls on this match, graded by the same winner, post right after it
            # (live_alerts.play_grades: a corrected grade, or one still held): room for all of them under the hourly
            # cap, or the match waits for the next cycle. After a first results post the grades wait in grades_pass.
            grades = []
            if sides:
                grades = live_alerts.play_grades(MQ.play_posts(k, conn=conn), got["side"])
                conn.commit()
            if len(self.result_times) + 1 + len(grades) > live_alerts.RESULTS_PER_HOUR:
                return
            if sides:
                rule = live_alerts.CORRECTION
                text, hit = live_alerts.correction_message(r, call, sorted(sides)[0])
            else:
                rule = "result"
                text, hit = live_alerts.result_message(r, call)
            queries.edge_alert_insert(live_alerts.result_row(r, call, now, rule), conn)
            conn.commit()
            self.raised.add((k, got["side"], rule))
            if got["checked"]:                       # otherwise checked against our data on the next cycles
                self.results_ok.add(k)
            self.result_times.append(time.time())
            ok = live_alerts.send(self.result_hook, text)
            log(f"{rule} {k} {got['side']} hit={hit} from {got.get('source') or 'our data'}: "
                f"{'posted' if ok else 'NOT posted'}")
            for p, prule, phit in grades:
                ptext = (live_alerts.play_result_message if prule == live_alerts.PLAY_RESULT
                         else live_alerts.play_correction_message)(p, r, phit)
                queries.edge_alert_insert(live_alerts.play_result_row(p, r, phit, now, prule), conn)   # logged first
                conn.commit()
                self.raised.add((k, p["side"], prule))
                self.result_times.append(time.time())
                ok = live_alerts.send(self.result_hook, ptext)
                log(f"{prule} {k} {p['side']} hit={phit}: {'posted' if ok else 'NOT posted'}")

    def _status(self, c):
        """Polymarket's word on one match's markets (series and maps): the settled ones, then the open ones (its feed)."""
        ids = [c["pm_market_id"]] + [mm["pm_market_id"] for mm in c["maps"].values()]
        gamma = PM.market_status(ids, closed=True)
        rest = [i for i in ids if str(i) not in gamma]
        for i, v in (PM.market_status(rest) if rest else {}).items():
            gamma.setdefault(i, v)
        return gamma

    def grades_pass(self, conn, now):
        """The Live Call grades (live_alerts.play_grades; never a Monitor, owner 2026-12-03), after the match's results
        post: each waits until our match data has the maps (names and rounds; live_alerts.our_result "maps"), at most
        live_alerts.GRADE_HOLD_H after the results post, then posts with what is known (Polymarket's feed rounds or
        settled map markets, else the result alone). Graded by the winner the posts named (posted_win: the correction's
        when one went out); held while our data names the other winner (results_pass corrects first). Logged in
        edge_alerts first; inside the results posts' hourly cap. Reads: edge_alerts (in memory) for the matches with a
        results post and a play not graded; per such match its edge_alerts rows and our result each cycle, and Gamma (1
        to 2 requests) only when a grade posts. A match with nothing left to grade (its plays were Monitors) is not read
        again in this process."""
        if self.raised is None:
            self.raised = queries.edge_alerts_raised(conn=conn)
        raised = list(self.raised)          # a copy: the rate loop adds to the set meanwhile
        posted = {k for k, _s, r in raised if r == "result"}
        graded = {(k, s) for k, s, r in raised if r == live_alerts.PLAY_RESULT}
        due = {k for k, s in live_alerts.played(raised) if k in posted and (k, s) not in graded} - self.grades_done
        if not due:
            return
        cands = live_alerts.candidates(queries.results_candidates(hours_back=live_alerts.RESULT_HOLD_H,
                                                                  settle_min=RESULT_SETTLE_MIN, conn=conn))
        conn.commit()
        for k in sorted(due):
            c = cands.get(k)
            if c is None:                      # past the results window: nothing more is posted for it
                self.grades_done.add(k)
                continue
            rows = MQ.play_posts(k, conn=conn)
            conn.commit()
            side, posted_at = live_alerts.posted_win(rows)
            grades = [g for g in live_alerts.play_grades(rows, side) if g[1] == live_alerts.PLAY_RESULT] if side else []
            if not grades:
                self.grades_done.add(k)        # Monitors only (no grade post), or already graded
                continue
            ours = self._ours(c, conn)
            win = c["team_a"] if side == "a" else c["team_b"]
            if ours and ours["winner"] != win:
                self._why(k, "grades held: our data names the other winner (the correction goes first)")
                continue
            held = (now - posted_at).total_seconds() < live_alerts.GRADE_HOLD_H * 3600 if posted_at else False
            if not (ours and ours.get("maps")) and held:
                self._why(k, "grades held: waiting for our map data")
                continue
            if len(self.result_times) + len(grades) > live_alerts.RESULTS_PER_HOUR:
                return
            gamma = self._status(c)
            got = live_alerts.settled_result(c, gamma, ours)
            if not (got.get("ok") and got["side"] == side):
                got = {}
            got = {"score": got.get("score") or (ours or {}).get("score"), "maps": got.get("maps") or (ours or {}).get("maps")}
            g = gamma.get(str(c["pm_market_id"])) or {}
            start = LS._aware(g.get("game_start")) or LS._aware(c["start"])
            close, _why = live_alerts.pre_start_price(queries.pre_start_rows(k, start, conn=conn), start)
            conn.commit()
            r = {"k": k, "mid": c["mid"], "a": c["team_a"], "b": c["team_b"], "side": side, "winner": win,
                 "loser": c["team_b"] if side == "a" else c["team_a"], "score": got.get("score"), "close": close,
                 "maps": got.get("maps")}
            for p, prule, phit in grades:
                queries.edge_alert_insert(live_alerts.play_result_row(p, r, phit, now, prule), conn)   # logged first
                conn.commit()
                self.raised.add((k, p["side"], prule))
                self.result_times.append(time.time())
                ok = live_alerts.send(self.result_hook, live_alerts.play_result_message(p, r, phit))
                log(f"{prule} {k} {p['side']} hit={phit} maps={'ours' if ours and ours.get('maps') else 'polymarket' if r['maps'] else 'none'}: "
                    f"{'posted' if ok else 'NOT posted'}")

    def rate_pass(self, now):
        """One pass: the calls when due, the alerts when a webhook is set, the ev_moments rows. One failing never stops the others."""
        self.read_calls()
        if self.alert_hook and not self.dry_run:
            try:
                self.alert_pass(now)
            except (pgconn.DBError, OSError, ValueError, KeyError, TypeError) as e:
                log(f"alert pass failed ({pgconn.redact(type(e).__name__)})")
        self.state.record_moments(now, self.raised or ())

    def rate_loop(self):
        while not self.stop.is_set():
            try:
                self.rate_pass(now_utc())
            except Exception as e:  # noqa: BLE001  (bad data never stops the prices; logged by type only)
                log(f"rate pass failed ({type(e).__name__})")
            self.stop.wait(ALERT_PASS_S)

    def alive(self):
        return (time.monotonic() - self.poll_beat) < POLL_DEAD_S and not self.stop.is_set()

    # ---- supervision ----
    def supervise(self, port):
        srv = live_http.serve(self.state, self.alive, host=os.environ.get("FACEOFF_HOST") or "127.0.0.1", port=port)
        log(f"serving on :{port}; {'dry run, mapping from ' + self.map_file if self.dry_run else 'Neon mapping'}")
        loops = {"db": self.db_loop, "poll": self.poll_loop, "hist": self.hist_loop, "rate": self.rate_loop}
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
