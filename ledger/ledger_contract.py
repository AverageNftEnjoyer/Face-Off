#!/usr/bin/env python3
"""
ledger_contract.py -- the frozen contract of the prediction ledger (Stage 1):
the entry schema, the state and model fingerprints, the scoring rules and the
metric definitions. Design and decisions: docs/architecture/prediction-ledger.md,
ADR-L1 (append-only), ADR-L2 (state hash, audit flags), ADR-L3 (the labelled
historical backfill, superseding ADR-L1's no-retroactivity rule) and ADR-L5
(the calibration layer: raw vs published probability).

Every other ledger module reads its constants and hashes from here, so a change
to what an entry means is a change to this file (and to SCHEMA_VERSION).

ENTRY (ledger_store.materialize gives one per prediction_id):
  prediction_id   uuid4
  match_key       stable identity of the match (match_key())
  match_ref       {source_id, event, event_slug, tier, stage, team_a, team_b,
                   best_of, day, start}  as published; source_id may be None
  origin          live (the daily refresh's recorder) | published (backfill: the
                  site's committed page in git history) | reconstructed (backfill:
                  the current model over point-in-time inputs); ADR-L3
  source          live {build, data_hash}; published {commit, file, generated_at,
                  data_hash}; reconstructed {model_version, input_hash}
  recorded_at     when the entry was appended (UTC)
  pit_caveats     known point-in-time weaknesses of the inputs (PIT_CAVEATS), [] if none
  published_at    when the call was published (live: the bundle's generated_at;
                  published: the commit's time), UTC; None for reconstructed
  model_version   {code, config, git}  (model_version())
  probability     the picked team's PUBLISHED win probability at full precision
  prob_a          team_a's published win probability at full precision (prob_a =
                  probability when team_a is the pick)
  raw_probability       (schema 3) team_a's engine probability before the map
  published_probability (schema 3) team_a's published probability (= prob_a):
                  the calibration version's map of raw_probability
  calibration_version   (schema 3) the map's version (model/calibration.py); 0 is
                  the identity. Entries before schema 3 carry none of the three:
                  raw = published, version 0 (raw_prob_a, calibration_version)
  map_calls       (schema 5, live champion entries) the model's publish-time
                  Map 1 / Map 2 probabilities for team_a, before any map-market
                  result is known; flat pre-veto by the held-out map evidence
  baseline_prob_a the Elo-only expectation for team_a, as published (pred "q"):
                  the pick-the-favourite baseline
  pick, scoreline the page's pick (team_a when prob_a >= 0.5) and its most likely
                  scoreline, written from team_a's side ("2-1" = team_a 2, team_b 1)
  gate_state      GATE_RESERVED until the data-sufficiency gate exists
  entry_kind      (schema 4, shadow entries only; ADR-L6) "shadow": a challenger's
                  call on the champion entry's own state, never published. A
                  shadow entry also carries variant {variant_id, config_hash} and
                  shadow_of (the champion entry's prediction_id); its model_version
                  config is "<variant_id>.<config hash>", published_at is None and
                  scoreline None. Entries without the field are the champion's
  state_snapshot  {state_day, engine_input, teams: {a, b: {team, vrs, five}}, context}
  state_hash      sha256 of the canonical state_snapshot
  input_hash      sha256 of the canonical engine_input (the part the model reads)
  outcome         {winner, score, source_id, date} or None until scored
  scored_at, log_loss, brier   written by the scorer only
  status          open | scored | superseded | void
"""
import hashlib
import json
import math
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402

SCHEMA_VERSION = 5            # latest live champion schema; 5 adds direct Map 1 / Map 2 calls
BACKFILL_SCHEMA = 3           # historical entries stay honest: no retroactive map calls
SHADOW_SCHEMA = 4             # 4: a shadow entry's entry_kind, variant, shadow_of (ADR-L6); champion
                              # shadows remain series-only
LEDGER = "postgres"           # the store: the prediction_ledger table (ADR-L4); ledger_store targets
CHECKPOINT_PATH = os.path.join(paths.DATA, "ledger_checkpoint.json")   # committed head of the table
LEGACY_JSONL = "data/prediction_ledger.jsonl"   # the file store before ADR-L4 (in git history; the import's source)
METRICS_PATH = os.path.join(paths.DATA, "ledger_metrics.json")
AUDIT_PATH = os.path.join(paths.DATA, "ledger_audit.json")
DISPOSITIONS_PATH = os.path.join(paths.DATA, "ledger_dispositions.json")

STATUSES = ("open", "scored", "superseded", "void")
# allowed status changes; scored, superseded and void are final
TRANSITIONS = {"open": ("scored", "superseded", "void")}
KINDS = ("entry", "status", "score")

# where an entry's probability comes from (ADR-L3); an entry without the field is live (schema 1)
ORIGINS = ("live", "published", "reconstructed")
BACKFILL_ORIGINS = ("published", "reconstructed")
BACKFILL_FLOOR = "2026-01-01"  # the backfill covers finished rated series from this day on (owner's floor)
# known point-in-time caveats of an entry's inputs (ADR-L3)
PIT_CAVEATS = {
    "matches_known_now": "reconstructed from data/matches.json as rebuilt today: results before the match day "
                         "as known now (late additions and corrections included), not as known that day",
    "roster_events_unverified": "the engine input carries stand-in / missing-IGL flags from "
                                "data/roster_events.json, an undated present-day scrape (evaluation/leakage_check.py)",
}

# reserved for the data-sufficiency gate (a separate program): recorded, never set here
GATE_RESERVED = {"gated": False, "reasons": []}

# the files whose source decides a probability given its engine input; their content
# hash is the code half of model_version (predictor.CONFIG lives in predictor.py)
MODEL_FILES = ("model/predictor.py", "model/veto.py")

