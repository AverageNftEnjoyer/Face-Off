#!/usr/bin/env python3
"""
notes_data.py -- the bundle's `notes` section (docs/site/bundle-schema.md, "notes"):
the inputs the notes engine (insights/notes.py) reads, the web facts, the
freshness signal, and the notes pre-rendered for every team page and every
event match. Called by build_bundle.py; reads data files, so it is the I/O
half of the notes feature (notes.py itself reads nothing).

Inputs (all point-in-time filtered by the engine, never here):
  series    data/matches.json (S/A), one row per series with its stage
  maps      round scores of each map at a tracked S/A event (the bundle's events)
  team_geo / event_info  team location / region, event type / country (infoboxes)
  lineups   data/lineups.json (who played each series) + Liquipedia squads
            (data/event_lineups.json) for tenure.py
  overrides data/roster_overrides.json (the engine reads them only for the present)
  facts     data/notes_facts.json, cleaned again (frozen: its web-search fetcher was retired on
            2026-11-11; notes_facts.FACT_MAX_AGE_DAYS keeps old facts off the "latest" notes)

Nothing is pre-rendered: the page asks api/notes_api.py for the notes it
shows, and that endpoint runs notes.get_notes on this snapshot (written to
viewer/notes-inputs.json, versioned by inputs_version; decision record:
docs/site/notes-contracts.md section 4).
"""
import json
import os
import re
import shutil
import sys
from collections import defaultdict
from datetime import date, timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402

import backtest as bt  # noqa: E402
import lineup_features as LF  # noqa: E402
import notes as NT  # noqa: E402
import notes_facts as NF  # noqa: E402

FACTS_PATH = os.path.join(paths.DATA, "notes_facts.json")
SUMMARIES_PATH = os.path.join(paths.DATA, "notes_summaries.json")
# AI pre-match reads written by an older prompt (insights/notes_summarize.PROMPT_VERSION) restated the
# page's own numbers: they are not shown (the page falls back to its plain text) until they are rewritten
MIN_READ_PROMPT = 4
def _load(path, default):
    if not os.path.exists(path):
        return default
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _norm(s):
    return re.sub(r"[^a-z0-9]", "", str(s).lower())


def series_rows(matches, events):
    """[date, event, stage, team_a, team_b, winner, score] for every S/A
    series; the stage comes from the tracked event listing the series (2026
    events; older series have none)."""
    stage_of = {}
    for e in events:
        for m in e["matches"]:
            if m.get("t1") and m.get("t2") and m.get("day"):
                stage_of.setdefault((m["day"], frozenset((m["t1"], m["t2"]))), []).append((e["name"], m.get("stage")))
    rows = []
    for m in sorted(matches, key=lambda m: (m["date"], m["team_a"], m["team_b"])):
        got = stage_of.get((m["date"], frozenset((m["team_a"], m["team_b"]))), [])
        st = next((s for name, s in got if name == m["event"]), got[0][1] if len(got) == 1 else None)
        rows.append([m["date"], m["event"], st, m["team_a"], m["team_b"], m["winner"], bt.actual_scoreline(m)])
    return rows


TRACKED_TIERS = ("S", "A")     # map rows come from these tiers, like the series (data/matches.json)
_MAX_TEXT = 80                  # longest scraped location / region / country / type / map name kept


def _txt(v):
    """A scraped infobox string, trimmed (untrusted data: plain text only, capped)."""
    return " ".join(str(v or "").split())[:_MAX_TEXT]


_VCODE = "0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ"   # publish._VCODE


def _map_chance(pred, mp, codes):
    """t1's pre-match chance on map `mp` from the match's own call (point in time: the call is
    made from data before the match day): the raw BO3 pool parameter (pred.lp in v4,
    legacy pred.pm, keyed by DATA.vmaps code), else the raw veto slot (ls, legacy vp),
    else None. The diagnostic baseline stays separate from published marginals."""
    if not isinstance(pred, dict):
        return None
    # Round-tendency baselines retain their original raw BO3 map model. Published
    # map marginals have different calibration and reach-conditioning semantics.
    pm = pred.get("lp") or pred.get("pm") or {}
    c = codes.get(mp)
    q = pm.get(c) if c is not None else None
    if q is None and mp in (pred.get("vm") or []):
        vp = pred.get("ls") or pred.get("vp") or []
        i = pred["vm"].index(mp)
        q = vp[i] if i < len(vp) else None
    ok = isinstance(q, (int, float)) and not isinstance(q, bool) and 0 < q < 1
    return round(float(q), 4) if ok else None


