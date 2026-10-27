#!/usr/bin/env python3
"""
overhaul_train.py -- the model overhaul's lab (O2): learned pre-match models
against today's shipped engine, nested walk-forward, pre-registered in
docs/research/model-overhaul-2026-10-27.md ("Pre-registration"; read it first:
every rule below is that section's).

Training code: numpy, scipy, LightGBM (requirements-ml.txt). Nothing in model/,
the site build or the daily refresh imports it.

  rows       eligible rows: S/A series, best-of 1 / 3 / 5, both teams >= 5 prior
             series (backtest.build_dataset with topsharp_eval's ranks)
  folds      ml_eval.folds' block dates; training = every eligible row before the
             block, test = the block's rows; BO3 test rows == ml_eval's held-out set
  baselines  Shipped (predictor.CONFIG + the calibration in force, as published),
             Elo-only; descriptive: Shipped raw, the walk-forward engine
  M1         elastic-net logistic on an Elo offset (FISTA), Platt step
  M2         LightGBM on the walk-forward engine's offset, monotone, Platt step
  M3         stack of Elo, M1, M2 (w >= 0) fitted on inner-validation predictions
  M4         market close + M2 (earlier blocks' out-of-fold rows), 2026
  backdate   one CSV row per held-out series: every model's %, the close, the winner

Nested tuning: three inner splits inside each block's training rows (fit before
the 70 / 80 / 90% cut, validate up to the next cut), the config with the lowest
pooled inner-validation log loss is refitted on all training rows.

Size: ~2,000 rows x ~150 columns in memory; outputs go to --out (a scratch
folder, never data/): overhaul_report.json, backdate.csv.

USAGE (from the repo root):
    python evaluation/overhaul_train.py --out DIR [--market-cache W2_CACHE_DIR]
    python evaluation/overhaul_train.py --out DIR --export   # also the winner's model files
"""
import argparse
import csv
import hashlib
import json
import math
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402,F401  (puts every code folder on sys.path)

import numpy as np  # noqa: E402
from scipy.optimize import minimize  # noqa: E402

import backtest as bt  # noqa: E402
import calibration as CAL  # noqa: E402
import ml_eval as me  # noqa: E402
import ml_features as mf  # noqa: E402
import predictor as pr  # noqa: E402
import topsharp_eval as ts  # noqa: E402
import walkforward as wf  # noqa: E402

SEED = 20261027
ALPHA = 0.05 / 4                     # 98.75%: Bonferroni over four candidates
CAL_PP, CAL_MIN_N = 3.0, 30
CLEAN_AFTER = wf.SHIPPED_FIT_END     # 2025-10-08
INNER_CUTS = (0.7, 0.8, 0.9)
EXCLUDE_X = ("eng_p", "eng_p_fmt", "eng_logit", "eng_raw", "eng_shrink", "eng_sd")
M1_GRID = [(lam, r) for lam in (0.001, 0.003, 0.01, 0.03, 0.1) for r in (0.1, 0.5, 0.9)]
M2_TREES = [(nl, md) for nl in (4, 8) for md in (40, 120)]
M2_ROUNDS = (0, 50, 100, 200, 400, 800)
M2_GRID = [(nl, md, k) for nl, md in M2_TREES for k in M2_ROUNDS]
M2_PARAMS = {"objective": "binary", "learning_rate": 0.02, "feature_fraction": 0.7, "bagging_fraction": 0.8,
             "bagging_freq": 1, "lambda_l2": 20.0, "max_bin": 63, "seed": SEED, "deterministic": True,
             "num_threads": 1, "verbosity": -1, "force_col_wise": True}
MONO_UP = ("p_elo", "logit_elo", "elo_diff", "elo_a", "x_elo_k16_diff", "x_elo_k48_diff", "x_elo_hl180_diff",
           "x_elo_map_diff", "x_rr_diff", "x_pl_diff")
MONO_DOWN = ("elo_b",)
M4_MIN_ROWS = 100
PCLIP = 1e-6
CANDS = ("M1", "M2", "M3")
MODELS = ("shipped", "shipped_raw", "engine_wf", "elo", "M1", "M2", "M3", "M4")
P_KEY = {1: "p_a_bo1_exact", 3: "p_a_exact", 5: "p_a_bo5_exact"}


def logit(p):
    p = np.clip(np.asarray(p, dtype=float), PCLIP, 1 - PCLIP)
    return np.log(p / (1 - p))


def sigm(z):
    return 1.0 / (1.0 + np.exp(-np.asarray(z, dtype=float)))


def mean_ll(p, y):
    p = np.clip(p, 1e-15, 1 - 1e-15)
    return float(-np.mean(y * np.log(p) + (1 - y) * np.log(1 - p)))


def sha(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read().replace(b"\r\n", b"\n")).hexdigest()


