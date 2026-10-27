#!/usr/bin/env python3
"""
ml_eval.py -- the shared evaluation harness for learned models
(docs/research/ml-rebuild-plan-2026-10-26.md, section 7; W5 of
docs/research/ml-program-2026-10-27.md).

Training code: it may use numpy and the libraries in requirements-ml.txt;
nothing in model/, the site build or the daily refresh imports it.

  folds          walk-forward folds: exactly walkforward.blocks (expanding
                 window, first test block at the date of eval row 400, 91-day
                 blocks, every training row before its block), as row indexes
  oof            run fit_predict(train, test) per fold -> pooled out-of-fold p
  log_loss       the repo's (bt.log_loss, eps 1e-15) or clipped to [0.01, 0.99]
                 as the market studies score it (clip=CLIP)
  brier, bands   Brier; calibration by band in the favourite view (walkforward)
  vs_market      "won minus price" on the side the model rates above the market,
                 after the fee, split underdog / favourite; log loss vs market
  paired_ll      paired-bootstrap CI of a log-loss difference (fixed seed)
  section_sha256 the pre-registration hash: sha256 of a doc section from its
                 '## Heading' line to the next '## ' line, LF line endings

Run directly it reproduces Elo-only's walk-forward log loss (the baseline of
docs/research/top-tier-sharpening-2026-10-26.md).
"""
import hashlib
import math
import os
import random
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402,F401  (puts every code folder on sys.path)

import backtest as bt  # noqa: E402
import walkforward as wf  # noqa: E402

CLIP = (0.01, 0.99)    # the market studies' log-loss clip (after-map-1, section 7)
FEE = 0.05             # Polymarket taker fee per share: FEE * q * (1 - q) at price q
N_BOOT = 10000
SEED = 20261027
ALPHA = 0.05


# ------------------------------------------------------------------ rows and folds
def label(r):
    return wf.label(r)


def eval_rows():
    """walkforward's eval rows: BO3, both teams >= 5 prior series, by date."""
    return wf.eval_rows()


def folds(ev, min_train=wf.MIN_TRAIN, block_days=wf.BLOCK_DAYS):
    """[(start, end, train_idx, test_idx)]: walkforward.blocks as indexes into ev."""
    pos = {id(r): i for i, r in enumerate(ev)}
    out = []
    for start, end, tr, te in wf.blocks(ev, min_train, block_days):
        out.append((start, end, [pos[id(r)] for r in tr], [pos[id(r)] for r in te]))
    return out


def oof(ev, fit_predict, min_train=wf.MIN_TRAIN, block_days=wf.BLOCK_DAYS):
    """Pooled out-of-fold predictions. fit_predict(train_idx, test_idx) -> [p]
    for the test rows, fitted on the train rows only. Returns (idx, ps): the
    held-out row indexes in date order and their probabilities."""
    idx, ps = [], []
    for _, _, tr, te in folds(ev, min_train, block_days):
        p = list(fit_predict(tr, te))
        assert len(p) == len(te)
        idx += te
        ps += p
    return idx, ps


# ------------------------------------------------------------------ metrics
def row_ll(p, y, clip=None):
    lo, hi = clip if clip else (1e-15, 1 - 1e-15)
    p = min(hi, max(lo, p))
    return -(y * math.log(p) + (1 - y) * math.log(1 - p))


def log_loss(ps, ys, clip=None):
    """The repo's log loss (clip=None, the same as bt.log_loss) or clipped to clip=(lo, hi)."""
    return bt.log_loss(ps, ys) if clip is None else sum(row_ll(p, y, clip) for p, y in zip(ps, ys)) / len(ps)


def brier(ps, ys):
    return bt.brier(ps, ys)


def bands(ps, ys):
    """Favourite-view calibration (stated = max(p, 1-p)) by 10-point band: walkforward.fav_buckets."""
    return wf.fav_buckets(ps, ys)


def summary(ps, ys, clip=None):
    return {"n": len(ys), "log_loss": log_loss(ps, ys, clip), "brier": brier(ps, ys),
            "bands": bands(ps, ys)}


# ------------------------------------------------------------------ bootstrap
def boot_mean_ci(xs, alpha=ALPHA, n_boot=N_BOOT, seed=SEED):
    """Percentile CI of the mean of xs (per-row values or paired differences)."""
    rng = random.Random(seed)
    n = len(xs)
    means = sorted(sum(rng.choices(xs, k=n)) / n for _ in range(n_boot))
    return means[int(alpha / 2 * n_boot)], means[int((1 - alpha / 2) * n_boot) - 1]


