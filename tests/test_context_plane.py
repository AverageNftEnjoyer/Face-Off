"""The context plane's program gates (docs/architecture/verification.md):
V1 the wall holds on the real data, V2 the import boundary, V3 PRIVATE resolves
to an unknown roster that reaches the gate as insufficient-data evidence.
(V1 end to end over the whole bundle: python checks/context_wall.py --bundle.)"""
import json
import os
import sys
import tempfile
import unittest
from datetime import date

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402,F401

import backtest as bt  # noqa: E402
import context_api as CA  # noqa: E402
import context_contract as CC  # noqa: E402
import context_store as CS  # noqa: E402
import context_wall as W  # noqa: E402
import event_lineups as EL  # noqa: E402
import predictor as pr  # noqa: E402

N_PRED = 150


def golden():
    """Every rated row's model inputs, the last N_PRED predictions and the final
    Elo table, as one string."""
    ms = bt.load_matches()
    lower = bt.load_lower()
    rows = bt.build_dataset(ms, lower)
    preds = [pr.predict_match(r["input"]) for r in rows[-N_PRED:]]
    elo = bt.Replay(ms, lower).until(date.today()).elo
    return json.dumps({"inputs": [r["input"] for r in rows],
                       "preds": [[p["p_a_exact"], p["pick"], p["series_probs_exact"], p["map_probs_exact"]]
                                 for p in preds],
                       "elo": sorted(elo.items())}, sort_keys=True, default=str)


