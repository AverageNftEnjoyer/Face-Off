#!/usr/bin/env python3
"""
notes.py -- the matchup notes engine: deterministic, evidence-carrying notes
on a team or a matchup ("short rest", "five together 214 days", "playing
hot"), and the tool interface (get_notes / get_notes_batch / team_notes) an
LLM or the site calls. Contracts: docs/site/notes-contracts.md. Stdlib only.

CONTEXT, NOT SIGNAL
  No note moves a probability: nothing here is read by predictor.py,
  backtest.py or any fit, and nothing here reads them. (The tenure lesson:
  roster tenure failed its held-out test, so it is display context only.)

PURE
  Every function below takes the bundle's `notes` section and returns JSON;
  no file, network or clock is read (the CLI at the bottom reads the bundle
  file and nothing else). Same bundle in, same notes out, byte for byte.

POINT IN TIME (evaluation/leakage_check.py, test 8)
  asof is the information cutoff: a series is visible only when dated before
  the cutoff's day, a lineup row or a map row (round scores) likewise, a web
  fact only when observed before the cutoff instant. Team location / region
  and an event's country / type are static infobox fields (not results).
  The cutoff is never later than the start of match_day. Hand-entered roster overrides (entered with
  hindsight) are read only for cutoffs on or after the bundle's as_of, i.e.
  for the present, never for history.

PER TEAM, THEN ASSEMBLED
  Team notes are computed per team (O(teams)); a matchup is team A's notes +
  the head-to-head notes + team B's notes, ranked and capped (O(1)).

Thresholds live in CONFIG; notes_eval.py reports how often each rule fires.
"""
import argparse
import difflib
import hashlib
import json
import os
import re
import sys
from bisect import bisect_left
from collections import defaultdict
from datetime import date, timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402,F401  (puts every code folder on sys.path)

import notes_facts as NF  # noqa: E402
import round_tendencies as RT  # noqa: E402
import tenure as TN  # noqa: E402

TOOL_NAME = "faceoff_get_notes"
TOOL_VERSION = "1.3.0"   # 1.1: `sheet` and `limit`; 1.2: HOME_CROWD, OVERTIME, MOMENTUM (new rule values); 1.3: ROUND_LEAN
NOTE_SCHEMA = 1
INPUTS_SCHEMA = 1

# ---- thresholds (notes_eval.py reports each rule's hit rate) ---------------
CONFIG = {
    "short_rest_days": 4,        # SHORT_REST: last official at most this many days before the match
    "heavy_window_days": 14,     # HEAVY_SCHEDULE window
    "heavy_min_series": 8,       # HEAVY_SCHEDULE: at least this many officials in the window
    "cold_rest_days": 21,        # COLD_REST: no official for at least this long
    "tenure_stable_days": 180,   # TENURE_STABLE: the five together at least this long
    "tenure_new_days": 90,       # TENURE_NEW window (tenure.GELL_DAYS); TENURE_STABLE needs no arrival in it
    "new_addition_days": 45,     # NEW_ADDITION: a single arrival this recent
    "tenure_new_min": 2,         # TENURE_NEW: at least this many of the five joined in the window
    "form_delta": 0.10,          # HOT_PLAYER / COLD_PLAYER: |rating_last30 - baseline| at least this
    "form_min_maps": 5,          # ... over at least this many maps
    "streak_min": 4,             # STREAK: at least this many straight officials won or lost
    "revenge_max_days": 90,      # REVENGE: the last meeting at most this long ago
    # HOME_CROWD: a LAN (event type "Offline") in the team's own country (scope "country"), or
    # in its region when the host country's region is unambiguous in the team data and the
    # opponent is from neither (scope "region"); regions listed here never give a regional note
    # (most events and most teams are European: "a European crowd" says nothing)
    "home_region_skip": ["Europe"],
    # OVERTIME: maps whose winner took more than 13 rounds (MR12: 12-12 goes to overtime)
    "ot_window_days": 180,       # ... counted over this many days before the match
    "ot_min_maps": 5,            # record note: at least this many overtime maps in the window (fewer: a coin flip)
    "ot_low_share": 0.2,         # ... and won at most this share of them (5 maps: 0 or 1 won)
    "ot_high_share": 0.8,        # ... or at least this share (5 maps: 4 or 5 won)
    "ot_event_min": 3,           # event note: at least this many overtime maps already at this event
    # MOMENTUM (map level, across series; one note per team: event run, else map run, else rounds)
    "momentum_event_maps": 5,    # event run: at least this many maps at this event, all won or all lost
    "momentum_window_days": 60,  # map run / round difference: only maps this recent
    "momentum_map_run": 8,       # map run: at least this many straight maps won or lost
    "momentum_maps": 10,         # round difference over the last this many maps (all in the window)
    "momentum_rd_per_map": 5.0,  # ... fires at |rounds won - rounds lost| / maps at least this
    "max_matchup_notes": 6,
    "max_team_notes": 6,
    "max_per_rule_team": 2,      # at most this many notes of one rule about one team
    "scope_days": 3,             # freshness: teams with a fixture within this many days (the retired fetcher's scope)
    "next_match_days": 7,        # team pages: rest counted to the next fixture within this many days
    "stale_after_days": 7,       # freshness: oldest fact older than this -> stale
}

# fixed importance order (docs/site/notes-contracts.md); rank = position + 1
RULES = ("STAND_IN", "SHORT_REST", "COLD_REST", "TENURE_NEW", "NEW_ADDITION", "REVENGE", "HOME_CROWD",
         "HOT_PLAYER", "COLD_PLAYER", "STREAK", "MOMENTUM", "OVERTIME", "HEAVY_SCHEDULE", "TENURE_STABLE",
         "ROSTER_RUMOR", "ROUND_LEAN")
RANK = {r: i + 1 for i, r in enumerate(RULES)}

REQUIRED = ("notes.schema", "notes.as_of", "notes.live_cutoff", "notes.inputs.series",
            "notes.inputs.lineups", "notes.inputs.squads", "notes.inputs.teams",
            "notes.inputs.names", "notes.facts.form", "notes.facts.news")


class NotesError(Exception):
    def __init__(self, code, message, **extra):
        super().__init__(message)
        self.code, self.message, self.extra = code, message, extra

    def payload(self):
        return {"code": self.code, "message": self.message, **self.extra}


def _d(s):
    return s if isinstance(s, date) else date.fromisoformat(s)


def _days(n):
    return "today" if n == 0 else ("1 day ago" if n == 1 else f"{n} days ago")


def _plural(n, word):
    return f"{n} {word}" if n == 1 else f"{n} {word}s"


# Team locations and event countries both come from Liquipedia infoboxes, so they mostly
# share one spelling; a match is exact (case- and space-insensitive) or through this table.
COUNTRY_ALIASES = {"usa": "united states", "us": "united states", "united states of america": "united states",
                   "uk": "united kingdom", "great britain": "united kingdom", "korea": "south korea",
                   "republic of korea": "south korea", "czechia": "czech republic", "türkiye": "turkey",
                   "turkiye": "turkey", "uae": "united arab emirates", "russian federation": "russia"}


