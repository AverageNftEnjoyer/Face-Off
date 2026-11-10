#!/usr/bin/env python3
"""
sim.py -- deterministic, rated-plane Monte Carlo challenger for CS2 BO3s.

This module is not the champion and never makes a pick.  It converts the
champion's point-in-time *inputs* into independently estimated map chances,
models a deterministic veto, and checks a seeded simulation against the exact
BO3 probability.  It is stdlib-only and performs no network or LLM calls.
"""
import argparse
import hashlib
import json
import math
import os
import random
import sys
from datetime import datetime, timezone
from statistics import NormalDist

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402,F401


CONFIG = {
    "schema": 1,
    "model_version": "sim-v1",
    "sims": 10_000,
    "prior_strength": 10.0,
    "residual_weight": 1.0,
    "credible_z": 1.2815515655446004,  # central 80%, approximate on probability scale
    "min_total_maps": 20,
    "min_covered_maps": 5,
    "min_maps_per_selected_map": 3,
    "edge_threshold_pp": 4.5,
    "cross_check_tolerance_pp": 1.0,
    "standin_penalty": 0.85,
    "no_igl_penalty": 0.77,
    "standin_igl_penalty": 0.68,
    "private_teams": ("PRIVATE",),
    "veto_sequence": (
        "A_ban", "B_ban", "A_pick", "B_pick", "A_ban", "B_ban",
    ),
}

# Shadow-only candidate. It is deliberately not CONFIG: no production default
# changes before owner review. The 20-map floor makes the team-level empirical
# prior's worst-case raw standard error at most sqrt(.25/20) = 11.2pp.
# Map-specific zero/thin samples are exactly what the Beta(k=10) posterior is
# for: n=0 contributes no residual and carries the widest reported interval.
REVISED_GATE_CONFIG = dict(CONFIG, min_covered_maps=0, min_maps_per_selected_map=0,
                           model_version="sim-v1-gate-total20-shadow")

REQUIRED_RESULT_FIELDS = {
    "schema", "model_version", "match_id", "teams", "generated_at", "sims_run",
    "seed", "inputs_hash", "map_order", "series_win", "scoreline_distribution",
    "most_common_scoreline", "per_map_win_counts", "exact_series_probability_a",
    "cross_check", "market", "insufficient_data",
}
SCORE_KEYS = ("team_a_2_0", "team_a_2_1", "team_b_2_1", "team_b_2_0")
_TRUE = {"1", "true", "t", "yes", "y", "on"}


class SimulationError(ValueError):
    """Bad or contradictory simulation input."""