RATED_TIERS = ("S", "A")       # the rated plane: data/matches.json's events
VOID_AFTER_DAYS = 7            # an unplayed match this long past its day is void (build_bundle's stale rule)
MAX_PUBLISH_AGE_H = 2          # a bundle older than this is not a live publish (no retroactive live entries)

# metrics (ledger_metrics): windows by the match's date, newest scored date as the anchor
WINDOWS = (("30d", 30), ("90d", 90), ("all", None))
CAL_LO, CAL_BUCKETS = 0.5, 10  # calibration: the pick's probability in 10 equal buckets over [0.5, 1]
LL_EPS = 1e-15                 # log loss clamp (a certain call that loses is finite)


def is_shadow(e):
    """A challenger's shadow entry (ADR-L6): never published, never the champion's."""
    return e.get("entry_kind") == "shadow"


def origin(e):
    """An entry's origin; schema-1 entries (no field) are live."""
    return e.get("origin", "live")


def raw_prob_a(e):
    """team_a's raw engine probability; before schema 3 the published one (identity)."""
    return e.get("raw_probability", e["prob_a"])


def calibration_version(e):
    """The calibration version an entry was published under; 0 (identity) before schema 3."""
    return e.get("calibration_version", 0)


def pit_caveats(engine_input, entry_origin):
    """The caveats an entry carries (ADR-L3). Only a reconstruction has any: a live
    or published call's inputs are, by construction, what the site knew then."""
    if entry_origin != "reconstructed":
        return []
    out = ["matches_known_now"]
    if engine_input.get("roster_a") or engine_input.get("roster_b"):
        out.append("roster_events_unverified")
    return out


def canon(obj):
    """The one serialisation every hash and every ledger line uses."""
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def sha256(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def state_hash(snapshot):
    return sha256(canon(snapshot))


def input_hash(engine_input):
    return sha256(canon(engine_input))


def match_key(event_slug, team_a, team_b, stage, ordinal):
    """Identity of one match across refreshes. The page's match id is positional
    (collectors/events.py numbers matches by schedule order) and the source id carries
    the HLTV id, which can be filled in later, so neither is stable before the
    match. Teams are order-free; `ordinal` separates two meetings of the same pair
    in the same stage (a GSL group's opening match and decider)."""
    a, b = sorted([team_a, team_b])
    return sha256("|".join([event_slug, a, b, stage or "", str(ordinal)]))[:16]


def bundle_match_keys(events):
    """[(match_key, event, match)] for every event match with both teams known,
    the ordinal counting meetings of a pair within a stage in schedule order."""
    out = []
    for e in events:
        seen = {}
        named = [m for m in e["matches"] if m.get("t1") and m.get("t2")]
        for m in sorted(named, key=lambda m: (m.get("day") or "9999", m.get("when") or "", m["id"])):
            k = (frozenset((m["t1"], m["t2"])), m.get("stage") or "")
            seen[k] = seen.get(k, 0) + 1
            out.append((match_key(e["slug"], m["t1"], m["t2"], m.get("stage"), seen[k]), e, m))
    return out


def _git_head():
    try:
        r = subprocess.run(["git", "rev-parse", "HEAD"], cwd=paths.ROOT, capture_output=True, text=True, timeout=10)
        return (r.stdout.strip() or None) if r.returncode == 0 else None
    except (OSError, subprocess.SubprocessError):
        return None


def model_version():
    """{code, config, git}: code = sha256 of MODEL_FILES (line endings normalised),
    config = sha256 of predictor.CONFIG, git = HEAD when known (informational:
    every data commit moves HEAD, so it is not part of model_key)."""
    import predictor
    h = hashlib.sha256()
    for rel in MODEL_FILES:
        with open(os.path.join(paths.ROOT, rel), "rb") as f:
            h.update(f.read().replace(b"\r\n", b"\n"))
    return {"code": h.hexdigest()[:16], "config": sha256(canon(predictor.CONFIG))[:16], "git": _git_head()}


def model_key(mv):
    """The part of a model_version that decides a probability: idempotency and the
    recompute check key on it."""
    return f"{mv['code']}-{mv['config']}"


def engine_prob_a(result, best_of):
    """Team A's win probability for the match's format from a predict_match result."""
    return {1: result["p_a_bo1_exact"], 3: result["p_a_exact"], 5: result["p_a_bo5_exact"]}[best_of or 3]


def map_calls(result, best_of, method="flat_pre_veto"):
    """The direct pre-match map-slot calls exposed by one prediction result.

    Held-out evidence says the flat pre-veto map chance beats a guessed veto
    slot (the veto names the real Map 1 too rarely), so both BO3/BO5 slots use
    the engine's full-precision BO1 chance. This is captured from the result at
    publish time, not reconstructed later from the calibrated ledger series
    call. Map calibration is not in force. A BO1 has only Map 1. `method` is
    recorded in every call and selects this frozen computation, so a later
    method can be added without changing how old entries verify.
    """
    if method != "flat_pre_veto":
        raise ValueError(f"unknown map-call method {method!r}")
    bo = best_of or 3
    n = 1 if bo == 1 else 2
    return {f"map{i}": {"prob_a": result["p_a_bo1_exact"],
                        "method": method, "calibration_version": 0}
            for i in range(1, n + 1)}


def log_loss(p, won):
    """Log loss of one call: p the picked team's probability, won whether it won."""
    q = p if won else 1.0 - p
    return -math.log(min(1.0, max(LL_EPS, q)))


def brier(p, won):
    """Brier score of one call (one term: (p - outcome)^2)."""
    return (p - (1.0 if won else 0.0)) ** 2
