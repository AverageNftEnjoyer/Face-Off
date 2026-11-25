#!/usr/bin/env python3
"""
major_data.py -- the Major section's data (docs/major/data-contract.md).

`build(events, epairs, teams, rflags, as_of, newcomer)` runs inside build_viewer.build_data,
after every call is made: for each Valve Major in the window (events.discover `major`), one
object per stage (seeds, records, Difficulty Score, the Bo rule table, rounds with each
match's published call, the stage's pair grid, the Swiss simulation of model/swiss.py) and
one per event (stages, streams, Pick'Em rules, the event simulation). It only reads numbers
the build already published; it computes no prediction of its own. lazy_shards.major_shards
moves the result out of the page into major/<v>/<file>.json and leaves the index DATA.major.

Growth: per Major (2-3 in the window), one event file and one file per stage (4), each bounded
by a stage's 16 teams / 33 series and a 16 x 16 grid, plus the simulation (fixed size, SIM).

USAGE (repo root):  python viewer/major_data.py --fixture DIR   (display fixtures from the bundle)
Stdlib only.
"""
import hashlib
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402,F401  (puts every code folder on sys.path)

try:
    import swiss  # noqa: E402  (model/swiss.py, the SIM agent's Swiss simulator; optional)
except ImportError:
    swiss = None

SCHEMA = 1
DEC = 4          # decimals of the grid chances

# Pick'Em scoring as data (spec section 2): the Budapest 2025 / Cologne 2026 format, unverified for
# Singapore until Valve publishes it (spec Q9). A rule change is an edit of this constant.
PICKEM_RULES = {
    "verified": False, "source": "Budapest 2025 / Cologne 2026 format (docs/major/spec.md section 2)",
    "swiss": {"slots": [{"k": "30", "n": 2, "hit": ["3-0"]},
                        {"k": "adv", "n": 6, "hit": ["3-1", "3-2"]},
                        {"k": "03", "n": 2, "hit": ["0-3"]}],
              "challenge": 5},
    "playoffs": {"picks": {"Quarterfinal": 4, "Semifinal": 2, "Grand final": 1},
                 "challenges": {"Quarterfinal": 2, "Semifinal": 1, "Grand final": 1}},
    "coin": {"Bronze": 1, "Silver": 4, "Gold": 8, "Diamond": 11},
}

# Major-only display aliases, dated by hand: the name and / or logo a team plays one Major under, shown only
# in the #major section (stages, Pick'Em, bracket, matchup dialog, simulator). The team's identity (its name
# in the data, Elo, every prediction, its team page and every other view) is unchanged: this is display only.
# event slug -> {team as in the data -> {"name": shown name (optional), "logo": a file under
# data/raw/media/teams/, "source", "added"}}. Growth: per Major, a handful of teams at most; inlined in the
# DATA.major index (~100 bytes a team) by lazy_shards.major_shards, the logo published as img/<hash>.png.
DISPLAY_ALIASES = {
    "pgl-major-singapore-2026": {
        "BC.Game Esports": {
            "name": "GOSH", "logo": "data/raw/media/teams/gosh.png",
            "source": "https://liquipedia.net/commons/images/d/d5/GOSH_allmode.png "
                      "(the icon Liquipedia's PGL/2026/Singapore page shows for the team)",
            "added": "2026-11-17"},
        "Imperial Esports": {
            "logo": "data/raw/media/teams/imperial-esports-2022.png",
            "source": "https://liquipedia.net/commons/images/9/93/Imperial_Esports_2022_allmode.png "
                      "(the icon Liquipedia's PGL/2026/Singapore page shows for the team)",
            "added": "2026-11-17"},
    },
}
_ALIAS_LOGO = re.compile(r"^data/raw/media/teams/[a-z0-9][a-z0-9._-]*\.(png|jpe?g|svg|webp)$")


