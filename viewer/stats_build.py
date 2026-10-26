#!/usr/bin/env python3
"""
stats_build.py -- the bundle's `data.stats` section: records, streaks, map and
side stats, Elo history, lineup eras, player team histories, global map meta,
and Elo ranking movement.

Pure and deterministic: no I/O, no model math, only counting. build_viewer's
build_data() loads the inputs and calls build(); the contract (shape and
meaning of every field) is in docs/site/bundle-schema.md ("data.stats").

Sources, one per number (so no series is counted twice):
  * series / map counts, records, streaks, map n/w/last, player results:
    data/matches.json (every S/A series since 2023, `all_matches`)
  * round and side data (rn, rd, ct, t, global map meta): the parsed events'
    per-map scores (build_data's `events`; 2026 tournaments only)
  * lineups: data/lineups.json `lineups` ({"date|team_a|team_b": {a, b}})
  * Elo history: build_data's per-series trace ({team: [[date, elo, ...]]})
  * ranking activity: the rated trace points plus every lower-tier series date
    (data/matches_lower.json, `lower_by_team`; events.rank_active)

PLAYER KEY: the lowercased player handle. DATA.players is keyed by
`id.lower()` and data/lineups.json already stores lowercase handles, so the
two meet without a mapping table (a handle missing from DATA.players still
gets a key; the page shows the key as its name).
"""
from bisect import bisect_left
from collections import Counter, defaultdict
from datetime import date, timedelta

import events as E

STATS_VERSION = 1
WINDOW_DAYS = 180       # maps, best streak, global map meta
REC_DAYS = 90           # d90 / maps90 records
ELO_DAYS = 365          # Elo history span
ELO_STEP = 7            # at most one Elo point per this many days
RANK_BACK = 30          # rank movement compares with this many days ago
RANK_ACTIVE_DAYS = E.RANK_DAYS   # ranked only with a series of any tier this recent (events.rank_active)
PLAYER_DAYS = 365       # a player outside DATA.players needs a lineup this recent
MAX_ERAS = 6
MAX_MATES = 5
CLOSE_ROUNDS = 3        # a map decided by <= this many rounds is "close"
N_RECENT = 12           # teams[t].recent: newest series in the window
TOP_N = 10              # teams[t].top10w counts weekly samples ranked <= this


def _d(s):
    return date.fromisoformat(s)


def _share(num, den, nd=4):
    return round(num / den, nd) if den else None


# ------------------------------------------------------------------ teams
def _team_series(all_matches):
    """team -> [(date, won, maps[(map, won)], event, opponent, best_of)] in date order."""
    out = defaultdict(list)
    for m in sorted(all_matches, key=lambda m: m["date"]):
        a, b, w = m["team_a"], m["team_b"], m.get("winner")
        if w not in (a, b):
            continue
        for t in (a, b):
            maps = [(mp["map"], mp["winner"] == t) for mp in m.get("maps") or []
                    if mp.get("map") and mp.get("winner") in (a, b)]
            out[t].append((m["date"], w == t, maps, m.get("event"), b if t == a else a, m.get("best_of")))
    return out


def _streaks(results):
    """(current [W|L, n] or None, longest win streak) of a list of bools."""
    best = run = 0
    for won in results:
        run = run + 1 if won else 0
        best = max(best, run)
    if not results:
        return None, best
    last, n = results[-1], 0
    for won in reversed(results):
        if won != last:
            break
        n += 1
    return ["W" if last else "L", n], best


def map_sides(mp, as_t1):
    """One parsed event map from one team's point of view ->
    (rounds for, rounds against, ct [won, played], t [won, played]) or None
    when the map has no round scores. Sides are regulation only (overtime is
    separate in the parse). side1 = rounds t1 won on each side; while t1 is CT
    the other team is T, so t1's CT rounds played = side1.ct + side2.t and its
    T rounds played = side1.t + side2.ct. ct / t are None without side data."""
    if mp.get("s1") is None or mp.get("s2") is None:
        return None
    s_me, s_op = (mp["s1"], mp["s2"]) if as_t1 else (mp["s2"], mp["s1"])
    me, op = (mp.get("side1") or {}, mp.get("side2") or {}) if as_t1 else (mp.get("side2") or {}, mp.get("side1") or {})
    ct_w, t_w = me.get("ct", 0), me.get("t", 0)
    op_ct, op_t = op.get("ct", 0), op.get("t", 0)
    if ct_w + t_w + op_ct + op_t <= 0:
        return s_me, s_op, None, None
    return s_me, s_op, [ct_w, ct_w + op_t], [t_w, t_w + op_ct]