def _country(s):
    k = " ".join(str(s or "").split()).casefold()
    return COUNTRY_ALIASES.get(k, k)


# ---- the bundle's notes section, indexed once ------------------------------
class Inputs:
    """Index over bundle["notes"]: series by team, head-to-head, event dates,
    tenure (with and without the hand-entered overrides) and clean facts."""

    def __init__(self, notes):
        inp = notes["inputs"]
        self.as_of = _d(notes["as_of"])
        self.live_cutoff = notes["live_cutoff"]
        self.teams = list(inp["teams"])
        self.team_set = set(self.teams)
        self.names = dict(inp["names"])
        self.aliases = dict(inp.get("aliases") or {})
        self.by_team = defaultdict(list)      # team -> [(date, event, stage, opp, won, score)]
        self.h2h = defaultdict(list)          # (x, y) sorted -> [(date, event, stage, winner, score_x_y)]
        self.event_days = defaultdict(list)   # event -> sorted series dates
        for dt, ev, stage, a, b, winner, score in sorted(inp["series"], key=lambda r: (r[0], r[3], r[4])):
            d = _d(dt)
            rev = "-".join(reversed(score.split("-"))) if score else score
            self.by_team[a].append((d, ev, stage, b, winner == a, score))
            self.by_team[b].append((d, ev, stage, a, winner == b, rev))
            x, y = sorted((a, b))
            self.h2h[(x, y)].append((d, ev, stage, winner, score if x == a else rev))
            self.event_days[ev].append(d)
        self.dates = {t: [r[0] for r in rows] for t, rows in self.by_team.items()}
        for v in self.event_days.values():
            v.sort()
        lineups = {k: {"a": v[0], "b": v[1]} for k, v in inp["lineups"].items()}
        self.tenure_hist = TN.Tenure(lineups, inp["squads"], None, live=True, first_seen_censored=True)
        self.tenure_live = TN.Tenure(lineups, inp["squads"], inp.get("overrides") or [], live=True,
                                     first_seen_censored=True)
        teams = self.team_set
        self.form, self.news, self.rejected = NF.clean(notes.get("facts"), teams)
        self.facts_updated_at = (notes.get("facts") or {}).get("updated_at")
        self.fixtures = [tuple(f) for f in inp.get("fixtures") or []]
        self.roster_state = dict(inp.get("roster_state") or {})   # "day|team" -> roster_state row
        # map round scores (tracked S/A events): team -> [(date, event, opp, map, own, opp rounds)], date order;
        # a row's optional 8th field is t1's map chance (ROUND_LEAN reads the rows as they are: map_rows)
        self.maps_by_team = defaultdict(list)
        self.map_rows = sorted(inp.get("maps") or [], key=lambda r: r[0])
        self._rt = {}                          # cutoff day -> (round_tendencies.Baseline, {team: views})
        for dt, ev, t1, t2, mp, s1, s2 in (r[:7] for r in self.map_rows):
            d = _d(dt)
            self.maps_by_team[t1].append((d, ev, t2, mp, s1, s2))
            self.maps_by_team[t2].append((d, ev, t1, mp, s2, s1))
        self.map_dates = {t: [r[0] for r in rows] for t, rows in self.maps_by_team.items()}
        # team -> (location, region); event name -> (type, country): static infobox fields, not dated
        self.geo = {t: (v[0] or "", v[1] or "") for t, v in (inp.get("team_geo") or {}).items()}
        self.event_info = {n: (v[0] or "", v[1] or "") for n, v in (inp.get("event_info") or {}).items()}
        # a country's region, only when every team located there names the same one
        regs = defaultdict(set)
        for loc, reg in self.geo.values():
            if _country(loc) and reg:
                regs[_country(loc)].add(reg)
        self.country_region = {c: next(iter(r)) for c, r in regs.items() if len(r) == 1}

    def prior(self, team, day):
        """The team's series dated before `day`, oldest first."""
        return self.by_team.get(team, [])[:bisect_left(self.dates.get(team, []), day)]

    def prior_maps(self, team, day):
        """The team's map rows dated before `day`, oldest first."""
        return self.maps_by_team.get(team, [])[:bisect_left(self.map_dates.get(team, []), day)]

    def player(self, norm):
        return self.names.get(norm, norm)

    def round_tendency(self, team, day):
        """round_tendencies.team_tendency of `team` from map rows dated before `day` (None without
        map chances or curves); the curves and the team-view index are built once per day."""
        if day not in self._rt:
            if len(self._rt) > 8:
                self._rt.clear()
            base = RT.Baseline(self.map_rows, day)
            idx = defaultdict(list)
            if base.curve is not None:
                lo = (day - timedelta(days=RT.WINDOW_DAYS)).isoformat()
                for v in RT._views(self.map_rows, lo, day.isoformat()):
                    idx[v[1]].append(v)
            self._rt[day] = (base, idx)
        base, idx = self._rt[day]
        if base.curve is None or team not in idx:
            return None
        return RT.team_tendency(base, None, team, day, views=idx[team])


_CACHE = {}


# ---- the snapshot file: series and lineups with their names interned --------
# Every rule may read a team's whole history (all-time meetings and record, a
# streak, a five's run back to the first lineup, any past asof), so the series
# and lineups cannot be capped by date without changing a note. They grow per
# series played (~800 a year: ~85 KB a year packed, ~175 KB raw; 240 KB packed
# on 2026-10-28 for three years); packing stores each team, event, stage and
# player name once instead of on every row.
# The map rows (inputs.maps, round scores of tracked S/A events) are packed the
# same way; they grow per map played (~2,500 a year: ~80 KB a year packed).
# The bundle keeps the plain form; only viewer/notes_data.write_inputs packs and
# api/notes_api.py unpacks, so unpack_inputs(pack_inputs(s)) == s exactly.
def _pack(series, lineups, maps=None):
    """{strs, series, lineups[, maps]}: the rows with every name interned (maps only when given)."""
    strs, ix = [], {}

    def i(s):
        if s is None:
            return None
        if not isinstance(s, str):
            raise ValueError(f"cannot pack {s!r}")
        if s not in ix:
            ix[s] = len(strs)
            strs.append(s)
        return ix[s]

    rows = [[r[0], i(r[1]), i(r[2]), i(r[3]), i(r[4]), i(r[5]), r[6]] for r in series]
    lus = []
    for k, (fa, fb) in sorted(lineups.items()):
        dt, a, b = k.split("|", 2)
        lus.append([dt, i(a), i(b)] + [None if f is None else [i(p) for p in f] for f in (fa, fb)])
    out = {"strs": strs, "series": rows, "lineups": lus}
    if maps is not None:     # r[7:] keeps the optional map chance (a row of 7 stays 7)
        out["maps"] = [[r[0], i(r[1]), i(r[2]), i(r[3]), i(r[4]), r[5], r[6]] + list(r[7:8]) for r in maps]
    return out


