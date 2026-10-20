"""checks/vrs_divergence.py: the three flags on synthetic tables, and the
regression case that motivated it (The MongolZ vs BIG, 2026-10-20) on the
real data."""
import os
import sys
import unittest
from datetime import date

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402,F401

import backtest as bt  # noqa: E402
import vrs_divergence as V  # noqa: E402
import vrs_ref  # noqa: E402

TEAMS = [f"T{i:02d}" for i in range(1, 41)]


def snap(as_of, published, order, pts=None):
    """order: team names best first; points fall by 10 a place unless given."""
    pts = pts or {}
    return {"as_of": as_of, "published": published,
            "rows": [[i + 1, pts.get(t, 2000 - 10 * i), t, t] for i, t in enumerate(order)]}


class Flags(unittest.TestCase):
    def setUp(self):
        self.elo = {t: i + 1 for i, t in enumerate(TEAMS)}

    def test_quiet_when_both_agree(self):
        snaps = [snap("2026-10-05", "2026-10-05", TEAMS)]
        rep = V.check(date(2026, 10, 20), self.elo, {}, [("T01", "T02", 0.7, "x")], snaps)
        self.assertEqual((rep["rank"], rep["stale"], rep["matchup"]), ([], [], []))

    def test_matchup_favourite_far_below_on_vrs(self):
        order = [t for t in TEAMS if t != "T03"]
        order.insert(3 + V.MATCHUP_PLACES + 2, "T03")       # Elo #3, VRS pool #11: T04 (#3) far above
        snaps = [snap("2026-10-05", "2026-10-05", order)]
        rep = V.check(date(2026, 10, 20), self.elo, {}, [("T03", "T04", 0.7, "T03 vs T04")], snaps)
        self.assertEqual([f["favourite"] for f in rep["matchup"]], ["T03"])
        rep = V.check(date(2026, 10, 20), self.elo, {}, [("T03", "T04", 0.3, "T03 vs T04")], snaps)
        self.assertEqual(rep["matchup"], [])                  # T04 favoured: VRS agrees

    def test_rank_gap(self):
        order = [t for t in TEAMS if t != "T02"]
        order.insert(1 + V.RANK_GAP, "T02")
        rep = V.check(date(2026, 10, 20), self.elo, {}, [], [snap("2026-10-05", "2026-10-05", order)])
        self.assertIn("T02", [f["team"] for f in rep["rank"]])

    def test_stale_rating(self):
        snaps = [snap("2026-08-03", "2026-08-03", TEAMS),
                 snap("2026-10-05", "2026-10-05", TEAMS, {"T05": 1960 + V.STALE_VRS_POINTS})]
        last = {"T05": date(2026, 8, 10), "T06": date(2026, 8, 10)}
        rep = V.check(date(2026, 10, 20), self.elo, last, [], snaps)
        self.assertEqual([f["team"] for f in rep["stale"]], ["T05"])      # T06 idle too, but VRS still

    def test_no_table_published_yet(self):
        rep = V.check(date(2026, 10, 5), self.elo, {}, [("T01", "T02", 0.7, "x")],
                      [snap("2026-10-05", "2026-10-05", TEAMS[::-1])])
        self.assertIsNone(rep["snapshot"])


class MongolzBigRegression(unittest.TestCase):
    """2026-10-20, 1win Private Club #2: the site had The MongolZ at 71.43% over
    BIG (Elo 1493, #13 vs 1372, #28). The newest VRS table published before the
    match (2026-10-05) has BIG #25 (1482 pts) and The MongolZ #49 (1318 pts)."""

    def test_trips_the_matchup_flag(self):
        day = date(2026, 10, 20)
        h = bt.Replay(bt.load_matches(), bt.load_lower()).until(day)
        pool = [t for t, g in h.games.items() if g and (day - g[-1]["date"]).days <= bt.ACTIVE_DAYS]
        elo_rank = {t: i + 1 for i, t in enumerate(sorted(pool, key=lambda t: -h.elo[t]))}
        self.assertEqual((elo_rank["The MongolZ"], elo_rank["BIG"]), (13, 28))
        self.assertEqual(vrs_ref.snapshot_for(day)["as_of"], "2026-10-05")
        rep = V.check(day, elo_rank, {}, [("The MongolZ", "BIG", 0.7143, "The MongolZ vs BIG")])
        f = [x for x in rep["matchup"] if x["favourite"] == "The MongolZ"]
        self.assertEqual(len(f), 1)
        self.assertEqual((f[0]["vrs_world"], f[0]["vrs_points"]), ([49, 25], [1318, 1482]))
        self.assertIn("The MongolZ", [x["team"] for x in rep["rank"]])


if __name__ == "__main__":
    unittest.main()
