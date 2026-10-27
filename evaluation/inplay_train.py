#!/usr/bin/env python3
"""
inplay_train.py -- the in-play model (W7): P(team a wins the series | the map
score after map k), learned from real map-by-map series, judged walk-forward
against the independent-maps rule. The pre-registration, the bar and the
results are in docs/research/inplay-model-2026-10-27.md.
Result (2026-10-27): FAIL, no candidate beats the independent-maps rule;
nothing exported, nothing reads it.

Training code: numpy and lightgbm (requirements-ml.txt) are allowed here only.
Nothing in model/, the site build or the daily refresh imports it; a passing
model is exported as a plain JSON file read by model/inplay.py.

  load()                 matches, eval series, BO5 series, rounds (map_rounds.build, in memory)
  state_rows(ev, rounds) one row per series after map 1, one more at 1-1 (BO3)
  baseline(p_elo, ...)   the independent-maps rule (predictor.flat_map_prob)
  fit_c1/fit_c2/fit_c3   the three pre-registered candidates
  evaluate()             out-of-fold scores, cluster bootstrap, per-state verdicts
  leakage_check()        the in-play perturbation test (+ teeth)

Rows: BO3 eval series (about 1,700) -> about 2,400 state rows, built in memory;
growth one or two rows per rated BO3 series. Nothing is written to data/ or
Neon by default; `--export PATH` writes the chosen model file (C1/C2: a few
coefficients, under 1 KB).

USAGE (from the repo root):
    python evaluation/inplay_train.py                 # the full pre-registered evaluation
    python evaluation/inplay_train.py --leakage       # the leakage checks only
    python evaluation/inplay_train.py --export PATH   # refit the chosen candidate, write it
"""
import argparse
import copy
import json
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402,F401  (puts every code folder on sys.path)

import numpy as np  # noqa: E402

import backtest as bt  # noqa: E402
import map_rounds as mr  # noqa: E402
import ml_eval as me  # noqa: E402
import ml_features as mf  # noqa: E402
import predictor as pr  # noqa: E402
import walkforward as wf  # noqa: E402

ALPHA = 0.05 / 3              # Bonferroni over three candidates -> 98.33% intervals
N_BOOT = 10000
PEN = 1.0                     # C1 / C2 L2 penalty toward the prior on the summed log loss
SHIPPED_FIT_END = wf.SHIPPED_FIT_END
STATES = ("up 1-0", "down 0-1", "1-1")
C3_PARAMS = {"objective": "binary", "learning_rate": 0.03, "num_leaves": 4, "max_depth": 2,
             "min_data_in_leaf": 80, "lambda_l2": 20.0, "feature_fraction": 0.8,
             "bagging_fraction": 1.0, "bagging_freq": 0, "num_threads": 1, "deterministic": True,
             "seed": 7, "verbose": -1}
C3_TREES = (0, 25, 50, 100, 200)


# ------------------------------------------------------------------ data
def load():
    matches, lower = bt.load_matches(), bt.load_lower()
    rows = bt.build_dataset(matches, lower)
    ev, _ = bt.select_eval(rows, bt.MIN_HISTORY)
    bo5 = [r for r in rows if r["match"].get("best_of") == 5
           and min(r["meta"]["hist_a"], r["meta"]["hist_b"]) >= bt.MIN_HISTORY]
    return {"matches": matches, "lower": lower, "rows": rows, "ev": ev, "bo5": bo5,
            "rounds": mr.build(matches)}


def logit(p):
    p = min(1 - 1e-12, max(1e-12, p))
    return math.log(p / (1 - p))


def sigmoid(x):
    return 1.0 / (1.0 + math.exp(-x)) if x >= 0 else math.exp(x) / (1.0 + math.exp(x))


def cond_series(p, n_maps, wa, wb):
    """P(a wins a best-of-n_maps | a has wa maps, b has wb), every map at p, independent."""
    need = (n_maps + 1) // 2
    memo = {}

    def f(i, j):
        if i >= need:
            return 1.0
        if j >= need:
            return 0.0
        if (i, j) not in memo:
            memo[(i, j)] = p * f(i + 1, j) + (1 - p) * f(i, j + 1)
        return memo[(i, j)]
    return f(wa, wb)


def baseline(p_series, wa, wb, n_maps=3):
    """The independent-maps rule from a series probability: after-map-1's 'Elo conditional'."""
    return cond_series(pr.flat_map_prob(p_series, n_maps), n_maps, wa, wb)


