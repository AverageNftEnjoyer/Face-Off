"""checks/roster_freshness.py and insights/roster_state.py on SYNTHETIC data: a stale
lineup must make the check fail, and roster state must be point-in-time."""
import os
import sys
import unittest
from datetime import date

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402,F401

import roster_freshness as RFR  # noqa: E402
import roster_state as RS  # noqa: E402

TODAY = date(2026, 10, 19)
# a team that benched two players on 09-15 and signed two on 10-05 (the MongolZ case)
SQUAD = [["a", "2023-01-01", ""], ["b", "2023-01-01", ""], ["c", "2023-01-01", ""],
         ["old1", "2026-07-12", "2026-09-15"], ["old2", "2026-07-12", "2026-09-15"],
         ["new1", "2026-10-05", ""], ["new2", "2025-12-31", "2026-07-12"], ["new2", "2026-10-05", ""]]
NOW = sorted(["a", "b", "c", "new1", "new2"])


def assess(**kw):
    args = dict(teams={"T": "2026-10-20"}, checked={"T": "2026-10-19"}, squads={"T": SQUAD},
                pages={"T": (NOW, "2026-10-06")}, shown={"T": NOW}, published=None, cards=None)
    args.update(kw)
    return RFR.assess(TODAY, **args)


class TestFreshnessCheck(unittest.TestCase):
    def test_current_data_passes(self):
        self.assertEqual(assess()["fail"], {})

    def test_stale_lineup_card_fails(self):
        # the match card's note was read from Valve lineups known through 09-09,
        # before the 10-05 squad move: the 2026-10-20 failure, which must fire
        card = {"k": "change", "src": "lineups", "thru": "2026-09-09", "r": "2 new players: old1, old2"}
        res = assess(cards={"T": [card]})
        self.assertIn("T", res["fail"])
        self.assertIn("2026-10-05", res["fail"]["T"][0])
        # the same note from the squad history is fine
        self.assertEqual(assess(cards={"T": [dict(card, src="squad", thru="2026-10-19")]})["fail"], {})

    def test_unverified_page_fails_after_sla(self):
        old = (date.fromordinal(TODAY.toordinal() - RFR.SLA_DAYS - 1)).isoformat()
        res = assess(checked={"T": old}, pages={"T": (NOW, old)})
        self.assertIn("last verified", res["fail"]["T"][0])
        edge = (date.fromordinal(TODAY.toordinal() - RFR.SLA_DAYS)).isoformat()
        self.assertEqual(assess(checked={"T": edge}, pages={"T": (NOW, edge)})["fail"], {})

    def test_upstream_move_not_ingested_fails(self):
        # the team page already lists a new player the squad data does not have
        page = sorted(["a", "b", "c", "new1", "x"])
        res = assess(pages={"T": (page, "2026-10-19")}, shown={"T": page})
        self.assertTrue(any("not ingested" in r for r in res["fail"]["T"]))

    def test_site_roster_behind_fails(self):
        res = assess(shown={"T": ["a", "b", "c", "old1", "old2"]})
        self.assertTrue(any("site shows" in r for r in res["fail"]["T"]))


class TestRosterStatePointInTime(unittest.TestCase):
    def test_five_on_follows_the_dates(self):
        self.assertEqual(RS.five_on(SQUAD, "2026-09-01"), sorted(["a", "b", "c", "old1", "old2"]))
        self.assertEqual(RS.five_on(SQUAD, "2026-09-20"), ["a", "b", "c"])     # benched, nobody signed yet
        self.assertEqual(RS.five_on(SQUAD, "2026-10-05"), NOW)                 # a move dated D counts on D
        self.assertEqual(RS.last_change(SQUAD, "2026-10-04"), "2026-09-15")    # no knowledge of 10-05 before it


if __name__ == "__main__":
    unittest.main()
