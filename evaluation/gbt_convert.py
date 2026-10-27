#!/usr/bin/env python3
"""
gbt_convert.py -- a trained LightGBM Booster -> the plain-Python model file
read by model/gbt.py (the format is documented there).

Training code: imports lightgbm (requirements-ml.txt). Nothing in model/, the
site build or the daily refresh imports this module; they read the JSON it
writes with model/gbt.py.

    from_lightgbm(booster, meta=None) -> sealed model dict
    write(model, path)                -> writes it (sorted keys, LF)
    parity(booster, model, X)         -> max |gbt.predict_proba - booster.predict| on rows X

Refused (ValueError): multi-class, any objective but binary with a sigmoid,
categorical splits, linear trees, any decision type but "<=".
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402,F401  (puts every code folder on sys.path)

import gbt  # noqa: E402

MISSING = {"None": gbt.MISS_NONE, "Zero": gbt.MISS_ZERO, "NaN": gbt.MISS_NAN}


def _objective(text):
    """'binary sigmoid:1' -> 1.0 (the sigmoid scale); anything else is refused."""
    parts = text.split()
    if not parts or parts[0] != "binary":
        raise ValueError(f"unsupported objective {text!r}: binary only")
    sig = [p for p in parts[1:] if p.startswith("sigmoid:")]
    return float(sig[0].split(":", 1)[1]) if sig else 1.0


def _flatten(node, t):
    """Pre-order: append `node` to the flat arrays of `t`, return its index."""
    j = len(t["feature"])
    for k in gbt.TREE_KEYS:
        t[k].append(None)
    if "leaf_value" in node:
        t["feature"][j], t["threshold"][j], t["left"][j], t["right"][j] = -1, 0.0, -1, -1
        t["missing"][j], t["default_left"][j], t["value"][j] = 0, 0, float(node["leaf_value"])
        return j
    if node.get("decision_type") != "<=":
        raise ValueError(f"unsupported split {node.get('decision_type')!r}: numerical '<=' only")
    t["feature"][j] = int(node["split_feature"])
    t["threshold"][j] = float(node["threshold"])
    t["missing"][j] = MISSING[node.get("missing_type", "None")]
    t["default_left"][j] = 1 if node.get("default_left") else 0
    t["value"][j] = 0.0
    t["left"][j] = _flatten(node["left_child"], t)
    t["right"][j] = _flatten(node["right_child"], t)
    return j


def from_lightgbm(booster, meta=None):
    d = booster.dump_model()
    if d.get("num_class", 1) != 1 or d.get("num_tree_per_iteration", 1) != 1:
        raise ValueError("multi-class models are not supported")
    sigmoid = _objective(d.get("objective", ""))
    if d.get("average_output"):
        raise ValueError("averaged output (random forest mode) is not supported")
    trees = []
    for ti in d["tree_info"]:
        if ti.get("num_cat", 0):
            raise ValueError("categorical splits are not supported")
        if "leaf_coeff" in json.dumps(ti["tree_structure"]):
            raise ValueError("linear trees are not supported")
        t = {k: [] for k in gbt.TREE_KEYS}
        _flatten(ti["tree_structure"], t)
        trees.append(t)
    model = {"format": gbt.FORMAT, "version": gbt.VERSION, "objective": "binary", "link": "sigmoid",
             "sigmoid": sigmoid, "base_score": 0.0, "decision": "<=",
             "feature_names": list(d["feature_names"]), "trees": trees,
             "meta": dict(meta or {}, source=f"lightgbm {d.get('version', '')}".strip())}
    return gbt.validate(gbt.seal(model))


def write(model, path):
    gbt.validate(model)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(model, f, sort_keys=True, separators=(",", ":"), allow_nan=False)
        f.write("\n")


def parity(booster, model, X):
    """Max absolute difference between this reader's probability and
    LightGBM's own on the rows X (lists of floats, NaN for missing)."""
    ref = booster.predict(X)
    return max(abs(gbt.predict_proba(model, list(x)) - float(p)) for x, p in zip(X, ref))
