#!/usr/bin/env python3
"""
ledger_cc.py -- Stage 3, the champion / challenger pipeline (ADR-L6,
docs/architecture/adr-l6-champion-challenger.md): how a config change earns
production on forward, live, paired evidence, or doesn't.

  commission      the first run with no registry and no shadow entry admits the
                  null challenger (and writes champion version 0) on its own
  admit    S3-C1  a registry act: a named delta over the champion's config
                  (model/champion.py) enters data/cc_registry.json, active when
                  no challenger is, else queued. The first admission also writes
                  the registry's production record and data/cc_champion.json
                  (version 0). A config hash ever rejected or demoted is refused.
  shadow   S3-C2  daily refresh, after the recorder: for every champion entry
                  this build recorded (source.build = the bundle's generated_at)
                  whose match has not started, the active variant's raw
                  probability from that entry's own state snapshot under the
                  variant's config, mapped by the entry's calibration version, as
                  a shadow entry (LC.SHADOW_SCHEMA; same state_hash). Idempotent
                  on (match_key, state_hash, model_key); a changed state
                  supersedes the variant's own open shadow entry, never a
                  champion entry.
  control  S3-C4  daily refresh, after the scorer and the calibration refit:
                  evaluates the active variant by the rules below and acts only
                  on a decision (promote / reject / auto-demote), appending a
                  record to data/cc_decisions.json; then activates the oldest
                  queued variant when the slot is free; then rewrites the ledger
                  reports, whose metrics carry section() (S3-C3).

Pre-registered in the Stage 3 directive before any live paired data existed
(ADR-L6); none is tuned on results:
  reduction  one entry per model per match: the latest non-superseded entry
             recorded before the match's scheduled start (its day's 00:00 UTC
             without one); live origin only (backfill never enters)
  paired     matches where the champion (entries under the config in force) and
             the variant both have a reduced, scored entry; values are the stored
             calibrated probabilities (raw against raw reported as sensitivity)
  promote    eligible at n >= 60 and >= 14 days since activation; then PROMOTE iff
             mean paired dLL (challenger - champion) <= -0.005, the 95% CI (mean
             +- 1.96 SE, sample sd) entirely below 0, and mean dBrier <= 0; any
             failure REJECTS (the variant retires, its config hash is banned)
  demote     the displaced champion shadows as the incumbent; on matches scored
             since the promotion: n >= 50, mean dLL (champion - incumbent) >=
             +0.005 and the CI entirely above 0 flips the champion back; the
             demoted config is retired and banned. No minimum time. At
             INCUMBENT_MAX_N (120) such matches without a demotion the incumbent
             stands down (retired, not banned) and the slot frees
  null       a variant with an empty delta must match the champion to float
             precision; any paired difference beyond NULL_TOL is a pipeline
             defect: reported, never decided on; its rejection bans nothing
             (its config is the champion's)

CONFIG["champion_challenger_enabled"] off: no shadow entries, no evaluations,
no decisions; the champion and every published probability are untouched
either way. A missing or broken registry or pointer: no active challenger, no
decision, the production default as champion, and a loud line. Failures exit 1
(red in the log); the workflow never lets them block the data or the publish.

USAGE (repo root):
  python ledger/ledger_cc.py admit --id ID --description TEXT [--delta JSON]
  python ledger/ledger_cc.py shadow [--bundle PATH] [--ledger postgres|PATH]
  python ledger/ledger_cc.py control [--ledger postgres|PATH]
"""
import argparse
import copy
import json
import math
import os
import re
import sys
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402
import champion as CH  # noqa: E402
import ledger_contract as LC  # noqa: E402
import ledger_store as LS  # noqa: E402
from ledger_record import iso, parse_ts  # noqa: E402

CONFIG = {"champion_challenger_enabled": True}   # the flag (ADR-L6): off = no shadows, no evaluations

DECISIONS_PATH = os.path.join(paths.DATA, "cc_decisions.json")

