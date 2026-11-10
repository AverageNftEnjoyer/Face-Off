#!/usr/bin/env python3
"""
ledger_verify.py -- the prediction ledger's integrity pass (ADR-L1,
docs/architecture/adr-l1-ledger-append-only.md; the store is Postgres since
ADR-L4). Every problem names the entry; any problem exits 1.

  * the hash chain and canonical form of every line (ledger_store.read), the
    status rules and one open entry per match (materialize / in_force);
  * every entry has the contract's fields, its state_hash and input_hash match
    its snapshot, and probability agrees with prob_a and the pick;
  * IMMUTABILITY: each entry stamped with the current model (model_key) has
    its RAW probability recomputed from its stored engine input with
    predictor.predict_match; a stored value that differs at full precision
    (beyond ULP_TOL units in the last place: platform libm rounding) fails. Entries under another model are counted, not recomputed (that needs
    their code: model_version.git);
  * CALIBRATION (ADR-L5): every entry's published prob_a is its stamped
    calibration version's map of its raw probability, read from
    data/calibration.json (every version ever minted stays there); entries
    before schema 3 carry no version and verify under the identity (raw =
    published), explicitly here, never by editing them;
  * MAP CALLS (schema 5): each live champion entry's Map 1 / Map 2 call is
    recomputed from the same stored engine input and model config; historical
    schema-3 entries and schema-4 challenger shadows remain series-only;
  * CHAMPION / CHALLENGER (ADR-L6): a champion entry stamped with another
    config than the current one is recomputed under the registered config
    with that hash (data/cc_registry.json keeps every variant's full config
    forever), so entries under any historical champion verify; a shadow entry
    (schema 4) is recomputed under its stamped variant's registered config and
    mapped by its stamped calibration version, carries no publish time and no
    scoreline, and has its champion entry's state_hash; one open shadow per
    variant and match. Entries before Stage 3 have no entry_kind: champion
    entries, verified exactly as before;
  * each score's log loss and Brier are recomputed from its probability and
    outcome;
  * ORIGIN (schema 2, ADR-L3): origin is live, published or reconstructed;
    pit_caveats are the ones its origin and engine input call for; a
    reconstructed entry has no publish time and cites its own model_version
    and input_hash; a published entry cites a commit, and when that commit is
    in the clone its prob_a must equal the call on the page committed there
    (skipped with a note in a shallow clone);
  * APPEND-ONLY, database (the default store, ADR-L4): every stored seq /
    prev_hash / entry_hash agrees with its line (ledger_store.read); the
    chain, rewrite and truncate triggers are present and enabled, and the
    writer role holds INSERT and SELECT only; data/ledger_checkpoint.json
    equals the table's head; and the checkpoint published at --base (default
    "store": the database's copy of data/ledger_checkpoint.json, db/datastore.py;
    or a git revision) is still in the table (its row has its hash), so nothing
    published was rewritten (skipped with a note when that copy is missing);
  * APPEND-ONLY, file (--ledger PATH, fixtures): the file at --base is a byte
    prefix of the working file.

USAGE (repo root):  python checks/ledger_verify.py [--ledger postgres|PATH] [--base store|REV]
"""
import argparse
import json
import math
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402
import ledger_contract as LC  # noqa: E402
import ledger_store as LS  # noqa: E402

FIELDS = ("prediction_id", "match_key", "match_ref", "published_at", "model_version", "probability", "prob_a",
          "baseline_prob_a", "pick", "scoreline", "gate_state", "state_snapshot", "state_hash", "input_hash")
FIELDS_V2 = ("origin", "source", "recorded_at", "pit_caveats")
FIELDS_V3 = ("raw_probability", "published_probability", "calibration_version")
FIELDS_SHADOW = ("entry_kind", "variant", "shadow_of")   # schema 4 (ADR-L6)
FIELDS_V5 = ("map_calls",)
# a recomputed probability may differ from the stored one by a few units in the last place
# when the entry was written on another platform (math.exp / log come from the platform's C
# library: the backfill ran on Linux, a check may run on Windows); any real edit is far larger
ULP_TOL = 4


