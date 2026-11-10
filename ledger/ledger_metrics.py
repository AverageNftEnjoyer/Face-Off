#!/usr/bin/env python3
"""
ledger_metrics.py -- S1-C4, the live metrics report over scored ledger
entries: data/ledger_metrics.json, rewritten by every refresh (only when it
changes). Definitions: docs/architecture/prediction-ledger.md, "Metrics".

Per window (rolling 30d and 90d by the match's date, up to the report's day,
and all-time), over the scored entries:
  model        n, accuracy, mean log loss, Brier, mean stated probability, of
               the PUBLISHED probability (after the calibration map, ADR-L5)
  calibration  10 buckets of the pick's published probability over [0.5, 1]:
               n, stated (mean probability), realized (share won)
  raw          the same model scores and calibration table on the engine's RAW
               probability (before the map; = published before schema 3), each
               call's pick being the raw favourite: the layer's live effect is
               the difference between this line and the two above
  baseline     pick-the-favourite on the identical set: the Elo favourite at
               its Elo-only probability (the entry's baseline_prob_a)
  gate         the reserved gate field: entries carrying it, gated share (0
               until the gate exists), and the engine's would-be scores on
               gated entries (None while there are none)
  origins      n_live, n_published, n_reconstructed: the window's entries by
               origin (ADR-L3), so a reader can weight or split by source
  live         model, calibration and runs of the live entries alone (the calls
               the recorder wrote before the match; the backfill left out)
  runs         longest wrong / right run in match order, and the drawdown: the
               largest fall of the running sum of (won - stated chance)
  market       (metrics_version 3) per Polymarket market (series, map1, map2):
               the model against the closing price on the identical set (log
               loss, Brier, calibration, by tier), won minus the close on the
               model's side (vs_close, with its drawdown in units), and
               closing-line value (clv: the close minus the price while the call
               stood, on the model's side; mean in points, the share that beat
               the close), split by tier and market favourite / underdog. None
               when the refresh had no market prices (MARKET_RULE has the rules)
The windows cover the whole ledger, backfilled entries included; they select
by the match's date, never by line order. Every count and score here is the
champion's: shadow entries (ADR-L6) are left out explicitly and reported in
the champion_challenger section (ledger/ledger_cc.section).
Coverage: every rated series in data/matches.json dated after the go-live day
(the first LIVE entry's day) that no ledger entry covers is a defect, by name;
every rated series from the backfill floor up to go-live with no entry is a
backfill gap, by name.
"""
import os
import sys
from datetime import date, timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402,F401
import ledger_contract as LC  # noqa: E402

# the report's own layout (the entry schema is "schema"): 2 added live/runs/market; 3 distinguishes
# direct schema-5 map calls from legacy map chances derived from a series call.
METRICS_VERSION = 3


def _mean(xs):
    return sum(xs) / len(xs) if xs else None


def scores(rows):
    """[(p, won)] -> {n, accuracy, log_loss, brier, stated}."""
    return {"n": len(rows), "accuracy": _mean([1.0 if w else 0.0 for _, w in rows]),
            "log_loss": _mean([LC.log_loss(p, w) for p, w in rows]),
            "brier": _mean([LC.brier(p, w) for p, w in rows]),
            "stated": _mean([p for p, _ in rows])}


def calibration(rows):
    width = (1.0 - LC.CAL_LO) / LC.CAL_BUCKETS
    out = []
    for i in range(LC.CAL_BUCKETS):
        lo = LC.CAL_LO + i * width
        got = [(p, w) for p, w in rows if min(LC.CAL_BUCKETS - 1, max(0, int((p - LC.CAL_LO) / width))) == i]
        out.append({"lo": round(lo, 4), "hi": round(lo + width, 4), "n": len(got),
                    "stated": _mean([p for p, _ in got]), "realized": _mean([1.0 if w else 0.0 for _, w in got])})
    return out


def model_rows(es):
    return [(e["probability"], e["outcome"]["winner"] == e["pick"]) for e in es]


def raw_rows(es):
    out = []
    for e in es:
        r, ref = LC.raw_prob_a(e), e["match_ref"]
        fav = ref["team_a"] if r >= 0.5 else ref["team_b"]
        out.append((max(r, 1.0 - r), e["outcome"]["winner"] == fav))
    return out


def baseline_rows(es):
    out = []
    for e in es:
        q, ref = e["baseline_prob_a"], e["match_ref"]
        fav = ref["team_a"] if q >= 0.5 else ref["team_b"]
        out.append((max(q, 1.0 - q), e["outcome"]["winner"] == fav))
    return out


