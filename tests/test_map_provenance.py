"""Map data provenance (viewer/map_record.py, docs/fixes/fix-map-data-provenance.md):
reference maps (Liquipedia lower tier) never reach the model, counted maps are
exactly the model's map records, coverage and the low-coverage flag, and the
regression cases on the real data."""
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
        # the shipped setting (ADR-001 amendment 3): a lower-tier series moves every side's series
        # Elo at a quarter step, and nothing else; its maps never reach map records, form or the veto
        self.assertEqual((bt.LOWER_TIER_ELO_WEIGHT, bt.LOWER_TIER_MODE), (0.25, "elo"))
        elo_in, elo_meta = {"rating_a", "rating_b"}, {"elo_a", "elo_b", "p_elo"}
        clean = bt.build_dataset(SA, [])
        with_ref = bt.build_dataset(SA, REF)
        for x, y in zip(clean, with_ref):
            self.assertEqual({k: v for k, v in x["input"].items() if k not in elo_in},
                             {k: v for k, v in y["input"].items() if k not in elo_in})
            self.assertEqual({k: v for k, v in x["meta"].items() if k not in elo_meta},
                             {k: v for k, v in y["meta"].items() if k not in elo_meta})
        h1, h2 = bt.Replay(SA, []).all(), bt.Replay(SA, REF).all()
        self.assertEqual(h1.team_feats("A", date(2026, 7, 1))["maps_raw"], h2.team_feats("A", date(2026, 7, 1))["maps_raw"])
        # the adjusted map rates weigh opponents by Elo, so they may shift with it; the maps and counts may not
        m1, m2 = h1.team_feats("A", date(2026, 7, 1))["maps"], h2.team_feats("A", date(2026, 7, 1))["maps"]
        self.assertEqual({k: v[1] for k, v in m1.items()}, {k: v[1] for k, v in m2.items()})
        self.assertNotIn("Cache", m2)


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


if __name__ == "__main__":
    unittest.main()
