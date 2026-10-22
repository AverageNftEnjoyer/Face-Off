#!/usr/bin/env python3
"""
ledger_refit.py -- S2-C2, the daily refit of the calibration map (Stage 2,
ADR-L5, docs/architecture/adr-l5-recalibration.md). Runs in the daily refresh
after the scorer; reads scored entries through ledger_store; writes
data/calibration.json (model/calibration.py) only when it mints a version.

Every number below was pre-registered in the Stage 2 directive before any fit
was looked at (ADR-L5); none is tuned on results.

  1. leakage   entries scored after `now`, matches dated after it, superseded
               and void entries never enter; nor do shadow entries (ADR-L6):
               the map is fitted on the champion's published calls only
  2. reduce    one entry per match: the latest non-superseded entry published
               before the match's start (live / published: published_at before
               match_ref.start, or the match day's 00:00 UTC without one;
               reconstructed, no publish time by design (ADR-L3): its state
               holds only results dated before the match day, i.e. state_day
               <= the match day: Timeline.at(D) replays days < D)
  3. window    matches dated in the trailing WINDOW_DAYS, the most recent CAP
  4. minimum   fewer than MIN_N in the window: the identity map
  5. fit       Platt, slope only (a on the raw log-odds, intercept fixed at 0
               so the map is symmetric in team order; maximum likelihood, Newton);
               isotonic only when the window holds ISOTONIC_MIN or more:
               chosen by size, never by score
  6. gate      FOLDS time-ordered folds over the window (a fold under
               MIN_FOLD merged into the next; the last into the one before);
               each fold scored raw vs mapped by a fit on every reduced entry
               dated strictly before the fold's first match. Ships only if the
               pooled log loss improves, no fold's log loss worsens by more than
               FOLD_TOL, and the pooled Brier does not worsen; else identity
  7. noise     a result within NOISE (max |dp| over p in [0.01, 0.99]) of the
               map in force mints nothing
The fit is on team_a's RAW probability (raw_probability; the published one
before schema 3, where they are equal) against whether team_a won: the map
never learns from its own output. Every refit also runs 4-6 on published +
live entries only (the sensitivity line); the shipped fit uses all origins.

A failure exits 1 (red in the log, the data still committed) and leaves the
artifact in force untouched. No artifact yet: the identity is written as one
(version 0 in force), so the publish path never meets a missing file.

USAGE (repo root):  python ledger/ledger_refit.py [--ledger postgres|PATH] [--out PATH] [--report PATH]
"""
import argparse
import json
import math
import os
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402,F401
import calibration as CAL  # noqa: E402
import ledger_contract as LC  # noqa: E402
import ledger_store as LS  # noqa: E402
from ledger_record import iso, parse_ts  # noqa: E402

# pre-registered (ADR-L5): frozen before fit quality was examined
WINDOW_DAYS = 180
CAP = 1000
MIN_N = 300
ISOTONIC_MIN = 2000
FOLDS = 5
MIN_FOLD = 30
FOLD_TOL = 0.005
NOISE = 0.002
GRID = [i / 1000 for i in range(10, 991)]   # p in [0.01, 0.99]
RESTRICTED = ("published", "live")
ROLLBACK = ("Rollback: set CONFIG['calibration_enabled'] = False in model/calibration.py; every build then "
            "publishes the raw probability (calibration version 0, the identity) whatever this file holds.")


def _start(ref):
    return parse_ts(ref["start"]) if ref.get("start") else parse_ts(ref["day"] + "T00:00:00Z")


def before_start(e):
    """Was the entry published before its match started? Reconstructed (no publish
    time): is its state from before the match day (state_day D holds days < D)?"""
    if e.get("published_at"):
        return parse_ts(e["published_at"]) < _start(e["match_ref"])
    return e["state_snapshot"]["state_day"] <= e["match_ref"]["day"]


