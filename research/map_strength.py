#!/usr/bin/env python3
"""Research map-first candidate, not the production predictor (2026-11-13).

Pure point-in-time input -> named-map probability -> series aggregation. The
inputs are backtest.History.features' 90-day S/A residuals and exposure counts;
unrecorded maps mean missing evidence, never proof of zero practice or a ban.
Fit coefficients on earlier observations only. Growth: an artifact has seven
coefficients, independent of team/pair/history count; fitting uses O(maps) memory.
No data-file I/O, database, network, model-file loading, or production config
mutation. Source bytes are read only to pin the optional implicit baseline.
"""
import hashlib
import json
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402,F401

FEATURES = ("strength", "map_residual", "pool_relative", "exposure", "zero", "thin", "nonappearance")
FAMILIES = {"residual": FEATURES[:3], "exposure": FEATURES}
SCHEMA = 1


def sigmoid(x):
    e = math.exp(-abs(x))
    return 1.0 / (1.0 + e) if x >= 0 else e / (1.0 + e)


def logit(p):
    p = min(max(float(p), 1e-9), 1 - 1e-9)
    return math.log(p / (1 - p))


def _record(inp, side, mp):
    vals = (inp.get("maps_" + side) or {}).get(mp)
    if not isinstance(vals, (list, tuple)) or len(vals) < 2:
        return 0.5, 0.0
    try:
        rate, n = float(vals[0]), float(vals[1])
        if not math.isfinite(rate) or not math.isfinite(n):
            return 0.5, 0.0
        return min(max(rate, 0.0), 1.0), max(n, 0.0)
    except (TypeError, ValueError):
        return 0.5, 0.0


def baseline_probability(inp, series_p_a=None):
    """A flat map baseline from a BO3 series chance; caller can supply the chance.

    Default is the existing raw factor blend, deliberately separate from the
    candidate. Calibration must be declared consistently by its training caller.
    """
    import predictor
    p = sigmoid(predictor.CONFIG["temperature"] * predictor.total_logodds(inp)) if series_p_a is None else series_p_a
    return predictor.flat_map_prob(p, 3)


def baseline_identity():
    """Pin the existing blend's source and full config for research artifact use."""
    import predictor
    import veto
    code = {}
    for name, module in (("predictor", predictor), ("veto", veto)):
        with open(module.__file__, "rb") as source:
            code[name] = hashlib.sha256(source.read()).hexdigest()
    return {"config": json.loads(json.dumps(predictor.CONFIG)), "code_sha256": code}


def _implicit_baseline(inp, artifact):
    expected = artifact.get("baseline_identity")
    if expected is None or expected != baseline_identity():
        raise ValueError("baseline changed or is unpinned: supply the frozen flat-map baseline explicitly")
    return baseline_probability(inp)


def design(inp, map_name, prior=10.0, baseline=None):
    """(flat-map logit offset, seven antisymmetric features, exposure evidence)."""
    q = baseline_probability(inp) if baseline is None else baseline
    pool = list(dict.fromkeys(inp.get("map_pool") or []))
    if map_name not in pool:
        pool.append(map_name)
    sides = {}
    for side in ("a", "b"):
        r, n = _record(inp, side, map_name)
        records = [_record(inp, side, mp) for mp in pool]
        tot = sum(v[1] for v in records)
        center = sum(rate * count for rate, count in records) / tot if tot else 0.5
        shrink = n / (n + prior)
        ve = ((inp.get("veto_ev_" + side) or {}).get("maps") or {}).get(map_name) or [0, 0]
        raw = (inp.get("maps_raw_" + side) or {}).get(map_name)
        sides[side] = {"n": n, "residual": shrink * (r - 0.5),
                       "relative": shrink * (r - center),
                       "nonappearance": bool(len(ve) >= 2 and ve[0] == 0 and ve[1] >= 8),
                       "observed_win_rate": raw[0] if raw and n else None,
                       "status": "missing" if not n else "thin" if n < 5 else "observed",
                       "window_days": 90, "source": "S/A", "games": int(n)}
    a, b = sides["a"], sides["b"]
    an, bn = a["n"], b["n"]
    x = [logit(q), 4 * (a["residual"] - b["residual"]),
         4 * (a["relative"] - b["relative"]),
         max(-2.0, min(2.0, (math.log1p(an) - math.log1p(bn)) / 3.0)),
         float(bn == 0 and an >= 3) - float(an == 0 and bn >= 3),
         float(bn <= 2 and an >= 3) - float(an <= 2 and bn >= 3),
         float(b["nonappearance"]) - float(a["nonappearance"])]
    return logit(q), x, sides


