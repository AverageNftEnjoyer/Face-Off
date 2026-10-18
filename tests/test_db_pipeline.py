"""The Postgres pipeline integration: the model source switch in
model/backtest.py and the dual-write db/pgsync.py.

Offline (always run): the default (env unset) path of load_matches /
read_lower is today's JSON path and imports no db/ module; postgres mode with
a dead URL falls back to the JSON records with a redacted WARNING; pgsync
with no URL changes nothing, with a dead URL warns, exits 0 and records
ok=false in a temporary copy of refresh_status.json (never the real one);
the live-pick mapping (series_id proof on finished event matches, the
probability / interval / scoreline mapping, result attachment).

Live (FACEOFF_PG_TESTS=1 and a DATABASE_URL, scratch schema t_<random>,
dropped afterwards): pgsync twice = the second run changes nothing (status
file byte-identical); the source switch then returns records == the JSON.
"""
import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import uuid
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402  (puts every code folder on sys.path)

import backtest as bt  # noqa: E402
import pgconn  # noqa: E402
import pgsync  # noqa: E402

ROOT = paths.ROOT
BOGUS = "postgresql://u:p@127.0.0.1:1/x"
CLEAR = ("FACEOFF_DATA_SOURCE", "DATABASE_URL", "FACEOFF_PG_SCHEMA")
LIVE = os.environ.get("FACEOFF_PG_TESTS") == "1" and pgconn.configured()


def load(name):
    with open(os.path.join(paths.DATA, name), encoding="utf-8") as f:
        return json.load(f)


def expected_main():
    ms = load("matches.json")
    for i, m in enumerate(ms):
        m.setdefault("id", i)
    return sorted(ms, key=lambda m: (m["date"], m["id"]))


def read_bytes(path):
    with open(path, "rb") as f:
        return f.read()


def read_json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def clean_env(**extra):
    env = {k: v for k, v in os.environ.items() if k not in CLEAR}
    env.update(extra)
    return env


@contextlib.contextmanager
def no_env_file():
    """pgconn must not find the developer's .env URL."""
    with mock.patch.object(pgconn, "ENV_FILE", os.path.join(ROOT, "no-such-dir", ".env")):
        yield


_REAL_CONNECT = pgconn.connect


def quick_connect(timeout=15, schema=None, retry_wait=3.0):
    """pgconn.connect against the dead URL without the waits (1 s, no retry pause)."""
    return _REAL_CONNECT(timeout=1, schema=schema, retry_wait=0)


def status_copy(testcase):
    d = tempfile.mkdtemp()
    testcase.addCleanup(shutil.rmtree, d, True)
    path = os.path.join(d, "refresh_status.json")
    shutil.copyfile(os.path.join(paths.DATA, "refresh_status.json"), path)
    return path


def fake_pred(p=0.6):
    return {"p": p, "b": [p - 0.1, p + 0.1], "s": [0.3, 0.32, 0.2, 0.18],
            "pf": [0.55, 0.66], "bf": [[0.4, 0.7], [0.5, 0.8]], "q": 0.58,
            "s5": [0.1, 0.25, 0.2, 0.2, 0.15, 0.1]}


