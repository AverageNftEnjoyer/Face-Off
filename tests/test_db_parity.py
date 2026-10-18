"""The Elo parity gate (docs/postgres-migration.md, "Tests"): the model's
outputs from the Postgres copy of the data are exactly the outputs from the
JSON files. Live: skipped unless FACEOFF_PG_TESTS=1 and a DATABASE_URL is
configured; runs in a throwaway schema t_<random>, dropped afterwards (also
when setUpClass fails).

The scratch schema is migrated and loaded with both whole files
(queries.upsert_series). The same pipeline then runs twice, once with
FACEOFF_DATA_SOURCE unset (JSON) and once with FACEOFF_DATA_SOURCE=postgres and
FACEOFF_PG_SCHEMA=<scratch>:
  bt.load_matches(), bt.load_lower(), bt.read_lower();
  bt.build_dataset -> bt.select_eval(MIN_HISTORY) -> predictor.predict_match
  for EVERY eval row; the Elo / history state after the whole replay; the
  same at the candidate lower-tier weight (so the lower records really feed
  the Elo); walkforward.oof_picks over a small window.
Every match record, input, meta, prediction (the whole result dict) and the
Elo state must be equal with no tolerance: a type-strict deep comparison
(int vs float, key order, NaN only equal to NaN) plus a plain ==. A failure
names the first differing series and key.

Proof that the Postgres path was used (a silent fallback would make the gate
vacuous): queries.load_records is wrapped by a spy that records the schema
of each call; the switch must print "data source: postgres (...)" once per
call and no WARNING; the S/A records the model consumed must be the very
objects the spy returned (identity, not just equality); and a second test
tampers one row in the scratch schema and checks that the switch then falls
back to the JSON with a WARNING (and reads Postgres again once restored).
"""
import contextlib
import io
import json
import math
import os
import sys
import time
import unittest
import uuid
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402  (puts every code folder on sys.path)

import backtest as bt  # noqa: E402
import migrate  # noqa: E402
import pgconn  # noqa: E402
import predictor as pr  # noqa: E402
import queries  # noqa: E402
import walkforward  # noqa: E402

LIVE = os.environ.get("FACEOFF_PG_TESTS") == "1" and pgconn.configured()
OOF_SINCE = "2026-09-15"     # walk-forward picks window (about 90 picks, ~15 s per source)
MIN_EVAL = 200
N_UPSETS = 20
FILES = (("main", "matches.json"), ("lower", "matches_lower.json"))


def first_diff(a, b, path="$"):
    """None when a and b are identical in value and type (recursively), else
    a description of the first difference."""
    if type(a) is not type(b):
        return f"{path}: type {type(a).__name__} vs {type(b).__name__} ({a!r} vs {b!r})"
    if isinstance(a, dict):
        if list(a) != list(b):
            only_a, only_b = [k for k in a if k not in b], [k for k in b if k not in a]
            return f"{path}: keys differ (json only {only_a}, postgres only {only_b}, or order)"
        for k in a:
            d = first_diff(a[k], b[k], f"{path}[{k!r}]")
            if d:
                return d
        return None
    if isinstance(a, (list, tuple)):
        if len(a) != len(b):
            return f"{path}: length {len(a)} vs {len(b)}"
        for i, (x, y) in enumerate(zip(a, b)):
            d = first_diff(x, y, f"{path}[{i}]")
            if d:
                return d
        return None
    if isinstance(a, float) and math.isnan(a) and math.isnan(b):
        return None
    if a != b:
        return f"{path}: {a!r} != {b!r}"
    return None


def history_state(h):
    """Everything a History accumulates (Elo table, per-team games, veto
    evidence, map dates, lower-tier counts)."""
    return {"elo": dict(h.elo), "first_day": h.first_day, "clock": h.clock,
            "games": {t: g for t, g in sorted(h.games.items())},
            "map_last": dict(h.map_last), "map_dates": {k: v for k, v in sorted(h.map_dates.items())},
            "vseries": list(h.vseries), "vteam": {t: v for t, v in sorted(h.vteam.items())},
            "lower_n": {t: n for t, n in sorted(h.lower_n.items())}}


