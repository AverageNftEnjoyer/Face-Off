#!/usr/bin/env python3
"""
props_series.py -- series- and map-level sportsbook markets priced from the model's pre-match
call, plus the shared odds math (implied probability, vig removal, fair odds, EV, Kelly).
Research tooling (docs/research/props-series-maps-2026-11-09.md): nothing reaches the site, no
request, no database. Stdlib only.

INPUT: one match as the bundle / the page's MATCH data holds it, with its pred decoded:
  {"bo": 3, "t1": "...", "t2": "...", "pred": {...}}   (a bare pred dict also works, bo=3)
  pred fields read (viewer/build_viewer.compact):
    p        BO3 series P(t1 wins), published (calibrated)
    pf       [BO1 P, BO5 P], published
    s        BO3 scorelines [2-0, 2-1, 1-2, 0-2] from t1's view (for reference only)
    vm, vp   the simulated BO3 veto's maps and published slot marginals (v4)
    v5, p5   the simulated BO5 veto and published slot marginals (v4)
    ls, l5   raw latent slot parameters; legacy bundles used vp / p5 for these
    lp       raw BO3-level pool parameters (v4); legacy bundles used pm
    pmf      published forced-play pool estimates by best-of (v4)
    pm       {map name: P(t1)} for every pool map. On the page pm is keyed by
             DATA.vmaps codes: decode_pred(pred, vmaps) turns codes into names.
    vdist    optional {3: {map: {"picked_a", "picked_b", "decider", ...}}}, the veto
             distribution (decode_pred builds it from the page's packed "vd").
  Which team is "a": t1 (team_a). Every outcome below is named from that orientation.

MARKET KEYS (stable; edge/props_sheet.py keys on them). Values are {outcome: probability},
outcomes of one market sum to 1. N = best-of; "need" = (N + 1) // 2.
  series                 {"a", "b"}            series winner (BO1: the one map)
  score                  {"2-0","2-1","1-2","0-2"} BO3 | {"3-0","3-1","3-2","2-3","1-3","0-3"} BO5
                         | {"1-0","0-1"} BO1; always a's maps first
  maps_total:<L>         {"over", "under"}     number of maps played over / under L
                         (BO3: 2.5; BO5: 3.5 and 4.5). Not offered for BO1.
  maps_hcap:<team>:<h>   {"a", "b"}            <team> starts at handicap h (negative = gives
                         maps), e.g. maps_hcap:a:-1.5 -> "a" = a wins by 2+ maps, "b" = b +1.5
                         covers. BO3: a:-1.5, b:-1.5. BO5: a:-1.5, a:-2.5, b:-1.5, b:-2.5.
                         The +h side is the other outcome of the same key (b:+1.5 is
                         maps_hcap:a:-1.5 outcome "b").
  at_least_one_map:<team> {"yes", "no"}        <team> wins at least one map (BO3 and BO5)
  map:<k>                {"a", "b"}            winner of the k-th map played, GIVEN it is played
                         (books void an unplayed map). k = 1..N. Whatever map is played there:
                         the price mixes over which map it is (see METHODS).
  map_played:<k>         {"yes", "no"}         the k-th map is played (k > need only)
  map_on:<Map>           {"a", "b"}            a's chance on that named map, once it is known
                         to be played (pool maps in pm; any slot)

  Polymarket names: "series" is its moneyline market; "map:1" and "map:2" are its
  "Map 1 Winner" / "Map 2 Winner" child markets (BO3 and BO5), "map:3" .. on BO5 only.

METHODS (price(match, method=...)):
  per-map level   every per-map chance is shifted by one logit constant so that the series
                  P(a) from the same machinery equals the published p for that best-of (pf for
                  BO1 / BO5). The published series number is never changed.
  method "flat"   (default) the same per-map chance on every map (predictor.flat_map_prob,
                  the rule the site uses for BO1 / BO5). The backtest found the simulated veto
                  names the map actually played first only ~1 time in 5, and map 1 / map 2
                  priced flat scored as well or better than the veto's maps.
  method "point"  the simulated point veto's maps in order (vm/vp; v5/p5 for BO5).
  method "dist"   slot k's chance mixes pm over the veto distribution's chance that each map
                  is in slot k (BO3: picked_a, picked_b, decider); falls back to "point".
  sweep sigma     map results inside a series are not independent: the backtest found the
                  independent model puts P(3 maps) about 5 points too high (47% vs 42% on
                  1,946 S/A BO3s). SIGMA is a shared match-day logit shock N(0, sigma^2) on every
                  map of the series, integrated on fixed quantile nodes, with the centre re-solved
                  so the series P stays the published one. Fitted by maximum likelihood on
                  2024-01 .. 2025-09 BO3 scorelines and checked on 2025-10 .. 2026-11 (doc).
                  sigma=0 gives the plain independent model.

ODDS MATH (shared with edge/props_sheet.py): american_to_prob, decimal_to_prob, prob_to_decimal,
prob_to_american, overround, devig (proportional, power, shin), ev (per unit staked),
kelly (fraction of bank), limit_decimal (worst price that still clears a required edge), limit_vs_book
(worst price at which p still beats a book's no-vig chance by a gap, at the book's margin).
"""
import math
import os
import sys
from statistics import NormalDist

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402,F401  (puts every code folder on sys.path)
import predictor as _PR  # noqa: E402  (the shared match-day shock: nodes and the score split, A1)
import sim as _SIM  # noqa: E402  (v4 publication contract, including custom correlation settings)

