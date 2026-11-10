#!/usr/bin/env python3
"""
sim_validation.py -- point-in-time validation for the BO3 simulation challenger.

The harness reads scored champion ledger entries and reuses each immutable
state_snapshot.engine_input.  Therefore every row sees only the state recorded
for that call; no future map result is used to construct its inputs.
"""
import argparse
import json
import math
import os
import sys
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402

import ledger_contract as LC  # noqa: E402
import ledger_store as LS  # noqa: E402
import sim  # noqa: E402
import backtest as bt  # noqa: E402


REPORT_TEMPLATE = {
    "schema": 2,
    "generated_at": None,
    "scope": {
        "floor": LC.BACKFILL_FLOOR,
        "format": "BO3",
        "evidence": "scored champion entries; recorded point-in-time engine_input",
    },
    "coverage": {
        "scored_champion": 0,
        "bo3": 0,
        "gate_pass": 0,
        "eligible": 0,
        "insufficient_data": 0,
        "defective": 0,
        "reasons": {},
    },
    "paired": {
        "challenger": {"n": 0, "log_loss": None, "brier": None},
        "champion": {"n": 0, "log_loss": None, "brier": None},
        "verdict": None,
    },
    "calibration": {"challenger": [], "champion": []},
    "coverage_waterfall": {},
    "ablation_original_eligible": {},
    "variants": {},
    "fixed_p_checks": [],
    "reference_full_ledger": None,
    "assumptions": [
        "The challenger has fixed parameters; walk-forward refers to the point-in-time state of each row.",
        "Metrics compare challenger and champion on the identical eligible subset.",
        "A gated or defective row contributes no probability and is not scored.",
        "The 90-day cutoff is baked into recorded engine inputs, so this ledger-only harness cannot count its counterfactual exclusions.",
        "The revised gate is shadow-only and never changes sim.CONFIG.",
        "The observed-map oracle joins current rated matches by Liquipedia id and is marked matches-known-now.",
    ],
}


def _utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _loss(probability_a, a_won):
    p = min(1.0 - 1e-15, max(1e-15, probability_a))
    return -math.log(p if a_won else 1.0 - p)


def _brier(probability_a, a_won):
    return (probability_a - (1.0 if a_won else 0.0)) ** 2


def _mc_rejection_probability(probability, sims, tolerance_pp):
    """Continuity-corrected binomial normal approximation for |p_hat-p| > tolerance."""
    mean = sims * probability
    sd = math.sqrt(sims * probability * (1.0 - probability))
    if not sd:
        return 0.0
    tolerance = tolerance_pp / 100.0
    lower_max = math.ceil(sims * (probability - tolerance)) - 1
    upper_min = math.floor(sims * (probability + tolerance)) + 1
    cdf = lambda z: 0.5 * (1.0 + math.erf(z / math.sqrt(2.0)))  # noqa: E731
    lower = cdf((lower_max + 0.5 - mean) / sd)
    upper = 1.0 - cdf((upper_min - 0.5 - mean) / sd)
    return min(1.0, max(0.0, lower + upper))


def _metrics(rows, key):
    if not rows:
        return {"n": 0, "log_loss": None, "brier": None}
    return {
        "n": len(rows),
        "log_loss": sum(_loss(row[key], row["a_won"]) for row in rows) / len(rows),
        "brier": sum(_brier(row[key], row["a_won"]) for row in rows) / len(rows),
    }


def _calibration(rows, key):
    buckets = []
    for index in range(10):
        lo = 0.5 + index * 0.05
        hi = lo + 0.05
        selected = []
        for row in rows:
            p_a = row[key]
            favourite_probability = max(p_a, 1.0 - p_a)
            if (lo <= favourite_probability < hi) or (index == 9 and favourite_probability == 1.0):
                favourite_won = row["a_won"] if p_a >= 0.5 else not row["a_won"]
                selected.append((favourite_probability, favourite_won))
        buckets.append({
            "lo": lo,
            "hi": hi,
            "n": len(selected),
            "stated": (sum(p for p, _ in selected) / len(selected)) if selected else None,
            "realized": (sum(won for _, won in selected) / len(selected)) if selected else None,
        })
    return buckets


