import copy
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402,F401

import sim  # noqa: E402
import sim_record  # noqa: E402


POOL = ["Ancient", "Anubis", "Cache", "Dust2", "Inferno", "Mirage", "Nuke"]
STAMP = "2026-11-09T00:00:00Z"


def engine_input(team_a="Alpha", team_b="Bravo", count=10):
    rates_a = [0.72, 0.62, 0.58, 0.66, 0.54, 0.70, 0.60]
    rates_b = [0.44, 0.50, 0.40, 0.48, 0.46, 0.42, 0.52]
    return {
        "team_a": team_a,
        "team_b": team_b,
        "rating_a": 1.04,
        "rating_b": 1.00,
        "map_pool": list(POOL),
        "maps_raw_a": {name: [rate, count] for name, rate in zip(POOL, rates_a)},
        "maps_raw_b": {name: [rate, count] for name, rate in zip(POOL, rates_b)},
        "roster_a": {},
        "roster_b": {},
    }


class TestClosedForm(unittest.TestCase):
    def test_fixed_p_agrees_with_closed_form_within_one_point(self):
        for probability, seed in ((0.4, 4004), (0.5, 5005), (0.6, 6006)):
            check = sim.fixed_p_check(probability, seed)
            self.assertTrue(check["passed"], check)
            self.assertLessEqual(check["absolute_error_pp"], 1.0)

    def test_variable_map_formula(self):
        self.assertAlmostEqual(sim.exact_bo3(0.7, 0.4, 0.6),
                               0.7 * 0.4 + (0.7 * 0.6 + 0.3 * 0.4) * 0.6)


class TestEstimatorAndVeto(unittest.TestCase):
    def test_thin_map_shrinks_more_toward_prior(self):
        thin = engine_input(count=2)
        thick = engine_input(count=20)
        # Keep each team's pooled rate at exactly .5 while target-map evidence
        # remains extreme; only sample weight changes.
        for payload in (thin, thick):
            payload["rating_a"] = payload["rating_b"] = 1.0
            payload["maps_raw_a"] = {name: [0.5, payload["maps_raw_a"][name][1]] for name in POOL}
            payload["maps_raw_b"] = {name: [0.5, payload["maps_raw_b"][name][1]] for name in POOL}
            payload["maps_raw_a"]["Ancient"][0] = 0.9
            payload["maps_raw_a"]["Anubis"][0] = 0.1
        p_thin = sim.estimate_map_probabilities(thin)["maps"]["Ancient"]["posterior_team_rate"]["team_a"]
        p_thick = sim.estimate_map_probabilities(thick)["maps"]["Ancient"]["posterior_team_rate"]["team_a"]
        self.assertLess(abs(p_thin - 0.5), abs(p_thick - 0.5))

    def test_veto_directional_diagnostic(self):
        probabilities = [0.20, 0.31, 0.40, 0.51, 0.60, 0.72, 0.85]
        estimates = {
            "pool": list(POOL),
            "maps": {name: {"probability_a": p} for name, p in zip(POOL, probabilities)},
        }
        veto = sim.simulate_veto(estimates)
        selected = [estimates["maps"][name]["probability_a"] for name in veto["maps"]]
        priced = sim.exact_bo3(*selected)
        self.assertLess(priced, 0.65)
        self.assertGreaterEqual(priced, 0.50)
        self.assertLessEqual(priced, 0.53)

    def test_roster_multiplier_is_applied_once_to_map_odds(self):
        base = engine_input()
        full = sim.estimate_map_probabilities(base)["maps"]["Ancient"]["probability_a"]
        base["roster_a"] = {"standin": True}
        standin = sim.estimate_map_probabilities(base)["maps"]["Ancient"]["probability_a"]
        self.assertLess(standin, full)
        self.assertAlmostEqual(
            (standin / (1 - standin)) / (full / (1 - full)),
            sim.CONFIG["standin_penalty"],
        )


