#!/usr/bin/env python3
"""
roster_edit.py -- add, change or remove one hand-confirmed stand-in entry in
data/roster_events.json: a team's stand-in at one tournament page, for when the
page does not list it (yet) and the roster-review flow cannot propose it.

The entry has the shape rosters.py writes plus "manual": true (hand-confirmed):
collectors/rosters.py and pipeline/roster_watch.py keep such an entry when they
build and diff the candidate, so promoting the candidate never deletes it and the
review issue never lists it as removed. backtest.roster_flags (the model's
stand-in / missing-IGL multipliers) and roster_flags.py (the note on the match
card) read it like any other (they ignore the marker). An entry written before the
marker existed (2026-11-02) gets it when this is run again with the same values. Run by the "Roster edit" workflow
(.github/workflows/roster-edit.yml), which pulls from Neon, runs this and pushes
the file back; locally: `db/datasync.py pull`, this, `db/datasync.py push`.

USAGE (repo root):
  python pipeline/roster_edit.py --team "Team Vitality" --page "PGL/2026/Belgrade" \\
      --standin jL --replaced apEX [--missing-igl]
  python pipeline/roster_edit.py --team "Team Vitality" --page "PGL/2026/Belgrade" --remove
Exit 1 when the team is unknown to the roster file and to the results, or the entry is malformed.
"""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402

PATH = os.path.join(paths.DATA, "roster_events.json")


def edit(doc, team, page, standin=None, replaced="", missing_igl=False, remove=False):
    """-> (new document, one-line description of the change). Raises ValueError."""
    doc = json.loads(json.dumps(doc))
    if remove:
        if page not in doc.get(team, {}):
            raise ValueError(f"{team} has no entry for {page}")
        del doc[team][page]
        return doc, f"removed {team} @ {page}"
    if not standin:
        raise ValueError("--standin is required unless --remove")
    old = doc.setdefault(team, {}).get(page)
    rows = [r for r in (old or {}).get("players", []) if r and r[0] != standin]
    rows.append([standin, replaced or ""])
    doc[team][page] = {"standin": True, "missing_igl": bool(missing_igl or (old or {}).get("missing_igl")),
                       "players": rows, "manual": True}
    return doc, (f"{'updated' if old else 'added'} {team} @ {page}: {standin} for {replaced or '?'}"
                 f"{', missing IGL' if doc[team][page]['missing_igl'] else ''}")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.strip().splitlines()[0])
    ap.add_argument("--team", required=True)
    ap.add_argument("--page", required=True, help="the Liquipedia tournament page, e.g. PGL/2026/Belgrade")
    ap.add_argument("--standin")
    ap.add_argument("--replaced", default="")
    ap.add_argument("--missing-igl", action="store_true", help="the replaced player is the in-game leader")
    ap.add_argument("--remove", action="store_true")
    a = ap.parse_args(argv)
    with open(PATH, encoding="utf-8") as f:
        doc = json.load(f)
    if a.team not in doc and not a.remove:
        import backtest as bt
        if a.team not in {t for m in bt.load_matches() for t in (m["team_a"], m["team_b"])}:
            print(f"::error::unknown team {a.team!r} (not in the roster file or the results)", file=sys.stderr)
            return 1
    try:
        new, what = edit(doc, a.team, a.page.strip(), a.standin and a.standin.strip(), a.replaced.strip(),
                         a.missing_igl, a.remove)
    except ValueError as e:
        print(f"::error::{e}", file=sys.stderr)
        return 1
    with open(PATH, "w", encoding="utf-8", newline="\n") as f:
        json.dump(new, f, indent=1, sort_keys=True, ensure_ascii=False)
        f.write("\n")
    print(f"roster_events.json: {what}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
