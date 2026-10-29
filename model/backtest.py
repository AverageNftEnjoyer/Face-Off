#!/usr/bin/env python3
"""
backtest.py -- point-in-time backtest of the CS2 match-insights engine.
=======================================================================
Fan analytics only: win probabilities and calibration. No betting logic.

DATA: data/matches.json (real results scraped politely from Liquipedia's
MediaWiki API; see data/SOURCES.md and collectors/collect_liquipedia.py).

PIPELINE
  1. Load all finished series (BO1/BO3/BO5) sorted by date.
  2. Walk the calendar day by day. For every series on day D, build a
     predict_match() input from state that contains ONLY series dated < D
     (same-day results are never visible). Then fold day D into the state.
  3. Evaluate only BO3 series where both teams have >= MIN_HISTORY prior
     series. Chronological split: first 60% train, last 40% test (the split
     never cuts through a calendar day).
  4. Fit CONFIG["temperature"] of the current engine on TRAIN only
     (golden-section search on mean log-loss of sigmoid(T * total_logodds)).
  5. Score on TEST: current engine (fitted T) and baselines (coin flip,
     Elo-only probability, higher-Elo pick).

FEATURES (all point-in-time, see FEATURE DOC in data/backtest_report.md)
  rating        proxy: series-level Elo (init 1500, K=32, BO-weighted K) mapped
                linearly: rating = 1.0 + (elo - 1500) / ELO_PER_RATING (2000).
                ~150 Elo between a top-5 and a mid team => ~0.075 rating gap.
                Not a published team rating. Teams entering the data more than 90
                days after its start begin at 1500 - NEWCOMER_OFFSET (150).
  form30/n30    series win rate / count in the 30 days before D (absent -> key omitted)
  opp_rating30  mean proxy rating of opponents faced in those 30 days
  form5         series win rate over the last 5 series (any date < D)
  h2h           series wins vs each other in the 365 days before D
  maps          per-map win rate and count over the 90 days before D
  map_pool      active pool on D: maps with >= 3 plays (all teams) in the 60
                days before D, the 7 most recently played
  permaban      None (source has no veto data)
  roster        {} (source has no stand-in data)
  stakes        "none"
  volatility    |actual wins - Elo-expected wins| / n over the last 10 series
                (any date < D), x2.5, clamped to [0, 1]; 0.3 if < 3 series

Usage:  python model/backtest.py [--matches data/matches.json] [--min-history 5]
                           [--train-frac 0.6] [--seed 12345] [--quiet]
Stdlib only; all randomness seeded.
"""
import argparse
import importlib
import importlib.util
import json
import math
import os
import random
import sys
from collections import defaultdict
from datetime import date, timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402  (puts every code folder on sys.path)

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = paths.DATA

ELO_INIT = 1500.0
ELO_K = 32.0
ELO_K_BY_BO = {1: 0.75, 3: 1.0, 5: 1.25}   # BO1 results are noisier -> smaller step
# Elo step by tournament tier (match field "tier", S or A, from the event infobox). A
# tier missing from this table, or a match with no tier, counts in full.
ELO_K_BY_TIER = {"S": 1.0, "A": 1.0}
ELO_PER_RATING = 2000.0                     # rating = 1 + (elo-1500)/2000
# Newcomers: a team whose first S/A series comes more than NEWCOMER_AFTER_DAYS
# after the first series in the data starts at ELO_INIT - NEWCOMER_OFFSET
# (S/A newcomers mostly arrive from lower tiers; every team present at the
# start of the data still starts at ELO_INIT, so the offset is relative to the
# established field).
# Evidence (pre-registered newcomer check, walk-forward over
# 91-day blocks, offset picked per fold on earlier newcomer rows): on 158
# held-out BO3 series where a team had < 5 prior S/A series, log loss 0.6837
# -> 0.6400 (paired 95% CI of the difference [-0.074, -0.016]), Brier 0.2451
# -> 0.2246, accuracy 55.7% -> 60.8%; graded rows (both teams >= 5 series,
# n=1260) log loss 0.6173 -> 0.6170 (CI [-0.005, +0.004]). Before it,
# established teams beat newcomers far more often than Elo said (65% when
# the established side was rated below 1500; Elo said 44%). 150 is the value
# the walk-forward picked in 7 of 8 folds (the all-rows best, 200, costs the
# graded rows more in-sample: 0.6305 vs 0.6279).
NEWCOMER_OFFSET = 150.0
NEWCOMER_AFTER_DAYS = 90
MIN_HISTORY = 5
VOL_WINDOW = 10
VOL_SCALE = 2.5
VOL_DEFAULT = 0.3
POOL_WINDOW_DAYS = 60
POOL_MIN_PLAYS = 3
POOL_SIZE = 7
# Map inputs to the engine ("maps"): per-map results relative to what Elo
# expected in those maps (0.5 + mean(won - expected)), so a team's strength is
# not counted again through its map rates. "maps_raw" (plain 90-day win rates)
# feeds only the shown-not-counted map-depth row.
# Lower-tier results (data/matches_lower.json: B-tier main events, closed
# qualifiers, untracked S/A events) as rating DATA. They never become events,
# fixtures or predictions; they only move series Elo, by K x best-of weight x
# LOWER_TIER_ELO_WEIGHT. 30-day form, last-5, maps, h2h, volatility, veto
# evidence and the prior-series counts that gate eval rows (and the newcomer
# offset) stay S/A-only. Day order: features for day D see only series (S/A
# and lower) dated < D; day D is folded in S/A first, then lower.
# Evidence: lower_tier_check, removed 2026-10-13, in git history (pre-registered 2026-10-08;
# data/lower_tier_report.json). Ship rule set with the owner: ON only if, on
# the primary rows, the chosen variant's log loss <= base (point estimate),
# its calibration passes L3 and it is not worse than base on either half of
# the window (L2). Re-run 2026-10-13 (2,404 S/A + 8,961 lower series, 581
# primary rows): elo_0.25 log loss 0.6140 vs base 0.6160 (-0.0020, CI
# [-0.0092, +0.0054]), L3 pass, but the second half is worse (0.6255 vs
# 0.6247), so L2 fails and the setting is OFF. Candidate when re-tested:
# 0.25 (best Elo-only variant in both runs; full weight was worse in both).
# Re-run 2026-10-22 (2,431 S/A + 9,010 lower series, 603 primary rows): elo_0.25
# 0.6146 vs base 0.6166 (-0.0020, CI [-0.0090, +0.0054]), L3 pass, second half
# worse again (0.6341 vs 0.6323): L2 fails, stays OFF. On the 47 rows where a team
# had no S/A series in the 90 days before: 0.5439 vs 0.5664 (CI [-0.057, +0.010]).
# 0 = off: lower-tier series are still shown on team pages, never rated.
# ON since 2026-10-22, by the owner's decision, in mode "stale" (below): a lower-tier
# series moves the Elo of a team with no S/A series in the LOWER_STALE_DAYS before it,
# at this weight, and leaves an active team's Elo alone. Evidence (2026-10-22, 603
# primary rows; designed after the stale-row result above, so not pre-registered):
# log loss 0.6143 vs base 0.6166 (CI -0.0077..+0.0032), better on both halves
# (0.5975 vs 0.6014, 0.6317 vs 0.6323: L2 passes), stale rows 0.5513 vs 0.5664; the
# favourite-view ECE 0.0386 vs 0.0298 misses L3's +0.005, waived by the owner (the
# Stage 2 calibration layer refits the published probability daily). Why: teams that
# play mostly B-tier events (Eternal Fire: last S/A series 2025-03-29) kept an Elo
# from a former roster. ADR-001 amendment 2.
# Mode "elo" (every team) since 2026-10-29, by the owner's decision (ADR-001 amendment 3):
# A-tier teams have less S/A data, and on every S/A series since 2026-02-01 (870, any
# best-of, no history filter; shipped engine, raw p) every-team 0.25 scored log loss
# 0.6132 vs stale 0.6162 vs none 0.6197 (CI vs stale -0.0080..+0.0017); A-tier 232 rows
# 0.6595 / 0.6613 / 0.6723; rows with a team under 5 S/A series 112 rows 0.5972 / 0.6071
# / 0.6079; Stake Ranked 61 rows 0.7147 / 0.7042 / 0.7286. On the pre-registered BO3 5+
# history rows (639) it tied stale (0.6178 vs 0.6174) and missed L2 (second half 0.6357
# vs 0.6336); its favourite-view ECE was better (0.0308 vs 0.0477).
LOWER_TIER_ELO_WEIGHT = 0.25
LOWER_TIER_CANDIDATE_WEIGHT = 0.25   # the value a re-test would switch on; leakage_check tests it
# "elo": every lower-tier series moves Elo; "linked": only series where at
# least one team already has an S/A series (lower_tier_check option b).
# "elo" had the better primary log loss in both runs (2026-10-13: -0.0020
# vs -0.0017) and the same L2 / L3 outcome. "stale" (shipped 2026-10-22 .. 10-29): only
# the side(s) with no S/A series in the LOWER_STALE_DAYS before the series move, the
# other side's Elo is unchanged. "elo" shipped 2026-10-29 (above).
LOWER_TIER_MODE = "elo"
LOWER_STALE_DAYS = 90
LOWER_PATH = os.path.join(DATA, "matches_lower.json")
# Window of the veto evidence (exclusion test in veto.py): the same 90 days as
# the per-map records the veto already uses.
VETO_EV_DAYS = 90
# Elo decay / inertia candidates (docs/fixes/fix-elo-decay.md, evaluation/elo_decay_ablation.py).
# Every mechanism is OFF: none cleared the ship gate in the 2026-10-20 ablation.
#   inactivity  after inact_grace_days without a rated (S/A) series, a team's Elo
#               shrinks toward ELO_INIT with half-life inact_half_life_days:
#               elo' = 1500 + (elo - 1500) * 0.5 ** ((gap - grace) / half_life);
#               read at prediction time and written back when the team next plays.
#   k_scale     every series moves Elo by K x k_scale (faster forgetting overall).
#   return_k    a team's first return_k_series series after a gap of at least
#               return_k_gap_days move ITS Elo by K x (1 + return_k_boost).
#   vrs_anchor  prediction-time only (never written back): Elo + clamp(w x (elo of
#               the team holding the same VRS rank in our active pool - elo), +-cap),
#               from the newest VRS snapshot published before the match day.
ELO_DECAY = {"inactivity": False, "inact_grace_days": 30, "inact_half_life_days": 120,
             "k_scale": 1.0,
             "return_k": False, "return_k_gap_days": 30, "return_k_boost": 1.0, "return_k_series": 4,
             "vrs_anchor": False, "vrs_anchor_weight": 0.3, "vrs_anchor_cap": 80.0}
