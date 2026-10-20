"""viewer/events.py participant parsing on SYNTHETIC wikitext: a team Liquipedia
moved to {{FormerParticipants}} (withdrew / replaced) is not a participant."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402,F401

import events as E  # noqa: E402

PAGE = """
{{TeamParticipants
|{{Opponent|Alpha
|players={{Persons
|{{Person|a1}}
|{{Person|role=coach|ac}}
}}
}}
|{{Opponent|Bravo
|players={{Persons
|{{Person|b1}}
}}
|notes={{Notes|{{Notes|October 9th - '''[[Charlie]]''' withdraw; replaced by '''[[Bravo]]'''.}}}}
}}
}}
{{FormerParticipants
|{{TeamParticipants
|{{Opponent|Charlie
|players={{Persons
|{{Person|c1}}
}}
}}
}}
}}
"""


class FormerParticipantsTest(unittest.TestCase):
    def test_former_participant_left_out(self):
        got = E.parse_participants(PAGE, {})
        self.assertEqual(sorted(got), ["Alpha", "Bravo"])
        self.assertEqual(got["Alpha"]["coach"], ["ac"])



class TestEloTopTeams(unittest.TestCase):
    """The site's extra team pool is the Elo top n among teams active in the window."""

    def test_active_teams_by_elo(self):
        from datetime import date

        class H:
            games = {"Old": [{"date": date(2026, 1, 1)}], "Hi": [{"date": date(2026, 10, 1)}],
                     "Lo": [{"date": date(2026, 10, 2)}], "None": []}
            elo = {"Old": 1900, "Hi": 1700, "Lo": 1500, "None": 1500}
        self.assertEqual(E.elo_top_teams(H, date(2026, 10, 19)), ["Hi", "Lo"])
        self.assertEqual(E.elo_top_teams(H, date(2026, 10, 19), n=1), ["Hi"])

if __name__ == "__main__":
    unittest.main()