def _unpack(p):
    """_pack undone -> (series, lineups, maps or None when the pack has none)."""
    s = p["strs"]

    def v(x):
        return None if x is None else s[x]

    series = [[r[0], v(r[1]), v(r[2]), v(r[3]), v(r[4]), v(r[5]), r[6]] for r in p["series"]]
    lineups = {f"{dt}|{s[a]}|{s[b]}": [None if f is None else [s[x] for x in f] for f in (fa, fb)]
               for dt, a, b, fa, fb in p["lineups"]}
    maps = ([[r[0], v(r[1]), v(r[2]), v(r[3]), v(r[4]), r[5], r[6]] + list(r[7:8]) for r in p["maps"]]
            if "maps" in p else None)
    return series, lineups, maps


def pack_inputs(notes):
    """The notes section with inputs.series / inputs.lineups (/ inputs.maps) as inputs.packed."""
    inp = dict(notes["inputs"])
    inp["packed"] = _pack(inp.pop("series"), inp.pop("lineups"), inp.pop("maps", None))
    return dict(notes, inputs=inp)


def unpack_inputs(notes):
    """pack_inputs undone (a section that is not packed comes back as it is)."""
    if "packed" not in notes.get("inputs", {}):
        return notes
    inp = dict(notes["inputs"])
    inp["series"], inp["lineups"], maps = _unpack(inp.pop("packed"))
    if maps is not None:
        inp["maps"] = maps
    return dict(notes, inputs=inp)


def snapshot_version(notes):
    """sha1-12 of the section's canonical JSON without inputs_version: the snapshot id
    every notes URL carries (viewer/notes_data.inputs_version)."""
    body = {k: v for k, v in notes.items() if k != "inputs_version"}
    raw = json.dumps(body, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:12]


# ---- the published snapshot: a core file plus one shard per calendar quarter --
# The static copy under public/notes/<inputs_version>/ (viewer/build_viewer.py) is
# split so no file outgrows the 500 KB lazy-file rule: core.json holds everything
# but the series and lineups (config, facts, fixtures, squads, names, aliases,
# summaries: per team or per tracked match, not per day; ~125 KB on 2026-10-28)
# and an index `shards` of the quarter files; <YYYY>q<N>.json holds that quarter's
# series and lineup rows, packed. Growth: ~800 series a year = ~85 KB a year packed,
# ~20-40 KB a quarter (largest 39 KB, 2026q2, on 2026-10-28), so even 10x the teams
# and tournaments stays under ~400 KB a file; history only adds files (4 a year), never grows one.
# The map rows (inputs.maps) go into the same quarter files: ~20 KB a quarter packed.
# The endpoint needs the whole history (any asof, all-time rules, tenure's global
# data_start), so it loads the core and every shard and refuses a partial set.
SHARD_NAME = re.compile(r"[0-9]{4}q[1-4]\Z")


def _quarter(day):
    return f"{day[:4]}q{(int(day[5:7]) - 1) // 3 + 1}"


def shard_inputs(notes):
    """A plain (unpacked) notes section -> (core, {name: shard}); join_shards undoes it."""
    notes = unpack_inputs(notes)
    inp = dict(notes["inputs"])
    series, lineups = inp.pop("series"), inp.pop("lineups")
    maps = inp.get("maps")
    by_s, by_l, by_m = defaultdict(list), defaultdict(dict), defaultdict(list)
    for r in series:
        by_s[_quarter(r[0])].append(r)
    for k, f in lineups.items():
        by_l[_quarter(k)][k] = f
    for r in maps or []:
        by_m[_quarter(r[0])].append(r)
    names = sorted(set(by_s) | set(by_l) | set(by_m))
    # rows are date-ordered, so the shards in name order give the rows back in their order
    if [r for n in names for r in by_s.get(n, [])] != series:
        raise ValueError("notes series rows are not in date order: the quarter shards would reorder them")
    if maps is not None and [r for n in names for r in by_m.get(n, [])] != maps:
        raise ValueError("notes map rows are not in date order: the quarter shards would reorder them")
    if maps is not None and names:
        inp.pop("maps")         # in the shards (with no shard at all an empty list stays in the core)
    else:
        maps = None
    ver = notes.get("inputs_version")
    shards = {n: {"v": ver, "shard": n,
                  "packed": _pack(by_s.get(n, []), by_l.get(n, {}), None if maps is None else by_m.get(n, []))}
              for n in names}
    core = dict(notes, inputs=inp, shards=names)
    return core, shards


def join_shards(core, shards):
    """(core, {name: shard}) -> the plain notes section, exactly as shard_inputs got it.
    Raises ValueError unless every shard the index names is present and of this version."""
    names, ver = core.get("shards"), core.get("inputs_version")
    if not isinstance(names, list) or set(shards) != set(names):
        raise ValueError("the notes shards do not match the core's index")
    inp = dict(core["inputs"])
    series, lineups, maps = [], {}, None
    for n in names:
        sh = shards[n]
        if sh.get("v") != ver or sh.get("shard") != n:
            raise ValueError(f"notes shard {n} is not of snapshot {ver}")
        s, lu, mp = _unpack(sh["packed"])
        series += s
        lineups.update(lu)
        if mp is not None:
            maps = (maps or []) + mp
    inp["series"], inp["lineups"] = series, dict(sorted(lineups.items()))
    if maps is not None:
        inp["maps"] = maps
    out = {k: v for k, v in core.items() if k != "shards"}
    out["inputs"] = inp
    return out


def inputs_of(bundle):
    """Validated, cached Inputs for a bundle (dict) or its notes section."""
    notes = bundle.get("notes") if isinstance(bundle, dict) and "notes" in bundle else None
    missing = []
    for path in REQUIRED:
        cur = bundle
        for part in path.split("."):
            if not isinstance(cur, dict) or part not in cur:
                missing.append(path)
                break
            cur = cur[part]
    if missing:
        raise NotesError("MISSING_FIELDS", "The bundle lacks the notes fields: " + ", ".join(missing) + ".",
                         fields=missing)
    sch = notes["schema"]
    want = {"note": NOTE_SCHEMA, "fact": NF.FACT_SCHEMA, "inputs": INPUTS_SCHEMA}
    if any(sch.get(k) != v for k, v in want.items()):
        raise NotesError("BAD_SCHEMA", "The bundle's notes schema is not one this engine reads.",
                         found=sch, supported=want)
    hit = _CACHE.get(id(notes))
    if hit and hit[0] is notes:
        return hit[1]
    _CACHE.clear()                      # one bundle at a time; keeps memory flat
    inp = Inputs(notes)
    _CACHE[id(notes)] = (notes, inp)
    return inp


