"""notes.py (rule engine + tool interface) and notes_facts.py on SYNTHETIC
fixtures (made-up teams "Alpha", "Bravo", ...; never written to data/), plus
a determinism check on the real bundle when one has been built."""
import os
import sys
import unittest
from datetime import date, timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402

import notes as NT  # noqa: E402
import notes_data as ND  # noqa: E402

AS_OF = date(2026, 6, 1)
EMPTY = {"fact_schema": 1, "updated_at": None, "form": [], "news": []}


def series(day, a, b, winner, ev="Cup", score="2-0"):
    maps = [{"map": "Mirage", "winner": winner}, {"map": "Nuke", "winner": winner}]
    if score == "2-1":
        loser = b if winner == a else a
        maps = [maps[0], {"map": "Nuke", "winner": loser}, {"map": "Inferno", "winner": winner}]
    return {"date": day, "event": ev, "team_a": a, "team_b": b, "winner": winner, "maps": maps}


def iso(d):
    return d.isoformat()


def world():
    """Alpha: busy (9 series in 14 days, won 6 straight). Bravo: idle 30 days.
    Charlie beat Alpha 2-1 40 days before AS_OF."""
    ms = []
    d0 = AS_OF - timedelta(days=13)
    opps = ["Delta", "Echo", "Foxtrot"]
    for i in range(9):
        w = "Alpha" if i >= 3 else opps[i % 3]
        ms.append(series(iso(d0 + timedelta(days=i)), "Alpha", opps[i % 3], w, ev="Major"))
    ms.append(series(iso(AS_OF - timedelta(days=40)), "Charlie", "Alpha", "Charlie", score="2-1"))
    ms.append(series(iso(AS_OF - timedelta(days=30)), "Bravo", "Delta", "Bravo"))
    ms.append(series(iso(AS_OF - timedelta(days=200)), "Bravo", "Charlie", "Bravo"))
    return sorted(ms, key=lambda m: m["date"])


def lineups_world():
    """Charlie fields one five for 300 days (stable); Echo changed two players 30 days ago."""
    lu = {}
    old = ["c1", "c2", "c3", "c4", "c5"]
    for k in range(0, 300, 10):
        d = AS_OF - timedelta(days=300 - k)
        lu[f"{iso(d)}|Charlie|Zulu{k}"] = {"a": old, "b": None}
    # an unrelated early row pushes the data start back so Charlie's run is not censored
    lu["2024-01-01|Yankee|Xray"] = {"a": ["y1", "y2", "y3", "y4", "y5"], "b": None}
    e_old, e_new = ["e1", "e2", "e3", "e4", "e5"], ["e1", "e2", "e3", "n1", "n2"]
    for k in range(0, 200, 10):
        d = AS_OF - timedelta(days=200 - k)
        lu[f"{iso(d)}|Echo|Zulu{k}"] = {"a": e_old if k < 170 else e_new, "b": None}
    for k in range(170, 200, 5):
        d = AS_OF - timedelta(days=200 - k) + timedelta(days=2)
        lu[f"{iso(d)}|Echo|Whiskey{k}"] = {"a": e_new, "b": None}
    return lu


def build(facts=None, matches=None, overrides=None, fixtures=None):
    ms = matches if matches is not None else world()
    # Charlie's squad history resolves its five's start (the run begins with its first row in the data)
    squads = {"Charlie": [[p, "2025-08-01", ""] for p in ("c1", "c2", "c3", "c4", "c5")]}
    sec = ND.section(AS_OF, ms, [], ["Kilo"], {}, fixtures or [], lineups_world(), squads, overrides or [],
                     facts or EMPTY)
    return {"notes": sec}


class RuleTest(unittest.TestCase):

    def test_past_match_day_clamps_the_cutoff(self):
        # an unplayed fixture dated before the cutoff must not read later results
        b = build()
        day = iso(AS_OF - timedelta(days=12))
        late = NT.get_notes("Alpha", "Bravo", "latest", b, match_day=day)
        self.assertEqual(NT.dumps(late["notes"]), NT.dumps(NT.get_notes("Alpha", "Bravo", day, b, match_day=day)["notes"]))
        for n in late["notes"]:
            self.assertGreaterEqual(n["values"].get("days", 0), 0)


class FactSchemaTest(unittest.TestCase):

    def test_malformed_fact_dropped_not_fatal(self):
        bad = {"team": "Alpha", "player": "x"}
        b = build(dict(EMPTY, form=[bad]))
        self.assertTrue(NT.team_notes("Alpha", iso(AS_OF), b)["ok"])


class SheetTest(unittest.TestCase):
    """The fact sheet is always filled and obeys the same cutoff."""

    def test_sheet_respects_cutoff(self):
        early = NT.get_notes("Alpha", "Charlie", iso(AS_OF - timedelta(days=8)), build())
        self.assertLess(early["sheet"]["a"]["last"]["date"], iso(AS_OF - timedelta(days=8)))


if __name__ == "__main__":
    unittest.main()
