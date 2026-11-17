#!/usr/bin/env python3
"""
ledger_score.py -- S1-C3, the outcome scorer: joins results to open ledger
entries and closes them (docs/architecture/prediction-ledger.md).

The result is data/matches.json, the rated plane's only results file: an open
entry's match is found again in the current bundle by its match_key; once the
event page shows it finished, series_ids.resolve_id maps it to its matches.json
record (the id collect_liquipedia gave the series). The record's winner must
agree with the event page; then the entry gets a score line: the outcome
(winner, series score from the entry's team_a side, source id, date), log loss
and Brier of the published probability (ledger_contract.log_loss / brier).

Not scored yet: finished on the page but not in matches.json (next refresh).
Void: the match is no longer listed, or is still unplayed VOID_AFTER_DAYS
after its day (a cancelled or moved match; its replacement is a new match).
The scorer never writes a probability and never touches a closed entry.
"""
import os
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402,F401
import ledger_contract as LC  # noqa: E402
import ledger_store as LS  # noqa: E402
from ledger_record import iso  # noqa: E402


def outcome_score(rec, team_a):
    """The series score from `team_a`'s side, or None when the maps do not add up."""
    import pgsync
    sc = pgsync.actual_scoreline(rec)
    if sc and rec["team_a"] != team_a:
        sc = "-".join(reversed(sc.split("-")))
    return sc


def score(lines, bundle, matches, now=None, index=None):
    """-> (records to append, report)."""
    import series_ids
    now = now or datetime.now(timezone.utc)
    if index is None:
        index = series_ids.series_index()
    known = {m["match_id"]: m for m in matches}
    current = {k: (e, m) for k, e, m in LC.bundle_match_keys(bundle["data"]["events"])}
    void_before = (now.date() - timedelta(days=LC.VOID_AFTER_DAYS)).isoformat()
    rep = {"scored": [], "voided": [], "pending": [], "errors": []}
    out = []
    for e in sorted(LS.materialize(lines).values(), key=lambda e: e["seq"]):
        if e["status"] != "open":
            continue
        ref, pid = e["match_ref"], e["prediction_id"]
        name = f"{ref['event']}: {ref['team_a']} vs {ref['team_b']} ({ref['day']})"
        cur = current.get(e["match_key"])
        if cur and cur[1].get("finished"):
            ev, m = cur
            sid, _ = series_ids.resolve_id(index, ev["name"], m["day"], m["t1"], m["t2"], known)
            rec = known.get(sid)
            if not rec:
                rep["pending"].append(f"{name}: finished, not in matches.json yet")
                continue
            if {rec["team_a"], rec["team_b"]} != {ref["team_a"], ref["team_b"]}:
                rep["errors"].append(f"{name} ({pid}): matches.json {sid} is {rec['team_a']} vs {rec['team_b']}")
                continue
            page_winner = m["t1"] if m.get("w1", 0) > m.get("w2", 0) else m["t2"]
            if page_winner != rec["winner"]:
                rep["errors"].append(f"{name} ({pid}): event page winner {page_winner}, matches.json {rec['winner']}")
                continue
            won = rec["winner"] == e["pick"]
            out.append({"kind": "score", "prediction_id": pid,
                        "outcome": {"winner": rec["winner"], "score": outcome_score(rec, ref["team_a"]),
                                    "source_id": sid, "date": rec["date"]},
                        "scored_at": iso(now), "log_loss": LC.log_loss(e["probability"], won),
                        "brier": LC.brier(e["probability"], won)})
            rep["scored"].append(name)
            continue
        day = cur[1]["day"] if cur else ref["day"]
        if (day or ref["day"]) < void_before:
            why = (f"unplayed {LC.VOID_AFTER_DAYS} days after its day" if cur
                   else f"no longer listed on the event page, {LC.VOID_AFTER_DAYS} days after its day")
            out.append({"kind": "status", "prediction_id": pid, "status": "void", "at": iso(now),
                        "reason": why, "by": None})
            rep["voided"].append(f"{name}: {why}")
        else:
            rep["pending"].append(f"{name}: not played yet")
    return out, rep