# ------------------------------------------------------------------ data
def load_rows():
    rows = ts.build_rows(bt.load_matches(), bt.load_lower(), bt.read_lower())
    elig = [r for r in rows if r["match"].get("best_of") in (1, 3, 5)
            and min(r["meta"]["hist_a"], r["meta"]["hist_b"]) >= bt.MIN_HISTORY]
    ev, _ = bt.select_eval(rows, bt.MIN_HISTORY)
    return elig, ev


def features(elig, log=print):
    """(table, feature columns, info): ml_features.SERIES + O1's extras (minus EXCLUDE_X)."""
    table = mf.series_table([r for r in elig])
    cols = list(mf.SERIES)
    info = {"o1": None}
    try:
        import ml_features_plus as XP
    except Exception as e:   # noqa: BLE001 -- the 47 columns alone, said so in the report
        log(f"ml_features_plus not importable ({e}): the 47 ml_features columns alone")
        return table, cols, info
    t0 = time.time()
    extra = XP.extra_features()
    keep = [c for c in XP.SERIES_COLS if c not in EXCLUDE_X]
    extra = {k: {c: v.get(c) for c in keep} for k, v in extra.items()}
    table, new = mf.join(table, extra, "x")
    cols += new
    info["o1"] = {"sha256": sha(XP.__file__), "columns": new, "excluded": list(EXCLUDE_X),
                  "seconds": round(time.time() - t0, 1),
                  "rows_with_extras": sum(r["match"]["match_id"] in extra for r in elig)}
    return table, cols, info


def market_closes(cache_dir, matches_by_id, store=None, log=print):
    """{match_id: close for data/matches.json's team a} from W2's cache (read-only)."""
    if store and os.path.exists(store):
        with open(store, encoding="utf-8") as f:
            return json.load(f)
    import market_history as MH
    d = MH.load_cache(cache_dir, "2026-01-01", "2026-10-26")
    out = {}
    for mid, x in d.items():
        mk = x["markets"].get("series") or {}
        s = matches_by_id.get(mid)
        if not s or mk.get("close") is None or mk.get("settled") == "50-50":
            continue
        if x["team_a"] == s["team_a"] or x["team_b"] == s["team_b"]:
            out[mid] = mk["close"]
        elif x["team_a"] == s["team_b"] or x["team_b"] == s["team_a"]:
            out[mid] = 1 - mk["close"]
    if store:
        with open(store, "w", encoding="utf-8") as f:
            json.dump(out, f)
    log(f"market: {len(out)} closes from {len(d)} cached series")
    return out


def shipped_probs(elig):
    """(published, raw, calibration version): today's CONFIG and the calibration in force."""
    ver = CAL.in_force()
    raw = []
    for r in elig:
        x = pr.predict_match(dict(r["input"]))
        raw.append(x[P_KEY[r["match"]["best_of"]]])
    return np.array([CAL.apply(ver, p) for p in raw]), np.array(raw), ver


def engine_wf_probs(elig, ev, blocks, log=print):
    """{block start: array over elig (NaN after the block)}: the walk-forward engine,
    weights refitted on the block's BO3 training rows only (walkforward.fold_fits)."""
    out, wlog = {}, {}
    for start, end, tr, te, lam, w in wf.fold_fits(ev, wf.MIN_TRAIN, wf.BLOCK_DAYS):
        s = start.isoformat()
        assert s in blocks
        e = end.isoformat()
        idx = [i for i, r in enumerate(elig) if r["match"]["date"] < e]
        res = wf.with_config(wf.final_cfg(w), lambda: [pr.predict_match(dict(elig[i]["input"])) for i in idx])
        a = np.full(len(elig), np.nan)
        for i, x in zip(idx, res):
            a[i] = x[P_KEY[elig[i]["match"]["best_of"]]]
        out[s] = a
        wlog[s] = {"lambda": lam, "weights": {k: round(v, 4) for k, v in w.items()}}
        log(f"  engine_wf block {s}: lambda {lam}, {len(idx)} rows predicted")
    return out, wlog


# ------------------------------------------------------------------ M1: elastic net on an offset
class Prep:
    """Fit-rows-only preprocessing: drop empty / constant, median impute + missing flags, standardise."""

    def __init__(self, X):
        miss = np.isnan(X)
        self.keep = [j for j in range(X.shape[1]) if (~miss[:, j]).sum() > 1
                     and np.nanstd(X[:, j]) > 0]
        Xk = X[:, self.keep]
        self.med = np.nanmedian(Xk, axis=0)
        self.flag = [k for k, j in enumerate(self.keep) if miss[:, j].mean() >= 0.01]
        Z = self._raw(Xk)
        self.mu, self.sd = Z.mean(axis=0), Z.std(axis=0)
        self.sd[self.sd == 0] = 1.0

    def _raw(self, Xk):
        m = np.isnan(Xk)
        Z = np.where(m, self.med, Xk)
        return np.hstack([Z, m[:, self.flag].astype(float)]) if self.flag else Z

    def __call__(self, X):
        return np.clip((self._raw(X[:, self.keep]) - self.mu) / self.sd, -5, 5)