def _order(es):
    """Entries in match order (scheduled start, else the day; then the match key): runs and
    drawdowns are read in the order the matches were played, never in line order."""
    return sorted(es, key=lambda e: (e["match_ref"].get("start") or e["match_ref"].get("day") or e["outcome"]["date"],
                                     e["match_key"]))


def runs(es):
    """Longest run of wrong picks and of right picks, in match order, and the worst stretch
    against the calls' own stated chances: the largest peak-to-trough fall of the running sum
    of (won - stated probability) over the pick, in wins (1 = one call more wrong than its
    probability said), with the matches it spans."""
    es = _order(es)
    best = {False: 0, True: 0}
    cur, last = 0, None
    cum = peak = 0.0
    peak_i, dd, dd_from, dd_to = -1, 0.0, None, None
    for i, e in enumerate(es):
        won = e["outcome"]["winner"] == e["pick"]
        cur = cur + 1 if won == last else 1
        last = won
        best[won] = max(best[won], cur)
        cum += (1.0 if won else 0.0) - e["probability"]
        if cum > peak:
            peak, peak_i = cum, i
        if peak - cum > dd:
            dd, dd_from, dd_to = peak - cum, peak_i + 1, i
    day = lambda i: es[i]["outcome"]["date"] if i is not None and 0 <= i < len(es) else None  # noqa: E731
    return {"longest_wrong": best[False], "longest_right": best[True],
            "drawdown": {"wins": dd, "calls": (dd_to - dd_from + 1) if dd_to is not None else 0,
                         "from": day(dd_from), "to": day(dd_to),
                         "rule": "largest fall of the running sum of (won - stated chance), match order"}}


# ---- the market benchmark: Polymarket's closing price (B2) ---------------------------------
# A market row is one scored call x one mapped Polymarket market of its match ("series", and
# "map1" / "map2"). Prices come from db/queries.ledger_market_prices (market_map, market_prices;
# the refresh reads them, nothing is stored here). The pair's two closing prices are normalised to
# sum to 1 (traded / mid prices, no fee). Schema-5 live entries carry the model's direct map-slot
# calls. Older entries predate that contract and retain the prior flat chance derived from their
# recorded series probability, explicitly labelled as derived in the report.
MARKET_KINDS = ("series", "map1", "map2")
CLV_ORIGINS = ("live", "published")   # calls with a publish time; a reconstruction was never published
SIDES = ("favourite", "underdog")


def _pair(a, b):
    # A close exists only when both independently recorded outcome prices exist:
    # the published rule is their normalised pair, never one side plus an
    # inferred complement.
    if a is None or b is None or a + b <= 0:
        return None
    return a / (a + b)


def _map_winner(rec, k):
    mp = (rec or {}).get("maps") or []
    return mp[k - 1].get("winner") if len(mp) >= k else None


def market_rows(es, prices, recs):
    """-> {kind: [row]} for scored entries with a mapped market and a closing price. A row:
    tier, p (the call for team_a), close (team_a's closing price), y (team_a won), and when the
    call has a publish time and the market an anchor price: anchor (team_a's price while the call
    stood). Orientation follows the ledger (team_a); a market row whose teams are the other way
    round is flipped, one naming other teams is left out."""
    import predictor
    out = {k: [] for k in MARKET_KINDS}
    for e in es:
        ref = e["match_ref"]
        for kind in MARKET_KINDS:
            x = prices.get((e["match_key"], kind))
            if not x:
                continue
            flip = (x["team_a"], x["team_b"]) == (ref["team_b"], ref["team_a"])
            if not flip and (x["team_a"], x["team_b"]) != (ref["team_a"], ref["team_b"]):
                continue
            ca, cb = (x["close_b"], x["close_a"]) if flip else (x["close_a"], x["close_b"])
            close = _pair(ca, cb)
            if close is None:
                continue
            call = None
            if kind == "series":
                p, w = e["prob_a"], e["outcome"]["winner"]
            else:
                bo = ref.get("best_of") or 3
                if bo == 1:
                    continue
                call = (e.get("map_calls") or {}).get(kind)
                p = call["prob_a"] if call else predictor.flat_map_prob(e["prob_a"], bo)
                w = _map_winner(recs.get(e["outcome"].get("source_id")), int(kind[3:]))
            if w not in (ref["team_a"], ref["team_b"]):
                continue
            row = {"tier": ref.get("tier"), "p": p, "close": close, "y": w == ref["team_a"],
                   "call_source": "series" if kind == "series" else "direct" if call else "derived"}
            # the anchor on the close's scale: both sides' prices while the call stood, normalised by the same
            # _pair (a market with one side's anchor only has no CLV row)
            aa, ab = (x.get("anchor_b"), x.get("anchor_a")) if flip else (x.get("anchor_a"), x.get("anchor_b"))
            an = _pair(aa, ab)
            if an is not None and LC.origin(e) in CLV_ORIGINS and 0.0 < an < 1.0:
                row["anchor"] = an
            out[kind].append(row)
    return out


