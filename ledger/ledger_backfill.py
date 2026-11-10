#!/usr/bin/env python3
"""
ledger_backfill.py -- the prediction ledger's historical backfill (ADR-L3,
docs/architecture/prediction-ledger.md, "Backfill"): one dedicated pass that
appends an entry for every finished rated series from LC.BACKFILL_FLOOR on,
so the ledger the learning stages read holds the whole record, not only what
the daily refresh has recorded since go-live.

Each series is found as its event match on today's event pages
(events.discover(), keyed by ledger_contract.match_key) and joined to its
data/matches.json record (pgsync.resolve_id). Its probability comes from
exactly one of two sources, in this order:

  1. published: the site's page committed in git history (out/index.html,
     which embeds the bundle). A build counts only when its embedded
     data_hash equals its own commit's data/matches.json. The entry takes the
     call from the last such commit made before the match started (and built
     before it), at the value the page carries (pgsync.pick_fields). The
     engine input behind it is captured by re-running that commit's own build
     in a temporary git worktree with predict_match wrapped. The rebuilt call
     must equal the committed one, and one engine input must give it.
     model_version is that commit's model.
  2. reconstructed: otherwise, the current model over the point-in-time input:
     build_viewer.predict on the Timeline at the state day (results before
     it, VRS published before it, the event's page and map pool), the same
     call the site makes for an unplayed match. pit_caveats per
     ledger_contract.PIT_CAVEATS.

A committed call whose engine input cannot be captured is listed and the series
is reconstructed instead. No third source: a series with neither is skipped
and listed. Each entry
carries the full state snapshot (ledger_record.snapshot), as live entries do.

Appends only, after the existing lines of the ledger's store (the Postgres
table prediction_ledger, ADR-L4; a JSONL file with --ledger PATH).
Idempotent: a series whose match already has a non-superseded entry
(backfilled or live) gets nothing. Then the
existing scorer closes the new entries against today's event pages and
matches.json, and the metrics and audit reports are rewritten.

Needs the full git history for (1): a shallow clone is refused
(git fetch --unshallow). Run by hand, not by a workflow.

USAGE (repo root):  python ledger/ledger_backfill.py [--dry-run] [--report PATH] [--ledger PATH]
"""
import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import uuid
from datetime import date, datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402
import ledger_contract as LC  # noqa: E402
import ledger_store as LS  # noqa: E402
from ledger_record import iso, parse_ts, started  # noqa: E402

PAGE = "out/index.html"      # the committed page builds (gitignored since; still in history)
DATA_MARK, META_MARK = "const DATA = ", "const META = "

# Run inside a worktree of one commit (python -I -c, cwd = the worktree): that
# commit's own build with predict_match wrapped. argv: worktree, wanted pairs
# (JSON file), output (JSON file).
CAPTURE_SRC = r'''
import json, os, sys
wt, want_path, out = sys.argv[1:4]
os.chdir(wt); sys.path.insert(0, wt)
import paths  # noqa
import build_viewer as BV
want = {tuple(p) for p in json.load(open(want_path))}
cap = []
orig = BV.pr.predict_match
def wrap(inp, *a, **k):
    r = orig(inp, *a, **k)
    if (inp.get("team_a"), inp.get("team_b")) in want:
        cap.append({"input": json.loads(json.dumps(inp)), "p": r["p_a_exact"],
                    "p1": r["p_a_bo1_exact"], "p5": r["p_a_bo5_exact"]})
    return r
BV.pr.predict_match = wrap
data, _ = BV.build_data()
evs = [{"name": e["name"], "slug": e["slug"], "tl": e.get("tl"),
        "matches": [{k: m.get(k) for k in ("id", "t1", "t2", "day", "when", "stage", "bo", "finished", "pred")}
                    for m in e["matches"]]} for e in data["events"]]
json.dump({"captures": cap, "events": evs, "config": BV.pr.CONFIG}, open(out, "w"))
'''