def canon(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def sha256(value):
    return hashlib.sha256(canon(value).encode("utf-8")).hexdigest()


def _number(value, name, lo=None, hi=None):
    if isinstance(value, bool):
        raise SimulationError(f"{name} must be numeric")
    try:
        out = float(value)
    except (TypeError, ValueError):
        raise SimulationError(f"{name} must be numeric") from None
    if not math.isfinite(out) or (lo is not None and out < lo) or (hi is not None and out > hi):
        raise SimulationError(f"{name} must be finite and in [{lo}, {hi}]")
    return out


def _flag(value):
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return math.isfinite(value) and value != 0
    return isinstance(value, str) and value.strip().lower() in _TRUE


def _sigmoid(value):
    if value >= 0:
        return 1.0 / (1.0 + math.exp(-value))
    exp = math.exp(value)
    return exp / (1.0 + exp)


def _logit(probability):
    p = min(1.0 - 1e-12, max(1e-12, probability))
    return math.log(p / (1.0 - p))


def elo_series_probability(rating_a, rating_b):
    """Existing engine rating units -> rated-plane Elo series expectation."""
    delta_elo = (_number(rating_a, "rating_a") - _number(rating_b, "rating_b")) * 2000.0
    return 1.0 / (1.0 + 10.0 ** (-delta_elo / 400.0))


def fixed_p_bo3(probability):
    """P(A wins a BO3) when every map has the same independent P(A)."""
    p = _number(probability, "probability", 0.0, 1.0)
    return p * p * (3.0 - 2.0 * p)


def exact_bo3(p1, p2, p3):
    """Exact P(A wins) for three independent, map-specific probabilities."""
    p1 = _number(p1, "p1", 0.0, 1.0)
    p2 = _number(p2, "p2", 0.0, 1.0)
    p3 = _number(p3, "p3", 0.0, 1.0)
    split = p1 * (1.0 - p2) + (1.0 - p1) * p2
    return p1 * p2 + split * p3


def map_probability_from_series(series_probability):
    """Inverse of p^2(3-2p), by deterministic bisection."""
    target = _number(series_probability, "series_probability", 0.0, 1.0)
    lo, hi = 0.0, 1.0
    for _ in range(80):
        mid = (lo + hi) / 2.0
        if fixed_p_bo3(mid) < target:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2.0


def _map_record(raw, pool, side):
    if not isinstance(raw, dict):
        raise SimulationError(f"maps_raw_{side} must be an object")
    out = {}
    for map_name in pool:
        item = raw.get(map_name)
        if item is None:
            out[map_name] = (0.5, 0)
            continue
        if not isinstance(item, (list, tuple)) or len(item) < 2:
            raise SimulationError(f"maps_raw_{side}.{map_name} must be [win_rate, maps]")
        rate = _number(item[0], f"maps_raw_{side}.{map_name}.win_rate", 0.0, 1.0)
        count_f = _number(item[1], f"maps_raw_{side}.{map_name}.maps", 0.0, 1_000_000.0)
        count = int(count_f)
        if count_f != count:
            raise SimulationError(f"maps_raw_{side}.{map_name}.maps must be an integer")
        out[map_name] = (rate, count)
    return out


def _pool(engine_input):
    raw = engine_input.get("map_pool")
    if not isinstance(raw, (list, tuple)):
        raise SimulationError("map_pool must be a list")
    pool = []
    for value in raw:
        if isinstance(value, str) and value and value not in pool:
            pool.append(value)
    if len(pool) != 7:
        raise SimulationError(f"BO3 simulator requires exactly 7 distinct maps, got {len(pool)}")
    return pool


def _posterior(record, prior_mean, prior_strength):
    rate, count = record
    alpha = prior_strength * prior_mean + count * rate
    beta = prior_strength * (1.0 - prior_mean) + count * (1.0 - rate)
    total = alpha + beta
    mean = alpha / total
    variance = alpha * beta / (total * total * (total + 1.0))
    return mean, variance


def _roster_penalty(roster, cfg):
    roster = roster if isinstance(roster, dict) else {}
    standin = _flag(roster.get("standin"))
    no_igl = _flag(roster.get("missing_igl"))
    if standin and no_igl:
        return cfg["standin_igl_penalty"], "standin_missing_igl"
    if standin:
        return cfg["standin_penalty"], "standin"
    if no_igl:
        return cfg["no_igl_penalty"], "missing_igl"
    return 1.0, "full"


def estimate_map_probabilities(engine_input, config=None):
    """Return the seven independent challenger map estimates and evidence."""
    cfg = dict(CONFIG if config is None else config)
    pool = _pool(engine_input)
    rec_a = _map_record(engine_input.get("maps_raw_a"), pool, "a")
    rec_b = _map_record(engine_input.get("maps_raw_b"), pool, "b")

    def pooled(records):
        total = sum(n for _, n in records.values())
        return ((sum(rate * n for rate, n in records.values()) / total) if total else 0.5, total)

    overall_a, total_a = pooled(rec_a)
    overall_b, total_b = pooled(rec_b)
    base_series = elo_series_probability(engine_input.get("rating_a"), engine_input.get("rating_b"))
    base_map = map_probability_from_series(base_series)
    penalty_a, roster_a = _roster_penalty(engine_input.get("roster_a"), cfg)
    penalty_b, roster_b = _roster_penalty(engine_input.get("roster_b"), cfg)
    roster_delta = math.log(penalty_a) - math.log(penalty_b)
    z = cfg["credible_z"]
    k = cfg["prior_strength"]
    weight = cfg["residual_weight"]
    estimates = {}
    for map_name in pool:
        mean_a, var_a = _posterior(rec_a[map_name], overall_a, k)
        mean_b, var_b = _posterior(rec_b[map_name], overall_b, k)
        residual_a = _logit(mean_a) - _logit(overall_a)
        residual_b = _logit(mean_b) - _logit(overall_b)
        map_logit = _logit(base_map) + weight * (residual_a - residual_b) + roster_delta
        probability = _sigmoid(map_logit)
        # Delta-method uncertainty from the two Beta posteriors. Elo/roster
        # uncertainty is intentionally not invented in this challenger.
        logit_var = weight * weight * (
            var_a / max((mean_a * (1.0 - mean_a)) ** 2, 1e-18)
            + var_b / max((mean_b * (1.0 - mean_b)) ** 2, 1e-18)
        )
        probability_sd = probability * (1.0 - probability) * math.sqrt(logit_var)
        estimates[map_name] = {
            "probability_a": probability,
            "uncertainty": {
                "kind": "approximate_80pct_beta_posterior",
                "sd": probability_sd,
                "lo": max(0.0, probability - z * probability_sd),
                "hi": min(1.0, probability + z * probability_sd),
            },
            "sample": {
                "team_a": rec_a[map_name][1],
                "team_b": rec_b[map_name][1],
                "win_rate_a": rec_a[map_name][0] if rec_a[map_name][1] else None,
                "win_rate_b": rec_b[map_name][0] if rec_b[map_name][1] else None,
            },
            "posterior_team_rate": {"team_a": mean_a, "team_b": mean_b},
        }
    return {
        "pool": pool,
        "maps": estimates,
        "total_maps": {"team_a": total_a, "team_b": total_b},
        "covered_maps": {
            "team_a": sum(rec_a[m][1] >= cfg["min_maps_per_selected_map"] for m in pool),
            "team_b": sum(rec_b[m][1] >= cfg["min_maps_per_selected_map"] for m in pool),
        },
        "overall_map_rate": {"team_a": overall_a, "team_b": overall_b},
        "elo_series_probability_a": base_series,
        "elo_neutral_map_probability_a": base_map,
        "roster": {
            "team_a": roster_a, "team_b": roster_b,
            "odds_multiplier_a": penalty_a, "odds_multiplier_b": penalty_b,
        },
    }


def simulate_veto(estimates, sequence=None):
    """Deterministic strength-based BO3 veto; returns picks then decider."""
    sequence = tuple(sequence or CONFIG["veto_sequence"])
    if len(sequence) != 6:
        raise SimulationError("veto_sequence must have six actions")
    remaining = sorted(estimates["pool"])
    picks = []
    steps = []
    for token in sequence:
        team, sep, action = str(token).partition("_")
        if sep != "_" or team not in ("A", "B") or action not in ("ban", "pick"):
            raise SimulationError(f"invalid veto action {token!r}")
        if not remaining:
            raise SimulationError("veto_sequence exhausted the pool")
        if action == "pick":
            key = (lambda m: (estimates["maps"][m]["probability_a"], m))
            chosen = (max(remaining, key=key) if team == "A"
                      else min(remaining, key=lambda m: (estimates["maps"][m]["probability_a"], m)))
            picks.append(chosen)
        else:
            # A removes B's strongest (lowest P(A)); B removes A's strongest.
            chosen = (min(remaining, key=lambda m: (estimates["maps"][m]["probability_a"], m))
                      if team == "A" else
                      max(remaining, key=lambda m: (estimates["maps"][m]["probability_a"], m)))
        remaining.remove(chosen)
        steps.append({"team": team, "action": action, "map": chosen})
    if len(picks) != 2 or len(remaining) != 1:
        raise SimulationError("veto_sequence must leave two picks and one decider")
    decider = remaining[0]
    return {"sequence": list(sequence), "steps": steps, "picks": picks, "decider": decider,
            "maps": picks + [decider]}


def sufficiency_reasons(engine_input, estimates, veto, config=None):
    cfg = dict(CONFIG if config is None else config)
    reasons = []
    private = set(cfg["private_teams"])
    for side in ("a", "b"):
        if str(engine_input.get(f"team_{side}", "")).strip().upper() in private:
            reasons.append(f"private_roster_team_{side}")
    for side in ("team_a", "team_b"):
        if estimates["total_maps"][side] < cfg["min_total_maps"]:
            reasons.append(f"{side}_total_maps_below_{cfg['min_total_maps']}")
        if estimates["covered_maps"][side] < cfg["min_covered_maps"]:
            reasons.append(f"{side}_covered_maps_below_{cfg['min_covered_maps']}")
    for map_name in veto["maps"]:
        sample = estimates["maps"][map_name]["sample"]
        for side in ("team_a", "team_b"):
            if sample[side] < cfg["min_maps_per_selected_map"]:
                reasons.append(f"{side}_{map_name}_maps_below_{cfg['min_maps_per_selected_map']}")
    return sorted(set(reasons))


def _generated_at(value=None):
    if value is None:
        return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
    if not isinstance(value, str) or not value:
        raise SimulationError("generated_at must be a non-empty ISO string")
    return value


def _input_payload(match_id, engine_input, fair_price_a, cfg):
    return {
        "match_id": str(match_id),
        "engine_input": engine_input,
        "de_vigged_price_a": fair_price_a,
        "config": cfg,
    }


def _market_result(sim_probability_a, fair_price_a, threshold_pp):
    out = {
        "de_vigged_probability_a": fair_price_a,
        "edge_pp_a": None,
        "edge_pp_b": None,
        "threshold_pp": threshold_pp,
        "plus_ev_team_a": False,
        "plus_ev_team_b": False,
    }
    if fair_price_a is None:
        return out
    price = _number(fair_price_a, "de_vigged_price_a", 0.0, 1.0)
    edge_a = (sim_probability_a - price) * 100.0
    out.update({
        "de_vigged_probability_a": price,
        "edge_pp_a": edge_a,
        "edge_pp_b": -edge_a,
        "plus_ev_team_a": edge_a >= threshold_pp,
        "plus_ev_team_b": -edge_a >= threshold_pp,
    })
    return out


def simulate_match(match_id, engine_input, seed, de_vigged_price_a=None,
                   generated_at=None, sims=None, config=None):
    """Build one output envelope. Defects and thin inputs contain no result."""
    cfg = dict(CONFIG if config is None else config)
    count = cfg["sims"] if sims is None else int(sims)
    if count <= 0:
        raise SimulationError("sims must be positive")
    seed = int(seed)
    if not isinstance(engine_input, dict):
        raise SimulationError("engine_input must be an object")
    teams = {"team_a": str(engine_input.get("team_a", "")),
             "team_b": str(engine_input.get("team_b", ""))}
    if not teams["team_a"] or not teams["team_b"] or teams["team_a"] == teams["team_b"]:
        raise SimulationError("team_a and team_b must be distinct non-empty names")
    fair = (None if de_vigged_price_a is None
            else _number(de_vigged_price_a, "de_vigged_price_a", 0.0, 1.0))
    inputs_hash = sha256(_input_payload(match_id, engine_input, fair, cfg))
    common = {
        "schema": cfg["schema"],
        "model_version": cfg["model_version"],
        "match_id": str(match_id),
        "teams": teams,
        "generated_at": _generated_at(generated_at),
        "seed": seed,
        "inputs_hash": inputs_hash,
    }
    estimates = estimate_map_probabilities(engine_input, cfg)
    veto = simulate_veto(estimates, cfg["veto_sequence"])
    reasons = sufficiency_reasons(engine_input, estimates, veto, cfg)
    if reasons:
        return dict(common, insufficient_data=True, reasons=reasons, result=None)

    order = veto["maps"]
    probs = [estimates["maps"][name]["probability_a"] for name in order]
    exact = exact_bo3(*probs)
    rng = random.Random(seed)
    series_a = 0
    scores = {key: 0 for key in SCORE_KEYS}
    map_counts = [{"slot": i + 1, "map": name, "played": 0, "team_a_wins": 0,
                   "team_b_wins": 0} for i, name in enumerate(order)]
    for _ in range(count):
        a_wins = b_wins = 0
        for i, probability in enumerate(probs):
            if a_wins == 2 or b_wins == 2:
                break
            a_map = rng.random() < probability
            map_counts[i]["played"] += 1
            map_counts[i]["team_a_wins"] += int(a_map)
            map_counts[i]["team_b_wins"] += int(not a_map)
            a_wins += int(a_map)
            b_wins += int(not a_map)
        if a_wins == 2:
            series_a += 1
            scores["team_a_2_0" if b_wins == 0 else "team_a_2_1"] += 1
        else:
            scores["team_b_2_0" if a_wins == 0 else "team_b_2_1"] += 1
    sim_probability_a = series_a / count
    delta_pp = abs(sim_probability_a - exact) * 100.0
    cross_check = {
        "passed": delta_pp <= cfg["cross_check_tolerance_pp"],
        "tolerance_pp": cfg["cross_check_tolerance_pp"],
        "absolute_error_pp": delta_pp,
    }
    if not cross_check["passed"]:
        return dict(common, insufficient_data=False, defective=True,
                    reasons=["simulation_exact_cross_check_failed"], result=None,
                    cross_check=cross_check)

    score_dist = {key: {"count": value, "probability": value / count}
                  for key, value in scores.items()}
    modal_key = max(SCORE_KEYS, key=lambda key: (scores[key], -SCORE_KEYS.index(key)))
    modal_a = modal_key.startswith("team_a")
    map_order = []
    for slot, name in enumerate(order, 1):
        est = estimates["maps"][name]
        map_order.append({"slot": slot, "map": name, **est})
    result = dict(common, insufficient_data=False, sims_run=count, map_order=map_order,
                  veto={"assumption": "deterministic_strength", **veto},
                  series_win={
                      "team_a": {"wins": series_a, "probability": sim_probability_a},
                      "team_b": {"wins": count - series_a, "probability": 1.0 - sim_probability_a},
                  },
                  scoreline_distribution=score_dist,
                  most_common_scoreline={
                      "team": teams["team_a"] if modal_a else teams["team_b"],
                      "score": "2-0" if modal_key.endswith("2_0") else "2-1",
                      "count": scores[modal_key],
                      "probability": scores[modal_key] / count,
                  },
                  per_map_win_counts=map_counts,
                  exact_series_probability_a=exact,
                  cross_check=cross_check,
                  market=_market_result(sim_probability_a, fair, cfg["edge_threshold_pp"]))
    validate_result(result)
    return result


def validate_result(result):
    """Small stdlib contract validator; raises SimulationError on a bad result."""
    if not isinstance(result, dict):
        raise SimulationError("result must be an object")
    if result.get("insufficient_data"):
        if result.get("result", object()) is not None:
            raise SimulationError("insufficient-data output must contain result=null")
        return True
    missing = sorted(REQUIRED_RESULT_FIELDS - set(result))
    if missing:
        raise SimulationError(f"result missing fields: {missing}")
    n = result["sims_run"]
    if n != sum(v["count"] for v in result["scoreline_distribution"].values()):
        raise SimulationError("scoreline counts do not sum to sims_run")
    if n != sum(v["wins"] for v in result["series_win"].values()):
        raise SimulationError("series win counts do not sum to sims_run")
    if len(result["map_order"]) != 3:
        raise SimulationError("map_order must contain three maps")
    if not result["cross_check"]["passed"]:
        raise SimulationError("failed exact cross-check is not publishable")
    return True


def fixed_p_check(probability, seed, sims=10_000):
    """Seeded fixed-p acceptance diagnostic, independent of match inputs."""
    p = _number(probability, "probability", 0.0, 1.0)
    rng = random.Random(int(seed))
    wins = 0
    for _ in range(int(sims)):
        a = sum(rng.random() < p for _ in range(3))
        wins += a >= 2
    simulated = wins / sims
    exact = fixed_p_bo3(p)
    return {"map_probability": p, "simulated": simulated, "exact": exact,
            "absolute_error_pp": abs(simulated - exact) * 100.0,
            "passed": abs(simulated - exact) * 100.0 <= CONFIG["cross_check_tolerance_pp"]}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.strip().splitlines()[0])
    parser.add_argument("input", help="JSON: {match_id, engine_input, seed, de_vigged_price_a?}")
    parser.add_argument("--generated-at", help="fixed ISO timestamp for an exact replay")
    args = parser.parse_args(argv)
    with open(args.input, encoding="utf-8") as handle:
        payload = json.load(handle)
    result = simulate_match(payload["match_id"], payload["engine_input"], payload["seed"],
                            payload.get("de_vigged_price_a"), args.generated_at)
    print(json.dumps(result, indent=2, ensure_ascii=False, sort_keys=True))
    return 0 if not result.get("defective") else 1


if __name__ == "__main__":
    sys.exit(main())