def same(a, b):
    """Equal up to ULP_TOL units in the last place (cross-platform libm rounding)."""
    return abs(a - b) <= ULP_TOL * math.ulp(max(abs(a), abs(b)))


def calibration_of(pid, e, doc):
    """(the entry's stamped calibration version, None) or (None, problem)."""
    import calibration as CAL
    n = LC.calibration_version(e)
    try:
        return CAL.get(n, doc() if n else None), None
    except (OSError, ValueError, KeyError) as x:
        return None, f"{pid}: calibration version {n} cannot be read ({x})"


def config_of(pid, e, mv, reg):
    """(the config to recompute `e` under or None when its code is another, problem or None)."""
    import champion as CH
    import predictor
    emv = e["model_version"]
    if emv["code"] != mv["code"]:
        return None, None
    if LC.is_shadow(e):
        vid = e["variant"]["variant_id"]
        v = CH.variant(reg(), vid)
        if v is None:
            return None, f"{pid}: shadow entry of variant {vid!r}, which the registry does not hold"
        if e["variant"]["config_hash"] != v["config_hash"] or emv["config"] != f"{vid}.{v['config_hash'][:16]}":
            return None, f"{pid}: shadow entry's config stamp is not variant {vid!r}'s registered config"
        return v["config"], None
    if LC.model_key(emv) == LC.model_key(mv):
        return dict(predictor.CONFIG), None
    if emv["config"] == CH.config_hash(CH.DEFAULT)[:16]:
        return CH.DEFAULT, None
    v = next((v for v in (reg() or {}).get("variants", []) if v["config_hash"][:16] == emv["config"]), None)
    return (v["config"] if v else None), None


def verify(lines, mv=None, cal_path=None, reg_path=None):
    """-> (problems, {checked, recomputed, other_model}) for chain-checked lines.
    `cal_path`: the calibration artifact (default data/calibration.json), read
    only when an entry carries a version other than the identity; `reg_path`:
    the variant registry (default data/cc_registry.json), read only when an
    entry is a shadow or carries another config than the current one."""
    import calibration as CAL
    import champion as CH
    import predictor
    cache = {}

    def doc():
        if "doc" not in cache:
            cache["doc"] = CAL.load(cal_path or CAL.PATH)
        return cache["doc"]

    def reg():
        if "reg" not in cache:
            p = reg_path or CH.REGISTRY_PATH
            cache["reg"] = CH.load_registry(p) if os.path.exists(p) else None
        return cache["reg"]
    try:
        entries = LS.materialize(lines)
        LS.in_force(entries)
    except LS.LedgerCorrupt as e:
        return [str(e)], {}
    mv = mv or LC.model_version()
    bad, info = [], {"checked": len(entries), "recomputed": 0, "other_model": 0}
    seen = {}
    for e in entries.values():
        if LC.is_shadow(e) and e["status"] == "open":
            k = (e["variant"]["variant_id"], e["match_key"])
            if k in seen:
                bad.append(f"two open shadow entries of {k[0]} for match {k[1]}: {seen[k]}, {e['prediction_id']}")
            seen[k] = e["prediction_id"]
    for pid, e in entries.items():
        miss = [f for f in FIELDS + (FIELDS_V2 if e.get("schema", 1) >= 2 else ())
                + (FIELDS_V3 if e.get("schema", 1) >= 3 else ())
                + (FIELDS_SHADOW if LC.is_shadow(e) else ())
                + (FIELDS_V5 if e.get("schema", 1) >= 5 and not LC.is_shadow(e) else ()) if f not in e]
        if miss:
            bad.append(f"{pid}: missing {', '.join(miss)}")
            continue
        snap, ref = e["state_snapshot"], e["match_ref"]
        if LC.state_hash(snap) != e["state_hash"]:
            bad.append(f"{pid}: state_hash does not match its state_snapshot")
        if LC.input_hash(snap["engine_input"]) != e["input_hash"]:
            bad.append(f"{pid}: input_hash does not match its engine input")
        want = e["prob_a"] if e["pick"] == ref["team_a"] else 1.0 - e["prob_a"]
        if e["pick"] not in (ref["team_a"], ref["team_b"]) or e["probability"] != want:
            bad.append(f"{pid}: probability {e['probability']!r} does not follow from prob_a and the pick")
        if e.get("schema", 1) >= 3 and e["published_probability"] != e["prob_a"]:
            bad.append(f"{pid}: published_probability {e['published_probability']!r} is not prob_a {e['prob_a']!r}")
        cal, why = calibration_of(pid, e, doc)
        if why:
            bad.append(why)
        if LC.is_shadow(e):
            bad += shadow_problems(pid, e, entries)
        # raw: recomputed from the snapshot under the config the entry was made with, else the stored one
        cfg, why = config_of(pid, e, mv, reg)
        if why:
            bad.append(why)
        if cfg is not None:
            with CH.using(cfg):
                result = predictor.predict_match(json.loads(json.dumps(snap["engine_input"])))
                raw = LC.engine_prob_a(result, ref["best_of"])
            info["recomputed"] += 1
            if not same(raw, LC.raw_prob_a(e)):
                bad.append(f"{pid}: stored raw probability {LC.raw_prob_a(e)!r}, its snapshot gives {raw!r} "
                           f"({ref['event']}: {ref['team_a']} vs {ref['team_b']})")
            if e.get("schema", 1) >= 5 and not LC.is_shadow(e):
                bad += verify_map_calls(pid, e["map_calls"], result, ref["best_of"])
        else:
            raw = LC.raw_prob_a(e)
            info["other_model"] += 1
        if cal is not None and not same(CAL.apply(cal, raw), e["prob_a"]):
            src = "its snapshot" if cfg is not None else "its stored raw probability"
            bad.append(f"{pid}: stored probability {e['prob_a']!r}, {src} gives {CAL.apply(cal, raw)!r} "
                       f"under calibration version {cal['calibration_version']} "
                       f"({ref['event']}: {ref['team_a']} vs {ref['team_b']})")
        bad += origin_problems(pid, e)
        if e["status"] == "scored":
            won = e["outcome"]["winner"] == e["pick"]
            if e["outcome"]["winner"] not in (ref["team_a"], ref["team_b"]):
                bad.append(f"{pid}: outcome winner {e['outcome']['winner']!r} is neither team")
            if e["log_loss"] != LC.log_loss(e["probability"], won) or e["brier"] != LC.brier(e["probability"], won):
                bad.append(f"{pid}: log loss / Brier do not follow from its probability and outcome")
    return bad, info


