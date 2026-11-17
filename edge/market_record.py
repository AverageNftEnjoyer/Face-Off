#!/usr/bin/env python3
"""
market_record.py -- record Polymarket prices for every mapped CS2 market (Live Edge plan,
Sub-prompt C; docs/live-edge/c-market-recording.md), so every match from now on counts toward
the pre-registered tests (docs/research/lookback-model-vs-polymarket-2026-10-26.md; rules A and
B in docs/research/after-map-1-2026-10-26.md). Backend only: nothing reaches the site, and the
prediction ledger is not touched (rows join it, and market_map, through match_key).

ONE PASS (no loop of its own; the daily and live refresh workflows run it):
  0. Local gate: when no tracked match (both teams known) starts within the next BOOK_AHEAD
     hours or started within the last HISTORY_BACK hours (the data working copy: the bundle,
     else collectors/events.discover), stop: no Polymarket request, no database connection, so a
     quiet live run never wakes Neon. With --live (the 15-minute live refresh) the gate is the
     closing window and the match itself only: a match starting within WINDOW_BEFORE hours or
     started within BOOK_BACK. --force skips the gate.
  1. Schema: migrate.ensure (production is only checked: the refresh's first step applies
     migrations as the owner, docs/security/06-open-database.md); then the tables and columns
     it writes are checked.
  2. Mapping: edge/market_map.py's plan, written to market_map as deltas. The daily refresh maps
     from the bundle; the live refresh maps from the working copy's events (collectors/events
     .discover, the same events the bundle is built from) and only adds rows or fills unmapped
     ones (keep_mapped), so a match whose teams were decided, or a map-3 market Polymarket
     listed, since the last daily run is still recorded.
  2b. Starts: Polymarket's current gameStartTime (Gamma /markets, open and closed: 2 requests per 100 markets) for
     every mapped market whose start is within the next BOOK_AHEAD hours or the last HISTORY_BACK; a start that moved
     (by at most MAX_START_MOVE hours) is written to market_map.pm_start (queries.market_map_set_starts). The mapping
     reads the event listing's start once and a started event drops out of the listing, so before this a moved start
     was never corrected (27 of 140 mapped markets, 2026-11-02..11) and the plays record's CLV and pre / live phase,
     the ledger's closing line and the price windows below read the wrong start. The engine follows the moved start
     in memory (live_state.State.set_gamma); this makes it the record. A Gamma failure here skips only this step.
  3. Books: one CLOB /books snapshot of both sides of every mapped market whose scheduled start
     is within the next BOOK_AHEAD hours or the last BOOK_BACK (pre-match and in play) ->
     market_prices, source `book`. When a market is in play (start to start + BOOK_BACK), the
     pass takes IN_PLAY_SNAPS - 1 more snapshots of the in-play markets, SNAP_GAP seconds apart:
     the in-play spread (at a map-2 dip, rule B) can only be measured from books seen live.
     --no-wait (both live refreshes since 2026-11-11) takes the one snapshot only: the live
     engine records every in-play book every 5 s (engine/live_engine.py).
  4. Price windows: for mapped markets whose window (WINDOW_BEFORE hours before the scheduled
     start to WINDOW_AFTER after it) ended within the last HISTORY_BACK hours and is not stored
     on both sides, /prices-history for both tokens -> source `history`: the pre-match part
     (T-6h..T) at PRE_FIDELITY minutes, the in-play part (T..T+4h) at INPLAY_FIDELITY.
     At most MAX_HISTORY_MARKETS a pass, oldest first; the rest wait for the next pass.
Why this cadence: CS2 markets trade mostly in the last hours before a match and GitHub's
schedules are best effort (2026-10-26: 5 of 96 live runs landed, the daily ones hours late), so a
pass rarely lands inside the window; /prices-history serves past points (settled markets too),
so the window is filled once it has passed. Depth and spread cannot be read back later: books
exist only for the moments a pass ran.
Why 5 minutes before the start and 1 minute after: before the start the price drifts and the
tests read one point (the close), which 5 minutes resolves; in play a map ends in a few minutes
and rule B reads the first point of a dip, which needs 1-minute points. 1-minute pre-match would
add 288 rows a market (+46%) for no test that reads them; the market-history backfill (W2)
stores the same grid, so recorded and backfilled series are read the same way.

REQUEST BUDGET (plan section 8; polymarket.py: back-off with jitter on 429 / 5xx, 3 tries, all
sequential). Per pass: mapping 1 to 3 Gamma /events pages (at most polymarket.MAX_PAGES = 5);
books ceil(tokens / 500) /books requests per snapshot (1 today), IN_PLAY_SNAPS snapshots at most
(3); price windows 4 /prices-history requests per market (2 sides x 2 fidelities; at most
4 x MAX_HISTORY_MARKETS = 160). Typical pass 2 + 1..3 + 4 x (markets whose window closed since
the last pass): about 5 to 40; worst case 168 before retries. Per day (~150 tracked matches a
month x ~3.5 mapped markets = ~18 markets a day; ~4 daily + ~5 live passes land): ~70 history
requests + ~9 x 6 mapping and book requests = ~125 a day; the worst case is 9 x 168 = ~1,500.
Polymarket's limits: /books 500 per 10 s, /prices-history 1,000 per 10 s, Gamma /events 500 per
10 s. A gated pass makes none.

NEON GROWTH (market_prices; per mapped market, per point; 0.25 CU plan):
  history: (72 points at 5 min + 240 at 1 min) x 2 sides = 624 rows a market (measured on settled
    CS2 markets 2026-10-27: 72 and 240 points a side; side b's price is 1 - side a's within 0.003
    on average). ~150 tracked matches a month x ~3.5 markets = ~525 markets: ~330k rows a month.
  books: ~30 mapped markets inside 24 h before .. 4 h after their start x 2 sides = ~60 rows a
    snapshot, + 2 in-play snapshots x ~6 in-play markets x 2 sides; ~9 connected passes a day:
    ~20k rows a month.
  ~350k rows a month x ~330 bytes (row + key index) = ~115 MB a month, ~1.4 GB a year; storing
  only side a's history would halve it (owner's call). market_record_runs: ~300 rows a month.
  The reads are indexed and return only the rows needed, the writes are deltas (500-row
  inserts, ON CONFLICT DO NOTHING).

NEVER BREAKS A REFRESH, NEVER SILENT: every outcome is one summary line (and a row in
market_record_runs when the database was reached; on GitHub also the run page's summary). A
failure (Polymarket unreachable, the database unavailable, the tables missing, a crash) is a
::warning:: and exit 1, which the workflow step's continue-on-error keeps from failing the run,
while the run summary lists the step as needing attention. What was written before a failure is
kept. A due match with nothing mapped is a ::notice::.

USAGE (repo root):
  python edge/market_record.py            one pass, written to Neon (DATABASE_URL)
  python edge/market_record.py --dry-run  the same Polymarket requests, prints what it would
                                          write; never connects to the database (targets come
                                          from this pass's own mapping)
  options: --bundle PATH (default viewer/data-bundle.json), --live (the live refresh: the
           narrower gate, mapping from the working copy), --force (skip the local gate),
           --no-wait (one book snapshot, no in-play repeats: the live refreshes, since the
           engine records in-play books every 5 s; saves ~2 billed minutes an in-play Actions run)
Stdlib only (+ psycopg through db/queries.py).
"""
import argparse
import json
import os
import sys
import time
import traceback
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402,F401  (puts every code folder on sys.path)

