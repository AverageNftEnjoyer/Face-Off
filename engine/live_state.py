#!/usr/bin/env python3
"""
live_state.py -- the live engine's in-memory market state (Live Edge D/E; docs/live-edge/d-engine.md).

Pure: no network, no database, no clock of its own (every call takes `now`, an aware UTC
datetime). engine/live_engine.py drives it; engine/live_http.py serves what it builds.

  * Targets: the mapped markets of market_map (queries.market_engine_targets), replaced as a
    whole on every mapping read; a market whose tokens are unchanged keeps its prices.
  * Tiers (by Polymarket's scheduled start T, else Faceoff's), each with its poll cadence:
      hot   T - 15 min .. T + 6 h          every HOT_S (5 s): close-time and in-play books
      warm  T - 24 h   .. T - 15 min      every WARM_S (5 min)
      far   T - 14 d   .. T - 24 h        every FAR_S (30 min): the tab lights up when a market is mapped
      (outside: not polled, not served)
    A market whose book has neither a bid nor an ask, or a started market /books stopped
    answering for GONE_POLLS polls in a row (Polymarket drops a decided map's book), is `closed`
    and is asked again only every FAR_S.
  * Writes (market_prices `book` rows, queries.market_prices_insert): one row per side when its
    quote changed since the last row written for it, at most one per WRITE_GAP of its tier (hot
    60 s, warm every change, far 3 h). The page sees every poll; Neon gets the thinned changes.
    Growth: per mapped market, at most ~2 x (255 hot minutes + 285 warm polls + 112 far) = ~1.3k
    rows, ~0.5k in practice (books change less often than polled); see d-engine.md.
  * History (the tab's chart): per market, token a's mid price, seeded once from CLOB
    /prices-history and then a point per HIST_GAP_S from the polls. Growth: per market, capped at
    HIST_MAX points (~100 KB of memory, ~18 KB on the wire); held only while the market is mapped.
  * Snapshot (served from memory only): per match the series and map markets, per side best bid,
    best ask, the ask net of the market's taker fee, spread, USDC within 2 cents, when it was last
    checked and whether that is stale (older than the tier's cadence + STALE_MARGIN_S, or the
    poller is failing). One match is a few KB; the list of matches is capped at MAX_MATCHES.
  * Ratings (engine/live_ev.py, on the series market): computed here from the live book and the situation
    `case_for` reads from the prices, at most once per RATE_S a match; the snapshot and the board carry them, so
    the page and the alerts read the same thing.
  * ev_moments (record_moments, queue written in the database cycle): each side of each match at a fixed
    grid of moments, passes included. Growth: per match at most ~30 moments x 2 sides, in practice ~6 x 2,
    ~750 rows a month at ~60 tracked BO3s a month; queue capped at MAX_EV_PENDING.
Stdlib only.
"""
import os
import sys
import threading
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402,F401  (puts every code folder on sys.path)
import live_ev  # noqa: E402
import polymarket as PM  # noqa: E402

HOT_BEFORE = timedelta(minutes=15)
IN_PLAY = timedelta(hours=6)            # a whole BO3 with a late start or overtime, so its result is seen
RESULT_PX = 0.99                        # a series is decided when one side's best bid holds at this or more
RESULT_POLLS = 3                        # ... on this many polls in a row (15 s while hot)
MAP_DONE_PX = 0.95                      # a map market's winner, from its last price
WARM_BEFORE = timedelta(hours=24)
FAR_BEFORE = timedelta(days=14)         # market_map maps 14 days ahead (market_map.HORIZON_DAYS)
HOT_S, WARM_S, FAR_S = 5, 300, 1800     # poll cadence of each tier, seconds
CADENCE = {"hot": HOT_S, "warm": WARM_S, "far": FAR_S}
WRITE_GAP = {"hot": 60, "warm": 0, "far": 3 * 3600}   # seconds between two Neon rows of one side
STALE_MARGIN_S = 30                     # a price older than its cadence + this is stale
GONE_POLLS = 3                          # polls with neither side answered before a started market is closed
MAX_MATCHES = 400                       # /v1/matches lists at most this many
MAX_PENDING = 50_000                    # rows queued for Neon at most (a long outage drops the oldest)
HIST_MAX = 1000                         # chart points held per market
HIST_GAP_S = 60                         # a new chart point at most once a minute
SEED_RETRY_S = 600                      # a failed history seed is tried again after this
T1_PRICE = 0.95                         # a map is read as decided when its winner's token is here on two points in a row
MAP_AFTER_S = 900                       # no map is decided in 15 min: points before it never set T1 (the research's rt1)
CASE_SETTLE_S, CASE_A_S, CASE_B_S = 300, 900, 4200   # after T1: the baseline, "just after map 1", the end of map 2's dip window
DIP_MIN = 0.03                          # map 2 is rated only at least this far below the baseline (skeptic B3)
MAP2_RUNGS = (.03, .05, .08, .10, .15, .20, .30)     # the dip rungs the table was fitted on (research ee01_plays)
MAP1_RUNGS, DECIDER_RUNGS = (.05, .10, .15, .20), (.10, .15, .20)
FOCUS_FROM = timedelta(hours=24)        # the pre-match focus is fixed by the first price from here on
RATE_S = 5                              # a match's ratings are worked out at most once per this many seconds
MAX_EV_PENDING = 5_000                  # ev_moments rows queued at most
PRE_GRID = (("pre_6h", 21600), ("pre_1h", 3600), ("pre_5m", 300))   # ev_moments' moments before the start
PRE_GRID_WINDOW = 1800                  # a pre-match moment is taken this soon after its time, or skipped
KINDS = ("series",) + tuple(f"map{i}" for i in range(1, 10))
QUOTE_KEYS = ("best_bid", "best_ask", "spread", "ask_depth_usd", "bid_depth_usd")


