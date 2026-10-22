"""The champion / challenger pipeline (Stage 3, ADR-L6,
docs/architecture/adr-l6-champion-challenger.md), the directive's five tests:

  1 shadow isolation       a fixture refresh with an active challenger writes
                           shadow entries that reach no publish artifact, never
                           supersede or get superseded by champion entries, are
                           not in the calibration refit's fit set nor in the
                           headline metrics, and do appear in the comparison section
  2 paired-set integrity   the paired set is exactly the matches both models have
                           a reduced scored entry for: superseded and post-start
                           entries dropped by the reduction, no credit for matches
                           never shadowed, backfill origins never in
  3 decision rules         PROMOTE (the champion pointer flips, the record is
                           complete), REJECT (the variant retires, its config is
                           refused re-admission), the null variant through the real
                           shadow runner (difference exactly 0, no promotion), and
                           the eligibility gates suppressing any decision
  4 demotion and rollback  the role swap, AUTO-DEMOTE back to the displaced config
                           with the demoted one retired, the pointer's one-change
                           rollback, and the flag off: no shadows, no evaluation,
                           champion calls byte-identical
  5 verifier round trip    a shadow entry still verifies after later variants are
                           admitted, promoted and retired; a tampered shadow
                           probability fails the recompute check by name

Fixtures: the ledger tests' frozen engine input and synthetic paired corpora;
nothing is pinned from live data.
"""
import copy
import json
import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402,F401
import champion as CH  # noqa: E402
import ledger_cc as CCX  # noqa: E402
import ledger_contract as LC  # noqa: E402
import ledger_metrics as LM  # noqa: E402
import ledger_record as LR  # noqa: E402
import ledger_refit as RF  # noqa: E402
import ledger_store as LS  # noqa: E402
import ledger_verify as LV  # noqa: E402
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))   # the ledger tests' fixtures
import test_prediction_ledger as TPL  # noqa: E402

NOW = TPL.T0 + timedelta(minutes=10)
ISO = "%Y-%m-%dT%H:%M:%SZ"


def ts(d):
    return d.strftime(ISO)


class Case(TPL.LedgerCase):
    def setUp(self):
        super().setUp()
        self.reg_path = os.path.join(self.tmp.name, "cc_registry.json")

    def admit(self, vid, delta, reg=None, pointer=None, at=NOW):
        reg, pointer, v = CCX.admit(reg, pointer, vid, f"test variant {vid}", delta, at)
        LS.write_json(reg, self.reg_path)
        return reg, pointer, v

    def matches(self, n, inp=None):
        inp = inp or self.inp
        ms = [TPL.match(f"m{i}", inp, f"Round {i}") for i in range(1, n + 1)]
        return TPL.build(ms, {m["id"]: inp for m in ms})

    def shadow(self, bundle, reg, now=NOW):
        recs, rep = CCX.shadow(bundle, LS.read(self.path), reg, now=now, new_id=self.new_id)
        LS.append(recs, self.path)
        return recs, rep

    def score_all(self, at, a_wins=lambda i: i % 3 != 0):
        """Score every open entry (champion and shadow alike) from fixed outcomes."""
        out = []
        for e in sorted(self.entries().values(), key=lambda e: e["seq"]):
            if e["status"] != "open":
                continue
            ref = e["match_ref"]
            won_a = a_wins(int(ref["stage"].split()[-1]))
            w = ref["team_a"] if won_a else ref["team_b"]
            out.append({"kind": "score", "prediction_id": e["prediction_id"],
                        "outcome": {"winner": w, "score": "2-0" if won_a else "0-2", "source_id": None,
                                    "date": ref["day"]},
                        "scored_at": ts(at), "log_loss": LC.log_loss(e["probability"], w == e["pick"]),
                        "brier": LC.brier(e["probability"], w == e["pick"])})
        LS.append(out, self.path)


