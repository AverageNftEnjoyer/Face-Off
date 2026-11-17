#!/usr/bin/env python3
"""Emit viewer/data-bundle.json: the single versioned derived-data bundle.

Pure function of data/matches.json + cached pages + assets, via
viewer/build_viewer.py's build_data(). The frontend renders exclusively from
this bundle; the schema is the contract in docs/site/bundle-schema.md.

Envelope:
  bundle_version   int, bumped on any schema change
  generated_at     UTC timestamp of the build
  data_through     last match date ingested (honest staleness label)
  data_hash        sha1-12 of data/matches.json (same stamp the freshness
                   check reads off the deployed page)
  fixtures         upcoming matches (both teams known, not finished) with full
                   pre-match prediction outputs
  results          recently finished matches with map scores + model verdicts
  data             the full computed payload (teams, pairs, h2h, events, ...)
  notes            matchup notes: engine inputs, web facts, freshness and the
                   pre-rendered team / match notes (viewer/notes_data.py;
                   display only, never read by the predictor)

Beside it, ledger-inputs.json: the engine input behind each unplayed match's
call (build_viewer.PUBLISHED_INPUTS), stamped with the bundle's generated_at,
data_hash and the calibration version its calls were published under
(publish.CALIBRATION, ADR-L5); the prediction ledger records from the pair
(pipeline/ledger_refresh.py). Not part of the site.

Determinism: identical inputs produce byte-identical output when
FACEOFF_GENERATED_AT is pinned (acceptance: delete + rebuild = identical).

--notes-only: recompute only the `notes` section (and notes-inputs.json) of an
existing bundle from the current data/notes_facts.json, in well under a second
instead of a full build. The notes are a function of the bundle's own data and
fixtures plus the facts, so the result equals a full rebuild's notes (no workflow
uses it since the web-facts fetch was retired on 2026-11-11).

USAGE (repo root):  python viewer/build_bundle.py [OUT.json]
                    python viewer/build_bundle.py --notes-only [BUNDLE.json]
Stdlib only.
"""
import hashlib
import json
import os
import sys
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402,F401  (puts every code folder on sys.path)

import build_viewer as bv  # noqa: E402
import publish as PUB  # noqa: E402  (FACTORS, veto codes, the build's calibration version)
import notes_data as ND  # noqa: E402

BUNDLE_VERSION = 4
RESULT_DAYS = 30       # results window: finished matches this recent
RESULT_CAP = 150


def data_hash():
    with open(os.path.join(ROOT, "data", "matches.json"), "rb") as f:
        return hashlib.sha1(f.read().replace(b"\r\n", b"\n")).hexdigest()[:12]


def generated_at():
    return os.environ.get("FACEOFF_GENERATED_AT") or \
        datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def fixture_id(event_slug, day, t1, t2):
    raw = "|".join([event_slug, day or "", t1, t2])
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:12]


