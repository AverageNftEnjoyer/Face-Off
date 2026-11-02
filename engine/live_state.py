#!/usr/bin/env python3
"""
live_state.py -- the live engine's in-memory market state (Live Edge D/E; docs/live-edge/d-engine.md).

Pure: no network, no database, no clock of its own (every call takes `now`, an aware UTC
datetime). engine/live_engine.py drives it; engine/live_http.py serves what it builds.

  * Targets: the mapped markets of market_map (queries.market_engine_targets), replaced as a
    whole on every mapping read; a market whose tokens are unchanged keeps its prices.
  * Tiers (by Polymarket's scheduled start T, else Faceoff's), each with its poll cadence:
      hot   T - 15 min .. T + 4 h          every HOT_S (12 s): close-time and in-play books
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
HOT_S, WARM_S, FAR_S = 12, 300, 1800    # poll cadence of each tier, seconds
CADENCE = {"hot": HOT_S, "warm": WARM_S, "far": FAR_S}
WRITE_GAP = {"hot": 60, "warm": 0, "far": 3 * 3600}   # seconds between two Neon rows of one side
STALE_MARGIN_S = 30                     # a price older than its cadence + this is stale
GONE_POLLS = 3                          # polls with neither side answered before a started market is closed
MAX_MATCHES = 400                       # /v1/matches lists at most this many
MAX_PENDING = 50_000                    # rows queued for Neon at most (a long outage drops the oldest)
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
    __slots__ = ("key", "kind", "row", "start", "fee", "a", "b", "polled", "closed", "missing")

    def __init__(self, row):
        self.key, self.kind = row["match_key"], row["market_kind"]
        self.row = row
        self.start = _aware(row.get("start"))
        self.fee = row.get("fee_schedule") if isinstance(row.get("fee_schedule"), dict) else None
        self.a, self.b = Side(row["token_a"]), Side(row["token_b"])
        self.polled = None          # last time a poll asked for this market's books
        self.closed = False
        self.missing = 0            # polls in a row that answered neither side's book

    def due(self, now):
        t = tier(self.start, now)
        if t is None:
            return False
        gap = FAR_S if self.closed else CADENCE[t]
        return self.polled is None or (now - self.polled).total_seconds() >= gap - 0.5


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
                   "pm_event": first.row.get("pm_event_slug"), "poll_failing": failing, "markets": []}
            for m in ms:
                t = tier(m.start, now)
                cad = FAR_S if m.closed else CADENCE[t]
                out["markets"].append({"kind": m.kind, "tier": t, "cadence_s": cad, "closed": m.closed,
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
