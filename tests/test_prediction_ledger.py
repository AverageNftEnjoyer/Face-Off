"""The prediction ledger's critical set (docs/architecture/prediction-ledger.md):

  L1 immutability          an altered stored probability fails the recompute
                           check, naming the entry; an edited earlier line breaks
                           the chain
  L2 point-in-time purity  a replay of past dates on current data, a stale or
                           out-of-order build, and started or finished matches
                           create no entries; a re-run is idempotent
  L3 state purity          one pairing under state A then state B (one roster
                           change, the rest held) gets a call recomputed from B
                           and the audit reports the roster delta; a pairwise
                           cache is refused by the recorder and flagged by the audit
  L4 scoring correctness   known outcomes give the exact log loss and Brier,
                           through the scorer and the metrics
  B1-B4 the backfill       (ADR-L3) a published entry's prob_a is the value on the
                           page committed at its cited commit (a synthetic git
                           history), and a build whose data_hash is not its
                           commit's data is excluded; a reconstructed entry
                           recomputes from its snapshot and carries its caveats;
                           backfilled lines append after live ones, the chain
                           verifies, the file only grows and live go-live, the
                           publish guard and match-order audit hold; a re-run
                           adds nothing
  N1-N4 the Postgres store (ADR-L4; live: FACEOFF_PG_TESTS=1 and a DATABASE_URL,
                           scratch schema t_<random>, dropped afterwards; CI runs
                           them against a postgres service) the same records give
                           byte-identical lines and hashes through the file and the
                           table, and the chain trigger refuses a bad link; UPDATE /
                           DELETE / TRUNCATE fail by permission and by trigger; a
                           re-run inserts nothing, a raw duplicate is refused, a call
                           that changes back is recorded; the checkpoint round-trips
                           and a diverged table is refused. Offline: with no
                           DATABASE_URL the default store fails loudly and writes no file

Built on one frozen engine input (tests/fixtures/ledger/engine_input.json);
no probability is pinned: each test compares the ledger with the engine.
"""
import copy
import json
import math
import os
import subprocess
import sys
import tempfile
import unittest
import uuid
from datetime import datetime, timedelta, timezone
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402
import ledger_audit as LA  # noqa: E402
import ledger_backfill as LB  # noqa: E402
import ledger_contract as LC  # noqa: E402
import ledger_import as LI  # noqa: E402
import ledger_refresh as LRF  # noqa: E402
import ledger_metrics as LM  # noqa: E402
import ledger_record as LR  # noqa: E402
import ledger_score as SC  # noqa: E402
import ledger_store as LS  # noqa: E402
import ledger_verify as LV  # noqa: E402
import pgsync  # noqa: E402
import predictor  # noqa: E402

FIX = os.path.join(paths.ROOT, "tests", "fixtures", "ledger", "engine_input.json")
T0 = datetime(2026, 10, 22, 0, 50, 3, tzinfo=timezone.utc)
EVENT, SLUG = "Test Masters 2026", "test-masters-2026"


def engine_input():
    with open(FIX, encoding="utf-8") as f:
        return json.load(f)


class FakeAPI:
    """The Context API's three reads, with the active five per team set by the test."""

    def __init__(self, fives):
        self.fives = fives

    def coverage(self, team, window, as_of):
        return {"counted_maps": 10, "counted_matches": 4, "all_maps": 12, "all_matches": 5}

    def roster_together(self, team, as_of):
        return {"status": "known", "five": sorted(self.fives[team]), "matches": 4, "maps": 10}

    def team_context_profile(self, team, as_of):
        return {"first_seen": "2025-01-01", "dq_flags": []}


def pred_for(inp, predict=None):
    """The page's pred for a BO3 call, rounded as build_viewer publishes it."""
    r = (predict or predictor.predict_match)(copy.deepcopy(inp))
    s = r["series_probs_exact"]
    return {"p": round(r["p_a_exact"], 9), "b": [round(x, 9) for x in r["confidence_interval"]],
            "s": [round(s[k], 9) for k in ("p_2_0", "p_2_1", "p_1_2", "p_0_2")], "q": 0.45}


def match(mid, inp, stage, day="2026-10-24", when="2026-10-24T10:00:00+03:00", finished=False, predict=None, w=(0, 0)):
    return {"id": mid, "t1": inp["team_a"], "t2": inp["team_b"], "day": day, "when": when, "bo": 3,
            "stage": stage, "finished": finished, "pred": pred_for(inp, predict), "w1": w[0], "w2": w[1]}


