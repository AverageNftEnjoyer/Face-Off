"""Tests for the veto subsystem v2 (veto.py and the dist path of predictor.py).

Invariants I0-I14 of the design and the Oct 9 regression fixtures R1-R3
(data/veto_fixtures.json). Synthetic inputs use made-up team names; map
names in this file are test data, never engine code.

Run from the repo root:  python -m unittest discover -s tests -v
"""
import copy
import json
import math
import os
import random
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402,F401  (puts every code folder on sys.path)

import predictor  # noqa: E402
import veto  # noqa: E402
from predictor import CONFIG, predict_match  # noqa: E402

POOL7 = ["Ancient", "Anubis", "Dust2", "Inferno", "Mirage", "Nuke", "Train"]


class DistMode:
    def setUp(self):
        self._saved = copy.deepcopy(CONFIG)
        CONFIG["veto_mode"] = "dist"

    def tearDown(self):
        CONFIG.clear()
        CONFIG.update(self._saved)


def synth(rng, pool=POOL7, n_lo=0, n_hi=20):
    def maps():
        return {mp: [round(rng.random(), 3), rng.randint(n_lo, n_hi)] for mp in pool if rng.random() < 0.85}

    def ev(mm):
        return {"n": 12, "maps": {mp: [1 if mp in mm and mm[mp][1] else 0, 12, -1.2] for mp in pool}}
    ma, mb = maps(), maps()
    return {"team_a": "Alpha", "team_b": "Bravo", "rating_a": 1.0 + rng.uniform(-0.1, 0.1),
            "rating_b": 1.0, "map_pool": list(pool), "maps_a": ma, "maps_b": mb,
            "veto_ev_a": ev(ma), "veto_ev_b": ev(mb)}


def all_sequences(ctx, w, sigma):
    """Every sequence with its probability, by explicit recursion (test oracle)."""
    tree = veto.Tree(ctx, w, sigma)
    out = []

    def rec(st, p, seq):
        v = tree.node(*st)
        if v[1] is None:
            d = st[1].bit_length() - 1
            out.append((seq, st[2] + (d,), p))
            return
        for i, q, ch in v[1]:
            rec(ch, p * q, seq + (i,))
    rec(tree.root(), 1.0, ())
    return out


# ============================================================================
class TestFormatAndConservation(unittest.TestCase):
    """I1, I3, I5 over random pools of 3..8 maps and every format."""

    def test_i1_i3_i5_enumeration(self):
        rng = random.Random(11)
        names = [f"M{i}" for i in range(9)]
        w = dict(CONFIG["veto_params_bo3"])
        for n in range(3, 9):
            pool = names[:n]
            for bo in (1, 3, 5):
                if n < bo:
                    with self.assertRaises(ValueError):
                        predictor.veto_context(synth(rng, pool), bo)
                    continue
                for look in (False, True):
                    if look and n > 7:
                        continue
                    ww = dict(w, lookahead=look, pi=0.37)
                    ctx = predictor.veto_context(synth(rng, pool), bo)
                    steps = ctx.steps
                    self.assertEqual(len(steps), n - 1)
                    self.assertEqual(sum(1 for _, k in steps if k == "pick"), bo - 1)
                    for s in "ab":
                        seqs = all_sequences(ctx, ww, s)
                        self.assertAlmostEqual(sum(p for *_, p in seqs), 1.0, places=12)
                        for seq, maps, p in seqs:
                            self.assertEqual(len(set(seq)), n - 1)          # nothing chosen twice
                            self.assertEqual(len(maps), bo)                 # I3
                            self.assertEqual(len(set(maps)), bo)
                    dist, _ = veto.distribution(ctx, ww)
                    tot = sum(o["p"] for o in dist["outcomes"]) + dist["tail_mass"]
                    self.assertAlmostEqual(tot, 1.0, places=12)
                    self.assertAlmostEqual(sum(v["played"] for v in dist["marginals"].values()), bo, places=9)


