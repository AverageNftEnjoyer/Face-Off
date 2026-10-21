#!/usr/bin/env python3
"""
newcomer_check.py -- are new teams priced right? Pre-registered walk-forward
check of the two newcomer levers.

  A  starting Elo   backtest.NEWCOMER_OFFSET (a new team starts at
                    ELO_INIT - offset); OFFSETS. Moves Elo, so it can move
                    every later prediction of every team that played one.
  B  engine factor  predictor CONFIG w_newcomer x newcomer_shape (flat /
                    taper): log-odds against a team with < newcomer_series
                    prior S/A series that arrived after the data began
                    (factor 7b); WEIGHTS. Touches newcomer rows only.

ROWS. The shipped engine on point-in-time features (backtest.build_dataset,
lower tier as shipped), BO3 series:
  newcomer rows  a side has < bt.MIN_HISTORY prior S/A series and got the
                 newcomer start (backtest.History.newcomer_prior)
  graded rows    both sides have >= MIN_HISTORY prior series (the walk-forward
                 eval set): every other prediction a lever could shift

WALK-FORWARD. 91-day blocks, starting once MIN_TRAIN_NEW newcomer rows are
dated before the block. Per block and lever, the variant with the lowest log
loss on the newcomer rows dated before the block is picked (ties: the one
nearest the current setting) and scores the block. Asserted: every selection
row is dated before its block.

ACCEPTANCE (fixed before running; all must hold for a lever to ship), the
walk-forward picks against the current setting on the same rows:
  N1  newcomer rows: log loss better, paired-bootstrap 95% CI below 0
  N2  graded rows: not hurt (CI upper bound <= +0.005)
  N3  newcomer rows, favourite view: every bucket with n >= 30 within 10pp
      and its Wilson 95% interval contains the stated mean
The value to ship is the variant the folds picked most often (the latest
fold's on a tie). This script reports it; it never edits the model.

USAGE (from D:/Face-Off):  python evaluation/newcomer_check.py
Writes data/newcomer_report.json (gitignored, like the other research reports).
"""
import copy
import json
import os
import sys
from collections import Counter
from datetime import timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402
import backtest as bt  # noqa: E402
import predictor as pr  # noqa: E402
import walkforward as WF  # noqa: E402

OFFSETS = [100.0, 150.0, 200.0, 250.0, 300.0, 350.0]
WEIGHTS = [0.0, 0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.8, 1.0]
SHAPES = ["flat", "taper"]
BLOCK_DAYS = 91
MIN_TRAIN_NEW = 40
N2_MAX_HURT = 0.005
OUT = os.path.join(paths.DATA, "newcomer_report.json")


def _key(m):
    return (m["date"], m["team_a"], m["team_b"], m.get("match_id"))


def dataset(offset, matches, lower):
    saved = bt.NEWCOMER_OFFSET
    bt.NEWCOMER_OFFSET = offset
    try:
        return bt.build_dataset(matches, lower)
    finally:
        bt.NEWCOMER_OFFSET = saved


def classify(rows):
    """{key: (kind, date, y, newcomer is team_b, row)} for BO3 rows."""
    out = {}
    for r in rows:
        m, inp = r["match"], r["input"]
        if m.get("best_of") != 3:
            continue
        na, nb = r["meta"]["hist_a"], r["meta"]["hist_b"]
        new_a, new_b = "newcomer_a" in inp, "newcomer_b" in inp
        if min(na, nb) >= bt.MIN_HISTORY:
            kind = "graded"
        elif new_a or new_b:
            kind = "newcomer"
        else:
            continue
        out[_key(m)] = (kind, m["date"], 1 if m["winner"] == m["team_a"] else 0,
                        new_b and (not new_a or nb < na), r)
    return out


def predict(rows, cfg=None):
    if cfg is None:
        return [pr.predict_match(dict(r["input"]))["p_a_exact"] for r in rows]
    saved = copy.deepcopy(pr.CONFIG)
    try:
        pr.CONFIG.update(cfg)
        return [pr.predict_match(dict(r["input"]))["p_a_exact"] for r in rows]
    finally:
        pr.CONFIG.clear()
        pr.CONFIG.update(saved)


