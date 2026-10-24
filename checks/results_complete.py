#!/usr/bin/env python3
"""
results_complete.py -- every finished match on a tracked tournament page is in the
rated data. Two parsers read each S/A tournament page: events.py (what the site shows
as played, scores and maps) and collectors/collect_liquipedia.py (data/matches.json:
Elo, map records, the veto, recent results). When they disagree a played match silently
drops out of the team numbers, so this compares them for every event that is running or
ended within WINDOW_DAYS, whatever the tournament:

  missing      a decided match (a winner, not a walkover) the event page shows as
               finished has no series in data/matches.json (same two teams, within a
               day of its date, from that event's page or one of its stage pages)
  short_maps   the series is there but holds fewer played maps than the page shows

Writes data/results_coverage.json ({checked, window_days, events, finished, missing,
short_maps}) and exits 1 when anything is missing, so the refresh workflows fail
loudly and open an issue naming the matches. Display data is never changed here.

USAGE (repo root):  python checks/results_complete.py [--today YYYY-MM-DD]
Stdlib only.
"""
import json
import os
import sys
from datetime import date, timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402  (puts every code folder on sys.path)

import backtest as bt  # noqa: E402
import events as E  # noqa: E402

WINDOW_DAYS = 14      # events running or ended this recently are checked
OUT = os.path.join(paths.DATA, "results_coverage.json")


def _d(s):
    return date.fromisoformat(s)


def played_maps(m):
    """Maps the event page shows as played (a score or a winner)."""
    return [x for x in (m.get("maps") or []) if x.get("s1") is not None or x.get("w")]


def check(events, series, today, window=WINDOW_DAYS):
    """-> report dict. events: events.discover(); series: backtest.load_matches()."""
    lo = today - timedelta(days=window)
    by_pair = {}
    for s in series:
        by_pair.setdefault(frozenset((s["team_a"], s["team_b"])), []).append(s)
    rep = {"checked": today.isoformat(), "window_days": window, "events": [], "finished": 0,
           "missing": [], "short_maps": []}
    for e in events:
        if (e.get("tl") or e.get("tier")) not in ("S", "A") or not e.get("start") or not e.get("end"):
            continue
        if _d(e["start"]) > today or _d(e["end"]) < lo:
            continue
        rep["events"].append(e["title"])
        for m in e["matches"]:
            if not (m.get("finished") and m.get("t1") and m.get("t2") and m.get("day")) or m.get("w1") == m.get("w2"):
                continue
            if _d(m["day"]) > today:
                continue
            maps, bo = played_maps(m), m.get("bo") or 3
            if not maps and max(m["w1"], m["w2"]) < bo // 2 + 1:
                continue        # a walkover or forfeit: the collector skips those on purpose
            rep["finished"] += 1
            day = _d(m["day"])
            cands = [s for s in by_pair.get(frozenset((m["t1"], m["t2"])), [])
                     if abs((_d(s["date"]) - day).days) <= 1
                     and (s.get("event_page") or "").split("/")[:len(e["title"].split("/"))] == e["title"].split("/")]
            row = {"event": e["name"], "page": e["title"], "match": m.get("id"), "day": m["day"],
                   "teams": [m["t1"], m["t2"]], "score": f'{m["w1"]}-{m["w2"]}', "maps": len(maps)}
            if not cands:
                rep["missing"].append(row)
            elif max(len(s.get("maps") or []) for s in cands) < len(maps):
                rep["short_maps"].append(row | {"series_maps": max(len(s.get("maps") or []) for s in cands)})
    return rep


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    today = _d(argv[argv.index("--today") + 1]) if "--today" in argv else date.today()
    rep = check(E.discover(), bt.load_matches(), today)
    with open(OUT, "w", encoding="utf-8", newline="\n") as f:
        json.dump(rep, f, indent=1)
        f.write("\n")
    gha = bool(os.environ.get("GITHUB_ACTIONS"))
    print(f"results complete: {rep['finished']} finished match(es) in {len(rep['events'])} event(s) checked; "
          f"{len(rep['missing'])} missing, {len(rep['short_maps'])} with maps missing")
    for r in rep["missing"]:
        print(("::error title=Played match missing from the data::" if gha else "  MISSING ")
              + f"{r['event']} {r['day']}: {r['teams'][0]} vs {r['teams'][1]} {r['score']} is finished on {r['page']} "
                f"but not in data/matches.json (no Elo, map records or recent results for it)")
    for r in rep["short_maps"]:
        print(("::warning title=Maps missing from a played match::" if gha else "  SHORT ")
              + f"{r['event']} {r['day']}: {r['teams'][0]} vs {r['teams'][1]}: the page shows {r['maps']} map(s), "
                f"the data holds {r['series_maps']}")
    return 1 if rep["missing"] else 0


if __name__ == "__main__":
    sys.exit(main())
