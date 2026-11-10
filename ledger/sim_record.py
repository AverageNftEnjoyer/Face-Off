#!/usr/bin/env python3
"""
sim_record.py -- run and append one Monte Carlo challenger result.

The command anchors to an existing champion prediction_ledger entry. It never
updates that entry and never supplies recorded_at; Postgres records insertion
time. Prices are caller-supplied and this module performs no odds fetch.

Usage:
  python ledger/sim_record.py PREDICTION_ID --seed 123 [--price-a 0.55] [--dry-run]
"""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402,F401

import ledger_contract as LC  # noqa: E402
import queries  # noqa: E402
import sim  # noqa: E402


class SimulationRecordError(RuntimeError):
    """A result is not safe to append."""


def pricing_payload(result):
    """The deterministic modeled odds, excluding RNG counts and market price."""
    probabilities = [row["probability_a"] for row in result["map_order"]]
    p1, p2, p3 = probabilities
    split = p1 * (1.0 - p2) + (1.0 - p1) * p2
    return {
        "maps": [{"map": row["map"], "probability_a": row["probability_a"]}
                 for row in result["map_order"]],
        "series_probability_a": result["exact_series_probability_a"],
        "scoreline_probabilities": {
            "team_a_2_0": p1 * p2,
            "team_a_2_1": split * p3,
            "team_b_2_1": split * (1.0 - p3),
            "team_b_2_0": (1.0 - p1) * (1.0 - p2),
        },
    }


def pricing_hash(result):
    return LC.sha256(LC.canon(pricing_payload(result)))


def state_purity_problem(previous, result, engine_input_hash):
    """Why a new result contradicts a prior one, or None.

    Changed point-in-time model state with byte-identical deterministic odds is
    the required non-repetition defect. The reverse direction catches runtime
    nondeterminism for the same state and seed.
    """
    if not previous:
        return None
    new_pricing = pricing_hash(result)
    if previous["engine_input_hash"] != engine_input_hash and previous["pricing_hash"] == new_pricing:
        return "changed engine state produced identical modeled odds"
    if (previous["engine_input_hash"] == engine_input_hash
            and str(previous["seed"]) == str(result["seed"])
            and previous["pricing_hash"] != new_pricing):
        return "same engine state and seed produced different modeled odds"
    return None


def build_record(anchor, seed, price_a=None, generated_at=None):
    snapshot = anchor.get("state_snapshot") or {}
    engine_input = snapshot.get("engine_input")
    if not isinstance(engine_input, dict):
        raise SimulationRecordError("champion entry has no engine_input snapshot")
    computed_hash = LC.input_hash(engine_input)
    if computed_hash != anchor.get("input_hash"):
        raise SimulationRecordError("champion entry input_hash disagrees with its engine_input")
    result = sim.simulate_match(anchor["match_key"], engine_input, seed, price_a, generated_at)
    if result.get("insufficient_data"):
        raise SimulationRecordError("insufficient data: " + ", ".join(result["reasons"]))
    if result.get("defective") or not result.get("cross_check", {}).get("passed"):
        raise SimulationRecordError("simulation/exact cross-check failed")
    model_version = result["model_version"]
    p_hash = pricing_hash(result)
    simulation_id = LC.sha256(LC.canon({
        "anchor_entry_hash": anchor["entry_hash"],
        "result": result,
    }))
    return {
        "simulation_id": simulation_id,
        "anchor_entry_hash": anchor["entry_hash"],
        "champion_prediction_id": anchor["prediction_id"],
        "match_key": anchor["match_key"],
        "model_version": model_version,
        "engine_input_hash": computed_hash,
        "inputs_hash": result["inputs_hash"],
        "seed": str(result["seed"]),
        "sims_run": result["sims_run"],
        "generated_at": result["generated_at"],
        "pricing_hash": p_hash,
        "result": result,
    }


def record(prediction_id, seed, price_a=None, generated_at=None, dry_run=False):
    anchor = queries.simulation_anchor(prediction_id)
    if anchor is None:
        raise SimulationRecordError(f"no champion ledger entry {prediction_id!r}")
    row = build_record(anchor, seed, price_a, generated_at)
    previous = queries.simulation_latest(row["match_key"], row["model_version"])
    problem = state_purity_problem(previous, row["result"], row["engine_input_hash"])
    if problem:
        raise SimulationRecordError(f"state-purity defect: {problem}")
    status = "dry-run" if dry_run else queries.simulation_result_insert(row)
    return status, row["result"]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.strip().splitlines()[0])
    parser.add_argument("prediction_id")
    parser.add_argument("--seed", required=True, type=int)
    parser.add_argument("--price-a", type=float, help="caller-supplied de-vigged P(team A)")
    parser.add_argument("--generated-at", help="fixed ISO timestamp for replay")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    try:
        status, result = record(args.prediction_id, args.seed, args.price_a,
                                args.generated_at, args.dry_run)
    except (SimulationRecordError, queries.DBError) as error:
        print(f"sim record refused: {error}", file=sys.stderr)
        return 1
    print(json.dumps({"status": status, "result": result}, indent=2,
                     sort_keys=True, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