def iso(t):
    return t.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") if t else None


def _aware(v):
    if v is None:
        return None
    if isinstance(v, datetime):
        return v if v.tzinfo else v.replace(tzinfo=timezone.utc)
    try:
        t = datetime.fromisoformat(str(v).replace("Z", "+00:00"))
    except ValueError:
        return None
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)


def tier(start, now):
    """'hot' / 'warm' / 'far' for a market starting at `start`, or None (not polled)."""
    if start is None:
        return None
    if start - HOT_BEFORE <= now <= start + IN_PLAY:
        return "hot"
    if start - WARM_BEFORE <= now < start - HOT_BEFORE:
        return "warm"
    if start - FAR_BEFORE <= now < start - WARM_BEFORE:
        return "far"
    return None


def match_state(start, now):
    """'pre' before the scheduled start, 'live' from it to + IN_PLAY, 'over' after."""
    if start is None or now < start:
        return "pre"
    return "live" if now <= start + IN_PLAY else "over"


class Side:
    __slots__ = ("token", "quote", "checked", "observed", "written", "written_at")

    def __init__(self, token):
        self.token, self.quote, self.checked, self.observed = token, None, None, None
        self.written, self.written_at = None, None


class Market:
    __slots__ = ("key", "kind", "row", "start", "fee", "a", "b", "polled", "closed", "missing",
                 "hist", "seeded", "seed_at", "volume", "focus", "moments", "memo",
                 "decided", "result")

    def __init__(self, row):
        self.key, self.kind = row["match_key"], row["market_kind"]
        self.row = row
        self.start = _aware(row.get("start"))
        self.fee = row.get("fee_schedule") if isinstance(row.get("fee_schedule"), dict) else None
        self.a, self.b = Side(row["token_a"]), Side(row["token_b"])
        self.polled = None          # last time a poll asked for this market's books
        self.closed = False
        self.missing = 0            # polls in a row that answered neither side's book
        self.hist = []              # [(unix seconds, token a's mid price)], oldest first, at most HIST_MAX
        self.seeded = False
        self.seed_at = None         # last try at seeding hist
        self.volume = (None, None)  # (total, 24 h) USDC
        self.focus = None           # the team the pre-match estimate is oriented to, fixed once (State._focus)
        self.moments = set()        # ev_moments already taken
        self.memo = None            # (when, the last ratings)
        self.decided = (None, 0)    # (side, polls in a row) its best bid has held at RESULT_PX or more
        self.result = None          # (winning side, when it was seen), once, for the results post

    def due(self, now):
        t = tier(self.start, now)
        if t is None:
            return False
        gap = FAR_S if self.closed else CADENCE[t]
        return self.polled is None or (now - self.polled).total_seconds() >= gap - 0.5


def _hist_point(m, now):
    """A chart point from token a's book: the mid (the one price a decided map's book has left),
    at most one per HIST_GAP_S."""
    q = m.a.quote
    if not q or (q["best_bid"] is None and q["best_ask"] is None):
        return
    px = [x for x in (q["best_bid"], q["best_ask"]) if x is not None]
    t = int(now.timestamp())
    if m.hist and t - m.hist[-1][0] < HIST_GAP_S:
        return
    m.hist.append((t, round(sum(px) / len(px), 4)))
    del m.hist[:-HIST_MAX]


def _trigger(m, after):
    """When a map is read as decided, from live information only: (time, "a" or "b"), the first time its token holds
    T1_PRICE on two points in a row at or after `after`, else None. A closed market's last point counts alone (Polymarket
    drops a decided map's book, sometimes after one reading). Never un-fires: the research keeps wrong-team triggers too."""
    prev = None
    for t, v in m.hist:
        if t < after:
            continue
        if prev is not None:
            if prev >= T1_PRICE and v >= T1_PRICE:
                return t, "a"
            if 1 - prev >= T1_PRICE and 1 - v >= T1_PRICE:
                return t, "b"
        prev = v
    if m.closed and prev is not None and (prev >= T1_PRICE or 1 - prev >= T1_PRICE):
        return m.hist[-1][0], "a" if prev >= T1_PRICE else "b"
    return None