def synth(pid, key, prob_a, a_won, vid=None, config16="", recorded=NOW, start=NOW + timedelta(days=1),
          scored=NOW + timedelta(days=2), origin="live", status="scored", seq=0):
    """A materialized entry with only what the paired comparison reads."""
    e = {"prediction_id": pid, "match_key": key, "seq": seq, "status": status, "origin": origin,
         "recorded_at": ts(recorded), "model_version": {"code": "c", "config": config16},
         "match_ref": {"team_a": "A", "team_b": "B", "day": start.date().isoformat(), "start": ts(start)},
         "prob_a": prob_a, "raw_probability": prob_a,
         "outcome": {"winner": "A" if a_won else "B"} if status == "scored" else None,
         "scored_at": ts(scored) if status == "scored" else None}
    if vid:
        e.update(entry_kind="shadow", variant={"variant_id": vid, "config_hash": "x"},
                 model_version={"code": "c", "config": f"{vid}.x"})
    return e


def corpus(n, p_champ, p_chal, vid, champ16, t0, a_won=lambda i: True, chal16=None):
    """n paired, scored, live matches recorded after t0; probabilities by index."""
    out = {}
    for i in range(n):
        rec, start = t0 + timedelta(hours=1 + i), t0 + timedelta(hours=2 + i)
        sc = start + timedelta(hours=3)
        c = synth(f"c{i}", f"k{i}", p_champ(i), a_won(i), config16=champ16, recorded=rec, start=start, scored=sc,
                  seq=2 * i)
        s = synth(f"s{i}", f"k{i}", p_chal(i), a_won(i), vid=vid, recorded=rec, start=start, scored=sc, seq=2 * i + 1)
        out[c["prediction_id"]], out[s["prediction_id"]] = c, s
    return out


class TestShadowIsolation(Case):
    def test_shadow_entries_stay_out_of_every_published_path(self):
        reg, pointer, _ = self.admit("c1", {"w_base": 0.70})
        bundle, inputs = self.matches(2)
        champ, _ = self.record(bundle, inputs)
        shadows, rep = self.shadow(bundle, reg)
        self.assertEqual((rep["errors"], len(champ), len(shadows)), ([], 2, 2))
        for s, c in zip(shadows, champ):
            self.assertEqual((s["state_hash"], s["match_key"], s["shadow_of"]),
                             (c["state_hash"], c["match_key"], c["prediction_id"]))
            self.assertNotEqual(s["prob_a"], c["prob_a"])   # not vacuous: another config, another call
        # a later build with a changed state for m1: each model supersedes only its own entry
        inp2 = copy.deepcopy(self.inp)
        inp2["roster_a"] = {"standin": True}
        ms = [TPL.match("m1", inp2, "Round 1"), TPL.match("m2", self.inp, "Round 2")]
        b2, i2 = TPL.build(ms, {"m1": inp2, "m2": self.inp}, at=TPL.T0 + timedelta(hours=1))
        self.record(b2, i2, now=TPL.T0 + timedelta(hours=1, minutes=5))
        self.shadow(b2, reg, now=TPL.T0 + timedelta(hours=1, minutes=6))
        es = self.entries()
        for e in es.values():
            if e["status"] == "superseded":
                self.assertEqual(LC.is_shadow(e), LC.is_shadow(es[e["superseded_by"]]), e["prediction_id"])
        self.assertEqual(sum(1 for e in es.values() if e["status"] == "superseded"), 2)
        # the publish side: in force are champion entries only, re-recording is unchanged,
        # and no shadow value is in the page's data
        self.assertTrue(all(not LC.is_shadow(e) for e in LS.in_force(es).values()))
        again, rep2 = LR.record(b2, i2, LS.read(self.path), now=TPL.T0 + timedelta(hours=1, minutes=7), api=None,
                                index={}, new_id=self.new_id)
        self.assertEqual((again, rep2["errors"], rep2["unchanged"]), ([], [], 2))
        text = json.dumps(b2)
        for e in es.values():
            if LC.is_shadow(e):
                self.assertNotIn(repr(round(e["prob_a"], 9)), text)
        # scored: the refit's fit set and the headline metrics are champion-only; the section has the shadows
        self.score_all(TPL.T0 + timedelta(days=3))
        es = self.entries()
        self.assertTrue(all(e["status"] in ("scored", "superseded") for e in es.values()))
        rows, red = RF.reduce(es, TPL.T0 + timedelta(days=4))
        champs = {p for p, e in es.items() if not LC.is_shadow(e)}
        self.assertEqual((len(rows), red["scored_eligible"]), (2, 2))   # 2 scored champion entries, 2 shadows
        self.assertTrue({r["pid"] for r in rows} <= champs)
        self.assertEqual(RF.reduce({p: e for p, e in es.items() if LC.is_shadow(e)}, TPL.T0 + timedelta(days=4))[0], [])
        doc = LM.report(es, [], today=(TPL.T0 + timedelta(days=4)).date())
        self.assertEqual((doc["entries"], doc["windows"]["all"]["model"]["n"]), (len(champs), 2))
        sec = CCX.section(es, reg, pointer, None, TPL.T0 + timedelta(days=4))
        row = sec["variants"][0]
        self.assertEqual((row["variant_id"], row["shadow_entries"]["scored"], row["shadow_entries"]["superseded"]),
                         ("c1", 2, 1))
        self.assertEqual(row["evaluation"]["paired_n"], 2)


