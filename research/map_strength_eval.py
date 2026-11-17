#!/usr/bin/env python3
"""Reproducible chronological diagnostic of the research map-strength candidate.

See docs/research/map-strength-2026-11-13.md for the frozen protocol. No network,
credentials, database, new tests, or production writes. Growth: O(historical maps)
scratch observations and a bounded coefficient artifact, never a site payload.
"""
import argparse
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
import hashlib
import gzip
import itertools
import json
import math
import os
from pathlib import Path
import random
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402
import backtest as BT  # noqa: E402
import map_strength as MS  # noqa: E402
import predictor as PR  # noqa: E402

GRID = tuple(itertools.product(("residual", "exposure"), (10.0, 25.0), (10.0, 100.0)))
PROTOCOL = Path(paths.ROOT) / "docs/research/map-strength-2026-11-13.md"
MODEL_CODE = Path(paths.ROOT) / "research/map_strength.py"
DEPENDENCIES = ("paths.py", "model/backtest.py", "model/predictor.py", "model/veto.py",
                "research/map_strength.py", "research/map_strength_eval.py")


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def write(path, value):
    Path(path).write_text(json.dumps(value, sort_keys=True, separators=(",", ":")), encoding="utf-8")


def local_matches():
    """Explicit JSON path: never honor FACEOFF_DATA_SOURCE=postgres."""
    return BT.load_matches(os.path.join(paths.DATA, "matches.json"))


def source_hashes():
    return {name: sha(Path(paths.ROOT) / name) for name in DEPENDENCIES}


def snapshot_sources(target):
    """Keep exact uncommitted source too; git revision alone cannot identify it."""
    for name in DEPENDENCIES:
        dest = target / "sources" / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes((Path(paths.ROOT) / name).read_bytes())


def runtime_snapshot():
    return {"predictor_config": PR.CONFIG, "veto_order": PR.VETO_ORDER,
            "shock_nodes": PR.SHOCK_NODES,
            "backtest_constants": {k: v for k, v in vars(BT).items()
                                   if k.isupper() and isinstance(v, (str, int, float, bool, list, tuple, dict))}}


def freeze_observations(target, maps, series, provenance, spec):
    """One gzip holds every fitting/scoring input, label and baseline, deduplicated.

    Training uses earlier maps that never appear in maps.json, so retain those
    too. References identify engine inputs by content, not mutable team names.
    """
    refs, engine_inputs = {}, []

    def pack(row):
        inp = row["input"]
        key = json.dumps(inp, sort_keys=True, separators=(",", ":"))
        if key not in refs:
            refs[key] = len(engine_inputs)
            engine_inputs.append(inp)
        return dict({k: v for k, v in row.items() if k != "input"}, input_ref=refs[key])

    doc = {"schema": 1, "provenance": provenance, "protocol": spec,
           "runtime": runtime_snapshot(), "engine_inputs": engine_inputs,
           "maps": [pack(row) for row in maps], "series": [pack(row) for row in series]}
    body = json.dumps(doc, sort_keys=True, separators=(",", ":")).encode("utf-8")
    dest = target / "frozen-observations.json.gz"
    dest.write_bytes(gzip.compress(body, mtime=0))
    return {"file": dest.name, "sha256": sha(dest), "compressed_bytes": dest.stat().st_size,
            "training_and_scoring_maps": len(maps), "series": len(series),
            "engine_inputs": len(engine_inputs)}


def thaw_observations(path):
    """No data-file reads: require the saved dependency sources, restore config."""
    doc = json.loads(gzip.decompress(Path(path).read_bytes()))
    if doc.get("schema") != 1:
        raise ValueError("unsupported frozen-observations schema")
    expected = doc["provenance"]["dependency_sha256"]
    if expected != source_hashes():
        raise ValueError("replay sources changed; run the saved sources/research/map_strength_eval.py instead")
    runtime = doc["runtime"]
    PR.CONFIG.clear()
    PR.CONFIG.update(runtime["predictor_config"])
    PR.VETO_ORDER.clear()
    PR.VETO_ORDER.update({int(k): v for k, v in runtime["veto_order"].items()})
    PR.SHOCK_NODES = runtime["shock_nodes"]
    PR._SHOCK_Z.clear()

    def unpack(row):
        return dict({k: v for k, v in row.items() if k != "input_ref"},
                    input=doc["engine_inputs"][row["input_ref"]])

    return doc, [unpack(row) for row in doc["maps"]], [unpack(row) for row in doc["series"]]


