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
        with open(CS.STORE_PATH, encoding="utf-8") as f:
            st = W.mutate_store(json.load(f), rated)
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


if __name__ == "__main__":
    unittest.main()
