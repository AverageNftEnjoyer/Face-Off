#!/usr/bin/env python3
"""
ml_features_plus.py -- the overhaul's extra point-in-time features (O1): every
factor family the learned pre-match model may use beyond evaluation/ml_features.py,
for every rated (S/A) series, in team a's view.

  extra_features(records=None, lower=None, rounds=None, vrs=None, leaky=False)
        -> {match_id: {col: value}}        one entry per series of `records`
  map_features(records=None, lower=None, rounds=None, vrs=None, leaky=False)
        -> {(match_id, map_no): {col: value}}   one entry per map with a winner
           (map_no 1-based, as ml_features.map_table's "map_no")
  FEATURES  [{"name", "family", "how", "growth"}] documents every column
  leakage()  the perturbation test (ml_features' style) over every column

Join: ml_features.join(table, extra_features(), "x") for series rows;
ml_features.join(map_rows, map_features(), "xm", key=lambda r: (r["match_id"], int(r["map_no"]))).
Values are float or None (missing). Columns already in ml_features.SERIES (p_elo,
elo_diff, form30, n30, the form evidence, h2h counts, bo, tier, roster flags) are
not repeated. No market prices (joined separately from W2's store).

Families (FEATURES has one entry per column):
  engine    the shipped engine (predictor._compute on build_dataset's inputs, the
            same inputs walkforward gives it): probability, log-odds, factor deltas
  rating    Elo variants (K 16 / 48, 180-day decay, map-level), a round-share
            rating, per-map round and win strength on the 90-day pool weighted
            by how likely each map is to be played
  players   W8's player plus-minus (model/player_rating.py) over the five who
            play, its variance, lineup-change / new-player / inferred flags, player
            experience; the handle splits techno/techno4k, roman/rmn,
            expsasiki/sasiki are merged here (an extra alias rule, this module only)
  form      result minus Elo expectation over the last 5 / 10 series, map-level
            residual, round-share level, residual and trend, streak
  schedule  series and maps in the last 7 / 14 days, deep-run hangover, the
            previous event, a travel proxy (an offline event in another country)
  context   LAN / online, prize pool, stage (playoff, distance from the final),
            an elimination proxy, days since the event began, a Major flag, the
            team's record at the event so far. Read from the rated event's OWN
            page (its infobox and its {{Match}} sections, viewer/events.py
            helpers on the cached Liquipedia text); never the context store (ADR-001)
  vrs       point-in-time VRS (model/vrs_ref.py: published < D): standing, points,
            rank among the active pool, Elo-rank vs VRS-rank divergence
  h2h       head-to-head residual (vs Elo expectation, all meetings, 1-year
            half-life, shrunk) and its map-level twin; Elo-gap interactions
            (format-adjusted p_elo, top-20 pair flag, Elo gap x top-20 pair)

POINT IN TIME: one walk over backtest.day_groups. Day D's features are taken from
state holding only series dated < D (S/A; lower-tier series only through
backtest.History's Elo, as build_dataset), then day D is folded in. Facts of the
series itself that are known before it starts are used: its format, its event page's
infobox (type, prize, dates, place), its stage (bracket position on the page), the
five who play (W8's rule: lineups are announced; Liquipedia participant lists).
leaky=True folds day D in first: the leakage check's canary.

GROWTH: output = one dict per series (~2,500, ~150 columns) and one per map
(~5,500); state = per team (ratings, last 90 days of maps) and per player (W8) and
per event page (infobox and stage index, ~100 pages). Built in memory by training
code in a few seconds; never written to data/, Neon or the page. In-run caches:
the parsed round scores, event pages and lineup inputs (module globals, reset by
a new process).

Training code; nothing in model/, the site build or the daily refresh imports it.

USAGE (from the repo root):
    python evaluation/ml_features_plus.py          # coverage, runtime, leakage check
    python evaluation/ml_features_plus.py --quick  # coverage and runtime only
"""
import copy
import math
import os
import random
import re
import sys
import time
from collections import Counter, defaultdict
from datetime import date, timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402,F401  (puts every code folder on sys.path)

import backtest as bt  # noqa: E402
import player_rating as PR  # noqa: E402
import predictor as pr  # noqa: E402
import vrs_ref  # noqa: E402

# ------------------------------------------------------------------ settings (fixed before any score)
ELO_VARIANTS = {"k16": (16.0, None), "k48": (48.0, None), "hl180": (32.0, 180.0)}  # (K, decay half-life days)
MAP_ELO_K = 16.0          # map-level Elo: one update per map
RR_K = 40.0               # round-share rating: one update per map with rounds
MAP_WINDOW = 90           # per-map strength window (days), as the engine's map rates
MAP_SHRINK = 4.0          # per-map strength: sum of residuals / (n + MAP_SHRINK)
PL_CFG = {"s0": 0.15, "q": 0.0, "m0": 0.0, "g": 0.0}    # W8's most-chosen config
PL_CFG_R = {"s0": 0.15, "q": 0.0, "m0": 0.0, "g": 0.5}  # the same with the round-share target
ROOKIE_MAPS = 10          # a player with fewer prior rated maps is a rookie
H2H_HALF_LIFE = 365.0
H2H_SHRINK = 3.0
H2H_MAP_SHRINK = 5.0
HANGOVER_SERIES, HANGOVER_DAYS = 4, 4    # engine-overhaul H8b's definition
TRAVEL_DAYS = 21          # an earlier event this recent counts for the travel proxy
ACTIVE_DAYS = 90          # active pool for ranks (backtest.ACTIVE_DAYS)
TOP_N = 20
EVENT_SPAN = 60           # an ancestor page starting this many days before a stage page is its event
LEAK_DAYS = 10
FROM_FINAL = {"Grand final": 0, "Third-place match": 1, "Semifinal": 1, "Quarterfinal": 2,
              "Round of 16": 3, "Round of 32": 4}

# ------------------------------------------------------------------ the feature list
FEATURES = []


def _f(name, family, how, growth="per series"):
    FEATURES.append({"name": name, "family": family, "how": how, "growth": growth})