def reduce(entries, now):
    """-> (rows, counts). One row per match: {key, date, start, raw, won, origin, pid}."""
    today = now.date().isoformat()
    scored = [e for e in entries.values() if e["status"] == "scored" and not LC.is_shadow(e)
              and parse_ts(e["scored_at"]) <= now and e["outcome"]["date"] <= today]
    ok = [e for e in scored if before_start(e)]
    best = {}
    for e in ok:
        k = (e.get("published_at") or e["state_snapshot"]["state_day"], e["seq"])
        if e["match_key"] not in best or k > best[e["match_key"]][0]:
            best[e["match_key"]] = (k, e)
    rows = []
    for _, e in best.values():
        ref = e["match_ref"]
        rows.append({"key": e["match_key"], "date": e["outcome"]["date"], "start": ref.get("start") or "",
                     "raw": LC.raw_prob_a(e), "won": e["outcome"]["winner"] == ref["team_a"],
                     "origin": LC.origin(e), "pid": e["prediction_id"],
                     "caveats": list(e.get("pit_caveats") or [])})
    rows.sort(key=lambda r: (r["date"], r["start"], r["pid"]))
    return rows, {"scored_eligible": len(scored), "dropped_after_start": len(scored) - len(ok), "matches": len(rows)}


def in_window(rows, now):
    lo = (now.date() - timedelta(days=WINDOW_DAYS)).isoformat()
    return [r for r in rows if lo <= r["date"] <= now.date().isoformat()][-CAP:], lo


def fit_platt(rows):
    """Maximum-likelihood slope a for P(won) = sigmoid(a * logit(raw)), Newton's
    method. The intercept is fixed at 0 (owner, ADR-L5): team_a is the event
    page's listing order, so a fitted intercept would tilt every call toward or
    away from the first-listed team; with b = 0 the map is symmetric, map(1 - p)
    = 1 - map(p), and a true coin flip stays 0.5."""
    xs = [CAL.logit(r["raw"]) for r in rows]
    ys = [1.0 if r["won"] else 0.0 for r in rows]

    def nll(a):
        return sum(-math.log(min(1.0, max(LC.LL_EPS, CAL._sigmoid(a * x) if y else 1.0 - CAL._sigmoid(a * x))))
                   for x, y in zip(xs, ys))
    a = 1.0
    cur = nll(a)
    for _ in range(100):
        g = h = 0.0
        for x, y in zip(xs, ys):
            p = CAL._sigmoid(a * x)
            g += (p - y) * x
            h += p * (1.0 - p) * x * x
        if h <= 0:
            break
        step = 1.0
        while step > 1e-6:
            na = a - step * g / h
            new = nll(na)
            if new <= cur:
                break
            step /= 2
        else:
            break
        done = abs(cur - new) < 1e-12
        a, cur = na, new
        if done:
            break
    return {"a": a, "b": 0.0}


def fit_isotonic(rows):
    """Pool-adjacent-violators on (raw, won): breakpoints at each block's mean raw."""
    pts = sorted((r["raw"], 1.0 if r["won"] else 0.0) for r in rows)
    blocks = []   # [sum_x, sum_y, n]
    for x, y in pts:
        blocks.append([x, y, 1])
        while len(blocks) > 1 and blocks[-2][1] / blocks[-2][2] >= blocks[-1][1] / blocks[-1][2]:
            sx, sy, n = blocks.pop()
            blocks[-1] = [blocks[-1][0] + sx, blocks[-1][1] + sy, blocks[-1][2] + n]
    return {"x": [b[0] / b[2] for b in blocks], "y": [b[1] / b[2] for b in blocks]}


def fit(rows):
    """A version body for these rows: the method is chosen by size alone; none -> identity."""
    if not rows:
        return dict(CAL.IDENTITY)
    if len(rows) >= ISOTONIC_MIN:
        return {"method": "isotonic", "params": fit_isotonic(rows), "identity": False}
    return {"method": "platt", "params": fit_platt(rows), "identity": False}


