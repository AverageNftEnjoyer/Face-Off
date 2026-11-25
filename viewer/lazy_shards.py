#!/usr/bin/env python3
"""
lazy_shards.py -- the page's lazy files: data a view reads only after the visitor
opens it, written beside the page under <folder>/<content hash>/ (CLAUDE.md,
"Build for scale"), each with its index in DATA.

Moved out of viewer/build_viewer.py (2026-11-16); build_viewer re-exports every
name below for one release.

  pairs/  matchup grids (pair_shards; DATA.pshard, Home's showcase_pairs stay inline)
  h2h/    head-to-head meetings per team (h2h_shards; DATA.h2hix)
  vd/     finished matches' veto chances per tournament (vd_shards; DATA.vdix)
  rt/     round tendencies per team (rt_shards; DATA.rtix)
  major/  the Major section (major_shards; DATA.major)
  plays/  the graded live calls by month (plays_file; DATA.playix, Neon read-only)

lazy_files writes one folder (content-hashed version, older versions removed,
LAZY_MAX per file). Changes how data is served, never a value. Stdlib only.
"""
import hashlib
import json
import os
import shutil
import sys
from collections import defaultdict

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402,F401  (puts every code folder on sys.path)

import major_data as MJ  # noqa: E402  (the Major section's stage files, docs/major/data-contract.md)
import notes_data as ND  # noqa: E402  (map_rows: the season's S/A maps with their calls)
import round_tendencies as RTD  # noqa: E402  (round tendencies vs the map odds, display only)

PAIR_DIR = "pairs"   # the matchup grids, one file per team 1, next to the page


SHOWCASE_N = 5          # Home's example matchups: a fixed count, so the page grows by nothing
SHOWCASE_POOL = 8       # drawn from the most-played teams among the top SHOWCASE_TOP
SHOWCASE_TOP = 12


def showcase_pairs(data):
    """Home's example matchups for when no match is coming up: the SHOWCASE_POOL teams with the
    most S/A series among the top SHOWCASE_TOP of the ranking, paired by how often they have met
    (then by rank): every pool team once first, then no team in more than two; better-ranked first. A rule, not names, so it
    follows the ranking. -> [[team 1, team 2], ...], at most SHOWCASE_N, each in DATA.pairs."""
    from itertools import combinations
    teams, h2h, grid = data["teams"], data.get("h2h") or {}, data["pairs"]
    top = [t for t, v in teams.items() if v.get("rank") and v["rank"] <= SHOWCASE_TOP]
    pool = sorted(top, key=lambda t: (-(teams[t].get("series") or 0), teams[t]["rank"]))[:SHOWCASE_POOL]
    met = lambda a, b: len(h2h.get(f"{a}|{b}") or h2h.get(f"{b}|{a}") or [])
    cand = sorted((tuple(sorted(p, key=lambda t: teams[t]["rank"])) for p in combinations(pool, 2)),
                  key=lambda p: (-met(*p), teams[p[0]]["rank"] + teams[p[1]]["rank"], p))
    out, used = [], defaultdict(int)
    for cap in (1, 2):      # first give every pool team a matchup, then fill the rest
        for a, b in cand:
            if len(out) == SHOWCASE_N:
                return out
            if [a, b] in out or used[a] >= cap or used[b] >= cap or f"{a}|{b}" not in grid:
                continue
            out.append([a, b])
            used[a] += 1
            used[b] += 1
    return out