# pre-registered (ADR-L6): frozen before any live paired data existed
PROMOTE_MIN_N = 60
PROMOTE_MIN_DAYS = 14
PROMOTE_MARGIN = -0.005
DEMOTE_MIN_N = 50
DEMOTE_MARGIN = 0.005
Z = 1.96
NULL_TOL = 1e-12          # the null variant's paired differences beyond this are a pipeline defect
# owner, 2026-10-22, before any paired data: the incumbent stands down (retired, not banned) once
# it has twice the promotion sample since the promotion without the demotion rule firing
INCUMBENT_MAX_N = 2 * PROMOTE_MIN_N
NULL_ID = "null"

STATUSES = ("queued", "active", "promoted", "rejected", "retired")
ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,39}$")


# ---------------------------------------------------------------- registry acts

def _hist(v, at, why):
    v.setdefault("history", []).append({"at": at, "status": v["status"], "role": v.get("role"), "why": why})


def _record(vid, description, delta, cfg, status, role, at):
    v = {"variant_id": vid, "description": description, "delta": copy.deepcopy(delta), "config": cfg,
         "config_hash": CH.config_hash(cfg), "status": status, "role": role, "admitted_at": at,
         "activated_at": at if status == "active" else None, "decided_at": None, "decision": None}
    _hist(v, at, "admitted")
    return v


def commissioned(reg, pointer, now):
    """The registry and pointer, created when absent: the production record
    (champion version 0, the repo's default config) and pointer version 0."""
    at = iso(now)
    if reg is None:
        prod = CH.production()
        v = _record(CH.PRODUCTION, "the repo's production default config (champion version 0)", {},
                    prod["config"], "promoted", "champion", at)
        reg = {"schema": 1, "variants": [v], "banned": []}
    if pointer is None:
        prod = CH.production()
        pointer = {"schema": 1, "in_force": 0, "rollback": CH.ROLLBACK,
                   "versions": [{"version": 0, "variant_id": CH.PRODUCTION, "config_hash": prod["config_hash"],
                                 "at": at, "decision": None}]}
    return reg, pointer


def active(reg):
    return next((v for v in (reg or {}).get("variants", []) if v["status"] == "active"), None)


def refresh_null(reg, champ, now, log=print):
    """-> (registry, the active variant or None). The null control must equal the champion
    in force; it carries the champion's config at its admission. When the champion's
    config has since changed in code (predictor.CONFIG edited, champion version 0 moves
    with it; not a promotion), the old null differs from the champion by construction and
    every paired match would read as a pipeline defect. That null is retired (no
    decision, nothing banned: it tested no hypothesis) and a fresh null is admitted on
    the champion in force; its paired count starts at 0, like any new variant."""
    v = active(reg)
    if v is None or v["delta"] or v.get("role") != "challenger" or v["config_hash"] == champ["config_hash"]:
        return reg, v
    reg = copy.deepcopy(reg)
    v = active(reg)
    at = iso(now)
    v.update(status="retired", role=None, decided_at=at)
    _hist(v, at, f"retired: the champion's config changed in code ({v['config_hash'][:12]} -> "
                 f"{champ['config_hash'][:12]}); a fresh null control replaces it")
    base, vid, i = f"{NULL_ID}-{champ['config_hash'][:8]}", None, 1
    while vid is None or CH.variant(reg, vid):
        vid, i = (base if i == 1 else f"{base}-{i}"), i + 1
    nv = _record(vid, "null control (empty delta) on the champion in force, after a config change in code", {},
                 copy.deepcopy(champ["config"]), "active", "challenger", at)
    reg["variants"].append(nv)
    log(f"::notice::champion/challenger: the champion's config changed in code; null control {v['variant_id']} "
        f"retired, {vid} admitted ({nv['config_hash'][:12]}), paired count from 0")
    return reg, nv


def admit(reg, pointer, vid, description, delta, now):
    """-> (registry, pointer, the new record). Raises ValueError when the
    admission is refused (an illegal delta, a banned config, a used id)."""
    reg, pointer = commissioned(copy.deepcopy(reg), copy.deepcopy(pointer), now)
    if not ID_RE.match(vid or ""):
        raise ValueError(f"variant id {vid!r}: lowercase letters, digits and dashes, up to 40")
    if CH.variant(reg, vid):
        raise ValueError(f"variant id {vid!r} is already in the registry")
    champ = CH.resolve(pointer, reg)
    bad = CH.delta_problems(delta, champ["config"])
    if bad:
        raise ValueError("not a legal variant: " + "; ".join(bad))
    cfg = CH.effective(delta, champ["config"])
    if CH.config_hash(cfg) in reg["banned"]:
        raise ValueError(f"config {CH.config_hash(cfg)[:12]} was rejected or demoted before: never re-admitted unchanged")
    slot_free = active(reg) is None
    v = _record(vid, description, delta, cfg, "active" if slot_free else "queued",
                "challenger" if slot_free else None, iso(now))
    reg["variants"].append(v)
    return reg, pointer, v


