#!/usr/bin/env python3
"""
live_alerts.py -- rated plays posted to one Discord channel by webhook (Live Edge K; owner decision 2026-11-04;
docs/live-edge/g-market-tab.md, "Discord alerts"; docs/research/ev-program-2026-11-04.md).

Pure except `send` and `read_calls`: engine/live_engine.py reads the snapshots, the published calls and the log.
The rating is the snapshot's own (engine/live_ev.py, on the server), the same one the Market tab shows:
  * green posts, amber posts at +MIN_POINTS or more after costs (central estimate), red never;
  * the price must be worth an alert (live_ev.quality: not stale, spread at most MAX_SPREAD, at least MIN_DEPTH dollars
    offered within 2 cents); before the start, only within WINDOW_H of it (earlier prices are thin);
  * one play per match, market and side, ever (owner, 2026-11-09): the first post is the play; a later rating on the
    same side (another situation, amber then green, a flip back) never posts a second play. The one exception is a
    short "upgraded to green" note, once, when the play went out amber and the side now rates green (`upgrade_due`;
    logged in edge_alerts with rule "upgrade:<situation>", graded as a note on the play by ledger/plays_record.py).
    At most MAX_PER_HOUR an hour. FACEOFF_ALERT_RULES (default "green,amber"; "none" posts nothing).
  * the price in a post is the best ask of the side you would buy plus the taker fee the rating uses (the rating's
    `net`), with the ask and the fee shown apart; edge_alerts.market_price and the alert's ev_moments row record the
    same book (checks/engine_posts.py --db compares them with the stored books).
  * results posts (settled_result, below): as soon as Polymarket has settled the series market, held only while our
    own match data names the other winner; once our data is in, a post naming the other winner gets one correction
    (check_post, correction_message).
Growth: edge_alerts, one row per alert (a few a day at most). Nothing is stored per reader: the webhook only posts to the
channel. Stdlib only; the webhook URL is a secret and is never logged.
"""
import json
import os
import sys
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402,F401  (puts every code folder on sys.path)
import live_ev  # noqa: E402
import netsafe  # noqa: E402

HOSTS = {"discord.com"}
WEBHOOK_PREFIX = "https://discord.com/api/webhooks/"
SITE = "https://faceoffcs.com"
WINDOW_H = float(os.environ.get("FACEOFF_ALERT_WINDOW_H") or 3)
RULES = {x.strip().lower() for x in (os.environ.get("FACEOFF_ALERT_RULES") or "green,amber").split(",")}
MAX_PER_HOUR = 12
RESULTS = (os.environ.get("FACEOFF_ALERT_RESULTS") or "on").strip().lower() != "off"   # results posts
RESULTS_PER_HOUR = 30
CIRCLE = {"green": "\U0001F7E2", "amber": "\U0001F7E1"}
WORD = {"green": "Green", "amber": "Monitor"}   # the word readers see; the site says the same (template MK_WORD)


def read_calls(opener=None):
    """The published chance and range of each mapped match, from the site's own build (market_index.market_calls): the
    model's input to the pre-match estimate. -> {match_key: {"a", "b", "p", "lo", "hi"}}. Raises on failure; the caller
    keeps what it has, and a match with no call simply has no model input."""
    with (opener or netsafe.open)(f"{SITE}/mkt-calls.json", {"faceoffcs.com"},
                                  headers={"User-Agent": "FaceoffAlerts (https://faceoffcs.com, 1.0)"},
                                  timeout=15, max_bytes=1024 * 1024) as r:
        got = json.loads(r.read())
    return got["calls"] if got.get("v") == 1 and isinstance(got.get("calls"), dict) else {}