def _map_feats(rmap):
    """Round features of one played map, team a's view; None when the page has no halves."""
    if not rmap or rmap.get("status") != "ok":
        return {"mg": None, "ot": None, "at": None, "act": None, "bt": None, "bct": None, "side": None}
    side = {"ct": 1.0, "t": -1.0}.get(rmap.get("a_first"))
    return {"mg": (rmap["ra"] - rmap["rb"]) / 10.0, "ot": float(rmap["ot"]), "at": float(rmap["a_t"]),
            "act": float(rmap["a_ct"]), "bt": float(rmap["b_t"]), "bct": float(rmap["b_ct"]), "side": side}


def state_rows(ev, rounds, leaky=False, mtab=None):
    """State rows of BO3 series. Each: series index s, k maps played, y, the
    state, B (baseline) and the feature dict of every candidate. leaky=True
    adds map k+1's margin (the leakage test's teeth)."""
    out = []
    for s, r in enumerate(ev):
        m = r["match"]
        a, b = m["team_a"], m["team_b"]
        mp = m.get("maps") or []
        if len(mp) < 2 or any(x.get("winner") not in (a, b) for x in mp[:2]):
            continue
        tab = mf.map_table([r]) if mtab is None else mtab[s]
        y = 1 if m["winner"] == a else 0
        rmaps = (rounds.get(m.get("match_id")) or {}).get("maps") or []
        played = [_map_feats(rmaps[i] if i < len(rmaps) else None) for i in range(len(mp))]
        p_elo = r["meta"]["p_elo"]
        fav_a = p_elo >= 0.5
        won = [1 if x["winner"] == a else 0 for x in mp]
        for k in (1, 2):
            wa, wb = sum(won[:k]), k - sum(won[:k])
            if k == 2 and wa != 1:
                break
            if len(tab) <= k:
                break
            nxt = tab[k]                       # map_table row of map k+1
            assert nxt["won_before_a"] == wa and nxt["won_before_b"] == wb
            B = baseline(p_elo, wa, wb)
            if k == 1:
                state = "up 1-0" if (won[0] == 1) == fav_a else "down 0-1"
            else:
                state = "1-1"
            u = 1.0 if won[k - 1] else -1.0     # winner of the map just played, a's view
            m1_winner_dog = (p_elo < 0.5) if won[0] else (p_elo > 0.5)
            last = played[k - 1]
            f = {"won_before_a": float(wa), "won_before_b": float(wb), "L": logit(B)}
            for j in (1, 2):
                pj = played[j - 1] if j <= k else {key: None for key in played[0]}
                for key, v in pj.items():
                    f[f"{key}{j}"] = v
            for c in ("logit_elo", "elo_diff", "hist_a", "hist_b", "form30_a", "form30_b", "form5_a",
                      "form5_b", "volatility_a", "volatility_b", "map_rate_a", "map_rate_b", "map_n_a",
                      "map_n_b", "map_in_pool"):
                f[c] = nxt[c]
            if leaky:
                nx = played[k] if k < len(played) else None
                f["leak_mg_next"] = nx["mg"] if nx else None
            out.append({"s": s, "match_id": m.get("match_id"), "date": m["date"], "k": k, "y": y,
                        "state": state, "wa": wa, "wb": wb, "p_elo": p_elo, "B": B, "u": u,
                        "U": 1.0 if (k == 1 and m1_winner_dog) else 0.0,
                        "m": (last["mg"] or 0.0), "o": (1.0 if (last["ot"] or 0) > 0 else 0.0) * u,
                        "f": f})
    return out


# ------------------------------------------------------------------ C1 / C2: state logistic
def _x(row, c2):
    L, u, U = row["f"]["L"], row["u"], row["U"]
    if row["k"] == 1:
        x = [L, u, u * U, 0.0, 0.0]
        x2 = [row["m"], row["o"], 0.0, 0.0]
    else:
        x = [0.0, 0.0, 0.0, L, u]
        x2 = [0.0, 0.0, row["m"], row["o"]]
    return x + x2 if c2 else x


def _prior(c2):
    p = [1.0, 0.0, 0.0, 1.0, 0.0]
    return p + [0.0] * 4 if c2 else p


