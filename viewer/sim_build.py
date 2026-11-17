#!/usr/bin/env python3
"""
sim_build.py -- the matchup simulator's odds: every tier, never a prediction.

The simulator (any two teams, picked by the visitor) shows what the engine
says with all of our data: S/A series plus B-tier and qualifier series
(data/matches_lower.json). The official plane stays S/A only: published
picks, the prediction ledger, rankings and stats never read these files
(checks/context_wall.py, ADR-001 amendment 1). The page shows no pick for a
simulation, only odds, and a pair with a real upcoming match shows that
match's official call instead.

HISTORY: backtest.History with all_tier on and lower_w = SIM_LOWER_W: a
lower-tier series moves Elo at that weight (the best variant of the
2026-10-13 / 2026-10-22 re-tests) and counts as games (form, maps, h2h,
volatility) and veto evidence; the map pool stays the S/A one. Everything
dated before the site's day (the bundle's as_of).

TEAMS: every team in the site's matchup grid (DATA.teams[t].cmp), plus any
team with at least SIM_MIN_SERIES series (all tiers) in the last SIM_DAYS.

  OUT_DIR/sim/index.json         {v, asof, w, teams: [{n, s, elo, site, f}]}
                                 f = last five series of every tier, newest
                                 first: [date, opponent, won 0|1, score, tier]
  OUT_DIR/sim/teams/<slug>.json  {v, n, p: {opponent: pred}}: the team as
                                 team A against every other team (the page's
                                 pair format, publish.compact under the
                                 calibration version in force, plus fx and
                                 both teams' 90-day map records in mr)

Team files no longer in the index are removed. Work is split across CPU
cores (fork). --check builds the files for SIM_CHECK_TEAMS teams only (the
CI and pre-push smoke run; the full set is built by the Vercel build).

USAGE (repo root):  python viewer/sim_build.py OUT_DIR [--check]
Stdlib only.
"""
import json
import multiprocessing
import os
import sys
from collections import Counter
from datetime import date, timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402,F401  (puts every code folder on sys.path)

import backtest as bt  # noqa: E402
import build_viewer as bv  # noqa: E402
import publish as PUB  # noqa: E402  (the publish-time call: compact, evidence, veto codes)
import calibration as CAL  # noqa: E402  (the raw -> published map, ADR-L5)
import events as E  # noqa: E402
import predictor as pr  # noqa: E402

SIM_LOWER_W = 0.25
SIM_DAYS = 180
SIM_MIN_SERIES = 20
SIM_CHECK_TEAMS = 3
BUNDLE = os.path.join(paths.ROOT, "viewer", "data-bundle.json")

_H = None          # the simulator's history, built once before the workers fork
_ASOF = None
_TEAMS = []
_CAL = CAL.IDENTITY   # the calibration version in force, as the page's own calls use it


def history(as_of):
    h = bt.History()
    h.lower_w, h.lower_mode, h.all_tier = SIM_LOWER_W, "elo", True   # every series moves both sides
    return bt.Replay(bt.load_matches(), bt.read_lower(), history=h).until(as_of)


def team_list(site_teams, top, lower, as_of):
    """Site matchup teams plus the regulars of every tier: [(name, on_site)]."""
    since = (as_of - timedelta(days=SIM_DAYS)).isoformat()
    n = Counter(t for m in top + lower if since <= m["date"] < as_of.isoformat()
                for t in (m["team_a"], m["team_b"]))
    site = {t for t, r in site_teams.items() if r.get("cmp")}
    extra = {t for t, k in n.items() if k >= SIM_MIN_SERIES}
    return sorted((t, t in site) for t in (site | extra) - PUB.NO_CALL_TEAMS)


def form(team, top, lower, as_of, k=5):
    rows = []
    for tier_of, ms in ((lambda m: "S/A", top), (lambda m: m.get("tier") or "", lower)):
        for m in ms:
            if team in (m["team_a"], m["team_b"]) and m["date"] < as_of.isoformat():
                sc = bt.actual_scoreline(m)
                if sc and m["team_a"] != team:
                    sc = "-".join(reversed(sc.split("-")))
                rows.append([m["date"], m["team_b"] if m["team_a"] == team else m["team_a"],
                             int(m["winner"] == team), sc or "", tier_of(m)])
    return sorted(rows, key=lambda r: r[0], reverse=True)[:k]


