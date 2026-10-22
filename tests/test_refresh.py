"""Tests for the refresh pipeline's stale-page handling (collectors/lpfetch.py,
pipeline/daily_refresh.py). Everything is SYNTHETIC: a temporary cache and a
fake network; nothing touches Liquipedia or data/."""
import contextlib
import email.message
import io
import json
import os
import sys
import tempfile
import unittest
import urllib.error
import urllib.request
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402,F401  (puts every code folder on sys.path)

import lpfetch  # noqa: E402
import daily_refresh as dr  # noqa: E402
import validate_freshness as vf  # noqa: E402


class TestStaleServed(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.saved = (lpfetch.CACHE, lpfetch.MIN_GAP, list(lpfetch.RETRY_BACKOFF), lpfetch._THROTTLED[0],
                      lpfetch.RUN_STARTED)
        lpfetch.CACHE = self.tmp.name
        lpfetch.MIN_GAP = 0
        lpfetch.RETRY_BACKOFF[:] = [0, 0]
        lpfetch._THROTTLED[0] = False
        lpfetch.STALE_SERVED.clear()

    def tearDown(self):
        lpfetch.CACHE, lpfetch.MIN_GAP, backoff, lpfetch._THROTTLED[0], lpfetch.RUN_STARTED = self.saved
        lpfetch.RETRY_BACKOFF[:] = backoff
        lpfetch.STALE_SERVED.clear()
        self.tmp.cleanup()

    def _cache(self, params, response):
        p = dict(params, format="json")
        k, _ = lpfetch._key(p)
        with open(os.path.join(lpfetch.CACHE, k + ".json"), "w", encoding="utf-8") as f:
            json.dump({"url": "x", "fetched": "2000-01-01T00:00:00Z", "response": response}, f)

    def test_throttled_refresh_is_reported_not_hidden(self):
        params = {"action": "query", "prop": "revisions", "titles": "Alpha Cup|Alpha Cup/Playoffs"}
        self._cache(params, {"old": True})
        err = urllib.error.HTTPError("u", 429, "Too Many Requests", email.message.Message(), io.BytesIO(b""))
        with mock.patch.object(urllib.request, "urlopen", side_effect=err):
            got = lpfetch.query(params, refresh=True)
        self.assertEqual(got, {"old": True})              # the old copy is still returned...
        self.assertEqual(lpfetch.STALE_SERVED, ["Alpha Cup|Alpha Cup/Playoffs"])   # ...but on record


class TestOutageClock(unittest.TestCase):
    """A refusal by Liquipedia must not email you every 10 minutes: the status file
    remembers WHEN pages first went stale and the run turns red only after a while."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.saved = dr.STATUS_FILE
        dr.STATUS_FILE = os.path.join(self.tmp.name, "status.json")

    def tearDown(self):
        dr.STATUS_FILE = self.saved
        self.tmp.cleanup()

    def _write(self, obj):
        with open(dr.STATUS_FILE, "w", encoding="utf-8") as f:
            json.dump(obj, f)

    def _read(self):
        with open(dr.STATUS_FILE, encoding="utf-8") as f:
            return json.load(f)

    def test_stale_since_is_kept_while_the_outage_lasts(self):
        self._write({"ok": False, "stale_pages": ["Alpha Cup"], "stale_since": "2026-10-10T20:00:00Z"})
        before = os.path.getmtime(dr.STATUS_FILE)
        dr.write_status(["Alpha Cup"], {"Alpha Cup"})
        self.assertEqual(self._read()["stale_since"], "2026-10-10T20:00:00Z")
        self.assertEqual(os.path.getmtime(dr.STATUS_FILE), before)     # unchanged: nothing to commit


    def test_check_status_waits_before_failing(self):
        from datetime import datetime, timezone
        self._write({"ok": False, "stale_pages": ["Alpha Cup"], "stale_since": "2026-10-10T20:00:00Z"})
        at = lambda h, m: datetime(2026, 10, 10, h, m, tzinfo=timezone.utc)   # noqa: E731
        with mock.patch("builtins.print"):
            self.assertEqual(dr.check_status(30, now=at(20, 10)), 0)    # 10 min: warning only
            self.assertEqual(dr.check_status(30, now=at(20, 45)), 1)    # 45 min: red
            self.assertEqual(dr.check_status(0, now=at(20, 1)), 1)      # the daily run fails at once


class TestMatchWindows(unittest.TestCase):
    """Liquipedia is only asked while a match is due, under way or overdue."""

    def _ev(self, *matches):
        return {"title": "Alpha Cup", "start": "2026-10-01", "end": "2026-10-20",
                "matches": [dict({"finished": False, "when": None, "day": None}, **m) for m in matches]}

    def _at(self, h, m=0, day=10):
        from datetime import datetime, timezone
        return datetime(2026, 10, day, h, m, tzinfo=timezone.utc)

    def test_quiet_hours_do_not_ask(self):
        ev = self._ev({"when": "2026-10-10T18:00:00+00:00", "day": "2026-10-10"})
        self.assertFalse(dr.match_window_active(ev, self._at(3)))        # 3 a.m., match tonight
        self.assertFalse(dr.match_window_active(ev, self._at(12)))       # long before the lead time

    def test_window_opens_before_and_closes_after(self):
        ev = self._ev({"when": "2026-10-10T18:00:00+00:00", "day": "2026-10-10"})
        self.assertFalse(dr.match_window_active(ev, self._at(17, 20)))   # 40 min before
        self.assertTrue(dr.match_window_active(ev, self._at(17, 35)))    # inside the 30 min lead
        self.assertTrue(dr.match_window_active(ev, self._at(20, 30)))    # under way
        self.assertTrue(dr.match_window_active(ev, self._at(21, 59)))    # still overdue
        self.assertTrue(dr.match_window_active(ev, self._at(23, 30)))    # 5.5 h in: the old 4 h tail lost the result
        self.assertFalse(dr.match_window_active(ev, self._at(6, 5, day=11)))   # 12 h on: given up


    def test_time_zone_offsets_are_respected(self):
        ev = self._ev({"when": "2026-10-10T20:00:00+02:00", "day": "2026-10-10"})   # 18:00 UTC
        self.assertTrue(dr.match_window_active(ev, self._at(18, 10)))
        self.assertFalse(dr.match_window_active(ev, self._at(7, day=11)))


    def test_overdue_matches_lists_missing_results(self):
        ev = dict(self._ev(
            {"when": "2026-10-10T18:00:00+00:00", "t1": "Legacy", "t2": "FURIA"},          # 14 h ago: missing result
            {"when": "2026-10-10T18:00:00+00:00", "t1": "A", "t2": "B", "finished": True},  # has its result
            {"when": "2026-10-10T08:00:00+00:00", "t1": "C", "t2": "D"},                    # 24 h ago: missing result
            {"when": "2026-10-10T23:00:00+00:00", "t1": "E", "t2": "F"},                    # only 9 h ago: just slow
            {"when": "2026-10-10T18:00:00+00:00", "t1": None, "t2": "G"}), name="Alpha Cup")  # opponent unknown
        got = dr.overdue_matches(self._at(8, day=11), events=[ev])
        self.assertEqual(len(got), 2)
        self.assertIn("Alpha Cup: Legacy vs FURIA (scheduled 2026-10-10T18:00:00+00:00)", got)
        self.assertEqual(dr.overdue_matches(self._at(8, day=14), events=[ev]), [])        # cancelled, not a refresh problem


class TestValidate(unittest.TestCase):
    def test_live_page_behind_is_detected(self):
        old = {"Alpha Cup": ("2026-01-01T00:00:00Z", "{{Match|finished=true}}"),
               "Beta Cup": ("2026-01-01T00:00:00Z", "same")}
        new = {"Alpha Cup": "{{Match|finished=true}}{{Match|finished=true}}", "Beta Cup": "same"}
        with mock.patch.object(lpfetch, "cached_pages", return_value=old),                 mock.patch.object(lpfetch, "wikitext", return_value=new):
            self.assertEqual(vf.live_pages_behind({"Alpha Cup", "Beta Cup"}), ["Alpha Cup"])


class TestRefreshReliability(unittest.TestCase):
    """2026-10-14: the daily run's bulk refresh got rate-limited and the live page,
    fetched in the same batch, was refused; the watchdog then failed on a page the
    next live refresh fixed. The live pages now go first, alone, and one refusal
    heals instead of failing."""

    def _validate(self, minutes_ago):
        from datetime import datetime, timedelta, timezone
        tmp = tempfile.mkdtemp()
        os.makedirs(os.path.join(tmp, "data"))
        since = (datetime.now(timezone.utc) - timedelta(minutes=minutes_ago)).strftime("%Y-%m-%dT%H:%M:%SZ")
        with open(os.path.join(tmp, "data", "refresh_status.json"), "w", encoding="utf-8") as f:
            json.dump({"ok": False, "stale_pages": ["Live Cup"], "stale_since": since}, f)
        out = os.path.join(tmp, "gh_out")
        with mock.patch.object(vf, "ROOT", tmp), mock.patch.object(vf, "site_hash", return_value="h"),                 mock.patch.object(vf, "local_hash", return_value="h"),                 mock.patch.dict(os.environ, {"GITHUB_OUTPUT": out}):
            # the check prints ::warning:: / ::error:: lines: keep them out of the real run's annotations
            with contextlib.redirect_stdout(io.StringIO()):
                code = vf.main(["--no-liquipedia", "--site", "http://x/"])
        return code, open(out, encoding="utf-8").read()

    def test_a_fresh_refusal_heals_without_failing(self):
        code, out = self._validate(5)
        self.assertEqual(code, 0)
        self.assertIn("needs_refresh=true", out)

    def test_a_refusal_that_lasts_fails(self):
        code, out = self._validate(45)
        self.assertEqual(code, 1)
        self.assertIn("needs_refresh=true", out)


if __name__ == "__main__":
    unittest.main()
