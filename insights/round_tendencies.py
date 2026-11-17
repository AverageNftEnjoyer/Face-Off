#!/usr/bin/env python3
"""
round_tendencies.py -- how a team's maps run (rounds, over 21.5, overtime, margins) compared
with what its map odds alone would give, point in time. Display context for bettors; never a
model input (nothing in predictor.py, backtest.py or any fit reads it). Pure, stdlib only.

INPUT  map rows [date, event, t1, t2, map, s1, s2, p1]: final round scores of S/A maps
       (viewer/notes_data.map_rows) and p1, t1's point-in-time pre-match chance on that map
       (the predictor's pool map chance, raw BO3 level, from the match's own call; None when
       the call is missing: such a row is left out here). Only rows dated before `as_of` are
       read, so a tendency "as of D" uses nothing from D on.

EXPECTED  (Baseline) every statistic's population value as a function of the map chance:
       a Gaussian kernel on logit(p) (KERNEL_H) over every team-view of every map before
       as_of (both sides of a map, so the curves are symmetric), on a fixed grid. "Expected"
       for a team is the sum / mean of the curve at that team's own map chances, so a strong
       team's short, one-sided maps are expected, not a tendency. Strength is taken out.

TENDENCY  (team_tendency) the team's maps in the last WINDOW_DAYS: plain counts (rates,
       averages, n) beside the expected values, and for the statistics that carry forward a
       "lean": the recency-weighted (HALF_LIFE_DAYS) mean of actual minus expected, shrunk
       toward 0 (= the expectation) by n_eff / (n_eff + k).

WHAT CARRIES FORWARD (measured 2026-11-09 on 5,603 S/A maps 2023-10..2026-11 with the same
point-in-time map chances, props/props_rounds.history_rows; walk-forward: each quarter from
2025-01 predicted from the 12 months before it, 2025-01..2026-10, ~7,300 team-maps):
  over 21.5 beyond the odds (team, all maps)      k = 400: shrunk prediction calibrated (slope
        0.99); top 5% of teams raw +9.6 pts -> next quarter +1.7, bottom 5% -8.9 -> -0.9.
        Early (2023-10..2025-06) vs late (2025-07..) team gaps: r = +0.49 (29 teams, 25+ maps
        each), between-team sd 3.4 pts, per-map sd 50 pts -> k = 210 by reliability; the
        walk-forward (which also pays for drift) preferred 400. We use 400.
  rounds won in losses beyond the odds (team)     k = 200: slope 1.05; top 5% raw +1.0 rounds
        -> +0.2, bottom 5% -1.05 -> -0.37. Early/late r = +0.22, k = 161 by reliability.
  Did NOT carry forward once the map chance is counted (walk-forward slope <= 0 or MSE worse
  than "no tendency" at every k up to 1000): rounds per map (team), overtime rate, share of
  wins by 6+, share of losses by 6+ (team: tiny, slope 0.87 at k=200, below the bar), margin
  when winning; and every team-on-a-map gap (rounds, over, rounds in losses, big wins, big
  losses: walk-forward flat or reversed; the map's own deviation from the team's gap r <= 0.09).
  A pair's own history does not persist either (-0.10, parent study), so nothing here is about
  a pair: a matchup is read from the two teams' leans and the map odds.
  So only LEANS ("over", "rl") are ever flagged, at team level; per-map rows are history,
  shown with their expected values and never flagged.

FLAGS  a lean is reported when |shrunk lean| >= FLAG[stat] and the sample is at least MIN_N.
  The shrunk lean is the honest size: across all teams it was calibrated in the walk-forward
  (slope ~1), but it is SMALL (a year of maps is mostly noise: true between-team sd ~3.4 points
  on the over, ~0.3 rounds in losses) and a single team's next quarter is too noisy to confirm it.
  FLAG over = 0.015 (1.5 points): about the top / bottom 10% of shrunk leans; walk-forward
  team-maps past it: +2.0 said -> +1.6 seen (544, se 2.1), -1.9 said -> +0.6 seen (378, se 2.6).
  At 2.0 / 2.5 the groups get small and the sign no longer holds (-2.2 -> +7.8, 132; +2.7 ->
  -2.8, 36), so a higher bar would only select noise more confidently.
  FLAG rl = 0.15 rounds: +0.20 said -> +0.26 seen (334, se 0.20), -0.18 -> -0.36 (144, se 0.30);
  past 0.2 the groups are small and reversed (108 / 13 team-maps).
  So every sentence gives the lean's size and calls it small and uncertain; it is a pointer to
  look at a price, never a call. Wording: plain stats, "gaps in markets, do your own research".

GROWTH  per team: one all-maps summary + one row per map played (<= ~10 maps): bounded by the
  map pool, ~0.5 KB a team; computing reads every row of the window (per map played).
"""
import math
from bisect import bisect_left
from datetime import date, timedelta