# Fitted 2026-11-09 by MLE on 987 S/A BO3 scorelines, 2024-01-01 .. 2025-09-30 (today's model,
# point-in-time inputs, calibration in force); see the research doc. Not a model change: props only.
SIGMA = 0.8
N_NODES = _PR.SHOCK_NODES         # quantile nodes for the shared shock (fixed, deterministic; predictor's)
BO_LINES = {3: (2.5,), 5: (3.5, 4.5)}
BO_HCAPS = {3: (1.5,), 5: (1.5, 2.5)}
_EPS = 1e-12


# ---- small math -------------------------------------------------------------------------------
def _sg(x):
    if x >= 0:
        return 1.0 / (1.0 + math.exp(-x))
    e = math.exp(x)
    return e / (1.0 + e)


def _lg(p):
    p = min(max(p, 1e-9), 1 - 1e-9)
    return math.log(p / (1.0 - p))


_NODE_CACHE = {}


def _nodes(sigma, n=N_NODES):
    """Equal-weight quantile nodes of N(0, sigma^2): [(z, w)]; [(0, 1)] when sigma is 0. The nodes are
    predictor._shock_nodes (one copy of the shock, the one the site's score split uses)."""
    if sigma <= 0:
        return [(0.0, 1.0)]
    if n == _PR.SHOCK_NODES:
        return [(z, 1.0 / n) for z in _PR._shock_nodes(sigma)]
    key = (round(sigma, 9), n)
    if key not in _NODE_CACHE:
        nd = NormalDist(0.0, sigma)
        _NODE_CACHE[key] = [(nd.inv_cdf((i + 0.5) / n), 1.0 / n) for i in range(n)]
    return _NODE_CACHE[key]


def _walk(p_maps):
    """One series at fixed per-map P(a), maps in order, play stops at need wins.
    -> (scores {(i, j): P}, played[k], a_won_and_played[k])."""
    n = len(p_maps)
    need = (n + 1) // 2
    state = {(0, 0): 1.0}
    played = [0.0] * n
    won = [0.0] * n
    end = {}
    for k, p in enumerate(p_maps):
        nxt = {}
        for (i, j), q in state.items():
            played[k] += q
            won[k] += q * p
            for ii, jj, r in ((i + 1, j, p), (i, j + 1, 1.0 - p)):
                if ii == need or jj == need:
                    end[(ii, jj)] = end.get((ii, jj), 0.0) + q * r
                else:
                    nxt[(ii, jj)] = nxt.get((ii, jj), 0.0) + q * r
        state = nxt
    return end, played, won


