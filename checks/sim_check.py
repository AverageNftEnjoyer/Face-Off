#!/usr/bin/env python3
"""
sim_check.py -- build-time cross-check of the simulator (model/sim.py, docs/architecture/simulator.md):
on a fixed sample of the bundle's calls (BO1, BO3 and BO5), a 10,000-run simulation must agree with the
closed form on every outcome of every market (sim.cross_check: within 2 pp, or within sampling noise for
a market conditional on a map being played). Exit 1 on any disagreement, 0 otherwise; a bundle with no
calls passes with a note. Cheap: the race round model (no history build), SAMPLE calls, seeds derived
from each call (deterministic), a few seconds.

  python checks/sim_check.py [viewer/data-bundle.json]

Growth: fixed (SAMPLE calls, whatever the bundle's size).
"""
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402
import sim  # noqa: E402

SAMPLE = {3: 12, 1: 4, 5: 4}   # calls checked per best-of, spread evenly over the bundle's calls


def sample(data):
    calls = sorted((m for e in data.get("events", []) for m in e.get("matches", []) if m.get("pred")),
                   key=lambda m: (m.get("day") or "", m.get("id") or ""))
    out = []
    for bo, k in SAMPLE.items():
        xs = [m for m in calls if m.get("bo") == bo]
        if xs:
            step = max(1, len(xs) // k)
            out += xs[::step][:k]
    return out


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    path = argv[0] if argv else os.path.join(paths.VIEWER, "data-bundle.json")
    with open(path, encoding="utf-8") as f:
        data = json.load(f)["data"]
    t0 = time.time()
    bad, worst, n = [], 0.0, 0
    for m in sample(data):
        try:
            run = sim.simulate(m, round_model=None, vmaps=data.get("vmaps"))
        except ValueError as e:      # a call with no chance for its best-of: nothing to check
            print(f"sim_check: skip {m.get('id')}: {e}")
            continue
        n += 1
        ck = run["check"]
        worst = max(worst, ck["worst_gap"])
        if not ck["ok"]:
            bad.append((m.get("id"), ck["fails"][:3]))
    if not n:
        print("sim_check: no calls in the bundle; nothing to check")
        return 0
    print(f"sim_check: {n} calls, worst sim vs closed-form gap {worst * 100:.2f} pp, "
          f"{len(bad)} disagreeing, {time.time() - t0:.1f}s")
    for mid, fails in bad:
        print(f"::error::sim_check: {mid}: " + "; ".join(
            f"{f['market']} {f['outcome']} sim {f['sim']:.4f} vs closed form {f['exact']:.4f} (of {f['of']})" for f in fails))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
