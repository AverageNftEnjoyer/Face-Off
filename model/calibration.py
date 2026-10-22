#!/usr/bin/env python3
"""
calibration.py -- the calibration layer (Stage 2, ADR-L5,
docs/architecture/adr-l5-recalibration.md): the versioned, monotone map from
the engine's RAW probability to the PUBLISHED one. The engine, its inputs and
predictor.CONFIG are untouched; the map is applied after predict_match, on the
publish path only (viewer/build_viewer.py), and stamped on every ledger entry.

data/calibration.json, written only by ledger/ledger_refit.py (the daily
refit) and only when it mints a version:
  {"schema": 1, "in_force": k, "versions": [version, ...]}   every version ever minted
  version  {calibration_version, fitted_at, method, params, identity, ...the
           refit's record: window, counts, gate, sensitivity}
  method   identity (params {}) | platt ({a, b}: p' = sigmoid(a * logit(p) + b))
           | isotonic ({x: [...], y: [...]}: breakpoints, linear between them)
Version 0 is the identity map, built in: it needs no file, pre-Stage-2 ledger
entries verify under it, and every call published with the flag off carries it.

The map is defined on [0, 1]: a raw 0 or 1 is clamped to [RAW_EPS, 1 - RAW_EPS]
before the log-odds, and a fitted map's output is clamped to [OUT_LO, OUT_HI].
The identity map returns its input unchanged (a flag-off build is byte-identical).

CONFIG["calibration_enabled"] is the rollback: False publishes version 0 (the
raw probability) whatever the file holds. A missing or unreadable file, or one
whose in-force version it does not hold, publishes version 0 with a loud
::error:: line: never a crash, never a stale map.
"""
import json
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402

CONFIG = {"calibration_enabled": True}   # the one-config rollback (ADR-L5): False = publish raw

PATH = os.path.join(paths.DATA, "calibration.json")
RAW_EPS = 1e-6                 # a raw 0 / 1 is clamped to this before the log-odds
OUT_LO, OUT_HI = 0.001, 0.999  # a fitted map's output range
IDENTITY = {"calibration_version": 0, "method": "identity", "params": {}, "identity": True}


def _sigmoid(z):
    return 1.0 / (1.0 + math.exp(-z)) if z >= 0 else math.exp(z) / (1.0 + math.exp(z))


def logit(p):
    p = min(1.0 - RAW_EPS, max(RAW_EPS, p))
    return math.log(p / (1.0 - p))


def apply(version, p):
    """The published probability for raw `p` under one version (a dict)."""
    m = version["method"]
    if m == "identity":
        return p
    if m == "platt":
        q = _sigmoid(version["params"]["a"] * logit(p) + version["params"]["b"])
    elif m == "isotonic":
        xs, ys = version["params"]["x"], version["params"]["y"]
        p = min(1.0, max(0.0, p))
        if p <= xs[0]:
            q = ys[0]
        elif p >= xs[-1]:
            q = ys[-1]
        else:
            i = next(i for i in range(1, len(xs)) if p <= xs[i])
            x0, x1, y0, y1 = xs[i - 1], xs[i], ys[i - 1], ys[i]
            q = y0 if x1 == x0 else y0 + (y1 - y0) * (p - x0) / (x1 - x0)
    else:
        raise ValueError(f"unknown calibration method {m!r}")
    return min(OUT_HI, max(OUT_LO, q))


def load(path=PATH):
    """The artifact document; raises on a missing or malformed file."""
    with open(path, encoding="utf-8") as f:
        doc = json.load(f)
    if not isinstance(doc.get("versions"), list) or not isinstance(doc.get("in_force"), int):
        raise ValueError("no versions list / in_force integer")
    return doc


def get(n, doc):
    """Version `n` (0 is always the identity); KeyError when the artifact never minted it."""
    if n == 0:
        return IDENTITY
    for v in (doc or {}).get("versions", []):
        if v["calibration_version"] == n:
            return v
    raise KeyError(f"calibration version {n} is not in {os.path.basename(PATH)}")


def in_force(path=PATH, log=print):
    """The version the publish path applies: version 0 when the flag is off, or
    (with a loud line) when the artifact is missing or broken."""
    if not CONFIG["calibration_enabled"]:
        return IDENTITY
    try:
        doc = load(path)
        v = get(doc["in_force"], doc)
        apply(v, 0.5)
        return v
    except Exception as e:   # noqa: BLE001 -- any broken artifact degrades to identity, never a crash
        log(f"::error::calibration: {os.path.basename(path)} unusable ({e}); publishing raw probabilities (identity)")
        return IDENTITY