def _current_reference():
    path = os.path.join(paths.DATA, "ledger_metrics.json")
    try:
        with open(path, encoding="utf-8") as handle:
            report = json.load(handle)
        all_time = report["windows"]["all"]
        return {
            "as_of": report.get("as_of"),
            "n": all_time["model"]["n"],
            "champion_log_loss": all_time["model"]["log_loss"],
            "champion_brier": all_time["model"]["brier"],
            "champion_stated": all_time["model"]["stated"],
            "elo_baseline_log_loss": all_time["baseline"]["log_loss"],
            "note": "Reference only; verdict uses the paired eligible subset.",
        }
    except (OSError, KeyError, TypeError, ValueError):
        return None


def _scored_champions(lines):
    entries = LS.materialize(lines).values()
    out = []
    for entry in entries:
        if LC.is_shadow(entry) or entry.get("status") != "scored":
            continue
        day = (entry.get("match_ref") or {}).get("day")
        if not day or day < LC.BACKFILL_FLOOR:
            continue
        if not entry.get("outcome"):
            continue
        out.append(entry)
    # A superseded entry is not scored, but keep the latest defensively if an
    # imported fixture violates that normal shape.
    by_match = {}
    for entry in sorted(out, key=lambda item: (item.get("recorded_at") or "", item["prediction_id"])):
        by_match[entry["match_key"]] = entry
    return list(by_match.values())


def _verdict(challenger, champion):
    if not challenger["n"]:
        return "no verdict: no eligible paired rows"
    if challenger["log_loss"] < champion["log_loss"] - 1e-12:
        return "challenger beats champion on the paired eligible subset"
    if challenger["log_loss"] > champion["log_loss"] + 1e-12:
        return "challenger loses to champion on the paired eligible subset"
    return "challenger ties champion on the paired eligible subset"


def _gate_flags(reasons):
    """Rule-level flags from detailed reason codes (one match can flag many)."""
    return {
        "private_roster": any(reason.startswith("private_roster_") for reason in reasons),
        "min_total_maps": any("_total_maps_below_" in reason for reason in reasons),
        "five_of_seven_maps": any("_covered_maps_below_" in reason for reason in reasons),
        "veto_selected_maps": any("_maps_below_" in reason
                                  and "_total_maps_" not in reason
                                  and "_covered_maps_" not in reason for reason in reasons),
    }


def _coverage_waterfall(entries):
    rows = []
    missing = 0
    for entry in entries:
        match_ref = entry.get("match_ref") or {}
        if (match_ref.get("best_of") or 3) != 3:
            continue
        engine_input = (entry.get("state_snapshot") or {}).get("engine_input")
        if not isinstance(engine_input, dict):
            missing += 1
            continue
        estimates = sim.estimate_map_probabilities(engine_input, sim.CONFIG)
        veto = sim.simulate_veto(estimates, sim.CONFIG["veto_sequence"])
        reasons = sim.sufficiency_reasons(engine_input, estimates, veto, sim.CONFIG)
        rows.append(_gate_flags(reasons))
    names = ("min_total_maps", "five_of_seven_maps", "veto_selected_maps", "private_roster")
    standalone = {name: sum(flags[name] for flags in rows) for name in names}
    remaining = list(rows)
    sequential = {}
    for name in names:
        killed = sum(flags[name] for flags in remaining)
        sequential[name] = {"killed_here": killed, "remaining": len(remaining) - killed}
        remaining = [flags for flags in remaining if not flags[name]]
    return {
        "bo3_with_engine_input": len(rows),
        "missing_engine_input": missing,
        "rated_plane_only": {
            "killed": 0,
            "status": "universe definition",
            "note": "Every ledger row is already an S/A champion call; B-tier data is not evaluated or admitted.",
        },
        "ninety_day_window": {
            "killed": None,
            "status": "not identifiable from ledger snapshots",
            "note": "The snapshot contains only the already-truncated 90-day map aggregates, not older map events.",
        },
        "standalone_kills": standalone,
        "sequential_order": list(names),
        "sequential": sequential,
        "binding_rule": max(names, key=lambda name: (standalone[name], -names.index(name))),
        "insufficient_union": sum(any(flags.values()) for flags in rows),
    }


