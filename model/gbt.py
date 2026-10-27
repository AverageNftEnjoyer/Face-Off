#!/usr/bin/env python3
"""
gbt.py -- the plain-Python reader of a boosted-tree model file.

Training (evaluation/, with the libraries in requirements-ml.txt) writes the
model; prediction reads it here with the standard library only, so the daily
predictions and the site never import a machine-learning library.
evaluation/gbt_convert.py turns a trained LightGBM Booster into this format;
its parity check shows this reader matches LightGBM's own output to < 1e-9.

FORMAT (JSON, FORMAT = "faceoff-gbt", VERSION = 1)
  {"format": "faceoff-gbt", "version": 1,
   "objective": "binary",          only binary log-loss models
   "link": "sigmoid",              p = 1 / (1 + exp(-sigmoid * raw))
   "sigmoid": 1.0,
   "base_score": 0.0,              added to the sum of the trees (LightGBM folds
                                   its starting score into tree 0, so usually 0)
   "decision": "<=",               every split: go left when x <= threshold
   "feature_names": [...],         the input vector, in order
   "trees": [tree, ...],           summed in order
   "meta": {...},                  free-form: source, training window, params
   "sha256": "..."}                hex sha256 of content_bytes(model): every key
                                   but "sha256" as canonical JSON (sorted keys,
                                   no spaces, ASCII, Python's repr floats)
  tree = parallel flat arrays, one entry per node, node 0 the root:
    "feature"       split feature index; -1 marks a leaf
    "threshold"     split threshold (ignored on a leaf)
    "left","right"  child node indexes (-1 on a leaf), always after their parent
    "missing"       0 none, 1 zero, 2 nan: which inputs count as missing
    "default_left"  1 sends a missing input left, 0 right
    "value"         the leaf value (0.0 on a split)

MISSING VALUES (LightGBM's numerical rule). An input is NaN when it is None,
NaN or absent from a dict. missing 2 (nan): a NaN goes default_left; anything
else compares x <= threshold. missing 1 (zero): a NaN counts as 0 and any
|x| <= 1e-35 goes default_left. missing 0 (none): a NaN counts as 0, then
compares.

Only numerical splits are supported. Categorical splits, linear trees and
multi-class models are refused by the converter, and this reader refuses any
decision other than "<=".
"""
import hashlib
import json
import math

FORMAT = "faceoff-gbt"
VERSION = 1
ZERO = 1e-35            # LightGBM's kZeroThreshold
MISS_NONE, MISS_ZERO, MISS_NAN = 0, 1, 2
TREE_KEYS = ("feature", "threshold", "left", "right", "missing", "default_left", "value")


def content_bytes(model):
    """The bytes the model's sha256 covers: every key but "sha256", canonical JSON."""
    body = {k: v for k, v in model.items() if k != "sha256"}
    return json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=True,
                      allow_nan=False).encode("ascii")


def content_hash(model):
    return hashlib.sha256(content_bytes(model)).hexdigest()


def seal(model):
    """The model with its sha256 set (what a writer calls last)."""
    out = dict(model)
    out["sha256"] = content_hash(out)
    return out


def validate(model):
    """Raise ValueError unless `model` is a well-formed, untampered version-1 file."""
    if model.get("format") != FORMAT or model.get("version") != VERSION:
        raise ValueError(f"not a {FORMAT} v{VERSION} model")
    if model.get("objective") != "binary" or model.get("link") != "sigmoid":
        raise ValueError("only binary models with a sigmoid link are supported")
    if model.get("decision") != "<=":
        raise ValueError("only '<=' numerical splits are supported")
    if model.get("sha256") != content_hash(model):
        raise ValueError("sha256 does not match the model content")
    nf = len(model["feature_names"])
    for i, t in enumerate(model["trees"]):
        n = len(t["feature"])
        if n == 0 or any(len(t[k]) != n for k in TREE_KEYS):
            raise ValueError(f"tree {i}: arrays differ in length")
        for j in range(n):
            f = t["feature"][j]
            if f == -1:
                continue
            if not 0 <= f < nf or not all(j < t[s][j] < n for s in ("left", "right")):
                raise ValueError(f"tree {i} node {j}: bad feature or child index")   # children after parents: no cycles
    return model


def load(path):
    with open(path, encoding="utf-8") as f:
        return validate(json.load(f))


def _vector(model, x):
    """x as a list of floats in feature order; None / absent -> NaN."""
    if isinstance(x, dict):
        x = [x.get(name) for name in model["feature_names"]]
    elif len(x) != len(model["feature_names"]):
        raise ValueError("input length differs from feature_names")
    return [math.nan if v is None else float(v) for v in x]


def _leaf(t, x):
    feat, thr, left, right = t["feature"], t["threshold"], t["left"], t["right"]
    miss, dleft = t["missing"], t["default_left"]
    j = 0
    while feat[j] != -1:
        v = x[feat[j]]
        m = miss[j]
        if v != v:                           # NaN
            if m == MISS_NAN:
                j = left[j] if dleft[j] else right[j]
                continue
            v = 0.0
        if m == MISS_ZERO and abs(v) <= ZERO:
            j = left[j] if dleft[j] else right[j]
        else:
            j = left[j] if v <= thr[j] else right[j]
    return t["value"][j]


def predict_raw(model, x):
    """The summed tree score (log-odds) for one input (dict by name, or list)."""
    v = _vector(model, x)
    s = 0.0
    for t in model["trees"]:
        s += _leaf(t, v)
    return s + model["base_score"]


def predict_proba(model, x):
    """P(label 1) for one input."""
    z = model["sigmoid"] * predict_raw(model, x)
    if z >= 0:
        return 1.0 / (1.0 + math.exp(-z))
    e = math.exp(z)
    return e / (1.0 + e)
