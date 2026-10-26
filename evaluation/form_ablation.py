#!/usr/bin/env python3
"""
form_ablation.py -- what should form be? Head-to-head, held out (docs/fixes/fix-form-windows.md):

  (c) status quo   the shipped engine (raw form_30d + form_last5)
  (a) directional  opponent-adjusted, recency-weighted, shrunk form REPLACES both raw
                   form terms; its weight w_formadj (>= 0) and the evidence settings
                   (half-life x prior, GRID) are fitted walk-forward; every other
                   weight stays as shipped
  (b) uncertainty  the shipped point estimate, with the band widened from the form
                   evidence (predictor.form_band_widen, pre-registered settings)

WALK-FORWARD. Rows and 91-day blocks as evaluation/walkforward.py (BO3, >= 5 prior
series both sides; out-of-fold n = all rows from eval row 400). Per block, on rows
before it: each GRID setting's weight is fitted on a first-order model of the
engine (logit = engine logit at w=0 + w x u / shrink, exact at w=0), the setting
with the best training log loss is kept, and the block is scored with the EXACT
engine at that setting and weight.

GATES (set by the owner)
  (a) OOF log loss < Elo-only OOF log loss, Brier <= 0.205, and neither stress
      slice worse than the status quo.
  (b) equal log loss (by construction) and demonstrably better band coverage:
      within favourite-probability bins, the share of bins whose actual win rate
      falls inside the mean stated band rises on the rows it widens and does not
      fall elsewhere.
STRESS SLICES  gap: either team back from a gap >= 30 days (days since its last
series >= 30, or <= 7 after a gap >= 30); schedule: the favourite's mean opponent
Elo in the window differs from the underdog's by >= 50 (split weaker / stronger).

Also writes the evidence behind the guardrail thresholds in viewer/build_viewer.py.
USAGE (repo root):  python evaluation/form_ablation.py      -> data/form_ablation_report.json
Stdlib only, deterministic.
"""
import copy
import json
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402

import backtest as bt  # noqa: E402
import predictor as pr  # noqa: E402
import walkforward as wf  # noqa: E402

OUT = os.path.join(paths.DATA, "form_ablation_report.json")
GRID = [{"half_life_days": hl, "prior_series": k} for hl in (21, 30, 45) for k in (1.0, 2.0, 4.0)]
B_SETTING = {"half_life_days": 21, "prior_series": 2.0}      # (b): the FORM defaults, pre-registered
GAP = 30
SCHED = 50.0
BRIER_GATE = 0.205
P_BINS = [(0.5, 0.6), (0.6, 0.7), (0.7, 0.8), (0.8, 1.0001)]


def rows_for(setting):
    saved = dict(bt.FORM)
    bt.FORM.update(setting, inputs=True)
    try:
        ev, _ = bt.select_eval(bt.build_dataset(bt.load_matches(), bt.load_lower()), bt.MIN_HISTORY)
    finally:
        bt.FORM.clear()
        bt.FORM.update(saved)
    return ev


def with_cfg(over, fn):
    cfg = copy.deepcopy(wf.CFG_SHIPPED)
    cfg.update(over)
    return wf.with_config(cfg, fn)


def linear_parts(ev):
    """(L0, slope) per row: engine logit with the adjusted term at weight 0, and
    d logit / d w (first order, shrink held at its w=0 value)."""
    def run():
        out = []
        for r in ev:
            c = pr._compute(dict(r["input"]))
            m = c["m"]
            u = 0.0
            if m.get("form_adj_a") is not None and m.get("form_adj_b") is not None:
                ne = min(m.get("form_neff_a") or 0.0, m.get("form_neff_b") or 0.0)
                rel = pr._shrink(ne, pr.CONFIG["formadj_prior"]) if ne >= pr.CONFIG["formadj_min_neff"] else 0.0
                u = rel * pr._cap((m["form_adj_a"] - m["form_adj_b"]) / pr.CONFIG["formadj_scale"])
            out.append((c["T"] * c["raw"] / c["shrink_k"], c["T"] * u / c["shrink_k"]))
        return out
    return with_cfg({"form_mode": "adjusted", "w_formadj": 0.0}, run)


def ll_at(parts, ys, w):
    return bt.log_loss([bt.sigmoid(a + w * b) for a, b in parts], ys)


def fit_w(parts, ys, lo=0.0, hi=3.0, iters=60):
    g = (math.sqrt(5) - 1) / 2
    a, b = lo, hi
    for _ in range(iters):
        c, d = b - g * (b - a), a + g * (b - a)
        if ll_at(parts, ys, c) < ll_at(parts, ys, d):
            b = d
        else:
            a = c
    return (a + b) / 2


