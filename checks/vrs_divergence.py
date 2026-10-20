#!/usr/bin/env python3
"""
vrs_divergence.py -- the "never again" guardrail: flag, loudly, where our Elo
and Valve's Regional Standings (VRS) disagree badly enough that a published
call may rest on a stale rating (docs/fix-elo-decay.md).

Point in time: the VRS table used is the newest snapshot PUBLISHED on or before
the bundle's as_of day (vrs_ref.snapshot_for(as_of + 1 day)), never a later one.
Ranks are compared inside our active pool (the teams the site ranks): VRS is
re-ranked among exactly those teams first.

THE THREE FLAGS (thresholds and the evidence behind them: docs/fix-elo-decay.md)
  rank     an active team whose Elo rank and VRS pool rank differ by
           >= RANK_GAP places, when either rank is inside the top RANK_TOP.
  stale    a team whose Elo has not moved for >= STALE_DAYS while its VRS
           points moved >= STALE_VRS_POINTS between the snapshot in force when
           its Elo last moved and the current one.
  matchup  a scheduled match with a model call whose favourite sits
           >= MATCHUP_PLACES below the underdog in the VRS pool ranking.
Regression case: 2026-10-20, The MongolZ (Elo #13, model 71.43%) vs BIG; on the
2026-10-05 VRS table BIG are 24 world places / 164 points ahead -> a matchup
flag (tests/test_vrs_divergence.py).

LOUD: every flag is a GitHub Actions ::warning:: annotation (in Actions) and a
table in the run summary ($GITHUB_STEP_SUMMARY); --json writes the report.
Exit code 0 (monitoring, not a gate) unless --strict and a matchup flag fired.

USAGE (repo root):
  python checks/vrs_divergence.py [--bundle viewer/data-bundle.json] [--json PATH] [--strict]
"""
import argparse
import json
import os
import sys
from datetime import date, timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402

import vrs_ref  # noqa: E402

BUNDLE = os.path.join(paths.VIEWER, "data-bundle.json")
# Evidence: data/elo_decay_report.json (divergence_evidence), 1,367 eval series with a VRS table.
# matchup: where the Elo favourite sat >= 5 places below the underdog in the VRS pool ranking
#          (n=106) it won 44% while the engine said 58%; at 0-4 places it won 57% (engine 60%).
MATCHUP_PLACES = 5
# rank: |Elo rank - VRS pool rank| quantiles 50/90/95/99% = 3/9/13/19 places; 15 is ~the 97th.
RANK_GAP = 15
RANK_TOP = 30
# stale: 45 days = about one and a half of Valve's monthly tables; 150 points = a move of
# roughly 10 places in the middle of the table. On 2026-05-01 it flags BIG (Elo unchanged for
# 279 days while it went 35-25 in unrated lower-tier series; VRS 1176 -> 1526).
STALE_DAYS = 45
STALE_VRS_POINTS = 150


def rank_flags(elo_rank, vrs_pool):
    out = []
    for t, er in sorted(elo_rank.items(), key=lambda kv: kv[1]):
        vr = vrs_pool.get(t)
        if vr is not None and abs(er - vr) >= RANK_GAP and min(er, vr) <= RANK_TOP:
            out.append({"team": t, "elo_rank": er, "vrs_pool_rank": vr, "gap": vr - er})
    return out


def stale_flags(last_move, day, snaps):
    """last_move: {team: date its Elo last changed}. Compares the team's VRS
    points in the snapshot in force on that date with the current one."""
    out, now = [], vrs_ref.snapshot_for(day, snaps)
    if not now:
        return out
    for t, d in sorted(last_move.items()):
        idle = (day - d).days - 1
        if idle < STALE_DAYS:
            continue
        then = vrs_ref.snapshot_for(d + timedelta(days=1), snaps)
        p0, p1 = vrs_ref.points(then, t), vrs_ref.points(now, t)
        if p0 is not None and p1 is not None and abs(p1 - p0) >= STALE_VRS_POINTS:
            out.append({"team": t, "elo_unchanged_days": idle, "vrs_points_then": p0, "vrs_points_now": p1,
                        "vrs_snapshots": [then["as_of"], now["as_of"]]})
    return out


