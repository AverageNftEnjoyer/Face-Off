#!/usr/bin/env python3
"""
sim.py -- the match simulator (rotobot gap plan A2, docs/architecture/simulator.md): one 10,000-run
Monte Carlo of a published call that yields every market from the same run, checked against the
closed forms it is built from. Not a second model: it plays the champion's own numbers, so the sim
and the closed form agree by construction and the cross-check only proves the plumbing. Stdlib only,
no network, no database, no write. Nothing here reaches the site yet (C1 cards / C2 replay later).

ONE ENGINE (every number comes from the published model; nothing is re-estimated here)
  call     the published call: best-of, the published series P(A) for that best-of (calibrated, as the
           page shows it: p for BO3, pf for BO1 / BO5) and the per-slot map shape. Built from a page /
           bundle match (call_from_pred), a predictor.predict_match result plus the calibration in
           force (call_from_result), or an engine input (call_from_input runs predict_match). Roster,
           form, H2H, stakes: whatever predict_match folds into p, the sim inherits through p.
  slots    method "point" (default: the point veto's per-map chances vp / p5, the page's own; the page's
           score split is published_split, this same math, so a card always matches the page) or "flat"
           (one per-map chance on every map, as edge/props_series.py and the price sheet price; the
           evidence in docs/research/props-series-maps-2026-11-09.md). Shifted by one logit constant c so
           the series P(A) with the shock equals the published p (predictor.correlated_scorelines' bisection).
  shock    predictor.CONFIG["series_sigma"]: one match-day logit shock per simulated series, drawn
           uniformly from predictor's SHOCK_NODES equal-weight quantile nodes (the very nodes the
           closed form integrates on), added to every map. Links the maps: more sweeps, fewer deciders.
  rounds   per played map, the final round score is drawn from the round model (model/round_dist.py:
           the empirical score distribution conditional on the map chance, RoundModel; the race model
           when no history), at that slot's chance given it is played, conditional on the drawn map
           winner. So the winner / total / margin of a map are joined as the round model joins them,
           the maps of a series are joined through their winners, and the per-map round markets equal
           the closed form exactly in expectation. First-half markets are not simulated (the round
           model's half distribution is not joined to the final score): they stay closed form.

MARKETS (simulate(...)["markets"]; outcomes of one market sum to 1; "a" is t1, scores are a's maps first)
  series-level keys are edge/props_series.py's: series, score, maps_total:<L>, maps_hcap:<a|b>:-<h>,
  at_least_one_map:<a|b>, map:<k> (given played), map_played:<k> (k > need). Per played map k, every
  key of edge/props_rounds.py's map_markets prefixed "r<k>:" (r1:total:21.5, r1:hcap_a:-3.5, r1:ot,
  r1:reg_1x2, r1:team_total_a:10.5, r1:winner_total:21.5, r1:score, r1:map_winner), given the map is
  played; and the series round markets series_total:<L>, series_hcap_a:<H>. sheet_key() maps a key to
  edge/props_sheet.py's canonical key (kind@m<k>[line]) where the sheet prices that market.

CROSS-CHECK (cross_check): every outcome of every market has a closed form here (exact()); the sim
  must agree within TOLERANCE (2 pp, the plan's rule). A gap counts as a disagreement only when it is
  also more than NOISE_Z standard errors of the sim's estimate (at n = 10,000 an unconditional market's
  standard error is at most 0.5 pp, so 2 pp is the binding rule there; a conditional market such as
  map 3, played in ~40% of runs, has fewer runs behind it and the z clause keeps sampling noise from
  failing the build). checks/sim_check.py runs it on a sample of the bundle's matches.

CARD (card): the C1 numbers for one outcome: model %, the de-vigged price's "market needs %" (when a
  price is given), "X of N sims", and the shared limit price + Green / Monitor / Pass (model/price_rules.py,
  the price sheet's SAFETY and rate; no pass / fail at a fixed number). TYPICAL (simulate(...)["typical"]): the most
  typical series of the run for the C2 replay: the modal series score, its modal map-winner path,
  the point veto's maps, and the modal round score of each map on that path.

GROWTH  per call: a run is ~10,000 x maps draws in memory (~0.1 s); output is bounded by the market
  lines (a few hundred outcomes). Nothing stored.
"""
import bisect
import hashlib
import math
import os
import random
import sys
from collections import Counter

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402,F401  (puts every code folder on sys.path)
import calibration as CAL  # noqa: E402
import predictor as PR  # noqa: E402
import price_rules as RULES  # noqa: E402
import round_dist as RD  # noqa: E402