def build(matches, inputs, at=T0, data_through="2026-10-21"):
    """(bundle, inputs file) of one build."""
    gen = at.strftime("%Y-%m-%dT%H:%M:%SZ")
    bundle = {"generated_at": gen, "data_hash": "abc", "data_through": data_through,
              "data": {"events": [{"name": EVENT, "slug": SLUG, "tl": "A", "matches": matches}]}}
    return bundle, {"generated_at": gen, "data_hash": "abc",
                    "inputs": {mid: {"day": "2026-10-22", "input": inp} for mid, inp in inputs.items()}}


def ids():
    n = iter(range(1, 10 ** 6))
    return lambda: f"00000000-0000-4000-8000-{next(n):012d}"


class LedgerCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "ledger.jsonl")
        self.new_id = ids()
        self.inp = engine_input()

    def tearDown(self):
        self.tmp.cleanup()

    def record(self, bundle, inputs, now=None, api=None):
        recs, rep = LR.record(bundle, inputs, LS.read(self.path), now=now or T0 + timedelta(minutes=10),
                              api=api, index={}, new_id=self.new_id)
        LS.append(recs, self.path)
        return recs, rep

    def entries(self):
        return LS.materialize(LS.read(self.path))


class TestL1Immutability(LedgerCase):
    def setUp(self):
        super().setUp()
        b, i = build([match("m1", self.inp, "Round 1")], {"m1": self.inp})
        self.record(b, i)

    def test_untouched_ledger_verifies(self):
        bad, info = LV.verify(LS.read(self.path))
        self.assertEqual(bad, [])
        self.assertEqual(info["recomputed"], 1)

    def test_altered_probability_fails_and_names_the_entry(self):
        with open(self.path, encoding="utf-8") as f:
            rec = json.loads(f.readline())
        pid = rec["prediction_id"]
        # a consistent edit: prob_a and probability moved together, line kept canonical
        rec["prob_a"] += 1e-12
        rec["probability"] = rec["prob_a"] if rec["pick"] == rec["match_ref"]["team_a"] else 1.0 - rec["prob_a"]
        with open(self.path, "w", encoding="utf-8", newline="\n") as f:
            f.write(LC.canon(rec) + "\n")
        bad, _ = LV.verify(LS.read(self.path))
        self.assertTrue(any(pid in b and "its snapshot gives" in b for b in bad), bad)

    def test_edited_earlier_line_breaks_the_chain(self):
        b, i = build([match("m2", self.inp, "Round 2")], {"m2": self.inp})
        self.record(b, i, now=T0 + timedelta(minutes=11))
        with open(self.path, encoding="utf-8") as f:
            lines = f.read().splitlines()
        first = json.loads(lines[0])
        first["scoreline"] = "2-0" if first["scoreline"] != "2-0" else "0-2"
        lines[0] = LC.canon(first)
        with open(self.path, "w", encoding="utf-8", newline="\n") as f:
            f.write("\n".join(lines) + "\n")
        with self.assertRaises(LS.LedgerCorrupt) as cm:
            LS.read(self.path)
        self.assertIn("chain broken", str(cm.exception))