ACTIVE_DAYS = 90                  # active pool for the VRS anchor: rated series only (the site's ranking also counts lower-tier series, events.rank_active)
# Form evidence (docs/fixes/fix-form-windows.md). Always computed into a row's meta (the
# guardrails and the match card read it); fed to the engine as form_adj_* /
# form_neff_* / days_since_* / prev_gap_* inputs only when `inputs` is True
# (predictor.CONFIG form_mode "adjusted" or form_uncertainty need them).
#   adj   recency-weighted, shrunk mean of (won - Elo-expected) over the rated
#         series in the last window_days: sum w (won - exp) / (sum w + prior_series),
#         w = 0.5 ** (age_days / half_life_days); 0 = exactly as the rating says
#   neff  sum w (the evidence behind adj, in "fresh series")
FORM = {"inputs": False, "window_days": 90, "half_life_days": 21, "prior_series": 2.0}
EPS = 1e-12


# ============================================================================
# basic math / metrics
# ============================================================================
def sigmoid(x):
    if x >= 0:
        return 1.0 / (1.0 + math.exp(-x))
    e = math.exp(x)
    return e / (1.0 + e)


def logit(p, eps=1e-9):
    p = min(1 - eps, max(eps, p))
    return math.log(p / (1 - p))


def brier(ps, ys):
    return sum((p - y) ** 2 for p, y in zip(ps, ys)) / len(ps)


def log_loss(ps, ys, eps=1e-15):
    s = 0.0
    for p, y in zip(ps, ys):
        p = min(1 - eps, max(eps, p))
        s -= y * math.log(p) + (1 - y) * math.log(1 - p)
    return s / len(ps)


def accuracy(ps, ys):
    """Pick A when p>0.5, B when p<0.5; an exact 0.5 earns half credit."""
    s = 0.0
    for p, y in zip(ps, ys):
        if p == 0.5:
            s += 0.5
        elif (p > 0.5) == (y == 1):
            s += 1.0
    return s / len(ps)


def reliability_table(ps, ys, n_bins=10):
    bins = [[] for _ in range(n_bins)]
    for p, y in zip(ps, ys):
        i = min(n_bins - 1, int(p * n_bins))
        bins[i].append((p, y))
    rows = []
    for i, b in enumerate(bins):
        if not b:
            rows.append({"bin": f"{i / n_bins:.1f}-{(i + 1) / n_bins:.1f}", "n": 0,
                         "mean_pred": None, "actual": None})
            continue
        rows.append({"bin": f"{i / n_bins:.1f}-{(i + 1) / n_bins:.1f}", "n": len(b),
                     "mean_pred": sum(p for p, _ in b) / len(b),
                     "actual": sum(y for _, y in b) / len(b)})
    return rows


def ece(ps, ys, n_bins=10):
    n = len(ps)
    return sum(r["n"] / n * abs(r["mean_pred"] - r["actual"])
               for r in reliability_table(ps, ys, n_bins) if r["n"])


def wilson(k, n, z=1.959964):
    if n == 0:
        return (0.0, 1.0)
    ph = k / n
    den = 1 + z * z / n
    c = (ph + z * z / (2 * n)) / den
    h = z * math.sqrt(ph * (1 - ph) / n + z * z / (4 * n * n)) / den
    return (c - h, c + h)


def bootstrap_ci(fn, ps, ys, n_boot=2000, seed=12345, alpha=0.05):
    rng = random.Random(seed)
    n = len(ps)
    vals = []
    for _ in range(n_boot):
        idx = [rng.randrange(n) for _ in range(n)]
        vals.append(fn([ps[i] for i in idx], [ys[i] for i in idx]))
    vals.sort()
    return (vals[int(alpha / 2 * n_boot)], vals[int((1 - alpha / 2) * n_boot) - 1])


def paired_bootstrap_diff(fn, ps1, ps2, ys, n_boot=2000, seed=12345):
    """95% CI of fn(ps1) - fn(ps2) on the same resamples."""
    rng = random.Random(seed)
    n = len(ys)
    vals = []
    for _ in range(n_boot):
        idx = [rng.randrange(n) for _ in range(n)]
        y = [ys[i] for i in idx]
        vals.append(fn([ps1[i] for i in idx], y) - fn([ps2[i] for i in idx], y))
    vals.sort()
    return (vals[int(0.025 * n_boot)], vals[int(0.975 * n_boot) - 1])


def fit_temperature(logits, ys, lo=0.01, hi=5.0, iters=100):
    """Golden-section search for T minimizing log-loss of sigmoid(T * logit)."""
    def f(t):
        return log_loss([sigmoid(t * x) for x in logits], ys)
    g = (math.sqrt(5) - 1) / 2
    a, b = lo, hi
    c, d = b - g * (b - a), a + g * (b - a)
    fc, fd = f(c), f(d)
    for _ in range(iters):
        if fc < fd:
            b, d, fd = d, c, fc
            c = b - g * (b - a)
            fc = f(c)
        else:
            a, c, fc = c, d, fd
            d = a + g * (b - a)
            fd = f(d)
        if b - a < 1e-6:
            break
    return (a + b) / 2