def fit_logit(rows, c2):
    """Penalised ML on the rows and their mirrors (x -> -x, y -> 1-y), Newton."""
    X = np.array([_x(r, c2) for r in rows])
    y = np.array([r["y"] for r in rows], float)
    X = np.vstack([X, -X])
    y = np.concatenate([y, 1 - y])
    th0 = np.array(_prior(c2))
    th = th0.copy()
    for _ in range(100):
        z = X @ th
        p = 1 / (1 + np.exp(-z))
        g = X.T @ (p - y) + 2 * PEN * (th - th0)
        H = (X * (p * (1 - p))[:, None]).T @ X + 2 * PEN * np.eye(len(th))
        step = np.linalg.solve(H, g)
        th -= step
        if np.max(np.abs(step)) < 1e-10:
            break
    return th


def pred_logit(th, rows, c2):
    return [sigmoid(float(np.dot(th, _x(r, c2)))) for r in rows]


# ------------------------------------------------------------------ C3: LightGBM, Elo offset
C3_FEATS = (["won_before_a", "won_before_b", "L"]
            + [f"{k}{j}" for j in (1, 2) for k in ("mg", "ot", "at", "act", "bt", "bct", "side")]
            + ["logit_elo", "elo_diff", "hist_a", "hist_b", "form30_a", "form30_b", "form5_a", "form5_b",
               "volatility_a", "volatility_b", "map_rate_a", "map_rate_b", "map_n_a", "map_n_b", "map_in_pool"])
NEG = {"L", "mg1", "mg2", "side1", "side2", "logit_elo", "elo_diff"}
SWAP = {"won_before_a": "won_before_b", "hist_a": "hist_b", "form30_a": "form30_b", "form5_a": "form5_b",
        "volatility_a": "volatility_b", "map_rate_a": "map_rate_b", "map_n_a": "map_n_b",
        "at1": "bt1", "act1": "bct1", "at2": "bt2", "act2": "bct2"}
SWAP.update({v: k for k, v in list(SWAP.items())})


def mirror(f):
    g = {}
    for c, v in f.items():
        src = SWAP.get(c, c)
        w = f[src]
        g[c] = (-w if (c in NEG and w is not None) else w)
    return g


def _vec(f, feats=C3_FEATS):
    return [math.nan if f.get(c) is None else float(f[c]) for c in feats]


def fit_c3_booster(rows, n_trees, feats=C3_FEATS):
    import lightgbm as lgb
    if n_trees == 0:
        return None
    X = [_vec(r["f"], feats) for r in rows] + [_vec(mirror(r["f"]), feats) for r in rows]
    y = [r["y"] for r in rows] + [1 - r["y"] for r in rows]
    init = [r["f"]["L"] for r in rows] + [-r["f"]["L"] for r in rows]
    ds = lgb.Dataset(np.array(X), label=np.array(y), init_score=np.array(init),
                     feature_name=list(feats), free_raw_data=False, params={"verbose": -1})
    return lgb.train(C3_PARAMS, ds, num_boost_round=n_trees)


def pred_c3(bst, rows, n_trees=None, feats=C3_FEATS):
    if bst is None:
        return [r["B"] for r in rows]
    X = np.array([_vec(r["f"], feats) for r in rows])
    Xm = np.array([_vec(mirror(r["f"]), feats) for r in rows])
    f1 = bst.predict(X, raw_score=True, num_iteration=n_trees)
    f2 = bst.predict(Xm, raw_score=True, num_iteration=n_trees)
    return [sigmoid(r["f"]["L"] + (a - b) / 2) for r, a, b in zip(rows, f1, f2)]


def fit_c3(rows, feats=C3_FEATS):
    """Pick the tree count on the last 20% of training series by date, refit on all."""
    ss = sorted({r["s"] for r in rows})
    cut = ss[int(0.8 * len(ss))]
    fit_p = [r for r in rows if r["s"] < cut]
    val = [r for r in rows if r["s"] >= cut]
    bst = fit_c3_booster(fit_p, max(C3_TREES), feats)
    yv = [r["y"] for r in val]
    scores = []
    for n in C3_TREES:
        ps = [r["B"] for r in val] if n == 0 else pred_c3(bst, val, n, feats)
        scores.append((me.log_loss(ps, yv), n))
    n_best = min(scores)[1]
    return fit_c3_booster(rows, n_best, feats), n_best


