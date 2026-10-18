"""db/backfill.py offline: argument parsing, the window and its month chunks,
a dry run with no database, the predictions row mapping, and the
walkforward refactor (run() and oof_picks() share one fold loop).

The full-data identity proof (run() before vs after the refactor, 84 s) is
not repeated here: these tests run run() and oof_picks() on a 260-row slice
of the real eval rows that crosses SHIPPED_FIT_END, and check that
oof_picks reproduces run()'s wf_fit OOF metrics exactly.
"""
import contextlib
import io
import json
import os
import sys
import unittest
from datetime import date, timedelta
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402  (puts every code folder on sys.path)

import backfill  # noqa: E402
import pgconn  # noqa: E402
import queries  # noqa: E402
import walkforward as wf  # noqa: E402


def files():
    return backfill.load_files()


class TestArguments(unittest.TestCase):
    def test_defaults(self):
        a = backfill.parse_args([])
        self.assertEqual(a.tables, list(backfill.TABLES))
        self.assertFalse(a.dry_run or a.all)
        self.assertIsNone(a.report)

    def test_tables_keep_run_order(self):
        self.assertEqual(backfill.parse_args(["--table", "predictions", "series"]).tables, ["series", "predictions"])
        self.assertEqual(backfill.parse_args(["--table", "maps", "--table", "player_map_stats"]).tables,
                         ["maps", "player_map_stats"])

    def test_bad_combinations_exit(self):
        for argv in (["--month", "2026-01", "--all"], ["--month", "2026-01", "--since", "2026-01-01"],
                     ["--all", "--until", "2026-01-01"], ["--since", "2026-02-01", "--until", "2026-01-01"],
                     ["--month", "2026-13"], ["--since", "2026-02-30"], ["--table", "nope"]):
            with self.subTest(argv=argv), contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit):
                    backfill.parse_args(argv)


class TestWindow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.files = files()
        cls.newest = max(r["date"] for r in cls.files["main"])
        dates = [r["date"] for recs in cls.files.values() for r in recs]
        cls.first, cls.last = min(dates), max(dates)

    def w(self, *argv):
        return backfill.window(backfill.parse_args(list(argv)), self.files)

    def test_default_is_90_days_to_the_newest_main_series(self):
        lo, hi, full = self.w()
        self.assertEqual(hi, self.newest)
        self.assertEqual(date.fromisoformat(hi) - date.fromisoformat(lo), timedelta(days=89))
        self.assertFalse(full)

    def test_month_all_and_open_ends(self):
        self.assertEqual(self.w("--month", "2024-02"), ("2024-02-01", "2024-02-29", False))
        self.assertEqual(self.w("--all"), (self.first, self.last, True))
        self.assertEqual(self.w("--since", "2025-01-05"), ("2025-01-05", self.last, False))
        self.assertEqual(self.w("--until", "2025-01-05"), (self.first, "2025-01-05", False))

    def test_month_chunks(self):
        self.assertEqual(backfill.month_chunks("2026-07-20", "2026-10-17"),
                         [("2026-07-20", "2026-07-31"), ("2026-08-01", "2026-08-31"),
                          ("2026-09-01", "2026-09-30"), ("2026-10-01", "2026-10-17")])
        self.assertEqual(backfill.month_chunks("2025-12-31", "2026-01-01"),
                         [("2025-12-31", "2025-12-31"), ("2026-01-01", "2026-01-01")])
        self.assertEqual(backfill.month_chunks("2026-03-05", "2026-03-05"), [("2026-03-05", "2026-03-05")])
        chunks = backfill.month_chunks(self.first, self.last)
        self.assertEqual(chunks[0][0], self.first)
        self.assertEqual(chunks[-1][1], self.last)
        for (_, hi), (lo, _) in zip(chunks, chunks[1:]):      # contiguous, no gap or overlap
            self.assertEqual(date.fromisoformat(hi) + timedelta(days=1), date.fromisoformat(lo))

    def test_full_history_chunks_are_open_ended(self):
        chunks = backfill.month_chunks("2026-01-10", "2026-03-04")
        self.assertEqual(backfill.chunk_bounds(chunks, 0, True), (None, "2026-01-31"))
        self.assertEqual(backfill.chunk_bounds(chunks, 1, True), ("2026-02-01", "2026-02-28"))
        self.assertEqual(backfill.chunk_bounds(chunks, 2, True), ("2026-03-01", None))
        self.assertEqual(backfill.chunk_bounds(chunks, 0, False), ("2026-01-10", "2026-01-31"))