def map_rows(events, vmaps=None):
    """[date, event, t1, t2, map, s1, s2, p1] for every map with round scores of a finished
    series between two named teams at a tracked S/A event (collectors/events.py map rows;
    forfeits and maps without round data have s1 / s2 None and are skipped); p1 is t1's
    point-in-time chance on that map from the match's own call (_map_chance; None without
    one), read only by insights/round_tendencies.py. Date order; a day's maps keep the event's
    match order and play order. Grows per map played at a tracked event (~2,500 a year,
    ~95 KB a year packed; published in the quarter shards)."""
    codes = {m: _VCODE[i] for i, m in enumerate(vmaps or []) if i < len(_VCODE)}
    rows = []
    for e in events:
        if e.get("tl") not in TRACKED_TIERS:
            continue
        for m in sorted(e.get("matches") or [], key=lambda m: (m.get("day") or "", m.get("when") or "")):
            if not (m.get("finished") and m.get("t1") and m.get("t2") and _day(m.get("day"))):
                continue
            for x in m.get("maps") or []:
                s1, s2 = x.get("s1"), x.get("s2")
                ok = all(isinstance(v, int) and not isinstance(v, bool) and 0 <= v <= 99 for v in (s1, s2))
                if ok and s1 != s2 and x.get("map"):
                    rows.append([m["day"], e["name"], m["t1"], m["t2"], _txt(x["map"]), s1, s2,
                                 _map_chance(m.get("pred"), x["map"], codes)])
    return sorted(rows, key=lambda r: r[0])     # stable: same-day rows keep their order


def team_geo(data_teams, teams):
    """team -> [location, region] from the team's Liquipedia infobox (build_viewer's
    data.teams), for teams that give either. Grows per team (~40 bytes each)."""
    if not isinstance(data_teams, dict):
        return {}
    out = {}
    for t in sorted(data_teams):
        rec = data_teams[t] if isinstance(data_teams[t], dict) else {}
        loc, reg = _txt(rec.get("location")), _txt(rec.get("region"))
        if t in teams and (loc or reg):
            out[t] = [loc, reg]
    return out


def event_info(events):
    """event name -> [type, country] from each tracked event's infobox (any tier: a series'
    event is looked up by name). Grows per tracked event (this calendar year's, ~50 bytes each)."""
    out = {}
    for e in events:
        typ, country = _txt(e.get("type")), _txt(e.get("country"))
        if e.get("name") and (typ or country):
            out.setdefault(e["name"], [typ, country])
    return dict(sorted(out.items()))


def live_cutoff(as_of, facts):
    """The information cutoff of 'now': the start of as_of, or just after the
    last fact run when that is later (facts observed at a run are visible)."""
    c = NF.cutoff_of(as_of.isoformat())
    up = facts.get("updated_at")
    if up:
        c = max(c, NF.parse_ts(up) + timedelta(seconds=1))
    return NF.fmt_ts(c)


def tenure_squads(squads, lineups, overrides):
    """The Liquipedia squad spells insights/tenure.py can ever read, in their order.
    Tenure asks a team's squad only about players in that team's lineup rows
    (or its hand-entered overrides), and only on a day after some readable row,
    so a spell of a player never fielded by the team, or one that ended by the
    first lineup in the data, never decides anything: dropping them leaves every
    note identical. Grows per team and per player it has fielded (all squad
    history before the lineup data, back to 2017, is gone: ~220 KB -> ~26 KB)."""
    seen, first = defaultdict(set), []
    for key, rec in lineups.items():
        dt, a, b = key.split("|", 2)
        for side, team in (("a", a), ("b", b)):
            if rec.get(side):
                seen[team].update(_norm(p) for p in rec[side])
                first.append(_day(dt))
    for o in overrides or ():
        seen[o["team"]].update(_norm(p) for p in o["players"])
        first.append(_day(o["from"]))
    start = None if None in first else min(first, default=None)   # unparsable: prune no end date

    def ended(r):
        end = _day(r[2]) if len(r) > 2 and r[2] else None
        return start is not None and end is not None and end <= start

    out = {}
    for team, spells in squads.items():
        keep = [r for r in spells if not r or _norm(r[0]) in seen.get(team, ()) and not ended(r)]
        if keep:
            out[team] = keep
    return out


