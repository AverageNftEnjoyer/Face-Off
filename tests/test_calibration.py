"""The calibration layer's critical set (Stage 2, ADR-L5,
docs/architecture/adr-l5-recalibration.md):

  C1 leakage / purity   a refit at T excludes entries scored after T, matches
                        dated after T, superseded entries and calls published
                        after their match started; each walk-forward fold's map
                        is fitted only on entries dated before the fold, never
                        on its own
  C2 identity fallback  under the minimum sample the artifact is the identity,
                        and a fixture prediction is byte-identical with the flag
                        on and off
  C3 gate, both ways    a corpus whose raw values run 0.08 high ships a
                        corrective map; a calibrated corpus ships the identity
  C4 map properties     the shipped map is non-decreasing over [0, 1] with
     + round trip       outputs in [0.001, 0.999]; an entry recorded under
                        version k still verifies after versions k+1..k+n ship

Synthetic corpora (low-discrepancy sequences, so a test checks the gate's
logic, not one sample's luck) and the frozen engine input of the ledger tests;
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
import build_viewer as BV  # noqa: E402
import calibration as CAL  # noqa: E402
import ledger_record as LR  # noqa: E402
import ledger_refit as RF  # noqa: E402
import ledger_store as LS  # noqa: E402
import ledger_verify as LV  # noqa: E402
import predictor  # noqa: E402
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))   # the ledger tests' fixtures
import test_prediction_ledger as TPL  # noqa: E402

T = datetime(2026, 10, 22, 12, 0, tzinfo=timezone.utc)


def entry(pid, date, raw, won_a, key=None, origin="reconstructed", status="scored", scored_at=None,
          published_at=None, start=None, seq=0):
    """A materialized ledger entry with only what the refit reads."""
    scored = status == "scored"
    return {"prediction_id": pid, "match_key": key or pid, "seq": seq, "status": status, "origin": origin,
            "pit_caveats": [], "published_at": published_at, "prob_a": raw, "raw_probability": raw,
            "match_ref": {"team_a": "A", "team_b": "B", "day": date, "start": start},
            "state_snapshot": {"state_day": date},
            "scored_at": (scored_at or f"{date}T23:00:00Z") if scored else None,
            "outcome": {"date": date, "winner": "A" if won_a else "B"} if scored else None}


def corpus(n, shift):
    """n scored matches over the 178 days before T: team_a's true chance p in
    [0.15, 0.85], won when an independent uniform falls under p (an R2
    sequence); raw overstates the favourite by `shift` (p + shift for p >= 0.5,
    p - shift below): the symmetric form of a +shift miscalibration, the one a
    map symmetric in team order (ADR-L5) can correct."""
    out = {}
    for i in range(1, n + 1):
        date = (T - timedelta(days=178) + timedelta(days=178 * (i - 1) / n)).date().isoformat()
        p = 0.15 + 0.7 * ((i * 0.7548776662466927) % 1)
        u = (i * 0.5698402909980532) % 1
        raw = p + shift if p >= 0.5 else p - shift
        e = entry(f"m{i:04d}", date, min(0.999, max(0.001, raw)), u < p, seq=i)
        out[e["prediction_id"]] = e
    return out


class TestC1Leakage(unittest.TestCase):
    def test_refit_at_t_sees_only_what_was_known_before_t(self):
        es = corpus(400, 0.0)
        day = (T - timedelta(days=10)).date().isoformat()
        bad = [entry("late", day, 0.7, True, scored_at=(T + timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ")),
               entry("future", (T + timedelta(days=1)).date().isoformat(), 0.7, True,
                     scored_at=(T - timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ")),
               entry("old-call", day, 0.7, True, key="pair", status="superseded", seq=900),
               entry("after-start", day, 0.7, True, origin="live", published_at=f"{day}T15:00:00Z",
                     start=f"{day}T14:00:00Z", seq=901)]
        good = entry("new-call", day, 0.6, True, key="pair", origin="live", published_at=f"{day}T09:00:00Z",
                     start=f"{day}T14:00:00Z", seq=902)
        es.update({e["prediction_id"]: e for e in bad + [good]})
        rows, red = RF.reduce(es, T)
        got = {r["pid"] for r in rows}
        self.assertTrue(got.isdisjoint(e["prediction_id"] for e in bad), got & {e["prediction_id"] for e in bad})
        self.assertIn("new-call", got)
        self.assertEqual(red["dropped_after_start"], 1)

        win, _ = RF.in_window(rows, T)
        seen, fit = [], RF.fit

        def spy(train):
            seen.append(list(train))
            return fit(train)
        with mock.patch.object(RF, "fit", spy):
            g = RF.gate(win, rows)
        fs, _ = RF.folds(win)
        self.assertEqual(len(seen), len(fs))
        for f, train in zip(fs, seen):
            self.assertTrue({r["pid"] for r in train}.isdisjoint(r["pid"] for r in f))
            self.assertTrue(all(r["date"] < f[0]["date"] for r in train))
        self.assertEqual(sum(f["n"] for f in g["folds"]), len(win))


class TestC2IdentityFallback(unittest.TestCase):
    def test_under_the_minimum_the_identity_ships_and_changes_nothing(self):
        doc, run = RF.refit(corpus(RF.MIN_N - 1, 0.08), None, T)
        self.assertEqual((doc["in_force"], doc["versions"]), (0, []))
        self.assertIn("minimum", run["all_origins"]["decision"])
        r = predictor.predict_match(copy.deepcopy(TPL.engine_input()))
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "calibration.json")
            LS.write_json(doc, path)
            on = CAL.in_force(path)
            with mock.patch.dict(CAL.CONFIG, {"calibration_enabled": False}):
                off = CAL.in_force(path)
        page = lambda v: json.dumps(BV.compact(r, 3, v), sort_keys=True)  # noqa: E731
        self.assertEqual(page(on), page(off))
        self.assertEqual(page(on), json.dumps(BV.compact(r, 3), sort_keys=True))
        # not vacuous: a fitted map does change the page
        self.assertNotEqual(page({"method": "platt", "params": {"a": 0.8, "b": 0.1}, "identity": False}), page(off))


class TestC3Gate(unittest.TestCase):
    def test_miscalibrated_ships_a_corrective_map_calibrated_ships_identity(self):
        es = corpus(1000, 0.08)
        doc, run = RF.refit(es, None, T)
        self.assertTrue(run["all_origins"]["gate"]["passed"], run["all_origins"]["gate"]["checks"])
        v = CAL.get(doc["in_force"], doc)
        self.assertFalse(v["identity"])
        # the favourite's stated chance against its realized share: the map closes most of the gap
        fav = [(max(r, 1 - r), (r >= 0.5) == (e["outcome"]["winner"] == "A"))
               for e in es.values() for r in [e["raw_probability"]]]
        realized = sum(w for _, w in fav) / len(fav)
        stated_raw = sum(q for q, _ in fav) / len(fav)
        stated_map = sum(CAL.apply(v, q) for q, _ in fav) / len(fav)
        self.assertLess(abs(stated_map - realized), abs(stated_raw - realized) / 2)

        doc, run = RF.refit(corpus(1000, 0.0), None, T)
        self.assertEqual(doc["in_force"], 0, run["all_origins"]["decision"])
        self.assertTrue(CAL.get(doc["in_force"], doc)["identity"])


class TestC4MapAndVersions(TPL.LedgerCase):
    def test_shipped_map_is_monotone_and_old_versions_still_verify(self):
        doc, _ = RF.refit(corpus(1000, 0.08), None, T)
        v = CAL.get(doc["in_force"], doc)
        grid = [i / 1000 for i in range(1001)]
        out = [CAL.apply(v, p) for p in grid]
        self.assertTrue(all(b >= a for a, b in zip(out, out[1:])))
        self.assertTrue(all(CAL.OUT_LO <= q <= CAL.OUT_HI for q in out))

        versions = [{"calibration_version": k, "method": "platt", "params": {"a": 1.0 - 0.05 * k, "b": 0.02 * k},
                     "identity": False} for k in range(1, 6)]
        cal = os.path.join(self.tmp.name, "calibration.json")
        LS.write_json({"schema": 1, "in_force": 2, "versions": versions[:2]}, cal)
        m = TPL.match("e1", self.inp, "Round 1")
        page = BV.round_floats(BV.compact(predictor.predict_match(copy.deepcopy(self.inp)), 3, versions[1]),
                               BV.PAGE_DECIMALS)   # the call as the page publishes it under version 2
        m["pred"] = dict(page, q=0.45)
        bundle, inputs = TPL.build([m], {"e1": self.inp})
        inputs["calibration_version"] = 2
        recs, rep = LR.record(bundle, inputs, LS.read(self.path), now=TPL.T0 + timedelta(minutes=10), api=None,
                              index={}, new_id=self.new_id, cal_path=cal)
        self.assertEqual((rep["errors"], len(recs)), ([], 1))
        LS.append(recs, self.path)
        e = recs[0]
        self.assertEqual(e["calibration_version"], 2)
        self.assertNotEqual(e["raw_probability"], e["prob_a"])
        LS.write_json({"schema": 1, "in_force": 5, "versions": versions}, cal)   # versions 3..5 ship
        bad, info = LV.verify(LS.read(self.path), cal_path=cal)
        self.assertEqual((bad, info["recomputed"]), ([], 1))


if __name__ == "__main__":
    unittest.main()
