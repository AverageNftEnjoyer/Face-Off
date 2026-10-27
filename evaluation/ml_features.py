#!/usr/bin/env python3
"""
ml_features.py -- point-in-time feature tables for learned models, built from
backtest.build_dataset rows (Elo, form evidence, prior counts, map and veto
evidence, roster flags, meta). No new data source: every value is one the
engine's own features already carry, so the leakage contract of
evaluation/leakage_check.py holds (features of day D use only results dated
before D; roster flags are tournament-page facts published before the match).

  series_table(rows)   one row per rated S/A series (team a's view; y = team a won)
  map_table(rows)      one row per map played: the series row's columns plus the
                       map's number, both teams' plain 90-day rate on that map,
                       and the in-play state (maps won by each side before it)
  join(table, extra, prefix, key)
                       the hook for later sources: extra = {match_id: {col: value}}
                       (W1 round scores, W2 market prices); a row with no entry
                       gets None (missing) in every joined column
  matrix(table, cols)  list of float rows, None -> NaN, for a learner
  leakage(...)         the perturbation test of evaluation/topsharp_eval.py

Size: one row per series (about 2,500) or per map (about 6,000); built in
memory by training code, never written to data/ or the page.

Missing values are None. Team order is the source's (team a is the side
listed first; it wins about 55% of eval rows, as Elo expects), so a learner
that should be order-free needs the mirrored rows added by its caller.

Training code; nothing in model/, the site build or the daily refresh imports it.

USAGE (from the repo root):
    python evaluation/ml_features.py      # table sizes + the leakage check
"""
import copy
import math
import os
import random
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402,F401  (puts every code folder on sys.path)

import backtest as bt  # noqa: E402
import ml_eval as me  # noqa: E402
import topsharp_eval as ts  # noqa: E402  (flip, leaky_dataset: the shared perturbation test)

KEYS = ["match_id", "date", "team_a", "team_b", "best_of", "tier", "y"]
FORM_EV = ["adj", "neff", "resid", "n30", "n_window", "days_since", "prev_gap", "opp_elo"]
INPUT_SIDE = ["form30", "opp_rating30", "form5", "volatility"]
SERIES = (["p_elo", "logit_elo", "elo_a", "elo_b", "elo_diff", "hist_a", "hist_b", "bo", "tier_s",
           "h2h_a", "h2h_b"]
          + [f"{k}_{s}" for s in "ab" for k in INPUT_SIDE]
          + [f"fev_{k}_{s}" for s in "ab" for k in FORM_EV]
          + [f"{k}_{s}" for s in "ab" for k in ("newcomer", "pool_rate", "pool_maps", "veto_n",
                                               "standin", "missing_igl")])
MAP_PRE = ["map_no", "map_rate_a", "map_n_a", "map_rate_b", "map_n_b", "map_in_pool"]
MAP_STATE = ["won_before_a", "won_before_b"]   # in-play state: this series' own earlier maps
MAP = SERIES + MAP_PRE + MAP_STATE
LEAK_DAYS = 10


def _num(v):
    return None if v is None else (float(v) if not isinstance(v, bool) else float(v))


def _pool(maps_raw, pool):
    """(wins / plays over the pool maps, pool maps played) from maps_raw {map: [rate, n]}."""
    w = n = k = 0
    for mp in pool:
        if mp in maps_raw and maps_raw[mp][1]:
            rate, cnt = maps_raw[mp]
            w += rate * cnt
            n += cnt
            k += 1
    return (round(w / n, 6) if n else None), k