class TestPairedSet(unittest.TestCase):
    def test_paired_set_is_the_intersection_of_reduced_scored_entries(self):
        reg, pointer, v = CCX.admit(None, None, "c1", "x", {"w_base": 0.7}, NOW)
        h16 = CH.resolve(pointer, reg)["config_hash"][:16]
        s1, s2 = NOW + timedelta(days=1), NOW + timedelta(days=2)
        es = [synth("c1", "k1", 0.6, True, config16=h16, seq=1), synth("s1", "k1", 0.7, True, vid="c1", seq=2),
              # k2: the challenger's entry is still open
              synth("c2", "k2", 0.6, True, config16=h16, seq=3),
              synth("s2", "k2", 0.7, True, vid="c1", status="open", seq=4),
              # k3: re-published; the superseded entries never count, the latest pre-start ones do
              synth("c3old", "k3", 0.5, True, config16=h16, status="superseded", seq=5),
              synth("s3old", "k3", 0.5, True, vid="c1", status="superseded", seq=6),
              synth("c3", "k3", 0.62, False, config16=h16, recorded=NOW + timedelta(hours=1), start=s1, seq=7),
              synth("s3", "k3", 0.66, False, vid="c1", recorded=NOW + timedelta(hours=1), start=s1, seq=8),
              # k4: the challenger's only entry was recorded after the start
              synth("c4", "k4", 0.6, True, config16=h16, start=s2, seq=9),
              synth("s4", "k4", 0.7, True, vid="c1", recorded=s2 + timedelta(minutes=1), start=s2, seq=10),
              # k5: a later champion entry recorded after the start is not the reduced one
              synth("c5", "k5", 0.55, True, config16=h16, start=s2, seq=11),
              synth("c5late", "k5", 0.9, True, config16=h16, recorded=s2 + timedelta(hours=1), start=s2, seq=12),
              synth("s5", "k5", 0.57, True, vid="c1", start=s2, seq=13),
              # k6: before the challenger was admitted: the champion alone, no credit either way
              synth("c6", "k6", 0.6, False, config16=h16, recorded=NOW - timedelta(days=3),
                    start=NOW - timedelta(days=2), seq=14),
              # k7: both models have entries, but backfill origins never pair
              synth("c7", "k7", 0.6, True, config16=h16, origin="reconstructed", seq=15),
              synth("s7", "k7", 0.7, True, vid="c1", origin="published", seq=16)]
        entries = {e["prediction_id"]: e for e in es}
        pairs = CCX.paired(entries, "c1", CH.resolve(pointer, reg)["config_hash"])
        self.assertEqual([(c["prediction_id"], s["prediction_id"]) for c, s in pairs],
                         [("c1", "s1"), ("c3", "s3"), ("c5", "s5")])
        ev = CCX.evaluate(entries, v, CH.resolve(pointer, reg), NOW + timedelta(days=3))
        self.assertEqual((ev["paired_n"], ev["matches"]), (3, ["k1", "k3", "k5"]))