N_SIMS = 10000
TOLERANCE = 0.02          # sim vs closed form, per outcome (rotobot plan A2)
NOISE_Z = 5.0             # ... and a gap must also exceed this many standard errors to count
BO_LINES = {3: (2.5,), 5: (3.5, 4.5)}        # edge/props_series.py BO_LINES / BO_HCAPS
BO_HCAPS = {3: (1.5,), 5: (1.5, 2.5)}
HALF_KEYS = ("half1_1x2", "half1_score")    # not simulated (see the docstring)
_VCODE = "0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ"   # the page's DATA.vmaps codes


def _sg(x):
    return 1.0 / (1.0 + math.exp(-x)) if x >= 0 else math.exp(x) / (1.0 + math.exp(x))


def _lg(p):
    p = min(max(p, 1e-12), 1 - 1e-12)
    return math.log(p / (1.0 - p))


# ---- the call ---------------------------------------------------------------------------------
def _veto_maps(code, vmaps):
    """A page veto code ('a0b1A3B6A5B4D2': picks upper case, D the decider) -> the played maps in order."""
    out = []
    for i in range(0, len(code or "") - 1, 2):
        if code[i] in "ABD" and code[i + 1] in _VCODE and _VCODE.index(code[i + 1]) < len(vmaps or []):
            out.append(vmaps[_VCODE.index(code[i + 1])])
    return out


def _call(bo, target, shape, names, method, t1=None, t2=None, reliability=None):
    if bo not in (1, 3, 5):
        raise ValueError(f"best-of {bo} is not simulated (1, 3 or 5)")
    if target is None or not 0.0 < float(target) < 1.0:
        raise ValueError("the call has no series chance for its best-of")
    if bo == 1 or method == "flat" or not shape or len(shape) != bo:
        slots, used = [0.0] * bo, "flat"
    else:
        slots, used = [_lg(x) for x in shape], "point"
    names = list(names or [])[:bo]
    return {"bo": bo, "target": float(target), "slots": slots, "method": used,
            "veto_maps": names + [None] * (bo - len(names)),
            "round_names": names + [None] * (bo - len(names)) if used == "point" else [None] * bo,
            "t1": t1, "t2": t2, "reliability": reliability}


def call_from_pred(match, vmaps=None, method="point"):
    """A bundle / page match {"bo", "t1", "t2", "pred"} (or a bare BO3 pred) -> the call. `vmaps` is
    DATA.vmaps (only needed to name the BO1 / BO5 veto's maps)."""
    pred = match.get("pred", match)
    bo = int(match.get("bo") or 3) if "pred" in match else 3
    pf = pred.get("pf") or [None, None]
    target = {1: pf[0], 3: pred.get("p"), 5: pf[1] if len(pf) > 1 else None}.get(bo)
    # v4 separates latent map parameters from published, given-played marginals.
    # Feeding the latter back into the simulator would apply the shock and
    # reach conditioning twice. Older bundles only carry the latent vp / p5.
    shape = {3: pred.get("ls", pred.get("vp")),
             5: pred.get("l5", pred.get("p5"))}.get(bo)
    names = {3: pred.get("vm"), 5: pred.get("m5") or _veto_maps(pred.get("v5"), vmaps),
             1: _veto_maps(pred.get("v1"), vmaps)[-1:]}.get(bo)
    return _call(bo, target, shape, names, method, match.get("t1"), match.get("t2"), pred.get("r"))


def call_from_result(result, best_of=3, cal=None, method="point", t1=None, t2=None):
    """A predictor.predict_match result -> the call, its series chance mapped by the calibration
    version `cal` (None: calibration.in_force(), what the publish path applies)."""
    cal = CAL.in_force() if cal is None else cal
    raw = {1: result["p_a_bo1_exact"], 3: result["p_a_exact"], 5: result["p_a_bo5_exact"]}[best_of]
    v5 = result.get("veto_bo5") or {}
    shape = {3: result.get("map_probs_exact"), 5: v5.get("map_probs_exact")}.get(best_of)
    names = {3: result.get("veto_maps"), 5: v5.get("maps"),
             1: (result.get("veto_bo1") or {}).get("maps")}.get(best_of)
    return _call(best_of, CAL.apply(cal, raw), shape, names, method, t1, t2,
                 (result.get("reliability") or "M")[:1])


