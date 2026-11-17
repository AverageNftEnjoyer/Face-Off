#!/usr/bin/env python3
"""
market_history.py -- the Polymarket price history of every past S/A series, backfilled into the
same Neon tables the live recorder writes (market_map, market_prices; migrations 0005 to 0007), as
training and research data for the ML program (docs/research/ml-program-2026-10-27.md, W2).
Internal only: nothing here reaches the site or the beta endpoint, and the ledger is untouched.

WHAT A PASS DOES (re-runnable, incremental):
  1. Targets: every finished rated (S/A) event match from ledger_contract.BACKFILL_FLOOR on, on
     today's event pages (events.discover(), keyed by ledger_contract.match_key exactly as the
     ledger and edge/market_map.py key it) and joined to its data/matches.json series
     (series_ids.resolve_id), as ledger/ledger_backfill.py finds them.
  2. Gamma: closed CS2 events (series 10310) in LIST_DAYS windows of Gamma's startDate (the
     listing's creation, up to ~15 days before the match: LIST_LEAD_DAYS), plus open ones for
     the most recent OPEN_DAYS; 100 events a page.
  3. Mapping: edge/market_map.plan itself, on the target matches (one call per market_map.HORIZON_DAYS window,
     its `now` set so the window is in scope), so a backfilled row is the row the live mapper
     writes for the same match: rule version 2 (pair + best-of + start within 6 h, tournament only
     when a start is missing, one candidate only), series + map1..map<best-of>, mapped or with a
     reason code. Written with queries.market_map_upsert (deltas).
  4. Prices: for each mapped market whose in-play window has passed and that has no history
     point yet (queries.market_history_due over the backfill's range), CLOB /prices-history for
     both sides' tokens, exactly as edge/market_record.history_rows records them: pre-match
     [T-6h, T) at 5-minute fidelity and in play [T, T+4h] at 1-minute fidelity (T = Polymarket's
     scheduled start, else Faceoff's): 4 requests a market. Rows go to market_prices with source
     'history' and `fidelity` (5 or 1; migration 0007) through queries.market_prices_insert
     (insert-only, ON CONFLICT DO NOTHING), so recorded and backfilled points live in one store
     and a re-run is a no-op.

INCREMENTAL: the mapping is a delta (an unchanged row is not written); prices are fetched only
for markets with no history point in their window (market_history_due), and only settled
matches are in range (a target's in-play window ended PLAY_HOURS ago). --refetch asks every
mapped market in range again (idempotent: stored points are skipped by the key).

NEON GROWTH (per series, bounded by the windows; measured on the 2026 backfill, 2026-10-27):
884 series mapped, 2,476 markets (series 884, map1 771, map2 771, map3 26, map4 24), 1,331,181
history rows: 338,611 pre-match + 992,570 in play; ~560 rows a series market and ~520 a map
market (both sides), ~1,500 rows a series. At ~330 bytes a row with the key index (migration
0007's estimate): ~440 MB for the 2026 backfill, and ~150k rows (~50 MB) for each further month
of ~100 S/A series; from now on the recorder writes the same rows for tracked matches, so the
backfill adds to Neon only once. Compaction, measured on the same rows (owner's call):
  - keep only points whose price changed (forward-fill on read; lossless for the price path):
    405,386 rows (-70%, ~135 MB);
  - side a only (side b is ~1 - a): 665,559 rows (-50%); both together ~200k rows (~65 MB);
  - 1-minute in play only to T+2h, 5-minute after: ~1.0M rows (-25%).

REQUESTS (2026 backfill, measured): Gamma 136 (52 listing windows, 11,292 CS2 events), prices
9,893 (4 a market): 10,029 in 3,103 s; sequential, polymarket._request's back-off (1 s, 2 s, 4 s
with jitter, 3 tries) on 429 / 5xx, PAUSE seconds between requests; far under Polymarket's limits
(Gamma /events 500 / 10 s, /prices-history 1,000 / 10 s). A pass stops after MAX_FAILURES
consecutive failures, keeping what it committed. A later run relists Gamma for its range (~136
pages from the floor; --since narrows it) and fetches prices only for new markets (~4 x 300 a month).

USAGE (repo root):
  python edge/market_history.py --dry-run [--cache DIR]   build every row, write nothing (no database)
  python edge/market_history.py [--since DAY] [--refetch]  map + fill market_map / market_prices (DATABASE_URL)
  options: --until DAY, --max-markets N, --report PATH, --now ISO
  --cache DIR keeps every Polymarket answer in DIR (a request cache for local research runs;
  never under data/). Stdlib only (+ psycopg to write).

READER: load_cache(cache_dir, since=None, until=None, points=False) reads a dry run's request
cache back as {data/matches.json match_id: series summary} (closing prices, volume, settlement,
the post-map-1 price), with no request and no database: research and training read it.

market_map has no settlement or volume column: they are read from Gamma (`extras`), reported
and returned by load_cache, not stored in Neon.
"""
import argparse
import json
import os
import sys
import time
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402,F401  (puts every code folder on sys.path)

