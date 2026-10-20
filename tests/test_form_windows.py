"""Form evidence (backtest.History.form_evidence), the engine's form options
(predictor form_mode / form_uncertainty) and the build's form guardrails
(viewer/build_viewer.form_guard / guardrail_lines); docs/fix-form-windows.md."""
import copy
import os
import sys
import unittest
from datetime import date

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402,F401

import backtest as bt  # noqa: E402
import build_viewer as BV  # noqa: E402
import predictor as pr  # noqa: E402


def series(day, a, b, winner):
    return {"date": day, "team_a": a, "team_b": b, "winner": winner, "best_of": 3, "maps": [], "tier": "S"}


def history(ms):
    h = bt.History()
    for m in ms:
        h.add(m)
    return h


class Shrinkage(unittest.TestCase):
    def test_no_series_means_no_form(self):
        h = history([series("2026-01-01", "X", "Y", "X")])
        e = h.form_evidence("A", date(2026, 2, 1))
        self.assertEqual((e["adj"], e["neff"], e["n30"], e["days_since"]), (0.0, 0.0, 0, None))

    def test_tiny_sample_shrinks_toward_the_rating(self):
        # A beats an equal team once (won - expected = +0.5) vs ten times in a row
        one = history([series("2026-05-30", "A", "B1", "A")])
        ten = history([series(f"2026-05-{d:02d}", "A", f"B{d}", "A") for d in range(21, 31)])
        e1 = one.form_evidence("A", date(2026, 6, 1))
        e10 = ten.form_evidence("A", date(2026, 6, 1))
        self.assertLess(abs(e1["adj"]), 0.5 / 2)          # one series: well under half the raw residual
        self.assertGreater(e10["adj"], 2 * e1["adj"])     # more evidence -> the estimate moves further
        old = history([series("2026-02-01", "A", "B1", "A")]).form_evidence("A", date(2026, 6, 1))
        self.assertEqual(old["adj"], 0.0)                 # outside the 90-day window: nothing

    def test_tiny_sample_has_almost_no_directional_effect_in_the_engine(self):
        saved = copy.deepcopy(pr.CONFIG)
        try:
            pr.CONFIG.update(form_mode="adjusted", w_formadj=0.15)
            base = {"team_a": "A", "team_b": "B", "rating_a": 1.0, "rating_b": 1.0}
            p0 = pr.predict_match(dict(base))["p_a_exact"]
            one = history([series("2026-05-30", "A", "B1", "A")]).form_evidence("A", date(2026, 6, 1))
            p1 = pr.predict_match(dict(base, form_adj_a=one["adj"], form_adj_b=0.0, form_neff_a=one["neff"],
                                       form_neff_b=one["neff"]))["p_a_exact"]
            self.assertAlmostEqual(p0, 0.5)
            self.assertLess(abs(p1 - p0), 0.03)
        finally:
            pr.CONFIG.clear()
            pr.CONFIG.update(saved)

    def test_inactivity_is_explicit(self):
        h = history([series("2026-03-01", "A", "B", "A"), series("2026-04-10", "A", "C", "C")])
        e = h.form_evidence("A", date(2026, 4, 11))
        self.assertEqual((e["days_since"], e["prev_gap"], e["n30"], e["n_window"]), (1, 40, 1, 2))


class EngineOptions(unittest.TestCase):
    def test_raw_mode_ignores_the_new_inputs(self):
        base = {"team_a": "A", "team_b": "B", "rating_a": 1.02, "rating_b": 0.97, "form30_a": 0.6, "form30_b": 0.4,
                "n30_a": 5, "n30_b": 5}
        extra = dict(base, form_adj_a=0.2, form_adj_b=-0.2, form_neff_a=4, form_neff_b=4)
        self.assertEqual(pr.predict_match(dict(base))["p_a_exact"], pr.predict_match(extra)["p_a_exact"])

    def test_uncertainty_only_widens_the_band(self):
        saved = copy.deepcopy(pr.CONFIG)
        try:
            m = {"team_a": "A", "team_b": "B", "rating_a": 1.03, "rating_b": 0.96, "form_neff_a": 0.5,
                 "form_neff_b": 4.0, "days_since_a": 1, "prev_gap_a": 40}
            r0 = pr.predict_match(dict(m))
            pr.CONFIG["form_uncertainty"] = True
            r1 = pr.predict_match(dict(m))
            self.assertEqual(r0["p_a_exact"], r1["p_a_exact"])
            self.assertLess(r1["confidence_interval"][0], r0["confidence_interval"][0])
            self.assertGreater(r1["confidence_interval"][1], r0["confidence_interval"][1])
        finally:
            pr.CONFIG.clear()
            pr.CONFIG.update(saved)


def ev(n30, adj=0.0, days=1, gap=10):
    return {"n30": n30, "adj": adj, "neff": float(n30), "resid": 0.0, "n_window": n30, "days_since": days,
            "prev_gap": gap, "opp_elo": 1500.0}


class Guardrails(unittest.TestCase):
    def test_minimum_evidence_flag(self):
        meta = {"elo_a": 1550, "elo_b": 1450, "form_ev_a": ev(1, gap=40), "form_ev_b": ev(4)}
        self.assertEqual(BV.form_guard(meta), ["thin_a"])
        meta["form_ev_a"] = ev(BV.FORM_MIN_SERIES_30)
        self.assertEqual(BV.form_guard(meta), [])

    def test_disagreement_flag(self):
        meta = {"elo_a": 1550, "elo_b": 1450, "form_ev_a": ev(4, -BV.FORM_DISAGREE), "form_ev_b": ev(4, 0.01)}
        self.assertEqual(BV.form_guard(meta), ["disagree"])
        meta["form_ev_a"] = ev(4, -0.01)
        self.assertEqual(BV.form_guard(meta), [])

    def test_flags_are_printed_for_scheduled_calls_only(self):
        pred = {"p": 0.71, "g": ["thin_a"], "ev": [BV.form_ev_row(ev(1, gap=40)), BV.form_ev_row(ev(4))]}
        events = [{"name": "Cup", "matches": [
            {"t1": "A", "t2": "B", "day": "2026-10-20", "finished": False, "pred": pred},
            {"t1": "A", "t2": "C", "day": "2026-10-18", "finished": True, "pred": pred}]}]
        lines = BV.guardrail_lines(events)
        self.assertEqual(len(lines), 1)
        self.assertIn("A has 1 rated series in 30 days, back from a 40-day gap", lines[0])


class MongolzBigRegression(unittest.TestCase):
    """2026-10-20, 1win Private Club #2: The MongolZ 71.43% over BIG."""

    def test_card_evidence_and_flag(self):
        day = date(2026, 10, 20)
        h = bt.Replay(bt.load_matches(), bt.load_lower()).until(day)
        inp, meta = h.features({"date": day.isoformat(), "team_a": "The MongolZ", "team_b": "BIG", "best_of": 3,
                                "maps": []})
        mz, big = meta["form_ev_a"], meta["form_ev_b"]
        self.assertEqual((mz["n30"], mz["days_since"], mz["prev_gap"]), (1, 1, 40))
        self.assertLess(mz["resid"], -1.5)                 # well below what the Elo expected over 90 days
        self.assertLess(mz["adj"], 0.0)                    # opponent-adjusted trajectory negative
        self.assertGreater(big["n30"], 1)
        self.assertIn("thin_a", BV.form_guard(meta))


if __name__ == "__main__":
    unittest.main()
