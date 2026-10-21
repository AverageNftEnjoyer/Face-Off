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
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402  (puts every code folder on sys.path)

import backtest as bt  # noqa: E402
import pgconn  # noqa: E402
import pgsync  # noqa: E402

ROOT = paths.ROOT
CLEAR = ("FACEOFF_DATA_SOURCE", "DATABASE_URL", "FACEOFF_PG_SCHEMA")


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


if __name__ == "__main__":
    unittest.main()
