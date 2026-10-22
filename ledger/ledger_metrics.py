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


def window(es):
    with_q = [e for e in es if e.get("baseline_prob_a") is not None]
    gated = [e for e in es if (e.get("gate_state") or {}).get("gated")]
    rows = model_rows(es)
    raw = raw_rows(es)
    return {"model": scores(rows), "calibration": calibration(rows),
            "raw": {"model": scores(raw), "calibration": calibration(raw)},
            "origins": {f"n_{o}": sum(1 for e in es if LC.origin(e) == o) for o in LC.ORIGINS},
            "baseline": dict(scores(baseline_rows(with_q)), missing=len(es) - len(with_q),
                             rule="Elo favourite at its Elo-only probability"),
            "gate": {"gated": len(gated), "gated_share": len(gated) / len(es) if es else None,
                     "would_be": scores(model_rows(gated)) if gated else None}}


def report(entries, matches, today=None):
    """The metrics document for {prediction_id: entry} (ledger_store.materialize)."""
    today = today or date.today()
    es = [e for e in entries.values() if not LC.is_shadow(e)]   # shadows: ledger_cc.section (ADR-L6)
    scored = [e for e in es if e["status"] == "scored"]
    out = {"schema": LC.SCHEMA_VERSION, "as_of": today.isoformat(), "entries": len(es),
           "status": {s: sum(1 for e in es if e["status"] == s) for s in LC.STATUSES},
           "gate_field_present": sum(1 for e in es if "gate_state" in e), "windows": {}}
    for name, days in LC.WINDOWS:
        lo = (today - timedelta(days=days)).isoformat() if days else ""
        out["windows"][name] = window([e for e in scored if lo <= e["outcome"]["date"] <= today.isoformat()])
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