def matchup_flags(matchups, vrs_pool, vrs_table):
    """matchups: [(team_a, team_b, p_a, label)]."""
    out = []
    for a, b, p, lab in matchups:
        fav, dog, pf = (a, b, p) if p >= 0.5 else (b, a, 1 - p)
        rf, rd = vrs_pool.get(fav), vrs_pool.get(dog)
        if rf is None or rd is None or rf - rd < MATCHUP_PLACES:
            continue
        wf, wd = vrs_table.get(fav), vrs_table.get(dog)
        out.append({"match": lab, "favourite": fav, "model_p": round(pf, 4), "underdog": dog,
                    "vrs_pool_rank": [rf, rd], "vrs_world": [wf[0] if wf else None, wd[0] if wd else None],
                    "vrs_points": [wf[1] if wf else None, wd[1] if wd else None]})
    return out


def check(day, elo_rank, last_move, matchups, snaps=None):
    """The whole check for the state as of `day` (a date: the first day the
    calls are for). elo_rank: {team: Elo rank in the active pool}."""
    snaps = vrs_ref.snapshots() if snaps is None else snaps
    snap = vrs_ref.snapshot_for(day, snaps)
    if not snap:
        return {"day": day.isoformat(), "snapshot": None, "rank": [], "stale": [], "matchup": []}
    pool = vrs_ref.pool_ranks(snap, elo_rank)
    return {"day": day.isoformat(), "snapshot": snap["as_of"], "published": snap["published"],
            "pool_size": len(pool), "rank": rank_flags(elo_rank, pool),
            "stale": stale_flags(last_move, day, snaps),
            "matchup": matchup_flags(matchups, pool, vrs_ref.table(snap))}


def from_bundle(bundle):
    """(day, elo_rank, last_move, matchups) from the site bundle."""
    d = bundle["data"]
    day = date.fromisoformat(d["as_of"]) + timedelta(days=1)
    teams = d["teams"]
    elo_rank = {t: v["rank"] for t, v in teams.items() if v.get("rank")}
    last_move = {}
    for t in elo_rank:
        tr = teams[t].get("trace") or []
        moved = [x for i, x in enumerate(tr) if i == 0 or x[1] != tr[i - 1][1]]
        if moved:
            last_move[t] = date.fromisoformat(moved[-1][0])
    matchups = []
    for e in d["events"]:
        for m in e["matches"]:
            if not m.get("finished") and m.get("pred") and m.get("t1") and m.get("t2"):
                matchups.append((m["t1"], m["t2"], m["pred"]["p"], f"{m['t1']} vs {m['t2']} ({e['name']}, {m.get('day')})"))
    return day, elo_rank, last_move, matchups


def lines(rep):
    out = []
    for f in rep["matchup"]:
        out.append(f"matchup: {f['match']}: model favours {f['favourite']} at {f['model_p']:.1%}, but VRS ranks "
                   f"{f['underdog']} {f['vrs_pool_rank'][0] - f['vrs_pool_rank'][1]} places higher in our pool "
                   f"(world #{f['vrs_world'][1]} vs #{f['vrs_world'][0]}, {f['vrs_points'][1]} vs {f['vrs_points'][0]} pts)")
    for f in rep["rank"]:
        out.append(f"rank: {f['team']} is Elo #{f['elo_rank']} but VRS pool #{f['vrs_pool_rank']} ({f['gap']:+d})")
    for f in rep["stale"]:
        out.append(f"stale: {f['team']} Elo unchanged for {f['elo_unchanged_days']} days while VRS points moved "
                   f"{f['vrs_points_then']} -> {f['vrs_points_now']} ({' -> '.join(f['vrs_snapshots'])})")
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description="flag Elo vs VRS divergence")
    ap.add_argument("--bundle", default=BUNDLE)
    ap.add_argument("--json")
    ap.add_argument("--strict", action="store_true", help="exit 1 when a matchup flag fires")
    a = ap.parse_args(argv)
    with open(a.bundle, encoding="utf-8") as f:
        rep = check(*from_bundle(json.load(f)))
    msgs = lines(rep)
    gha = bool(os.environ.get("GITHUB_ACTIONS"))
    head = (f"VRS divergence ({rep['day']}, VRS table {rep.get('snapshot')} published {rep.get('published')}): "
            f"{len(rep['matchup'])} matchup, {len(rep['rank'])} rank, {len(rep['stale'])} stale")
    print(head)
    for m in msgs:
        print(("::warning title=VRS divergence::" if gha else "  WARNING ") + m)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
            f.write(f"### {head}\n\n" + "".join(f"- {m}\n" for m in msgs) + "\n")
    if a.json:
        with open(a.json, "w", encoding="utf-8", newline="\n") as f:
            json.dump(rep, f, indent=1)
    return 1 if a.strict and rep["matchup"] else 0


if __name__ == "__main__":
    sys.exit(main())
