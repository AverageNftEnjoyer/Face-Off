"""Second results source (collectors/valve_results.py), the cross-source report
(checks/cross_source_check.py) and the cross_source gate. Every fixture is
SYNTHETIC (made-up teams, dates and pages); nothing touches the network or the
real cache."""
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402  (puts every code folder on sys.path)

import data_gates as gates  # noqa: E402
import valve_results as vr  # noqa: E402
from collect_liquipedia import stable_match_id  # noqa: E402


def page(team, rows):
    """A Valve roster detail page in the repository's markdown layout.
    rows: [(local id, date, opponent, 'W'|'L')]"""
    head = (f"### Roster Details<br />\nTeam Name: {team}<br />\nRoster: a, b, c, d, e<br />\n\n"
            "| Match Played | Match ID | Date       | Opponent      | W/L | Age Weight | Event Weight |"
            " Bounty Collected | Opponent Network | LAN Wins  | H2H Adj. | Roster |\n"
            "| -: | -: | :- | :- | :- | :- | :- | :- | :- | :- | -: | :- |\n")
    body = "".join(f"| {n} | {lid} | {d} | {opp} | {wl} | 1.000 | - | - | - | - | 1.00 | a, b, c, d, e |\n"
                   for n, (lid, d, opp, wl) in enumerate(rows, 1))
    tail = ("\n| Event Date | Age Weight | Prize Winnings | Scaled Winnings |\n| :- | -: | :- | :- |\n"
            "| 2030-01-05 |      1.000 | $1,000.00    | $1,000.00     |\n")
    return head + body + tail


def path(snap, n, slug):
    return f"live/2030/details/{snap}/{n:04d}--{slug}--a-b-c-d-e.md"


def pm(date, a, b, winner, event="Cup", ext=""):
    """A primary (matches.json-shaped) series."""
    return {"match_id": stable_match_id(date, a, b, event, ext), "date": date, "event": event,
            "event_page": event, "team_a": a, "team_b": b, "winner": winner, "best_of": 3,
            "maps": [{"map": "Mirage", "winner": winner}, {"map": "Nuke", "winner": winner}],
            "tier": "S", "ext_match_id": ext or None}


def second_file(records, snaps=("2030_02_04",)):
    spans = {}
    for r in records:
        for t in (r["team_a"], r["team_b"]):
            spans[t] = [["2029-08-01", "2030-02-04"]]
    return {"snapshots": list(snaps), "spans": spans, "series": records}


def sec(date, a, b, winner, snap="2030_02_04"):
    a, b = sorted((a, b))
    return vr.make_record(date, a, b, winner, snap, snap, (a, b))


class TestGate(unittest.TestCase):
    def setUp(self):
        self.second = second_file([sec("2030-01-10", "Team Alpha", "Bravo Esports", "Team Alpha"),
                                   sec("2030-01-20", "Delta", "Charlie Gaming", "Delta")])
        self.old = [pm("2030-01-10", "Team Alpha", "Bravo Esports", "Team Alpha"),
                    pm("2030-01-20", "Delta", "Charlie Gaming", "Delta")]

    def test_unchanged_data_passes(self):
        out = gates.gate_cross_source(self.old, [dict(m) for m in self.old], self.second)
        self.assertEqual(out["problems"], [])
        self.assertEqual(out["agreement_rate"], 1.0)

    def test_flipped_winner_fails(self):
        new = [dict(m) for m in self.old]
        new[1] = pm("2030-01-20", "Delta", "Charlie Gaming", "Charlie Gaming")
        out = gates.gate_cross_source(self.old, new, self.second)
        self.assertEqual(len(out["problems"]), 1)
        self.assertEqual(out["new_disagreements"][0]["match_id"], new[1]["match_id"])


    def test_missing_second_source_never_blocks(self):
        out = gates.gate_cross_source(self.old, self.old, {"series": []})
        self.assertNotIn("problems", out)
        self.assertIn("skipped", out["note"])


if __name__ == "__main__":
    unittest.main()