# ---------------------------------------------------------------- shadow runner

def _start(ref):
    return parse_ts(ref["start"]) if ref.get("start") else parse_ts(ref["day"] + "T00:00:00Z")


def shadow_model_version(v, mv):
    """A shadow entry's model_version: the code's, with config "<variant_id>.<hash16>"
    (so its model_key is the variant id + config hash, never the champion's)."""
    return {"code": mv["code"], "config": f"{v['variant_id']}.{v['config_hash'][:16]}", "git": mv["git"],
            "variant": v["variant_id"]}


def open_shadows(entries, vid):
    """{match_key: the variant's open shadow entry}."""
    return {e["match_key"]: e for e in entries.values()
            if LC.is_shadow(e) and e["variant"]["variant_id"] == vid and e["status"] == "open"}


def shadow(bundle, lines, reg, now=None, new_id=None, mv=None, cal_path=None):
    """-> (records to append, report): the active variant's shadow entries for
    the champion entries this build recorded."""
    import uuid
    import calibration as CAL
    import predictor
    now = now or datetime.now(timezone.utc)
    rep = {"variant": None, "recorded": [], "superseded": 0, "unchanged": 0, "skipped": {}, "errors": []}
    if not CONFIG["champion_challenger_enabled"]:
        rep["off"] = True
        return [], rep
    v = active(reg)
    if v is None:
        return [], rep
    rep["variant"] = v["variant_id"]
    new_id = new_id or (lambda: str(uuid.uuid4()))
    entries = LS.materialize(lines)
    smv = shadow_model_version(v, mv or LC.model_version())
    skey = LC.model_key(smv)
    mine = open_shadows(entries, v["variant_id"])
    build = bundle.get("generated_at")
    champs = sorted((e for e in LS.in_force(entries).values()
                     if LC.origin(e) == "live" and (e.get("source") or {}).get("build") == build),
                    key=lambda e: e["seq"])
    cache = {}
    out = []
    for e in champs:
        ref = e["match_ref"]
        name = f"{ref['event']}: {ref['team_a']} vs {ref['team_b']} ({ref['day']})"
        if _start(ref) <= now:
            rep["skipped"]["started"] = rep["skipped"].get("started", 0) + 1
            continue
        cal_n = LC.calibration_version(e)
        try:
            if cal_n not in cache:
                cache[cal_n] = CAL.get(cal_n, CAL.load(cal_path or CAL.PATH) if cal_n else None)
        except (OSError, ValueError, KeyError) as x:
            rep["errors"].append(f"{name}: calibration version {cal_n} cannot be read ({x})")
            continue
        old = mine.get(e["match_key"])
        if (old and old["state_hash"] == e["state_hash"] and LC.model_key(old["model_version"]) == skey
                and LC.calibration_version(old) == cal_n):
            rep["unchanged"] += 1
            continue
        with CH.using(v["config"]):
            raw_a = LC.engine_prob_a(predictor.predict_match(json.loads(json.dumps(e["state_snapshot"]["engine_input"]))),
                                     ref["best_of"])
        prob_a = CAL.apply(cache[cal_n], raw_a)
        pick = ref["team_a"] if prob_a >= 0.5 else ref["team_b"]
        pid = new_id()
        out.append({
            "kind": "entry", "schema": LC.SHADOW_SCHEMA, "prediction_id": pid, "match_key": e["match_key"],
            "entry_kind": "shadow", "variant": {"variant_id": v["variant_id"], "config_hash": v["config_hash"]},
            "shadow_of": e["prediction_id"],
            "origin": "live", "source": copy.deepcopy(e["source"]), "recorded_at": iso(now), "pit_caveats": [],
            "match_ref": copy.deepcopy(ref), "published_at": None, "model_version": smv,
            "probability": prob_a if pick == ref["team_a"] else 1.0 - prob_a, "prob_a": prob_a,
            "raw_probability": raw_a, "published_probability": prob_a, "calibration_version": cal_n,
            "baseline_prob_a": e["baseline_prob_a"], "pick": pick, "scoreline": None,
            "gate_state": dict(LC.GATE_RESERVED), "state_snapshot": copy.deepcopy(e["state_snapshot"]),
            "state_hash": e["state_hash"], "input_hash": e["input_hash"],
        })
        if old:
            out.append({"kind": "status", "prediction_id": old["prediction_id"], "status": "superseded",
                        "at": iso(now), "reason": "shadow re-run: state, model or calibration changed", "by": pid})
            rep["superseded"] += 1
        rep["recorded"].append(name)
    return out, rep


