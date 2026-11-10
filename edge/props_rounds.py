#!/usr/bin/env python3
"""
props_rounds.py -- round-level sub-markets for one CS2 map and a series (research tooling for the
sportsbook props study, docs/research/props-rounds-2026-11-09.md; target book clash.gg). Internal
only: nothing here reaches the site, no request, no database, no write. Stdlib only. Pistol-round
markets are out of scope (no round-by-round data).

TWO MODELS, ONE OUTPUT (the exact final-score distribution of a map; every market is read off it,
so all prices of a map are coherent and the map-winner price equals the map_p passed in)
  RoundModel (the default, `default_model()`): the empirical score distribution conditional on
    the map chance. For a target map chance p (calibrated level) it weights every past S/A map (and
    its mirror, the teams swapped) by a Gaussian kernel on |logit p_i - logit p| (p_i the past
    map's point-in-time chance, calibrated by MAP_P_TEMP; bandwidth KERNEL_H = 0.20), doubles
    the weight of maps on the same map (OMEGA = 1), and then rescales the winning and losing
    halves of the distribution so P(A wins) = p exactly ("pinning"). The past maps' p_i are the
    predictor's point-in-time per-map chances (`history_rows`). It needs the cached Liquipedia
    pages in data/raw/ (round scores) and the rated history (map chances); built once a process
    (~10 s), then a few ms a map.
  Race model (the fallback, `score_vec`): every round a coin with team A's log-odds x + e on its
    CT half and x - e on its T half (e = map CT edge plus both teams' side tilts, `Tendencies`),
    x = mu + sigma * z a normal scale mixture fitted on 2023-10 .. 2024-12 maps, mu solved so
    P(A wins) = map_p; race to 13, 12-12 to MR3 overtime (first to 4 per 6-round period). It is
    structural (usable in play, no history needed) but under-states overtime and 13-11 by 1 to 3
    points and over-states totals of 20-21 by about 3 points (doc), so it is the fallback only.

  What the backtest found (2025-01 .. 2026-11, 3,975 S/A maps, walk-forward): team and map
  tendencies (side tilts, a team's closeness, the map's CT edge) add nothing measurable once the
  map chance is known (the fitted closeness weight was 0 in 7 of 8 refits); totals are a base rate
  (P(over 21.5) about 47%, OT 12.5%), barely moved by the map chance. The usable structure is the
  map chance -> margin link (handicaps), the first half being much less one-sided than the map,
  and the correlation of winner and total (combos). `rate()` turns that into limit prices.

MARKET KEYS (what map_markets / series_markets return; edge/props_sheet.py keys on these exactly)
  Orientation: "a" is team A (the team whose map_p is passed), "b" the other team. Lines are
  half-integers written with one decimal ("21.5", "-2.5", "+3.5"); outcome probabilities of one
  market sum to 1.
  Per map:
    "map_winner"              {"a", "b"}                  = map_p (pinned)
    "total:<N.5>"             {"over", "under"}           total rounds in the map, OT included
    "hcap_a:<+/-H.5>"         {"a", "b"}                  "a" = A covers: A rounds + H > B rounds
                                                          (A -2.5 covers when A wins by 3+)
    "team_total_a:<N.5>"      {"over", "under"}           A's rounds
    "team_total_b:<N.5>"      {"over", "under"}           B's rounds
    "reg_1x2"                 {"a", "draw", "b"}          regulation result, draw = 12-12 (OT)
    "ot"                      {"yes", "no"}
    "winner_total:<N.5>"      {"a_over", "a_under", "b_over", "b_under"}
    "half1_1x2"               {"a", "draw", "b"}          first 12 rounds, draw = 6-6
    "half1_score"             {"<a>-<b>": p}              first-half score from A's view ("7-5")
    "score"                   {"<a>-<b>": p}              final score from A's view ("13-9", "16-14");
                                                          OT beyond MAX_OT periods lumped into the last
  Series (series_markets; maps in play order, map k played only while undecided; the decider's
  chance is scaled by DECIDER_FACTOR because maps of a series are not independent):
    "series_winner"           {"a", "b"}                  cross-check only: props_series owns it
    "series_total:<N.5>"      {"over", "under"}           rounds over all maps played
    "series_hcap_a:<+/-H.5>"  {"a", "b"}                  round handicap over the series
    "maps_played:<N.5>"       {"over", "under"}           cross-check only: props_series owns it
  Lines produced by default: totals 17.5..26.5, handicaps -7.5..+7.5, team totals 6.5..14.5,
  winner_total 17.5..24.5, series totals 38.5..70.5. Pass `lines=` ({"total": [...], "hcap": [...],
  "team_total": [...], "winner_total": [...], "series_total": [...], "series_hcap": [...]}).

RATINGS: rate(market_key, outcome, p, decimal_odds, map_p_a=None) -> {"rating": "green" | "amber" |
  "red", "ev", "limit_amber", "limit_green", "family", "why"} from the per-family rules in the doc
  (FAMILY_RULES). Limits are decimal odds: take a price only at or above the limit.

ODDS MATH: imported from edge/props_series.py (agent A: ev, limit_decimal, decimal_to_prob, ...);
a minimal private copy is used only if that module cannot be imported.

CLI: python edge/props_rounds.py MAP_P [--map NAME] [--race]   (prints the main markets)
"""
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402,F401  (puts every code folder on sys.path)