def _actual_maps():
    """Current rated-corpus map order by Liquipedia id; diagnostic only."""
    try:
        return {
            str(match["match_id"]): [row["map"] for row in match.get("maps", []) if row.get("map")]
            for match in bt.load_matches()
        }
    except (OSError, KeyError, TypeError, ValueError):
        return {}


def _evaluate(entries, config, generated_at, actual_maps):
    paired = []
    exact_rows = []
    reasons = {}
    coverage = {
        "scored_champion": len(entries), "bo3": 0, "gate_pass": 0, "eligible": 0,
        "insufficient_data": 0, "defective": 0, "reasons": {},
    }
    for entry in entries:
        match_ref = entry.get("match_ref") or {}
        if (match_ref.get("best_of") or 3) != 3:
            continue
        coverage["bo3"] += 1
        engine_input = (entry.get("state_snapshot") or {}).get("engine_input")
        if not isinstance(engine_input, dict):
            reason = "missing_engine_input"
            reasons[reason] = reasons.get(reason, 0) + 1
            coverage["insufficient_data"] += 1
            continue
        seed = int(sim.sha256({"match_key": entry["match_key"], "inputs": engine_input})[:16], 16)
        output = sim.simulate_match(entry["match_key"], engine_input, seed,
                                    generated_at=generated_at, config=config)
        if output.get("insufficient_data"):
            coverage["insufficient_data"] += 1
            for reason in output["reasons"]:
                reasons[reason] = reasons.get(reason, 0) + 1
            continue
        winner = entry["outcome"]["winner"]
        team_a = match_ref["team_a"]
        estimates = sim.estimate_map_probabilities(engine_input, config)
        veto = sim.simulate_veto(estimates, config["veto_sequence"])
        veto_exact = sim.exact_bo3(
            *(estimates["maps"][name]["probability_a"] for name in veto["maps"])
        )
        mean_map_p = (sum(row["probability_a"] for row in estimates["maps"].values())
                      / len(estimates["maps"]))
        exact_row = {
            "match_key": entry["match_key"],
            "a_won": winner == team_a,
            "champion_p_a": entry["prob_a"],
            "no_veto_exact_p_a": sim.fixed_p_bo3(mean_map_p),
            "veto_exact_p_a": veto_exact,
        }
        played = actual_maps.get(str(match_ref.get("source_id")), [])
        if len(played) == 3 and all(name in estimates["maps"] for name in played):
            exact_row["oracle_exact_p_a"] = sim.exact_bo3(
                *(estimates["maps"][name]["probability_a"] for name in played)
            )
        exact_rows.append(exact_row)
        if output.get("defective"):
            coverage["defective"] += 1
            for reason in output["reasons"]:
                reasons[reason] = reasons.get(reason, 0) + 1
            continue
        no_veto_check = sim.fixed_p_check(mean_map_p, seed)
        paired.append(dict(exact_row, **{
            "challenger_p_a": output["series_win"]["team_a"]["probability"],
            "no_veto_p_a": no_veto_check["simulated"],
        }))
    coverage["gate_pass"] = len(exact_rows)
    coverage["eligible"] = len(paired)
    coverage["reasons"] = dict(sorted(reasons.items()))
    challenger = _metrics(paired, "challenger_p_a")
    champion = _metrics(paired, "champion_p_a")
    return {
        "coverage": coverage,
        "paired": {"challenger": challenger, "champion": champion,
                   "verdict": _verdict(challenger, champion)},
        "calibration": {
            "challenger": _calibration(paired, "challenger_p_a"),
            "champion": _calibration(paired, "champion_p_a"),
        },
        "exact_gate_pass": {
            "champion": _metrics(exact_rows, "champion_p_a"),
            "no_veto": _metrics(exact_rows, "no_veto_exact_p_a"),
            "predicted_veto": _metrics(exact_rows, "veto_exact_p_a"),
            "observed_maps_oracle": _metrics(
                [row for row in exact_rows if "oracle_exact_p_a" in row],
                "oracle_exact_p_a",
            ),
            "oracle_note": (
                "Current matches.json supplies all three observed maps only for series that reached "
                "a decider; this outcome-selected diagnostic is not a promotion comparison."
            ),
        },
        "monte_carlo_acceptance": {
            "runs": config["sims"],
            "tolerance_pp": config["cross_check_tolerance_pp"],
            "observed_rejections": coverage["defective"],
            "expected_rejections_approx": sum(
                _mc_rejection_probability(
                    row["veto_exact_p_a"],
                    config["sims"],
                    config["cross_check_tolerance_pp"],
                )
                for row in exact_rows
            ),
            "method": "sum of continuity-corrected binomial normal tail approximations",
        },
        "rows": paired,
        "exact_rows": exact_rows,
    }