def call_from_input(engine_input, best_of=3, method="point", cal=None):
    """A predictor engine input -> predict_match -> the call (the champion config in force is the
    caller's: champion.apply_in_force() on the publish path)."""
    r = PR.predict_match(engine_input)
    return call_from_result(r, best_of, cal, method, engine_input.get("team_a"), engine_input.get("team_b"))


def as_call(x, method="point", vmaps=None, best_of=3):
    if "target" in x and "slots" in x:
        return x
    if "pred" in x or ("p" in x and "vp" in x):
        return call_from_pred(x, vmaps, method)
    if "p_a_exact" in x:
        return call_from_result(x, best_of, None, method)
    return call_from_input(x, best_of, method)


# ---- the published score split (the page: viewer/build_viewer.compact) ------------------------
def split_resolves(result):
    """Whether a predict_match result's score split is re-solved by published_split: the point veto
    with the shared shock on (the "dist" veto mixture keeps its own split, rescaled)."""
    return bool(PR.CONFIG.get("series_sigma")) and result.get("veto_dist") is None


def published_split(p_maps, p_published, sigma=None):
    """The published series-score split (a's wins by margin, then b's) at the published, calibrated
    chance: predictor.correlated_scorelines on the point veto's raw map chances, its shift re-solved
    at p_published. Owner, 2026-11-10: the page uses the simulator's math, so the page's split equals
    exact(prepare(call_from_pred(match, method="point")))["score"] and a card always matches the page.
    The series winner is p_published exactly; only the split moves (vs the old rescale of the raw split)."""
    sigma = PR.CONFIG.get("series_sigma", 0.0) if sigma is None else sigma
    return published_maps(list(p_maps), p_published, sigma)["score"]


# ---- the closed form --------------------------------------------------------------------------
def _nodes(bo, sigma):
    return PR._shock_nodes(sigma) if bo > 1 and sigma and sigma > 0 else [0.0]


def _shift(slots, target, zs):
    """c with mean_z P(a wins | slots + c + z) = target: correlated_scorelines' own bisection."""
    if len(slots) == 1:
        return _lg(target) - slots[0] if zs == [0.0] else _bisect(lambda c: sum(_sg(slots[0] + c + z) for z in zs) / len(zs), target)
    return _bisect(lambda c: PR._mixed_win(slots, c, zs), target)


def _bisect(win, target):
    t = min(max(target, 1e-9), 1 - 1e-9)
    lo, hi = -40.0, 40.0
    for _ in range(200):
        mid = (lo + hi) / 2.0
        if win(mid) < t:
            if mid == lo:
                break
            lo = mid
        else:
            if mid == hi:
                break
            hi = mid
        if hi - lo < 1e-11:
            break
    return (lo + hi) / 2.0


def _paths(bo):
    """Every map-winner sequence of a best-of (True = a wins that map), ending when a side has need."""
    need = (bo + 1) // 2
    out = []

    def go(seq, wa, wb):
        if wa == need or wb == need:
            out.append(tuple(seq))
            return
        go(seq + [True], wa + 1, wb)
        go(seq + [False], wa, wb + 1)
    go([], 0, 0)
    return out


def _round_vec(model, p, name):
    if model is None:
        return RD.score_vec(p)[0]
    return model.vec(p, name)[0]


def _winner_state(call, sigma):
    """The finite winner paths shared by publication and the simulator; no round model or I/O."""
    bo, slots = call["bo"], call["slots"]
    zs = _nodes(bo, sigma)
    c = _shift(slots, call["target"], zs)
    P = [[_sg(L + c + z) for L in slots] for z in zs]
    paths = _paths(bo)
    pp = {}
    for path in paths:
        tot = 0.0
        for row in P:
            q = 1.0
            for k, w in enumerate(path):
                q *= row[k] if w else 1.0 - row[k]
            tot += q
        pp[path] = tot / len(P)
    # Match correlated_scorelines' final rounding correction to the target.
    # The correction is normally below 1e-12, and applying it to paths keeps
    # their marginals and scorelines part of the same joint distribution.
    need = (bo + 1) // 2
    wa = sum(v for pa, v in pp.items() if sum(pa) == need)
    if 0.0 < wa < 1.0:
        pp = {pa: v * (call["target"] / wa if sum(pa) == need
                      else (1.0 - call["target"]) / (1.0 - wa)) for pa, v in pp.items()}
    scores = [0.0] * (bo + 1)
    for pa, v in pp.items():
        i = len(pa) - need if sum(pa) == need else bo - (len(pa) - need)
        scores[i] += v
    played = [sum(v for pa, v in pp.items() if len(pa) > k) for k in range(bo)]
    won = [sum(v for pa, v in pp.items() if len(pa) > k and pa[k]) for k in range(bo)]
    m = [won[k] / played[k] if played[k] > 1e-15 else _sg(slots[k] + c) for k in range(bo)]
    return {"sigma": sigma, "shift": c, "nodes": zs, "P": P, "paths": pp,
            "played": played, "won": won, "map_p": m, "score": scores}