# ------------------------------------------------------------------ walk-forward
def oof_all(ev, srows):
    """Pooled out-of-fold predictions per candidate on the held-out state rows."""
    by_s = {}
    for i, r in enumerate(srows):
        by_s.setdefault(r["s"], []).append(i)
    out = {"idx": [], "B": [], "C1": [], "C2": [], "C3": []}
    fits = []
    for start, end, tr, te in me.folds(ev):
        tr_rows = [srows[i] for s in tr for i in by_s.get(s, [])]
        te_rows = [srows[i] for s in te for i in by_s.get(s, [])]
        assert max(r["date"] for r in tr_rows) < min(r["date"] for r in te_rows)
        th1 = fit_logit(tr_rows, False)
        th2 = fit_logit(tr_rows, True)
        bst, n3 = fit_c3(tr_rows)
        out["idx"] += [i for s in te for i in by_s.get(s, [])]
        out["B"] += [r["B"] for r in te_rows]
        out["C1"] += pred_logit(th1, te_rows, False)
        out["C2"] += pred_logit(th2, te_rows, True)
        out["C3"] += pred_c3(bst, te_rows)
        fits.append({"start": str(start), "train_series": len(tr), "test_series": len(te),
                     "C1": [round(v, 3) for v in th1], "C2": [round(v, 3) for v in th2], "C3_trees": n3})
    return out, fits


# ------------------------------------------------------------------ bootstrap
def cluster_ci(diffs, groups, alpha, n_boot=N_BOOT, seed=me.SEED):
    """Percentile CI of sum(diff)/n_rows, resampling groups (series) with replacement."""
    keys = sorted(set(groups))
    pos = {g: i for i, g in enumerate(keys)}
    S = np.zeros(len(keys))
    N = np.zeros(len(keys))
    for d, g in zip(diffs, groups):
        S[pos[g]] += d
        N[pos[g]] += 1
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, len(keys), size=(n_boot, len(keys)))
    est = np.sort(S[idx].sum(1) / N[idx].sum(1))
    return (float(est[int(alpha / 2 * n_boot)]), float(est[int((1 - alpha / 2) * n_boot) - 1]))


def compare(p1, p0, ys, groups):
    d = [me.row_ll(a, y) - me.row_ll(b, y) for a, b, y in zip(p1, p0, ys)]
    return {"n": len(d), "ll": me.log_loss(p1, ys), "ll_base": me.log_loss(p0, ys), "delta": sum(d) / len(d),
            "ci": cluster_ci(d, groups, ALPHA), "ci95": cluster_ci(d, groups, 0.05)}


def verdict_ci(ci):
    return "better" if ci[1] < 0 else "worse" if ci[0] > 0 else "no measured difference"


# ------------------------------------------------------------------ BO5 (descriptive)
def bo5_report(bo5, first_start):
    st = {}
    for r in bo5:
        m = r["match"]
        if m["date"] < first_start:
            continue
        a, b = m["team_a"], m["team_b"]
        y = 1 if m["winner"] == a else 0
        p = pr.flat_map_prob(r["meta"]["p_elo"], 5)
        wa = wb = 0
        for x in m.get("maps") or []:
            if x.get("winner") not in (a, b):
                break
            wa += x["winner"] == a
            wb += x["winner"] == b
            if max(wa, wb) >= 3:
                break
            # orient to the side ahead (or team a when level)
            ahead_a = wa >= wb
            key = f"{max(wa, wb)}-{min(wa, wb)}"
            q = cond_series(p, 5, wa, wb)
            st.setdefault(key, []).append((q if ahead_a else 1 - q, y if ahead_a else 1 - y))
    return {k: {"n": len(v), "pred": sum(q for q, _ in v) / len(v), "won": sum(w for _, w in v) / len(v),
                "ll": me.log_loss([q for q, _ in v], [w for _, w in v])} for k, v in sorted(st.items())}


# ------------------------------------------------------------------ leakage
def _flip_series(m, k, rounds_row):
    """Perturb maps k.. (0-based) of a series: flip winners, swap rounds/sides."""
    m = copy.deepcopy(m)
    rr = copy.deepcopy(rounds_row)
    a, b = m["team_a"], m["team_b"]
    for x in m["maps"][k:]:
        if x.get("winner") in (a, b):
            x["winner"] = b if x["winner"] == a else a
    if rr:
        for x in rr["maps"][k:]:
            x["ra"], x["rb"] = x["rb"], x["ra"]
            x["a_t"], x["b_t"], x["a_ct"], x["b_ct"] = x["b_t"], x["a_t"], x["b_ct"], x["a_ct"]
            if x.get("a_first"):
                x["a_first"] = "ct" if x["a_first"] == "t" else "t"
            x["ots"] = [[o[1], o[0]] for o in x.get("ots") or []]
    return m, rr


