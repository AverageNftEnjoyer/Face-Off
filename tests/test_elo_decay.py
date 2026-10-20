"""The Elo decay candidates in model/backtest.py (ELO_DECAY) and the
point-in-time VRS lookup in model/vrs_ref.py, on synthetic series."""
import copy
import os
import sys
import unittest
from datetime import date

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402,F401

import backtest as bt  # noqa: E402
import vrs_ref  # noqa: E402


def series(day, a, b, winner, bo=3):
    return {"date": day, "team_a": a, "team_b": b, "winner": winner, "best_of": bo, "maps": [], "tier": "S"}


def cfg(**over):
    c = copy.deepcopy(bt.ELO_DECAY)
    c.update({"inactivity": False, "return_k": False, "vrs_anchor": False, "k_scale": 1.0})
    c.update(over)
    return c


def history(decay, ms):
    h = bt.History()
    h.decay = decay
    for m in ms:
        h.add(m)
    return h


class InactivityMath(unittest.TestCase):
    def test_grace_then_half_life(self):
        self.assertEqual(bt.inactivity_decay(1700, 30, grace=30, half_life=120), 1700)
        self.assertAlmostEqual(bt.inactivity_decay(1700, 150, grace=30, half_life=120), 1600)
        self.assertAlmostEqual(bt.inactivity_decay(1300, 270, grace=30, half_life=120), 1450)
        self.assertEqual(bt.inactivity_decay(1700, None), 1700)

    def test_idle_team_decays_at_prediction_time_and_on_return(self):
        ms = [series("2026-01-01", "A", "B", "A"), series("2026-01-02", "A", "B", "A")]
        h = history(cfg(inactivity=True, inact_grace_days=30, inact_half_life_days=60), ms)
        top = h.elo["A"]
        h.clock = date(2026, 1, 20)                     # inside the grace period
        self.assertEqual(h.feature_elo("A"), top)
        h.clock = date(2026, 4, 2)                      # 90 days idle: one half-life past the grace
        self.assertAlmostEqual(h.feature_elo("A") - 1500, (top - 1500) / 2)
        self.assertEqual(h.elo["A"], top)               # the table is untouched until A plays
        h.add(series("2026-04-02", "A", "C", "C"))      # the decay is written back before the result
        self.assertLess(h.elo["A"], 1500 + (top - 1500) / 2)

    def test_off_is_the_shipped_elo(self):
        ms = [series("2026-01-01", "A", "B", "A"), series("2026-05-01", "A", "B", "B")]
        on, off = history(cfg(), ms), history(None, ms)
        self.assertEqual(dict(on.elo), dict(off.elo))
        off.clock = date(2026, 9, 1)
        self.assertEqual(off.feature_elo("A"), off.elo["A"])


class KCandidates(unittest.TestCase):
    def test_k_scale(self):
        a = history(cfg(k_scale=1.5), [series("2026-01-01", "A", "B", "A")])
        self.assertAlmostEqual(a.elo["A"] - 1500, 1.5 * 16)

    def test_return_k_boosts_only_the_returning_team(self):
        ms = [series("2026-01-01", "A", "B", "A"), series("2026-01-01", "C", "D", "C"),
              series("2026-01-03", "C", "D", "C"), series("2026-03-01", "A", "C", "C")]
        base = history(cfg(), ms)
        boost = history(cfg(return_k=True, return_k_gap_days=30, return_k_boost=1.0, return_k_series=1), ms)
        # A returns after 59 days, C after 57: both steps double in the last series
        self.assertAlmostEqual(boost.elo["A"] - 1516.0, 2 * (base.elo["A"] - 1516.0))
        boost2 = history(cfg(return_k=True, return_k_gap_days=60, return_k_boost=1.0, return_k_series=1), ms)
        self.assertAlmostEqual(boost2.elo["A"], base.elo["A"])     # 59 and 57 < 60: no boost


class VrsPointInTime(unittest.TestCase):
    SNAPS = [{"as_of": "2026-09-07", "published": "2026-09-08", "rows": [[1, 1900, "X", "A"], [5, 1500, "Y", "B"]]},
             {"as_of": "2026-10-05", "published": "2026-10-05", "rows": [[3, 1700, "X", "A"], [2, 1750, "Y", "B"]]}]

    def test_only_tables_published_before_the_day(self):
        self.assertIsNone(vrs_ref.snapshot_for("2026-09-08", self.SNAPS))       # published that day: not yet
        self.assertEqual(vrs_ref.snapshot_for("2026-09-09", self.SNAPS)["as_of"], "2026-09-07")
        self.assertEqual(vrs_ref.snapshot_for("2026-10-05", self.SNAPS)["as_of"], "2026-09-07")
        self.assertEqual(vrs_ref.snapshot_for("2026-10-06", self.SNAPS)["as_of"], "2026-10-05")

    def test_pool_ranks(self):
        s = self.SNAPS[1]
        self.assertEqual(vrs_ref.pool_ranks(s, ["A", "B", "Z"]), {"B": 1, "A": 2})
        self.assertEqual(vrs_ref.points(s, "A"), 1700)

    def test_real_snapshots_respect_publication(self):
        for s in vrs_ref.snapshots():
            self.assertGreaterEqual(s["published"], s["as_of"])


if __name__ == "__main__":
    unittest.main()