# ---------------------------------------------------------------- paired comparison

def reduced(entries, vid=None):
    """{match_key: entry}: one live entry per match for the champion (vid None)
    or one variant's shadow, the latest non-superseded recorded before the start."""
    best = {}
    for e in entries.values():
        if LC.origin(e) != "live" or e["status"] == "superseded":
            continue
        if (e["variant"]["variant_id"] if LC.is_shadow(e) else None) != vid:
            continue
        if parse_ts(e["recorded_at"]) >= _start(e["match_ref"]):
            continue
        k = (parse_ts(e["recorded_at"]), e["seq"])
        if e["match_key"] not in best or k > best[e["match_key"]][0]:
            best[e["match_key"]] = (k, e)
    return {mk: e for mk, (_, e) in best.items()}


def paired(entries, vid, champion_hash, since=None):
    """[(champion entry, shadow entry)] by match: both reduced and scored, the
    champion's under the config `champion_hash` (full hash) names; `since`
    (ISO) keeps matches scored after it."""
    ch, sh = reduced(entries), reduced(entries, vid)
    out = []
    for k in sorted(set(ch) & set(sh)):
        c, s = ch[k], sh[k]
        if c["status"] != "scored" or s["status"] != "scored":
            continue
        if c["model_version"]["config"] != champion_hash[:16]:
            continue
        if since and parse_ts(c["scored_at"]) <= parse_ts(since):
            continue
        out.append((c, s))
    return out


def _a_won(e):
    return e["outcome"]["winner"] == e["match_ref"]["team_a"]


def stats(xs):
    """{n, mean, sd, se, ci}: the paired mean and its 95% interval (sample sd)."""
    n = len(xs)
    if not n:
        return {"n": 0, "mean": None, "sd": None, "se": None, "ci": None}
    mean = sum(xs) / n
    if n < 2:
        return {"n": n, "mean": mean, "sd": None, "se": None, "ci": None}
    sd = math.sqrt(sum((x - mean) ** 2 for x in xs) / (n - 1))
    se = sd / math.sqrt(n)
    return {"n": n, "mean": mean, "sd": sd, "se": se, "ci": [mean - Z * se, mean + Z * se]}


