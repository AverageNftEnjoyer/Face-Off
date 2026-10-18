"""db/ offline: imports, the lossless row mapping on the real match files,
the scoreboard validator, migration discovery, the data dictionary, and
pgconn's configuration, redaction and failure behaviour. No database needed.
"""
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402  (puts every code folder on sys.path)

import migrate  # noqa: E402
import pgconn  # noqa: E402
import pgrows  # noqa: E402
import queries  # noqa: E402
import scoreboard  # noqa: E402

DB = os.path.join(paths.ROOT, "db")
FILES = (("matches.json", "main"), ("matches_lower.json", "lower"))


def _text(name):
    with open(os.path.join(paths.DATA, name), "rb") as f:
        return f.read().replace(b"\r\n", b"\n").decode("utf-8")


class TestImports(unittest.TestCase):
    def test_every_db_module_imports_without_the_driver(self):
        code = ("import sys; sys.modules['psycopg'] = None; sys.path.insert(0, sys.argv[1]); import paths\n"
                "import pgconn, pgrows, migrate, queries, scoreboard\n"
                "import os; os.environ['DATABASE_URL'] = 'postgresql://u:p@127.0.0.1:1/x'\n"
                "try:\n    pgconn.connect(timeout=1, retry_wait=0)\nexcept pgconn.DBUnavailable as e:\n"
                "    print('unavailable', e)\n")
        r = subprocess.run([sys.executable, "-c", code, paths.ROOT], capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("unavailable psycopg is not installed", r.stdout)

    def test_queries_reexports_the_errors(self):
        self.assertIs(queries.DBUnavailable, pgconn.DBUnavailable)
        self.assertTrue(issubclass(pgconn.DBUnavailable, pgconn.DBError))
        self.assertTrue(issubclass(pgconn.DBError, Exception))


class TestRowMapping(unittest.TestCase):
    def test_real_files_round_trip_byte_identical(self):
        for name, source in FILES:
            with self.subTest(name):
                text = _text(name)
                records = json.loads(text)
                series, maps = pgrows.to_rows(records, source)
                self.assertEqual(len(series), len(records))
                self.assertEqual(len(maps), sum(len(r["maps"]) for r in records))
                back = pgrows.from_rows(series, maps)
                self.assertEqual(back, records)
                self.assertEqual(json.dumps(back, indent=1, ensure_ascii=False), text)

    def test_rows_follow_the_column_lists(self):
        recs = json.loads(_text("matches_lower.json"))[:3]
        series, maps = pgrows.to_rows(recs, "lower")
        self.assertTrue(all(len(r) == len(pgrows.SERIES_COLS) for r in series))
        self.assertTrue(all(len(r) == len(pgrows.MAP_COLS) for r in maps))
        row = dict(zip(pgrows.SERIES_COLS, series[1]))
        self.assertEqual((row["series_id"], row["source"], row["ord"], row["kind"]),
                         (recs[1]["match_id"], "lower", 1, recs[1]["kind"]))
        self.assertIsNone(row["extra"])
        self.assertEqual([m[1] for m in maps if m[0] == recs[0]["match_id"]],
                         list(range(1, len(recs[0]["maps"]) + 1)))

    def test_from_rows_accepts_dicts_dates_and_json_text(self):
        import datetime
        rec = {"match_id": "a1", "date": "2026-01-02", "event": None, "team_a": "X", "team_b": "Y",
               "winner": "Y", "best_of": None, "maps": [{"map": "Mirage", "winner": None}],
               "event_page": None, "ext_match_id": None, "tier": "S", "note": {"b": 1, "a": [1, 2]}}
        series, maps = pgrows.to_rows([rec], "main")
        row = dict(zip(pgrows.SERIES_COLS, series[0]))
        row["date"] = datetime.date(2026, 1, 2)
        row["extra"] = json.dumps(row["extra"], sort_keys=True)   # jsonb loses key order
        back = pgrows.from_rows([row], [dict(zip(pgrows.MAP_COLS, maps[0]))])
        self.assertEqual(back, [rec])
        self.assertEqual(list(back[0]), list(rec))

    def test_unusual_key_order_and_missing_keys_round_trip(self):
        recs = [{"date": "2026-01-01", "match_id": "b", "team_a": "X", "team_b": "Y", "winner": "X"},
                {"match_id": "c", "date": "2026-01-01", "event": "E", "team_a": "X", "team_b": "Y",
                 "winner": "X", "best_of": 3, "maps": [], "event_page": "P", "ext_match_id": "1",
                 "tier": "B"}]
        back = pgrows.from_rows(*pgrows.to_rows(recs, "lower"))
        self.assertEqual(back, recs)
        self.assertEqual([list(r) for r in back], [list(r) for r in recs])

    def test_unrepresentable_values_raise(self):
        base = {"match_id": "d", "date": "2026-01-01", "team_a": "X", "team_b": "Y", "winner": "X"}
        bad = [dict(base, date="2026-1-1"), dict(base, date="2026-02-30"), dict(base, best_of="3"),
               dict(base, best_of=True), dict(base, team_a=None), dict(base, ext_match_id=5),
               dict(base, maps=[{"winner": "X", "map": "Nuke"}]), dict(base, maps=None),
               dict(base, __keys__=[])]
        for rec in bad:
            with self.subTest(rec=rec), self.assertRaises(ValueError):
                pgrows.to_rows([rec], "main")
        with self.assertRaises(ValueError):
            pgrows.to_rows([base, dict(base)], "main")
        with self.assertRaises(ValueError):
            pgrows.to_rows([base], "other")


class TestScoreboard(unittest.TestCase):
    def ok(self, **kw):
        d = {"series_id": "s1", "map_number": 1, "player": "zywoo", "team": "Vitality", "kills": 20, "deaths": 10}
        d.update(kw)
        return d

    def test_parse_scoreboard_is_an_empty_stub(self):
        with mock.patch("sys.stderr"):
            self.assertEqual(scoreboard.parse_scoreboard("anything"), [])

    def test_valid_rows(self):
        rows = [self.ok(), scoreboard.PlayerMapStat("s1", 1, "apex", "Vitality", 0, 0), self.ok(map_number=2)]
        self.assertEqual(scoreboard.validate(rows), [])
        self.assertEqual(scoreboard.validate([]), [])

    def test_problems(self):
        cases = [
            (self.ok(player="ZywOo"), "lowercase"),
            (self.ok(kills=-1), "kills"),
            (self.ok(deaths=1.5), "deaths"),
            (self.ok(kills=True), "kills"),
            (self.ok(map_number=0), "map_number"),
            (self.ok(series_id=""), "series_id"),
            (self.ok(team=None), "team"),
            ({"series_id": "s1"}, "missing"),
            (dict(self.ok(), rating=1.1), "unknown"),
            ("row", "not a PlayerMapStat"),
        ]
        for row, word in cases:
            with self.subTest(row=row):
                problems = scoreboard.validate([row])
                self.assertTrue(problems)
                self.assertIn(word, " ".join(problems))

    def test_duplicate_key(self):
        problems = scoreboard.validate([self.ok(), self.ok(kills=3)])
        self.assertEqual(len(problems), 1)
        self.assertIn("duplicate", problems[0])

    def test_upsert_refuses_invalid_rows_before_connecting(self):
        with mock.patch.object(pgconn, "connect", side_effect=AssertionError("connected")):
            with self.assertRaises(ValueError):
                queries.upsert_player_map_stats(None, [self.ok(player="X")])


class TestMigrationsAndDictionary(unittest.TestCase):
    def test_schema_is_version_0001_first(self):
        ms = migrate.migrations()
        self.assertEqual(ms[0][:2], ("0001", "schema"))
        self.assertEqual([m[0] for m in ms], sorted(m[0] for m in ms))
        for _, _, path in ms:
            self.assertTrue(os.path.exists(path))

    def test_checksum_ignores_crlf(self):
        with tempfile.TemporaryDirectory() as d:
            a, b = os.path.join(d, "a.sql"), os.path.join(d, "b.sql")
            with open(a, "wb") as f:
                f.write(b"SELECT 1;\nSELECT 2;\n")
            with open(b, "wb") as f:
                f.write(b"SELECT 1;\r\nSELECT 2;\r\n")
            self.assertEqual(migrate.checksum(a), migrate.checksum(b))

    def test_dictionary_lists_every_table_view_and_column(self):
        with open(os.path.join(DB, "schema.sql"), encoding="utf-8") as f:
            sql = re.sub(r"--[^\n]*", "", f.read())
        with open(os.path.join(DB, "DATA_DICTIONARY.md"), encoding="utf-8") as f:
            doc = f.read()
        schema = {}
        for name, body in re.findall(r"CREATE TABLE (\w+) \((.*?)\n\);", sql, re.S):
            cols = [ln.split()[0] for ln in body.strip().splitlines()]
            schema[name] = {c for c in cols if c not in ("PRIMARY", "FOREIGN")}
        for name in re.findall(r"CREATE VIEW (\w+) AS", sql):
            schema[name] = None
        sections = {}
        for name, body in re.findall(r"^### (\w+)\n(.*?)(?=^### |\Z)", doc, re.S | re.M):
            sections[name] = set(re.findall(r"^\| `(\w+)` \|", body, re.M))
        self.assertEqual(set(schema), set(sections))
        for name, cols in schema.items():
            if cols is not None:
                self.assertEqual(cols, sections[name], name)
            else:
                self.assertTrue(sections[name], name)


class TestConnection(unittest.TestCase):
    def env_file(self, text):
        d = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__("shutil").rmtree(d, ignore_errors=True))
        path = os.path.join(d, ".env")
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        p = mock.patch.object(pgconn, "ENV_FILE", path)
        p.start()
        self.addCleanup(p.stop)

    def test_configured_from_environment_or_env_file(self):
        self.env_file("")
        with mock.patch.dict(os.environ, {"DATABASE_URL": ""}):
            self.assertFalse(pgconn.configured())
        with mock.patch.dict(os.environ, {"DATABASE_URL": "  "}):
            self.assertFalse(pgconn.configured())
        with mock.patch.dict(os.environ, {"DATABASE_URL": "postgresql://u:p@h/db"}):
            self.assertTrue(pgconn.configured())

    def test_env_file_line_with_quotes(self):
        self.env_file("# comment\nOTHER=1\nexport DATABASE_URL=\"postgresql://u:s3cret@h/db\"\n")
        with mock.patch.dict(os.environ, {"DATABASE_URL": ""}):
            self.assertTrue(pgconn.configured())
            self.assertEqual(pgconn.database_url(), "postgresql://u:s3cret@h/db")
        self.env_file("DATABASE_URL=''\n")
        with mock.patch.dict(os.environ, {"DATABASE_URL": ""}):
            self.assertFalse(pgconn.configured())

    def test_unset_url_is_unavailable(self):
        self.env_file("")
        with mock.patch.dict(os.environ, {"DATABASE_URL": ""}):
            with self.assertRaises(pgconn.DBUnavailable):
                pgconn.connect()

    def test_redact(self):
        self.env_file("")
        url = "postgresql://user:hunter2@ep-x-pooler.example.com/db?sslmode=require"
        with mock.patch.dict(os.environ, {"DATABASE_URL": url}):
            out = pgconn.redact(f"failed: {url} and again hunter2")
            self.assertNotIn("hunter2", out)
            self.assertNotIn(url, out)
        out = pgconn.redact("dsn postgres://a:b@c/d host=h password=xyz user=u")
        self.assertNotIn(":b@", out)
        self.assertNotIn("xyz", out)
        self.assertIn("password=***", out)

    def test_redact_short_password_leaves_ordinary_words(self):
        self.env_file("")
        url = "postgresql://u:p@ep-x.example.com/db"
        with mock.patch.dict(os.environ, {"DATABASE_URL": url}):
            text = "token expired: please reconnect; postgres upstream ping"
            self.assertEqual(pgconn.redact(text), text)
            out = pgconn.redact("dsn postgresql://u:p@other-host/db password=p PGPASSWORD=p")
            self.assertEqual(out, "dsn postgresql://***@other-host/db password=*** PGPASSWORD=***")
            self.assertEqual(pgconn.redact(f"x {url} y"), "x <DATABASE_URL> y")

    def test_redact_real_password_never_survives(self):
        self.env_file("")
        pw = "npg_Zq9xK2secret"
        url = f"postgresql://neondb_owner:{pw}@ep-cool-1-pooler.c-2.aws.neon.tech/neondb?sslmode=require"
        direct = pgconn._unpooled(url)
        with mock.patch.dict(os.environ, {"DATABASE_URL": url}):
            for text in (f"failed {url}", f"failed {direct}", f"auth for {pw} failed", f"pw='{pw}'",
                         f"password: {pw}", f"connect(password={pw!r})", f"{pw}{pw}", f"a{pw}b"):
                out = pgconn.redact(text)
                self.assertNotIn(pw, out, text)
                self.assertNotIn("Zq9xK2", out, text)
        # percent-encoded in the URL, decoded in a message
        enc = "postgresql://u:s3cr%40t!pw@h.example.com/db"
        with mock.patch.dict(os.environ, {"DATABASE_URL": enc}):
            self.assertNotIn("s3cr@t!pw", pgconn.redact("bad password s3cr@t!pw"))
            self.assertNotIn("s3cr%40t!pw", pgconn.redact("raw s3cr%40t!pw"))

    def test_redact_strips_credentials_from_any_url(self):
        self.env_file("")
        with mock.patch.dict(os.environ, {"DATABASE_URL": ""}):
            for text, secret in (("postgres://alice:wonder@db.example.com:5432/x", "wonder"),
                                 ("postgresql://bob:p@ss@h/x?sslmode=require", "p@ss"),
                                 ("mysql+driver://only_user@h/x", "only_user"),
                                 ("see (postgresql://c:d@h/x) now", "c:d")):
                out = pgconn.redact(text)
                self.assertNotIn(secret, out, text)
                self.assertIn("://***@", out)
            self.assertEqual(pgconn.redact("https://example.com/a@b"), "https://example.com/a@b")

    def test_schema_selection(self):
        with mock.patch.dict(os.environ, {"FACEOFF_PG_SCHEMA": ""}):
            self.assertEqual(pgconn.schema_name(), "public")
        with mock.patch.dict(os.environ, {"FACEOFF_PG_SCHEMA": "t_abc"}):
            self.assertEqual(pgconn.schema_name(), "t_abc")
        with self.assertRaises(pgconn.DBError):
            pgconn.drop_schema("public")
        with self.assertRaises(pgconn.DBError):
            pgconn.drop_schema("bad;name")

    def test_unpooled_host(self):
        url = "postgresql://u:p@ep-cool-1-pooler.c-2.us-east-2.aws.neon.tech/neondb?sslmode=require"
        self.assertTrue(pgconn._pooled(url))
        direct = pgconn._unpooled(url)
        self.assertEqual(direct, "postgresql://u:p@ep-cool-1.c-2.us-east-2.aws.neon.tech/neondb?sslmode=require")
        self.assertFalse(pgconn._pooled(direct))

    @unittest.skipIf(not __import__("importlib").util.find_spec("psycopg"), "psycopg not installed")
    def test_bogus_url_is_unavailable_and_redacted(self):
        self.env_file("")
        with mock.patch.dict(os.environ, {"DATABASE_URL": "postgresql://u:p@127.0.0.1:1/x"}):
            with self.assertRaises(pgconn.DBUnavailable) as cm:
                pgconn.connect(timeout=2, retry_wait=0)
        self.assertNotIn("p@", str(cm.exception))
        self.assertIn("cannot connect", str(cm.exception))


if __name__ == "__main__":
    unittest.main()
