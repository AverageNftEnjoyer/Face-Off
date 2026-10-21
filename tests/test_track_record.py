"""Tests for the track-record data the viewer carries (viewer/build_viewer.py):
the Elo-only baseline on every pre-match call and the track_payload block.
Team, event and map names here are test data.

Run from the repo root:  python -m unittest tests.test_track_record
"""
import os
import sys
import unittest
from datetime import date

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402,F401  (puts every code folder on sys.path)

import backtest as bt  # noqa: E402
import build_viewer as bv  # noqa: E402
import events as E  # noqa: E402

MAPS = ["M1", "M2", "M3", "M4", "M5", "M6", "M7"]


def series(day, a, b, winner, i):
    """One finished BO3 series: the winner takes two maps."""
    loser = b if winner == a else a
    return {"id": i, "date": day, "team_a": a, "team_b": b, "winner": winner, "best_of": 3,
            "event": "Test Cup", "tier": "S",
            "maps": [{"map": MAPS[i % 7], "winner": winner}, {"map": MAPS[(i + 1) % 7], "winner": loser},
                     {"map": MAPS[(i + 2) % 7], "winner": winner}]}


def history():
    ms, i = [], 0
    for d in range(1, 21):
        for a, b, w in (("TA", "TB", "TA"), ("TB", "TC", "TB"), ("TC", "TA", "TA")):
            ms.append(series(f"2026-01-{d:02d}", a, b, w, i))
            i += 1
    return ms


class TestEloBaseline(unittest.TestCase):
    def setUp(self):
        bv.VD_JOBS.clear()

    def tearDown(self):
        bv.VD_JOBS.clear()

    def test_match_call_carries_point_in_time_elo_expectation(self):
        day = date(2026, 1, 21)
        tl = bv.Timeline(history() + [series("2026-01-21", "TA", "TB", "TB", 999)])
        h = tl.at(day)
        out = bv.predict(h, "TA", "TB", day, elo=True)
        # the baseline is backtest's elo_only number from the same pre-match state ...
        _, meta = h.features({"team_a": "TA", "team_b": "TB", "date": day.isoformat(), "event_title": None})
        self.assertEqual(out["q"], meta["p_elo"])
        self.assertEqual(out["q"], bt.elo_expected(h.feature_elo("TA"), h.feature_elo("TB")))
        # ... which never sees the day's own result: the same call without that
        # series in the data is identical
        bv.VD_JOBS.clear()
        clean = bv.predict(bv.Timeline(history()).at(day), "TA", "TB", day, elo=True)
        self.assertEqual(out["q"], clean["q"])
        self.assertEqual(out["p"], clean["p"])
        # and agrees with the rounded pre-match Elo the page also shows
        ea, eb = out["e"]
        self.assertAlmostEqual(out["q"], bt.elo_expected(ea, eb), delta=0.002)


class TestMatchIds(unittest.TestCase):
    """The page keys every call by match id: two events must never share one."""

    @staticmethod
    def event(slug_, start, n):
        p = slug_[:E.ID_PREFIX_LEN]
        return {"slug": slug_, "start": start, "matches": [{"id": f"{p}-{i}"} for i in range(1, n + 1)]}

    def test_clashing_prefixes_get_full_slugs_others_untouched(self):
        long = "x" * E.ID_PREFIX_LEN
        a, b = self.event(long + "-one", "2026-01-01", 3), self.event(long + "-two", "2027-01-01", 2)
        c = self.event("short-event", "2026-03-01", 2)
        E.dedupe_match_ids([a, b, c])
        ids = [m["id"] for e in (a, b, c) for m in e["matches"]]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual([m["id"] for m in a["matches"]], [f"{long}-one-{i}" for i in (1, 2, 3)])
        self.assertEqual([m["id"] for m in c["matches"]], ["short-event-1", "short-event-2"])


if __name__ == "__main__":
    unittest.main()