class TestL2PointInTime(LedgerCase):
    def one(self, **kw):
        return build([match("m1", self.inp, "Round 1", **kw)], {"m1": self.inp})

    def test_live_publish_records(self):   # the control: the rules below are not vacuous
        recs, rep = self.record(*self.one())
        self.assertEqual(len(recs), 1, rep)

    def test_replay_of_a_past_date_records_nothing(self):
        # a build dated 2026-10-01 on data through 2026-10-21: the current data replayed into the past
        b, i = build([match("m1", self.inp, "Round 1")], {"m1": self.inp},
                     at=datetime(2026, 10, 1, 12, tzinfo=timezone.utc))
        recs, rep = self.record(b, i, now=datetime(2026, 10, 1, 12, 5, tzinfo=timezone.utc))
        self.assertEqual(recs, [])
        self.assertIn("replay", rep["refused"])
        # the same replay run today is also not a live publish
        recs, rep = self.record(b, i)
        self.assertEqual(recs, [])
        self.assertIsNotNone(rep["refused"])

    def test_stale_future_or_mismatched_build_records_nothing(self):
        b, i = self.one()
        for now in (T0 + timedelta(hours=LC.MAX_PUBLISH_AGE_H, minutes=1), T0 - timedelta(hours=1)):
            recs, rep = self.record(b, i, now=now)
            self.assertEqual(recs, [], now)
            self.assertIsNotNone(rep["refused"])
        recs, rep = self.record(b, dict(i, generated_at="2026-10-22T00:00:00Z"))
        self.assertEqual(recs, [])

    def test_started_and_finished_matches_are_never_entered(self):
        started = match("m1", self.inp, "Round 1", day="2026-10-22", when="2026-10-22T02:00:00+03:00")
        no_time = match("m2", self.inp, "Round 2", day="2026-10-22", when=None)
        done = match("m3", self.inp, "Round 3", finished=True, w=(2, 0))
        recs, rep = self.record(*build([started, no_time, done], {"m1": self.inp, "m2": self.inp}))
        self.assertEqual(recs, [])
        self.assertEqual(rep["skipped"], {"started before publish": 2})

    def test_older_build_than_the_newest_entry_records_nothing(self):
        self.record(*self.one())
        b, i = build([match("m9", self.inp, "Round 9")], {"m9": self.inp}, at=T0 - timedelta(minutes=30))
        recs, rep = self.record(b, i)
        self.assertEqual(recs, [])
        self.assertIn("older than the newest entry", rep["refused"])

    def test_rerun_is_idempotent(self):
        self.record(*self.one())
        recs, rep = self.record(*self.one(), now=T0 + timedelta(minutes=20))
        self.assertEqual((recs, rep["unchanged"]), ([], 1))
        self.assertEqual(len(self.entries()), 1)


class TestL3StatePurity(LedgerCase):
    def setUp(self):
        super().setUp()
        a, b = self.inp["team_a"], self.inp["team_b"]
        self.five_a = {a: ["p1", "p2", "p3", "p4", "p5"], b: ["q1", "q2", "q3", "q4", "q5"]}
        # state B: one roster change for team_a (p5 out, a stand-in in), everything else held
        self.five_b = {a: ["p1", "p2", "p3", "p4", "sub"], b: self.five_a[b]}
        self.inp_b = dict(copy.deepcopy(self.inp), roster_a={"standin": True})

    def meetings(self, predict=None):
        """Meeting 1 under state A, meeting 2 (a later stage) under state B."""
        b1, i1 = build([match("m1", self.inp, "Round 1", predict=predict)], {"m1": self.inp})
        r1 = self.record(b1, i1, api=FakeAPI(self.five_a))
        m2 = match("m2", self.inp_b, "Round 2", day="2026-10-25", when="2026-10-25T10:00:00+03:00", predict=predict)
        b2, i2 = build([m2], {"m2": self.inp_b}, at=T0 + timedelta(hours=6))
        r2 = self.record(b2, i2, now=T0 + timedelta(hours=6, minutes=5), api=FakeAPI(self.five_b))
        return r1, r2

    def test_state_b_is_priced_from_b_and_the_roster_delta_is_reported(self):
        self.meetings()
        es = sorted(self.entries().values(), key=lambda e: e["seq"])
        self.assertEqual(len(es), 2)
        self.assertNotEqual(es[0]["prob_a"], es[1]["prob_a"])
        want = LC.engine_prob_a(predictor.predict_match(copy.deepcopy(self.inp_b)), 3)
        self.assertEqual(es[1]["prob_a"], want)
        doc = LA.audit(self.entries())
        self.assertEqual(doc["pairings"], 1)
        self.assertEqual(doc["flags"], [])
        step = doc["pairs"][0]["entries"][1]
        self.assertEqual(step["class"], "healthy")
        roster = step["delta"][self.inp["team_a"]]["roster"]
        self.assertEqual((roster["out"], roster["in"]), (["p5"], ["sub"]))
        self.assertEqual(roster["flags"], [{}, {"standin": True}])
        self.assertNotIn("roster", step["delta"][self.inp["team_b"]])

    def test_a_pairwise_cache_is_refused_by_the_recorder(self):
        cache = {}

        def cached(inp):   # a pairwise cache: the first call for a pair answers every later one
            key = frozenset((inp["team_a"], inp["team_b"]))
            if key not in cache:
                cache[key] = predictor.predict_match(inp)
            return cache[key]
        _, (recs, rep) = self.meetings(predict=cached)
        self.assertEqual(recs, [])
        self.assertTrue(any("its engine input gives" in e for e in rep["errors"]), rep)

    def test_a_pairwise_cache_inside_the_engine_is_flagged_by_the_audit(self):
        cache, real = {}, predictor.predict_match

        def cached(inp):
            key = frozenset((inp["team_a"], inp["team_b"]))
            if key not in cache:
                cache[key] = real(inp)
            return cache[key]
        predictor.predict_match = cached
        try:
            self.meetings(predict=cached)
        finally:
            predictor.predict_match = real
        doc = LA.audit(self.entries())
        self.assertEqual([f["class"] for f in doc["flags"]], ["ignored_state"])
        self.assertEqual(doc["undispositioned"], [doc["flags"][0]["id"]])