import ledger_contract as LC  # noqa: E402
import market_map as MM  # noqa: E402
import polymarket as PM  # noqa: E402

PRE_HOURS, PRE_FIDELITY = 6, 5        # pre-match window [T-6h, T), 5-minute points
PLAY_HOURS, PLAY_FIDELITY = 4, 1      # in-play window [T, T+4h], 1-minute points (the recorder's)
LIST_DAYS = 7                         # Gamma listing window (on startDate)
LIST_LEAD_DAYS = 21                   # a listing is created up to ~15 days before its match
OPEN_DAYS = 14                        # also list open events created this recently
MAX_PAGES = 30                        # pages (100 events) per listing window before giving up
PAUSE = 0.05                          # seconds between requests (politeness; limits are far higher)
MAX_FAILURES = 5                      # consecutive Polymarket failures before a pass stops
_KEEP_EV = ("id", "slug", "title", "startTime", "volume")
_KEEP_MK = ("id", "sportsMarketType", "groupItemTitle", "outcomes", "clobTokenIds", "conditionId", "question",
            "feeSchedule", "resolutionSource", "description", "gameStartTime", "eventStartTime", "volumeNum",
            "outcomePrices", "closed", "umaResolutionStatus", "closedTime")


def _iso(t):
    return t.strftime("%Y-%m-%dT%H:%M:%SZ")


class Source:
    """Polymarket reads, optionally through a local request cache (research runs only)."""

    def __init__(self, cache=None, offline=False):
        self.cache = cache
        self.offline = offline        # cache only: a miss raises (load_cache), never a request
        self.fetched = 0
        if cache:
            os.makedirs(os.path.join(cache, "gamma"), exist_ok=True)
            os.makedirs(os.path.join(cache, "prices"), exist_ok=True)

    def _cached(self, name, get):
        path = os.path.join(self.cache, name) if self.cache else None
        if path and os.path.exists(path):
            with open(path, encoding="utf-8") as f:
                return json.load(f)
        if self.offline:
            raise PM.PolymarketError(f"{name}: not in the cache")
        time.sleep(PAUSE)
        got = get()
        self.fetched += 1
        if path:
            tmp = path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(got, f, separators=(",", ":"))
            os.replace(tmp, path)
        return got

    def events(self, lo, hi, closed):
        """Slim Gamma CS2 events created in [lo, hi) (startDate), closed or open."""
        def get():
            out = []
            for page in range(MAX_PAGES):
                import urllib.parse
                q = {"series_id": PM.CS2_SERIES, "closed": "true" if closed else "false", "start_date_min": _iso(lo),
                     "start_date_max": _iso(hi), "order": "startDate", "ascending": "true", "limit": 100,
                     "offset": 100 * page}
                if page:
                    time.sleep(PAUSE)
                got = PM._request(f"{PM.GAMMA}/events?{urllib.parse.urlencode(q)}")
                if not isinstance(got, list):
                    raise PM.PolymarketError("Gamma /events: expected a list")
                out += [slim(e) for e in got]
                if len(got) < 100:
                    return out
            raise PM.PolymarketError(f"Gamma /events: more than {MAX_PAGES} pages in one window")
        name = f"gamma/{lo:%Y%m%d}-{hi:%Y%m%d}-{'c' if closed else 'o'}.json"
        if not closed and self.cache:            # open listings change: never served from the cache
            if self.offline:                     # ...except offline: the newest one kept, else none
                import glob
                got = sorted(glob.glob(os.path.join(self.cache, f"gamma/{lo:%Y%m%d}-{hi:%Y%m%d}-o-*.json")))
                if not got:
                    return []
                with open(got[-1], encoding="utf-8") as f:
                    return json.load(f)
            name = f"gamma/{lo:%Y%m%d}-{hi:%Y%m%d}-o-{datetime.now(timezone.utc):%Y%m%d%H}.json"
        return self._cached(name, get)

    def history(self, token, lo, hi, fidelity):
        """[(unix seconds, price)] for one token in [lo, hi] at `fidelity` minutes."""
        a, b = int(lo.timestamp()), int(hi.timestamp())
        name = f"prices/{token[-24:]}-{a}-{b}-{fidelity}.json"
        if self.cache and not os.path.exists(os.path.join(self.cache, name)):
            # a cached wider window with the same start and fidelity serves a narrower one: the
            # CLOB's points are anchored on startTs (checked: T..T+5h cut at T+4h equals T..T+4h)
            import glob
            for f in sorted(glob.glob(os.path.join(self.cache, f"prices/{token[-24:]}-{a}-*-{fidelity}.json"))):
                if int(os.path.basename(f).rsplit("-", 2)[1]) >= b:
                    with open(f, encoding="utf-8") as fh:
                        return [(int(t), float(p)) for t, p in json.load(fh) if int(t) <= b]
        got = self._cached(name, lambda: PM.price_history(token, a, b, fidelity))
        return [(int(t), float(p)) for t, p in got]