def fista(Z, y, off, lam, r, iters=5000, tol=1e-8):
    """min mean logloss(off + b + Zw) + lam (r |w|_1 + (1-r)/2 |w|^2); intercept free."""
    n, d = Z.shape
    L = 0.25 * (np.linalg.norm(Z, 2) ** 2 / n + 1.0) + lam * (1 - r)
    step = 1.0 / L
    w = np.zeros(d)
    b = 0.0
    vw, vb, t = w.copy(), b, 1.0
    for _ in range(iters):
        p = sigm(off + vb + Z @ vw)
        g = p - y
        gw = Z.T @ g / n + lam * (1 - r) * vw
        gb = g.mean()
        nw = vw - step * gw
        nw = np.sign(nw) * np.maximum(np.abs(nw) - step * lam * r, 0.0)
        nb = vb - step * gb
        tn = (1 + math.sqrt(1 + 4 * t * t)) / 2
        dw = nw - w
        vw = nw + (t - 1) / tn * dw
        vb = nb + (t - 1) / tn * (nb - b)
        conv = max(np.max(np.abs(dw)) if d else 0.0, abs(nb - b)) < tol
        w, b, t = nw, nb, tn
        if conv:
            break
    return w, b


def m1_fit(X, y, off, lam, r):
    prep = Prep(X)
    w, b = fista(prep(X), y, off, lam, r)
    return prep, w, b


def m1_predict(model, X, off):
    prep, w, b = model
    return sigm(off + b + prep(X) @ w)


# ------------------------------------------------------------------ M2: LightGBM on an offset
def mono(cols):
    return [1 if c in MONO_UP else -1 if c in MONO_DOWN else 0 for c in cols]


def m2_fit(X, y, off, cols, nl, md, rounds):
    import lightgbm as lgb
    if rounds == 0:
        return None
    params = dict(M2_PARAMS, num_leaves=nl, min_data_in_leaf=md, monotone_constraints=mono(cols))
    ds = lgb.Dataset(X, label=y, init_score=off, feature_name=list(cols), free_raw_data=False)
    return lgb.train(params, ds, num_boost_round=rounds)


def m2_predict(booster, X, off, rounds):
    if booster is None or rounds == 0:
        return sigm(off)
    return sigm(off + booster.predict(X, raw_score=True, num_iteration=rounds))


# ------------------------------------------------------------------ small fits
def fit_platt(p, y):
    z = logit(p)

    def f(t):
        q = np.clip(sigm(t[0] * z + t[1]), 1e-15, 1 - 1e-15)
        return -np.mean(y * np.log(q) + (1 - y) * np.log(1 - q))
    res = minimize(f, [1.0, 0.0], method="L-BFGS-B", bounds=[(0.25, 4.0), (-5, 5)])
    return [float(v) for v in res.x]


def platt(p, ab):
    return sigm(ab[0] * logit(p) + ab[1])


def fit_stack(Zs, y, l2=1e-3):
    Z = np.column_stack(Zs)

    def f(t):
        q = np.clip(sigm(t[0] + Z @ t[1:]), 1e-15, 1 - 1e-15)
        return -np.mean(y * np.log(q) + (1 - y) * np.log(1 - q)) + l2 * np.sum(t[1:] ** 2)
    k = Z.shape[1]
    res = minimize(f, [0.0] + [1.0 / k] * k, method="L-BFGS-B", bounds=[(-5, 5)] + [(0, 5)] * k)
    return [float(v) for v in res.x]


def stack(Zs, t):
    return sigm(t[0] + np.column_stack(Zs) @ np.array(t[1:]))


def fit_m4(q, pm, y):
    zq, zm = logit(np.clip(q, 0.01, 0.99)), logit(pm)

    def f(t):
        p = np.clip(sigm(t[0] * zq + t[1] * (zm - zq)), 1e-15, 1 - 1e-15)
        return -np.mean(y * np.log(p) + (1 - y) * np.log(1 - p))
    res = minimize(f, [1.0, 0.2], method="L-BFGS-B", bounds=[(0.5, 2.0), (0.0, 1.0)])
    return [float(v) for v in res.x]


def m4(q, pm, t):
    zq = logit(np.clip(q, 0.01, 0.99))
    return sigm(t[0] * zq + t[1] * (logit(pm) - zq))


