#!/usr/bin/env python3
"""
market_index.py -- the Market tab's index and the live engine's input, written by
the site build.

Moved out of viewer/build_viewer.py (2026-11-16); build_viewer re-exports every
name below for one release.

  * market_rows(): market_map's mapped rows for upcoming and in-play matches
    (queries.market_site_index, the build's read-only DATABASE_URL); [] without a
    database or with FACEOFF_MARKET_INDEX=off.
  * market_index(events, rows, origin): DATA.mkt, which page matches have a mapped
    Polymarket market (identity only, never a price or a token).
  * market_calls(events, index): mkt-calls.json, each mapped match's published
    chance and range (engine/live_alerts.py reads it); predicted_score; call_reasons
    (each team's short plain reasons, for the engine's Discord play post).

Stdlib only (psycopg only through db/pgconn.py, imported lazily).
"""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402,F401  (puts every code folder on sys.path)

import ledger_contract as LC  # noqa: E402  (match_key: the identity market_map is keyed by)

PM_SLUG = re.compile(r"[a-z0-9][a-z0-9-]{0,119}")


def market_rows():
    """market_map's mapped rows for upcoming and in-play matches (queries.market_site_index), read
    with the build's read-only DATABASE_URL. [] when no database is configured, when
    FACEOFF_MARKET_INDEX=off, or when Neon cannot be reached: the build never fails on it."""
    if (os.environ.get("FACEOFF_MARKET_INDEX") or "").lower() == "off":
        return []
    import pgconn
    import queries
    if not pgconn.configured():
        return []
    try:
        conn = pgconn.connect(timeout=10, retry_wait=3)
        try:
            conn.read_only = True
            return queries.market_site_index(conn=conn)
        finally:
            conn.close()
    except Exception as e:  # noqa: BLE001  (a missing table, a sleeping or unreachable Neon: no index)
        msg = pgconn.redact(f"{type(e).__name__}: {e}")[:300]
        print(f"market index: not read ({msg}); the Market tab is hidden in this build")
        return []


def market_index(events, rows, origin):
    """DATA.mkt: which page matches have a mapped Polymarket market, so the Market tab appears only
    there and the page never guesses. {"o": engine origin or "", "m": {page match id: {"k": match_key,
    "ev": Polymarket event slug (the source link), "n": [kinds]}}}. Identity only, never a price or a
    token (prices change every second and grow with time: the tab fetches them from the engine).
    Growth: per upcoming or in-play mapped match (market_map maps 14 days ahead; finished matches are
    dropped), ~100 bytes each: ~150 matches at most today, ~15 KB, bounded by the horizon, never by
    history."""
    by_key = {k: m for k, _e, m in LC.bundle_match_keys(events)}
    out = {}
    for r in rows:
        m = by_key.get(r.get("match_key"))
        kind = r.get("market_kind")
        if not m or m.get("finished") or not (kind == "series" or re.fullmatch(r"map[1-9]", kind or "")):
            continue
        ev = r.get("pm_event_slug") or ""
        ent = out.setdefault(m["id"], {"k": r["match_key"], "ev": ev if PM_SLUG.fullmatch(ev) else "", "n": []})
        if kind not in ent["n"]:
            ent["n"].append(kind)
    for ent in out.values():
        ent["n"].sort(key=lambda k: (k != "series", k))
    return {"o": origin, "m": out}


def predicted_score(c, bo, p):
    """The page's predicted series score for the pick (template scoreSet + predictedIdx), winner's maps first: the most
    likely scoreline among those the pick wins. "1-0" for a BO1; None when the page has no scorelines for the format."""
    if bo == 1:
        return "1-0"
    if bo == 3 and len(c.get("s") or []) == 4:
        lines, mine = [(2, 0), (2, 1), (1, 2), (0, 2)], c["s"]
    elif bo == 5 and len(c.get("s5") or []) == 6:
        lines, mine = [(3, 0), (3, 1), (3, 2), (2, 3), (1, 3), (0, 3)], c["s5"]
    else:
        return None
    pick_a = p >= .5
    best = max((i for i, (x, y) in enumerate(lines) if (x > y) == pick_a), key=lambda i: mine[i], default=None)
    if best is None:
        return None
    x, y = lines[best]
    return f"{max(x, y)}-{min(x, y)}"