# ---- notes ----------------------------------------------------------------
def _note(rule, team, headline, evidence, values, observed, ref_day, source="matches",
          url=None, scope="team", kind="fact", mag=0.0):
    obs = _d(observed)
    nid = hashlib.sha1(json.dumps([rule, team, values], sort_keys=True, ensure_ascii=False)
                       .encode("utf-8")).hexdigest()[:12]
    return {"id": nid, "rule": rule, "scope": scope, "team_scope": team, "kind": kind,
            "headline": headline, "evidence": evidence, "values": values, "source": source,
            "source_url": url, "observed_at": obs.isoformat(), "age_days": max((ref_day - obs).days, 0),
            "rank": RANK[rule], "_mag": mag}


def _stage(ev, stage):
    return f"{ev} ({stage})" if stage else ev


def schedule_notes(inp, team, cutoff_day, match_day, event, ref_day):
    rows = inp.prior(team, cutoff_day)
    if not rows:
        return []
    out = []
    last = rows[-1]
    d, ev, stage = last[0], last[1], last[2]
    days = (match_day - d).days
    win = CONFIG["heavy_window_days"]
    n14 = sum(1 for r in rows if (match_day - r[0]).days <= win)
    ev_dates = [x for x in inp.event_days.get(ev, []) if x < cutoff_day]
    ev_end = max(ev_dates) if ev_dates else d
    ev_note = f"{ev} last series {ev_end.isoformat()}" if ev_end != d else ""
    base = {"last_date": d.isoformat(), "event": ev, "stage": stage, "days": days, "n14": n14,
            "event_last_series": ev_end.isoformat()}
    ev_line = " · ".join(x for x in (f"Last official: {d.isoformat()} vs {last[3]}",
                                     f"{_plural(n14, 'official')} in the last {win} days", ev_note) if x)
    if 0 <= days <= CONFIG["short_rest_days"] and (event is None or ev != event):
        out.append(_note("SHORT_REST", team, f"Short rest: last played {_stage(ev, stage)} {_days(days)}",
                         ev_line, base, d, ref_day, mag=-days))
    if days >= CONFIG["cold_rest_days"]:
        out.append(_note("COLD_REST", team, f"No officials in {days} days: possible rust",
                         f"Last official: {d.isoformat()} at {_stage(ev, stage)} vs {last[3]}",
                         base, d, ref_day, mag=days))
    if n14 >= CONFIG["heavy_min_series"]:
        first = min(r[0] for r in rows if (match_day - r[0]).days <= win)
        out.append(_note("HEAVY_SCHEDULE", team, f"Heavy schedule: {n14} officials in {win} days",
                         f"{n14} series from {first.isoformat()} to {d.isoformat()}",
                         base, d, ref_day, mag=n14))
    # STREAK: newest backwards while the result repeats
    won = rows[-1][4]
    n = 0
    for r in reversed(rows):
        if r[4] != won:
            break
        n += 1
    if n >= CONFIG["streak_min"]:
        seg = rows[-n:]
        opps = ", ".join(r[3] for r in reversed(seg[-3:]))
        out.append(_note("STREAK", team, f"{'Won' if won else 'Lost'} {n} straight officials",
                         f"Since {seg[0][0].isoformat()} · latest: {opps}",
                         {"result": "W" if won else "L", "n": n, "since": seg[0][0].isoformat(),
                          "last_date": d.isoformat()}, d, ref_day, mag=n))
    return out


def tenure_notes(inp, team, cutoff_day, ref_day):
    tn = inp.tenure_live if cutoff_day >= inp.as_of else inp.tenure_hist
    s = tn.state(team, cutoff_day)
    if not s["known"] or not s["five"]:
        return []
    out = []
    thru = s["thru"]
    five = [inp.player(p) for p in s["five"]]
    starts = {p: v[0] for p, v in s["starts"].items() if v[1] and v[0]}
    win = CONFIG["tenure_new_days"]
    new = sorted((p for p, st in starts.items() if (cutoff_day - _d(st)).days <= win),
                 key=lambda p: (starts[p], p))
    src = "lineups"
    if len(new) >= CONFIG["tenure_new_min"]:
        names = [f"{inp.player(p)} ({starts[p]})" for p in new]
        out.append(_note("TENURE_NEW", team,
                         f"New roster: {len(new)} players joined in the last {win} days",
                         "Joined: " + ", ".join(names) + f" · lineups through {thru}",
                         {"n": len(new), "players": [inp.player(p) for p in new],
                          "joined": [starts[p] for p in new], "lineups_thru": thru},
                         thru, ref_day, source=src, mag=len(new)))
    else:
        for p in new:
            n = (cutoff_day - _d(starts[p])).days
            if n > CONFIG["new_addition_days"]:
                continue
            out.append(_note("NEW_ADDITION", team, f"{inp.player(p)} joined {n} days ago",
                             f"First series with {team}'s current five: {starts[p]} · lineups through {thru}",
                             {"player": inp.player(p), "joined": starts[p], "days": n, "lineups_thru": thru},
                             thru, ref_day, source=src, mag=-n))
    since, broke, at_least = five_run(tn, team, cutoff_day, set(s["five"]))
    dt = (cutoff_day - since).days if since else None
    if dt is not None and dt >= CONFIG["tenure_stable_days"] and not new:
        lead = "At least " if at_least else ""
        why = (f"first series as this five after {', '.join(inp.player(p) for p in broke)}'s last"
               if broke else "as this five since the first lineup in the data")
        out.append(_note("TENURE_STABLE", team, f"{lead}{dt} days with the current five",
                         "Five: " + ", ".join(five) + f" · together since {since.isoformat()} ({why})"
                         + f" · no arrival in the last {win} days · lineups through {thru}",
                         {"days": dt, "five": five, "since": since.isoformat(), "at_least": at_least,
                          "lineups_thru": thru},
                         thru, ref_day, source=src, mag=dt))
    return out


def five_run(tn, team, day, five):
    """Start of the current run of `five` as a unit: going back through the
    team's readable lineups, the run ends at a lineup with a non-member who
    played at least tenure.CONFIRM_N series for the team (a regular, not a
    one-off stand-in). Players' own join dates are not used: a benched player
    keeps his old squad spell, so per-player tenure overstates the unit.
    -> (since, [players who broke it], at_least: run reaches the data start)."""
    rows = tn.readable(team, day)
    count = defaultdict(int)
    for r in rows:
        for p in r[2]:
            count[p] += 1
    since = None
    for r in reversed(rows):
        broke = sorted(p for p in r[2] - five if count[p] >= TN.CONFIRM_N)
        if broke:
            return since, broke, False
        since = r[0]
    return since, [], True


