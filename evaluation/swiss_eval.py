#!/usr/bin/env python3
"""
swiss_eval.py -- honest replay of model/swiss.py on past Majors (docs/major/simulation.md, Validation).

For every Swiss stage of the 2024-2026 Majors in the cache (13 stages: Copenhagen and Shanghai 2024
Opening / Elimination, Austin and Budapest 2025 and Cologne 2026 Stages 1-3):
  1. rules  Valve's pairing rules (swiss.pair_round) replayed on the real results: do they give the
            real round 2-5 pairings and the real playoff quarter-finals (final seeds)?
  2. probs  point-in-time engine calls at the stage's first day (backtest.Replay: days before it only),
            the calibration in force applied as the page applies it; the Major veto order
            (veto_format) is run beside the default to show whether it moves any series chance.
  3. sims   swiss.simulate_stage before the stage (round 1 drawn, nothing played) and after rounds
            1-3; P(3-0), P(0-3), P(advance) scored on what happened (Brier, log loss, against the
            base rates 2/16, 2/16, 8/16), calibration bins, team_sigma sensitivity.
  4. picks  the optimiser's sets (max expected, max P(5+)) vs naive sets (seeds; model favourites)
            scored on the real records; the predicted P(5+) against the real pass rate.
  5. exact  Monte Carlo vs closed forms: equal teams (records 1/8, 3/16, ...) and an 8-team, 2-win
            Swiss with unequal chances enumerated exactly (every result path, same pairing code).
Reads the cache only (data/matches.json, data/matches_lower.json, data/raw/pages); writes nothing,
prints a report. `--json PATH` also writes the numbers to PATH (scratch use); `--cal identity` replays
the raw engine instead of the calibration in force (sensitivity). ~6 min on one core.

Caveats printed with the report: the engine's weights were fitted on series up to 2025-10 (the
walk-forward's clean window starts 2025-10-08), so Copenhagen, Shanghai and Austin are in-sample for
the weights; the calibration in force was fitted on 2026-05..11 calls (Cologne inside its window).
Budapest 2025 is the cleanest stage set.
"""
import argparse
import json
import math
import os
import re
import sys
import time
from collections import Counter, defaultdict
from datetime import date

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402,F401  (puts every code folder on sys.path)
import backtest as bt  # noqa: E402
import calibration as CAL  # noqa: E402
import collect_liquipedia as C  # noqa: E402
import events as E  # noqa: E402
import lpfetch  # noqa: E402
import predictor as PR  # noqa: E402
import swiss as S  # noqa: E402

MAJORS = [   # (name, main page, [(stage page, rules)], playoff page)
    ("Copenhagen 2024", "PGL/2024/Copenhagen",
     [("PGL/2024/Copenhagen/Opening Stage", S.RULES_DEFAULT), ("PGL/2024/Copenhagen/Elimination Stage", S.RULES_DEFAULT)],
     "PGL/2024/Copenhagen/Playoff Stage"),
    ("Shanghai 2024", "Perfect World/Major/2024/Shanghai",
     [("Perfect World/Major/2024/Shanghai/Opening Stage", S.RULES_DEFAULT),
      ("Perfect World/Major/2024/Shanghai/Elimination Stage", S.RULES_DEFAULT)],
     "Perfect World/Major/2024/Shanghai/Playoff Stage"),
    ("Austin 2025", "BLAST/Major/2025/Austin",
     [("BLAST/Major/2025/Austin/Stage 1", S.RULES_DEFAULT), ("BLAST/Major/2025/Austin/Stage 2", S.RULES_DEFAULT),
      ("BLAST/Major/2025/Austin/Stage 3", S.RULES_DEFAULT)], "BLAST/Major/2025/Austin/Playoffs"),
    ("Budapest 2025", "StarLadder/2025/Major",
     [("StarLadder/2025/Major/Stage 1", S.RULES_DEFAULT), ("StarLadder/2025/Major/Stage 2", S.RULES_DEFAULT),
      ("StarLadder/2025/Major/Stage 3", S.RULES_DEFAULT)], "StarLadder/2025/Major/Playoffs"),
    ("Cologne 2026", "Intel Extreme Masters/2026/Cologne",
     [("Intel Extreme Masters/2026/Cologne/Stage 1", S.RULES_DEFAULT),
      ("Intel Extreme Masters/2026/Cologne/Stage 2", S.RULES_DEFAULT),
      ("Intel Extreme Masters/2026/Cologne/Stage 3", S.RULES_ALL_BO3)], "Intel Extreme Masters/2026/Cologne/Playoffs"),
]
MAJOR_VETO = {1: ["S_ban", "S_ban", "O_ban", "O_ban", "O_ban", "S_ban"],
              3: ["S_ban", "O_ban", "S_pick", "O_pick", "O_ban", "S_ban"]}


