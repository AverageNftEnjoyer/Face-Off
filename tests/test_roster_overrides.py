"""Unit tests for manual roster overrides in lineup_features.py.

All fixtures are SYNTHETIC (made-up teams and players); nothing is written to data/.
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402,F401  (puts every code folder on sys.path)
import lineup_features as LF  # noqa: E402
import roster_overrides_check as chk  # noqa: E402

OLD = ["o1", "o2", "o3", "o4", "o5"]
NEW = ["n1", "n2", "n3", "n4", "n5"]
SUB = ["o1", "o2", "o3", "o4", "s9"]


def day(i):
    return f"2025-03-{i:02d}"


def fixture(n=12):
    """SYNTHETIC: team Alpha plays Bravo each day 1..n with a fixed old five."""
    matches, lineups = [], {}
    for i in range(1, n + 1):
        matches.append({"date": day(i), "team_a": "Alpha", "team_b": "Bravo"})
        lineups[f"{day(i)}|Alpha|Bravo"] = {"a": OLD, "b": ["b1", "b2", "b3", "b4", "b5"]}
    return matches, lineups


def ov(frm, players, kind="roster_change", until=None):
    return {"team": "Alpha", "from": frm, "players": players, "kind": kind,
            "until": until, "note": ""}


def feats(matches, lineups, ovs, d, team="Alpha"):
    return LF.features(LF.team_history(matches, lineups, ovs).get(team, []), d)


class DateCutoff(unittest.TestCase):
    def test_applies_from_date_forward_only(self):
        m, l = fixture()
        h = LF.team_history(m, l, [ov(day(6), NEW)])
        rows = dict(h["Alpha"])
        for i in range(1, 6):
            self.assertEqual(tuple(rows[day(i)]), tuple(OLD), day(i))
        for i in range(6, 13):
            self.assertEqual(tuple(rows[day(i)]), tuple(NEW), day(i))


class Leakage(unittest.TestCase):
    def test_override_at_or_after_D_cannot_change_day_D(self):
        m, l = fixture()
        for i in range(2, 13):
            D = day(i)
            clean = feats(m, l, [], D)
            for later in (D, day(min(i + 1, 28)), "2025-04-15"):
                for kind, five in (("roster_change", NEW), ("stand_in", SUB)):
                    self.assertEqual(feats(m, l, [ov(later, five, kind)], D), clean,
                                     f"D={D} override={later} {kind}")


class CheckScript(unittest.TestCase):
    PLAYERS = set(OLD + NEW + ["s9"])
    TEAMS = {"Alpha", "Bravo"}


    def test_committed_file_is_valid_list(self):
        self.assertIsInstance(LF.load_overrides(), list)
        import json
        with open(LF.OVERRIDES_PATH, encoding="utf-8") as f:
            raw = json.load(f)
        self.assertEqual(chk.check(raw, set(), set())[0], [])


if __name__ == "__main__":
    unittest.main()
