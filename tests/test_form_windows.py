"""Form evidence (backtest.History.form_evidence), the engine's form options
(predictor form_mode / form_uncertainty) and the build's form guardrails
(viewer/build_viewer.form_guard / guardrail_lines); docs/fixes/fix-form-windows.md."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402,F401

import predictor as pr  # noqa: E402


class EngineOptions(unittest.TestCase):
    def test_raw_mode_ignores_the_new_inputs(self):
        base = {"team_a": "A", "team_b": "B", "rating_a": 1.02, "rating_b": 0.97, "form30_a": 0.6, "form30_b": 0.4,
                "n30_a": 5, "n30_b": 5}
        extra = dict(base, form_adj_a=0.2, form_adj_b=-0.2, form_neff_a=4, form_neff_b=4)
        self.assertEqual(pr.predict_match(dict(base))["p_a_exact"], pr.predict_match(extra)["p_a_exact"])


if __name__ == "__main__":
    unittest.main()