def _alias():
    alias = C.cached_aliases()
    for n in sorted(set(alias.values())):
        alias.setdefault(n.lower(), n)
    return alias


def _text(title):
    return lpfetch.wikitext([title], offline=True, strict=False).get(title) or ""


def _seeds(txt, alias):
    """Initial seeds in listing order: SwissTableLeague |teamN= or SwissStandings {{TeamOpponent|x|tiebreaker=}}."""
    m = re.search(r"\{\{SwissTable\w*(.*?)\n\}\}", txt, re.S)
    if m:
        ids = [v.strip() for _, v in sorted(re.findall(r"\|team(\d+)=([^|}\n]+)", m.group(1)), key=lambda x: int(x[0]))]
    else:
        m = re.search(r"\{\{SwissStandings(.*?)\n\}\}", txt, re.S)
        ids = [v.strip() for v in re.findall(r"\{\{TeamOpponent\|([^|}]+)\|tiebreaker=\d+\}\}", m.group(1) if m else "")]
    return [alias.get(i.lower(), alias.get(i, i)) for i in ids]


def load_stage(title, alias):
    txt = _text(title)
    teams = _seeds(txt, alias)
    ms = []
    for m in E.parse_matches(title, txt, alias):
        r = re.match(r"Round (\d)", m["stage"])
        if not r or not m["finished"]:
            continue
        ms.append({"round": int(r.group(1)), "t1": m["t1"], "t2": m["t2"], "bo": m["bo"], "day": m["day"],
                   "winner": m["t1"] if m["w1"] > m["w2"] else m["t2"]})
    r1 = {frozenset((m["t1"], m["t2"])) for m in ms if m["round"] == 1}
    ok = len(teams) == 16 and r1 == {frozenset((teams[k], teams[k + 8])) for k in range(8)}
    return {"title": title, "teams": teams, "matches": ms, "seeds_ok": ok,
            "day": min(m["day"] for m in ms if m["day"])}


def load_playoff_qf(title, alias, main_page=None):
    ms = E.parse_matches(title, _text(title), alias)
    if not ms and main_page:          # Copenhagen 2024 keeps its bracket on the main page
        ms = E.parse_matches(main_page, _text(main_page), alias)
    return [frozenset((m["t1"], m["t2"])) for m in ms if m.get("stage") == "Quarterfinals"
            or m.get("stage") == "Quarterfinal"]


def final_records(stage):
    w, l = Counter(), Counter()
    for m in stage["matches"]:
        w[m["winner"]] += 1
        l[m["t2"] if m["winner"] == m["t1"] else m["t1"]] += 1
    return {t: f"{w[t]}-{l[t]}" for t in stage["teams"]}


def rule_check(stage):
    """Replay the real results; compare each round's rule pairings and the final seed order."""
    teams, ix = stage["teams"], {t: i for i, t in enumerate(stage["teams"])}
    n = len(teams)
    w, l = [0] * n, [0] * n
    opp, played = [[] for _ in range(n)], [set() for _ in range(n)]
    rounds_ok, details = 0, []
    for r in range(1, 6):
        real = [m for m in stage["matches"] if m["round"] == r]
        alive = [t for t in range(n) if w[t] < 3 and l[t] < 3]
        mine = {frozenset(p) for p in S.pair_round(alive, r, w, l, opp, played)}
        got = {frozenset((ix[m["t1"]], ix[m["t2"]])) for m in real}
        bo_ok = all(m["bo"] == S._bo(stage["rules"], r, w[ix[m["t1"]]], l[ix[m["t1"]]], w[ix[m["t2"]]], l[ix[m["t2"]]])
                    for m in real)
        rounds_ok += mine == got
        details.append((r, mine == got, bo_ok))
        for m in real:
            a, b, win = ix[m["t1"]], ix[m["t2"]], ix[m["winner"]]
            los = b if win == a else a
            w[win] += 1
            l[los] += 1
            opp[a].append(b)
            opp[b].append(a)
            played[a].add(b)
            played[b].add(a)
    final = [teams[t] for t in S.seed_order(list(range(n)), w, l, opp) if w[t] >= 3]
    return rounds_ok, details, final


