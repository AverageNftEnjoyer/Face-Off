#!/usr/bin/env python3
"""
ledger_record.py -- S1-C2, the prediction recorder: turns one published build
into ledger entries (docs/architecture/prediction-ledger.md).

Input: the bundle (viewer/data-bundle.json) and its sidecar
viewer/ledger-inputs.json, written by the same build: for every unplayed event
match with a call, the exact engine input behind it and the day of its state
(viewer/build_viewer.py, PUBLISHED_INPUTS).

For each match that is rated (S/A event), unplayed and not yet started at
publish time, the recorder
  1. builds the state snapshot: the engine input, each team's VRS standing
     (model/vrs_ref.py, published before the state day) and active five, and
     the context features as read through the Context API (coverage, roster
     together, profile) as of the state day;
  2. recomputes the raw probability from that engine input under the current
     model, maps it with the calibration version the build published under
     (ledger-inputs.json's calibration_version, model/calibration.py, ADR-L5)
     and checks it against the published value (rounded as the page rounds
     it), so the ledger holds what was published and the snapshot really
     produced it; a mismatch is an error and nothing is recorded for the match;
  3. writes a new entry (raw_probability, published_probability,
     calibration_version and direct Map 1 / Map 2 calls stamped) unless the
     match's open entry already has
     the same state_hash, model_key and calibration version (idempotent
     re-runs); a changed state, model or map supersedes the open entry, which
     stays in the ledger.

Live only (ADR-L1; the historical record is ledger_backfill's, ADR-L3): a
bundle built more than MAX_PUBLISH_AGE_H ago, dated before its own data, from
the future, or older than the newest live entry is not a live publish and
records nothing. Finished or started matches are never entered. Entries are
stamped origin "live"; backfilled entries never move the publish-time guard.

The context features are display data read for the record: they never reach
the probability (the engine input holds everything predict_match reads).
"""
import json
import os
import sys
import uuid
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402,F401
import ledger_contract as LC  # noqa: E402
import ledger_store as LS  # noqa: E402

INPUTS_NAME = "ledger-inputs.json"
CONTEXT_WINDOW = 90


def parse_ts(s):
    """ISO timestamp (Z or offset) -> aware UTC datetime."""
    d = datetime.fromisoformat(s.replace("Z", "+00:00"))
    return (d if d.tzinfo else d.replace(tzinfo=timezone.utc)).astimezone(timezone.utc)


def iso(d):
    return d.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def started(m, at):
    """Has the match started by `at`? A match with no start time counts as
    started from the start of its day (UTC)."""
    if m.get("when"):
        return parse_ts(m["when"]) <= at
    return m["day"] <= at.date().isoformat()


def publish_problem(bundle, inputs, lines, now):
    """Why this build is not a live publish (None when it is)."""
    if inputs.get("generated_at") != bundle.get("generated_at") or inputs.get("data_hash") != bundle.get("data_hash"):
        return "the inputs file is from another build than the bundle"
    at = parse_ts(bundle["generated_at"])
    if at > now + timedelta(minutes=5):
        return f"the bundle is dated in the future ({bundle['generated_at']})"
    if now - at > timedelta(hours=LC.MAX_PUBLISH_AGE_H):
        return f"the bundle was built {bundle['generated_at']}, more than {LC.MAX_PUBLISH_AGE_H} h ago: not a live publish"
    if at.date().isoformat() < bundle["data_through"]:
        return f"the bundle is dated {bundle['generated_at']}, before its own data ({bundle['data_through']}): a replay"
    # like with like: live publish times only (a backfilled entry's published_at is a past commit or None)
    last = max((r["published_at"] for r in lines if r["kind"] == "entry" and LC.origin(r) == "live"
                and not LC.is_shadow(r)), default=None)   # a shadow entry is never published (ADR-L6)
    if last and parse_ts(last) > at:
        return f"the bundle ({bundle['generated_at']}) is older than the newest entry ({last}; live entries only)"
    return None


def team_state(team, day, api):
    """The per-team part of the snapshot that the engine input does not hold."""
    import vrs_ref
    snap = vrs_ref.snapshot_for(day)
    v = vrs_ref.table(snap).get(team) if snap else None
    ctx = None
    if api is not None:
        ctx = {"coverage_90": api.coverage(team, CONTEXT_WINDOW, day),
               "roster_together": api.roster_together(team, day),
               "profile": api.team_context_profile(team, day)}
    return ({"team": team, "vrs": {"rank": v[0], "points": v[1], "as_of": snap["as_of"]} if v else None,
             "five": (ctx or {}).get("roster_together", {}).get("five")}, ctx)


def snapshot(inp, day, api):
    a, ca = team_state(inp["team_a"], day, api)
    b, cb = team_state(inp["team_b"], day, api)
    return {"state_day": day, "engine_input": inp, "teams": {"a": a, "b": b},
            "context": {"a": ca, "b": cb} if api is not None else {"unavailable": "ledger context consumer off"}}


def published(pred, bo):
    """(published team_a probability, decimals the page keeps, scoreline) for a format."""
    import pgsync
    pick = pgsync.pick_fields(pred, bo)
    return pick["predicted_prob"], (9 if (bo or 3) == 3 else 6), pick["predicted_scoreline"]