# ---------------------------------------------------------------- parameters
# Values from docs/research/props-rounds-2026-11-09.md (the walk-forward refits them per quarter on
# earlier maps only; these are the values to use from now on).
PARAMS = {
    # race model (fallback). Fitted by likelihood of the exact final score on 1,628 S/A maps
    # 2023-10-16 .. 2024-12-31 (map chances shrunk by MAP_P_TEMP): a half-and-half scale mixture
    # beat any single spread (single best 0.40: -3.300 vs -3.2945 a map).
    "sigma": [(0.5, 0.0), (0.5, 0.6)],
    "beta_ct": 0.0076,    # pooled CT round edge (half of logit CT round rate), same maps
    "beta_map": {},       # map -> CT edge; Tendencies estimates it point in time
    "e_sd": 0.0,          # map-to-map spread of the side effect (no gain found)
    "gamma": 0.0,         # team / map closeness -> spread (fitted 0 in 7 of 8 refits)
    "tilt_w": 1.0,        # weight on the teams' side tilts (no gain found; harmless)
    "k_tilt": 40.0,       # shrinkage (maps) for a team's side tilt
    "k_close": 30.0,      # shrinkage (maps) for a team's closeness
    "k_map": 150.0,       # shrinkage (maps) for a map's CT edge / closeness
}
KERNEL_H = 0.20           # RoundModel bandwidth on logit(calibrated map chance) (0.25 on the raw scale)
KERNEL_OMEGA = 1.0        # extra weight on past maps of the same map
MAP_P_TEMP = 0.8          # walk-forward temperature of the raw predictor's per-map chance (0.75-0.85
                          # in every refit): calibrate_map_p() for raw pool_map_probs; published
                          # chances (props_series' slots) are already calibrated, pass them as they are
DECIDER_FACTOR = 0.89     # P(a BO3 goes to 3 maps) / the independent-maps value, S/A BO3s before
                          # each 2025-26 quarter (0.88-0.93); props_series' SIGMA models the same thing
MAX_OT = 6                # overtime periods computed exactly; the rest is lumped into the last
_Z = [i * 0.25 - 4.0 for i in range(33)]          # mixture nodes for z ~ N(0, 1)
_W = [math.exp(-z * z / 2) for z in _Z]
_W = [w / sum(_W) for w in _W]


def _sig(x):
    return 1.0 / (1.0 + math.exp(-x)) if x >= 0 else math.exp(x) / (1.0 + math.exp(x))


def _logit(p):
    p = min(1 - 1e-9, max(1e-9, p))
    return math.log(p / (1 - p))


# ---------------------------------------------------------------- one map, fixed x
def _ot_period(pc, pt):
    """One 6-round OT period, A plays 3 rounds at pc then 3 at pt (or the reverse: the same
    totals by symmetry of a race to 4 over 6 when 3-3 is the only tie). Returns
    ({(a, b): p} for decided periods, p(3-3))."""
    dist = {(0, 0): 1.0}
    out = {}
    for r in range(6):
        p = pc if r < 3 else pt
        nd = {}
        for (a, b), q in dist.items():
            for (na, nb, w) in ((a + 1, b, p), (a, b + 1, 1 - p)):
                if na == 4 or nb == 4:
                    out[(na, nb)] = out.get((na, nb), 0.0) + q * w
                else:
                    nd[(na, nb)] = nd.get((na, nb), 0.0) + q * w
        dist = nd
    return out, dist.get((3, 3), 0.0)