# ------------------------------------------------------------------ the nested walk-forward
def inner_splits(idx, dates):
    """[(fit idx, val idx)]: cuts at 70 / 80 / 90% of the date-sorted training rows, each moved
    to the next new date."""
    idx = sorted(idx, key=lambda i: (dates[i], i))
    n = len(idx)
    cuts = []
    for f in INNER_CUTS:
        c = int(math.ceil(f * n))
        while 0 < c < n and dates[idx[c]] == dates[idx[c - 1]]:
            c += 1
        cuts.append(c)
    cuts.append(n)
    out = []
    for j in range(3):
        fit, val = idx[:cuts[j]], idx[cuts[j]:cuts[j + 1]]
        assert fit and val and max(dates[i] for i in fit) < min(dates[i] for i in val)
        out.append((fit, val))
    return out


def run_block(X, y, dates, elo_off, eng_off, cols, tr, te, log):
    """One block: tune on inner splits of tr, refit on tr, predict te. -> (preds, fold log)."""
    splits = inner_splits(tr, dates)
    vals = np.concatenate([np.array(v) for _, v in splits])
    p1 = {g: [] for g in M1_GRID}
    p2 = {g: [] for g in M2_GRID}
    for fit, val in splits:
        fit, val = np.array(fit), np.array(val)
        assert set(fit) <= set(tr) and set(val) <= set(tr)
        for g in M1_GRID:
            mdl = m1_fit(X[fit], y[fit], elo_off[fit], *g)
            p1[g].append(m1_predict(mdl, X[val], elo_off[val]))
        for nl, md in M2_TREES:
            b = m2_fit(X[fit], y[fit], eng_off[fit], cols, nl, md, max(M2_ROUNDS))
            for k in M2_ROUNDS:
                p2[(nl, md, k)].append(m2_predict(b, X[val], eng_off[val], k))
    yv = y[vals]
    s1 = {g: mean_ll(np.concatenate(v), yv) for g, v in p1.items()}
    s2 = {g: mean_ll(np.concatenate(v), yv) for g, v in p2.items()}
    g1 = min(M1_GRID, key=lambda g: (s1[g], M1_GRID.index(g)))
    g2 = min(M2_GRID, key=lambda g: (s2[g], M2_GRID.index(g)))
    v1, v2 = np.concatenate(p1[g1]), np.concatenate(p2[g2])
    c1, c2 = fit_platt(v1, yv), fit_platt(v2, yv)
    st = fit_stack([elo_off[vals], logit(platt(v1, c1)), logit(platt(v2, c2))], yv)
    tr_a, te_a = np.array(tr), np.array(te)
    mdl1 = m1_fit(X[tr_a], y[tr_a], elo_off[tr_a], *g1)
    b2 = m2_fit(X[tr_a], y[tr_a], eng_off[tr_a], cols, g2[0], g2[1], g2[2])
    q1 = platt(m1_predict(mdl1, X[te_a], elo_off[te_a]), c1)
    q2 = platt(m2_predict(b2, X[te_a], eng_off[te_a], g2[2]), c2)
    q3 = stack([elo_off[te_a], logit(q1), logit(q2)], st)
    nz = int(np.sum(mdl1[1] != 0))
    flog = {"n_train": len(tr), "n_test": len(te), "inner_val": int(len(vals)),
            "M1": {"lam": g1[0], "l1_ratio": g1[1], "nonzero": nz, "of": int(len(mdl1[1])), "platt": c1,
                   "inner_ll": s1[g1]},
            "M2": {"num_leaves": g2[0], "min_data_in_leaf": g2[1], "rounds": g2[2], "platt": c2,
                   "inner_ll": s2[g2], "inner_ll_offset_only": s2[(g2[0], g2[1], 0)]},
            "M3": {"b": st[0], "w_elo": st[1], "w_M1": st[2], "w_M2": st[3]}}
    log(f"    M1 lam {g1[0]} r {g1[1]} nonzero {nz}/{len(mdl1[1])}  M2 leaves {g2[0]} min_leaf {g2[1]} "
        f"rounds {g2[2]}  stack w_elo {st[1]:.2f} w1 {st[2]:.2f} w2 {st[3]:.2f}")
    return {"M1": q1, "M2": q2, "M3": q3}, flog, (g1, g2, c1, c2, st)


# ------------------------------------------------------------------ scoring
def band_check(ps, ys, base):
    bb = {b["bucket"]: b for b in base}
    out = []
    for b in me.bands(ps, ys):
        if not b["n"] or b["n"] < CAL_MIN_N:
            continue
        g = abs(b["gap_pp"])
        ref = bb.get(b["bucket"], {})
        ok = g <= CAL_PP or (ref.get("n") and g <= abs(ref["gap_pp"]) + 1e-12)
        out.append({"bucket": b["bucket"], "n": b["n"], "gap_pp": b["gap_pp"], "ok": bool(ok)})
    return out