def expand_pred(p, bo=3, vmaps=None):
    """Readable prediction for the match's actual format, from team A's perspective.

    Latent slot parameters are carried separately so a fixture-only consumer
    never feeds the published, given-played marginals back into a simulation.
    The default remains BO3 for callers that expand a hypothetical BO3 call.
    """
    vmaps = PUB.VMAPS if vmaps is None else vmaps
    pf, bf = p.get("pf") or [], p.get("bf") or []
    if bo == 1:
        probability = pf[0] if pf else bv.pr.flat_map_prob(p["p"], 3)
        band = bf[0] if bf else [bv.pr.flat_map_prob(x, 3) for x in p["b"]]
        scoreline = {"1-0": probability, "0-1": 1.0 - probability}
        veto = decode_format_veto(p.get("v1"), vmaps)
        map_probs, latent = [probability], [probability]
    elif bo == 5:
        probability = pf[1] if len(pf) > 1 else sum(bv.pr.series_scorelines(
            [bv.pr.flat_map_prob(p["p"], 3)] * 5)[:3])
        band = bf[1] if len(bf) > 1 else [sum(bv.pr.series_scorelines(
            [bv.pr.flat_map_prob(x, 3)] * 5)[:3]) for x in p["b"]]
        latent = list(p.get("l5") or p.get("p5") or [])
        scores = p.get("s5")
        if scores is None and latent:
            scores = bv.SIM.published_split(latent, probability)
        scoreline = dict(zip(("3-0", "3-1", "3-2", "2-3", "1-3", "0-3"), scores or []))
        veto = decode_format_veto(p.get("v5"), vmaps)
        map_probs = list(p.get("p5") or [])
    else:
        probability, band = p["p"], p["b"]
        scoreline = dict(zip(("2-0", "2-1", "1-2", "0-2"), p["s"]))
        veto = decode_veto(p["v"])
        map_probs = list(p["vp"])
        latent = list(p.get("ls") or p["vp"])
    return {
        "win_prob_a": probability,
        "ci_90": list(band),
        "scoreline_probs": scoreline,
        "modal_scoreline": max(scoreline, key=scoreline.get) if scoreline else None,
        "veto": veto,
        "veto_maps": [step["map"] for step in veto if step["action"] != "ban"],
        "map_win_prob_a": map_probs,
        # Per-slot marginals are display values, not independent simulation inputs.
        "map_slot_latent_a": latent,
        "map_probability_semantics": "conditional_on_map_played",
        "factors": {name: pp for name, pp in zip(PUB.FACTORS, p["f"])},
        "warnings": list(p["w"]),
        "reliability": p["r"],
        "pre_match_elo": p.get("e"),
    }


def decode_format_veto(code, vmaps):
    """The indexed BO1 / BO5 veto -> the same readable steps as decode_veto."""
    out = []
    for i in range(0, len(code or "") - 1, 2):
        kind, c = code[i:i + 2]
        if c not in PUB._VCODE or PUB._VCODE.index(c) >= len(vmaps):
            continue
        out.append({"team": None if kind == "D" else "A" if kind in "aAx" else "B",
                    "action": "decider" if kind == "D" else "pick" if kind in "AB" else "ban",
                    "map": vmaps[PUB._VCODE.index(c)]})
    return out


def decode_veto(steps):
    """['A-Dust2', 'B+Mirage', 'DAnubis'] -> [{team, action, map}]."""
    out = []
    for s in steps:
        if s.startswith("D"):
            out.append({"team": None, "action": "decider", "map": s[1:]})
        else:
            action = {"-": "ban", "+": "pick"}.get(s[1], "ban")
            out.append({"team": s[0], "action": action, "map": s[2:]})
    return out


def roster_flags(m):
    """Optional display-only roster caution flags (roster_flags.py), present
    only when a side has one: {"roster_flags": {"a": [...], "b": [...]}}."""
    rf = m.get("rf")
    return {"roster_flags": {"a": list(rf.get("a") or []), "b": list(rf.get("b") or [])}} if rf else {}


def roster_state(m):
    """Optional display-only roster state of both sides as of the match day
    (roster_state.py via build_viewer.roster_state_row): {"roster_state": {"a", "b"}}."""
    rs = m.get("rs")
    return {"roster_state": {"a": rs.get("a"), "b": rs.get("b")}} if rs else {}


def build_fixtures(events, data_through):
    # Fixtures dated long before the data is through are page rot, not upcoming
    # matches (e.g. PGL Bucharest 2026 still lists "upcoming" April matches that
    # never happened). A 7-day grace keeps recently-unreported matches visible.
    stale_before = (datetime.fromisoformat(data_through) - timedelta(days=7)).date().isoformat()
    out = []
    for e in events:
        for m in e["matches"]:
            if m.get("finished") or not m.get("t1") or not m.get("t2") or "pred" not in m:
                continue
            if (m.get("day") or "") < stale_before:
                continue
            t1, t2 = m["t1"], m["t2"]
            out.append({
                "fixture_id": fixture_id(e["slug"], m.get("day"), t1, t2),
                "event": e["name"], "event_slug": e["slug"],
                "stage": m.get("stage"), "day": m.get("day"), "when": m.get("when"),
                "best_of": m.get("bo"), "team_a": t1, "team_b": t2,
                "prediction": expand_pred(m["pred"], m.get("bo") or 3),
                **roster_flags(m),
                **roster_state(m),
            })
    out.sort(key=lambda f: (f["day"] or "9999", f["when"] or "", f["event_slug"]))
    return out