def display_aliases(logo_url, majors_=None, aliases=None):
    """{event slug: {team: {"n": shown name, "lg": logo url}}} for the DATA.major index, from
    DISPLAY_ALIASES; logo_url maps a repo-relative image to its published url (ImageWriter.url).
    Only events in `majors_` (the Majors in the index) when given; a missing or badly named
    logo file is skipped with a warning (the team keeps its own logo)."""
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    out = {}
    for ev, teams in (DISPLAY_ALIASES if aliases is None else aliases).items():
        if majors_ is not None and ev not in majors_:
            continue
        for t, a in teams.items():
            row = {}
            if a.get("name"):
                row["n"] = str(a["name"])
            p = a.get("logo")
            if p and _ALIAS_LOGO.match(p) and os.path.exists(os.path.join(root, p)):
                row["lg"] = logo_url(p)
                # the logo's main colour (team_colors, as for every team), so the matchup dialog's
                # team colours follow the logo shown
                import team_colors as TC
                c = TC.logo_colors(os.path.join(root, p))[0] if p.endswith(".png") else None
                if c:
                    row["c"] = c
            elif p:
                print(f"::warning::major_data: alias logo for {t!r} at {ev} skipped: {p!r}", file=sys.stderr)
            if row:
                out.setdefault(ev, {})[t] = row
    return out


_POOL = {"High": 0, "Mid": 1, "Low": 2}


def majors(events):
    """The events that get a Major section: Valve Majors (publishertier=Major) with stage pages."""
    return [e for e in events if e.get("major") and e.get("stages")]


def stage_status(st, as_of):
    if st["end"] and st["end"] < as_of:
        return "finished"
    return "upcoming" if not st["start"] or st["start"] > as_of else "live"