class TestDecisionRules(Case):
    def setUp(self):
        super().setUp()
        self.t0 = NOW
        self.later = NOW + timedelta(days=20)

    def state(self, vid, delta):
        reg, pointer, v = CCX.admit(None, None, vid, "x", delta, self.t0)
        return reg, pointer, v, CH.resolve(pointer, reg)["config_hash"][:16]

    def test_promote_reject_null_and_eligibility(self):
        # (a) PROMOTE: better by more than the margin, CI below 0, n 60, 20 days
        reg, pointer, v, h16 = self.state("better", {"w_base": 0.9})
        es = corpus(60, lambda i: 0.55 + 0.001 * (i % 7), lambda i: 0.66 + 0.001 * (i % 5), "better", h16, self.t0)
        reg2, ptr2, dec, made, ev = CCX.control(es, reg, pointer, None, self.later)
        self.assertEqual((ev["decision"], len(made)), ("promote", 1), ev["conditions"])
        d = made[0]
        self.assertEqual(ptr2["in_force"], 1)
        self.assertEqual(CH.resolve(ptr2, reg2)["config_hash"], v["config_hash"])
        for k in ("decision_id", "kind", "at", "variant", "old_champion", "new_champion", "paired_n",
                  "mean_delta_log_loss", "ci_95", "delta_brier", "conditions", "eligibility", "rollback"):
            self.assertIn(k, d)
        self.assertEqual((d["old_champion"]["variant_id"], d["new_champion"]["variant_id"], d["paired_n"]),
                         (CH.PRODUCTION, "better", 60))
        self.assertLess(d["ci_95"][1], 0)
        self.assertTrue(all(d["conditions"].values()))
        prod = CH.variant(reg2, CH.PRODUCTION)
        self.assertEqual((prod["status"], prod["role"], CH.variant(reg2, "better")["status"]),
                         ("active", "incumbent-shadow", "promoted"))

        # (b) REJECT: eligible, worse than the champion; retired and never re-admitted unchanged
        reg, pointer, v, h16 = self.state("worse", {"w_base": 0.7})
        es = corpus(60, lambda i: 0.66 + 0.001 * (i % 7), lambda i: 0.60 + 0.001 * (i % 5), "worse", h16, self.t0)
        reg2, ptr2, dec, made, ev = CCX.control(es, reg, pointer, None, self.later)
        self.assertEqual((ev["decision"], [m["kind"] for m in made], ptr2["in_force"]), ("reject", ["reject"], 0))
        self.assertFalse(ev["conditions"]["margin"])
        self.assertEqual(CH.variant(reg2, "worse")["status"], "rejected")
        self.assertIn(v["config_hash"], reg2["banned"])
        with self.assertRaises(ValueError):
            CCX.admit(reg2, ptr2, "worse-again", "x", {"w_base": 0.7}, self.later)

        # (c) the null variant through the real recorder and shadow runner: exactly 0, no promotion
        reg, pointer, v = self.admit("null", {}, at=TPL.T0 - timedelta(days=15))
        bundle, inputs = self.matches(60)
        champ, rep = self.record(bundle, inputs)
        shadows, srep = self.shadow(bundle, reg)
        self.assertEqual((rep["errors"], srep["errors"], len(champ), len(shadows)), ([], [], 60, 60))
        self.assertTrue(all(s["raw_probability"] == c["raw_probability"] and s["prob_a"] == c["prob_a"]
                            for s, c in zip(shadows, champ)))
        self.score_all(TPL.T0 + timedelta(days=3))
        reg2, ptr2, dec, made, ev = CCX.control(self.entries(), reg, pointer, None, TPL.T0 + timedelta(days=4))
        self.assertEqual((ev["paired_n"], ev["mean_delta_log_loss"], ev["delta_brier"], ev["defect"]), (60, 0.0, 0.0, None))
        self.assertEqual(ev["sensitivity_raw"]["mean"], 0.0)
        self.assertEqual((ev["decision"], ptr2["in_force"]), ("reject", 0))
        self.assertEqual(reg2["banned"], [])   # the null control bans nothing: its config is the champion's

        # (d) eligibility: n 59 at 20 days, or n 60 at 13 days: no decision, nothing changes
        reg, pointer, v, h16 = self.state("early", {"w_base": 0.9})
        good = (lambda i: 0.55, lambda i: 0.70)
        for n, when in ((59, self.later), (60, self.t0 + timedelta(days=13))):
            es = corpus(n, *good, "early", h16, self.t0)
            reg2, ptr2, dec, made, ev = CCX.control(es, reg, pointer, None, when)
            self.assertEqual((ev["decision"], made, reg2, ptr2), (None, [], reg, pointer), (n, when))
            self.assertFalse(ev["eligibility"]["eligible"])
            self.assertTrue(all(ev["conditions"].values()))   # it would have promoted: only the gate held it


