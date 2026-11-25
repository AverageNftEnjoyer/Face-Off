#!/usr/bin/env python3
"""
Build the Faceoff CS2 hub: one static HTML page with

  * every 2026 tournament on the cached Liquipedia pages: info, prize pool,
    map pool, participants with their event lineups, schedule and results
    with per-map round scores, group tables and playoff brackets
  * the engine's PRE-MATCH call for every match with two known teams
    (features from series dated strictly before that match day)
  * a matchup builder inside each tournament: every ordered pair of its
    participants. Finished events use ratings as of the event's first day;
    live and upcoming events use today's ratings.
  * a global head-to-head comparer, team pages, and the held-out track record

Inputs: data/matches.json, cached event pages (collectors/events.py),
viewer/assets.json (python collectors/fetch_assets.py) and predictor.py.
Nothing is estimated by hand.

Output, next to OUT.html (all names content-hashed, so they can be cached forever):
  * OUT_DIR/img/<hash>.<ext>      every logo, map image and flag the page uses
                                  (stale files in OUT_DIR/img are removed)

Split by job (2026-11-16; every name is re-exported here for one release):
  model/publish.py      the publish-time predictor (Timeline, predict, compact, veto codes)
  viewer/veto_dist.py   the veto distribution runner and its cache (run_vdist, VetoCache)
  viewer/page_assets.py images, fonts, link-preview tags, logo colours (ImageWriter, ...)
  viewer/lazy_shards.py the lazy files beside the page (pairs, h2h, vd, rt, major, plays)
  viewer/market_index.py DATA.mkt and mkt-calls.json
This file keeps build_data (the bundle's payload), load_bundle, drift_check, the template
fill and the Content-Security-Policy (fill_template, csp_meta, js_json) and main.

USAGE:
    python viewer/build_viewer.py OUT.html
"""

import base64
import hashlib
import json
import os
import re
import sys
from collections import defaultdict
from datetime import date, timedelta
from typing import Any

HERE =os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402,F401  (puts every code folder on sys.path)

import backtest as bt  # noqa: E402
import calibration as CAL  # noqa: E402  (the raw -> published map, ADR-L5)
import champion as CH  # noqa: E402  (the champion's predictor config, ADR-L6)
import event_art as EA  # noqa: E402  (generated per-tournament key art)
import events as E  # noqa: E402
import major_data as MJ  # noqa: E402  (the Major section's stage files, docs/major/data-contract.md)
import map_record as MR  # noqa: E402  (map records with provenance: counted vs reference, display only)
import notes_data as ND  # noqa: E402  (the page's copy of the matchup notes)
import predictor as pr  # noqa: E402
import sim as SIM  # noqa: E402  (the published score split: sim.published_split, one engine with the simulator)
import lineup_features as LF  # noqa: E402  (data/lineups.json reader)
import roster_flags as RF  # noqa: E402
import stats_build as SB  # noqa: E402  (data.stats: records, maps, sides, eras, players)
import team_colors as TC  # noqa: E402
import walkforward as wf  # noqa: E402  (fit date + calibration buckets for the track record)
import publish as PUB  # noqa: E402  (the publish-time predictor: Timeline, predict, compact; model/publish.py)

# Split out of this file on 2026-11-16 (Python reorganisation phase 4). Every name stays importable
# from build_viewer for one release; new code imports the module that owns it.
from publish import (  # noqa: E402,F401
    CALIBRATION, FACTORS, FORM_DISAGREE, FORM_MIN_SERIES_30, NO_CALL_TEAMS, ROSTER_CODE, VD_JOBS, VMAPS,
    _VCODE, _VSTEP, Timeline, _rescale, _vcode, compact, evidence, form_ev_row, form_guard, map_evidence,
    predict, valid_pool, veto_code,
)
from page_assets import (  # noqa: E402,F401
    FONT_PRELOAD, FONTS_CSS, IMG_DIR, MAJOR_BG, MAJOR_CREST, MAP_TINTS, MEDIA_ROOT, OG_CARD, OG_DESC,
    OG_TITLE, OVERRIDES, SITE_BG, SITE_ORIGIN, ImageWriter, UnsafeSvg, _short_hash, city_slug,
    event_colors, font_faces, image_ratio, map_tints, media_files, og_tags, pinned_logos, team_logos,
)
from veto_dist import (  # noqa: E402,F401
    MARG_KEYS, VD_FORMATS, _B32, _vd_run, run_vdist, vd_cache_path, vd_encode,
)
from lazy_shards import (  # noqa: E402,F401
    H2H_DIR, LAZY_MAX, MAJOR_DIR, PAIR_DIR, PLAYS_DIR, RT_DIR, SHOWCASE_N, SHOWCASE_POOL, SHOWCASE_TOP,
    VD_DIR, h2h_shards, lazy_files, major_shards, pair_shards, plays_file, rt_shards, showcase_pairs,
    vd_shards,
)
from market_index import (  # noqa: E402,F401
    PM_SLUG, market_calls, market_index, market_rows, predicted_score,
)

N_RECENT_CALLS = 20
N_TEAM_RESULTS = 10


# The page's Content-Security-Policy (docs/security/07-polyfill-io.md): a script runs only if it
# is served by the site or is one of the page's own inline scripts, matched by its SHA-256 (the
# inline app script holds DATA, so its hash is computed per build). Hosts the browser may call:
# the site itself and the visitor's own Discord webhook (match alerts).
CSP_CONNECT = ("'self'", "https://discord.com", "https://discordapp.com", "https://ptb.discord.com",
               "https://canary.discord.com")
CSP_LOCAL = ("http://127.0.0.1:*", "http://localhost:*")   # the ?notesapi= dev override, local builds only
# The live engine (engine/live_engine.py, docs/live-edge/d-engine.md): the Market tab fetches its prices
# from this origin, set at build time by FACEOFF_LIVE_ORIGIN (Vercel env). Only this host (named in the
# Privacy Policy, approved in checks/page_smoke.ALLOWED_ORIGINS) or, in a local build, a localhost port.
LIVE_ORIGIN = "https://live.faceoffcs.com"
LIVE_LOCAL = re.compile(r"http://(?:127\.0\.0\.1|localhost):\d{2,5}")
INLINE_SCRIPT = re.compile(r"<script>(.*?)</script>", re.S)
# Escapes for JSON inlined into a <script>: with no raw < > & in the data, a scraped string can
# never close the script ("</script"), open an HTML comment that hides the real end ("<!--<script")
# or write a template marker; U+2028/2029 are line ends to older JS parsers. JSON.parse and JS
# read every \uXXXX back as the same character, so the values are unchanged.
JS_ESCAPES = {"<": "\\u003c", ">": "\\u003e", "&": "\\u0026", "\u2028": "\\u2028", "\u2029": "\\u2029"}
JS_UNSAFE = re.compile("[<>&\u2028\u2029]")