def build_results(events, data_through):
    cutoff = (datetime.fromisoformat(data_through) - timedelta(days=RESULT_DAYS)).date().isoformat()
    out = []
    for e in events:
        for m in e["matches"]:
            if not m.get("finished") or not m.get("t1") or not m.get("t2"):
                continue
            if (m.get("day") or "") < cutoff:
                continue
            t1, t2 = m["t1"], m["t2"]
            w1, w2 = m.get("w1", 0), m.get("w2", 0)
            winner = t1 if w1 > w2 else t2
            maps = []
            for mp in m.get("maps") or []:
                maps.append({"map": mp.get("map"), "score_a": mp.get("s1"),
                             "score_b": mp.get("s2"),
                             "winner": t1 if mp.get("w") == 1 else t2})
            verdict = None
            if "pred" in m:
                p = m["pred"]["p"]
                predicted = t1 if p >= 0.5 else t2
                verdict = {"predicted": predicted, "win_prob": p, "hit": predicted == winner}
            out.append({
                "event": e["name"], "event_slug": e["slug"],
                "stage": m.get("stage"), "day": m.get("day"),
                "team_a": t1, "team_b": t2,
                "series_score": f"{w1}-{w2}", "winner": winner, "maps": maps,
                "verdict": verdict,
                **roster_flags(m),
                **roster_state(m),
            })
    out.sort(key=lambda r: (r["day"] or "", r["event_slug"], r["stage"] or ""),
               reverse=True)
    return out[:RESULT_CAP]


def main(out_path=None):
    out_path = out_path or os.path.join(HERE, "data-bundle.json")
    data, info = bv.build_data()
    fixtures = build_fixtures(data["events"], info["data_through"])
    results = build_results(data["events"], info["data_through"])
    bundle = {
        "bundle_version": BUNDLE_VERSION,
        "generated_at": generated_at(),
        "data_through": info["data_through"],
        "data_hash": data_hash(),
        "fixtures": fixtures,
        "results": results,
        "data": data,
        "notes": ND.build(data, fixtures),
    }
    # the notes endpoint's snapshot (api/notes_api.py), next to the bundle
    ND.write_inputs(bundle["notes"], os.path.join(os.path.dirname(os.path.abspath(out_path)), "notes-inputs.json"))
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(bundle, f, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    # the prediction ledger's inputs, from the same build (ledger/ledger_record.py)
    with open(os.path.join(os.path.dirname(os.path.abspath(out_path)), "ledger-inputs.json"), "w", encoding="utf-8") as f:
        json.dump({"generated_at": bundle["generated_at"], "data_hash": bundle["data_hash"],
                   "calibration_version": PUB.CALIBRATION["calibration_version"],
                   "inputs": bv.PUBLISHED_INPUTS}, f, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    kb = os.path.getsize(out_path) // 1024
    print(f"wrote {out_path}: bundle v{BUNDLE_VERSION}, data through {info['data_through']}, "
          f"{len(fixtures)} fixtures, {len(results)} results, {kb} KB")
    return bundle


def refresh_notes(path=None):
    """Recompute the notes section of an existing bundle (see --notes-only)."""
    path = path or os.path.join(HERE, "data-bundle.json")
    with open(path, encoding="utf-8") as f:
        bundle = json.load(f)
    bundle["notes"] = ND.build(bundle["data"], bundle["fixtures"])
    ND.write_inputs(bundle["notes"], os.path.join(os.path.dirname(os.path.abspath(path)), "notes-inputs.json"))
    with open(path, "w", encoding="utf-8") as f:
        json.dump(bundle, f, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    print(f"rewrote the notes of {path}")
    return bundle


if __name__ == "__main__":
    args = sys.argv[1:]
    if args[:1] == ["--notes-only"]:
        refresh_notes(args[1] if len(args) > 1 else None)
    else:
        main(args[0] if args else None)