class TestDemotionAndRollback(Case):
    def test_role_swap_auto_demote_rollback_and_flag_off(self):
        t0, t1 = NOW, NOW + timedelta(days=20)
        reg, pointer, v = CCX.admit(None, None, "chal", "x", {"w_base": 0.9}, t0)
        prod16 = CH.resolve(pointer, reg)["config_hash"][:16]
        es = corpus(60, lambda i: 0.55 + 0.001 * (i % 7), lambda i: 0.66 + 0.001 * (i % 5), "chal", prod16, t0)
        reg, pointer, dec, made, _ = CCX.control(es, reg, pointer, None, t1)
        self.assertEqual(made[0]["kind"], "promote")
        self.assertEqual(CH.variant(reg, CH.PRODUCTION)["role"], "incumbent-shadow")
        # after the promotion: the new champion (chal's config) loses to the displaced one, n 50
        new16 = v["config_hash"][:16]
        stream = corpus(50, lambda i: 0.55 + 0.001 * (i % 7), lambda i: 0.68 + 0.001 * (i % 5), CH.PRODUCTION,
                        new16, t1)
        stream = {f"x{k}": dict(e, prediction_id=f"x{k}", match_key=f"x{e['match_key']}") for k, e in stream.items()}
        ev = CCX.evaluate(dict(es, **stream), CH.variant(reg, CH.PRODUCTION), CH.resolve(pointer, reg), t1)
        self.assertEqual((ev["paired_n"], ev["sign"]), (50, "champion - incumbent"))   # only post-promotion matches
        reg2, ptr2, dec2, made, ev = CCX.control(dict(es, **stream), reg, pointer, dec, t1 + timedelta(hours=60))
        self.assertEqual((ev["decision"], [m["kind"] for m in made]), ("demote", ["demote"]))
        self.assertGreater(ev["ci_95"][0], 0)
        self.assertEqual(CH.resolve(ptr2, reg2)["variant_id"], CH.PRODUCTION)
        self.assertEqual(ptr2["in_force"], 2)
        self.assertEqual((CH.variant(reg2, "chal")["status"], CH.variant(reg2, CH.PRODUCTION)["status"]),
                         ("retired", "promoted"))
        self.assertIn(v["config_hash"], reg2["banned"])
        self.assertEqual([d["kind"] for d in dec2["decisions"]], ["promote", "demote"])
        # an incumbent that is never demoted stands down at INCUMBENT_MAX_N: retired, not banned, no flip
        calm = corpus(CCX.INCUMBENT_MAX_N, lambda i: 0.66, lambda i: 0.66, CH.PRODUCTION, new16, t1)
        calm = {f"y{k}": dict(e, prediction_id=f"y{k}", match_key=f"y{e['match_key']}") for k, e in calm.items()}
        reg3, ptr3, dec3, made3, ev3 = CCX.control(dict(es, **calm), reg, pointer, dec, t1 + timedelta(days=10))
        self.assertEqual(([m["kind"] for m in made3], ptr3), (["stand_down"], pointer))
        self.assertEqual((CH.variant(reg3, CH.PRODUCTION)["status"], reg3["banned"]), ("retired", reg["banned"]))
        # the manual rollback: one change to the pointer restores the previous version's config
        back = dict(ptr2, in_force=1)
        self.assertEqual(CH.resolve(back, reg2)["config_hash"], v["config_hash"])

        # the flag off: no shadow entries, no evaluations; the champion's calls are byte-identical
        reg, pointer, _ = self.admit("c2", {"w_base": 0.7})
        ptr_path = os.path.join(self.tmp.name, "cc_champion.json")
        LS.write_json(ptr2, ptr_path)
        LS.write_json(reg2, self.reg_path)
        bundle, inputs = self.matches(2)
        runs = {}
        for on in (True, False):
            with mock.patch.dict(CCX.CONFIG, {"champion_challenger_enabled": on}):
                ch = CH.in_force(self.reg_path, ptr_path)
                recs, _ = LR.record(bundle, inputs, [], now=NOW, api=None, index={}, new_id=TPL.ids())
                lines = [dict(r, seq=i + 1, prev="") for i, r in enumerate(recs)]
                sh, srep = CCX.shadow(bundle, lines, reg, now=NOW, new_id=TPL.ids())
                out = CCX.control(LS.materialize(lines), reg, pointer, None, NOW + timedelta(days=30))
                runs[on] = (json.dumps([ch, recs], sort_keys=True), len(sh), out[3], out[4])
        self.assertEqual(runs[True][0], runs[False][0])
        self.assertEqual(runs[True][1], 2)
        self.assertIsNotNone(runs[True][3])
        self.assertEqual((runs[False][1], runs[False][2], runs[False][3]), (0, [], None))