def _mixture(logits, sigma):
    """The series at per-map logits plus a shared N(0, sigma^2) shock -> (scores, played, won)."""
    n = len(logits)
    end, played, won = {}, [0.0] * n, [0.0] * n
    for z, w in _nodes(sigma):
        e, pl, wo = _walk([_sg(L + z) for L in logits])
        for k, v in e.items():
            end[k] = end.get(k, 0.0) + w * v
        for k in range(n):
            played[k] += w * pl[k]
            won[k] += w * wo[k]
    return end, played, won


def _p_series(end):
    return sum(v for (i, j), v in end.items() if i > j)


def _solve_shift(logits, target, sigma):
    """The constant c with P(a wins the series | logits + c, sigma) = target (bisection)."""
    target = min(max(target, 1e-6), 1 - 1e-6)
    lo, hi = -30.0, 30.0
    for _ in range(80):
        mid = (lo + hi) / 2.0
        if _p_series(_mixture([L + mid for L in logits], sigma)[0]) < target:
            lo = mid
        else:
            hi = mid
        if hi - lo < 1e-10:
            break
    return (lo + hi) / 2.0


def flat_map_prob(p_series, n_maps):
    """The one per-map P(a) that gives series P(a) = p_series over a best-of-n_maps (no shock;
    the same rule as predictor.flat_map_prob)."""
    return _sg(_solve_shift([0.0] * n_maps, p_series, 0.0))


# ---- reading a match --------------------------------------------------------------------------
_VCODE = "0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ"
_B32 = "0123456789abcdefghijklmnopqrstuv"
_MARG_KEYS = {3: ("picked_a", "picked_b", "decider", "banned_a", "banned_b"),
              1: ("decider", "banned_a", "banned_b")}


def decode_veto_code(code, vmaps):
    """A page veto code ('a0b1A3B6A5B4D2': lower case bans, upper case picks, D decider) ->
    the played maps in order (picks, then the decider)."""
    out = []
    for i in range(0, len(code) - 1, 2):
        act, c = code[i], code[i + 1]
        if act in "ABD":
            out.append(vmaps[_VCODE.index(c)])
    return out


def decode_pred(pred, vmaps):
    """The page's packed pred -> the same dict with pm keyed by map names, vdist decoded from
    "vd" and m5 (the BO5 veto's maps) from "v5". `vmaps` is DATA.vmaps."""
    out = dict(pred)
    if pred.get("pm"):
        out["pm"] = {(vmaps[_VCODE.index(k)] if k in _VCODE and len(k) == 1 and _VCODE.index(k) < len(vmaps)
                      else k): v for k, v in pred["pm"].items()}
    for field in ("lp",):
        if pred.get(field):
            out[field] = {(vmaps[_VCODE.index(k)] if k in _VCODE and len(k) == 1 and _VCODE.index(k) < len(vmaps)
                           else k): v for k, v in pred[field].items()}
    if pred.get("pmf"):
        out["pmf"] = {bo: {(vmaps[_VCODE.index(k)] if k in _VCODE and len(k) == 1 and _VCODE.index(k) < len(vmaps)
                             else k): v for k, v in probs.items()}
                      for bo, probs in pred["pmf"].items()}
    if pred.get("v5"):
        out["m5"] = decode_veto_code(pred["v5"], vmaps)
    if pred.get("v1"):
        out["m1"] = decode_veto_code(pred["v1"], vmaps)
    vd = pred.get("vd") or {}
    dist = {}
    for bo_s, enc in vd.items():
        bo = int(bo_s)
        keys = _MARG_KEYS.get(bo)
        if not keys or not enc.get("pl"):
            continue
        pool = [vmaps[_VCODE.index(c)] for c in enc["pl"]]
        vals = [(_B32.index(enc["m"][i]) * 32 + _B32.index(enc["m"][i + 1])) / 1000.0
                for i in range(0, len(enc["m"]), 2)]
        dist[bo] = {mp: dict(zip(keys, vals[n * len(keys):(n + 1) * len(keys)])) for n, mp in enumerate(pool)}
    if dist:
        out["vdist"] = dist
    return out


