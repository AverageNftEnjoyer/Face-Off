#!/usr/bin/env python3
"""
publish.py -- the publish-time predictor: the engine's call for one match, point in
time, trimmed to what the page draws.

Moved out of viewer/build_viewer.py (2026-11-16): the site build (build_data), the
simulator files (viewer/sim_build.py), the bundle emitter and the prediction
ledger's backfill (ledger/ledger_backfill.py) all publish calls this way.
build_viewer re-exports every name below for one release.

  * Timeline: series folded day by day, so a call for day D sees only days < D.
  * predict(h, a, b, day, ...): one engine call (predictor.predict_match) with
    point-in-time features, compacted (compact), with its evidence rows
    (evidence, map_evidence, form_ev_row, form_guard); each call is queued on
    VD_JOBS for the veto distribution runner (viewer/veto_dist.py).
  * compact(r, bo, cal): the published form; CALIBRATION is the version in
    force for this build (set by build_viewer.build_data, ADR-L5).
  * veto codes: VMAPS / _VCODE / veto_code / _vcode (DATA.vmaps indexes).

Changes no value: the same functions, moved. Stdlib only.
"""
import json
import os
import re
import sys
from datetime import timedelta
from typing import Any

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402,F401  (puts every code folder on sys.path)

import backtest as bt  # noqa: E402
import calibration as CAL  # noqa: E402  (the raw -> published map, ADR-L5)
import predictor as pr  # noqa: E402
import sim as SIM  # noqa: E402  (the published score split: sim.published_split, one engine with the simulator)

# teams the model makes no call for: too little known about them for a fair pick. Their matches
# stay on the tournament pages but carry no prediction, so they are left out of the record on Stats.
NO_CALL_TEAMS = {"PRIVATE"}


# Form guardrails (docs/fixes/fix-form-windows.md; evidence in data/form_ablation_report.json,
# out-of-fold calls 2024-11 .. 2026-10). They print in the build output (GitHub warnings
# in Actions) and show on the match card; they never change a number.
#   thin      either team has fewer than FORM_MIN_SERIES_30 rated series in the 30 days
#             before the call. Where one side had exactly one (a team just back from a
#             gap, n=142) favourites won 61% when the model said 67% (log loss 0.687 vs
#             0.618 overall); with none on either side (n=130) the calls held (70% / 70%).
#   disagree  opponent-adjusted form favours the rating's underdog by >= FORM_DISAGREE
#             wins per series (18% of calls). Context, not a warning: in those calls the
#             rating's favourite won MORE often than stated (74% vs 70%, n=230).
FORM_MIN_SERIES_30 = 2
FORM_DISAGREE = 0.15


# Rows of the "What moves the number" panel, in order. "stakes" is not shown:
# no source has stakes data, so it is always "none". "map_depth" (shown, not
# counted; see predictor.py w_depth) takes its place.
FACTORS = ["base_strength", "form_30d", "form_last5", "head_to_head", "map_veto", "roster", "map_depth"]
ROSTER_CODE = {(False, False): 0, (True, False): 1, (False, True): 2, (True, True): 3}


VMAPS = []                    # map names referenced by the coded BO1 / BO5 vetoes
_VCODE = "0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ"
_VSTEP = {("A", "bans"): "a", ("B", "bans"): "b", ("A", "picks"): "A", ("B", "picks"): "B"}


def veto_code(log):
    """A veto log as two characters per step: the step kind (a / b = A / B ban,
    x / y = A / B permaban, A / B = A / B pick, D = decider) then the map as
    one character indexing DATA.vmaps. 'A bans Dust2', ... -> 'a0b1A2...D6'."""
    out = []
    for step in log:
        if step.startswith("decider: "):
            kind, mp = "D", step[len("decider: "):]
        else:
            side, verb, mp = step.split(" ", 2)
            kind = _VSTEP[(side, verb)]
            if mp.endswith(" (permaban)"):
                kind, mp = ("x" if side == "A" else "y"), mp[:-len(" (permaban)")]
        if mp not in VMAPS:
            VMAPS.append(mp)
        out.append(kind + _VCODE[VMAPS.index(mp)])
    return "".join(out)


