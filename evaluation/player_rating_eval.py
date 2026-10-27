#!/usr/bin/env python3
"""
player_rating_eval.py -- pre-registered walk-forward test of player ratings
learned from results (docs/research/player-ratings-2026-10-27.md; the
pre-registration, the pass bar and the results live there).

    P1  players alone:   p = p_pl (the rating's BO3 series probability)
    P2  players on Elo:  logit p = logit(p_elo) + w (logit(p_pl) - logit(p_elo)), w in [0, 1]
    P3  P2 gated:        the player term only where either five differs from its team's 30-day core

The rating (model/player_rating.py) is online, so every row's player strength
is point in time; its config (36-value grid) and w are chosen per fold on that
fold's training rows only. Rows and folds: ml_eval's (topsharp_eval.eval_rows
for the TOP flag). Slices: roster change (either five differs from that team's
previous five), TOP, inferred lineups. Secondary: maps. Leakage: inverting
results dated >= D leaves day-D strengths bit-identical under every config; a
leaky canary changes them. Descriptive: top-20 players, known roster events.

Prints a report; writes nothing to data/ or Neon.

USAGE (from the repo root):
    python evaluation/player_rating_eval.py               # full run
    python evaluation/player_rating_eval.py --no-leakage  # skip the leakage reruns
Stdlib only, deterministic (bootstrap and day sample seeded).
"""
import argparse
import copy
import math
import os
import random
import sys
from collections import Counter

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402,F401  (puts every code folder on sys.path)

import backtest as bt  # noqa: E402
import map_rounds  # noqa: E402
import ml_eval as me  # noqa: E402
import player_rating as PR  # noqa: E402
import topsharp_eval as ts  # noqa: E402

ALPHA = 0.05 / 3       # 98.33%: Bonferroni for three candidates
SEED = 20261027
CAL_PP = 3.0
CAL_MIN_N = 30
W_FLOOR = 1e-3
LEAK_DAYS = 10
CANDS = ("P1", "P2", "P3")


# ------------------------------------------------------------------ fitting
def golden(f, lo, hi, iters=60):
    g = (math.sqrt(5) - 1) / 2
    a, b = lo, hi
    c, d = b - g * (b - a), a + g * (b - a)
    fc, fd = f(c), f(d)
    for _ in range(iters):
        if fc < fd:
            b, d, fd = d, c, fc
            c = b - g * (b - a)
            fc = f(c)
        else:
            a, c, fc = c, d, fd
            d = a + g * (b - a)
            fd = f(d)
    x = (a + b) / 2
    best = min((f(lo), lo), (f(x), x), (f(hi), hi))
    return best[1]


def blend(pe, pp, w, on=True):
    if pp is None or not on:
        return pe
    return bt.sigmoid(bt.logit(pe) + w * (bt.logit(pp) - bt.logit(pe)))


def mean_ll(ps, ys):
    return sum(me.row_ll(p, y) for p, y in zip(ps, ys)) / len(ys)


def fit_w(pe, pp, ys, gate):
    def f(w):
        return mean_ll([blend(a, b, w, g) for a, b, g in zip(pe, pp, gate)], ys)
    w = golden(f, 0.0, 1.0)
    return w, f(w)


def choose(cand, tr, pe, pp_by_cfg, ys, gate):
    """(config index, w, training ll) for one candidate on training indexes tr."""
    best = None
    y = [ys[i] for i in tr]
    e = [pe[i] for i in tr]
    for k, pp in enumerate(pp_by_cfg):
        p = [pp[i] for i in tr]
        if cand == "P1":
            ll, w = mean_ll([b if b is not None else a for a, b in zip(e, p)], y), 1.0
        else:
            g = [gate[i] for i in tr] if cand == "P3" else [True] * len(tr)
            w, ll = fit_w(e, p, y, g)
        if best is None or ll < best[2] - 1e-15:
            best = (k, w, ll)
    return best


def predict(cand, k, w, te, pe, pp_by_cfg, gate):
    pp = pp_by_cfg[k]
    if cand == "P1":
        return [pp[i] if pp[i] is not None else pe[i] for i in te]
    return [blend(pe[i], pp[i], w, gate[i] if cand == "P3" else True) for i in te]