def _fixed(x, e):
    """Final-score distribution {(a, b): p} and first-half distribution {a1: p} for fixed x and
    side effect e, averaged over A starting CT or T."""
    pc, pt = _sig(x + e), _sig(x - e)
    final, half = {}, {}
    for first in ((pc, pt), (pt, pc)):
        dist = {(0, 0): 0.5}
        for r in range(24):
            p = first[0] if r < 12 else first[1]
            if r == 12:
                for (a, b), q in dist.items():
                    half[a] = half.get(a, 0.0) + q
            nd = {}
            for (a, b), q in dist.items():
                for (na, nb, w) in ((a + 1, b, p), (a, b + 1, 1 - p)):
                    if na == 13 or nb == 13:
                        final[(na, nb)] = final.get((na, nb), 0.0) + q * w
                    else:
                        nd[(na, nb)] = nd.get((na, nb), 0.0) + q * w
            dist = nd
        tie = dist.get((12, 12), 0.0)
        if tie:
            per, again = _ot_period(first[1], first[0])
            mass = tie
            for j in range(MAX_OT):
                last = j == MAX_OT - 1
                scale = mass / (1 - again) if last else mass
                for (a, b), q in per.items():
                    k = (12 + 3 * j + a, 12 + 3 * j + b)
                    final[k] = final.get(k, 0.0) + scale * q
                mass *= again
    return final, half


# Exact distributions on a grid of x (step _DX) per side effect e (rounded to _DE), linearly
# interpolated in x: about 0.1 s to build a grid for one e, then ~1 ms a map.
_DX, _XMAX, _DE = 0.02, 6.0, 0.01
_NX = int(round(2 * _XMAX / _DX)) + 1
FINAL_KEYS = ([(13, b) for b in range(12)] + [(a, 13) for a in range(12)]
              + [(12 + 3 * j + a, 12 + 3 * j + b) for j in range(MAX_OT)
                 for (a, b) in ((4, 0), (4, 1), (4, 2), (0, 4), (1, 4), (2, 4))])
_A_WINS = [1.0 if a > b else 0.0 for a, b in FINAL_KEYS]
_GRIDS = {}


def _grid(e):
    ek = round(round(e / _DE) * _DE, 4)
    g = _GRIDS.get(ek)
    if g is None:
        fin, hal, pw = [], [], []
        for i in range(_NX):
            f, h = _fixed(-_XMAX + i * _DX, ek)
            row = [f.get(k, 0.0) for k in FINAL_KEYS]
            fin.append(row)
            hal.append([h.get(a, 0.0) for a in range(13)])
            pw.append(sum(q for q, w in zip(row, _A_WINS) if w))
        g = _GRIDS[ek] = (fin, hal, pw)
    return g


def _at(x):
    """(index, weight of the next point) for linear interpolation at x."""
    t = (min(_XMAX, max(-_XMAX, x)) + _XMAX) / _DX
    i = min(_NX - 2, int(t))
    return i, t - i


_EZ = [-2.0, -1.0, 0.0, 1.0, 2.0]                # mixture nodes for the side effect's spread
_EW = [math.exp(-z * z / 2) for z in _EZ]
_EW = [w / sum(_EW) for w in _EW]


def _comps(sigma, e, e_sd):
    """Mixture components [(weight, sigma, e)]: sigma is one value or a list of (weight, sigma)."""
    sig = [(1.0, sigma)] if not isinstance(sigma, (list, tuple)) else list(sigma)
    enodes = [(e, 1.0)] if not e_sd else [(e + e_sd * z, w) for z, w in zip(_EZ, _EW)]
    return [(ws * we, sg, ee) for ws, sg in sig for ee, we in enodes]


def _mix(mu, sigma, e, e_sd):
    """Final vector and half vector of the mixture at a given mu."""
    nf = len(FINAL_KEYS)
    F, H = [0.0] * nf, [0.0] * 13
    for wc, sg, ee in _comps(sigma, e, e_sd):
        fin, hal, _ = _grid(ee)
        for z, w in zip(_Z, _W):
            i, f = _at(mu + sg * z)
            w0, w1 = wc * w * (1 - f), wc * w * f
            r0, r1 = fin[i], fin[i + 1]
            for k in range(nf):
                F[k] += w0 * r0[k] + w1 * r1[k]
            h0, h1 = hal[i], hal[i + 1]
            for k in range(13):
                H[k] += w0 * h0[k] + w1 * h1[k]
    return F, H


def solve_mu(map_p, sigma, e, e_sd=0.0):
    """mu such that the mixture's P(A wins the map) = map_p (bisection on the log-odds)."""
    comps = [(wc, sg, _grid(ee)[2]) for wc, sg, ee in _comps(sigma, e, e_sd)]
    target = min(0.995, max(0.005, map_p))
    lo, hi = -4.0, 4.0
    for _ in range(40):
        mid = (lo + hi) / 2
        tot = 0.0
        for wc, sg, pw in comps:
            for z, w in zip(_Z, _W):
                i, f = _at(mid + sg * z)
                tot += wc * w * (pw[i] * (1 - f) + pw[i + 1] * f)
        lo, hi = (mid, hi) if tot < target else (lo, mid)
    return (lo + hi) / 2