def _rescale(s, p, q):
    """Scoreline chances for one side's total moved from p to q (each side kept in proportion)."""
    return [x * q / p if p else q / len(s) for x in s]


def compact(r, bo=3, cal=CAL.IDENTITY):
    """Engine output trimmed to what the page draws.

    Published map probabilities are marginals of the same calibrated,
    shared-shock distribution as the series score. ls / l5 retain latent
    parameters for the simulator; vp / p5 condition on that slot being played.
    The page formats a set (the two
    teams, a map, the four scorelines) with largest-remainder rounding so the
    labels add to 100.00. v1 / v5 are the BO1 / BO5 vetoes in veto_code form;
    the BO1 map chance is p, and the BO5 maps are v5's picks and decider.

    `cal` is the calibration version in force (model/calibration.py): the
    series win chances (p, pf) and their bands are its map of the engine's raw
    values, and the scorelines are re-solved at the mapped chance on the point
    veto's maps with the shared match-day shock (sim.published_split, the
    simulator's and props pricer's math; owner 2026-11-10), so the page's split
    and a simulated card always match. pmf holds a hypothetical forced-play
    pool per format, aligned to that format's own selected map parameters.
    """
    s = r["series_probs_exact"]
    fac = {f["factor"]: f["marginal_pp"] for f in r["factor_breakdown"]}
    v5 = r.get("veto_bo5")
    m = lambda x: CAL.apply(cal, x)  # noqa: E731
    p, s, s5 = r["p_a_exact"], [s["p_2_0"], s["p_2_1"], s["p_1_2"], s["p_0_2"]], None
    pool = r.get("pool_map_probs_exact") or {}
    pub3 = SIM.published_maps(r["map_probs_exact"], m(p), pool=pool,
                              anchor=(r["veto_maps"][0], 0))
    maps1 = r["veto_bo1"]["maps"]
    # BO1 has one played map. Keep its published chance exactly pf[0];
    # hypothetical other maps retain their map-specific relative logits.
    pub1 = SIM.published_maps([pool.get(maps1[0], r["p_a_bo1_exact"])],
                              m(r["p_a_bo1_exact"]), pool=pool,
                              anchor=(maps1[0], 0))
    pub5 = None
    if v5:
        pub5 = SIM.published_maps(v5["map_probs_exact"], m(r["p_a_bo5_exact"]),
                                  pool=pool, anchor=(v5["maps"][0], 0))
    if bo == 5:
        s5 = [r["series_probs_bo5_exact"][k] for k in pr.BO5_KEYS]
    if r.get("veto_dist") is None:
        s = pub3["score"]
        if s5:
            s5 = pub5["score"] if pub5 else SIM.published_maps(
                [r["map_prob_bo5_exact"]] * 5, m(r["p_a_bo5_exact"]))["score"]
    elif not cal["identity"]:
        s = _rescale(s[:2], p, m(p)) + _rescale(s[2:], 1 - p, 1 - m(p))
        if s5:
            p5 = r["p_a_bo5_exact"]
            s5 = _rescale(s5[:3], p5, m(p5)) + _rescale(s5[3:], 1 - p5, 1 - m(p5))
    band = lambda b: b if cal["identity"] else [round(m(x), 3) for x in b]  # noqa: E731
    return {
        "p": m(p),
        "b": band(r["confidence_interval"]),
        "r": r["reliability"][0],
        "s": s,
        "vm": r["veto_maps"], "vp": pub3["map_p"], "ls": r["map_probs_exact"],
        # Bounded per call (~7 maps x 3 formats); pair grids are lazy shards.
        # lp preserves the raw diagnostic parameters; pm / pmf are published
        # forced-play estimates, distinct from later-slot given-played odds.
        **({"lp": {_vcode(mp): round(q, 4) for mp, q in sorted(pool.items())},
            "pm": {_vcode(mp): round(q, 4) for mp, q in sorted(pub3["pool_p"].items())},
            "pmf": {str(n): {_vcode(mp): round(q, 4) for mp, q in sorted(pub["pool_p"].items())}
                    for n, pub in ((1, pub1), (3, pub3), (5, pub5)) if pub}}
           if pool else {}),
        "v": [re.sub(r"^(A|B) (bans|picks) ", lambda m: m.group(1) + ("-" if m.group(2) == "bans" else "+"), x)
              .replace(" (permaban)", "").replace("decider: ", "D") for x in r["veto_log"]],
        "f": [round(fac.get(k, 0.0), 1) for k in FACTORS],
        "w": r["warnings"],
        "v1": veto_code(r["veto_bo1"]["veto_log"]),
        # win chance and likely range by series length: [BO1, BO5] (p / b above are BO3)
        "pf": [round(m(r["p_a_bo1_exact"]), 6), round(m(r["p_a_bo5_exact"]), 6)],
        "bf": [band(r["confidence_interval_bo1"]), band(r["confidence_interval_bo5"])],
        **({"v5": veto_code(v5["veto_log"]), "p5": pub5["map_p"], "l5": v5["map_probs_exact"]} if v5 else {}),
        # best-of-five matches also carry the exact BO5 scorelines (3-0 .. 0-3)
        **({"s5": s5} if bo == 5 else {}),
    }