def plays(snap, now, bar=None):
    """The sides of one match's snapshot worth posting now: [{rule (the situation), side, team, opp, q, rate}]. bar: the
    amber +points bar in force (live_ev.bar(table)); None: live_ev.MIN_POINTS."""
    series = next((m for m in snap["markets"] if m["kind"] == "series"), None)
    sit = snap.get("sit") or {}
    if series is None or series["closed"] or snap["poll_failing"] or not sit.get("key"):
        return []
    if snap["state"] == "pre":
        start = datetime.fromisoformat(snap["start"].replace("Z", "+00:00"))
        if (start - now).total_seconds() > WINDOW_H * 3600:
            return []
    out = []
    for side, team, opp in (("a", snap["a"], snap["b"]), ("b", snap["b"], snap["a"])):
        q = series[side]
        b = q.get("rate")
        if not b or b["rating"] not in CIRCLE or b["rating"] not in RULES or not b.get("quality"):
            continue
        if b["rating"] == "amber" and (b["points"] is None or b["points"] < (live_ev.MIN_POINTS if bar is None else bar)):
            continue
        out.append({"rule": sit["key"], "side": side, "team": team, "opp": opp, "q": q, "rate": b})
    return out


UPGRADE = "upgrade"   # rule prefix of the "upgraded to green" note's edge_alerts row


def played(raised):
    """The (match_key, side) pairs that already have their one play: every logged rule but results, corrections and
    notes."""
    return {(k, s) for k, s, r in raised or () if r not in ("result", CORRECTION) and not str(r).startswith(UPGRADE)}


def upgrade_due(raised, pk, entry_rating, play):
    """True once: the side's play went out amber (as this process saw it posted) and the side now rates green."""
    return (entry_rating == "amber" and play["rate"]["rating"] == "green"
            and not any(k == pk[0] and s == pk[1] and str(r).startswith(UPGRADE) for k, s, r in raised or ()))


def upgrade_message(play, snap):
    """The short note: the same play, now rated green. Not a new play."""
    b = play["rate"]
    return (f"{CIRCLE['green']} Upgraded to green: {play['team']} (vs {play['opp']}), same play as posted earlier, "
            f"now at {_cents(b['net'])}, {b['points'] * 100:+.1f} points after costs. Unproven. Do your own research. 18+.\n"
            f"<{SITE}/#m-{snap['mid']}>")


def upgrade_row(play, snap, now):
    """The note's edge_alerts row (rule "upgrade:<situation>"): an annotation of the play, never a second play."""
    return dict(row(play, snap, now), rule=f"{UPGRADE}:{play['rule']}")


def _cents(x):
    return f"{x * 100:.1f}¢"


def _pct(x):
    return f"{x * 100:.1f}"