def series_row(r):
    m, inp, meta = r["match"], r["input"], r["meta"]
    out = {"match_id": m.get("match_id"), "date": m["date"], "team_a": m["team_a"], "team_b": m["team_b"],
           "best_of": m.get("best_of"), "tier": m.get("tier"),
           "y": 1 if m["winner"] == m["team_a"] else 0}
    f = {"p_elo": meta["p_elo"], "logit_elo": bt.logit(meta["p_elo"]), "elo_a": meta["elo_a"],
         "elo_b": meta["elo_b"], "elo_diff": meta["elo_a"] - meta["elo_b"],
         "hist_a": meta["hist_a"], "hist_b": meta["hist_b"], "bo": m.get("best_of"),
         "tier_s": 1 if m.get("tier") == "S" else 0,
         "h2h_a": inp["h2h"]["a_wins"], "h2h_b": inp["h2h"]["b_wins"]}
    pool = inp.get("map_pool") or []
    for s in "ab":
        for k in INPUT_SIDE:
            f[f"{k}_{s}"] = inp.get(f"{k}_{s}")
        ev = meta[f"form_ev_{s}"]
        for k in FORM_EV:
            f[f"fev_{k}_{s}"] = ev.get(k)
        f[f"newcomer_{s}"] = inp.get(f"newcomer_{s}")
        f[f"pool_rate_{s}"], f[f"pool_maps_{s}"] = _pool(inp.get(f"maps_raw_{s}") or {}, pool)
        f[f"veto_n_{s}"] = (inp.get(f"veto_ev_{s}") or {}).get("n")
        ro = inp.get(f"roster_{s}") or {}
        f[f"standin_{s}"], f[f"missing_igl_{s}"] = ro.get("standin"), ro.get("missing_igl")
    out.update({k: _num(f[k]) for k in SERIES})
    return out


def series_table(rows):
    return [series_row(r) for r in rows]


def map_table(rows):
    out = []
    for r in rows:
        m, inp = r["match"], r["input"]
        a, b = m["team_a"], m["team_b"]
        base = series_row(r)
        pool = inp.get("map_pool") or []
        wa = wb = 0
        for k, x in enumerate(m.get("maps") or []):
            if x.get("winner") not in (a, b):
                break                     # an unplayed / unknown map ends the series' rows
            ra = (inp.get("maps_raw_a") or {}).get(x.get("map"))
            rb = (inp.get("maps_raw_b") or {}).get(x.get("map"))
            row = dict(base, map=x.get("map"), y=1 if x["winner"] == a else 0)
            row.update({"map_no": float(k + 1),
                        "map_rate_a": _num(ra[0]) if ra else None, "map_n_a": _num(ra[1]) if ra else 0.0,
                        "map_rate_b": _num(rb[0]) if rb else None, "map_n_b": _num(rb[1]) if rb else 0.0,
                        "map_in_pool": 1.0 if x.get("map") in pool else 0.0,
                        "won_before_a": float(wa), "won_before_b": float(wb)})
            out.append(row)
            wa += x["winner"] == a
            wb += x["winner"] == b
    return out


def join(table, extra, prefix, key=lambda row: row["match_id"]):
    """Add columns from a later source keyed by match_id (or `key`):
    extra = {key: {col: value}}; returns (table, the new column names)."""
    cols = sorted({c for v in extra.values() for c in v})
    for row in table:
        got = extra.get(key(row), {})
        for c in cols:
            row[f"{prefix}_{c}"] = _num(got.get(c))
    return table, [f"{prefix}_{c}" for c in cols]


def matrix(table, cols):
    return [[math.nan if row[c] is None else row[c] for c in cols] for row in table]


# ------------------------------------------------------------------ leakage
def _snap(table, day, cols):
    return [tuple(row[c] for c in ["match_id"] + cols) for row in table if row["date"] == day]


def _tables(matches, lower, leaky):
    rows = ts.leaky_dataset(matches, lower, lambda h, d: None) if leaky else bt.build_dataset(matches, lower)
    return series_table(rows), map_table(rows)