for _n, _h in (("eng_p", "shipped engine BO3 P(a) = sigmoid(T * raw / k), predictor._compute on build_dataset's inputs"),
               ("eng_p_fmt", "the engine's P(a) for the series' own format (BO1 q, BO5 from q; predict_match's rule)"),
               ("eng_logit", "logit of eng_p_fmt"),
               ("eng_raw", "summed factor log-odds before the uncertainty shrink"),
               ("eng_shrink", "1 / k, the engine's uncertainty shrink"),
               ("eng_sd", "the engine's logit standard deviation s"),
               ("eng_f_base", "base_strength factor log-odds"),
               ("eng_f_form30", "form_30d factor log-odds"),
               ("eng_f_form5", "form_last5 factor log-odds"),
               ("eng_f_h2h", "head_to_head factor log-odds"),
               ("eng_f_roster", "roster factor log-odds (stand-in / missing IGL)"),
               ("eng_f_newcomer", "newcomer factor log-odds (0 when absent)"),
               ("eng_veto_logit", "logit of the veto simulation's own series P(a) (weight 0 in the engine)"),
               ("eng_depth_diff", "map-pool depth a - b (predictor.map_depth on the 90-day raw rates)")):
    _f(_n, "engine", _h + "; in-sample for the weights before 2025-10-08")
for _v, (_k, _hl) in ELO_VARIANTS.items():
    _f(f"elo_{_v}_diff", "rating", f"S/A-only Elo a - b, K {_k:g} x best-of weight"
       + (f", decayed toward 1500 with a {_hl:g}-day half-life between series" if _hl else ""), "per team")
_f("elo_map_diff", "rating", f"map-level Elo a - b: one K {MAP_ELO_K:g} update per map won/lost", "per team")
_f("rr_diff", "rating", f"round-share rating a - b: per map, K {RR_K:g} x (rounds share - expected share), "
   "expected share = 1 / (1 + 10^(-diff/400))", "per team")
_f("rr_e", "rating", "expected round share of a from rr_diff")
for _s in "ab":
    _f(f"rmap_pool_{_s}", "rating", f"veto-weighted per-map round strength of {_s}: per pool map, its "
       f"round-share residual vs the round rating over {MAP_WINDOW} days, shrunk (n + {MAP_SHRINK:g}); weights below",
       "per team x map, capped to the window")
_f("rmap_vw_diff", "rating", "expected-veto-weighted round strength a - b: pool maps weighted by "
   "1 + both teams' plays of the map in 90 days (normalised): the maps likely to be played")
_f("wmap_vw_diff", "rating", "the same weighting over map-win residuals (map won - Elo map chance), 90 days, shrunk")
_f("rmap_best3_diff", "rating", "mean of each side's 3 strongest pool maps by round strength, a - b")
for _s in "ab":
    _f(f"pl_s_{_s}", "players", f"W8 player strength of {_s}: sum of the five's means (config {PL_CFG})", "per player")
    _f(f"pl_v_{_s}", "players", f"sum of the five's variances (uncertainty) of {_s}", "per player")
_f("pl_diff", "players", "pl_s_a - pl_s_b")
_f("pl_p_fmt", "players", "the rating's series P(a) for the format (map p with the variance shrink)")
_f("pl_logit_minus_elo", "players", "logit(pl_p_fmt) - logit(p_elo for the format)")
_f("plr_diff", "players", f"strength a - b under the round-share target (config {PL_CFG_R})")
for _s in "ab":
    _f(f"lu_prev_{_s}", "players", f"players of {_s}'s five not in its previous known five")
    _f(f"lu_core_{_s}", "players", f"players of {_s}'s five not in its 30-day core (W8 core rule)")
    _f(f"lu_new_{_s}", "players", f"players of {_s}'s five never before in one of its fives (stand-in / signing)")
    _f(f"lu_inferred_{_s}", "players", f"1 if {_s}'s five is inferred (override or Liquipedia list, not Valve)")
    _f(f"pl_exp_{_s}", "players", f"mean log(1 + prior rated maps) of {_s}'s five", "per player")
    _f(f"pl_rookies_{_s}", "players", f"players of {_s}'s five with < {ROOKIE_MAPS} prior rated maps")
for _s in "ab":
    _f(f"res5_{_s}", "form", f"{_s}: mean (won - Elo expectation) over its last 5 S/A series")
    _f(f"res10_{_s}", "form", f"{_s}: the same over its last 10")
    _f(f"mres30_{_s}", "form", f"{_s}: mean (map won - Elo map chance) over maps in 30 days", "per team x map")
    _f(f"rs5_{_s}", "form", f"{_s}: mean round share over the maps of its last 5 series")
    _f(f"rs_trend_{_s}", "form", f"{_s}: rs5 minus its mean round share over 90 days")
    _f(f"rres10_{_s}", "form", f"{_s}: mean round-share residual vs the round rating over its last 10 maps (opponent-adjusted)")
    _f(f"streak_{_s}", "form", f"{_s}: signed run of its latest results (+3 = three wins in a row)")
for _s in "ab":
    _f(f"n7_{_s}", "schedule", f"{_s}: S/A series in the 7 days before D")
    _f(f"n14_{_s}", "schedule", f"{_s}: S/A series in the 14 days before D")
    _f(f"maps7_{_s}", "schedule", f"{_s}: S/A maps in the 7 days before D")
    _f(f"prev_ev_n_{_s}", "schedule", f"{_s}: its series at its previous event (another event name)")
    _f(f"prev_ev_days_{_s}", "schedule", f"{_s}: days since its last series at that previous event")
    _f(f"hangover_{_s}", "schedule", f"{_s}: 1 if that event had >= {HANGOVER_SERIES} of its series and ended "
       f"<= {HANGOVER_DAYS} days before D")
    _f(f"travel_{_s}", "schedule", f"{_s}: 1 if its previous event (<= {TRAVEL_DAYS} days ago) was offline in "
       "another country than this offline event; 0 otherwise when both are known")
    _f(f"ev_w_{_s}", "context", f"{_s}: series won at this event (event name) before D")
    _f(f"ev_l_{_s}", "context", f"{_s}: series lost at this event before D")
    _f(f"elim_{_s}", "context", f"{_s}: 1 if a loss likely ends its event: a named elimination round, or "
       "a group / Swiss stage where it already has 1 loss (2 in Swiss) on this page before D, or another "
       "bracket after a loss there; 0 in groups before that; None unknown (proxy: same-day results unseen)")