class TestSourceSwitchOffline(unittest.TestCase):
    def test_default_path_is_the_json_path(self):
        with mock.patch.dict(os.environ, clean_env(), clear=True):
            self.assertEqual(bt.load_matches(), expected_main())
            low = bt.read_lower()
        self.assertEqual(len(low), len(load("matches_lower.json")))

    def test_default_path_imports_no_db_module(self):
        code = ("import sys; sys.path.insert(0, 'model'); import backtest as bt; bt.load_matches(); "
                "bt.read_lower(); print(sorted(m for m in ('queries', 'pgconn', 'pgrows', 'psycopg') "
                "if m in sys.modules))")
        out = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=clean_env(),
                             capture_output=True, text=True, timeout=300)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(out.stdout.strip().splitlines()[-1], "[]")

    def test_explicit_path_never_reads_postgres(self):
        with mock.patch.dict(os.environ, clean_env(FACEOFF_DATA_SOURCE="postgres", DATABASE_URL=BOGUS),
                             clear=True), \
                mock.patch.object(bt, "_postgres_source", side_effect=AssertionError("read postgres")):
            self.assertEqual(bt.load_matches(os.path.join(paths.DATA, "matches.json")), expected_main())
            bt.read_lower(os.path.join(paths.DATA, "matches_lower.json"))

    def test_postgres_mode_with_a_dead_database_falls_back(self):
        err = io.StringIO()
        with mock.patch.dict(os.environ, clean_env(FACEOFF_DATA_SOURCE="postgres", DATABASE_URL=BOGUS),
                             clear=True), \
                mock.patch.object(pgconn, "connect", quick_connect), contextlib.redirect_stderr(err):
            got = bt.load_matches()
            low = bt.read_lower()
        self.assertEqual(got, expected_main())
        self.assertEqual(len(low), len(load("matches_lower.json")))
        text = err.getvalue()
        self.assertEqual(text.count("WARNING data source: postgres unavailable"), 2, text)
        self.assertNotIn("p@", text)
        self.assertNotIn(BOGUS, text)

    def test_postgres_mode_rejects_different_records(self):
        js = load("matches.json")
        out, err = io.StringIO(), io.StringIO()
        fake = mock.Mock(load_records=lambda source: js[:-1])
        with mock.patch.dict(sys.modules, {"queries": fake}), contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(err):
            self.assertIs(bt._postgres_source("main", js), js)
        self.assertIn("differ from the JSON", err.getvalue())
        fake = mock.Mock(load_records=lambda source: json.loads(json.dumps(js)))
        with mock.patch.dict(sys.modules, {"queries": fake}), contextlib.redirect_stdout(out):
            self.assertEqual(bt._postgres_source("main", js), js)
        self.assertIn(f"data source: postgres ({len(js)} main series, matches the JSON)", out.getvalue())