def _target(pred, bo):
    if bo == 1:
        return (pred.get("pf") or [None])[0] if pred.get("pf") else None
    if bo == 5:
        pf = pred.get("pf") or []
        return pf[1] if len(pf) > 1 else None
    return pred.get("p")


def _slot_logits(pred, bo, method):
    """Per-slot raw logits (before the level shift), and the label of what was used."""
    if bo == 1:
        return [0.0], "flat"
    if method == "dist" and bo == 3:
        vd = (pred.get("vdist") or {}).get(3) or (pred.get("vdist") or {}).get("3")
        pm = pred.get("lp") or pred.get("pm") or {}
        if vd and pm:
            out = []
            for key in ("picked_a", "picked_b", "decider"):
                tot = sum(vd[mp].get(key, 0.0) for mp in vd if mp in pm)
                if tot <= 0:
                    break
                out.append(_lg(sum(vd[mp].get(key, 0.0) * pm[mp] for mp in vd if mp in pm) / tot))
            if len(out) == 3:
                return out, "dist"
        method = "point"
    if method == "point":
        vp = (pred.get("ls") or pred.get("vp")) if bo == 3 else (pred.get("l5") or pred.get("p5"))
        if vp and len(vp) == bo:
            return [_lg(x) for x in vp], "point"
    return [0.0] * bo, "flat"


def _score_key(i, j):
    return f"{i}-{j}"


def price(match, method="flat", sigma=None, maps=True):
    """{market_key: {outcome: probability}} for one match (see the docstring at the top).
    `match` is a bundle / MATCH match with a decoded pred, or a bare pred (BO3). `sigma` None
    means SIGMA. Returns {} when the pred has no series chance for its best-of."""
    pred = match.get("pred", match) if isinstance(match, dict) else {}
    bo = int(match.get("bo") or match.get("best_of") or 3) if "pred" in match else 3
    if bo not in (1, 3, 5):
        return {}
    target = _target(pred, bo)
    if target is None:
        return {}
    sigma = SIGMA if sigma is None else float(sigma)
    out = {"series": {"a": target, "b": 1.0 - target}}
    base, _ = _slot_logits(pred, bo, method)
    if bo == 1:
        out["score"] = {"1-0": target, "0-1": 1.0 - target}
        out["map:1"] = {"a": target, "b": 1.0 - target}
        if maps:
            _map_on(out, pred, target, bo)
        return out
    c = _solve_shift(base, target, sigma)
    logits = [L + c for L in base]
    end, played, won = _mixture(logits, sigma)      # played / won per map slot at the solved level
    need = (bo + 1) // 2
    # the score split is predictor.correlated_scorelines itself (the published distribution's math, A1):
    # A's wins by margin, then B's; each side exactly the target
    # (sigma 0 keeps the plain walk at the solved level: correlated_scorelines does not shift then)
    if sigma > 0:
        sl = _PR.correlated_scorelines([_sg(L) for L in base], target, sigma)
        end = dict(zip([(need, j) for j in range(need)] + [(i, need) for i in range(need - 1, -1, -1)], sl))
    else:
        tot = sum(end.values()) or 1.0
        end = {k: v / tot for k, v in end.items()}
    order = sorted(end, key=lambda k: (-(k[0] - k[1]), -k[0]))
    out["score"] = {_score_key(*k): end[k] for k in order}
    n_maps = {}
    for (i, j), v in end.items():
        n_maps[i + j] = n_maps.get(i + j, 0.0) + v
    for line in BO_LINES[bo]:
        over = sum(v for n, v in n_maps.items() if n > line)
        out[f"maps_total:{line}"] = {"over": over, "under": 1.0 - over}
    for h in BO_HCAPS[bo]:
        a_cov = sum(v for (i, j), v in end.items() if i - j > h)
        b_cov = sum(v for (i, j), v in end.items() if j - i > h)
        out[f"maps_hcap:a:-{h}"] = {"a": a_cov, "b": 1.0 - a_cov}
        out[f"maps_hcap:b:-{h}"] = {"b": b_cov, "a": 1.0 - b_cov}
    b_sweep = end.get((0, need), 0.0)
    a_sweep = end.get((need, 0), 0.0)
    out["at_least_one_map:a"] = {"yes": 1.0 - b_sweep, "no": b_sweep}
    out["at_least_one_map:b"] = {"yes": 1.0 - a_sweep, "no": a_sweep}
    for k in range(bo):
        pa = won[k] / played[k] if played[k] > _EPS else _sg(logits[k])
        out[f"map:{k + 1}"] = {"a": pa, "b": 1.0 - pa}
        if k >= need:
            out[f"map_played:{k + 1}"] = {"yes": played[k], "no": 1.0 - played[k]}
    if maps:
        _map_on(out, pred, target, bo, shift=c, sigma=sigma)
    return out