def metrics(ps, ys):
    if not ys:
        return {"n": 0}
    return {"n": len(ys), "log_loss": round(bt.log_loss(ps, ys), 4), "brier": round(bt.brier(ps, ys), 4),
            "accuracy": round(bt.accuracy(ps, ys), 4)}


def back_from_gap(e):
    ds, pg = e["days_since"], e["prev_gap"]
    return (ds is not None and ds >= GAP) or (ds is not None and ds <= 7 and pg is not None and pg >= GAP)


def slices(r, p_fav_is_a):
    ea, eb = r["meta"]["form_ev_a"], r["meta"]["form_ev_b"]
    fav, dog = (ea, eb) if p_fav_is_a else (eb, ea)
    out = {"gap": back_from_gap(ea) or back_from_gap(eb)}
    if fav["opp_elo"] is not None and dog["opp_elo"] is not None:
        d = fav["opp_elo"] - dog["opp_elo"]
        out["fav_schedule_weaker"] = d <= -SCHED
        out["fav_schedule_stronger"] = d >= SCHED
    return out


def coverage(ps, bands, ys, sel):
    """Share of favourite-probability bins (n >= 15) whose actual favourite win
    rate lies inside the mean stated band (favourite view), and the bins."""
    rows = []
    for lo, hi in P_BINS:
        idx = [i for i in sel if lo <= max(ps[i], 1 - ps[i]) < hi]
        if len(idx) < 15:
            continue
        won = sum(1 for i in idx if (ys[i] == 1) == (ps[i] >= 0.5)) / len(idx)
        blo = sum(bands[i][0] if ps[i] >= 0.5 else 1 - bands[i][1] for i in idx) / len(idx)
        bhi = sum(bands[i][1] if ps[i] >= 0.5 else 1 - bands[i][0] for i in idx) / len(idx)
        stated = sum(max(ps[i], 1 - ps[i]) for i in idx) / len(idx)
        rows.append({"bin": f"{lo:.1f}-{min(hi, 1):.1f}", "n": len(idx), "stated": round(stated, 3),
                     "actual": round(won, 3), "band": [round(blo, 3), round(bhi, 3)], "covered": blo <= won <= bhi})
    width = sum(bands[i][1] - bands[i][0] for i in sel) / len(sel) if sel else None
    return {"bins": rows, "covered_share": round(sum(r["covered"] for r in rows) / len(rows), 3) if rows else None,
            "mean_width_pp": round(100 * width, 1) if width is not None else None}