class BackfillError(Exception):
    """The backfill cannot run (shallow clone, git unavailable)."""


def git(args, binary=False, root=None):
    r = subprocess.run(["git"] + args, cwd=root or paths.ROOT, capture_output=True, timeout=600)
    if r.returncode:
        return None
    return r.stdout if binary else r.stdout.decode("utf-8")


def extract_page(html):
    """(data, meta) embedded in a built page (viewer/build_viewer.py fills
    `const DATA = ...;` and `const META = ...;` in the template)."""
    dec = json.JSONDecoder()
    out = []
    for mark in (DATA_MARK, META_MARK):
        i = html.index(mark) + len(mark)
        out.append(dec.raw_decode(html, i)[0])
    return out[0], out[1]


def tree_data_hash(commit, root=None):
    """build_bundle.data_hash() of data/matches.json in `commit`'s tree."""
    raw = git(["show", f"{commit}:data/matches.json"], binary=True, root=root)
    return hashlib.sha1(raw.replace(b"\r\n", b"\n")).hexdigest()[:12] if raw is not None else None


def page_at(commit, root=None):
    """(data, meta) of the page committed in `commit`, or None."""
    raw = git(["show", f"{commit}:{PAGE}"], binary=True, root=root)
    return extract_page(raw.decode("utf-8")) if raw is not None else None


def published_value(pred, bo):
    """(team_a probability as the page carries it, scoreline), or None for a format with no call."""
    import pgsync
    pick = pgsync.pick_fields(pred, bo)
    return (pick["predicted_prob"], pick["predicted_scoreline"]) if pick else None


def page_builds(root=None):
    """Every commit whose tree holds the page: [{commit, committed_at, generated_at,
    data_hash, tree_hash, accepted, calls}], newest first. `calls` maps the
    match_key of every rated, unfinished, unstarted event match with a call to
    (event, match, as_of) as that page published it."""
    log = git(["log", "--all", "--format=%H %cI", "--", PAGE], root=root)
    if log is None:
        raise BackfillError("git log failed")
    out = []
    for line in filter(None, log.split("\n")):
        commit, when = line.split()
        page = page_at(commit, root)
        if page is None:
            continue          # the commit that removed the page
        data, meta = page
        committed = parse_ts(when)
        at = max(committed, parse_ts(meta["generated_at"]))
        th = tree_data_hash(commit, root)
        as_of = (date.fromisoformat(meta["data_through"]) + timedelta(days=1)).isoformat()
        calls = {}
        for key, e, m in LC.bundle_match_keys(data["events"]):
            if (e.get("tl") in LC.RATED_TIERS and "pred" in m and not m.get("finished") and m.get("day")
                    and not started(m, at)):
                calls[key] = ({"name": e["name"], "slug": e["slug"], "tl": e.get("tl")}, m, as_of)
        out.append({"commit": commit, "committed_at": iso(committed), "generated_at": meta["generated_at"],
                    "data_hash": meta.get("data_hash"), "tree_hash": th, "accepted": meta.get("data_hash") == th,
                    "calls": calls})
    return out


def capture(commit, pairs):
    """Re-run `commit`'s build in a temporary worktree -> its capture document."""
    tmp = tempfile.mkdtemp(prefix="ledger-backfill-")
    wt = os.path.join(tmp, "wt")
    try:
        if git(["worktree", "add", "--detach", wt, commit]) is None:
            raise BackfillError(f"git worktree add {commit} failed")
        want, out = os.path.join(tmp, "want.json"), os.path.join(tmp, "capture.json")
        with open(want, "w", encoding="utf-8") as f:
            json.dump(sorted(pairs), f)
        r = subprocess.run([sys.executable, "-I", "-c", CAPTURE_SRC, wt, want, out], cwd=wt,
                           capture_output=True, text=True, timeout=3600)
        if r.returncode:
            raise BackfillError(f"{commit[:7]}: its build failed: {r.stderr.strip().splitlines()[-1:]}")
        with open(out, encoding="utf-8") as f:
            return json.load(f)
    finally:
        git(["worktree", "remove", "--force", wt])
        shutil.rmtree(tmp, ignore_errors=True)


