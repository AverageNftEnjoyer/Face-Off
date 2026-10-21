"""Unit tests for predictor.py (stdlib unittest).

Run from the repo root:  python -m unittest discover -s tests -v
"""
import copy
import math
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402,F401  (puts every code folder on sys.path)

import predictor  # noqa: E402
from predictor import CONFIG, display_percent, predict_match, series_probs, total_logodds  # noqa: E402

# Mechanism tests pin the reasoned reference weights: they check HOW the
# machinery behaves (veto scaling, shrinkage, warnings, tiers), which needs
# every factor switched on. The shipped weights are fitted (fit_weights.py)
# and can legitimately set a factor to 0, which would make these checks vacuous.
REFERENCE_WEIGHTS = {"w_base": 0.8, "w_form30": 0.7, "w_form5": 0.25, "w_h2h": 0.3,
                     "w_veto": 0.75, "temperature": 0.909,
                     "rel_high_width_pp": 34.4, "rel_med_width_pp": 37.5}


class ReferenceWeights:
    def setUp(self):
        self._saved = copy.deepcopy(CONFIG)
        CONFIG.update(REFERENCE_WEIGHTS)

    def tearDown(self):
        CONFIG.clear()
        CONFIG.update(self._saved)

POOL = CONFIG["map_pool"]


def base_match(**kw):
    """A complete, plausible match with SYMMETRIC (no) map data."""
    m = {
        "team_a": "Alpha", "team_b": "Bravo",
        "rating_a": 1.04, "rating_b": 1.00,
        "form30_a": 0.60, "form30_b": 0.50, "n30_a": 14, "n30_b": 12,
        "form5_a": 0.60, "form5_b": 0.40,
        "h2h": {"a_wins": 3, "b_wins": 2, "meetings": 5},
        "stakes_a": "elimination", "stakes_b": "qualification",
        "roster_a": {}, "roster_b": {"standin": True},
        "volatility_a": 0.3, "volatility_b": 0.4,
    }
    m.update(kw)
    return m


def swap(m):
    """Mirror a match: B becomes A."""
    pairs = [("team_a", "team_b"), ("rating_a", "rating_b"), ("form30_a", "form30_b"),
             ("n30_a", "n30_b"), ("form5_a", "form5_b"), ("maps_a", "maps_b"),
             ("permaban_a", "permaban_b"), ("roster_a", "roster_b"),
             ("stakes_a", "stakes_b"), ("volatility_a", "volatility_b"),
             ("opp_rating30_a", "opp_rating30_b")]
    out = copy.deepcopy(m)
    for a, b in pairs:
        va, vb = m.get(a), m.get(b)
        out.pop(a, None)
        out.pop(b, None)
        if vb is not None:
            out[a] = vb
        if va is not None:
            out[b] = va
    if "h2h" in m:
        h = m["h2h"]
        out["h2h"] = {"a_wins": h.get("b_wins", 0), "b_wins": h.get("a_wins", 0)}
    out.pop("market_price_a", None)
    return out


def series_a(r):
    s = r["series_probs_exact"]
    return s["p_2_0"] + s["p_2_1"]


def factor(r, name):
    return next(f for f in r["factor_breakdown"] if f["factor"] == name)


def all_agree_match():
    """Spirit-vs-1WIN-strength gap where every factor with data points to A.
    Maps: A uniformly 5pp better everywhere -> pool-relative veto signal is 0
    (a single spike map would be banned by B, leaving A slightly BELOW its own
    pool average on the rest, which is a legitimate negative veto signal)."""
    maps_a = {mp: [0.55, 10] for mp in POOL}
    maps_b = {mp: [0.50, 10] for mp in POOL}
    return {
        "team_a": "Spirit", "team_b": "1WIN",
        "rating_a": 1.11, "rating_b": 1.00,
        "form30_a": 0.80, "form30_b": 0.50, "n30_a": 13, "n30_b": 12,
        "form5_a": 0.90, "form5_b": 0.40,
        "h2h": {"a_wins": 3, "b_wins": 0, "meetings": 3},
        "maps_a": maps_a, "maps_b": maps_b,
        "stakes_a": "elimination", "stakes_b": "none",
        "roster_a": {}, "roster_b": {"standin": True},
        "volatility_a": 0.3, "volatility_b": 0.3,
    }