def _day(s):
    try:
        return date.fromisoformat(str(s))
    except ValueError:
        return None


def section(as_of, matches, events, data_teams, players, fixtures, lineups, squads, overrides, facts,
            aliases=None, vmaps=None):
    """The engine half of the `notes` section from already-loaded inputs (no
    I/O; evaluation/leakage_check.py rebuilds it from scrambled copies)."""
    teams = sorted(set(data_teams) | {t for m in matches for t in (m["team_a"], m["team_b"])})
    names = {}
    for pid, p in sorted(players.items()):
        names.setdefault(_norm(p.get("id") or pid), p.get("id") or pid)
    form, news, bad = NF.clean(facts, set(teams))
    if bad:
        print(f"notes: {len(bad)} malformed facts dropped: {bad[:3]}")
    return {
        "schema": {"note": NT.NOTE_SCHEMA, "fact": NF.FACT_SCHEMA, "inputs": NT.INPUTS_SCHEMA},
        "tool_version": NT.TOOL_VERSION,
        "as_of": as_of.isoformat(),
        "live_cutoff": live_cutoff(as_of, facts),
        "config": dict(NT.CONFIG),
        "rules": list(NT.RULES),
        "inputs": {
            "series": series_rows(matches, events),
            "lineups": {k: [v.get("a"), v.get("b")] for k, v in sorted(lineups.items())},
            "squads": tenure_squads(squads, lineups, overrides), "overrides": overrides,
            "teams": teams, "names": names,
            # short names a caller may use ("nip", "9z"): alias -> team, from data/team_aliases.json
            "aliases": {k: t for t, ks in sorted((aliases or {}).items()) if t in teams for k in ks},
            "fixtures": [[f["day"], f["event"], f["team_a"], f["team_b"]] for f in fixtures if f.get("day")],
            # each fixture side's roster state as of its day (roster_state.py, display
            # context): "day|team" -> {t: [series, maps] this five together, a: as-of,
            # c: last squad move, d: days since, n, m: recent moves}
            "roster_state": {f"{f['day']}|{f[k]}": f["roster_state"][s]
                             for f in fixtures if f.get("day") and f.get("roster_state")
                             for k, s in (("team_a", "a"), ("team_b", "b")) if f["roster_state"].get(s)},
            # round scores of every map at a tracked S/A event, with t1's map chance
            # (OVERTIME, MOMENTUM, ROUND_LEAN; growth: map_rows)
            "maps": map_rows(events, vmaps),
            # team -> [location, region]; event -> [type, country] (HOME_CROWD; growth: team_geo, event_info)
            "team_geo": team_geo(data_teams, set(teams)),
            "event_info": event_info(events),
        },
        "facts": {"fact_schema": NF.FACT_SCHEMA, "updated_at": facts.get("updated_at"), "form": form, "news": news},
    }


def load_inputs(facts_path=None):
    """(matches, lineups, squads, overrides, facts) from data/."""
    matches = bt.load_matches()
    lineups = _load(os.path.join(paths.DATA, "lineups.json"), {}).get("lineups", {})
    squads = _load(os.path.join(paths.DATA, "event_lineups.json"), {}).get("squads", {})
    overrides = [{"team": o["team"], "kind": o["kind"], "from": str(o["from"]),
                  "players": list(o["players"])} for o in LF.load_overrides()]
    facts = _load(facts_path or FACTS_PATH, {"fact_schema": NF.FACT_SCHEMA, "updated_at": None,
                                             "form": [], "news": []})
    return matches, lineups, squads, overrides, facts


