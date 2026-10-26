#!/usr/bin/env python3
"""
topsharp_eval.py -- pre-registered walk-forward test of "top-tier sharpening"
(docs/research/top-tier-sharpening-2026-10-26.md; the pre-registration, the
pass bar and the results live there).

The question: between two top-20 teams the Elo favourite wins more often than
Elo says (docs/research/engine-overhaul-2026-10-14.md, section 2). Does one
sharpening coefficient fix that out of sample?

    V1 flat          TOP rows only: logit p = s * logit(p_elo), s >= 1
    V2 rank-smooth   every row: s = 1 + c * w(rank), w = max(0, 1 - (r_max - 1) / 40), c >= 0

s / c are fitted per fold on that fold's training rows only. Rows and folds are
evaluation/walkforward.py's (BO3, both teams >= 5 prior series, expanding
window, 91-day blocks from eval row 400). TOP = both teams rank 1-20 in the
site's ranking rule (events.rank_active, ordered by series Elo) as of the end
of day D-1, computed in build_dataset's on_day hook (before day D is folded in).

Primary arm: against raw Elo-only. Secondary arm: both sides passed through the
calibration layer in force (data/calibration.json), the variant refitted with
the layer in place. Descriptive: the shipped engine's TOP calibration on the
clean window. Leakage: perturbing results dated >= D leaves day-D p_elo / ranks
/ TOP identical; a deliberately leaky build changes them.

Prints a report; writes nothing to data/.

USAGE (from D:/Face-Off):
    python evaluation/topsharp_eval.py               # full run, leakage check included
    python evaluation/topsharp_eval.py --no-leakage  # skip the (slow) leakage rebuilds
Stdlib only, deterministic (bootstrap and day sample seeded).
"""
import argparse
import copy
import math
import os
import random
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402,F401  (puts every code folder on sys.path)

import backtest as bt  # noqa: E402
import calibration as cal  # noqa: E402
import events  # noqa: E402
import predictor as pr  # noqa: E402
import walkforward as wf  # noqa: E402

TOP_N = 20             # TOP row: both teams rank <= TOP_N
SMOOTH_SPAN = 40       # V2: w = max(0, 1 - (r_max - 1) / SMOOTH_SPAN)
S_BOUNDS = (1.0, 4.0)  # V1 search range for s (floor 1)
C_BOUNDS = (0.0, 4.0)  # V2 search range for c (floor 0)
ALPHA = 0.0125         # 98.75% CIs: 97.5% Bonferroni-tightened for 2 variants
ALPHA_CMP = 0.025      # 97.5%, printed for comparison with the overhaul only
N_BOOT = 10000
SEED = 20261026
CAL_BAND_PP = 3.0      # P3: |actual - stated| <= 3 pp per scored TOP band
CAL_MIN_N = 30         # ... bands with >= 30 TOP rows are scored
LEAK_DAYS = 10
FLOOR_TOL = 1e-3       # a fitted s / c this close to its floor counts as "at the floor"


# ------------------------------------------------------------------ data
def rank_hook(rank_lower, store):
    """on_day hook: store[day ISO] = {team: rank} from the state of days < D."""
    lower_days = events.lower_days(rank_lower)

    def hook(h, day):
        iso = day.isoformat()
        rated = {t: [g[-1]["date"].isoformat()] for t, g in h.games.items() if g}
        teams = sorted(events.rank_active(rated, lower_days, iso), key=lambda t: (-h.elo[t], t))
        store[iso] = {t: i + 1 for i, t in enumerate(teams)}
    return hook


def leaky_dataset(matches, lower, on_day):
    """The deliberately LEAKY build: day D's S/A results are folded in BEFORE
    day D's ranks and features (the leakage check must catch this)."""
    h = bt.History()
    out = []
    for d, day, lo in bt.day_groups(matches, lower):
        for m in day:
            h.add(m)
        if day:
            on_day(h, bt._d(d))
        for m in day:
            inp, meta = h.features(m)
            out.append({"match": m, "input": inp, "meta": meta})
        for m in lo:
            h.add_lower(m)
    return out