def _solve(matrix, rhs):
    """Small dense system, partial pivoting; ridge makes the Hessian definite."""
    n = len(rhs)
    aug = [list(row) + [float(v)] for row, v in zip(matrix, rhs)]
    for k in range(n):
        pivot = max(range(k, n), key=lambda i: abs(aug[i][k]))
        aug[k], aug[pivot] = aug[pivot], aug[k]
        if abs(aug[k][k]) < 1e-12:
            raise ValueError("singular map-strength fit")
        div = aug[k][k]
        aug[k] = [v / div for v in aug[k]]
        for i in range(n):
            if i != k:
                scale = aug[i][k]
                aug[i] = [a - scale * b for a, b in zip(aug[i], aug[k])]
    return [row[-1] for row in aug]


def _loss(z, y):
    return max(z, 0) - z * y + math.log1p(math.exp(-abs(z)))


def fit(observations, family="residual", prior=10.0, ridge=10.0):
    """Fit an offset ridge logistic correction; observations have input/map/y/date.

    Dates and targets are caller-owned: the evaluator guarantees earlier training
    dates. Equal weight per map; uncertainty is not inferred from independent-map
    standard errors. Returns a bounded, JSON-compatible research artifact.
    """
    if family not in FAMILIES or prior <= 0 or ridge <= 0:
        raise ValueError("unknown family or nonpositive regularization")
    active = [FEATURES.index(k) for k in FAMILIES[family]]
    data = []
    for row in observations:
        off, xs, _ = design(row["input"], row["map"], prior, row.get("baseline"))
        data.append((off, [xs[j] for j in active], float(row["y"])))
    if not data:
        raise ValueError("no training maps")
    n = len(active)
    beta = [0.0] * n

    def objective(v):
        return sum(_loss(off + sum(a * b for a, b in zip(v, x)), y) for off, x, y in data) + ridge * sum(a * a for a in v) / 2

    for iteration in range(30):
        grad = [ridge * v for v in beta]
        hess = [[ridge if i == j else 0.0 for j in range(n)] for i in range(n)]
        for off, xs, y in data:
            p = sigmoid(off + sum(a * b for a, b in zip(beta, xs)))
            var = p * (1 - p)
            for i in range(n):
                grad[i] += (p - y) * xs[i]
                for j in range(i + 1):
                    term = var * xs[i] * xs[j]
                    hess[i][j] += term
                    if i != j:
                        hess[j][i] += term
        step = _solve(hess, grad)
        old, scale = objective(beta), 1.0
        candidate = [a - b for a, b in zip(beta, step)]
        while objective(candidate) > old + 1e-10 and scale > 1e-5:
            scale *= 0.5
            candidate = [a - scale * b for a, b in zip(beta, step)]
        beta = candidate
        if max(abs(scale * v) for v in step) < 1e-7:
            break
    coefficients = [0.0] * len(FEATURES)
    for j, value in zip(active, beta):
        coefficients[j] = value
    dates = [r.get("date", "") for r in observations]
    return {"schema": SCHEMA, "research_only": True, "family": family, "prior": prior,
            "ridge": ridge, "features": list(FEATURES), "coefficients": coefficients,
            "training_maps": len(data), "training_from": min(dates), "training_through": max(dates),
            "iterations": iteration + 1, "baseline": "raw BO3 blend -> flat map", "sigma": 0.8,
            "baseline_identity": baseline_identity()}


