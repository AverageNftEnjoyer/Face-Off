#!/usr/bin/env python3
"""
Per-map round scores of every rated (S/A) series, from the cached Liquipedia pages.

Source: the same {{Match}} templates collect_liquipedia.py turns into data/matches.json.
Each played {{Map}} carries each team's rounds by half and side and, per overtime,
the same again:
    |map1={{Map|map=Ancient|finished=true
        |t1firstside=ct|t1t=5|t1ct=7|t2t=5|t2ct=7
        |o1t1firstside=t|o1t1t=2|o1t1ct=1|o1t2t=2|o1t2ct=1}}
(t1t = team 1's rounds on the T side; t1firstside = team 1's side in the first half;
oN = overtime N). A few maps give only score1= / score2=, or a forfeit (W / FF).

Join (exact, no fork of the parser): the pages are parsed by collect_liquipedia.parse_page
itself, with its parse_map wrapped for the call so every accepted map keeps its template
text. Each parsed series gets the match_id collect_liquipedia.build would give it
(stable_match_id over the resolved team names, event name and HLTV id) and is joined to
matches.json by that id; among duplicates (a series on two pages) the one on the record's
event_page whose map list equals the record's is taken. Map i of a row is map i of the
record's "maps"; rounds are oriented to the record's team_a / team_b.

Rated plane only: reads data/matches.json and the page cache; never the context store.

Point in time: a row is the outcome of the series on its date. A feature for a match on
day D may read only rows with date < D (or, in-play, the maps of the same series already
played).

Output: rows, held in memory; nothing under data/. db/pgsync.py writes them to the Postgres
table map_rounds (migration 0008, db/DATA_DICTIONARY.md) after every refresh, through
pgrows.map_round_rows and queries.upsert_map_rounds; training reads them back with
queries.map_rounds_rows. build() returns {match_id: series}:
  {"match_id", "date", "team_a", "team_b", "joined", "page", "fetched",
   "maps": [{"i": map index in matches.json, "map": name,
             "status": "ok" | "score_only" | "partial" | "forfeit" | "missing",
             "ra", "rb":   total rounds incl. overtime (None when missing),
             "a_t", "a_ct", "b_t", "b_ct":  regulation rounds by side,
             "a_first":  team_a's first-half side "t" / "ct" (None if not given),
             "ot":  number of overtimes played,
             "ots": [[a, b], ...] rounds per overtime (empty without OT)}]}
  Every map of matches.json has a row; "missing" says the page gives no rounds.
  "joined" is False when no parsed page series matched the record (every map is then
  "missing"); "page" / "fetched" are the page the rounds came from and when the cache
  fetched it (the cache keeps no revision id: revisions are requested with rvprop=content).
  Status: ok = all four regulation halves given; score_only = only score1 / score2
  (totals, no halves); partial = some side keys blank or unparsable; forfeit = a W / FF map.

GROWTH: one row per rated map, so the table grows with the number of maps played per day:
about 2,000 rows a year at today's ~900 rated series a year (5,486 rows to 2026-10-27,
~100 bytes a row). Never a data file, never in the page.

USAGE (from the repo root):  python collectors/map_rounds.py     (no network; prints the
coverage summary, writes nothing)
Library: build() -> {match_id: series row}; summary(rows).
"""
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402  (puts every code folder on sys.path)
import collect_liquipedia as cl  # noqa: E402
import lpfetch  # noqa: E402

MATCHES = os.path.join(paths.DATA, "matches.json")
TITLES = os.path.join(paths.RAW, "lp_titles_selected.txt")
PARSER_VERSION = 1                 # bump when parse_rounds changes what it reads


# ------------------------------------------------------------------ parsing one map
def _side(v):
    v = (v or "").strip().lower()
    return v if v in ("t", "ct") else None


def parse_rounds(raw):
    """Rounds of one {{Map}} template, oriented to the page's team 1 / team 2:
    {"status", "r1", "r2", "t1t", "t1ct", "t2t", "t2ct", "first1", "ots": [[o1, o2], ...]}."""
    nm = {}
    for _, body in cl.find_templates(raw, "Map"):
        nm = cl.split_params(body)[1]
        break
    out = {"status": "missing", "r1": None, "r2": None, "t1t": None, "t1ct": None,
           "t2t": None, "t2ct": None, "first1": _side(nm.get("t1firstside")), "ots": []}
    ff = (nm.get("score1", "").strip().upper(), nm.get("score2", "").strip().upper())
    if "FF" in ff:
        out["status"] = "forfeit"
        return out
    half_keys = ("t1t", "t1ct", "t2t", "t2ct")
    present = [k for k in half_keys if nm.get(k, "").strip() != ""]
    if present:
        vals = {k: cl._int(nm.get(k)) for k in half_keys}
        out.update(vals)
        ots = []
        for n in sorted({int(m.group(1)) for k in nm for m in [re.fullmatch(r"o(\d+)t[12](?:t|ct)", k)] if m}):
            ov = [cl._int(nm.get(f"o{n}{k}")) for k in half_keys]
            if all(nm.get(f"o{n}{k}", "").strip() == "" for k in half_keys):
                continue                       # an empty overtime slot left in the template
            if None in ov:
                out["status"] = "partial"
                return out
            if ov[0] + ov[1] + ov[2] + ov[3] == 0:
                continue                       # a 0-0 overtime slot: not played
            ots.append([ov[0] + ov[1], ov[2] + ov[3]])
        if None in vals.values():
            out["status"] = "partial"
            return out
        out["ots"] = ots
        out["r1"] = vals["t1t"] + vals["t1ct"] + sum(o[0] for o in ots)
        out["r2"] = vals["t2t"] + vals["t2ct"] + sum(o[1] for o in ots)
        out["status"] = "ok"
        return out
    s1, s2 = cl._int(nm.get("score1")), cl._int(nm.get("score2"))
    if s1 is not None and s2 is not None:
        out.update(r1=s1, r2=s2, status="score_only")
    return out


