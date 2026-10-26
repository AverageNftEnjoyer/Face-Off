#!/usr/bin/env python3
"""
market_record.py -- record Polymarket prices for every mapped CS2 market (Live Edge plan,
Sub-prompt C; docs/live-edge/c-market-recording.md), so every match from now on counts toward
the pre-registered test (docs/research/lookback-model-vs-polymarket-2026-10-26.md). Backend
only: nothing reaches the site, and the prediction ledger is not touched (rows join it, and
market_map, through match_key).

ONE PASS (no loop of its own; the daily and live refresh workflows run it):
  0. Local gate: when no tracked match (both teams known) starts within the next BOOK_AHEAD
     hours or started within the last HISTORY_BACK hours (the data working copy: the bundle,
     else viewer/events.discover), stop: no Polymarket request, no database connection, so a
     quiet live run never wakes Neon. With --live (the 15-minute live refresh) the gate is the
     closing window only: a match starting within WINDOW_BEFORE hours or started within
     BOOK_BACK, when the book's depth is worth a snapshot; the rest waits for the daily
     refresh's pass. --force skips the gate.
  1. Mapping (needs the bundle: the daily refresh): edge/market_map.py's plan, written to
     market_map as deltas. Without the bundle (the live refresh) the stored mapping is used.
  2. Books: one CLOB /books snapshot of both sides of every mapped market whose scheduled start
     is within the next BOOK_AHEAD hours or the last BOOK_BACK -> market_prices, source `book`.
  3. Closing windows: for mapped markets whose window (WINDOW_BEFORE hours before the scheduled
     start to WINDOW_AFTER after it) ended within the last HISTORY_BACK hours and is not stored
     on both sides, /prices-history at FIDELITY minutes for both tokens -> source `history`.
     At most MAX_HISTORY_MARKETS a pass, oldest first; the rest wait for the next pass.
Why this cadence: CS2 markets trade mostly in the last hours before a match and GitHub's
schedules are best effort, so a pass rarely lands inside the closing window; /prices-history
serves past points (settled markets too), so the window is filled once it has passed. Depth and
spread cannot be read back later: books exist only for the moments a pass ran.

REQUEST BUDGET per pass (polymarket.py: back-off with jitter on 429 / 5xx, 3 tries): mapping 1 to
3 Gamma /events pages (at most polymarket.MAX_PAGES); books ceil(tokens / 500) /books requests (1
today); closing windows 2 /prices-history requests per market (at most 2 x MAX_HISTORY_MARKETS =
80). Typical pass: 2 + 1 + 2 x (markets whose window closed since the last pass), about 5 to 25;
worst case 86 before retries, far under Polymarket's limits (/books 500 / 10 s, /prices-history
1,000 / 10 s). A gated pass makes none.

DATABASE (0.25 CU Neon): reads only the rows it needs (queries.market_book_targets and
market_history_due select mapped rows by scheduled start through an index and probe
market_prices by key); writes only deltas (market_map_upsert; market_prices_insert, ON CONFLICT
DO NOTHING, so a stored point is never written twice).

NEVER BREAKS A REFRESH: Polymarket unreachable, the database unavailable or migration 0006 not
applied yet print a warning and exit 0; what was fetched before a failure is kept.

USAGE (repo root):
  python edge/market_record.py            one pass, written to Neon (DATABASE_URL)
  python edge/market_record.py --dry-run  the same Polymarket requests, prints what it would
                                          write; never connects to the database (targets come
                                          from this pass's own mapping)
  options: --bundle PATH (default viewer/data-bundle.json), --live (the live refresh's narrower
           gate), --force (skip the local gate)
Stdlib only (+ psycopg through db/queries.py).
"""
import argparse
import json
import os
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402,F401  (puts every code folder on sys.path)

import market_map as MM  # noqa: E402
import pgconn  # noqa: E402
import polymarket as PM  # noqa: E402
import queries  # noqa: E402

BOOK_AHEAD = 24               # hours: books for markets starting within this...
BOOK_BACK = 3                 # ...or that started this recently (in play)
HISTORY_BACK = 48             # hours: closing windows are filled while the start is this recent
WINDOW_BEFORE = 6             # the closing window: hours before Polymarket's scheduled start...
WINDOW_AFTER = 4              # ...to hours after it: a whole BO3, so the price just after map 1
                              # (median 47 min in) is kept for the pre-registered map-1 test
FIDELITY = 5                  # minutes between /prices-history points
MAX_HISTORY_MARKETS = 40      # closing windows filled per pass (2 requests each)
TABLES = ("market_map", "market_prices")


def _say(msg, warn=False):
    if warn and os.environ.get("GITHUB_ACTIONS"):
        print(f"::warning::market_record: {msg}")
    else:
        print(f"market_record: {'warning: ' if warn else ''}{msg}")