def published_maps(p_maps, p_published, sigma=None, pool=None, anchor=None):
    """Published slot marginals and hypothetical forced-play named-map chances.

    p_maps are the latent, pre-shock map parameters, not already integrated
    marginals. One shift makes the shared-shock joint distribution reproduce
    the published series chance. map_p conditions each slot on it being played;
    pool_p instead asks about playing a named map regardless of series reach.
    A pool supplied at another format's level is aligned by anchor=(map, slot),
    preserving its relative map logits without borrowing another format's odds.
    Pure and bounded: at most five slots and seven pool maps, no round model.
    """
    bo = len(p_maps)
    if bo not in (1, 3, 5):
        raise ValueError("published map chances require 1, 3 or 5 map parameters")
    sigma = PR.CONFIG.get("series_sigma", 0.0) if sigma is None else float(sigma)
    slots = [_lg(p) for p in p_maps]
    out = _winner_state({"bo": bo, "slots": slots, "target": float(p_published)}, sigma)
    offset = 0.0
    if anchor is not None and pool and anchor[0] in pool:
        offset = slots[anchor[1]] - _lg(pool[anchor[0]])
    out["pool_p"] = {name: sum(_sg(_lg(p) + offset + out["shift"] + z) for z in out["nodes"]) / len(out["nodes"])
                     for name, p in (pool or {}).items()}
    return out


def prepare(call, sigma=None, round_model="default"):
    """Everything both the sim and the closed form read: the map chances per shock node, each path's
    chance, each slot's chance given it is played and its round-score distribution split by winner."""
    sigma = PR.CONFIG.get("series_sigma", 0.0) if sigma is None else float(sigma)
    if isinstance(round_model, str):
        round_model = RD.default_model()
    out = _winner_state(call, sigma)
    bo, m = call["bo"], out["map_p"]
    rounds = []                       # per slot: (keys a wins, probs | a wins, keys b wins, probs | b wins)
    for k in range(bo):
        F = _round_vec(round_model, m[k], call["round_names"][k])
        ka = [(key, f) for key, f in zip(RD.FINAL_KEYS, F) if key[0] > key[1] and f > 0]
        kb = [(key, f) for key, f in zip(RD.FINAL_KEYS, F) if key[1] > key[0] and f > 0]
        sa, sb = sum(f for _, f in ka) or 1.0, sum(f for _, f in kb) or 1.0
        rounds.append(([x for x, _ in ka], [f / sa for _, f in ka], [x for x, _ in kb], [f / sb for _, f in kb]))
    return dict(out, call=call, rounds=rounds,
                round_model="kernel" if round_model is not None else "race")