def pair_shards(data, out_dir):
    """Move the matchup grids out of the page: DATA.pairs (every rated pair today) and
    DATA.epairs (each tournament's own grid) are written to
    pairs/<version>/<team slug>.json and pairs/<version>/e/<event slug>/<team slug>.json,
    each {team 2: call} for one team 1, and the page fetches the one file a view needs.

    The page keeps inline only the calls a list reads at first paint: a match with no
    stored call falls back to its pair's call (template mxPB -> matchupPred), so those
    entries stay in DATA.pairs / DATA.epairs, under the same keys. DATA.pshard tells the
    page which files exist. The version is a hash of the grids, so a cached file never
    pairs with a different page. Changes how the calls are served, never a value.
    -> {"version", "files", "bytes", "largest"}."""
    pairs, epairs, teams = data["pairs"], data["epairs"], data["teams"]
    slug = {t: v["slug"] for t, v in teams.items()}
    if len(set(slug.values())) != len(slug):
        raise SystemExit("two teams share a slug: their matchup files would collide")
    keep_p, keep_e = {}, defaultdict(dict)
    for e in data["events"]:
        for m in e["matches"]:
            a, b = m.get("t1"), m.get("t2")
            if m.get("pred") or not a or not b or a not in teams or b not in teams:
                continue
            k = f"{a}|{b}"
            if k in epairs.get(e["slug"], {}):
                keep_e[e["slug"]][k] = epairs[e["slug"]][k]
            elif k in pairs:
                keep_p[k] = pairs[k]
    # Home's example matchups open with no fetch: their calls stay inline too (SHOWCASE_N, fixed)
    data["showcase"] = showcase_pairs(data)
    for a, b in data["showcase"]:
        keep_p[f"{a}|{b}"] = pairs[f"{a}|{b}"]
    grids = {"": pairs} | {ev: g for ev, g in epairs.items()}
    ver = hashlib.sha1(json.dumps(grids, sort_keys=True, separators=(",", ":"),
                                  ensure_ascii=False).encode("utf-8")).hexdigest()[:12]
    root = os.path.join(out_dir, PAIR_DIR)
    os.makedirs(root, exist_ok=True)
    for old in os.listdir(root):
        if old != ver:
            shutil.rmtree(os.path.join(root, old), ignore_errors=True)
    index = {"v": ver, "p": [], "e": {}}
    files = total = largest = 0
    for ev, grid in grids.items():
        by = defaultdict(dict)
        for k, c in grid.items():
            a, b = k.split("|", 1)
            by[a][b] = c
        d = os.path.join(root, ver, *(("e", ev) if ev else ()))
        os.makedirs(d, exist_ok=True)
        for a in sorted(by):
            raw = json.dumps(by[a], separators=(",", ":"), ensure_ascii=False).encode("utf-8")
            with open(os.path.join(d, f"{slug[a]}.json"), "wb") as f:
                f.write(raw)
            files, total, largest = files + 1, total + len(raw), max(largest, len(raw))
        (index["e"].setdefault(ev, []) if ev else index["p"]).extend(sorted(by))
    data["pairs"], data["epairs"], data["pshard"] = keep_p, dict(keep_e), index
    return {"version": ver, "files": files, "bytes": total, "largest": largest}


H2H_DIR = "h2h"   # head-to-head meetings, one file per team, next to the page
VD_DIR = "vd"     # finished matches' pick / ban chances, one file per tournament, next to the page
LAZY_MAX = 500 * 1024   # no lazy file past this (CLAUDE.md, "Build for scale")


def lazy_files(out_dir, folder, files):
    """Write `files` ({file name: object}) to <folder>/<v>/<name>.json beside the page, <v> a hash
    of their content (a cached file never pairs with another page), and remove older versions.
    Fails the build when a file passes LAZY_MAX. -> {"version", "files", "bytes", "largest"}."""
    raw = {k: json.dumps(v, separators=(",", ":"), ensure_ascii=False).encode("utf-8") for k, v in files.items()}
    h = hashlib.sha1()
    for k in sorted(raw):
        h.update(k.encode("utf-8") + b"\0" + raw[k] + b"\0")
    ver = h.hexdigest()[:12]
    root = os.path.join(out_dir, folder)
    os.makedirs(os.path.join(root, ver), exist_ok=True)
    for old in os.listdir(root):
        if old != ver:
            shutil.rmtree(os.path.join(root, old), ignore_errors=True)
    for k, b in raw.items():
        if len(b) > LAZY_MAX:
            raise SystemExit(f"{folder}/{ver}/{k}.json is {len(b) // 1024} KB, over {LAZY_MAX // 1024} KB: shard it finer")
        with open(os.path.join(root, ver, f"{k}.json"), "wb") as f:
            f.write(b)
    sizes = [len(b) for b in raw.values()]
    return {"version": ver, "files": len(sizes), "bytes": sum(sizes), "largest": max(sizes, default=0)}