def leakage_check(D, leaky=False):
    """Count series where perturbing map k+ changes a state row after a map < k+1."""
    bad = checked = 0
    for s, r in enumerate(D["ev"]):
        m = r["match"]
        mid = m.get("match_id")
        base = state_rows([r], D["rounds"], leaky)
        for k in range(1, len(m.get("maps") or [])):
            mm, rr = _flip_series(m, k, D["rounds"].get(mid))
            pert = state_rows([dict(r, match=mm)], {mid: rr} if rr else {}, leaky)
            keep_b = [x for x in base if x["k"] <= k]
            keep_p = [x for x in pert if x["k"] <= k]
            checked += len(keep_b)
            same = (len(keep_b) == len(keep_p)
                    and all(json.dumps(x["f"], sort_keys=True) == json.dumps(z["f"], sort_keys=True)
                            and (x["u"], x["U"], x["m"], x["o"], x["B"]) == (z["u"], z["U"], z["m"], z["o"], z["B"])
                            for x, z in zip(keep_b, keep_p)))
            bad += not same
    return bad, checked


# ------------------------------------------------------------------ report
def winner_view(ps, rows):
    """Mean predicted vs won for the winner of the map just played."""
    pv = [p if r["u"] > 0 else 1 - p for p, r in zip(ps, rows)]
    wv = [r["y"] if r["u"] > 0 else 1 - r["y"] for r in rows]
    return sum(pv) / len(pv), sum(wv) / len(wv)


def evaluate(D=None, out=print):
    D = load() if D is None else D
    ev = D["ev"]
    srows = state_rows(ev, D["rounds"])
    o, fits = oof_all(ev, srows)
    rows = [srows[i] for i in o["idx"]]
    ys = [r["y"] for r in rows]
    groups = [r["s"] for r in rows]
    res = {"n_rows": len(rows), "n_series": len(set(groups)), "fits": fits, "cands": {}}
    out(f"held-out: {len(set(groups))} series, {len(rows)} state rows "
        f"({sum(r['k'] == 1 for r in rows)} after map 1, {sum(r['k'] == 2 for r in rows)} at 1-1); "
        f"{rows[0]['date']}..{rows[-1]['date']}; rounds by half on "
        f"{sum(r['f']['mg1'] is not None for r in rows)} of {len(rows)} rows")
    out(f"B log loss {me.log_loss(o['B'], ys):.4f}  Brier {me.brier(o['B'], ys):.4f}")
    for c in ("C1", "C2", "C3"):
        cmp = compare(o[c], o["B"], ys, groups)
        st = {}
        for name in STATES:
            sel = [i for i, r in enumerate(rows) if r["state"] == name]
            sc = compare([o[c][i] for i in sel], [o["B"][i] for i in sel], [ys[i] for i in sel],
                         [groups[i] for i in sel])
            sc["verdict"] = verdict_ci(sc["ci"])
            sc["winner_pred"], sc["winner_won"] = winner_view([o[c][i] for i in sel], [rows[i] for i in sel])
            sc["winner_pred_B"], _ = winner_view([o["B"][i] for i in sel], [rows[i] for i in sel])
            st[name] = sc
        bands = me.bands(o[c], ys)
        p1 = cmp["ci"][1] < 0
        p2 = not any(st[s]["ci"][0] > 0 for s in STATES)
        p3 = all(b["pass"] for b in bands if b["n"])
        res["cands"][c] = {"pooled": cmp, "states": st, "bands": bands, "P1": p1, "P2": p2, "P3": p3,
                           "pass": p1 and p2 and p3}
        out(f"\n{c}: log loss {cmp['ll']:.4f} vs B {cmp['ll_base']:.4f}  delta {cmp['delta']:+.4f} "
            f"98.33% [{cmp['ci'][0]:+.4f}, {cmp['ci'][1]:+.4f}]  95% [{cmp['ci95'][0]:+.4f}, {cmp['ci95'][1]:+.4f}]"
            f"  P1 {p1} P2 {p2} P3 {p3} -> {'PASS' if p1 and p2 and p3 else 'FAIL'}")
        for s in STATES:
            x = st[s]
            out(f"  {s:8s} n={x['n']:4d}  B {x['ll_base']:.4f}  {c} {x['ll']:.4f}  delta {x['delta']:+.4f} "
                f"98.33% [{x['ci'][0]:+.4f}, {x['ci'][1]:+.4f}]  95% [{x['ci95'][0]:+.4f}, {x['ci95'][1]:+.4f}] "
                f"{x['verdict']}; last-map winner: B {x['winner_pred_B']:.3f} {c} {x['winner_pred']:.3f} "
                f"won {x['winner_won']:.3f}")
        for b in bands:
            if b["n"]:
                out(f"  band {b['bucket']:9s} n={b['n']:4d} {b['stated']:.3f} -> {b['actual']:.3f} "
                    f"({b['gap_pp']:+.1f} pp) {'ok' if b['pass'] else 'FAIL'}")
    out("\nB bands")
    for b in me.bands(o["B"], ys):
        if b["n"]:
            out(f"  band {b['bucket']:9s} n={b['n']:4d} {b['stated']:.3f} -> {b['actual']:.3f} ({b['gap_pp']:+.1f} pp)")
    passing = [c for c in ("C1", "C2", "C3") if res["cands"][c]["pass"]]
    chosen = passing[0] if passing else None
    for c in passing[1:]:
        cmp = compare(o[c], o[chosen], ys, groups)
        if cmp["ci"][1] < 0:
            chosen = c
    res["chosen"] = chosen
    out(f"\nfold fits: {json.dumps(fits)}")
    out(f"chosen: {chosen}")
    res["oof"] = {"rows": rows, **{k: o[k] for k in ("B", "C1", "C2", "C3")}}

    # secondary: shipped engine on the clean window
    clean = [i for i, r in enumerate(rows) if r["date"] > SHIPPED_FIT_END]
    if clean:
        eng = {}
        for i in clean:
            s = rows[i]["s"]
            if s not in eng:
                eng[s] = wf.with_config(wf.CFG_SHIPPED, lambda s=s: pr.predict_match(dict(ev[s]["input"]))["p_a_exact"])
        pe = [baseline(eng[rows[i]["s"]], rows[i]["wa"], rows[i]["wb"]) for i in clean]
        yc = [ys[i] for i in clean]
        gc = [groups[i] for i in clean]
        line = f"\nclean window (after {SHIPPED_FIT_END}): {len(set(gc))} series, {len(clean)} rows; log loss " \
               f"engine-conditional {me.log_loss(pe, yc):.4f}, B {me.log_loss([o['B'][i] for i in clean], yc):.4f}"
        for c in ("C1", "C2", "C3"):
            pc = [o[c][i] for i in clean]
            cm = compare(pc, pe, yc, gc)
            line += f", {c} {cm['ll']:.4f} (minus engine {cm['delta']:+.4f} [{cm['ci95'][0]:+.4f}, {cm['ci95'][1]:+.4f}] 95%)"
        out(line)
        res["engine_clean"] = {"rows": len(clean), "series": len(set(gc)), "ll": me.log_loss(pe, yc)}
    first_start = str(me.folds(ev)[0][0])
    res["bo5"] = bo5_report(D["bo5"], first_start)
    out(f"\nBO5 (from {first_start}, side ahead / team a when level): {json.dumps(res['bo5'])}")
    return res


