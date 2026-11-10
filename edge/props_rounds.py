#!/usr/bin/env python3
"""
props_rounds.py -- round-level sub-markets for one CS2 map and a series (research tooling for the
sportsbook props study, docs/research/props-rounds-2026-11-09.md; target book clash.gg). Internal
only: nothing here reaches the site, no request, no database, no write. Stdlib only. Pistol-round
markets are out of scope (no round-by-round data).

TWO MODELS, ONE OUTPUT (the exact final-score distribution of a map; every market is read off it,
so all prices of a map are coherent and the map-winner price equals the map_p passed in)
  Both models live in model/round_dist.py since 2026-11-10 (one implementation, shared with the
  simulator model/sim.py); this module imports them back and keeps the pricing, series and rating code.
  RoundModel (the default, `default_model()`): the empirical score distribution conditional on
    the map chance. For a target map chance p (calibrated level) it weights every past S/A map (and
    its mirror, the teams swapped) by a Gaussian kernel on |logit p_i - logit p| (p_i the past
    map's point-in-time chance, calibrated by MAP_P_TEMP; bandwidth KERNEL_H = 0.20), doubles
    the weight of maps on the same map (OMEGA = 1), and then rescales the winning and losing
    halves of the distribution so P(A wins) = p exactly ("pinning"). The past maps' p_i are the
    predictor's point-in-time per-map chances (`history_rows`). It needs the cached Liquipedia
    pages in data/raw/ (round scores) and the rated history (map chances); built once a process
    (~35 s), then a few ms a map.
  Race model (the fallback, `score_vec`): every round a coin with team A's log-odds x + e on its
    CT half and x - e on its T half (e = map CT edge plus both teams' side tilts, `Tendencies`),
    x = mu + sigma * z a normal scale mixture fitted on 2023-10 .. 2024-12 maps, mu solved so
    P(A wins) = map_p; race to 13, 12-12 to MR3 overtime (first to 4 per 6-round period). It is
    structural (usable in play, no history needed) but under-states overtime and 13-11 by 1 to 3
    points and over-states totals of 20-21 by about 3 points (doc), so it is the fallback only.

  What the backtest found (2025-01 .. 2026-11, 3,975 S/A maps, walk-forward): team and map
  tendencies (side tilts, a team's closeness, the map's CT edge) add nothing measurable once the
  map chance is known (the fitted closeness weight was 0 in 7 of 8 refits); totals are a base rate
  (P(over 21.5) about 47%, OT 12.5%), barely moved by the map chance. The usable structure is the
  map chance -> margin link (handicaps), the first half being much less one-sided than the map,
  and the correlation of winner and total (combos). `rate()` turns that into limit prices.

MARKET KEYS (what map_markets / series_markets return; edge/props_sheet.py keys on these exactly)
  Orientation: "a" is team A (the team whose map_p is passed), "b" the other team. Lines are
  half-integers written with one decimal ("21.5", "-2.5", "+3.5"); outcome probabilities of one
  market sum to 1.
  Per map:
    "map_winner"              {"a", "b"}                  = map_p (pinned)
    "total:<N.5>"             {"over", "under"}           total rounds in the map, OT included
    "hcap_a:<+/-H.5>"         {"a", "b"}                  "a" = A covers: A rounds + H > B rounds
                                                          (A -2.5 covers when A wins by 3+)
    "team_total_a:<N.5>"      {"over", "under"}           A's rounds
    "team_total_b:<N.5>"      {"over", "under"}           B's rounds
    "reg_1x2"                 {"a", "draw", "b"}          regulation result, draw = 12-12 (OT)
    "ot"                      {"yes", "no"}
    "winner_total:<N.5>"      {"a_over", "a_under", "b_over", "b_under"}
    "half1_1x2"               {"a", "draw", "b"}          first 12 rounds, draw = 6-6
    "half1_score"             {"<a>-<b>": p}              first-half score from A's view ("7-5")
    "score"                   {"<a>-<b>": p}              final score from A's view ("13-9", "16-14");
                                                          OT beyond MAX_OT periods lumped into the last
  Series (series_markets; maps in play order, map k played only while undecided; the decider's
  chance is scaled by DECIDER_FACTOR because maps of a series are not independent):
    "series_winner"           {"a", "b"}                  cross-check only: props_series owns it
    "series_total:<N.5>"      {"over", "under"}           rounds over all maps played
    "series_hcap_a:<+/-H.5>"  {"a", "b"}                  round handicap over the series
    "maps_played:<N.5>"       {"over", "under"}           cross-check only: props_series owns it
  Lines produced by default: totals 17.5..26.5, handicaps -7.5..+7.5, team totals 6.5..14.5,
  winner_total 17.5..24.5, series totals 38.5..70.5. Pass `lines=` ({"total": [...], "hcap": [...],
  "team_total": [...], "winner_total": [...], "series_total": [...], "series_hcap": [...]}).

RATINGS: rate(market_key, outcome, p, decimal_odds, map_p_a=None) -> {"rating": "green" | "amber" |
  "red", "ev", "limit_amber", "limit_green", "family", "why"} from the per-family rules in the doc
  (FAMILY_RULES). Limits are decimal odds: take a price only at or above the limit.

ODDS MATH: imported from edge/props_series.py (agent A: ev, limit_decimal, decimal_to_prob, ...);
a minimal private copy is used only if that module cannot be imported.

CLI: python edge/props_rounds.py MAP_P [--map NAME] [--race]   (prints the main markets)
"""
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402,F401  (puts every code folder on sys.path)

