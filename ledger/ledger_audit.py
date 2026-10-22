#!/usr/bin/env python3
"""
ledger_audit.py -- S1-C5, the state-delta auditor (the Non-Repetition
Principle): data/ledger_audit.json, rewritten by every refresh (only when it
changes). Rules: ADR-L2, docs/architecture/adr-l2-state-hash.md.

Every pairing (two teams, order-free) with more than one entry is audited:
its entries in match order (match day, scheduled start, then publish time and
line: re-publishes of one match and later meetings alike; never line order
alone, since backfilled entries are appended after live ones, ADR-L3), and between each entry and the one before it the state delta (Elo,
form, roster, map pool and records, VRS, head-to-head, other engine inputs,
context) beside both probabilities at full precision, read for the same team.

Each step gets a class:
  healthy            state differs, probability differs
  identical_state    state_hash identical, probability identical
  model_changed      state_hash identical, model differs, probability differs
  FLAGS (written disposition required):
  outside_model      state differs only outside the engine input (context, VRS,
                     the five's ids, the state day), probability identical:
                     standing dispositions in ADR-L2, by part
  ignored_state      the engine input differs, probability identical: the model
                     ignored a change it reads, or a rounding / caching path
  nondeterministic   same engine input and model, probability differs
A flag with no standing disposition needs an entry in
data/ledger_dispositions.json ({flag id: {disposition, by, date}}); the report
counts those still missing.

audit() builds the whole document. What is kept (ADR-L4): summary() is the
committed data/ledger_audit.json (counts, classes, every flag with its
disposition); step_rows() are the comparisons, one row each, written to the
Postgres table ledger_audit_steps (rebuilt from the ledger every refresh).
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402,F401
import ledger_contract as LC  # noqa: E402

# ADR-L2: why a probability may stay put when only these parts of the state move
STANDING = {
    "context": "wall: context features are never a model input (ADR-001); the probability must not move",
    "vrs": "VRS is a reference signal only, never a model input (collectors/vrs.py)",
    "five": "squad changes enter the model only as stand-in / missing-IGL flags; tenure failed its held-out test",
    "state_day": "the state's day moved but nothing the engine reads changed",
}
FORM_KEYS = ("form30", "form5", "n30", "opp_rating30", "volatility")


def side(e, team):
    return "a" if e["match_ref"]["team_a"] == team else "b"


def p_for(e, team):
    return e["prob_a"] if side(e, team) == "a" else 1.0 - e["prob_a"]


def team_delta(e1, e2, team):
    """What moved for one team between two entries."""
    import backtest as bt
    s1, s2 = side(e1, team), side(e2, team)
    i1, i2 = e1["state_snapshot"]["engine_input"], e2["state_snapshot"]["engine_input"]
    t1, t2 = e1["state_snapshot"]["teams"][s1], e2["state_snapshot"]["teams"][s2]
    d = {}
    r1, r2 = i1.get(f"rating_{s1}"), i2.get(f"rating_{s2}")
    if r1 != r2 and r1 is not None and r2 is not None:
        d["elo"] = round((r2 - r1) * bt.ELO_PER_RATING, 2)
    form = {k: [i1.get(f"{k}_{s1}"), i2.get(f"{k}_{s2}")] for k in FORM_KEYS if i1.get(f"{k}_{s1}") != i2.get(f"{k}_{s2}")}
    if form:
        d["form"] = form
    f1, f2 = set(t1.get("five") or []), set(t2.get("five") or [])
    ro1, ro2 = i1.get(f"roster_{s1}") or {}, i2.get(f"roster_{s2}") or {}
    if f1 != f2 or ro1 != ro2:
        d["roster"] = {"out": sorted(f1 - f2), "in": sorted(f2 - f1)}
        if ro1 != ro2:
            d["roster"]["flags"] = [ro1, ro2]
    m1, m2 = i1.get(f"maps_raw_{s1}") or {}, i2.get(f"maps_raw_{s2}") or {}
    maps = {mp: [m1.get(mp), m2.get(mp)] for mp in sorted(set(m1) | set(m2)) if m1.get(mp) != m2.get(mp)}
    if maps:
        d["maps"] = maps
    if t1.get("vrs") != t2.get("vrs"):
        d["vrs"] = [t1.get("vrs"), t2.get("vrs")]
    other = sorted(k for k in ("maps", "permaban", "stakes", "veto_ev")
                   if i1.get(f"{k}_{s1}") != i2.get(f"{k}_{s2}"))
    if other:
        d["other_inputs"] = other
    return d


def compare(e1, e2, x, y):
    """The step from e1 to e2 for the pairing (x, y), x the team probabilities are read for."""
    same_side = side(e1, x) == side(e2, x)
    p1, p2 = p_for(e1, x), p_for(e2, x)
    # one orientation: compare the stored value itself (1 - p can merge two values below 0.5)
    prob_same = (e1["prob_a"] == e2["prob_a"]) if same_side else (p1 == p2)
    state_same = e1["state_hash"] == e2["state_hash"]
    input_same = e1["input_hash"] == e2["input_hash"]
    model_same = LC.model_key(e1["model_version"]) == LC.model_key(e2["model_version"])
    s1, s2 = e1["state_snapshot"], e2["state_snapshot"]
    delta = {x: team_delta(e1, e2, x), y: team_delta(e1, e2, y)}
    pair = {}
    if s1["engine_input"].get("h2h") != s2["engine_input"].get("h2h"):
        pair["h2h"] = True
    if s1["engine_input"].get("map_pool") != s2["engine_input"].get("map_pool"):
        pair["map_pool"] = [sorted(set(s1["engine_input"].get("map_pool") or []) - set(s2["engine_input"].get("map_pool") or [])),
                            sorted(set(s2["engine_input"].get("map_pool") or []) - set(s1["engine_input"].get("map_pool") or []))]
    if LC.canon(s1.get("context")) != LC.canon(s2.get("context")):
        pair["context"] = True
    if s1.get("state_day") != s2.get("state_day"):
        pair["state_day"] = [s1.get("state_day"), s2.get("state_day")]
    if not model_same:
        pair["model"] = [LC.model_key(e1["model_version"]), LC.model_key(e2["model_version"])]
    delta["pair"] = pair
    parts = []
    if state_same:
        cls = "identical_state" if prob_same else ("model_changed" if not model_same else "nondeterministic")
    elif not prob_same:
        cls = "healthy" if not input_same or not model_same else "nondeterministic"
    elif input_same and same_side:
        cls = "outside_model"
        parts = [p for p, moved in (("context", "context" in pair), ("state_day", "state_day" in pair),
                                    ("vrs", any("vrs" in delta[t] for t in (x, y))),
                                    ("five", any("roster" in delta[t] for t in (x, y)))) if moved]
    else:
        cls = "ignored_state"
    return {"class": cls, "parts": parts, "p": [p1, p2], "delta": delta}


def match_order(e):
    """Audit order: the match's day and scheduled start, then its publish time and
    line (a match's re-publishes). Start times compare as UTC; a match with none
    sorts first in its day. Reconstructed entries have no publish time."""
    import ledger_record as LR
    ref = e["match_ref"]
    start = LR.iso(LR.parse_ts(ref["start"])) if ref.get("start") else ""
    return (ref["day"] or "", start, e.get("published_at") or "", e["seq"])


def flag_id(pid1, pid2):
    return LC.sha256(f"{pid1}|{pid2}")[:12]


def audit(entries, dispositions=None):
    """The audit document for {prediction_id: entry}."""
    dispositions = dispositions or {}
    by_pair = {}
    for e in entries.values():
        if LC.is_shadow(e):   # another model on the same state differs by design (ADR-L6): not audited
            continue
        by_pair.setdefault(tuple(sorted((e["match_ref"]["team_a"], e["match_ref"]["team_b"]))), []).append(e)
    pairs, flags, classes = [], [], {}
    for (x, y), es in sorted(by_pair.items()):
        if len(es) < 2:
            continue
        es.sort(key=match_order)
        rows = [{"prediction_id": es[0]["prediction_id"], "match_key": es[0]["match_key"],
                 "published_at": es[0]["published_at"], "origin": LC.origin(es[0]), "status": es[0]["status"],
                 "p": p_for(es[0], x)}]
        for e1, e2 in zip(es, es[1:]):
            c = compare(e1, e2, x, y)
            classes[c["class"]] = classes.get(c["class"], 0) + 1
            row = {"prediction_id": e2["prediction_id"], "match_key": e2["match_key"],
                   "same_match": e1["match_key"] == e2["match_key"], "published_at": e2["published_at"],
                   "origin": LC.origin(e2),
                   "status": e2["status"], "p": c["p"][1], "class": c["class"], "delta": c["delta"]}
            if c["class"] in ("outside_model", "ignored_state", "nondeterministic"):
                fid = flag_id(e1["prediction_id"], e2["prediction_id"])
                standing = [STANDING[p] for p in c["parts"]] if c["class"] == "outside_model" else []
                written = dispositions.get(fid)
                flags.append({"id": fid, "class": c["class"], "pair": [x, y], "from": e1["prediction_id"],
                              "to": e2["prediction_id"], "p": c["p"], "parts": c["parts"],
                              "disposition": written or ({"standing": standing} if standing else None)})
                row["flag"] = fid
            rows.append(row)
        pairs.append({"pair": [x, y], "probability_for": x, "entries": rows})
    return {"schema": LC.SCHEMA_VERSION, "pairings": len(pairs),
            "comparisons": sum(len(p["entries"]) - 1 for p in pairs), "classes": classes,
            "flags": flags, "undispositioned": [f["id"] for f in flags if not f["disposition"]], "pairs": pairs}


def summary(doc):
    """The committed report: everything but the per-comparison detail."""
    out = {k: v for k, v in doc.items() if k != "pairs"}
    out["detail"] = "one row per comparison in the Postgres table ledger_audit_steps"
    return out


def step_rows(doc):
    """The comparisons as ledger_audit_steps rows (queries.AUDIT_STEP_COLS)."""
    rows = []
    for p in doc["pairs"]:
        x, y = p["pair"]
        for prev, r in zip(p["entries"], p["entries"][1:]):
            rows.append({"from_id": prev["prediction_id"], "to_id": r["prediction_id"], "pair_x": x, "pair_y": y,
                         "same_match": r["same_match"], "class": r["class"], "p_from": prev["p"], "p_to": r["p"],
                         "origin_to": r.get("origin"), "published_at_to": r.get("published_at"),
                         "flag_id": r.get("flag"), "delta": r["delta"]})
    return rows


def load_dispositions(path=LC.DISPOSITIONS_PATH):
    if not os.path.exists(path):
        return {}
    with open(path, encoding="utf-8") as f:
        return json.load(f)
