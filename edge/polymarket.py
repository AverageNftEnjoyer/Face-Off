#!/usr/bin/env python3
"""
polymarket.py -- read-only Polymarket client for the Live Edge plan (docs/live-edge/plan.md).

Public market data only: no key, no account, no orders (the plan forbids order placement).
Two APIs (docs.polymarket.com, read 2026-10-26):
  Gamma  https://gamma-api.polymarket.com   events and markets (metadata, outcomes, token ids)
  CLOB   https://clob.polymarket.com        order books (best bid / ask, depth)
CS2 is Gamma sport "cs2": series 10310, tag 100780, resolution source hltv.org. One event is
one series ("Counter-Strike: A vs B (BO3) - <tournament> <stage>"); its markets include the
series winner (sportsMarketType "moneyline") and each map's winner ("child_moneyline",
"Map n Winner").

RATE LIMITS (Cloudflare, per IP, sliding windows; over the limit requests are delayed, not
refused; docs "Rate Limits"): Gamma /events 500 req / 10 s, /markets 300 / 10 s; CLOB /books
500 / 10 s, at most 500 tokens per request; CLOB /prices-history 1,000 / 10 s (docs "Rate
Limits", read 2026-10-26). On a 429 or a 5xx this client backs off
exponentially with jitter (1 s, 2 s, 4 s) and gives up after MAX_TRIES (raises
PolymarketError); it never retries in a tight loop.

REQUEST BUDGET (stated per the plan, section 8): one mapping pass (edge/market_map.py) makes
cs2_events pages (100 events each: 1 to 3 today) plus books batches (500 tokens each: 1
today), so about 2 to 4 requests; at most MAX_PAGES + ceil(tokens / 500). Polling cadence is
the engine's (Sub-prompts D, E); this module has no loop of its own. `REQUESTS` counts calls.
The recorder's pass (edge/market_record.py) adds 4 /prices-history requests per market whose
price window it fills (2 sides; 5-minute points before the start, 1-minute in play) and up to 3
/books snapshots while a market is in play; its docstring states the whole pass and the day.

  cs2_events(since)         -> [event]: CS2 events whose markets end after `since`, by start
  books(token_ids)          -> {token_id: book}
  price_history(token, a, b, fidelity) -> [(unix seconds, price)]: CLOB /prices-history, one
                            point per `fidelity` minutes (1 and 5 checked 2026-10-27: 240 points in
                            4 h at 1, 72 in 6 h at 5; the two grids do not share timestamps)
  quote(book)               -> {best_bid, best_ask, spread, ask_depth_usd, bid_depth_usd, ...}
  taker_fee(price, schedule) -> fee per share at `price` (fee = rate x p x (1 - p))
Stdlib only.
"""
import json
import os
import random
import sys
import time
import urllib.error
import urllib.parse

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402,F401  (puts every code folder on sys.path)
import netsafe  # noqa: E402

GAMMA = "https://gamma-api.polymarket.com"
CLOB = "https://clob.polymarket.com"
HOSTS = {"gamma-api.polymarket.com", "clob.polymarket.com"}   # netsafe: https to these only
# A /events page (100 events with their markets) or a /books batch (500 books) is well under
# 1 MB today; it grows per event or token in one request, never past a page, so 16 MB is a cap
# on a broken or hostile answer, not a limit a real one meets.
MAX_BYTES = 16 * 1024 * 1024
CS2_SERIES = "10310"          # Gamma /sports, sport "cs2"
UA = "Faceoff-CS2-insights/0.2 (Live Edge research; read-only market data; https://github.com/AverageNftEnjoyer/Face-Off)"
TIMEOUT = 20
MAX_TRIES = 3                 # attempts per request before PolymarketError
MAX_PAGES = 5                 # cs2_events pages (100 events each)
BOOKS_BATCH = 500             # CLOB /books: at most 500 tokens per request
DEPTH_CENTS = 0.02            # quote(): depth counted within this much of the best price
REQUESTS = [0]                # calls made by this process (the budget check reads it)


class PolymarketError(Exception):
    """A request failed after its retries, or Polymarket answered something unusable."""


def _request(url, body=None):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    headers = {"User-Agent": UA, "Accept": "application/json"}
    if data is not None:
        headers["Content-Type"] = "application/json"
    last = None
    for attempt in range(MAX_TRIES):
        if attempt:
            time.sleep(2 ** (attempt - 1) + random.uniform(0, 0.5))
        REQUESTS[0] += 1
        try:
            # fixed hosts, no redirect to another host, body capped (docs/security/14)
            with netsafe.open(url, HOSTS, headers=headers, data=data, timeout=TIMEOUT, max_bytes=MAX_BYTES) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code != 429 and e.code < 500:
                raise PolymarketError(f"{url.split('?')[0]}: HTTP {e.code}") from None
            last = f"HTTP {e.code}"
        except netsafe.NetRefused as e:          # a host off the list or an over-cap body: no retry
            raise PolymarketError(f"{url.split('?')[0]}: {e}") from None
        except (urllib.error.URLError, TimeoutError, ValueError) as e:
            last = f"{type(e).__name__}: {e}"
    raise PolymarketError(f"{url.split('?')[0]}: {last} after {MAX_TRIES} tries")