def h2h_shards(data, out_dir):
    """Move the head-to-head meetings (DATA.h2h, {"A|B" sorted: [meeting, newest first]}) out of
    the page: only the matchup's Head-to-head and Analytics tabs read them, after a click. Each
    team's file h2h/<v>/<team slug>.json is {opponent: meetings} for every pair it is in (a pair
    sits in both teams' files, so one file answers any pair of that team). DATA.h2hix = {"v",
    "t": [teams with a file]}; the page reads them through one accessor (template h2hOf).
    Growth: per pair that has met (grows with the square of the team count), capped at the last
    30 meetings each; a file holds one team's own pairs (opponents met x 30 rows x ~110 bytes),
    ~5-40 KB today. Run after pair_shards (showcase_pairs reads DATA.h2h). Changes how the
    meetings are served, never a value. -> lazy_files' stats."""
    h2h, teams = data.pop("h2h", None) or {}, data["teams"]
    by = defaultdict(dict)
    for k, rows in h2h.items():
        a, b = k.split("|", 1)
        by[a][b] = rows
        by[b][a] = rows
    if any(t not in teams for t in by):
        raise SystemExit("a head-to-head pair names a team without a page slug")
    st = lazy_files(out_dir, H2H_DIR, {teams[t]["slug"]: by[t] for t in sorted(by)})
    data["h2hix"] = {"v": st["version"], "t": sorted(by)}
    return st


def vd_shards(data, out_dir):
    """Move a finished match's pick / ban chances (its call's "vd", veto_dist.vd_encode) out of
    the page: only the matchup's Veto tab reads them (template vdFor), and a finished match shows
    that tab only after a click. One file per tournament, vd/<v>/<event slug>.json = {match id: vd};
    DATA.vdix = {"v", "e": [event slugs with a file]}; the page reads them through one accessor
    (template vdWait). Unfinished matches keep theirs inline (Home's court and the Matches list
    open on them). Growth: per finished match (~1 KB each), one file per finished tournament
    (~10-130 KB, the largest a 100-match Major); the index grows by one slug per tournament.
    Changes how the chances are served, never a value. -> lazy_files' stats."""
    files = {}
    for e in data["events"]:
        for m in e["matches"]:
            c = m.get("pred")
            if m.get("finished") and c and c.get("vd"):
                files.setdefault(e["slug"], {})[m["id"]] = c.pop("vd")
    st = lazy_files(out_dir, VD_DIR, files)
    data["vdix"] = {"v": st["version"], "e": sorted(files)}
    return st


MAJOR_DIR = "major"   # the Major section's event and stage files (major_data.py), next to the page


def major_shards(data, out_dir, aliases=None):
    """Move the Major section (data["major"], major_data.build) out of the page: the #major view reads it
    only after the visitor opens it. major/<v>/<event slug>.event.json and <event slug>.<stage key>.json
    (contract 3.1 / 3.2); DATA.major = {"v", "e": [{"s": event slug, "k": [[stage key, status]], "now",
    "a": Major-only display aliases (optional)}]} (contract 2), which the page builds every URL from.
    aliases: {event slug: {team: {"n", "lg", "c"}}} (major_data.display_aliases, the name / logo a team
    plays that Major under; display only, inline because every Major view and first #major paint reads it).
    Growth: per Major in the window (2-3), one event file and one per stage (4), each bounded by a stage's
    16 teams and 33 series (~15-25 KB before the simulation, which is fixed size); the index ~150 bytes an
    event plus ~100 bytes an aliased team. -> lazy_files' stats."""
    files, idx = MJ.files_and_index(data.pop("major", None) or {})
    for x in idx:
        if (aliases or {}).get(x["s"]):
            x["a"] = aliases[x["s"]]
    st = lazy_files(out_dir, MAJOR_DIR, files)
    data["major"] = {"v": st["version"], "e": idx}
    return st