def _dist_markets(bo, scores, played, won, per_map, s_tot, s_mar, lines=None):
    """Every market from the shared distributions (sim or closed form read through this one function).
    scores {(i, j): p}; played / won per slot; per_map[k] {(a, b): p | played}; s_tot / s_mar the
    series' total rounds and a-minus-b rounds {value: p}."""
    lines = lines or {}
    need = (bo + 1) // 2
    out = {"series": {"a": sum(v for (i, j), v in scores.items() if i > j)}}
    out["series"]["b"] = 1.0 - out["series"]["a"]
    order = sorted(scores, key=lambda k: (-(k[0] - k[1]), -k[0]))
    out["score"] = {f"{i}-{j}": scores[(i, j)] for i, j in order}
    if bo > 1:
        n_maps = Counter()
        for (i, j), v in scores.items():
            n_maps[i + j] += v
        for L in BO_LINES[bo]:
            over = sum(v for n, v in n_maps.items() if n > L)
            out[f"maps_total:{L}"] = {"over": over, "under": 1.0 - over}
        for h in BO_HCAPS[bo]:
            a_cov = sum(v for (i, j), v in scores.items() if i - j > h)
            b_cov = sum(v for (i, j), v in scores.items() if j - i > h)
            out[f"maps_hcap:a:-{h}"] = {"a": a_cov, "b": 1.0 - a_cov}
            out[f"maps_hcap:b:-{h}"] = {"b": b_cov, "a": 1.0 - b_cov}
        b_sweep, a_sweep = scores.get((0, need), 0.0), scores.get((need, 0), 0.0)
        out["at_least_one_map:a"] = {"yes": 1.0 - b_sweep, "no": b_sweep}
        out["at_least_one_map:b"] = {"yes": 1.0 - a_sweep, "no": a_sweep}
    for k in range(bo):
        if played[k] <= 0:
            continue
        pa = won[k] / played[k]
        out[f"map:{k + 1}"] = {"a": pa, "b": 1.0 - pa}
        if k >= need:
            out[f"map_played:{k + 1}"] = {"yes": played[k], "no": 1.0 - played[k]}
        for key, v in RD.markets_from_dist(per_map[k], {}, lines).items():
            if key not in HALF_KEYS:
                out[f"r{k + 1}:{key}"] = v
    for L in lines.get("series_total", RD.SERIES_TOTAL_LINES):
        ov = sum(v for t, v in s_tot.items() if t > L)
        out["series_total:" + RD._ln(L)] = {"over": ov, "under": 1.0 - ov}
    for H in lines.get("series_hcap", RD.SERIES_HCAP_LINES):
        cv = sum(v for d, v in s_mar.items() if d + H > 0)
        out["series_hcap_a:" + RD._ln(H, True)] = {"a": cv, "b": 1.0 - cv}
    return out


def _conv(a, b):
    out = {}
    for x, p in a.items():
        for y, q in b.items():
            out[x + y] = out.get(x + y, 0.0) + p * q
    return out


def exact(prep, lines=None):
    """The closed form of every market. The series score is predictor.correlated_scorelines itself
    (the published score split's function); each played map's round distribution is the round model's
    at that slot's chance given played; series round totals convolve them along every winner path."""
    call = prep["call"]
    bo, need = call["bo"], (call["bo"] + 1) // 2
    sl = prep["score"]
    keys = [(need, j) for j in range(need)] + [(i, need) for i in range(need - 1, -1, -1)]
    scores = dict(zip(keys, sl))
    per_map, cond = [], []
    for k in range(bo):
        p = prep["map_p"][k]
        ka, fa, kb, fb = prep["rounds"][k]
        d = {key: p * f for key, f in zip(ka, fa)}
        d.update({key: (1.0 - p) * f for key, f in zip(kb, fb)})
        per_map.append(d)
        cond.append(({}, {}, {}, {}))
        for key, f in zip(ka, fa):
            cond[k][0][key[0] + key[1]] = cond[k][0].get(key[0] + key[1], 0.0) + f
            cond[k][1][key[0] - key[1]] = cond[k][1].get(key[0] - key[1], 0.0) + f
        for key, f in zip(kb, fb):
            cond[k][2][key[0] + key[1]] = cond[k][2].get(key[0] + key[1], 0.0) + f
            cond[k][3][key[0] - key[1]] = cond[k][3].get(key[0] - key[1], 0.0) + f
    s_tot, s_mar = {}, {}
    for path, q in prep["paths"].items():
        t, d = {0: 1.0}, {0: 1.0}
        for k, w in enumerate(path):
            t = _conv(t, cond[k][0] if w else cond[k][2])
            d = _conv(d, cond[k][1] if w else cond[k][3])
        for x, v in t.items():
            s_tot[x] = s_tot.get(x, 0.0) + q * v
        for x, v in d.items():
            s_mar[x] = s_mar.get(x, 0.0) + q * v
    return _dist_markets(bo, scores, prep["played"], prep["won"], per_map, s_tot, s_mar, lines)


# ---- the simulation ---------------------------------------------------------------------------
def _seed(call):
    key = repr((call["bo"], round(call["target"], 12), [round(x, 12) for x in call["slots"]], call.get("t1"), call.get("t2")))
    return int(hashlib.sha256(key.encode()).hexdigest()[:12], 16)