def js_json(obj, ascii_only=False):
    """`obj` as compact JSON that is safe to inline into a <script> (JS_ESCAPES)."""
    return JS_UNSAFE.sub(lambda m: JS_ESCAPES[m.group()],
                         json.dumps(obj, separators=(",", ":"), ensure_ascii=ascii_only))


def fill_template(tpl, fills, csp_marker, csp):
    """The template with every marker in `fills` replaced in ONE pass over the template (text
    put in for one marker is never searched for another, so a marker string inside data stays
    data), then `csp_marker` set to csp(page): the policy hashes the inline scripts of the
    filled page exactly as written. Each marker must appear exactly once."""
    keys = list(fills) + [csp_marker]
    parts = re.split("(" + "|".join(map(re.escape, keys)) + ")", tpl)
    for k in keys:
        if parts.count(k) != 1:
            raise SystemExit(f"template: marker {k} appears {parts.count(k)} times, expected 1")
    at = parts.index(csp_marker)
    parts = [fills.get(p, p) if i % 2 else p for i, p in enumerate(parts)]
    parts[at] = csp("".join(parts))     # the marker is outside any script: the hashes see the final text
    return "".join(parts)


def csp_meta(html, local=False, live=""):
    """The <meta> policy for this page: the hashes of its inline scripts, exactly as written;
    `live` (live_origin) is added to connect-src when set."""
    hashes = " ".join("'sha256-%s'" % base64.b64encode(hashlib.sha256(body.encode("utf-8")).digest()).decode("ascii")
                      for body in INLINE_SCRIPT.findall(html))
    connect = " ".join(CSP_CONNECT + (CSP_LOCAL if local else ()) + ((live,) if live and not LIVE_LOCAL.fullmatch(live) else ()))
    policy = ("default-src 'none'; "
              f"script-src 'self' {hashes}; "
              "style-src 'self' 'unsafe-inline'; "
              "font-src 'self'; "
              "img-src 'self' data:; "
              f"connect-src {connect}; "
              "manifest-src 'self'; base-uri 'none'; object-src 'none'; form-action 'self'"
              + ("" if local else "; upgrade-insecure-requests"))     # a local http build is not upgraded
    return f'<meta http-equiv="Content-Security-Policy" content="{policy}">'


def round_floats(o: Any, n: int) -> Any:
    """Copy of `o` with every float rounded to n decimals (page payload only)."""
    if isinstance(o, float):
        return round(o, n)
    if isinstance(o, list):
        return [round_floats(x, n) for x in o]
    if isinstance(o, dict):
        return {k: round_floats(v, n) for k, v in o.items()}
    return o


# Decimals kept for the probabilities in the page payload. The page shows at
# most two decimals of a percentage (1e-4 of a probability) via largest
# remainder; 9 decimals moves a value by at most 5e-10, so a shown figure can
# only change if the exact value sits within 5e-10 of a rounding edge. It cuts
# about 0.5 MB of compressed transfer. None keeps full precision.
PAGE_DECIMALS = 9


def hltv_profiles(path=None):
    """{lowercase handle: "<hltv id>/<slug>"} from data/hltv_players.json, the
    link target of a player's name on the page. Missing file -> {}."""
    path = path or os.path.join(paths.DATA, "hltv_players.json")
    try:
        with open(path, encoding="utf-8") as f:
            rows = json.load(f)["players"]
    except (OSError, ValueError, KeyError):
        return {}
    return {k.lower(): f"{int(v['id'])}/{v['slug']}" for k, v in rows.items() if v.get("id") and v.get("slug")}


# event match id -> {"day", "input"}: the engine input behind each unplayed match's call, as
# predicted (a JSON copy); build_bundle writes it beside the bundle for the prediction ledger
PUBLISHED_INPUTS = {}


def lower_results(lower, before, n):
    """{team: [result]} newest first, at most n per team: the lower-tier series
    dated before `before`, labelled with their event tier (rating data, never
    a tournament on the site)."""
    out = defaultdict(list)
    for m in reversed(lower):
        if m["date"] >= before.isoformat():
            continue
        sc = bt.actual_scoreline(m)
        for t, o in ((m["team_a"], m["team_b"]), (m["team_b"], m["team_a"])):
            if len(out[t]) >= n:
                continue
            s = sc if t == m["team_a"] or not sc else "-".join(reversed(sc.split("-")))
            out[t].append({"date": m["date"], "opp": o, "won": m["winner"] == t,
                           "score": s,
                           "event": m.get("event") or "", "tier": bt.lower_label(m)})
    return out


def guardrail_lines(events, data_through=None):
    """One line per scheduled match with a call and a guardrail flag. A match still
    unplayed 7 days before data_through is void, not scheduled (build_bundle's stale
    rule: a forfeit Liquipedia marks score=FF, a cancelled match), and is left out."""
    stale = (date.fromisoformat(data_through) - timedelta(days=7)).isoformat() if data_through else ""
    out = []
    for e in events:
        for m in e["matches"]:
            p = m.get("pred")
            if m.get("finished") or not p or not p.get("g") or (m.get("day") or "") < stale:
                continue
            a, b = m["t1"], m["t2"]
            fav = a if p["p"] >= 0.5 else b
            why = []
            for code in p["g"]:
                if code.startswith("thin_"):
                    t, ev = (a, p["ev"][0]) if code == "thin_a" else (b, p["ev"][1])
                    gap = f", back from a {ev[2]}-day gap" if ev[2] and ev[2] >= 30 and (ev[1] or 99) <= 7 else ""
                    why.append(f"{t} has {ev[0]} rated series in 30 days{gap}")
                else:
                    why.append(f"opponent-adjusted form favours {b if fav == a else a} "
                               f"({p['ev'][0][5]:+.3f} vs {p['ev'][1][5]:+.3f})")
            out.append(f"{a} vs {b} ({e['name']}, {m.get('day')}): model favours {fav} at "
                       f"{max(p['p'], 1 - p['p']):.1%}; " + "; ".join(why))
    return out