WINDOW_DAYS = 365          # a team's maps in the last year
HALF_LIFE_DAYS = 180       # recency weight of the lean: a map 180 days old counts half
BASE_DAYS = 730            # the population curves read up to two years of maps before as_of
KERNEL_H = 0.25            # kernel bandwidth on logit(map chance)
GRID = [i / 5 for i in range(-20, 21)]      # logit -4 .. 4 by 0.2 (map chance 1.8% .. 98.2%)
OVER_LINE = 21.5
BIG = 6                    # a "big" win or loss: by 6 rounds or more
K = {"over": 400, "rl": 200}
FLAG = {"over": 0.015, "rl": 0.15}
MIN_N = {"over": 20, "rl": 10}     # all maps / losses in the window
MIN_BASE = 300             # fewer maps before as_of: no curves, no tendencies
MIN_WEIGHT = 40.0          # a grid point needs this much kernel weight, else it takes its inward neighbour
STATS = ("tot", "over", "ot", "rl", "bw", "bl")


def _logit(p):
    p = min(max(p, 1e-4), 1 - 1e-4)
    return math.log(p / (1 - p))


def _d(s):
    return s if isinstance(s, date) else date.fromisoformat(s)


def _views(rows, lo, hi):
    """Team-view records (date, team, opp, map, own, opp rounds, logit chance) of rows with a
    chance, dated in [lo, hi)."""
    out = []
    for r in rows:
        d, p = r[0], (r[7] if len(r) > 7 else None)
        if p is None or not (lo <= d < hi):
            continue
        l = _logit(p)
        out.append((d, r[2], r[3], r[4], r[5], r[6], l))
        out.append((d, r[3], r[2], r[4], r[6], r[5], -l))
    return out


def _y(own, opp):
    """Each statistic of one team-map (None where it does not apply: rl / bl on a win, bw on a loss)."""
    tot, won = own + opp, own > opp
    return {"tot": tot, "over": 1.0 if tot > OVER_LINE else 0.0, "ot": 1.0 if max(own, opp) > 13 else 0.0,
            "rl": None if won else float(own), "bw": (1.0 if own - opp >= BIG else 0.0) if won else None,
            "bl": None if won else (1.0 if opp - own >= BIG else 0.0)}


class Baseline:
    """The population curves E[stat | map chance] from maps dated in [as_of - BASE_DAYS, as_of)."""

    def __init__(self, rows, as_of):
        a = _d(as_of)
        v = _views(rows, (a - timedelta(days=BASE_DAYS)).isoformat(), a.isoformat())
        self.n = len(v) // 2
        self.curve = None
        if self.n < MIN_BASE:
            return
        v.sort(key=lambda x: x[6])
        ls = [x[6] for x in v]
        ys = [_y(x[4], x[5]) for x in v]
        i2, cut = 1 / (2 * KERNEL_H * KERNEL_H), 3 * KERNEL_H
        self.curve = {s: [] for s in STATS}
        for g in GRID:
            num, den = dict.fromkeys(STATS, 0.0), dict.fromkeys(STATS, 0.0)
            for j in range(bisect_left(ls, g - cut), bisect_left(ls, g + cut)):
                w = math.exp(-(ls[j] - g) ** 2 * i2)
                for s, y in ys[j].items():
                    if y is not None:
                        num[s] += w * y
                        den[s] += w
            for s in STATS:
                self.curve[s].append(num[s] / den[s] if den[s] >= MIN_WEIGHT else None)
        mid = len(GRID) // 2                 # a thin grid end takes the value of the nearest point inward
        for s in STATS:
            c = self.curve[s]
            if c[mid] is None:
                self.curve = None
                return
            for i in range(mid + 1, len(c)):
                c[i] = c[i - 1] if c[i] is None else c[i]
            for i in range(mid - 1, -1, -1):
                c[i] = c[i + 1] if c[i] is None else c[i]

    def at(self, stat, l):
        """The curve at logit l (linear between grid points, flat beyond the ends)."""
        c = self.curve[stat]
        x = (min(max(l, GRID[0]), GRID[-1]) - GRID[0]) * 5
        i = min(int(x), len(GRID) - 2)
        f = x - i
        return c[i] * (1 - f) + c[i + 1] * f

    def expect(self, stat, p):
        return self.at(stat, _logit(p))


