#!/usr/bin/env python3
"""
elo_decay_ablation.py -- walk-forward ablation of the Elo decay / inertia
candidates in model/backtest.py (ELO_DECAY), against the current Elo.

QUESTION. Does any candidate make the base-strength input better, held out?
Only base strength changes: the engine runs with the SHIPPED predictor CONFIG
(blend weights frozen, never refitted here), fed the candidate's Elo.

CANDIDATES (each a small grid fixed before running; see GRIDS)
  inactivity   decay toward 1500 after a grace period without a rated series
  k_scale      a larger K for every series
  return_k     a larger K for a team's first series back after a gap
  vrs_anchor   bounded pull toward the Elo matching the team's VRS pool rank
  inact+return the two Elo-only mechanisms together

WALK-FORWARD SELECTION (no peeking). Rows = BO3 series with >= 5 prior series
on both sides (select_eval), test blocks = walkforward.blocks (91 days, first
block at eval row 400). In each block every candidate uses the grid value with
the best log loss on all rows BEFORE the block (same metric, same model); the
blocks' predictions form the out-of-fold (OOF) set. Asserted: selection rows
are dated before the block.

STRESS SLICES (point in time, from the baseline replay; reported separately)
  gap30         either team's last rated series is >= 30 days before the match
  vrs_collapse  either team's VRS standing (newest snapshot published before
                the match) is >= 20 places worse than its best standing in
                snapshots published in the 183 days before the match

SHIP GATE (set by the owner before running; all must hold for a candidate)
  G1  full-engine OOF log loss < current Elo-only OOF log loss
  G2  full-engine OOF Brier <= 0.205
  G3  on each stress slice, full-engine log loss <= the current engine's
  A candidate that fails ships nothing; the divergence monitoring ships anyway.

Also writes the evidence behind the divergence thresholds
(checks/vrs_divergence.py): how often the Elo favourite won by how far it
trailed the underdog on VRS, and the Elo-vs-VRS pool-rank gap distribution.

USAGE (repo root):  python evaluation/elo_decay_ablation.py
Output: data/elo_decay_report.json. Stdlib only, deterministic.
"""
import argparse
import copy
import json
import os
import sys
from datetime import timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402

import backtest as bt  # noqa: E402
import predictor as pr  # noqa: E402
import vrs_ref  # noqa: E402
import walkforward as wf  # noqa: E402

OUT = os.path.join(paths.DATA, "elo_decay_report.json")
GAP_DAYS = 30
COLLAPSE_PLACES = 20
COLLAPSE_WINDOW = 183
BRIER_GATE = 0.205
GRIDS = {
    "inactivity": [{"inactivity": True, "inact_grace_days": g, "inact_half_life_days": hl}
                   for g in (30, 60) for hl in (60, 120, 240)],
    "k_scale": [{"k_scale": x} for x in (1.25, 1.5, 2.0)],
    "return_k": [{"return_k": True, "return_k_gap_days": GAP_DAYS, "return_k_boost": b, "return_k_series": n}
                 for b in (0.5, 1.0, 2.0) for n in (2, 4)],
    "vrs_anchor": [{"vrs_anchor": True, "vrs_anchor_weight": w, "vrs_anchor_cap": c}
                   for w in (0.15, 0.3, 0.5) for c in (75.0, 150.0)],
    "inact+return": [{"inactivity": True, "inact_grace_days": 30, "inact_half_life_days": hl, "return_k": True,
                      "return_k_gap_days": GAP_DAYS, "return_k_boost": b, "return_k_series": 4}
                     for hl in (120, 240) for b in (0.5, 1.0)],
}


def cfg(over):
    c = copy.deepcopy(bt.ELO_DECAY)
    c.update({"inactivity": False, "return_k": False, "vrs_anchor": False, "k_scale": 1.0})
    c.update(over)
    return c


def run_variant(matches, lower, over, ctx=None):
    """(eval rows, Elo-only ps, engine ps) under one decay config. ctx: a dict
    filled with the per-day context (baseline run only)."""
    hook = None
    if ctx is not None:
        def hook(h, day):
            ctx[day] = day_context(h, day)
    rows = bt.build_dataset(matches, lower, decay=cfg(over), on_day=hook)
    ev, _ = bt.select_eval(rows, bt.MIN_HISTORY)
    pe = [r["meta"]["p_elo"] for r in ev]
    pf = wf.with_config(copy.deepcopy(wf.CFG_SHIPPED), lambda: [pr.predict_match(dict(r["input"]))["p_a_exact"]
                                                                for r in ev])
    return ev, pe, pf


