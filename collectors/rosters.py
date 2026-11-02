#!/usr/bin/env python3
"""
Roster events (stand-ins, missing IGL) per team per tournament, from the
"Stand-ins" table on each Liquipedia team page.

Each {{Stand-in}} row names the stand-in player, the player they replaced
(`for`), whether the stand-in was for a coach (`role=Coach`, ignored here),
and the tournament(s) where it happened. A row becomes a roster event for
every listed tournament page. `missing_igl` is set when the replaced player
is marked `igl=y` anywhere in that team's squad history (active, inactive or
former entries), i.e. the stand-in covered the in-game leader.

Output: data/roster_events.json
    {"<team>": {"<tournament page title>": {"standin": true, "missing_igl": bool,
                                           "players": [[standin, replaced], ...]}}}
An entry with "manual": true was confirmed by hand (pipeline/roster_edit.py) and
is carried over from the live file into every file this writes
(roster_watch.keep_manual).

Limits (also in data/SOURCES.md):
  * a stand-in is applied to every match the team played at that tournament,
    even if they only covered some of them;
  * stand-ins that Liquipedia editors never recorded are missed;
  * the IGL check uses squad-history igl flags, which mark the player's role
    on that team, not necessarily on the exact date.

USAGE (from D:/Face-Off):  python collectors/rosters.py [--offline]
"""

import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402  (puts every code folder on sys.path)
DATA = paths.DATA

import collect_liquipedia as C  # noqa: E402
import lpfetch  # noqa: E402

OFFLINE = "--offline" in sys.argv
# --candidate: write data/roster_events.candidate.json instead of the live file.
# Roster changes are SUPERVISED: the candidate is diffed against the live file
# by pipeline/roster_watch.py, and a human promotes it only after review.
# Auto-applying roster changes corrupts everything downstream, so the daily
# refresh never writes the live file directly.
CANDIDATE = "--candidate" in sys.argv


def out_name():
    return "roster_events.candidate.json" if CANDIDATE else "roster_events.json"
LINK = re.compile(r"\[\[([^|\]]+)(?:\|[^\]]*)?\]\]")
# What a tournament cell may carry besides its tournament links: a citation
# (<ref>...[[HLTV]]...</ref>, <ref name=x/>, {{cite web|publisher=[[HLTV]]}}) or a
# comment. Their links name the source, not an event: read as tournaments they made
# entries such as "Astralis @ HLTV" (issue #24), so they are cut before the links are read.
REF = re.compile(r"<ref\b[^>]*/>|<ref\b[^>]*>.*?</ref\s*>|<!--.*?-->", re.S | re.I)
CITE = re.compile(r"\{\{\s*cite\b", re.I)


def _cut_cites(cell):
    """`cell` without its {{cite ...}} templates (brace-balanced)."""
    while True:
        m = CITE.search(cell)
        if not m:
            return cell
        j, depth = m.start(), 0
        while j < len(cell):
            if cell.startswith("{{", j):
                depth, j = depth + 1, j + 2
            elif cell.startswith("}}", j):
                depth, j = depth - 1, j + 2
                if depth == 0:
                    break
            else:
                j += 1
        cell = cell[:m.start()] + cell[j:]


def tournament_links(cell):
    """Tournament page titles linked in a stand-in row's `tournament` cell, without
    the links inside its citations and comments."""
    cell = _cut_cites(REF.sub("", cell or ""))
    return [t.strip().replace("_", " ") for t in LINK.findall(cell)
            if not t.strip().startswith(("File:", "Category:"))]


def team_pages(teams):
    texts = {}
    for i in range(0, len(teams), 8):
        texts.update({k: v for k, v in lpfetch.wikitext(teams[i:i + 8], offline=OFFLINE).items() if v})
    return texts


def igl_ids(txt):
    out = set()
    for _, body in C.find_templates(txt, "Person"):
        _, nm = C.split_params(body)
        if nm.get("igl", "").strip().lower() in ("y", "yes", "true") and nm.get("id"):
            out.add(nm["id"].strip().lower())
    ib = re.search(r"\|\s*igl\s*=([^\n]*)", txt)
    if ib:
        for pid in LINK.findall(ib.group(1)):
            out.add(pid.strip().lower())
    return out


def standin_rows(txt):
    rows = []
    for _, body in C.find_templates(txt, "Stand-in"):
        _, nm = C.split_params(body)
        if nm.get("role", "").strip().lower() == "coach":
            continue
        sid, rep = nm.get("id", "").strip(), nm.get("for", "").strip()
        # links are written both "ESL/Pro_League/Season_24" and "ESL/Pro League/Season 24"
        tours = tournament_links(nm.get("tournament", ""))
        if sid and tours:
            rows.append((sid, rep, tours))
    return rows


def build(teams):
    texts = team_pages(teams)
    out = {}
    for team, txt in texts.items():
        igls = igl_ids(txt)
        for sid, rep, tours in standin_rows(txt):
            for tour in tours:
                ev = out.setdefault(team, {}).setdefault(tour, {"standin": True, "missing_igl": False, "players": []})
                ev["players"].append([sid, rep])
                if rep and rep.lower() in igls:
                    ev["missing_igl"] = True
    return out, texts


def main():
    ms = json.load(open(os.path.join(DATA, "matches.json"), encoding="utf-8"))
    teams = sorted({m["team_a"] for m in ms} | {m["team_b"] for m in ms})
    out, texts = build(teams)
    # hand-confirmed entries (pipeline/roster_edit.py, "manual": true) are kept, so a
    # promoted candidate never drops a stand-in the page does not list
    live_path = os.path.join(DATA, "roster_events.json")
    if os.path.exists(live_path):
        import roster_watch
        with open(live_path, encoding="utf-8") as f:
            out = roster_watch.keep_manual(json.load(f), out)
    with open(os.path.join(DATA, out_name()), "w", encoding="utf-8") as f:
        json.dump(out, f, indent=1, ensure_ascii=False, sort_keys=True)
    n_rows = sum(len(v) for v in out.values())
    n_igl = sum(1 for v in out.values() for e in v.values() if e["missing_igl"])
    print(f"team pages {len(texts)}/{len(teams)}; teams with stand-ins {len(out)}; "
          f"team-tournament stand-in events {n_rows} ({n_igl} covering the IGL); wrote {out_name()}")


if __name__ == "__main__":
    main()