def attach_ranks(rows, store):
    for r in rows:
        rk = store.get(r["match"]["date"], {})
        ra, rb = rk.get(r["match"]["team_a"]), rk.get(r["match"]["team_b"])
        r["meta"]["rank_a"], r["meta"]["rank_b"] = ra, rb
        r["meta"]["top"] = ra is not None and rb is not None and ra <= TOP_N and rb <= TOP_N
        r["meta"]["w_smooth"] = (0.0 if ra is None or rb is None
                                 else max(0.0, 1.0 - (max(ra, rb) - 1) / SMOOTH_SPAN))
    return rows


def build_rows(matches, lower, rank_lower, leaky=False):
    store = {}
    hook = rank_hook(rank_lower, store)
    rows = leaky_dataset(matches, lower, hook) if leaky else bt.build_dataset(matches, lower, on_day=hook)
    return attach_ranks(rows, store)


def eval_rows(matches=None, lower=None, rank_lower=None):
    matches = bt.load_matches() if matches is None else matches
    lower = bt.load_lower() if lower is None else lower
    rank_lower = bt.read_lower() if rank_lower is None else rank_lower
    ev, _ = bt.select_eval(build_rows(matches, lower, rank_lower), bt.MIN_HISTORY)
    return ev


# ------------------------------------------------------------------ models
def label(r):
    return 1 if r["match"]["winner"] == r["match"]["team_a"] else 0


def sharpen(p, s):
    return bt.sigmoid(s * bt.logit(p))


def s_v1(r, s):
    return s if r["meta"]["top"] else 1.0


def s_v2(r, c):
    return 1.0 + c * r["meta"]["w_smooth"]


VARIANTS = {"V1 flat": (s_v1, S_BOUNDS), "V2 rank-smooth": (s_v2, C_BOUNDS)}


def make_prob(slope_fn, layer):
    """p(row, theta): the variant's probability, then the layer (or none)."""
    if layer is None:
        return lambda r, th: sharpen(r["meta"]["p_elo"], slope_fn(r, th))
    return lambda r, th: cal.apply(layer, sharpen(r["meta"]["p_elo"], slope_fn(r, th)))


def golden(f, lo, hi, iters=200):
    g = (math.sqrt(5) - 1) / 2
    a, b = lo, hi
    c, d = b - g * (b - a), a + g * (b - a)
    fc, fd = f(c), f(d)
    for _ in range(iters):
        if fc < fd:
            b, d, fd = d, c, fc
            c = b - g * (b - a)
            fc = f(c)
        else:
            a, c, fc = c, d, fd
            d = a + g * (b - a)
            fd = f(d)
        if b - a < 1e-7:
            break
    x = (a + b) / 2
    return lo if f(lo) <= f(x) else x   # the floor when the optimum sits on (or below) it


def fit_theta(rows, prob, bounds):
    ys = [label(r) for r in rows]
    return golden(lambda th: bt.log_loss([prob(r, th) for r in rows], ys), *bounds)


# ------------------------------------------------------------------ metrics
def row_ll(p, y, eps=1e-15):
    p = min(1 - eps, max(eps, p))
    return -(y * math.log(p) + (1 - y) * math.log(1 - p))


def boot_ci(diffs, alpha, n_boot=N_BOOT, seed=SEED):
    """Percentile CI of the mean of paired per-row differences."""
    rng = random.Random(seed)
    n = len(diffs)
    means = sorted(sum(rng.choices(diffs, k=n)) / n for _ in range(n_boot))
    return means[int(alpha / 2 * n_boot)], means[int((1 - alpha / 2) * n_boot) - 1]


def compare(p_var, p_base, ys, idx):
    d = [row_ll(p_var[i], ys[i]) - row_ll(p_base[i], ys[i]) for i in idx]
    return {"n": len(idx), "ll_base": sum(row_ll(p_base[i], ys[i]) for i in idx) / len(idx),
            "ll_var": sum(row_ll(p_var[i], ys[i]) for i in idx) / len(idx),
            "delta": sum(d) / len(d), "ci": boot_ci(d, ALPHA), "ci_cmp": boot_ci(d, ALPHA_CMP)}