def slim(e):
    """A Gamma event with only what the mapping and the extras read (series and map markets)."""
    out = {k: e.get(k) for k in _KEEP_EV}
    out["teams"] = [{"name": t.get("name")} for t in e.get("teams") or [] if t.get("name")]
    out["markets"] = [{k: m.get(k) for k in _KEEP_MK} for m in e.get("markets") or []
                      if m.get("sportsMarketType") in ("moneyline", "child_moneyline", None)]
    return out


def list_events(src, lo, hi, now):
    """Every CS2 event (closed, plus open ones created in the last OPEN_DAYS) whose listing was
    created in [lo - LIST_LEAD_DAYS, hi + 1 day), de-duplicated by id."""
    seen = {}
    t = lo - timedelta(days=LIST_LEAD_DAYS)
    end = min(hi + timedelta(days=1), now + timedelta(days=1))
    while t < end:
        u = min(t + timedelta(days=LIST_DAYS), end)
        for e in src.events(t, u, True):
            seen[e["id"]] = e
        if u > now - timedelta(days=OPEN_DAYS):
            for e in src.events(t, u, False):
                seen.setdefault(e["id"], e)
        t = u
    return list(seen.values())


def targets(events, matches, index, lo, hi):
    """({match_key: (event, match, series)}, {skip reason: count}): finished rated event matches
    with a day in [lo, hi], joined to their data/matches.json series (ledger_backfill's rule)."""
    import series_ids
    known = {m["match_id"]: m for m in matches}
    out, skipped, by_sid = {}, {}, set()
    for key, e, m in LC.bundle_match_keys(events):
        if e.get("tl") not in LC.RATED_TIERS or not m.get("finished") or not m.get("day"):
            continue
        if not lo <= m["day"] <= hi:
            continue
        sid, _ = series_ids.resolve_id(index, e["name"], m["day"], m["t1"], m["t2"], known)
        why = ("no_series" if sid not in known else "not_rated" if known[sid].get("tier") not in LC.RATED_TIERS
               else "duplicate_series" if sid in by_sid else None)
        if why:
            skipped[why] = skipped.get(why, 0) + 1
            continue
        by_sid.add(sid)
        out[key] = (e, m, known[sid])
    return out, skipped


