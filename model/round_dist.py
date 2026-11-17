#!/usr/bin/env python3
"""
round_dist.py -- the round model: the exact final-score distribution of one CS2 map given the chance
that team A wins it. One implementation, shared by the simulator (model/sim.py) and the props
pricer (props/props_rounds.py, which imports everything below back). Moved here from
props/props_rounds.py on 2026-11-10 so model/ never imports edge/; the numbers are unchanged.
Research and evidence: docs/research/props-rounds-2026-11-09.md. Stdlib only, no network, no write.

  RoundModel (the default, `default_model()`): the empirical score distribution conditional on
    the map chance. For a target map chance p (calibrated level) it weights every past S/A map (and
    its mirror, the teams swapped) by a Gaussian kernel on |logit p_i - logit p| (p_i the past
    map's point-in-time chance, calibrated by MAP_P_TEMP; bandwidth KERNEL_H = 0.20), doubles
    the weight of maps on the same map (OMEGA = 1), and then rescales the winning and losing
    halves of the distribution so P(A wins) = p exactly ("pinning"). The past maps' p_i are the
    predictor's point-in-time per-map chances (`history_rows`). It needs the cached Liquipedia
    pages in data/raw/ (round scores) and the rated history (map chances); built once a process
    (~35 s), then a few ms a map.
  Race model (the fallback, `score_vec`): every round a coin with team A's log-odds x + e on its
    CT half and x - e on its T half, x = mu + sigma * z a normal scale mixture, mu solved so
    P(A wins) = map_p; race to 13, 12-12 to MR3 overtime (first to 4 per 6-round period).
    Structural, needs no history; under-states overtime and 13-11 by 1 to 3 points (doc).

  markets_from_dist(final, half, lines) reads every per-map round market off one distribution
  (keys: props/props_rounds.py's docstring). Growth: none stored; the kernel holds one point per
  past S/A map (x2 mirrored), in memory only.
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
    "ot", "first1", "h1", "p1", "ps1"}. Rounds: collectors/events.discover over every cached event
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