def _lean(items, k):
    """items [(weight, actual - expected)] -> (shrunk lean, raw weighted gap, n_eff)."""
    sw = sum(w for w, _ in items)
    if not sw:
        return 0.0, 0.0, 0.0
    sw2 = sum(w * w for w, _ in items)
    gap = sum(w * g for w, g in items) / sw
    neff = sw * sw / sw2
    return gap * neff / (neff + k), gap, neff


def _summary(base, rs):
    """Plain counts and expected values of team-view rows rs."""
    n = len(rs)
    if not n:
        return None
    wins = [r for r in rs if r[4] > r[5]]
    losses = [r for r in rs if r[4] < r[5]]
    e = lambda s, xs: sum(base.at(s, r[6]) for r in xs)  # noqa: E731
    out = {"n": n, "rounds": round(sum(r[4] + r[5] for r in rs) / n, 1), "rounds_exp": round(e("tot", rs) / n, 1),
           "over": sum(1 for r in rs if r[4] + r[5] > OVER_LINE), "over_exp": round(e("over", rs), 1),
           "ot": sum(1 for r in rs if max(r[4], r[5]) > 13), "ot_exp": round(e("ot", rs), 1),
           "wins": len(wins), "big_wins": sum(1 for r in wins if r[4] - r[5] >= BIG), "big_wins_exp": round(e("bw", wins), 1),
           "losses": len(losses), "big_losses": sum(1 for r in losses if r[5] - r[4] >= BIG),
           "big_losses_exp": round(e("bl", losses), 1)}
    if losses:
        out["rl"] = round(sum(r[4] for r in losses) / len(losses), 1)
        out["rl_exp"] = round(e("rl", losses) / len(losses), 1)
    return out


def team_tendency(base, rows_or_views, team, as_of, views=None):
    """One team's tendency as of as_of: {"team", "as_of", "window_days", "all": summary,
    "maps": {map: summary}, "lean": {"over": [shrunk, raw, n], "rl": [...]}, "flags": [stat...]}
    or None (no curves, or no map in the window). `views`: the team's own team-view rows
    (date, team, opp, map, own, opp rounds, logit), when the caller has indexed them."""
    if base is None or base.curve is None:
        return None
    a = _d(as_of)
    lo, hi = (a - timedelta(days=WINDOW_DAYS)).isoformat(), a.isoformat()
    if views is None:
        views = [v for v in _views(rows_or_views, lo, hi) if v[1] == team]
    rs = [v for v in views if lo <= v[0] < hi]
    if not rs:
        return None
    w = lambda r: 0.5 ** ((a - _d(r[0])).days / HALF_LIFE_DAYS)  # noqa: E731
    over = _lean([(w(r), (1.0 if r[4] + r[5] > OVER_LINE else 0.0) - base.at("over", r[6])) for r in rs], K["over"])
    losses = [r for r in rs if r[4] < r[5]]
    rl = _lean([(w(r), r[4] - base.at("rl", r[6])) for r in losses], K["rl"])
    lean = {"over": [round(over[0], 3), round(over[1], 3), round(over[2], 1)],
            "rl": [round(rl[0], 2), round(rl[1], 2), round(rl[2], 1)]}
    flags = [s for s, n in (("over", len(rs)), ("rl", len(losses)))
             if n >= MIN_N[s] and abs(lean[s][0]) >= FLAG[s] - 1e-9]
    by_map = {}
    for r in rs:
        by_map.setdefault(r[3], []).append(r)
    return {"team": team, "as_of": hi, "window_days": WINDOW_DAYS, "all": _summary(base, rs),
            "maps": {m: _summary(base, by_map[m]) for m in sorted(by_map)}, "lean": lean, "flags": flags}


def _pct(x):
    return f"{round(100 * x)}%"


def _poss(name):
    return f"{name}'" if name.endswith("s") else f"{name}'s"