# The round model itself (parameters, race fallback, kernel RoundModel, history, market reader) lives in
# model/round_dist.py, one implementation shared with the simulator (model/sim.py); re-exported here.
import round_dist as _RD  # noqa: E402
from round_dist import (  # noqa: E402,F401
    PARAMS, KERNEL_H, KERNEL_OMEGA, MAP_P_TEMP, MAX_OT, FINAL_KEYS, TOTAL_LINES, HCAP_LINES, TEAM_TOTAL_LINES,
    WT_LINES, SERIES_TOTAL_LINES, SERIES_HCAP_LINES, RoundModel, calibrate_map_p, default_model, history_rows,
    markets_from_dist, score_dist, score_vec, solve_mu)
from round_dist import _sig, _logit, _ln  # noqa: E402,F401
_DEFAULT = _RD._DEFAULT   # the same list: main() --race appends None to force the race model

DECIDER_FACTOR = 0.89     # P(a BO3 goes to 3 maps) / the independent-maps value, S/A BO3s before
                          # each 2025-26 quarter (0.88-0.93); props_series' SIGMA models the same thing


def _final_vec(map_p, map_name=None, team_a=None, team_b=None, tendencies=None, model=None):
    """(final vector over FINAL_KEYS, half vector) from the kernel model, else the race model."""
    if model is None and not isinstance(tendencies, RoundModel):
        model = default_model()
    if isinstance(tendencies, RoundModel):
        model, tendencies = tendencies, None
    if model is not None:
        return model.vec(map_p, map_name)
    sigma, e = adjusted(map_name, team_a, team_b, tendencies)
    return score_vec(map_p, sigma, e)


def map_markets(map_p, map_name=None, team_a=None, team_b=None, tendencies=None, lines=None, model=None):
    """Every round market of one map. map_p: the chance that team A wins the map (it is kept
    exactly). model: a RoundModel (None = default_model(), the race model when history cannot be
    loaded); `tendencies` (a Tendencies) only feeds the race model; a RoundModel passed there is
    used as the model."""
    F, H = _final_vec(map_p, map_name, team_a, team_b, tendencies, model)
    return markets_from_dist(dict(zip(FINAL_KEYS, F)), dict(enumerate(H)), lines)


def adjusted(map_name=None, team_a=None, team_b=None, tendencies=None):
    """(sigma, e) for the race model: population values, or with map / team adjustments."""
    if tendencies is None:
        return PARAMS["sigma"], PARAMS["beta_map"].get(map_name, PARAMS["beta_ct"])
    return tendencies.sigma_e(map_name, team_a, team_b)