class TestCoherence(unittest.TestCase):
    def test_probabilities_sum_to_one(self):
        for r in predictor.day4_backtest() + [predict_match(base_match())]:
            self.assertAlmostEqual(r["p_a"] + r["p_b"], 1.0, places=6)

    def test_series_probs_sum_and_match_p_a(self):
        for r in predictor.day4_backtest() + [predict_match(base_match()), predict_match(all_agree_match())]:
            s = r["series_probs_exact"]
            self.assertAlmostEqual(sum(s.values()), 1.0, places=9)
            # H1: series P(A) implied by the scoreline probs equals the final p_a
            self.assertAlmostEqual(series_a(r), r["p_a_exact"], places=6)
            # scoreline is the argmax of the four
            a, b = r["match"].split(" vs ")
            labels = {"p_2_0": f"{a} 2-0", "p_2_1": f"{a} 2-1",
                      "p_1_2": f"{b} 2-1", "p_0_2": f"{b} 2-0"}
            self.assertEqual(r["scoreline"], labels[max(s, key=s.get)])


class TestSymmetryMonotonicity(unittest.TestCase):
    def test_swap_symmetry_strict(self):
        m = base_match()
        r1, r2 = predict_match(m), predict_match(swap(m))
        self.assertAlmostEqual(r1["p_a_exact"], 1.0 - r2["p_a_exact"], places=9)

    def test_swap_symmetry_with_symmetric_maps(self):
        # mirrored map data: A's rates for B and vice versa
        maps_a = {"Dust2": [0.6, 10], "Mirage": [0.4, 10], "Nuke": [0.5, 10]}
        maps_b = {"Dust2": [0.4, 10], "Mirage": [0.6, 10], "Nuke": [0.5, 10]}
        m = base_match(maps_a=maps_a, maps_b=maps_b)
        r1, r2 = predict_match(m), predict_match(swap(m))
        self.assertAlmostEqual(r1["p_a_exact"], 1.0 - r2["p_a_exact"], delta=0.02)


    def test_monotone_in_rating_gap(self):
        prev = -1
        for ra in [0.90 + 0.01 * i for i in range(31)]:
            p = predict_match(base_match(rating_a=ra))["p_a_exact"]
            self.assertGreaterEqual(p, prev - 1e-12, f"non-monotone at rating_a={ra}")
            prev = p

    def test_monotone_in_form(self):
        for key in ("form30_a", "form5_a"):
            prev = -1
            for i in range(21):
                p = predict_match(base_match(**{key: i / 20}))["p_a_exact"]
                self.assertGreaterEqual(p, prev - 1e-12, f"{key} non-monotone at {i / 20}")
                prev = p


class TestEdgeCases(unittest.TestCase):
    def test_empty_input(self):
        r = predict_match({})
        self.assertEqual(r["p_a"], 0.5)
        self.assertAlmostEqual(r["p_a_exact"], 0.5, places=12)
        self.assertNotIn("FACTOR SPLIT", " ".join(r["warnings"]))

    def test_extreme_inputs_finite(self):
        m = {
            "rating_a": 5.0, "rating_b": -3.0, "form30_a": 7, "form30_b": -2,
            "n30_a": 1e9, "n30_b": -5, "form5_a": 1.0, "form5_b": 0.0,
            "h2h": {"a_wins": 1e6, "b_wins": 0, "meetings": 3},
            "maps_a": {mp: [1.0, 1e6] for mp in POOL}, "maps_b": {mp: [0.0, 1e6] for mp in POOL},
            "volatility_a": 9, "volatility_b": -1, "stakes_a": "title", "stakes_b": "none",
            "roster_b": {"standin": True, "missing_igl": True},
        }
        for mm in (m, swap(m), {"rating_a": float("inf"), "volatility_a": float("nan")}):
            r = predict_match(mm)
            for v in [r["p_a_exact"], *r["confidence_interval"], r["total_logodds"]]:
                self.assertTrue(math.isfinite(v))
            self.assertGreater(r["p_a_exact"], 0.0)
            self.assertLess(r["p_a_exact"], 1.0)


    def test_signal_caps_bound_each_factor(self):
        m = {"rating_a": 2.0, "rating_b": 0.5, "form30_a": 1.0, "form30_b": 0.0,
             "n30_a": 1000, "n30_b": 1000, "rating_b2": 0}
        r = predict_match(m)
        cap = CONFIG["signal_cap"]
        self.assertLessEqual(abs(factor(r, "base_strength")["delta_logodds"]), cap * CONFIG["w_base"] + 1e-9)
        self.assertLessEqual(abs(factor(r, "form_30d")["delta_logodds"]), cap * CONFIG["w_form30"] + 5e-4)