def pll(a, b, y, clip=None):
    d = me.paired_ll(list(a), list(b), list(y), clip=clip, alpha=ALPHA, seed=SEED)
    return {"n": d["n"], "ll_1": d["ll_1"], "ll_2": d["ll_2"], "delta": d["delta"], "ci": list(d["ci"])}


def calls(p_c, p_ref, y):
    """Rows where p_c's favourite differs from p_ref's: n and p_c's hit rate (Wilson 95%)."""
    sel = [(pc >= 0.5) == (yy == 1) for pc, pref, yy in zip(p_c, p_ref, y) if (pc >= 0.5) != (pref >= 0.5)]
    k, n = sum(sel), len(sel)
    return {"n": n, "hits": k, "rate": (k / n if n else None), "wilson95": list(bt.wilson(k, n)) if n else None}


def summarise(P, y, sel, name):
    s = np.array(sel)
    yy = y[s]
    out = {"n": int(len(yy))}
    for m in MODELS:
        if m == "M4":
            continue
        p = P[m][s]
        out[m] = {"log_loss": mean_ll(p, yy), "brier": float(np.mean((p - yy) ** 2)),
                  "accuracy": float(np.mean((p >= 0.5) == (yy == 1)))}
    for c in CANDS:
        out[c]["vs_shipped"] = pll(P[c][s], P["shipped"][s], yy)
        out[c]["vs_elo"] = pll(P[c][s], P["elo"][s], yy)
    return out


# ------------------------------------------------------------------ main run
def run(a, log=print):
    t0 = time.time()
    elig, ev = load_rows()
    elig.sort(key=lambda r: r["match"]["date"])          # stable: build order within a day
    dates = [r["match"]["date"] for r in elig]
    mids = [r["match"]["match_id"] for r in elig]
    bo = np.array([r["match"]["best_of"] for r in elig])
    y = np.array([wf.label(r) for r in elig], dtype=float)
    log(f"rows: {len(elig)} eligible (BO3 {int(np.sum(bo == 3))}, BO1 {int(np.sum(bo == 1))}, "
        f"BO5 {int(np.sum(bo == 5))}); BO3 eval rows {len(ev)}")
    folds = me.folds(ev)
    held_ml = {ev[i]["match"]["match_id"] for _, _, _, te in folds for i in te}
    blocks = [(s.isoformat(), e.isoformat()) for s, e, _, _ in folds]
    table, cols, finfo = features(elig, log)
    X = np.array(mf.matrix(table, cols), dtype=float)
    assert [r["match_id"] for r in table] == mids
    log(f"features: {len(cols)} columns ({'47 + ' + str(len(finfo['o1']['columns'])) + ' O1' if finfo['o1'] else '47'})"
        f", {time.time() - t0:.0f} s")
    ship, ship_raw, ver = shipped_probs(elig)
    log(f"shipped: calibration version {ver['calibration_version']} ({ver['method']} {ver.get('params')}), "
        f"{time.time() - t0:.0f} s")
    eng, eng_log = engine_wf_probs(elig, ev, {s for s, _ in blocks}, log)
    elo = np.array([r["meta"]["p_elo"] for r in elig])
    elo_off = logit(elo)
    matches_by_id = {r["match"]["match_id"]: r["match"] for r in elig}
    close = market_closes(a.market_cache, matches_by_id, a.market_store, log)
    q = np.array([close.get(m, np.nan) for m in mids], dtype=float)

    P = {m: np.full(len(elig), np.nan) for m in MODELS}
    P["shipped"], P["shipped_raw"], P["elo"] = ship, ship_raw, elo
    block_of = np.array([None] * len(elig), dtype=object)
    fold_log, held, chosen = [], [], None
    for (s, e) in blocks:
        tr = [i for i in range(len(elig)) if dates[i] < s]
        te = [i for i in range(len(elig)) if s <= dates[i] < e]
        assert tr and te and max(dates[i] for i in tr) < s <= min(dates[i] for i in te)
        assert not ({mids[i] for i in te} & {mids[i] for i in tr})
        eng_off = logit(eng[s])
        assert not np.isnan(eng[s][tr + te]).any()
        log(f"  block {s}..{e}: train {len(tr)}, test {len(te)}, {time.time() - t0:.0f} s")
        preds, flog, chosen = run_block(X, y, dates, elo_off, eng_off, cols, tr, te, log)
        for m, v in preds.items():
            P[m][te] = v
        P["engine_wf"][te] = eng[s][te]
        block_of[te] = s
        flog.update({"block": [s, e], "engine_wf": eng_log[s]})
        # M4: earlier blocks' held-out rows with a close (out-of-fold M2)
        prior = [i for i in held if not np.isnan(q[i])]
        assert all(dates[i] < s for i in prior)
        if len(prior) >= M4_MIN_ROWS:
            t4 = fit_m4(q[prior], P["M2"][prior], y[prior])
            sc = [i for i in te if not np.isnan(q[i])]
            P["M4"][sc] = m4(q[sc], P["M2"][sc], t4)
            flog["M4"] = {"n_train": len(prior), "a": t4[0], "w": t4[1], "n_scored": len(sc)}
        else:
            flog["M4"] = {"n_train": len(prior), "scored": False}
        fold_log.append(flog)
        held += te
    held = sorted(held)
    held_bo3 = [i for i in held if bo[i] == 3]
    assert {mids[i] for i in held_bo3} == held_ml and len(held_bo3) == len(held_ml)
    log(f"leakage assertions passed; held-out {len(held)} rows (BO3 {len(held_bo3)}), {time.time() - t0:.0f} s")
    rep = score(a, elig, P, y, q, bo, dates, held, held_bo3, block_of)
    rep.update({"features": {"n": len(cols), "o1": finfo["o1"]}, "folds": fold_log,
                "calibration_in_force": {k: ver.get(k) for k in ("calibration_version", "method", "params")},
                "sha256": {"overhaul_train.py": sha(__file__), "ml_features.py": sha(mf.__file__)},
                "seconds": round(time.time() - t0)})
    write_backdate(os.path.join(a.out, "backdate.csv"), elig, P, q, held)
    rep["backdate"] = backdate_summary(elig, P, y, q, held, rep["summary_model"])
    if a.export and rep["winner"]:
        try:
            rep["export"] = export(a, elig, X, y, elo_off, cols, rep["winner"], fold_log[-1], log)
        except Exception as e:   # noqa: BLE001 -- an export failure never loses the scored report
            rep["export"] = {"error": repr(e)}
    return rep


