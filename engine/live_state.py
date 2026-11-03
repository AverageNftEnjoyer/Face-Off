#!/usr/bin/env python3
"""
live_state.py -- the live engine's in-memory market state (Live Edge D/E; docs/live-edge/d-engine.md).

Pure: no network, no database, no clock of its own (every call takes `now`, an aware UTC
datetime). engine/live_engine.py drives it; engine/live_http.py serves what it builds.

  * Targets: the mapped markets of market_map (queries.market_engine_targets), replaced as a
    whole on every mapping read; a market whose tokens are unchanged keeps its prices.
  * Tiers (by Polymarket's scheduled start T, else Faceoff's), each with its poll cadence:
      hot   T - 15 min .. T + 4 h          every HOT_S (5 s): close-time and in-play books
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
Stdlib only.
"""
import os
import sys
import threading
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402,F401  (puts every code folder on sys.path)
import polymarket as PM  # noqa: E402

HOT_BEFORE = timedelta(minutes=15)
IN_PLAY = timedelta(hours=4)            # a whole BO3 (as edge/market_record.py BOOK_BACK)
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
T1_PRICE = 0.95                         # map 1 is decided when its winner's token reaches this and stays there
CASE_SETTLE_S, CASE_A_S, CASE_B_S = 300, 900, 4200   # after T1: the baseline, rule A's window, rule B's window
CASE_DIP, CASE_FLOOR = 0.10, 0.50       # rule B: this far below the baseline, and not below this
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
                 "hist", "seeded", "seed_at", "volume")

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


def case_for(series, map1, now):
    """The in-play case a BO3 is in right now, from the prices alone, or None. The rules of
    docs/research/after-map-1-2026-10-26.md: T1 is when the map-1 winner's token reaches T1_PRICE and
    stays there; the baseline is the winner's series price 5 minutes after T1.
      A  from T1 + 5 min to T1 + 15 min, at about the baseline
      B  up to T1 + 70 min, at least CASE_DIP below the baseline and not below CASE_FLOOR
    -> {"rule", "team", "baseline"}. Nothing while the series market is closed or all but decided."""
    if series.row.get("best_of") != 3 or series.closed or map1 is None or not map1.hist:
        return None
    last = map1.hist[-1][1]
    if 1 - T1_PRICE < last < T1_PRICE:
        return None
    won_a = last >= T1_PRICE
    price = (lambda v: v) if won_a else (lambda v: 1 - v)
    t1 = map1.hist[-1][0]
    for t, v in reversed(map1.hist):
        if price(v) < T1_PRICE:
            break
        t1 = t
    t = now.timestamp()
    if not t1 + CASE_SETTLE_S <= t <= t1 + CASE_B_S:
        return None
    after = [(x, price(v)) for x, v in series.hist if t1 < x <= t1 + CASE_A_S]
    settled = [v for x, v in after if x <= t1 + CASE_SETTLE_S]
    baseline = settled[-1] if settled else after[0][1] if after else None
    q = (series.a if won_a else series.b).quote
    if baseline is None or not q or q["best_bid"] is None or q["best_ask"] is None:
        return None
    mid = (q["best_bid"] + q["best_ask"]) / 2
    if mid >= T1_PRICE:
        return None
    rule = ("B" if baseline - mid >= CASE_DIP and mid >= CASE_FLOOR
            else "A" if t <= t1 + CASE_A_S and baseline - mid < CASE_DIP else None)
    if rule is None:
        return None
    return {"rule": rule, "team": series.row.get("team_a" if won_a else "team_b"), "baseline": round(baseline, 4)}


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
        self.counts = {"polls": 0, "rows_queued": 0, "rows_written": 0}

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
                            "case": case_for(m, self.markets.get((key, "map1")), now),
                            "ask_a": sa["ask_net"], "ask_b": sb["ask_net"],
                            "depth_a": sa["ask_depth_usd"], "depth_b": sb["ask_depth_usd"],
                            "stale": sa["stale"] or sb["stale"]})
            out.sort(key=lambda e: (e["start"] or "", e["k"]))
            return out[:MAX_MATCHES]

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
                   "case": None}
            series = self.markets.get((key, "series"))
            if series is not None:
                out["case"] = case_for(series, self.markets.get((key, "map1")), now)
            for m in ms:
                t = tier(m.start, now)
                cad = FAR_S if m.closed else CADENCE[t]
                out["markets"].append({"kind": m.kind, "tier": t, "cadence_s": cad, "closed": m.closed,
                                       "volume": m.volume[0], "volume_24h": m.volume[1],
                                       "a": self._side(m.a, m.fee, now, cad, failing),
                                       "b": self._side(m.b, m.fee, now, cad, failing)})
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
                    "polymarket_requests": PM.REQUESTS[0], **self.counts}