_f("lan", "context", "1 Offline / 0 Online from the rated event's own infobox (deepest page giving a type)", "per event")
_f("prize_log", "context", "log10(1 + prize pool USD) from the event's infobox", "per event")
_f("major", "context", "1 if the event name says Major", "per event")
_f("ev_day", "context", "days since the event began (top event page's sdate; else its first series)")
_f("st_found", "context", "1 if the series was found among its page's {{Match}} sections")
_f("st_playoff", "context", "1 for a playoff bracket (named elimination round, 'Playoffs' / 'Matches' bracket "
   "rounds, 'Round of N'), 0 for groups, Swiss, play-in and opening stages; None otherwise")
_f("st_from_final", "context", "rounds before the final: 0 final, 1 semifinal / third place, 2 quarterfinal ...; "
   "in a round-numbered playoff bracket, its last round number minus this one")
for _s in "ab":
    _f(f"vrs_rank_{_s}", "vrs", f"{_s}'s VRS standing in the newest snapshot published before D", "per snapshot")
    _f(f"vrs_lpts_{_s}", "vrs", f"log10 of {_s}'s VRS points")
    _f(f"vrs_pool_{_s}", "vrs", f"{_s}'s VRS rank among the active pool (series in 90 days)")
    _f(f"elo_pool_{_s}", "vrs", f"{_s}'s Elo rank among the same pool")
    _f(f"vrs_div_{_s}", "vrs", f"log(elo_pool / vrs_pool) of {_s}: > 0 when VRS ranks it higher than Elo does")
_f("vrs_lpts_diff", "vrs", "vrs_lpts_a - vrs_lpts_b")
_f("vrs_age", "vrs", "days since the snapshot used was published")
_f("h2h_res", "h2h", f"sum over all earlier meetings of (a won - Elo expectation) x 0.5^(age / {H2H_HALF_LIFE:g}), "
   f"over (weight + {H2H_SHRINK:g})", "per pair (read from per-team history; nothing stored per pair)")
_f("h2h_n", "h2h", "earlier S/A meetings (all time)")
_f("h2h_mres", "h2h", f"maps of earlier meetings: sum (a won map - Elo map chance) / (maps + {H2H_MAP_SHRINK:g})")
_f("p_elo_fmt", "h2h", "p_elo converted to the series' format through the flat map chance (BO1 q, BO5)")
_f("top_pair", "h2h", f"1 if both teams are top {TOP_N} by Elo among the active pool")
_f("elo_diff_top", "h2h", "Elo gap a - b x top_pair (the top-tier sharpening lead)")
_f("elo_diff_bo", "h2h", "Elo gap a - b x the best-of (gap matters more over more maps)")
SERIES_COLS = [x["name"] for x in FEATURES]

MAP_FEATURES = []
for _s in "ab":
    MAP_FEATURES += [
        {"name": f"rmap_{_s}", "family": "rating", "growth": "per map",
         "how": f"{_s}'s round-share residual on this map over {MAP_WINDOW} days, shrunk (n + {MAP_SHRINK:g})"},
        {"name": f"rmap_n_{_s}", "family": "rating", "growth": "per map",
         "how": f"{_s}'s maps with rounds on this map in {MAP_WINDOW} days"},
        {"name": f"wmap_{_s}", "family": "rating", "growth": "per map",
         "how": f"{_s}'s map-win residual (won - Elo map chance) on this map over {MAP_WINDOW} days, shrunk"}]
MAP_FEATURES += [{"name": "rmap_diff", "family": "rating", "growth": "per map", "how": "rmap_a - rmap_b"},
                 {"name": "map_play_share", "family": "rating", "growth": "per map",
                  "how": "this map's expected-veto weight (share of both teams' 90-day plays, +1 smoothing)"}]
MAP_COLS = [x["name"] for x in MAP_FEATURES]


# ------------------------------------------------------------------ helpers
def _logit(p):
    return None if p is None else bt.logit(p)


def _fmt_p(p_bo3, best_of):
    """A BO3 series probability for another format (predictor.predict_match's rule)."""
    if best_of not in (1, 5):
        return p_bo3
    q = pr.flat_map_prob(p_bo3, 3)
    return q if best_of == 1 else sum(pr.series_scorelines([q] * 5)[:3])


def _share(rnd):
    if rnd is None or rnd[0] is None or rnd[1] is None or rnd[0] + rnd[1] <= 0:
        return None
    return rnd[0] / (rnd[0] + rnd[1])


def _e400(diff):
    return 1.0 / (1.0 + 10 ** (-diff / 400.0))


def _num(v):
    if v is None:
        return None
    return float(v)


# ------------------------------------------------------------------ static inputs (in-run cache)
_CACHE = {}


def _default_records():
    if "records" not in _CACHE:
        _CACHE["records"] = bt.load_matches()
        _CACHE["lower"] = bt.load_lower()
    return _CACHE["records"], _CACHE["lower"]


def _rounds_for(records):
    """{match_id: [(ra, rb) | None per map]} from collectors/map_rounds.build (parsed once per run)."""
    import map_rounds
    key = ("rounds", len(records), records[-1]["match_id"] if records else None)
    if key not in _CACHE:
        _CACHE[key] = PR.rounds_of(map_rounds.build(records))
    return _CACHE[key]


def _lineup_inputs():
    """W8's inputs with the extra alias rule; independent of results."""
    if "lineups" not in _CACHE:
        matches, valve, ovs, lpl, alias, store = PR.load_inputs()
        alias = dict(alias, **split_aliases(matches, valve, lpl))
        _CACHE["lineups"] = (valve, ovs, lpl, alias)
    return _CACHE["lineups"]


def split_aliases(matches, valve, lp_lineup):
    """{valve handle: liquipedia id} for handles W8's rule leaves split because the
    handle is also some Liquipedia id: a handle paired >= 2 times (sides where the
    two sources differ by one player) with one Liquipedia id and no other, where that
    id never appears as a Valve handle (so the two names are one person, not a
    stand-in for a regular). Catches techno/techno4k, roman/rmn, expsasiki/sasiki."""
    pairs = defaultdict(Counter)
    handles = Counter()
    for r in valve.values():
        for s in "ab":
            for p in r.get(s) or []:
                handles[PR.norm(p)] += 1
    for m in matches:
        rec = valve.get(PR.key(m)) or {}
        for side, team in (("a", m["team_a"]), ("b", m["team_b"])):
            v, lp = rec.get(side), lp_lineup(team, m)
            if not v or not lp:
                continue
            vs, ls = {PR.norm(p) for p in v}, {PR.norm(p) for p in lp}
            vo, lo = vs - ls, ls - vs
            if len(vo) == 1 and len(lo) == 1:
                pairs[next(iter(vo))][next(iter(lo))] += 1
    out = {}
    for h, c in pairs.items():
        if len(c) == 1:
            (lp, n), = c.items()
            if n >= 2 and not handles[lp]:
                out[h] = lp
    return out