def mapping(events, tg, pm_events, teams):
    """(market_map rows, {match_key: plan fact}) for the targets: market_map.plan per HORIZON_DAYS
    window, every event's matches in scope (finished cleared, so the keys and ordinals are the
    page's), rows kept only for the targets."""
    fake = [dict(e, matches=[dict(m, finished=False) for m in e["matches"]]) for e in events]
    starts = sorted(MM._faceoff_start(m) or datetime.fromisoformat(m["day"]).replace(tzinfo=timezone.utc)
                    for _, m, _ in tg.values())
    if not starts:
        return [], {}
    pm_at = [(MM._pm_start(ev), ev) for ev in pm_events]
    rows, facts = {}, {}
    w = starts[0] - timedelta(days=1)
    while w <= starts[-1] + timedelta(days=1):
        now = w + timedelta(hours=MM.PAST_HOURS)
        hi = now + timedelta(days=MM.HORIZON_DAYS)
        if any(w <= t <= hi for t in starts):
            near = [ev for t, ev in pm_at if t is None or w - timedelta(days=2) <= t <= hi + timedelta(days=2)]
            got, f = MM.plan({"data": {"events": fake}}, near, now, teams)
            keys = [k for k, _, _ in MM.in_scope({"data": {"events": fake}}, now)]
            for r in got:
                if r["match_key"] in tg:
                    rows.setdefault((r["match_key"], r["market_kind"]), r)
            for k, fact in zip(keys, f["matches"]):
                if k in tg:
                    facts.setdefault(k, fact)
        w = hi - timedelta(hours=MM.PAST_HOURS)
    return list(rows.values()), facts


def extras(rows, pm_events):
    """{(match_key, kind): {volume, closed, settled ('a' | 'b' | '50-50' | None), closed_at}}:
    what market_map has no column for (proposed for migration 0007), read from Gamma."""
    mk = {str(m.get("id")): m for ev in pm_events for m in ev.get("markets") or []}
    out = {}
    for r in rows:
        m = mk.get(r.get("pm_market_id") or "")
        if r["status"] != "mapped" or not m:
            continue
        try:
            outs, px = json.loads(m.get("outcomes") or "[]"), [float(x) for x in json.loads(m.get("outcomePrices") or "[]")]
        except ValueError:
            outs, px = [], []
        won = None
        if m.get("closed") and len(px) == 2 and len(outs) == 2:
            if px == [0.5, 0.5]:
                won = "50-50"
            elif sorted(px) == [0.0, 1.0]:
                w = outs[px.index(1.0)]
                won = "a" if w == r["outcome_a"] else "b" if w == r["outcome_b"] else None
        out[(r["match_key"], r["market_kind"])] = {"volume": m.get("volumeNum"), "closed": bool(m.get("closed")),
                                                   "settled": won, "closed_at": m.get("closedTime")}
    return out


def start_of(r):
    t = MM._ts(r.get("pm_start")) or MM._ts(r.get("match_start"))
    return t.astimezone(timezone.utc) if t else None


def price_rows(src, t, fetched_at=None):
    """market_prices rows (source 'history') for one mapped market, exactly as the recorder writes
    them (edge/market_record.history_rows): both sides, pre-match [T-6h, T) at 5 minutes and in
    play [T, T+4h] at 1 minute, `fidelity` set (migration 0007); 4 requests. `t`: a market_map row
    or a market_history_due target (match_key, market_kind, pm_market_id, token_a, token_b, start)."""
    T = t.get("start") or start_of(t)
    if isinstance(T, str):
        T = MM._ts(T)
    fetched_at = fetched_at or datetime.now(timezone.utc)
    out = []
    for side in ("a", "b"):
        tok = t[f"token_{side}"]
        for lo, hi, fid, inside in ((T - timedelta(hours=PRE_HOURS), T, PRE_FIDELITY, lambda at: at < T),
                                    (T, T + timedelta(hours=PLAY_HOURS), PLAY_FIDELITY, lambda at: True)):
            for ts, p in src.history(tok, lo, hi, fid):
                at = datetime.fromtimestamp(ts, timezone.utc)
                if lo <= at <= hi and inside(at) and 0 <= p <= 1:
                    out.append({"match_key": t["match_key"], "market_kind": t["market_kind"], "side": side,
                                "source": "history", "observed_at": at, "token_id": tok,
                                "pm_market_id": t["pm_market_id"], "price": p, "fetched_at": fetched_at,
                                "fidelity": fid})
    return out