# ============================================================================
# data + point-in-time features
# ============================================================================
def _postgres_source(source, json_records):
    """FACEOFF_DATA_SOURCE=postgres only: the Postgres copy of one data file
    (queries.load_records) when it equals the JSON records read from the
    checkout, else the JSON records with a WARNING on stderr. The JSON files
    stay authoritative until cutover (docs/database/postgres-migration.md)."""
    try:
        import queries   # db/: imported only here, so the default path loads nothing new
    except ImportError as e:
        print(f"WARNING data source: postgres unavailable ({type(e).__name__}: {e}); "
              f"using the JSON {source} records", file=sys.stderr)
        return json_records
    try:
        records = queries.load_records(source)
    except Exception as e:  # DBUnavailable / DBError, or anything else: never break a build
        import pgconn
        print(f"WARNING data source: postgres unavailable ({pgconn.redact(f'{type(e).__name__}: {e}')}); "
              f"using the JSON {source} records", file=sys.stderr)
        return json_records
    if records != json_records:
        print(f"WARNING data source: postgres {source} series differ from the JSON ({len(records)} vs "
              f"{len(json_records)} records); using the JSON records", file=sys.stderr)
        return json_records
    print(f"data source: postgres ({len(records)} {source} series, matches the JSON)")
    return records


def load_matches(path=None):
    real = not path
    path = path or os.path.join(DATA, "matches.json")
    with open(path, encoding="utf-8") as f:
        ms = json.load(f)
    if real and os.environ.get("FACEOFF_DATA_SOURCE") == "postgres":
        ms = _postgres_source("main", ms)
    for i, m in enumerate(ms):
        m.setdefault("id", i)
    return sorted(ms, key=lambda m: (m["date"], m["id"]))


def valid_lower(m):
    """A lower-tier record the history can fold in: ISO date, two different
    teams, the winner one of them."""
    try:
        return (isinstance(m.get("date"), str) and len(m["date"]) == 10 and _d(m["date"]) is not None
                and isinstance(m.get("team_a"), str) and isinstance(m.get("team_b"), str)
                and m["team_a"] and m["team_b"] and m["team_a"] != m["team_b"]
                and m.get("winner") in (m["team_a"], m["team_b"]))
    except (TypeError, ValueError):
        return False


def load_lower(path=None, weight=None):
    """Lower-tier series for the HISTORY: read_lower(), or [] when
    LOWER_TIER_ELO_WEIGHT (or `weight`) is 0 (switched off)."""
    w = LOWER_TIER_ELO_WEIGHT if weight is None else weight
    return read_lower(path) if w else []


def read_lower(path=None):
    """data/matches_lower.json sorted by (date, file order), each record with
    id ("L", i). [] when the file is missing or unreadable (a warning:
    lower-tier data is optional and must never break a build). Records that
    fail valid_lower are skipped and counted in the warning."""
    real = not path
    path = path or LOWER_PATH
    try:
        with open(path, encoding="utf-8") as f:
            ms = json.load(f)
        if not isinstance(ms, list):
            raise ValueError("not a list")
    except (OSError, ValueError) as e:
        print(f"WARNING lower-tier data unavailable ({type(e).__name__}: {e}); ratings use S/A series only",
              file=sys.stderr)
        return []
    if real and os.environ.get("FACEOFF_DATA_SOURCE") == "postgres":
        ms = _postgres_source("lower", ms)
    out = []
    for i, m in enumerate(ms):
        if isinstance(m, dict) and valid_lower(m):
            out.append(dict(m, id=("L", i)))
    if len(out) < len(ms):
        print(f"WARNING lower-tier data: {len(ms) - len(out)} malformed records skipped", file=sys.stderr)
    return sorted(out, key=lambda m: (m["date"], m["id"][1]))


def lower_label(m):
    """Display label of a lower-tier series' event tier: "B-tier",
    "A-tier qualifier", ... ("Lower tier" when the record names no tier)."""
    t = (m.get("tier") or "").strip().upper()
    base = f"{t}-tier" if t else "Lower tier"
    return base + (" qualifier" if m.get("kind") == "qualifier" else "")


def day_groups(matches, lower=()):
    """[(day, [S/A series], [lower-tier series])] in date order: the calendar
    every history builder walks. S/A series keep their (date, id) order."""
    by_day = {}
    for m in sorted(matches, key=lambda m: (m["date"], m.get("id", 0))):
        by_day.setdefault(m["date"], ([], []))[0].append(m)
    for m in lower or ():
        by_day.setdefault(m["date"], ([], []))[1].append(m)
    return [(d, by_day[d][0], by_day[d][1]) for d in sorted(by_day)]


class Replay:
    """Walks day_groups forward: until(day) folds every day < day into the
    history (S/A first, then lower), so a call for `day` sees only earlier
    days. on_step(h, m, lower) runs after each series that changed state."""

    def __init__(self, matches, lower=(), history=None, on_step=None):
        self.days = day_groups(matches, lower)
        self.h = history if history is not None else History()
        self.i = 0
        self.on_step = on_step

    def until(self, day):
        while self.i < len(self.days) and _d(self.days[self.i][0]) < day:
            _, sa, lo = self.days[self.i]
            for m in sa:
                self.h.add(m)
                if self.on_step:
                    self.on_step(self.h, m, False)
            for m in lo:
                if self.h.add_lower(m) and self.on_step:
                    self.on_step(self.h, m, True)
            self.i += 1
        return self.h

    def all(self):
        """Fold everything in (no cutoff)."""
        if self.days:
            self.until(_d(self.days[-1][0]) + timedelta(days=1))
        return self.h


# ------------------------------------------------------------------ rosters
_ROSTER = None


def roster_events():
    """data/roster_events.json (python collectors/rosters.py): team -> tournament page
    -> {"standin", "missing_igl"}. Empty if the file is absent."""
    global _ROSTER
    if _ROSTER is None:
        path = os.path.join(DATA, "roster_events.json")
        _ROSTER = json.load(open(path, encoding="utf-8")) if os.path.exists(path) else {}
    return _ROSTER


def event_title(m):
    """Tournament page of a match ('event_page'); the viewer passes
    'event_title' directly."""
    return m.get("event_title") or m.get("event_page")


def roster_flags(team, title):
    """Stand-in / missing-IGL flags for `team` at tournament page `title`. A
    stand-in listed for a parent page (".../Cologne") covers its stage pages
    (".../Cologne/Stage 1") and vice versa."""
    if not title:
        return {}
    for tour, ev in roster_events().get(team, {}).items():
        if title == tour or title.startswith(tour + "/") or tour.startswith(title + "/"):
            return {"standin": bool(ev.get("standin")), "missing_igl": bool(ev.get("missing_igl"))}
    return {}


def map_prob_from_series(p, best_of=3):
    """Per-map win probability q implied by a series win probability p,
    assuming independent maps: BO1 q = p; BO3 p = q^2 (3 - 2q); BO5 p =
    q^3 (10 - 15q + 6q^2). Solved by bisection."""
    p = min(1 - 1e-9, max(1e-9, p))
    if best_of == 1:
        return p
    f = (lambda q: q * q * (3 - 2 * q)) if best_of != 5 else (lambda q: q ** 3 * (10 - 15 * q + 6 * q * q))
    lo, hi = 0.0, 1.0
    for _ in range(50):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if f(mid) < p else (lo, mid)
    return (lo + hi) / 2


def elo_expected(ea, eb):
    return 1.0 / (1.0 + 10 ** (-(ea - eb) / 400.0))