def pipeline():
    """The model's outputs from whatever source the environment selects."""
    out = {}
    t = time.time()
    matches = bt.load_matches()
    lower = bt.load_lower()
    out["matches"], out["lower"], out["read_lower"] = matches, lower, bt.read_lower()
    rows = bt.build_dataset(matches, lower)
    ev, excluded = bt.select_eval(rows, bt.MIN_HISTORY)
    out["n_rows"], out["excluded"], out["ev"] = len(rows), excluded, ev
    out["preds"] = [pr.predict_match(dict(r["input"])) for r in ev]
    out["state"] = history_state(bt.Replay(matches, lower).all())
    # the candidate lower-tier weight: the lower records then move the Elo
    with mock.patch.object(bt, "LOWER_TIER_ELO_WEIGHT", bt.LOWER_TIER_CANDIDATE_WEIGHT):
        lower_c = bt.load_lower()
        ev_c, _ = bt.select_eval(bt.build_dataset(matches, lower_c), bt.MIN_HISTORY)
        out["cand_ev"] = ev_c
        out["cand_preds"] = [pr.predict_match(dict(r["input"])) for r in ev_c]
        out["cand_state"] = history_state(bt.Replay(matches, lower_c).all())
    out["t_eval"] = time.time() - t
    t = time.time()
    out["oof"] = walkforward.oof_picks(since=OOF_SINCE)
    out["t_oof"] = time.time() - t
    return out


def winner_prob(r):
    """Pre-match Elo expectation of the eventual winner."""
    m, p = r["match"], r["meta"]["p_elo"]
    return p if m["winner"] == m["team_a"] else 1.0 - p


class TestFirstDiff(unittest.TestCase):
    """Offline: the gate's comparator is strict (so the gate cannot pass vacuously)."""

    def test_detects_every_kind_of_difference(self):
        self.assertIsNone(first_diff({"a": [1, 0.5, (2, "x")], "n": float("nan")},
                                     {"a": [1, 0.5, (2, "x")], "n": float("nan")}))
        cases = [({"p": 0.5}, {"p": 0.5000000000000001}, "$['p']: 0.5 != 0.5000000000000001"),
                 ({"p": 1}, {"p": 1.0}, "$['p']: type int vs float"),
                 ({"p": True}, {"p": 1}, "$['p']: type bool vs int"),
                 ({"a": 1, "b": 2}, {"b": 2, "a": 1}, "$: keys differ"),
                 ({"s": [0.1, 0.2]}, {"s": [0.1]}, "$['s']: length 2 vs 1"),
                 ([(1, 2)], [[1, 2]], "$[0]: type tuple vs list"),
                 ({"x": None}, {"x": 0}, "$['x']: type NoneType vs int")]
        for a, b, want in cases:
            d = first_diff(a, b)
            self.assertIsNotNone(d, (a, b))
            self.assertTrue(d.startswith(want), d)