def track_payload(fit_end, buckets, max_gap, min_n, wf_report):
    """What the Stats page needs to label and grade its call history, all taken
    from the evaluation code (walkforward.py), nothing typed in here:

      fit_end   last series date the shipped weights were fitted on; a call dated
                on or before it is in-sample and is left out of the record
      buckets   favourite-view calibration buckets [[lo, hi], ...], and
      gap/min_n the bucket pass rule (walkforward.py acceptance A3)
      backtest  the walk-forward report's scores on its clean window (series
                after fit_end) for the shipped engine and the Elo-only
                baseline, or None when the report is missing or was written
                for another fit date (a stale report is never shown)."""
    bt_block = None
    if wf_report and wf_report.get("clean_window_start_after") == fit_end:
        c = wf_report.get("clean") or {}
        models = {k: {f: c[k][f] for f in ("n", "accuracy", "brier", "log_loss")}
                  for k in ("shipped", "elo_only") if k in c}
        if len(models) == 2:
            bt_block = {"after": fit_end, "to": (wf_report.get("oof_range") or [None, None])[1],
                        "models": models}
    return {"fit_end": fit_end, "buckets": [[lo, min(hi, 1.0)] for lo, hi in buckets],
            "gap": max_gap, "min_n": min_n, "backtest": bt_block}


def roster_state_row(rs, team, day, display):
    """Compact roster state for the page (roster_state.Index.state), or None:
    {t: [series, maps] this five played together, a: as-of day, c: last squad
    move, d: days since, n: [series since the move, of them lineup unknown],
    m: [[date, player, "in"|"out"]] recent moves (display names)}."""
    st = rs.state(team, day) if rs else None
    if not st:
        return None
    return {"t": st["together"], "a": st["asof"], "c": st["since"], "d": st["days"], "n": st["after"],
            "m": [[d, display.get(p, p), k] for d, p, k in st["moves"][:4]]}


def roster_freshness_data(as_of):
    """Run the roster freshness check as of the site's day and print its verdict
    (loud when a team fails). The build never fails on it: the failing teams go
    to the page instead -> {"asof", "sla", "fail": {team: [reason]}}."""
    import roster_freshness as RFR
    res = RFR.run(as_of)
    RFR.report(res, out=sys.stderr)
    return {"asof": res["asof"], "sla": res["sla_days"], "fail": res["fail"], "absent": res["absent"]}


def roster_flag_data(all_matches, events, teams, players, as_of):
    """Display-only roster caution flags (roster_flags.py). They are attached
    after every prediction is made and are never read by the engine.

    Sets m["rf"] = {"a": [flag], "b": [flag]} on each event match with two
    known teams and a day, when either side has a flag (flags as of that
    match's own day; see roster_flags' point-in-time rule). Returns the
    matchup-tool flags {"now": {team: [flag]}, "ev": {slug: {team: [flag]}}}:
    "now" as of as_of with no event (the global matchup), "ev" per tournament
    for its participants (finished: as of its first day; else as of as_of)."""
    display = {k: v["id"] for k, v in players.items() if v.get("id")}
    fl = RF.load_flagger(all_matches, display=display)
    for e in events:
        for m in e["matches"]:
            if not (m.get("t1") and m.get("t2") and m.get("day")):
                continue
            fa = fl.flags(m["t1"], m["day"], e["title"], finished=bool(m.get("finished")), event_start=e["start"])
            fb = fl.flags(m["t2"], m["day"], e["title"], finished=bool(m.get("finished")), event_start=e["start"])
            if fa or fb:
                m["rf"] = {"a": fa, "b": fb}
            # roster state of both sides as of the match day (roster_state.py; display only)
            sa, sb = roster_state_row(fl.rs, m["t1"], m["day"], display), roster_state_row(fl.rs, m["t2"], m["day"], display)
            if sa or sb:
                m["rs"] = {"a": sa, "b": sb}
    now = {t: f for t in sorted(teams) if (f := fl.flags(t, as_of.isoformat()))}
    ev = {}
    for e in events:
        fin = e["status"] == "finished"
        d = e["start"] if fin else as_of.isoformat()
        got = {t: f for t in sorted(e["participants"]) if t in teams
               and (f := fl.flags(t, d, e["title"], finished=fin, event_start=e["start"]))}
        if got:
            ev[e["slug"]] = got
    return {"now": now, "ev": ev}