class TestL4Scoring(LedgerCase):
    # (pick probability, pick won) -> exact log loss and Brier
    CASES = ((0.75, False, math.log(4.0), 0.5625), (0.5, True, math.log(2.0), 0.25),
             (0.875, True, math.log(8.0 / 7.0), 0.015625))

    def setUp(self):
        super().setUp()
        self.recs, self.matches, self.index = [], [], {}
        a, b = self.inp["team_a"], self.inp["team_b"]
        ms = []
        for n, (p, won, _, _) in enumerate(self.CASES, 1):
            stage, day, sid = f"Round {n}", f"2026-10-2{n + 2}", f"sid{n}"
            winner = a if won else b      # the pick is team_a in every case
            ms.append(dict(match(f"m{n}", self.inp, stage, day=day, when=None, finished=True),
                           w1=2 if won else 0, w2=0 if won else 2))
            self.matches.append({"match_id": sid, "date": day, "event": EVENT, "team_a": a, "team_b": b,
                                 "winner": winner, "best_of": 3,
                                 "maps": [{"map": "Nuke", "winner": winner}, {"map": "Mirage", "winner": winner}]})
            self.index[pgsync._key(EVENT, day, a, b)] = {sid}
        self.bundle = build(ms, {})[0]
        lines, prev = [], ""
        for (key, _, m), (p, _, _, _) in zip(LC.bundle_match_keys(self.bundle["data"]["events"]), self.CASES):
            e = {"kind": "entry", "prediction_id": m["id"], "match_key": key, "published_at": "2026-10-22T00:00:00Z",
                 "match_ref": {"event": EVENT, "team_a": a, "team_b": b, "day": m["day"], "best_of": 3},
                 "pick": a, "probability": p, "prob_a": p, "baseline_prob_a": 0.6, "gate_state": dict(LC.GATE_RESERVED),
                 "seq": len(lines) + 1, "prev": prev}
            lines.append(e)
            prev = LC.sha256(LC.canon(e))
        self.lines = lines

    def test_known_outcomes_give_exact_scores(self):
        recs, rep = SC.score(self.lines, self.bundle, self.matches, now=T0 + timedelta(days=5), index=self.index)
        self.assertEqual(rep["errors"], [])
        self.assertEqual(len(recs), 3)
        for r, (p, won, ll, br) in zip(recs, self.CASES):
            self.assertEqual(r["brier"], br)
            self.assertAlmostEqual(r["log_loss"], ll, places=15)
            self.assertEqual(r["outcome"]["winner"], self.inp["team_a"] if won else self.inp["team_b"])
            self.assertEqual(r["outcome"]["score"], "2-0" if won else "0-2")

    def test_metrics_aggregate_the_same_scores(self):
        recs, _ = SC.score(self.lines, self.bundle, self.matches, now=T0 + timedelta(days=5), index=self.index)
        doc = LM.report(LS.materialize(self.lines + [dict(r, seq=99 + i, prev="") for i, r in enumerate(recs)]),
                        self.matches, today=(T0 + timedelta(days=5)).date())
        m = doc["windows"]["all"]["model"]
        self.assertEqual(m["n"], 3)
        self.assertAlmostEqual(m["log_loss"], sum(c[2] for c in self.CASES) / 3, places=15)
        self.assertEqual(m["brier"], sum(c[3] for c in self.CASES) / 3)
        self.assertAlmostEqual(m["accuracy"], 2 / 3, places=15)
        cal = {(b["lo"], b["n"]) for b in doc["windows"]["all"]["calibration"] if b["n"]}
        self.assertEqual(cal, {(0.5, 1), (0.75, 1), (0.85, 1)})
        base = doc["windows"]["all"]["baseline"]   # the Elo favourite (0.6) is team_a every time
        self.assertEqual(base["n"], 3)
        self.assertAlmostEqual(base["brier"], (0.16 + 0.16 + 0.36) / 3, places=15)
        self.assertEqual(doc["gate_field_present"], 3)
        self.assertEqual(doc["windows"]["all"]["origins"], {"n_live": 3, "n_published": 0, "n_reconstructed": 0})
        self.assertEqual(doc["windows"]["all"]["gate"]["gated"], 0)

    def test_completed_match_without_an_entry_is_a_named_defect(self):
        extra = {"match_id": "sid9", "date": "2026-10-26", "event": EVENT, "team_a": "X", "team_b": "Y",
                 "winner": "X", "best_of": 3, "maps": []}
        doc = LM.report(LS.materialize(self.lines), self.matches + [extra], today=(T0 + timedelta(days=5)).date())
        self.assertTrue(any("X vs Y (sid9)" in d for d in doc["coverage"]["defects"]), doc["coverage"])