def _event_context(records):
    """{event_page: {"lan", "prize", "sdate", "country", "swiss", "stages": {(day, frozenset): (stage, kind)}}}
    from the cached Liquipedia text of each rated event page and its ancestors (the
    rated event's own infobox; collectors' page cache, offline). Independent of results."""
    pages = sorted({m.get("event_page") for m in records if m.get("event_page")})
    key = ("events", tuple(pages))
    if key in _CACHE:
        return _CACHE[key]
    import collect_liquipedia as C
    import events as E
    import lpfetch
    need = sorted({"/".join(p.split("/")[:i]) for p in pages for i in range(1, p.count("/") + 2)})
    texts = {}
    for i in range(0, len(need), 8):
        texts.update({k: v for k, v in lpfetch.wikitext(need[i:i + 8], offline=True, strict=False).items() if v})
    alias = dict(C.cached_aliases())
    names = set(alias.values())
    for src, dst in C.cached_page_redirects().items():
        if src not in names:
            alias.setdefault(src, dst)
    for n in sorted(names):
        alias.setdefault(n.lower(), n)
    out = {}
    for p in pages:
        chain = ["/".join(p.split("/")[:i]) for i in range(p.count("/") + 1, 0, -1)]   # deepest first
        ibs = [E.infobox(texts.get(t, ""), "Infobox league") for t in chain]

        def first(k, ibs=ibs):
            for ib in ibs:
                v = (ib.get(k) or "").strip()
                if v:
                    return v
            return None
        typ = (first("type") or "").lower()
        prize = first("prizepoolusd")
        try:
            prize = float(prize.replace(",", "")) if prize else None
        except ValueError:
            prize = None
        dates = [(ib.get("sdate") or "").strip()[:10] for ib in ibs]
        dates = [v if len(v) == 10 and v[4] == "-" else None for v in dates]
        sd = next((v for v in dates if v), None)       # the page's own start (deepest page giving one)
        for v in reversed(dates):                     # an ancestor's start within EVENT_SPAN days of it:
            if v and sd and v <= sd and (date.fromisoformat(sd) - date.fromisoformat(v)).days <= EVENT_SPAN:
                sd = v                                # the whole event's start (not a season circuit's)
                break
        txt = texts.get(p, "")
        stages = {}
        if txt:
            for m in E.parse_matches(p, txt, alias):
                if m.get("day") and m.get("t1") and m.get("t2"):
                    stages.setdefault((m["day"], frozenset((m["t1"], m["t2"]))), (m["stage"], m["kind"]))
        fmt = (txt.split("Format", 1)[1][:3000].lower() if "Format" in txt else "")
        rmax = defaultdict(int)
        for lab, _ in stages.values():
            g = re.fullmatch(r"(Playoffs|Matches), round (\d+)", lab)
            if g:
                rmax[g.group(1)] = max(rmax[g.group(1)], int(g.group(2)))
        out[p] = {"rmax": dict(rmax), "lan": 1.0 if typ == "offline" else 0.0 if typ == "online" else None,
                  "prize": prize, "sdate": sd, "country": E.strip_markup(first("country") or "") or None,
                  "swiss": "swiss" in fmt or "SwissTable" in txt, "stages": stages}
    _CACHE[key] = out
    return out


# ------------------------------------------------------------------ rating state
class _State:
    """Everything this module tracks beyond backtest.History, from folded series only."""

    def __init__(self):
        self.elo = {v: {} for v in ELO_VARIANTS}          # variant -> team -> (rating, last ordinal)
        self.map_elo = defaultdict(lambda: 1500.0)
        self.rr = defaultdict(lambda: 1500.0)
        self.maps = defaultdict(list)    # team -> [(ord, map, won, q, share, rr_resid)]
        self.series = defaultdict(list)  # team -> [(ord, event, page, won, exp, n_maps, share)]
        self.player_maps = Counter()
        self.lk = 0                      # 1 in the leaky canary (reads include day D)

    def elo_of(self, v, team, o):
        k, hl = ELO_VARIANTS[v]
        r, last = self.elo[v].get(team, (1500.0, None))
        if hl and last is not None:
            r = 1500.0 + (r - 1500.0) * 0.5 ** ((o - last) / hl)
        return r

    def add(self, m, o, exp_a, rnd, fv):
        a, b = m["team_a"], m["team_b"]
        a_won = m["winner"] == a
        bo = m.get("best_of", 3)
        for v, (k, _) in ELO_VARIANTS.items():
            ea, eb = self.elo_of(v, a, o), self.elo_of(v, b, o)
            na, nb = bt.elo_update(ea, eb, a_won, bo, k=k)
            self.elo[v][a], self.elo[v][b] = (na, o), (nb, o)
        q = bt.map_prob_from_series(exp_a, bo)
        shares = {a: [], b: []}
        for i, x in enumerate(m.get("maps") or []):
            if x.get("winner") not in (a, b):
                continue
            won = x["winner"] == a
            ea, eb = self.map_elo[a], self.map_elo[b]
            d = MAP_ELO_K * ((1.0 if won else 0.0) - _e400(ea - eb))
            self.map_elo[a], self.map_elo[b] = ea + d, eb - d
            sh = _share(rnd[i] if i < len(rnd) else None)
            res = None
            if sh is not None:
                ra, rb = self.rr[a], self.rr[b]
                e = _e400(ra - rb)
                res = sh - e
                self.rr[a], self.rr[b] = ra + RR_K * res, rb - RR_K * res
                shares[a].append(sh)
                shares[b].append(1 - sh)
            self.maps[a].append((o, x["map"], won, q, sh, res))
            self.maps[b].append((o, x["map"], not won, 1 - q, None if sh is None else 1 - sh,
                                 None if res is None else -res))
        n_maps = sum(1 for x in m.get("maps") or [] if x.get("winner") in (a, b))
        for t, won, e in ((a, a_won, exp_a), (b, not a_won, 1 - exp_a)):
            sh = sum(shares[t]) / len(shares[t]) if shares[t] else None
            self.series[t].append((o, m.get("event"), m.get("event_page"), won, e, n_maps, sh))
        f = fv.get(m["match_id"]) or {}
        for s in "ab":
            for p in f.get(s) or ():
                self.player_maps[p] += n_maps

    def map_strength(self, team, o):
        """{map: [round resid sum, n with rounds, win resid sum, n]} over MAP_WINDOW days before o."""
        out = defaultdict(lambda: [0.0, 0, 0.0, 0])
        for (d, mp, won, q, sh, res) in reversed(self.maps[team]):
            if d < o - MAP_WINDOW:
                break
            if d >= o + self.lk:      # lk = 1 only in the leaky canary: day D itself is read
                continue
            x = out[mp]
            if res is not None:
                x[0] += res
                x[1] += 1
            x[2] += (1.0 if won else 0.0) - q
            x[3] += 1
        return out