def simulate(match, n=N_SIMS, seed=None, sigma=None, round_model="default", method="point", lines=None,
             vmaps=None, best_of=3):
    """One run of n simulated series -> every market, its counts, the closed form, the cross-check and
    the most typical series. `match`: a call, a bundle / page match (or bare pred), a predict_match
    result, or an engine input. round_model: "default" (RoundModel over the history, built once a
    process; the race model when the history cannot be read), None (the race model) or a RoundModel.
    seed None: derived from the call, so a call always gives the same run."""
    call = as_call(match, method, vmaps, best_of)
    prep = prepare(call, sigma, round_model)
    bo, need = call["bo"], (call["bo"] + 1) // 2
    rng = random.Random(_seed(call) if seed is None else seed)
    P, rounds, nn = prep["P"], prep["rounds"], len(prep["P"])
    cums = [([sum(fa[:i + 1]) for i in range(len(fa))], [sum(fb[:i + 1]) for i in range(len(fb))])
            for _, fa, _, fb in rounds]
    scores, paths, per_map = Counter(), Counter(), [Counter() for _ in range(bo)]
    s_tot, s_mar, path_maps = Counter(), Counter(), Counter()
    rand, pick = rng.random, rng.randrange
    for _ in range(n):
        row = P[pick(nn)] if nn > 1 else P[0]
        wa = wb = ra = rb = 0
        seq, got = [], []
        for k in range(bo):
            a_win = rand() < row[k]
            ka, _, kb, _ = rounds[k]
            keys, cum = (ka, cums[k][0]) if a_win else (kb, cums[k][1])
            i = min(bisect.bisect_right(cum, rand() * cum[-1]), len(keys) - 1)
            sa, sb = keys[i]
            per_map[k][(sa, sb)] += 1
            seq.append(a_win)
            got.append((sa, sb))
            ra += sa
            rb += sb
            if a_win:
                wa += 1
            else:
                wb += 1
            if wa == need or wb == need:
                break
        seq = tuple(seq)
        scores[(wa, wb)] += 1
        paths[seq] += 1
        s_tot[ra + rb] += 1
        s_mar[ra - rb] += 1
        for k, sc in enumerate(got):
            path_maps[(seq, k, sc)] += 1
    played = [sum(per_map[k].values()) for k in range(bo)]
    won = [sum(v for (a, b), v in per_map[k].items() if a > b) for k in range(bo)]
    markets = _dist_markets(bo, {k: v / n for k, v in scores.items()}, [x / n for x in played],
                            [x / n for x in won],
                            [{k: v / played[i] for k, v in per_map[i].items()} if played[i] else {} for i in range(bo)],
                            {k: v / n for k, v in s_tot.items()}, {k: v / n for k, v in s_mar.items()}, lines)
    ex = exact(prep, lines)
    # every key the closed form has is in the run (a score no sim drew is 0 of n)
    for key, outs in ex.items():
        sim = markets.setdefault(key, {o: 0.0 for o in outs})
        for o in outs:
            sim.setdefault(o, 0.0)
    den = {}
    for key in ex:
        slot = _slot_of(key)
        den[key] = played[slot] if slot is not None else n
    run = {"n": n, "seed": _seed(call) if seed is None else seed, "sigma": prep["sigma"], "shift": prep["shift"],
           "call": call, "round_model": prep["round_model"], "map_p": prep["map_p"], "played": played,
           "markets": markets, "exact": ex, "den": den,
           "typical": _typical(call, scores, paths, path_maps)}
    run["check"] = cross_check(run)
    return run


def _slot_of(key):
    """The slot a market is conditional on (map k played), or None for an unconditional market."""
    if key.startswith("map:"):
        return int(key.split(":")[1]) - 1
    if key[0] == "r" and key[1:2].isdigit():
        return int(key[1:key.index(":")]) - 1
    return None