def bands(ps, ys, idx):
    return wf.fav_buckets([ps[i] for i in idx], [ys[i] for i in idx])


def cal_pass(bs):
    return all(abs(b["gap_pp"]) <= CAL_BAND_PP for b in bs if b["n"] >= CAL_MIN_N)


def disagreements(p_var, p_base, ys, idx):
    calls = [i for i in idx if (p_var[i] - 0.5) * (p_base[i] - 0.5) < 0]
    hits = sum(1 for i in calls if (ys[i] == 1) == (p_var[i] > 0.5))
    return hits, len(calls)


# ------------------------------------------------------------------ leakage
def flip(m):
    a, b = m["team_a"], m["team_b"]
    m["winner"] = b if m["winner"] == a else a
    for x in m.get("maps") or []:
        if x.get("winner") in (a, b):
            x["winner"] = b if x["winner"] == a else a


def snap(rows, day):
    return [(r["match"].get("id"), r["meta"]["p_elo"], r["meta"]["elo_a"], r["meta"]["elo_b"],
             r["meta"]["rank_a"], r["meta"]["rank_b"], r["meta"]["top"], r["meta"]["hist_a"], r["meta"]["hist_b"])
            for r in rows if r["match"]["date"] == day]


def leakage(matches, lower, rank_lower, held_days):
    rng = random.Random(SEED)
    days = sorted(rng.sample(sorted(held_days), LEAK_DAYS))
    clean_base = build_rows(matches, lower, rank_lower)
    leaky_base = build_rows(matches, lower, rank_lower, leaky=True)
    out = []
    for day in days:
        mp, lp, rp = copy.deepcopy(matches), copy.deepcopy(lower), copy.deepcopy(rank_lower)
        for m in mp + lp + rp:
            if m["date"] >= day:
                flip(m)
        a, b = snap(clean_base, day), snap(build_rows(mp, lp, rp), day)
        la, lb = snap(leaky_base, day), snap(build_rows(mp, lp, rp, leaky=True), day)
        out.append({"day": day, "rows": len(a), "clean_identical": a == b,
                    "leaky_rows_changed": sum(1 for x, y in zip(la, lb) if x != y)})
        print(f"  leakage {day}: {len(a)} rows, clean identical {a == b}, "
              f"leaky rows changed {out[-1]['leaky_rows_changed']}", flush=True)
    return out