def paired_ll(p1, p2, ys, clip=None, alpha=ALPHA, n_boot=N_BOOT, seed=SEED):
    """Log loss of p1 minus p2 on the same rows, with its paired-bootstrap CI."""
    d = [row_ll(a, y, clip) - row_ll(b, y, clip) for a, b, y in zip(p1, p2, ys)]
    return {"n": len(d), "ll_1": log_loss(p1, ys, clip), "ll_2": log_loss(p2, ys, clip),
            "delta": sum(d) / len(d), "ci": boot_mean_ci(d, alpha, n_boot, seed)}


# ------------------------------------------------------------------ market comparison
def fee(q):
    return FEE * q * (1 - q)


def market_edges(p_model, price, ys, min_gap=0.0):
    """One entry per row where the model rates a side above its market price
    by more than min_gap (team-a orientation in: p_model and price are P(team a),
    y = 1 when team a won). The side is the one the model rates higher than
    the market; won minus price after the fee on that side."""
    out = []
    for p, q, y in zip(p_model, price, ys):
        if q is None or p is None:
            continue
        if p - q > min_gap:
            side_q, won = q, y
        elif q - p > min_gap:
            side_q, won = 1 - q, 1 - y
        else:
            continue
        out.append({"price": side_q, "won": won, "gap": abs(p - q), "underdog": side_q < 0.5,
                    "edge": won - side_q - fee(side_q)})
    return out


def vs_market(p_model, price, ys, min_gap=0.0, clip=CLIP, alpha=ALPHA, n_boot=N_BOOT, seed=SEED):
    """The main score of ml-rebuild-plan section 7: mean (won - price - fee) on
    the side the model rates above the market, all / underdog / favourite, with
    bootstrap CIs; and log loss model minus market (clipped) on rows with a price."""
    e = market_edges(p_model, price, ys, min_gap)
    out = {}
    for name, sub in (("all", e), ("underdog", [x for x in e if x["underdog"]]),
                      ("favourite", [x for x in e if not x["underdog"]])):
        if not sub:
            out[name] = {"n": 0}
            continue
        edges = [x["edge"] for x in sub]
        out[name] = {"n": len(sub), "price": sum(x["price"] for x in sub) / len(sub),
                     "won": sum(x["won"] for x in sub) / len(sub), "edge": sum(edges) / len(edges),
                     "ci": boot_mean_ci(edges, alpha, n_boot, seed)}
    keep = [i for i, q in enumerate(price) if q is not None and p_model[i] is not None]
    out["log_loss_vs_market"] = paired_ll([p_model[i] for i in keep], [price[i] for i in keep],
                                          [ys[i] for i in keep], clip, alpha, n_boot, seed)
    return out


# ------------------------------------------------------------------ pre-registration
def section_text(doc_path, heading):
    """The section of a Markdown doc from the line '## heading' up to (not
    including) the next line starting '## ', with LF line endings, as bytes."""
    with open(doc_path, "rb") as f:
        lines = f.read().replace(b"\r\n", b"\n").split(b"\n")
    start = lines.index(("## " + heading).encode("utf-8"))
    end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith(b"## ")), len(lines))
    body = lines[start:end]
    return b"\n".join(body) + (b"\n" if end < len(lines) else b"")


def section_sha256(doc_path, heading):
    """(hex sha256, byte count) of section_text: the Checkability hash."""
    b = section_text(doc_path, heading)
    return hashlib.sha256(b).hexdigest(), len(b)


# ------------------------------------------------------------------ baseline
def elo_baseline(ev=None):
    """Elo-only (p_elo, no fitting) pooled over the walk-forward folds."""
    ev = eval_rows() if ev is None else ev
    idx, ps = oof(ev, lambda tr, te: [ev[i]["meta"]["p_elo"] for i in te])
    ys = [label(ev[i]) for i in idx]
    return {"range": [ev[idx[0]]["match"]["date"], ev[idx[-1]]["match"]["date"]],
            "folds": len(folds(ev)), **summary(ps, ys), "log_loss_clipped": log_loss(ps, ys, CLIP)}


def main():
    b = elo_baseline()
    print(f"Elo-only walk-forward, held-out {b['range'][0]}..{b['range'][1]}, {b['folds']} folds: "
          f"n={b['n']}  log loss {b['log_loss']:.4f} (clipped {b['log_loss_clipped']:.4f})  Brier {b['brier']:.4f}")
    for x in b["bands"]:
        if x["n"]:
            print(f"  {x['bucket']:9s} n={x['n']:4d}  {x['stated']:.3f} -> {x['actual']:.3f}  ({x['gap_pp']:+.1f} pp)")


if __name__ == "__main__":
    main()