def sentences(t, name=None):
    """The plain sentences of a tendency's flags (each states its sample), [] when none fired."""
    if not t:
        return []
    who, s, out = name or t["team"], t["all"], []
    if "over" in t["flags"]:
        n, lean = s["n"], t["lean"]["over"][0]
        rate, exp = s["over"] / n, s["over_exp"] / n
        word = "long" if lean > 0 else "short"
        out.append(f"{_poss(who)} maps run {word} for their odds: {s['rounds']} rounds a map against about "
                   f"{s['rounds_exp']} expected, over 21.5 on {_pct(rate)} of {n} maps (about {_pct(exp)} expected). "
                   f"Allowing for sample size, a lean of about {lean * 100:+.0f} points on the over: small and uncertain.")
    if "rl" in t["flags"]:
        lean, n = t["lean"]["rl"][0], s["losses"]
        head = f"{who} win {'more' if lean > 0 else 'fewer'} rounds in their losses than their odds suggest"
        out.append(f"{head}: {s['rl']} a map in {n} lost maps (about {s['rl_exp']} expected). "
                   f"Allowing for sample size, a lean of about {lean:+.2f} rounds: small and uncertain.")
    return out


def match_line(base, ta, tb, maps, names=(None, None)):
    """The matchup's expected round count for its likely maps [(map, chance of team a)] from the
    map odds, with the two teams' over-21.5 leans added (a team's lean was measured against
    opponents of every kind, so the two add). -> {"maps", "rounds", "over", "lean": [a, b],
    "text"} or None. Never reads the pair's own history (it does not persist)."""
    if base is None or base.curve is None or not maps:
        return None
    la = (ta or {}).get("lean", {}).get("over", [0.0])[0] if ta else 0.0
    lb = (tb or {}).get("lean", {}).get("over", [0.0])[0] if tb else 0.0
    rounds = sum(base.expect("tot", p) for _, p in maps) / len(maps)
    over = min(0.98, max(0.02, sum(base.expect("over", p) for _, p in maps) / len(maps) + la + lb))
    na, nb = names[0] or (ta or {}).get("team") or "Team A", names[1] or (tb or {}).get("team") or "Team B"
    fa = "over" in ((ta or {}).get("flags") or [])
    fb = "over" in ((tb or {}).get("flags") or [])
    up = lambda x: x > 0  # noqa: E731
    if fa and fb and up(la) == up(lb):
        tail = f"both teams lean {'long' if la > 0 else 'short'}"
    elif fa and fb:
        tail = f"{na} lean {'long' if la > 0 else 'short'}, {nb} {'long' if lb > 0 else 'short'}"
    elif fa or fb:
        who, x = (na, la) if fa else (nb, lb)
        other = nb if fa else na
        tail = f"{who} lean {'long' if x > 0 else 'short'}, {other} show no lean on the total"
    else:
        tail = "neither team leans on the total beyond its odds"
    text = (f"Expected rounds per map ~{rounds:.1f} on the likely maps ({', '.join(m for m, _ in maps)}); "
            f"over 21.5 about {_pct(over)}; {tail}.")
    return {"maps": [m for m, _ in maps], "rounds": round(rounds, 1), "over": round(over, 3),
            "lean": [round(la, 3), round(lb, 3)], "text": text}


def curve_payload(base):
    """The page's copy of the two curves the match line reads: {"g": [lo, step, n],
    "tot": [...], "over": [...]} on GRID. Fixed size (41 points each)."""
    if base is None or base.curve is None:
        return None
    return {"g": [GRID[0], round(GRID[1] - GRID[0], 3), len(GRID)],
            "tot": [round(x, 2) for x in base.curve["tot"]], "over": [round(x, 4) for x in base.curve["over"]]}


def by_team(rows, as_of, teams=None):
    """(Baseline, {team: tendency}) for every team (or those in `teams`) with a map in the window."""
    base = Baseline(rows, as_of)
    if base.curve is None:
        return base, {}
    a = _d(as_of)
    lo, hi = (a - timedelta(days=WINDOW_DAYS)).isoformat(), a.isoformat()
    idx = {}
    for v in _views(rows, lo, hi):
        idx.setdefault(v[1], []).append(v)
    out = {}
    for t in sorted(idx):
        if teams is not None and t not in teams:
            continue
        tt = team_tendency(base, None, t, as_of, views=idx[t])
        if tt:
            out[t] = tt
    return base, out