def verify_map_calls(pid, got, result, best_of):
    """Recompute schema-5 calls under their recorded, frozen method."""
    if not isinstance(got, dict):
        return [f"{pid}: map_calls is {type(got).__name__}, expected an object"]
    if not got or any(not isinstance(v, dict) for v in got.values()):
        return [f"{pid}: every map call must be an object carrying one recorded method"]
    methods = {v.get("method") for v in got.values()}
    if len(methods) != 1 or None in methods:
        return [f"{pid}: map_calls must carry one recorded method"]
    method = next(iter(methods))
    try:
        want = LC.map_calls(result, best_of, method=method)
    except ValueError as e:
        return [f"{pid}: {e}"]
    return map_call_problems(pid, got, want)


def map_call_problems(pid, got, want):
    """Schema-5 direct map calls must exactly describe the recomputed slots."""
    if not isinstance(got, dict) or set(got) != set(want):
        return [f"{pid}: map_calls has slots {sorted(got) if isinstance(got, dict) else type(got).__name__}, "
                f"expected {sorted(want)}"]
    bad = []
    for kind in sorted(want):
        g, w = got[kind], want[kind]
        if not isinstance(g, dict):
            bad.append(f"{pid}: {kind} call is not an object")
            continue
        for field in ("method", "calibration_version"):
            if g.get(field) != w[field]:
                bad.append(f"{pid}: {kind} {field} {g.get(field)!r}, its snapshot gives {w[field]!r}")
        if not isinstance(g.get("prob_a"), (int, float)) or not same(g["prob_a"], w["prob_a"]):
            bad.append(f"{pid}: {kind} prob_a {g.get('prob_a')!r}, its snapshot gives {w['prob_a']!r}")
    return bad


