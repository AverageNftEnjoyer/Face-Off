"""stats_build.py: the counted data.stats section on tiny synthetic inputs."""
import json
import os
import sys
import unittest
from datetime import date

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402,F401  (puts every code folder on sys.path)

import stats_build as SB  # noqa: E402

AS_OF = date(2026, 6, 1)
X5 = ["a", "b", "c", "d", "e"]
Y5 = ["v", "w", "x", "y", "z"]


def series(d, a, b, winner, maps, bo=3, event="Cup"):
    return {"date": d, "event": event, "team_a": a, "team_b": b, "winner": winner, "best_of": bo,
            "maps": [{"map": mp, "winner": w} for mp, w in maps], "tier": "S"}


MATCHES = [
    series("2026-05-01", "X", "Y", "X", [("Mirage", "X"), ("Nuke", "X")]),
    series("2026-05-05", "X", "Y", "Y", [("Mirage", "Y"), ("Nuke", "X"), ("Inferno", "Y")], event="Open"),
    series("2026-05-10", "Y", "X", "X", [("Mirage", "X"), ("Nuke", "Y"), ("Inferno", "X")]),
    series("2026-05-12", "X", "Z", "X", [("Ancient", "X")], bo=1),
    series("2026-05-20", "X", "Y", "X", [("Mirage", "X"), ("Nuke", "X")]),
]
# X: L-W in order -> W, L, W, W, W: current W3, best 3
LINEUPS = {
    "2026-05-01|X|Y": {"a": X5, "b": Y5},
    "2026-05-05|X|Y": {"a": ["a", "b", "c", "d", "s"], "b": Y5},      # one-series stand-in
    "2026-05-10|Y|X": {"a": Y5, "b": X5},
    "2026-05-12|X|Z": {"a": ["a", "b", "c", "f", "g"]},               # new era
    "2026-05-20|X|Y": {"a": ["a", "b", "c", "f", "g"], "b": Y5},
}
# one event map: X (t1) 13-10 over Y; X CT half 8 won, T half 5 won
EVENTS = [{"matches": [{
    "t1": "X", "t2": "Y", "w1": 2, "w2": 0, "finished": True, "day": "2026-05-01", "bo": 3,
    "maps": [{"map": "Mirage", "s1": 13, "s2": 10, "w": 1, "side1": {"ct": 8, "t": 5},
              "side2": {"ct": 7, "t": 3}, "ot": 0, "first1": "ct"},
             {"map": "Nuke", "s1": 16, "s2": 14, "w": 1, "side1": {"ct": 6, "t": 6},
              "side2": {"ct": 6, "t": 6}, "ot": 6, "first1": "t"}]}]}]
TRACE = {
    "X": [["2026-04-01", 1500], ["2026-05-01", 1510], ["2026-05-05", 1500], ["2026-05-10", 1512],
          ["2026-05-12", 1518], ["2026-05-20", 1530]],
    "Y": [["2026-04-01", 1550], ["2026-05-01", 1540], ["2026-05-05", 1550], ["2026-05-10", 1538],
          ["2026-05-20", 1528]],
    "Z": [["2026-05-12", 1490]],
}
TEAMS = {"X": {"elo": 1530}, "Y": {"elo": 1528}, "Z": {"elo": 1490}}
VRS = {"date": "2026-05-30", "standings": {"global": [{"rank": 2, "name": "Y", "points": 900},
                                                      {"rank": 1, "name": "X", "points": 1000}]}}


def build():
    return SB.build(EVENTS, TEAMS, MATCHES, LINEUPS, VRS, TRACE, AS_OF, players={"a": {}})


