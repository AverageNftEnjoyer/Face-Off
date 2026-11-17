#!/usr/bin/env python3
"""
context_wall.py -- enforces the wall between the rated plane and the context
plane (docs/architecture/adr-001-two-planes.md).

STATIC (V2; also run by every ingestion, its status lands in the DQ report):
  1. no module in context_contract.RATED_DIRS (model/, evaluation/), in
     research/ (the by-hand studies of the rated plane) or in insights/ (the
     display-only notes, roster and round modules and the AI match writing)
     imports a context-plane module
  2. only context/ modules and context_contract.SANCTIONED_CONSUMERS import
     context_api
  3. only context_contract.STORE_READERS import context_store, and no module
     outside context/ names the store file
  4. the rated history's lower-tier path is exactly ADR-001 amendments 3 and 5's:
     backtest.LOWER_TIER_ELO_WEIGHT == LOWER_TIER_ADR[0] in mode LOWER_TIER_ADR[1]
     (every lower-tier series moves both teams' series Elo at a quarter step,
     and nothing else); any other weight or mode fails
  5. the simulator stays off the rated plane (ADR-001 amendment 1): no module
     imports viewer/sim_build.py, and only backtest.py and sim_build.py name
     the all-tier history (History.all_tier)
  6. insights/ stays off the predictor's import path: no model/ module imports
     an insights/ module (display content is never a model input)

END TO END (V1, --bundle, ~3 min): builds the site data twice, the second time
with the context store replaced by a mutated copy (winners flipped, synthetic
series added between rated teams, lineups and environments changed), and
compares every model number in the bundle (model_numbers: probabilities, Elo,
ranks, picks). Any difference fails. data/matches_lower.json is not mutated:
since amendment 2 its results are a rated input (check 4 pins how).

USAGE (from D:/Face-Off):  python checks/context_wall.py [--bundle]
"""
import ast
import json
import os
import random
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402
import context_contract as CC  # noqa: E402

CONTEXT_DIR = "context"
# folders walled off from the context plane: the rated plane plus research/,
# whose studies replay it, and insights/, the display-only modules beside it (rule 1)
WALLED_DIRS = CC.RATED_DIRS + ("research", "insights")
# display-only modules (rule 6): model/ never imports one
INSIGHTS_DIR = "insights"
# the store's file name as a string literal (a path built to read it directly)
STORE_LITERAL = re.compile(r"['\"]context_store\.json['\"]")
SIM_MODULE = "sim_build"
ALL_TIER = re.compile(r"\ball_tier\b")
# ADR-001 amendments 3 and 5: the rated history's lower-tier weight and mode (backtest.py)
LOWER_TIER_ADR = (0.25, "elo")


def _modules():
    """{module name: (folder, source)} over the code folders."""
    out = {}
    for d in paths.CODE_DIRS:
        for fn in sorted(os.listdir(os.path.join(paths.ROOT, d))):
            if fn.endswith(".py"):
                with open(os.path.join(paths.ROOT, d, fn), encoding="utf-8") as f:
                    out[fn[:-3]] = (d, f.read())
    return out


