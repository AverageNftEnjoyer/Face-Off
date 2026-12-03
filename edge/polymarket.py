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
  market_status(ids)        -> {market id: volumes, gameStartTime, the settled winning token, the sports feed's
                            finished series and map rounds}: Gamma /markets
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
    # Gamma serves /events pages over 50 events gzip only (HTTP 406 "gzip_required" without it, since 2026-11-12)
    headers = {"User-Agent": UA, "Accept": "application/json", "Accept-Encoding": "gzip"}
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
                raw = r.read()
                if (r.headers.get("Content-Encoding") or "").lower() == "gzip":
                    raw = netsafe.gunzip(raw, MAX_BYTES)
                return json.loads(raw)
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


def _json_list(v):
    """Gamma sends outcomes / outcomePrices / clobTokenIds as JSON strings: -> list, or [] when unusable."""
    if isinstance(v, list):
        return v
    try:
        got = json.loads(v) if isinstance(v, str) else []
    except ValueError:
        return []
    return got if isinstance(got, list) else []


def settled_token(m):
    """The winning outcome token of a Gamma market that Polymarket has resolved, else None. Resolved means closed,
    umaResolutionStatus "resolved" and one outcome priced exactly 1 (the other 0); a 50 / 50 resolution (a map that
    was not played) has no winner. The token comes from clobTokenIds at the winning outcome's index, never from a
    name, so a market whose outcomes are listed in another order than ours still reads right."""
    if not m or not m.get("closed") or str(m.get("umaResolutionStatus") or "").lower() != "resolved":
        return None
    px, toks = _json_list(m.get("outcomePrices")), _json_list(m.get("clobTokenIds"))
    try:
        px = [float(x) for x in px]
    except (TypeError, ValueError):
        return None
    if len(px) != 2 or len(toks) != 2 or sorted(px) != [0.0, 1.0]:
        return None
    return str(toks[px.index(1.0)])


def event_final(m):
    """Polymarket's own word that the match is over, from its sports feed (not a price): the market's event (Gamma
    embeds it in /markets) has ended (`ended` true, `live` false) and its series score ("000-000|2-1|Bo3", or since
    2026-11-30 often "13-9,11-13,13-7|2-1|Bo3": the rounds, then the maps, the best-of; event_maps reads the rounds)
    is a finished series, the winner at bo // 2 + 1 maps and the loser below.
    -> (maps of outcome 0, maps of outcome 1, best-of) or None. The score's first number belongs to the first outcome
    (and clobTokenIds[0]): checked on 187 settled CS2 series 2026-11-24..27, every one agreeing with the settlement.
    A 0-0 "ended" (a walkover or a cancelled match, resolved 50 / 50) is not final."""
    ev = (m or {}).get("events") or []
    e = ev[0] if isinstance(ev, list) and ev and isinstance(ev[0], dict) else {}
    if e.get("ended") is not True or e.get("live") is not False:
        return None
    parts = str(e.get("score") or "").split("|")
    if len(parts) < 3 or not parts[2].lower().startswith("bo"):
        return None
    try:
        x, y = (int(v) for v in parts[1].split("-"))
        bo = int(parts[2][2:])
    except ValueError:
        return None
    need = bo // 2 + 1
    if bo < 1 or max(x, y) != need or min(x, y) >= need or min(x, y) < 0:
        return None
    return x, y, bo


def _finished_map(w, l_):
    """True for the rounds of a finished CS2 map (MR12), winner's first: 13 to at most 11, or an overtime win (MR3
    halves: 16, 19, ... with a 2 to 4 round lead, e.g. 16-14, 19-17)."""
    return (w == 13 and 0 <= l_ <= 11) or (w >= 16 and (w - 13) % 3 == 0 and 2 <= w - l_ <= 4)


def event_maps(m):
    """The rounds of each map played, from the same sports feed as event_final (owner, 2026-12-03: grades need map
    scorelines; Polymarket's feed has carried them for about 4 in 10 CS2 events since 2026-11-30, the rest read
    "000-000"): [(rounds of outcome 0, rounds of outcome 1)] in play order, or None. Only for a finished series
    (event_final) whose every played map is a finished map score and whose map winners add up to the series score;
    the maps not played read "NA". Seen malformed and refused: "5-2,5-13,13-6|2-1" (a stale map 1),
    "13-4,missing,NA", "13-3,6-13,12-8|1-2". Never a price; no map names (the feed has none)."""
    fin = event_final(m)
    if not fin:
        return None
    x, y, bo = fin
    e = (m.get("events") or [{}])[0]
    cells = str(e.get("score") or "").split("|")[0].split(",")
    n = x + y
    if len(cells) not in (n, bo) or any(c.strip().upper() != "NA" for c in cells[n:]):
        return None
    out = []
    for c in cells[:n]:
        try:
            a, b = (int(v) for v in c.split("-"))
        except ValueError:
            return None
        if not _finished_map(max(a, b), min(a, b)) or a == b:
            return None
        out.append((a, b))
    if sum(1 for a, b in out if a > b) != x or sum(1 for a, b in out if b > a) != y:
        return None
    return out


def market_status(market_ids, closed=False):
    """{Gamma market id: {"volume", "volume_24h", "game_start", "settled_token", "void", "kind", "tokens", "final"}},
    a request per 100 ids.
    Gamma answers an id list with open markets only, or with closed ones only when asked (closed=True: checked
    2026-11-11), so the live read (volumes, game start) asks for open markets and the results pass for closed ones; a
    market missing from the answer is not in that state.
    game_start is Polymarket's current gameStartTime (ISO; it can move after the mapping was written, and the book is
    cleared at it); settled_token the winning token once resolved (settled_token), else None; void True when the
    market resolved 50 / 50 (a map that was not played); kind Gamma's sportsMarketType ("moneyline" is the series
    market, "child_moneyline" a map); tokens the two clobTokenIds in outcome order; final the event's finished series
    score (event_final) or None; map_rounds each played map's rounds in outcome order (event_maps) or None. final and
    map_rounds describe the whole series, so only the series market's are ever read."""
    ids = list(dict.fromkeys(str(i) for i in market_ids if i))
    out = {}
    for i in range(0, len(ids), 100):
        q = [("limit", 100), ("closed", "true" if closed else "false")] + [("id", x) for x in ids[i:i + 100]]
        got = _request(f"{GAMMA}/markets?{urllib.parse.urlencode(q)}")
        if not isinstance(got, list):
            raise PolymarketError("Gamma /markets: expected a list")
        for m in got:
            if not isinstance(m, dict):
                continue
            px = _json_list(m.get("outcomePrices"))
            void = bool(m.get("closed")) and str(m.get("umaResolutionStatus") or "").lower() == "resolved" and                 [str(x) for x in px] == ["0.5", "0.5"]
            out[str(m.get("id"))] = {"volume": m.get("volumeNum"), "volume_24h": m.get("volume24hr"),
                                     "game_start": m.get("gameStartTime") or m.get("eventStartTime"),
                                     "settled_token": settled_token(m), "void": void,
                                     "kind": m.get("sportsMarketType"),
                                     "tokens": [str(t) for t in _json_list(m.get("clobTokenIds"))],
                                     "final": event_final(m), "map_rounds": event_maps(m)}
    return out


def market_volumes(market_ids):
    """{Gamma market id: (total volume, 24 h volume)} in USDC, a request per 100 ids (market_status)."""
    return {k: (v["volume"], v["volume_24h"]) for k, v in market_status(market_ids).items()}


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