def pair(a, b):
    inp, _ = _H.features({"team_a": a, "team_b": b, "date": _ASOF.isoformat(), "event_title": None})
    out = PUB.compact(pr.predict_match(inp), 3, _CAL)
    out["fx"] = PUB.evidence(_H, inp, _ASOF)
    out["mr"] = {a: inp["maps_raw_a"], b: inp["maps_raw_b"]}
    out["dy"] = _ASOF.isoformat()
    out.update(PUB.map_evidence(inp))
    out["mb"] = "All-tier official maps"
    return out


def team_file(a):
    preds = {b: pair(a, b) for b, _ in _TEAMS if b != a}
    return a, {"v": 1, "n": a, "p": bv.round_floats(preds, bv.PAGE_DECIMALS)}


def build(out_dir, check=False):
    global _H, _ASOF, _TEAMS, _CAL
    bundle = bv.load_bundle(BUNDLE)
    bv.CH.apply_in_force()   # the champion's config, as the page's own calls (ADR-L6)
    _CAL = CAL.in_force()
    _ASOF = date.fromisoformat(bundle["data"]["as_of"])
    # veto steps name maps by their index in the page's DATA.vmaps: the same list, in the same order
    PUB.VMAPS[:] = bundle["data"]["vmaps"]
    top, lower = bt.load_matches(), bt.read_lower()
    _H = history(_ASOF)
    _TEAMS = [(t, s) for t, s in team_list(bundle["data"]["teams"], top, lower, _ASOF) if _H.games.get(t)]
    todo = [t for t, _ in _TEAMS][:SIM_CHECK_TEAMS] if check else [t for t, _ in _TEAMS]
    d = os.path.join(out_dir, "sim", "teams")
    os.makedirs(d, exist_ok=True)
    # workers inherit the module's state by fork; where there is no fork (Windows, the pre-push hook
    # there) the teams are built one after the other
    if "fork" in multiprocessing.get_all_start_methods():
        with multiprocessing.get_context("fork").Pool(max(1, min(len(todo), os.cpu_count() or 1))) as pool:
            files = dict(pool.imap_unordered(team_file, todo, chunksize=1))
    else:
        files = dict(map(team_file, todo))
    known = set(bundle["data"]["vmaps"])
    for f in files.values():
        for p in f["p"].values():
            if set(p["vm"]) - known:
                raise SystemExit(f"sim_build: a veto map is not in the page's DATA.vmaps: {sorted(set(p['vm']) - known)}")
    slugs = {}
    for t, f in files.items():
        slugs[t] = E.slug(t)
        with open(os.path.join(d, slugs[t] + ".json"), "w", encoding="utf-8") as fh:
            json.dump(f, fh, separators=(",", ":"), sort_keys=True, ensure_ascii=False)
    if not check:
        keep = {s + ".json" for s in slugs.values()}
        for name in os.listdir(d):
            if name.endswith(".json") and name not in keep:
                os.remove(os.path.join(d, name))
    index = {"v": 1, "asof": _ASOF.isoformat(), "w": SIM_LOWER_W,
             "teams": [{"n": t, "s": E.slug(t), "elo": round(_H.elo[t]), "site": s, "f": form(t, top, lower, _ASOF)}
                       for t, s in _TEAMS]}
    with open(os.path.join(out_dir, "sim", "index.json"), "w", encoding="utf-8") as fh:
        json.dump(index, fh, separators=(",", ":"), sort_keys=True, ensure_ascii=False)
    pairs = sum(len(f["p"]) for f in files.values())
    if check and any(len(f["p"]) != len(_TEAMS) - 1 for f in files.values()):
        raise SystemExit("sim_build: a team file is missing pairs")
    return len(_TEAMS), len(files), pairs


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    args = [a for a in argv if not a.startswith("--")]
    if len(args) != 1:
        raise SystemExit(__doc__.strip().splitlines()[-2])
    n, files, pairs = build(args[0], check="--check" in argv)
    print(f"simulator: {n} teams, {files} team files, {pairs} matchups (all tiers, lower weight {SIM_LOWER_W})"
          + (" [check]" if "--check" in argv else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