# ------------------------------------------------------------------ data
def setup():
    ev = ts.eval_rows()
    matches, valve, ovs, lpl, alias, store = PR.load_inputs()
    fv = PR.fives(matches, valve, ovs, lpl, alias)
    rounds = PR.rounds_of(map_rounds.build(matches))
    return ev, matches, valve, ovs, lpl, alias, store, fv, rounds


def flags(ev, matches, fv):
    """Per eval row: roster-change (vs previous five), gate (vs 30-day core), inferred."""
    tf = PR.team_fives(matches, fv)
    rc, gate, inferred, both = [], [], [], []
    for r in ev:
        m = r["match"]
        f = fv[m["match_id"]]
        c = g = False
        for side, team in (("a", m["team_a"]), ("b", m["team_b"])):
            five = f.get(side)
            if not five:
                continue
            prev = PR.previous_five(tf[team], m["date"])
            core = PR.core(tf[team], m["date"])
            c |= prev is not None and set(prev) != set(five)
            g |= core is not None and set(core) != set(five)
        rc.append(c)
        gate.append(g)
        inferred.append(any(f.get("src_" + s) not in (PR.SRC_VALVE, None) for s in "ab"))
        both.append(bool(f.get("a") and f.get("b")))
    return rc, gate, inferred, both


def coverage(matches, valve, store, fv, alias):
    known = PR.lp_ids(store)
    sides = Counter(r["src_" + s] for r in fv.values() for s in "ab")
    unresolved = Counter()
    for m in matches:
        r = fv[m["match_id"]]
        for s in "ab":
            if r.get(s):
                for p in r[s]:
                    if p not in known:
                        unresolved[p] += 1
    appearances = sum(5 for r in fv.values() for s in "ab" if r.get(s))
    return sides, unresolved, appearances


# ------------------------------------------------------------------ report helpers
def fmt_ci(d):
    return f"{d['delta']:+.4f} [{d['ci'][0]:+.4f}, {d['ci'][1]:+.4f}]"


def band_check(ps, ys, base_bands):
    out, ok = [], True
    base = {b["bucket"]: b for b in base_bands}
    for b in me.bands(ps, ys):
        if not b["n"]:
            continue
        scored = b["n"] >= CAL_MIN_N
        eb = base.get(b["bucket"])
        good = (not scored or abs(b["gap_pp"]) <= CAL_PP
                or (eb and eb["n"] and abs(b["gap_pp"]) <= abs(eb["gap_pp"])))
        ok &= bool(good)
        out.append((b["bucket"], b["n"], b["gap_pp"], scored, good))
    return ok, out