def evaluate(entries, v, champ, now):
    """The rule evaluation for one active variant -> {paired, eligibility,
    conditions, decision (promote | reject | demote | None), defect}."""
    incumbent = v.get("role") == "incumbent-shadow"
    pairs = paired(entries, v["variant_id"], champ["config_hash"], since=v["activated_at"] if incumbent else None)
    sign = -1.0 if incumbent else 1.0     # challenger - champion; champion - incumbent
    d_ll = [sign * (LC.log_loss(s["prob_a"], _a_won(s)) - LC.log_loss(c["prob_a"], _a_won(c))) for c, s in pairs]
    d_br = [sign * (LC.brier(s["prob_a"], _a_won(s)) - LC.brier(c["prob_a"], _a_won(c))) for c, s in pairs]
    d_raw = [sign * (LC.log_loss(LC.raw_prob_a(s), _a_won(s)) - LC.log_loss(LC.raw_prob_a(c), _a_won(c)))
             for c, s in pairs]
    st = stats(d_ll)
    days = (now - parse_ts(v["activated_at"])).total_seconds() / 86400.0
    out = {"role": v.get("role"), "paired_n": st["n"], "mean_delta_log_loss": st["mean"], "sd": st["sd"],
           "ci_95": st["ci"], "delta_brier": (sum(d_br) / len(d_br)) if d_br else None,
           "sensitivity_raw": dict(stats(d_raw), rule="the same pairs, raw probability against raw"),
           "days_in_shadow": round(days, 3), "matches": [c["match_key"] for c, _ in pairs],
           "defect": None, "decision": None}
    if not v["delta"] and not incumbent and pairs:
        worst = max(abs(x) for x in d_ll + d_raw + d_br)
        if worst > NULL_TOL:
            out["defect"] = (f"PIPELINE DEFECT: the null variant differs from the champion by {worst!r} "
                             f"(tolerance {NULL_TOL}) on its paired matches; not signal, no decision")
    ci = st["ci"]
    if incumbent:
        out["sign"] = "champion - incumbent"
        out["eligibility"] = {"n": st["n"], "min_n": DEMOTE_MIN_N, "eligible": st["n"] >= DEMOTE_MIN_N}
        out["conditions"] = {"margin": st["mean"] is not None and st["mean"] >= DEMOTE_MARGIN,
                             "ci_above_0": ci is not None and ci[0] > 0}
        if out["eligibility"]["eligible"] and all(out["conditions"].values()):
            out["decision"] = "demote"
        elif st["n"] >= INCUMBENT_MAX_N:
            out["decision"] = "stand_down"
        return out
    out["sign"] = "challenger - champion"
    out["eligibility"] = {"n": st["n"], "min_n": PROMOTE_MIN_N, "days": round(days, 3), "min_days": PROMOTE_MIN_DAYS,
                          "eligible": st["n"] >= PROMOTE_MIN_N and days >= PROMOTE_MIN_DAYS}
    out["conditions"] = {"margin": st["mean"] is not None and st["mean"] <= PROMOTE_MARGIN,
                         "ci_below_0": ci is not None and ci[1] < 0,
                         "brier_not_worse": out["delta_brier"] is not None and out["delta_brier"] <= 0}
    if out["eligibility"]["eligible"] and not out["defect"]:
        out["decision"] = "promote" if all(out["conditions"].values()) else "reject"
    return out


# ---------------------------------------------------------------- controller

def _ref(champ):
    return {"version": champ["version"], "variant_id": champ["variant_id"], "config_hash": champ["config_hash"]}


def _decision(decisions, kind, v, old, new, ev, now):
    d = {"decision_id": f"d{len(decisions['decisions']) + 1:04d}", "kind": kind, "at": iso(now),
         "variant": {"variant_id": v["variant_id"], "config_hash": v["config_hash"]},
         "old_champion": old, "new_champion": new, "paired_n": ev["paired_n"],
         "mean_delta_log_loss": ev["mean_delta_log_loss"], "ci_95": ev["ci_95"], "delta_brier": ev["delta_brier"],
         "sign": ev["sign"], "eligibility": ev["eligibility"], "conditions": ev["conditions"],
         "sensitivity_raw": ev["sensitivity_raw"], "matches": ev["matches"], "rollback": CH.ROLLBACK}
    decisions["decisions"].append(d)
    return d


def _flip(pointer, variant_id, config_hash, decision_id, now):
    n = max(x["version"] for x in pointer["versions"]) + 1
    pointer["versions"].append({"version": n, "variant_id": variant_id, "config_hash": config_hash,
                                "at": iso(now), "decision": decision_id})
    pointer["in_force"] = n
    return n


def _displaced(reg, champ, now):
    """The registry record of the champion in force (created when the registry
    has none with its config: the production default after a code change)."""
    v = CH.variant(reg, champ["variant_id"])
    if v is not None and v["config_hash"] == champ["config_hash"]:
        return v
    v = _record(f"{champ['variant_id']}-{champ['config_hash'][:8]}", "the champion in force at a promotion", {},
                champ["config"], "promoted", "champion", iso(now))
    reg["variants"].append(v)
    return v