def main(argv=None):
    base = rows_for(B_SETTING)
    ys = [wf.label(r) for r in base]
    blocks = wf.blocks(base, wf.MIN_TRAIN, wf.BLOCK_DAYS)
    pos = {id(r): i for i, r in enumerate(base)}
    oof = sorted(pos[id(r)] for _, _, _, te in blocks for r in te)
    keys = [(r["match"]["date"], r["match"]["team_a"], r["match"]["team_b"]) for r in base]

    def engine(over, ev, idx):
        return with_cfg(over, lambda: [pr.predict_match(dict(ev[i]["input"])) for i in idx])

    sq = engine({}, base, range(len(base)))
    p_sq = [r["p_a_exact"] for r in sq]
    p_elo = [r["meta"]["p_elo"] for r in base]
    sl = [slices(base[i], p_sq[i] >= 0.5) for i in range(len(base))]

    def score(p):
        res = {"all": metrics([p[i] for i in oof], [ys[i] for i in oof])}
        for name in ("gap", "fav_schedule_weaker", "fav_schedule_stronger"):
            sel = [i for i in oof if sl[i].get(name)]
            res[name] = metrics([p[i] for i in sel], [ys[i] for i in sel])
        return res

    rep = {"oof_range": [base[oof[0]]["match"]["date"], base[oof[-1]]["match"]["date"]], "n_eval_rows": len(base),
           "c_status_quo": score(p_sq), "elo_only": score(p_elo)}

    # (a) directional, walk-forward
    grids = []
    for st in GRID:
        ev = base if st == B_SETTING else rows_for(st)
        assert [(r["match"]["date"], r["match"]["team_a"], r["match"]["team_b"]) for r in ev] == keys
        grids.append((st, ev, linear_parts(ev)))
        print(f"  grid {st} ready")
    p_a, picks = {}, []
    for start, _end, tr, te in blocks:
        tri = [pos[id(r)] for r in tr]
        assert all(base[i]["match"]["date"] < start.isoformat() for i in tri)
        best = None
        for st, ev, parts in grids:
            sub, yy = [parts[i] for i in tri], [ys[i] for i in tri]
            w = fit_w(sub, yy)
            ll = ll_at(sub, yy, w)
            if best is None or ll < best[0]:
                best = (ll, st, ev, w)
        _, st, ev, w = best
        tei = [pos[id(r)] for r in te]
        for i, r in zip(tei, engine({"form_mode": "adjusted", "w_formadj": w}, ev, tei)):
            p_a[i] = r["p_a_exact"]
        picks.append({"block": start.isoformat(), "setting": st, "w_formadj": round(w, 4)})
    pa = [p_a.get(i, p_sq[i]) for i in range(len(base))]
    rep["a_directional"] = score(pa) | {"picks": picks,
                                        "paired_vs_status_quo": wf.paired([pa[i] for i in oof], [p_sq[i] for i in oof],
                                                                          [ys[i] for i in oof]),
                                        "paired_vs_elo_only": wf.paired([pa[i] for i in oof], [p_elo[i] for i in oof],
                                                                        [ys[i] for i in oof])}
    a = rep["a_directional"]
    a["gate"] = {"beats_elo_only": a["all"]["log_loss"] < rep["elo_only"]["all"]["log_loss"],
                 "brier": a["all"]["brier"] <= BRIER_GATE,
                 "slices_not_worse": all(a[k]["log_loss"] <= rep["c_status_quo"][k]["log_loss"]
                                         for k in ("gap", "fav_schedule_weaker", "fav_schedule_stronger") if a[k]["n"])}
    a["gate"]["SHIP"] = all(a["gate"].values())
    print("(a)", a["all"], a["gate"])

    # (b) uncertainty only
    sb = engine({"form_uncertainty": True}, base, range(len(base)))
    assert all(abs(x["p_a_exact"] - y["p_a_exact"]) < 1e-12 for x, y in zip(sb, sq))
    band_sq = [r["confidence_interval"] for r in sq]
    band_b = [r["confidence_interval"] for r in sb]
    widened = [i for i in oof if band_b[i][1] - band_b[i][0] > band_sq[i][1] - band_sq[i][0] + 1e-9]
    rest = [i for i in oof if i not in set(widened)]
    rep["b_uncertainty"] = {
        "setting": B_SETTING, "point_estimate_unchanged": True, "widened_rows": len(widened),
        "status_quo_band": {"widened_rows": coverage(p_sq, band_sq, ys, widened), "other_rows": coverage(p_sq, band_sq, ys, rest),
                            "all": coverage(p_sq, band_sq, ys, oof)},
        "form_band": {"widened_rows": coverage(p_sq, band_b, ys, widened), "other_rows": coverage(p_sq, band_b, ys, rest),
                      "all": coverage(p_sq, band_b, ys, oof)},
        "widened_rows_point": metrics([p_sq[i] for i in widened], [ys[i] for i in widened]),
        "other_rows_point": metrics([p_sq[i] for i in rest], [ys[i] for i in rest]),
        "reliability_changed": sum(1 for i in oof if sb[i]["reliability"] != sq[i]["reliability"])}
    b = rep["b_uncertainty"]
    b["gate"] = {"better_on_widened": (b["form_band"]["widened_rows"]["covered_share"] or 0)
                 > (b["status_quo_band"]["widened_rows"]["covered_share"] or 0),
                 "not_worse_elsewhere": (b["form_band"]["other_rows"]["covered_share"] or 0)
                 >= (b["status_quo_band"]["other_rows"]["covered_share"] or 0)}
    b["gate"]["SHIP"] = all(b["gate"].values())
    print("(b)", b["gate"], "widened", len(widened))

    # guardrail evidence: how the status quo did where the evidence is thin or form disagrees
    def view(sel):
        if not sel:
            return {"n": 0}
        st = sum(max(p_sq[i], 1 - p_sq[i]) for i in sel) / len(sel)
        won = sum(1 for i in sel if (ys[i] == 1) == (p_sq[i] >= 0.5)) / len(sel)
        return {"n": len(sel), "stated_fav": round(st, 3), "fav_won": round(won, 3),
                "log_loss": round(bt.log_loss([p_sq[i] for i in sel], [ys[i] for i in sel]), 4)}
    g = {}
    for n in (1, 2, 3):
        g[f"min_n30_lt_{n}"] = view([i for i in oof if min(base[i]["meta"]["form_ev_a"]["n30"],
                                                           base[i]["meta"]["form_ev_b"]["n30"]) < n])
    for t in (0.03, 0.05, 0.08):
        sel = []
        for i in oof:
            ea, eb = base[i]["meta"]["form_ev_a"], base[i]["meta"]["form_ev_b"]
            gd, rd = ea["adj"] - eb["adj"], base[i]["meta"]["elo_a"] - base[i]["meta"]["elo_b"]
            if rd * gd < 0 and abs(gd) >= t:
                sel.append(i)
        g[f"disagree_ge_{t}"] = view(sel)
    g["all"] = view(oof)
    rep["guardrail_evidence"] = g
    with open(OUT, "w", encoding="utf-8", newline="\n") as f:
        json.dump(rep, f, indent=1)
        f.write("\n")
    print(f"wrote {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