def _score(rows, v):
    ll = [LC.log_loss(CAL.apply(v, r["raw"]), r["won"]) for r in rows]
    br = [LC.brier(CAL.apply(v, r["raw"]), r["won"]) for r in rows]
    return sum(ll) / len(ll), sum(br) / len(br)


def folds(rows):
    """FOLDS consecutive chunks of time-ordered rows -> (folds, merge notes)."""
    n = len(rows)
    cuts = [round(i * n / FOLDS) for i in range(FOLDS + 1)]
    out = [rows[cuts[i]:cuts[i + 1]] for i in range(FOLDS)]
    notes = []
    while len(out) > 1 and any(len(f) < MIN_FOLD for f in out):
        i = next(i for i, f in enumerate(out) if len(f) < MIN_FOLD)
        j = i + 1 if i + 1 < len(out) else i - 1
        notes.append(f"a fold of {len(out[i])} matches ({i + 1} of {len(out)}) merged into the "
                     f"{'next' if j > i else 'previous'} one")
        lo, hi = min(i, j), max(i, j)
        out[lo:hi + 1] = [out[lo] + out[hi]]
    return out, notes


def gate(corpus, history):
    """Walk-forward over `corpus` (time-ordered); each fold's map fitted on every
    `history` row dated strictly before the fold's first match."""
    fs, notes = folds(corpus)
    res, all_raw, all_cal = [], [], []
    for f in fs:
        lo = f[0]["date"]
        train = [r for r in history if r["date"] < lo]
        v = fit(train)
        rl, rb = _score(f, CAL.IDENTITY)
        cl, cb = _score(f, v)
        res.append({"from": lo, "to": f[-1]["date"], "n": len(f), "train_n": len(train), "method": v["method"],
                    "params": v["params"], "raw": {"log_loss": rl, "brier": rb},
                    "recalibrated": {"log_loss": cl, "brier": cb}, "delta_log_loss": cl - rl})
        all_raw += [(r, CAL.IDENTITY) for r in f]
        all_cal += [(r, v) for r in f]
    pool = lambda xs, fn: sum(fn(CAL.apply(v, r["raw"]), r["won"]) for r, v in xs) / len(xs)  # noqa: E731
    agg = {"raw": {"log_loss": pool(all_raw, LC.log_loss), "brier": pool(all_raw, LC.brier)},
           "recalibrated": {"log_loss": pool(all_cal, LC.log_loss), "brier": pool(all_cal, LC.brier)}}
    checks = {"log_loss_improves": agg["recalibrated"]["log_loss"] < agg["raw"]["log_loss"],
              "no_fold_worse_than_tol": all(f["delta_log_loss"] <= FOLD_TOL for f in res),
              "brier_not_worse": agg["recalibrated"]["brier"] <= agg["raw"]["brier"]}
    return {"passed": all(checks.values()), "checks": checks, "aggregate": agg, "folds": res, "merges": notes}


def candidate(rows, now):
    """§6 steps 3-6 on reduced rows -> the version body the evidence earns, with its record."""
    win, lo = in_window(rows, now)
    rec = {"window": {"days": WINDOW_DAYS, "cap": CAP, "from": lo, "to": now.date().isoformat(), "n": len(win)},
           "fit": None, "gate": None}
    if len(win) < MIN_N:
        rec["decision"] = f"identity: {len(win)} scored matches in the window, under the minimum of {MIN_N}"
        return dict(CAL.IDENTITY), rec
    v = fit(win)
    rec["fit"] = {"method": v["method"], "params": v["params"], "n": len(win)}
    rec["gate"] = gate(win, rows)
    if not rec["gate"]["passed"]:
        failed = [k for k, ok in rec["gate"]["checks"].items() if not ok]
        rec["decision"] = f"identity: the walk-forward gate failed ({', '.join(failed)})"
        return dict(CAL.IDENTITY), rec
    rec["decision"] = f"{v['method']}: the walk-forward gate passed"
    return v, rec


def max_diff(v, w):
    return max(abs(CAL.apply(v, p) - CAL.apply(w, p)) for p in GRID)