def roster_change(elig):
    import player_rating as PR
    import player_rating_eval as PRE
    matches, valve, ovs, lpl, alias, _ = PR.load_inputs()
    fv = PR.fives(matches, valve, ovs, lpl, alias)
    rc, _, _, _ = PRE.flags(elig, matches, fv)
    return np.array(rc)


def score(a, elig, P, y, q, bo, dates, held, held_bo3, block_of):
    rc = roster_change(elig)
    tier = np.array([r["match"].get("tier") for r in elig])
    top = np.array([bool(r["meta"].get("top")) for r in elig])
    H = np.array(held_bo3)
    yb = y[H]
    rep = {"n_held": len(held), "n_bo3": len(held_bo3), "range": [dates[held[0]], dates[held[-1]]]}
    prim = summarise(P, y, H, "primary")
    base_bands = me.bands(list(P["shipped"][H]), list(yb))
    verdict = {}
    for c in CANDS:
        pc = P[c][H]
        clean = [i for i in held_bo3 if dates[i] > CLEAN_AFTER]
        cl = pll(P[c][clean], P["shipped"][clean], y[clean])
        bc = band_check(list(pc), list(yb), base_bands)
        v = {"C1": prim[c]["vs_shipped"]["ci"][1] < 0,
             "C2": prim[c]["brier"] <= prim["shipped"]["brier"],
             "C3": all(b["ok"] for b in bc),
             "C4": prim[c]["vs_elo"]["delta"] < 0,
             "C5": cl["delta"] <= 0}
        v["PASS"] = all(v.values())
        verdict[c] = {"checks": v, "clean": cl, "bands": bc}
    passers = [c for c in CANDS if verdict[c]["checks"]["PASS"]]
    winner = min(passers, key=lambda c: prim[c]["log_loss"]) if passers else None
    rep.update({"primary": prim, "verdict": verdict, "winner": winner, "summary_model": winner or "M3"})
    rep["bands"] = {m: me.bands(list(P[m][H]), list(yb)) for m in ("shipped", "shipped_raw", "engine_wf", "elo") + CANDS}
    sl = {"S": tier == "S", "A": tier == "A", "TOP": top, "roster_change": rc,
          "clean": np.array([d > CLEAN_AFTER for d in dates]), "2026": np.array([d >= "2026-01-01" for d in dates])}
    hb = np.zeros(len(elig), bool)
    hb[H] = True
    hall = np.zeros(len(elig), bool)
    hall[held] = True
    rep["slices"] = {k: summarise(P, y, np.where(hb & v)[0], k) for k, v in sl.items()}
    for b in (1, 5):
        rep["slices"][f"BO{b}"] = summarise(P, y, np.where(hall & (bo == b))[0], f"BO{b}")
    rep["calls"] = {c: {"vs_shipped_fav": calls(P[c][H], P["shipped"][H], yb),
                        "vs_elo_fav": calls(P[c][H], P["elo"][H], yb)} for c in CANDS}
    rep["calls"]["shipped"] = {"vs_elo_fav": calls(P["shipped"][H], P["elo"][H], yb)}
    # market (2026 held-out rows with a close, all formats; BO3 too)
    mk = {}
    for name, keep in (("all", hall), ("bo3", hb)):
        idx = np.where(keep & ~np.isnan(q))[0]
        yy, qq = y[idx], q[idx]
        mk[name] = {"n": int(len(idx)), "market_ll": me.log_loss(list(qq), list(yy), me.CLIP)}
        for m in ("shipped", "elo") + CANDS:
            mk[name][m] = {"vs_close": pll(P[m][idx], qq, yy, me.CLIP)}
            for gap in (0.0, 0.05):
                v = me.vs_market(list(P[m][idx]), list(qq), list(yy), min_gap=gap, alpha=ALPHA, seed=SEED)
                v.pop("log_loss_vs_market", None)
                mk[name][m][f"edges_gap_{gap}"] = v
        i4 = idx[~np.isnan(P["M4"][idx])]
        if len(i4):
            y4, q4 = y[i4], q[i4]
            mk[name]["M4"] = {"n": int(len(i4)), "vs_close": pll(P["M4"][i4], q4, y4, me.CLIP),
                              "vs_shipped": pll(P["M4"][i4], P["shipped"][i4], y4),
                              "M2_vs_close_same_rows": pll(P["M2"][i4], q4, y4, me.CLIP)}
            for gap in (0.0, 0.05):
                v = me.vs_market(list(P["M4"][i4]), list(q4), list(y4), min_gap=gap, alpha=ALPHA, seed=SEED)
                v.pop("log_loss_vs_market", None)
                mk[name]["M4"][f"edges_gap_{gap}"] = v
            if name == "all":
                mk["M4_beats_close"] = mk[name]["M4"]["vs_close"]["ci"][1] < 0
    rep["market"] = mk
    return rep