def state_check(matches):
    """The in-play columns use only the same series' earlier maps: flipping map
    k and every later map of a series leaves won_before of maps 1..k unchanged."""
    bad = 0
    for m in matches:
        r = {"match": m, "input": {"h2h": {"a_wins": 0, "b_wins": 0}},
             "meta": {"p_elo": 0.5, "elo_a": 0, "elo_b": 0, "hist_a": 0, "hist_b": 0,
                      "form_ev_a": {}, "form_ev_b": {}}}
        base = map_table([r])
        for k in range(len(base)):
            mm = copy.deepcopy(m)
            for x in mm["maps"][k:]:
                if x.get("winner") in (m["team_a"], m["team_b"]):
                    x["winner"] = m["team_b"] if x["winner"] == m["team_a"] else m["team_a"]
            pert = map_table([dict(r, match=mm)])
            bad += any(pert[i][c] != base[i][c] for i in range(k + 1) for c in MAP_STATE)
    return bad


def leakage(matches=None, lower=None, days=None, seed=me.SEED):
    """For LEAK_DAYS seeded held-out days D: invert every S/A and lower-tier
    result dated >= D and rebuild; every day-D series row (all SERIES columns)
    and map row (SERIES + MAP_PRE) must be bit-identical. The leaky build (day D
    folded in before its features) must change some under the same perturbation."""
    matches = bt.load_matches() if matches is None else matches
    lower = bt.load_lower() if lower is None else lower
    if days is None:
        ev, _ = bt.select_eval(bt.build_dataset(matches, lower), bt.MIN_HISTORY)
        held = sorted({ev[i]["match"]["date"] for _, _, _, te in me.folds(ev) for i in te})
        days = sorted(random.Random(seed).sample(held, LEAK_DAYS))
    clean_s, clean_m = _tables(matches, lower, False)
    leaky_s, leaky_m = _tables(matches, lower, True)
    out = []
    for day in days:
        mp, lp = copy.deepcopy(matches), copy.deepcopy(lower)
        for m in mp + lp:
            if m["date"] >= day:
                ts.flip(m)
        ps, pm = _tables(mp, lp, False)
        qs, qm = _tables(mp, lp, True)
        rec = {"day": day, "series_rows": len(_snap(clean_s, day, SERIES)), "map_rows": len(_snap(clean_m, day, MAP_PRE)),
               "clean_identical": (_snap(clean_s, day, SERIES) == _snap(ps, day, SERIES)
                                   and _snap(clean_m, day, SERIES + MAP_PRE) == _snap(pm, day, SERIES + MAP_PRE)),
               "leaky_series_changed": sum(x != y for x, y in zip(_snap(leaky_s, day, SERIES), _snap(qs, day, SERIES))),
               "leaky_map_changed": sum(x != y for x, y in zip(_snap(leaky_m, day, SERIES + MAP_PRE),
                                                              _snap(qm, day, SERIES + MAP_PRE)))}
        out.append(rec)
        print(f"  leakage {day}: series {rec['series_rows']}, maps {rec['map_rows']}, clean identical "
              f"{rec['clean_identical']}, leaky changed series {rec['leaky_series_changed']} "
              f"maps {rec['leaky_map_changed']}", flush=True)
    return out


def main():
    matches, lower = bt.load_matches(), bt.load_lower()
    rows = bt.build_dataset(matches, lower)
    st, mt = series_table(rows), map_table(rows)
    print(f"series rows {len(st)} x {len(SERIES)} features; map rows {len(mt)} x {len(MAP)} features")
    rep = leakage(matches, lower)
    ok = all(x["clean_identical"] for x in rep)
    teeth = sum(x["leaky_series_changed"] for x in rep)
    state_bad = state_check(matches)
    print(f"leakage: clean identical on all {len(rep)} days: {ok}; leaky series rows changed {teeth} of "
          f"{sum(x['series_rows'] for x in rep)}, map rows {sum(x['leaky_map_changed'] for x in rep)} of "
          f"{sum(x['map_rows'] for x in rep)}; in-play state violations {state_bad}")
    return 0 if ok and teeth and not state_bad else 1


if __name__ == "__main__":
    sys.exit(main())