def day_context(h, day):
    """Point-in-time facts for every team at `day` (state = days < day)."""
    pool = [t for t, g in h.games.items() if g and (day - g[-1]["date"]).days <= bt.ACTIVE_DAYS]
    elo_rank = {t: i + 1 for i, t in enumerate(sorted(pool, key=lambda t: -h.feature_elo(t)))}
    snap = vrs_ref.snapshot_for(day)
    lo = (day - timedelta(days=COLLAPSE_WINDOW)).isoformat()
    recent = [s for s in vrs_ref.snapshots() if lo <= s["published"] < day.isoformat()]
    best = {}
    for s in recent:
        for t, (st, _) in vrs_ref.table(s).items():
            best[t] = min(best.get(t, st), st)
    return {"last": dict(h.last_rated), "elo_rank": elo_rank, "vrs_pool": vrs_ref.pool_ranks(snap, pool) if snap else {},
            "vrs": vrs_ref.table(snap) if snap else {}, "vrs_best": best, "snap": snap["as_of"] if snap else None}


def row_context(r, ctx):
    m, d = r["match"], bt._d(r["match"]["date"])
    c = ctx[d]
    out = {}
    for side, t in (("a", m["team_a"]), ("b", m["team_b"])):
        last = c["last"].get(t)
        out[f"gap_{side}"] = (d - last).days if last else None
        cur, best = c["vrs"].get(t), c["vrs_best"].get(t)
        out[f"collapse_{side}"] = bool(cur and best is not None and cur[0] - best >= COLLAPSE_PLACES)
        out[f"vrs_pool_{side}"] = c["vrs_pool"].get(t)
        out[f"elo_rank_{side}"] = c["elo_rank"].get(t)
        out[f"vrs_pts_{side}"] = cur[1] if cur else None
    out["gap30"] = any((out[f"gap_{s}"] or 0) >= GAP_DAYS for s in "ab")
    out["vrs_collapse"] = out["collapse_a"] or out["collapse_b"]
    return out


def metrics(ps, ys):
    n = len(ys)
    if not n:
        return {"n": 0}
    return {"n": n, "log_loss": round(bt.log_loss(ps, ys), 4), "brier": round(bt.brier(ps, ys), 4),
            "accuracy": round(bt.accuracy(ps, ys), 4)}


def oof_select(ev, grid_preds, blocks):
    """Walk-forward choice per block: the grid index with the best log loss on
    rows before the block. -> ({row index: p}, [(block start, chosen index)])."""
    idx = {id(r): i for i, r in enumerate(ev)}
    ys = [wf.label(r) for r in ev]
    out, picks = {}, []
    for start, _end, tr, te in blocks:
        tri = [idx[id(r)] for r in tr]
        assert all(ev[i]["match"]["date"] < start.isoformat() for i in tri)
        best = min(range(len(grid_preds)),
                   key=lambda g: bt.log_loss([grid_preds[g][i] for i in tri], [ys[i] for i in tri]))
        picks.append((start.isoformat(), best))
        for r in te:
            out[idx[id(r)]] = grid_preds[best][idx[id(r)]]
    return out, picks