# ------------------------------------------------------------------ one row
def _play_weights(pool, msa, msb):
    """Expected-veto weight of each pool map: 1 + both teams' plays of it in MAP_WINDOW days."""
    z = (0.0, 0, 0.0, 0)
    return {mp: 1.0 + msa.get(mp, z)[3] + msb.get(mp, z)[3] for mp in pool}


def _engine(inp, bo):
    C = pr._compute(dict(inp))
    f = {x[0]: x[1] for x in C["factors"]}
    p3 = pr.sigmoid(C["T"] * C["raw"] / C["shrink_k"])
    pf = _fmt_p(p3, bo)
    pool = pr._pool(inp)
    da = pr.map_depth(inp.get("maps_raw_a", inp.get("maps_a")), pool)
    db = pr.map_depth(inp.get("maps_raw_b", inp.get("maps_b")), pool)
    return {"eng_p": p3, "eng_p_fmt": pf, "eng_logit": _logit(pf), "eng_raw": C["raw"],
            "eng_shrink": 1.0 / C["shrink_k"], "eng_sd": C["s"],
            "eng_f_base": f.get("base_strength"), "eng_f_form30": f.get("form_30d"),
            "eng_f_form5": f.get("form_last5"), "eng_f_h2h": f.get("head_to_head"),
            "eng_f_roster": f.get("roster"), "eng_f_newcomer": f.get("newcomer", 0.0),
            "eng_veto_logit": _logit(C["veto"]["p_series_a"]), "eng_depth_diff": float(da - db)}


def _side_form(st, h, team, o, dt):
    cut, dcut = o + st.lk, dt + timedelta(days=st.lk)
    g = [r for r in h.games.get(team, []) if r["date"] < dcut]
    out = {}
    for n, k in ((5, "res5"), (10, "res10")):
        last = g[-n:]
        out[k] = (sum((1.0 if r["won"] else 0.0) - r["exp"] for r in last) / len(last)) if last else None
    mm = [x for x in st.maps[team] if o - 30 <= x[0] < cut]
    out["mres30"] = (sum((1.0 if x[2] else 0.0) - x[3] for x in mm) / len(mm)) if mm else None
    ser = [x for x in st.series[team] if x[0] < cut]
    s5 = [x[6] for x in ser[-5:] if x[6] is not None]
    out["rs5"] = sum(s5) / len(s5) if s5 else None
    s90 = [x[4] for x in st.maps[team] if o - 90 <= x[0] < cut and x[4] is not None]
    out["rs_trend"] = (out["rs5"] - sum(s90) / len(s90)) if (s5 and s90) else None
    rr = [x[5] for x in st.maps[team] if x[0] < cut and x[5] is not None][-10:]
    out["rres10"] = sum(rr) / len(rr) if rr else None
    k = 0
    for x in reversed(ser):
        if k == 0:
            k = 1 if x[3] else -1
        elif (k > 0) == bool(x[3]):
            k += 1 if k > 0 else -1
        else:
            break
    out["streak"] = float(k) if ser else None
    # schedule
    out["n7"] = float(sum(1 for x in ser if x[0] >= o - 7))
    out["n14"] = float(sum(1 for x in ser if x[0] >= o - 14))
    out["maps7"] = float(sum(x[5] for x in ser if x[0] >= o - 7))
    return out, ser


def _side_event(ser, m, o, ectx):
    """Event record so far, previous event, hangover, travel, elimination proxy."""
    ev, page = m.get("event"), m.get("event_page")
    here = [x for x in ser if x[1] == ev]
    out = {"ev_w": float(sum(1 for x in here if x[3])), "ev_l": float(sum(1 for x in here if not x[3]))}
    prev = [x for x in ser if x[1] != ev]
    if prev:
        pev = prev[-1][1]
        pser = [x for x in prev if x[1] == pev]
        last = pser[-1]
        out["prev_ev_n"] = float(len(pser))
        out["prev_ev_days"] = float(o - last[0])
        out["hangover"] = 1.0 if (len(pser) >= HANGOVER_SERIES and o - last[0] <= HANGOVER_DAYS) else 0.0
        cur, pc = ectx.get(page) or {}, ectx.get(last[2]) or {}
        if o - last[0] <= TRAVEL_DAYS and cur.get("lan") == 1.0 and pc.get("lan") == 1.0 \
                and cur.get("country") and pc.get("country"):
            out["travel"] = 1.0 if cur["country"] != pc["country"] else 0.0
        elif cur.get("lan") is not None:
            out["travel"] = 0.0
        else:
            out["travel"] = None
    else:
        out.update(prev_ev_n=None, prev_ev_days=None, hangover=0.0, travel=None)
    return out


def _stage_class(label, ec):
    """(playoff 1 / 0 / None, rounds before the final or None, Swiss round?) of a stage label
    from events.parse_matches (whose "kind" calls any bracket "playoffs", GSL groups included)."""
    if label in FROM_FINAL or label == "Grand Final":
        return 1.0, float(FROM_FINAL.get(label, 0)), False
    g = re.fullmatch(r"(Playoffs|Matches), round (\d+)", label)
    if g:
        return 1.0, float(ec.get("rmax", {}).get(g.group(1), 0) - int(g.group(2))), False
    if label.startswith("Round of"):
        return 1.0, None, False
    swiss = bool(re.fullmatch(r"(Group Stage )?Round \d+( High| Low| Mid)?", label)) or bool(ec.get("swiss"))
    if re.search(r"Group|Stage|Play-In|Round \d", label):
        return 0.0, None, swiss
    return None, None, False