def score_vec(map_p, sigma=None, e=None, e_sd=None):
    """Mixture distributions as vectors: (final over FINAL_KEYS, first half over A's 0..12).
    sigma: one spread, or [(weight, spread), ...] (a scale mixture)."""
    sigma = PARAMS["sigma"] if sigma is None else sigma
    e = PARAMS["beta_ct"] if e is None else e
    e_sd = PARAMS["e_sd"] if e_sd is None else e_sd
    mu = solve_mu(map_p, sigma, e, e_sd)
    return _mix(mu, sigma, e, e_sd)


def score_dist(map_p, sigma=None, e=None, e_sd=None):
    """Mixture final-score {(a, b): p} and first-half {a: p} distributions for a map A wins
    with chance map_p."""
    F, H = score_vec(map_p, sigma, e, e_sd)
    return dict(zip(FINAL_KEYS, F)), dict(enumerate(H))


# ---------------------------------------------------------------- markets
TOTAL_LINES = [x + 0.5 for x in range(17, 27)]
HCAP_LINES = [x + 0.5 for x in range(-8, 8)]
TEAM_TOTAL_LINES = [x + 0.5 for x in range(6, 15)]
WT_LINES = [x + 0.5 for x in range(17, 25)]
SERIES_TOTAL_LINES = [x + 0.5 for x in range(38, 71)]
SERIES_HCAP_LINES = [x + 0.5 for x in range(-12, 12)]


def _ln(v, signed=False):
    return (f"{v:+.1f}" if signed else f"{v:.1f}")


def markets_from_dist(final, half, lines=None):
    """{market_key: {outcome: p}} from a final-score distribution (see the module docstring)."""
    lines = lines or {}
    out = {}
    pa = sum(q for (a, b), q in final.items() if a > b)
    out["map_winner"] = {"a": pa, "b": 1 - pa}
    for L in lines.get("total", TOTAL_LINES):
        ov = sum(q for (a, b), q in final.items() if a + b > L)
        out["total:" + _ln(L)] = {"over": ov, "under": 1 - ov}
    for H in lines.get("hcap", HCAP_LINES):
        cv = sum(q for (a, b), q in final.items() if a + H > b)
        out["hcap_a:" + _ln(H, True)] = {"a": cv, "b": 1 - cv}
    for L in lines.get("team_total", TEAM_TOTAL_LINES):
        oa = sum(q for (a, b), q in final.items() if a > L)
        ob = sum(q for (a, b), q in final.items() if b > L)
        out["team_total_a:" + _ln(L)] = {"over": oa, "under": 1 - oa}
        out["team_total_b:" + _ln(L)] = {"over": ob, "under": 1 - ob}
    ot = sum(q for (a, b), q in final.items() if a + b > 24)
    ra = sum(q for (a, b), q in final.items() if a == 13 and b < 12)
    out["reg_1x2"] = {"a": ra, "draw": ot, "b": 1 - ra - ot}
    out["ot"] = {"yes": ot, "no": 1 - ot}
    for L in lines.get("winner_total", WT_LINES):
        d = {"a_over": 0.0, "a_under": 0.0, "b_over": 0.0, "b_under": 0.0}
        for (a, b), q in final.items():
            d[("a_" if a > b else "b_") + ("over" if a + b > L else "under")] += q
        out["winner_total:" + _ln(L)] = d
    h1a = sum(q for a, q in half.items() if a > 6)
    h1d = half.get(6, 0.0)
    out["half1_1x2"] = {"a": h1a, "draw": h1d, "b": 1 - h1a - h1d}
    out["half1_score"] = {f"{a}-{12 - a}": q for a, q in sorted(half.items())}
    out["score"] = {f"{a}-{b}": q for (a, b), q in sorted(final.items(), key=lambda kv: -kv[1])}
    return out


def calibrate_map_p(p, temp=MAP_P_TEMP):
    """The raw predictor's per-map chance, shrunk by the walk-forward temperature."""
    return _sig(temp * _logit(p))


def _final_vec(map_p, map_name=None, team_a=None, team_b=None, tendencies=None, model=None):
    """(final vector over FINAL_KEYS, half vector) from the kernel model, else the race model."""
    if model is None and not isinstance(tendencies, RoundModel):
        model = default_model()
    if isinstance(tendencies, RoundModel):
        model, tendencies = tendencies, None
    if model is not None:
        return model.vec(map_p, map_name)
    sigma, e = adjusted(map_name, team_a, team_b, tendencies)
    return score_vec(map_p, sigma, e)