class Engine:
    """Point-in-time engine calls through one forward replay (stages in date order)."""

    def __init__(self, cal="in_force"):
        ms = sorted(bt.load_matches(), key=lambda m: m["date"])
        self.replay = bt.Replay(ms, bt.load_lower())
        self.cal = CAL.IDENTITY if cal == "identity" else CAL.in_force()
        self.veto_moves = Counter()

    def grid(self, teams, day, title, pool):
        self.replay.until(day)
        h = self.replay.h
        g = {}
        for i, a in enumerate(teams):
            for b in teams[i + 1:]:
                inp, _ = h.features({"team_a": a, "team_b": b, "date": day.isoformat(), "event_title": title})
                if pool and len(pool) >= 5 and pool != inp["map_pool"]:
                    inp["map_pool"] = pool
                    inp["veto_ev_a"] = h.veto_evidence(a, day, pool)
                    inp["veto_ev_b"] = h.veto_evidence(b, day, pool)
                res = PR.predict_match(inp)
                g[(a, b)] = {bo: CAL.apply(self.cal, res[k]) for bo, k in
                             ((1, "p_a_bo1_exact"), (3, "p_a_exact"), (5, "p_a_bo5_exact"))}
                if len(inp["map_pool"]) == 7:
                    for bo, k in ((1, "p_a_bo1_exact"), (3, "p_a_exact")):
                        alt = PR.predict_match(dict(inp, veto_format=MAJOR_VETO[bo]))
                        self.veto_moves["calls"] += 1
                        self.veto_moves["moved"] += abs(alt[k] - res[k]) > 1e-12
        return g


def prob_of(g):
    def mp(hi, lo, bo):
        return g[(hi, lo)][bo] if (hi, lo) in g else 1.0 - g[(lo, hi)][bo]
    return mp


def state_after(stage, k):
    """The stage as known after round k (k = 0: round 1 drawn, nothing played)."""
    ms = [dict(m) for m in stage["matches"] if m["round"] <= k]
    if k == 0:
        ms = [{"round": 1, "t1": m["t1"], "t2": m["t2"]} for m in stage["matches"] if m["round"] == 1]
    return {"teams": stage["teams"], "matches": ms}


def ll(p, y):
    p = min(max(p, 1e-6), 1 - 1e-6)
    return -(y * math.log(p) + (1 - y) * math.log(1 - p))


def naive_seed(stage):
    t = stage["teams"]
    return {"30": t[:2], "adv": t[2:8], "03": t[14:16]}


def naive_fav(stage, mp):
    t = stage["teams"]
    s = {a: sum(mp(a, b, 3) for b in t if b != a) for a in t}
    o = sorted(t, key=lambda a: -s[a])
    return {"30": o[:2], "adv": o[2:8], "03": o[14:16]}