def run(args):
    ev, matches, valve, ovs, lpl, alias, store, fv, rounds = setup()
    ys = [me.label(r) for r in ev]
    pe = [r["meta"]["p_elo"] for r in ev]
    rc, gate, inferred, both = flags(ev, matches, fv)
    top = [bool(r["meta"]["top"]) for r in ev]

    # ratings under every config (one online pass each)
    pp_by_cfg, pm_by_cfg, snaps_by_cfg = [], [], []
    for cfg in PR.GRID:
        snaps, _ = PR.replay(matches, fv, rounds, cfg)
        snaps_by_cfg.append(snaps)
        sp = [PR.series_p(snaps[r["match"]["match_id"]], 3) for r in ev]
        pp_by_cfg.append([x[0] for x in sp])
        pm_by_cfg.append([x[1] for x in sp])

    folds = me.folds(ev)
    oof = {c: {} for c in CANDS}
    fits = {c: [] for c in CANDS}
    for start, end, tr, te in folds:
        assert max(ev[i]["match"]["date"] for i in tr) < min(ev[i]["match"]["date"] for i in te)
        for c in CANDS:
            k, w, ll = choose(c, tr, pe, pp_by_cfg, ys, gate)
            fits[c].append((start, len(tr), len(te), k, w))
            for i, p in zip(te, predict(c, k, w, te, pe, pp_by_cfg, gate)):
                oof[c][i] = p
    held = sorted(oof["P1"])
    yh = [ys[i] for i in held]
    eh = [pe[i] for i in held]
    elo_bands = me.bands(eh, yh)

    print(f"Held-out {ev[held[0]]['match']['date']}..{ev[held[-1]]['match']['date']}, {len(folds)} folds, "
          f"n={len(held)}; Elo-only log loss {me.log_loss(eh, yh):.4f}, Brier {me.brier(eh, yh):.4f}")
    sl = {"ALL": held, "RC": [i for i in held if rc[i]], "TOP": [i for i in held if top[i]],
          "INF": [i for i in held if inferred[i]], "GATE": [i for i in held if gate[i]],
          "NOFIVE": [i for i in held if not both[i]]}
    print("slices: " + ", ".join(f"{k} {len(v)}" for k, v in sl.items()))
    verdict = {}
    for c in CANDS:
        res = {}
        for name in ("ALL", "RC", "TOP", "INF"):
            ix = sl[name]
            res[name] = me.paired_ll([oof[c][i] for i in ix], [pe[i] for i in ix], [ys[i] for i in ix],
                                     alpha=ALPHA, seed=SEED)
        ph = [oof[c][i] for i in held]
        cal_ok, cal = band_check(ph, yh, elo_bands)
        w_up = sum(f[4] > W_FLOOR for f in fits[c])
        b1 = res["ALL"]["ci"][1] < 0
        b2 = res["RC"]["delta"] <= 0
        b4 = c == "P1" or w_up > len(fits[c]) / 2
        verdict[c] = b1 and b2 and cal_ok and b4
        print(f"\n{c}: ALL {fmt_ci(res['ALL'])}  ll {res['ALL']['ll_1']:.4f} vs {res['ALL']['ll_2']:.4f}; "
              f"Brier {me.brier(ph, yh):.4f}")
        print(f"    RC  {fmt_ci(res['RC'])}  n={res['RC']['n']}  ll {res['RC']['ll_1']:.4f} vs {res['RC']['ll_2']:.4f}")
        print(f"    TOP {fmt_ci(res['TOP'])}  n={res['TOP']['n']}  ll {res['TOP']['ll_1']:.4f} vs {res['TOP']['ll_2']:.4f}")
        print(f"    INF {fmt_ci(res['INF'])}  n={res['INF']['n']}")
        print("    bands: " + "; ".join(f"{b} n={n} {g:+.1f}{'' if ok else ' MISS'}{'' if s else ' (unscored)'}"
                                        for b, n, g, s, ok in cal))
        print(f"    B1 {b1}  B2 {b2}  B3 {cal_ok}  B4 {b4} (w above floor in {w_up}/{len(fits[c])} folds)"
              f"  -> {'PASS' if verdict[c] else 'FAIL'}")
        for start, ntr, nte, k, w in fits[c]:
            print(f"      fold {start}: train {ntr} test {nte}  cfg {PR.GRID[k]}  w {w:.3f}")
    print("\nElo-only bands: " + "; ".join(f"{b['bucket']} n={b['n']} {b['gap_pp']:+.1f}" for b in elo_bands if b["n"]))
    print(f"\nSTUDY: {'PASS' if any(verdict.values()) else 'FAIL'}  {verdict}")

    maps_secondary(ev, folds, pe, pm_by_cfg, gate, held)
    lastk = fits["P2"][-1][3]
    descriptive(ev, matches, fv, rounds, PR.GRID[lastk], snaps_by_cfg[lastk], store, alias, valve)
    lp_only(ev, matches, valve, ovs, lpl, alias, rounds, fits, held, pe, ys, gate)
    if not args.no_leakage:
        leakage(matches, valve, ovs, lpl, alias, rounds, ev, held)