import market_map as MM  # noqa: E402
import pgconn  # noqa: E402
import polymarket as PM  # noqa: E402
import queries  # noqa: E402

BOOK_AHEAD = 24               # hours: books for markets starting within this...
BOOK_BACK = 4                 # ...or that started this recently (in play: a whole BO3)
HISTORY_BACK = 48             # hours: price windows are filled while the start is this recent
WINDOW_BEFORE = 6             # the price window: hours before Polymarket's scheduled start...
WINDOW_AFTER = 4              # ...to hours after it: a whole BO3, so the price after map 1
                              # (median 47 min in) and during map 2 (rule B) is kept
PRE_FIDELITY = 5              # minutes between /prices-history points before the start
INPLAY_FIDELITY = 1           # ...and after it (in play)
IN_PLAY_SNAPS = 3             # book snapshots a pass takes while a market is in play...
SNAP_GAP = 60                 # ...this many seconds apart (2 extra requests, ~2 min of runner)
MAX_HISTORY_MARKETS = 40      # price windows filled per pass (4 requests each)
MAX_START_MOVE = 12           # hours: a gameStartTime further than this from the stored start is not trusted
TABLES = ("market_map", "market_prices", "market_record_runs")
COLUMNS = {"market_prices": ("fidelity",)}          # migration 0007