def fact_notes(inp, team, cutoff, ref_day):
    out = []
    for (t, player), f in sorted(NF.live_form(inp.form, cutoff).items()):
        if t != team or f["maps_last30"] < CONFIG["form_min_maps"]:
            continue
        delta = round(f["rating_last30"] - f["rating_baseline"], 2)
        if abs(delta) < CONFIG["form_delta"] - 1e-9:
            continue
        rule = "HOT_PLAYER" if delta > 0 else "COLD_PLAYER"
        base = "last 12 months" if f["baseline"] == "last12m" else "career"
        out.append(_note(rule, team,
                         f"{player}: {f['rating_last30']:.2f} rating over the last 30 days, "
                         f"{delta:+.2f} vs baseline ({'playing hot' if delta > 0 else 'cold spell'})",
                         f"{f['rating_last30']:.2f} over {f['maps_last30']} maps · baseline {f['rating_baseline']:.2f} "
                         f"({base}) · {f['source']}",
                         {"player": player, "rating_last30": f["rating_last30"], "rating_baseline": f["rating_baseline"],
                          "baseline": f["baseline"], "delta": delta, "maps_last30": f["maps_last30"]},
                         f["observed_at"][:10], ref_day, source=f["source"], url=f["source_url"], mag=abs(delta)))
    for f in NF.live_news(inp.news, cutoff):
        if f["team"] != team:
            continue
        if f["type"] == "stand_in":
            head = f"Stand-in: {f['player']}" + (f" in for {f['replaced']}" if f.get("replaced") else "")
            ev = " · ".join(x for x in (f"From {f['date']}", f.get("until") and f"until {f['until']}",
                                        f.get("event") and f"for {f['event']}", f["source"]) if x)
            out.append(_note("STAND_IN", team, head, ev,
                             {k: f.get(k) for k in ("player", "replaced", "date", "until", "event")},
                             f["observed_at"][:10], ref_day, source=f["source"], url=f["source_url"]))
        else:
            other = f.get("other_team")
            if f.get("move") == "in":
                head = f"Rumor: {f['player']} linked with joining {team}"
            else:
                head = f"Rumor: {f['player']} linked with a move" + (f" to {other}" if other else "")
            out.append(_note("ROSTER_RUMOR", team, head,
                             f"Reported {f['date']} by {f['source']} · unconfirmed",
                             {k: f.get(k) for k in ("player", "date", "move", "other_team")},
                             f["observed_at"][:10], ref_day, source=f["source"], url=f["source_url"],
                             kind="rumor"))
    return out


def h2h_notes(inp, a, b, cutoff_day, ref_day, match_day=None):
    x, y = sorted((a, b))
    rows = [r for r in inp.h2h.get((x, y), []) if r[0] < cutoff_day]
    if not rows:
        return []
    d, ev, stage, winner, score_xy = rows[-1]
    days = ((match_day or ref_day) - d).days
    if days > CONFIG["revenge_max_days"]:
        return []
    loser = y if winner == x else x
    # score from the loser's side
    sc = score_xy if loser == x else ("-".join(reversed(score_xy.split("-"))) if score_xy else score_xy)
    wins = defaultdict(int)
    for r in rows:
        wins[r[3]] += 1
    tally = f"{x} {wins[x]}-{wins[y]} {y}"
    return [_note("REVENGE", loser,
                  f"Lost the last meeting {sc + ' ' if sc else ''}({_days(days)})",
                  f"{d.isoformat()} at {_stage(ev, stage)} · winner {winner} · all meetings in the data: {tally}",
                  {"date": d.isoformat(), "event": ev, "stage": stage, "winner": winner, "score": sc,
                   "days": days, "meetings": len(rows), "tally": {x: wins[x], y: wins[y]}},
                  d, ref_day, scope="matchup", mag=-days)]


def _event_of(inp, team, match_day, event, opp=None):
    """The series' event: the caller's, else the one fixture on match_day naming the team
    (and the opponent, when given); None when that is not one event."""
    if event is not None:
        return event
    day = match_day.isoformat()
    evs = {ev for d, ev, a, b in inp.fixtures if d == day and team in (a, b) and (opp is None or opp in (a, b))}
    return evs.pop() if len(evs) == 1 else None


def home_notes(inp, team, event, opp, ref_day):
    """HOME_CROWD: the series is at a LAN in the team's own country (scope "country"), or in
    its region (scope "region": the host country's region is unambiguous in the team data,
    the region is not in CONFIG["home_region_skip"], the team is not from the host country
    and the opponent is from neither the host country nor its region). Event country / type
    and team location / region are infobox fields, not dated results."""
    if event is None or event not in inp.event_info:
        return []
    typ, country = inp.event_info[event]
    host = _country(country)
    if _country(typ) != "offline" or not host:
        return []
    loc, reg = inp.geo.get(team, ("", ""))
    base = {"event": event, "country": country, "team_location": loc, "team_region": reg}
    if _country(loc) == host:
        return [_note("HOME_CROWD", team, f"{team} play at home in {country}: a home crowd at {event}",
                      f"{team}: based in {loc} · {event}: LAN in {country}",
                      dict(base, scope="country"), ref_day, ref_day, source="events", mag=2)]
    host_reg = inp.country_region.get(host)
    if not host_reg or reg != host_reg or reg in CONFIG["home_region_skip"]:
        return []
    if opp is not None:
        oloc, oreg = inp.geo.get(opp, ("", ""))
        if _country(oloc) == host or oreg == host_reg:
            return []
    return [_note("HOME_CROWD", team, f"{team} play in their home region ({reg}): {event} is a LAN in {country}",
                  f"{team}: based in {loc or 'unknown'}, region {reg} · {event}: LAN in {country} ({host_reg})",
                  dict(base, scope="region", region=reg), ref_day, ref_day, source="events", mag=1)]


def _map_ref(r):
    d, ev, opp, mp, own, other = r
    return {"date": d.isoformat(), "event": ev, "opp": opp, "map": mp, "score": f"{own}-{other}", "won": own > other}


def _is_ot(r):
    return max(r[4], r[5]) > 13      # MR12: regulation ends at 13; 12-12 goes to overtime