def shadow_problems(pid, e, entries):
    """The schema-4 shadow rules for one entry (ADR-L6)."""
    bad = []
    if e["entry_kind"] != "shadow":
        bad.append(f"{pid}: unknown entry_kind {e['entry_kind']!r}")
    if e["published_at"] is not None or e["scoreline"] is not None:
        bad.append(f"{pid}: a shadow entry has a publish time or a scoreline (it is never published)")
    champ = entries.get(e["shadow_of"])
    if champ is None or LC.is_shadow(champ):
        bad.append(f"{pid}: shadow_of {e['shadow_of']!r} is not a champion entry")
    elif champ["state_hash"] != e["state_hash"] or champ["match_key"] != e["match_key"]:
        bad.append(f"{pid}: its state_hash / match is not its champion entry's ({e['shadow_of']})")
    return bad


def origin_problems(pid, e):
    """The schema-2 origin rules for one entry (ADR-L3)."""
    if e.get("schema", 1) < 2:
        return []
    bad, o = [], e["origin"]
    if o not in LC.ORIGINS:
        return [f"{pid}: unknown origin {o!r}"]
    if e["pit_caveats"] != LC.pit_caveats(e["state_snapshot"]["engine_input"], o):
        bad.append(f"{pid}: pit_caveats {e['pit_caveats']!r} are not the ones a {o} entry with its input carries")
    src = e["source"] or {}
    if o == "reconstructed":
        if e["published_at"] is not None:
            bad.append(f"{pid}: a reconstructed entry has a publish time")
        if src.get("input_hash") != e["input_hash"] or src.get("model_version") != e["model_version"]:
            bad.append(f"{pid}: source does not cite the entry's own model_version and input_hash")
    elif o == "published" and not src.get("commit"):
        bad.append(f"{pid}: a published entry cites no commit")
    return bad


def published_problems(entries, root=None):
    """B1: each published entry's prob_a against the page committed at its cited
    commit -> (problems, note or None). Commits missing from the clone are skipped."""
    import ledger_backfill as LB
    by_commit, bad, missing = {}, [], []
    for pid, e in entries.items():
        if LC.origin(e) == "published":
            by_commit.setdefault(e["source"]["commit"], []).append((pid, e))
    for commit, es in sorted(by_commit.items()):
        page = LB.page_at(commit, root)
        if page is None:
            missing.append(commit[:7])
            continue
        calls = {k: m for k, _, m in LC.bundle_match_keys(page[0]["events"])}
        for pid, e in es:
            m = calls.get(e["match_key"])
            got = LB.published_value(m["pred"], e["match_ref"]["best_of"]) if m and "pred" in m else None
            if got is None or got[0] != e["prob_a"]:
                bad.append(f"{pid}: prob_a {e['prob_a']!r}, the page at {commit[:7]} has "
                           f"{got[0] if got else 'no call'!r} ({e['match_ref']['team_a']} vs {e['match_ref']['team_b']})")
    note = f"published check skipped for {len(missing)} commits not in this clone" if missing else None
    return bad, note


def at_base(base, rel):
    """(bytes or None, note or None): the file at `rel` (repo-relative) as `base` holds it.
    base "store" = the database's copy of a data file (db/datastore.py: the last published
    version), else a git revision."""
    if base == "store":
        try:
            import datastore
            data = datastore.remote(os.path.relpath(os.path.join(paths.ROOT, rel), paths.DATA).replace(os.sep, "/"))
        except Exception as e:  # noqa: BLE001 - database unreachable, driver missing: a skipped check, said so
            return None, f"skipped: the database copy of {rel} could not be read ({e})"
        return (data, None) if data is not None else (None, f"skipped: {rel} is not in the database")
    try:
        r = subprocess.run(["git", "show", f"{base}:{rel}"], cwd=paths.ROOT, capture_output=True, timeout=30)
    except (OSError, subprocess.SubprocessError) as e:
        return None, f"skipped: git unavailable ({e})"
    if r.returncode:
        return None, f"skipped: {rel} is not in {base}"
    return r.stdout, None