def elo_update(ea, eb, a_won, best_of=3, k=ELO_K, ka_mult=1.0, kb_mult=1.0):
    """Return new (ea, eb) after one series. Zero-sum unless a side's step is
    scaled (ka_mult / kb_mult: the return_k candidate)."""
    kk = k * ELO_K_BY_BO.get(best_of, 1.0)
    e = elo_expected(ea, eb)
    d = kk * ((1.0 if a_won else 0.0) - e)
    return ea + d * ka_mult, eb - d * kb_mult


def inactivity_decay(elo, gap_days, grace=30, half_life=120, mean=ELO_INIT):
    """Elo after gap_days without a rated series: unchanged within the grace
    period, then halfway back to `mean` every half_life days."""
    if gap_days is None or gap_days <= grace or half_life <= 0:
        return elo
    return mean + (elo - mean) * 0.5 ** ((gap_days - grace) / half_life)


def elo_to_rating(elo):
    return 1.0 + (elo - ELO_INIT) / ELO_PER_RATING


def _d(s):
    return date.fromisoformat(s)


def actual_scoreline(m):
    """'2-0','2-1','1-2','0-2' from team_a's view, or None if maps missing."""
    if not m.get("maps"):
        return None
    a = sum(1 for x in m["maps"] if x["winner"] == m["team_a"])
    b = sum(1 for x in m["maps"] if x["winner"] == m["team_b"])
    if max(a, b) != 2 or a + b > 3:
        return None
    return f"{a}-{b}"


class _EloTable(dict):
    """Elo by team; an unseen team reads its starting value (not stored)."""

    def __init__(self, hist):
        super().__init__()
        self.hist = hist

    def __missing__(self, team):
        return self.hist.start_elo()