def control(entries, reg, pointer, decisions, now, log=print):
    """-> (registry, pointer, decisions, [decision records made], evaluation or None).
    Acts only on a decision; activates the next queued variant when the slot is free."""
    reg, pointer = copy.deepcopy(reg), copy.deepcopy(pointer)
    decisions = copy.deepcopy(decisions) or {"schema": 1, "decisions": []}
    if not CONFIG["champion_challenger_enabled"]:
        return reg, pointer, decisions, [], None
    made, ev = [], None
    champ = CH.resolve(pointer, reg)
    reg, v = refresh_null(reg, champ, now, log)
    at = iso(now)
    if v is not None:
        ev = evaluate(entries, v, champ, now)
        if ev["defect"]:
            log(f"::error::champion/challenger: {v['variant_id']}: {ev['defect']}")
        kind = ev["decision"]
        if kind == "promote":
            old = _ref(champ)
            inc = _displaced(reg, champ, now)
            did = f"d{len(decisions['decisions']) + 1:04d}"
            n = _flip(pointer, v["variant_id"], v["config_hash"], did, now)
            made.append(_decision(decisions, "promote", v, old, {"version": n, "variant_id": v["variant_id"],
                                                                "config_hash": v["config_hash"]}, ev, now))
            v.update(status="promoted", role="champion", decided_at=at, decision=did)
            _hist(v, at, f"{did}: promoted")
            inc.update(status="active", role="incumbent-shadow", activated_at=at)
            _hist(inc, at, f"{did}: displaced, shadows as the incumbent")
        elif kind == "reject":
            did = f"d{len(decisions['decisions']) + 1:04d}"
            made.append(_decision(decisions, "reject", v, _ref(champ), _ref(champ), ev, now))
            v.update(status="rejected", role=None, decided_at=at, decision=did)
            _hist(v, at, f"{did}: rejected, retired")
            if v["delta"]:   # the null control is no hypothesis: its config is the champion's, never banned
                reg["banned"].append(v["config_hash"])
        elif kind == "demote":
            old = _ref(champ)
            cur = _displaced(reg, champ, now)
            did = f"d{len(decisions['decisions']) + 1:04d}"
            n = _flip(pointer, v["variant_id"], v["config_hash"], did, now)
            made.append(_decision(decisions, "demote", cur, old, {"version": n, "variant_id": v["variant_id"],
                                                                 "config_hash": v["config_hash"]}, ev, now))
            cur.update(status="retired", role=None, decided_at=at, decision=did)
            _hist(cur, at, f"{did}: auto-demoted, retired")
            reg["banned"].append(cur["config_hash"])
            v.update(status="promoted", role="champion", decided_at=at, decision=did)
            _hist(v, at, f"{did}: champion again")
        elif kind == "stand_down":
            did = f"d{len(decisions['decisions']) + 1:04d}"
            made.append(_decision(decisions, "stand_down", v, _ref(champ), _ref(champ), ev, now))
            v.update(status="retired", role=None, decided_at=at, decision=did)
            _hist(v, at, f"{did}: incumbent stood down, the promotion holds (not banned)")
    if active(reg) is None:
        nxt = next((x for x in reg["variants"] if x["status"] == "queued"), None)
        if nxt is not None:
            nxt.update(status="active", role="challenger", activated_at=at)
            _hist(nxt, at, "activated: the slot was free")
    return reg, pointer, decisions, made, ev


# ---------------------------------------------------------------- metrics section (S3-C3)

def section(entries, reg, pointer, decisions, now):
    """The comparison section of data/ledger_metrics.json: the champion in force
    and every variant that has ever shadowed. Headline metrics never see shadows."""
    out = {"enabled": CONFIG["champion_challenger_enabled"],
           "rules": {"promote": {"min_n": PROMOTE_MIN_N, "min_days": PROMOTE_MIN_DAYS, "margin": PROMOTE_MARGIN,
                                 "z": Z},
                     "demote": {"min_n": DEMOTE_MIN_N, "margin": DEMOTE_MARGIN, "z": Z},
                     "evidence": "live entries only, one per model per match, recorded before the start"}}
    if not out["enabled"]:
        out["note"] = "champion_challenger_enabled is off: no shadow entries, no evaluations"
        return out
    if reg is None:
        out["note"] = "no variant registry: no challenger, no decisions"
        return out
    try:
        champ = CH.resolve(pointer, reg)
    except KeyError as e:
        out["note"] = f"champion pointer unusable ({e}): no decisions"
        return out
    out["champion"] = _ref(champ)
    by_id = {d["decision_id"]: d for d in (decisions or {}).get("decisions", [])}
    rows = []
    for v in reg["variants"]:
        if not v.get("activated_at"):
            continue
        sh = [e for e in entries.values() if LC.is_shadow(e) and e["variant"]["variant_id"] == v["variant_id"]]
        row = {"variant_id": v["variant_id"], "config_hash": v["config_hash"], "delta": v["delta"],
               "status": v["status"], "role": v.get("role"), "activated_at": v["activated_at"],
               "shadow_entries": {s: sum(1 for e in sh if e["status"] == s) for s in LC.STATUSES}}
        if v["status"] == "active":
            ev = evaluate(entries, v, champ, now)
            ev.pop("matches")
            row["evaluation"] = ev
        elif v.get("decision"):
            d = by_id.get(v["decision"])
            row["decision"] = {k: d[k] for k in d if k != "matches"} if d else v["decision"]
        rows.append(row)
    out["variants"] = rows
    return out