class TestUncertainty(ReferenceWeights, unittest.TestCase):

    def test_band_contains_p_and_is_asymmetric(self):
        for r in predictor.day4_backtest() + [predict_match(all_agree_match())]:
            lo, hi = r["confidence_interval"]
            self.assertLessEqual(lo, r["p_a"])
            self.assertGreaterEqual(hi, r["p_a"])
            self.assertIn("uncertainty band", r["band_kind"])
        r = predict_match(all_agree_match())
        lo, hi = r["confidence_interval"]
        p = r["p_a_exact"]
        self.assertGreater(p - lo, hi - p)  # more room below than above near 1


class TestVetoPool(unittest.TestCase):

    def test_display_percent_largest_remainder(self):
        # Naive round-half-up of 41.6/29.5/16.3/12.6 is 42/30/16/13 = 101.
        whole = display_percent([0.416, 0.295, 0.163, 0.126], places=0)
        self.assertEqual(whole, [42.0, 29.0, 16.0, 13.0])
        self.assertEqual(sum(whole), 100.0)
        # 1/3 + 1/3 + 1/3 printed to 2 decimals is 33.33 three times = 99.99.
        thirds = display_percent([1 / 3, 1 / 3, 1 / 3])
        self.assertEqual(thirds, [33.34, 33.33, 33.33])
        self.assertEqual(sum(thirds), 100.0)
        pair = display_percent([0.504, 0.496])
        self.assertEqual(pair, [50.40, 49.60])
        self.assertEqual(sum(pair), 100.0)


def _rand_match(rng):
    """Seeded random but plausible match, incl. opp keys and fractional n."""
    pool = list(POOL)
    ns = [0.2, 0.5, 0.77, 1, 3, 8, 15, 40]
    m = {
        "rating_a": rng.uniform(0.85, 1.20), "rating_b": rng.uniform(0.85, 1.20),
        "form30_a": rng.random(), "form30_b": rng.random(),
        "n30_a": rng.choice(ns + [rng.uniform(0, 30)]),
        "n30_b": rng.choice(ns + [rng.uniform(0, 30)]),
        "form5_a": rng.random(), "form5_b": rng.random(),
        "h2h": {"a_wins": rng.randint(0, 8), "b_wins": rng.randint(0, 8)},
        "volatility_a": rng.random(), "volatility_b": rng.random(),
        "maps_a": {mp: [rng.random(), rng.randint(0, 25)] for mp in pool if rng.random() < 0.85},
        "maps_b": {mp: [rng.random(), rng.randint(0, 25)] for mp in pool if rng.random() < 0.85},
        "stakes_a": rng.choice(["none", "qualification", "elimination", "title"]),
        "stakes_b": rng.choice(["none", "qualification", "elimination", "title"]),
        "roster_a": {"standin": rng.random() < 0.2, "missing_igl": rng.random() < 0.1},
        "roster_b": {"standin": rng.random() < 0.2, "missing_igl": rng.random() < 0.1},
    }
    if rng.random() < 0.7:
        m["opp_rating30_a"] = rng.uniform(0.85, 1.15)
        m["opp_rating30_b"] = rng.uniform(0.85, 1.15)
    if rng.random() < 0.3:
        m["permaban_a"] = rng.choice(pool)
    return m


class TestBO5(unittest.TestCase):
    """BO5 output: new fields only; the BO3 fields keep their meaning."""

    def test_bo5_sums_and_series_probability(self):
        for kw in ({}, {"rating_a": 1.08}, {"rating_b": 1.12}):
            r = predict_match(base_match(**kw))
            ex = [r["series_probs_bo5_exact"][k] for k in predictor.BO5_KEYS]
            self.assertAlmostEqual(sum(ex), 1.0, places=12)
            # BO5 scorelines add up to the BO5 win chance
            self.assertAlmostEqual(sum(ex[:3]), r["p_a_bo5_exact"], places=9)
            shown = [r["series_probs_bo5"][k] for k in predictor.BO5_KEYS]
            self.assertEqual(round(sum(shown) * 100, 6), 100.0)
            self.assertEqual(shown, [v / 100 for v in display_percent(ex)])