class History:
    """State built ONLY from series already folded in (all dated < current day)."""

    def __init__(self):
        self.elo = _EloTable(self)
        self.first_day = None            # date of the first series folded in
        self.clock = None                # date of the series being built / folded
        self.games = defaultdict(list)   # team -> [rec]
        self.map_last = {}               # map -> last date played
        self.map_dates = defaultdict(list)
        # veto evidence (veto.py): every folded series with the pool of its own
        # date and the maps played; per-date caches of the pool and of the
        # field's play rates. A cached date stays valid while only series dated
        # >= it are added (see _invalidate).
        self.vseries = []                # (date, pool frozenset, played frozenset, bo)
        self.vteam = defaultdict(list)   # team -> indexes into vseries
        self._pool_cache = {}
        self._rate_cache = {}
        self.lower_w = None              # lower-tier Elo weight; None = LOWER_TIER_ELO_WEIGHT
        self.lower_mode = None           # None = LOWER_TIER_MODE
        self.lower_n = defaultdict(int)  # team -> lower-tier series folded in (display only)
        self.all_tier = False            # True only in the simulator's history: see add_lower
        self.decay = None                # None = ELO_DECAY (the ablation passes its own dict)
        self.last_rated = {}             # team -> date of its last rated (S/A) series
        self.return_left = {}            # team -> boosted series left after a gap (return_k)
        self._anchor = {}                # date -> {team: anchor Elo} (vrs_anchor cache)

    def start_elo(self):
        """Starting Elo of a team not seen yet, at self.clock."""
        if (NEWCOMER_OFFSET and self.first_day is not None and self.clock is not None
                and (self.clock - self.first_day).days > NEWCOMER_AFTER_DAYS):
            return ELO_INIT - NEWCOMER_OFFSET
        return ELO_INIT

    def _cfg(self):
        return ELO_DECAY if self.decay is None else self.decay

    def decayed_elo(self, team, dt=None):
        """The table Elo with the inactivity candidate applied at dt (default:
        the clock); the table value itself when the candidate is off."""
        c, e = self._cfg(), self.elo[team]
        dt = dt or self.clock
        if not c.get("inactivity") or team not in self.last_rated or dt is None:
            return e
        return inactivity_decay(e, (dt - self.last_rated[team]).days, c["inact_grace_days"],
                                c["inact_half_life_days"])

    def vrs_anchor_elo(self, team, dt):
        """Elo of the team holding `team`'s VRS rank inside our active pool, from
        the newest snapshot published before dt (vrs_ref.snapshot_for), or None."""
        if dt not in self._anchor:
            import vrs_ref
            snap = vrs_ref.snapshot_for(dt)
            pool = [t for t, g in self.games.items() if g and (dt - g[-1]["date"]).days <= ACTIVE_DAYS]
            ranks = vrs_ref.pool_ranks(snap, pool) if snap else {}
            ladder = sorted((self.decayed_elo(t, dt) for t in ranks), reverse=True)
            self._anchor = {dt: {t: ladder[r - 1] for t, r in ranks.items()}}
        return self._anchor[dt].get(team)

    def feature_elo(self, team):
        """Elo fed to the engine: the table value, plus whichever decay
        candidates are switched on (all off in the shipped model)."""
        c, e = self._cfg(), self.decayed_elo(team)
        if c.get("vrs_anchor") and self.clock is not None and self.games.get(team):
            ref = self.vrs_anchor_elo(team, self.clock)
            if ref is not None:
                cap = c["vrs_anchor_cap"]
                e += max(-cap, min(cap, c["vrs_anchor_weight"] * (ref - e)))
        return e

    def add(self, m):
        a, b = m["team_a"], m["team_b"]
        self.clock = _d(m["date"])
        if self.first_day is None:
            self.first_day = self.clock
        c = self._cfg()
        dt = _d(m["date"])
        if c.get("inactivity"):              # write the decay back before the result moves it
            for t in (a, b):
                self.elo[t] = self.decayed_elo(t, dt)
        ea, eb = self.elo[a], self.elo[b]
        exp_a = elo_expected(ea, eb)
        a_won = m["winner"] == a
        for t, o, won, exp, oe in ((a, b, a_won, exp_a, eb), (b, a, not a_won, 1 - exp_a, ea)):
            self.games[t].append({"date": dt, "opp": o, "won": won, "exp": exp,
                                  "opp_elo": oe,
                                  "maps": [(x["map"], x["winner"] == t,
                                            map_prob_from_series(exp, m.get("best_of", 3)))
                                           for x in m.get("maps", [])]})
        k = ELO_K * ELO_K_BY_TIER.get(m.get("tier"), 1.0) * c.get("k_scale", 1.0)
        mult = {}
        for t in (a, b):
            if c.get("return_k"):
                last = self.last_rated.get(t)
                if last is not None and (dt - last).days >= c["return_k_gap_days"]:
                    self.return_left[t] = c["return_k_series"]
                left = self.return_left.get(t, 0)
                mult[t] = 1.0 + c["return_k_boost"] if left > 0 else 1.0
                self.return_left[t] = max(0, left - 1)
            self.last_rated[t] = dt
        na, nb = elo_update(ea, eb, a_won, m.get("best_of", 3), k=k, ka_mult=mult.get(a, 1.0),
                            kb_mult=mult.get(b, 1.0))
        self.elo[a], self.elo[b] = na, nb
        pool_dt = self.pool_at(dt)       # pool of this series' own date (series < dt)
        self._invalidate(dt)
        for x in m.get("maps", []):
            self.map_dates[x["map"]].append(dt)
        self.vseries.append((dt, pool_dt, frozenset(x["map"] for x in m.get("maps", [])),
                             m.get("best_of", 3)))
        for t in (a, b):
            self.vteam[t].append(len(self.vseries) - 1)

    def add_lower(self, m):
        """Fold in one lower-tier series: series Elo only, step K x best-of
        weight x LOWER_TIER_ELO_WEIGHT. games[] (form, last-5, maps, h2h,
        volatility, prior-series counts), veto evidence and first_day are not
        touched, except in an all_tier history (the simulator's). Returns True
        when the series moved Elo."""
        w = LOWER_TIER_ELO_WEIGHT if self.lower_w is None else self.lower_w
        if not w:
            return False
        a, b = m["team_a"], m["team_b"]
        mode = LOWER_TIER_MODE if self.lower_mode is None else self.lower_mode
        if mode == "linked" and not (self.games.get(a) or self.games.get(b)):
            return False
        self.clock = _d(m["date"])
        moved = (a, b)
        if mode == "stale":      # only a side without an S/A series in the last LOWER_STALE_DAYS
            moved = tuple(t for t in (a, b) if t not in self.last_rated
                          or (self.clock - self.last_rated[t]).days > LOWER_STALE_DAYS)
            if not moved:
                return False
        ea, eb = self.elo[a], self.elo[b]
        na, nb = elo_update(ea, eb, m["winner"] == a, m.get("best_of", 3), k=ELO_K * w)
        if a in moved:
            self.elo[a] = na
        if b in moved:
            self.elo[b] = nb
        self.lower_n[a] += 1
        self.lower_n[b] += 1
        if self.all_tier:
            # the simulator's history only (viewer/sim_build.py): the series also counts as
            # games (form, maps, h2h, volatility) and as veto evidence; the map pool stays the
            # S/A one (map_dates untouched)
            dt, bo, a_won = self.clock, m.get("best_of", 3), m["winner"] == a
            exp_a = elo_expected(ea, eb)
            for t, o, won, exp, oe in ((a, b, a_won, exp_a, eb), (b, a, not a_won, 1 - exp_a, ea)):
                self.games[t].append({"date": dt, "opp": o, "won": won, "exp": exp, "opp_elo": oe,
                                      "maps": [(x["map"], x["winner"] == t, map_prob_from_series(exp, bo))
                                               for x in m.get("maps", [])]})
            pool_dt = self.pool_at(dt)
            self._invalidate(dt)
            self.vseries.append((dt, pool_dt, frozenset(x["map"] for x in m.get("maps", [])), bo))
            for t in (a, b):
                self.vteam[t].append(len(self.vseries) - 1)
        return True

    # ------------------------------------------------------------ veto evidence
    def _invalidate(self, dt):
        """A series dated dt changes pools / rates only for dates > dt."""
        for c in (self._pool_cache, self._rate_cache):
            if c and max(c) > dt:
                for k in [k for k in c if k > dt]:
                    del c[k]

    def pool_at(self, dt):
        """map_pool(dt), cached."""
        p = self._pool_cache.get(dt)
        if p is None:
            p = frozenset(self.map_pool(dt))
            self._pool_cache[dt] = p
        return p

    def field_rates(self, dt):
        """{map: share of series in the VETO_EV_DAYS days before dt, with that
        map in their own date's pool, in which it was played}. Series < dt."""
        r = self._rate_cache.get(dt)
        if r is None:
            lo = dt - timedelta(days=VETO_EV_DAYS)
            n, k = defaultdict(int), defaultdict(int)
            for d, pool, played, _ in reversed(self.vseries):
                if d >= dt:
                    continue
                if d < lo:
                    break
                for mp in pool:
                    n[mp] += 1
                    k[mp] += mp in played
            r = {mp: k[mp] / n[mp] for mp in n}
            self._rate_cache[dt] = r
        return r

    def veto_evidence(self, team, dt, pool):
        """Point-in-time evidence for the veto's exclusion test (veto.py):
        over the team's series in the VETO_EV_DAYS days before dt, per pool
        map: [series where it was played, series with it in their pool,
        sum of log(1 - field play rate at that series' date)]. Series dated
        < dt only."""
        lo = dt - timedelta(days=VETO_EV_DAYS)
        js = [self.vseries[j] for j in self.vteam.get(team, []) if lo <= self.vseries[j][0] < dt]
        out = {}
        for mp in sorted(pool):
            plays = n_pool = 0
            lp = 0.0
            for d, jpool, played, _ in js:
                plays += mp in played
                if mp in jpool:
                    n_pool += 1
                    rate = min(self.field_rates(d).get(mp, 0.0), 1.0 - 1e-9)
                    lp += math.log(1.0 - rate)
            out[mp] = [plays, n_pool, lp]
        return {"n": len(js), "maps": out}

    def n_prior(self, team):
        return len(self.games[team])

    def newcomer_prior(self, team, dt):
        """Prior S/A series of a NEW team (its first series came more than
        NEWCOMER_AFTER_DAYS after the data's first day: the teams that start
        at ELO_INIT - NEWCOMER_OFFSET) while it has fewer than MIN_HISTORY;
        None otherwise. The engine's newcomer factor reads it."""
        g = self.games.get(team) or []
        if len(g) >= MIN_HISTORY or self.first_day is None:
            return None
        first = g[0]["date"] if g else dt
        return len(g) if (first - self.first_day).days > NEWCOMER_AFTER_DAYS else None

    def map_pool(self, dt):
        lo = dt - timedelta(days=POOL_WINDOW_DAYS)
        cand = []
        for mp, ds in self.map_dates.items():
            recent = [d for d in ds if lo <= d < dt]
            if len(recent) >= POOL_MIN_PLAYS:
                cand.append((max(recent), len(recent), mp))
        cand.sort(reverse=True)
        return sorted(mp for _, _, mp in cand[:POOL_SIZE])

    def team_feats(self, team, dt):
        g = self.games[team]
        out = {}
        w30 = [r for r in g if dt - timedelta(days=30) <= r["date"] < dt]
        if w30:
            out["form30"] = sum(r["won"] for r in w30) / len(w30)
            out["n30"] = len(w30)
            out["opp_rating30"] = sum(elo_to_rating(r["opp_elo"]) for r in w30) / len(w30)
        last5 = g[-5:]
        if last5:
            out["form5"] = sum(r["won"] for r in last5) / len(last5)
        maps = defaultdict(lambda: [0, 0, 0.0])
        for r in g:
            if dt - timedelta(days=90) <= r["date"] < dt:
                for mp, won, q in r["maps"]:
                    maps[mp][0] += won
                    maps[mp][1] += 1
                    maps[mp][2] += won - q
        out["maps_raw"] = {mp: [round(w / n, 4), n] for mp, (w, n, _) in sorted(maps.items())}
        out["maps_resid"] = {mp: [round(min(1.0, max(0.0, 0.5 + e / n)), 4), n]
                             for mp, (_, n, e) in sorted(maps.items())}
        out["maps"] = out["maps_resid"]
        lastv = g[-VOL_WINDOW:]
        if len(lastv) >= 3:
            dev = abs(sum(r["won"] for r in lastv) - sum(r["exp"] for r in lastv)) / len(lastv)
            out["volatility"] = round(min(1.0, max(0.0, VOL_SCALE * dev)), 4)
        else:
            out["volatility"] = VOL_DEFAULT
        return out

    def form_evidence(self, team, dt, cfg=None):
        """The evidence behind a team's form on day dt (series dated < dt):
        {adj, neff, resid (unweighted wins above Elo expectation in the window), n30,
        n_window, days_since, prev_gap (days between its last two series), opp_elo}; see FORM."""
        c = FORM if cfg is None else cfg
        g = [r for r in self.games[team] if r["date"] < dt]
        lo = dt - timedelta(days=c["window_days"])
        win = [r for r in g if r["date"] >= lo]
        sw = sr = 0.0
        resid = sum((1.0 if r["won"] else 0.0) - r["exp"] for r in win)
        for r in win:
            w = 0.5 ** ((dt - r["date"]).days / c["half_life_days"])
            sw += w
            sr += w * ((1.0 if r["won"] else 0.0) - r["exp"])
        last = g[-1]["date"] if g else None
        prev = next((r["date"] for r in reversed(g) if r["date"] < last), None) if last else None
        return {"adj": round(sr / (sw + c["prior_series"]), 5), "neff": round(sw, 4),
                "resid": round(resid, 3),
                "n30": sum(1 for r in g if r["date"] >= dt - timedelta(days=30)), "n_window": len(win),
                "days_since": (dt - last).days if last else None,
                "prev_gap": (last - prev).days if prev else None,
                "opp_elo": round(sum(r["opp_elo"] for r in win) / len(win), 1) if win else None}

    def h2h(self, a, b, dt):
        aw = bw = 0
        for r in self.games[a]:
            if r["opp"] == b and dt - timedelta(days=365) <= r["date"] < dt:
                if r["won"]:
                    aw += 1
                else:
                    bw += 1
        return {"a_wins": aw, "b_wins": bw, "meetings": aw + bw}

    def features(self, m):
        a, b = m["team_a"], m["team_b"]
        dt = _d(m["date"])
        self.clock = dt
        fa, fb = self.team_feats(a, dt), self.team_feats(b, dt)
        ea, eb = self.feature_elo(a), self.feature_elo(b)
        pool = self.map_pool(dt)
        inp = {"team_a": a, "team_b": b,
               "rating_a": round(elo_to_rating(ea), 5),
               "rating_b": round(elo_to_rating(eb), 5),
               "h2h": self.h2h(a, b, dt),
               "maps_a": fa["maps"], "maps_b": fb["maps"],
               "maps_raw_a": fa["maps_raw"], "maps_raw_b": fb["maps_raw"],
               "map_pool": pool,
               "veto_ev_a": self.veto_evidence(a, dt, pool),
               "veto_ev_b": self.veto_evidence(b, dt, pool),
               "permaban_a": None, "permaban_b": None,
               "roster_a": roster_flags(a, event_title(m)),
               "roster_b": roster_flags(b, event_title(m)),
               "stakes_a": "none", "stakes_b": "none",
               "volatility_a": fa["volatility"], "volatility_b": fb["volatility"]}
        for side, f in (("a", fa), ("b", fb)):
            for k in ("form30", "n30", "opp_rating30", "form5"):
                if k in f:
                    inp[f"{k}_{side}"] = round(f[k], 5) if isinstance(f[k], float) else f[k]
        for side, t in (("a", a), ("b", b)):
            n = self.newcomer_prior(t, dt)
            if n is not None:
                inp[f"newcomer_{side}"] = n
        ev_a, ev_b = self.form_evidence(a, dt), self.form_evidence(b, dt)
        if FORM.get("inputs"):
            for side, ev in (("a", ev_a), ("b", ev_b)):
                inp[f"form_adj_{side}"], inp[f"form_neff_{side}"] = ev["adj"], ev["neff"]
                inp[f"days_since_{side}"], inp[f"prev_gap_{side}"] = ev["days_since"], ev["prev_gap"]
        meta = {"elo_a": ea, "elo_b": eb,
                "p_elo": elo_expected(ea, eb),
                "hist_a": self.n_prior(a), "hist_b": self.n_prior(b),
                "form_ev_a": ev_a, "form_ev_b": ev_b}
        return inp, meta