def build(data, fixtures, facts_path=None):
    """The bundle's `notes` section. `data`/`fixtures` are the bundle's own."""
    as_of = bt._d(data["as_of"])
    matches, lineups, squads, overrides, facts = load_inputs(facts_path)
    aliases = _load(os.path.join(paths.DATA, "team_aliases.json"), {}).get("aliases", {})
    sec = section(as_of, matches, data["events"], data["teams"], data["players"], fixtures,
                  lineups, squads, overrides, facts, aliases, data.get("vmaps"))
    fx = sec["inputs"]["fixtures"]
    b = {"notes": sec}
    inp = NT.inputs_of(b)
    cut = sec["live_cutoff"]
    sec["freshness"] = NT.freshness(inp, cut)
    # team pages count rest to the team's next fixture within next_match_days
    nxt = {}
    hi = (as_of + timedelta(days=NT.CONFIG["next_match_days"])).isoformat()
    for d, ev, a, bb in sorted(fx):
        if as_of.isoformat() <= d <= hi:
            nxt.setdefault(a, {"day": d, "event": ev, "opp": bb})
            nxt.setdefault(bb, {"day": d, "event": ev, "opp": a})
    sec["next"] = {t: nxt[t] for t in sorted(nxt) if t in data["teams"]}
    # AI summaries of the model's calls (insights/notes_summarize.py), for this build's matches
    ids = {m["id"] for e in data["events"] for m in e["matches"]}
    store = _load(SUMMARIES_PATH, {}) or {}
    sums, recs = store.get("summaries") or {}, store.get("recaps") or {}
    sec["summaries"] = {k: {f: v[f] for f in ("headline", "summary", "favourite", "win_prob_a", "team_a", "team_b",
                                               "model", "generated_at")}
                        | {f: v[f] for f in ("keys", "underdog_path", "underdog", "bo") if v.get(f)}
                        for k, v in sorted(sums.items()) if k in ids and int(v.get("prompt_v") or 0) >= MIN_READ_PROMPT}
    sec["recaps"] = {k: {f: v[f] for f in ("headline", "summary", "winner", "result", "model", "generated_at")}
                     for k, v in sorted(recs.items()) if k in ids}
    sec["inputs_version"] = inputs_version(sec)
    return sec


def inputs_version(sec):
    """sha1-12 of the snapshot's canonical JSON (its id in every notes URL)."""
    return NT.snapshot_version(sec)


def _canon(o):
    return json.dumps(o, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def write_inputs(sec, path):
    """The snapshot api/notes_api.py serves from (canonical JSON, one line), its
    series and lineups packed (notes.pack_inputs; the endpoint unpacks them).
    Local and in the function bundle only; it is published split (write_shards)."""
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(_canon(NT.pack_inputs(sec)))


SHARD_MAX_BYTES = 500 * 1024    # CLAUDE.md's lazy-file ceiling; growth: notes.shard_inputs


def write_shards(sec, root):
    """The published copy of the snapshot: root/<inputs_version>/core.json plus one
    <YYYY>q<N>.json per quarter of series and lineups (notes.shard_inputs); other
    versions (and the old one-file inputs-<v>.json) are deleted. The endpoint falls
    back to it when its function bundle lacks viewer/notes-inputs.json. A file over
    SHARD_MAX_BYTES fails the build. -> {"version", "files", "bytes", "largest"}."""
    ver = sec["inputs_version"]
    core, shards = NT.shard_inputs(sec)
    blobs = {"core": _canon(core)} | {n: _canon(sh) for n, sh in shards.items()}
    sizes = {n: len(txt.encode("utf-8")) for n, txt in blobs.items()}
    big = [n for n, b in sizes.items() if b > SHARD_MAX_BYTES]
    if big:
        raise SystemExit(f"notes/{ver}/{big[0]}.json is {sizes[big[0]] // 1024} KB, over the "
                         f"{SHARD_MAX_BYTES // 1024} KB file ceiling: shard it finer (notes.shard_inputs)")
    os.makedirs(root, exist_ok=True)
    for old in os.listdir(root):
        if old != ver:
            p = os.path.join(root, old)
            shutil.rmtree(p) if os.path.isdir(p) else os.remove(p)
    d = os.path.join(root, ver)
    os.makedirs(d, exist_ok=True)
    for old in os.listdir(d):
        if old[:-len(".json")] not in blobs:
            os.remove(os.path.join(d, old))
    for n, txt in blobs.items():
        with open(os.path.join(d, f"{n}.json"), "w", encoding="utf-8", newline="\n") as f:
            f.write(txt)
    return {"version": ver, "files": len(sizes), "bytes": sum(sizes.values()), "largest": max(sizes.values())}


def page_payload(section):
    """What the page inlines (NOTES): no notes, only what it needs to ask
    the endpoint for them (snapshot version, freshness, next fixtures)."""
    return {"v": section["inputs_version"], "as_of": section["as_of"], "freshness": section["freshness"],
            "next": section.get("next") or {}, "api": "/api/notes_api", "sum": section.get("summaries") or {},
            "recap": section.get("recaps") or {}}