def _vcode(mp):
    if mp not in VMAPS:
        VMAPS.append(mp)
    return _VCODE[VMAPS.index(mp)]


VD_JOBS = []                  # (prediction dict, engine input), filled by predict()
# the calibration version every call of this build is published under: read once, at the
# start of build_data (no mid-build swaps); the identity until then (ADR-L5)
CALIBRATION = CAL.IDENTITY


class Timeline:
    """Fold series day by day so a prediction for day D sees only days < D.
    Lower-tier series (rating data only) are folded in after each day's S/A
    series, exactly as backtest.build_dataset does."""

    def __init__(self, matches: Any, lower: Any = ()):
        self.replay = bt.Replay(matches, lower)
        self.h = self.replay.h
        self.day = None

    def at(self, day):
        assert self.day is None or day >= self.day, "days must be requested in order"
        self.replay.until(day)
        self.day = day
        return self.h


def evidence(h, inp, day):
    """The raw facts behind each factor row, as small integers (the page
    writes the words). Same point-in-time state as the prediction:
      [Elo gap A-B,
       30-day wins, losses, Elo-expected wins x10 for A, then for B,
       last-5 wins, losses for A, then for B,
       head-to-head wins A, B (365 days),
       strong maps A, B (predictor.map_depth), maps in the pool,
       roster code A * 4 + B (0 none, 1 stand-in, 2 missing IGL, 3 both)]"""
    lo = day - timedelta(days=30)
    out = [round((inp["rating_a"] - inp["rating_b"]) * bt.ELO_PER_RATING)]
    for t in (inp["team_a"], inp["team_b"]):
        g = [r for r in h.games[t] if lo <= r["date"] < day]
        w = sum(1 for r in g if r["won"])
        out += [w, len(g) - w, round(10 * sum(r["exp"] for r in g))]
    for t in (inp["team_a"], inp["team_b"]):
        g = h.games[t][-5:]
        w = sum(1 for r in g if r["won"])
        out += [w, len(g) - w]
    out += [inp["h2h"]["a_wins"], inp["h2h"]["b_wins"]]
    pool = pr._pool(inp)
    out += [pr.map_depth(inp.get("maps_raw_a"), pool), pr.map_depth(inp.get("maps_raw_b"), pool), len(pool)]
    rc = [ROSTER_CODE[(bool(r.get("standin")), bool(r.get("missing_igl")))]
          for r in (inp.get("roster_a") or {}, inp.get("roster_b") or {})]
    out.append(rc[0] * 4 + rc[1])
    return out


def valid_pool(pool):
    """An event's announced map pool, if it can drive a veto; else None (the live pool is used)."""
    pool = sorted({x for x in pool or [] if isinstance(x, str) and x})
    return pool if len(pool) >= 5 else None


