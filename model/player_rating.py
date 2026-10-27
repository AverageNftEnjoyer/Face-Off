#!/usr/bin/env python3
"""
player_rating.py -- a point-in-time rating per player, learned from the maps
each player played (docs/research/player-ratings-2026-10-27.md, W8 of
docs/research/ml-program-2026-10-27.md). RESEARCH ONLY: no prediction,
page or refresh reads it; the walk-forward test is
evaluation/player_rating_eval.py.

The model: logit P(team A wins a map) = sum of A's five means - sum of B's
five means. Each player carries a Gaussian belief (mean, variance), updated
map by map with a diagonal extended-Kalman (assumed-density) step for the
logistic likelihood: an online, L2-regularised plus-minus.
  prior     a player first seen: mean m0, variance s0^2
  drift     variance grows by q per day since the player's last map, capped at s0^2
  predict   s = sum mu_A - sum mu_B, V = sum of the ten variances,
            p = sigmoid(s / sqrt(1 + pi V / 8)); BO3 series p^2 (3 - 2p)
  update    p0 = sigmoid(s), h = p0 (1 - p0), x_i = +1 (A) / -1 (B):
            mu_i += var_i x_i (t - p0) / (1 + h V); var_i -= var_i^2 h / (1 + h V)
  target    t = (1 - g) * map win + g * rounds_a / (rounds_a + rounds_b)

Team strength is the five who actually played. Players on a stable five are
collinear (only their sum is learned); the rating carries information at
roster changes and stand-ins, where a new five's sum differs from the old.

Inputs (all read by load_inputs; pure functions below take them as arguments):
  matches     S/A series (data/matches.json via backtest.load_matches)
  valve       data/lineups.json "lineups": 'date|team_a|team_b' -> {a: [5], b: [5]}
  store       data/event_lineups.json (Liquipedia participants and squad histories)
  overrides   data/roster_overrides.json (lineup_features.load_overrides)
  rounds      {match_id: [(rounds_a, rounds_b) | None per map]} (collectors/map_rounds.build)

Player id = Liquipedia page name lower-cased. A Valve handle never seen among
Liquipedia ids is aliased from the data (aliases()); no names live in this code.

POINT IN TIME: replay() takes day D's strengths after every map dated before
D and before any map dated D. Lineups of the series being rated are pre-match
facts (announced; Liquipedia participant lists); only results are restricted.
Rated plane only: lower-tier series never update a rating (ADR-001).

GROWTH: state is one (mean, variance, last day) per player ever seen in a
rated series (~600 today, grows with the player pool, not with time or pairs);
replay output is one tuple per series side (grows per series, ~5,000 today),
held in memory by training code, never written to data/ or the page.

Stdlib only, deterministic.
"""
import json
import math
import os
import sys
from collections import Counter, defaultdict
from datetime import date, timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402  (puts every code folder on sys.path)

# the pre-registered grid (36 configs), in tie-break order
S0 = (0.15, 0.25, 0.40)
Q = (0.0, 5e-5, 2e-4)
M0 = (0.0, -0.10)
G = (0.0, 0.5)
GRID = [{"s0": s0, "q": q, "m0": m0, "g": g} for s0 in S0 for q in Q for m0 in M0 for g in G]
CORE_DAYS = 30
SRC_VALVE, SRC_OVERRIDE, SRC_LP = "valve", "override", "liquipedia"


def norm(h):
    return str(h).strip().lower()


def sigmoid(x):
    if x >= 0:
        return 1.0 / (1.0 + math.exp(-x))
    e = math.exp(x)
    return e / (1.0 + e)


def series_prob(p, best_of=3):
    """P(win a best-of series) from an independent per-map p."""
    if best_of == 1:
        return p
    if best_of == 5:
        return p ** 3 * (10 - 15 * p + 6 * p * p)
    return p * p * (3 - 2 * p)


def map_prob(s, v):
    """Map win probability from a strength difference s and its variance v."""
    return sigmoid(s / math.sqrt(1.0 + math.pi * v / 8.0))


def key(m):
    return f"{m['date']}|{m['team_a']}|{m['team_b']}"


# ------------------------------------------------------------------ identity
def lp_ids(store):
    """Every Liquipedia player id in the event-lineup store."""
    ids = {norm(p) for page in store.get("pages", {}).values() for five in page.values() for p in five}
    ids |= {norm(r[0]) for rows in store.get("squads", {}).values() for r in rows}
    return ids


