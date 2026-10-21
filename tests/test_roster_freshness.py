"""checks/roster_freshness.py and model/roster_state.py on SYNTHETIC data: a stale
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

    def test_team_with_no_liquipedia_page(self):
        # CI 2026-10-20: "PRIVATE" (1win Private Club's undisclosed team) had an upcoming
        # match; its team template links a page that does not exist, and the lookup
        # that ran said "missing". A proven, recently re-checked absence warns and
        # marks the roster unverified; it does not fail the build.
        base = dict(teams={"PRIVATE": "2026-10-20"}, checked={"PRIVATE": "2026-10-20"}, squads={},
                    pages={}, shown={})
        res = RFR.assess(date(2026, 10, 20), **base, absent={"PRIVATE": "2026-10-20"})
        self.assertEqual(res["fail"], {})
        self.assertIn("PRIVATE", res["absent"])
        # never looked up at all (our pipeline's gap): still a hard fail
        res = RFR.assess(date(2026, 10, 20), **base)
        self.assertIn("never been read", res["fail"]["PRIVATE"][0])
        # reported missing once, but not re-checked within the SLA: fail
        old = dict(base, checked={})
        res = RFR.assess(date(2026, 10, 20), **old, absent={"PRIVATE": "2026-10-14"})
        self.assertIn("not re-checked", res["fail"]["PRIVATE"][0])

    def test_out_of_scope_team_is_not_checked(self):
        self.assertEqual(RFR.assess(TODAY, {}, {}, {"T": SQUAD}, {}, {})["teams"], 0)


class TestRosterStatePointInTime(unittest.TestCase):
    def test_five_on_follows_the_dates(self):
        self.assertEqual(RS.five_on(SQUAD, "2026-09-01"), sorted(["a", "b", "c", "old1", "old2"]))
        self.assertEqual(RS.five_on(SQUAD, "2026-09-20"), ["a", "b", "c"])     # benched, nobody signed yet
        self.assertEqual(RS.five_on(SQUAD, "2026-10-05"), NOW)                 # a move dated D counts on D
        self.assertEqual(RS.last_change(SQUAD, "2026-10-04"), "2026-09-15")    # no knowledge of 10-05 before it

    def test_together_counts_only_earlier_series_of_this_five(self):
        store = {"squads": {"T": SQUAD}, "pages": {
            "Cup/A": {"T": sorted(["a", "b", "c", "old1", "old2"])}, "Cup/B": {"T": NOW}}}
        series = [{"date": "2026-08-01", "team_a": "T", "team_b": "U", "event_page": "Cup/A", "maps": [{}, {}]},
                  {"date": "2026-10-10", "team_a": "T", "team_b": "U", "event_page": "Cup/B", "maps": [{}, {}, {}]},
                  {"date": "2026-10-19", "team_a": "T", "team_b": "U", "event_page": "Cup/B", "maps": [{}]}]
        ix = RS.Index(series, store)
        st = ix.state("T", "2026-10-19")
        self.assertEqual(st["five"], NOW)
        self.assertEqual(st["together"], [1, 3])      # the 10-10 series only; 10-19 is the match itself
        self.assertEqual(st["since"], "2026-10-05")
        self.assertEqual(st["moves"][0][0], "2026-10-05")
        self.assertEqual(ix.state("T", "2026-10-20")["together"], [2, 4])


if __name__ == "__main__":
    unittest.main()