def export(D, cand, path):
    srows = state_rows(D["ev"], D["rounds"])
    c2 = cand == "C2"
    th = fit_logit(srows, c2)
    names = ["after1_L", "after1_u", "after1_u_dog", "tied_L", "tied_u"] + (
        ["after1_margin", "after1_ot", "tied_margin", "tied_ot"] if c2 else [])
    model = {"format": "faceoff-inplay-logit", "version": 1, "candidate": cand, "best_of": 3,
             "coef": {n: float(v) for n, v in zip(names, th)},
             "meta": {"doc": "docs/research/inplay-model-2026-10-27.md", "series": len(D["ev"]),
                      "rows": len(srows), "through": D["ev"][-1]["match"]["date"], "penalty": PEN}}
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(model, f, indent=1, sort_keys=True)
        f.write("\n")
    return model


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--leakage", action="store_true")
    ap.add_argument("--export", metavar="PATH")
    ap.add_argument("--cand", default="C1")
    a = ap.parse_args(argv)
    D = load()
    if a.leakage:
        bad, n = leakage_check(D)
        badl, nl = leakage_check(D, leaky=True)
        sc = mf.state_check(D["matches"])
        print(f"in-play leakage: {bad} violations over {n} state rows; leaky builder {badl} (must be > 0); "
              f"ml_features.state_check {sc}")
        return 0 if (bad == 0 and badl > 0 and sc == 0) else 1
    if a.export:
        print(json.dumps(export(D, a.cand, a.export), indent=1))
        return 0
    evaluate(D)
    return 0


if __name__ == "__main__":
    sys.exit(main())