def _local_events(bundle):
    """Tracked events from the data working copy: the bundle's, else viewer/events.discover()."""
    if bundle is not None:
        return bundle["data"]["events"]
    import events as E
    return E.discover()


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
    """market_prices rows (source `history`) for one target's closing window, both sides
    (2 /prices-history requests)."""
    lo = t["start"] - timedelta(hours=WINDOW_BEFORE)
    hi = t["start"] + timedelta(hours=WINDOW_AFTER)
    out = []
    for side in ("a", "b"):
        tok = t[f"token_{side}"]
        fetched_at = datetime.now(timezone.utc)
        for ts, p in PM.price_history(tok, lo.timestamp(), hi.timestamp(), FIDELITY):
            at = datetime.fromtimestamp(ts, timezone.utc)
            if lo <= at <= hi and 0 <= p <= 1:
                out.append({"match_key": t["match_key"], "market_kind": t["market_kind"], "side": side,
                            "source": "history", "observed_at": at, "token_id": tok,
                            "pm_market_id": t["pm_market_id"], "price": p, "fetched_at": fetched_at})
    return out


def run_pass(bundle, conn, now):
    """One pass (steps 1 to 3). conn None = dry run. -> summary dict. Stops at the first
    Polymarket or database failure, keeping what was written before it."""
    s = {"map_rows": None, "map_written": None, "book_markets": 0, "book_rows": 0, "book_new": 0,
         "hist_markets": 0, "hist_rows": 0, "hist_new": 0, "error": None}
    rows = None
    try:
        if bundle is not None:
            import collect_liquipedia as C
            teams = MM.Teams(MM.faceoff_teams(bundle), C.cached_aliases(), C.cached_page_redirects(), MM.OVERRIDES)
            since = (now - timedelta(hours=MM.PAST_HOURS)).strftime("%Y-%m-%dT%H:%M:%SZ")
            rows, _ = MM.plan(bundle, PM.cs2_events(since), now, teams)
            s["map_rows"] = len(rows)
            if conn is not None:
                s["map_written"] = queries.market_map_upsert(rows, conn)
                conn.commit()
        targets = (queries.market_book_targets(BOOK_AHEAD, BOOK_BACK, conn) if conn is not None
                   else _memory_targets(rows, now, BOOK_BACK, BOOK_AHEAD))
        if conn is not None:
            conn.commit()
        s["book_markets"] = len(targets)
        if targets:
            books = PM.books([t[k] for t in targets for k in ("token_a", "token_b")])
            br = book_rows(targets, books, datetime.now(timezone.utc))
            s["book_rows"] = len(br)
            if conn is not None and br:
                s["book_new"] = queries.market_prices_insert(br, conn)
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
    return s


def summary(s, dry_run, mapped_from_bundle):
    verb = "would write" if dry_run else "wrote"
    if not mapped_from_bundle:
        m = "skipped (no bundle: the stored mapping is used)"
    elif s["map_rows"] is None:
        m = "not reached"
    elif dry_run:
        m = f"{s['map_rows']} rows planned (deltas decided by the database)"
    else:
        ins, upd = s["map_written"] or (0, 0)
        m = f"{s['map_rows']} rows: {ins} inserted, {upd} updated, {s['map_rows'] - ins - upd} unchanged"
    new = lambda k: "" if dry_run else f", {s[k]} new"  # noqa: E731
    return (f"mapping {m}; books: {s['book_markets']} markets, {s['book_rows']} rows ({verb}{new('book_new')}); "
            f"closing windows: {s['hist_markets']} markets, {s['hist_rows']} points ({verb}{new('hist_new')}); "
            f"Polymarket requests {PM.REQUESTS[0]}")


def main(argv=None):
    ap = argparse.ArgumentParser(description="Record Polymarket prices for mapped CS2 markets (Live Edge C).")
    ap.add_argument("--dry-run", action="store_true", help="print what would be written; no database connection")
    ap.add_argument("--bundle", default=MM.BUNDLE)
    ap.add_argument("--live", action="store_true", help="gate on the closing window only (the live refresh)")
    ap.add_argument("--force", action="store_true", help="skip the local gate (no match due)")
    a = ap.parse_args(argv)
    now = datetime.now(timezone.utc)
    bundle = None
    if os.path.exists(a.bundle):
        try:
            with open(a.bundle, encoding="utf-8") as f:
                bundle = json.load(f)
        except (OSError, ValueError) as e:
            _say(f"bundle unreadable ({e}); mapping skipped", warn=True)
    if not a.force:
        try:
            ahead, back = (WINDOW_BEFORE, BOOK_BACK) if a.live else (BOOK_AHEAD, HISTORY_BACK)
            n = due(_local_events(bundle), now, ahead, back)
        except Exception as e:  # noqa: BLE001  (a gate that cannot read the data must not stop the pass)
            _say(f"local gate could not read the events ({type(e).__name__}: {e}); recording anyway", warn=True)
            n = None
        if n == 0:
            _say(f"no tracked match starts within {ahead} h or started within {back} h; "
                 "nothing to record (no request, no database)")
            return 0
    conn = None
    if not a.dry_run:
        try:
            conn = pgconn.connect()
            missing = queries.missing_tables(TABLES, conn)
            conn.commit()
        except pgconn.DBError as e:
            _say(f"database unavailable ({e}); nothing recorded", warn=True)
            if conn is not None:
                conn.close()
            return 0
        if missing:
            _say(f"table(s) {', '.join(missing)} not in schema {pgconn.schema_name()} (migration 0006 not applied "
                 "yet: the daily refresh's pgsync applies it); nothing recorded")
            conn.close()
            return 0
    try:
        s = run_pass(bundle, conn, now)
    finally:
        if conn is not None:
            conn.close()
    _say(summary(s, a.dry_run, bundle is not None))
    if s["error"]:
        _say(s["error"], warn=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