def model_version_at(commit, config):
    """ledger_contract.model_version() as it stood at `commit`."""
    h = hashlib.sha256()
    for rel in LC.MODEL_FILES:
        h.update(git(["show", f"{commit}:{rel}"], binary=True).replace(b"\r\n", b"\n"))
    return {"code": h.hexdigest()[:16], "config": LC.sha256(LC.canon(config))[:16], "git": commit}


def same_call(p1, p2):
    """Two page preds carry the same call (BO3, BO1 / BO5 and the Elo baseline)."""
    return all(p1.get(k) == p2.get(k) for k in ("p", "pf", "q", "s", "s5"))


def input_for(cap_doc, key, pred, m):
    """The one engine input in a capture that gives the committed call -> (input, None) or (None, why)."""
    rebuilt = {k: mm for k, _, mm in LC.bundle_match_keys(cap_doc["events"])}.get(key)
    if not rebuilt or "pred" not in rebuilt:
        return None, "the rebuilt page has no call for the match"
    if not same_call(rebuilt["pred"], pred):
        return None, "the rebuilt call differs from the committed one"
    pf = pred.get("pf") or [None, None]
    hits = {LC.canon(c["input"]): c["input"] for c in cap_doc["captures"]
            if c["input"].get("team_a") == m["t1"] and c["input"].get("team_b") == m["t2"]
            and round(c["p"], 9) == round(pred["p"], 9)        # pages before Stage 1 kept 9 places
            and round(c["p1"], 6) == pf[0] and round(c["p5"], 6) == pf[1]}
    if len(hits) != 1:
        return None, f"{len(hits)} engine inputs give the committed call"
    return next(iter(hits.values())), None


def targets(events, matches, index):
    """The finished rated series from the floor on, as event matches ->
    ({match_key: target}, {skip reason: [names]}, absent-context counts)."""
    import pgsync
    import build_viewer as BV
    known = {m["match_id"]: m for m in matches}
    rated = {m["match_id"]: m for m in matches if m.get("tier") in LC.RATED_TIERS and m["date"] >= LC.BACKFILL_FLOOR}
    out, skipped, by_sid = {}, {}, {}
    absent = {"title": 0, "map_pool": 0, "stage": 0}

    def skip(why, name):
        skipped.setdefault(why, []).append(name)

    for key, e, m in LC.bundle_match_keys(events):
        if e.get("tl") not in LC.RATED_TIERS or not m.get("finished") or not m.get("day") or m["day"] < LC.BACKFILL_FLOOR:
            continue
        name = f"{m['day']} {e['name']}: {m['t1']} vs {m['t2']}"
        sid, why = pgsync.resolve_id(index, e["name"], m["day"], m["t1"], m["t2"], known)
        if sid not in rated:
            skip("finished on the event page, no data/matches.json record" if not sid or sid not in known else
                 "resolves to a series outside the rated floor", f"{name} ({why or sid})")
            continue
        if sid in by_sid:
            skip("two event matches resolve to one series", f"{name} ({sid})")
            continue
        if {m["t1"], m["t2"]} & BV.NO_CALL_TEAMS:
            skip("the site makes no call for this team (build_viewer.NO_CALL_TEAMS)", f"{name} ({sid})")
            continue
        bo = m.get("bo") or 3
        if bo not in (1, 3, 5):
            skip(f"no call for a BO{bo}", f"{name} ({sid})")
            continue
        by_sid[sid] = key
        absent["title"] += not e.get("title")
        absent["map_pool"] += not BV.valid_pool(e.get("pool"))
        absent["stage"] += not m.get("stage")
        out[key] = {"key": key, "event": e, "match": m, "series": rated[sid], "sid": sid, "bo": bo, "name": name}
    for sid, s in sorted(rated.items(), key=lambda x: (x[1]["date"], x[0])):
        if sid not in by_sid and not any(sid in n for ns in skipped.values() for n in ns):
            skip("not on any event page", f"{s['date']} {s['event']}: {s['team_a']} vs {s['team_b']} ({sid})")
    return out, skipped, absent