# ---------------------------------------------------------------- files and CLI

def read_state(log=print):
    """(registry, pointer, decisions) from data/; a missing or broken registry or
    pointer is None with a loud line (no challenger, no decision)."""
    reg = pointer = None
    try:
        reg = CH.load_registry(CH.REGISTRY_PATH)
    except FileNotFoundError:
        log("::warning::champion/challenger: no data/cc_registry.json: no challenger admitted, nothing to do")
    except Exception as e:   # noqa: BLE001
        log(f"::error::champion/challenger: data/cc_registry.json unusable ({e}): no challenger, no decisions")
    try:
        pointer = CH.load_pointer(CH.CHAMPION_PATH) if os.path.exists(CH.CHAMPION_PATH) else None
    except Exception as e:   # noqa: BLE001
        log(f"::error::champion/challenger: data/cc_champion.json unusable ({e}): no challenger, no decisions")
        reg = None
    decisions = None
    if os.path.exists(DECISIONS_PATH):
        with open(DECISIONS_PATH, encoding="utf-8") as f:
            decisions = json.load(f)
    return reg, pointer, decisions


def commission(lines, now, log=print):
    """The one-time commissioning: no registry file and no shadow entry ever
    written -> the production record, champion version 0 and the null challenger
    admitted (ADR-L6). -> True when it ran. Never over an existing registry."""
    if os.path.exists(CH.REGISTRY_PATH) or any(r.get("kind") == "entry" and LC.is_shadow(r) for r in lines):
        return False
    pointer = CH.load_pointer(CH.CHAMPION_PATH) if os.path.exists(CH.CHAMPION_PATH) else None
    reg, pointer, v = admit(None, pointer, NULL_ID, "commissioning control: empty delta, must equal the champion",
                            {}, now)
    LS.write_json(reg, CH.REGISTRY_PATH)
    LS.write_json(pointer, CH.CHAMPION_PATH)
    log(f"::notice::champion/challenger: commissioned: the null challenger admitted ({v['config_hash'][:12]})")
    return True


def run_shadow(bundle_path, ledger=LC.LEDGER):
    import ledger_refresh as LRF
    if not CONFIG["champion_challenger_enabled"]:
        return [], "champion/challenger: off (champion_challenger_enabled); no shadow entries"
    if LS.is_db(ledger):
        why = LRF.checkpoint_problem(ledger)
        if why:
            return [why], "champion/challenger: nothing done"
    now = datetime.now(timezone.utc)
    commission(LS.read(ledger), now)
    reg, pointer, _ = read_state()
    if reg is not None:   # shadow only with a null that equals the champion in force
        try:
            reg2, _ = refresh_null(reg, CH.resolve(pointer, reg), now)
            if reg2 is not reg:
                LS.write_json(reg2, CH.REGISTRY_PATH)
                reg = reg2
        except KeyError:
            pass       # an unusable pointer: run_control reports it
    with open(bundle_path, encoding="utf-8") as f:
        bundle = json.load(f)
    recs = []

    def decide(lines):
        nonlocal recs
        recs, r = shadow(bundle, lines, reg)
        return recs, r
    rep = LRF.append_fresh(ledger, decide)       # appends only on the lines it read (docs/security/11)
    if LS.is_db(ledger) and recs:
        LS.write_checkpoint(ledger)
    for x in rep["recorded"]:
        print(f"  shadowed  {x}")
    return rep["errors"], (f"champion/challenger shadow: variant {rep['variant'] or 'none active'}: "
                           f"{len(rep['recorded'])} recorded ({rep['superseded']} superseding), "
                           f"{rep['unchanged']} unchanged; skipped {rep['skipped'] or 'none'}")