def predict(h, a, b, day, title=None, bo=3, elo=False, pool=None, recs=False, keep=None):
    """Engine call with point-in-time features; `title` (the tournament page)
    lets the feature builder attach stand-in / missing-IGL flags. `pool` is the
    event's own map pool: the veto must be played on the maps the event uses,
    not on the pool inferred from recent plays. `recs` attaches each team's
    90-day map record as of `day` (the page shows it beside the veto). `keep`
    (a dict) receives a JSON copy of the engine input under "input"."""
    inp, meta = h.features({"team_a": a, "team_b": b, "date": day.isoformat(), "event_title": title})
    pool = valid_pool(pool)
    if pool and pool != inp["map_pool"]:
        inp["map_pool"] = pool
        inp["veto_ev_a"] = h.veto_evidence(a, day, pool)
        inp["veto_ev_b"] = h.veto_evidence(b, day, pool)
    if keep is not None:
        keep["input"] = json.loads(json.dumps(inp))
    out = compact(pr.predict_match(inp), bo, CALIBRATION)
    out.update(map_evidence(inp))
    out["dy"] = day.isoformat()  # exclusive evidence cutoff, including hypothetical pair grids
    out["fx"] = evidence(h, inp, day)
    if recs:
        out["mr"] = {a: inp["maps_raw_a"], b: inp["maps_raw_b"]}
    VD_JOBS.append((out, inp))
    if elo:   # pre-match Elo of both teams, so the track record can tell favourite from underdog
        out["e"] = [round(bt.ELO_INIT + (inp[k] - 1.0) * bt.ELO_PER_RATING) for k in ("rating_a", "rating_b")]
        # the Elo-only baseline the track record scores the model against: the
        # same point-in-time Elo expectation backtest.py / walkforward.py call
        # "elo_only" (meta["p_elo"], from the same pre-match state as the call)
        out["q"] = meta["p_elo"]
        # event matches only: the evidence behind the form claims, per team, and the guardrail flags
        out["ev"] = [form_ev_row(meta["form_ev_a"]), form_ev_row(meta["form_ev_b"])]
        out["g"] = form_guard(meta)
    return out


def map_evidence(inp):
    """Bounded evidence per call: 2 sides x pool maps; no I/O or model effect.

    A zero count is missing map outcomes, never an observed zero win rate.
    Avoidance uses recorded series with the map in the inferred active pool
    and the existing veto exclusion test. It is a persistent-absence inference,
    not evidence that an actual ban was observed.
    """
    pool = list(inp.get("map_pool") or pr.CONFIG["map_pool"])
    sides = {}
    for side in ("a", "b"):
        ev = inp.get("veto_ev_" + side) or {}
        avoided = pr._veto.exclusion_set(ev, pool, pr.CONFIG.get("veto_excl_alpha", 0.0))
        maps = inp.get("maps_" + side) or {}
        rows = ev.get("maps") or {}
        sides[side] = {_vcode(mp): [int((maps.get(mp) or [0.5, 0])[1]),
                                     int((rows.get(mp) or [0, 0, 0])[1]), mp in avoided]
                       for mp in pool}
    return {"mev": 1, "me": sides}


def form_ev_row(e):
    """[series in 30 days, days since the last series, gap before it (days),
    wins above Elo expectation in the 90-day window, series in that window,
    opponent-adjusted form] for one team (backtest.History.form_evidence)."""
    return [e["n30"], e["days_since"], e["prev_gap"], round(e["resid"], 2), e["n_window"], round(e["adj"], 3)]


def form_guard(meta):
    """Guardrail codes for one call: "thin_a" / "thin_b" (fewer than
    FORM_MIN_SERIES_30 rated series in 30 days), "disagree" (opponent-adjusted
    form favours the rating's underdog by >= FORM_DISAGREE)."""
    ea, eb = meta["form_ev_a"], meta["form_ev_b"]
    out = [f"thin_{s}" for s, e in (("a", ea), ("b", eb)) if e["n30"] < FORM_MIN_SERIES_30]
    gd, rd = ea["adj"] - eb["adj"], meta["elo_a"] - meta["elo_b"]
    if rd * gd < 0 and abs(gd) >= FORM_DISAGREE:
        out.append("disagree")
    return out
