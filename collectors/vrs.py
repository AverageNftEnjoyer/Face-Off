#!/usr/bin/env python3
"""
vrs.py -- Valve Regional Standings (VRS) as dated, point-in-time snapshots.

SOURCE. github.com/ValveSoftware/counter-strike_regional_standings (the same
repository collectors/lineups.py and collectors/valve_results.py read, through
collectors/valve_repo.py): every live/<year>/standings_global_<YYYY_MM_DD>.md
is one global table (standing, points, team name, roster) as of that date.
Valve publishes about once a month (the first Monday), weekly before 2025.

POINT IN TIME. A snapshot is usable for a match on day D only when it was
PUBLISHED before D, not merely dated before D: Valve sometimes commits a table
days after its as-of date (2025_01_16 landed on 2025-01-20, 2026_09_07 on
2026-09-08). Each snapshot therefore records `published`:
  * the history backfill (--from-clone) takes the date of the commit that
    first added the file (git log, UTC);
  * the daily refresh records the day it first sees a new file, which is never
    earlier than Valve's commit.
model/vrs_ref.py hands out only snapshots with published < D; using a later
table for a match is leakage (evaluation/leakage_check.py tests it).

WHAT IT IS FOR. A reference signal: the divergence check
(checks/vrs_divergence.py) and the VRS-anchor candidate in model/backtest.py
(off unless its ablation passes; docs/fixes/fix-elo-decay.md). It is never shown as
the site's ranking (the site ranks by its own Elo).

TEAM NAMES. Mapped to ours exactly like valve_results.py: the normalised name
index over matches.json / matches_lower.json and team_aliases.json, plus the
inferred names valve_results.json records. An organisation can hold several
rows (old and new rosters); the best-ranked row carries the team, the rest
keep only Valve's name. Rows that map to no team of ours are kept only inside
the top KEEP_TOP, so the file stays small.

USAGE (repo root):
  python collectors/vrs.py                      # incremental: new snapshots only
  python collectors/vrs.py --from-clone PATH    # rebuild from a local git clone
Output: data/vrs_snapshots.json
"""
import argparse
import json
import os
import re
import subprocess
import sys
from datetime import date, datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402

import lineups  # noqa: E402
import valve_repo  # noqa: E402
import valve_results as VR  # noqa: E402

OUT = os.path.join(paths.DATA, "vrs_snapshots.json")
KEEP_TOP = 60
FILE = re.compile(r"^live/\d{4}/standings_global_(\d{4})_(\d{2})_(\d{2})\.md$")
ROW = re.compile(r"^\|\s*(\d+)\s*\|\s*(-?\d+)\s*\|\s*([^|]*?)\s*\|\s*([^|]*?)\s*\|")


def as_of(path):
    m = FILE.match(path)
    return f"{m.group(1)}-{m.group(2)}-{m.group(3)}" if m else None


def parse_standings(txt):
    """One standings_global page -> [(standing, points, Valve team name, roster)]."""
    rows = []
    for line in txt.splitlines():
        r = ROW.match(line.strip())
        if r:
            rows.append((int(r.group(1)), int(r.group(2)), r.group(3).strip(), r.group(4).strip()))
    return rows


def name_mapper():
    """Valve display name -> our canonical name or None (never guessed)."""
    _, names, aliases = VR.load_names()
    index = VR.name_index(names, aliases)
    inferred = (VR.load() or {}).get("inferred_names") or {} if os.path.exists(VR.OUT) else {}

    def to_ours(valve_name):
        if valve_name in inferred:
            return inferred[valve_name]
        return index.get(lineups.norm(valve_name))
    return to_ours


def snapshot_record(day, published, rows, to_ours):
    """{as_of, published, rows: [[standing, points, valve name, ours or None]]}:
    the best-ranked row of each team of ours carries it; others keep only
    Valve's name and are dropped below KEEP_TOP."""
    seen, out = set(), []
    for st, pts, vname, _roster in sorted(rows):
        ours = to_ours(vname)
        if ours in seen:
            ours = None
        if ours:
            seen.add(ours)
        if ours or st <= KEEP_TOP:
            out.append([st, pts, vname, ours])
    return {"as_of": day, "published": published, "rows": out}


def load(path=OUT):
    if not os.path.exists(path):
        return None
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def write(snaps, path=OUT):
    snaps = sorted(snaps, key=lambda s: s["as_of"])
    doc = {"source": f"https://github.com/{valve_repo.REPO}", "row_fields": ["standing", "points", "valve_name", "team"],
           "note": "published = first commit of the file (backfill) or the day the refresh first saw it; "
                   "use a snapshot for day D only when published < D (model/vrs_ref.py)",
           "snapshots": snaps}
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.write("{\n" + ",\n".join(f" {json.dumps(k)}: {json.dumps(v, ensure_ascii=False)}"
                                   for k, v in doc.items() if k != "snapshots"))
        f.write(',\n "snapshots": [\n' + ",\n".join(
            "  " + json.dumps(s, ensure_ascii=False, separators=(",", ":")) for s in snaps) + "\n ]\n}\n")
    os.replace(tmp, path)


def from_clone(clone):
    """Every global table in a local clone, published = the UTC date of the
    commit that first added the file (needs the clone's history)."""
    log = subprocess.run(["git", "-C", clone, "log", "--format=@%cI", "--diff-filter=A", "--name-only", "--",
                          "live/*/standings_global_*.md"], capture_output=True, text=True, check=True).stdout
    added, when = {}, None
    for line in log.splitlines():
        if line.startswith("@"):
            when = datetime.fromisoformat(line[1:]).astimezone(timezone.utc).date().isoformat()
        elif line.strip():
            added[line.strip()] = when          # log is newest first: the last seen is the first add
    to_ours, snaps = name_mapper(), []
    for path, pub in sorted(added.items()):
        day = as_of(path)
        if not day or not os.path.exists(os.path.join(clone, path)):
            continue
        with open(os.path.join(clone, path), encoding="utf-8") as f:
            snaps.append(snapshot_record(day, max(pub, day), parse_standings(f.read()), to_ours))
    return snaps


def incremental(today=None):
    """Add the tables the file does not have yet, published = today."""
    today = today or date.today().isoformat()
    old = load() or {"snapshots": []}
    have = {s["as_of"] for s in old["snapshots"]}
    new = sorted(p for p in lineups.tree_paths() if FILE.match(p) and as_of(p) not in have)
    to_ours, snaps = name_mapper(), list(old["snapshots"])
    for p in new:
        txt = valve_repo._get(valve_repo.RAW_URL + p)
        snaps.append(snapshot_record(as_of(p), today, parse_standings(txt), to_ours))
    return snaps, len(new)


def main(argv=None):
    ap = argparse.ArgumentParser(description="VRS global standings as dated snapshots")
    ap.add_argument("--from-clone", help="rebuild from a local git clone of Valve's repository")
    ap.add_argument("--out", default=OUT)
    a = ap.parse_args(argv)
    if a.from_clone:
        snaps, added = from_clone(a.from_clone), None
    else:
        snaps, added = incremental()
        if not added:
            print("vrs: no new snapshot")
            return 0
    write(snaps, a.out)
    mapped = sum(1 for r in snaps[-1]["rows"] if r[3]) if snaps else 0
    print(f"vrs: {len(snaps)} snapshots ({'rebuilt' if added is None else f'{added} new'}), "
          f"newest {snaps[-1]['as_of'] if snaps else '-'} with {mapped} teams mapped")
    return 0


if __name__ == "__main__":
    sys.exit(main())