def walk(info, probs, cur, dist):
    """Walk-forward over variants. info: {key: (kind, date, y, new_is_b)};
    probs: {variant: {key: p}}; cur: the current variant; dist(v): distance
    to cur (tie-break). -> report dict."""
    keys = sorted(info, key=lambda k: k[0])
    new = [k for k in keys if info[k][0] == "newcomer"]
    start, last = bt._d(new[MIN_TRAIN_NEW][0]), bt._d(keys[-1][0])
    picks, folds = {}, []
    while start <= last:
        end = start + timedelta(days=BLOCK_DAYS)
        sel = [k for k in new if bt._d(k[0]) < start]
        blk = [k for k in keys if start <= bt._d(k[0]) < end]
        if blk:
            assert max(k[0] for k in sel) < min(k[0] for k in blk)
            ys = [info[k][2] for k in sel]
            ll = {v: bt.log_loss([probs[v][k] for k in sel], ys) for v in probs}
            v = min(probs, key=lambda v: (round(ll[v], 9), dist(v)))
            folds.append({"start": start.isoformat(), "train_newcomer": len(sel), "test": len(blk), "pick": v})
            for k in blk:
                picks[k] = v
        start = end
    rep = {"current": cur, "folds": folds}
    for kind in ("newcomer", "graded"):
        ks = [k for k in keys if k in picks and info[k][0] == kind]
        ys = [info[k][2] for k in ks]
        p_wf = [probs[picks[k]][k] for k in ks]
        p_cur = [probs[cur][k] for k in ks]
        rep[kind] = {"walkforward": WF.metrics(p_wf, ys), "current": WF.metrics(p_cur, ys),
                     "paired": WF.paired(p_wf, p_cur, ys),
                     "fixed": {str(v): bt.log_loss([probs[v][k] for k in ks], ys) for v in probs}}
        if kind == "newcomer":
            side = lambda k, p: 1 - p if info[k][3] else p  # noqa: E731
            rep[kind]["newcomer_side"] = {
                "stated_current": sum(side(k, p) for k, p in zip(ks, p_cur)) / len(ks),
                "stated_walkforward": sum(side(k, p) for k, p in zip(ks, p_wf)) / len(ks),
                "won": sum(side(k, y) for k, y in zip(ks, ys)) / len(ks)}
    nl, gl = rep["newcomer"]["paired"]["log_loss"], rep["graded"]["paired"]["log_loss"]
    buckets = [b for b in rep["newcomer"]["walkforward"]["fav_buckets"] if b.get("scored")]
    acc = {"N1_newcomer_better_sig": nl["ci95"][1] < 0,
           "N2_graded_not_hurt": gl["ci95"][1] <= N2_MAX_HURT,
           "N3_calibration": all(b["pass"] for b in buckets)}
    acc["ALL"] = all(acc.values())
    count = Counter(f["pick"] for f in folds)
    top = max(count.values())
    rep["acceptance"] = acc
    rep["ship"] = next(f["pick"] for f in reversed(folds) if count[f["pick"]] == top)
    return rep


def lever_a(matches, lower):
    cur = bt.NEWCOMER_OFFSET
    grid = sorted(set(OFFSETS) | {cur})
    sets = {o: classify(dataset(o, matches, lower)) for o in grid}
    info = {k: v[:4] for k, v in sets[cur].items()}
    probs = {}
    for o in grid:
        ks = [k for k in info if k in sets[o]]
        probs[o] = dict(zip(ks, predict([sets[o][k][4] for k in ks])))
    return walk(info, probs, cur, lambda o: abs(o - cur))


def lever_b(matches, lower):
    rows = classify(dataset(bt.NEWCOMER_OFFSET, matches, lower))
    info = {k: v[:4] for k, v in rows.items()}
    # graded rows carry no newcomer input, so the factor cannot touch them
    assert not any("newcomer_a" in v[4]["input"] or "newcomer_b" in v[4]["input"]
                   for v in rows.values() if v[0] == "graded")
    base = dict(zip(rows, predict([v[4] for v in rows.values()])))
    newk = [k for k, v in rows.items() if v[0] == "newcomer"]
    cur = (pr.CONFIG["newcomer_shape"], pr.CONFIG["w_newcomer"]) if pr.CONFIG["w_newcomer"] else ("off", 0.0)
    probs = {("off", 0.0): base}
    for shape in SHAPES:
        for w in WEIGHTS:
            if not w:
                continue
            p = dict(base)
            p.update(zip(newk, predict([rows[k][4] for k in newk], {"w_newcomer": w, "newcomer_shape": shape})))
            probs[(shape, w)] = p
    return walk(info, probs, cur, lambda v: abs(v[1] - cur[1]))


def show(name, rep):
    print(f"== {name} (current {rep['current']})")
    for kind in ("newcomer", "graded"):
        r = rep[kind]
        print(f"  {kind:9s} n={r['current']['n']:4d}  log loss current {r['current']['log_loss']:.4f}  "
              f"walk-forward {r['walkforward']['log_loss']:.4f}  diff {r['paired']['log_loss']['diff']:+.4f} "
              f"CI [{r['paired']['log_loss']['ci95'][0]:+.4f}, {r['paired']['log_loss']['ci95'][1]:+.4f}]  "
              f"acc {r['current']['accuracy']:.3f} -> {r['walkforward']['accuracy']:.3f}")
    best = sorted(rep["newcomer"]["fixed"].items(), key=lambda x: x[1])[:4]
    print("  best fixed on newcomer rows: " + "  ".join(f"{v}: {ll:.4f}" for v, ll in best))
    mv = rep["newcomer"]["newcomer_side"]
    print(f"  newcomers: model gave them {mv['stated_current']:.3f} now, {mv['stated_walkforward']:.3f} "
          f"walk-forward; they won {mv['won']:.3f}")
    print("  fold picks:", [f["pick"] for f in rep["folds"]])
    print("  acceptance:", rep["acceptance"], "| ship:", rep["ship"])


def main(argv=None):
    matches, lower = bt.load_matches(), bt.load_lower()
    rep = {"A_start_elo": lever_a(matches, lower), "B_engine_factor": lever_b(matches, lower)}
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(rep, f, indent=1, default=str)
    show("A starting Elo offset", rep["A_start_elo"])
    show("B newcomer factor", rep["B_engine_factor"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