# ------------------------------------------------------------------ run
def run(do_leakage=True):
    matches, lower, rank_lower = bt.load_matches(), bt.load_lower(), bt.read_lower()
    ev = eval_rows(matches, lower, rank_lower)
    doc = cal.load()
    layer = cal.get(doc["in_force"], doc)
    folds = list(wf.blocks(ev, wf.MIN_TRAIN, wf.BLOCK_DAYS))

    arms = {"raw": None, "layer": layer}
    oof_rows, fold_log = [], []
    p = {"elo": [], "elo+layer": []}
    for v in VARIANTS:
        p[v] = []
        p[v + " +layer"] = []
    for start, end, tr, te in folds:
        assert max(r["match"]["date"] for r in tr) < start.isoformat()
        entry = {"block": start.isoformat(), "n_train": len(tr), "n_test": len(te),
                 "n_train_top": sum(r["meta"]["top"] for r in tr),
                 "n_test_top": sum(r["meta"]["top"] for r in te),
                 "global_platt": wf.fit_platt(tr)}
        p["elo"] += [r["meta"]["p_elo"] for r in te]
        p["elo+layer"] += [cal.apply(layer, r["meta"]["p_elo"]) for r in te]
        for v, (fn, bounds) in VARIANTS.items():
            for arm, lay in arms.items():
                prob = make_prob(fn, lay)
                fit_on = [r for r in tr if r["meta"]["top"]] if v.startswith("V1") else tr
                th = fit_theta(fit_on, prob, bounds)
                entry[f"{v} [{arm}]"] = th
                p[v if arm == "raw" else v + " +layer"] += [prob(r, th) for r in te]
        oof_rows += te
        fold_log.append(entry)
        print(f"  fold {entry['block']}: train {len(tr)} (TOP {entry['n_train_top']}), test {len(te)} "
              f"(TOP {entry['n_test_top']}), global slope {entry['global_platt']:.3f}, "
              + ", ".join(f"{k}={entry[k]:.3f}" for k in entry if k.startswith("V")), flush=True)

    ys = [label(r) for r in oof_rows]
    ALL = list(range(len(ys)))
    TOP = [i for i, r in enumerate(oof_rows) if r["meta"]["top"]]
    rep = {"n_all": len(ALL), "n_top": len(TOP), "range": [oof_rows[0]["match"]["date"], oof_rows[-1]["match"]["date"]],
           "layer": {"version": layer["calibration_version"], "method": layer["method"], "params": layer["params"]},
           "baseline_ll": bt.log_loss(p["elo"], ys), "baseline_ll_top": bt.log_loss([p["elo"][i] for i in TOP], [ys[i] for i in TOP]),
           "folds": fold_log, "variants": {}}
    rep["bands"] = {name: {"ALL": bands(ps, ys, ALL), "TOP": bands(ps, ys, TOP)} for name, ps in p.items()}

    for v in VARIANTS:
        for arm, base in (("raw", "elo"), ("layer", "elo+layer")):
            key = v if arm == "raw" else v + " +layer"
            c_all = compare(p[key], p[base], ys, ALL)
            c_top = compare(p[key], p[base], ys, TOP)
            top_bands = rep["bands"][key]["TOP"]
            floor = S_BOUNDS[0] if v.startswith("V1") else C_BOUNDS[0]
            at_floor = sum(1 for f in fold_log if abs(f[f"{v} [{arm}]"] - floor) < FLOOR_TOL)
            checks = {"P1_top_ci_below_0": c_top["ci"][1] < 0, "P2_all_not_worse": c_all["delta"] <= 0,
                      "P3_top_calibration": cal_pass(top_bands),
                      "fit_not_at_floor_majority": at_floor * 2 <= len(fold_log)}
            rep["variants"][key] = {"arm": arm, "ALL": c_all, "TOP": c_top, "checks": checks,
                                    "pass": all(checks.values()), "folds_at_floor": at_floor,
                                    "disagree_all": disagreements(p[key], p[base], ys, ALL),
                                    "disagree_top": disagreements(p[key], p[base], ys, TOP)}
    fav_hits = sum(1 for i in TOP if (ys[i] == 1) == (p["elo"][i] > 0.5) and p["elo"][i] != 0.5)
    rep["elo_fav_top"] = (fav_hits, len(TOP))

    # descriptive: the shipped engine (CONFIG today) on the clean window, raw and with the layer
    clean = [i for i, r in enumerate(oof_rows) if r["match"]["date"] > wf.SHIPPED_FIT_END]
    ship = wf.with_config(wf.CFG_SHIPPED, lambda: [pr.predict_match(dict(oof_rows[i]["input"]))["p_a_exact"] for i in clean])
    yc = [ys[i] for i in clean]
    top_c = [k for k, i in enumerate(clean) if oof_rows[i]["meta"]["top"]]
    ship_l = [cal.apply(layer, q) for q in ship]
    elo_c = [p["elo"][i] for i in clean]
    rep["shipped_clean"] = {"n": len(clean), "n_top": len(top_c),
                            "ll": {"shipped": bt.log_loss(ship, yc), "shipped+layer": bt.log_loss(ship_l, yc),
                                   "elo": bt.log_loss(elo_c, yc)},
                            "TOP bands": {"shipped": bands(ship, yc, top_c), "shipped+layer": bands(ship_l, yc, top_c),
                                          "elo": bands(elo_c, yc, top_c)}}
    if do_leakage:
        held_days = {r["match"]["date"] for r in oof_rows}
        rep["leakage"] = leakage(matches, lower, rank_lower, held_days)
    return rep