def main(argv=None):
    ap = argparse.ArgumentParser(description="walk-forward ablation of the Elo decay candidates")
    ap.add_argument("--out", default=OUT)
    a = ap.parse_args(argv)
    matches, lower = bt.load_matches(), bt.load_lower()
    ctx = {}
    ev, pe0, pf0 = run_variant(matches, lower, {}, ctx)
    ys = [wf.label(r) for r in ev]
    rc = [row_context(r, ctx) for r in ev]
    blocks = wf.blocks(ev, wf.MIN_TRAIN, wf.BLOCK_DAYS)
    oof = sorted(i for _, _, _, te in blocks for i in [ev.index(r) for r in te])
    keys = [(r["match"]["date"], r["match"]["team_a"], r["match"]["team_b"]) for r in ev]

    def score(p_by_i):
        ps, yy = [p_by_i[i] for i in oof], [ys[i] for i in oof]
        res = {"all": metrics(ps, yy)}
        for sl in ("gap30", "vrs_collapse"):
            sel = [i for i in oof if rc[i][sl]]
            res[sl] = metrics([p_by_i[i] for i in sel], [ys[i] for i in sel])
        return res

    rep = {"oof_range": [ev[oof[0]]["match"]["date"], ev[oof[-1]]["match"]["date"]], "n_eval_rows": len(ev),
           "shipped_weights": {k: wf.CFG_SHIPPED[k] for k in wf.WKEY.values()},
           "baseline": {"elo_only": score(dict(enumerate(pe0))), "engine": score(dict(enumerate(pf0)))},
           "candidates": {}, "gate": {"brier_max": BRIER_GATE}}
    base_e, base_f = rep["baseline"]["elo_only"], rep["baseline"]["engine"]
    for name, grid in GRIDS.items():
        ge, gf = [], []
        for over in grid:
            ev2, pe, pf = run_variant(matches, lower, over)
            assert [(r["match"]["date"], r["match"]["team_a"], r["match"]["team_b"]) for r in ev2] == keys
            ge.append(pe)
            gf.append(pf)
            print(f"  {name} {over}: elo-only {bt.log_loss(pe, ys):.4f}, engine {bt.log_loss(pf, ys):.4f} (all rows)")
        se, picks_e = oof_select(ev, ge, blocks)
        sf, picks_f = oof_select(ev, gf, blocks)
        res = {"grid": grid, "elo_only": score(se), "engine": score(sf),
               "picked_engine": [[d, grid[g]] for d, g in picks_f],
               "picked_elo_only": [[d, grid[g]] for d, g in picks_e]}
        ps, yy = [sf[i] for i in oof], [ys[i] for i in oof]
        res["paired_engine_vs_current_engine"] = wf.paired(ps, [pf0[i] for i in oof], yy)
        res["paired_engine_vs_current_elo_only"] = wf.paired(ps, [pe0[i] for i in oof], yy)
        g1 = res["engine"]["all"]["log_loss"] < base_e["all"]["log_loss"]
        g2 = res["engine"]["all"]["brier"] <= BRIER_GATE
        g3 = all(res["engine"][sl]["log_loss"] <= base_f[sl]["log_loss"] for sl in ("gap30", "vrs_collapse")
                 if res["engine"][sl]["n"])
        res["gate"] = {"G1_beats_elo_only": g1, "G2_brier": g2, "G3_slices_not_worse": g3, "SHIP": g1 and g2 and g3}
        rep["candidates"][name] = res
        print(f"{name}: engine OOF {res['engine']['all']}, gate {res['gate']}")

    # evidence for the divergence thresholds (baseline Elo, OOF and earlier rows alike)
    deficit = []
    for i, r in enumerate(ev):
        c = rc[i]
        if c["vrs_pool_a"] is None or c["vrs_pool_b"] is None:
            continue
        fav_a = pe0[i] >= 0.5
        fv, dv = (c["vrs_pool_a"], c["vrs_pool_b"]) if fav_a else (c["vrs_pool_b"], c["vrs_pool_a"])
        deficit.append((fv - dv, ys[i] == (1 if fav_a else 0), max(pe0[i], 1 - pe0[i]), max(pf0[i], 1 - pf0[i])))
    buckets = [(-99, -1), (0, 4), (5, 9), (10, 14), (15, 99)]
    rep["divergence_evidence"] = {"rows_with_vrs": len(deficit), "fav_vrs_pool_deficit": [
        {"deficit_places": f"{lo}..{hi}", "n": len(s), "fav_won": round(sum(w for _, w, _, _ in s) / len(s), 3),
         "elo_said": round(sum(p for _, _, p, _ in s) / len(s), 3), "engine_said": round(sum(q for *_, q in s) / len(s), 3)}
        for lo, hi in buckets for s in [[x for x in deficit if lo <= x[0] <= hi]] if s]}
    gaps = sorted(abs(c["elo_rank_" + s] - c["vrs_pool_" + s]) for c in rc for s in "ab"
                  if c["elo_rank_" + s] and c["vrs_pool_" + s])
    rep["divergence_evidence"]["rank_gap_quantiles"] = {q: gaps[int(q * (len(gaps) - 1))]
                                                        for q in (0.5, 0.75, 0.9, 0.95, 0.99)} if gaps else {}
    with open(a.out, "w", encoding="utf-8", newline="\n") as f:
        json.dump(rep, f, indent=1)
        f.write("\n")
    print(f"wrote {a.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