def build_data():
    """Compute everything the site needs. Returns (data, info).

    `data` is the page/bundle payload (what used to be inlined as DATA).
    `info` carries build context the HTML writer needs (assets, names, ...).
    Pure function of data/matches.json + cached pages + assets: no model math
    lives here, only orchestration. Deterministic for identical inputs
    (bundle builds pin generated_at via FACEOFF_GENERATED_AT for byte-exact
    reproducibility).
    """
    global CALIBRATION
    CH.apply_in_force()   # version 0 (the production default) changes nothing
    # publish.predict reads publish.CALIBRATION; this module's name is kept in step (re-export)
    CALIBRATION = PUB.CALIBRATION = CAL.in_force()
    assets = json.load(open(os.path.join(HERE, "assets.json"), encoding="utf-8"))
    all_matches = sorted(bt.load_matches(), key=lambda m: m["date"])
    events = sorted(E.discover(), key=lambda e: e["start"])
    # the page keys every match (its call on Stats, its match page) by id: a
    # shared id would silently drop one event's matches, so it fails the build
    seen_ids = defaultdict(list)
    for e in events:
        for m in e["matches"]:
            seen_ids[m["id"]].append(e["slug"])
    shared = {k: v for k, v in seen_ids.items() if len(v) > 1}
    if shared:
        raise SystemExit(f"match ids shared across events: {sorted(shared.items())[:5]}")
    last_day = max(bt._d(m["date"]) for m in all_matches)
    as_of = last_day + timedelta(days=1)

    # ---- status, champion
    for e in events:
        s, en = date.fromisoformat(e["start"]), date.fromisoformat(e["end"])
        e["status"] = "finished" if en < as_of else ("upcoming" if s > as_of else "live")
        done = [m for m in e["matches"] if m["finished"] and m["t1"] and m["t2"]]
        gf = [m for m in done if m["stage"] == "Grand final"]
        last = (gf or sorted(done, key=lambda m: (m["day"] or "", m["when"] or "")))[-1:] if done else []
        e["champion"] = None
        e["runner_up"] = None
        if e["status"] == "finished" and last:
            m = last[0]
            e["champion"] = m["t1"] if m["w1"] > m["w2"] else m["t2"]
            e["runner_up"] = m["t2"] if e["champion"] == m["t1"] else m["t1"]
        # each team's own finish, derived from the results and the prize slots
        e["placements"] = E.placements(e, e["status"])

    # lower-tier series (data/matches_lower.json): shown on team pages with
    # their tier, never as events; they move Elo only when
    # bt.LOWER_TIER_ELO_WEIGHT > 0 (lower = [] otherwise)
    lower_all = bt.read_lower()
    lower = lower_all if bt.LOWER_TIER_ELO_WEIGHT else []

    # ---- teams: every participant, every team in a match, plus every ranked team
    h_now = bt.Replay(all_matches, lower).until(as_of)
    # the site's one ranking (events.ranked_teams): a Faceoff Elo and a series of
    # any tier in the last 90 days, by Elo
    ranked = E.ranked_teams(h_now, lower_all, as_of)
    rank = {t: i + 1 for i, t in enumerate(ranked)}
    # the matchup comparer's pool: every event team and every ranked team (the
    # same teams fetch_assets fetches pages for)
    pool = set(E.event_teams(events)) | set(ranked)
    names = sorted(pool)

    # Elo after every series; a lower-tier step carries its tier label as a
    # third element ([date, elo, "B-tier"])
    trace = defaultdict(list)

    def trace_step(hh, m, is_lower):
        for t in (m["team_a"], m["team_b"]):
            trace[t].append([m["date"], round(hh.elo[t])] + ([bt.lower_label(m)] if is_lower else []))
    bt.Replay(all_matches, lower, on_step=trace_step).until(as_of)
    lres = lower_results(lower_all, as_of, N_TEAM_RESULTS)

    players = {}
    for t, rec in assets["teams"].items():
        for p in rec["roster"]:
            players.setdefault(p["id"].lower(), {"id": p["id"], "name": p["name"], "flag": p["flag"], "igl": p["igl"]})
    for e in events:
        for v in e["participants"].values():
            for pid, cc in v["flags"].items():
                players.setdefault(pid.lower(), {"id": pid, "name": "", "flag": cc, "igl": False})
                if not players[pid.lower()]["flag"]:
                    players[pid.lower()]["flag"] = cc
    # HLTV profile path ("<id>/<slug>") per player, from data/hltv_players.json
    # (hand-maintained); a player without one links to an HLTV search instead
    for k, h in hltv_profiles().items():
        if k in players:
            players[k]["hltv"] = h

    colors = TC.all_team_colors(assets, ROOT)
    def own_squad(t):
        return [p["id"] for p in assets["teams"].get(t, {"roster": []})["roster"] if not E.is_coach(p["role"])]
    # Only teams with a current lineup (at least one player, not just staff, on
    # their Liquipedia team page) get a card, a page and a place in the matchup
    # pickers. Others (national selections, a team whose players all left)
    # keep their results in the rating history and show as plain names.
    def has_lineup(t):
        # a team needs its own Liquipedia team page (logo, roster) with at least one
        # active player; teams with no page at all (e.g. BBL Esports, Haunted House)
        # or no active players (3DMAX after its players left) are left off the site
        return t in assets["teams"] and bool(own_squad(t))
    dropped = sorted(t for t in set(names) if not has_lineup(t))
    names = sorted(t for t in set(names) if has_lineup(t))
    pool = {t for t in pool if has_lineup(t)}
    if dropped:
        # by design: a team with no Liquipedia page or no active players keeps its results in the rating
        # history and shows as a plain name. Only one with a match coming up is worth reading about
        day = as_of.isoformat()
        soon = {t for e in events for m in e["matches"] if not m.get("finished") and (m.get("day") or "") >= day
                for t in (m.get("t1"), m.get("t2"))}
        cur = [t for t in dropped if t in soon]
        print(f"teams left off the site for having no lineup: {len(dropped)}"
              + (f"; with a match coming up (no page or no active players on Liquipedia): {', '.join(cur)}" if cur else "; none has a match coming up"))
    teams = {}
    for t in names:
        rec = assets["teams"].get(t, {"roster": [], "location": "", "region": ""})
        f = h_now.team_feats(t, as_of)
        results = []
        for m in reversed(all_matches):
            if t not in (m["team_a"], m["team_b"]):
                continue
            opp = m["team_b"] if m["team_a"] == t else m["team_a"]
            sc = bt.actual_scoreline(m)
            if sc and m["team_a"] != t:
                sc = "-".join(reversed(sc.split("-")))
            results.append({"date": m["date"], "opp": opp, "won": m["winner"] == t,
                            "score": sc, "event": m["event"]})
            if len(results) >= N_TEAM_RESULTS:
                break
        roster = [{"id": p["id"], "coach": E.is_coach(p["role"])} for p in rec["roster"]]
        teams[t] = {
            # no series in the data -> no Elo (it would only be the 1500 starting value)
            "slug": E.slug(t), "elo": round(h_now.elo[t]) if h_now.games[t] else None, "rank": rank.get(t),
            "color": colors.get(t, [None, None]),
            "series": len(h_now.games[t]),
            # in the all-pairs matchup grid (DATA.pairs)
            "cmp": t in pool and bool(h_now.games[t]),
            "location": rec.get("location", ""), "region": rec.get("region", ""),
            "roster": roster,
            "form30": f.get("form30"), "n30": f.get("n30", 0), "vol": f["volatility"],
            # plain 90-day map win rates for display (the engine reads Elo-adjusted ones)
            "maps": f["maps_raw"], "results": results,
            # a year of Elo steps: the team page charts 7 / 30 / 90 days and the season
            "trace": [p for p in trace[t] if p[0] >= (as_of - timedelta(days=365)).isoformat()][-400:],
            "events": [e["slug"] for e in events if t in e["participants"]
                       or any(t in (m["t1"], m["t2"]) for m in e["matches"])],
        }
        if lres.get(t):
            # lower-tier results, labelled by tier (v2 optional; display only)
            teams[t]["lower"] = lres[t]

    # ---- predictions, in date order so each sees only earlier days
    jobs = defaultdict(list)            # day -> [callable(h, day)]
    for e in events:
        for m in e["matches"]:
            # every match between two teams with results gets its pre-match call,
            # including teams left off the site for having no current lineup, so
            # the record on Stats is not filtered by which teams still exist
            if (m["t1"] and m["t2"] and h_now.games.get(m["t1"]) and h_now.games.get(m["t2"]) and m["day"]
                    and not {m["t1"], m["t2"]} & NO_CALL_TEAMS):
                d = min(date.fromisoformat(m["day"]), as_of)
                jobs[d].append(("match", (m, e)))
        if e["status"] == "finished":
            jobs[date.fromisoformat(e["start"])].append(("event", e))
    epairs, emr = {}, {}
    tl = Timeline(all_matches, lower)
    for d in sorted(jobs):
        h = tl.at(d)
        for kind, obj in jobs[d]:
            if kind == "match":
                m, ev = obj
                keep = {"day": d.isoformat()} if not m.get("finished") else None
                m["pred"] = predict(h, m["t1"], m["t2"], d, ev["title"], m.get("bo") or 3, elo=True,
                                    pool=ev["pool"], recs=True, keep=keep)
                if keep:
                    PUBLISHED_INPUTS[m["id"]] = keep
            else:
                ps = [t for t in obj["participants"] if t in teams]
                epairs[obj["slug"]] = {f"{a}|{b}": predict(h, a, b, d, obj["title"], pool=obj["pool"])
                                       for a in ps for b in ps if a != b}
                # map records as of that day, for the veto panel of a finished event
                emr[obj["slug"]] = {t: h.team_feats(t, d)["maps_raw"] for t in ps}
    h_today = tl.at(as_of)
    rated = [t for t in names if teams[t]["cmp"]]   # a team with no series has nothing to predict from
    pairs = {f"{a}|{b}": predict(h_today, a, b, as_of) for a in rated for b in rated if a != b}
    # live and upcoming tournaments get their own matchup grid too, so that
    # announced stand-ins for that tournament are applied
    for e in events:
        if e["status"] != "finished":
            ps = [t for t in e["participants"] if t in teams]
            epairs[e["slug"]] = {f"{a}|{b}": predict(h_today, a, b, as_of, e["title"], pool=e["pool"])
                                 for a in ps for b in ps if a != b}

    run_vdist()

    rflags = roster_flag_data(all_matches, events, teams, players, as_of)
    rfresh = roster_freshness_data(as_of)

    # the Major section (docs/major/data-contract.md): each Major stage's records, rounds, published calls,
    # pair grid and Swiss simulation, read from what was just published; moved to major/<v>/ by major_shards
    major = MJ.build(events, epairs, teams, rflags, as_of.isoformat(),
                     newcomer=lambda t: h_now.newcomer_prior(t, as_of))

    # records, map/side stats, Elo history, lineup eras, player histories (counting only)
    stats = SB.build(events, teams, all_matches, LF.load(), trace, as_of, players=players,
                     lower_by_team=E.lower_days(lower_all))
    print(f"data.stats: {len(stats['teams'])} teams, {len(stats['players'])} players, "
          f"{len(json.dumps(stats, separators=(',', ':'), ensure_ascii=False).encode('utf-8')) // 1024} KB")

    h2h = defaultdict(list)
    for m in reversed(all_matches):
        a, b = m["team_a"], m["team_b"]
        if a in teams and b in teams:
            key = "|".join(sorted([a, b]))
            if len(h2h[key]) < 30:   # the matchup's Head-to-head tab pages through up to the last 30
                h2h[key].append({"date": m["date"], "event": m["event"], "a": a, "b": b,
                                 "winner": m["winner"], "score": bt.actual_scoreline(m)})

    rows = bt.build_dataset(all_matches, lower)
    ev_rows, _ = bt.select_eval(rows, bt.MIN_HISTORY)
    _, test = bt.chrono_split(ev_rows, 0.6)
    recent = []
    for r in test[-N_RECENT_CALLS:][::-1]:
        res = pr.predict_match(dict(r["input"]))
        m = r["match"]
        recent.append({"date": m["date"], "event": m["event"], "a": m["team_a"], "b": m["team_b"],
                       "winner": m["winner"], "p": round(res["p_a_exact"], 3)})
    wf_path = os.path.join(ROOT, "data", "walkforward_report.json")
    wf_rep = json.load(open(wf_path, encoding="utf-8")) if os.path.exists(wf_path) else None
    if wf_rep and wf_rep.get("clean_window_start_after") != wf.SHIPPED_FIT_END:
        print(f"walkforward report is for fit date {wf_rep.get('clean_window_start_after')}, "
              f"weights are fitted to {wf.SHIPPED_FIT_END}: its backtest scores are left off the Stats page")
    track = track_payload(wf.SHIPPED_FIT_END, wf.FAV_BUCKETS, wf.CAL_MAX_GAP, wf.CAL_MIN_N, wf_rep)
    full = json.load(open(os.path.join(ROOT, "data", "backtest_report.json"), encoding="utf-8"))
    tm = full["test_metrics"]
    report = {
        "data": {k: full["data"][k] for k in ("matches_total", "eval_series", "train", "test",
                                              "train_range", "test_range")},
        "models": {k: {"accuracy": tm[k]["accuracy"], "brier": tm[k]["brier"],
                       "calibration": tm[k].get("reliability_table", [])}
                   for k in ("new_engine", "elo_only")},
    }

    ev_out = []
    for e in events:
        ev_out.append({k: e[k] for k in ("slug", "name", "start", "end", "tier", "tl", "type", "city", "country",
                                         "venue", "prize", "organizer", "swiss", "format", "prizes", "pool",
                                         "status", "champion", "runner_up", "placements")}
                      | {"participants": [{"team": t, **v} for t, v in e["participants"].items()],
                         "matches": e["matches"]})

    if PAGE_DECIMALS is not None:
        pairs = round_floats(pairs, PAGE_DECIMALS)
        epairs = round_floats(epairs, PAGE_DECIMALS)
        for e in ev_out:
            e["matches"] = [m | {"pred": round_floats(m["pred"], PAGE_DECIMALS)} if "pred" in m else m
                            for m in e["matches"]]
    data = {
        "as_of": as_of.isoformat(), "events": ev_out, "teams": teams, "players": players,
        "pairs": pairs, "epairs": epairs, "emr": emr, "h2h": h2h, "recent": recent, "report": report,
        "track": round_floats(track, 6),
        "map_info": {mp: {"location": v.get("location", "")} for mp, v in assets["maps"].items()},
        "factors": FACTORS, "vmaps": VMAPS,
        # veto comfort, so the page can finish a half-chosen veto the way the engine does
        "vcfg": [pr.CONFIG["veto_comfort"], pr.CONFIG["veto_comfort_k"]],
        # the live map pool (maps with recent plays), the fallback when a tournament lists none
        "pool": h_today.map_pool(as_of),
        # display-only roster caution flags for the matchup tools (roster_flags.py)
        "rflags": rflags,
        # roster freshness (checks/roster_freshness.py): teams with an upcoming match
        # whose lineup data failed the check; their match cards say so
        "rfresh": rfresh,
        # Elo weight of lower-tier series (bt.LOWER_TIER_ELO_WEIGHT; 0 = shown, not rated)
        "lower_w": bt.LOWER_TIER_ELO_WEIGHT,
        # (v2, optional) counted stats for the team, player, rankings and stats pages (stats_build.py)
        "stats": stats,
        # map records with provenance (map_record.py): every map each site team played, dated,
        # with its event, counted (S/A main events) or reference only (Liquipedia lower tier);
        # the page labels every map number with its basis. Display only, never a model input.
        "maplog": MR.build(all_matches, lower_all, teams),
        "mapcfg": [MR.WINDOW_DAYS, MR.LOW_COVERAGE, MR.MIN_COUNTED],
        # the Major section's stage and event objects; never inlined (lazy_shards.major_shards -> DATA.major index)
        "major": major,
    }
    info = {
        "assets": assets, "names": names, "events": events, "teams": teams,
        "pairs": pairs, "epairs": epairs,
        "as_of": as_of.isoformat(), "data_through": last_day.isoformat(),
    }
    return data, info