def entry(t, origin, prob_a, scoreline, baseline, mv, snap, source, published_at, ref_match, now):
    m = ref_match
    pick = m["t1"] if prob_a >= 0.5 else m["t2"]
    inp = snap["engine_input"]
    return {
        "kind": "entry", "schema": LC.BACKFILL_SCHEMA, "prediction_id": str(uuid.uuid4()), "match_key": t["key"],
        "origin": origin, "source": source, "recorded_at": iso(now), "pit_caveats": LC.pit_caveats(inp, origin),
        "match_ref": {"source_id": t["sid"], "event": t["event"]["name"], "event_slug": t["event"]["slug"],
                      "tier": t["event"].get("tl"), "stage": m.get("stage"), "team_a": m["t1"], "team_b": m["t2"],
                      "best_of": t["bo"], "day": m["day"], "start": m.get("when")},
        "published_at": published_at, "model_version": mv,
        "probability": prob_a if pick == m["t1"] else 1.0 - prob_a, "prob_a": prob_a,
        # pre-calibration calls (ADR-L5): raw = published, the identity version
        "raw_probability": prob_a, "published_probability": prob_a, "calibration_version": 0,
        "baseline_prob_a": baseline, "pick": pick, "scoreline": scoreline,
        "gate_state": dict(LC.GATE_RESERVED), "state_snapshot": snap, "state_hash": LC.state_hash(snap),
        "input_hash": LC.input_hash(inp),
    }


def published_entries(tg, builds, api, now, log=print):
    """-> ({match_key: entry}, report). One entry per target with an accepted
    committed call; that commit's build is re-run once for all its matches."""
    import ledger_record as LR
    chosen = {}
    for b in sorted((b for b in builds if b["accepted"]), key=lambda b: b["committed_at"]):
        for key in tg.keys() & b["calls"].keys():
            chosen[key] = b          # the last accepted commit before the match started wins
    rep = {"builds": [{k: b[k] for k in ("commit", "committed_at", "generated_at", "data_hash", "tree_hash", "accepted")}
                      for b in builds], "used": {}, "not_captured": []}
    out = {}
    by_commit = {}
    for key, b in chosen.items():
        by_commit.setdefault(b["commit"], []).append(key)
    for commit, keys in sorted(by_commit.items(), key=lambda x: chosen[x[1][0]]["committed_at"]):
        b = chosen[keys[0]]
        log(f"  capturing {commit[:7]} ({len(keys)} calls)...")
        doc = capture(commit, {(b["calls"][k][1]["t1"], b["calls"][k][1]["t2"]) for k in keys})
        mv = model_version_at(commit, doc["config"])
        rep["used"][commit] = len(keys)
        for key in sorted(keys):
            t = tg[key]
            _, m, as_of = b["calls"][key]
            inp, why = input_for(doc, key, m["pred"], m)
            if why:
                rep["not_captured"].append(f"{t['name']} ({t['sid']}) at {commit[:7]}: {why}")
                continue
            val = published_value(m["pred"], t["bo"])
            if val is None:
                rep["not_captured"].append(f"{t['name']} ({t['sid']}) at {commit[:7]}: no call for the format")
                continue
            day = m["pred"].get("dy") or min(m["day"], as_of)
            snap = LR.snapshot(inp, day, api)
            out[key] = entry(t, "published", val[0], val[1], m["pred"].get("q"), mv, snap,
                             {"commit": commit, "file": PAGE, "generated_at": b["generated_at"],
                              "data_hash": b["data_hash"]}, b["committed_at"], m, now)
    return out, rep


