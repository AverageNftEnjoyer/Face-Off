"""db/backfill.py against a real Postgres, in a throwaway schema t_<random>
(FACEOFF_PG_SCHEMA for the run, dropped afterwards even on failure).
Skipped unless FACEOFF_PG_TESTS=1 and a DATABASE_URL is configured.

Window: --since 2026-08-01 (three month chunks to the newest series). The
walk-forward picks are computed once per class and served to backfill from
a patched walkforward.oof_picks (they are deterministic; the math has its
own tests in test_db_backfill.py).

Covers: backfill twice = zero diff (second run writes nothing, report
clean, Postgres counts == JSON); chunk resume: the 2nd month fails after
writing (series and predictions), the 1st month stays committed, the
failed one leaves nothing, a re-run fills only the gap, no duplicates.
"""
import contextlib
import io
import os
import sys
import unittest
import uuid
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402  (puts every code folder on sys.path)

import backfill  # noqa: E402
import pgconn  # noqa: E402
import queries  # noqa: E402
import walkforward  # noqa: E402

LIVE = os.environ.get("FACEOFF_PG_TESTS") == "1" and pgconn.configured()
SINCE = "2026-08-01"


@unittest.skipUnless(LIVE, "set FACEOFF_PG_TESTS=1 and DATABASE_URL to run the live database tests")
class LiveBackfill(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.picks = walkforward.oof_picks(since=SINCE)
        cls.files = backfill.load_files()

    def setUp(self):
        self.schema = "t_" + uuid.uuid4().hex[:12]
        self.addCleanup(pgconn.drop_schema, self.schema)
        env = mock.patch.dict(os.environ, {"FACEOFF_PG_SCHEMA": self.schema})
        env.start()
        self.addCleanup(env.stop)
        picks = self.picks
        oof = mock.patch.object(backfill.walkforward, "oof_picks",
                                lambda since=None, until=None, **kw: [p for p in picks if backfill._inside(
                                    p["date"], since, until)])
        oof.start()
        self.addCleanup(oof.stop)

    def backfill(self, *argv):
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            code, rep = backfill.run(backfill.parse_args(["--since", SINCE] + list(argv)))
        return code, rep

    def entry(self, rep, table, source):
        return next(e for e in rep["entries"] if (e["table"], e["source"]) == (table, source))

    def json_counts(self, lo=SINCE, hi=None):
        out = {}
        for s, recs in self.files.items():
            rs = [r for r in recs if backfill._inside(r["date"], lo, hi)]
            out[f"series.{s}"] = len(rs)
            out[f"maps.{s}"] = sum(len(r["maps"]) for r in rs)
        out["predictions"] = sum(1 for p in self.picks if backfill._inside(p["date"], lo, hi))
        return out

    def pg_counts(self, lo=SINCE, hi=None):
        conn = pgconn.connect(schema=self.schema)
        try:
            c = queries.window_counts(lo, hi, backfill.MODEL_VERSION, conn=conn)
            c["total"] = queries.table_counts(conn)
            return c
        finally:
            conn.close()

    def assert_clean(self, rep):
        self.assertEqual(rep["failed_chunks"], [])
        for e in rep["entries"]:
            self.assertEqual(e["mismatches"], 0, e)
            if e["table"] != "player_map_stats":
                self.assertEqual(e["json"], e["postgres"], e)

    def test_backfill_twice_is_zero_diff(self):
        code, rep = self.backfill()
        self.assertEqual(code, 0)
        self.assert_clean(rep)
        jc = self.json_counts()
        self.assertGreater(jc["predictions"], 50)
        for s in ("main", "lower"):
            self.assertEqual(self.entry(rep, "series", s)["writes"]["inserted"], jc[f"series.{s}"])
            self.assertEqual(self.entry(rep, "maps", s)["writes"]["inserted"], jc[f"maps.{s}"])
        self.assertEqual(self.entry(rep, "predictions", "walkforward")["writes"]["inserted"], jc["predictions"])

        code, rep = self.backfill()
        self.assertEqual(code, 0)
        self.assert_clean(rep)
        for e in rep["entries"]:
            w = e["writes"] or {}
            self.assertEqual((w.get("inserted", 0), w.get("updated", 0), w.get("deleted", 0)), (0, 0, 0), e)
        pc = self.pg_counts()
        for k, v in jc.items():
            self.assertEqual(pc[k], v, k)
        # nothing outside the window was written
        self.assertEqual(pc["total"]["series"], jc["series.main"] + jc["series.lower"])

        # a dry run of the same window reports nothing to change and writes nothing
        code, rep = self.backfill("--dry-run")
        self.assertEqual(code, 0)
        self.assertTrue(all(sum((e["writes"] or {}).get(k, 0) for k in ("inserted", "updated", "deleted")) == 0
                            for e in rep["entries"]))

    def test_chunk_resume_after_a_forced_failure(self):
        real_series, real_preds = queries.upsert_series, queries.record_predictions
        calls = {"series": 0, "preds": 0}

        def series_then_fail(conn, source, records, date_from=None, date_to=None):
            res = real_series(conn, source, records, date_from, date_to)     # writes, then dies mid-chunk
            if source == "main":
                calls["series"] += 1
                if calls["series"] == 2:
                    raise RuntimeError("forced failure in the 2nd month")
            return res

        def preds_then_fail(rows, conn=None):
            res = real_preds(rows, conn=conn)
            calls["preds"] += 1
            if calls["preds"] == 2:
                raise RuntimeError("forced failure in the 2nd month")
            return res

        with mock.patch.object(queries, "upsert_series", series_then_fail), \
                mock.patch.object(queries, "record_predictions", preds_then_fail):
            code, rep = self.backfill("--table", "series", "predictions")
        self.assertEqual(code, 1)
        self.assertEqual([f["chunk"] for f in rep["failed_chunks"]],
                         ["series+maps main 2026-09", "predictions 2026-09"])
        aug, sep, octo = ("2026-08-01", "2026-08-31"), ("2026-09-01", "2026-09-30"), ("2026-10-01", None)
        for lo, hi in (aug, octo):            # committed around the failure
            jc, pc = self.json_counts(lo, hi), self.pg_counts(lo, hi)
            for k in ("series.main", "maps.main", "series.lower", "maps.lower", "predictions"):
                self.assertEqual(pc[k], jc[k], (lo, k))
        pc = self.pg_counts(*sep)             # the failed chunk left nothing partial
        self.assertEqual((pc["series.main"], pc["maps.main"], pc["predictions"]), (0, 0, 0))
        self.assertEqual(pc["series.lower"], self.json_counts(*sep)["series.lower"])   # other source's chunk fine

        code, rep = self.backfill("--table", "series", "predictions")
        self.assertEqual(code, 0)
        self.assert_clean(rep)
        jsep = self.json_counts(*sep)
        self.assertEqual(self.entry(rep, "series", "main")["writes"]["inserted"], jsep["series.main"])
        self.assertEqual(self.entry(rep, "series", "lower")["writes"]["inserted"], 0)
        self.assertEqual(self.entry(rep, "predictions", "walkforward")["writes"]["inserted"], jsep["predictions"])
        jc, pc = self.json_counts(), self.pg_counts()
        for k, v in jc.items():
            self.assertEqual(pc[k], v, k)
        self.assertEqual(pc["total"]["series"], jc["series.main"] + jc["series.lower"])   # no duplicates
        self.assertEqual(pc["total"]["predictions"], jc["predictions"])


if __name__ == "__main__":
    unittest.main()
