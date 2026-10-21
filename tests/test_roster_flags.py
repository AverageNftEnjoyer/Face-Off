"""Unit tests for roster_flags.py (display-only roster caution flags).

All fixtures are SYNTHETIC (made-up teams and players); nothing is written to data/.
"""
import os
import sys
import unittest
from datetime import date, timedelta

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402,F401  (puts every code folder on sys.path)
import lineup_features as LF  # noqa: E402
import roster_flags as RF  # noqa: E402

OLD = ["o1", "o2", "o3", "o4", "o5"]
TWO_NEW = ["o1", "o2", "o3", "n1", "n2"]
ONE_NEW = ["o1", "o2", "o3", "o4", "n1"]
START = date(2025, 3, 1)


def day(i):
    return (START + timedelta(days=i)).isoformat()


def season(fives):
    """SYNTHETIC: Alpha plays Bravo on day i with fives[i] (index 0 = day 0)."""
    matches, lineups = [], {}
    for i, f in enumerate(fives):
        matches.append({"date": day(i), "team_a": "Alpha", "team_b": "Bravo"})
        if f is not None:
            lineups[f"{day(i)}|Alpha|Bravo"] = {"a": f, "b": ["b1", "b2", "b3", "b4", "b5"]}
    return matches, lineups


def flagger(matches, lineups, overrides=(), events=None):
    return RF.Flagger(LF.team_history(matches, lineups, list(overrides)), events=events or {},
                      played=RF.series_dates(matches))


class LineupChange(unittest.TestCase):
    def setUp(self):
        # 12 series with the old five, then the change on day 12
        self.fives = [OLD] * 12 + [TWO_NEW] * 4

    def test_point_in_time(self):
        """The change played on day 12 is invisible to day 12 and seen from day 13."""
        f = flagger(*season(self.fives))
        self.assertEqual(f.flags("Alpha", day(12)), [])
        got = f.flags("Alpha", day(13))
        self.assertEqual(len(got), 1)
        self.assertEqual(got[0]["k"], "change")
        self.assertEqual(got[0]["since"], day(12))
        self.assertIn("2 new players in the last 1 series", got[0]["r"])


    def test_future_rows_cannot_change_a_day(self):
        """Scramble check: anything dated >= D (more series, a later reversal,
        a different five) leaves the flags for D unchanged."""
        base = flagger(*season(self.fives)).flags("Alpha", day(14))
        for tail in ([OLD] * 6, [ONE_NEW] * 6, [None] * 6):
            ms, lu = season(self.fives + tail)
            self.assertEqual(flagger(ms, lu).flags("Alpha", day(14)), base)
        ms, lu = season(self.fives[:14] + [OLD] * 2)   # day 14 and 15 rewritten
        self.assertEqual(flagger(ms, lu).flags("Alpha", day(14)), base)


class DisplayOnly(unittest.TestCase):
    def test_engine_never_reads_flags(self):
        """The flags are attached after the predictions; no model module imports them."""
        for name in ("predictor.py", "backtest.py", "veto.py", "lineup_features.py"):
            with open(os.path.join(ROOT, "model", name), encoding="utf-8") as fh:
                src = fh.read()
                self.assertNotIn("import roster_flags", src, name)
                self.assertNotIn("from roster_flags", src, name)


if __name__ == "__main__":
    unittest.main()