def _side_rows(rows, ref_key):
    """Each row on the model's side against the price `ref_key` (anchor or close): the team the
    call rates above that price. -> [(row, side price, side's call, won, side's closing price,
    'favourite' | 'underdog' by that price)]; a call equal to the price has no side."""
    out = []
    for r in rows:
        m = r[ref_key]
        if r["p"] == m:
            continue
        a = r["p"] > m
        sp, cp = (m, r["close"]) if a else (1.0 - m, 1.0 - r["close"])
        out.append((r, sp, cp, r["y"] if a else not r["y"], "favourite" if sp >= 0.5 else "underdog"))
    return out


def _clv(rows):
    """Closing-line value: on the model's side at the anchor, the closing price minus the anchor
    price, in probability points (positive = the market moved to the call before the start)."""
    xs = [(cp - sp) * 100.0 for _, sp, cp, _, _ in rows]
    return {"n": len(xs), "mean_pp": _mean(xs), "beat_share": _mean([1.0 if x > 0 else 0.0 for x in xs]),
            "flat_share": _mean([1.0 if x == 0 else 0.0 for x in xs])}


def _vs_close(rows):
    """On the model's side against the close: won minus the closing price, in points (what a
    1-unit contract bought at the close would have returned), and the worst fall of its running
    sum in match order, in units."""
    xs = [((1.0 if won else 0.0) - sp) for _, sp, _, won, _ in rows]
    cum = peak = dd = 0.0
    for x in xs:
        cum += x
        peak = max(peak, cum)
        dd = max(dd, peak - cum)
    return {"n": len(xs), "mean_pp": _mean([x * 100.0 for x in xs]), "total_units": sum(xs), "drawdown_units": dd}


def _split(rows, f, key, groups):
    return {g: f([r for r in rows if key(r) == g]) for g in groups}


def market_block(rows):
    """One market kind's rows -> the model against the close on the identical set, and CLV."""
    pairs_m = [(r["p"] if r["p"] >= 0.5 else 1.0 - r["p"], (r["p"] >= 0.5) == r["y"]) for r in rows]
    pairs_c = [(r["close"] if r["close"] >= 0.5 else 1.0 - r["close"], (r["close"] >= 0.5) == r["y"]) for r in rows]
    tiers = sorted({r["tier"] for r in rows if r["tier"]})
    at_close = _side_rows(rows, "close")
    at_anchor = _side_rows([r for r in rows if "anchor" in r], "anchor")

    def both(rs):
        pm = [(r["p"] if r["p"] >= 0.5 else 1.0 - r["p"], (r["p"] >= 0.5) == r["y"]) for r in rs]
        pc = [(r["close"] if r["close"] >= 0.5 else 1.0 - r["close"], (r["close"] >= 0.5) == r["y"]) for r in rs]
        sm, sc = scores(pm), scores(pc)
        return {"n": len(rs), "model": {"log_loss": sm["log_loss"], "brier": sm["brier"]},
                "close": {"log_loss": sc["log_loss"], "brier": sc["brier"]}}
    out = both(rows)
    out["direct_calls"] = sum(1 for r in rows if r["call_source"] == "direct")
    out["derived_calls"] = sum(1 for r in rows if r["call_source"] == "derived")
    out["model"]["calibration"] = calibration(pairs_m)
    out["close"]["calibration"] = calibration(pairs_c)
    out["by_tier"] = {t: both([r for r in rows if r["tier"] == t]) for t in tiers}
    out["vs_close"] = dict(_vs_close(at_close), by_tier=_split(at_close, _vs_close, lambda x: x[0]["tier"], tiers),
                           by_side=_split(at_close, _vs_close, lambda x: x[4], SIDES))
    out["clv"] = dict(_clv(at_anchor), by_tier=_split(at_anchor, _clv, lambda x: x[0]["tier"], tiers),
                      by_side=_split(at_anchor, _clv, lambda x: x[4], SIDES))
    return out


MARKET_RULE = ("Polymarket's closing price (each side's last traded / mid point before the scheduled start, "
               "the pair normalised to 1, no fee) for the same market as the call; schema-5 map rows use "
               "the direct publish-time raw flat pre-veto call, while older rows are labelled derived and use the "
               "flat per-map chance of the recorded series call. vs_close: on the side the call rates above the "
               "close, won minus that price. clv: on the side the call rates above the price while it stood "
               "(each side's first point from 15 minutes before its publish time to 1 hour before the start, history "
               "else book mid, the pair normalised like the close; live and "
               "published calls only), the closing price minus that price; beat_share = the close moved to the call. "
               "Favourite / underdog: the market's, at that price.")


