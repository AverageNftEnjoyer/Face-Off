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

Built on one frozen engine input (tests/fixtures/ledger/engine_input.json);
no probability is pinned: each test compares the ledger with the engine.
"""
import copy
import json
import math
import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402
import ledger_audit as LA  # noqa: E402
import ledger_contract as LC  # noqa: E402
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
        self.assertEqual(doc["windows"]["all"]["gate"]["gated"], 0)

    def test_completed_match_without_an_entry_is_a_named_defect(self):
        extra = {"match_id": "sid9", "date": "2026-10-26", "event": EVENT, "team_a": "X", "team_b": "Y",
                 "winner": "X", "best_of": 3, "maps": []}
        doc = LM.report(LS.materialize(self.lines), self.matches + [extra], today=(T0 + timedelta(days=5)).date())
        self.assertTrue(any("X vs Y (sid9)" in d for d in doc["coverage"]["defects"]), doc["coverage"])


if __name__ == "__main__":
    unittest.main()