def market_calls(events, index):
    """mkt-calls.json: each mapped match's published chance and likely range, the model's input to the live engine's
    pre-match estimate (engine/live_ev.py, read by engine/live_engine.py), the same numbers the page shows, for its own
    format. {"v": 1, "calls": {match_key:
    {"a", "b", "p", "lo", "hi", "score", "event", "why"}}}, for team a; score is the page's predicted series score for the
    pick (winner's maps first) and event its tournament, both for the engine's results post; why each team's short
    reasons (call_reasons) for the engine's play post. No price. Growth: per upcoming mapped match, ~800 bytes each, bounded
    by market_map's 14-day horizon, never by history."""
    keyed = LC.bundle_match_keys(events)
    by_key = {k: m for k, _e, m in keyed}
    by_ev = {k: e for k, e, _m in keyed}
    calls = {}
    for ent in index["m"].values():
        m = by_key.get(ent["k"])
        c = m.get("pred") if m else None
        if not c or not m.get("t1") or not m.get("t2"):
            continue
        bo = m.get("bo") or 3
        i = {1: 0, 5: 1}.get(bo)
        if i is not None and not c.get("pf"):
            continue
        p, band = (c["p"], c["b"]) if i is None else (c["pf"][i], c["bf"][i])
        calls[ent["k"]] = {"a": m["t1"], "b": m["t2"], "p": p, "lo": band[0], "hi": band[1],
                           "score": predicted_score(c, bo, p), "event": _e.get("name") if (_e := by_ev.get(ent["k"])) else None,
                           "why": call_reasons(c, m["t1"], m["t2"], bo)}
    return {"v": 1, "calls": calls}


ROSTER_WORDS = ("", "play with a stand-in", "are missing their IGL", "play with a stand-in for their IGL")  # widgets ROSTER_TXT
MAX_REASONS = 4