def message(play, snap, now):
    """Points and range first, EV second; the colour word and its circle only on green or amber."""
    q, b = play["q"], play["rate"]
    start = datetime.fromisoformat(snap["start"].replace("Z", "+00:00"))
    mins = int((start - now).total_seconds() // 60)
    when = "In play" if mins <= 0 else f"Starts in {mins // 60}h {mins % 60}m" if mins >= 60 else f"Starts in {mins}m"
    word = b["rating"]
    tail = "low end clears costs" if word == "green" else "range includes a loss"
    share = f" Stake guide {b['stake'] * 100:.1f}% of a bank." if b["stake"] else ""
    ask = q.get("best_ask")
    cost = f" (best ask {_cents(ask)} + {_cents(b['net'] - ask)} fee)" if ask is not None else ""
    return (f"{CIRCLE[word]} {WORD[word]}: {play['team']} at {_cents(b['net'])}{cost}. "
            f"Our estimate {_pct(b['estimate'])}% ({_pct(b['low'])}-{_pct(b['high'])}), "
            f"{b['points'] * 100:+.1f} points after costs (EV {b['ev'] * 100:+.1f}%), {tail}. "
            f"Worth paying up to {_cents(b['limit_now'])} at this moment (limits untested).{share} "
            f"{'Unproven' if word == 'green' else 'Not proven'}. Do your own research. 18+.\n"
            f"{snap['sit']['label']}. vs {play['opp']}. {when}\n"
            f"{q['spread'] * 100:.0f}¢ spread, ${q['ask_depth_usd']:,.0f} offered within 2¢\n"
            f"<{SITE}/#m-{snap['mid']}>")


def _event_name(slug):
    words = str(slug or "").replace("-", " ").split()
    return " ".join(w.upper() if w in ("iem", "pgl", "esl", "cct", "blast") else w.capitalize() for w in words)


def _score(x):
    return f"{x[0]}-{x[1]}" if x else None


# ---- results posts (owner, 2026-11-11, after the MOUZ vs G2 post read an in-play 99c bid as the result; 2026-11-13,
# after posts waited hours for our data) ----
# A result is posted once Polymarket has SETTLED the series market (Gamma: closed and resolved, the winning token,
# polymarket.settled_token), never from a live price. Our own match data (Neon `series` / `maps`, written by the
# refreshes' db/pgsync.py from Liquipedia) holds the post only when it is already in and names the other winner. Map
# scores come only from SETTLED map markets, else our data. Once our data is in, a post naming the other winner gets
# one correction. Re-checked each database cycle for up to RESULT_HOLD_H after the start.
RESULT_HOLD_H = 48
CORRECTION = "correction"     # rule of a correction post's edge_alerts row
WAIT, DISAGREE = "wait", "disagree"


def candidates(rows):
    """queries.results_candidates rows -> {match_key: {k, mid, event, bo, team_a, team_b, start, pm_market_id, token_a,
    token_b, maps: {n: {pm_market_id, token_a, token_b}}}}; a match without its series row is left out."""
    out, maps = {}, {}
    for r in rows or ():
        kind = r["market_kind"]
        if kind == "series":
            out[r["match_key"]] = {"k": r["match_key"], "mid": r["match_id"], "event": r["event_slug"],
                                   "bo": r["best_of"] or 3, "team_a": r["team_a"], "team_b": r["team_b"],
                                   "start": r["start"], "pm_market_id": r["pm_market_id"],
                                   "token_a": r["token_a"], "token_b": r["token_b"], "maps": {}}
        elif str(kind).startswith("map") and str(kind)[3:].isdigit():
            maps.setdefault(r["match_key"], {})[int(kind[3:])] = {"pm_market_id": r["pm_market_id"],
                                                                 "token_a": r["token_a"], "token_b": r["token_b"]}
    for k, c in out.items():
        c["maps"] = maps.get(k, {})
    return out


def our_result(row, team_a, team_b, bo):
    """Our match data (queries.our_series_result) as settled_result and check_post read it: {"winner", "score"}, score (winner's
    maps, loser's maps) from the map winners when they settle the series, else None. None when the winner is neither
    team (a name we cannot match: nothing is confirmed)."""
    if not row or row.get("winner") not in (team_a, team_b):
        return None
    w = row["winner"]
    l_ = team_b if w == team_a else team_a
    maps = row.get("maps") or []
    wm, lm = sum(1 for x in maps if x == w), sum(1 for x in maps if x == l_)
    need = (bo or 3) // 2 + 1
    return {"winner": w, "score": (wm, lm) if wm == need and lm < need and wm + lm == len(maps) else None}


def pm_score(bo, side, maps):
    """The series score Polymarket's settled map markets give, winner's maps first. side: the series winner ('a' / 'b');
    maps: {map number: 'a' / 'b' (settled), 'void' (resolved 50 / 50: not played) or None (not settled yet)} for the
    MAPPED map markets only. -> (state, score): ("ok", (w, l)); ("none", None) when the mapped markets cannot tell (none
    mapped, or a gap they do not cover); (WAIT, None) while a mapped map market is unsettled; (DISAGREE, None) when they
    contradict the series. A BO3 at 1-1 after maps 1 and 2 with no map-3 market is 2-1 (both maps settled and the series
    settled: the third was the winner's). Never from a price."""
    if any(v is None for v in maps.values()):
        return WAIT, None
    other = "b" if side == "a" else "a"
    need = bo // 2 + 1
    w = sum(1 for v in maps.values() if v == side)
    l_ = sum(1 for v in maps.values() if v == other)
    if l_ >= need or w > need:
        return DISAGREE, None
    if w == need:
        return "ok", (w, l_)
    if bo == 3 and maps.get(1) in ("a", "b") and maps.get(2) in ("a", "b") and maps[1] != maps[2] and 3 not in maps:
        return "ok", (2, 1)
    if bo == 1 and not maps:
        return "ok", (1, 0)
    return "none", None


def settled_score(bo, side, maps):
    """pm_score on the map markets settled so far, from map 1 up to the first one not settled (or not mapped): a later
    map market still open never holds the post, and a gap never yields a score. -> (winner's maps, loser's) or None."""
    known = {}
    for n in sorted(maps):
        if maps[n] is None or n != len(known) + 1:
            break
        known[n] = maps[n]
    state, ps = pm_score(bo, side, known)
    return ps if state == "ok" else None


def settled_result(c, gamma, ours):
    """The result to post, as soon as Polymarket has settled the series market (owner, 2026-11-13: posts had waited
    hours for our data). c: a candidate (queries.results_candidates: k, bo, team_a, team_b, the series market's
    pm_market_id / token_a / token_b, and maps {n: {pm_market_id, token_a, token_b}}); gamma: market_status rows by
    market id (settled markets only); ours: our match data {"winner", "score"} or None (not in yet).
    Our data already in and naming the other winner holds the post. The score: Polymarket's settled map markets
    (settled_score), else ours; when both give one and they differ, no score.
    -> {"ok": True, "side", "winner", "loser", "score", "checked": our data agrees} or {"ok": False, "state", "why"}."""
    g = gamma.get(str(c["pm_market_id"])) or {}
    tok = g.get("settled_token")
    if tok is None:
        return {"ok": False, "state": WAIT, "why": "Polymarket has not settled the series market"}
    side = "a" if tok == str(c["token_a"]) else "b" if tok == str(c["token_b"]) else None
    if side is None:
        return {"ok": False, "state": DISAGREE, "why": "the settled token is neither mapped side"}
    winner, loser = (c["team_a"], c["team_b"]) if side == "a" else (c["team_b"], c["team_a"])
    checked = bool(ours and ours.get("winner"))
    if checked and ours["winner"] != winner:
        return {"ok": False, "state": DISAGREE, "why": f"Polymarket settled {winner}, our data has {ours['winner']}"}
    maps = {}
    for n, mm in (c.get("maps") or {}).items():
        gm = gamma.get(str(mm["pm_market_id"])) or {}
        t = gm.get("settled_token")
        maps[int(n)] = ("void" if gm.get("void") else "a" if t == str(mm["token_a"]) else "b" if t == str(mm["token_b"])
                        else None)
    ps = settled_score(c.get("bo") or 3, side, maps)
    os_ = tuple(ours["score"]) if checked and ours.get("score") else None
    score = None if ps and os_ and ps != os_ else ps or os_
    return {"ok": True, "side": side, "winner": winner, "loser": loser, "score": score, "checked": checked}


def check_post(sides, ours, team_a, team_b):
    """A posted result against our match data once it is in. sides: the sides earlier results posts named.
    -> (state, side): ("wait", None) no data yet; ("ok", side) our data has the posted winner; (DISAGREE, our side)."""
    if not ours or ours.get("winner") not in (team_a, team_b):
        return WAIT, None
    side = "a" if ours["winner"] == team_a else "b"
    return ("ok" if side in sides else DISAGREE), side


# "Before the start" (the documented rule, docs/live-edge/g-market-tab.md): the real start is Polymarket's current
# gameStartTime (it clears the book there), else the mapped start. Each side's last book row the engine wrote before
# it (market_prices source 'book'), no older than PRE_MAX_AGE_S; each side's mid (bid + ask) / 2; the two mids sum to
# 1 within PRE_SUM_TOL, then normalised (a = mid_a / (mid_a + mid_b), b = 1 - a); and, when Polymarket's own chart has
# a point for side a in the same window, within PRE_CHART_TOL of it. Otherwise no price line at all.
PRE_MAX_AGE_S = 900
PRE_SUM_TOL = 0.02
PRE_CHART_TOL = 0.03


def pre_start_price(rows, start):
    """rows: {"a": {"book": (at, bid, ask) or None, "chart": (at, price) or None}, "b": {...}}, each the last before
    `start` (aware datetimes). -> ({"a", "b", "at"}, None) or (None, why)."""
    mids, ats = {}, []
    for s in ("a", "b"):
        bk = (rows.get(s) or {}).get("book")
        if not bk or bk[1] is None or bk[2] is None:
            return None, f"no two-sided book for side {s} before the start"
        at, bid, ask = bk
        if at >= start or (start - at).total_seconds() > PRE_MAX_AGE_S:
            return None, f"side {s}'s last book is not within {PRE_MAX_AGE_S // 60} min before the start"
        mids[s] = (bid + ask) / 2
        ats.append(at)
    total = mids["a"] + mids["b"]
    if abs(total - 1) > PRE_SUM_TOL:
        return None, f"the two mids sum to {total:.3f}"
    a = mids["a"] / total
    ch = (rows.get("a") or {}).get("chart")
    if ch and ch[0] < start and (start - ch[0]).total_seconds() <= PRE_MAX_AGE_S and abs(ch[1] - a) > PRE_CHART_TOL:
        return None, f"book mid {a:.3f} vs chart {ch[1]:.3f}"
    return {"a": round(a, 4), "b": round(1 - a, 4), "at": max(ats)}, None


def call_from_post(rows, c):
    """The call an earlier results post was logged with (edge_alerts rule "result": model_prob, the call's chance for
    the side it named; 0.5 meant no call), turned to team a, for a correction when the published calls no longer list
    the match. -> {"a", "b", "p"} (no predicted score) or None."""
    for side, prob, rule in rows or ():
        if rule == "result" and prob is not None and abs(prob - .5) > 1e-9:
            return {"a": c["team_a"], "b": c["team_b"], "p": prob if side == "a" else 1 - prob}
    return None


def _call_line(call, w, l_, score, known=True):
    """(line, mark, hit) for the published call against the confirmed result. known False: the engine cannot tell
    whether the page had a call (it restarted after the published calls dropped the match), so it says neither."""
    if not call and not known:
        return "Faceoff's call is on the match page.", "⚪ RESULT", None
    if call and call.get("p") is not None and {call.get("a"), call.get("b")} == {w, l_}:
        pick = call["a"] if call["p"] >= .5 else call["b"]
        chance = call["p"] if pick == call["a"] else 1 - call["p"]
        hit = pick == w
        said = f"{pick} {call['score']}" if call.get("score") else pick
        exact = " Exact score." if hit and score and call.get("score") == score else ""
        return f"Faceoff called {said} ({_pct(chance)}% to win).{exact}", "✅ HIT" if hit else "❌ MISS", hit
    return "No Faceoff call on this match.", "⚪ RESULT", None


def _price_line(r):
    c = r.get("close")
    if not c:
        return "No checked Polymarket price before the start."
    return (f"Polymarket before the start (mid, {c['at']:%H:%M} UTC): "
            f"{r['a']} {_cents(c['a'])}, {r['b']} {_cents(c['b'])}.")


def result_message(r, call):
    """The results post, sent once Polymarket has settled the series market (settled_result): who won, the map score
    (settled map markets, else our data), Faceoff's published call and whether it hit, and each team's Polymarket price
    before the start (pre_start_price; the line says so when the price fails its checks). -> (text, hit) where hit is
    True, False or None (no call). r: {k, mid, event, a, b, side, winner, loser, score, close, checked}."""
    w, l_ = r["winner"], r["loser"]
    score = _score(r["score"])
    head = f"{w} {score} {l_}" if score else f"{w} beat {l_}"
    line, mark, hit = _call_line(call, w, l_, score, r.get("call_known", True))
    ev = (call or {}).get("event") or _event_name(r["event"])
    src = ("Confirmed by Polymarket's settlement and our match data." if r.get("checked") else
           "From Polymarket's settlement; checked against our match data when it is in.")
    return (f"{mark} | {ev + ': ' if ev else ''}{head}\n{line}\n{_price_line(r)}\n{src}\n<{SITE}/#m-{r['mid']}>", hit)


def correction_message(r, call, posted_side):
    """The correction when our match data names the other winner than an earlier results post (posted_side: that
    post's side). Posted once."""
    w, l_ = r["winner"], r["loser"]
    score = _score(r["score"])
    said = r["a"] if posted_side == "a" else r["b"]
    line, _mark, hit = _call_line(call, w, l_, score, r.get("call_known", True))
    ev = (call or {}).get("event") or _event_name(r["event"])
    verdict = "" if hit is None else f" That call was a {'HIT' if hit else 'MISS'}."
    return (f"⚠️ CORRECTION | {ev + ': ' if ev else ''}{w} {score + ' ' if score else 'beat '}{l_}\n"
            f"Our earlier post on this match was wrong: it said {said} won. {w} won"
            f"{' ' + score if score else ''}, by our match data.\n"
            f"{line.replace(' Exact score.', '')}{verdict}\n{_price_line(r)}\n<{SITE}/#m-{r['mid']}>", hit)


def posted_results(raised, k):
    """The sides earlier results posts of match k named, and whether a correction already went out."""
    sides = {s for kk, s, r in raised or () if kk == k and r == "result"}
    fixed = any(kk == k and r == CORRECTION for kk, s, r in raised or ())
    return sides, fixed


def result_row(r, call, now, rule="result"):
    """The edge_alerts row of a results post (rule "result", side the winner; a correction: rule "correction"):
    model_prob the call's chance for the winner, market_price the winner's price before the start (0.5 when either is
    unknown), gap the two's difference."""
    side = r["side"]
    p = None
    if call and call.get("p") is not None:
        p = call["p"] if call.get("a") == r["winner"] else 1 - call["p"]
    m = (r.get("close") or {}).get(side)
    p = .5 if p is None else min(max(p, 0.0), 1.0)
    m = .5 if m is None else min(max(m, 0.0), 1.0)
    return {"alert_at": now, "match_key": r["k"], "market_kind": "series", "side": side,
            "model_prob": p, "market_price": m, "gap": p - m, "rule": rule}


def row(play, snap, now):
    """The edge_alerts row: the rule is the situation, model_prob our estimate, gap the points after costs."""
    b = play["rate"]
    return {"alert_at": now, "match_key": snap["match_key"], "market_kind": "series", "side": play["side"],
            "model_prob": b["estimate"], "market_price": b["net"], "gap": b["points"], "rule": play["rule"]}


def send(webhook, text, opener=None):
    """Post one message. -> True when Discord took it. An error names only its type: the URL is the secret.
    Mentions are off, so no text can ever ping the channel; ?wait=true makes Discord answer with the message."""
    if not webhook.startswith(WEBHOOK_PREFIX):
        print(f"{datetime.now(timezone.utc):%Y-%m-%dT%H:%M:%SZ} alert not sent (not a Discord webhook URL)", flush=True)
        return False
    body = json.dumps({"content": text, "allowed_mentions": {"parse": []}}).encode()
    try:
        with (opener or netsafe.open)(f"{webhook}?wait=true", HOSTS,
                                      headers={"Content-Type": "application/json",
                                               "User-Agent": "FaceoffAlerts (https://faceoffcs.com, 1.0)"},
                                      data=body, timeout=15, max_bytes=256 * 1024) as r:
            return bool(json.loads(r.read()).get("id"))
    except Exception as e:  # noqa: BLE001  (never fatal; never logged with its text)
        print(f"{datetime.now(timezone.utc):%Y-%m-%dT%H:%M:%SZ} alert not sent ({type(e).__name__})", flush=True)
        return False
