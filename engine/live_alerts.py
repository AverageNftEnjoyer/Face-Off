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
    """The published chance and range of each mapped match, from the site's own build (build_viewer.market_calls): the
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
    """The (match_key, side) pairs that already have their one play: every logged rule but results and notes."""
    return {(k, s) for k, s, r in raised or () if r != "result" and not str(r).startswith(UPGRADE)}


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
    return (f"{CIRCLE[word]} {WORD[word]}: {play['team']} at {_cents(b['net'])}. "
            f"Our estimate {_pct(b['estimate'])}% ({_pct(b['low'])}-{_pct(b['high'])}), "
            f"{b['points'] * 100:+.1f} points after costs (EV {b['ev'] * 100:+.1f}%), {tail}. "
            f"Worth paying up to {_cents(b['limit_now'])} at this moment (limits untested).{share} "
            f"{'Unproven' if word == 'green' else 'Not proven'}. Do your own research. 18+.\n"
            f"{snap['sit']['label']}. vs {play['opp']}. {when}\n"
            f"{q['spread'] * 100:.0f}¢ spread, ${q['ask_depth_usd']:,.0f} offered within 2¢\n"
            f"<{SITE}/#m-{snap['mid']}>")


def _event_name(slug):
    words = str(slug or "").replace("-", " ").split()
    return " ".join(w.upper() if w in ("iem", "pgl", "esl", "cct") else w.capitalize() for w in words)


def _score(x):
    return f"{x[0]}-{x[1]}" if x else None


def result_message(r, call):
    """The results post: who won, the map score (from Polymarket's map markets), Faceoff's published call and whether it
    hit, and each team's Polymarket price before the start. -> (text, hit) where hit is True, False or None (no call)."""
    w, l_ = r["winner"], r["loser"]
    score = _score(r["score"])
    head = f"{w} {score} {l_}" if score else f"{w} beat {l_}"
    pre = [f"{t} {_cents(r['close'][s])}" for t, s in ((r["a"], "a"), (r["b"], "b")) if r["close"][s] is not None]
    pm = f"Polymarket before the start: {', '.join(pre)}." if pre else "No Polymarket price before the start."
    hit = None
    if call and call.get("p") is not None and {call.get("a"), call.get("b")} == {w, l_}:
        pick = call["a"] if call["p"] >= .5 else call["b"]
        chance = call["p"] if pick == call["a"] else 1 - call["p"]
        hit = pick == w
        said = f"{pick} {call['score']}" if call.get("score") else pick
        exact = " Exact score." if hit and call.get("score") and call["score"] == score else ""
        line = f"Faceoff called {said} ({_pct(chance)}% to win).{exact}"
        mark = "✅ HIT" if hit else "❌ MISS"
    else:
        line, mark = "No Faceoff call on this match.", "⚪ RESULT"
    ev = (call or {}).get("event") or _event_name(r["event"])
    return (f"{mark} | {ev + ': ' if ev else ''}{head}\n{line}\n{pm}\n<{SITE}/#m-{r['mid']}>", hit)


def result_row(r, call, now):
    """The edge_alerts row of a results post (rule "result", side the winner): model_prob the call's chance for the
    winner, market_price the winner's price before the start (0.5 when either is unknown), gap the two's difference."""
    side = r["side"]
    p = None
    if call and call.get("p") is not None:
        p = call["p"] if call.get("a") == r["winner"] else 1 - call["p"]
    m = r["close"][side]
    p = .5 if p is None else min(max(p, 0.0), 1.0)
    m = .5 if m is None else min(max(m, 0.0), 1.0)
    return {"alert_at": now, "match_key": r["k"], "market_kind": "series", "side": side,
            "model_prob": p, "market_price": m, "gap": p - m, "rule": "result"}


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