def overtime_notes(inp, team, cutoff_day, match_day, event, ref_day):
    """OVERTIME: a lopsided overtime record over CONFIG["ot_window_days"] (at least
    ot_min_maps overtime maps, won at most ot_low_share or at least ot_high_share of them),
    or at least ot_event_min overtime maps already at this event. Maps dated before the
    cutoff day only."""
    rows = inp.prior_maps(team, cutoff_day)
    ot = [r for r in rows if _is_ot(r)]
    if not ot:
        return []
    win = CONFIG["ot_window_days"]
    recent = [r for r in ot if (match_day - r[0]).days <= win]
    n_maps = sum(1 for r in rows if (match_day - r[0]).days <= win)
    n = len(recent)
    w = sum(1 for r in recent if r[4] > r[5])
    lost = n - w
    at_ev = [r for r in ot if event is not None and r[1] == event]
    we = sum(1 for r in at_ev if r[4] > r[5])
    record = n >= CONFIG["ot_min_maps"] and (w <= n * CONFIG["ot_low_share"] + 1e-9
                                             or w >= n * CONFIG["ot_high_share"] - 1e-9)
    at_event = len(at_ev) >= CONFIG["ot_event_min"]
    if not (record or at_event):
        return []
    last = ot[-1]
    if record:
        k, verb = (w, "won") if w * 2 > n else (lost, "lost")
        head = (f"{team} have {verb} all of their last {n} overtimes" if k == n
                else f"{team} have {verb} {k} of their last {n} overtimes")
        mag = n
    else:
        head = f"{team} have already gone to overtime {len(at_ev)} times at {event} ({we}-{len(at_ev) - we})"
        mag = len(at_ev)
    lr = _map_ref(last)
    ev_line = " · ".join(x for x in (
        f"{n} of {n_maps} maps in the last {win} days went to overtime: {w} won, {lost} lost",
        at_ev and f"at {event}: {len(at_ev)} overtime maps ({we}-{len(at_ev) - we})",
        f"latest: {lr['map']} {lr['score']} vs {lr['opp']} on {lr['date']}",
        "S/A events in the data") if x)
    vals = {"window_days": win, "ot_maps": n, "won": w, "lost": lost, "maps": n_maps,
            "event": event, "event_ot_maps": len(at_ev), "event_won": we, "last": lr,
            "trigger": "record" if record else "event"}
    return [_note("OVERTIME", team, head, ev_line, vals, last[0], ref_day, source="events", mag=mag)]


def momentum_notes(inp, team, cutoff_day, match_day, event, ref_day):
    """MOMENTUM (one note a team, first that holds): every map won or every map lost at this
    event (at least momentum_event_maps); a run of momentum_map_run straight maps won or lost
    inside momentum_window_days; the round difference of the last momentum_maps maps (all in
    the window) at least momentum_rd_per_map a map either way. Maps before the cutoff day only."""
    rows = inp.prior_maps(team, cutoff_day)
    if not rows:
        return []
    at_ev = [r for r in rows if event is not None and r[1] == event]
    we = sum(1 for r in at_ev if r[4] > r[5])
    le = len(at_ev) - we
    if len(at_ev) >= CONFIG["momentum_event_maps"] and (we == 0 or le == 0):
        lr = _map_ref(at_ev[-1])
        head = (f"{team} have not dropped a map at {event} ({we}-0)" if le == 0
                else f"{team} have not won a map at {event} (0-{le})")
        rd = sum(r[4] - r[5] for r in at_ev)
        return [_note("MOMENTUM", team, head,
                      f"{len(at_ev)} maps at {event} since {at_ev[0][0].isoformat()}, rounds {rd:+d} · "
                      f"latest: {lr['map']} {lr['score']} vs {lr['opp']} on {lr['date']}",
                      {"kind": "event_run", "event": event, "won": we, "lost": le, "round_diff": rd,
                       "since": at_ev[0][0].isoformat(), "last": lr},
                      at_ev[-1][0], ref_day, source="events", mag=len(at_ev))]
    win = CONFIG["momentum_window_days"]
    recent = [r for r in rows if (match_day - r[0]).days <= win]
    if not recent:
        return []
    won = recent[-1][4] > recent[-1][5]
    n = 0
    for r in reversed(recent):
        if (r[4] > r[5]) != won:
            break
        n += 1
    if n >= CONFIG["momentum_map_run"]:
        seg = recent[-n:]
        series = len({(r[0], r[1], r[2]) for r in seg})
        lr = _map_ref(seg[-1])
        return [_note("MOMENTUM", team, f"{team} have {'won' if won else 'lost'} {n} maps in a row",
                      f"Since {seg[0][0].isoformat()} across {series} series, rounds "
                      f"{sum(r[4] - r[5] for r in seg):+d} · latest: {lr['map']} {lr['score']} vs {lr['opp']} on {lr['date']}",
                      {"kind": "map_run", "result": "W" if won else "L", "n": n, "series": series,
                       "since": seg[0][0].isoformat(), "last": lr},
                      seg[-1][0], ref_day, source="events", mag=n)]
    k = CONFIG["momentum_maps"]
    if len(recent) < k:
        return []
    last = recent[-k:]
    rd = sum(r[4] - r[5] for r in last)
    w = sum(1 for r in last if r[4] > r[5])
    if abs(rd) < k * CONFIG["momentum_rd_per_map"] - 1e-9:
        return []
    head = (f"{team} are winning maps big: {rd:+d} rounds over their last {k} maps ({w}-{k - w})" if rd > 0
            else f"{team} are losing maps heavily: {rd:+d} rounds over their last {k} maps ({w}-{k - w})")
    return [_note("MOMENTUM", team, head,
                  f"{k} maps from {last[0][0].isoformat()} to {last[-1][0].isoformat()}: "
                  f"{sum(r[4] for r in last)} rounds won, {sum(r[5] for r in last)} lost, "
                  f"{rd / k:+.1f} a map",
                  {"kind": "round_diff", "maps": k, "won": w, "lost": k - w, "round_diff": rd,
                   "per_map": round(rd / k, 1), "since": last[0][0].isoformat()},
                  last[-1][0], ref_day, source="events", mag=abs(rd) / k)]


def round_notes(inp, team, cutoff_day, ref_day):
    """ROUND_LEAN: the team's maps over the last round_tendencies.WINDOW_DAYS run long or short
    for their map odds (over 21.5), or it wins few / many rounds in its losses, by a shrunk lean
    past round_tendencies.FLAG (the only two round gaps that carried forward in the walk-forward,
    module docstring). One note a lean; each sentence states its sample. Maps before the cutoff
    day only; never about a pair."""
    t = inp.round_tendency(team, cutoff_day)
    if not t or not t["flags"]:
        return []
    out, s = [], t["all"]
    last = max((r[0] for r in inp.prior_maps(team, cutoff_day)), default=cutoff_day)
    for stat, text in zip(t["flags"], RT.sentences(t)):
        lean = t["lean"][stat]
        head, _, rest = text.partition(" Allowing")
        vals = {"stat": stat, "lean": lean[0], "raw_gap": lean[1], "n_eff": lean[2], "window_days": t["window_days"]}
        if stat == "over":
            vals.update(maps=s["n"], over=s["over"], over_exp=s["over_exp"], rounds=s["rounds"], rounds_exp=s["rounds_exp"])
            mag = abs(lean[0]) * 10
        else:
            vals.update(losses=s["losses"], rl=s["rl"], rl_exp=s["rl_exp"])
            mag = abs(lean[0])
        out.append(_note("ROUND_LEAN", team, head,
                         f"Allowing{rest} · S/A maps in the data, last {t['window_days']} days · expected = what "
                         "the map odds alone give · gaps in markets, do your own research", vals, last, ref_day,
                         source="events", mag=mag))
    return out


