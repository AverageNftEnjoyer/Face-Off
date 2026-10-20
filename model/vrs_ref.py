"""
vrs_ref.py -- point-in-time access to the Valve Regional Standings snapshots
(data/vrs_snapshots.json, written by collectors/vrs.py).

The one rule: a match on day D may only see a snapshot PUBLISHED before D
(published < D, strictly; as-of dates are not enough, Valve sometimes commits a
table days later). snapshot_for() is the only door, and leakage_check tests it.

Ranks are compared inside a POOL: Faceoff ranks ~50 active teams, VRS ranks
hundreds, so pool_ranks() re-ranks VRS among the same teams before any
comparison. Stdlib only.
"""
import json
import os
from datetime import date

import paths

PATH = os.path.join(paths.DATA, "vrs_snapshots.json")
_CACHE = {}


def _iso(d):
    return d.isoformat() if isinstance(d, date) else str(d)


def snapshots(path=PATH):
    """All snapshots, oldest first (cached per path); [] when the file is missing."""
    if path not in _CACHE:
        if not os.path.exists(path):
            _CACHE[path] = []
        else:
            with open(path, encoding="utf-8") as f:
                _CACHE[path] = sorted(json.load(f).get("snapshots") or [], key=lambda s: s["published"])
    return _CACHE[path]


def snapshot_for(day, snaps=None):
    """The newest snapshot published strictly before `day`, or None."""
    day = _iso(day)
    best = None
    for s in snapshots() if snaps is None else snaps:
        if s["published"] < day and (best is None or s["as_of"] > best["as_of"]):
            best = s
    return best


def table(snap):
    """{our team: (standing, points)} for the rows mapped to our teams."""
    return {r[3]: (r[0], r[1]) for r in (snap or {}).get("rows") or [] if r[3]}


def pool_ranks(snap, teams):
    """{team: 1-based rank among `teams` by VRS standing}; teams not in the
    snapshot are left out."""
    t = table(snap)
    present = sorted((t[x][0], x) for x in teams if x in t)
    return {x: i + 1 for i, (_, x) in enumerate(present)}


def points(snap, team):
    v = table(snap).get(team)
    return v[1] if v else None