def _steps(log):
    """'A bans X (permaban)' -> ('A', 'bans', 'X'); 'decider: X' -> (None, 'decider', 'X')."""
    out = []
    for s in log:
        if s.startswith("decider: "):
            out.append((None, "decider", s[9:]))
        else:
            side, verb, mp = s.split(" ", 2)
            out.append((side, verb, mp.replace(" (permaban)", "")))
    return out


GP_MAPS_A = {"Dust2": [0.70, 20], "Mirage": [0.35, 20], "Inferno": [0.55, 15], "Nuke": [0.60, 12],
             "Ancient": [0.45, 18], "Anubis": [0.50, 10], "Cache": [0.40, 9]}
GP_MAPS_B = {"Dust2": [0.40, 15], "Mirage": [0.72, 22], "Inferno": [0.50, 10], "Nuke": [0.45, 14],
             "Ancient": [0.60, 16], "Anubis": [0.55, 11], "Cache": [0.50, 8]}


class TestVetoFormats(unittest.TestCase):
    """BO1 / BO3 / BO5 vetoes. BO3 output must be exactly what it was."""

    # BO3 vetoes and map chances before the format generalisation (2026-10-07)
    BO3_PINNED = {
        "Alpha vs Bravo": (['A bans Dust2', 'B bans Mirage', 'A picks Inferno', 'B picks Nuke',
                            'A bans Ancient', 'B bans Anubis', 'decider: Cache'],
                           [0.6159227007, 0.6159227007, 0.6159227007]),
        "G2 vs PARIVISION": (['A bans Ancient', 'B bans Inferno (permaban)', 'A picks Mirage', 'B picks Dust2',
                              'A bans Cache', 'B bans Anubis', 'decider: Nuke'],
                             [0.5857183963, 0.4669758861, 0.5801946722]),
        "Spirit vs 1WIN": (['A bans Inferno (permaban)', 'B bans Anubis', 'A picks Nuke', 'B picks Dust2',
                            'A bans Cache', 'B bans Ancient', 'decider: Mirage'],
                           [0.746669971, 0.6653128506, 0.7249867221]),
        "FURIA vs Aurora": (['A bans Anubis (permaban)', 'B bans Nuke', 'A picks Inferno', 'B picks Ancient',
                             'A bans Dust2', 'B bans Cache', 'decider: Mirage'],
                            [0.6139269432, 0.5687414646, 0.5911389186]),
        "Legacy vs M80": (['A bans Mirage', 'B bans Dust2', 'A picks Inferno', 'B picks Nuke',
                           'A bans Anubis', 'B bans Ancient', 'decider: Cache'],
                          [0.5424434821, 0.5196995793, 0.541436567]),
    }


    def test_bo1_six_bans_and_decider(self):
        for kw in ({}, {"maps_a": GP_MAPS_A, "maps_b": GP_MAPS_B}, {"permaban_a": "Nuke"}):
            r = predict_match(base_match(**kw))
            v = r["veto_bo1"]
            st = _steps(v["veto_log"])
            self.assertEqual([(s[0], s[1]) for s in st],
                             [("A", "bans"), ("B", "bans")] * 3 + [(None, "decider")])
            self.assertEqual(len(v["maps"]), 1)
            self.assertEqual(v["maps"][0], st[-1][2])
            self.assertEqual(sorted(s[2] for s in st), sorted(POOL))     # every map once
            self.assertEqual(v["map_probs_exact"], [r["p_a_bo1_exact"]])  # series = map
        r = predict_match(base_match(permaban_a="Nuke"))
        self.assertEqual(r["veto_bo1"]["veto_log"][0], "A bans Nuke (permaban)")

    def test_bo5_two_bans_four_picks_and_decider(self):
        for kw in ({}, {"maps_a": GP_MAPS_A, "maps_b": GP_MAPS_B}, {"permaban_b": "Dust2"}):
            r = predict_match(base_match(**kw))
            v = r["veto_bo5"]
            st = _steps(v["veto_log"])
            self.assertEqual([(s[0], s[1]) for s in st],
                             [("A", "bans"), ("B", "bans"), ("A", "picks"), ("B", "picks"),
                              ("A", "picks"), ("B", "picks"), (None, "decider")])
            self.assertEqual(v["maps"], [s[2] for s in st[2:]])          # pick order, decider last
            self.assertEqual(len(set(v["maps"])), 5)
            self.assertEqual(len(v["map_probs_exact"]), 5)


    def test_existing_schema_unchanged(self):
        r = predict_match(base_match())
        for k in ("match", "p_a", "p_b", "pick", "scoreline", "scoreline_prob", "confidence_interval",
                  "band_kind", "interval_width_pp", "reliability", "logit_sd", "raw_logodds",
                  "total_logodds", "uncertainty_shrink", "temperature", "conflict", "factor_breakdown",
                  "veto_log", "veto_maps", "map_probs", "map_probs_exact", "veto_only_series_p_a",
                  "veto_only_map_probs", "map_logit_shift", "series_probs", "series_probs_exact",
                  "series_probs_bo5", "series_probs_bo5_exact", "map_prob_bo5_exact", "p_a_exact",
                  "market_edge_pp", "market_edge_note", "warnings", "volatility"):
            self.assertIn(k, r)
        self.assertEqual(len(r["veto_maps"]), 3)
        self.assertEqual(len(r["map_probs_exact"]), 3)
        self.assertEqual(sorted(r["series_probs_bo5_exact"]), sorted(predictor.BO5_KEYS))
        self.assertEqual(sorted(r["veto_bo1"]), ["map_probs_exact", "maps", "veto_log"])
        self.assertEqual(sorted(r["veto_bo5"]), ["map_logit_shift", "map_probs", "map_probs_exact",
                                                 "maps", "veto_log"])