def _stage_losses(ser, page):
    return sum(1 for x in ser if x[2] == page and not x[3])


def _series_row(m, inp, meta, st, h, ectx, snaps, fv, tf, pool_ranks, vrs_day):
    a, b = m["team_a"], m["team_b"]
    dt = bt._d(m["date"])
    o = dt.toordinal()
    bo = m.get("best_of", 3)
    row = _engine(inp, bo)
    # ratings
    for v in ELO_VARIANTS:
        row[f"elo_{v}_diff"] = st.elo_of(v, a, o) - st.elo_of(v, b, o)
    row["elo_map_diff"] = st.map_elo[a] - st.map_elo[b]
    row["rr_diff"] = st.rr[a] - st.rr[b]
    row["rr_e"] = _e400(row["rr_diff"])
    pool = inp.get("map_pool") or []
    msa, msb = st.map_strength(a, o), st.map_strength(b, o)
    if pool:
        w = _play_weights(pool, msa, msb)
        tot = sum(w.values())

        def rs(ms, mp):
            x = ms.get(mp)
            return x[0] / (x[1] + MAP_SHRINK) if x else 0.0

        def ws(ms, mp):
            x = ms.get(mp)
            return x[2] / (x[3] + MAP_SHRINK) if x else 0.0
        row["rmap_pool_a"] = sum(w[mp] * rs(msa, mp) for mp in pool) / tot
        row["rmap_pool_b"] = sum(w[mp] * rs(msb, mp) for mp in pool) / tot
        row["rmap_vw_diff"] = row["rmap_pool_a"] - row["rmap_pool_b"]
        row["wmap_vw_diff"] = sum(w[mp] * (ws(msa, mp) - ws(msb, mp)) for mp in pool) / tot
        best = lambda ms: sum(sorted((rs(ms, mp) for mp in pool), reverse=True)[:3]) / 3.0  # noqa: E731
        row["rmap_best3_diff"] = best(msa) - best(msb)
    # players
    sm, sr = snaps
    f = fv.get(m["match_id"]) or {}
    s = sm.get(m["match_id"])
    if s and s[0] is not None:
        row["pl_s_a"], row["pl_v_a"] = s[0], s[1]
    if s and s[2] is not None:
        row["pl_s_b"], row["pl_v_b"] = s[2], s[3]
    if s and s[0] is not None and s[2] is not None:
        row["pl_diff"] = s[0] - s[2]
        pp, _ = PR.series_p(s, bo)
        row["pl_p_fmt"] = pp
        row["pl_logit_minus_elo"] = bt.logit(pp) - bt.logit(_fmt_p(meta["p_elo"], bo))
    r2 = sr.get(m["match_id"])
    if r2 and r2[0] is not None and r2[2] is not None:
        row["plr_diff"] = r2[0] - r2[2]
    for side, team in (("a", a), ("b", b)):
        five = f.get(side)
        if not five:
            continue
        rows_t = tf.get(team, [])
        prev, core = PR.previous_five(rows_t, m["date"]), PR.core(rows_t, m["date"])
        ever = {p for d, fx in rows_t if d < m["date"] for p in fx}
        row[f"lu_prev_{side}"] = float(len(set(five) - set(prev))) if prev else None
        row[f"lu_core_{side}"] = float(len(set(five) - set(core))) if core else None
        row[f"lu_new_{side}"] = float(len(set(five) - ever)) if ever else None
        row[f"lu_inferred_{side}"] = 0.0 if f.get("src_" + side) == PR.SRC_VALVE else 1.0
        row[f"pl_exp_{side}"] = sum(math.log1p(st.player_maps[p]) for p in five) / len(five)
        row[f"pl_rookies_{side}"] = float(sum(1 for p in five if st.player_maps[p] < ROOKIE_MAPS))
    # form, schedule, event context per side
    ec = ectx.get(m.get("event_page")) or {}
    stg = ec.get("stages", {}).get((m["date"], frozenset((a, b))))
    sc = _stage_class(stg[0], ec) if stg else None
    for side, team in (("a", a), ("b", b)):
        fo, ser = _side_form(st, h, team, o, dt)
        for k, v in fo.items():
            row[f"{k}_{side}"] = v
        for k, v in _side_event(ser, m, o, ectx).items():
            row[f"{k}_{side}"] = v
        if sc:
            lost = _stage_losses(ser, m.get("event_page"))
            if sc[0] == 1.0 and stg[0] in FROM_FINAL:
                row[f"elim_{side}"] = 1.0
            elif sc[0] == 0.0:
                row[f"elim_{side}"] = 1.0 if lost >= (2 if sc[2] else 1) else 0.0
            else:                       # another bracket (double elimination?): known only after a loss
                row[f"elim_{side}"] = 1.0 if lost >= 1 else None
    row["lan"] = ec.get("lan")
    row["prize_log"] = math.log10(1.0 + ec["prize"]) if ec.get("prize") else None
    row["major"] = 1.0 if "major" in (m.get("event") or "").lower() else 0.0
    sd = ec.get("sdate")
    if sd and sd <= m["date"]:
        row["ev_day"] = float((dt - bt._d(sd)).days)
    else:
        firsts = [x[0] for t in (a, b) for x in st.series[t] if x[1] == m.get("event")]
        row["ev_day"] = float(o - min(firsts)) if firsts else 0.0
    row["st_found"] = 1.0 if stg else 0.0
    if sc:
        row["st_playoff"], row["st_from_final"] = sc[0], sc[1]
    # VRS
    snap, tab, vpool, epool = vrs_day
    if snap:
        row["vrs_age"] = float((dt - bt._d(snap["published"])).days)
        for side, team in (("a", a), ("b", b)):
            if team in tab:
                row[f"vrs_rank_{side}"] = float(tab[team][0])
                row[f"vrs_lpts_{side}"] = math.log10(max(1.0, float(tab[team][1])))
            if team in vpool:
                row[f"vrs_pool_{side}"] = float(vpool[team])
                if team in epool:
                    row[f"vrs_div_{side}"] = math.log(epool[team] / vpool[team])
        if row.get("vrs_lpts_a") is not None and row.get("vrs_lpts_b") is not None:
            row["vrs_lpts_diff"] = row["vrs_lpts_a"] - row["vrs_lpts_b"]
    for side, team in (("a", a), ("b", b)):
        if team in epool:
            row[f"elo_pool_{side}"] = float(epool[team])
    # head to head and interactions
    sw = sr_ = 0.0
    n = nm = 0
    mr = 0.0
    for r in h.games.get(a, []):
        if r["opp"] == b and r["date"] < dt + timedelta(days=st.lk):
            w = 0.5 ** ((dt - r["date"]).days / H2H_HALF_LIFE)
            sw += w
            sr_ += w * ((1.0 if r["won"] else 0.0) - r["exp"])
            n += 1
            for _, won, q in r["maps"]:
                mr += (1.0 if won else 0.0) - q
                nm += 1
    row["h2h_res"] = sr_ / (sw + H2H_SHRINK)
    row["h2h_n"] = float(n)
    row["h2h_mres"] = mr / (nm + H2H_MAP_SHRINK)
    row["p_elo_fmt"] = _fmt_p(meta["p_elo"], bo)
    top = a in epool and b in epool and epool[a] <= TOP_N and epool[b] <= TOP_N
    row["top_pair"] = 1.0 if top else 0.0
    gap = meta["elo_a"] - meta["elo_b"]
    row["elo_diff_top"] = gap if top else 0.0
    row["elo_diff_bo"] = gap * bo
    return {c: _num(row.get(c)) for c in SERIES_COLS}