def _typical(call, scores, paths, path_maps):
    """The most typical simulated series: the modal score, its modal winner path, the modal round
    score of each map on that path, and the point veto's maps (the C2 replay)."""
    if not scores:
        return None
    top = max(scores, key=lambda k: (scores[k], k))
    cand = [p for p in paths if (sum(p), len(p) - sum(p)) == top]
    path = max(cand, key=lambda p: (paths[p], p))
    maps = []
    for k, w in enumerate(path):
        opts = {sc: v for (pa, kk, sc), v in path_maps.items() if pa == path and kk == k}
        sc = max(opts, key=lambda s: (opts[s], s))
        maps.append({"slot": k + 1, "map": call["veto_maps"][k], "winner": "a" if w else "b",
                     "score": f"{sc[0]}-{sc[1]}", "ot": sc[0] + sc[1] > 24, "sims": opts[sc]})
    return {"score": f"{top[0]}-{top[1]}", "score_sims": scores[top], "path": ["a" if w else "b" for w in path],
            "path_sims": paths[path], "maps": maps, "veto_maps": call["veto_maps"]}


# ---- the cross-check --------------------------------------------------------------------------
def cross_check(run, tol=TOLERANCE, noise_z=NOISE_Z):
    """Sim vs closed form on every outcome -> {"ok", "worst_gap", "worst", "outcomes", "over_tol",
    "fails"}. A fail: |gap| > tol and |gap| > noise_z standard errors of the sim's estimate."""
    worst, worst_at, over, fails, count = 0.0, None, 0, [], 0
    for key, outs in run["exact"].items():
        n = run["den"].get(key) or run["n"]
        for o, p in outs.items():
            q = run["markets"].get(key, {}).get(o, 0.0)
            gap = abs(q - p)
            count += 1
            if gap > worst:
                worst, worst_at = gap, (key, o, p, q, n)
            if gap > tol:
                over += 1
                se = math.sqrt(max(p * (1 - p), 0.0) / n) if n else 0.0
                if gap > noise_z * se:
                    fails.append({"market": key, "outcome": o, "exact": p, "sim": q, "of": n})
    return {"ok": not fails, "worst_gap": worst, "worst": worst_at, "outcomes": count, "over_tol": over,
            "fails": fails}


# ---- the card (C1) ----------------------------------------------------------------------------
SHEET_KIND = {"series": "winner", "score": "correct_score", "maps_total": "total_maps", "maps_hcap": "map_handicap",
              "at_least_one_map": "map_handicap", "map_played": "total_maps", "map": "map_winner",
              "total": "total_rounds", "team_total_a": "total_rounds", "team_total_b": "total_rounds",
              "hcap_a": "round_handicap", "reg_1x2": "reg_1x2", "ot": "reg_1x2", "winner_total": "winner_total",
              "map_winner": "map_winner", "series_total": "total_rounds", "series_hcap_a": "round_handicap"}


# Reader-facing names of the internal rating keys (owner, 2026-11-10: amber reads "Monitor", red "Pass").
RATING_LABEL = {"green": "Green", "amber": "Monitor", "red": "Pass"}


def _split(key):
    """(map slot or 0, family, rest) of a sim key."""
    mp = 0
    if key[0] == "r" and key[1:2].isdigit():
        mp, key = int(key[1:key.index(":")]), key[key.index(":") + 1:]
    fam, _, rest = key.partition(":")
    if fam == "map":
        return int(rest), "map", ""
    return mp, fam, rest


def sheet_kind(key):
    """The price sheet's market type (price_rules.SAFETY) for a sim key; its safety margin is used."""
    return SHEET_KIND.get(_split(key)[1], "correct_score" if key.endswith(":score") else None)


def sheet_key(key):
    """edge/props_sheet.py's canonical key (kind@m<k>[line], handicaps as team a's line) for a sim key,
    or None where the sheet has no such market (team totals, OT, series round markets ...)."""
    mp, fam, rest = _split(key)
    tag = f"@m{mp}" if mp else ""
    if fam == "series" and not mp:
        return "winner"
    if fam == "score" and not mp:
        return "correct_score"
    if fam == "maps_total":
        return f"total_maps[{float(rest):g}]"
    if fam == "maps_hcap":
        team, h = rest.split(":")
        return f"map_handicap[{(float(h) if team == 'a' else -float(h)):g}]"
    if fam == "map":
        return f"map_winner@m{mp}"
    if fam == "map_winner" and mp:
        return f"map_winner@m{mp}"
    if fam == "total" and mp:
        return f"total_rounds{tag}[{float(rest):g}]"
    if fam == "hcap_a" and mp:
        return f"round_handicap{tag}[{float(rest):g}]"
    if fam == "reg_1x2" and mp:
        return f"reg_1x2{tag}"
    if fam == "winner_total" and mp:
        return f"winner_total{tag}[{float(rest):g}]"
    return None