class TestBackfill(LedgerCase):
    """B1-B4 (ADR-L3). Synthetic history: a throwaway git repository holds the
    committed page; the engine input is the frozen fixture."""

    DAY, WHEN = "2026-03-10", "2026-03-10T15:00:00+00:00"

    def target(self, key, sid="sid1"):
        ev = {"name": EVENT, "slug": SLUG, "tl": "A"}
        return {"key": key, "event": ev, "sid": sid, "bo": 3, "name": f"{self.DAY} {EVENT}"}

    def ref_match(self, stage="Round 1"):
        return {"t1": self.inp["team_a"], "t2": self.inp["team_b"], "day": self.DAY, "when": self.WHEN, "stage": stage}

    def reconstructed(self, inp=None, stage="Round 1"):
        inp = inp or self.inp
        mv = LC.model_version()
        prob_a = LC.engine_prob_a(predictor.predict_match(copy.deepcopy(inp)), 3)
        snap = LR.snapshot(inp, self.DAY, None)
        key = LC.match_key(SLUG, inp["team_a"], inp["team_b"], stage, 1)
        return LB.entry(self.target(key), "reconstructed", prob_a, "2-1", 0.5, mv, snap,
                        {"model_version": mv, "input_hash": LC.input_hash(inp)}, None, self.ref_match(stage), T0)

    def git_repo(self, pred, data_hash=None, matches=b"[]\n"):
        """A one-commit repository with a page and its data -> (root, commit)."""
        root = os.path.join(self.tmp.name, "repo")
        os.makedirs(os.path.join(root, "out"))
        os.makedirs(os.path.join(root, "data"))
        with open(os.path.join(root, "data", "matches.json"), "wb") as f:
            f.write(matches)
        import hashlib
        dh = data_hash or hashlib.sha1(matches).hexdigest()[:12]
        ev = {"name": EVENT, "slug": SLUG, "tl": "A",
              "matches": [dict(self.ref_match(), id="m1", bo=3, finished=False, pred=pred)]}
        meta = {"generated_at": "2026-03-09T10:00:00Z", "data_through": "2026-03-08", "data_hash": dh}
        with open(os.path.join(root, "out", "index.html"), "w", encoding="utf-8") as f:
            f.write(f"<script>const DATA = {json.dumps({'events': [ev]})};\nconst META = {json.dumps(meta)};</script>")
        env = dict(os.environ, GIT_AUTHOR_DATE="2026-03-09T12:00:00Z", GIT_COMMITTER_DATE="2026-03-09T12:00:00Z")
        run = lambda *a: subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", *a], cwd=root,  # noqa: E731
                                        env=env, capture_output=True, text=True, check=True).stdout.strip()
        run("init", "-q")
        run("add", "-A")
        run("commit", "-q", "-m", "page")
        return root, run("rev-parse", "HEAD")

    def test_published_value_is_the_committed_one(self):          # B1
        pred = pred_for(self.inp)
        root, commit = self.git_repo(pred)
        builds = LB.page_builds(root)
        self.assertEqual([b["accepted"] for b in builds], [True])
        key = LC.match_key(SLUG, self.inp["team_a"], self.inp["team_b"], "Round 1", 1)
        self.assertIn(key, builds[0]["calls"])
        val, sc = LB.published_value(pred, 3)
        mv = {"code": "old", "config": "old", "git": commit}
        e = LB.entry(self.target(key), "published", val, sc, pred["q"], mv, LR.snapshot(self.inp, self.DAY, None),
                     {"commit": commit, "file": LB.PAGE}, "2026-03-09T12:00:00Z", self.ref_match(), T0)
        LS.append([e], self.path)
        entries = self.entries()
        self.assertEqual(LV.verify(LS.read(self.path))[0], [])
        self.assertEqual(LV.published_problems(entries, root), ([], None))
        entries[e["prediction_id"]]["prob_a"] = val + 1e-9
        bad, _ = LV.published_problems(entries, root)
        self.assertEqual(len(bad), 1)
        self.assertIn(e["prediction_id"], bad[0])

    def test_build_whose_data_hash_is_not_its_commit_is_excluded(self):
        root, _ = self.git_repo(pred_for(self.inp), data_hash="000000000000")
        self.assertEqual([b["accepted"] for b in LB.page_builds(root)], [False])

    def test_reconstructed_entry_recomputes_from_its_snapshot(self):   # B2
        e = self.reconstructed()
        self.assertEqual(e["pit_caveats"], ["matches_known_now"])
        LS.append([e], self.path)
        bad, info = LV.verify(LS.read(self.path))
        self.assertEqual((bad, info["recomputed"]), ([], 1))
        flagged = copy.deepcopy(self.inp)
        flagged["roster_a"] = {"standin": True, "missing_igl": False}
        self.assertEqual(self.reconstructed(flagged, stage="Round 2")["pit_caveats"],
                         ["matches_known_now", "roster_events_unverified"])
        for field, value in (("prob_a", e["prob_a"] + 1e-12), ("pit_caveats", []), ("published_at", "2026-03-09T00:00:00Z")):
            bad_e = dict(e, **{field: value})
            if field == "prob_a":
                bad_e["probability"] = value if e["pick"] == e["match_ref"]["team_a"] else 1.0 - value
            path = os.path.join(self.tmp.name, f"bad-{field}.jsonl")
            LS.append([bad_e], path)
            problems = LV.verify(LS.read(path))[0]
            self.assertTrue(any(e["prediction_id"] in p for p in problems), (field, problems))

    def test_backfill_appends_after_live_lines_and_verifies(self):   # B3
        b, i = build([match("m1", self.inp, "Round 1")], {"m1": self.inp})
        self.record(b, i)
        with open(self.path, "rb") as f:
            before = f.read()
        new, _ = LB.select({e["match_key"]: e for e in [self.reconstructed(stage="Round 0")]}, LS.read(self.path))
        LS.append(new, self.path)
        with open(self.path, "rb") as f:
            after = f.read()
        self.assertTrue(after.startswith(before) and len(after) > len(before))
        lines = LS.read(self.path)
        self.assertEqual(LV.verify(lines)[0], [])
        entries = LS.materialize(lines)
        self.assertEqual(sorted(LC.origin(e) for e in entries.values()), ["live", "reconstructed"])
        cov = LM.coverage(list(entries.values()), [], T0.date())
        self.assertEqual(cov["go_live"], T0.date().isoformat())       # the live entry's day, not the backfill's
        doc = LM.report(entries, [], today=T0.date())
        self.assertEqual(doc["windows"]["all"]["origins"], {"n_live": 0, "n_published": 0, "n_reconstructed": 0})
        # a later live build still records: the backfilled line does not move the publish guard
        later = T0 + timedelta(hours=6)
        inp2 = copy.deepcopy(self.inp)
        inp2["rating_a"] += 0.01
        b2, i2 = build([match("m1", inp2, "Round 1")], {"m1": inp2}, at=later)
        _, rep = self.record(b2, i2, now=later + timedelta(minutes=5))
        self.assertIsNone(rep["refused"])
        # the audit orders the pairing by match day (the March reconstruction first), not by line
        order = [r["origin"] for r in LA.audit(self.entries())["pairs"][0]["entries"]]
        self.assertEqual(order, ["reconstructed", "live", "live"])

    def test_rerun_adds_nothing(self):          # B4
        cands = {e["match_key"]: e for e in [self.reconstructed()]}
        new, _ = LB.select(cands, LS.read(self.path))
        LS.append(new, self.path)
        again = {e["match_key"]: dict(e, prediction_id="other") for e in [self.reconstructed()]}
        new2, already = LB.select(again, LS.read(self.path))
        self.assertEqual((new2, already["unchanged"]), ([], 1))