def market(es, prices, recs):
    rows = market_rows(_order(es), prices, recs)   # match order: vs_close's drawdown reads it
    return dict({k: market_block(v) for k, v in rows.items()}, rule=MARKET_RULE)


def window(es, prices=None, recs=None):
    with_q = [e for e in es if e.get("baseline_prob_a") is not None]
    gated = [e for e in es if (e.get("gate_state") or {}).get("gated")]
    rows = model_rows(es)
    raw = raw_rows(es)
    live = [e for e in es if LC.origin(e) == "live"]
    return {"model": scores(rows), "calibration": calibration(rows),
            # the calls the recorder wrote before the match (origin live): the backfill left out
            "live": {"model": scores(model_rows(live)), "calibration": calibration(model_rows(live)),
                     "runs": runs(live)},
            "runs": runs(es),
            # None when the refresh could not read the market tables (or ran on a file ledger)
            "market": market(es, prices, recs or {}) if prices is not None else None,
            "raw": {"model": scores(raw), "calibration": calibration(raw)},
            "origins": {f"n_{o}": sum(1 for e in es if LC.origin(e) == o) for o in LC.ORIGINS},
            "baseline": dict(scores(baseline_rows(with_q)), missing=len(es) - len(with_q),
                             rule="Elo favourite at its Elo-only probability"),
            "gate": {"gated": len(gated), "gated_share": len(gated) / len(es) if es else None,
                     "would_be": scores(model_rows(gated)) if gated else None}}


def market_calls(entries):
    """[(match_key, published_at)] of the scored champion entries: what ledger_market_prices reads."""
    return sorted({(e["match_key"], e.get("published_at")) for e in entries.values()
                   if not LC.is_shadow(e) and e["status"] == "scored"}, key=lambda x: (x[0], x[1] or ""))


def report(entries, matches, today=None, prices=None):
    """The metrics document for {prediction_id: entry} (ledger_store.materialize). `prices` is
    db/queries.ledger_market_prices(market_calls(entries)); None leaves each window's market
    section None (no database, or the market tables could not be read)."""
    today = today or date.today()
    es = [e for e in entries.values() if not LC.is_shadow(e)]   # shadows: ledger_cc.section (ADR-L6)
    scored = [e for e in es if e["status"] == "scored"]
    recs = {m["match_id"]: m for m in matches} if prices is not None else None
    out = {"schema": LC.SCHEMA_VERSION, "metrics_version": METRICS_VERSION, "as_of": today.isoformat(),
           "entries": len(es),
           "status": {s: sum(1 for e in es if e["status"] == s) for s in LC.STATUSES},
           "gate_field_present": sum(1 for e in es if "gate_state" in e), "windows": {}}
    for name, days in LC.WINDOWS:
        lo = (today - timedelta(days=days)).isoformat() if days else ""
        out["windows"][name] = window([e for e in scored if lo <= e["outcome"]["date"] <= today.isoformat()],
                                      prices, recs)
    out["coverage"] = coverage(es, matches, today)
    return out


def coverage(es, matches, today):
    """Completed rated series after the go-live day (the first live entry's day,
    never a backfilled one) with no ledger entry (defects), covered ones not
    scored yet, and rated series from the backfill floor through go-live (or
    today, before go-live) with no entry (backfill gaps)."""
    rated = [m for m in matches if m.get("tier", "S") in LC.RATED_TIERS]
    live_es = [e for e in es if LC.origin(e) == "live"]
    go_live = min(e["published_at"] for e in live_es)[:10] if live_es else None
    kept = [e for e in es if e["status"] != "superseded"]
    scored = {e["outcome"]["source_id"] for e in kept if e["status"] == "scored"}
    entered = scored | {e["match_ref"]["source_id"] for e in kept if e["match_ref"].get("source_id")}
    name = lambda m: f"{m['date']} {m['event']}: {m['team_a']} vs {m['team_b']} ({m['match_id']})"  # noqa: E731
    done = [m for m in rated if go_live < m["date"] <= today.isoformat()] if go_live else []
    back = [m for m in rated if LC.BACKFILL_FLOOR <= m["date"] <= (go_live or today.isoformat())]
    out = {"go_live": go_live, "completed": len(done),
           "defects": [name(m) for m in done if m["match_id"] not in entered],
           "unscored": [name(m) for m in done if m["match_id"] in entered and m["match_id"] not in scored]}
    if any(LC.origin(e) in LC.BACKFILL_ORIGINS for e in es):
        out["backfill"] = {"floor": LC.BACKFILL_FLOOR, "through": go_live or today.isoformat(), "series": len(back),
                           "gaps": [name(m) for m in back if m["match_id"] not in entered]}
    return out