def series_markets(map_ps, best_of=3, map_names=None, team_a=None, team_b=None,
                   tendencies=None, lines=None, model=None, decider_factor=None):
    """Series round markets. map_ps: A's chance on each map in play order (len = best_of; the
    unplayed maps' chances are still needed; before the veto pass the flat per-map chance and no
    names). The paths that reach the last map are scaled by decider_factor (default
    DECIDER_FACTOR, BO3 only) and the shorter paths rescaled to keep the total at 1."""
    lines = lines or {}
    names = list(map_names or [None] * len(map_ps))
    need = best_of // 2 + 1
    per = []
    for p, nm in zip(map_ps, names):
        F, _ = _final_vec(p, nm, team_a, team_b, tendencies, model)
        per.append([(k, w) for k, w in zip(FINAL_KEYS, F) if w > 1e-9])
    state = {(0, 0, 0, 0): 1.0}          # (wins_a, wins_b, rounds_a, rounds_b)
    done = {}
    for final in per:
        nxt = {}
        for (wa, wb, ra, rb), q in state.items():
            for (a, b), w in final:
                k = (wa + (a > b), wb + (b > a), ra + a, rb + b)
                tgt = done if (k[0] == need or k[1] == need) else nxt
                tgt[k] = tgt.get(k, 0.0) + q * w
        state = nxt
    c = (DECIDER_FACTOR if best_of == 3 else 1.0) if decider_factor is None else decider_factor
    plast = sum(q for (wa, wb, ra, rb), q in done.items() if wa + wb == best_of)
    if c != 1.0 and 0 < plast < 1:
        short = (1 - c * plast) / (1 - plast)
        done = {k: q * (c if k[0] + k[1] == best_of else short) for k, q in done.items()}
    out = {}
    pa = sum(q for (wa, wb, ra, rb), q in done.items() if wa == need)
    out["series_winner"] = {"a": pa, "b": 1 - pa}
    for L in lines.get("series_total", SERIES_TOTAL_LINES):
        ov = sum(q for (wa, wb, ra, rb), q in done.items() if ra + rb > L)
        out["series_total:" + _ln(L)] = {"over": ov, "under": 1 - ov}
    for H in lines.get("series_hcap", SERIES_HCAP_LINES):
        cv = sum(q for (wa, wb, ra, rb), q in done.items() if ra + H > rb)
        out["series_hcap_a:" + _ln(H, True)] = {"a": cv, "b": 1 - cv}
    for L in [x + 0.5 for x in range(need, best_of)]:
        ov = sum(q for (wa, wb, ra, rb), q in done.items() if wa + wb > L)
        out["maps_played:" + _ln(L)] = {"over": ov, "under": 1 - ov}
    return out


# ---------------------------------------------------------------- tendencies (point in time)
def _side_rounds(mp, as_t1):
    """(ct_won, ct_played, t_won, t_played) in regulation for one team, or None."""
    s1, s2 = mp.get("side1") or {}, mp.get("side2") or {}
    if not s1 or not s2 or mp.get("s1") is None:
        return None
    me, op = (s1, s2) if as_t1 else (s2, s1)
    ctp, tp = me.get("ct", 0) + op.get("t", 0), me.get("t", 0) + op.get("ct", 0)
    if ctp == 0 or tp == 0:
        return None
    return me.get("ct", 0), ctp, me.get("t", 0), tp