SUPPORTED_BUNDLE_VERSION = 4
BUNDLE_NAME = "data-bundle.json"


def load_bundle(path):
    """Load and validate the data bundle. Fails LOUD on any problem.

    The viewer renders exclusively from the bundle (schema: docs/site/bundle-schema.md).
    A missing, corrupt, or foreign-version bundle must never silently fall back to
    inline computation or partial numbers — the build fails and the previously
    deployed page (built from the last good bundle) keeps serving.
    """
    if not os.path.exists(path):
        raise SystemExit(
            f"bundle not found: {path}\n"
            "Run `python viewer/build_bundle.py` first — it emits the versioned bundle. "
            "The viewer renders exclusively from the bundle; inline computation is disabled.")
    try:
        with open(path, encoding="utf-8") as f:
            bundle = json.load(f)
    except (json.JSONDecodeError, UnicodeDecodeError, OSError) as ex:
        raise SystemExit(f"bundle unreadable: {path}: {ex}\nRefusing to build from a corrupt bundle.")
    ver = bundle.get("bundle_version")
    if ver != SUPPORTED_BUNDLE_VERSION:
        raise SystemExit(
            f"bundle version {ver!r} not understood (this viewer supports v{SUPPORTED_BUNDLE_VERSION}). "
            "Refusing to render a bundle whose schema it doesn't understand.")
    for key in ("generated_at", "data_through", "data_hash", "fixtures", "results", "data"):
        if key not in bundle:
            raise SystemExit(f"bundle missing required key {key!r}. Refusing to build.")
    return bundle