def aliases(matches, valve, store, lp_lineup):
    """{valve handle: liquipedia id} for handles never seen among Liquipedia ids:
    where both sources name a side and differ by exactly one player, the pair
    (valve-only, liquipedia-only) is counted; a handle paired >= 2 times with one
    id and never with another is aliased to it."""
    known = lp_ids(store)
    pairs = defaultdict(Counter)
    for m in matches:
        rec = valve.get(key(m)) or {}
        for side, team in (("a", m["team_a"]), ("b", m["team_b"])):
            v = rec.get(side)
            lp = lp_lineup(team, m)
            if not v or not lp:
                continue
            vs, ls = {norm(p) for p in v}, {norm(p) for p in lp}
            vo, lo = vs - ls, ls - vs
            if len(vo) == 1 and len(lo) == 1:
                pairs[next(iter(vo))][next(iter(lo))] += 1
    out = {}
    for h, c in pairs.items():
        if h in known or len(c) != 1:
            continue
        (lp, n), = c.items()
        if n >= 2:
            out[h] = lp
    return out


# ------------------------------------------------------------------ lineups
def _governing(ovs, day):
    hit = None
    for o in ovs:  # sorted by `from`
        if o["from"] <= day and (not o["until"] or day < o["until"]):
            hit = o
    return hit


def fives(matches, valve, overrides, lp_lineup, alias):
    """{match_id: {"a": five | None, "b": ..., "src_a": source | None, "src_b": ...}}
    for every series: Valve's five, else a governing override, else the
    Liquipedia five (six players -> the five with most appearances in the
    team's earlier fives, ties alphabetical). A five is a sorted tuple of ids."""
    by_team = defaultdict(list)
    for o in overrides:
        by_team[o["team"]].append(o)
    seen = defaultdict(Counter)   # team -> player -> appearances in earlier fives
    out = {}
    for d, group in _by_day(matches):
        today = []
        for m in group:
            rec = valve.get(key(m)) or {}
            row = {}
            for side, team in (("a", m["team_a"]), ("b", m["team_b"])):
                five, src = None, None
                v = rec.get(side)
                o = _governing(by_team.get(team, ()), d)
                if v and len(set(v)) == 5:
                    five, src = [norm(p) for p in v], SRC_VALVE
                elif o:
                    five, src = list(o["players"]), SRC_OVERRIDE
                else:
                    lp = lp_lineup(team, m)
                    if lp and len(set(lp)) in (5, 6):
                        ids = sorted({norm(p) for p in lp})
                        if len(ids) == 6:
                            ids = sorted(sorted(ids, key=lambda p: (-seen[team][p], p))[:5])
                        five, src = ids, SRC_LP
                if five:
                    five = tuple(sorted({alias.get(p, p) for p in five}))
                    if len(five) != 5:
                        five, src = None, None
                row[side], row["src_" + side] = five, src
                if five:
                    today.append((team, five))
            out[m["match_id"]] = row
        for team, five in today:   # a day's fives count only for later days
            for p in five:
                seen[team][p] += 1
    return out


def _by_day(matches):
    days = defaultdict(list)
    for m in sorted(matches, key=lambda m: (m["date"], m.get("id", 0))):
        days[m["date"]].append(m)
    return sorted(days.items())


def team_fives(matches, fv):
    """team -> [(date, five)] in date order (sides with a known five)."""
    out = defaultdict(list)
    for _, group in _by_day(matches):
        for m in group:
            r = fv.get(m["match_id"]) or {}
            for side, team in (("a", m["team_a"]), ("b", m["team_b"])):
                if r.get(side):
                    out[team].append((m["date"], r[side]))
    return out


def core(rows, day, days=CORE_DAYS):
    """A team's core on `day` from its [(date, five)]: the five players with most
    appearances in fives dated in [day - days, day), ties by most recent
    appearance then alphabetical; with none in the window, its last five before
    day; None without any."""
    prior = [(d, f) for d, f in rows if d < day]
    if not prior:
        return None
    lo = (date.fromisoformat(day) - timedelta(days=days)).isoformat()
    win = [(d, f) for d, f in prior if d >= lo]
    if not win:
        return prior[-1][1]
    cnt, last = Counter(), {}
    for i, (_, f) in enumerate(win):
        for p in f:
            cnt[p] += 1
            last[p] = i
    return tuple(sorted(sorted(cnt, key=lambda p: (-cnt[p], -last[p], p))[:5]))


def previous_five(rows, day):
    """The team's five in its last series dated before day (None if none)."""
    prior = [f for d, f in rows if d < day]
    return prior[-1] if prior else None


