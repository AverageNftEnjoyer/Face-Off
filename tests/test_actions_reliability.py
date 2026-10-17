"""Tests for the Actions reliability layer (2026-10-17): a Liquipedia refusal never
crashes the freshness check, an optional refresh step that fails is recorded and
skipped instead of failing the run, and a red run explains itself on its summary
page. Everything is SYNTHETIC: temporary files and a fake network."""
import email.message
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
import validate_freshness as vf  # noqa: E402
import run_summary  # noqa: E402


def _http_429():
    return urllib.error.HTTPError("https://liquipedia.net/api.php", 429, "Too Many Requests",
                                  email.message.Message(), None)


class TestValidatorSurvivesRefusals(unittest.TestCase):
    """2026-10-16 22:45 and 2026-10-17 19:40: the check crashed on an uncaught 429."""

    def test_a_429_means_unverified_not_a_crash(self):
        with mock.patch.object(lpfetch, "cached_pages", return_value={}), \
                mock.patch.object(lpfetch, "wikitext", side_effect=_http_429()):
            self.assertIsNone(vf.live_pages_behind({"Live Cup"}))

    def _main(self, behind=(), overdue=()):
        tmp = tempfile.mkdtemp()
        os.makedirs(os.path.join(tmp, "data"))
        out, summ = os.path.join(tmp, "gh_out"), os.path.join(tmp, "gh_summary")
        with mock.patch.object(vf, "ROOT", tmp), \
                mock.patch.object(vf, "site_hash", return_value="h"), \
                mock.patch.object(vf, "local_hash", return_value="h"), \
                mock.patch.object(vf, "minutes_since_data_commit", return_value=999), \
                mock.patch.object(vf, "live_pages_behind", return_value=behind), \
                mock.patch.object(dr, "live_titles", return_value={"Live Cup"}), \
                mock.patch.object(dr, "overdue_matches", return_value=list(overdue)), \
                mock.patch.dict(os.environ, {"GITHUB_OUTPUT": out, "GITHUB_STEP_SUMMARY": summ}):
            code = vf.main(["--no-valve", "--site", "http://x/"])
        with open(out, encoding="utf-8") as f:
            outputs = dict(line.split("=", 1) for line in f.read().splitlines())
        with open(summ, encoding="utf-8") as f:
            return code, outputs, f.read()

    def test_unverified_pages_are_a_note(self):
        code, out, summ = self._main(behind=None)
        self.assertEqual(code, 0)
        self.assertEqual(out["hard"], "false")
        self.assertEqual(out["needs_refresh"], "false")
        self.assertIn("unverified", summ)

    def test_a_live_page_behind_is_healable(self):
        code, out, summ = self._main(behind=["Live Cup"])
        self.assertEqual(code, 1)
        self.assertEqual((out["hard"], out["needs_refresh"], out["force_refresh"]), ("false", "true", "false"))
        self.assertIn("healable", summ)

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

    def test_errors_reach_refresh_status(self):
        dr.soft_step("assets", lambda: 1 / 0)
        dr.write_status([], set())
        with open(dr.STATUS_FILE, encoding="utf-8") as f:
            st = json.load(f)
        self.assertTrue(st["ok"])
        self.assertEqual(st["errors"][0]["step"], "assets")
        dr.STEP_ERRORS.clear()
        dr.write_status([], set())
        with open(dr.STATUS_FILE, encoding="utf-8") as f:
            self.assertNotIn("errors", json.load(f))


class TestRunSummary(unittest.TestCase):
    def test_failed_steps_are_quoted_with_their_last_lines(self):
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "steplog-push.txt"), "w", encoding="utf-8") as f:
                f.write("\n".join(f"line {i}" for i in range(50)) + "\nCONFLICT (add/add)\n")
            status = os.path.join(d, "status.json")
            with open(status, "w", encoding="utf-8") as f:
                json.dump({"ok": False, "stale_pages": ["Live Cup"], "stale_since": "2026-10-17T00:00:00Z",
                           "errors": [{"step": "assets", "error_type": "HTTPError", "message": "429"}]}, f)
            text = run_summary.summary({"refresh": {"outcome": "success"}, "push": {"outcome": "failure"}},
                                       "Daily data refresh", logdir=d, status_path=status)
        self.assertIn("Daily data refresh: failed", text)
        self.assertIn("`push`", text)
        self.assertNotIn("`refresh`", text)
        self.assertIn("CONFLICT (add/add)", text)
        self.assertNotIn("line 5\n", text)          # only the tail
        self.assertIn("Live Cup", text)
        self.assertIn("**assets**", text)

    def test_a_green_run_says_so(self):
        with tempfile.TemporaryDirectory() as d:
            text = run_summary.summary({"refresh": {"outcome": "success"}}, "Live refresh", logdir=d,
                                       status_path=os.path.join(d, "missing.json"))
        self.assertTrue(text.startswith("### Live refresh: passed"))


if __name__ == "__main__":
    unittest.main()