def _gh():
    return bool(os.environ.get("GITHUB_ACTIONS"))


def _say(msg, level=None):
    """Print one line; level 'warning' / 'notice' is a GitHub annotation on a workflow run."""
    if level and _gh():
        print(f"::{level}::market_record: {' '.join(str(msg).split())}")   # an annotation is one line
    else:
        print(f"market_record: {level + ': ' if level else ''}{msg}")


def _step_summary(text):
    path = os.environ.get("GITHUB_STEP_SUMMARY")
    if not path:
        return
    try:
        with open(path, "a", encoding="utf-8") as f:
            f.write(f"### Polymarket recorder\n\n{text}\n\n")
    except OSError:
        pass


def _local_events(bundle):
    """Tracked events from the data working copy: the bundle's, else collectors/events.discover()
    (the bundle's events are discover()'s, sorted by start)."""
    if bundle is not None:
        return bundle["data"]["events"]
    import events as E
    return sorted(E.discover(), key=lambda e: e["start"])


def due(events, now, ahead=BOOK_AHEAD, back=HISTORY_BACK):
    """Tracked matches (both teams known) whose start is within the next `ahead` hours or the
    last `back` (widened by the mapping's TIME_TOLERANCE: the stored start is Polymarket's);
    a match with only a day counts for that day."""
    lo = now - timedelta(hours=back) - MM.TIME_TOLERANCE
    hi = now + timedelta(hours=ahead) + MM.TIME_TOLERANCE
    n = 0
    for e in events:
        for m in e.get("matches") or []:
            if not (m.get("t1") and m.get("t2")):
                continue
            start = MM._faceoff_start(m)
            if start is not None:
                n += lo <= start <= hi
            elif m.get("day"):
                n += lo.date().isoformat() <= m["day"] <= hi.date().isoformat()
    return n


def _start(r):
    """A mapped row's scheduled start: Polymarket's, else Faceoff's (aware datetime or None)."""
    for k in ("pm_start", "match_start"):
        v = r.get(k)
        t = v if isinstance(v, datetime) else MM._ts(v)
        if t:
            return t.astimezone(timezone.utc)
    return None


def _memory_targets(rows, now, lo_hours, hi_hours):
    """--dry-run: the mapped rows of this pass whose start is in [now - lo_hours, now + hi_hours],
    shaped like the queries' targets."""
    out = []
    for r in rows or []:
        s = _start(r)
        if r["status"] == "mapped" and s and now - timedelta(hours=lo_hours) <= s <= now + timedelta(hours=hi_hours):
            out.append({"match_key": r["match_key"], "market_kind": r["market_kind"], "pm_market_id": r["pm_market_id"],
                        "token_a": r["token_a"], "token_b": r["token_b"], "start": s})
    return sorted(out, key=lambda t: (t["start"], t["match_key"], t["market_kind"]))


def in_play(targets, now):
    """The targets whose scheduled start has passed and is within BOOK_BACK hours."""
    return [t for t in targets if t["start"] <= now <= t["start"] + timedelta(hours=BOOK_BACK)]


def book_rows(targets, books, fetched_at):
    """market_prices rows (source `book`) for both sides of each target; a side whose book has
    neither a bid nor an ask (a closed market) is skipped. observed_at is the book's own time."""
    out = []
    for t in targets:
        for side in ("a", "b"):
            tok = t[f"token_{side}"]
            if tok not in books:
                continue
            q = PM.quote(books[tok])
            if q["best_bid"] is None and q["best_ask"] is None:
                continue
            at = datetime.fromtimestamp(q["at_ms"] / 1000, timezone.utc) if q["at_ms"] else fetched_at
            out.append({"match_key": t["match_key"], "market_kind": t["market_kind"], "side": side, "source": "book",
                        "observed_at": at, "token_id": tok, "pm_market_id": t["pm_market_id"],
                        "best_bid": q["best_bid"], "best_ask": q["best_ask"], "spread": q["spread"],
                        "ask_depth_usd": q["ask_depth_usd"], "bid_depth_usd": q["bid_depth_usd"], "tick": q["tick"],
                        "fetched_at": fetched_at})
    return out