def map_markets(map_p, map_name=None, team_a=None, team_b=None, tendencies=None, lines=None, model=None):
    """Every round market of one map. map_p: the chance that team A wins the map (it is kept
    exactly). model: a RoundModel (None = default_model(), the race model when history cannot be
    loaded); `tendencies` (a Tendencies) only feeds the race model; a RoundModel passed there is
    used as the model."""
    F, H = _final_vec(map_p, map_name, team_a, team_b, tendencies, model)
    return markets_from_dist(dict(zip(FINAL_KEYS, F)), dict(enumerate(H)), lines)


def adjusted(map_name=None, team_a=None, team_b=None, tendencies=None):
    """(sigma, e) for the race model: population values, or with map / team adjustments."""
    if tendencies is None:
        return PARAMS["sigma"], PARAMS["beta_map"].get(map_name, PARAMS["beta_ct"])
    return tendencies.sigma_e(map_name, team_a, team_b)


def series_markets(map_ps, best_of=3, map_names=None, team_a=None, team_b=None,
                   tendencies=None, lines=None, model=None, decider_factor=None):
    """Series round markets. map_ps: A's chance on each map in play order (len = best_of; the
    unplayed maps' chances are still needed; before the veto pass the flat per-map chance and no
    names). The paths that reach the last map are scaled by decider_factor (default
    DECIDER_FACTOR, BO3 only) and the shorter paths rescaled to keep the total at 1."""
    lines = lines or {}
    names = list(map_names or [None] * len(map_ps))
    need = best_of // 2 + 1
    per = []
    for p, nm in zip(map_ps, names):
        F, _ = _final_vec(p, nm, team_a, team_b, tendencies, model)
        per.append([(k, w) for k, w in zip(FINAL_KEYS, F) if w > 1e-9])
    state = {(0, 0, 0, 0): 1.0}          # (wins_a, wins_b, rounds_a, rounds_b)
    done = {}
    for final in per:
        nxt = {}
        for (wa, wb, ra, rb), q in state.items():
            for (a, b), w in final:
                k = (wa + (a > b), wb + (b > a), ra + a, rb + b)
                tgt = done if (k[0] == need or k[1] == need) else nxt
                tgt[k] = tgt.get(k, 0.0) + q * w
        state = nxt
    c = (DECIDER_FACTOR if best_of == 3 else 1.0) if decider_factor is None else decider_factor
    plast = sum(q for (wa, wb, ra, rb), q in done.items() if wa + wb == best_of)
    if c != 1.0 and 0 < plast < 1:
        short = (1 - c * plast) / (1 - plast)
        done = {k: q * (c if k[0] + k[1] == best_of else short) for k, q in done.items()}
    out = {}
    pa = sum(q for (wa, wb, ra, rb), q in done.items() if wa == need)
    out["series_winner"] = {"a": pa, "b": 1 - pa}
    for L in lines.get("series_total", SERIES_TOTAL_LINES):
        ov = sum(q for (wa, wb, ra, rb), q in done.items() if ra + rb > L)
        out["series_total:" + _ln(L)] = {"over": ov, "under": 1 - ov}
    for H in lines.get("series_hcap", SERIES_HCAP_LINES):
        cv = sum(q for (wa, wb, ra, rb), q in done.items() if ra + H > rb)
        out["series_hcap_a:" + _ln(H, True)] = {"a": cv, "b": 1 - cv}
    for L in [x + 0.5 for x in range(need, best_of)]:
        ov = sum(q for (wa, wb, ra, rb), q in done.items() if wa + wb > L)
        out["maps_played:" + _ln(L)] = {"over": ov, "under": 1 - ov}
    return out


# ---------------------------------------------------------------- the kernel model
def _key_index(a, b):
    """Index in FINAL_KEYS of a final score (OT beyond MAX_OT periods: the last period, same margin)."""
    k = _KEY_INDEX.get((a, b))
    if k is not None:
        return k
    base, d = 12 + 3 * (MAX_OT - 1), abs(a - b)
    return _KEY_INDEX[(base + 4, base + 4 - d) if a > b else (base + 4 - d, base + 4)]


_KEY_INDEX = {k: i for i, k in enumerate(FINAL_KEYS)}