class TestDryRunWithoutDatabase(unittest.TestCase):
    def test_reports_json_counts_and_exits_0(self):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, {"DATABASE_URL": ""}), \
                mock.patch.object(pgconn, "ENV_FILE", os.path.join(paths.ROOT, "no-such.env")), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            self.assertFalse(pgconn.configured())
            code = backfill.main(["--dry-run", "--month", "2026-09", "--table", "series", "player_map_stats"])
        self.assertEqual(code, 0)
        text = out.getvalue()
        self.assertIn("no database", text)
        self.assertIn("result: OK", text)
        f = files()
        for source in ("main", "lower"):
            recs = [r for r in f[source] if r["date"].startswith("2026-09")]
            n_maps = sum(len(r["maps"]) for r in recs)
            self.assertRegex(text, rf"series\s+{source}\s+{len(recs)}\s+-")
            self.assertRegex(text, rf"maps\s+{source}\s+{n_maps}\s+-")
        self.assertIn("no source carries per-player K-D yet", text)

    def test_real_run_without_database_fails(self):
        with mock.patch.dict(os.environ, {"DATABASE_URL": ""}), \
                mock.patch.object(pgconn, "ENV_FILE", os.path.join(paths.ROOT, "no-such.env")), \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(backfill.main(["--month", "2026-09", "--table", "series"]), 2)


class TestRowsAndCompare(unittest.TestCase):
    PICK = {"match_id": "abc123abc123", "date": "2026-09-01", "event": "E", "team_a": "A", "team_b": "B",
            "best_of": 3, "p": 0.61, "interval": [0.5, 0.7], "scoreline": "2-1", "p_elo": 0.58,
            "winner": "B", "actual_scoreline": "1-2", "block": "2026-08-01"}

    def test_prediction_rows(self):
        (r,) = backfill.prediction_rows([self.PICK])
        self.assertEqual(set(r), set(queries.PRED_COLS))
        self.assertEqual((r["series_id"], r["model_version"], r["source"], r["predicted_prob"], r["interval_lo"],
                          r["interval_hi"], r["elo_prob"], r["actual_winner"], r["actual_scoreline"]),
                         ("abc123abc123", f"walkforward-{wf.SHIPPED_FIT_END}", "walkforward", 0.61, 0.5, 0.7,
                          0.58, "B", "1-2"))

    def test_compare_series_finds_every_kind(self):
        recs = [r for r in files()["main"] if r["date"].startswith("2026-09")][:5]
        pg = json.loads(json.dumps(recs))
        self.assertEqual(backfill.compare_series(recs, pg), ([], []))
        pg[0]["winner"] = "X"
        pg[1]["maps"] = pg[1]["maps"][:-1]
        gone = pg.pop(2)
        s_mm, m_mm = backfill.compare_series(recs, pg)
        kinds = {(m["id"], m["kind"]) for m in s_mm}
        self.assertIn((recs[0]["match_id"], "field diff"), kinds)
        self.assertIn((gone["match_id"], "missing in postgres"), kinds)
        self.assertIn(recs[1]["match_id"], {m["id"] for m in m_mm})
        self.assertIn("record order differs from file order",
                      [m["kind"] for m in backfill.compare_series(recs, pg[::-1])[0]])


class TestWalkforwardSharedFolds(unittest.TestCase):
    """run() and oof_picks() on a slice: same folds, same probabilities."""

    @classmethod
    def setUpClass(cls):
        ev = wf.eval_rows()
        k = next(i for i, r in enumerate(ev) if r["match"]["date"] > wf.SHIPPED_FIT_END)
        cls.small = ev[k - 200:k + 60]

    def test_oof_picks_reproduce_run(self):
        calls = []
        real = wf.fold_fits

        def spy(*a, **kw):
            calls.append(kw.get("want") is None)
            return real(*a, **kw)
        with mock.patch.object(wf, "eval_rows", lambda: self.small), mock.patch.object(wf, "fold_fits", spy):
            rep = wf.run(200, 30, verbose=False)
            picks = wf.oof_picks(200, 30)
            late = wf.oof_picks(200, 30, since=picks[30]["date"])
        self.assertEqual(calls, [True, False, False])        # both go through the one fold loop
        self.assertEqual(len(picks), rep["n_oof"])
        self.assertEqual([p["date"] for p in picks][0], rep["oof_range"][0])
        ys = [1 if p["winner"] == p["team_a"] else 0 for p in picks]
        self.assertEqual(wf.metrics([p["p"] for p in picks], ys), rep["oof"]["wf_fit"])
        self.assertEqual(wf.metrics([p["p_elo"] for p in picks], ys), rep["oof"]["elo_only"])
        self.assertEqual(late, [p for p in picks if p["date"] >= picks[30]["date"]])
        for p in picks:
            self.assertEqual(p["best_of"], 3)
            self.assertIn(p["scoreline"], ("2-0", "2-1", "1-2", "0-2"))
            self.assertLessEqual(p["interval"][0], p["interval"][1])

    def test_defaults_match_main(self):
        self.assertEqual((wf.MIN_TRAIN, wf.BLOCK_DAYS), (400, 91))
        import inspect
        sig = inspect.signature(wf.oof_picks).parameters
        self.assertEqual((sig["min_train"].default, sig["block_days"].default), (wf.MIN_TRAIN, wf.BLOCK_DAYS))


if __name__ == "__main__":
    unittest.main()