def load_inputs(lo, hi):
    """(events, targets, skipped, teams) from the working copy (no network)."""
    import backtest as bt
    import collect_liquipedia as C
    import events as E
    import series_ids
    matches = bt.load_matches()
    events = E.discover()
    tg, skipped = targets(events, matches, series_ids.series_index(), lo, hi)
    names = {n for m in matches for n in (m["team_a"], m["team_b"])}
    names |= {n for e in events for m in e["matches"] for n in (m.get("t1"), m.get("t2")) if n}
    teams = MM.Teams(names, C.cached_aliases(), C.cached_page_redirects(), MM.OVERRIDES)
    return events, tg, skipped, teams


def build(src, lo, hi, now, log=print):
    """Steps 1 to 3 -> dict(events, targets, skipped, pm_events, rows, facts, extras). No database."""
    events, tg, skipped, teams = load_inputs(lo, hi)
    log(f"market_history: {len(tg)} finished S/A series {lo}..{hi} on event pages "
        f"(skipped: {skipped or 'none'})")
    if not tg:
        return {"targets": tg, "skipped": skipped, "rows": [], "facts": {}, "extras": {}, "pm_events": []}
    days = sorted(m["day"] for _, m, _ in tg.values())
    d0 = datetime.fromisoformat(days[0]).replace(tzinfo=timezone.utc)
    d1 = datetime.fromisoformat(days[-1]).replace(tzinfo=timezone.utc)
    pm_events = list_events(src, d0, d1, now)
    log(f"market_history: {len(pm_events)} Polymarket CS2 events listed ({PM.REQUESTS[0]} requests)")
    rows, facts = mapping(events, tg, pm_events, teams)
    return {"targets": tg, "skipped": skipped, "rows": rows, "facts": facts,
            "extras": extras(rows, pm_events), "pm_events": pm_events}


def due_in_memory(rows, now):
    """Mapped markets whose in-play window has passed (the dry run's stand-in for
    queries.market_history_due), oldest first."""
    out = []
    for r in rows:
        T = start_of(r)
        if r["status"] == "mapped" and T and T + timedelta(hours=PLAY_HOURS) <= now:
            out.append(dict(r, start=T))
    return sorted(out, key=lambda r: (r["start"], r["match_key"], r["market_kind"]))


def summary(b, s, src):
    by = {}
    for f in b["facts"].values():
        k = f["status"] if f["status"] == "mapped" else f"{f['status']}: {f.get('reason')}"
        by[k] = by.get(k, 0) + 1
    kinds = {}
    for r in b["rows"]:
        if r["status"] == "mapped":
            kinds[r["market_kind"]] = kinds.get(r["market_kind"], 0) + 1
    return (f"series {len(b['targets'])}: {', '.join(f'{k} {v}' for k, v in sorted(by.items()))}; mapped markets "
            f"{', '.join(f'{k} {v}' for k, v in sorted(kinds.items()))}; prices: {s['markets']} markets, "
            f"{s['rows']} rows ({s['new'] if s['new'] is not None else 'dry run'} new), {s['failed']} failed; "
            f"Polymarket requests {PM.REQUESTS[0]}")