class RoundModel:
    """Empirical final-score (and first-half) distribution conditional on the map chance.
    rows: past maps {"date", "map", "s1", "s2", "p1" (t1's point-in-time raw map chance), "h1"
    (t1's first-half rounds or None)}, as history_rows() gives them; as_of keeps rows dated before
    it. The rows' chances are moved to the calibrated level (calibrate_map_p), so map_p is passed
    at the calibrated / published level (props_series' slot chances are)."""

    def __init__(self, rows, as_of=None, h=KERNEL_H, omega=KERNEL_OMEGA):
        self.h, self.omega = h, omega
        self.pts = []
        for r in rows:
            if as_of is not None and r["date"] >= as_of:
                continue
            if r.get("s1") is None or r.get("p1") is None:
                continue
            l = MAP_P_TEMP * _logit(r["p1"])     # calibrated level, as map_p is passed
            h1 = r.get("h1")
            self.pts.append((l, _key_index(r["s1"], r["s2"]), r["map"], h1))
            self.pts.append((-l, _key_index(r["s2"], r["s1"]), r["map"], None if h1 is None else 12 - h1))
        self.n = len(self.pts) // 2

    def vec(self, map_p, map_name=None, pin=True):
        """(final vector over FINAL_KEYS, half vector over A's first-half rounds 0..12)."""
        l = _logit(min(0.995, max(0.005, map_p)))
        F, H = [0.0] * len(FINAL_KEYS), [0.0] * 13
        i2 = 1.0 / (2 * self.h * self.h)
        for li, k, m, h1 in self.pts:
            d2 = (li - l) * (li - l) * i2
            if d2 > 12:
                continue
            w = math.exp(-d2) * (1 + self.omega if map_name is not None and m == map_name else 1.0)
            F[k] += w
            if h1 is not None:
                H[h1] += w
        s, sh = sum(F), sum(H)
        if not s:
            return score_vec(map_p)
        F = [f / s for f in F]
        H = [x / sh for x in H] if sh else score_vec(map_p)[1]
        if pin:
            pa = sum(f for f, w in zip(F, _A_WINS) if w)
            if 0 < pa < 1:
                F = [f * (map_p / pa if w else (1 - map_p) / (1 - pa)) for f, w in zip(F, _A_WINS)]
        return F, H


_DEFAULT = []


def default_model():
    """The RoundModel over every S/A map with round scores (built once a process), or None
    when the cached pages or the rated history cannot be read (the race model is used then)."""
    if not _DEFAULT:
        try:
            _DEFAULT.append(RoundModel(history_rows()))
        except Exception as e:   # no cache, no history: the structural fallback
            print(f"note: props_rounds history unavailable ({type(e).__name__}: {e}); race model",
                  file=sys.stderr)
            _DEFAULT.append(None)
    return _DEFAULT[0]


def history_rows():
    """Every finished S/A map with round scores, with t1's point-in-time map chance:
    {"match_id", "date", "tier", "bo", "idx", "map", "t1", "t2", "s1", "s2", "side1", "side2",
    "ot", "first1", "h1", "p1", "ps1"}. Rounds: viewer/events.discover over every cached event
    page (its calendar-year window lifted for the call); map chances: the predictor on
    model/backtest.build_dataset's point-in-time inputs (pool_map_probs_exact, the raw BO3 level;
    a map outside the pool gets the flat per-map chance). Raw level: calibrate_map_p shrinks it."""
    import backtest
    import events
    import predictor
    orig = events.in_window
    events.in_window = lambda sd, today: True
    try:
        evs = events.discover()
    finally:
        events.in_window = orig
    pred = {}
    for r in backtest.build_dataset(backtest.load_matches(), backtest.load_lower()):
        m = r["match"]
        pred.setdefault((m["date"], frozenset((m["team_a"], m["team_b"]))), (m, r["input"]))
    out = []
    for e in evs:
        for mt in e["matches"]:
            if not mt["finished"] or not mt["t1"] or not mt["t2"] or not mt["maps"]:
                continue
            hit = pred.get((mt["day"], frozenset((mt["t1"], mt["t2"]))))
            if not hit:
                continue
            m, inp = hit
            res = predictor.predict_match(inp)
            flip = m["team_a"] != mt["t1"]
            pool = res.get("pool_map_probs_exact") or {}
            for i, mp in enumerate(mt["maps"]):
                if mp["s1"] is None:
                    continue
                pa = pool.get(mp["map"])
                if pa is None:
                    pa = predictor.flat_map_prob(res["p_a_exact"], 3)
                f = mp.get("first1")
                h1 = (mp["side1"] or {}).get(f) if f in ("ct", "t") else None
                out.append({"match_id": m["match_id"], "date": m["date"], "tier": m.get("tier"),
                            "bo": m["best_of"], "idx": i, "map": mp["map"], "t1": mt["t1"], "t2": mt["t2"],
                            "s1": mp["s1"], "s2": mp["s2"], "side1": mp["side1"], "side2": mp["side2"],
                            "ot": mp["ot"], "first1": f, "h1": h1, "p1": 1 - pa if flip else pa,
                            "ps1": 1 - res["p_a_exact"] if flip else res["p_a_exact"]})
    out.sort(key=lambda r: (r["date"], r["match_id"], r["idx"]))
    return out


