#!/usr/bin/env python3
"""
team_index.py -- builds OUT_DIR/ctx/index.json: one row per team in our data,
rated or not (docs/architecture/context-site-contract.md, "Outputs").

WHY: the site shows every team, including the ~700 that only play B-tier
series. The index is the list the page searches and links from; each row says
whether the team is rated and, if so, the same Elo and rank the site shows.

POINT-IN-TIME. Everything is as of the export day D (`as_of`): a result counts
when dated < D.
  st   rating state from the rated plane only (data/matches.json):
       unrated (0 rated series), provisional (1..MIN_HISTORY-1), rated
  elo  backtest.Replay(rated, backtest.load_lower()).until(D).elo, rounded (the
       site's Elo: lower-tier results move stale teams, ADR-001 amendment 2);
       None when unrated
  rk   the site's rank (viewer/build_viewer.py): teams whose last rated series
       is within 90 days before D, by Elo descending, 1..n; None otherwise
  rs   rated series; cs context series (None when the API is degraded)
  lp   last played, either plane; None when never
THE WALL: the context plane only adds rows and counts; Elo and rank are the
rated plane's (the replay the site uses), never the context store's.

  build(api, rated, as_of)          -> the index dict
  self_check(index, bundle_path)    -> [mismatch, ...] against viewer/data-bundle.json
"""
import json
import os
import sys
from datetime import date, timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402
import backtest as bt  # noqa: E402
import events as E  # noqa: E402

INDEX_VERSION = 1
RANK_WINDOW_DAYS = 90   # viewer/build_viewer.py: active = last rated series >= as_of - 90 days
ASSETS = os.path.join(paths.ROOT, "viewer", "assets.json")
BUNDLE = os.path.join(paths.ROOT, "viewer", "data-bundle.json")


def _day(as_of):
    return as_of if isinstance(as_of, date) else date.fromisoformat(str(as_of)[:10])


def _logos(path=ASSETS):
    """Team names with a logo in viewer/assets.json (team page or icon)."""
    try:
        with open(path, encoding="utf-8") as f:
            a = json.load(f)
    except (OSError, ValueError):
        return set()
    out = {t for t, v in (a.get("teams") or {}).items()
           if v and (v.get("logo_dark_path") or v.get("logo_path"))}
    out |= {t for t, v in (a.get("icons") or {}).items()
            if v and (v.get("path") or v.get("dark_path"))}
    return out


def _slugs(names):
    """name -> slug; a collision gets -2, -3 ... in name order (names come sorted).
    Returns (slugs, collisions) with collisions {base slug: [names]}."""
    used, out, groups = set(), {}, {}
    for n in names:
        base = E.slug(n) or "team"
        groups.setdefault(base, []).append(n)
        s, k = base, 1
        while s in used:
            k += 1
            s = f"{base}-{k}"
        used.add(s)
        out[n] = s
    return out, {b: ns for b, ns in groups.items() if len(ns) > 1}


def build(api, rated, as_of):
    """The index dict. api: context_api.ContextAPI; rated: data/matches.json
    records (backtest.load_matches()); as_of: the export day D (date)."""
    D = _day(as_of)
    day = D.isoformat()
    rated = [m for m in rated if m["date"] < day]
    h = bt.Replay(sorted(rated, key=lambda m: m["date"]), bt.load_lower()).until(D)
    active = [t for t, g in h.games.items() if g and g[-1]["date"] >= D - timedelta(days=RANK_WINDOW_DAYS)]
    rank = {t: i + 1 for i, t in enumerate(sorted(active, key=lambda t: -h.elo[t]))}

    teams = set()
    for m in rated:
        teams.update((m["team_a"], m["team_b"]))
    teams.update(t for t in api.teams() if api._before(t, day))   # served context rows only
    names = sorted(teams, key=lambda n: (n.casefold(), n))
    slugs, collisions = _slugs(names)
    logos = _logos()

    rows, through = [], None
    for n in names:
        rs_rows = api._before(n, day)
        rs = sum(1 for r in rs_rows if r[1] == "rated")
        cs = None if api.degraded else sum(1 for r in rs_rows if r[1] == "context")
        lp = rs_rows[-1][0] if rs_rows else None
        if lp and (through is None or lp > through):
            through = lp
        st = "unrated" if rs == 0 else ("provisional" if rs < bt.MIN_HISTORY else "rated")
        rows.append({"n": n, "s": slugs[n], "st": st,
                     "elo": round(h.elo[n]) if h.games.get(n) else None,
                     "rk": rank.get(n), "rs": rs, "cs": cs, "lp": lp, "logo": n in logos})
    out = {"v": INDEX_VERSION, "asof": day, "through": through, "teams": rows}
    if collisions:
        out["collisions"] = collisions
    return out


def self_check(index, bundle_path=BUNDLE, newest=None):
    """Elo, rank and rated series count of every team with a page in the bundle
    must equal the index's, and (with `newest`, team -> date of its newest rated
    result in its team file) its newest result must be the bundle's, so a series
    that just ended shows on every page or on none. [] when they all match or
    there is no bundle. A bundle built for a different day is reported (its
    numbers are as of its own as_of)."""
    if not bundle_path or not os.path.exists(bundle_path):
        return []
    with open(bundle_path, encoding="utf-8") as f:
        data = json.load(f)["data"]
    bad = []
    if data.get("as_of") != index["asof"]:
        bad.append(f"bundle as_of {data.get('as_of')} != index asof {index['asof']}")
    by = {t["n"]: t for t in index["teams"]}
    for n, t in sorted(data.get("teams", {}).items()):
        row = by.get(n)
        if row is None:
            bad.append(f"{n}: in the bundle, not in the index")
            continue
        for k, ik in (("elo", "elo"), ("rank", "rk"), ("series", "rs")):
            if t.get(k) != row[ik]:
                bad.append(f"{n}: {k} bundle {t.get(k)} != index {row[ik]}")
        if newest is not None:
            got, want = newest.get(n), max((r["date"] for r in t.get("results") or []), default=None)
            if got != want:
                bad.append(f"{n}: newest result bundle {want} != team file {got}")
    return bad