def loss(p, y):
    p = min(max(p, 1e-12), 1 - 1e-12)
    return -y * math.log(p) - (1 - y) * math.log(1 - p)


def metrics(rows, names=("flat", "current", "previous", "candidate")):
    if not rows:
        return {"maps": 0, "series": 0}
    result = {"maps": len(rows), "series": len({r["id"] for r in rows})}
    for key in names:
        result[key] = {"log_loss": sum(loss(r[key], r["y"]) for r in rows) / len(rows),
                       "brier": sum((r[key] - r["y"]) ** 2 for r in rows) / len(rows),
                       "mean_probability": sum(r[key] for r in rows) / len(rows),
                       "observed": sum(r["y"] for r in rows) / len(rows)}
    return result


def paired(rows, baseline, n=2000):
    groups = defaultdict(lambda: [0.0, 0.0])
    for r in rows:
        g = groups[r["id"]]
        g[0] += loss(r["candidate"], r["y"]) - loss(r[baseline], r["y"])
        g[1] += 1
    vals = list(groups.values())
    if not vals:
        return {"n_series": 0}
    rng, samples = random.Random(131126), []
    for _ in range(n):
        numerator = denominator = 0.0
        for _ in vals:
            a, b = rng.choice(vals)
            numerator += a
            denominator += b
        samples.append(numerator / denominator)
    samples.sort()
    return {"delta_log_loss": sum(v[0] for v in vals) / sum(v[1] for v in vals),
            "ci_95": [samples[int(n * .025)], samples[int(n * .975)]],
            "n_series": len(vals), "bootstrap_unit": "whole series", "replicates": n}


def quarters(start, end):
    day = date(2025, 1, 1)
    while day <= end:
        nxt = date(day.year + (day.month == 10), 1 if day.month == 10 else day.month + 3, 1)
        if nxt > start:
            yield day, min(nxt, end + timedelta(days=1))
        day = nxt


def inputs(until):
    """PIT feature rows; current named-map comparators copied from their raw path."""
    rows = BT.build_dataset(local_matches(), BT.load_lower(os.path.join(paths.DATA, "matches_lower.json")))
    maps, series = [], []
    for r in rows:
        m, inp = r["match"], r["input"]
        if m["date"] > until.isoformat():
            continue
        c = PR._compute(inp)
        p = PR.sigmoid(c["T"] * c["raw"] / c["shrink_k"])
        q = PR.flat_map_prob(p, 3)
        pool = PR._pool(inp)
        ra, _, _ = PR._team_maps(inp.get("maps_a"), pool)
        rb, _, _ = PR._team_maps(inp.get("maps_b"), pool)
        projections = {}
        for shape in (.15, .5):
            scale = c["T"] * shape / c["shrink_k"]
            _, shift = PR._scoreline_maps(c["veto"], p, scale)
            projections[shape] = {mp: PR.sigmoid(scale * PR.CONFIG["map_scale"] * (ra[mp] - rb[mp]) + shift) for mp in pool}
        mid = m.get("match_id") or str(m.get("id"))
        for index, mp in enumerate(m.get("maps", [])):
            if mp.get("winner") not in (m["team_a"], m["team_b"]) or not mp.get("map"):
                continue
            name = mp["map"]
            an = (inp.get("maps_raw_a", {}).get(name) or [None, 0])[1]
            bn = (inp.get("maps_raw_b", {}).get(name) or [None, 0])[1]
            maps.append({"id": mid, "date": m["date"], "bo": m["best_of"], "map": name,
                         "index": index, "y": int(mp["winner"] == m["team_a"]), "input": inp,
                         "baseline": q, "flat": q, "current": projections[.15].get(name, q),
                         "previous": projections[.5].get(name, q), "na": an, "nb": bn,
                         "raw_a": (inp.get("maps_raw_a", {}).get(name) or [None, 0])[0],
                         "raw_b": (inp.get("maps_raw_b", {}).get(name) or [None, 0])[0],
                         "outside_pool": name not in pool})
        bo = m["best_of"]
        current = q if bo == 1 else p if bo == 3 else sum(PR.series_scorelines([q] * 5)[:3])
        series.append({"id": mid, "date": m["date"], "bo": bo,
                       "y": int(m["winner"] == m["team_a"]), "input": inp,
                       "baseline": q, "current": current})
    return maps, series


