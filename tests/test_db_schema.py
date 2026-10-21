"""db/ offline: imports, the lossless row mapping on the real match files,
the scoreboard validator, migration discovery, the data dictionary, and
pgconn's configuration, redaction and failure behaviour. No database needed.
"""
import os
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


if __name__ == "__main__":
    unittest.main()