class Tendencies:
    """Team and map round tendencies from past map rows, each {"date", "map", "t1", "t2", "s1",
    "s2", "side1", "side2"} plus optional "exp_total" (the population model's expected total
    rounds for that map, which closeness is measured against). Point in time: build it from
    rows dated before the match (`as_of` skips rows on or after that date), or `add` rows day
    by day after reading a day's features (the walk-forward does that).
      beta_map[map]   pooled CT edge, half of logit(CT round rate), shrunk to the all-map edge
                      by n_maps / (n_maps + k_map)
      tilt[team]      half of (logit CT rate - logit T rate) beyond the maps' edges, shrunk by
                      n / (n + k_tilt), times params["tilt_w"]
      close[team]     sum of (total - exp_total) / (n + k_close); close_map likewise (k_map)"""

    def __init__(self, rows=(), as_of=None, params=None):
        self.P = dict(PARAMS, **(params or {}))
        self.ct = [0, 0]                 # CT rounds won, played (all maps)
        self.bym = {}                    # map -> [CT won, CT played]
        self.side = {}                   # team -> [ct_w, ct_p, t_w, t_p, n, maps list]
        self.close_t, self.close_m = {}, {}
        for r in rows:
            if as_of is None or r["date"] < as_of:
                self.add(r)

    def add(self, r):
        sr, o = _side_rounds(r, True), _side_rounds(r, False)
        if sr is not None:
            m = self.bym.setdefault(r["map"], [0, 0])
            m[0] += sr[0] + o[0]
            m[1] += sr[1] + o[1]
            self.ct[0] += sr[0] + o[0]
            self.ct[1] += sr[1] + o[1]
            for team, s in ((r["t1"], sr), (r["t2"], o)):
                d = self.side.setdefault(team, [0, 0, 0, 0, 0, {}])
                for i in range(4):
                    d[i] += s[i]
                d[4] += 1
                d[5][r["map"]] = d[5].get(r["map"], 0) + 1
        if r.get("exp_total") is not None and r.get("s1") is not None:
            res = (r["s1"] + r["s2"]) - r["exp_total"]
            for team in (r["t1"], r["t2"]):
                c = self.close_t.setdefault(team, [0.0, 0])
                c[0] += res
                c[1] += 1
            c = self.close_m.setdefault(r["map"], [0.0, 0])
            c[0] += res
            c[1] += 1

    def base(self):
        return 0.5 * _logit(self.ct[0] / self.ct[1]) if self.ct[1] else self.P["beta_ct"]

    def beta(self, map_name):
        base = self.base()
        m = self.bym.get(map_name)
        if not m or not m[1]:
            return base
        n = m[1] / 24.0
        return base + n / (n + self.P["k_map"]) * (0.5 * _logit(m[0] / m[1]) - base)

    def tilt(self, team):
        d = self.side.get(team)
        if not d or not d[4]:
            return 0.0
        exp = sum(self.beta(mn) * k for mn, k in d[5].items()) / d[4]
        raw = 0.5 * (_logit((d[0] + 1) / (d[1] + 2)) - _logit((d[2] + 1) / (d[3] + 2))) - exp
        return self.P.get("tilt_w", 1.0) * d[4] / (d[4] + self.P["k_tilt"]) * raw

    def close(self, team):
        c = self.close_t.get(team)
        return c[0] / (c[1] + self.P["k_close"]) if c else 0.0

    def close_map(self, map_name):
        c = self.close_m.get(map_name)
        return c[0] / (c[1] + self.P["k_map"]) if c else 0.0

    def sigma_e(self, map_name, team_a, team_b):
        """(sigma, e) for team_a vs team_b on map_name (map_name None: the all-map edge)."""
        e = (self.beta(map_name) if map_name else self.base()) + self.tilt(team_a) + self.tilt(team_b)
        c = self.close(team_a) + self.close(team_b) + (self.close_map(map_name) if map_name else 0.0)
        k = math.exp(-self.P["gamma"] * c)
        sg = self.P["sigma"]
        return ([(w, x * k) for w, x in sg] if isinstance(sg, (list, tuple)) else sg * k), e


# ---------------------------------------------------------------- odds math and ratings
try:   # agent A's shared odds math
    from props_series import ev, limit_decimal  # noqa: F401
except Exception:   # private fallback, only if edge/props_series.py cannot be imported
    def ev(p, decimal):
        """Expected profit per 1 unit staked at decimal odds, if p is the true chance."""
        return p * float(decimal) - 1.0

    def limit_decimal(p, edge_needed):
        """The worst decimal price still worth taking: EV per unit >= edge_needed at chance p."""
        return (1.0 + edge_needed) / p