# ---------------------------------------------------------------- tendencies (point in time)
def _side_rounds(mp, as_t1):
    """(ct_won, ct_played, t_won, t_played) in regulation for one team, or None."""
    s1, s2 = mp.get("side1") or {}, mp.get("side2") or {}
    if not s1 or not s2 or mp.get("s1") is None:
        return None
    me, op = (s1, s2) if as_t1 else (s2, s1)
    ctp, tp = me.get("ct", 0) + op.get("t", 0), me.get("t", 0) + op.get("ct", 0)
    if ctp == 0 or tp == 0:
        return None
    return me.get("ct", 0), ctp, me.get("t", 0), tp


class Tendencies:
    """Team and map round tendencies from past map rows, each {"date", "map", "t1", "t2", "s1",
    "s2", "side1", "side2"} plus optional "exp_total" (the population model's expected total
    rounds for that map, which closeness is measured against). Point in time: build it from
    rows dated before the match (`as_of` skips rows on or after that date), or `add` rows day
    by day after reading a day's features (the walk-forward does that).
      beta_map[map]   pooled CT edge, half of logit(CT round rate), shrunk to the all-map edge
                      by n_maps / (n_maps + k_map)
      tilt[team]      half of (logit CT rate - logit T rate) beyond the maps' edges, shrunk by
                      n / (n + k_tilt), times params["tilt_w"]
      close[team]     sum of (total - exp_total) / (n + k_close); close_map likewise (k_map)"""

    def __init__(self, rows=(), as_of=None, params=None):
        self.P = dict(PARAMS, **(params or {}))
        self.ct = [0, 0]                 # CT rounds won, played (all maps)
        self.bym = {}                    # map -> [CT won, CT played]
        self.side = {}                   # team -> [ct_w, ct_p, t_w, t_p, n, maps list]
        self.close_t, self.close_m = {}, {}
        for r in rows:
            if as_of is None or r["date"] < as_of:
                self.add(r)

    def add(self, r):
        sr, o = _side_rounds(r, True), _side_rounds(r, False)
        if sr is not None:
            m = self.bym.setdefault(r["map"], [0, 0])
            m[0] += sr[0] + o[0]
            m[1] += sr[1] + o[1]
            self.ct[0] += sr[0] + o[0]
            self.ct[1] += sr[1] + o[1]
            for team, s in ((r["t1"], sr), (r["t2"], o)):
                d = self.side.setdefault(team, [0, 0, 0, 0, 0, {}])
                for i in range(4):
                    d[i] += s[i]
                d[4] += 1
                d[5][r["map"]] = d[5].get(r["map"], 0) + 1
        if r.get("exp_total") is not None and r.get("s1") is not None:
            res = (r["s1"] + r["s2"]) - r["exp_total"]
            for team in (r["t1"], r["t2"]):
                c = self.close_t.setdefault(team, [0.0, 0])
                c[0] += res
                c[1] += 1
            c = self.close_m.setdefault(r["map"], [0.0, 0])
            c[0] += res
            c[1] += 1

    def base(self):
        return 0.5 * _logit(self.ct[0] / self.ct[1]) if self.ct[1] else self.P["beta_ct"]

    def beta(self, map_name):
        base = self.base()
        m = self.bym.get(map_name)
        if not m or not m[1]:
            return base
        n = m[1] / 24.0
        return base + n / (n + self.P["k_map"]) * (0.5 * _logit(m[0] / m[1]) - base)

    def tilt(self, team):
        d = self.side.get(team)
        if not d or not d[4]:
            return 0.0
        exp = sum(self.beta(mn) * k for mn, k in d[5].items()) / d[4]
        raw = 0.5 * (_logit((d[0] + 1) / (d[1] + 2)) - _logit((d[2] + 1) / (d[3] + 2))) - exp
        return self.P.get("tilt_w", 1.0) * d[4] / (d[4] + self.P["k_tilt"]) * raw

    def close(self, team):
        c = self.close_t.get(team)
        return c[0] / (c[1] + self.P["k_close"]) if c else 0.0

    def close_map(self, map_name):
        c = self.close_m.get(map_name)
        return c[0] / (c[1] + self.P["k_map"]) if c else 0.0

    def sigma_e(self, map_name, team_a, team_b):
        """(sigma, e) for team_a vs team_b on map_name (map_name None: the all-map edge)."""
        e = (self.beta(map_name) if map_name else self.base()) + self.tilt(team_a) + self.tilt(team_b)
        c = self.close(team_a) + self.close(team_b) + (self.close_map(map_name) if map_name else 0.0)
        k = math.exp(-self.P["gamma"] * c)
        sg = self.P["sigma"]
        return ([(w, x * k) for w, x in sg] if isinstance(sg, (list, tuple)) else sg * k), e