def build_dataset(matches, lower=None, decay=None, on_day=None):
    """Return a list (same order as `matches` sorted by date) of
    {"match", "input", "meta"} with features from strictly earlier days.
    `lower`: lower-tier series (load_lower()) folded into the Elo after each
    day's S/A series; rows are made for the S/A series only. Callers on the
    real data pass lower=load_lower() so the backtest, walk-forward and site
    share one history; None (synthetic data) folds in nothing.
    decay: an ELO_DECAY-shaped dict for this run (the ablation); None = ELO_DECAY.
    on_day(h, day): called before day D's features (the ablation's context)."""
    h = History()
    h.decay = decay
    out = []
    for d, day, lo in day_groups(matches, lower):
        if on_day and day:
            on_day(h, _d(d))
        for m in day:                    # 1) features from state of days < D
            inp, meta = h.features(m)
            out.append({"match": m, "input": inp, "meta": meta})
        for m in day:                    # 2) then fold day D in
            h.add(m)
        for m in lo:                     # 3) then day D's lower-tier series
            h.add_lower(m)
    return out


def select_eval(rows, min_history=MIN_HISTORY):
    ev, excluded = [], 0
    for r in rows:
        if r["match"].get("best_of") != 3:
            continue
        if min(r["meta"]["hist_a"], r["meta"]["hist_b"]) < min_history:
            excluded += 1
            continue
        ev.append(r)
    return ev, excluded


def chrono_split(rows, frac=0.6):
    """First ~frac by date -> train; never splits a calendar day."""
    if not rows:
        return [], []
    k = int(len(rows) * frac)
    k = max(1, min(len(rows) - 1, k))
    while 0 < k < len(rows) and rows[k]["match"]["date"] == rows[k - 1]["match"]["date"]:
        k += 1
    return rows[:k], rows[k:]


# ============================================================================
# engines
# ============================================================================
def load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def load_engine():
    """(predictor module or None, errors)."""
    try:
        return load_module("predictor_current", os.path.join(HERE, "predictor.py")), {}
    except Exception as e:  # engine may be mid-rewrite
        return None, {"new": repr(e)}


def get_total_logodds(mod, inp):
    """Pre-temperature log-odds from the engine, or None if not exposed."""
    if hasattr(mod, "total_logodds"):
        return float(mod.total_logodds(dict(inp)))
    r = mod.predict_match(dict(inp))
    if "total_logodds" in r:
        return float(r["total_logodds"])
    return None


def p_exact(r):
    return float(r.get("p_a_exact", r["p_a"]))


def modal_scoreline(r):
    sp = r.get("series_probs_exact") or r.get("series_probs")
    if not sp:
        return None
    opts = {"2-0": sp["p_2_0"], "2-1": sp["p_2_1"], "1-2": sp["p_1_2"], "0-2": sp["p_0_2"]}
    return max(opts, key=lambda k: opts[k])


# ============================================================================
# evaluation
# ============================================================================
def metric_block(ps, ys, seed):
    n = len(ys)
    acc = accuracy(ps, ys)
    k = round(acc * n)
    return {"n": n, "accuracy": acc, "accuracy_ci95_wilson": wilson(k, n),
            "brier": brier(ps, ys), "brier_ci95_bootstrap": bootstrap_ci(brier, ps, ys, seed=seed),
            "log_loss": log_loss(ps, ys),
            "log_loss_ci95_bootstrap": bootstrap_ci(log_loss, ps, ys, seed=seed),
            "ece10": ece(ps, ys), "mean_pred": sum(ps) / n, "base_rate": sum(ys) / n}


def tier_table(results, ys):
    out = {}
    for tier in ("HIGH", "MEDIUM", "LOW"):
        idx = [i for i, r in enumerate(results) if r.get("reliability") == tier]
        if not idx:
            out[tier] = {"n": 0}
            continue
        ps = [p_exact(results[i]) for i in idx]
        yy = [ys[i] for i in idx]
        out[tier] = {"n": len(idx), "accuracy": accuracy(ps, yy), "brier": brier(ps, yy),
                     "mean_width_pp": sum(results[i].get("interval_width_pp", 0) for i in idx) / len(idx),
                     "mean_conf": sum(max(p, 1 - p) for p in ps) / len(ps)}
    return out