def choose(training, fold_start):
    split = (fold_start - timedelta(days=90)).isoformat()
    early = [r for r in training if r["date"] < split]
    valid = [r for r in training if r["date"] >= split]
    if len(early) < 500 or len(valid) < 50:
        return None
    scored = []
    for family, prior, ridge in GRID:
        artifact = MS.fit(early, family, prior, ridge)
        score = sum(loss(MS.predict_map(r["input"], r["map"], artifact, r["baseline"])["p_a"], r["y"]) for r in valid) / len(valid)
        scored.append({"family": family, "prior": prior, "ridge": ridge, "validation_log_loss": score})
    best = min(scored, key=lambda r: r["validation_log_loss"])
    artifact = MS.fit(training, best["family"], best["prior"], best["ridge"])
    return artifact, {"selected": best, "grid": scored, "inner_training_maps": len(early), "inner_validation_maps": len(valid)}


def orient_sparse(rows):
    result = []
    for r in rows:
        for side, other in (("a", "b"), ("b", "a")):
            if r["n" + side] <= 2 and r["n" + other] >= 3:
                row = dict(r)
                if side == "b":
                    row["y"] = 1 - row["y"]
                    for key in ("flat", "current", "previous", "candidate"):
                        row[key] = 1 - row[key]
                result.append(row)
    return result