def history_rows(t):
    """market_prices rows (source `history`) for one target's price window, both sides: the
    pre-match part [T - WINDOW_BEFORE, T) at PRE_FIDELITY minutes, the in-play part
    [T, T + WINDOW_AFTER] at INPLAY_FIDELITY (4 /prices-history requests). All four are fetched
    before anything is returned, so a window is never stored half."""
    start = t["start"]
    parts = ((start - timedelta(hours=WINDOW_BEFORE), start, PRE_FIDELITY, False),
             (start, start + timedelta(hours=WINDOW_AFTER), INPLAY_FIDELITY, True))
    out = []
    for side in ("a", "b"):
        tok = t[f"token_{side}"]
        for lo, hi, fid, closed in parts:
            fetched_at = datetime.now(timezone.utc)
            for ts, p in PM.price_history(tok, lo.timestamp(), hi.timestamp(), fid):
                at = datetime.fromtimestamp(ts, timezone.utc)
                if lo <= at and (at <= hi if closed else at < hi) and 0 <= p <= 1:
                    out.append({"match_key": t["match_key"], "market_kind": t["market_kind"], "side": side,
                                "source": "history", "observed_at": at, "token_id": tok,
                                "pm_market_id": t["pm_market_id"], "price": p, "fidelity": fid,
                                "fetched_at": fetched_at})
    return out


def _map(bundle, events, now, conn, s):
    """Step 2: plan the mapping and write it (from the working copy: keep_mapped). -> the rows."""
    import collect_liquipedia as C
    src = bundle if bundle is not None else {"data": {"events": events, "teams": {}}}
    teams = MM.Teams(MM.faceoff_teams(src), C.cached_aliases(), C.cached_page_redirects(), MM.OVERRIDES)
    since = (now - timedelta(hours=MM.PAST_HOURS)).strftime("%Y-%m-%dT%H:%M:%SZ")
    rows, _ = MM.plan(src, PM.cs2_events(since), now, teams)
    s["map_rows"] = len(rows)
    s["map_mapped"] = sum(r["status"] == "mapped" for r in rows)
    s["map_source"] = "bundle" if bundle is not None else "working copy"
    if conn is not None:
        s["map_written"] = list(queries.market_map_upsert(rows, conn, keep_mapped=bundle is None))
        conn.commit()
    return rows


def moved_starts(targets, gamma):
    """[(match_key, market_kind, pm_market_id, start)] for each target whose Polymarket gameStartTime (`gamma`:
    polymarket.market_status) differs from its stored start by more than a minute and at most MAX_START_MOVE hours."""
    out = []
    for t in targets:
        g = gamma.get(str(t["pm_market_id"])) or {}
        new = MM._ts(g.get("game_start"))
        old = t["start"] if isinstance(t["start"], datetime) else MM._ts(t["start"])
        if new is None or old is None:
            continue
        new = new.astimezone(timezone.utc)
        if 60 < abs((new - old).total_seconds()) <= MAX_START_MOVE * 3600:
            out.append((t["match_key"], t["market_kind"], t["pm_market_id"], new))
    return out


def _starts(conn, rows, now, s, back=HISTORY_BACK):
    """Step 2b: follow Polymarket's moved game starts (module docstring). conn None = dry run (counted, not written)."""
    targets = (queries.market_book_targets(BOOK_AHEAD, back, conn) if conn is not None
               else _memory_targets(rows, now, back, BOOK_AHEAD))
    if conn is not None:
        conn.commit()
    ids = [t["pm_market_id"] for t in targets]
    if not ids:
        return
    gamma = PM.market_status(ids, closed=False)
    gamma.update(PM.market_status(ids, closed=True))
    moved = moved_starts(targets, gamma)
    s["starts_moved"] = len(moved)
    if conn is not None and moved:
        s["starts_written"] = queries.market_map_set_starts(moved, conn)
        conn.commit()