def round_pool(stage_name):
    """(round number, record group "W-L") of a Swiss match from its stage label ("Stage 1 Round 3 Mid"):
    round r's High / Mid / Low groups carry r-1 wins / an even record / r-1 losses; round 4's High is
    2-1, Low 1-2; round 5 (one group) 2-2. (None, None) for a label without a round."""
    m = re.search(r"\bRound (\d+)(?:\s+(High|Mid|Low))?\b", stage_name or "")
    if not m:
        return None, None
    r, g = int(m.group(1)), m.group(2)
    played = r - 1
    if g is None:   # one group: everybody on the same record (round 1: 0-0, round 5: 2-2)
        return r, f"{played // 2}-{played - played // 2}"
    if played <= 2:
        w = {"High": played, "Mid": played // 2, "Low": 0}[g]
    else:           # round 4: High 2-1, Low 1-2
        w = {"High": 2, "Mid": 1, "Low": 1}[g]
    return r, f"{w}-{played - w}"


def call_of(m):
    """(chance t1 wins at the match's own Bo, its range, its scorelines) from the published call."""
    c = m.get("pred")
    if not c:
        return None, None, None
    bo = m.get("bo") or 3
    if bo == 1:
        return c["pf"][0], (c.get("bf") or [None])[0], None
    if bo == 5:
        return c["pf"][1], (c.get("bf") or [None, None])[1], c.get("s5")
    return c["p"], c.get("b"), c.get("s")


def _r(x, n=DEC):
    return None if x is None else round(x, n)


def match_row(m, swiss_stage, streams):
    p, b, s = call_of(m)
    row = {"id": m["id"], "t1": m.get("t1"), "t2": m.get("t2"), "bo": m.get("bo"),
           "when": m.get("when"), "day": m.get("day"), "fin": bool(m.get("finished")),
           "w1": m.get("w1", 0), "w2": m.get("w2", 0),
           "maps": [[x["map"], x.get("s1"), x.get("s2")] for x in m.get("maps") or []],
           "win": (1 if m["w1"] > m["w2"] else 2) if m.get("finished") else None}
    if swiss_stage:
        row["pool"] = round_pool(m.get("stage"))[1]
    elif m.get("slot"):
        row["slot"] = m["slot"]
    if p is not None:          # the published numbers as they are (no extra rounding: values never change)
        row["p"] = p
        if b:
            row["b"] = b
        if s:
            row["s"] = s
    if streams.get(m["id"]):
        row["stream"] = streams[m["id"]]
    return row


def prob_fn(grid, calls):
    """prob(a, b, bo) -> P(a beats b) in a best-of-bo: the scheduled match's own call when there is one at
    that Bo (calls: {(t1, t2, bo): p}), else the event grid's a|b entry for the alphabetically first team
    (mirrored for the other), so prob(a, b) + prob(b, a) == 1. A pair with no call: 0.5."""
    def prob(a, b, bo):
        if (a, b, bo) in calls:
            return calls[(a, b, bo)]
        if (b, a, bo) in calls:
            return 1 - calls[(b, a, bo)]
        x, y = sorted((a, b))
        c = grid.get(f"{x}|{y}")
        if not c:
            return 0.5
        q = c["p"] if bo == 3 else c["pf"][0] if bo == 1 else c["pf"][1]
        return q if x == a else 1 - q
    return prob


def swiss_table(seeds, rows, wins):
    """teams rows (seed order) with record, Difficulty Score, status, standing and next match."""
    rec = {t: [0, 0] for t in seeds if t}
    opps = {t: [] for t in seeds if t}
    nxt = {}
    for m in rows:
        a, b = m["t1"], m["t2"]
        if not (a and b):
            continue
        for t in (a, b):
            rec.setdefault(t, [0, 0])
            opps.setdefault(t, [])
        if m["fin"]:
            wa = m["win"] == 1
            rec[a][0 if wa else 1] += 1
            rec[b][1 if wa else 0] += 1
            opps[a].append(b)
            opps[b].append(a)
        else:
            for t in (a, b):
                nxt.setdefault(t, m["id"])
    bh = {t: sum(rec[o][0] - rec[o][1] for o in opps[t]) for t in rec}
    seed_of = {t: i + 1 for i, t in enumerate(seeds) if t}
    order = sorted(rec, key=lambda t: (-(rec[t][0] - rec[t][1]), -rec[t][0], -bh[t], seed_of.get(t, 99), t))
    pos = {t: i + 1 for i, t in enumerate(order)}
    out = []
    # a team that plays the stage but is missing from the page's table goes after the seeds, unseeded
    for t in sorted(t for t in rec if t not in seed_of):
        seeds = seeds + [t]
    for i, t in enumerate(seeds):
        if not t:
            out.append({"n": None, "seed": i + 1})
            continue
        w, l = rec[t]
        out.append({"n": t, "seed": seed_of.get(t), "w": w, "l": l, "bh": bh[t],
                    "st": "adv" if w >= wins else "out" if l >= wins else "alive",
                    "pos": pos[t], "next": nxt.get(t)})
    return out


def grid_of(names, grid, bos):
    """{"t": names, "p1": [[..]], "p3": .., "p5": ..}: P(row beats column), mirrored as prob_fn does."""
    prob = prob_fn(grid, {})
    out = {"t": names}
    for bo in bos:
        out[f"p{bo}"] = [[None if a == b else _r(prob(a, b, bo)) for b in names] for a in names]
    return out


def _seed_int(obj):
    return int(hashlib.sha1(json.dumps(obj, sort_keys=True, separators=(",", ":"),
                                       ensure_ascii=False).encode("utf-8")).hexdigest()[:8], 16)


def _run(fn, *args, what=""):
    try:
        return fn(*args)
    except Exception as ex:     # a broken simulation is reported, never fails the data refresh
        pre = "::warning title=Major simulation::" if os.environ.get("GITHUB_ACTIONS") else "WARNING "
        print(f"{pre}{what}: {type(ex).__name__}: {ex}", file=sys.stderr)
        return None


# ---------------------------------------------------------------- the simulation (model/swiss.py, SIM agent)
# The adapters below turn a stage object (contract 3.2) into swiss.py's own inputs (docs/major/simulation.md):
# state {"teams": seed order, "matches": [{"round", "t1", "t2", "winner"?, "bo"}]}, rules {"wins", "losses",
# "bo": {"default", "decisive"}} read off the stage's Bo table. Each run's seed is a hash of its input, so the
# bundle stays byte-identical for identical data.
def sim_rules(obj):
    r = obj["rules"]
    t = r["bo"]
    return {"wins": r["wins"], "losses": r["losses"],
            "bo": {"default": t.get("1-1", t.get("0-0", 1)), "decisive": t.get("2-2", t.get("2-0", 3))}}


def sim_state(obj):
    matches = []
    for rd in obj["rounds"]:
        for m in rd["m"]:
            if m["t1"] and m["t2"]:
                matches.append({"round": rd["r"], "t1": m["t1"], "t2": m["t2"], "bo": m["bo"],
                                **({"winner": m["t1"] if m["win"] == 1 else m["t2"]} if m["fin"] else {})})
    return {"teams": [t["n"] for t in obj["teams"]], "matches": matches, "rules": sim_rules(obj)}


def stage_sim(obj, prob):
    """The stage's simulation in swiss.stage_file's browser format, or None before it is seeded."""
    if not all(t["n"] for t in obj["teams"]):
        return None
    state = sim_state(obj)
    run = swiss.simulate_stage(state, prob, seed=_seed_int(state), rules=state["rules"])
    return swiss.stage_file(run)


def playoff_sim(obj, last, prob):
    """The 8-team bracket once the last Swiss stage has its 8 qualifiers: seeds in their final standing,
    played matches fixed. -> {"n", "teams": [{team, seed, sf, final, win}], "codes": base64 7-bit codes}."""
    import base64
    q = sorted((t for t in last["teams"] if t.get("st") == "adv"), key=lambda t: t["pos"])
    if len(q) != 8:
        return None
    seeds = [t["n"] for t in q]
    ix = {t: i for i, t in enumerate(seeds)}
    games = [(0, 7), (3, 4), (1, 6), (2, 5)]          # QF in bracket order: 1v8, 4v5 | 2v7, 3v6
    sides = [frozenset(g) for g in games]
    sides += [sides[0] | sides[1], sides[2] | sides[3]]       # semi-finals 4, 5
    sides.append(sides[4] | sides[5])                         # the final 6
    results = {}
    for rd in obj["rounds"]:
        if rd["r"] == "Third-place match":
            continue
        for m in rd["m"]:
            if m["fin"] and m["t1"] in ix and m["t2"] in ix:
                pair = frozenset((ix[m["t1"]], ix[m["t2"]]))
                k = next((k for k, sd in enumerate(sides) if pair <= sd), None)   # the round it was played in
                if k is not None:
                    results[k] = m["t1"] if m["win"] == 1 else m["t2"]
    run = swiss.simulate_playoffs(seeds, prob, seed=_seed_int([seeds, results]), results=results)
    return {"n": run["n"], "teams": [{k: (round(v, 4) if isinstance(v, float) else v) for k, v in t.items()}
                                     for t in run["teams"]],
            "codes": base64.b64encode(bytes(run["codes"][:swiss.SAMPLE_N])).decode("ascii")}


def event_sim(objs, prob):
    """The rest of the Major (projected later stages, the playoffs) from the Swiss stages in order: a seeded
    stage goes in as its state, an unseeded one as its 8 invited teams. None before the first is seeded."""
    stages = []
    for obj in objs:
        names = [t["n"] for t in obj["teams"]]
        if all(names):
            stages.append({"state": sim_state(obj), "rules": sim_rules(obj)})
        elif stages and len([n for n in names if n]) == len(names) // 2 and all(names[:len(names) // 2]):
            stages.append({"invited": names[:len(names) // 2], "rules": sim_rules(obj)})
        else:
            return None
    if not stages:
        return None
    run = swiss.simulate_event(stages, prob, seed=_seed_int(stages))
    return {"n": run["n"], "teams": {t: {k: round(v, 4) for k, v in x.items()} for t, x in run["teams"].items()}}


def build(events, epairs, teams, rflags, as_of, newcomer=lambda t: None):
    """-> {event slug: {"event": event object, "stages": {stage key: stage object}}} (contract 3.1 / 3.2).
    epairs: build_data's event grids; teams: DATA.teams; rflags: roster_flag_data's {"ev": ...};
    newcomer(team) -> prior S/A series when the model's newcomer rule applies, else None."""
    out = {}
    for e in majors(events):
        by_id = {m["id"]: m for m in e["matches"]}
        grid = epairs.get(e["slug"]) or {}
        calls = {}
        for m in e["matches"]:
            p = call_of(m)[0]
            if p is not None and m.get("t1") and m.get("t2"):
                calls[(m["t1"], m["t2"], m.get("bo") or 3)] = p
        prob = prob_fn(grid, calls)
        evflags = (rflags or {}).get("ev", {}).get(e["slug"], {})
        streams = e.get("match_streams") or {}
        stages, metas = {}, []
        for st in e["stages"]:
            ms = sorted((by_id[i] for i in st["ids"] if i in by_id),
                        key=lambda m: (m["day"] or "9999", m["when"] or "", m["id"]))
            sw = st.get("swiss")
            status = stage_status(st, as_of)
            obj = {"v": SCHEMA, "ev": e["slug"], "k": st["k"], "name": st["name"],
                   "kind": "swiss" if sw else "bracket", "start": st["start"], "end": st["end"],
                   "status": status, "as_of": as_of, "fmt": st["fmt"]}
            rows = [match_row(m, bool(sw), streams) for m in ms]
            if sw:
                bo = {}
                for m, row in zip(ms, rows):
                    if row.get("pool"):
                        bo.setdefault(row["pool"], m.get("bo") or 3)
                obj["rules"] = {"wins": sw["wins"], "losses": sw["wins"], "rounds": sw["rounds"],
                                "adv": len(sw["seeds"]) // 2, "tb": sw["tb"],
                                "bo": dict(sorted(bo.items(), key=lambda kv: (sum(map(int, kv[0].split("-"))),
                                                                             kv[0][::-1])))}
                seeds = list(sw["seeds"])
                obj["teams"] = swiss_table(seeds, rows, sw["wins"])
                rounds = {}
                for m, row in zip(ms, rows):
                    rounds.setdefault(round_pool(m.get("stage"))[0] or 0, []).append(row)
                obj["rounds"] = [{"r": r, "m": sorted(v, key=lambda x: (_POOL.get((by_id[x["id"]].get("stage") or "").split()[-1], 0),
                                                                     x["when"] or "", x["id"]))}
                                 for r, v in sorted(rounds.items())]
                names = [t for t in seeds if t]
                bos = (1, 3)
            else:
                seen = []
                for row in rows:
                    for t in (row["t1"], row["t2"]):
                        if t and t not in seen:
                            seen.append(t)
                obj["teams"] = [{"n": t} for t in seen]
                rounds = {}
                for m, row in zip(ms, rows):
                    rounds.setdefault(m.get("stage") or "Matches", []).append(row)
                order = ["Round of 16", "Quarterfinal", "Semifinal", "Third-place match", "Grand final"]
                obj["rounds"] = [{"r": r, "m": sorted(v, key=lambda x: (x.get("slot") or 0, x["id"]))}
                                 for r, v in sorted(rounds.items(), key=lambda kv: (order.index(kv[0])
                                                                                    if kv[0] in order else -1, kv[0]))]
                names = seen
                bos = (3, 5)
            for row in obj["teams"]:
                t = row.get("n")
                if not t:
                    continue
                tv = teams.get(t) or {}
                row.update({"elo": tv.get("elo"), "rank": tv.get("rank"), "series": tv.get("series"),
                            "nc": newcomer(t)})
                if evflags.get(t):
                    row["rf"] = [f["r"] for f in evflags[t]]
            unrated = sorted(t for t in names if not (teams.get(t) or {}).get("cmp"))
            if unrated:
                obj["unrated"] = unrated
            obj["grid"] = grid_of(names, grid, bos)
            obj["sim"] = None
            if swiss is not None and status != "finished":
                if sw:
                    obj["sim"] = _run(stage_sim, obj, prob, what=f"{e['slug']} {st['k']}")
                elif stages:
                    obj["sim"] = _run(playoff_sim, obj, list(stages.values())[-1], prob,
                                      what=f"{e['slug']} {st['k']}")
            stages[st["k"]] = obj
            metas.append({"k": st["k"], "name": st["name"], "kind": obj["kind"], "start": st["start"],
                          "end": st["end"], "status": status, "teams": len(obj["teams"]),
                          "known": sum(1 for r in obj["teams"] if r.get("n"))})
        ev = {"v": SCHEMA, "ev": e["slug"], "name": e["name"], "as_of": as_of,
              "status": e.get("status"), "stages": metas, "streams": e.get("streams") or [],
              "pickem": PICKEM_RULES, "sim": None}
        if swiss is not None and e.get("status") != "finished":
            ev["sim"] = _run(event_sim, [stages[m["k"]] for m in metas if stages[m["k"]]["kind"] == "swiss"],
                             prob, what=f"{e['slug']} event")
        out[e["slug"]] = {"event": ev, "stages": stages}
    return out


def now_stage(ev):
    """The stage in play, else the next to play, else the last one."""
    st = ev["stages"]
    for want in ("live", "upcoming"):
        for s in st:
            if s["status"] == want:
                return s["k"]
    return st[-1]["k"] if st else None


def files_and_index(major):
    """{file name: object} for lazy_files and the index entries (contract 2) without the version."""
    files, idx = {}, []
    for slug_, x in sorted(major.items(), key=lambda kv: kv[1]["event"]["stages"][0]["start"] if kv[1]["event"]["stages"] else ""):
        files[f"{slug_}.event"] = x["event"]
        for k, obj in x["stages"].items():
            files[f"{slug_}.{k}"] = obj
        idx.append({"s": slug_, "k": [[s["k"], s["status"]] for s in x["event"]["stages"]],
                    "now": now_stage(x["event"])})
    return files, idx


# ---------------------------------------------------------------- fixtures (display only)
def _cut_live(obj, after_round):
    """A finished Swiss stage as it stood mid-way: rounds after `after_round` unplayed (the next round
    keeps its pairings, one match half played; later rounds TBD), records recomputed."""
    obj = json.loads(json.dumps(obj))
    obj["status"] = "live"
    first = True
    for rd in obj["rounds"]:
        if rd["r"] <= after_round:
            continue
        for i, m in enumerate(rd["m"]):
            keep = rd["r"] == after_round + 1
            half = keep and first and m["bo"] == 3 and len(m["maps"]) >= 1 and m["maps"][0][1] is not None
            m.update({"fin": False, "win": None, "maps": m["maps"][:1] if half else [],
                      "w1": (1 if m["maps"][0][1] > m["maps"][0][2] else 0) if half else 0})
            m["w2"] = (1 - m["w1"]) if half else 0
            if half:
                first = False
            if not keep:
                m.update({"t1": None, "t2": None, "when": None})
                for k in ("p", "b", "s", "stream"):
                    m.pop(k, None)
    rows = [m for rd in obj["rounds"] for m in rd["m"]]
    seeds = [t["n"] for t in obj["teams"]]
    extra = {t["n"]: {k: t[k] for k in ("elo", "rank", "series", "nc", "rf") if k in t} for t in obj["teams"]}
    obj["teams"] = [r | extra.get(r["n"], {}) for r in swiss_table(seeds, rows, obj["rules"]["wins"])]
    obj["sim"] = None
    return obj


def write_fixtures(out_dir, bundle_path):
    """Display fixtures for the FRONTEND (contract 6) from the bundle's DATA.major."""
    with open(bundle_path, encoding="utf-8") as f:
        data = json.load(f)["data"]
    major = data.get("major") or {}
    os.makedirs(out_dir, exist_ok=True)
    put = {}
    for slug_, x in major.items():
        if slug_.startswith("intel-extreme-masters-cologne-major-2026") and "stage-1" in x["stages"]:
            put["cologne-finished.stage-1.json"] = x["stages"]["stage-1"]
            live = _cut_live(x["stages"]["stage-1"], 3)
            if swiss is not None:       # simulated from the stage's own grid (the pair chances of that event)
                g = live["grid"]
                ix = {t: i for i, t in enumerate(g["t"])}
                live["sim"] = stage_sim(live, lambda a, b, bo: g[f"p{bo}"][ix[a]][ix[b]])
            put["cologne-live.stage-1.json"] = live
            put["cologne.event.json"] = x["event"]
        if slug_.startswith("pgl-major-singapore-2026"):
            put["singapore.event.json"] = x["event"]
            for k, obj in x["stages"].items():
                put[f"singapore.{k}.json"] = obj
    for name, obj in put.items():
        with open(os.path.join(out_dir, name), "w", encoding="utf-8") as f:
            json.dump(obj, f, ensure_ascii=False, indent=1)
            f.write("\n")
    return sorted(put)


if __name__ == "__main__":
    if len(sys.argv) >= 3 and sys.argv[1] == "--fixture":
        names = write_fixtures(sys.argv[2], os.path.join(paths.VIEWER, "data-bundle.json"))
        print(f"wrote {len(names)} fixtures to {sys.argv[2]}: {', '.join(names)}")
    else:
        raise SystemExit(__doc__)