class TestFuzz(unittest.TestCase):
    JUNK = [None, "", "abc", "0.6", "nan", "inf", [], [0.6], {}, {"x": 1}, True, False,
            float("nan"), float("inf"), float("-inf"), 1e308, -1e308, -5, 0, 0.5, 7, 1e6, 3.2]

    def test_fuzz(self):
        import random
        rng = random.Random(20261006)
        keys = ["rating_a", "rating_b", "form30_a", "form30_b", "n30_a", "n30_b",
                "opp_rating30_a", "opp_rating30_b", "form5_a", "form5_b", "volatility_a",
                "volatility_b", "market_price_a", "stakes_a", "stakes_b", "permaban_a",
                "permaban_b", "team_a", "team_b"]
        J = self.JUNK
        for i in range(300):
            m = _rand_match(rng) if rng.random() < 0.5 else {}
            for k in keys:
                if rng.random() < 0.35:
                    m[k] = rng.choice(J)
            if rng.random() < 0.3:
                m["h2h"] = rng.choice([rng.choice(J), {"a_wins": rng.choice(J), "b_wins": rng.choice(J),
                                                       "meetings": rng.choice(J)}])
            for side in ("maps_a", "maps_b"):
                if rng.random() < 0.3:
                    m[side] = rng.choice([rng.choice(J),
                                          {mp: rng.choice([[rng.choice(J), rng.choice(J)], rng.choice(J)])
                                           for mp in POOL}])
            for side in ("roster_a", "roster_b"):
                if rng.random() < 0.2:
                    m[side] = rng.choice([rng.choice(J), {"standin": rng.choice(J),
                                                          "missing_igl": rng.choice(J)}])
            if rng.random() < 0.1:
                m["map_pool"] = rng.choice([7, "abc", None, [], {}, list(POOL), POOL[:4],
                                            [1, 2, 3, "Dust2"] + list(POOL), ["Dust2", 5]])
            try:
                r = predict_match(m)
            except ValueError:
                # only allowed failure: an explicit pool list with < 3 valid maps
                pool = m.get("map_pool")
                self.assertTrue(isinstance(pool, (list, tuple)) and
                                len({x for x in pool if isinstance(x, str)}) < 3, m)
                continue
            p = r["p_a_exact"]
            self.assertTrue(math.isfinite(p) and 0.0 < p < 1.0, (i, m, p))
            s = r["series_probs_exact"]
            self.assertTrue(all(math.isfinite(v) for v in s.values()), (i, m))
            self.assertAlmostEqual(sum(s.values()), 1.0, places=9)
            self.assertTrue(all(math.isfinite(v) for v in r["confidence_interval"]))
            if r["market_edge_pp"] is not None:
                self.assertTrue(math.isfinite(r["market_edge_pp"]))
            predictor.format_result(r)


if __name__ == "__main__":
    unittest.main()
