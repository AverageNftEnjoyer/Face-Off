"""Map data provenance (viewer/map_record.py, docs/fix-map-data-provenance.md):
reference maps (Liquipedia lower tier) never reach the model, counted maps are
exactly the model's map records, coverage and the low-coverage flag, and the
regression cases on the real data."""
import ast
import copy
import os
import sys
import unittest
from datetime import date

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402

import backtest as bt  # noqa: E402
import map_record as MR  # noqa: E402
import predictor as pr  # noqa: E402


def series(day, a, b, winner, maps, event="Cup"):
    return {"date": day, "team_a": a, "team_b": b, "winner": winner, "best_of": 3, "event": event, "tier": "S",
            "maps": [{"map": m, "winner": w} for m, w in maps]}


SA = [series("2026-05-01", "A", "B", "A", [("Nuke", "A"), ("Mirage", "A")]),
      series("2026-05-10", "A", "C", "C", [("Nuke", "C"), ("Nuke", "A"), ("Ancient", "C")]),
      series("2026-05-20", "B", "C", "B", [("Mirage", "B"), ("Nuke", "B")]),
      series("2026-06-01", "A", "B", "A", [("Nuke", "A"), ("Ancient", "B"), ("Mirage", "A")])]
REF = [dict(series("2026-05-15", "A", "D", "A", [("Cache", "A"), ("Nuke", "A")], "Cup: Closed Qualifier"), id=("L", 0))]


class Isolation(unittest.TestCase):
    """A reference-only map must not move any rating, input or probability."""

    def test_reference_maps_move_nothing_in_the_model(self):
        self.assertEqual(bt.LOWER_TIER_ELO_WEIGHT, 0.0)        # the shipped setting this test protects
        clean = bt.build_dataset(SA, [])
        with_ref = bt.build_dataset(SA, REF)
        for x, y in zip(clean, with_ref):
            self.assertEqual(x["input"], y["input"])
            self.assertEqual({k: v for k, v in x["meta"].items()}, {k: v for k, v in y["meta"].items()})
            pool = {"map_pool": ["Ancient", "Anubis", "Cache", "Dust2", "Inferno", "Mirage", "Nuke"]}
            self.assertEqual(pr.predict_match(dict(x["input"], **pool))["p_a_exact"],
                             pr.predict_match(dict(y["input"], **pool))["p_a_exact"])
        h1, h2 = bt.Replay(SA, []).all(), bt.Replay(SA, REF).all()
        self.assertEqual(dict(h1.elo), dict(h2.elo))
        self.assertEqual(h1.team_feats("A", date(2026, 7, 1))["maps_raw"], h2.team_feats("A", date(2026, 7, 1))["maps_raw"])

    def test_the_reference_map_does_show_in_the_record(self):
        log = MR.build(SA, REF, ["A"])
        r = MR.record(log, "A", date(2026, 7, 1))
        self.assertNotIn("Cache", r["counted"])
        self.assertEqual(r["all"]["Cache"], [1, 1])
        self.assertIn(["Cup: Closed Qualifier", 1, 1, 1], r["events"]["Cache"])

    def test_the_model_never_imports_the_map_log(self):
        model_dir = os.path.join(paths.ROOT, "model")
        for fn in os.listdir(model_dir):
            if fn.endswith(".py"):
                with open(os.path.join(model_dir, fn), encoding="utf-8") as f:
                    tree = ast.parse(f.read())
                names = {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
                names |= {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module}
                self.assertNotIn("map_record", names, fn)


class Coverage(unittest.TestCase):
    def test_counts_coverage_and_point_in_time(self):
        log = MR.build(SA, REF, ["A", "B", "C"])
        r = MR.record(log, "A", date(2026, 6, 1))           # the 06-01 series is that day: not yet
        self.assertEqual(r["counted"]["Nuke"], [2, 3])
        self.assertEqual(r["all"]["Nuke"], [3, 4])
        self.assertEqual(r["maps"], [5, 7])
        self.assertAlmostEqual(r["coverage"], 5 / 7)
        self.assertEqual(MR.record(log, "A", date(2026, 6, 2))["maps"], [8, 10])
        self.assertEqual(MR.record(log, "B", date(2026, 7, 1))["coverage"], 1.0)   # no reference maps: complete
        self.assertIsNone(MR.record(log, "Z", date(2026, 7, 1))["coverage"])        # nothing known: none invented

    def test_window(self):
        log = MR.build(SA, REF, ["A"])
        self.assertEqual(MR.record(log, "A", date(2026, 9, 15))["maps"], [0, 0])   # all older than 90 days


class RealData(unittest.TestCase):
    """The counted record is the model's, and the brief's regression cases."""

    @classmethod
    def setUpClass(cls):
        cls.ms, cls.lo = bt.load_matches(), bt.read_lower()
        cls.log = MR.build(cls.ms, cls.lo, ["Fnatic", "1w Team", "B8", "Team Vitality", "MIBR"])
        cls.day = date(2026, 10, 21)

    def test_counted_equals_the_model_map_records(self):
        h = bt.Replay(self.ms, self.lo).until(self.day)
        for t in ("Fnatic", "B8", "Team Vitality", "MIBR"):
            raw = h.team_feats(t, self.day)["maps_raw"]
            rec = MR.record(self.log, t, self.day)["counted"]
            self.assertEqual({m: v[1] for m, v in raw.items()}, {m: v[1] for m, v in rec.items()}, t)

    def test_fnatic_cache(self):
        r = MR.record(self.log, "Fnatic", self.day)
        self.assertEqual(r["counted"]["Cache"], [3, 3])
        self.assertGreaterEqual(r["all"]["Cache"][1], 16)
        self.assertLess(r["coverage"], MR.LOW_COVERAGE)
        self.assertLess(r["counted"]["Cache"][1], MR.MIN_COUNTED)      # "insufficient tracked data", no percentage

    def test_1w_team_trips_low_coverage(self):
        r = MR.record(self.log, "1w Team", self.day)
        self.assertEqual(r["counted"]["Dust2"], [2, 4])
        self.assertLess(r["coverage"], MR.LOW_COVERAGE)

    def test_b8_mirage_missing_maps_are_the_two_qualifiers(self):
        r = MR.record(self.log, "B8", self.day)
        self.assertEqual((r["counted"]["Mirage"][1], r["all"]["Mirage"][1]), (5, 12))
        ref_events = {e for e, _, _, ref in r["events"]["Mirage"] if ref}
        self.assertEqual(ref_events, {"PGL Masters Bucharest 2026: European Qualifier",
                                      "Intel Extreme Masters Beijing 2026: Global Qualifier"})
        self.assertLess(r["coverage"], MR.LOW_COVERAGE)

    def test_vitality_is_complete(self):
        r = MR.record(self.log, "Team Vitality", self.day)
        self.assertGreaterEqual(r["coverage"], 0.96)
        self.assertEqual(r["counted"], r["all"])


if __name__ == "__main__":
    unittest.main()