def run(out_dir, until=None, replay=None):
    start = time.monotonic()
    target = Path(out_dir).resolve()
    for forbidden in (Path(paths.DATA), Path(paths.ROOT) / "public", Path(paths.ROOT) / "out"):
        if target == forbidden.resolve() or forbidden.resolve() in target.parents:
            raise ValueError("research output cannot live in data/ or a published folder")
    target.mkdir(parents=True, exist_ok=True)
    frozen = None
    if replay:
        frozen, all_maps, all_series = thaw_observations(replay)
        saved_until = date.fromisoformat(frozen["provenance"]["until"])
        if until is not None and until != saved_until:
            raise ValueError("replay cutoff must equal the frozen cutoff")
        until, spec = saved_until, frozen["protocol"]
    else:
        until = until or min(date.today() - timedelta(days=1), max(date.fromisoformat(r["date"]) for r in local_matches()))
        spec = PROTOCOL.read_text(encoding="utf-8").split("## First scored run", 1)[0]
    (target / "protocol.md").write_text(spec, encoding="utf-8")
    try:
        git_revision = subprocess.check_output(["git", "-C", paths.ROOT, "rev-parse", "HEAD"], stderr=subprocess.DEVNULL, text=True).strip()
    except (OSError, subprocess.CalledProcessError):
        git_revision = None
    data_hashes = (frozen["provenance"]["inputs_sha256"] if frozen else
                   {name: sha(Path(paths.DATA) / name) if (Path(paths.DATA) / name).exists() else None
                    for name in ("matches.json", "matches_lower.json", "roster_events.json")})
    provenance = {"started_at": datetime.now(timezone.utc).isoformat(), "until": until.isoformat(),
                  "already_examined_history": True, "protocol_sha256": hashlib.sha256(spec.encode("utf-8")).hexdigest(),
                  "code_sha256": {"model": sha(MODEL_CODE), "evaluation": sha(__file__)},
                  "dependency_sha256": source_hashes(), "git_revision": git_revision,
                  "baseline_identity": MS.baseline_identity(), "inputs_sha256": data_hashes,
                  "replay_of": str(Path(replay).resolve()) if replay else None}
    snapshot_sources(target)
    write(target / "provenance.json", provenance)  # before candidate scoring
    if frozen is None:
        all_maps, all_series = inputs(until)
    provenance["frozen_observations"] = freeze_observations(target, all_maps, all_series, dict(provenance), spec)
    write(target / "provenance.json", provenance)  # frozen input hash before candidate scoring
    predicted, series_rows, folds = [], [], []
    latest = None
    for first, last in quarters(date(2025, 1, 1), until):
        train = [r for r in all_maps if r["date"] < first.isoformat()]
        test = [r for r in all_maps if first.isoformat() <= r["date"] < last.isoformat()]
        if not test:
            continue
        picked = choose(train, first)
        if picked is None:
            continue
        artifact, selection = picked
        latest = artifact
        for r in test:
            pred = MS.predict_map(r["input"], r["map"], artifact, r["baseline"])
            row = {k: v for k, v in r.items() if k not in ("input", "baseline")}
            row["candidate"] = pred["p_a"]
            row["fold"] = first.isoformat()
            predicted.append(row)
        for r in all_series:
            if first.isoformat() <= r["date"] < last.isoformat():
                try:
                    pred = MS.predict_match(r["input"], artifact, r["bo"], r["baseline"])
                except ValueError:  # historical inferred pool smaller than requested BO5
                    continue
                sr = {k: v for k, v in r.items() if k not in ("input", "baseline")}
                sr["candidate"] = pred["p_a"]
                sr["maps"] = pred["maps"]
                sr["map_marginals"] = pred["map_marginals"]
                series_rows.append(sr)
        block = {"from": first.isoformat(), "to_exclusive": last.isoformat(),
                 "training_maps": len(train), "test_maps": len(test), "artifact": artifact, **selection}
        folds.append(block)
        print("fold", first, "maps", len(test), "selected", selection["selected"], flush=True)
    if not predicted:
        raise ValueError("no eligible chronological folds")
    recent = [r for r in predicted if r["date"] >= "2025-12-01"]
    midpoint = sorted(r["date"] for r in predicted)[len(predicted) // 2]
    halves = [[r for r in predicted if r["date"] < midpoint], [r for r in predicted if r["date"] >= midpoint]]
    main = metrics(predicted)
    ci_current, ci_flat = paired(predicted, "current"), paired(predicted, "flat")
    series_metrics = metrics(series_rows, ("current", "candidate"))
    half_metrics = [metrics(r) for r in halves]
    checks = {"map_ll_ci_beats_current": ci_current["ci_95"][1] < 0,
              "map_ll_ci_beats_flat": ci_flat["ci_95"][1] < 0,
              "map_brier_no_worse": main["candidate"]["brier"] <= main["current"]["brier"],
              "halves_within_tolerance": all(r["candidate"]["log_loss"] - r["current"]["log_loss"] <= .005 for r in half_metrics),
              "series_within_tolerance": series_metrics["candidate"]["log_loss"] - series_metrics["current"]["log_loss"] <= .005}
    report = {"schema": 1, "provenance": provenance, "limitations": [
        "Already-examined development history, not a fresh confirmatory holdout.",
        "Current comparator is raw BO3-level named-map probability; not the calibrated format-specific UI path.",
        "Played maps are selected by actual historical vetoes; banned-map counterfactuals cannot be scored.",
        "Inputs contain 90-day S/A map history, not all practice or lower-tier map experience.",
        "Candidate series use a simulated veto; actual historic map identities are used only to score named-map predictions.",
        "Heuristic bands are not coverage-validated; BO1/BO5 and missing-map slices have low power."],
        "folds": folds, "maps": main, "recent_maps": metrics(recent),
        "paired_vs_current": ci_current, "paired_vs_flat": ci_flat,
        "recent_paired_vs_current": paired(recent, "current"), "recent_paired_vs_flat": paired(recent, "flat"),
        "halves": half_metrics, "half_split": midpoint,
        "by_format": {str(bo): metrics([r for r in predicted if r["bo"] == bo]) for bo in (1, 3, 5)},
        "series": series_metrics,
        "series_by_format": {str(bo): metrics([r for r in series_rows if r["bo"] == bo], ("current", "candidate")) for bo in (1, 3, 5)},
        "sparse_0_to_2_vs_3_plus": metrics(orient_sparse(predicted)),
        "out_of_pool_maps": sum(r["outside_pool"] for r in predicted),
        "gate": {"checks": checks, "historical_pass": all(checks.values()),
                 "production_promotion": False, "reason": "Only forward shadow testing can establish new evidence."},
        "seconds": time.monotonic() - start}
    write(target / "report.json", report)
    write(target / "folds.json", folds)
    write(target / "maps.json", predicted)
    write(target / "series.json", series_rows)
    if latest:
        # Explicit last outer-fold artifact, trained strictly before that fold.
        write(target / "research-artifact.json", latest)
    print(json.dumps({"maps": main, "series": series_metrics, "gate": report["gate"], "seconds": report["seconds"], "out": str(target)}, indent=2))
    return report


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", default=os.path.join(tempfile.gettempdir(), "faceoff-map-strength-2026-11-13"))
    ap.add_argument("--until", type=date.fromisoformat)
    ap.add_argument("--replay", help="frozen-observations.json.gz; replay without local history or roster files")
    args = ap.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    run(args.out, args.until, args.replay)


if __name__ == "__main__":
    main()