def width_quartiles(results, ys):
    idx = sorted(range(len(results)), key=lambda i: results[i].get("interval_width_pp", 0))
    q = []
    for j in range(4):
        part = idx[j * len(idx) // 4:(j + 1) * len(idx) // 4]
        if not part:
            continue
        ps = [p_exact(results[i]) for i in part]
        yy = [ys[i] for i in part]
        q.append({"quartile": j + 1, "n": len(part),
                  "width_pp_range": [results[part[0]].get("interval_width_pp"),
                                     results[part[-1]].get("interval_width_pp")],
                  "brier": brier(ps, yy), "accuracy": accuracy(ps, yy)})
    return q


def overconfidence(ps, ys, hi=0.9):
    idx = [i for i, p in enumerate(ps) if p >= hi or p <= 1 - hi]
    hits = sum(1 for i in idx if (ps[i] >= 0.5) == (ys[i] == 1))
    return {"n_extreme": len(idx), "share": len(idx) / len(ps) if ps else 0.0,
            "hit_rate": hits / len(idx) if idx else None,
            "mean_conf": sum(max(ps[i], 1 - ps[i]) for i in idx) / len(idx) if idx else None}


def scoreline_acc(preds, actual):
    pairs = [(p, a) for p, a in zip(preds, actual) if p and a]
    if not pairs:
        return None, 0
    return sum(1 for p, a in pairs if p == a) / len(pairs), len(pairs)


def run(matches_path=None, min_history=MIN_HISTORY, train_frac=0.6, seed=12345, quiet=False):
    random.seed(seed)
    matches = load_matches(matches_path)
    # the real data gets the same lower-tier history as the site; a custom file does not
    lower = load_lower() if matches_path is None else None
    rows = build_dataset(matches, lower)
    ev, excluded = select_eval(rows, min_history)
    train, test = chrono_split(ev, train_frac)
    new, errs = load_engine()
    rep = {"data": {
        "matches_total": len(matches),
        "date_range": [matches[0]["date"], matches[-1]["date"]] if matches else None,
        "best_of_counts": {str(k): sum(1 for m in matches if m.get("best_of") == k) for k in (1, 3, 5)},
        "bo3_total": sum(1 for m in matches if m.get("best_of") == 3),
        "bo3_excluded_min_history": excluded, "min_history": min_history,
        "eval_series": len(ev), "train": len(train), "test": len(test),
        "train_range": [train[0]["match"]["date"], train[-1]["match"]["date"]] if train else None,
        "test_range": [test[0]["match"]["date"], test[-1]["match"]["date"]] if test else None,
        "teams": len({m["team_a"] for m in matches} | {m["team_b"] for m in matches}),
        "lower_tier": {"series": len(lower or []), "elo_weight": LOWER_TIER_ELO_WEIGHT, "mode": LOWER_TIER_MODE},
    }, "engine_errors": errs, "config": {
        "elo_init": ELO_INIT, "elo_k": ELO_K, "elo_k_by_bo": ELO_K_BY_BO,
        "elo_per_rating": ELO_PER_RATING, "vol_window": VOL_WINDOW, "vol_scale": VOL_SCALE,
        "pool_window_days": POOL_WINDOW_DAYS, "pool_min_plays": POOL_MIN_PLAYS,
        "train_frac": train_frac, "seed": seed}}
    y_tr = [1 if r["match"]["winner"] == r["match"]["team_a"] else 0 for r in train]
    y_te = [1 if r["match"]["winner"] == r["match"]["team_a"] else 0 for r in test]
    act_te = [actual_scoreline(r["match"]) for r in test]
    # rating-gap sanity (proxy scale)
    gaps = sorted(abs(r["input"]["rating_a"] - r["input"]["rating_b"]) for r in ev)
    rep["data"]["rating_gap_quantiles"] = {q: gaps[int(q * (len(gaps) - 1))] for q in (0.25, 0.5, 0.75, 0.9)} if gaps else {}
    models = {}
    # baselines
    models["coin_flip"] = {"p": [0.5] * len(test)}
    models["elo_only"] = {"p": [r["meta"]["p_elo"] for r in test]}
    pick = [1.0 if r["meta"]["p_elo"] > 0.5 else (0.0 if r["meta"]["p_elo"] < 0.5 else 0.5) for r in test]
    models["higher_elo_pick"] = {"p": pick, "accuracy_only": True}
    # new engine
    fitted_T = None
    if new is not None:
        try:
            cfg = getattr(new, "CONFIG", {})
            L_tr = [get_total_logodds(new, r["input"]) for r in train]
            has_T = "temperature" in cfg
            if has_T and all(x is not None for x in L_tr):
                fitted_T = fit_temperature(L_tr, y_tr)
                mode = "engine CONFIG['temperature'] fitted on total_logodds (train)"
            else:
                base_tr = [logit(p_exact(new.predict_match(dict(r["input"])))) for r in train]
                fitted_T = fit_temperature(base_tr, y_tr)
                mode = "post-hoc temperature on logit(p_a) (engine exposes no temperature)"
            res_untuned = []
            if has_T:
                prev = cfg["temperature"]
                cfg["temperature"] = 1.0
                res_untuned = [new.predict_match(dict(r["input"])) for r in test]
                cfg["temperature"] = fitted_T
                res = [new.predict_match(dict(r["input"])) for r in test]
                res_tr_fit = [new.predict_match(dict(r["input"])) for r in train]
                cfg["temperature"] = prev
                p_new = [p_exact(x) for x in res]
            else:
                res = [new.predict_match(dict(r["input"])) for r in test]
                res_tr_fit = []
                p_new = [sigmoid(fitted_T * logit(p_exact(x))) for x in res]
            models["new_engine"] = {"p": p_new, "results": res}
            if res_untuned:
                models["new_engine_T1"] = {"p": [p_exact(x) for x in res_untuned], "results": res_untuned,
                                           "note": "current engine with temperature=1.0 (unfitted)"}
            rep["temperature"] = {"fitted": fitted_T, "mode": mode,
                                  "train_log_loss_T1": log_loss([sigmoid(x) for x in L_tr], y_tr) if L_tr[0] is not None else None,
                                  "train_log_loss_fitted": log_loss([p_exact(x) for x in res_tr_fit], y_tr) if res_tr_fit else None}
        except Exception as e:
            errs["new_run"] = repr(e)
    # metrics
    out = {}
    for name, mdl in models.items():
        ps = mdl["p"]
        if mdl.get("accuracy_only"):
            acc = accuracy(ps, y_te)
            out[name] = {"n": len(ps), "accuracy": acc,
                         "accuracy_ci95_wilson": wilson(round(acc * len(ps)), len(ps))}
            continue
        blk = metric_block(ps, y_te, seed)
        blk["reliability_table"] = reliability_table(ps, y_te)
        blk["overconfidence_90"] = overconfidence(ps, y_te)
        if "note" in mdl:
            blk["note"] = mdl["note"]
        if "results" in mdl:
            res = mdl["results"]
            blk["scoreline_modal_acc"], blk["scoreline_n"] = scoreline_acc([modal_scoreline(x) for x in res], act_te)
            blk["reliability_tiers"] = tier_table(res, y_te)
            blk["band_width_quartiles"] = width_quartiles(res, y_te)
            blk["mean_interval_width_pp"] = sum(x.get("interval_width_pp", 0) for x in res) / len(res)
        out[name] = blk
    rep["test_metrics"] = out
    # paired comparisons (Brier difference, negative = first is better)
    comps = {}
    for a, b in (("new_engine", "elo_only"), ("new_engine", "coin_flip")):
        if a in models and b in models:
            comps[f"{a} - {b}"] = {
                "brier_diff": brier(models[a]["p"], y_te) - brier(models[b]["p"], y_te),
                "brier_diff_ci95": paired_bootstrap_diff(brier, models[a]["p"], models[b]["p"], y_te, seed=seed),
                "log_loss_diff": log_loss(models[a]["p"], y_te) - log_loss(models[b]["p"], y_te)}
    rep["paired_comparisons"] = comps
    # scoreline base rates
    sc = [a for a in act_te if a]
    rep["test_scoreline_distribution"] = {s: sc.count(s) / len(sc) for s in ("2-0", "2-1", "1-2", "0-2")} if sc else {}
    write_reports(rep)
    if not quiet:
        print(render_md(rep))
    return rep


# ============================================================================
# reporting
# ============================================================================
def _f(x, d=3):
    return "-" if x is None else f"{x:.{d}f}"


def render_md(rep):
    D = rep["data"]
    L = ["# CS2 engine backtest report", "",
         "Fan analytics only. Real Liquipedia results (data/SOURCES.md). "
         "Ratings are a point-in-time **Elo proxy**, not HLTV ratings.", "",
         "## Data", "",
         f"- series: {D['matches_total']} ({D['best_of_counts']}) from {D['date_range'][0]} to {D['date_range'][1]}, {D['teams']} teams",
         f"- BO3 series: {D['bo3_total']}; excluded (either team < {D['min_history']} prior series): {D['bo3_excluded_min_history']}",
         f"- evaluated: {D['eval_series']} -> train {D['train']} ({D['train_range'][0]}..{D['train_range'][1]}), "
         f"test {D['test']} ({D['test_range'][0]}..{D['test_range'][1]})",
         f"- |rating gap| quantiles (proxy scale): " + ", ".join(f"q{int(q*100)}={v:.3f}" for q, v in D["rating_gap_quantiles"].items()),
         ""]
    if rep.get("engine_errors"):
        L += [f"**Engine errors:** {rep['engine_errors']}", ""]
    if rep.get("temperature"):
        T = rep["temperature"]
        L += ["## Temperature (fitted on train only)", "",
              f"- T = **{T['fitted']:.3f}** ({T['mode']})",
              f"- train log-loss: T=1 {_f(T['train_log_loss_T1'], 4)} -> fitted {_f(T['train_log_loss_fitted'], 4)}", ""]
    L += ["## Test-set metrics", "",
          "| model | n | accuracy [95% Wilson] | Brier [95% boot] | log-loss [95% boot] | ECE10 | scoreline acc |",
          "|---|---|---|---|---|---|---|"]
    for name, b in rep["test_metrics"].items():
        if "brier" not in b:
            L.append(f"| {name} | {b['n']} | {b['accuracy']:.3f} [{b['accuracy_ci95_wilson'][0]:.3f}, {b['accuracy_ci95_wilson'][1]:.3f}] | n/a | n/a | n/a | - |")
            continue
        L.append(f"| {name} | {b['n']} | {b['accuracy']:.3f} [{b['accuracy_ci95_wilson'][0]:.3f}, {b['accuracy_ci95_wilson'][1]:.3f}] | "
                 f"{b['brier']:.4f} [{b['brier_ci95_bootstrap'][0]:.4f}, {b['brier_ci95_bootstrap'][1]:.4f}] | "
                 f"{b['log_loss']:.4f} [{b['log_loss_ci95_bootstrap'][0]:.4f}, {b['log_loss_ci95_bootstrap'][1]:.4f}] | "
                 f"{b['ece10']:.4f} | {_f(b.get('scoreline_modal_acc'))} |")
    L += ["", "Notes: coin flip accuracy is credited 0.5 per series by definition. "
          "higher_elo_pick is a hard pick (accuracy only). Scoreline acc = modal BO3 scoreline from series_probs vs actual "
          f"(test base rates: {', '.join(f'{k} {v:.2f}' for k, v in rep['test_scoreline_distribution'].items())}).", ""]
    if rep.get("paired_comparisons"):
        L += ["## Paired Brier differences (test, 95% paired bootstrap; negative = first model better)", ""]
        for k, v in rep["paired_comparisons"].items():
            L.append(f"- {k}: {v['brier_diff']:+.4f} [{v['brier_diff_ci95'][0]:+.4f}, {v['brier_diff_ci95'][1]:+.4f}]; log-loss diff {v['log_loss_diff']:+.4f}")
        L.append("")
    for name in ("new_engine", "elo_only"):
        b = rep["test_metrics"].get(name)
        if not b or "reliability_table" not in b:
            continue
        L += [f"## Reliability table: {name} (P(team_a) bins)", "", "| bin | n | mean pred | actual |", "|---|---|---|---|"]
        for r in b["reliability_table"]:
            L.append(f"| {r['bin']} | {r['n']} | {_f(r['mean_pred'])} | {_f(r['actual'])} |")
        L.append("")
    for name in ("new_engine",):
        b = rep["test_metrics"].get(name)
        if not b or "reliability_tiers" not in b:
            continue
        L += [f"## Reliability tiers / bands: {name}", "", "| tier | n | accuracy | Brier | mean band width pp | mean conf |", "|---|---|---|---|---|---|"]
        for t, v in b["reliability_tiers"].items():
            if v["n"]:
                L.append(f"| {t} | {v['n']} | {v['accuracy']:.3f} | {v['brier']:.4f} | {v['mean_width_pp']:.1f} | {v['mean_conf']:.3f} |")
            else:
                L.append(f"| {t} | 0 | - | - | - | - |")
        L += ["", "Band-width quartiles (does a wider band mean a harder-to-call match?):", "",
              "| quartile | n | width pp range | Brier | accuracy |", "|---|---|---|---|---|"]
        for q in b["band_width_quartiles"]:
            L.append(f"| Q{q['quartile']} | {q['n']} | {q['width_pp_range'][0]}-{q['width_pp_range'][1]} | {q['brier']:.4f} | {q['accuracy']:.3f} |")
        L.append("")
    L += ["## Overconfidence check (outputs >= 90% or <= 10%)", ""]
    for name in ("new_engine", "elo_only"):
        b = rep["test_metrics"].get(name)
        if b and "overconfidence_90" in b:
            o = b["overconfidence_90"]
            L.append(f"- {name} (test): {o['n_extreme']} series ({o['share']:.1%}), hit-rate {_f(o['hit_rate'])}, mean stated conf {_f(o['mean_conf'])}")
    L += ["", "## Feature derivation (point-in-time, only series dated strictly before the match day)", "",
          f"- rating: series Elo (init {ELO_INIT:.0f}, K={ELO_K:.0f} x {ELO_K_BY_BO} by best-of), rating = 1 + (elo-1500)/{ELO_PER_RATING:.0f}. PROXY, not HLTV.",
          "- form30/n30/opp_rating30: series win rate, count and mean opponent proxy rating in the 30 days before; keys omitted if no series.",
          "- form5: win rate over the last <=5 series; omitted if none.",
          "- h2h: series wins vs each other in the prior 365 days.",
          "- maps_a/b: per-map [win rate, maps played] over the prior 90 days.",
          f"- map_pool: maps with >= {POOL_MIN_PLAYS} plays (all teams) in the prior {POOL_WINDOW_DAYS} days, the {POOL_SIZE} most recently played.",
          f"- volatility: |wins - Elo-expected wins| / n over last {VOL_WINDOW} series x {VOL_SCALE}, clamped [0,1]; {VOL_DEFAULT} if < 3 series.",
          "- permaban: None (no veto data); roster: stand-in and missing-IGL flags from Liquipedia team-page stand-in tables (collectors/rosters.py); stakes: none.", ""]
    return "\n".join(L)


def write_reports(rep):
    os.makedirs(DATA, exist_ok=True)
    with open(os.path.join(DATA, "backtest_report.json"), "w", encoding="utf-8") as f:
        json.dump(rep, f, indent=1, default=lambda o: list(o) if isinstance(o, tuple) else str(o))
    with open(os.path.join(DATA, "backtest_report.md"), "w", encoding="utf-8") as f:
        f.write(render_md(rep) + "\n")


def main(argv=None):
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[1])
    ap.add_argument("--matches", default=None)
    ap.add_argument("--min-history", type=int, default=MIN_HISTORY)
    ap.add_argument("--train-frac", type=float, default=0.6)
    ap.add_argument("--seed", type=int, default=12345)
    ap.add_argument("--quiet", action="store_true")
    a = ap.parse_args(argv)
    run(a.matches, a.min_history, a.train_frac, a.seed, a.quiet)


if __name__ == "__main__":
    main()