def reconstructed_entries(tg, keys, api, now, mv=None, log=print):
    """-> ({match_key: entry}, errors): the current model over the point-in-time
    input of each target, folded day by day like build_viewer.build_data."""
    import backtest as bt
    import build_viewer as BV
    import ledger_record as LR
    import predictor
    mv = mv or LC.model_version()
    all_matches = sorted(bt.load_matches(), key=lambda m: m["date"])
    lower = bt.read_lower() if bt.LOWER_TIER_ELO_WEIGHT else []
    tl = BV.Timeline(all_matches, lower)
    day_of = {k: min(date.fromisoformat(tg[k]["match"]["day"]), date.fromisoformat(tg[k]["series"]["date"]))
              for k in keys}
    out, errors = {}, []
    for n, key in enumerate(sorted(keys, key=lambda k: (day_of[k], tg[k]["match"].get("when") or "", k)), 1):
        t, d = tg[key], day_of[key]
        m, e = t["match"], t["event"]
        h = tl.at(d)
        keep = {}
        pred = BV.predict(h, m["t1"], m["t2"], d, e.get("title"), t["bo"], elo=True, pool=e.get("pool"),
                          recs=True, keep=keep)
        BV.VD_JOBS.clear()
        inp = keep["input"]
        prob_a = LC.engine_prob_a(predictor.predict_match(json.loads(json.dumps(inp))), t["bo"])
        if t["bo"] == 3 and prob_a != pred["p"]:
            errors.append(f"{t['name']} ({t['sid']}): the page's call {pred['p']!r}, its input gives {prob_a!r}")
            continue
        val = published_value(pred, t["bo"])
        snap = LR.snapshot(inp, d.isoformat(), api)
        ih = LC.input_hash(inp)
        out[key] = entry(t, "reconstructed", prob_a, val[1], pred.get("q"), mv, snap,
                         {"model_version": mv, "input_hash": ih}, None, m, now)
        if n % 200 == 0:
            log(f"  reconstructed {n}/{len(keys)}")
    return out, errors


def select(cands, lines):
    """The candidate entries ({match_key: entry}) to append, published first then
    in match order -> (entries, {live, unchanged, state_differs}). A match that
    already has a non-superseded entry gets nothing: a live one covers it; a
    backfilled one with the same (state_hash, model_key) is the same entry (the
    idempotent re-run); one with another state is kept, never doubled."""
    have = {}
    for e in LS.materialize(lines).values():
        if e["status"] != "superseded":
            have.setdefault(e["match_key"], []).append(e)
    new, already = [], {"live": 0, "unchanged": 0, "state_differs": 0}
    order = lambda kv: (kv[1]["origin"] != "published", kv[1]["match_ref"]["day"],  # noqa: E731
                        kv[1]["match_ref"]["start"] or "", kv[0])
    for key, en in sorted(cands.items(), key=order):
        old = have.get(key, [])
        mk = LC.model_key(en["model_version"])
        if any(LC.origin(o) == "live" for o in old):
            already["live"] += 1
        elif any(o["state_hash"] == en["state_hash"] and LC.model_key(o["model_version"]) == mk for o in old):
            already["unchanged"] += 1
        elif old:
            already["state_differs"] += 1
        else:
            new.append(en)
    return new, already