def cs2_events(since):
    """CS2 events (with their markets) whose end date is after `since` (ISO 8601 UTC), in
    start order. Gamma's `closed=false` alone still returns events whose markets have all
    closed, so callers check each market's own `closed` / `acceptingOrders`."""
    out = []
    for page in range(MAX_PAGES):
        q = {"series_id": CS2_SERIES, "closed": "false", "end_date_min": since, "order": "startTime",
             "ascending": "true", "limit": 100, "offset": 100 * page}
        got = _request(f"{GAMMA}/events?{urllib.parse.urlencode(q)}")
        if not isinstance(got, list):
            raise PolymarketError("Gamma /events: expected a list")
        out += got
        if len(got) < 100:
            return out
    raise PolymarketError(f"Gamma /events: more than {MAX_PAGES} pages; raise MAX_PAGES deliberately")


def books(token_ids):
    """{token_id: order book} for the given CLOB token ids (batched, 500 a request)."""
    ids = list(dict.fromkeys(t for t in token_ids if t))
    out = {}
    for i in range(0, len(ids), BOOKS_BATCH):
        got = _request(f"{CLOB}/books", [{"token_id": t} for t in ids[i:i + BOOKS_BATCH]])
        if not isinstance(got, list):
            raise PolymarketError("CLOB /books: expected a list")
        for b in got:
            out[b.get("asset_id")] = b
    return out


def market_volumes(market_ids):
    """{Gamma market id: (total volume, 24 h volume)} in USDC, a request per 100 ids."""
    ids = list(dict.fromkeys(str(i) for i in market_ids if i))
    out = {}
    for i in range(0, len(ids), 100):
        q = [("limit", 100)] + [("id", x) for x in ids[i:i + 100]]
        got = _request(f"{GAMMA}/markets?{urllib.parse.urlencode(q)}")
        if not isinstance(got, list):
            raise PolymarketError("Gamma /markets: expected a list")
        for m in got:
            out[str(m.get("id"))] = (m.get("volumeNum"), m.get("volume24hr"))
    return out


def price_history(token_id, start_ts, end_ts, fidelity=5):
    """[(unix seconds, price)] for one outcome token between start_ts and end_ts (unix seconds),
    one point per `fidelity` minutes: CLOB /prices-history. Works for settled markets too, so a
    closing window can be read after the match started. A traded / mid price, not the best ask.
    Empty when the token had no trading in the window."""
    q = {"market": token_id, "startTs": int(start_ts), "endTs": int(end_ts), "fidelity": int(fidelity)}
    got = _request(f"{CLOB}/prices-history?{urllib.parse.urlencode(q)}")
    if not isinstance(got, dict) or not isinstance(got.get("history"), list):
        raise PolymarketError("CLOB /prices-history: expected {history: [...]}")
    out = []
    for pt in got["history"]:
        try:
            out.append((int(pt["t"]), float(pt["p"])))
        except (KeyError, TypeError, ValueError):
            continue
    return out


def _side(levels, best, toward):
    """(best price, USDC within DEPTH_CENTS of it) for one side of a book."""
    px = [(float(l["price"]), float(l["size"])) for l in levels or []]
    if not px:
        return None, 0.0
    top = best(p for p, _ in px)
    near = [(p, s) for p, s in px if abs(p - top) <= DEPTH_CENTS + 1e-9 and (p - top) * toward >= -1e-9]
    return top, round(sum(p * s for p, s in near), 2)


def quote(book):
    """Best bid / ask, spread, and the dollars offered near each (USDC within DEPTH_CENTS of
    the best price) for one outcome token's book. No judgement of whether that is liquid:
    the liquidity floor is the owner's to set (docs/live-edge/b-market-mapping.md)."""
    ask, ask_usd = _side(book.get("asks"), min, 1)
    bid, bid_usd = _side(book.get("bids"), max, -1)
    return {"best_bid": bid, "best_ask": ask,
            "spread": round(ask - bid, 4) if ask is not None and bid is not None else None,
            "ask_depth_usd": ask_usd, "bid_depth_usd": bid_usd,
            "tick": float(book["tick_size"]) if book.get("tick_size") else None,
            "at_ms": int(book["timestamp"]) if str(book.get("timestamp", "")).isdigit() else None}


def taker_fee(price, schedule):
    """Taker fee per share at `price` (docs "Fees": fee = C x rate x p x (1 - p), exponent 1);
    0 when the market has no fee schedule."""
    if not schedule or price is None:
        return 0.0
    rate, exp = float(schedule.get("rate") or 0), float(schedule.get("exponent") or 1)
    return rate * (price * (1 - price)) ** exp