def refit(entries, doc, now, head=None):
    """-> (new artifact doc or None when nothing is minted, run record)."""
    rows, red = reduce(entries, now)
    win, _ = in_window(rows, now)
    v, rec = candidate(rows, now)
    rows_r = [r for r in rows if r["origin"] in RESTRICTED]
    v_r, rec_r = candidate(rows_r, now)
    count = lambda xs, f: {k: sum(1 for r in xs if f(r) == k) for k in sorted({f(r) for r in xs})}  # noqa: E731
    run = {"at": iso(now), "ledger_head": head, "reduction": red,
           "in_window": {"n": len(win), "by_origin": count(win, lambda r: r["origin"]),
                         "by_caveats": count(win, lambda r: "+".join(r["caveats"]) or "none")},
           "all_origins": dict(rec, result={"method": v["method"], "params": v["params"]}),
           "sensitivity": dict(rec_r, origins=list(RESTRICTED), result={"method": v_r["method"], "params": v_r["params"]})}
    if v["identity"] and not v_r["identity"]:
        run["owner_flag"] = ("the all-origins fit ships identity but the published + live fit passes its gate: "
                             "reported for the owner, not resolved here")
    cur = CAL.get(doc["in_force"], doc) if doc else CAL.IDENTITY
    run["in_force_before"] = cur["calibration_version"]
    run["max_diff_vs_in_force"] = max_diff(v, cur)
    if run["max_diff_vs_in_force"] < NOISE:
        run["minted"] = None
        if doc is None:   # first run: the identity becomes the artifact, version 0 in force
            return {"schema": 1, "in_force": 0, "versions": [], "rollback": ROLLBACK}, run
        return None, run
    n = max([x["calibration_version"] for x in doc["versions"]] if doc else [0]) + 1
    ver = {"calibration_version": n, "fitted_at": iso(now), "method": v["method"], "params": v["params"],
           "identity": v["identity"], "ledger_head": head, "reduction": red, "in_window": run["in_window"],
           "window": rec["window"], "fit": rec["fit"], "gate": rec["gate"], "decision": rec["decision"],
           "sensitivity": {"origins": list(RESTRICTED), "decision": rec_r["decision"], "fit": rec_r["fit"],
                           "gate": rec_r["gate"]}}
    run["minted"] = n
    out = {"schema": 1, "in_force": n, "versions": (doc["versions"] if doc else []) + [ver], "rollback": ROLLBACK}
    return out, run


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.strip().splitlines()[0])
    ap.add_argument("--ledger", default=LC.LEDGER, help="postgres (default) or a JSONL file (fixtures)")
    ap.add_argument("--out", default=CAL.PATH)
    ap.add_argument("--report", help="also write this run's full record (folds, both fits) as JSON")
    a = ap.parse_args(argv)
    now = datetime.now(timezone.utc)
    try:
        doc = CAL.load(a.out) if os.path.exists(a.out) else None
        lines = LS.read(a.ledger)
        n, h = LS.head(a.ledger)
        new, run = refit(LS.materialize(lines), doc, now, {"row_count": n, "head_entry_hash": h})
    except Exception as e:   # noqa: BLE001 -- red in the log, the artifact in force untouched
        print(f"::error::calibration refit failed, the map in force stays: {type(e).__name__}: {e}", file=sys.stderr)
        return 1
    if new is not None:
        LS.write_json(new, a.out)
    if a.report:
        LS.write_json(run, a.report)
    s = run["all_origins"]
    print(f"calibration refit: {run['in_window']['n']} scored matches in the window "
          f"({run['in_window']['by_origin']}); {s['decision']}; sensitivity ({'+'.join(RESTRICTED)}): "
          f"{run['sensitivity']['decision']}; max |dp| vs version {run['in_force_before']} in force "
          f"{run['max_diff_vs_in_force']:.4f}; " + (f"minted version {run['minted']}" if run["minted"]
                                                    else "no new version"))
    if run.get("owner_flag"):
        print(f"::warning::calibration refit: {run['owner_flag']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
