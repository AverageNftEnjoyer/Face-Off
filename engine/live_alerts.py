#!/usr/bin/env python3
"""
live_alerts.py -- positive-EV plays posted to one Discord channel by webhook (Live Edge K, owner
decision 2026-11-03; docs/live-edge/g-market-tab.md, "Discord alerts").

Pure except `send`: engine/live_engine.py reads the snapshots, the published calls and the log.
A play is the same thing the Market tab shows, on a series market with a real price behind it:
  * model  before the start, within WINDOW_H of it (earlier prices are thin): the published chance
           / the ask with its fee - 1 is at least MIN_EV, and the ask is below the model's likely range;
  * B      in play, the map-1 winner dipped in map 2 (live_state.case_for), with that rule's past
           return. Case A is off by default: every BO3 has a map-1 winner, so it would post on all
           of them (FACEOFF_ALERT_RULES=model,A,B turns it on).
Both need a published call for the match, spread at most MAX_SPREAD and at least MIN_DEPTH dollars
offered within 2 cents. One alert per match, team and rule, ever; at most MAX_PER_HOUR an hour.
Growth: edge_alerts, one row per alert (a few a day). Nothing is stored per reader: the webhook
only posts to the channel. Stdlib only; the webhook URL is a secret and is never logged.
"""
import json
import os
import sys
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402,F401  (puts every code folder on sys.path)
import netsafe  # noqa: E402

HOSTS = {"discord.com"}
WEBHOOK_PREFIX = "https://discord.com/api/webhooks/"
SITE = "https://faceoffcs.com"
MIN_EV = float(os.environ.get("FACEOFF_ALERT_MIN_EV") or 0.05)
WINDOW_H = float(os.environ.get("FACEOFF_ALERT_WINDOW_H") or 3)
MAX_SPREAD = float(os.environ.get("FACEOFF_ALERT_MAX_SPREAD") or 0.03)
MIN_DEPTH = float(os.environ.get("FACEOFF_ALERT_MIN_DEPTH") or 500)
RULES = set((os.environ.get("FACEOFF_ALERT_RULES") or "model,B").split(","))
MAX_PER_HOUR = 12
# what each case returned on past matches, after the fee, before the spread (as MK_CASES in the page)
PAST = {"A": (0.054, 718, "Won map 1"), "B": (0.077, 387, "Won map 1, dipped in map 2")}


def read_calls(opener=None):
    """The published chance and range of each mapped match, from the site's own build (build_viewer.market_calls).
    -> {match_key: {"a", "b", "p", "lo", "hi"}}. Raises on failure; the caller keeps what it has."""
    with (opener or netsafe.open)(f"{SITE}/mkt-calls.json", {"faceoffcs.com"},
                                  headers={"User-Agent": "FaceoffAlerts (https://faceoffcs.com, 1.0)"},
                                  timeout=15, max_bytes=1024 * 1024) as r:
        got = json.loads(r.read())
    return got["calls"] if got.get("v") == 1 and isinstance(got.get("calls"), dict) else {}


def _quality(q):
    """A price worth posting: live, not all but decided, and with money behind it."""
    return (not q["stale"] and q["ask_net"] is not None and 0.03 <= q["ask_net"] <= 0.97
            and q["spread"] is not None and q["spread"] <= MAX_SPREAD
            and q["ask_depth_usd"] is not None and q["ask_depth_usd"] >= MIN_DEPTH)


def plays(snap, call, now):
    """The plays one match's snapshot offers now: [{rule, side, team, opp, q, ev, prob, why}]."""
    series = next((m for m in snap["markets"] if m["kind"] == "series"), None)
    if series is None or series["closed"] or snap["poll_failing"] or call is None:
        return []
    if (call["a"], call["b"]) == (snap["a"], snap["b"]):
        pa, lo_a, lo_b = call["p"], call["lo"], 1 - call["hi"]
    elif (call["b"], call["a"]) == (snap["a"], snap["b"]):
        pa, lo_a, lo_b = 1 - call["p"], 1 - call["hi"], call["lo"]
    else:
        return []
    out = []
    sides = (("a", snap["a"], snap["b"], pa, lo_a), ("b", snap["b"], snap["a"], 1 - pa, lo_b))
    start = datetime.fromisoformat(snap["start"].replace("Z", "+00:00"))
    if "model" in RULES and snap["state"] == "pre" and (start - now).total_seconds() <= WINDOW_H * 3600:
        for side, team, opp, p, lo in sides:
            q = series[side]
            if _quality(q) and p / q["ask_net"] - 1 >= MIN_EV and q["ask_net"] < lo:
                out.append({"rule": "model", "side": side, "team": team, "opp": opp, "q": q, "prob": p,
                            "ev": p / q["ask_net"] - 1, "why": f"Model {p * 100:.1f}%, price below its range (from {lo * 100:.0f}%)"})
    case = snap.get("case")
    if case and case["rule"] in RULES and case["rule"] in PAST:
        for side, team, opp, p, _lo in sides:
            q = series[side]
            if team == case["team"] and _quality(q):
                ret, n, name = PAST[case["rule"]]
                out.append({"rule": case["rule"], "side": side, "team": team, "opp": opp, "q": q, "prob": p, "ev": ret,
                            "why": f"{name}: past return on {n} matches, not proven"})
    return out


def message(play, snap, now):
    q = play["q"]
    start = datetime.fromisoformat(snap["start"].replace("Z", "+00:00"))
    mins = int((start - now).total_seconds() // 60)
    when = "In play" if mins <= 0 else f"Starts in {mins // 60}h {mins % 60}m" if mins >= 60 else f"Starts in {mins}m"
    return (f"\U0001F7E2 {play['ev'] * 100:+.1f}% EV: {play['team']} at {q['ask_net'] * 100:.1f}¢\n"
            f"{play['why']}\n"
            f"vs {play['opp']}. {when}\n"
            f"{q['spread'] * 100:.0f}¢ spread, ${q['ask_depth_usd']:,.0f} offered within 2¢\n"
            f"<{SITE}/#m-{snap['mid']}>\n"
            "Not advice. Do your own research. 18+.")


def row(play, snap, now):
    """The edge_alerts row (the rule name says which kind; gap is the model's chance minus the price)."""
    q = play["q"]
    return {"alert_at": now, "match_key": snap["match_key"], "market_kind": "series", "side": play["side"],
            "model_prob": play["prob"], "market_price": q["ask_net"], "gap": play["prob"] - q["ask_net"],
            "rule": play["rule"]}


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