def call_reasons(c, a, b, bo):
    """mkt-calls.json "why": up to MAX_REASONS short plain facts in each team's favour, [[for a], [for b]], strongest
    first, for the engine's Discord play post (engine/live_alerts.py message). Each one is a fact the page already shows
    for this call, never free text, never a price: the "What moves the number" evidence `fx` (model/publish.evidence:
    the opponent's roster, last-5 form, 30-day results against the rating's expectation, the head-to-head, strong maps
    in the pool, the Elo gap), the form evidence `ev` (days since the last series), the BO3 veto maps `v` / `vp` and
    the 90-day map records `mr` beside the veto. A side with nothing in its favour gets []. Growth: per mapped match, at
    most 8 strings of ~70 bytes (~600 bytes), bounded like the call itself by market_map's 14-day horizon."""
    x = c.get("fx")
    if not isinstance(x, list) or len(x) < 17:
        return [[], []]
    ev = c.get("ev") if isinstance(c.get("ev"), list) and len(c["ev"]) == 2 else [None, None]
    mr = c.get("mr") if isinstance(c.get("mr"), dict) else {}
    out = []
    for me, them, i in ((a, b, 0), (b, a, 1)):
        got = []
        rc = (x[16] % 4) if i == 0 else (x[16] // 4)            # the other team's roster code
        if rc:
            got.append(f"{them} {ROSTER_WORDS[rc]}")
        w5, l5, ow5, ol5 = (x[7], x[8], x[9], x[10]) if i == 0 else (x[9], x[10], x[7], x[8])
        if w5 >= 3 and w5 > ow5 and w5 + l5 >= 4:
            got.append(f"won {w5} of their last {w5 + l5} series ({them}: {ow5} of {ow5 + ol5})")
        w30, l30, exp = (x[1], x[2], x[3]) if i == 0 else (x[4], x[5], x[6])
        if w30 + l30 >= 3 and w30 * 10 - exp >= 10:
            got.append(f"{w30}-{l30} in the last 30 days, {(w30 * 10 - exp) / 10:.1f} more wins than their rating expected")
        hw, hl = (x[11], x[12]) if i == 0 else (x[12], x[11])
        if hw > hl:
            got.append(f"ahead {hw}-{hl} in the head-to-head over the past year")
        best = _best_map(c, i) if bo == 3 else None
        if best:
            who = best[2] or f"{them}'s map choice"
            got.append(f"favoured on {best[0]} ({best[1] * 100:.0f}%), {who}")
        rec = _map_record(c, mr.get(me), mr.get(them), {best[0]} if best else set()) if bo == 3 else None
        if rec:
            got.append(f"won {rec[1]} of {rec[2]} maps on {rec[0]} in the last 90 days ({them}: {rec[3]} of {rec[4]})")
        sa, sb, pool = (x[13], x[14], x[15]) if i == 0 else (x[14], x[13], x[15])
        if sa >= 2 and sa > sb and pool:
            got.append(f"strong on {sa} of the {pool} maps in the pool ({them}: {sb})")
        gap = x[0] if i == 0 else -x[0]
        if gap >= 25:
            got.append(f"rated {gap} Elo higher")
        rest = [r[1] if isinstance(r, list) and len(r) > 1 and isinstance(r[1], int) else None for r in ev]
        mine, theirs = (rest[0], rest[1]) if i == 0 else (rest[1], rest[0])
        if mine is not None and theirs is not None and theirs <= 1 and mine - theirs >= 2:
            got.append(f"more rest: last played {mine} days ago ({them}: {'today' if theirs == 0 else 'yesterday'})")
        if (w5, l5) == (ow5, ol5) and w5 >= 2 and w5 + l5 >= 4 and gap < 0:
            got.append(f"level on form with {them}: {w5}-{l5} in the last {w5 + l5} series each")
        out.append(got[:MAX_REASONS])
    return out


def _map_record(c, mine, theirs, skip):
    """The BO3 veto map (from `v`) where the team's 90-day map record (`mr`: {map: [win rate, maps]}) is best, at 3 maps
    or more and a win rate of 60% or more and above the opponent's there: (map, wins, maps, their wins, their maps),
    else None. A map in `skip` (already named) is left out."""
    if not isinstance(mine, dict):
        return None
    theirs = theirs if isinstance(theirs, dict) else {}
    played = [s[1:] if s[:1] == "D" else s[2:] for s in c.get("v") or [] if s[:1] == "D" or s[1:2] == "+"]
    best = None
    for mp in played:
        r, t = mine.get(mp), theirs.get(mp) or [0, 0]
        try:
            rate, n, trate, tn = float(r[0]), int(r[1]), float(t[0]), int(t[1])
        except (TypeError, ValueError, IndexError):
            continue
        if mp in skip or n < 3 or rate < .6 or (tn and trate >= rate):
            continue
        if best is None or (rate, n) > (best[1] / best[2], best[2]):
            best = (mp, round(rate * n), n, round(trate * tn), tn)
    return best


def _best_map(c, i):
    """The BO3 veto map where team i (0 = a) is most favoured, at 52% or more: (map, chance, "the likely decider" /
    "their map choice" / None for the opponent's), else None. The veto `v` and its map chances `vp` (team a) are the page's."""
    played = [s for s in c.get("v") or [] if s[:1] == "D" or s[1:2] == "+"]
    vp = c.get("vp") or []
    if len(played) != len(vp):
        return None
    mine = "AB"[i]
    best = None
    for s, q in zip(played, vp):
        p = q if i == 0 else 1 - q
        if p >= .52 and (best is None or p > best[1]):
            who = "the likely decider" if s[0] == "D" else "their map choice" if s[0] == mine else None
            best = (s[1:] if s[0] == "D" else s[2:], p, who)
    return best