# The page's source. The shell names each part on a line of its own, `<!--#include css/base.css-->`,
# in page order; read_template() puts every part's exact text in place of its line, so the result is
# the one template string fill_template / drift_check / csp_meta always read. Parts live in
# WEB_PARTS (css/, js/, html/ under the shell's folder). CSS order is the cascade and JS order is
# load order: a part is never reordered by a pure move.
TEMPLATE = os.path.join(HERE, "web", "page.html")
WEB_PARTS = ("css", "js", "html")
INCLUDE_LINE = re.compile(r"^<!--#include ([^\n]*?)-->\n", re.M)
INCLUDE_NAME = re.compile(r"(css|js|html)/[a-z0-9][a-z0-9-]*\.(css|js|html)")
# CSS parts allowed to have unbalanced braces: none (cleanup C0 deleted desk.css's orphan line, left by acd0ac6).
CSS_BRACE_ALLOW = ()


def css_brace_problem(text):
    """None when every { in this CSS closes inside it (comments and strings skipped), else why."""
    depth, i, n = 0, 0, len(text)
    while i < n:
        c = text[i]
        if c == "/" and text.startswith("/*", i):
            j = text.find("*/", i + 2)
            if j < 0:
                return "a comment is not closed"
            i = j + 2
            continue
        if c in "\"'":
            j = i + 1
            while j < n and text[j] != c and text[j] != "\n":
                j += 2 if text[j] == "\\" else 1
            i = j + 1
            continue
        if c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
            if depth < 0:
                return f"a stray }} on line {text.count(chr(10), 0, i) + 1}"
        i += 1
    return f"{depth} {{ not closed" if depth else None


def read_template(path=TEMPLATE, sizes=None):
    """The page template: the shell at `path` with every include line replaced by its part.
    Fails the build on a malformed, missing, duplicate or nested include, a part no include names
    (orphan), a byte-order mark, a part without a final newline, a path outside the part folders
    (`..`, absolute, another extension) and a CSS part whose braces do not balance. `sizes`, when
    a dict, gets the UTF-8 bytes per part folder and of the shell itself ("shell")."""
    base = os.path.dirname(os.path.abspath(path))
    with open(path, encoding="utf-8") as f:
        shell = f.read()
    if shell.startswith("﻿"):
        raise SystemExit(f"template: {path} starts with a byte-order mark")
    names = INCLUDE_LINE.findall(shell)
    if shell.count("<!--#include") != len(names):
        raise SystemExit("template: an include must be a line of its own: <!--#include css/name.css-->")
    seen, parts = set(), {}
    for name in names:
        m = INCLUDE_NAME.fullmatch(name)
        if not m or m.group(1) != m.group(2):
            raise SystemExit(f"template: include {name!r} is not <css|js|html>/<name>.<same extension> "
                             "(no '..', no absolute path)")
        if name in seen:
            raise SystemExit(f"template: {name} is included twice")
        seen.add(name)
        p = os.path.join(base, *name.split("/"))
        if not os.path.isfile(p):
            raise SystemExit(f"template: include {name} not found ({p})")
        with open(p, encoding="utf-8") as f:
            text = f.read()
        if text.startswith("﻿"):
            raise SystemExit(f"template: {name} starts with a byte-order mark")
        if not text.endswith("\n"):
            raise SystemExit(f"template: {name} does not end with a newline")
        if "<!--#include" in text:
            raise SystemExit(f"template: {name} holds an include (parts are never nested)")
        if m.group(1) == "css" and name not in CSS_BRACE_ALLOW and (why := css_brace_problem(text)):
            raise SystemExit(f"template: {name}: braces do not balance: {why}")
        parts[name] = text
    for sub in WEB_PARTS:
        folder = os.path.join(base, sub)
        for fn in sorted(os.listdir(folder)) if os.path.isdir(folder) else ():
            if f"{sub}/{fn}" not in seen:
                raise SystemExit(f"template: {sub}/{fn} is not included by {os.path.basename(path)} (orphan part)")
    if sizes is not None:
        sizes["shell"] = len(INCLUDE_LINE.sub("", shell).encode("utf-8"))
        for name, text in parts.items():
            k = name.split("/")[0]
            sizes[k] = sizes.get(k, 0) + len(text.encode("utf-8"))
    return INCLUDE_LINE.sub(lambda m: parts[m.group(1)], shell)