def run_pass(bundle, events, conn, now, wait=True, starts_back=HISTORY_BACK):
    """One pass (steps 2 to 4). conn None = dry run. -> summary dict. Stops at the first
    Polymarket or database failure, keeping what was written before it."""
    s = {"map_rows": None, "map_mapped": None, "map_written": None, "book_markets": 0, "in_play_markets": 0,
         "book_snapshots": 0, "book_rows": 0, "book_new": 0, "hist_markets": 0, "hist_rows": 0, "hist_new": 0,
         "map_source": None, "error": None, "starts_moved": 0, "starts_written": 0}
    rows = None
    map_error = None
    try:
        try:
            rows = _map(bundle, events, now, conn, s)
        except PM.PolymarketError as e:     # Gamma down: the books and windows still use the stored mapping
            map_error = f"mapping skipped: Polymarket Gamma unreachable ({e}); the stored mapping was used"
        if map_error is None:
            try:
                _starts(conn, rows, now, s, starts_back)
            except PM.PolymarketError as e:  # the books and windows still run, on the stored starts
                map_error = f"starts not checked: Polymarket Gamma unreachable ({e})"
        targets = (queries.market_book_targets(BOOK_AHEAD, BOOK_BACK, conn) if conn is not None
                   else _memory_targets(rows, now, BOOK_BACK, BOOK_AHEAD))
        if conn is not None:
            conn.commit()
        s["book_markets"] = len(targets)
        playing = in_play(targets, now)
        s["in_play_markets"] = len(playing)
        snap = targets
        for i in range(IN_PLAY_SNAPS if playing and wait else 1):
            if i:
                time.sleep(SNAP_GAP)
                snap = playing
            if not snap:
                break
            books = PM.books([t[k] for t in snap for k in ("token_a", "token_b")])
            br = book_rows(snap, books, datetime.now(timezone.utc))
            s["book_snapshots"] += 1
            s["book_rows"] += len(br)
            if conn is not None and br:
                s["book_new"] += queries.market_prices_insert(br, conn)
                conn.commit()
        due_now = (queries.market_history_due(HISTORY_BACK, WINDOW_BEFORE, WINDOW_AFTER, MAX_HISTORY_MARKETS, conn)
                   if conn is not None else _memory_targets(rows, now, HISTORY_BACK, -WINDOW_AFTER)[:MAX_HISTORY_MARKETS])
        if conn is not None:
            conn.commit()
        for t in due_now:
            hr = history_rows(t)
            s["hist_markets"] += 1
            s["hist_rows"] += len(hr)
            if conn is not None and hr:
                s["hist_new"] += queries.market_prices_insert(hr, conn)
                conn.commit()
    except PM.PolymarketError as e:
        s["error"] = f"Polymarket unreachable ({e}); what was written before this is kept"
    except pgconn.DBError as e:
        s["error"] = f"database error ({e}); what was committed before this is kept"
    except Exception as e:  # noqa: BLE001  (a crash is reported like any failure, never silent)
        s["error"] = f"crashed ({type(e).__name__}: {e}); what was committed before this is kept"
        traceback.print_exc()
    s["error"] = "; ".join(x for x in (map_error, s["error"]) if x) or None
    s["requests"] = PM.REQUESTS[0]
    return s


def summary(s, dry_run):
    verb = "would write" if dry_run else "wrote"
    src = {"bundle": "the bundle", "working copy": "the working copy (mapped rows kept)"}.get(s.get("map_source"))
    if s["map_rows"] is None:
        m = "not reached"
    elif dry_run:
        m = f"{s['map_rows']} rows from {src}, {s['map_mapped']} mapped (deltas decided by the database)"
    else:
        ins, upd = s["map_written"] or (0, 0)
        m = (f"{s['map_rows']} rows from {src}, {s['map_mapped']} mapped: {ins} inserted, {upd} updated, "
             f"{s['map_rows'] - ins - upd} unchanged or kept")
    new = lambda k: "" if dry_run else f", {s[k]} new"  # noqa: E731
    st = (f"starts: {s.get('starts_moved', 0)} moved" +
          ("" if dry_run else f", {s.get('starts_written', 0)} written"))
    return (f"mapping {m}; {st}; books: {s['book_markets']} markets ({s['in_play_markets']} in play), "
            f"{s['book_snapshots']} snapshots, {s['book_rows']} rows ({verb}{new('book_new')}); "
            f"price windows: {s['hist_markets']} markets, {s['hist_rows']} points ({verb}{new('hist_new')}); "
            f"Polymarket requests {s.get('requests', PM.REQUESTS[0])}")