def maps_secondary(ev, folds, pe, pm_by_cfg, gate, held):
    """Map rows of the eval series: rating map probability vs Elo's map probability."""
    rows = []   # (eval index, y, p_elo map)
    for i, r in enumerate(ev):
        m = r["match"]
        pme = bt.map_prob_from_series(pe[i], 3)
        for x in m.get("maps") or []:
            if x.get("winner") in (m["team_a"], m["team_b"]):
                rows.append((i, 1 if x["winner"] == m["team_a"] else 0, pme))
    ys = [y for _, y, _ in rows]
    pe_m = [p for _, _, p in rows]
    pm = [[byc[i] for i, _, _ in rows] for byc in pm_by_cfg]
    g = [gate[i] for i, _, _ in rows]
    oof = {c: {} for c in CANDS}
    for start, end, tr, te in folds:
        trs, tes = set(tr), set(te)
        trm = [j for j, (i, _, _) in enumerate(rows) if i in trs]
        tem = [j for j, (i, _, _) in enumerate(rows) if i in tes]
        for c in CANDS:
            k, w, _ = choose(c, trm, pe_m, pm, ys, g)
            for j, p in zip(tem, predict(c, k, w, tem, pe_m, pm, g)):
                oof[c][j] = p
    hm = sorted(oof["P1"])
    print(f"\nMaps (secondary, no verdict): n={len(hm)} maps; Elo map log loss "
          f"{me.log_loss([pe_m[j] for j in hm], [ys[j] for j in hm]):.4f}")
    for c in CANDS:
        d = me.paired_ll([oof[c][j] for j in hm], [pe_m[j] for j in hm], [ys[j] for j in hm], alpha=ALPHA, seed=SEED)
        print(f"  {c}: {fmt_ci(d)}  ll {d['ll_1']:.4f}")


def lp_only(ev, matches, valve, ovs, lpl, alias, rounds, fits, held, pe, ys, gate):
    """Descriptive: P2 with the predicted series' five from Liquipedia only (ratings
    still learned from the five who played); rows without a Liquipedia five use p_elo."""
    fv = PR.fives(matches, valve, ovs, lpl, alias)
    fv_lp = PR.fives(matches, {}, [], lpl, alias)
    oofp = {}
    for (start, ntr, nte, k, w), (_, _, tr, te) in zip(fits["P2"], me.folds(ev)):
        cfg = PR.GRID[k]
        r = PR.Ratings(cfg)
        # strengths of the Liquipedia five, ratings learned from fv
        snaps = {}
        for d, group in PR._by_day(matches):
            day = bt._d(d).toordinal()
            for m in group:
                f = fv_lp.get(m["match_id"]) or {}
                if f.get("a") and f.get("b"):
                    snaps[m["match_id"]] = r.strength(f["a"], day) + r.strength(f["b"], day)
            for m in group:
                PR.fold_in(r, m, fv, rounds, day)
        for i in te:
            s = snaps.get(ev[i]["match"]["match_id"])
            pp = PR.series_p(s, 3)[0] if s else None
            oofp[i] = blend(pe[i], pp, w)
    d = me.paired_ll([oofp[i] for i in held], [pe[i] for i in held], [ys[i] for i in held], alpha=ALPHA, seed=SEED)
    print(f"\nP2 with Liquipedia's pre-match five (descriptive, P2's per-fold config and w): ALL {fmt_ci(d)}")