def drift_check(tpl, bundle):
    """Fail if the template (read_template) references a top-level bundle field that doesn't exist.

    Catches typos and stale fields at build time instead of shipping undefined
    values to the page.
    """
    problems = []
    for key in sorted(set(re.findall(r"\bDATA\.([A-Za-z_][A-Za-z0-9_]*)", tpl))):
        if key not in bundle["data"]:
            problems.append(f"DATA.{key}")
    for key in sorted(set(re.findall(r"\bMETA\.([A-Za-z_][A-Za-z0-9_]*)", tpl))):
        if key not in ("bundle_version", "generated_at", "data_through", "data_hash"):
            problems.append(f"META.{key}")
    pv = re.search(r"const PAGE_BUNDLE_VERSION = (\d+);", tpl)
    if not pv or int(pv.group(1)) != SUPPORTED_BUNDLE_VERSION:
        problems.append(f"template PAGE_BUNDLE_VERSION {pv.group(1) if pv else 'missing'} "
                        f"!= SUPPORTED_BUNDLE_VERSION {SUPPORTED_BUNDLE_VERSION}")
    for const in ("FIXTURES", "RESULTS", "NOTES"):
        if f"/*__{const}__*/" not in tpl:
            problems.append(f"missing placeholder /*__{const}__*/")
    if problems:
        raise SystemExit("schema drift: template references unknown bundle fields:\n  "
                         + "\n  ".join(problems))


def live_origin(local):
    """The engine origin the Market tab calls (FACEOFF_LIVE_ORIGIN), "" when unset (the tab then shows
    its no-data state). Anything but LIVE_ORIGIN (or a localhost port in a local build) fails the build:
    the page may only call a host the Privacy Policy names."""
    v = (os.environ.get("FACEOFF_LIVE_ORIGIN") or "").strip().rstrip("/")
    if not v or v == LIVE_ORIGIN or (local and LIVE_LOCAL.fullmatch(v)):
        return v
    raise SystemExit(f"FACEOFF_LIVE_ORIGIN must be {LIVE_ORIGIN} (or a localhost port in a local build); "
                     "a new host needs build_viewer.LIVE_ORIGIN, page_smoke.ALLOWED_ORIGINS and the Privacy Policy")


