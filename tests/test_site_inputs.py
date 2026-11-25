"""Every data file the site build can read has a declared refresher.

2026-10-19: the Stats page's backtest and track-record boxes showed scores from
10-07 for twelve days, because data/backtest_report.json and
data/walkforward_report.json were only rewritten when someone ran them by hand.
This test finds every data file named by any repo module the site build imports
(viewer/build_bundle.py, followed through its imports) and fails when one is not
in INPUTS below, so a new input cannot be added without saying what keeps it
current. Entries refreshed by pipeline/daily_refresh.py must name the function
that does it, and that function must be called there.
"""
import modulefinder
import os
import re
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402

ROOT = paths.ROOT
REFRESH = os.path.join(ROOT, "pipeline", "daily_refresh.py")

# file -> who keeps it current. "refresh:<fn>" = a call in daily_refresh.py (live and/or daily run);
# anything else is a stated reason the file changes only by hand or on its own schedule.
INPUTS = {
    "matches.json": "refresh:collect_liquipedia.main",
    "matches_lower.json": "refresh:refresh_lower",
    "team_aliases.json": "refresh:collect_liquipedia.main",
    "lineups.json": "refresh:lineups.main",
    "roster_status.json": "refresh:record_roster_status",
    "event_lineups.json": "refresh:refresh_event_lineups",
    "backtest_report.json": "refresh:refresh_reports",
    "walkforward_report.json": "refresh:refresh_reports",
    "roster_events.json": "refresh:refresh_rosters",
    "roster_overrides.json": "manual: dated roster overrides Jack supplies",
    "inactive_teams.json": "manual: teams that stopped competing",
    "hltv_players.json": "manual: HLTV profile ids for player-name links, looked up by hand",
    "team_logos.json": "manual: hand-picked team logos (read by fetch_assets in refresh_assets)",
    "notes_facts.json": "frozen: no writer since the web-facts fetch was retired on 2026-11-11; "
                        "notes_facts.FACT_MAX_AGE_DAYS keeps its old facts off the latest notes",
    "notes_summaries.json": "workflow: .github/workflows/notes-facts.yml",
    "veto_dist_cache.json": "build cache: rewritten by the site build itself",
    "assets.json": "refresh:refresh_assets",
    "vrs_snapshots.json": "refresh:refresh_vrs",
    # written by evaluation/fit_weights.py (gitignored): present only where the weights were refitted
    "fit_report.json": "manual: rewritten only when the weights are refitted (a model change)",
    "calibration.json": "workflow: .github/workflows/daily-refresh.yml (ledger/ledger_refit.py, step refit)",
    "cc_registry.json": "registry act (ledger/ledger_cc.py admit) + daily-refresh.yml step cc_control",
    "cc_champion.json": "registry act (ledger/ledger_cc.py admit) + daily-refresh.yml step cc_control",
    # named by ledger_contract, which build_viewer imports for match_key; the site build does not read them
    "ledger_checkpoint.json": "workflow: .github/workflows/daily-refresh.yml (pipeline/ledger_refresh.py)",
    "ledger_metrics.json": "workflow: .github/workflows/daily-refresh.yml (pipeline/ledger_refresh.py)",
    "ledger_audit.json": "workflow: .github/workflows/daily-refresh.yml (pipeline/ledger_refresh.py)",
    "ledger_dispositions.json": "manual: written dispositions of audit flags (absent until the first one)",
}


def build_modules():
    mf = modulefinder.ModuleFinder(path=[os.path.join(ROOT, d) for d in paths.CODE_DIRS] + [ROOT])
    mf.run_script(os.path.join(ROOT, "viewer", "build_bundle.py"))
    return sorted(os.path.abspath(m.__file__) for m in mf.modules.values()
                  if m.__file__ and os.path.abspath(m.__file__).startswith(ROOT))


def named_inputs(modules):
    found = {}
    for p in modules:
        with open(p, encoding="utf-8") as f:
            src = f.read()
        for name in re.findall(r"""["']([a-z0-9_-]+\.json)["']""", src):
            if os.path.exists(os.path.join(paths.DATA, name)) or os.path.exists(os.path.join(paths.VIEWER, name)):
                found.setdefault(name, os.path.relpath(p, ROOT).replace(os.sep, "/"))
    return found


class TestSiteInputs(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.modules = build_modules()
        cls.found = named_inputs(cls.modules)
        with open(REFRESH, encoding="utf-8") as f:
            cls.refresh_src = f.read()


    def test_every_input_has_a_declared_refresher(self):
        # the bundle itself, the notes snapshot and the ledger inputs are build outputs, not inputs
        missing = {n: where for n, where in self.found.items()
                   if n not in INPUTS and n not in ("data-bundle.json", "notes-inputs.json", "ledger-inputs.json")}
        self.assertEqual(missing, {}, "data files the site build reads with no entry in INPUTS (file: first module "
                                      "naming it). Add each with the step that keeps it current.")

    def test_refresh_owners_are_called_by_the_refresh(self):
        for name, owner in INPUTS.items():
            if owner.startswith("refresh:"):
                fn = owner.split(":", 1)[1]
                self.assertRegex(self.refresh_src, re.escape(fn) + r"\b",
                                 f"{name}: {fn} is not called in pipeline/daily_refresh.py")


class TestReportFreshnessCheck(unittest.TestCase):
    """checks/validate_freshness.py check E: the reports must cover the newest series."""

    def write(self, d, matches_to, bt_to, wf_to):
        import json
        files = {"matches.json": [{"date": "2026-10-01", "best_of": 3}, {"date": matches_to, "best_of": 3}],
                 "backtest_report.json": {"data": {"test_range": ["2025-11-01", bt_to]}},
                 "walkforward_report.json": {"oof_range": ["2024-11-02", wf_to]}}
        for name, obj in files.items():
            if obj is not None:
                with open(os.path.join(d, name), "w", encoding="utf-8") as f:
                    json.dump(obj, f)

    def check(self, *dates, drop=None):
        import tempfile
        import validate_freshness as vf
        with tempfile.TemporaryDirectory() as d:
            self.write(d, *dates)
            if drop:
                os.remove(os.path.join(d, drop))
            return vf.report_problems(d)


    def test_a_report_behind_the_data_fails(self):
        probs = self.check("2026-10-19", "2026-10-07", "2026-10-19")
        self.assertEqual(len(probs), 1)
        self.assertIn("backtest_report.json covers series to 2026-10-07", probs[0])
        self.assertIn("12 days behind", probs[0])


if __name__ == "__main__":
    unittest.main()