class TestV1Isolation(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        rated = {t for m in bt.load_matches() for t in (m["team_a"], m["team_b"])}
        with open(bt.LOWER_PATH, encoding="utf-8") as f:
            low = W.mutate_series(json.load(f), rated)
        cls.lower = os.path.join(cls.tmp.name, "lower.json")
        with open(cls.lower, "w", encoding="utf-8") as f:
            json.dump(low, f)
        cls.store = os.path.join(cls.tmp.name, "store.json")
        import context_ingest as CI
        st = CI.fresh_store()   # from the committed sources (the store itself is in Postgres)
        st["records"] = sorted(st["records"].values(), key=lambda r: (r["date"], r["match_id"]))
        st = W.mutate_store(st, rated)
        with open(cls.store, "w", encoding="utf-8") as f:
            json.dump(st, f)
        cls.base = golden()

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def _with_mutated(self, weight=None):
        saved = bt.LOWER_PATH, CS.STORE_PATH, bt.LOWER_TIER_ELO_WEIGHT
        try:
            bt.LOWER_PATH, CS.STORE_PATH = self.lower, self.store
            if weight is not None:
                bt.LOWER_TIER_ELO_WEIGHT = weight
            return golden()
        finally:
            bt.LOWER_PATH, CS.STORE_PATH, bt.LOWER_TIER_ELO_WEIGHT = saved

    def test_mutated_context_changes_no_model_number(self):
        self.assertEqual(self.base, self._with_mutated())


class TestV2ImportBoundary(unittest.TestCase):
    def test_repo_has_no_violations(self):
        self.assertEqual(W.static_violations(), [])


class TestV3Private(unittest.TestCase):

    def test_degraded_store_is_insufficient_everywhere(self):
        api = CA.ContextAPI(None, bt.load_matches(), EL.load())
        prof = api.team_context_profile("Team Vitality", "2026-10-21")
        self.assertIn("context_unavailable", CC.insufficient_data(prof))
        self.assertIsNone(api.coverage("Team Vitality", 90, "2026-10-21")["all_maps"])



@unittest.skipUnless(os.environ.get("FACEOFF_PG_TESTS") == "1", "live Postgres tests: FACEOFF_PG_TESTS=1 and a DATABASE_URL")
class TestContextStorePostgres(unittest.TestCase):
    """The store in Postgres (migration 0003): the old JSON carried over once,
    a round trip that changes nothing, a second save that writes nothing, a
    changed record written alone. Throwaway schema per test."""

    def setUp(self):
        import uuid
        from unittest import mock
        import pgconn
        import context_ingest as CI
        self.pgconn, self.schema = pgconn, f"t_{uuid.uuid4().hex[:10]}"
        self.env = mock.patch.dict(os.environ, {"FACEOFF_PG_SCHEMA": self.schema})
        self.env.start()
        self.tmp = tempfile.TemporaryDirectory()
        st = CI.fresh_store(date(2026, 10, 22))
        st["records"] = sorted(st["records"].values(), key=lambda r: (r["date"], r["match_id"]))[-300:]
        self.legacy = os.path.join(self.tmp.name, "context_store.json")
        with open(self.legacy, "w", encoding="utf-8") as f:
            json.dump(st, f)
        self.saved = CS.LEGACY_PATH
        CS.LEGACY_PATH = self.legacy

    def tearDown(self):
        CS.LEGACY_PATH = self.saved
        self.pgconn.drop_schema(self.schema)
        self.env.stop()
        self.tmp.cleanup()

    def test_carry_over_round_trip_and_no_op(self):
        first = CS.load()
        self.assertTrue(first.get("_legacy"))
        self.assertEqual(CS.save(first), 300)
        back = CS.load()
        self.assertFalse(back.get("_legacy"))
        self.assertEqual(list(back["records"]), list(first["records"]))           # the file's order
        self.assertEqual(back["records"], first["records"])
        self.assertEqual({k: back[k] for k in CS.HEADER}, {k: first[k] for k in CS.HEADER})
        self.assertEqual(CS.save(back), 0)
        mid = next(iter(back["records"]))
        back["records"][mid]["environment"] = "lan" if back["records"][mid]["environment"] != "lan" else "online"
        self.assertEqual(CS.save(back), 1)
        self.assertEqual(CS.load()["records"][mid]["environment"], back["records"][mid]["environment"])



class TestLowerCoverage(unittest.TestCase):
    """checks/lower_coverage.py, the B-tier completeness audit, on synthetic data."""

    def test_a_series_we_lack_is_a_gap_and_one_we_have_is_not(self):
        import lower_coverage as LCOV
        have = [{"team_a": "Alpha", "team_b": "Bravo", "date": "2026-09-10"}]
        valve = [{"date": "2026-09-11", "team_a": "alpha", "team_b": "BRAVO"},       # ours, a day off
                 {"date": "2026-09-12", "team_a": "Alpha", "team_b": "Charlie"},     # missing
                 {"date": "2026-09-12", "team_a": "Alpha", "team_b": "Nobody"}]      # a team we do not know
        lower = [{"team_a": "Charlie", "team_b": "Bravo", "date": "2026-08-01"}]
        gaps, through = LCOV.valve_gaps(valve, have, lower)
        self.assertEqual((gaps, through), ([("2026-09-12", "Alpha", "Charlie")], "2026-09-12"))

    def test_a_series_listed_on_two_pages_is_kept_once_and_a_rematch_stays(self):
        import lower_refresh as LR
        m = {"date": "2026-09-12", "team_a": "Alpha", "team_b": "Bravo", "winner": "Alpha",
             "maps": [{"map": "Nuke", "winner": "Alpha"}, {"map": "Inferno", "winner": "Alpha"}], "event_page": "Cup A"}
        twin = dict(m, team_a="Bravo", team_b="Alpha", event_page="Cup B")                 # the same series elsewhere
        rematch = dict(m, maps=[{"map": "Mirage", "winner": "Alpha"}, {"map": "Anubis", "winner": "Alpha"}])
        out, dropped = LR.dedup([m, twin, rematch])
        self.assertEqual(([x["event_page"] for x in out], len(dropped)), (["Cup A", "Cup A"], 1))

    def test_classification_by_the_event_page_tier(self):
        import lower_coverage as LCOV
        page = lambda tier: f"{{{{Infobox league|liquipediatier={tier}|sdate=2026-09-01|edate=2026-09-30}}}}"  # noqa: E731
        texts = {"B Cup": page("B-Tier"), "C Cup": page("C-Tier"), "A Cup": page("A-Tier"), "Alpha": "team page"}
        of = lambda ts: {t: texts[t] for t in ts if t in texts}  # noqa: E731
        gap = ("2026-09-12", "Alpha", "Charlie")
        for found, outcome in ((["Alpha", "B Cup"], "added"), (["C Cup"], "out_of_scope"), (["A Cup"], "rated"),
                               (["Alpha"], "unresolved"), ([], "unresolved")):
            self.assertEqual(LCOV.classify(gap, lambda a, b, f=found: f, of)["outcome"], outcome, found)
        self.assertEqual(LCOV.classify(("2026-10-12", "Alpha", "Charlie"), lambda a, b: ["B Cup"], of)["outcome"],
                         "unresolved")   # the page's event does not cover the date


if __name__ == "__main__":
    unittest.main()