def _orient(p, flip):
    """A parse_rounds result -> the output row's fields, as team_a / team_b."""
    a, b = ("2", "1") if flip else ("1", "2")
    first = p["first1"]
    if flip and first:
        first = "ct" if first == "t" else "t"
    return {"status": p["status"], "ra": p["r" + a], "rb": p["r" + b],
            "a_t": p[f"t{a}t"], "a_ct": p[f"t{a}ct"], "b_t": p[f"t{b}t"], "b_ct": p[f"t{b}ct"],
            "a_first": first, "ot": len(p["ots"]),
            "ots": [[o[1], o[0]] if flip else list(o) for o in p["ots"]]}


# ------------------------------------------------------------------ the pages
def _parsed_series():
    """Every series collect_liquipedia.parse_page finds on the tracked pages, each map with
    its {{Map}} text ("_raw"), plus the event name; and the code -> team name resolver."""
    titles = cl.read_titles(TITLES)
    texts = {}
    for i in range(0, len(titles), 8):          # the batches collect_liquipedia.build asks for
        res = lpfetch.wikitext(titles[i:i + 8], offline=True)
        texts.update({k: v for k, v in res.items() if v})
    orig = cl.parse_map

    def keep_raw(s):
        pm = orig(s)
        if pm:
            pm = dict(pm, _raw=s)
        return pm

    raw = []
    cl.parse_map = keep_raw                     # parse_page looks parse_map up at call time
    try:
        for t, txt in texts.items():
            for m in cl.parse_page(t, txt):
                m["event"] = cl.event_name(t, texts)
                raw.append(m)
    finally:
        cl.parse_map = orig
    alias = cl.cached_aliases()
    pages = lpfetch.cached_pages()
    fetched = {t: (pages.get(t) or ("", ""))[0] or None for t in texts}
    return raw, (lambda code: alias.get(code) or code), fetched


def build(matches=None):
    """The output rows ({match_id: series row}, in matches.json order) without writing."""
    if matches is None:
        with open(MATCHES, encoding="utf-8") as f:
            matches = json.load(f)
    raw, disp, fetched = _parsed_series()
    by_id = {}
    for m in raw:
        a, b = disp(m["c1"]), disp(m["c2"])
        mid = cl.stable_match_id(m["date"], a, b, m["event"], m["hltv"] or "")
        by_id.setdefault(mid, []).append((m, a, b))

    out = {}
    for rec in matches:
        ta, tb = rec["team_a"], rec["team_b"]
        want = [(x["map"], x["winner"]) for x in rec["maps"]]
        pick = None
        cands = sorted(by_id.get(rec["match_id"], []), key=lambda c: c[0]["page"] != rec["event_page"])
        for m, a, b in cands:
            if {a, b} != {ta, tb}:
                continue
            flip = a != ta
            got = [(x["map"], (b if flip else a) if x["w"] == 1 else (a if flip else b)) for x in m["maps"]]
            if got == want:
                pick = (m, flip)
                break
        maps = []
        for i, x in enumerate(rec["maps"]):
            if pick:
                row = _orient(parse_rounds(pick[0]["maps"][i]["_raw"]), pick[1])
            else:
                row = _orient(parse_rounds(""), False)
            maps.append(dict({"i": i, "map": x["map"]}, **row))
        out[rec["match_id"]] = {"match_id": rec["match_id"], "date": rec["date"],
                                "team_a": ta, "team_b": tb, "joined": pick is not None,
                                "page": pick[0]["page"] if pick else None,
                                "fetched": fetched.get(pick[0]["page"]) if pick else None, "maps": maps}
    return out


def summary(rows):
    maps = [m for s in rows.values() for m in s["maps"]]
    st = {}
    for m in maps:
        st[m["status"]] = st.get(m["status"], 0) + 1
    unjoined = sum(1 for s in rows.values() if not s["joined"] and s["maps"])
    return (f"map rounds: {len(rows)} series, {len(maps)} maps, {st.get('ok', 0)} with rounds by half "
            f"({100.0 * st.get('ok', 0) / max(1, len(maps)):.1f}%); status {dict(sorted(st.items()))}; "
            f"series not joined to a page: {unjoined}")


def main(argv=None):
    rows = build()
    print(summary(rows))
    return rows


if __name__ == "__main__":
    main()