class TestVerifierRoundTrip(Case):
    def test_shadow_verifies_across_later_variants_and_tampering_fails(self):
        # commissioning: once, only with no registry and no shadow entry; the null challenger active
        ptr_path = os.path.join(self.tmp.name, "cc_champion.json")
        with mock.patch.object(CH, "REGISTRY_PATH", self.reg_path), mock.patch.object(CH, "CHAMPION_PATH", ptr_path):
            self.assertTrue(CCX.commission([], NOW, log=lambda *_: None))
            self.assertEqual(CCX.active(CH.load_registry(self.reg_path))["variant_id"], CCX.NULL_ID)
            self.assertEqual(CH.load_pointer(ptr_path)["in_force"], 0)
            self.assertFalse(CCX.commission([], NOW, log=lambda *_: None))
            os.remove(self.reg_path)
            self.assertFalse(CCX.commission([{"kind": "entry", "entry_kind": "shadow"}], NOW, log=lambda *_: None))
        reg, pointer, _ = self.admit("k1", {"w_base": 0.75})
        bundle, inputs = self.matches(1)
        self.record(bundle, inputs)
        shadows, _ = self.shadow(bundle, reg)
        self.assertEqual(LV.verify(LS.read(self.path), reg_path=self.reg_path)[0], [])
        # later: k1 rejected, k2 admitted and promoted, k3 admitted then retired (status acts only)
        reg["variants"][-1].update(status="rejected", role=None)
        reg["banned"].append(reg["variants"][-1]["config_hash"])
        reg, pointer, _ = CCX.admit(reg, pointer, "k2", "x", {"w_h2h": 0.2}, NOW + timedelta(days=1))
        CCX._flip(pointer, "k2", CH.variant(reg, "k2")["config_hash"], "d0001", NOW + timedelta(days=30))
        CH.variant(reg, "k2").update(status="promoted", role="champion")
        reg, pointer, _ = CCX.admit(reg, pointer, "k3", "x", {"w_h2h": 0.1}, NOW + timedelta(days=31))
        CH.variant(reg, "k3").update(status="retired", role=None)
        LS.write_json(reg, self.reg_path)
        bad, info = LV.verify(LS.read(self.path), reg_path=self.reg_path)
        self.assertEqual((bad, info["recomputed"]), ([], 2))
        # tampering: the shadow's stored probability moved (consistently, chain rebuilt)
        recs = [{k: v for k, v in r.items() if k not in ("seq", "prev")} for r in LS.read(self.path)]
        pid = shadows[0]["prediction_id"]
        for r in recs:
            if r.get("prediction_id") == pid and r["kind"] == "entry":
                r["raw_probability"] += 1e-9
        tampered = os.path.join(self.tmp.name, "tampered.jsonl")
        LS.append(recs, tampered)
        bad, _ = LV.verify(LS.read(tampered), reg_path=self.reg_path)
        self.assertTrue(any(pid in b and "its snapshot gives" in b for b in bad), bad)


if __name__ == "__main__":
    unittest.main()