class TestPgsyncOffline(unittest.TestCase):
    def run_main(self, status, env, bundle=None, connect=quick_connect):
        out = io.StringIO()
        args = ["--status-file", status, "--bundle", bundle or os.path.join(os.path.dirname(status), "none.json")]
        with mock.patch.dict(os.environ, env, clear=True), no_env_file(), \
                mock.patch.object(pgconn, "connect", connect), contextlib.redirect_stdout(out):
            code = pgsync.main(args)
        return code, out.getvalue()

    def test_unset_url_changes_nothing(self):
        status = status_copy(self)
        before = read_bytes(status)
        code, out = self.run_main(status, clean_env())
        self.assertEqual(code, 0)
        self.assertEqual(out.strip(), "postgres: DATABASE_URL not set, skipped")
        self.assertEqual(read_bytes(status), before)

    def test_dead_url_warns_exits_0_and_records_the_failure(self):
        status = status_copy(self)
        before = read_json(status)
        code, out = self.run_main(status, clean_env(DATABASE_URL=BOGUS))
        self.assertEqual(code, 0)
        self.assertIn("::warning::postgres sync failed: connect: ", out)
        self.assertNotIn("p@", out)
        st = read_json(status)
        self.assertEqual({k: v for k, v in st.items() if k != "postgres"},
                         {k: v for k, v in before.items() if k != "postgres"})
        pg = st["postgres"]
        self.assertIs(pg["ok"], False)
        self.assertRegex(pg["at"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")
        self.assertTrue(pg["error"].startswith("connect: "))
        self.assertNotIn("p@", pg["error"])
        self.assertEqual(list(pg), ["ok", "at", "rows", "error"])
        # the same failure again: the file is not rewritten (no commit every 15 minutes)
        text = read_bytes(status)
        self.assertEqual(self.run_main(status, clean_env(DATABASE_URL=BOGUS))[0], 0)
        self.assertEqual(read_bytes(status), text)
        self.assertTrue(text.rstrip().endswith(b"}"))

    def test_unchanged_data_and_no_bundle_does_not_connect(self):
        status = status_copy(self)
        st = read_json(status)
        synced = {s: pgsync.file_hash(os.path.join(paths.DATA, fn)) for s, fn in pgsync.FILES}
        st["postgres"] = {"ok": True, "at": "2026-01-01T00:00:00Z", "rows": {}, "error": None, "synced": synced}
        with open(status, "w", encoding="utf-8") as f:
            json.dump(st, f, indent=1)
            f.write("\n")
        before = read_bytes(status)
        refuse = mock.Mock(side_effect=AssertionError("connected"))
        code, out = self.run_main(status, clean_env(DATABASE_URL=BOGUS), connect=refuse)
        refuse.assert_not_called()
        self.assertEqual(code, 0)
        self.assertIn("unchanged since the last sync", out)
        self.assertEqual(read_bytes(status), before)

    def test_status_is_rewritten_only_on_change(self):
        status = status_copy(self)
        pg = {"ok": True, "rows": {"series": 1}, "error": None, "synced": {"main": "a", "lower": "b"}}
        self.assertTrue(pgsync.write_status(status, pg))
        first = read_bytes(status)
        self.assertFalse(pgsync.write_status(status, dict(pg)))
        self.assertEqual(read_bytes(status), first)
        self.assertTrue(pgsync.write_status(status, dict(pg, rows={"series": 2})))
        self.assertEqual(read_json(status)["postgres"]["rows"], {"series": 2})

    def test_daily_refresh_keeps_the_postgres_key(self):
        import daily_refresh as dr
        status = status_copy(self)
        pgsync.write_status(status, {"ok": True, "rows": {}, "error": None})
        with mock.patch.object(dr, "STATUS_FILE", status), mock.patch.object(dr, "STEP_ERRORS", []):
            dr.write_status([], set())
        self.assertIs(read_json(status)["postgres"]["ok"], True)


class TestCliWithBogusUrl(unittest.TestCase):
    """The real command lines (subprocesses, as the workflows run them) with
    DATABASE_URL pointing at nothing: documented exit codes, and the password
    never appears in their output."""
    SECRET = "Zq9bogusSecretPw"
    URL = f"postgresql://faceoff:{SECRET}@db.invalid/x"   # .invalid never resolves: fails fast

    def run_cli(self, *args):
        r = subprocess.run([sys.executable] + list(args), cwd=ROOT, capture_output=True, text=True,
                           timeout=600, env=clean_env(DATABASE_URL=self.URL))
        text = r.stdout + r.stderr
        self.assertNotIn(self.SECRET, text)
        self.assertNotIn(self.URL, text)
        self.assertNotIn("faceoff:", text)
        return r.returncode, text

    def test_pgsync_exits_0_with_a_warning(self):
        status = status_copy(self)
        st = read_json(status)
        st.pop("postgres", None)          # no "synced" shortcut: it must try to connect
        with open(status, "w", encoding="utf-8") as f:
            json.dump(st, f, indent=1)
        code, text = self.run_cli(os.path.join("db", "pgsync.py"), "--status-file", status,
                                  "--bundle", os.path.join(os.path.dirname(status), "none.json"))
        self.assertEqual(code, 0, text)
        self.assertIn("::warning::postgres sync failed: connect: ", text)
        self.assertIs(read_json(status)["postgres"]["ok"], False)
        self.assertNotIn(self.SECRET, read_bytes(status).decode("utf-8"))

    def test_backfill_dry_run_exits_0_with_json_counts(self):
        code, text = self.run_cli(os.path.join("db", "backfill.py"), "--dry-run", "--month", "2026-09",
                                  "--table", "series")
        self.assertEqual(code, 0, text)
        self.assertIn("no database", text)
        self.assertIn("result: OK", text)

    def test_backfill_real_run_exits_2(self):
        code, text = self.run_cli(os.path.join("db", "backfill.py"), "--month", "2026-09", "--table", "series")
        self.assertEqual(code, 2, text)
        self.assertIn("cannot connect", text)


class TestPickMapping(unittest.TestCase):
    def test_bo3_bo1_bo5_fields(self):
        p = fake_pred(0.6)
        f3 = pgsync.pick_fields(p, 3)
        self.assertEqual(f3, {"best_of": 3, "predicted_prob": 0.6, "interval_lo": p["b"][0],
                              "interval_hi": p["b"][1], "predicted_scoreline": "2-1", "elo_prob": 0.58})
        self.assertEqual(pgsync.pick_fields(p, None)["best_of"], 3)
        f1 = pgsync.pick_fields(p, 1)
        self.assertEqual((f1["predicted_prob"], f1["interval_lo"], f1["interval_hi"], f1["predicted_scoreline"]),
                         (0.55, 0.4, 0.7, "1-0"))
        self.assertEqual(pgsync.pick_fields(dict(p, pf=[0.45, 0.4]), 1)["predicted_scoreline"], "0-1")
        f5 = pgsync.pick_fields(p, 5)
        self.assertEqual((f5["predicted_prob"], f5["interval_lo"], f5["interval_hi"], f5["predicted_scoreline"]),
                         (0.66, 0.5, 0.8, "3-1"))
        self.assertIsNone(pgsync.pick_fields({k: v for k, v in p.items() if k != "s5"}, 5)["predicted_scoreline"])
        self.assertIsNone(pgsync.pick_fields(p, 2))
        # a tie goes to the first scoreline, as build_bundle.expand_pred
        self.assertEqual(pgsync.pick_fields(dict(p, s=[0.3, 0.3, 0.2, 0.2]), 3)["predicted_scoreline"], "2-0")

    def test_live_rows_skip_and_count(self):
        key = pgsync._key
        index = {key("Cup", "2030-01-01", "A", "B"): {"aaaaaaaaaaaa"},
                 key("Cup", "2030-01-02", "A", "C"): {"bbbbbbbbbbbb", "cccccccccccc"}}
        bundle = {"data": {"events": [{"name": "Cup", "matches": [
            {"day": "2030-01-01", "t1": "a", "t2": "B", "bo": 3, "pred": fake_pred()},
            {"day": "2030-01-01", "t1": "B", "t2": "A", "bo": 3, "pred": fake_pred()},       # same series again
            {"day": "2030-01-02", "t1": "A", "t2": "C", "bo": 3, "pred": fake_pred()},       # two candidates
            {"day": "2030-01-03", "t1": "A", "t2": "D", "bo": 3, "pred": fake_pred()},       # no template
            {"day": "2030-01-03", "t1": "A", "t2": None, "bo": 3, "pred": fake_pred()},
            {"day": "2030-01-04", "t1": "A", "t2": "B", "bo": 3},                            # no pred: not a pick
        ]}]}}
        rows, skipped = pgsync.live_rows(bundle, index, "live-x")
        self.assertEqual([r["series_id"] for r in rows], ["aaaaaaaaaaaa"])
        self.assertEqual(rows[0]["team_a"], "a")
        self.assertEqual(rows[0]["source"], "live")
        self.assertEqual(skipped, {"duplicate": 1, "ambiguous": 1, "unmatched": 1, "no teams or day": 1})
        rows, _ = pgsync.live_rows(bundle, index, "live-x", known={"cccccccccccc"})
        self.assertEqual(sorted(r["series_id"] for r in rows), ["aaaaaaaaaaaa", "cccccccccccc"])

    def test_model_version(self):
        v = pgsync.model_version()
        self.assertRegex(v, r"^live-\d{4}-\d\d-\d\d-[0-9a-f]{8}$")
        self.assertEqual(v, pgsync.model_version())

    def test_results_follow_the_pick_orientation(self):
        rec = {"match_id": "s1", "team_a": "X", "team_b": "Y", "winner": "Y", "best_of": 3,
               "maps": [{"map": "a", "winner": "Y"}, {"map": "b", "winner": "X"}, {"map": "c", "winner": "Y"}]}
        r5 = {"match_id": "s2", "team_a": "X", "team_b": "Y", "winner": "X", "best_of": 5,
              "maps": [{"map": m, "winner": w} for m, w in zip("abcd", "XXYX")]}
        r1 = {"match_id": "s3", "team_a": "X", "team_b": "Y", "winner": "X", "best_of": 1,
              "maps": [{"map": "a", "winner": "X"}]}
        hist = [{"series_id": "s1", "team_a": "Y", "team_b": "X", "actual_winner": None, "model_version": "v"},
                {"series_id": "s2", "team_a": "x", "team_b": "y", "actual_winner": None, "model_version": "v"},
                {"series_id": "s3", "team_a": "X", "team_b": "Y", "actual_winner": None, "model_version": "v"},
                {"series_id": "s1", "team_a": "Y", "team_b": "X", "actual_winner": "Y", "model_version": "w"},
                {"series_id": "s9", "team_a": "Y", "team_b": "X", "actual_winner": None, "model_version": "v"},
                {"series_id": "s3", "team_a": "X", "team_b": "Z", "actual_winner": None, "model_version": "z"}]
        rows, skipped = pgsync.result_rows(hist, {"s1": rec, "s2": r5, "s3": r1})
        got = [(r["series_id"], r["model_version"], r["actual_winner"], r["actual_scoreline"]) for r in rows]
        self.assertEqual(got, [("s1", "v", "Y", "2-1"), ("s2", "v", "x", "3-1"), ("s3", "v", "X", "1-0")])
        self.assertEqual(skipped, {"teams differ": 1})


class TestSeriesIdProof(unittest.TestCase):
    """The live pick -> series_id mapping, proven on the real pages: every
    finished event match (the fields the bundle carries: event name, day,
    t1, t2) that has a matches.json record maps to exactly that record's
    match_id."""

    @classmethod
    def setUpClass(cls):
        import events as E
        cls.events = E.discover()
        cls.index = pgsync.series_index()

    def test_finished_event_matches_map_to_their_record(self):
        ms = load("matches.json")
        ids = {m["match_id"] for m in ms}
        by_key = {}
        for m in ms:
            by_key.setdefault((m["date"], frozenset((m["team_a"].lower(), m["team_b"].lower()))), []).append(m)
        proven, wrong, unresolved = 0, [], []
        for e in self.events:
            for m in e["matches"]:
                if not (m["finished"] and m["t1"] and m["t2"] and m["day"]):
                    continue
                recs = by_key.get((m["day"], frozenset((m["t1"].lower(), m["t2"].lower()))), [])
                if len(recs) != 1:
                    continue
                sid, why = pgsync.resolve_id(self.index, e["name"], m["day"], m["t1"], m["t2"], ids)
                if sid is None:
                    unresolved.append((e["name"], m["day"], m["t1"], m["t2"], why))
                elif sid != recs[0]["match_id"]:
                    wrong.append((e["name"], m["day"], m["t1"], m["t2"], sid, recs[0]["match_id"]))
                else:
                    proven += 1
        self.assertEqual(wrong, [])
        self.assertEqual(unresolved, [])
        self.assertGreater(proven, 500)

    def test_no_computed_id_is_another_records_id(self):
        ms = load("matches.json")
        by_id = {m["match_id"]: m for m in ms}
        for (event, day, teams), sids in self.index.items():
            for sid in sids:
                if sid in by_id:
                    r = by_id[sid]
                    self.assertEqual((r["date"], frozenset((r["team_a"].lower(), r["team_b"].lower()))),
                                     (day, teams))


@unittest.skipUnless(LIVE, "set FACEOFF_PG_TESTS=1 and DATABASE_URL to run the live database tests")
class TestPgsyncLive(unittest.TestCase):
    def setUp(self):
        self.schema = "t_" + uuid.uuid4().hex[:12]
        self.addCleanup(pgconn.drop_schema, self.schema)
        env = {k: v for k, v in os.environ.items() if k != "FACEOFF_DATA_SOURCE"}
        env["FACEOFF_PG_SCHEMA"] = self.schema
        p = mock.patch.dict(os.environ, env, clear=True)
        p.start()
        self.addCleanup(p.stop)
        self.status = status_copy(self)
        # a small bundle of real event matches (so their ids resolve) with a made-up pick
        import events as E
        evs = []
        for e in E.discover():
            ms = [dict(m, pred=fake_pred()) for m in e["matches"] if m["t1"] and m["t2"] and m["day"]]
            if ms:
                evs.append({"name": e["name"], "matches": ms[:15]})
        self.bundle = os.path.join(os.path.dirname(self.status), "bundle.json")
        with open(self.bundle, "w", encoding="utf-8") as f:
            json.dump({"data": {"events": evs[:6]}}, f)

    def sync(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(pgsync.main(["--status-file", self.status, "--bundle", self.bundle]), 0)
        return out.getvalue()

    def test_sync_twice_then_the_source_switch_reads_postgres(self):
        first = self.sync()
        self.assertNotIn("::warning::", first)
        st = read_json(self.status)["postgres"]
        self.assertIs(st["ok"], True)
        self.assertEqual(st["rows"]["series.main"], len(load("matches.json")))
        self.assertGreater(st["rows"]["predictions"], 0)
        snap = read_bytes(self.status)
        second = self.sync()
        lines = [l for l in second.splitlines() if l.startswith("postgres: ")]
        for l in lines:
            if l.startswith(("postgres: series.", "postgres: picks", "postgres: results")):
                self.assertNotRegex(l, r"(inserted|updated|deleted) [1-9]", l)
        self.assertEqual(len([l for l in lines if l.startswith("postgres: series.")]), 2)
        self.assertEqual(read_bytes(self.status), snap)

        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, {"FACEOFF_DATA_SOURCE": "postgres"}), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            got = bt.load_matches()
            low = bt.read_lower()
        self.assertEqual(got, expected_main())
        with mock.patch.dict(os.environ, {"FACEOFF_DATA_SOURCE": ""}):
            self.assertEqual(low, bt.read_lower())
        self.assertEqual(out.getvalue().count("data source: postgres ("), 2, out.getvalue())
        self.assertNotIn("WARNING data source", err.getvalue())


if __name__ == "__main__":
    unittest.main()
