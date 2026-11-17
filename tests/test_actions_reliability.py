"""Tests for the Actions reliability layer (2026-10-17): a Liquipedia refusal never
crashes the freshness check, an optional refresh step that fails is recorded and
skipped instead of failing the run, and a red run explains itself on its summary
page. Everything is SYNTHETIC: temporary files and a fake network."""
import contextlib
import email.message
import io
import json
import os
import sys
import tempfile
import unittest
import urllib.error
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402,F401  (puts every code folder on sys.path)

import lpfetch  # noqa: E402
import daily_refresh as dr  # noqa: E402
import refresh_scope as rs  # noqa: E402
import validate_freshness as vf  # noqa: E402


def _http_429():
    return urllib.error.HTTPError("https://liquipedia.net/api.php", 429, "Too Many Requests",
                                  email.message.Message(), None)


class TestValidatorSurvivesRefusals(unittest.TestCase):
    """2026-10-16 22:45 and 2026-10-17 19:40: the check crashed on an uncaught 429."""

    def test_a_429_means_unverified_not_a_crash(self):
        with mock.patch.object(lpfetch, "cached_pages", return_value={}), \
                mock.patch.object(lpfetch, "wikitext", side_effect=_http_429()):
            with contextlib.redirect_stderr(io.StringIO()):   # its ::warning:: line stays out of the real run's annotations
                self.assertIsNone(vf.live_pages_behind({"Live Cup"}))

    def _main(self, behind=(), overdue=()):
        tmp = tempfile.mkdtemp()
        os.makedirs(os.path.join(tmp, "data"))
        out, summ = os.path.join(tmp, "gh_out"), os.path.join(tmp, "gh_summary")
        with mock.patch.object(vf, "ROOT", tmp), \
                mock.patch.object(vf, "site_hash", return_value="h"), \
                mock.patch.object(vf, "local_hash", return_value="h"), \
                mock.patch.object(vf, "minutes_since_data_update", return_value=999), \
                mock.patch.object(vf, "live_pages_behind", return_value=behind), \
                mock.patch.object(rs, "live_titles", return_value={"Live Cup"}), \
                mock.patch.object(rs, "overdue_matches", return_value=list(overdue)), \
                mock.patch.dict(os.environ, {"GITHUB_OUTPUT": out, "GITHUB_STEP_SUMMARY": summ}):
            with contextlib.redirect_stdout(io.StringIO()):   # its ::warning:: lines stay out of the real run's annotations
                code = vf.main(["--site", "http://x/"])
        with open(out, encoding="utf-8") as f:
            outputs = dict(line.split("=", 1) for line in f.read().splitlines())
        with open(summ, encoding="utf-8") as f:
            return code, outputs, f.read()


    def test_an_overdue_result_is_hard_and_forces_the_refresh(self):
        code, out, summ = self._main(overdue=["A vs B"])
        self.assertEqual(code, 1)
        self.assertEqual((out["hard"], out["force_refresh"]), ("true", "true"))
        self.assertIn("hard", summ)


class TestSoftSteps(unittest.TestCase):
    """2026-10-15 21:30: fetch_assets met a 429 on an uncached page and the whole
    refresh failed after the data had been rebuilt."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.saved = (dr.STATUS_FILE, list(dr.STEP_ERRORS))
        dr.STATUS_FILE = os.path.join(self.tmp.name, "status.json")
        dr.STEP_ERRORS.clear()

    def tearDown(self):
        dr.STATUS_FILE, errors = self.saved
        dr.STEP_ERRORS[:] = errors
        self.tmp.cleanup()

    def test_a_failing_step_is_recorded_and_skipped(self):
        def boom():
            raise _http_429()
        self.assertIsNone(dr.soft_step("assets", boom))
        self.assertIsNone(dr.soft_step("rosters", sys.exit, 3))
        self.assertEqual(dr.soft_step("fine", lambda: 7), 7)
        self.assertEqual([(e["step"], e["error_type"]) for e in dr.STEP_ERRORS],
                         [("assets", "HTTPError"), ("rosters", "SystemExit")])


if __name__ == "__main__":
    unittest.main()