# ------------------------------------------------------------------ ratings
class Ratings:
    """Per-player Gaussian beliefs under one config {s0, q, m0, g}."""

    def __init__(self, cfg):
        self.s0, self.q, self.m0, self.g = cfg["s0"], cfg["q"], cfg["m0"], cfg["g"]
        self.v0 = self.s0 * self.s0
        self.mu, self.var, self.last = {}, {}, {}
        self.n_maps = Counter()

    def belief(self, p, day):
        """(mean, variance) of player p as of ordinal day (drift applied, no mutation)."""
        if p not in self.mu:
            return self.m0, self.v0
        return self.mu[p], min(self.v0, self.var[p] + self.q * (day - self.last[p]))

    def strength(self, five, day):
        """(sum of means, sum of variances) of a five on ordinal day."""
        s = v = 0.0
        for p in five:
            m, x = self.belief(p, day)
            s += m
            v += x
        return s, v

    def update(self, fa, fb, day, t):
        """Fold one map in: t = team A's target in [0, 1]."""
        bel = {p: self.belief(p, day) for p in fa + fb}
        s = sum(bel[p][0] for p in fa) - sum(bel[p][0] for p in fb)
        v = sum(x for _, x in bel.values())
        p0 = sigmoid(s)
        h = p0 * (1 - p0)
        den = 1.0 + h * v
        for players, x in ((fa, 1.0), (fb, -1.0)):
            for p in players:
                m, var = bel[p]
                self.mu[p] = m + var * x * (t - p0) / den
                self.var[p] = var - var * var * h / den
                self.last[p] = day
                self.n_maps[p] += 1


def map_target(won, rnd, g):
    """Team A's target for one map: win (1 / 0) blended with its round share."""
    if g and rnd and rnd[0] is not None and rnd[1] is not None and rnd[0] + rnd[1] > 0:
        return (1 - g) * won + g * rnd[0] / (rnd[0] + rnd[1])
    return float(won)


def fold_in(r, m, fv, rounds, day):
    f = fv.get(m["match_id"]) or {}
    fa, fb = f.get("a"), f.get("b")
    if not fa or not fb:
        return
    a, b = m["team_a"], m["team_b"]
    rr = rounds.get(m["match_id"]) or []
    for i, x in enumerate(m.get("maps") or []):
        if x.get("winner") not in (a, b):
            continue
        r.update(fa, fb, day, map_target(1 if x["winner"] == a else 0, rr[i] if i < len(rr) else None, r.g))


def replay(matches, fv, rounds, cfg, leaky=False, keep=None):
    """{match_id: (S_a, V_a, S_b, V_b)}: each side's strength on its day, taken
    after every map dated before the day and before any map of the day. A side
    without a five gets None. leaky=True folds the day in first (the leakage
    check's canary). keep(match) -> bool limits the output (all by default).
    Returns (snaps, ratings after the last day)."""
    r = Ratings(cfg)
    out = {}
    for d, group in _by_day(matches):
        day = date.fromisoformat(d).toordinal()
        if leaky:
            for m in group:
                fold_in(r, m, fv, rounds, day)
        for m in group:
            if keep and not keep(m):
                continue
            f = fv.get(m["match_id"]) or {}
            sa = r.strength(f["a"], day) if f.get("a") else (None, None)
            sb = r.strength(f["b"], day) if f.get("b") else (None, None)
            out[m["match_id"]] = (sa[0], sa[1], sb[0], sb[1])
        if not leaky:
            for m in group:
                fold_in(r, m, fv, rounds, day)
    return out, r


def series_p(snap, best_of=3):
    """(P(team a wins the series), P(team a wins a map)) from a replay snapshot,
    or (None, None) when a side has no five."""
    sa, va, sb, vb = snap
    if sa is None or sb is None:
        return None, None
    pm = map_prob(sa - sb, va + vb)
    return series_prob(pm, best_of), pm


# ------------------------------------------------------------------ inputs
def load_inputs(matches=None):
    """(matches, valve, overrides, lp_lineup, alias, store) from the repo's data files."""
    import backtest as bt
    import event_lineups as EL
    import lineup_features as LF
    matches = bt.load_matches() if matches is None else matches
    path = os.path.join(paths.DATA, "lineups.json")
    valve = json.load(open(path, encoding="utf-8")).get("lineups", {}) if os.path.exists(path) else {}
    store = EL.load()

    def lp_lineup(team, m):
        return EL.lineup(store, team, EL.page_of(m), m["date"])

    alias = aliases(matches, valve, store, lp_lineup)
    return matches, valve, LF.load_overrides(), lp_lineup, alias, store


def rounds_of(map_rounds_rows):
    """{match_id: [(ra, rb) | None]} from collectors/map_rounds.build() rows."""
    out = {}
    for mid, s in map_rounds_rows.items():
        out[mid] = [(x["ra"], x["rb"]) if x.get("status") in ("ok", "score_only", "partial")
                    and x.get("ra") is not None and x.get("rb") is not None else None
                    for x in sorted(s["maps"], key=lambda x: x["i"])]
    return out
