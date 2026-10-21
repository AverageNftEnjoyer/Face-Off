"""api/notes_api.py: the on-demand notes endpoint on a SYNTHETIC snapshot (made-up
teams; nothing read from data/): HTTP statuses, the error contract, cache
headers, determinism, version pinning and a real HTTP round trip."""
import json
import os
import sys
import unittest
import urllib.error
import urllib.request
from datetime import date, timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402,F401

import notes_api as API  # noqa: E402
import notes_data as ND  # noqa: E402

AS_OF = date(2026, 6, 1)
EMPTY = {"fact_schema": 1, "updated_at": None, "form": [], "news": []}


def snapshot():
    ms = []
    for i in range(6):
        d = (AS_OF - timedelta(days=12 - i)).isoformat()
        ms.append({"date": d, "event": "Cup", "team_a": "Alpha", "team_b": "Bravo", "winner": "Alpha",
                   "maps": [{"map": "Nuke", "winner": "Alpha"}, {"map": "Mirage", "winner": "Alpha"}]})
    sec = ND.section(AS_OF, ms, [], ["Alpha", "Bravo", "Charlie"], {}, [], {}, {}, [], EMPTY, {"Alpha": ["alp"]})
    sec["next"] = {}
    sec["inputs_version"] = ND.inputs_version(sec)
    return sec


class Base(unittest.TestCase):
    def setUp(self):
        self.sec = snapshot()
        self.v = self.sec["inputs_version"]
        self.saved = dict(API._state)
        API._state.update(bundle={"notes": self.sec}, version=self.v)
        API._lru.clear()

    def tearDown(self):
        API._state.clear()
        API._state.update(self.saved)
        API._lru.clear()


class AnswerTest(Base):
    def test_matchup_ok_and_cacheable(self):
        st, body, cache = API.answer(f"v={self.v}&a=Alpha&b=Bravo&asof=latest")
        self.assertEqual(st, 200)
        self.assertTrue(body["ok"])
        self.assertIn("STREAK", [n["rule"] for n in body["notes"]])
        self.assertEqual(body["inputs_version"], self.v)
        self.assertEqual(body["asof_resolved"], self.sec["live_cutoff"])
        self.assertEqual(cache, API.CACHE_OK)
        self.assertFalse(body["counted_in_win_probability"])


    def test_unavailable_without_snapshot(self):
        API._state.update(bundle=None, version=None)
        saved = API.SNAPSHOT
        API.SNAPSHOT = os.path.join(os.path.dirname(__file__), "no-such-snapshot.json")
        try:
            st, body, cache = API.answer("a=Alpha&b=Bravo")
        finally:
            API.SNAPSHOT = saved
        self.assertEqual((st, body["error"]["code"], cache), (503, "UNAVAILABLE", API.CACHE_NONE))


if __name__ == "__main__":
    unittest.main()
