#!/usr/bin/env python3
"""
context_export.py -- the context data the site reads: every team in our data
(rated or unrated), as static JSON (docs/architecture/context-site-contract.md).

  OUT_DIR/ctx/index.json         context/team_index.build(api, rated, as_of):
                                 every team, its rating state, Elo, rank, slug
  OUT_DIR/ctx/teams/<slug>.json  one per index row:
    {v, n, s, asof, st, elo, rk,            (st/elo/rk copied from the index row)
     results: [{d, o, w, sc, ev, pg, t, p, env, m: [[map, 0|1], ...]}],
                                            every series of both planes, newest first
     maps: {map: {rated, all, lan, online, unknown: [played, won]}},   last 365 days
     cov: {"90": coverage, "365": coverage}, roster: roster_together,
     profile: team_context_profile}

Show everything, use nothing: this reads the rated plane (backtest.load_matches)
and the context plane (context_api) and writes display data only; nothing in
model/ or evaluation/ reads it (checks/context_wall.py).

POINT-IN-TIME: every number is as of D (results dated < D). D is the site's
day unless --asof YYYY-MM-DD: the newest date in data/matches.json + 1 day,
the rule viewer/build_viewer.py uses for its as_of (so Elo and rank match the
site's). Output is deterministic (sorted keys, compact) and team
files no longer in the index are removed.

IN STEP WITH THE SITE: at the site's day the files are checked against
viewer/data-bundle.json (team_index.self_check): Elo, rank, series count and
the newest result of every team on the site. A mismatch fails the run (exit 1),
so a build never ships team pages that disagree with the rest of the site.

USAGE (from D:/Face-Off):  python context/context_export.py OUT_DIR [--asof YYYY-MM-DD]
"""
import json
import os
import sys
import time
from datetime import date, timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402,F401

VERSION = 1
MAP_WINDOW = 365
COV_WINDOWS = (90, 365)


def _dump(x):
    return json.dumps(x, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def team_file(api, row, as_of):
    """The per-team document for one index row."""
    t = row["n"]
    res = [{"d": r["date"], "o": r["opponent"], "w": int(r["won"]), "sc": r["score"],
            "ev": r["event"], "pg": r["event_page"], "t": r["tier"], "p": r["plane"],
            "env": r["environment"], "m": [[mp, int(w)] for mp, w in r["maps"]]}
           for r in api.results(t, as_of)]
    return {"v": VERSION, "n": t, "s": row["s"], "asof": as_of,
            "st": row.get("st"), "elo": row.get("elo"), "rk": row.get("rk"),
            "results": res, "maps": api.map_table(t, MAP_WINDOW, as_of),
            "cov": {str(w): api.coverage(t, w, as_of) for w in COV_WINDOWS},
            "roster": api.roster_together(t, as_of),
            "profile": api.team_context_profile(t, as_of)}


def _write(path, text):
    """Write when the content differs (atomic). -> bytes."""
    data = text.encode("utf-8")
    try:
        with open(path, "rb") as f:
            if f.read() == data:
                return len(data)
    except OSError:
        pass
    tmp = path + ".tmp"
    with open(tmp, "wb") as f:
        f.write(data)
    os.replace(tmp, path)
    return len(data)


def site_day(rated):
    """viewer/build_viewer.py's as_of: the newest rated date + 1 day (ISO)."""
    return (max(date.fromisoformat(m["date"][:10]) for m in rated) + timedelta(days=1)).isoformat()


def export(out_dir, as_of=None):
    """Write the index and the team files (as_of None: the site's day).
    -> (as_of, teams, total bytes, (largest file, bytes), removed)"""
    import backtest as bt
    import context_api as CA
    import team_index as TI
    api = CA.load()
    rated = bt.load_matches()
    as_of = as_of or site_day(rated)
    index = TI.build(api, rated, date.fromisoformat(as_of))
    tdir = os.path.join(out_dir, "ctx", "teams")
    os.makedirs(tdir, exist_ok=True)
    total = _write(os.path.join(out_dir, "ctx", "index.json"), _dump(index))
    largest, keep, newest = ("", 0), set(), {}
    for row in index["teams"]:
        s = row.get("s") or ""
        if not s or s != os.path.basename(s) or s.startswith("."):
            print(f"WARNING team {row.get('n')!r} has no usable slug ({s!r}); skipped", file=sys.stderr)
            continue
        fn = s + ".json"
        keep.add(fn)
        doc = team_file(api, row, as_of)
        newest[row["n"]] = max((r["d"] for r in doc["results"] if r["p"] == "rated"), default=None)
        n = _write(os.path.join(tdir, fn), _dump(doc))
        total += n
        if n > largest[1]:
            largest = (fn, n)
    removed = 0
    for fn in sorted(os.listdir(tdir)):
        if fn not in keep and (fn.endswith(".json") or fn.endswith(".json.tmp")):
            os.remove(os.path.join(tdir, fn))
            removed += 1
    # the site's own numbers (the bundle built from the same data) must match the files the
    # team pages read: Elo, rank, series count and the newest result
    bad = TI.self_check(index, newest=newest) if as_of == site_day(rated) else []
    return as_of, len(keep), total, largest, removed, bad


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    as_of = None
    if "--asof" in argv:
        i = argv.index("--asof")
        as_of = date.fromisoformat(argv[i + 1]).isoformat()
        del argv[i:i + 2]
    if len(argv) != 1:
        print(__doc__.strip().splitlines()[-1].strip(), file=sys.stderr)
        return 2
    t0 = time.time()
    as_of, n, total, (big, big_n), removed, bad = export(argv[0], as_of)
    print(f"context export {as_of}: {n} team files + index -> {os.path.join(argv[0], 'ctx')}; "
          f"{total / 1024:.0f} KB total, largest {big} ({big_n / 1024:.1f} KB); "
          f"{removed} stale removed; {time.time() - t0:.1f} s")
    if bad:
        for b in bad[:30]:
            print(f"::error::team data out of step with the site: {b}", file=sys.stderr)
        print(f"context export: FAIL, {len(bad)} team(s) disagree with viewer/data-bundle.json", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