def _decide(m, now):
    """A started series market is decided when one side's best bid holds at RESULT_PX for RESULT_POLLS polls in a row,
    or, after a restart, when its book is gone and its last chart price is there. Set once."""
    if m.result is not None or not m.start or now < m.start:
        return
    won = None
    for side, s in (("a", m.a), ("b", m.b)):
        if s.quote and s.quote["best_bid"] is not None and s.quote["best_bid"] >= RESULT_PX:
            won = side
    if won is None and m.closed and m.hist:
        last = m.hist[-1][1]
        won = "a" if last >= RESULT_PX else "b" if last <= 1 - RESULT_PX else None
        if won:
            m.result = (won, now)
            return
    side, n = m.decided
    m.decided = (won, n + 1 if won and won == side else 1 if won else 0)
    if won and m.decided[1] >= RESULT_POLLS:
        m.result = (won, now)


def _map_winner(m):
    """'a' / 'b' from a map market's last price, or None while undecided or unknown."""
    if m is None or not m.hist:
        return None
    last = m.hist[-1][1]
    return "a" if last >= MAP_DONE_PX else "b" if last <= 1 - MAP_DONE_PX else None


def _mid(q):
    return None if not q or q["best_bid"] is None or q["best_ask"] is None else (q["best_bid"] + q["best_ask"]) / 2


def _close_a(series):
    """Token a's last price before the start, or None."""
    if not series.start:
        return None
    t0, last = series.start.timestamp(), None
    for t, v in series.hist:
        if t >= t0:
            break
        last = v
    return last


def _of(side, v):
    return None if v is None else v if side == "a" else 1 - v


def _asof(series, side, t, maxage=300):
    """A side's series price at time t, from the chart points, no older than maxage."""
    got = None
    for x, v in series.hist:
        if x > t:
            break
        if t - x <= maxage:
            got = v
    return _of(side, got)


def _rung(dip, rungs):
    return max((x for x in rungs if dip >= x - 1e-9), default=None)


def case_for(series, map1, map2, now, table=None):
    """The in-play situation of a BO3, from the prices alone, or None (not started, not a BO3, closed). T1 is the real-time
    trigger on map 1 (skeptic B4: never before the match has started, so a one-sided map-1 book cannot set it); the
    baseline is the winner's series price 5 minutes after T1.
      map1_dip     map 1 undecided, a side at least 5 cents below its pre-match close, its map-1 token in (.10, .90)
      dog_won_m1   T1 + 5 to 15 min, the winner was the pre-match underdog, ask inside the case's band (table "cases")
      map2         T1 + 5 to 70 min, map 2 undecided (market open, token in (.05, .95)), DIP_MIN or more below the baseline
      after_m1     T1 + 5 to 15 min otherwise
      decider      map 2's trigger went to the other team: T2 + 5 to 15 min (B4: 1-1 is never a dip)
      decider_dip  during the decider, a side at least 10 cents below its price at T2 + 5 min
      market       started, but nothing the table has fits: the market's price is the estimate
    -> {"sit", "label", "focus" ("a"/"b", or None), "baseline", "rung", "dog"}."""
    t = now.timestamp()
    if series.row.get("best_of") != 3 or series.closed or series.start is None or t < series.start.timestamp():
        return None
    start = series.start.timestamp()

    def market(label, focus=None):
        return {"sit": "market", "label": label, "focus": focus}

    def play(sit, focus, baseline=None, rung=None, dog=False, label=None):
        return {"sit": sit, "label": label or live_ev.LABELS[sit], "focus": focus, "baseline": baseline, "rung": rung, "dog": dog}

    if map1 is None or not map1.hist:
        return market("In play, no map 1 price yet")
    mids = {"a": _mid(series.a.quote), "b": _mid(series.b.quote)}
    close = {x: _of(x, _close_a(series)) for x in ("a", "b")}
    tr = _trigger(map1, start + MAP_AFTER_S)
    if tr is None:
        for x in ("a", "b"):
            q, c = _of(x, map1.hist[-1][1]), close[x]
            if t >= start + 300 and c is not None and mids[x] is not None and .10 <= mids[x] <= .97 and .10 < q < .90:
                r = _rung(c - mids[x], MAP1_RUNGS)
                if r:
                    return play("map1_dip", x, c, r, label=f"Map 1, down {(c - mids[x]) * 100:.0f}¢ from {c * 100:.0f}¢")
        return market("Map 1 in play")
    t1, w = tr
    dt = t - t1
    if dt < CASE_SETTLE_S:
        return market("Map 1 just ended", w)
    after = [(x, _of(w, v)) for x, v in series.hist if t1 < x <= min(t1 + CASE_A_S, t)]
    settled = [v for x, v in after if x <= t1 + CASE_SETTLE_S]
    baseline = settled[-1] if settled else after[0][1] if after else None
    dog = close[w] is not None and close[w] < .5
    mid = mids[w]
    tr2 = _trigger(map2, t1 + MAP_AFTER_S) if map2 is not None else None
    if tr2 is not None:
        t2, s2 = tr2
        if s2 == w:
            return market("2-0 on the maps", w)
        if t - t2 < CASE_SETTLE_S:
            return market("1-1, price settling", w)
        for x in ("a", "b"):
            ref = _asof(series, x, t2 + CASE_SETTLE_S)
            if ref is not None and mids[x] is not None and .15 <= mids[x] <= .85:
                r = _rung(ref - mids[x], DECIDER_RUNGS)
                if r:
                    return play("decider_dip", x, ref, r, label=f"The decider, down {(ref - mids[x]) * 100:.0f}¢ from {ref * 100:.0f}¢")
        return play("decider", w, baseline, dog=dog) if t - t2 <= CASE_A_S else market("1-1, the decider", w)
    cfg = ((table or {}).get("cases") or {}).get("dog_won_m1")
    q = (series.a if w == "a" else series.b).quote
    ask = q["best_ask"] if q else None
    if cfg and dog and dt <= CASE_A_S and close[w] < cfg["close_below"] and ask is not None and cfg["ask"][0] <= ask <= cfg["ask"][1]:
        return play("dog_won_m1", w, baseline, dog=True)
    q2 = _of(w, map2.hist[-1][1]) if map2 is not None and map2.hist else None
    undecided = map2 is not None and not map2.closed and q2 is not None and .05 < q2 < .95
    if undecided and baseline is not None and mid is not None and dt <= CASE_B_S and .15 <= mid <= .97:
        r = _rung(baseline - mid, MAP2_RUNGS)
        if r and baseline - mid >= DIP_MIN:
            return play("map2", w, baseline, r, dog, f"Map 2, down {(baseline - mid) * 100:.0f}¢ from {baseline * 100:.0f}¢")
    if dt <= CASE_A_S:
        return play("after_m1", w, baseline, dog=dog)
    return market("Map 2 in play, no dip" if undecided else "After map 2", w)