def _map_on(out, pred, target, bo, shift=None, sigma=0.0):
    """map_on:<Map>: pm moved to the published level. The shift is the BO3 one (pm is a BO3-level
    chance): re-solved on the point veto's maps when it is not given or the format is not BO3."""
    published = (pred.get("pmf") or {}).get(str(bo))
    if published is not None and sigma != _PR.CONFIG.get("series_sigma", 0.0):
        # A custom correlation is a different joint model. Recompute from the
        # latent parameters; stored published marginals must not be shifted twice.
        pool = pred.get("lp") or {}
        names = {1: pred.get("m1"), 3: pred.get("vm"), 5: pred.get("m5")}.get(bo) or []
        shape = {1: [target], 3: pred.get("ls"), 5: pred.get("l5")}.get(bo)
        if shape and names and pool:
            published = _SIM.published_maps(shape, target, sigma=sigma, pool=pool,
                                             anchor=(names[0], 0))["pool_p"]
        else:
            published = None
    if published is not None:
        for mp, pa in sorted(published.items()):
            out[f"map_on:{mp}"] = {"a": pa, "b": 1.0 - pa}
        return
    pm = pred.get("lp") or pred.get("pm") or {}
    if not pm:
        return
    if bo != 3 or shift is None:
        vp = pred.get("ls") or pred.get("vp")
        p3 = pred.get("p")
        if not vp or p3 is None:
            return
        shift = _solve_shift([_lg(x) for x in vp], p3, sigma)
    for mp, q in sorted(pm.items()):
        L = _lg(q) + shift
        pa = sum(w * _sg(L + z) for z, w in _nodes(sigma))
        out[f"map_on:{mp}"] = {"a": pa, "b": 1.0 - pa}


# ---- odds math --------------------------------------------------------------------------------
def american_to_decimal(american):
    a = float(american)
    if -100 < a < 100:
        raise ValueError("American odds are +100 or more, or -100 or less")
    return 1.0 + (a / 100.0 if a > 0 else 100.0 / -a)


def american_to_prob(american):
    """Implied probability (vig included) of American odds: -150 -> 0.6, +150 -> 0.4."""
    return 1.0 / american_to_decimal(american)


def decimal_to_prob(decimal):
    d = float(decimal)
    if d <= 1.0:
        raise ValueError("decimal odds are above 1")
    return 1.0 / d


def prob_to_decimal(p):
    """Fair decimal odds of probability p (no margin)."""
    if not 0.0 < p < 1.0:
        raise ValueError("probability must be in (0, 1)")
    return 1.0 / p