def run(ledger=LC.LEDGER, now=None, dry_run=False, log=print):
    """The backfill pass -> report (dict)."""
    import backtest as bt
    import events as E
    import ledger_record as LR
    import pgsync
    if (git(["rev-parse", "--is-shallow-repository"]) or "").strip() != "false":
        raise BackfillError("the published source needs the full git history: run git fetch --unshallow first")
    now = now or datetime.now(timezone.utc)
    matches = bt.load_matches()
    events = E.discover()
    index = pgsync.series_index()
    api = LR.context_api()
    if LS.is_db(ledger):
        import ledger_refresh
        empty = LS.head(ledger)[0] == 0 and LS.read_checkpoint() is None   # a new store: the backfill starts it
        why = None if empty else ledger_refresh.checkpoint_problem(ledger)
        if why:
            raise BackfillError(why)
    lines = LS.read(ledger)
    rows_before = LS.head(ledger)[0]
    tg, skipped, absent = targets(events, matches, index)
    rep = {"floor": LC.BACKFILL_FLOOR, "run_at": iso(now), "targets": len(tg), "absent_context": absent,
           "skipped": skipped, "errors": []}
    log(f"backfill: {len(tg)} finished rated series from {LC.BACKFILL_FLOOR} on event pages")
    builds = page_builds()
    pub, prep = published_entries(tg, builds, api, now, log)
    rep["published"] = prep
    rec, errs = reconstructed_entries(tg, sorted(tg.keys() - pub.keys()), api, now, log=log)
    rep["errors"] += errs
    new, rep["already"] = select({**rec, **pub}, lines)
    rep["added"] = {o: sum(1 for e in new if e["origin"] == o) for o in LC.BACKFILL_ORIGINS}
    rep["caveats"] = {c: sum(1 for e in new if c in e["pit_caveats"]) for c in LC.PIT_CAVEATS}
    if dry_run:
        return rep
    LS.append(new, ledger)
    import ledger_score as LSC
    srecs, srep = LSC.score(LS.read(ledger), {"data": {"events": events}}, matches, now=now, index=index)
    LS.append(srecs, ledger)
    rep["scored"], rep["score_errors"], rep["pending"] = len(srep["scored"]), srep["errors"], srep["pending"]
    rep["voided"] = srep["voided"]
    rep["rows"] = [rows_before, LS.head(ledger)[0]]
    return rep


def write_reports(ledger=LC.LEDGER, metrics=LC.METRICS_PATH, audit=LC.AUDIT_PATH):
    import ledger_refresh
    return ledger_refresh.write_reports(ledger, metrics, audit)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.strip().splitlines()[0])
    ap.add_argument("--ledger", default=LC.LEDGER, help="postgres (default) or a JSONL file")
    ap.add_argument("--metrics", default=LC.METRICS_PATH)
    ap.add_argument("--audit", default=LC.AUDIT_PATH)
    ap.add_argument("--dry-run", action="store_true", help="compute and report, append nothing")
    ap.add_argument("--report", help="write the full report (skips, builds, caveats) as JSON here")
    a = ap.parse_args(argv)
    try:
        rep = run(a.ledger, dry_run=a.dry_run)
    except (BackfillError, LS.LedgerUnavailable) as e:
        print(f"::error::ledger backfill: {e}", file=sys.stderr)
        return 1
    if not a.dry_run:
        write_reports(a.ledger, a.metrics, a.audit)
    if a.report:
        with open(a.report, "w", encoding="utf-8") as f:
            json.dump(rep, f, indent=1, sort_keys=True)
    for b in rep["published"]["builds"]:
        print(f"  build {b['commit'][:7]} {b['committed_at']} data_hash {b['data_hash']} tree {b['tree_hash']}: "
              f"{'accepted' if b['accepted'] else 'EXCLUDED'}")
    for why, names in rep["skipped"].items():
        print(f"  skipped ({why}): {len(names)}")
        for n in names:
            print(f"    {n}")
    for x in rep["published"]["not_captured"]:
        print(f"::warning::ledger backfill: published call not usable, reconstructed instead: {x}")
    for x in rep["errors"] + rep.get("score_errors", []):
        print(f"::error::ledger backfill: {x}", file=sys.stderr)
    print(f"ledger backfill: {rep['targets']} series; added {rep['added']}; already {rep['already']}; "
          f"caveats {rep['caveats']}; absent context {rep['absent_context']}; scored {rep.get('scored')}; "
          f"{len(rep.get('pending', []))} pending{' (dry run)' if a.dry_run else ''}")
    return 1 if rep["errors"] or rep.get("score_errors") else 0


if __name__ == "__main__":
    sys.exit(main())