def run_control(ledger=LC.LEDGER, now=None):
    import ledger_refresh as LRF
    now = now or datetime.now(timezone.utc)
    if not CONFIG["champion_challenger_enabled"]:
        wrote = LRF.write_reports(ledger)
        return [], f"champion/challenger: off (champion_challenger_enabled); no evaluation; wrote {wrote or 'nothing'}"
    commission(LS.read(ledger), now)
    reg, pointer, decisions = read_state()
    made, ev = [], None
    if reg is not None:
        try:
            CH.resolve(pointer, reg)
        except KeyError as e:
            print(f"::error::champion/challenger: champion pointer unusable ({e}): no decisions")
            reg = None
    if reg is not None:
        entries = LS.materialize(LS.read(ledger))
        reg2, pointer2, decisions2, made, ev = control(entries, reg, pointer, decisions, now)
        if made or reg2 != reg:
            LS.write_json(reg2, CH.REGISTRY_PATH)
        if pointer2 != pointer:
            LS.write_json(pointer2, CH.CHAMPION_PATH)
        if made:
            LS.write_json(decisions2, DECISIONS_PATH)
    for d in made:
        print(f"::notice::champion/challenger decision {d['decision_id']}: {d['kind']} {d['variant']['variant_id']} "
              f"(n {d['paired_n']}, mean dLL {d['mean_delta_log_loss']:+.5f}, CI {d['ci_95']}); champion now "
              f"version {d['new_champion']['version']} ({d['new_champion']['variant_id']})")
    wrote = LRF.write_reports(ledger)
    state = "no active variant" if ev is None else (
        f"{ev['role']} n {ev['paired_n']} of {ev['eligibility']['min_n']}"
        + (f", {ev['eligibility']['days']:.1f} of {ev['eligibility']['min_days']} days" if "days" in ev["eligibility"] else "")
        + f", decision {ev['decision'] or 'none'}")
    errs = [ev["defect"]] if ev and ev["defect"] else []
    return errs, f"champion/challenger control: {state}; {len(made)} decision(s); wrote {', '.join(wrote) or 'no report changes'}"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.strip().splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    a1 = sub.add_parser("admit")
    a1.add_argument("--id", required=True)
    a1.add_argument("--description", required=True)
    a1.add_argument("--delta", default="{}", help="JSON object of predictor.CONFIG knobs ({} = the null variant)")
    a2 = sub.add_parser("shadow")
    a2.add_argument("--bundle", default=os.path.join(paths.VIEWER, "data-bundle.json"))
    a2.add_argument("--ledger", default=LC.LEDGER)
    a3 = sub.add_parser("control")
    a3.add_argument("--ledger", default=LC.LEDGER)
    a = ap.parse_args(argv)
    if a.cmd == "admit":
        now = datetime.now(timezone.utc)
        reg = CH.load_registry() if os.path.exists(CH.REGISTRY_PATH) else None
        pointer = CH.load_pointer(CH.CHAMPION_PATH) if os.path.exists(CH.CHAMPION_PATH) else None
        try:
            reg, pointer, v = admit(reg, pointer, a.id, a.description, json.loads(a.delta), now)
        except ValueError as e:
            print(f"::error::admission refused: {e}", file=sys.stderr)
            return 1
        LS.write_json(reg, CH.REGISTRY_PATH)
        LS.write_json(pointer, CH.CHAMPION_PATH)
        print(json.dumps({k: v[k] for k in v if k != "config"}, indent=1, sort_keys=True))
        return 0
    try:
        bad, summary = run_shadow(a.bundle, a.ledger) if a.cmd == "shadow" else run_control(a.ledger)
    except LS.LedgerUnavailable as e:
        print(f"::error::champion/challenger: {e}", file=sys.stderr)
        return 1
    for b in bad:
        print(f"::error::champion/challenger: {b}", file=sys.stderr)
    print(summary)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