def _moments_due(m, rates, now):
    """The grid (ev_moments): three before the start; in play the situation's first moment, and the first time each dip
    rung is reached. Skipped moments stay skipped; a restart repeats none (the table's key refuses a second row)."""
    t, out = now.timestamp(), []
    if m.start is None:
        return out
    t0 = m.start.timestamp()
    if t < t0:
        for name, off in PRE_GRID:
            if t0 - off <= t <= min(t0 - off + PRE_GRID_WINDOW, t0):
                out.append(name)
        return out
    case = rates.get("case") or {}
    sit, rung = case.get("sit"), case.get("rung")
    if sit in ("after_m1", "dog_won_m1"):
        out.append("t1_5")
    elif sit == "decider":
        out.append("t2_5")
    elif sit in ("map2", "decider_dip", "map1_dip") and rung:
        out.append(f"{sit}_{rung * 100:.0f}")
    return out


def _valid(row):
    return (isinstance(row, dict) and row.get("market_kind") in KINDS and row.get("match_key")
            and row.get("token_a") and row.get("token_b") and row.get("token_a") != row.get("token_b"))


class State:
    """The engine's whole live state, guarded by one lock (the poller, the database cycle and the
    HTTP threads share it)."""

    def __init__(self):
        self.lock = threading.Lock()
        self.markets = {}           # (match_key, kind) -> Market
        self.pending = []           # market_prices rows not yet written to Neon
        self.dropped = 0            # rows dropped because the queue was full
        self.mapped_at = None       # last successful mapping read
        self.poll_ok_at = None      # last poll that answered
        self.poll_fail = 0          # consecutive failed polls
        self.poll_error = None
        self.db_ok_at = None
        self.db_error = None
        self.started = None
        self.counts = {"polls": 0, "rows_queued": 0, "rows_written": 0, "ev_rows_written": 0}
        self.table = live_ev.load_table()    # None: every match rates red with no estimate
        self.calls = {}             # match_key -> the published call (live_alerts.read_calls); none means no model input
        self.ev_pending = []        # ev_moments rows not yet written to Neon
        self.ev_dropped = 0

    # ---- mapping ----
    def set_targets(self, rows, now):
        """Replace the mapping with `rows` (queries.market_engine_targets); keep the prices of a
        market whose tokens did not change. -> number of markets now held."""
        with self.lock:
            new = {}
            for r in rows:
                if not _valid(r):
                    continue
                k = (r["match_key"], r["market_kind"])
                old = self.markets.get(k)
                m = Market(r)
                if old and old.a.token == m.a.token and old.b.token == m.b.token:
                    m.a, m.b, m.polled, m.closed, m.missing = old.a, old.b, old.polled, old.closed, old.missing
                    m.hist, m.seeded, m.seed_at, m.volume = old.hist, old.seeded, old.seed_at, old.volume
                    m.focus, m.moments = old.focus, old.moments
                    m.decided, m.result = old.decided, old.result
                new[k] = m
            self.markets = new
            self.mapped_at = now
            return len(new)

    def active(self, now, ahead=WARM_BEFORE):
        """Is any market within `ahead` of its start or in play? (the database cycle's cadence)"""
        with self.lock:
            return any(m.start and m.start - ahead <= now <= m.start + IN_PLAY for m in self.markets.values())

    # ---- polling ----
    def due_tokens(self, now):
        """The tokens of every market due a poll now, and those markets' keys."""
        with self.lock:
            keys = [k for k, m in self.markets.items() if m.due(now)]
            toks = [t for k in keys for t in (self.markets[k].a.token, self.markets[k].b.token)]
        return toks, keys

    def next_due_in(self, now):
        """Seconds until the next market is due (1 .. 60)."""
        with self.lock:
            waits = []
            for m in self.markets.values():
                t = tier(m.start, now)
                if t is None:
                    continue
                gap = FAR_S if m.closed else CADENCE[t]
                waits.append(0 if m.polled is None else gap - (now - m.polled).total_seconds())
        return max(1.0, min([60.0] + waits))

    def poll_failed(self, keys, now, error):
        with self.lock:
            self.poll_fail += 1
            self.poll_error = error
            for k in keys:
                if k in self.markets:
                    self.markets[k].polled = now      # wait a whole cadence before asking again

    def apply_books(self, keys, books, now):
        """Fold one /books answer into the state. -> rows queued for Neon."""
        queued = 0
        with self.lock:
            self.poll_ok_at, self.poll_fail, self.poll_error = now, 0, None
            self.counts["polls"] += 1
            for k in keys:
                m = self.markets.get(k)
                if m is None:
                    continue
                m.polled = now
                t = tier(m.start, now) or "far"
                empty = answered = 0
                for side, s in (("a", m.a), ("b", m.b)):
                    book = books.get(s.token)
                    if book is None:
                        continue                       # not answered: this side's price ages into stale
                    answered += 1
                    q = PM.quote(book)
                    s.checked = now
                    if q["best_bid"] is None and q["best_ask"] is None:
                        empty += 1
                        s.quote = None
                        continue
                    s.quote = {x: q[x] for x in QUOTE_KEYS}
                    s.quote["tick"] = q["tick"]
                    s.observed = (datetime.fromtimestamp(q["at_ms"] / 1000, timezone.utc) if q["at_ms"] else now)
                    sig = tuple(q[x] for x in QUOTE_KEYS)
                    gap = WRITE_GAP[t]
                    if sig != s.written and (s.written_at is None or (now - s.written_at).total_seconds() >= gap):
                        self.pending.append({"match_key": m.key, "market_kind": m.kind, "side": side, "source": "book",
                                             "observed_at": s.observed, "token_id": s.token,
                                             "pm_market_id": m.row.get("pm_market_id"),
                                             **{x: q[x] for x in QUOTE_KEYS}, "tick": q["tick"], "fetched_at": now})
                        s.written, s.written_at = sig, now
                        queued += 1
                _hist_point(m, now)
                if m.kind == "series":
                    _decide(m, now)
                if answered:
                    m.missing, m.closed = 0, empty == 2
                else:
                    m.missing += 1
                    if m.missing >= GONE_POLLS and m.start and now >= m.start:
                        m.closed = True                # never before the start: a market not listed yet is not decided
            if len(self.pending) > MAX_PENDING:
                self.dropped += len(self.pending) - MAX_PENDING
                del self.pending[:len(self.pending) - MAX_PENDING]
            self.counts["rows_queued"] += queued
        return queued

    # ---- chart history, volume ----
    def seed_due(self, now, limit):
        """Markets whose chart history has not been read yet: [(key, token a, start)], at most `limit`."""
        with self.lock:
            out = []
            for k, m in self.markets.items():
                if (not m.seeded and tier(m.start, now) is not None
                        and (m.seed_at is None or (now - m.seed_at).total_seconds() >= SEED_RETRY_S)):
                    out.append((k, m.a.token, m.start))
                    if len(out) >= limit:
                        break
            return out

    def seed_tried(self, key, now):
        with self.lock:
            if key in self.markets:
                self.markets[key].seed_at = now

    def seed_history(self, key, points):
        """Put the read history before the points the polls have added since."""
        with self.lock:
            m = self.markets.get(key)
            if m is None:
                return
            first = m.hist[0][0] if m.hist else None
            old = sorted({t: p for t, p in points if first is None or t < first}.items())
            m.hist = (old + m.hist)[-HIST_MAX:]
            m.seeded = True

    def volume_ids(self, now):
        with self.lock:
            return [m.row.get("pm_market_id") for m in self.markets.values() if tier(m.start, now) is not None]

    def set_volumes(self, got):
        with self.lock:
            for m in self.markets.values():
                v = got.get(str(m.row.get("pm_market_id")))
                if v:
                    m.volume = v

    def history(self, key, kind):
        """One market's chart points [[unix seconds, token a's price]], or None when not held."""
        with self.lock:
            m = self.markets.get((key, kind))
            return None if m is None else [list(x) for x in m.hist]

    def board(self, now):
        """Every held match's series prices, for the tab's list of other matches. Capped at MAX_MATCHES."""
        with self.lock:
            out = []
            for (key, kind), m in self.markets.items():
                t = tier(m.start, now)
                if kind != "series" or t is None or m.closed:
                    continue
                cad = CADENCE[t]
                sa, sb = self._side(m.a, m.fee, now, cad, False), self._side(m.b, m.fee, now, cad, False)
                out.append({"k": key, "a": m.row.get("team_a"), "b": m.row.get("team_b"), "start": iso(m.start),
                            "state": match_state(m.start, now),
                            "ask_a": sa["ask_net"], "ask_b": sb["ask_net"],
                            "depth_a": sa["ask_depth_usd"], "depth_b": sb["ask_depth_usd"],
                            "stale": sa["stale"] or sb["stale"], "best": self._best(m, now)})
            out.sort(key=lambda e: (e["start"] or "", e["k"]))
            return out[:MAX_MATCHES]

    # ---- results ----
    def results(self, now):
        """Every decided series market: [{k, mid, event, bo, winner, loser, side, score, close}]. score is
        (winner's maps, loser's maps) from the map markets, or None when they do not settle it; close is each team's
        last price before the start, from the chart. Bounded by the held markets."""
        with self.lock:
            out = []
            for (key, kind), m in self.markets.items():
                if kind != "series" or m.result is None:
                    continue
                side = m.result[0]
                other = "b" if side == "a" else "a"
                bo = m.row.get("best_of") or 3
                need = bo // 2 + 1
                maps = [_map_winner(self.markets.get((key, f"map{i}"))) for i in range(1, bo + 1)]
                w, l_ = maps.count(side), maps.count(other)
                score = (w, l_) if w == need and l_ < need else None
                if score is None and bo == 3 and None not in maps[:2] and maps[0] != maps[1]:
                    score = (2, 1)                       # 1-1 after two maps: the winner took the third (no map 3 market)
                if score is None and bo == 1:
                    score = (1, 0)
                close = _close_a(m)
                out.append({"k": key, "mid": m.row.get("match_id"), "event": m.row.get("event_slug"), "bo": bo,
                            "side": side, "winner": m.row.get("team_" + side), "loser": m.row.get("team_" + other),
                            "score": score, "close": {"a": close, "b": None if close is None else 1 - close},
                            "a": m.row.get("team_a"), "b": m.row.get("team_b"), "at": m.result[1]})
            return out

    # ---- ratings ----
    def set_calls(self, calls):
        with self.lock:
            self.calls = calls if isinstance(calls, dict) else {}

    def _focus(self, m, now):
        """The team the pre-match estimate is oriented to (the table's rows are the market favourite at T - 1 h), so it
        does not jump as a price crosses 50 cents: the favourite on the first price from T - 24 h, fixed for the match.
        Earlier (thin prices) the first price held stands in, not fixed. Comes from the chart points, so a restart agrees."""
        if m.focus:
            return m.focus
        cut = m.start - FOCUS_FROM if m.start else None
        first = next((v for t, v in m.hist if cut and t >= cut.timestamp()), None)
        if first is None and m.hist and not (cut and now >= cut):
            first = m.hist[0][1]
            return "a" if first >= .5 else "b"
        if first is None:
            first = _mid(m.a.quote)
        if first is None:
            return None
        pick = "a" if first >= .5 else "b"
        if cut and now >= cut:
            m.focus = pick
        return pick

    def _rates(self, m, now):
        """The ratings of one series market (live_ev.rate_match), at most once per RATE_S or per poll. Caller holds the lock."""
        when = (int(now.timestamp()) // RATE_S, m.polled)
        if m.memo and m.memo[0] == when:
            return m.memo[1]
        cad = FAR_S if m.closed else CADENCE.get(tier(m.start, now), FAR_S)
        failing = self.poll_fail >= 3
        sa, sb = self._side(m.a, m.fee, now, cad, failing), self._side(m.b, m.fee, now, cad, failing)
        rate = m.fee.get("rate") if m.fee else None
        book = lambda x: {"bid": x["best_bid"], "ask": x["best_ask"], "rate": rate, "stale": x["stale"]}  # noqa: E731
        call = live_ev.call_for(self.calls.get(m.key), m.row.get("team_a"), m.row.get("team_b"))
        try:
            case = case_for(m, self.markets.get((m.key, "map1")), self.markets.get((m.key, "map2")), now, self.table)
        except (ArithmeticError, IndexError, KeyError, TypeError, ValueError):
            case = None         # bad data: the market's price stands, and nothing fails
        out = live_ev.rate_match(self.table, match_state(m.start, now), m.row.get("best_of"), m.closed,
                                 book(sa), book(sb), self._focus(m, now), case, call)
        out["case"], out["call"] = case, call
        out["a"]["quality"], out["b"]["quality"] = live_ev.quality(sa), live_ev.quality(sb)
        m.memo = (when, out)
        return out

    def _team(self, m, side):
        return m.row.get("team_a") if side == "a" else m.row.get("team_b") if side == "b" else None

    def _best(self, m, now):
        """The board's rating of a match: the better side's block when it is green or amber, else only the word."""
        rates = self._rates(m, now)
        side, b = live_ev.best(rates)
        if side is None:
            return {"rating": "red"}
        return dict(b, side=side, team=self._team(m, side), label=rates["label"])

    # ---- ev_moments: every match at a fixed grid of moments, passes included ----
    def record_moments(self, now, raised=()):
        """Queue the moments that have come due. `raised`: {(match_key, side, situation)} posted so far. -> rows queued."""
        n = 0
        with self.lock:
            for (key, kind), m in self.markets.items():
                if kind != "series" or tier(m.start, now) is None or m.closed:
                    continue
                rates = self._rates(m, now)
                for name in _moments_due(m, rates, now):
                    if name not in m.moments:
                        m.moments.add(name)
                        n += self._moment_rows(m, rates, name, ("a", "b"), now, raised)
            self._ev_cap()
        return n

    def alert_moment(self, key, side, sit, now, raised=()):
        """The row of a posted alert, at the price it was posted on."""
        with self.lock:
            m = self.markets.get((key, "series"))
            name = f"alert_{sit}_{side}"
            if m is not None and name not in m.moments:
                m.moments.add(name)
                self._moment_rows(m, self._rates(m, now), name, (side,), now, raised)
                self._ev_cap()

    def _moment_rows(self, m, rates, name, sides, now, raised):
        case, call = rates.get("case") or {}, rates.get("call")
        cad = FAR_S if m.closed else CADENCE.get(tier(m.start, now), FAR_S)
        close = _close_a(m)
        for side in sides:
            q = self._side(m.a if side == "a" else m.b, m.fee, now, cad, self.poll_fail >= 3)
            b, d = rates[side], rates["detail"].get(side) or {}
            hold = None
            if d.get("row") and self.table and q["best_ask"] is not None:
                try:
                    hold = live_ev.limit(self.table, rates["sit"], d["row"], d["sit_side"], q["best_ask"], d["half"], False, d["rate"])
                except (ArithmeticError, KeyError, TypeError, ValueError):
                    hold = None
            model = None if not call else {"a": (call["p"], call["lo"], call["hi"]),
                                           "b": (1 - call["p"], 1 - call["hi"], 1 - call["lo"])}[side]
            self.ev_pending.append({
                "match_key": m.key, "moment": name, "observed_at": now, "side": side, "focus": rates.get("focus"),
                "sit": rates["sit"], "rung": case.get("rung"), "bo": m.row.get("best_of"), "dog": case.get("dog"),
                "mid": d.get("mid"), "bid": q["best_bid"], "ask": q["best_ask"],
                "fee_rate": d.get("rate"), "spread": q["spread"], "ask_depth_usd": q["ask_depth_usd"],
                "baseline": case.get("baseline"), "pre_close": _of(side, close),
                "model_prob": model and model[0], "model_lo": model and model[1], "model_hi": model and model[2],
                "table_version": rates.get("table_version") or "none", "rules_version": rates.get("rules_version"), "estimate": b["estimate"], "low": b["low"], "high": b["high"],
                "limit_central": d.get("limit_central"), "limit_strict": d.get("limit_strict"), "limit_hold": hold,
                "rating": b["rating"], "quality": bool(b.get("quality")), "posted": (m.key, side, rates["sit"]) in raised})
        return len(sides)

    def _ev_cap(self):
        if len(self.ev_pending) > MAX_EV_PENDING:
            self.ev_dropped += len(self.ev_pending) - MAX_EV_PENDING
            del self.ev_pending[:len(self.ev_pending) - MAX_EV_PENDING]

    def take_ev(self):
        with self.lock:
            rows, self.ev_pending = self.ev_pending, []
        return rows

    def put_back_ev(self, rows):
        with self.lock:
            self.ev_pending = rows + self.ev_pending
            self._ev_cap()

    # ---- Neon queue ----
    def take_pending(self):
        with self.lock:
            rows, self.pending = self.pending, []
        return rows

    def put_back(self, rows):
        """A failed write: the rows go back to the front of the queue (still bounded)."""
        with self.lock:
            self.pending = rows + self.pending
            if len(self.pending) > MAX_PENDING:
                self.dropped += len(self.pending) - MAX_PENDING
                del self.pending[:len(self.pending) - MAX_PENDING]

    # ---- serving ----
    def _side(self, s, fee, now, cadence, failing):
        q = s.quote
        age = (now - s.checked).total_seconds() if s.checked else None
        out = {"checked_at": iso(s.checked), "age_s": None if age is None else round(age, 1),
               "stale": failing or age is None or age > cadence + STALE_MARGIN_S}
        if q is None:
            return dict(out, best_bid=None, best_ask=None, ask_net=None, fee=None, spread=None,
                        ask_depth_usd=None, bid_depth_usd=None)
        ask = q["best_ask"]
        f = PM.taker_fee(ask, fee) if ask is not None else None
        return dict(out, best_bid=q["best_bid"], best_ask=ask, fee=None if f is None else round(f, 4),
                    ask_net=None if ask is None else round(min(1.0, ask + f), 4), spread=q["spread"],
                    ask_depth_usd=q["ask_depth_usd"], bid_depth_usd=q["bid_depth_usd"])

    def match(self, key, now):
        """One match's snapshot (dict), or None when it is not held or not in a tier."""
        with self.lock:
            ms = sorted((m for (k, _), m in self.markets.items() if k == key), key=lambda m: KINDS.index(m.kind))
            ms = [m for m in ms if tier(m.start, now) is not None]
            if not ms:
                return None
            failing = self.poll_fail >= 3
            first = ms[0]
            start = first.start
            out = {"v": 1, "now": iso(now), "match_key": key, "mid": first.row.get("match_id"),
                   "event": first.row.get("event_slug"), "a": first.row.get("team_a"), "b": first.row.get("team_b"),
                   "bo": first.row.get("best_of"), "start": iso(start), "state": match_state(start, now),
                   "pm_event": first.row.get("pm_event_slug"), "poll_failing": failing, "markets": [],
                   "sit": None, "table_version": self.table.get("table_version") if self.table else None}
            series = self.markets.get((key, "series"))
            rates = None
            if series is not None and tier(series.start, now) is not None:
                rates = self._rates(series, now)
                out["sit"] = {"key": rates["sit"], "label": rates["label"],
                              "team": self._team(series, (rates.get("case") or {}).get("focus"))}
            for m in ms:
                t = tier(m.start, now)
                cad = FAR_S if m.closed else CADENCE[t]
                sa, sb = self._side(m.a, m.fee, now, cad, failing), self._side(m.b, m.fee, now, cad, failing)
                if m.kind == "series" and rates:
                    sa, sb = dict(sa, rate=rates["a"]), dict(sb, rate=rates["b"])
                out["markets"].append({"kind": m.kind, "tier": t, "cadence_s": cad, "closed": m.closed,
                                       "volume": m.volume[0], "volume_24h": m.volume[1], "a": sa, "b": sb})
            return out

    def matches(self, now):
        """The held matches in a tier: [{match_key, mid, a, b, start, state, kinds}] by start, capped."""
        with self.lock:
            by = {}
            for m in self.markets.values():
                if tier(m.start, now) is None:
                    continue
                e = by.setdefault(m.key, {"match_key": m.key, "mid": m.row.get("match_id"), "a": m.row.get("team_a"),
                                          "b": m.row.get("team_b"), "start": iso(m.start),
                                          "state": match_state(m.start, now), "kinds": []})
                e["kinds"].append(m.kind)
            out = sorted(by.values(), key=lambda e: (e["start"] or "", e["match_key"]))[:MAX_MATCHES]
            for e in out:
                e["kinds"].sort(key=KINDS.index)
            return out

    def health(self, now):
        with self.lock:
            age = lambda t: None if t is None else round((now - t).total_seconds(), 1)  # noqa: E731
            held = [m for m in self.markets.values() if tier(m.start, now) is not None]
            return {"started_at": iso(self.started), "markets_mapped": len(self.markets), "markets_polled": len(held),
                    "in_play": sum(tier(m.start, now) == "hot" for m in held),
                    "mapping_age_s": age(self.mapped_at), "poll_age_s": age(self.poll_ok_at),
                    "poll_failures": self.poll_fail, "poll_error": self.poll_error,
                    "db_age_s": age(self.db_ok_at), "db_error": self.db_error,
                    "rows_pending": len(self.pending), "rows_dropped": self.dropped,
                    "ev_rows_pending": len(self.ev_pending), "ev_rows_dropped": self.ev_dropped,
                    "table_version": self.table.get("table_version") if self.table else None, "calls_held": len(self.calls),
                    "polymarket_requests": PM.REQUESTS[0], **self.counts}