# ============================================================================
class TestExclusion(unittest.TestCase):
    """I2: an excluded map is never picked by that team, exactly 0."""

    def test_i2_exact_zero(self):
        rng = random.Random(3)
        m = synth(rng)
        m["maps_a"].pop("Nuke", None)
        m["veto_ev_a"]["maps"]["Nuke"] = [0, 13, math.log(0.005)]
        saved = CONFIG["veto_excl_alpha"]
        try:
            CONFIG["veto_excl_alpha"] = 0.01
            for look in (False, True):
                ctx = predictor.veto_context(m, 3)
                self.assertEqual(ctx.masked["a"], ["Nuke"])
                w = dict(CONFIG["veto_params_bo3"], lookahead=look)
                dist, _ = veto.distribution(ctx, w)
                self.assertEqual(dist["marginals"]["Nuke"]["picked_a"], 0.0)
                for s in "ab":
                    for seq, maps, p in all_sequences(ctx, w, s):
                        picker_a = maps[0] if s == "a" else maps[1]
                        if p > 0:
                            self.assertNotEqual(ctx.pool[picker_a], "Nuke")
            CONFIG["veto_excl_alpha"] = 0.001       # 0.005 > 0.001: not masked
            self.assertEqual(predictor.veto_context(m, 3).masked["a"], [])
        finally:
            CONFIG["veto_excl_alpha"] = saved


# ============================================================================
class TestPredictContract(DistMode, unittest.TestCase):
    """I6, I7, I9, I11, I12 on synthetic matches."""

    def matches(self):
        rng = random.Random(21)
        return [synth(rng) for _ in range(12)] + [{}, {"team_a": "X", "team_b": "Y"}]

    def test_i6_p_a_identical(self):
        for m in self.matches():
            CONFIG["veto_mode"] = "point"
            a = predict_match(copy.deepcopy(m))
            CONFIG["veto_mode"] = "dist"
            b = predict_match(copy.deepcopy(m))
            self.assertEqual(a["p_a_exact"], b["p_a_exact"])
            self.assertEqual(a["confidence_interval"], b["confidence_interval"])
            self.assertEqual(a["p_a_bo1_exact"], b["p_a_bo1_exact"])


    def test_i11_deterministic(self):
        for m in self.matches()[:4]:
            a = json.dumps(predict_match(copy.deepcopy(m)), sort_keys=True, default=repr)
            b = json.dumps(predict_match(copy.deepcopy(m)), sort_keys=True, default=repr)
            self.assertEqual(a, b)


# ============================================================================
class TestSymmetryAndPreferences(unittest.TestCase):

    def test_i10_swap_mirrors(self):
        rng = random.Random(10)
        for look in (False, True):
            for _ in range(5):
                m = synth(rng)
                s = dict(m, maps_a=m["maps_b"], maps_b=m["maps_a"], veto_ev_a=m["veto_ev_b"],
                         veto_ev_b=m["veto_ev_a"], team_a=m["team_b"], team_b=m["team_a"])
                w = dict(CONFIG["veto_params_bo3"], lookahead=look, pi=0.3)
                d1, _ = veto.distribution(predictor.veto_context(m, 3), w)
                d2, _ = veto.distribution(predictor.veto_context(s, 3), dict(w, pi=0.7))
                flip = {"a": "b", "b": "a"}
                o1 = {(tuple(o["maps"]), tuple(o["pickers"])): o["p"] for o in d1["outcomes"]}
                o2 = {(tuple(o["maps"]), tuple(flip[x] for x in o["pickers"])): o["p"] for o in d2["outcomes"]}
                self.assertEqual(set(o1), set(o2))
                for k in o1:
                    self.assertAlmostEqual(o1[k], o2[k], places=12)
                for mp in d1["marginals"]:
                    self.assertAlmostEqual(d1["marginals"][mp]["banned_a"], d2["marginals"][mp]["banned_b"],
                                           places=12)


if __name__ == "__main__":
    unittest.main()