def prefix_problem(path, base):
    """None when the file at git `base` is a prefix of `path`; a note string when
    it cannot be checked; ("FAIL", msg) when it is not a prefix."""
    rel = os.path.relpath(os.path.abspath(path), paths.ROOT).replace(os.sep, "/")
    got, note = at_base(base, rel)
    if got is None:
        return f"append-only check {note}"
    with open(path, "rb") as f:
        now = f.read()
    old = got.replace(b"\r\n", b"\n")
    if not now.replace(b"\r\n", b"\n").startswith(old):
        return ("FAIL", f"{rel} is not an append of {base}'s version: earlier lines were changed or removed")
    return None


def guard_problems(g):
    """The database's append-only guards (ledger_store.guards) -> problems."""
    bad = [f"database: trigger {t} is missing or disabled" for t, on in g["triggers"].items() if not on]
    want = {"SELECT": True, "INSERT": True, "UPDATE": False, "DELETE": False, "TRUNCATE": False}
    bad += [f"database: the writer role {'lacks' if v else 'has'} {p} on prediction_ledger"
            for p, v in want.items() if g["writer"].get(p) != v]
    if "one_transition" in g and not g["one_transition"]:
        bad.append("database: the one-transition index prediction_ledger_one_transition is missing or "
                   "invalid (migration 0012: a prediction may leave open once)")
    return bad


def checkpoint_problems(target, base, path=LC.CHECKPOINT_PATH):
    """(problems, note or None): the working checkpoint is the table's head; the
    checkpoint committed at `base` is still a row of the table."""
    bad = []
    n, h = LS.head(target)
    cp = LS.read_checkpoint(path)
    if cp is None:
        bad.append(f"no {os.path.basename(path)}: the ledger is not bootstrapped")
    elif (cp["row_count"], cp["head_entry_hash"]) != (n, h):
        bad.append(f"{os.path.basename(path)} says {cp['row_count']} rows / {cp['head_entry_hash'][:12]}, "
                   f"the table has {n} / {h[:12]}")
    rel = os.path.relpath(path, paths.ROOT).replace(os.sep, "/")
    got, note = at_base(base, rel)
    if got is None:
        return bad, f"published-checkpoint check {note}"
    old = json.loads(got)
    if n < old["row_count"] or LS.hash_at(old["row_count"], target) != old["head_entry_hash"]:
        bad.append(f"the table no longer holds {base}'s checkpoint (row {old['row_count']}, "
                   f"{old['head_entry_hash'][:12]}): committed rows were changed or removed")
    return bad, None


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.strip().splitlines()[0])
    ap.add_argument("--ledger", default=LC.LEDGER, help="postgres (default) or a JSONL file (fixtures)")
    ap.add_argument("--base", default="store",
                    help="the published version to hold the ledger to: store (the database's copy, "
                         "default) or a git revision")
    ap.add_argument("--checkpoint", default=LC.CHECKPOINT_PATH)
    a = ap.parse_args(argv)
    try:
        lines = LS.read(a.ledger)
    except (LS.LedgerCorrupt, LS.LedgerUnavailable) as e:
        print(f"::error::prediction ledger: {e}", file=sys.stderr)
        return 1
    bad, info = verify(lines)
    if not bad:
        pbad, pnote = published_problems(LS.materialize(lines))
        bad += pbad
        info["published_checked"] = sum(1 for e in LS.materialize(lines).values() if LC.origin(e) == "published")
        if pnote:
            print(f"ledger_verify: {pnote}")
    if LS.is_db(a.ledger):
        bad += guard_problems(LS.guards(a.ledger))
        cbad, note = checkpoint_problems(a.ledger, a.base, a.checkpoint)
        bad += cbad
    else:
        note = prefix_problem(a.ledger, a.base) if os.path.exists(a.ledger) else None
    if isinstance(note, tuple):
        bad.append(note[1])
    elif note:
        print(f"ledger_verify: {note}")
    for b in bad:
        print(f"::error::prediction ledger: {b}", file=sys.stderr)
    print(f"ledger_verify: {len(lines)} lines, {info.get('checked', 0)} predictions, "
          f"{info.get('recomputed', 0)} recomputed under the current model, "
          f"{info.get('other_model', 0)} under another; {'FAIL' if bad else 'OK'}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
