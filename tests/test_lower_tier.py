"""Lower-tier results (data/matches_lower.json): history order and weight
(backtest.py), team-page labelling (viewer/build_viewer.py), the daily refresh
step (pipeline/lower_refresh.py) and its failure handling. Everything is
SYNTHETIC: made-up teams, temporary files, no network."""
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from datetime import date
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402,F401  (puts every code folder on sys.path)

import backtest as bt  # noqa: E402
import daily_refresh as dr  # noqa: E402
import lower_refresh as LR  # noqa: E402


def sa(i, d, a, b, w=None, bo=3):
    return {"id": i, "match_id": f"{i:012x}", "date": d, "event": "Alpha Cup", "team_a": a, "team_b": b,
            "winner": w or a, "best_of": bo, "maps": [], "event_page": "Alpha Cup", "tier": "S"}


def lo(i, d, a, b, w=None, tier="B", kind="main", bo=3):
    return {"id": ("L", i), "match_id": f"{1000 + i:012x}", "date": d, "event": "Beta Open", "team_a": a,
            "team_b": b, "winner": w or a, "best_of": bo, "maps": [], "event_page": "Beta Open",
            "tier": tier, "kind": kind}


class WeightCase(unittest.TestCase):
    def setUp(self):
        self.saved = (bt.LOWER_TIER_ELO_WEIGHT, bt.LOWER_TIER_MODE)

    def tearDown(self):
        bt.LOWER_TIER_ELO_WEIGHT, bt.LOWER_TIER_MODE = self.saved


class TestHistory(WeightCase):
    def season(self):
        top = [sa(0, "2026-01-01", "Ant", "Bee"), sa(1, "2026-01-02", "Cat", "Dog"),
               sa(2, "2026-01-05", "Ant", "Cat"), sa(3, "2026-01-06", "Bee", "Dog")]
        low = [lo(0, "2026-01-03", "Ant", "Eel"), lo(1, "2026-01-05", "Ant", "Fox"),
               lo(2, "2026-01-05", "Eel", "Fox")]
        return top, low


    def test_weight_zero_is_off(self):
        bt.LOWER_TIER_ELO_WEIGHT = 0.0
        h = bt.History()
        self.assertFalse(h.add_lower(lo(0, "2026-01-03", "Ant", "Eel")))
        self.assertNotIn("Ant", h.elo)
        top, low = self.season()
        strip = lambda rows: [(r["input"], r["meta"]) for r in rows]  # noqa: E731
        self.assertEqual(strip(bt.build_dataset(top, low)), strip(bt.build_dataset(top)))
        self.assertEqual(bt.load_lower(), [])                 # off: nothing loaded for the history


    def test_replay_matches_build_dataset(self):
        bt.LOWER_TIER_ELO_WEIGHT = 0.25
        top, low = self.season()
        h = bt.Replay(top, low).until(date(2026, 1, 6))
        rows = {r["match"]["id"]: r for r in bt.build_dataset(top, low)}
        self.assertAlmostEqual(h.elo["Bee"], rows[3]["meta"]["elo_a"])
        self.assertAlmostEqual(h.elo["Dog"], rows[3]["meta"]["elo_b"])
        steps = []
        bt.Replay(top, low, on_step=lambda hh, m, is_low: steps.append((m["id"], is_low))).all()
        self.assertEqual(steps, [(0, False), (1, False), (("L", 0), True), (2, False), (("L", 1), True),
                                 (("L", 2), True), (3, False)])


class TestReadLower(unittest.TestCase):
    def test_malformed_records_skipped_and_missing_file_empty(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "l.json")
            recs = [lo(0, "2026-01-03", "Ant", "Eel"), {"date": "bad", "team_a": "A", "team_b": "B", "winner": "A"},
                    dict(lo(1, "2026-01-02", "Ant", "Fox"), winner="Nobody"), lo(2, "2026-01-01", "Cat", "Eel")]
            with open(p, "w", encoding="utf-8") as f:
                json.dump(recs, f)
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                got = bt.read_lower(p)
                none = bt.read_lower(os.path.join(d, "missing.json"))
            self.assertEqual([m["id"] for m in got], [("L", 3), ("L", 0)])    # date order, bad ones out
            self.assertIn("2 malformed", err.getvalue())
            self.assertEqual(none, [])
            self.assertIn("WARNING", err.getvalue())


class TestRefreshStep(unittest.TestCase):
    def test_refresh_failure_is_a_warning(self):
        for exc in (RuntimeError("boom"), SystemExit("offline: 3 team codes not in cache")):
            def bad():
                raise exc
            err, out = io.StringIO(), io.StringIO()
            saved = list(dr.STEP_ERRORS)
            try:
                with contextlib.redirect_stderr(err), contextlib.redirect_stdout(out):
                    got = dr.refresh_lower(run=bad)
            finally:
                dr.STEP_ERRORS[:] = saved      # the recorded error must not leak into other tests
            self.assertIsNone(got)
            self.assertIn("WARNING lower tier: refresh skipped", err.getvalue())


    def _run(self, records, old):
        with tempfile.TemporaryDirectory() as d:
            out = os.path.join(d, "matches_lower.json")
            with open(out, "w", encoding="utf-8") as f:
                json.dump(old, f)
            import collect_liquipedia as C
            with mock.patch.object(LR, "discover_events", return_value=([], [])), \
                    mock.patch.object(LR, "discover_qualifiers", return_value=[]), \
                    mock.patch.object(LR, "refresh_live", return_value=([], [], [])), \
                    mock.patch.object(LR, "write_titles", return_value=0), \
                    mock.patch.object(LR.lpfetch, "_THROTTLED", [False]), \
                    mock.patch.object(C, "build_lower", return_value=records), \
                    contextlib.redirect_stdout(io.StringIO()):
                rep = LR.run(today=date(2026, 1, 10), out_path=out)
            with open(out, encoding="utf-8") as f:
                return rep, json.load(f)

    @staticmethod
    def plain(m):
        return {k: v for k, v in m.items() if k != "id"}


    def test_bad_schema_keeps_the_old_file(self):
        old = [self.plain(lo(0, "2026-01-03", "Ant", "Eel"))]
        bad = old + [dict(self.plain(lo(1, "2026-01-04", "Ant", "Fox")), winner="Nobody")]
        rep, got = self._run(bad, old)
        self.assertEqual(got, old)
        self.assertIn("schema check", rep["warnings"][0])

    def test_collapse_keeps_the_old_file(self):
        old = [self.plain(lo(i, "2026-01-03", f"T{i}", "Eel")) for i in range(100)]
        rep, got = self._run(old[:50], old)
        self.assertEqual(got, old)
        self.assertIn("unchanged", rep["warnings"][0])


if __name__ == "__main__":
    unittest.main()