# Per family: the central EV needed for amber, and for green the probability haircut and the EV
# needed at the low end (p - band). green None = this family is never green on current evidence.
# From the walk-forward (docs/research/props-rounds-2026-11-09.md, "Limit-price rules").
FAMILY_RULES = {
    "total":        {"amber": 0.06, "green": None, "why": "base-rate market: the model is the population rate"},
    "team_total":   {"amber": 0.06, "green": None, "why": "untested; follows totals"},
    "series_total": {"amber": 0.06, "green": None, "why": "base-rate market; model = population"},
    "ot":           {"amber": 0.08, "green": None, "why": "long odds; model over-states OT for 70%+ favourites"},
    "reg_1x2":      {"amber": 0.08, "green": None, "why": "carries the OT leg"},
    "hcap_a":       {"amber": 0.04, "green": None, "why": "map chance -> margin link holds; vs a real book unproven"},
    "series_hcap_a": {"amber": 0.06, "green": None, "why": "untested; built from map handicaps"},
    "winner_total": {"amber": 0.05, "green": None, "why": "correlation of winner and total; mixed sides in test"},
    "half1_1x2":    {"amber": 0.03, "green": (0.03, 0.02), "why": "first half far less one-sided than the map; green only on the map underdog's half"},
    "score":        {"amber": 0.10, "green": None, "why": "exact score, high variance, untested"},
    "half1_score":  {"amber": 0.10, "green": None, "why": "exact score, high variance, untested"},
    "map_winner":   {"amber": None, "green": None, "why": "props_series owns map winners"},
    "series_winner": {"amber": None, "green": None, "why": "props_series owns it"},
    "maps_played":  {"amber": None, "green": None, "why": "props_series owns it"},
}


def rate(market_key, outcome, p, decimal_odds, map_p_a=None):
    """Green / amber / red for one outcome at one price, with its limit prices (decimal odds).
    p: this module's probability of the outcome; map_p_a: team A's map chance (the OT rule and
    the first-half underdog rule need it; without it neither red-by-rule nor green applies)."""
    fav_p = None if map_p_a is None else max(map_p_a, 1 - map_p_a)
    dog = None if map_p_a is None else ("b" if map_p_a >= 0.5 else "a")
    fam = market_key.split(":")[0]
    rule = FAMILY_RULES.get(fam, {"amber": 0.10, "green": None, "why": "unknown family"})
    e = ev(p, decimal_odds) if p > 0 else -1.0
    out = {"family": fam, "ev": e, "limit_amber": None, "limit_green": None, "why": rule["why"]}
    if rule["amber"] is None or p <= 0.02 or p >= 0.98:
        out["rating"] = "red"
        return out
    if fam in ("ot", "reg_1x2") and fav_p is not None and fav_p >= 0.7 and outcome in ("yes", "draw"):
        out.update(rating="red", why="model over-states OT when the favourite is 70%+ (8.0% seen vs 10.9%)")
        return out
    out["limit_amber"] = limit_decimal(p, rule["amber"])
    if rule["green"] and (fam != "half1_1x2" or outcome == dog):
        band, need = rule["green"]
        if p - band > 0:
            out["limit_green"] = limit_decimal(p - band, need)
    if out["limit_green"] and decimal_odds >= out["limit_green"]:
        out["rating"] = "green"
    elif decimal_odds >= out["limit_amber"]:
        out["rating"] = "amber"
    else:
        out["rating"] = "red"
    return out


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(description="Round markets of one map (props research).")
    ap.add_argument("map_p", type=float, help="team A's chance to win the map")
    ap.add_argument("--map")
    ap.add_argument("--race", action="store_true", help="the race model only (no history)")
    a = ap.parse_args(argv)
    if a.race:
        _DEFAULT.append(None)
    m = map_markets(a.map_p, a.map)
    for k in ("map_winner", "reg_1x2", "ot", "total:20.5", "total:21.5", "total:22.5", "hcap_a:-2.5",
              "hcap_a:-3.5", "hcap_a:+3.5", "half1_1x2", "winner_total:21.5"):
        print(f"{k:20s}", {o: round(v, 4) for o, v in m[k].items()})
    return 0


if __name__ == "__main__":
    sys.exit(main())