def _line(key):
    """The line of a series-level sim key in the sheet's terms (maps_total:2.5 -> 2.5), else None."""
    mp, fam, rest = _split(key)
    return float(rest) if fam == "maps_total" and not mp else None


def card(run, key, outcome, prices=None):
    """The C1 card for one outcome: model % (closed form), sims ("X of N"), and with `prices` (decimal
    odds: one number for this outcome, or {outcome: decimal} for the whole market, then de-vigged
    proportionally) the market's needed %, EV per 1, the limit price and green / amber / red by the
    price sheet's full rule (model/price_rules.rate_full: SAFETY by market type x the call's reliability, and
    its caps, e.g. the BO3 under 2.5 spot: its own limit, Monitor at most, never Green). `rating`
    is the internal key (green / amber / red), `label` what a reader sees (Green / Monitor / Pass)."""
    p = run["exact"][key][outcome]
    n = run["den"].get(key) or run["n"]
    sims = int(round(run["markets"][key][outcome] * n))
    out = {"market": key, "outcome": outcome, "model": p, "sims": sims, "of": n, "sim_p": sims / n if n else None,
           "needs": None, "decimal": None, "ev": None, "limit_decimal": None, "rating": None,
           "kind": sheet_kind(key), "sheet_key": sheet_key(key)}
    if prices is not None:
        if isinstance(prices, dict):
            d = float(prices[outcome])
            imp = {o: 1.0 / float(x) for o, x in prices.items()}
            full = set(imp) >= set(run["exact"][key])
            needs = imp[outcome] / sum(imp.values()) if full else imp[outcome]
        else:
            d = float(prices)
            needs = 1.0 / d
        out.update(decimal=d, needs=needs)
        margin = RULES.safety_for(out["kind"], {"reliability": run["call"].get("reliability") or "M"})
        ev, lim, word, _, extra = RULES.rate_full(out["kind"], _line(key), run["call"]["bo"], outcome, p, d, margin,
                                                  run["exact"][key])
        out.update({k: v for k, v in extra.items() if k not in ("limit_decimal", "rating")})
        out.update(ev=ev, limit_decimal=lim, rating=word, label=RATING_LABEL.get(word), safety=margin)
    pct = lambda x: f"{x * 100:.0f}%"   # noqa: E731
    out["text"] = (f"Model {pct(p)}" + (f" · Market needs {pct(out['needs'])}" if out["needs"] is not None else "")
                   + f" · in {sims:,} of {n:,} sims")
    return out


def main(argv=None):
    import argparse
    import json
    ap = argparse.ArgumentParser(description="Simulate one bundle match (a quick look).")
    ap.add_argument("match_id", help="an event match id in viewer/data-bundle.json")
    ap.add_argument("-n", type=int, default=N_SIMS)
    ap.add_argument("--seed", type=int)
    ap.add_argument("--method", default="point", choices=("flat", "point"))
    ap.add_argument("--race", action="store_true", help="the race round model (no history build)")
    a = ap.parse_args(argv)
    with open(os.path.join(paths.VIEWER, "data-bundle.json"), encoding="utf-8") as f:
        data = json.load(f)["data"]
    m = next((m for e in data["events"] for m in e["matches"] if m.get("id") == a.match_id and m.get("pred")), None)
    if m is None:
        print(f"no match {a.match_id!r} with a call in the bundle")
        return 1
    run = simulate(m, a.n, a.seed, round_model=None if a.race else "default", method=a.method, vmaps=data.get("vmaps"))
    ck = run["check"]
    print(f"{m['t1']} vs {m['t2']} BO{run['call']['bo']}: {run['n']:,} sims, round model {run['round_model']}, "
          f"worst gap {ck['worst_gap'] * 100:.2f} pp over {ck['outcomes']} outcomes, {'ok' if ck['ok'] else 'FAIL'}")
    for key in ("series", "score", "maps_total:2.5", "map:1", "r1:total:21.5", "r1:hcap_a:-3.5", "r1:ot"):
        if key in run["exact"]:
            for o in run["exact"][key]:
                print(" ", card(run, key, o)["text"], f"[{key} {o}]")
    t = run["typical"]
    print("typical:", t["score"], " ".join(f"{x['map']} {x['score']}" for x in t["maps"]))
    return 0 if ck["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