def context_api():
    """The Context API when the ledger's consumer flag is on, else None."""
    import context_contract as CC
    if not CC.enabled("ledger"):
        return None
    import context_api as CA
    return CA.load()


def record(bundle, inputs, lines, now=None, api="load", index=None, mv=None, new_id=None, cal_path=None):
    """-> (records to append, report). `api` "load" reads the Context API (when
    its flag is on); `index` is series_ids.series_index() (built when None);
    `cal_path` the calibration artifact (default data/calibration.json)."""
    import calibration as CAL
    import series_ids
    import predictor
    now = now or datetime.now(timezone.utc)
    rep = {"published_at": bundle.get("generated_at"), "recorded": [], "superseded": 0, "unchanged": 0,
           "skipped": {}, "errors": [], "refused": None}
    why = publish_problem(bundle, inputs, lines, now)
    if why:
        rep["refused"] = why
        return [], rep
    at = parse_ts(bundle["generated_at"])
    cal_n = inputs.get("calibration_version", 0)
    try:
        cal = CAL.get(cal_n, CAL.load(cal_path or CAL.PATH) if cal_n else None)
    except (OSError, ValueError, KeyError) as x:
        rep["errors"].append(f"the build's calibration version {cal_n} cannot be read ({x}): nothing recorded")
        return [], rep
    mv = mv or LC.model_version()
    mkey = LC.model_key(mv)
    if api == "load":
        api = context_api()
    if index is None:
        index = series_ids.series_index()
    new_id = new_id or (lambda: str(uuid.uuid4()))
    force = LS.in_force(LS.materialize(lines))
    out = []

    def skip(reason):
        rep["skipped"][reason] = rep["skipped"].get(reason, 0) + 1

    for key, e, m in LC.bundle_match_keys(bundle["data"]["events"]):
        if m.get("finished") or "pred" not in m or not m.get("day"):
            continue
        if e.get("tl") not in LC.RATED_TIERS:
            skip("not a rated event")
            continue
        if started(m, at):
            skip("started before publish")
            continue
        got = inputs["inputs"].get(m["id"])
        name = f"{e['name']}: {m['t1']} vs {m['t2']} ({m['day']})"
        if not got:
            rep["errors"].append(f"{name}: no engine input in {INPUTS_NAME}")
            continue
        bo = m.get("bo") or 3
        inp = got["input"]
        result = predictor.predict_match(json.loads(json.dumps(inp)))
        raw_a = LC.engine_prob_a(result, bo)
        map_calls = LC.map_calls(result, bo)
        prob_a = CAL.apply(cal, raw_a)
        pub, places, scoreline = published(m["pred"], bo)
        if abs(round(prob_a, places) - pub) > 10 ** -(places + 2):
            rep["errors"].append(f"{name}: published {pub} but its engine input gives {prob_a!r} "
                                 f"(raw {raw_a!r}, calibration version {cal_n})")
            continue
        snap = snapshot(inp, got["day"], api)
        sh = LC.state_hash(snap)
        old = force.get(key)
        if (old and old.get("schema", 1) == LC.SCHEMA_VERSION
                and old["state_hash"] == sh and LC.model_key(old["model_version"]) == mkey
                and LC.calibration_version(old) == cal_n and old.get("map_calls") == map_calls):
            rep["unchanged"] += 1
            continue
        sid, _ = series_ids.resolve_id(index, e["name"], m["day"], m["t1"], m["t2"])
        pick = m["t1"] if pub >= 0.5 else m["t2"]
        pid = new_id()
        out.append({
            "kind": "entry", "schema": LC.SCHEMA_VERSION, "prediction_id": pid, "match_key": key,
            "origin": "live", "source": {"build": bundle["generated_at"], "data_hash": bundle.get("data_hash")},
            "recorded_at": iso(now), "pit_caveats": LC.pit_caveats(inp, "live"),
            "match_ref": {"source_id": sid, "event": e["name"], "event_slug": e["slug"], "tier": e.get("tl"),
                          "stage": m.get("stage"), "team_a": m["t1"], "team_b": m["t2"], "best_of": bo,
                          "day": m["day"], "start": m.get("when")},
            "published_at": iso(at), "model_version": mv,
            "probability": prob_a if pick == m["t1"] else 1.0 - prob_a, "prob_a": prob_a,
            "raw_probability": raw_a, "published_probability": prob_a, "calibration_version": cal_n,
            "map_calls": map_calls,
            "baseline_prob_a": m["pred"].get("q"), "pick": pick, "scoreline": scoreline,
            "gate_state": dict(LC.GATE_RESERVED), "state_snapshot": snap, "state_hash": sh,
            "input_hash": LC.input_hash(inp),
        })
        if old:
            out.append({"kind": "status", "prediction_id": old["prediction_id"], "status": "superseded",
                        "at": iso(at), "reason": "re-published: state, model, calibration or entry contract changed",
                        "by": pid})
            rep["superseded"] += 1
        rep["recorded"].append(name)
    return out, rep


def load_inputs(bundle_path):
    with open(os.path.join(os.path.dirname(os.path.abspath(bundle_path)), INPUTS_NAME), encoding="utf-8") as f:
        return json.load(f)