def _map_rows(m, inp, st):
    a, b = m["team_a"], m["team_b"]
    o = bt._d(m["date"]).toordinal()
    msa, msb = st.map_strength(a, o), st.map_strength(b, o)
    pool = inp.get("map_pool") or []
    plays = _play_weights(pool, msa, msb)
    tot = sum(plays.values())
    out = {}
    for k, x in enumerate(m.get("maps") or []):
        if x.get("winner") not in (a, b):
            break
        mp = x.get("map")
        r = {}
        for side, ms in (("a", msa), ("b", msb)):
            v = ms.get(mp)
            r[f"rmap_{side}"] = v[0] / (v[1] + MAP_SHRINK) if v else 0.0
            r[f"rmap_n_{side}"] = float(v[1]) if v else 0.0
            r[f"wmap_{side}"] = v[2] / (v[3] + MAP_SHRINK) if v else 0.0
        r["rmap_diff"] = r["rmap_a"] - r["rmap_b"]
        r["map_play_share"] = plays[mp] / tot if mp in plays else None
        out[(m["match_id"], k + 1)] = {c: _num(r.get(c)) for c in MAP_COLS}
    return out


# ------------------------------------------------------------------ the walk
def _build(records, lower, rounds, vrs, leaky):
    if records is None:
        records, dlower = _default_records()
        lower = dlower if lower is None else lower
    rounds = _rounds_for(records) if rounds is None else rounds
    snaps_all = vrs_ref.snapshots() if vrs is None else vrs
    valve, ovs, lpl, alias = _lineup_inputs()
    fv = PR.fives(records, valve, ovs, lpl, alias)
    tf = PR.team_fives(records, fv)
    sm = PR.replay(records, fv, rounds, PL_CFG, leaky=leaky)[0]
    sr = PR.replay(records, fv, rounds, PL_CFG_R, leaky=leaky)[0]
    ectx = _event_context(records)
    h, st = bt.History(), _State()
    st.lk = 1 if leaky else 0
    ser_out, map_out = {}, {}

    def fold(m, o):
        h.add(m)
        st.add(m, o, h.games[m["team_a"]][-1]["exp"], rounds.get(m["match_id"]) or [], fv)

    for d, day, lo in bt.day_groups(records, lower):
        dt = bt._d(d)
        o = dt.toordinal()
        if leaky:
            for m in day:
                fold(m, o)
        if day:
            act = [t for t, g in h.games.items() if g and (dt - g[-1]["date"]).days <= ACTIVE_DAYS]
            epool = {t: i + 1 for i, t in enumerate(sorted(act, key=lambda t: (-h.elo[t], t)))}
            snap = vrs_ref.snapshot_for(dt, snaps_all)
            tab = vrs_ref.table(snap) if snap else {}
            vpool = vrs_ref.pool_ranks(snap, act) if snap else {}
            for m in day:
                inp, meta = h.features(m)
                ser_out[m["match_id"]] = _series_row(m, inp, meta, st, h, ectx, (sm, sr), fv, tf,
                                                     epool, (snap, tab, vpool, epool))
                map_out.update(_map_rows(m, inp, st))
        if not leaky:
            for m in day:
                fold(m, o)
        for m in lo:
            h.add_lower(m)
    return ser_out, map_out


def extra_features(records=None, lower=None, rounds=None, vrs=None, leaky=False):
    """{match_id: {col: float | None}} for every series of `records` (default
    data/matches.json with data/matches_lower.json). lower: lower-tier series for
    backtest.History's Elo (default load_lower() with the default records, else none);
    rounds: {match_id: [(ra, rb) | None]} (default map_rounds.build(records)); vrs:
    the VRS snapshot list (default vrs_ref.snapshots()); leaky: the canary build."""
    key = ("built", leaky)
    if records is None and lower is None and rounds is None and vrs is None:
        if key not in _CACHE:
            _CACHE[key] = _build(None, None, None, None, leaky)
        return _CACHE[key][0]
    return _build(records, lower, rounds, vrs, leaky)[0]


def map_features(records=None, lower=None, rounds=None, vrs=None, leaky=False):
    """{(match_id, map_no): {col: float | None}}: per played map (map_no 1-based)."""
    key = ("built", leaky)
    if records is None and lower is None and rounds is None and vrs is None:
        if key not in _CACHE:
            _CACHE[key] = _build(None, None, None, None, leaky)
        return _CACHE[key][1]
    return _build(records, lower, rounds, vrs, leaky)[1]