def _imports(src):
    names = set()
    for node in ast.walk(ast.parse(src)):
        if isinstance(node, ast.Import):
            names |= {a.name.split(".")[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module.split(".")[0])
        elif isinstance(node, ast.Call) and getattr(node.func, "id", "") == "__import__" and node.args \
                and isinstance(node.args[0], ast.Constant):
            names.add(str(node.args[0].value).split(".")[0])
    return names


def static_violations(modules=None):
    mods = _modules() if modules is None else modules
    ctx = {m for m, (d, _) in mods.items() if d == CONTEXT_DIR}
    insight = {m for m, (d, _) in mods.items() if d == INSIGHTS_DIR}
    bad = []
    for m, (d, src) in sorted(mods.items()):
        imp = _imports(src)
        if d in WALLED_DIRS and imp & ctx:
            bad.append(f"{d}/{m}.py imports the context plane ({', '.join(sorted(imp & ctx))})")
        if d == "model" and imp & insight:
            bad.append(f"{d}/{m}.py imports a display-only insights module ({', '.join(sorted(imp & insight))})")
        if d != CONTEXT_DIR and "context_api" in imp and m not in CC.SANCTIONED_CONSUMERS:
            bad.append(f"{d}/{m}.py imports context_api but is not a sanctioned consumer")
        if d != CONTEXT_DIR and "context_store" in imp and m not in CC.STORE_READERS:
            bad.append(f"{d}/{m}.py imports context_store (only the Context API reads the store)")
        if d != CONTEXT_DIR and m != "context_wall" and STORE_LITERAL.search(src):
            bad.append(f"{d}/{m}.py names data/context_store.json")
        if m != SIM_MODULE and SIM_MODULE in imp:
            bad.append(f"{d}/{m}.py imports {SIM_MODULE} (simulator output is never an input)")
        if m not in ("backtest", SIM_MODULE, "context_wall") and ALL_TIER.search(src):
            bad.append(f"{d}/{m}.py names the all-tier history (only viewer/{SIM_MODULE}.py may switch it on)")
    import backtest as bt
    if (bt.LOWER_TIER_ELO_WEIGHT, bt.LOWER_TIER_MODE) != LOWER_TIER_ADR:
        bad.append(f"backtest lower tier is weight {bt.LOWER_TIER_ELO_WEIGHT} / mode {bt.LOWER_TIER_MODE!r}, "
                   f"not ADR-001 amendment 3's {LOWER_TIER_ADR[0]} / {LOWER_TIER_ADR[1]!r}")
    return bad


# ---------------------------------------------------------------- mutation

def mutate_series(recs, rated_teams, seed=7, n_new=300):
    """Lower-tier style records with every winner flipped plus n_new synthetic
    series between rated teams (same fields as matches_lower.json)."""
    rnd = random.Random(seed)
    other = lambda r, w: r["team_b"] if w == r["team_a"] else r["team_a"]  # noqa: E731
    out = []
    for r in recs:
        r = dict(r, winner=other(r, r["winner"]),
                 maps=[dict(x, winner=other(r, x.get("winner"))) for x in r.get("maps") or []])
        out.append(r)
    teams = sorted(rated_teams)
    days = sorted({r["date"] for r in recs})[-120:] or ["2026-01-01"]
    for i in range(n_new):
        a, b = rnd.sample(teams, 2)
        out.append({"match_id": f"zz{i:010d}", "date": rnd.choice(days), "event": "Mutation Cup",
                    "team_a": a, "team_b": b, "winner": a, "best_of": 3,
                    "maps": [{"map": "Mirage", "winner": a}, {"map": "Nuke", "winner": a}],
                    "event_page": "Mutation Cup", "tier": "B", "kind": "main"})
    return out


def mutate_store(store, rated_teams, seed=7):
    """A context store (records as a list) with winners flipped, lineups
    replaced, environments rotated and synthetic records added."""
    rot = {"lan": "online", "online": "unknown", "unknown": "lan"}
    recs = []
    for r in store["records"]:
        a, b = r["teams"]
        w = b if r["winner"] == a else a
        recs.append(dict(r, winner=w, environment=rot[r["environment"]],
                         maps=[dict(x, winner=b if x.get("winner") == a else a) for x in r["maps"]],
                         lineups={t: {"players": [f"x{t}{k}" for k in range(5)], "source": "match"}
                                  for t in r["teams"]}))
    for m in mutate_series([], rated_teams, seed)[:200]:
        recs.append({"match_id": m["match_id"], "date": m["date"], "event": m["event"],
                     "event_page": m["event_page"], "tier": "B", "kind": "main", "environment": "lan",
                     "teams": [m["team_a"], m["team_b"]], "winner": m["winner"], "best_of": 3,
                     "maps": m["maps"], "lineups": {t: {"players": [], "source": "missing"}
                                                    for t in (m["team_a"], m["team_b"])},
                     "lineage": {"source_page": "Mutation Cup", "retrieved_at": None, "env_page": None, "rev": 1}})
    return dict(store, records=recs)


# ---------------------------------------------------------------- V1 end to end

# keys whose values are model output (a probability, a rating, a rank, a pick)
MODEL_KEYS = {"p_a", "p_b", "p_a_exact", "pick", "total_logodds", "raw_logodds", "series_probs",
              "series_probs_exact", "map_probs", "map_probs_exact", "confidence_interval", "scoreline",
              "scoreline_prob", "elo", "elo_a", "elo_b", "rating", "rating_a", "rating_b", "rank",
              "p", "prob", "win_p", "fav", "pred"}


def model_numbers(x, path="", out=None):
    """{path: value} for every MODEL_KEYS entry in a bundle tree."""
    out = {} if out is None else out
    if isinstance(x, dict):
        for k, v in x.items():
            p = f"{path}.{k}"
            if k in MODEL_KEYS:
                out[p] = json.dumps(v, sort_keys=True)
            model_numbers(v, p, out)
    elif isinstance(x, list):
        for i, v in enumerate(x):
            model_numbers(v, f"{path}[{i}]", out)
    return out


def bundle_isolation(tmp_dir):
    """Build the site data on the real files, then on a mutated context store.
    -> (number of model values compared, [paths that differ])"""
    import backtest as bt
    import build_viewer as bv
    import context_store as CS
    base = model_numbers(bv.build_data()[0])
    rated = {t for m in bt.load_matches() for t in (m["team_a"], m["team_b"])}
    spath = os.path.join(tmp_dir, "context_store.mutated.json")
    import context_ingest as CI
    st = CI.fresh_store()       # built from the committed sources (the store itself is in Postgres)
    st["records"] = sorted(st["records"].values(), key=lambda r: (r["date"], r["match_id"]))
    with open(spath, "w", encoding="utf-8") as f:
        json.dump(mutate_store(st, rated), f)
    saved = CS.STORE_PATH
    try:
        CS.STORE_PATH = spath
        got = model_numbers(bv.build_data()[0])
    finally:
        CS.STORE_PATH = saved
    diff = sorted(p for p in set(base) | set(got) if base.get(p) != got.get(p))
    return len(base), diff


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    bad = static_violations()
    for b in bad:
        print("WALL:", b)
    print(f"context wall, static: {'FAIL' if bad else 'pass'} ({len(bad)} violation(s))")
    rc = 1 if bad else 0
    if "--bundle" in argv:
        import tempfile
        with tempfile.TemporaryDirectory() as td:
            n, diff = bundle_isolation(td)
        for p in diff[:20]:
            print("CHANGED:", p)
        print(f"context wall, end to end: {'FAIL' if diff else 'pass'} "
              f"({n} model values compared, {len(diff)} changed under mutated context data)")
        rc = rc or (1 if diff or not n else 0)
    return rc


if __name__ == "__main__":
    sys.exit(main())