def _schema(conn):
    """Step 1: the schema is current (migrate.ensure), then -> what the recorder needs and is still missing."""
    import migrate
    try:
        applied = migrate.ensure(conn)
        if applied:
            _say(f"applied migration(s) {', '.join(applied)}")
    except pgconn.DBError as e:
        conn.rollback()
        _say(f"migrations not applied ({e}); recording if the tables exist", "warning")
    missing = queries.missing_tables(TABLES, conn)
    for table, cols in COLUMNS.items():
        if table not in missing:
            missing += [f"{table}.{c}" for c in queries.missing_columns(table, cols, conn)]
    conn.commit()
    return missing


def main(argv=None):
    ap = argparse.ArgumentParser(description="Record Polymarket prices for mapped CS2 markets (Live Edge C).")
    ap.add_argument("--dry-run", action="store_true", help="print what would be written; no database connection")
    ap.add_argument("--bundle", default=MM.BUNDLE)
    ap.add_argument("--live", action="store_true",
                    help="the live refresh: gate on the window around a match, map from the working copy")
    ap.add_argument("--force", action="store_true", help="skip the local gate (no match due)")
    ap.add_argument("--no-wait", action="store_true", help="one book snapshot only (no in-play repeats)")
    ap.add_argument("--starts-back", type=int, default=HISTORY_BACK, metavar="HOURS",
                    help=f"step 2b: follow moved starts of markets that started this recently (default {HISTORY_BACK}; "
                         "once by hand with --force to correct older rows, e.g. 336 for two weeks)")
    a = ap.parse_args(argv)
    now = datetime.now(timezone.utc)
    mode = "live" if a.live else ("daily" if _gh() else "manual")
    run_ref = os.environ.get("GITHUB_RUN_ID")

    def fail(msg, conn=None, s=None):
        _say(msg, "warning")
        _step_summary(f"**Failed:** {msg}")
        if conn is not None:
            try:
                conn.rollback()
                queries.market_record_run_insert(mode, False, s or {}, msg, run_ref, conn)
                conn.commit()
            except pgconn.DBError:
                pass
        return 1

    bundle = None
    if not a.live and os.path.exists(a.bundle):
        try:
            with open(a.bundle, encoding="utf-8") as f:
                bundle = json.load(f)
        except (OSError, ValueError) as e:
            _say(f"bundle unreadable ({e}); mapping from the working copy instead", "warning")
    try:
        events = _local_events(bundle)
    except Exception as e:  # noqa: BLE001
        return fail(f"cannot read the tracked events ({type(e).__name__}: {e}); nothing recorded")
    ahead, back = (WINDOW_BEFORE, BOOK_BACK) if a.live else (BOOK_AHEAD, HISTORY_BACK)
    n_due = due(events, now, ahead, back)
    if not a.force and n_due == 0:
        msg = (f"no tracked match starts within {ahead} h or started within {back} h; "
               "nothing to record (no request, no database)")
        _say(msg)
        _step_summary(msg)
        return 0
    conn = None
    if not a.dry_run:
        try:
            conn = pgconn.connect()
            missing = _schema(conn)
        except pgconn.DBError as e:
            if conn is not None:
                conn.close()
            return fail(f"database unavailable ({e}); nothing recorded")
        if missing:
            rc = fail(f"{', '.join(missing)} missing in schema {pgconn.schema_name()} (migrations 0006 / 0007 "
                      "not applied); nothing recorded")
            conn.close()
            return rc
    try:
        s = run_pass(bundle, events, conn, now, wait=not a.no_wait, starts_back=a.starts_back)
        s["due_matches"] = n_due
        line = summary(s, a.dry_run)
        _say(line)
        if s["error"]:
            return fail(s["error"], conn, s)
        if s["map_mapped"] == 0 and s["book_markets"] == 0 and s["hist_markets"] == 0:
            _say(f"{n_due} tracked match(es) due, but none has a mapped Polymarket market; nothing recorded",
                 "notice")
        _step_summary(line)
        if conn is not None:
            try:
                queries.market_record_run_insert(mode, True, s, None, run_ref, conn)
                conn.commit()
            except pgconn.DBError as e:
                return fail(f"recorded, but the run log was not written ({e})")
    finally:
        if conn is not None:
            conn.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