def exact_mini(probs, seed=3, n=200000):
    """8 teams, 2 wins / 2 losses, chances p(i beats j) = probs[i][j]: exact record distribution by
    enumerating every result path through swiss's own pairing, vs swiss's Monte Carlo."""
    teams = [f"M{i}" for i in range(8)]
    rules = {"wins": 2, "losses": 2, "bo": 1, "playoff_bo": [3, 3, 5]}
    state = {"teams": teams, "matches": [{"round": 1, "t1": teams[k], "t2": teams[k + 4]} for k in range(4)]}
    mp = lambda a, b, bo: probs[teams.index(a)][teams.index(b)]  # noqa: E731
    prep = S.prepare(state, mp, rules)
    exact = [Counter() for _ in teams]

    def go(r, w, l, opp, played, pr):
        if r > S.max_rounds(rules):
            for t in range(8):
                exact[t][f"{w[t]}-{l[t]}"] += pr
            return
        ms = S._round_matches(prep, r, w, l, opp, played, None)
        if not ms:
            return go(r + 1, w, l, opp, played, pr)
        for code in range(1 << len(ms)):
            w2, l2, o2, p2, q = list(w), list(l), [list(x) for x in opp], [set(x) for x in played], pr
            for i, (hi, lo, _, bo) in enumerate(ms):
                hw = not (code >> i) & 1
                q *= prep["P"][1][hi][lo] if hw else 1 - prep["P"][1][hi][lo]
                win, los = (hi, lo) if hw else (lo, hi)
                w2[win] += 1
                l2[los] += 1
                o2[hi].append(lo)
                o2[lo].append(hi)
                p2[hi].add(lo)
                p2[lo].add(hi)
            go(r + 1, w2, l2, o2, p2, q)
    go(1, [0] * 8, [0] * 8, [[] for _ in range(8)], [set() for _ in range(8)], 1.0)
    run = S.simulate_stage(state, mp, n=n, seed=seed, rules=rules)
    gap = max(abs(run["teams"][t]["rec"].get(k, 0.0) - exact[t].get(k, 0.0)) for t in range(8)
              for k in ("2-0", "2-1", "1-2", "0-2"))
    return gap, sum(sum(c.values()) for c in exact) / 8


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=20000)
    ap.add_argument("--json", default=None)
    ap.add_argument("--cal", default="in_force", choices=("in_force", "identity"),
                    help="identity: the raw engine (sensitivity only; the page publishes the calibration in force)")
    args = ap.parse_args(argv)
    alias = _alias()
    eng = Engine(args.cal)
    rows = []                         # one per team-stage (pre-stage and after rounds)
    pk_rows = []
    rule_rows = []
    po_rows = []
    runtimes = []
    sig_rows = defaultdict(list)
    for name, main_page, stage_list, po_page in MAJORS:
        ib = E.infobox(_text(main_page), "Infobox league")
        pool = sorted({C.MAP_NORMALIZE.get(ib.get(f"map{i}", "").strip().lower(), ib.get(f"map{i}", "").strip())
                       for i in range(1, 12) if ib.get(f"map{i}", "").strip()})
        last_final = None
        for title, rules in stage_list:
            st = load_stage(title, alias)
            st["rules"] = rules
            if not st["seeds_ok"]:
                print(f"SKIP {title}: seeds do not match round 1", file=sys.stderr)
                continue
            ok, det, final = rule_check(st)
            rule_rows.append((title, ok, det))
            last_final = final
            day = date.fromisoformat(st["day"])
            g = eng.grid(st["teams"], day, title, pool)
            mp = prob_of(g)
            recs = final_records(st)
            for k in (0, 1, 2, 3):
                t0 = time.time()
                run = S.simulate_stage(state_after(st, k), mp, n=args.n if k == 0 else args.n // 2, seed=11 + k,
                                       rules=rules)
                if k == 0:
                    runtimes.append(time.time() - t0)
                for t in run["teams"]:
                    rows.append({"stage": title, "k": k, "team": t["team"], "rec": t["rec"], "adv": t["adv"],
                                 "real": recs[t["team"]]})
                if k == 0:
                    pe, _ = S.best_expected(run)
                    pt, info = S.best_threshold(run)
                    sets = {"model_expected": pe, "model_p5": pt, "naive_seed": naive_seed(st),
                            "naive_fav": naive_fav(st, mp)}
                    for key, ps in sets.items():
                        sc = S.score_picks(run, ps)
                        pk_rows.append({"stage": title, "set": key, "hits": S.score_actual(ps, recs),
                                        "exp": sc["expected"], "p5": sc["p_threshold"],
                                        "p5_holdout": info["holdout"] if key == "model_p5" else None})
            for sg in (0.25, 0.5):
                run = S.simulate_stage(state_after(st, 0), mp, n=args.n // 2, seed=99, rules=rules, team_sigma=sg)
                for t in run["teams"]:
                    sig_rows[sg].append({"rec": t["rec"], "adv": t["adv"], "real": recs[t["team"]]})
            print(f"done {title} ({len(g)} pairs, rules {ok}/5)", file=sys.stderr)
        if last_final:
            qf_real = set(load_playoff_qf(po_page, alias, main_page))
            s = last_final
            mine = {frozenset(p) for p in ((s[0], s[7]), (s[3], s[4]), (s[1], s[6]), (s[2], s[5]))}
            po_rows.append((name, mine == qf_real, len(qf_real)))

    out = {"rules": rule_rows, "playoff_qf": po_rows, "runtime_s": runtimes, "veto": dict(eng.veto_moves)}
    print("\n== 1. Valve pairing rules replayed on the real results")
    tot = sum(r[1] for r in rule_rows)
    print(f"rounds whose rule pairings equal the real ones: {tot} / {5 * len(rule_rows)}")
    for title, okc, det in rule_rows:
        bad = [f"R{r}{'' if p else ' pairs'}{'' if b else ' bo'}" for r, p, b in det if not (p and b)]
        print(f"  {title}: {okc}/5 {'; '.join(bad)}")
    print(f"playoff quarter-finals from the final Stage seeds: {sum(r[1] for r in po_rows)} / {len(po_rows)} "
          f"{[(r[0], r[1]) for r in po_rows]}")
    print("\n== 2. Major veto order vs the default (series chances BO1 / BO3)")
    print(f"calls compared {eng.veto_moves['calls']}, series chance moved in {eng.veto_moves['moved']}")

    print("\n== 3. Calibration (team-stage rows; base rates 2/16, 8/16, 2/16)")
    metrics = {}
    for k in (0, 1, 2, 3):
        rk = [r for r in rows if r["k"] == k]
        m = {}
        for key, base, f in (("3-0", 2 / 16, lambda r: r["rec"]["3-0"]), ("adv", 0.5, lambda r: r["adv"]),
                             ("0-3", 2 / 16, lambda r: r["rec"]["0-3"])):
            ys = [1.0 if (r["real"] == "3-0" if key == "3-0" else r["real"] == "0-3" if key == "0-3"
                          else int(r["real"][0]) == 3) else 0.0 for r in rk]
            ps = [f(r) for r in rk]
            if k:   # after round k some teams are already decided: base rate is not the honest baseline then
                base_ll = None
            else:
                base_ll = sum(ll(base, y) for y in ys) / len(ys)
            m[key] = {"n": len(ys), "brier": sum((p - y) ** 2 for p, y in zip(ps, ys)) / len(ys),
                      "ll": sum(ll(p, y) for p, y in zip(ps, ys)) / len(ys), "base_ll": base_ll,
                      "base_brier": sum((base - y) ** 2 for y in ys) / len(ys) if not k else None,
                      "mean_p": sum(ps) / len(ps), "rate": sum(ys) / len(ys)}
        metrics[k] = m
        print(f" after round {k}: " + "; ".join(
            f"{key} brier {v['brier']:.4f}" + (f" (base {v['base_brier']:.4f})" if v['base_brier'] is not None else "")
            + f" ll {v['ll']:.4f}" + (f" (base {v['base_ll']:.4f})" if v['base_ll'] is not None else "")
            for key, v in m.items()))
    rk = [r for r in rows if r["k"] == 0]
    bins = [(0, .2), (.2, .4), (.4, .6), (.6, .8), (.8, 1.01)]
    print(" P(advance) before the stage, by bin: " + "; ".join(
        f"[{a:.1f},{b:.1f}) n={len(x)} p={sum(r['adv'] for r in x) / len(x):.3f} real={sum(int(r['real'][0]) == 3 for r in x) / len(x):.3f}"
        for a, b in bins for x in [[r for r in rk if a <= r["adv"] < b]] if x))
    for key in ("3-0", "0-3"):
        bb = [(0, .1), (.1, .2), (.2, .3), (.3, 1.01)]
        print(f" P({key}) by bin: " + "; ".join(
            f"[{a:.1f},{b:.1f}) n={len(x)} p={sum(r['rec'][key] for r in x) / len(x):.3f} real={sum(r['real'] == key for r in x) / len(x):.3f}"
            for a, b in bb for x in [[r for r in rk if a <= r["rec"][key] < b]] if x))
    # exact-record calibration: mean log loss of the six-way record
    rl = sum(-math.log(max(r["rec"][r["real"]], 1e-6)) for r in rk) / len(rk)
    flat = -sum(p * math.log(p) for p in (1 / 8, 3 / 16, 3 / 16, 3 / 16, 3 / 16, 1 / 8))
    print(f" six-way record log loss {rl:.4f} (equal teams: {flat:.4f})")
    print(" team_sigma sensitivity (before the stage):")
    for sg in (0.0, 0.25, 0.5):
        rr = rk if sg == 0 else sig_rows[sg]
        line = []
        for key in ("3-0", "adv", "0-3"):
            ys = [1.0 if (r["real"] == key if key != "adv" else int(r["real"][0]) == 3) else 0.0 for r in rr]
            ps = [r["adv"] if key == "adv" else r["rec"][key] for r in rr]
            line.append(f"{key} ll {sum(ll(p, y) for p, y in zip(ps, ys)) / len(ys):.4f}")
        print(f"   sigma {sg}: " + "; ".join(line))
    out["metrics"] = metrics

    print("\n== 4. Pick'Em on the real records (10 picks, 5+ passes)")
    for key in ("model_expected", "model_p5", "naive_fav", "naive_seed"):
        x = [r for r in pk_rows if r["set"] == key]
        print(f"  {key:15s} mean hits {sum(r['hits'] for r in x) / len(x):.2f}  passed {sum(r['hits'] >= 5 for r in x)}/{len(x)}"
              f"  model E[hits] {sum(r['exp'] for r in x) / len(x):.2f}  model mean P(5+) {sum(r['p5'] for r in x) / len(x):.3f}"
              f"  per stage {[r['hits'] for r in x]}")
    x = [r for r in pk_rows if r["set"] == "model_p5"]
    print(f"  P(5+) of the model's set: search-free hold-out mean {sum(r['p5_holdout'] for r in x) / len(x):.3f}")
    out["pickem"] = pk_rows

    print("\n== 5. Monte Carlo vs closed form")
    run = S.simulate_stage({"teams": [f"T{i}" for i in range(16)],
                            "matches": [{"round": 1, "t1": f"T{k}", "t2": f"T{k + 8}"} for k in range(8)]},
                           lambda a, b, bo: 0.5, n=args.n, seed=5)
    ex = {"3-0": 1 / 8, "3-1": 3 / 16, "3-2": 3 / 16, "2-3": 3 / 16, "1-3": 3 / 16, "0-3": 1 / 8}
    g1 = max(abs(t["rec"][k] - ex[k]) for t in run["teams"] for k in S.RECORDS)
    import random
    rng = random.Random(4)
    pr = [[0.5] * 8 for _ in range(8)]
    st = [rng.gauss(0, 0.8) for _ in range(8)]
    for i in range(8):
        for j in range(8):
            if i != j:
                pr[i][j] = 1 / (1 + math.exp(st[j] - st[i]))
    g2, mass = exact_mini(pr)
    print(f"  equal teams, 16-team stage, n={args.n}: worst record gap {g1 * 100:.2f} pp (se ~0.24 pp)")
    print(f"  8-team 2-win Swiss, unequal chances, exact enumeration (mass {mass:.6f}) vs n=200,000: worst gap {g2 * 100:.2f} pp")
    print(f"\n== runtime: simulate_stage n={args.n}: median {sorted(runtimes)[len(runtimes) // 2]:.1f} s, max {max(runtimes):.1f} s")
    out["exact"] = {"equal_gap": g1, "mini_gap": g2}
    if args.json:
        with open(args.json, "w", encoding="utf-8") as f:
            json.dump(out, f, indent=1, default=str)
    return 0


if __name__ == "__main__":
    sys.exit(main())