class TestSimulationContract(unittest.TestCase):
    def test_shadow_gate_uses_shrinkage_but_keeps_total_map_floor(self):
        self.assertEqual(sim.CONFIG["min_covered_maps"], 5)
        self.assertEqual(sim.CONFIG["min_maps_per_selected_map"], 3)
        self.assertEqual(sim.REVISED_GATE_CONFIG["min_total_maps"], 20)
        self.assertEqual(sim.REVISED_GATE_CONFIG["min_covered_maps"], 0)
        self.assertEqual(sim.REVISED_GATE_CONFIG["min_maps_per_selected_map"], 0)

        sparse = engine_input(count=0)
        for side in ("maps_raw_a", "maps_raw_b"):
            sparse[side]["Ancient"] = [0.5, 20]
        estimates = sim.estimate_map_probabilities(sparse, sim.REVISED_GATE_CONFIG)
        veto = sim.simulate_veto(estimates, sim.REVISED_GATE_CONFIG["veto_sequence"])
        self.assertTrue(sim.sufficiency_reasons(sparse, estimates, veto, sim.CONFIG))
        self.assertEqual(
            sim.sufficiency_reasons(sparse, estimates, veto, sim.REVISED_GATE_CONFIG),
            [],
        )

        sparse["maps_raw_b"]["Ancient"] = [0.5, 19]
        estimates = sim.estimate_map_probabilities(sparse, sim.REVISED_GATE_CONFIG)
        veto = sim.simulate_veto(estimates, sim.REVISED_GATE_CONFIG["veto_sequence"])
        self.assertIn(
            "team_b_total_maps_below_20",
            sim.sufficiency_reasons(sparse, estimates, veto, sim.REVISED_GATE_CONFIG),
        )

    def test_determinism_contract_edge_and_no_pick(self):
        first = sim.simulate_match("match-1", engine_input(), 12345, 0.50, STAMP)
        second = sim.simulate_match("match-1", engine_input(), 12345, 0.50, STAMP)
        self.assertEqual(first, second)
        self.assertFalse(first["insufficient_data"])
        self.assertTrue(first["cross_check"]["passed"])
        self.assertEqual(first["sims_run"], 10_000)
        self.assertEqual(first["series_win"]["team_a"]["wins"]
                         + first["series_win"]["team_b"]["wins"], 10_000)
        self.assertNotIn("pick", first)
        self.assertGreater(first["market"]["edge_pp_a"], 4.5)
        self.assertAlmostEqual(first["market"]["edge_pp_a"],
                               (first["series_win"]["team_a"]["probability"] - 0.50) * 100)
        self.assertAlmostEqual(first["market"]["edge_pp_b"], -first["market"]["edge_pp_a"])
        self.assertTrue(first["market"]["plus_ev_team_a"])
        self.assertFalse(first["market"]["plus_ev_team_b"])
        self.assertTrue(sim.validate_result(first))

    def test_insufficient_data_has_no_modeled_numbers(self):
        output = sim.simulate_match("thin", engine_input(count=1), 7,
                                    de_vigged_price_a=0.5, generated_at=STAMP)
        self.assertTrue(output["insufficient_data"])
        self.assertIsNone(output["result"])
        for forbidden in ("series_win", "scoreline_distribution", "map_order",
                          "market", "exact_series_probability_a"):
            self.assertNotIn(forbidden, output)

    def test_private_roster_is_silent(self):
        output = sim.simulate_match("private", engine_input(team_b="PRIVATE"), 8,
                                    generated_at=STAMP)
        self.assertTrue(output["insufficient_data"])
        self.assertIn("private_roster_team_b", output["reasons"])
        self.assertIsNone(output["result"])


class TestWriterPurity(unittest.TestCase):
    def test_changed_state_identical_odds_is_a_defect(self):
        result = sim.simulate_match("match-1", engine_input(), 12345, 0.50, STAMP)
        previous = {
            "engine_input_hash": "old-state",
            "seed": str(result["seed"]),
            "pricing_hash": sim_record.pricing_hash(result),
        }
        self.assertIn("identical", sim_record.state_purity_problem(previous, result, "new-state"))

    def test_same_state_same_seed_is_clean(self):
        result = sim.simulate_match("match-1", engine_input(), 12345, 0.50, STAMP)
        previous = {
            "engine_input_hash": "same-state",
            "seed": str(result["seed"]),
            "pricing_hash": sim_record.pricing_hash(result),
        }
        self.assertIsNone(sim_record.state_purity_problem(previous, result, "same-state"))

    def test_pricing_hash_ignores_market_metadata(self):
        first = sim.simulate_match("match-1", engine_input(), 12345, 0.50, STAMP)
        second = copy.deepcopy(first)
        second["market"]["de_vigged_probability_a"] = 0.60
        second["market"]["edge_pp_a"] = -1.0
        self.assertEqual(sim_record.pricing_hash(first), sim_record.pricing_hash(second))


if __name__ == "__main__":
    unittest.main()