def validate(lines, generated_at=None):
    report = json.loads(json.dumps(REPORT_TEMPLATE))
    report["generated_at"] = generated_at or _utc_now()
    entries = _scored_champions(lines)
    actual_maps = _actual_maps()
    original = _evaluate(entries, sim.CONFIG, report["generated_at"], actual_maps)
    revised = _evaluate(entries, sim.REVISED_GATE_CONFIG, report["generated_at"], actual_maps)
    report["coverage"] = original["coverage"]
    report["paired"] = original["paired"]
    report["calibration"] = original["calibration"]
    report["coverage_waterfall"] = _coverage_waterfall(entries)
    rows = original["rows"]
    report["ablation_original_eligible"] = {
        "rule": "same original-gate rows; no-veto uses the mean of all seven map estimates as fixed p",
        "champion": _metrics(rows, "champion_p_a"),
        "challenger_no_veto": _metrics(rows, "no_veto_p_a"),
        "challenger_with_veto": _metrics(rows, "challenger_p_a"),
        "exact_sensitivity": {
            "no_veto": _metrics(rows, "no_veto_exact_p_a"),
            "with_veto": _metrics(rows, "veto_exact_p_a"),
        },
    }
    report["variants"] = {
        "original_gate": {
            key: value for key, value in original.items() if key not in ("rows", "exact_rows")
        },
        "revised_total20_shadow": {
            key: value for key, value in revised.items() if key not in ("rows", "exact_rows")
        },
    }
    report["fixed_p_checks"] = [
        sim.fixed_p_check(p, seed) for p, seed in ((0.4, 4004), (0.5, 5005), (0.6, 6006))
    ]
    report["reference_full_ledger"] = _current_reference()
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.strip().splitlines()[0])
    parser.add_argument("--ledger", default=LC.LEDGER, help="postgres (default) or ledger JSONL fixture")
    parser.add_argument("--output", help="optional JSON report path")
    parser.add_argument("--generated-at", help="fixed report timestamp")
    args = parser.parse_args(argv)
    try:
        report = validate(LS.read(args.ledger), args.generated_at)
    except LS.LedgerUnavailable as error:
        print(f"sim validation blocked: {error}", file=sys.stderr)
        return 2
    text = json.dumps(report, indent=2, sort_keys=True) + "\n"
    if args.output:
        with open(args.output, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
    print(text, end="")
    return 1 if any(not check["passed"] for check in report["fixed_p_checks"]) else 0


if __name__ == "__main__":
    sys.exit(main())
