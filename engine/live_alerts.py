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
    `net`); the post reads in plain words (owner, 2026-11-26: why, then a decision with its limit price, `message`;
    2026-11-27: the chance is the site's own number, `_chance_line`, and no start time or tag; 2026-11-29: a real
    description anyone can read, labelled "Live Call" / "Monitor" with a lightning bolt, `LABEL`);
    edge_alerts.market_price and the alert's ev_moments row record the
    same book (checks/engine_posts.py --db compares them with the stored books).
  * results posts (settled_result, below): as soon as Polymarket says the match is over (its sports feed's finished
    series score on the series market's event, or its settlement of the series market; never a price), held only
    while our own match data names the other winner; Polymarket's settlement, then our data once in, naming the other
    winner gets one correction (check_post, correction_message). Right after each, one graded post per play on that match (play_grades:
    HIT / MISS by the series winner, with when the call was made and how the maps went after it, `_what_happened`; rule
    "playresult", a later "playcorrection").
Growth: edge_alerts, one row per alert (a few a day at most). Nothing is stored per reader: the webhook only posts to the
channel. Stdlib only; the webhook URL is a secret and is never logged.
"""
import json
import os
import re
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
# The label Discord readers see (owner, 2026-11-29: a lightning bolt marks a live call, so a grade is never read as the
# pre-match model's call). Discord only: the Market tab keeps its own words (template MK_WORD: Green / Monitor).
LABEL = {"green": CIRCLE["green"] + "\u26A1 Live Call", "amber": CIRCLE["amber"] + "\u26A1 Monitor"}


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
    """The (match_key, side) pairs that already have their one play: every logged rule but results, corrections, play
    grades and notes."""
    return {(k, s) for k, s, r in raised or () if r not in NOT_PLAYS and not str(r).startswith(UPGRADE)}


def upgrade_due(raised, pk, entry_rating, play):
    """True once: the side's play went out amber (as this process saw it posted) and the side now rates green."""
    return (entry_rating == "amber" and play["rate"]["rating"] == "green"
            and not any(k == pk[0] and s == pk[1] and str(r).startswith(UPGRADE) for k, s, r in raised or ()))


def upgrade_message(play, snap, call=None, table=None):
    """The short note: the same play, now rated green. Not a new play. Plain words, like `message`: the in-play
    situation if any, the same chance sentence (_chance_line: the site's own number; the pre-match call is left to the
    play's own post), the new limit and the link. call: the match's raw published call (read_calls), or None;
    table: the engine's ev table (live_ev.load_table), or None."""
    b = play["rate"]
    lines = [f"{CIRCLE['green']}⚡ Now a Live Call · {play['team']} to beat {play['opp']} · {_cents(b['net'])}",
             "Same team as the Monitor posted earlier; at this price the edge is now big enough for a Live Call."]
    sit = _situation(snap)
    if sit:
        lines.append(f"{sit}.")
    lines.append(_chance_line(b, snap, call, play, table))
    lines.append(_decide("green", b.get("limit_now"), _gap_clause(b, snap, call, play["team"])))
    lines.append(f"<{SITE}/#m-{snap['mid']}>")
    return "\n".join(lines)


def upgrade_row(play, snap, now):
    """The note's edge_alerts row (rule "upgrade:<situation>"): an annotation of the play, never a second play."""
    return dict(row(play, snap, now), rule=f"{UPGRADE}:{play['rule']}")


def _cents(x):
    return f"{x * 100:.1f}¢"


REASON_MAX = 2      # facts from the published call in one post (market_index.call_reasons), strongest first
REASON_LEN = 120


def _share(x):
    """A chance as the Market tab writes it (template mkShare): one decimal, a trailing .0 dropped."""
    s = f"{x * 100:.1f}"
    return s[:-2] if s.endswith(".0") else s


def _page_pct(call, team):
    """The match page's own number for the team, as it renders it (template hoCourt: displayPercent([p, 1 - p]), two
    places, largest remainder, a tie to team a), from the published call (mkt-calls.json "p", the page's call for the
    match's format), or None without one."""
    try:
        pa = float(call["p"])
        i = 0 if call["a"] == team else 1 if call["b"] == team else None
    except (KeyError, TypeError, ValueError):
        return None
    if i is None or not 0 <= pa <= 1:
        return None
    raw = [pa * 10000, (1 - pa) * 10000]
    base = [int(x + 1e-9) for x in raw]
    order = sorted((0, 1), key=lambda j: (-(raw[j] - base[j]), j))
    for j in order[:10000 - sum(base)]:
        base[j] += 1
    return f"{base[i] / 100:.2f}"


SUFFIX = (" Esports", " eSports", " Gaming", " Esport", " Club")


def _short(name):
    """A team's name in a post's body: a trailing "Esports" / "Gaming" / "Club" dropped (Imperial Esports ->
    Imperial); the head line keeps the full name."""
    n = str(name or "")
    for x in SUFFIX:
        if n.endswith(x) and len(n) > len(x) + 1:
            return n[:-len(x)]
    return n


def _vs_price(chance, net):
    """"more than the 64.2¢ price suggests" when the chance is above the price, else "against a price of 64.2¢"."""
    return f"more than the {_cents(net)} price suggests" if chance > net else f"against a price of {_cents(net)}"


# What an in-play estimate rests on, by situation: engine/live_ev.py starts from the live price and shifts it by what
# past BO3s in the same situation did (ev_table.json "sits"); the pre-match model is not an input once the match is live.
SIT_EVENT = {"dog_won_m1": "the map 1 result", "after_m1": "the map 1 result", "decider": "the 1-1 score",
             "map1_dip": "the price drop in map 1", "map2": "the price drop in map 2",
             "decider_dip": "the price drop in the decider"}


def _sit_n(table, key):
    """How many past BO3s the table's situation was fitted on (ev_table.json sits[key].n), or None."""
    try:
        n = int(table["sits"][key]["n"])
        return n if n > 0 else None
    except (KeyError, TypeError, ValueError):
        return None


def _dog_fact(table, play, snap):
    """dog_won_m1 only, and only for the map 1 winner: what the table's case found in past matches (ev_table.json
    cases.dog_won_m1: n, won, avg_price, the data the situation's shift was fitted on), one sentence, or None."""
    sit = snap.get("sit") or {}
    case = sit.get("key")
    if case != "dog_won_m1" or sit.get("team") != play["team"]:
        return None
    try:
        c = table["cases"]["dog_won_m1"]
        n, won, avg = int(c["n"]), float(c["won"]), float(c["avg_price"])
    except (KeyError, TypeError, ValueError):
        return None
    if n <= 0 or not 0 < avg < won < 1:
        return None
    return (f"In {n} past BO3s, underdogs who won map 1 went on to take the series {won * 100:.0f}% of the time, "
            f"while the market had them at about {avg * 100:.0f}%.")


def _chance_line(b, snap, call, play, table=None):
    """The chance sentence, one "our" number for each thing (owner, 2026-11-27: the post said 26% while the match page
    said 41.93%). Before the start: the model's own chance, the number the match page shows (_page_pct), against the
    posted price (ask + fee, the rating's `net`). In play: the in-play estimate, the number the Market tab shows as
    "Our chance", with what it rests on when the situation line has not said it (_dog_fact, else the table's count of
    past BO3s in the situation). No call before the start: the estimate alone."""
    est, net = b["estimate"], b["net"]
    team = _short(play["team"])
    if snap.get("state") == "live":
        core = f"give {team} a {_share(est)}% chance to win from here, {_vs_price(est, net)}."
        n = None if _dog_fact(table, play, snap) else _sit_n(table, (snap.get("sit") or {}).get("key"))
        return f"Going by {n} past BO3s at this point, we {core}" if n else f"We {core}"
    model = _page_pct(call, play["team"])
    if model is None:
        return f"We give {team} a {_share(est)}% chance to win, {_vs_price(est, net)}."
    return f"Our model gives {team} a {model}% chance to win, {_vs_price(float(model) / 100, net)}."


def _pre_clause(b, snap, call, play):
    """In play only: the pre-match call, named as such, and why it differs from the in-play number, in one sentence
    (never 36% before and 70% now with nothing between them). None before the start or without a call."""
    model = _page_pct(call, play["team"]) if snap.get("state") == "live" else None
    if model is None:
        return None
    team = _short(play["team"])
    what = SIT_EVENT.get((snap.get("sit") or {}).get("key"), "the live score")
    if float(model) < 50 <= b["estimate"] * 100:
        return (f"Before the match our model had {team} at {model}%, so this call rests on {what}, "
                f"not on {team} being the better team.")
    return f"Before the match our model had {team} at {model}%; this number comes from {what} and the live price instead."


def _gap_clause(b, snap, call, team):
    """Before the start, when the estimate (which sets the limit) is half a point or more under the model's number:
    why, in one clause. The rating starts from the market's price and moves only part of the way to the model
    (engine/live_ev.py "pre")."""
    model = _page_pct(call, team) if snap.get("state") != "live" else None
    if model is None or float(model) - b["estimate"] * 100 < .5:
        return ""
    return f" We stop short of our {model}% because the market is often right."


def _decide(word, lim, why=""):
    """The most worth paying (`limit_now`, at this moment), worded apart for Live Call and Monitor."""
    if word == "green":
        return (f"Worth it up to {_cents(lim)}." if lim else "Worth it at this price.") + why
    return (f"One to watch, the edge is thin: worth it only up to {_cents(lim)}." if lim
            else "One to watch, the edge is thin.") + why


DIP = re.compile(r"down (\d+)¢ from (\d+)¢")
DIP_WHEN = {"map1_dip": "during map 1", "map2": "during map 2", "decider_dip": "in the decider"}


def _situation(snap):
    """The in-play situation in plain words, named for the team it is about (snap["sit"]["team"]), or None before the
    start. Built from the engine's own situation key and label (engine/live_state.case_for), never from free text."""
    sit = snap.get("sit") or {}
    case, label, t = sit.get("key"), sit.get("label") or "", sit.get("team")
    if case in (None, "pre"):
        return None
    if case == "decider":
        return "It is 1-1, going to the decider"
    if t and case == "dog_won_m1":
        return f"{_short(t)} won map 1 as the underdog"
    if t and case == "after_m1":
        return f"{_short(t)} won map 1"
    d = DIP.search(label)
    if t and d and case in DIP_WHEN:
        return f"{_short(t)}'s price fell {d.group(1)}¢ (from {d.group(2)}¢) {DIP_WHEN[case]}"
    return label.replace(" (unproven)", "") or None


ARE = ("ahead ", "favoured ", "strong ", "rated ", "level ")


def _sentence(x, team):
    """One published reason (market_index.call_reasons: a phrase with no subject) as a sentence about the team: "won 4
    of their last 5 series (NAVI: 3 of 5)" -> "NiP won 4 of their last 5 series (NAVI: 3 of 5)." A phrase that
    already starts with a name (the opponent's stand-in) is kept as it is."""
    if x[:1].isupper():
        s = x
    elif x[:1].isdigit() or x.startswith(ARE):
        s = f"{team} are {x}"
    elif x.startswith("more rest"):
        s = f"{team} have {x}"
    else:
        s = f"{team} {x}"
    return s if s.endswith(".") else s + "."


def _reasons(call, team):
    """Up to REASON_MAX short facts in the team's favour from the published call ("why", market_index.call_reasons,
    our own build, strongest first): kept only as plain short strings, never a link."""
    try:
        why = call["why"][0 if call["a"] == team else 1 if call["b"] == team else 2]
    except (KeyError, IndexError, TypeError):
        return []
    out = []
    for x in why if isinstance(why, list) else ():
        if isinstance(x, str) and x.isprintable() and 0 < len(x) <= REASON_LEN and "://" not in x and "<" not in x:
            out.append(x)
    return out[:REASON_MAX]


def message(play, snap, now, call=None, table=None):
    """The play in plain words anyone can read (owner, 2026-11-26; 2026-11-27: the site's own number; 2026-11-29: a
    real description, no stiff phrasing, the Live Call / Monitor label): the label, the team, its opponent and the
    price; then before the start the strongest reasons as sentences (up to REASON_MAX facts from the published call,
    plus the low end of the model's range when it is above the price), or in play the situation; the chance sentence
    (_chance_line); in play the pre-match call and why it differs (_pre_clause); the most worth paying (_decide, with
    _gap_clause before the start); the link. A line with nothing to say is left out. call: the match's raw published
    call (read_calls), or None; table: the engine's ev table (live_ev.load_table), or None. now: kept for the caller."""
    b = play["rate"]
    word = b["rating"]
    team = _short(play["team"])
    lines = [f"{LABEL[word]} · {play['team']} to beat {play['opp']} · {_cents(b['net'])}"]
    if snap.get("state") == "live":
        sit = _situation(snap)
        fact = _dog_fact(table, play, snap)
        if sit or fact:
            lines.append(" ".join(x for x in (f"{sit}." if sit else None, fact) if x))
    else:
        facts = [_sentence(x, team if i == 0 else "They") for i, x in enumerate(_reasons(call, play["team"]))]
        model = live_ev.call_for(call, play["team"], play["opp"]) if call else None
        if model and model["lo"] > b["net"]:
            facts.append(f"Even the low end of our model's range for {team} ({model['lo'] * 100:.0f}%) is above the price.")
        if facts:
            lines.append(" ".join(facts))
    lines.append(_chance_line(b, snap, call, play, table))
    pre = _pre_clause(b, snap, call, play)
    if pre:
        lines.append(pre)
    lines.append(_decide(word, b.get("limit_now"), _gap_clause(b, snap, call, play["team"])))
    lines.append(f"<{SITE}/#m-{snap['mid']}>")
    return "\n".join(lines)


def _event_name(slug):
    words = str(slug or "").replace("-", " ").split()
    return " ".join(w.upper() if w in ("iem", "pgl", "esl", "cct", "blast") else w.capitalize() for w in words)


def _score(x):
    return f"{x[0]}-{x[1]}" if x else None


# ---- results posts (owner, 2026-11-11, after the MOUZ vs G2 post read an in-play 99c bid as the result; 2026-11-13,
# after posts waited hours for our data; 2026-11-27, "results must show much quicker, faster after the call finishes") --
# A result is posted as soon as Polymarket itself says the match is over, never from a live price: either its sports
# feed marks the series market's event ended with a finished series score (polymarket.event_final; source "ended",
# 3 to 4 minutes after the last map, before the oracle's proposal and its 15-minute liveness), or it has SETTLED the
# series market (Gamma: closed and resolved, the winning token, polymarket.settled_token; source "settled", ~17 to 20
# minutes after the last map). The winner's token is read by index (score / outcome order), never by name. Our own
# match data (Neon `series` / `maps`, written by the refreshes' db/pgsync.py from Liquipedia) holds the post only when
# it is already in and names the other winner. Map scores come only from SETTLED map markets, else the feed's score,
# else our data. A post is then checked: against Polymarket's settlement while our data is not in, and against our data
# once it is; the first source naming the other winner gets one correction. Re-checked each database cycle (woken by
# the engine's results watch the moment a match ends) for up to RESULT_HOLD_H after the start.
RESULT_HOLD_H = 48
ENDED, SETTLED = "ended", "settled"   # the source a result was read from (settled_result)
CORRECTION = "correction"     # rule of a correction post's edge_alerts row
PLAY_RESULT = "playresult"    # rule of a play's graded note (play_grades; owner 2026-11-26)
PLAY_CORRECTION = "playcorrection"   # rule of a play grade's one correction, after the match's correction
NOT_PLAYS = {"result", CORRECTION, PLAY_RESULT, PLAY_CORRECTION}   # logged rows that are never a play (played)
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
    """Our match data (queries.our_series_result) as settled_result and check_post read it: {"winner", "score", "maps"},
    score (winner's maps, loser's maps) from the map winners when they settle the series, else None; maps the
    map-by-map detail [{"winner", "name", "rounds"}] in play order when the score is set, else None. None when the
    winner is neither team (a name we cannot match: nothing is confirmed)."""
    if not row or row.get("winner") not in (team_a, team_b):
        return None
    w = row["winner"]
    l_ = team_b if w == team_a else team_a
    maps = row.get("maps") or []
    wm, lm = sum(1 for x in maps if x == w), sum(1 for x in maps if x == l_)
    need = (bo or 3) // 2 + 1
    score = (wm, lm) if wm == need and lm < need and wm + lm == len(maps) else None
    rows = row.get("map_rows") or []
    detail = None
    if score and len(rows) == len(maps) and [m.get("winner") for m in rows] == list(maps):
        detail = [{"winner": m["winner"], "name": m.get("name"), "rounds": tuple(m["rounds"]) if m.get("rounds") else None}
                  for m in rows]
    return {"winner": w, "score": score, "maps": detail}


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


def feed_winner(g, bo):
    """The series winner's token by Polymarket's sports feed (polymarket.event_final), read from the SERIES market's
    status row g only (its kind "moneyline"; a map market's row carries the same event but its tokens are the map's).
    -> (token, (winner's maps, loser's maps)) or (None, None) when the feed has no finished series, the row is not the
    series market's, or the feed's best-of is not the match's. Never a price."""
    fin = (g or {}).get("final")
    won = (g or {}).get("tokens") or []
    if not fin or g.get("kind") != "moneyline" or len(won) != 2 or len(fin) != 3:
        return None, None
    x, y, fbo = fin
    if bo and fbo != bo:
        return None, None
    return str(won[0] if x > y else won[1]), (max(x, y), min(x, y))


def settled_result(c, gamma, ours):
    """The result to post, as soon as Polymarket says the match is over (owner, 2026-11-13: posts had waited hours for
    our data; 2026-11-27: faster after the match). c: a candidate (queries.results_candidates: k, bo, team_a, team_b,
    the series market's pm_market_id / token_a / token_b, and maps {n: {pm_market_id, token_a, token_b}}); gamma:
    market_status rows by market id (settled markets, and the open ones the results pass also read: an unsettled
    market has no settled_token); ours: our match data {"winner", "score"} or None (not in yet).
    The winner: Polymarket's settlement of the series market (source SETTLED), else its sports feed's finished series
    on the series market's event (feed_winner; source ENDED; held while a settled map market contradicts it). Our data
    already in and naming the other winner holds the post. The score: Polymarket's settled map markets
    (settled_score), the feed's series score, ours; when two of them differ, no score.
    -> {"ok": True, "side", "winner", "loser", "score", "checked": our data agrees, "source"} or
    {"ok": False, "state", "why"}."""
    g = gamma.get(str(c["pm_market_id"])) or {}
    bo = c.get("bo") or 3
    tok, source = g.get("settled_token"), SETTLED
    ftok, fscore = feed_winner(g, bo)
    if tok is None:
        tok, source = ftok, ENDED
    if tok is None:
        return {"ok": False, "state": WAIT, "why": "Polymarket has neither ended nor settled the series"}
    side = "a" if tok == str(c["token_a"]) else "b" if tok == str(c["token_b"]) else None
    if side is None:
        return {"ok": False, "state": DISAGREE, "why": f"the {source} token is neither mapped side"}
    winner, loser = (c["team_a"], c["team_b"]) if side == "a" else (c["team_b"], c["team_a"])
    checked = bool(ours and ours.get("winner"))
    if checked and ours["winner"] != winner:
        return {"ok": False, "state": DISAGREE, "why": f"Polymarket {source} {winner}, our data has {ours['winner']}"}
    maps = {}
    for n, mm in (c.get("maps") or {}).items():
        gm = gamma.get(str(mm["pm_market_id"])) or {}
        t = gm.get("settled_token")
        maps[int(n)] = ("void" if gm.get("void") else "a" if t == str(mm["token_a"]) else "b" if t == str(mm["token_b"])
                        else None)
    if source == ENDED:
        known = {}
        for n in sorted(maps):
            if maps[n] is None or n != len(known) + 1:
                break
            known[n] = maps[n]
        if pm_score(bo, side, known)[0] == DISAGREE:
            return {"ok": False, "state": WAIT, "why": "Polymarket's settled map markets contradict its feed"}
    ps = settled_score(bo, side, maps)
    fs = fscore if fscore and ftok == tok else None
    os_ = tuple(ours["score"]) if checked and ours.get("score") else None
    got = [s for s in (ps, fs, os_) if s]
    score = got[0] if got and all(s == got[0] for s in got) else None
    return {"ok": True, "side": side, "winner": winner, "loser": loser, "score": score, "checked": checked,
            "source": source, "maps": map_detail(c, side, maps, score, ours if checked else None)}


def map_detail(c, side, maps, score, ours):
    """Who won each map, in play order, for the play grades: our data's maps (names and rounds) when their score is
    the result's, else Polymarket's settled map markets from map 1 up (a BO3 at 1-1 with no map-3 market: map 3 was
    the series winner's), numbers only. Only when the winners add up to the result's score; never from a price.
    -> [{"winner", "name", "rounds"}] or None."""
    if not score:
        return None
    if ours and ours.get("maps") and tuple(ours.get("score") or ()) == tuple(score):
        return ours["maps"]
    team = {"a": c["team_a"], "b": c["team_b"]}
    seq = []
    for n in sorted(maps):
        if maps[n] not in ("a", "b") or n != len(seq) + 1:
            break
        seq.append(maps[n])
    if (c.get("bo") or 3) == 3 and len(seq) == 2 and seq[0] != seq[1] and 3 not in maps and tuple(score) == (2, 1):
        seq.append(side)
    if (seq.count(side), len(seq) - seq.count(side)) != tuple(score):
        return None
    return [{"winner": team[x], "name": None, "rounds": None} for x in seq]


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
    """(line, mark, hit) for the published call against the confirmed result: one short line ("Called X 2-0 (65%)",
    " · exact score" on an exact hit). known False: the engine cannot tell whether the page had a call (it restarted
    after the published calls dropped the match), so it says neither."""
    if not call and not known:
        return "Our call is on the match page.", "⚪ RESULT", None
    if call and call.get("p") is not None and {call.get("a"), call.get("b")} == {w, l_}:
        pick = call["a"] if call["p"] >= .5 else call["b"]
        chance = call["p"] if pick == call["a"] else 1 - call["p"]
        hit = pick == w
        said = f"{pick} {call['score']}" if call.get("score") else pick
        exact = " · exact score" if hit and score and call.get("score") == score else ""
        # "Official call": the site's pre-match model call, told apart from the ⚡ Live Call / Monitor plays
        return f"🎯 Official call: {said} ({chance * 100:.0f}%){exact}", "✅ HIT" if hit else "❌ MISS", hit
    return "No call on this match.", "⚪ RESULT", None


def _price_line(r):
    """Each team's Polymarket price before the start (pre_start_price), the two prices only (owner, 2026-11-26); no
    line at all when the price failed its checks."""
    c = r.get("close")
    return f"{r['a']} {_cents(c['a'])}, {r['b']} {_cents(c['b'])}\n" if c else ""


def result_message(r, call):
    """The results post, sent once Polymarket says the match is over (settled_result): who won, the map score
    (settled map markets, else Polymarket's feed, else our data), Faceoff's published call and whether it hit, and each team's Polymarket price
    before the start (pre_start_price; left out when the price fails its checks). -> (text, hit) where hit is True,
    False or None (no call). r: {k, mid, event, a, b, side, winner, loser, score, close, checked}."""
    w, l_ = r["winner"], r["loser"]
    score = _score(r["score"])
    head = f"{w} {score} {l_}" if score else f"{w} beat {l_}"
    line, mark, hit = _call_line(call, w, l_, score, r.get("call_known", True))
    ev = (call or {}).get("event") or _event_name(r["event"])
    return f"{mark} | {ev + ': ' if ev else ''}{head}\n{line}\n{_price_line(r)}<{SITE}/#m-{r['mid']}>", hit


def correction_message(r, call, posted_side):
    """The correction when our match data names the other winner than an earlier results post (posted_side: that
    post's side). Posted once."""
    w, l_ = r["winner"], r["loser"]
    score = _score(r["score"])
    said = r["a"] if posted_side == "a" else r["b"]
    line, _mark, hit = _call_line(call, w, l_, score, r.get("call_known", True))
    ev = (call or {}).get("event") or _event_name(r["event"])
    verdict = "" if hit is None else f" · {'HIT' if hit else 'MISS'}"
    return (f"⚠️ CORRECTION | {ev + ': ' if ev else ''}{w} {score + ' ' if score else 'beat '}{l_}\n"
            f"Our earlier post was wrong: it said {said} won. {w} won{' ' + score if score else ''}.\n"
            f"{line.replace(' · exact score', '')}{verdict}\n{_price_line(r)}<{SITE}/#m-{r['mid']}>", hit)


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


# ---- play grades (owner, 2026-11-26: "I need to know if these hit or not by sending another discord notification") ----
# Right after a match's results post (or its correction), each Green / Monitor play on that match gets one short graded
# post of its own: HIT when the side it named won the series (the plays are series-market plays; plays() never posts a
# map market), MISS otherwise, graded by the same winner the results post names. No call text. Logged in edge_alerts
# first with rule PLAY_RESULT (side the play's side, model_prob the play's estimate, market_price the price it was
# posted at, gap won (1 / 0) minus that price), so it posts once ever and is never read as a play (NOT_PLAYS). When the
# match's result is corrected later, a grade posted the other way gets one PLAY_CORRECTION (same columns, the new
# grade). Growth: one or two rows per play (a few a day).


def match_plays(rows):
    """The match's plays among its edge_alerts rows (market_queries.play_posts, oldest first): the first series-market
    row per side whose rule is a situation (not a result, a grade or an upgrade note), as ledger/plays_record.grade
    groups them. -> {side: {"side", "price", "estimate", "rating" (green / amber / None), "sit"}}."""
    out = {}
    for a in rows or ():
        if a["market_kind"] != "series" or a["rule"] in NOT_PLAYS or str(a["rule"]).startswith(UPGRADE):
            continue
        out.setdefault(a["side"], {"side": a["side"], "price": float(a["market_price"]),
                                   "estimate": float(a["model_prob"]), "rating": a.get("rating"), "sit": a["rule"]})
    return out


def _graded_won(a):
    """What a logged grade said: gap is won (1 / 0) minus the price."""
    return float(a["gap"]) + float(a["market_price"]) > .5


def play_grades(rows, win_side):
    """The grades still to post for one match. rows: its edge_alerts rows (market_queries.play_posts); win_side: the
    series winner ('a' / 'b') the results post (or its correction) names. -> [(play, rule, hit)]: PLAY_RESULT for a
    play not graded yet; PLAY_CORRECTION, once, for a play whose grade named the other result."""
    graded, fixed = {}, set()
    for a in rows or ():
        if a["rule"] == PLAY_RESULT:
            graded.setdefault(a["side"], _graded_won(a))
        elif a["rule"] == PLAY_CORRECTION:
            fixed.add(a["side"])
    out = []
    for side, p in sorted(match_plays(rows).items()):
        hit = side == win_side
        if side not in graded:
            out.append((p, PLAY_RESULT, hit))
        elif side not in fixed and graded[side] != hit:
            out.append((p, PLAY_CORRECTION, hit))
    return out


def _play_head(p, r):
    """The play as posted: its label (Live Call / Monitor, with the lightning bolt), team, price and opponent."""
    team, opp = (r["a"], r["b"]) if p["side"] == "a" else (r["b"], r["a"])
    return f"{LABEL.get(p['rating'], chr(0x26A1) + ' Play')}: {team} at {_cents(p['price'])} vs {opp}"


def _map_bit(m):
    """A map's name and rounds as " (Ancient 13-9)", winner's first, as far as our data has them, else ""."""
    name, rounds = m.get("name"), m.get("rounds")
    if name and rounds:
        return f" ({name} {rounds[0]}-{rounds[1]})"
    return f" ({name})" if name else ""


def _underdog(r):
    """The team Polymarket priced under 50¢ before the start (pre_start_price), or None."""
    c = r.get("close") or {}
    if c.get("a") is not None and c["a"] < .5:
        return r["a"]
    if c.get("b") is not None and c["b"] < .5:
        return r["b"]
    return None


def _called(p, r):
    """When the play was posted, in plain words, from its logged situation (edge_alerts.rule) and the map winners:
    -> (sentence, maps it already names). Never more than the data says."""
    case, maps = p.get("sit"), r.get("maps") or []
    if case == "pre":
        return "Called before the start.", 0
    if case in ("dog_won_m1", "after_m1"):
        dog = " as the underdog" if case == "dog_won_m1" else ""
        if maps:
            return f"Called after {_short(maps[0]['winner'])} won map 1{_map_bit(maps[0])}{dog}.", 1
        if case == "dog_won_m1":
            t = _underdog(r)
            return (f"Called after {_short(t)} won map 1 as the underdog." if t
                    else "Called after the underdog won map 1."), 0
        return "Called just after map 1.", 0
    return {"decider": "Called at 1-1, before the decider.",
            "map1_dip": "Called during map 1, after a price drop.",
            "map2": "Called during map 2, after a price drop.",
            "decider_dip": "Called in the decider, after a price drop."}.get(case, "Called in play."), 0


def _story(maps, skip, winner):
    """The maps after the ones the call's sentence names, by who took them: "PARIVISION then took map 2 (Mirage 13-7)
    and map 3 (Nuke 13-11)." / "Imperial closed it out on map 2." -> a sentence, or "" when the maps are not known."""
    rest = list(enumerate(maps or [], 1))[skip:]
    groups = []
    for n, m in rest:
        if groups and groups[-1][0] == m["winner"]:
            groups[-1][1].append((n, m))
        else:
            groups.append((m["winner"], [(n, m)]))
    parts = []
    for gi, (w, items) in enumerate(groups):
        if len(items) > 1 and not any(_map_bit(m) for _n, m in items):
            said = f"maps {', '.join(str(n) for n, _m in items[:-1])} and {items[-1][0]}"
        else:
            said = " and ".join(f"map {n}{_map_bit(m)}" for n, m in items)
        if gi == len(groups) - 1 and w == winner and len(items) == 1 and (skip or gi):
            verb = f"closed it out on {said}"
        else:
            verb = f"{'then ' if skip and gi == 0 else ''}took {said}"
        parts.append(f"{_short(w)} {verb}")
    return ", then ".join(parts) + "." if parts else ""


def _what_happened(p, r):
    """The grade's description line: when the call was made, then how the maps went from there (owner, 2026-11-29:
    what happened and why the call did or did not come through, from the data only)."""
    called, skip = _called(p, r)
    story = _story(r.get("maps"), skip, r["winner"])
    return f"{called} {story}" if story else called


def play_result_message(p, r, hit):
    """The graded post of one play: HIT / MISS, the play as posted (label, team, price, opponent), who won and the
    score, then what happened (_what_happened: the situation the call was made in and the maps after it).
    r: the results post's {mid, a, b, winner, score, close, maps}."""
    score = _score(r["score"])
    return (f"{'✅ HIT' if hit else '❌ MISS'} | {_play_head(p, r)}\n"
            f"{r['winner']} won{' ' + score if score else ''}.\n"
            f"{_what_happened(p, r)}\n<{SITE}/#m-{r['mid']}>")


def play_correction_message(p, r, hit):
    """The one correction of a play's grade, after the match's results post was corrected."""
    score = _score(r["score"])
    return (f"⚠️ CORRECTION | {_play_head(p, r)}\n"
            f"Now a {'HIT' if hit else 'MISS'}: {r['winner']} won{' ' + score if score else ''} "
            f"(our earlier post had it a {'MISS' if hit else 'HIT'}).\n"
            f"{_what_happened(p, r)}\n<{SITE}/#m-{r['mid']}>")


def play_result_row(p, r, hit, now, rule=PLAY_RESULT):
    """The edge_alerts row of a play's grade (rule PLAY_RESULT, or PLAY_CORRECTION): see the block comment above."""
    price = min(max(p["price"], 0.0), 1.0)
    return {"alert_at": now, "match_key": r["k"], "market_kind": "series", "side": p["side"],
            "model_prob": min(max(p["estimate"], 0.0), 1.0), "market_price": price,
            "gap": (1.0 if hit else 0.0) - price, "rule": rule}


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