def main(out_path):
    # --- bundle contract -----------------------------------------------------
    # The viewer renders EXCLUSIVELY from viewer/data-bundle.json (schema:
    # docs/site/bundle-schema.md). build_data() is kept for the bundle emitter
    # (viewer/build_bundle.py); this writer never computes inline. If the bundle
    # is missing, corrupt, or a version we don't understand, load_bundle() FAILS
    # LOUD — a broken build must never silently publish stale or partial numbers.
    # The previously deployed page (built from the last good bundle) keeps serving.
    bundle = load_bundle(os.path.join(HERE, BUNDLE_NAME))
    data = bundle["data"]
    # teams that no longer compete (data/inactive_teams.json): hidden from team lists,
    # pickers, search and standings; their past matches stay in the record
    inactive_path = os.path.join(ROOT, "data", "inactive_teams.json")
    if os.path.exists(inactive_path):
        with open(inactive_path, encoding="utf-8") as f:
            for row in json.load(f):
                t = row.get("team") if isinstance(row, dict) else None
                if t in data["teams"]:
                    data["teams"][t]["inactive"] = True
    meta = {k: bundle[k] for k in ("bundle_version", "generated_at",
                                   "data_through", "data_hash")}
    assets = json.load(open(os.path.join(HERE, "assets.json"), encoding="utf-8"))
    names = sorted(data["teams"])
    events, teams = data["events"], data["teams"]
    pairs, epairs = data["pairs"], data["epairs"]
    out_dir = os.path.dirname(os.path.abspath(out_path))
    imw = ImageWriter(out_dir)
    media_dir = lambda sub: {k: imw.url(v) for k, v in media_files(sub).items()}
    ev_logos = pinned_logos("events", assets["event_logos"])   # a hand-pinned logo wins over the download
    images = {
        "logos": team_logos(assets, imw),
        "maps": {mp: imw.url(v["path"]) for mp, v in assets["maps"].items()},
        "flags": {c: imw.url(p) for c, p in assets["flags"].items() if p},
        "events": {s: imw.url(p) for s, p in ev_logos.items() if p},
        # each event logo's width / height: the page sizes logos by area, not by one box (template evHead)
        "evar": {s: r for s, p in ev_logos.items() if p and (r := image_ratio(os.path.join(ROOT, p)))},
        # tournament art: data/raw/media/art/events/<event slug>.<ext> supplied by hand for one event,
        # else key art generated from the event logo's colours (event_art), else map art from the pool
        "evart": media_dir("events"),
        "evgen": {s: imw.put(svg.encode("utf-8"), ".svg") for s, svg in EA.all_event_art(assets, ROOT).items()},
        # each event logo's first saturated colour (tints the tournament art), from team_colors' decoder
        "evcolor": event_colors(ev_logos),
        "maptint": map_tints(assets["maps"]),
        # the site background (data/raw/media/backgrounds/: a dark arena with teal fog).
        # major: one fixed PGL artwork, fetched only while the Major tab is open.
        # crest: the gold lion beside the stage title, fetched when that tab renders
        "site": {k: imw.url(p) for k, p in (("bg", SITE_BG), ("major", MAJOR_BG), ("crest", MAJOR_CREST)) if os.path.exists(os.path.join(ROOT, p))},
    }
    # Major-only display aliases (major_data.DISPLAY_ALIASES: GOSH for BC.Game at Singapore 2026), their logos
    # written before imw.prune; inlined in the DATA.major index by major_shards
    mj_alias = MJ.display_aliases(imw.url, set((data.get("major") or {})))
    fonts = font_faces(imw)
    og = og_tags(imw.url(OG_CARD) if os.path.exists(os.path.join(ROOT, OG_CARD)) else None)
    pruned = imw.prune()
    shards = pair_shards(data, out_dir)
    h2st = h2h_shards(data, out_dir)    # after pair_shards: Home's example matchups read DATA.h2h
    vdst = vd_shards(data, out_dir)
    rtst = rt_shards(data, out_dir)
    mjst = major_shards(data, out_dir, mj_alias)
    print(f"major section in {MAJOR_DIR}/{mjst['version']}/: {mjst['files']} files, {mjst['bytes'] // 1024} KB, "
          f"largest {mjst['largest'] // 1024} KB; index {len(json.dumps(data['major'], separators=(',', ':')))} bytes")
    # correlated maps (predictor.correlated_scorelines): the shared shock's fixed quantile nodes, so the page's one
    # fallback that builds scorelines from per-map chances (template corrScorelines: a BO5 view from map_p5) splits
    # the score as the engine does. Fixed size (SHOCK_NODES numbers); [] while series_sigma is absent / 0
    data["sn"] = [round(z, 6) for z in pr._shock_nodes(pr.CONFIG["series_sigma"])] if pr.CONFIG.get("series_sigma") else []
    plst = plays_file(data, out_dir)
    if plst:
        print(f"plays record in {PLAYS_DIR}/{plst['version']}/: {plst['plays']} plays, {plst['files']} files, "
              f"{plst['bytes'] // 1024} KB, largest {plst['largest'] // 1024} KB")
    local = os.path.basename(out_dir) != "public"
    live = live_origin(local)
    data["mkt"] = market_index(events, market_rows(), live)
    with open(os.path.join(out_dir, "mkt-calls.json"), "w", encoding="utf-8") as f:
        json.dump(market_calls(events, data["mkt"]), f, separators=(",", ":"))
    print(f"market index: {len(data['mkt']['m'])} matches with a mapped market, "
          f"{len(json.dumps(data['mkt'], separators=(',', ':')))} bytes; engine origin {live or 'not set'}")
    src_kb = {}
    tpl = read_template(sizes=src_kb)     # the shell with its css/ js/ html/ parts in place
    drift_check(tpl, bundle)
    blob = js_json(data)
    # matchup notes (display only): the compact pre-rendered copy, null when the bundle has none
    notes = ND.page_payload(bundle["notes"]) if bundle.get("notes") else None
    # every value inlined into a <script> goes through js_json; all markers are filled in one pass
    html = fill_template(tpl, {"/*__DATA__*/null": blob,
                               "/*__IMAGES__*/null": js_json(images, ascii_only=True),
                               "/*__FIXTURES__*/null": js_json(bundle["fixtures"]),
                               "/*__RESULTS__*/null": js_json(bundle["results"]),
                               "/*__META__*/null": js_json(meta, ascii_only=True),
                               "/*__NOTES__*/null": js_json(notes),
                               "<!--__FONTS__-->": fonts,
                               "<!--__OG__-->": og},
                         # last: the policy hashes the inline scripts exactly as they are written (DATA included)
                         "<!--__CSP__-->", lambda page: csp_meta(page, local=local, live=live))
    os.makedirs(out_dir, exist_ok=True)
    # a static copy of the notes snapshot under notes/<inputs_version>/ (a core file and
    # one file per quarter of history): api/notes_api.py falls back to it when the
    # function bundle lacks viewer/notes-inputs.json
    if notes:
        nst = ND.write_shards(bundle["notes"], os.path.join(out_dir, "notes"))
        print(f"notes snapshot in notes/{nst['version']}/: {nst['files']} files, "
              f"{nst['bytes'] // 1024} KB, largest {nst['largest'] // 1024} KB")
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(html)
    n_m = sum(len(e["matches"]) for e in events)
    n_p = sum(1 for e in events for m in e["matches"] if "pred" in m)
    print(f"wrote {out_path}: bundle v{bundle['bundle_version']} "
          f"(data through {bundle['data_through']}, generated {bundle['generated_at']}): "
          f"{len(events)} events, {len(teams)} teams, {n_m} matches "
          f"({n_p} pre-match calls), {len(pairs)} + {sum(len(v) for v in epairs.values())} matchups, "
          f"{len(bundle['fixtures'])} fixtures, {len(bundle['results'])} results, "
          f"{len(html.encode('utf-8')) // 1024} KB (data {len(blob.encode('utf-8')) // 1024} KB); "
          f"{len(imw.names)} images in {IMG_DIR}/ ({imw.bytes // 1024} KB, {pruned} stale removed); "
          f"matchup grids in {PAIR_DIR}/{shards['version']}/: {shards['files']} files, "
          f"{shards['bytes'] // 1024} KB, largest {shards['largest'] // 1024} KB; "
          f"head-to-head in {H2H_DIR}/{h2st['version']}/: {h2st['files']} files, {h2st['bytes'] // 1024} KB, "
          f"largest {h2st['largest'] // 1024} KB; veto chances in {VD_DIR}/{vdst['version']}/: "
          f"{vdst['files']} files, {vdst['bytes'] // 1024} KB, largest {vdst['largest'] // 1024} KB; "
          f"round tendencies in {RT_DIR}/{rtst['version']}/: {rtst['files']} files ({rtst['flagged']} with a lean), "
          f"{rtst['bytes'] // 1024} KB, largest {rtst['largest'] // 1024} KB")
    print("page source: " + ", ".join(f"{k} {v // 1024} KB" for k, v in src_kb.items()))
    # form guardrails: never silent (docs/fixes/fix-form-windows.md)
    lines = guardrail_lines(events, bundle["data_through"])
    gha = bool(os.environ.get("GITHUB_ACTIONS"))
    print(f"form guardrails: {len(lines)} scheduled call(s) flagged")
    for ln in lines:
        # a notice: the call is published and labelled on its match card; nothing in the run failed
        print(("::notice title=Form guardrail::" if gha else "  FORM GUARDRAIL ") + ln)


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, "faceoff_viewer.html"))