# ------------------------------------------------------------------ backdate
def _pct(v):
    return "" if v is None or (isinstance(v, float) and math.isnan(v)) else f"{100 * v:.1f}"


def write_backdate(path, elig, P, q, held):
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(["date", "event", "team_a", "team_b", "best_of", "tier", "shipped_pct", "shipped_raw_pct",
                    "engine_wf_pct", "elo_pct", "m1_pct", "m2_pct", "m3_pct", "m4_pct", "market_close_pct",
                    "winner", "match_id"])
        for i in held:
            m = elig[i]["match"]
            w.writerow([m["date"], m.get("event"), m["team_a"], m["team_b"], m["best_of"], m.get("tier"),
                        _pct(P["shipped"][i]), _pct(P["shipped_raw"][i]), _pct(P["engine_wf"][i]),
                        _pct(P["elo"][i]), _pct(P["M1"][i]), _pct(P["M2"][i]), _pct(P["M3"][i]),
                        _pct(P["M4"][i]), _pct(q[i]), m["winner"], m.get("match_id")])


def backdate_summary(elig, P, y, q, held, model):
    H = np.array(held)
    pn, ps, yy = P[model][H], P["shipped"][H], y[H]
    diff = pn - ps
    flip = (pn >= 0.5) != (ps >= 0.5)
    order = np.argsort(-np.abs(diff))[:20]
    big = []
    for k in order:
        i = H[k]
        m = elig[i]["match"]
        big.append({"date": m["date"], "event": m.get("event"), "match": f"{m['team_a']} vs {m['team_b']}",
                    "best_of": m["best_of"], "shipped_pct": round(100 * ps[k], 1), "new_pct": round(100 * pn[k], 1),
                    "change_pp": round(100 * diff[k], 1), "winner": m["winner"],
                    "new_right": bool((pn[k] >= 0.5) == (yy[k] == 1)),
                    "shipped_right": bool((ps[k] >= 0.5) == (yy[k] == 1))})
    return {"model": model, "n": int(len(H)), "favourite_differs": int(flip.sum()),
            "favourite_differs_share": float(flip.mean()), "mean_abs_change_pp": float(100 * np.mean(np.abs(diff))),
            "median_abs_change_pp": float(100 * np.median(np.abs(diff))),
            "share_over_5pp": float(np.mean(np.abs(diff) > 0.05)),
            "accuracy": {"new": float(np.mean((pn >= 0.5) == (yy == 1))), "shipped": float(np.mean((ps >= 0.5) == (yy == 1)))},
            "log_loss": {"new": mean_ll(pn, yy), "shipped": mean_ll(ps, yy)},
            "brier": {"new": float(np.mean((pn - yy) ** 2)), "shipped": float(np.mean((ps - yy) ** 2))},
            "bands": {"new": me.bands(list(pn), list(yy)), "shipped": me.bands(list(ps), list(yy))},
            "calls_against_shipped_fav": calls(pn, ps, yy), "biggest_changes": big}