def predict_map(inp, map_name, artifact, baseline=None):
    """Probability for a named map, evidence, and a heuristic uncertainty band.

    The band is explicitly not coverage-validated. It widens with missing S/A
    evidence; it does not transform missingness into a predetermined point penalty.
    Omitting baseline is allowed only while the artifact's pinned blend source
    and config still match; this is not an automatically deployed shadow model.
    """
    if artifact.get("schema") != SCHEMA or artifact.get("features") != list(FEATURES):
        raise ValueError("unsupported map-strength artifact")
    q = _implicit_baseline(inp, artifact) if baseline is None else baseline
    offset, xs, sides = design(inp, map_name, float(artifact["prior"]), q)
    coefs = artifact["coefficients"]
    if len(coefs) != len(FEATURES) or not all(math.isfinite(v) for v in coefs):
        raise ValueError("invalid map-strength coefficients")
    z = offset + sum(a * b for a, b in zip(xs, coefs))
    na, nb = sides["a"]["n"], sides["b"]["n"]
    # Prior predictive width, not a claim of independent-binomial sampling error.
    half = 1.645 * math.sqrt(0.20 + 4.0 / (na + 4) + 4.0 / (nb + 4))
    return {"map": map_name, "p_a": sigmoid(z), "band": [sigmoid(z - half), sigmoid(z + half)],
            "band_kind": "heuristic map-evidence band; not coverage-validated",
            "evidence_a": sides["a"], "evidence_b": sides["b"],
            "baseline": sigmoid(offset), "contributions": dict(zip(FEATURES, (a * b for a, b in zip(xs, coefs))))}


def aggregate(probabilities, sigma=0.8):
    """Shared-shock series distribution without forcing an old series target.

    Each input is the named map's marginal chance before play. Its latent logit
    is solved separately to preserve that marginal under the shock. Later-map
    chance conditional on being played is exposed separately from the marginal.
    """
    import predictor
    ps = list(probabilities)
    if len(ps) not in (1, 3, 5) or any(not 0 < p < 1 for p in ps):
        raise ValueError("one, three, or five interior map probabilities required")
    zs = predictor._shock_nodes(sigma) if sigma > 0 else [0.0]
    base = []
    for p in ps:
        lo, hi = -40.0, 40.0
        for _ in range(55):
            mid = (lo + hi) / 2
            if sum(sigmoid(mid + z) for z in zs) / len(zs) < p:
                lo = mid
            else:
                hi = mid
        base.append((lo + hi) / 2)
    score = [0.0] * (len(ps) + 1)
    played, wins = [0.0] * len(ps), [0.0] * len(ps)
    need = (len(ps) + 1) // 2
    for z in zs:
        qs = [sigmoid(v + z) for v in base]
        for j, value in enumerate(predictor.series_scorelines(qs)):
            score[j] += value / len(zs)
        alive = {(0, 0): 1.0}
        for j, q in enumerate(qs):
            mass = sum(alive.values())
            played[j] += mass / len(zs)
            wins[j] += mass * q / len(zs)
            nxt = {}
            for (a, b), mass in alive.items():
                if a + 1 < need:
                    nxt[a + 1, b] = nxt.get((a + 1, b), 0) + mass * q
                if b + 1 < need:
                    nxt[a, b + 1] = nxt.get((a, b + 1), 0) + mass * (1 - q)
            alive = nxt
    return {"p_a": sum(score[:need]), "scorelines": score, "map_marginals": ps,
            "map_probs": [w / t if t else None for w, t in zip(wins, played)],
            "map_played": played, "latent_logits": base, "sigma": sigma}


def predict_match(inp, artifact, best_of=3, baseline=None, maps=None):
    """One candidate call. Optional baseline is a flat MAP probability, not series P.

    Veto uses the existing selection engine. Its map logits do not set the map
    winner probabilities here, and no post-hoc shift restores the previous winner.
    """
    import predictor
    q = _implicit_baseline(inp, artifact) if baseline is None else baseline
    veto = predictor.simulate_veto(inp, best_of)
    selected = list(maps) if maps is not None else veto["maps"]
    if len(selected) != best_of:
        raise ValueError("selected map count differs from best-of")
    evidence = [predict_map(inp, mp, artifact, q) for mp in selected]
    result = aggregate([v["p_a"] for v in evidence], artifact.get("sigma", 0.8))
    return dict(result, maps=selected, evidence=evidence, best_of=best_of,
                veto_log=veto["veto_log"], research_only=True)