def _team_candidates(inp, team, cutoff, match_day, event, opp=None):
    c = NF.cutoff_of(cutoff)
    cday = c.date()
    ref = cday
    md = match_day or cday
    ev = _event_of(inp, team, md, event, opp)
    return (schedule_notes(inp, team, cday, md, event, ref)
            + tenure_notes(inp, team, cday, ref) + fact_notes(inp, team, c, ref)
            + home_notes(inp, team, ev, opp, ref) + overtime_notes(inp, team, cday, md, ev, ref)
            + momentum_notes(inp, team, cday, md, ev, ref) + round_notes(inp, team, cday, ref))


def _rank(cands, side_of):
    return sorted(cands, key=lambda n: (n["rank"], side_of(n), -n["_mag"], n["id"]))


def _select(cands, cap, side_of):
    out, per, seen = [], defaultdict(int), set()
    for n in _rank(cands, side_of):
        if n["id"] in seen:
            raise AssertionError(f"duplicate note {n['id']} ({n['rule']}, {n['team_scope']})")
        seen.add(n["id"])
        k = (n["rule"], n["team_scope"])
        if per[k] >= CONFIG["max_per_rule_team"]:
            continue
        per[k] += 1
        out.append(n)
    kept = out[:cap]
    for n in kept:
        n.pop("_mag", None)
    return kept, len(out) - len(kept)


def freshness(inp, cutoff, scope=None):
    """notes_freshness over the scope teams (default: teams with a fixture in
    the next CONFIG['scope_days'] days of the cutoff)."""
    c = NF.cutoff_of(cutoff)
    day = c.date()
    if scope is None:
        hi = day + timedelta(days=CONFIG["scope_days"])
        scope = sorted({t for d, _, a, b in inp.fixtures if day <= _d(d) <= hi for t in (a, b)})
    newest = {}
    for f in inp.form + inp.news:
        t = NF.parse_ts(f["observed_at"])
        if f["team"] in scope and t < c and (f["team"] not in newest or t > newest[f["team"]]):
            newest[f["team"]] = t
    ages = [(day - t.date()).days for t in newest.values()]
    oldest = max(ages) if ages else None
    live = len(NF.live_form(inp.form, c)) + len(NF.live_news(inp.news, c))
    return {"as_of": day.isoformat(), "facts_updated_at": inp.facts_updated_at,
            "oldest_fact_age_days": oldest,
            "stale": inp.facts_updated_at is None or oldest is None or oldest > CONFIG["stale_after_days"],
            "stale_after_days": CONFIG["stale_after_days"], "scope_teams": len(scope),
            "teams_with_no_facts": sorted(t for t in scope if t not in newest), "facts_live": live}


# ---- the fact sheet: the numbers behind the notes, always filled ------------
def team_sheet(inp, team, cutoff, match_day):
    """What a reader wants on one team whether or not a rule fired: last
    series, schedule load, streak and last ten, the five and its tenure, and
    any web form facts. Same cutoff rules as the notes (leakage test 8)."""
    c = NF.cutoff_of(cutoff)
    cday = c.date()
    rows = inp.prior(team, cday)
    out = {"team": team, "series": len(rows), "last": None, "load": {"d14": 0, "d30": 0},
           "form": None, "roster": None, "players": []}
    if rows:
        d, ev, stage, opp, won, score = rows[-1]
        out["last"] = {"date": d.isoformat(), "event": ev, "stage": stage, "opp": opp, "won": won,
                       "score": score, "days": (match_day - d).days}
        out["load"] = {k: sum(1 for r in rows if (match_day - r[0]).days <= n) for k, n in (("d14", 14), ("d30", 30))}
        n = 0
        for r in reversed(rows):
            if r[4] != rows[-1][4]:
                break
            n += 1
        ten = rows[-10:][::-1]
        out["form"] = {"streak": {"result": "W" if rows[-1][4] else "L", "n": n},
                       "last10": "".join("W" if r[4] else "L" for r in ten),
                       "w10": sum(1 for r in ten if r[4]), "l10": sum(1 for r in ten if not r[4])}
    tn = inp.tenure_live if cday >= inp.as_of else inp.tenure_hist
    s = tn.state(team, cday)
    if s["five"]:
        since, broke, at_least = five_run(tn, team, cday, set(s["five"]))
        starts = {p: v[0] for p, v in s["starts"].items() if v[1] and v[0]}
        newest = max(starts.values()) if starts else None
        out["roster"] = {"five": [inp.player(p) for p in s["five"]],
                         "together_since": since.isoformat() if since else None,
                         "days_together": (cday - since).days if since else None, "at_least": at_least,
                         "newest": [inp.player(p) for p, st in sorted(starts.items()) if st == newest],
                         "newest_since": newest, "stand_ins": [inp.player(p) for p in s["stand_ins"]],
                         "lineups_thru": s["thru"]}
    elif s["why"]:
        out["roster"] = {"five": None, "why": s["why"], "lineups_thru": s["thru"]}
    # the Liquipedia squad state for this fixture (roster_state.py, as of the match day)
    rs = inp.roster_state.get(f"{match_day.isoformat()}|{team}")
    if rs:
        out.setdefault("roster", None)
        out["roster"] = dict(out["roster"] or {}, state={
            "as_of": rs["a"], "series_together": rs["t"][0], "maps_together": rs["t"][1],
            "last_move": rs["c"], "days_since_move": rs["d"],
            "moves": [{"date": d, "player": p, "move": k} for d, p, k in rs["m"]]})
    for (t, player), f in sorted(NF.live_form(inp.form, c).items()):
        if t == team:
            out["players"].append({"player": player, "rating_last30": f["rating_last30"],
                                   "rating_baseline": f["rating_baseline"], "baseline": f["baseline"],
                                   "delta": round(f["rating_last30"] - f["rating_baseline"], 2),
                                   "maps_last30": f["maps_last30"], "observed_at": f["observed_at"][:10],
                                   "source": f["source"], "source_url": f["source_url"]})
    return out


def h2h_sheet(inp, a, b, cutoff_day, match_day):
    """The pair's meetings before the cutoff, from a's side."""
    x, y = sorted((a, b))
    rows = [r for r in inp.h2h.get((x, y), []) if r[0] < cutoff_day]
    flip = lambda sc: "-".join(reversed(sc.split("-"))) if sc else sc
    recent = [{"date": d.isoformat(), "event": ev, "stage": st, "winner": w,
               "score": sc if a == x else flip(sc), "days": (match_day - d).days}
              for d, ev, st, w, sc in rows[::-1][:5]]
    return {"meetings": len(rows), "record": {a: sum(1 for r in rows if r[3] == a), b: sum(1 for r in rows if r[3] == b)},
            "recent": recent}


def _limit(limit, default):
    if limit is None:
        return default
    if not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= 24:
        raise NotesError("BAD_REQUEST", "limit must be an integer from 1 to 24.", field="limit", value=limit)
    return limit