# ------------------------------------------------------------------ export (a passing candidate only)
def export(a, elig, X, y, elo_off, cols, winner, last, log):
    """The winner refitted on every eligible row with the last block's chosen config."""
    import gbt
    import gbt_convert
    allr = np.arange(len(elig))
    out = {"winner": winner, "files": []}
    if winner in ("M2", "M3"):
        cfg = last["M2"]
        ev = [r for r in elig if r["match"]["best_of"] == 3]
        w = wf.fit_weights(ev, last["engine_wf"]["lambda"])
        res = wf.with_config(wf.final_cfg(w), lambda: [pr.predict_match(dict(r["input"])) for r in elig])
        off = logit(np.array([x[P_KEY[r["match"]["best_of"]]] for r, x in zip(elig, res)]))
        b = m2_fit(X, y, off, cols, cfg["num_leaves"], cfg["min_data_in_leaf"], cfg["rounds"])
        if b is not None:
            model = gbt_convert.from_lightgbm(b, meta={"study": "model-overhaul-2026-10-27", "candidate": "M2",
                                                       "offset": "logit of the walk-forward engine (weights below)",
                                                       "engine_weights": w, "platt": cfg["platt"]})
            path = os.path.join(a.out, "overhaul_m2.gbt.json")
            gbt_convert.write(model, path)
            Xl = [list(x) for x in X[:200]]
            ref = b.predict(X[:200], raw_score=True)
            mine = [gbt.predict_raw(model, x) for x in Xl]
            out["files"].append(path)
            out["parity_raw_max_abs"] = float(max(abs(u - v) for u, v in zip(ref, mine)))
    log(f"export: {out}")
    return out


# ------------------------------------------------------------------ report
def fmt_ci(d):
    return f"{d['delta']:+.4f} [{d['ci'][0]:+.4f}, {d['ci'][1]:+.4f}]"


def render(rep):
    L = [f"held-out {rep['n_held']} rows ({rep['range'][0]}..{rep['range'][1]}), primary BO3 {rep['n_bo3']}"]
    p = rep["primary"]
    for m in MODELS:
        if m in p:
            L.append(f"  {m:12s} LL {p[m]['log_loss']:.4f}  Brier {p[m]['brier']:.4f}  acc {p[m]['accuracy']:.3f}")
    for c in CANDS:
        v = rep["verdict"][c]
        L.append(f"  {c}: vs shipped {fmt_ci(p[c]['vs_shipped'])}  vs elo {fmt_ci(p[c]['vs_elo'])}  clean vs shipped "
                 f"{fmt_ci(v['clean'])}  " + " ".join(f"{k}={'y' if x else 'n'}" for k, x in v["checks"].items()))
    L.append(f"winner: {rep['winner']}")
    for k, s in rep["slices"].items():
        L.append(f"  slice {k:14s} n={s['n']:4d} " + "  ".join(
            f"{c} vs ship {fmt_ci(s[c]['vs_shipped'])}" for c in CANDS))
    for name in ("all", "bo3"):
        mk = rep["market"][name]
        L.append(f"market {name}: n={mk['n']} close LL {mk['market_ll']:.4f}  " + "  ".join(
            f"{m} {fmt_ci(mk[m]['vs_close'])}" for m in ("shipped", "elo") + CANDS))
        if "M4" in mk:
            L.append(f"  M4 n={mk['M4']['n']} vs close {fmt_ci(mk['M4']['vs_close'])} vs shipped "
                     f"{fmt_ci(mk['M4']['vs_shipped'])}")
    b = rep["backdate"]
    L.append(f"backdate ({b['model']}): favourite differs {b['favourite_differs']} / {b['n']}, mean |change| "
             f"{b['mean_abs_change_pp']:.2f} pp, calls vs shipped fav {b['calls_against_shipped_fav']}")
    return "\n".join(L)


def main(argv=None):
    ap = argparse.ArgumentParser(description="the model overhaul's nested walk-forward (O2)")
    ap.add_argument("--out", required=True, help="output folder (scratch; never data/)")
    ap.add_argument("--market-cache", required=True, help="W2's Polymarket request cache folder (read-only)")
    ap.add_argument("--market-store", help="a JSON of closes derived from the cache, reused when present")
    ap.add_argument("--export", action="store_true", help="write the winner's model files to --out")
    a = ap.parse_args(argv)
    if os.path.abspath(a.out).startswith(os.path.abspath(paths.DATA)):
        raise SystemExit("--out must not be under data/")
    os.makedirs(a.out, exist_ok=True)
    rep = run(a, log=lambda s: print(s, flush=True))
    with open(os.path.join(a.out, "overhaul_report.json"), "w", encoding="utf-8") as f:
        json.dump(rep, f, indent=1, default=lambda o: o.tolist() if hasattr(o, "tolist") else str(o))
    print(render(rep))
    return 0


if __name__ == "__main__":
    sys.exit(main())