def _event_maps(events, since):
    """[(day, t1, t2, map)] of finished event maps dated >= since with round scores."""
    out = []
    for e in events:
        for m in e.get("matches") or []:
            if not (m.get("finished") and m.get("t1") and m.get("t2") and m.get("day")):
                continue
            if m["day"] < since:
                continue
            for mp in m.get("maps") or []:
                if mp.get("map") and mp.get("s1") is not None and mp.get("s2") is not None:
                    out.append((m["day"], m["t1"], m["t2"], mp))
    out.sort(key=lambda r: (r[0], r[1], r[2], r[3]["map"]))
    return out


def _elo_history(trace, as_of):
    """[[date, elo]]: the last point of each ELO_STEP-day bucket counted back
    from as_of, over the last ELO_DAYS days, oldest first."""
    since = (as_of - timedelta(days=ELO_DAYS)).isoformat()
    buckets = {}
    for p in trace:
        if p[0] < since:
            continue
        buckets[(as_of - _d(p[0])).days // ELO_STEP] = [p[0], round(p[1])]
    return [buckets[k] for k in sorted(buckets, reverse=True)]


def _eras(rows):
    """rows: [(date, five tuple, won)] of one team, date order -> lineup eras,
    newest first. A series where exactly one player differs and the next
    series is back to the era's five is a stand-in: it stays in the era."""
    eras = []
    for i, (d, five, won) in enumerate(rows):
        s = frozenset(five)
        cur = eras[-1] if eras else None
        if cur and s != cur["set"] and len(s - cur["set"]) == 1 and i + 1 < len(rows) \
                and frozenset(rows[i + 1][1]) == cur["set"]:
            s = cur["set"]           # one-series stand-in
        if cur and s == cur["set"]:
            cur["to"], cur["n"], cur["w"] = d, cur["n"] + 1, cur["w"] + int(won)
        else:
            eras.append({"set": s, "from": d, "to": d, "n": 1, "w": int(won)})
    return [{"p": sorted(e["set"]), "from": e["from"], "to": e["to"], "n": e["n"], "w": e["w"]}
            for e in reversed(eras)][:MAX_ERAS]


def _lineup_rows(all_matches, lineups):
    """[(match, side, team, five, won)] for every series with a lineup, date order."""
    out = []
    for m in sorted(all_matches, key=lambda m: m["date"]):
        rec = lineups.get(f"{m['date']}|{m['team_a']}|{m['team_b']}") or {}
        if m.get("winner") not in (m["team_a"], m["team_b"]):
            continue
        for side, t in (("a", m["team_a"]), ("b", m["team_b"])):
            five = rec.get(side)
            if five:
                out.append((m, side, t, tuple(str(p).lower() for p in five), m["winner"] == t))
    return out


def _elo_before(trace, day):
    """Elo from a date-ordered trace before any series on `day` (None without history)."""
    i = bisect_left(trace, day, key=lambda p: p[0])
    return round(trace[i - 1][1]) if i else None


def _rank_samples(teams, trace, as_of):
    """{team: [(sample date, rank)]}: Elo rank among `teams` at every ELO_STEP-day
    sample back from as_of over ELO_DAYS (a sample day D ranks the Elo before D;
    teams without history by then are unranked). Ties break by name."""
    out = defaultdict(list)
    k = 0
    while k * ELO_STEP <= ELO_DAYS - 1:
        day = (as_of - timedelta(days=k * ELO_STEP)).isoformat()
        elo = {t: e for t in teams if (e := _elo_before(trace.get(t, []), day)) is not None}
        for i, t in enumerate(sorted(elo, key=lambda t: (-elo[t], t))):
            out[t].append((day, i + 1))
        k += 1
    return out


def _team_stats(t, series, emaps, trace, era_rows, as_of, all_trace, ranks):
    since_w = (as_of - timedelta(days=WINDOW_DAYS)).isoformat()
    since_r = (as_of - timedelta(days=REC_DAYS)).isoformat()
    res = [r[1] for r in series]
    streak, _ = _streaks(res)
    win = [r for r in series if r[0] >= since_w]
    _, best = _streaks([r[1] for r in win])
    d90 = [r[1] for r in series if r[0] >= since_r]
    m90 = [mw for r in series if r[0] >= since_r for _, mw in r[2]]
    sl = {"20": 0, "21": 0, "12": 0, "02": 0}
    recent = []
    for d, _, ms, ev, opp, bo in win:
        own = sum(1 for _, mw in ms if mw)
        if bo == 3 and f"{own}{len(ms) - own}" in sl:
            sl[f"{own}{len(ms) - own}"] += 1
        recent.append([d, opp, own, len(ms) - own, _elo_before(all_trace.get(opp, []), d), ev, bo])
    recent = recent[::-1][:N_RECENT]
    maps, hand = {}, defaultdict(lambda: [0, 0, 0, 0])   # map -> [won n, conceded, lost n, scored]
    ot = [0, 0]

    def new_map(day):
        return {"n": 0, "w": 0, "rn": 0, "rd": 0, "ct": [0, 0], "t": [0, 0], "hw": None, "hl": None, "last": day}
    for d, _, ms, _, _, _ in win:
        for mp, mw in ms:
            r = maps.setdefault(mp, new_map(d))
            r["n"] += 1
            r["w"] += int(mw)
            r["last"] = max(r["last"], d)
    for day, t1, t2, mp in emaps:
        if t not in (t1, t2):
            continue
        sd = map_sides(mp, t == t1)
        if not sd:
            continue
        r = maps.setdefault(mp["map"], new_map(day))
        r["rn"] += 1
        r["rd"] += sd[0] - sd[1]
        ot[0] += int((mp.get("ot") or 0) > 0)
        ot[1] += 1
        h = hand[mp["map"]]
        if sd[0] > sd[1]:
            h[0], h[1] = h[0] + 1, h[1] + sd[1]
        else:
            h[2], h[3] = h[2] + 1, h[3] + sd[0]
        if sd[2]:
            for k, v in (("ct", sd[2]), ("t", sd[3])):
                r[k] = [r[k][0] + v[0], r[k][1] + v[1]]
    for k, h in hand.items():
        maps[k]["hw"], maps[k]["hl"] = _share(h[1], h[0], 2), _share(h[3], h[2], 2)
    rk = ranks.get(t, [])
    peak = min(rk, key=lambda r: (r[1], r[0])) if rk else None
    return {
        "rec": {"all": [sum(res), len(res) - sum(res)], "d90": [sum(d90), len(d90) - sum(d90)],
                "maps90": [sum(m90), len(m90) - sum(m90)]},
        "streak": streak,
        "best": best,
        "sl": sl,
        "ot": ot,
        "peak": [peak[1], peak[0]] if peak else None,
        "top10w": sum(1 for _, r in rk if r <= TOP_N),
        "recent": recent,
        "maps": {k: maps[k] for k in sorted(maps)},
        "elo": _elo_history(trace, as_of),
        "eras": _eras(era_rows),
    }


def _elo_rank(teams, trace, as_of, lower_by_team):
    """The site's one ranking: series Elo, among the teams in events.rank_active on the day
    (a Faceoff Elo and a series of any tier in the RANK_ACTIVE_DAYS before it; a team idle
    longer keeps its rating but drops out, the rule build_viewer's teams[t]["rank"] uses).
    The rank 30 days ago is among the teams in the ranking then."""
    # a rated series is a trace point without a tier label; a lower-tier step (a third
    # element) moves a stale team's Elo, and lower_by_team holds every lower-tier series
    rated = {t: [p[0] for p in trace.get(t, ()) if len(p) == 2] for t in teams}
    back = (as_of - timedelta(days=RANK_BACK)).isoformat()
    on_now = E.rank_active(rated, lower_by_team, as_of.isoformat(), RANK_ACTIVE_DAYS)
    on_then = E.rank_active(rated, lower_by_team, back, RANK_ACTIVE_DAYS)
    now = sorted(((t, teams[t]["elo"]) for t in on_now if teams[t].get("elo") is not None),
                 key=lambda r: (-r[1], r[0]))
    then = {t: e for t in on_then if (e := _elo_before(trace.get(t, []), back)) is not None}
    rank_then = {t: i + 1 for i, t in enumerate(sorted(then, key=lambda t: (-then[t], t)))}
    return [[t, round(e), i + 1, rank_then.get(t)] for i, (t, e) in enumerate(now)]


# ------------------------------------------------------------------ players
def _players(rows, display, as_of):
    since = (as_of - timedelta(days=PLAYER_DAYS)).isoformat()
    per = defaultdict(list)          # key -> [(match, team, won, mw, ml)]
    mates = defaultdict(Counter)
    for m, side, t, five, won in rows:
        mw = sum(1 for mp in m.get("maps") or [] if mp.get("winner") == t)
        ml = sum(1 for mp in m.get("maps") or [] if mp.get("winner") not in (t, None))
        for p in five:
            per[p].append((m, t, won, mw, ml))
            for q in five:
                if q != p:
                    mates[p][q] += 1
    out = {}
    for p in sorted(per):
        hist = per[p]
        if p not in display and hist[-1][0]["date"] < since:
            continue
        stints = []
        for m, t, won, mw, ml in hist:
            cur = stints[-1] if stints else None
            if not cur or cur["team"] != t:
                cur = {"team": t, "from": m["date"], "to": m["date"], "n": 0, "w": 0, "mw": 0, "ml": 0}
                stints.append(cur)
            cur["to"] = m["date"]
            cur["n"] += 1
            cur["w"] += int(won)
            cur["mw"] += mw
            cur["ml"] += ml
        out[p] = {
            "teams": stints[::-1],
            "n": len(hist), "w": sum(int(r[2]) for r in hist),
            "ev": len({r[0].get("event") for r in hist}),
            "mates": [[q, n] for q, n in sorted(mates[p].items(), key=lambda kv: (-kv[1], kv[0]))[:MAX_MATES]],
        }
    return out


# ------------------------------------------------------------------ global
def _map_meta(emaps):
    acc = defaultdict(lambda: {"n": 0, "ct": 0, "reg": 0, "side_n": 0, "ot": 0, "close": 0})
    for _, _, _, mp in emaps:
        a = acc[mp["map"]]
        a["n"] += 1
        a["ot"] += int((mp.get("ot") or 0) > 0)
        a["close"] += int(abs(mp["s1"] - mp["s2"]) <= CLOSE_ROUNDS)
        s1, s2 = mp.get("side1") or {}, mp.get("side2") or {}
        reg = sum(s1.values()) + sum(s2.values())
        if reg > 0:
            a["side_n"] += 1
            a["reg"] += reg
            a["ct"] += s1.get("ct", 0) + s2.get("ct", 0)
    return {k: {"n": a["n"], "ct": _share(a["ct"], a["reg"]), "rounds": _share(a["reg"], a["side_n"], 2),
                "ot": _share(a["ot"], a["n"]), "close": _share(a["close"], a["n"])}
            for k, a in sorted(acc.items())}


def build(events, teams, all_matches, lineups, trace, as_of, players=None, lower_by_team=None):
    """The `data.stats` dict.

    events       build_data's parsed events (matches with per-map s1/s2/side1/side2/ot)
    teams        DATA.teams ({team: {"elo", ...}}); only these get team stats
    all_matches  data/matches.json series ({date, event, team_a, team_b, winner, maps[{map, winner}]})
    lineups      data/lineups.json `lineups` ({"date|team_a|team_b": {"a": [5], "b": [5]}})
    trace        {team: [[date, elo, (label)]]}: Elo after every series, date order
    as_of        date the stats are as of (only data dated before it is in the inputs)
    players      DATA.players (keyed by lowercase handle); these are kept regardless of recency
    lower_by_team  {team: [ISO date]}: every lower-tier series (events.lower_days); counts
                 toward the ranking's activity rule only
    """
    since_w = (as_of - timedelta(days=WINDOW_DAYS)).isoformat()
    series = _team_series(all_matches)
    emaps = _event_maps(events, since_w)
    rows = _lineup_rows(all_matches, lineups)
    ranks = _rank_samples(teams, trace, as_of)
    era_rows = defaultdict(list)
    for m, _, t, five, won in rows:
        era_rows[t].append((m["date"], five, won))
    return {
        "v": STATS_VERSION, "as_of": as_of.isoformat(), "window_days": WINDOW_DAYS,
        "teams": {t: _team_stats(t, series.get(t, []), emaps, trace.get(t, []), era_rows.get(t, []), as_of,
                                    trace, ranks)
                  for t in sorted(teams)},
        "players": _players(rows, set(players or ()), as_of),
        "maps": _map_meta(emaps),
        "elo_rank": _elo_rank(teams, trace, as_of, lower_by_team or {}),
    }