def decimal_to_american(decimal):
    d = float(decimal)
    if d <= 1.0:
        raise ValueError("decimal odds are above 1")
    return round((d - 1.0) * 100.0) if d >= 2.0 else round(-100.0 / (d - 1.0))


def prob_to_american(p):
    return decimal_to_american(prob_to_decimal(p))


def overround(implied):
    """Book margin of one market: sum of implied probabilities minus 1 (0.05 = 5%)."""
    return sum(implied) - 1.0


def devig(implied, method="proportional"):
    """Vig-free probabilities from one market's implied probabilities (all outcomes).
    proportional: q_i / sum(q). power: q_i ** k with k solved so they sum to 1 (puts more of
    the margin on longshots). shin: Shin's (1993) insider-trading model, z solved by bisection."""
    q = [float(x) for x in implied]
    if any(x <= 0 for x in q):
        raise ValueError("implied probabilities must be positive")
    s = sum(q)
    if method == "proportional" or abs(s - 1.0) < 1e-12:
        return [x / s for x in q]
    if method == "power":
        lo, hi = 0.01, 100.0
        for _ in range(200):
            k = (lo + hi) / 2.0
            if sum(x ** k for x in q) > 1.0:
                lo = k
            else:
                hi = k
        k = (lo + hi) / 2.0
        r = [x ** k for x in q]
        t = sum(r)
        return [x / t for x in r]
    if method == "shin":
        if s < 1.0:
            return [x / s for x in q]

        def probs(z):
            return [(math.sqrt(z * z + 4.0 * (1.0 - z) * x * x / s) - z) / (2.0 * (1.0 - z)) for x in q]
        lo, hi = 0.0, 0.999
        for _ in range(200):
            z = (lo + hi) / 2.0
            if sum(probs(z)) > 1.0:
                lo = z
            else:
                hi = z
        r = probs((lo + hi) / 2.0)
        t = sum(r)
        return [x / t for x in r]
    raise ValueError(f"unknown devig method {method!r}")


def ev(p, decimal):
    """Expected profit per 1 unit staked at decimal odds, if p is the true chance."""
    return p * float(decimal) - 1.0


def kelly(p, decimal, fraction=1.0):
    """Kelly stake as a share of the bank (0 when the bet has no edge), times `fraction`."""
    b = float(decimal) - 1.0
    if b <= 0:
        return 0.0
    f = (p * b - (1.0 - p)) / b
    return max(0.0, f) * fraction


def limit_decimal(p, edge_needed):
    """The worst decimal price still worth taking: EV per unit >= edge_needed at chance p,
    i.e. fair odds x (1 + edge_needed)."""
    return (1.0 + edge_needed) / p


def limit_american(p, edge_needed):
    return decimal_to_american(limit_decimal(p, edge_needed))


# limit_vs_book: the worst decimal price at which chance p still beats a book's proportional no-vig chance by `gap`
# at the book's margin, 1 / ((p - gap) x (1 + margin)); one implementation, model/price_rules.py's
# (docs/research/props-stake-backtest-2026-11-10.md, "The plays")
from price_rules import limit_vs_book  # noqa: E402,F401


if __name__ == "__main__":   # a quick look: python edge/props_series.py 0.62 [bo]
    pa = float(sys.argv[1]) if len(sys.argv) > 1 else 0.6
    b = int(sys.argv[2]) if len(sys.argv) > 2 else 3
    res = price({"bo": b, "pred": {"p": pa, "pf": [flat_map_prob(pa, 3), None]}} if b != 5 else
                {"bo": 5, "pred": {"p": pa, "pf": [None, pa]}})
    for key, outs in res.items():
        print(f"{key:24s} " + "  ".join(f"{o} {v:.4f} ({prob_to_decimal(v):.2f})" for o, v in outs.items() if 0 < v < 1))