# ---- the tool interface ----------------------------------------------------
def _resolve(inp, team):
    if team in inp.team_set:
        return team
    low = {t.lower(): t for t in inp.teams}
    if str(team).lower() in low:
        return low[str(team).lower()]
    if str(team).lower().strip() in inp.aliases:
        return inp.aliases[str(team).lower().strip()]
    norm = {re.sub(r"[^a-z0-9]", "", t.lower()): t for t in inp.teams}
    k = re.sub(r"[^a-z0-9]", "", str(team).lower())
    if k in norm:
        return norm[k]
    close = difflib.get_close_matches(str(team), inp.teams, n=5, cutoff=0.5)
    close += [t for t in inp.teams if k and k in re.sub(r"[^a-z0-9]", "", t.lower()) and t not in close]
    raise NotesError("UNKNOWN_TEAM", f"No team named {team!r} in the bundle.", team=team,
                     close_matches=close[:5])


def _clamp(cutoff, md):
    """A series played on md sees nothing from md on, whatever asof says
    (an unplayed fixture dated in the past must not read later results)."""
    if md is not None and md < NF.cutoff_of(cutoff).date():
        return md.isoformat()
    return cutoff


def _cutoff(inp, asof):
    if asof == "latest":
        return inp.live_cutoff
    try:
        NF.cutoff_of(asof)
    except (ValueError, TypeError):
        raise NotesError("BAD_DATE", "asof_date must be YYYY-MM-DD, YYYY-MM-DDTHH:MM:SSZ or 'latest'.",
                         field="asof_date", value=asof)
    return asof


def _day(value, field):
    if value is None:
        return None
    try:
        return _d(value)
    except (ValueError, TypeError):
        raise NotesError("BAD_DATE", f"{field} must be YYYY-MM-DD.", field=field, value=value)


def _envelope(ok=True, **kw):
    return {"tool": TOOL_NAME, "tool_version": TOOL_VERSION, "note_schema": NOTE_SCHEMA, "ok": ok, **kw}


def _fail(e):
    return _envelope(False, error=e.payload())


def _matchup(inp, team_a, team_b, asof, match_day=None, event=None, limit=None):
    a, b = _resolve(inp, team_a), _resolve(inp, team_b)
    if a == b:
        raise NotesError("SAME_TEAM", "team_a and team_b are the same team.", team=a)
    cutoff = _cutoff(inp, asof)
    cday = NF.cutoff_of(cutoff).date()
    md = _day(match_day, "match_day") or cday
    cutoff = _clamp(cutoff, md)
    cday = NF.cutoff_of(cutoff).date()
    cands = (_team_candidates(inp, a, cutoff, md, event, b) + h2h_notes(inp, a, b, cday, cday, md)
             + _team_candidates(inp, b, cutoff, md, event, a))
    side = {a: 0, b: 2}
    notes, omitted = _select(cands, _limit(limit, CONFIG["max_matchup_notes"]),
                             lambda n: 1 if n["scope"] == "matchup" else side[n["team_scope"]])
    sheet = {"a": team_sheet(inp, a, cutoff, md), "b": team_sheet(inp, b, cutoff, md),
             "h2h": h2h_sheet(inp, a, b, cday, md)}
    return _envelope(team_a=a, team_b=b, asof_date=asof, match_day=md.isoformat(), event=event,
                     notes=notes, omitted=omitted, sheet=sheet, freshness=freshness(inp, cutoff, [a, b]),
                     counted_in_win_probability=False)


def get_notes(team_a, team_b, asof_date, bundle, match_day=None, event=None, limit=None):
    """Notes for one matchup (contract: docs/site/notes-contracts.md section 3);
    limit = most notes kept (default CONFIG["max_matchup_notes"], 1-24)."""
    try:
        return _matchup(inputs_of(bundle), team_a, team_b, asof_date, match_day, event, limit)
    except NotesError as e:
        return _fail(e)


def get_notes_batch(matchups, asof_date, bundle):
    """get_notes for each {"team_a", "team_b", "match_day"?, "event"?}; one bad
    matchup is an error in its slot, the rest still return."""
    try:
        inp = inputs_of(bundle)
    except NotesError as e:
        return _fail(e)
    results = []
    for m in matchups or []:
        try:
            results.append(_matchup(inp, m.get("team_a"), m.get("team_b"), m.get("asof_date", asof_date),
                                    m.get("match_day"), m.get("event"), m.get("limit")))
        except NotesError as e:
            results.append(_fail(e))
    return _envelope(results=results)


def team_notes(team, asof_date, bundle, match_day=None, event=None, limit=None):
    """Team-scoped notes (the team page): schedule, tenure, form, news."""
    try:
        inp = inputs_of(bundle)
        t = _resolve(inp, team)
        cutoff = _cutoff(inp, asof_date)
        cday = NF.cutoff_of(cutoff).date()
        md = _day(match_day, "match_day") or cday
        cutoff = _clamp(cutoff, md)
        cday = NF.cutoff_of(cutoff).date()
        notes, omitted = _select(_team_candidates(inp, t, cutoff, md, event),
                                 _limit(limit, CONFIG["max_team_notes"]), lambda n: 0)
        return _envelope(team=t, asof_date=asof_date, match_day=md.isoformat(), event=event, notes=notes,
                         omitted=omitted, sheet=team_sheet(inp, t, cutoff, md), freshness=freshness(inp, cutoff, [t]),
                         counted_in_win_probability=False)
    except NotesError as e:
        return _fail(e)


def dumps(obj):
    """The canonical serialisation (what the determinism test diffs)."""
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def main(argv=None):
    ap = argparse.ArgumentParser(description="Matchup notes for two teams (or one with --team-only).")
    ap.add_argument("--a", required=True, help="team A (bundle name; close matches are suggested)")
    ap.add_argument("--b", help="team B")
    ap.add_argument("--date", default="latest", help="asof: YYYY-MM-DD, YYYY-MM-DDTHH:MM:SSZ or latest")
    ap.add_argument("--match-day", help="day the series is played (default: the asof day)")
    ap.add_argument("--event", help="the series' event name (suppresses same-event short rest)")
    ap.add_argument("--bundle", default=os.path.join(paths.VIEWER, "data-bundle.json"))
    ap.add_argument("--team-only", action="store_true", help="team notes for --a only")
    args = ap.parse_args(argv)
    if not os.path.exists(args.bundle):
        print(dumps(_fail(NotesError("MISSING_FIELDS", f"No bundle at {args.bundle}; build it with "
                                     "python viewer/build_bundle.py viewer/data-bundle.json", fields=["notes"]))))
        return 2
    with open(args.bundle, encoding="utf-8") as f:
        bundle = json.load(f)
    if args.team_only or not args.b:
        out = team_notes(args.a, args.date, bundle, args.match_day, args.event)
    else:
        out = get_notes(args.a, args.b, args.date, bundle, args.match_day, args.event)
    print(json.dumps(out, indent=1, sort_keys=True, ensure_ascii=False))
    return 0 if out["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