RT_DIR = "rt"     # round tendencies (insights/round_tendencies.py), one file per team, next to the page


def rt_shards(data, out_dir):
    """Each team's round tendencies as of the site's day (insights/round_tendencies.py: how its S/A maps ran
    against what its map odds give; display only, never a model input) beside the page: only the team
    page's Maps panel and an upcoming match's read show them, after a click. rt/<v>/<team slug>.json =
    {"all", "maps", "lean", "flags", "s": sentences, "a": as of, "w": window days}; DATA.rtix = {"v", "t":
    [teams with a file], "c": the two curves the match line reads (round_tendencies.curve_payload, fixed
    41 + 41 numbers)}. Read from the season's S/A maps with each match's own pre-match call
    (notes_data.map_rows). Growth: per team (an all-maps summary + one row per map played, bounded by
    the map pool: ~1-2 KB a team); the index by one name per team with a map in the last year.
    -> lazy_files' stats."""
    rows = ND.map_rows(data["events"], data.get("vmaps"))
    base, tt = RTD.by_team(rows, data["as_of"], set(data["teams"]))
    files = {}
    for t, x in tt.items():
        files[data["teams"][t]["slug"]] = {"a": x["as_of"], "w": x["window_days"], "all": x["all"], "maps": x["maps"],
                                           "lean": x["lean"], "flags": x["flags"], "s": RTD.sentences(x)}
    st = lazy_files(out_dir, RT_DIR, files)
    data["rtix"] = {"v": st["version"], "t": sorted(tt), "c": RTD.curve_payload(base)}
    st["flagged"] = sum(1 for x in tt.values() if x["flags"])
    return st


PLAYS_DIR = "plays"   # the graded live calls for the Stats page's call log (ledger/plays_record.py), next to the page


def plays_file(data, out_dir):
    """The live engine's graded plays (edge_alerts graded by ledger/plays_record.py, read with the build's read-only
    DATABASE_URL) as lazy files plays/<v>/<YYYY>m<MM>.json (that month's plays, newest first, ~400 bytes a play),
    read by the Stats page's Calls tab when it opens. The record's summary (windows, splits, moments) is not
    published: dev only, `python ledger/plays_record.py`. DATA.playix = {"v", "m": [month files, newest first]}
    (one short name a month); null without a database, with FACEOFF_MARKET_INDEX=off, or when Neon cannot be reached
    (the log then shows only the prior calls). Each play carries the one price it was posted at (the Discord post's
    own price after the fee) and, pre-match, the close it is measured against: no book, no depth, no token, no price
    series. Changes no value."""
    if (os.environ.get("FACEOFF_MARKET_INDEX") or "").lower() == "off":
        data["playix"] = None
        return None
    import pgconn
    import plays_record as PR
    if not pgconn.configured():
        data["playix"] = None
        return None
    try:
        inp = PR.read_inputs()
    except Exception as e:  # noqa: BLE001  (a missing table, a sleeping or unreachable Neon: no record this build)
        print(f"plays record: not read ({pgconn.redact(f'{type(e).__name__}: {e}')[:300]}); the call log shows only the prior calls")
        data["playix"] = None
        return None
    summary, months = PR.record(inp, data["events"])
    st = lazy_files(out_dir, PLAYS_DIR, months)
    data["playix"] = {"v": st["version"], "m": [m["m"] for m in summary["months"]]}
    st["plays"] = summary["windows"]["all"]["n"]
    return st