# ------------------------------------------------------------------ report
def fmt_ci(c):
    return f"{c['delta']:+.4f} [{c['ci'][0]:+.4f}, {c['ci'][1]:+.4f}] (97.5%: [{c['ci_cmp'][0]:+.4f}, {c['ci_cmp'][1]:+.4f}])"


def fmt_bands(bs):
    return "  ".join(f"{b['bucket']}: n={b['n']}" + (f" {b['stated']:.3f}->{b['actual']:.3f} ({b['gap_pp']:+.1f}pp)" if b["n"] else "")
                     for b in bs)


def render(rep):
    L = [f"held-out {rep['range'][0]}..{rep['range'][1]}: ALL n={rep['n_all']}, TOP n={rep['n_top']}",
         f"Elo-only baseline log loss: ALL {rep['baseline_ll']:.4f}, TOP {rep['baseline_ll_top']:.4f}",
         f"layer in force: version {rep['layer']['version']} {rep['layer']['method']} {rep['layer']['params']}",
         f"Elo favourite on TOP rows: {rep['elo_fav_top'][0]}/{rep['elo_fav_top'][1]}", "", "Per fold:"]
    for f in rep["folds"]:
        L.append(f"  {f['block']} train {f['n_train']} (TOP {f['n_train_top']}) test {f['n_test']} (TOP {f['n_test_top']}) "
                 f"global {f['global_platt']:.3f}  " + "  ".join(f"{k}={v:.3f}" for k, v in f.items() if k.startswith("V")))
    L += ["", "Variants (delta = variant - baseline log loss, 98.75% CI):"]
    for k, v in rep["variants"].items():
        L.append(f"  {k} [{v['arm']}]  ALL {fmt_ci(v['ALL'])}  (base {v['ALL']['ll_base']:.4f} -> {v['ALL']['ll_var']:.4f})")
        L.append(f"  {' ' * len(k)}  TOP {fmt_ci(v['TOP'])}  (base {v['TOP']['ll_base']:.4f} -> {v['TOP']['ll_var']:.4f})")
        L.append(f"  {' ' * len(k)}  checks {v['checks']}  floor folds {v['folds_at_floor']}  "
                 f"disagree ALL {v['disagree_all'][0]}/{v['disagree_all'][1]} TOP {v['disagree_top'][0]}/{v['disagree_top'][1]}"
                 f"  => {'PASS' if v['pass'] else 'FAIL'}")
    L += ["", "Favourite-view calibration by band:"]
    for name, b in rep["bands"].items():
        L.append(f"  {name:22s} ALL  {fmt_bands(b['ALL'])}")
        L.append(f"  {'':22s} TOP  {fmt_bands(b['TOP'])}")
    s = rep["shipped_clean"]
    L += ["", f"Shipped engine, clean window (n={s['n']}, TOP {s['n_top']}): " + ", ".join(f"{k} {v:.4f}" for k, v in s["ll"].items())]
    for name, b in s["TOP bands"].items():
        L.append(f"  {name:14s} TOP  {fmt_bands(b)}")
    if "leakage" in rep:
        L += ["", "Leakage: clean identical on all days: " + str(all(x["clean_identical"] for x in rep["leakage"]))
              + f"; leaky rows changed: {sum(x['leaky_rows_changed'] for x in rep['leakage'])} "
              f"over {sum(x['rows'] for x in rep['leakage'])} rows on {len(rep['leakage'])} days"]
    return "\n".join(L)


def main(argv=None):
    ap = argparse.ArgumentParser(description="pre-registered top-tier sharpening test")
    ap.add_argument("--no-leakage", action="store_true", help="skip the leakage rebuilds")
    a = ap.parse_args(argv)
    print(render(run(do_leakage=not a.no_leakage)))


if __name__ == "__main__":
    main()