class TestStoreWithoutDatabase(LedgerCase):
    def test_default_store_fails_loudly_and_writes_no_file(self):
        before = sorted(os.listdir(paths.DATA))
        with mock.patch.dict(os.environ, {"DATABASE_URL": ""}), \
                mock.patch("pgconn._env_file_url", return_value=""):
            for call in (lambda: LS.read(), lambda: LS.append([{"kind": "entry"}]), lambda: LS.head()):
                with self.assertRaises(LS.LedgerUnavailable):
                    call()
        self.assertEqual(sorted(os.listdir(paths.DATA)), before)

    def test_refresh_refuses_before_the_bootstrap(self):
        bad, _ = LRF.run("unused", checkpoint=os.path.join(self.tmp.name, "none.json"))
        self.assertIn("not bootstrapped", bad[0])


LIVE = os.environ.get("FACEOFF_PG_TESTS") == "1"


@unittest.skipUnless(LIVE, "live Postgres tests: FACEOFF_PG_TESTS=1 and a DATABASE_URL")
class TestPostgresStore(LedgerCase):
    """N1-N4 against a real database, in a throwaway schema per test."""

    def setUp(self):
        super().setUp()
        import pgconn
        self.pgconn = pgconn
        self.schema = f"t_{uuid.uuid4().hex[:10]}"
        self.env = mock.patch.dict(os.environ, {"FACEOFF_PG_SCHEMA": self.schema})
        self.env.start()
        self.db = LC.LEDGER

    def tearDown(self):
        for c in LS._CONN.values():
            c.close()
        LS._CONN.clear()
        self.pgconn.drop_schema(self.schema)
        self.env.stop()
        super().tearDown()

    def sql(self, text, role=None):
        """Run one statement on a fresh connection (optionally as a role) -> the exception or None."""
        c = self.pgconn.connect()
        try:
            with c.cursor() as cur:
                if role:
                    cur.execute(f"SET ROLE {role}")
                cur.execute(text)
            c.commit()
            return None
        except Exception as e:
            c.rollback()
            return e
        finally:
            c.close()

    def record_both(self, bundle, inputs, now):
        """The same build recorded into the file and the table (same ids, same clock)."""
        if not hasattr(self, "gen"):
            self.gen = {self.path: ids(), self.db: ids()}
        for target, new_id in self.gen.items():
            recs, _ = LR.record(bundle, inputs, LS.read(target), now=now, api=None, index={}, new_id=new_id)
            LS.append(recs, target)

    DAY, WHEN = TestBackfill.DAY, TestBackfill.WHEN
    target, ref_match, reconstructed = TestBackfill.target, TestBackfill.ref_match, TestBackfill.reconstructed

    def test_n1_chain_is_identical_across_stores(self):
        b, i = build([match("m1", self.inp, "Round 1"), match("m2", self.inp, "Round 2")],
                     {"m1": self.inp, "m2": self.inp})
        self.record_both(b, i, T0 + timedelta(minutes=10))
        later = T0 + timedelta(hours=6)
        inp2 = copy.deepcopy(self.inp)
        inp2["rating_a"] += 0.01
        b2, i2 = build([match("m1", inp2, "Round 1")], {"m1": inp2}, at=later)
        self.record_both(b2, i2, later + timedelta(minutes=5))
        file_lines, db_lines = LS.read(self.path), LS.read(self.db)
        self.assertEqual(len(db_lines), 4)                     # 2 entries, a re-publish, its supersede line
        self.assertEqual([LC.canon(x) for x in db_lines], [LC.canon(x) for x in file_lines])
        self.assertEqual(LS.head(self.db), LS.head(self.path))
        self.assertEqual(LV.verify(db_lines)[0], [])
        self.assertEqual(LV.guard_problems(LS.guards(self.db)), [])
        n, h = LS.head(self.db)
        forged = LC.canon({"kind": "status", "prediction_id": "x", "seq": n + 1, "prev": "0" * 64})
        err = self.sql(f"INSERT INTO prediction_ledger (seq, prev_hash, entry_hash, line) VALUES "
                       f"({n + 1}, '{'0' * 64}', '{LC.sha256(forged)}', '{forged}')")
        self.assertIn("does not extend the chain", str(err))
        self.assertEqual(LS.head(self.db), (n, h))

    def test_n2_rewrites_fail_by_permission_and_by_trigger(self):
        import queries
        b, i = build([match("m1", self.inp, "Round 1")], {"m1": self.inp})
        self.record_both(b, i, T0 + timedelta(minutes=10))
        for stmt in ("UPDATE prediction_ledger SET supersedes = 'x'", "DELETE FROM prediction_ledger",
                     "TRUNCATE prediction_ledger"):
            self.assertIn("permission denied", str(self.sql(stmt, role=queries.LEDGER_WRITER)), stmt)
            self.assertIn("append-only", str(self.sql(stmt)), stmt)
        self.assertEqual(len(LS.read(self.db)), 1)

    def test_n3_rerun_inserts_nothing_and_duplicates_are_refused(self):
        b, i = build([match("m1", self.inp, "Round 1")], {"m1": self.inp})
        self.record_both(b, i, T0 + timedelta(minutes=10))
        recs, rep = LR.record(b, i, LS.read(self.db), now=T0 + timedelta(minutes=20), api=None, index={},
                              new_id=lambda: "fresh-id")
        self.assertEqual((LS.append(recs, self.db), rep["unchanged"]), (0, 1))
        cands = {e["match_key"]: e for e in [self.reconstructed(stage="Round 0")]}
        LS.append(LB.select(cands, LS.read(self.db))[0], self.db)
        n = LS.head(self.db)[0]
        self.assertEqual(LB.select(cands, LS.read(self.db))[0], [])
        dup = {k: v for k, v in next(iter(cands.values())).items()}
        dup["prediction_id"] = "another-id"
        with self.assertRaises(Exception) as ctx:
            LS.append([dup], self.db)
        self.assertIn("prediction_ledger_idem", str(ctx.exception))
        self.assertEqual(LS.head(self.db)[0], n)

    def test_n3_a_call_that_changes_back_is_recorded(self):
        inp2 = copy.deepcopy(self.inp)
        inp2["rating_a"] += 0.01
        for k, inp in enumerate((self.inp, inp2, self.inp)):
            at = T0 + timedelta(hours=k)
            b, i = build([match("m1", inp, "Round 1")], {"m1": inp}, at=at)
            recs, _ = LR.record(b, i, LS.read(self.db), now=at + timedelta(minutes=5), api=None, index={},
                                new_id=self.new_id)
            LS.append(recs, self.db)
        es = sorted(LS.materialize(LS.read(self.db)).values(), key=lambda e: e["seq"])
        self.assertEqual([e["status"] for e in es], ["superseded", "superseded", "open"])
        self.assertEqual(es[0]["state_hash"], es[2]["state_hash"])

    def test_n4_checkpoint_round_trip(self):
        cp = os.path.join(self.tmp.name, "checkpoint.json")
        b, i = build([match("m1", self.inp, "Round 1")], {"m1": self.inp})
        self.record_both(b, i, T0 + timedelta(minutes=10))
        self.assertEqual(LI.run(LS.read(self.path), target=self.db)["to_add"], 0)   # the import: already there
        doc = LS.write_checkpoint(self.db, cp)
        self.assertEqual((doc["row_count"], doc["head_entry_hash"]), LS.head(self.db))
        self.assertEqual(LV.checkpoint_problems(self.db, "HEAD", cp)[0], [])
        LS.append(LB.select({e["match_key"]: e for e in [self.reconstructed(stage="Round 0")]},
                            LS.read(self.db))[0], self.db)
        self.assertIsNone(LRF.checkpoint_problem(self.db, cp))           # the table extends the checkpoint
        self.assertTrue(LV.checkpoint_problems(self.db, "HEAD", cp)[0])  # the working file is behind the head
        LS.write_checkpoint(self.db, cp)
        self.assertEqual(LV.checkpoint_problems(self.db, "HEAD", cp)[0], [])
        LS.write_json(dict(LS.read_checkpoint(cp), head_entry_hash="f" * 64), cp)
        self.assertIn("does not hold", LRF.checkpoint_problem(self.db, cp))
        other = os.path.join(self.tmp.name, "other.jsonl")
        LS.append([{"kind": "entry", "prediction_id": "unrelated"}], other)
        with self.assertRaises(LI.ImportRefused):
            LI.run(LS.read(other), target=self.db)


if __name__ == "__main__":
    unittest.main()