# ------------------------------------------------------------------ descriptive
def descriptive(ev, matches, fv, rounds, cfg, snaps, store, alias, valve):
    _, r = PR.replay(matches, fv, rounds, cfg)
    series = Counter()
    team_of = {}
    for _, group in PR._by_day(matches):
        for m in group:
            f = fv[m["match_id"]]
            for s, t in (("a", m["team_a"]), ("b", m["team_b"])):
                for p in f.get(s) or ():
                    series[p] += 1
                    team_of[p] = t
    print(f"\nTop 20 players by rating mean after every map to date, config {cfg} (P2's last-fold choice):")
    for i, p in enumerate(sorted(r.mu, key=lambda p: (-r.mu[p], p))[:20], 1):
        print(f"  {i:2d}. {p:14s} {r.mu[p]:+.3f} (sd {math.sqrt(r.var[p]):.3f})  series {series[p]:3d}  "
              f"maps {r.n_maps[p]:3d}  last team {team_of[p]}")
    sides, unresolved, appearances = coverage(matches, valve, store, fv, alias)
    print(f"\nCoverage: series sides by lineup source {dict(sides)}; aliases {alias}")
    print(f"  unresolved ids (not among Liquipedia ids): {len(unresolved)} handles, "
          f"{sum(unresolved.values())} of {appearances} player-series: {dict(unresolved)}")

    # known roster events
    rows = ts.build_rows(matches, bt.load_lower(), bt.read_lower())
    elo = {}
    for x in rows:
        m = x["match"]
        elo[(m["match_id"], m["team_a"])] = x["meta"]["elo_a"]
        elo[(m["match_id"], m["team_b"])] = x["meta"]["elo_b"]
    final = bt.Replay(matches, bt.load_lower()).all().elo
    tf = PR.team_fives(matches, fv)
    by_team = {}
    for _, group in PR._by_day(matches):
        for m in group:
            for s, t in (("a", m["team_a"]), ("b", m["team_b"])):
                by_team.setdefault(t, []).append((m, s))

    def change_date(team):
        prev, last = None, None
        for d, f in tf.get(team, []):
            if prev is not None and set(f) != set(prev):
                last = d
            prev = f
        return last

    teams = [t for t in sorted(final, key=lambda t: (-final[t], t))[:10] if t != "Astralis"]
    chosen = sorted(teams, key=lambda t: (change_date(t) or "", t), reverse=True)[:3]
    events = [("Astralis", "2026-10-13")] + [(t, change_date(t)) for t in chosen]
    print("\nKnown roster events (team Elo vs the five's player strength):")
    for team, d in events:
        series_t = by_team.get(team, [])
        before = [(m, s) for m, s in series_t if m["date"] < d]
        after = [(m, s) for m, s in series_t if m["date"] >= d]
        print(f"  {team}, change dated {d} (final Elo {final.get(team, 0):.0f})")
        for tag, lst in (("last 3 before", before[-3:]), ("first 6 from", after[:6])):
            for m, s in lst:
                f = fv[m["match_id"]]
                o = "b" if s == "a" else "a"
                sn = snaps[m["match_id"]]
                ps, _ = PR.series_p(sn, m.get("best_of") or 3)
                st = sn[0] if s == "a" else sn[2]
                opp = m["team_b"] if s == "a" else m["team_a"]
                ea, eo = elo[(m["match_id"], team)], elo[(m["match_id"], opp)]
                pel = bt.elo_expected(ea, eo)
                pp = None if ps is None else (ps if s == "a" else 1 - ps)
                won = m["winner"] == team
                print(f"    {tag}: {m['date']} vs {opp:22s} BO{m.get('best_of')} five {','.join(f.get(s) or ())} "
                      f"[{f.get('src_' + s)}]  strength {st if st is None else round(st, 3)}  Elo {ea:.0f}  "
                      f"P(win) Elo {pel:.2f} players {'-' if pp is None else f'{pp:.2f}'}  {'W' if won else 'L'}")


# ------------------------------------------------------------------ leakage
def leakage(matches, valve, ovs, lpl, alias, rounds, ev, held):
    days = sorted(random.Random(SEED).sample(sorted({ev[i]["match"]["date"] for i in held}), LEAK_DAYS))
    print(f"\nLeakage check on {LEAK_DAYS} held-out days x {len(PR.GRID)} configs:")
    fv = PR.fives(matches, valve, ovs, lpl, alias)
    clean = [PR.replay(matches, fv, rounds, c)[0] for c in PR.GRID]
    leaky = [PR.replay(matches, fv, rounds, c, leaky=True)[0] for c in PR.GRID]
    ok_all, teeth = True, 0
    for d in days:
        mp = copy.deepcopy(matches)
        rp = copy.deepcopy(rounds)
        for m in mp:
            if m["date"] >= d:
                ts.flip(m)
                rp[m["match_id"]] = [None if x is None else (x[1], x[0]) for x in rp.get(m["match_id"], [])]
        fvp = PR.fives(mp, valve, ovs, lpl, alias)
        ids = [m["match_id"] for m in matches if m["date"] == d]
        same, changed, sides = True, 0, 0
        for k, c in enumerate(PR.GRID):
            cp = PR.replay(mp, fvp, rp, c)[0]
            lp = PR.replay(mp, fvp, rp, c, leaky=True)[0]
            same &= all(cp[i] == clean[k][i] for i in ids)
            changed += sum(lp[i] != leaky[k][i] for i in ids)
            sides += len(ids)
        ok_all &= same
        teeth += changed
        print(f"  {d}: {len(ids)} series; clean bit-identical under all configs: {same}; "
              f"leaky canary changed {changed} of {sides} series-config snapshots")
    print(f"  LEAKAGE: clean identical on all days {ok_all}; canary changed {teeth} (must be > 0)")


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-leakage", action="store_true")
    run(ap.parse_args(argv))


if __name__ == "__main__":
    main()