class StatsBuildTest(unittest.TestCase):
    def test_records_and_streaks(self):
        x = build()["teams"]["X"]
        self.assertEqual(x["rec"]["all"], [4, 1])
        self.assertEqual(x["rec"]["d90"], [4, 1])
        self.assertEqual(x["rec"]["maps90"], [8, 3])
        self.assertEqual(x["streak"], ["W", 3])
        self.assertEqual(x["best"], 3)
        self.assertEqual(build()["teams"]["Y"]["streak"], ["L", 2])
        self.assertEqual(x["sl"], {"20": 2, "21": 1, "12": 1, "02": 0})

    def test_side_round_math(self):
        x = build()["teams"]["X"]["maps"]["Mirage"]
        self.assertEqual((x["n"], x["w"], x["rn"], x["rd"]), (4, 3, 1, 3))
        # CT: won 8, played 8 + Y's T rounds (3); T: won 5, played 5 + Y's CT rounds (7)
        self.assertEqual(x["ct"], [8, 11])
        self.assertEqual(x["t"], [5, 12])
        self.assertEqual((x["hw"], x["hl"]), (10.0, None))
        y = build()["teams"]["Y"]["maps"]["Mirage"]
        self.assertEqual(y["ct"], [7, 12])
        self.assertEqual(y["t"], [3, 11])
        self.assertEqual((y["rd"], y["hw"], y["hl"]), (-3, None, 10.0))
        self.assertEqual(build()["teams"]["X"]["ot"], [1, 2])
        # overtime rounds are not in the side counts
        self.assertEqual(build()["teams"]["X"]["maps"]["Nuke"]["ct"], [6, 12])
        meta = build()["maps"]
        self.assertEqual(meta["Mirage"], {"n": 1, "ct": round(15 / 23, 4), "rounds": 23.0, "ot": 0.0, "close": 1.0})
        self.assertEqual(meta["Nuke"]["ot"], 1.0)
        self.assertEqual(meta["Nuke"]["rounds"], 24.0)

    def test_side_helper_is_symmetric(self):
        mp = EVENTS[0]["matches"][0]["maps"][0]
        a, b = SB.map_sides(mp, True), SB.map_sides(mp, False)
        self.assertEqual(a[2][1] + a[3][1], b[2][1] + b[3][1])      # same regulation rounds
        self.assertEqual(a[2][1], b[3][1])                          # X's CT rounds are Y's T rounds
        self.assertIsNone(SB.map_sides({"map": "Mirage", "s1": None, "s2": None}, True))

    def test_eras_keep_a_one_series_stand_in(self):
        eras = build()["teams"]["X"]["eras"]
        self.assertEqual(len(eras), 2)
        self.assertEqual(eras[0], {"p": ["a", "b", "c", "f", "g"], "from": "2026-05-12", "to": "2026-05-20",
                                   "n": 2, "w": 2})
        self.assertEqual(eras[1], {"p": X5, "from": "2026-05-01", "to": "2026-05-10", "n": 3, "w": 2})

    def test_player_team_history(self):
        p = build()["players"]
        a = p["a"]
        self.assertEqual((a["n"], a["w"], a["ev"]), (5, 4, 2))
        self.assertEqual(a["teams"], [{"team": "X", "from": "2026-05-01", "to": "2026-05-20",
                                       "n": 5, "w": 4, "mw": 8, "ml": 3}])
        self.assertEqual(a["mates"][:3], [["b", 5], ["c", 5], ["d", 3]])
        self.assertEqual(p["s"]["teams"][0]["n"], 1)
        self.assertEqual(p["v"]["teams"][0], {"team": "Y", "from": "2026-05-01", "to": "2026-05-20",
                                              "n": 4, "w": 1, "mw": 3, "ml": 7})

    def test_elo_rank_leaves_out_idle_teams(self):
        # W is rated above everyone but last played 120 days before AS_OF: it keeps its Elo, not a rank
        teams = dict(TEAMS, W={"elo": 1700})
        trace = dict(TRACE, W=[["2026-02-01", 1700]])
        s = SB.build(EVENTS, teams, MATCHES, LINEUPS, VRS, trace, AS_OF, players={"a": {}})
        self.assertEqual([r[0] for r in s["elo_rank"]], ["X", "Y", "Z"])
        self.assertEqual(s["elo_rank"][0][2], 1)

    def test_elo_rank_history_and_recent(self):
        s = build()
        self.assertEqual(s["elo_rank"], [["X", 1530, 1, 2], ["Y", 1528, 2, 1], ["Z", 1490, 3, None]])
        x = s["teams"]["X"]
        self.assertEqual(x["elo"][-1], ["2026-05-20", 1530])
        dates = [d for d, _ in x["elo"]]
        self.assertEqual(dates, sorted(dates))
        self.assertEqual(x["peak"][0], 1)
        self.assertEqual(x["recent"][0], ["2026-05-20", "Y", 2, 0, 1538, "Cup", 3])
        self.assertEqual(x["recent"][1], ["2026-05-12", "Z", 1, 0, None, "Cup", 1])
        self.assertEqual(s["vrs"]["global"], [[1, "X", 1000], [2, "Y", 900]])
        self.assertEqual(s["vrs"]["europe"], [])

    def test_deterministic(self):
        a = json.dumps(build(), sort_keys=False)
        self.assertEqual(a, json.dumps(build(), sort_keys=False))
        self.assertEqual(a, json.dumps(SB.build(EVENTS, dict(reversed(TEAMS.items())), list(MATCHES),
                                                dict(reversed(LINEUPS.items())), VRS, TRACE, AS_OF,
                                                players={"a": {}})))


if __name__ == "__main__":
    unittest.main()