@unittest.skipUnless(LIVE, "set FACEOFF_PG_TESTS=1 and DATABASE_URL to run the live database tests")
class TestEloParity(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.schema = "t_" + uuid.uuid4().hex[:12]
        cls.addClassCleanup(pgconn.drop_schema, cls.schema)
        t = time.time()
        conn = pgconn.connect(schema=cls.schema)
        try:
            migrate.migrate(conn)
            for source, name in FILES:
                with open(os.path.join(paths.DATA, name), encoding="utf-8") as f:
                    queries.upsert_series(conn, source, json.load(f))
                conn.commit()
        finally:
            conn.close()
        cls.t_load = time.time() - t

        env = {k: v for k, v in os.environ.items() if k not in ("FACEOFF_DATA_SOURCE", "FACEOFF_PG_SCHEMA")}
        real_load = queries.load_records
        cls.calls = []

        def spy(source, conn=None):
            recs = real_load(source, conn=conn)
            cls.calls.append({"source": source, "schema": pgconn.schema_name(), "records": recs})
            return recs

        cls.js_guard = mock.Mock(side_effect=AssertionError("the JSON run read postgres"))
        with mock.patch.dict(os.environ, env, clear=True), mock.patch.object(queries, "load_records", cls.js_guard):
            cls.js = pipeline()
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, dict(env, FACEOFF_DATA_SOURCE="postgres", FACEOFF_PG_SCHEMA=cls.schema),
                             clear=True), mock.patch.object(queries, "load_records", spy), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            cls.pg = pipeline()
        cls.pg_out, cls.pg_err = out.getvalue(), err.getvalue()

    # ------------------------------------------------------------ the source
    def test_postgres_path_was_really_used(self):
        self.js_guard.assert_not_called()     # the JSON run never touched the database
        calls = self.calls
        # load_matches (main) and read_lower (lower) in pipeline(), read_lower again through
        # load_lower at the candidate weight, load_matches in oof_picks' eval_rows
        self.assertEqual([c["source"] for c in calls], ["main", "lower", "lower", "main"])
        self.assertTrue(all(c["schema"] == self.schema for c in calls), [c["schema"] for c in calls])
        self.assertNotIn("WARNING", self.pg_err)
        lines = [l for l in self.pg_out.splitlines() if l.startswith("data source: postgres (")]
        self.assertEqual(len(lines), len(calls), self.pg_out)
        n_main = len(self.js["matches"])
        self.assertIn(f"data source: postgres ({n_main} main series, matches the JSON)", lines)
        self.assertIn(f"data source: postgres ({len(self.js['read_lower'])} lower series, matches the JSON)",
                      lines)
        # the model consumed the very objects Postgres returned (identity, not a JSON fallback)
        pg_ids = {id(r) for r in calls[0]["records"]}
        self.assertEqual(len(self.pg["matches"]), n_main)
        self.assertTrue(all(id(m) in pg_ids for m in self.pg["matches"]))
        self.assertTrue(all(id(r["match"]) in pg_ids for r in self.pg["ev"]))
        print(f"\n  parity: postgres source used ({len(calls)} load_records calls on {self.schema}); "
              f"load {self.t_load:.1f}s", file=sys.stderr)

    def test_tampered_row_falls_back_to_the_json(self):
        conn = pgconn.connect(schema=self.schema)
        try:
            with conn.cursor() as cur:
                cur.execute("SELECT series_id, event FROM series WHERE source = 'main' ORDER BY ord LIMIT 1")
                sid, event = cur.fetchone()
                cur.execute("UPDATE series SET event = %s WHERE series_id = %s", ((event or "") + " (tampered)", sid))
            conn.commit()
            env = dict(FACEOFF_DATA_SOURCE="postgres", FACEOFF_PG_SCHEMA=self.schema)
            out, err = io.StringIO(), io.StringIO()
            with mock.patch.dict(os.environ, env), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                got = bt.load_matches()
            self.assertIn("WARNING data source: postgres main series differ from the JSON", err.getvalue())
            self.assertNotIn("data source: postgres (", out.getvalue())
            self.assertIsNone(first_diff(self.js["matches"], got))
        finally:
            with conn.cursor() as cur:
                cur.execute("UPDATE series SET event = %s WHERE series_id = %s", (event, sid))
            conn.commit()
            conn.close()
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, env), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            bt.load_matches()
        self.assertIn("data source: postgres (", out.getvalue())
        self.assertNotIn("WARNING", err.getvalue())

    # ------------------------------------------------------------ the gate
    def assert_rows_identical(self, js_ev, pg_ev, js_preds, pg_preds, label):
        self.assertEqual(len(js_ev), len(pg_ev), label)
        self.assertEqual(len(js_preds), len(js_ev), label)
        for i, (a, b) in enumerate(zip(js_ev, pg_ev)):
            sid = a["match"].get("match_id")
            for key in ("match", "input", "meta"):
                d = first_diff(a[key], b[key], key)
                self.assertIsNone(d, f"{label}: series {sid} ({a['match']['date']}, #{i}) differs at {d}")
            d = first_diff(js_preds[i], pg_preds[i], "prediction")
            self.assertIsNone(d, f"{label}: series {sid} ({a['match']['date']}, #{i}) differs at {d}")
        self.assertTrue(js_ev == pg_ev and js_preds == pg_preds, label)

    def test_every_eval_prediction_is_identical(self):
        js, pg = self.js, self.pg
        self.assertGreaterEqual(len(js["ev"]), MIN_EVAL)
        self.assertEqual((js["n_rows"], js["excluded"]), (pg["n_rows"], pg["excluded"]))
        self.assertIsNone(first_diff(js["matches"], pg["matches"], "matches"))
        self.assertIsNone(first_diff(js["lower"], pg["lower"], "load_lower"))
        self.assertIsNone(first_diff(js["read_lower"], pg["read_lower"], "read_lower"))
        self.assertGreater(len(js["read_lower"]), 1000)
        self.assert_rows_identical(js["ev"], pg["ev"], js["preds"], pg["preds"], "shipped")

        # known upsets: the 20 eval series whose winner had the lowest pre-match Elo expectation
        upsets = sorted(js["ev"], key=lambda r: (winner_prob(r), r["match"]["match_id"]))[:N_UPSETS]
        self.assertTrue(all(winner_prob(r) < 0.5 for r in upsets))
        compared = {r["match"]["match_id"] for r in pg["ev"]}
        ups = [r["match"]["match_id"] for r in upsets]
        self.assertTrue(set(ups) <= compared)
        keys = sorted(js["preds"][0])
        self.assertIn("series_probs_exact", keys)
        self.assertIn("confidence_interval", keys)
        print(f"\n  parity: {len(js['ev'])} eval series (of {js['n_rows']}) identical, {len(keys)} result keys "
              f"each; upsets included: {', '.join(f'{u} ({winner_prob(r):.3f})' for u, r in zip(ups, upsets))}; "
              f"eval {js['t_eval']:.1f}s json / {pg['t_eval']:.1f}s postgres", file=sys.stderr)

    def test_elo_state_is_identical(self):
        d = first_diff(self.js["state"], self.pg["state"], "history")
        self.assertIsNone(d, d)
        self.assertEqual(self.js["state"], self.pg["state"])
        self.assertGreater(len(self.js["state"]["elo"]), 50)

    def test_candidate_lower_weight_is_identical(self):
        js, pg = self.js, self.pg
        self.assertGreater(sum(js["cand_state"]["lower_n"].values()), 1000)   # the lower records moved the Elo
        self.assertNotEqual(js["cand_state"]["elo"], js["state"]["elo"])
        d = first_diff(js["cand_state"], pg["cand_state"], "history")
        self.assertIsNone(d, d)
        self.assert_rows_identical(js["cand_ev"], pg["cand_ev"], js["cand_preds"], pg["cand_preds"], "candidate")

    def test_walkforward_picks_are_identical(self):
        js, pg = self.js["oof"], self.pg["oof"]
        self.assertGreater(len(js), 50)
        for i, (a, b) in enumerate(zip(js, pg)):
            d = first_diff(a, b, "pick")
            self.assertIsNone(d, f"walk-forward pick {a.get('match_id')} (#{i}) differs at {d}")
        self.assertEqual(js, pg)
        print(f"\n  parity: {len(js)} walk-forward picks since {OOF_SINCE} identical; "
              f"{self.js['t_oof']:.1f}s json / {self.pg['t_oof']:.1f}s postgres", file=sys.stderr)


if __name__ == "__main__":
    unittest.main()