def run(a):
    now = MM._ts(a.now) if a.now else datetime.now(timezone.utc)
    lo = a.since or LC.BACKFILL_FLOOR
    hi = a.until or (now - timedelta(hours=PLAY_HOURS)).date().isoformat()
    src = Source(a.cache)
    t0 = time.time()
    try:
        b = build(src, lo, hi, now)
    except PM.PolymarketError as e:
        print(f"market_history: Polymarket unavailable ({e}); nothing written", file=sys.stderr)
        return 1, None
    conn = None
    if not a.dry_run:
        import pgconn
        import queries
        try:
            conn = pgconn.connect()
            missing = queries.missing_tables(("market_map", "market_prices"), conn)
            if missing:
                print(f"market_history: tables {missing} missing (migrations 0005 / 0006); nothing written",
                      file=sys.stderr)
                return 1, b
            if queries.missing_columns("market_prices", ["fidelity"], conn):
                print("market_history: market_prices.fidelity missing (migration 0007); nothing written",
                      file=sys.stderr)
                return 1, b
            ins, upd = queries.market_map_upsert(b["rows"], conn)
            conn.commit()
            print(f"market_history: market_map {len(b['rows'])} rows: {ins} inserted, {upd} updated")
            back = int((now - datetime.fromisoformat(lo).replace(tzinfo=timezone.utc)).total_seconds() // 3600) + 24
            due = (due_in_memory(b["rows"], now) if a.refetch else
                   queries.market_history_due(back, PRE_HOURS, PLAY_HOURS, 1000000, conn))
            conn.commit()
        except pgconn.DBError as e:
            print(f"market_history: database error ({e}); nothing more written", file=sys.stderr)
            return 1, b
    else:
        due = due_in_memory(b["rows"], now)
    if a.max_markets is not None:
        due = due[:a.max_markets]
    s = {"markets": 0, "rows": 0, "new": None if conn is None else 0, "failed": 0, "points": {}}
    fails = 0
    for i, t in enumerate(due):
        try:
            pr = price_rows(src, t)
            fails = 0
        except PM.PolymarketError as e:
            s["failed"] += 1
            fails += 1
            print(f"::warning::market_history: {t['match_key']} {t['market_kind']}: {e}", file=sys.stderr)
            if fails >= MAX_FAILURES:
                print("market_history: Polymarket keeps failing; stopping (what was written is kept)", file=sys.stderr)
                break
            continue
        s["markets"] += 1
        s["rows"] += len(pr)
        s["points"][(t["match_key"], t["market_kind"])] = len(pr)
        if conn is not None and pr:
            import queries
            s["new"] += queries.market_prices_insert(pr, conn)
            conn.commit()
        if (i + 1) % 200 == 0:
            print(f"market_history: {i + 1}/{len(due)} markets, {s['rows']} rows, {PM.REQUESTS[0]} requests, "
                  f"{time.time() - t0:.0f} s", flush=True)
    if conn is not None:
        conn.close()
    print("market_history: " + summary(b, s, src) + f"; {time.time() - t0:.0f} s")
    if a.report:
        with open(a.report, "w", encoding="utf-8") as f:
            json.dump({"run_at": _iso(now), "range": [lo, hi], "skipped": b["skipped"],
                       "series": {k: {"status": f["status"], "reason": f.get("reason"), "kinds": f["kinds"],
                                      "missing": f.get("missing")} for k, f in b["facts"].items()},
                       "prices": s["markets"], "price_rows": s["rows"], "failed": s["failed"],
                       "requests": PM.REQUESTS[0], "seconds": round(time.time() - t0)}, f, indent=1)
    return 0, b


def _t1(pts):
    """Map-1 end (docs/research/after-map-1-2026-10-26.md, Method 4): the first point at which the
    map-1 winner's token is 0.95 or more and stays so at every later point; None if never."""
    t1 = None
    for t, p in reversed(pts):
        if p < 0.95:
            break
        t1 = t
    return t1


def load_cache(cache_dir, since=None, until=None, points=False):
    """The stored market history of every past S/A series, read from a local request cache
    (`--cache DIR` of a dry run; no request, no database) through the same mapping and rows the
    backfill writes. -> {match_id (data/matches.json): series}, where series =
      {"match_key", "day", "event", "tier", "best_of", "team_a", "team_b", "winner",
       "status" ('mapped' | 'unmatched' | 'ambiguous'), "reason", "pm_event_id", "pm_start" (ISO, = T),
       "markets": {kind ('series', 'map1', ...): {"pm_market_id", "volume", "settled" (team name,
           '50-50' or None), "close" / "close_b" (team_a's / team_b's own token at its last 5-minute
           point before T, or None), "close_age_min" (team_a's), "points" (points=True only: {"a": [(unix, price)], "b": [...]}, 5-minute
           points before T then 1-minute points to T+4h)}},
       "post_map1": None, or {"map1_winner", "t1" (ISO), "price" (the map-1 winner's series price
           5 minutes after t1, after-map-1 Method 5), "won" (it won the series)},
       "post_map1_fail": None or 'no_map1' | 'unsettled' | 'never' | 'early' | 'late' | 'no_price'}
    team_a / team_b are the market_map row's (the ledger's orientation: the event page's t1 / t2),
    not necessarily data/matches.json's. Days `since` / `until` default to the backfill's range."""
    now = datetime.now(timezone.utc)
    src = Source(cache_dir, offline=True)
    b = build(src, since or LC.BACKFILL_FLOOR, until or (now - timedelta(hours=PLAY_HOURS)).date().isoformat(),
              now, log=lambda *_: None)
    rows = {(r["match_key"], r["market_kind"]): r for r in b["rows"]}
    out = {}
    for key, (e, m, s) in b["targets"].items():
        f = b["facts"].get(key, {})
        sr = rows.get((key, "series"), {})
        d = {"match_key": key, "day": m["day"], "event": e["name"], "tier": s.get("tier"), "best_of": s.get("best_of"),
             "team_a": m["t1"], "team_b": m["t2"], "winner": s["winner"], "status": f.get("status"),
             "reason": f.get("reason"), "pm_event_id": sr.get("pm_event_id"), "pm_start": sr.get("pm_start"),
             "markets": {}, "post_map1": None, "post_map1_fail": None}
        pts = {}
        for kind in ["series"] + [f"map{i}" for i in range(1, 10)]:
            r = rows.get((key, kind))
            if not r or r["status"] != "mapped":
                continue
            x = b["extras"].get((key, kind), {})
            T = start_of(r)
            try:
                pr = price_rows(src, dict(r, start=T))
            except PM.PolymarketError:
                pr = None                     # not fetched yet: no prices
            side = {"a": [], "b": []}
            for p in pr or []:
                side[p["side"]].append((int(p["observed_at"].timestamp()), p["price"]))
            for v in side.values():
                v.sort()
            pts[kind] = side
            last = {}
            for sd in ("a", "b"):
                pre = [p for p in pr or [] if p["side"] == sd and p["fidelity"] == PRE_FIDELITY]
                last[sd] = max(pre, key=lambda p: p["observed_at"]) if pre else None
            st = x.get("settled")
            d["markets"][kind] = {
                "pm_market_id": r["pm_market_id"], "volume": x.get("volume"),
                "settled": r["team_a"] if st == "a" else r["team_b"] if st == "b" else st,
                "close": last["a"]["price"] if last["a"] else None,
                "close_b": last["b"]["price"] if last["b"] else None,
                "close_age_min": round((T - last["a"]["observed_at"]).total_seconds() / 60, 1) if last["a"] else None}
            if points:
                d["markets"][kind]["points"] = side
        m1 = d["markets"].get("map1")
        if "series" in pts and m1:
            w = m1["settled"]
            if w not in (d["team_a"], d["team_b"]):
                d["post_map1_fail"] = "unsettled"
            else:
                ws = "a" if w == d["team_a"] else "b"
                T = MM._ts(d["pm_start"]).timestamp()
                t1 = _t1([q for q in pts["map1"][ws] if q[0] >= T])
                sp = pts["series"][ws]
                post = [p for t, p in sp if t1 is not None and t1 < t <= t1 + 300]
                post = post[-1:] or [p for t, p in sp if t1 is not None and t1 < t <= t1 + 900][:1]
                d["post_map1_fail"] = ("never" if t1 is None else "early" if t1 < T + 900 else
                                       "late" if t1 > T + 4 * 3600 else None if post else "no_price")
                if d["post_map1_fail"] is None:
                    d["post_map1"] = {"map1_winner": w, "t1": _iso(datetime.fromtimestamp(t1, timezone.utc)),
                                      "price": post[0], "won": s["winner"] == w}
        elif d["status"] == "mapped":
            d["post_map1_fail"] = "no_map1"
        out[s["match_id"]] = d
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description="Backfill Polymarket price history for past S/A series (Neon).")
    ap.add_argument("--dry-run", action="store_true", help="build every row, write nothing, no database")
    ap.add_argument("--cache", help="keep Polymarket answers in this folder (local research runs; never data/)")
    ap.add_argument("--since", help=f"first match day (default {LC.BACKFILL_FLOOR})")
    ap.add_argument("--until", help="last match day (default: whose in-play window has passed)")
    ap.add_argument("--refetch", action="store_true", help="ask prices for every mapped market in range again")
    ap.add_argument("--max-markets", type=int, help="fill at most this many markets this pass")
    ap.add_argument("--report", help="write a JSON summary (per series status / reason) here")
    ap.add_argument("--now", help="ISO time to run as of (default now, UTC)")
    a = ap.parse_args(argv)
    if a.cache and os.path.abspath(a.cache).startswith(os.path.abspath(paths.DATA)):
        ap.error("--cache must not be under data/")
    return run(a)[0]


if __name__ == "__main__":
    sys.exit(main())