# ------------------------------------------------------------------ reports
def coverage(ser, records=None):
    """{family: (columns, non-null share over all rows)} and per column."""
    rows = list(ser.values())
    per_col = {c: sum(r[c] is not None for r in rows) / max(1, len(rows)) for c in SERIES_COLS}
    fam = defaultdict(list)
    for x in FEATURES:
        fam[x["family"]].append(per_col[x["name"]])
    return {k: (len(v), sum(v) / len(v)) for k, v in fam.items()}, per_col


def leak_days(matches, lower, seed=None):
    import ml_eval as me
    ev, _ = bt.select_eval(bt.build_dataset(matches, lower), bt.MIN_HISTORY)
    held = sorted({ev[i]["match"]["date"] for _, _, _, te in me.folds(ev) for i in te})
    return sorted(random.Random(me.SEED if seed is None else seed).sample(held, LEAK_DAYS))


def leakage(days=None, verbose=True):
    """For LEAK_DAYS seeded held-out days D (ml_features' days): invert every S/A and
    lower-tier result dated >= D (series, maps, round scores swapped) and rebuild; every
    day-D value of every series and map column must be bit-identical. The leaky build
    (day D folded in first, every read window including D) must change some under the
    same perturbation. A VRS snapshot published on D with the table reversed must
    change nothing on day D. Truncation: dropping every series (and VRS snapshot)
    dated after D must change nothing on day D (catches counts and lineups read
    from the future, which result flips cannot move)."""
    import topsharp_eval as ts
    matches, lower = _default_records()
    rounds = _rounds_for(matches)
    days = leak_days(matches, lower) if days is None else days
    cs, cm = _build(matches, lower, rounds, None, False)
    ls, lm = _build(matches, lower, rounds, None, True)
    rep = []
    for day in days:
        mp, lp = copy.deepcopy(matches), copy.deepcopy(lower)
        rp = dict(rounds)
        for m in lp:
            if m["date"] >= day:
                ts.flip(m)
        for m in mp:
            if m["date"] >= day:
                ts.flip(m)
                if m["match_id"] in rp:
                    rp[m["match_id"]] = [None if x is None else (x[1], x[0]) for x in rp[m["match_id"]]]
        snaps = list(vrs_ref.snapshots())
        last = snaps[-1] if snaps else None
        if last:
            rows = [list(r) for r in last["rows"]]
            n = len(rows)
            fake = dict(last, published=day, as_of=day,
                        rows=[[n - r[0] + 1, r[1]] + r[2:] for r in rows])
            snaps.append(fake)
        ps, pm = _build(mp, lp, rp, snaps, False)
        qs, qm = _build(mp, lp, rp, snaps, True)
        ids = [m["match_id"] for m in matches if m["date"] == day]
        mids = [k for k in cm if k[0] in set(ids)]
        same = all(cs[i] == ps[i] for i in ids) and all(cm[k] == pm[k] for k in mids)
        bad_cols = sorted({c for i in ids for c in SERIES_COLS if cs[i][c] != ps[i][c]}
                          | {c for k in mids for c in MAP_COLS if cm[k][c] != pm[k][c]})
        ts_, tm_ = _build([m for m in matches if m["date"] <= day], [m for m in lower if m["date"] <= day],
                          rounds, [x for x in vrs_ref.snapshots() if x["published"] <= day], False)
        trunc = all(cs[i] == ts_[i] for i in ids) and all(cm[k] == tm_[k] for k in mids)
        bad_cols += sorted({c for i in ids for c in SERIES_COLS if cs[i][c] != ts_[i][c]})
        ch = sum(ls[i] != qs[i] for i in ids)
        chm = sum(lm[k] != qm[k] for k in mids)
        ch_cols = {c for i in ids for c in SERIES_COLS if ls[i][c] != qs[i][c]}
        rep.append({"day": day, "series": len(ids), "maps": len(mids), "clean_identical": same,
                    "truncated_identical": trunc,
                    "bad_cols": bad_cols, "leaky_series_changed": ch, "leaky_maps_changed": chm,
                    "leaky_cols_changed": ch_cols})
        if verbose:
            print(f"  leakage {day}: series {len(ids)}, maps {len(mids)}, clean identical {same}, "
                  f"future removed identical {trunc}"
                  f"{' ' + str(bad_cols) if bad_cols else ''}; leaky changed series {ch}, maps {chm}, "
                  f"columns {len(ch_cols)}", flush=True)
    return rep


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    t = time.time()
    _default_records()
    _rounds_for(_CACHE["records"])
    _lineup_inputs()
    _event_context(_CACHE["records"])
    t1 = time.time()
    ser = extra_features()
    mp = map_features()
    t2 = time.time()
    print(f"static inputs {t1 - t:.1f}s (round scores, lineups, event pages: once per run); "
          f"build {t2 - t1:.1f}s: {len(ser)} series x {len(SERIES_COLS)} columns, {len(mp)} maps x {len(MAP_COLS)}")
    fam, per_col = coverage(ser)
    for k, (n, cov) in fam.items():
        low = [c for x in FEATURES if x["family"] == k for c in [x["name"]] if per_col[c] < 0.5]
        print(f"  {k:9s} {n:3d} columns, mean non-null {cov:.1%}" + (f"; under 50%: {', '.join(low)}" if low else ""))
    rows_m = list(mp.values())
    print("  map       " + ", ".join(f"{c} {sum(r[c] is not None for r in rows_m) / max(1, len(rows_m)):.0%}"
                                     for c in MAP_COLS))
    if "--quick" in argv:
        return 0
    t3 = time.time()
    rep = leakage()
    ok = all(x["clean_identical"] and x["truncated_identical"] for x in rep)
    teeth = sum(x["leaky_series_changed"] for x in rep)
    cols = set().union(*(x["leaky_cols_changed"] for x in rep))
    print(f"leakage ({time.time() - t3:.0f}s): clean and truncated identical on all {len(rep)} days: {ok}; leaky changed "
          f"{teeth} of {sum(x['series'] for x in rep)} series rows, {sum(x['leaky_maps_changed'] for x in rep)} of "
          f"{sum(x['maps'] for x in rep)} map rows; {len(cols)} of {len(SERIES_COLS)} series columns moved "
          f"under the canary; never moved: {sorted(set(SERIES_COLS) - cols)}")
    return 0 if ok and teeth else 1


if __name__ == "__main__":
    sys.exit(main())