# ---------------------------------------------------------------- odds math and ratings
try:   # agent A's shared odds math
    from props_series import ev, limit_decimal  # noqa: F401
except Exception:   # private fallback, only if edge/props_series.py cannot be imported
    def ev(p, decimal):
        """Expected profit per 1 unit staked at decimal odds, if p is the true chance."""
        return p * float(decimal) - 1.0

    def limit_decimal(p, edge_needed):
        """The worst decimal price still worth taking: EV per unit >= edge_needed at chance p."""
        return (1.0 + edge_needed) / p


# Per family: the central EV needed for amber, and for green the probability haircut and the EV
# needed at the low end (p - band). green None = this family is never green on current evidence.
# From the walk-forward (docs/research/props-rounds-2026-11-09.md, "Limit-price rules").
FAMILY_RULES = {
    "total":        {"amber": 0.06, "green": None, "why": "base-rate market: the model is the population rate"},
    "team_total":   {"amber": 0.06, "green": None, "why": "untested; follows totals"},
    "series_total": {"amber": 0.06, "green": None, "why": "base-rate market; model = population"},
    "ot":           {"amber": 0.08, "green": None, "why": "long odds; model over-states OT for 70%+ favourites"},
    "reg_1x2":      {"amber": 0.08, "green": None, "why": "carries the OT leg"},
    "hcap_a":       {"amber": 0.04, "green": None, "why": "map chance -> margin link holds; vs a real book unproven"},
    "series_hcap_a": {"amber": 0.06, "green": None, "why": "untested; built from map handicaps"},
    "winner_total": {"amber": 0.05, "green": None, "why": "correlation of winner and total; mixed sides in test"},
    "half1_1x2":    {"amber": 0.03, "green": (0.03, 0.02), "why": "first half far less one-sided than the map; green only on the map underdog's half"},
    "score":        {"amber": 0.10, "green": None, "why": "exact score, high variance, untested"},
    "half1_score":  {"amber": 0.10, "green": None, "why": "exact score, high variance, untested"},
    "map_winner":   {"amber": None, "green": None, "why": "props_series owns map winners"},
    "series_winner": {"amber": None, "green": None, "why": "props_series owns it"},
    "maps_played":  {"amber": None, "green": None, "why": "props_series owns it"},
}


def rate(market_key, outcome, p, decimal_odds, map_p_a=None):
    """Green / amber / red for one outcome at one price, with its limit prices (decimal odds).
    p: this module's probability of the outcome; map_p_a: team A's map chance (the OT rule and
    the first-half underdog rule need it; without it neither red-by-rule nor green applies)."""
    fav_p = None if map_p_a is None else max(map_p_a, 1 - map_p_a)
    dog = None if map_p_a is None else ("b" if map_p_a >= 0.5 else "a")
    fam = market_key.split(":")[0]
    rule = FAMILY_RULES.get(fam, {"amber": 0.10, "green": None, "why": "unknown family"})
    e = ev(p, decimal_odds) if p > 0 else -1.0
    out = {"family": fam, "ev": e, "limit_amber": None, "limit_green": None, "why": rule["why"]}
    if rule["amber"] is None or p <= 0.02 or p >= 0.98:
        out["rating"] = "red"
        return out
    if fam in ("ot", "reg_1x2") and fav_p is not None and fav_p >= 0.7 and outcome in ("yes", "draw"):
        out.update(rating="red", why="model over-states OT when the favourite is 70%+ (8.0% seen vs 10.9%)")
        return out
    out["limit_amber"] = limit_decimal(p, rule["amber"])
    if rule["green"] and (fam != "half1_1x2" or outcome == dog):
        band, need = rule["green"]
        if p - band > 0:
            out["limit_green"] = limit_decimal(p - band, need)
    if out["limit_green"] and decimal_odds >= out["limit_green"]:
        out["rating"] = "green"
    elif decimal_odds >= out["limit_amber"]:
        out["rating"] = "amber"
    else:
        out["rating"] = "red"
    return out


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(description="Round markets of one map (props research).")
    ap.add_argument("map_p", type=float, help="team A's chance to win the map")
    ap.add_argument("--map")
    ap.add_argument("--race", action="store_true", help="the race model only (no history)")
    a = ap.parse_args(argv)
    if a.race:
        _DEFAULT.append(None)
    m = map_markets(a.map_p, a.map)
    for k in ("map_winner", "reg_1x2", "ot", "total:20.5", "total:21.5", "total:22.5", "hcap_a:-2.5",
              "hcap_a:-3.5", "hcap_a:+3.5", "half1_1x2", "winner_total:21.5"):
        print(f"{k:20s}", {o: round(v, 4) for o, v in m[k].items()})
    return 0


if __name__ == "__main__":
    sys.exit(main())
