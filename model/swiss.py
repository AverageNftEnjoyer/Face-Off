#!/usr/bin/env python3
"""
swiss.py -- the Major Swiss-stage simulator and Pick'Em optimiser (docs/major/simulation.md).

ONE ENGINE. Every match chance comes from the published model through `match_prob(hi, lo, best_of)`:
on the site that is the event's matchup grid (`grid_prob`: the bundle's DATA.epairs[<event>], the very
calls the page shows, BO1 = pf[0], BO3 = p, BO5 = pf[1], calibration in force). Nothing here rates a
team. `hi` is always the higher mid-stage seed (the team that chooses Team A / B in the Major veto), so
an engine that cares about who starts the veto can use it; the published grid does not (its series
chance does not depend on the veto, docs/major/simulation.md "Veto order").

VALVE RULES (ValveSoftware/counter-strike_rules_and_regs, major-supplemental-rulebook.md; the same text
since the 2024 Majors; docs/major/spec.md section 1)
  - 16 teams; three wins advance, three losses eliminate; teams play opponents of the same W-L record.
  - Round 1: seed 1 v 9, 2 v 10, ... 8 v 16.
  - Mid-stage seed (re-ranked before every round): W-L, then Difficulty Score (Buchholz: the sum of the
    current wins minus losses of every opponent faced in the stage), then initial seed.
  - Rounds 2 and 3: in each record group the highest seed plays the lowest seed available that does
    not make a rematch (with backtracking, so "available" never dead-ends a later pair).
  - Rounds 4 and 5 (groups of 6): the top-most row of the rulebook's 15-row table with no rematch
    (PRIORITY_6); every row rematching (never seen) falls back to row 1 and is counted.
  - Bo3 for advancement and elimination matches, Bo1 otherwise; Stage 3 of the 2025+ Majors is all
    Bo3. Taken from `rules["bo"]` (data), never hard-coded per event.
  - Final stage seed (feeds the next stage as seeds 9-16 and the playoffs): W-L, Difficulty, initial seed.
  - Playoffs: 1v8 and 4v5 (half A), 2v7 and 3v6 (half B), single elimination; QF / SF Bo3, final Bo5
    (rules["playoff_bo"]).

PICK'EM (rules are data, PICKEM_RULES; spec section 2): 2 x "3-0", 6 x "advances" (3-1 or 3-2 only),
  2 x "0-3", a team in one slot only, 5+ correct passes. Playoffs: 7 bracket winner picks.
  - best_expected: the set maximising expected correct picks (exact: a DP over the marginals).
  - best_threshold: the set maximising P(correct >= k) on the joint simulated outcomes (picks are
    correlated); bitset hill climbing with restarts on half the runs, P reported on the other half.
  - score_picks: any set: per-pick hit chance, expected correct, P(correct = j) for j = 0..10.

BROWSER FORMAT (stage_file): per stage one small JSON: marginals per team + a joint sample of
  SAMPLE_N simulated outcomes, 2 bits per team per run (class 0 = 3-0, 1 = 3-1/3-2, 2 = 2-3/1-3,
  3 = 0-3), base64. The page counts a visitor's hits exactly over the sample.

GROWTH  per stage, bounded: 16 teams, 5 rounds, SAMPLE_N x 4 bytes (5,000 -> 20 KB raw, ~27 KB base64);
  one file per stage, at most 4 per Major (3 Swiss stages + playoffs, the playoff sample 1 byte a run).
  Never grows with time, pairs or seasons; a new Major is new files. Runtime ~3-5 s per stage at
  n = 20,000 (stdlib, one core). Stdlib only, no network, no database, no write.
"""
import base64
import math
import os
import random
import sys
from collections import Counter, defaultdict

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402,F401  (puts every code folder on sys.path)

N_SIMS = 20000
SAMPLE_N = 5000          # runs shipped to the browser per stage (P(5+) standard error <= 0.71 pp)
RECORDS = ("3-0", "3-1", "3-2", "2-3", "1-3", "0-3")
CLASS_OF = {"3-0": 0, "3-1": 1, "3-2": 1, "2-3": 2, "1-3": 2, "0-3": 3}
CLASSES = ("3-0", "3-1/3-2", "2-3/1-3", "0-3")
RULES_DEFAULT = {"wins": 3, "losses": 3, "bo": {"default": 1, "decisive": 3}, "playoff_bo": [3, 3, 5]}
RULES_ALL_BO3 = {"wins": 3, "losses": 3, "bo": {"default": 3, "decisive": 3}, "playoff_bo": [3, 3, 5]}
PICKEM_RULES = {"slots": [{"key": "30", "n": 2, "hits": ["3-0"]},       # keys as major_data.PICKEM_RULES
                          {"key": "adv", "n": 6, "hits": ["3-1", "3-2"]},
                          {"key": "03", "n": 2, "hits": ["0-3"]}],
                "threshold": 5}
PLAYOFF_PICKEM = {"threshold": 5, "consistent": False}   # 7 picks; threshold unverified (spec)

# Valve's table for a 6-team record group (rounds 4 and 5), 1-based positions in mid-stage seed order
PRIORITY_6 = [
    ((1, 6), (2, 5), (3, 4)), ((1, 6), (2, 4), (3, 5)), ((1, 5), (2, 6), (3, 4)), ((1, 5), (2, 4), (3, 6)),
    ((1, 4), (2, 6), (3, 5)), ((1, 4), (2, 5), (3, 6)), ((1, 6), (2, 3), (4, 5)), ((1, 5), (2, 3), (4, 6)),
    ((1, 3), (2, 6), (4, 5)), ((1, 3), (2, 5), (4, 6)), ((1, 4), (2, 3), (5, 6)), ((1, 3), (2, 4), (5, 6)),
    ((1, 2), (3, 6), (4, 5)), ((1, 2), (3, 5), (4, 6)), ((1, 2), (3, 4), (5, 6)),
]


def _sg(x):
    return 1.0 / (1.0 + math.exp(-x)) if x >= 0 else math.exp(x) / (1.0 + math.exp(x))


def _lg(p):
    p = min(max(p, 1e-9), 1 - 1e-9)
    return math.log(p / (1.0 - p))


# ---- match chances from the published model -------------------------------------------------
def grid_prob(grid):
    """match_prob over an event's matchup grid {"A|B": pred} (DATA.epairs[<event>] / its pair shards):
    BO1 pf[0], BO3 p, BO5 pf[1], the page's own calibrated numbers. Missing pair -> KeyError."""
    def match_prob(hi, lo, best_of):
        pred = grid.get(f"{hi}|{lo}")
        flip = pred is None
        if flip:
            pred = grid[f"{lo}|{hi}"]
        p = {1: (pred.get("pf") or [None])[0], 3: pred.get("p"),
             5: (pred.get("pf") or [None, None])[1]}[best_of]
        if p is None:
            raise KeyError(f"{hi} v {lo}: no BO{best_of} chance")
        return 1.0 - p if flip else p
    return match_prob


# ---- the state -------------------------------------------------------------------------------
def _bo(rules, r, wa, la, wb, lb):
    b = rules.get("bo") or {}
    if isinstance(b, int):
        return b
    if any("-" in str(k) for k in b):   # the contract's table: Bo by the record both teams carry in
        return int(b.get(f"{wa}-{la}") or b.get(f"{wb}-{lb}") or 3)
    rr = (b.get("rounds") or {}).get(str(r)) or (b.get("rounds") or {}).get(r)
    if rr:
        return rr
    W, L = rules.get("wins", 3), rules.get("losses", 3)
    dec = wa == W - 1 or la == L - 1 or wb == W - 1 or lb == L - 1
    return b.get("decisive", 3) if dec else b.get("default", 1)


def prepare(state, match_prob, rules=None):
    """state = {"teams": [names, seed 1 first], "matches": [{"round", "t1", "t2", "winner"?, "bo"?}],
    "rules"?: RULES_*}. Matches with a winner are results; without one, fixed pairings still to play.
    -> the indexed form the simulator runs (probabilities looked up once per ordered pair and best-of)."""
    teams = list(state["teams"])
    if len(set(teams)) != len(teams):
        raise ValueError("duplicate team in the seed list")
    idx = {t: i for i, t in enumerate(teams)}
    rules = dict(RULES_DEFAULT, **(rules or state.get("rules") or {}))
    fixed = defaultdict(list)
    for m in state.get("matches") or []:
        r, a, b = int(m["round"]), m["t1"], m["t2"]
        if a not in idx or b not in idx:
            raise ValueError(f"round {r}: {a} v {b} is not in the stage")
        w = m.get("winner")
        if w is not None and w not in (a, b):
            raise ValueError(f"round {r}: winner {w} is not {a} or {b}")
        fixed[r].append((idx[a], idx[b], None if w is None else idx[w], m.get("bo")))
    for r, ms in fixed.items():
        seen = [t for a, b, _, _ in ms for t in (a, b)]
        if len(seen) != len(set(seen)):
            raise ValueError(f"round {r}: a team plays twice")
    n = len(teams)
    P = {bo: [[0.5] * n for _ in range(n)] for bo in (1, 3)}
    for bo in (1, 3):
        for i in range(n):
            for j in range(n):
                if i != j:
                    P[bo][i][j] = float(match_prob(teams[i], teams[j], bo))
    return {"teams": teams, "idx": idx, "rules": rules, "fixed": dict(fixed), "P": P, "n": n,
            "match_prob": match_prob}


# ---- pairing (Valve's rules) -----------------------------------------------------------------
def _difficulty(t, w, l, opp):
    return sum(w[o] - l[o] for o in opp[t])


def seed_order(teams, w, l, opp):
    """Teams (indices, initial seed = index order) in mid-stage seed order: W-L, Difficulty, seed."""
    return sorted(teams, key=lambda t: (-(w[t] - l[t]), -_difficulty(t, w, l, opp), t))


def _greedy(order, played):
    """Highest seed v the lowest seed available with no rematch, backtracking when a choice would
    strand a later pair. None when no rematch-free pairing exists."""
    if not order:
        return []
    top, rest = order[0], order[1:]
    for k in range(len(rest) - 1, -1, -1):
        c = rest[k]
        if c in played[top]:
            continue
        sub = _greedy(rest[:k] + rest[k + 1:], played)
        if sub is not None:
            return [(top, c)] + sub
    return None


def pair_group(order, r, played, stats=None):
    """Pairs [(hi, lo)] of one record group in mid-stage seed order for round r."""
    n = len(order)
    if r == 1:
        return [(order[k], order[k + n // 2]) for k in range(n // 2)]
    if r >= 4 and n == 6:
        for row in PRIORITY_6:
            if all(order[b - 1] not in played[order[a - 1]] for a, b in row):
                return [(order[a - 1], order[b - 1]) for a, b in row]
        if stats is not None:
            stats["forced_rematch"] += 1
        return [(order[a - 1], order[b - 1]) for a, b in PRIORITY_6[0]]
    if r >= 4 and stats is not None:
        stats["odd_group"] += 1        # not a 16-team stage shape: the round 2-3 rule is used
    out = _greedy(order, played)
    if out is None:
        if stats is not None:
            stats["forced_rematch"] += 1
        out = [(order[k], order[n - 1 - k]) for k in range(n // 2)]
    return out


def pair_round(alive, r, w, l, opp, played, stats=None):
    """Every pairing of round r among `alive` (indices), group by group, higher seed first."""
    groups = defaultdict(list)
    for t in alive:
        groups[(w[t], l[t])].append(t)
    out = []
    for key in sorted(groups, key=lambda k: (-k[0], k[1])):
        g = seed_order(groups[key], w, l, opp)
        if len(g) % 2:
            raise ValueError(f"round {r}: record group {key} has an odd number of teams")
        out += pair_group(g, r, played, stats)
    return out


def _round_matches(prep, r, w, l, opp, played, stats):
    """[(hi, lo, winner_or_None, bo)] for round r: the state's fixed pairings, the rest by the rules. A
    6-team group with some pairs already drawn takes the top-most table row that holds them."""
    W, L, rules = prep["rules"]["wins"], prep["rules"]["losses"], prep["rules"]
    alive = [t for t in range(prep["n"]) if w[t] < W and l[t] < L]
    out, busy, fixed_pairs = [], set(), set()
    for a, b, win, bo in prep["fixed"].get(r, []):
        if a in busy or b in busy or w[a] >= W or l[a] >= L or w[b] >= W or l[b] >= L:
            raise ValueError(f"round {r}: {prep['teams'][a]} v {prep['teams'][b]} is not a valid pairing")
        hi, lo = seed_order([a, b], w, l, opp)
        out.append((hi, lo, win, bo or _bo(rules, r, w[a], l[a], w[b], l[b])))
        busy |= {a, b}
        fixed_pairs.add(frozenset((a, b)))
    if len(busy) == len(alive):
        return out
    groups = defaultdict(list)
    for t in alive:
        groups[(w[t], l[t])].append(t)
    for key in sorted(groups, key=lambda k: (-k[0], k[1])):
        g = seed_order(groups[key], w, l, opp)
        rest = [t for t in g if t not in busy]
        if not rest:
            continue
        pairs = None
        if r >= 4 and len(g) == 6 and len(rest) < 6:
            for row in PRIORITY_6:
                ps = [frozenset((g[a - 1], g[b - 1])) for a, b in row]
                new = [p for p in ps if p not in fixed_pairs]
                if (all(p in fixed_pairs or not (p & busy) for p in ps) and len(new) * 2 == len(rest)
                        and all(not (set(p) & busy) and min(p) not in played[max(p)] for p in new)):
                    pairs = [tuple(seed_order(list(p), w, l, opp)) for p in new]
                    break
        if pairs is None:
            if len(rest) % 2:
                raise ValueError(f"round {r}: record group {key} has an odd number of unpaired teams")
            pairs = pair_group(rest, r, played, stats) if len(rest) == len(g) else                 (_greedy(rest, played) or [(rest[k], rest[-1 - k]) for k in range(len(rest) // 2)])
        for hi, lo in pairs:
            out.append((hi, lo, None, _bo(rules, r, w[hi], l[hi], w[lo], l[lo])))
    return out


def max_rounds(rules):
    return rules["wins"] + rules["losses"] - 1


# ---- one simulated stage ---------------------------------------------------------------------
def _play(prep, rng, z=None, log=None, stats=None):
    """One run of the rest of the stage -> (w, l, opp). `z` per-team logit shocks (team_sigma), `log`
    a callback(r, hi, lo, bo, hi_won) per match."""
    n, P = prep["n"], prep["P"]
    w, l = [0] * n, [0] * n
    opp = [[] for _ in range(n)]
    played = [set() for _ in range(n)]
    for r in range(1, max_rounds(prep["rules"]) + 1):
        ms = _round_matches(prep, r, w, l, opp, played, stats)
        if not ms:
            break
        res = []
        for hi, lo, win, bo in ms:
            if win is None:
                p = P[bo][hi][lo] if bo in P else prep["match_prob"](prep["teams"][hi], prep["teams"][lo], bo)
                if z is not None:
                    p = _sg(_lg(p) + z[hi] - z[lo])
                win = hi if rng.random() < p else lo
            res.append((hi, lo, win, bo))
        for hi, lo, win, bo in res:
            los = lo if win == hi else hi
            w[win] += 1
            l[los] += 1
            opp[hi].append(lo)
            opp[lo].append(hi)
            played[hi].add(lo)
            played[lo].add(hi)
            if log is not None:
                log(r, hi, lo, bo, win == hi)
    return w, l, opp


def _final_order(prep, w, l, opp):
    return seed_order(list(range(prep["n"])), w, l, opp)


def _qf_of(seeds):
    """Valve's quarter-finals from 8 teams in final-seed order: 1v8, 4v5 (half A), 2v7, 3v6 (half B)."""
    s = seeds
    return [(s[0], s[7]), (s[3], s[4]), (s[1], s[6]), (s[2], s[5])]


def _bracket(qf, rank, prob, rng, bo=(3, 3, 5), fixed=None):
    """Single elimination of 8: `qf` 4 pairs in bracket order (QF1, QF2 feed SF1; QF3, QF4 feed SF2),
    `rank(t)` lower = higher seed (who is `hi` for prob), `fixed` {frozenset pair: winner} played
    matches. -> (winners QF1..QF4, SF1, SF2, F; the 7-bit code: bit k set when the second team of
    match k won)."""
    def play(a, b, b_o):
        if fixed:
            x = fixed.get(frozenset((a, b)))
            if x is not None:
                return x
        hi, lo = (a, b) if rank(a) <= rank(b) else (b, a)
        return hi if rng.random() < prob(hi, lo, b_o) else lo
    win, code = [], 0
    for k, (a, b) in enumerate(qf):
        x = play(a, b, bo[0])
        win.append(x)
        code |= (x == b) << k
    for k, (a, b) in enumerate(((win[0], win[1]), (win[2], win[3]))):
        x = play(a, b, bo[1])
        win.append(x)
        code |= (x == b) << (4 + k)
    x = play(win[4], win[5], bo[2])
    win.append(x)
    code |= (x == win[5]) << 6
    return win, code


def _record(w, l):
    return f"{w}-{l}"


def simulate_stage(state, match_prob, n=N_SIMS, seed=None, team_sigma=0.0, playoffs=False, rules=None):
    """Play the rest of a Swiss stage n times. -> run dict (see docs/major/simulation.md):
    teams, per-team record chances, P(advance), expected record, per-round opponents, the playoff path
    when `playoffs` (the stage feeds the 8-team bracket), and the joint outcome classes for Pick'Em."""
    prep = prepare(state, match_prob, rules)
    rng = random.Random(seed if seed is not None else 20261123)
    T, W = prep["n"], prep["rules"]["wins"]
    rec = [Counter() for _ in range(T)]
    ew, el = [0] * T, [0] * T
    meet = defaultdict(Counter)                   # (r, team) -> opponent counts
    plays, bo3, wins_r = Counter(), Counter(), Counter()
    seedc = [Counter() for _ in range(T)]         # final seed position among the advancers
    po = [Counter() for _ in range(T)]            # playoff stage reached: 1 SF, 2 final, 3 champion
    classes = bytearray()
    stats = Counter()
    open_r = [r for r, ms in prep["fixed"].items() if any(x[2] is None for x in ms)]
    first = min(open_r) if open_r else max(prep["fixed"], default=0) + 1   # the first round not fully played

    def log(r, hi, lo, bo, hi_won):
        if r < first:
            return
        for t, o, won in ((hi, lo, hi_won), (lo, hi, not hi_won)):
            meet[(r, t)][o] += 1
            plays[(r, t)] += 1
            bo3[(r, t)] += bo == 3
            wins_r[(r, t)] += won

    pp = prep["P"]
    prob = lambda a, b, bo: pp[bo][a][b] if bo in pp else match_prob(prep["teams"][a], prep["teams"][b], bo)  # noqa: E731
    for _ in range(n):
        z = [rng.gauss(0.0, team_sigma) for _ in range(T)] if team_sigma else None
        w, l, opp = _play(prep, rng, z, log, stats)
        for t in range(T):
            rec[t][_record(w[t], l[t])] += 1
            ew[t] += w[t]
            el[t] += l[t]
            classes.append(CLASS_OF.get(_record(w[t], l[t]), 2))
        adv = [t for t in _final_order(prep, w, l, opp) if w[t] >= W]
        for k, t in enumerate(adv):
            seedc[t][k + 1] += 1
        if playoffs and len(adv) == 8:
            if z is not None:
                zz = z
                prob_z = lambda a, b, bo: _sg(_lg(prob(a, b, bo)) + zz[a] - zz[b])  # noqa: E731
            else:
                prob_z = prob
            win, _ = _bracket(_qf_of(adv), adv.index, prob_z, rng, tuple(prep["rules"]["playoff_bo"]))
            for t in win[:4]:
                po[t][1] += 1
            for t in win[4:6]:
                po[t][2] += 1
            po[win[6]][3] += 1
    teams = prep["teams"]
    out_teams = []
    for t in range(T):
        rc = {k: rec[t][k] / n for k in list(RECORDS) + sorted(set(rec[t]) - set(RECORDS))}
        row = {"team": teams[t], "seed": t + 1, "rec": rc,
               "adv": sum(v for k, v in rec[t].items() if int(k[0]) >= W) / n,
               "exp_w": ew[t] / n, "exp_l": el[t] / n,
               "final_seed": {k: v / n for k, v in sorted(seedc[t].items())}}
        if playoffs:
            row["playoffs"] = {"qf": row["adv"], "sf": po[t][1] / n, "final": po[t][2] / n, "win": po[t][3] / n}
        out_teams.append(row)
    rounds = {}
    for r in range(first, max_rounds(prep["rules"]) + 1):
        rr = {}
        for t in range(T):
            k = plays[(r, t)]
            if not k:
                continue
            rr[teams[t]] = {"play": k / n, "bo3": bo3[(r, t)] / k, "win": wins_r[(r, t)] / k,
                            "opp": [[teams[o], c / n] for o, c in meet[(r, t)].most_common()]}
        if rr:
            rounds[r] = rr
    return {"teams": out_teams, "rounds": rounds, "n": n, "seed": seed, "first_round": first,
            "names": teams, "classes": bytes(classes), "stats": dict(stats), "team_sigma": team_sigma,
            "rules": prep["rules"]}


# ---- playoffs as their own stage -------------------------------------------------------------
def simulate_playoffs(seeds, match_prob, n=N_SIMS, seed=None, results=None, bo=(3, 3, 5), qf=None):
    """The 8-team bracket. `seeds` final Stage 3 seed order (seed 1 first); `qf` the quarter-final pairs
    in bracket order when the data has them (else Valve's 1v8, 4v5 | 2v7, 3v6); `results` played
    matches [(team, team, winner)]. -> per-team P(SF), P(final), P(win) and one 7-bit code per run
    (bracket_winners decodes it) for the bracket picks."""
    names = list(seeds)
    ix = {t: i for i, t in enumerate(names)}
    q = [(ix[a], ix[b]) for a, b in qf] if qf else _qf_of(list(range(len(names))))
    fixed = _fixed_bracket(q, ix, results)
    cache = {}

    def prob(a, b, b_o):
        key = (a, b, b_o)
        if key not in cache:
            cache[key] = float(match_prob(names[a], names[b], b_o))
        return cache[key]

    rng = random.Random(seed if seed is not None else 20261210)
    codes = bytearray()
    reach = [Counter() for _ in names]
    for _ in range(n):
        win, code = _bracket(q, lambda t: t, prob, rng, bo, fixed)
        codes.append(code)
        for t in win[:4]:
            reach[t]["sf"] += 1
        for t in win[4:6]:
            reach[t]["final"] += 1
        reach[win[6]]["win"] += 1
    return {"teams": [{"team": names[t], "seed": t + 1, "sf": reach[t]["sf"] / n,
                       "final": reach[t]["final"] / n, "win": reach[t]["win"] / n} for t in range(len(names))],
            "n": n, "names": names, "qf": q, "codes": bytes(codes)}


def _fixed_bracket(q, ix, results):
    """Played bracket matches as {frozenset pair: winner}: from [(team, team, winner)] or from
    {match index: winner} (0-3 the quarter-finals in bracket order, 4 / 5 the semi-finals, 6 the final)."""
    if not results:
        return {}
    if isinstance(results, dict):
        win, out = {}, {}
        feeds = {4: (0, 1), 5: (2, 3), 6: (4, 5)}      # which matches' winners meet in match k
        for k in range(7):
            if k < 4:
                pair = q[k]
            else:
                a, b = feeds[k]
                if a not in win or b not in win:
                    continue
                pair = (win[a], win[b])
            w = results.get(k, results.get(str(k)))
            if w is not None:
                win[k] = ix[w]
                if ix[w] not in pair:
                    raise ValueError(f"bracket match {k}: {w} did not play it")
                out[frozenset(pair)] = ix[w]
        return out
    return {frozenset((ix[a], ix[b])): ix[w] for a, b, w in results}


def bracket_winners(code, qf=None):
    """7-bit code -> the winners (QF1..QF4, SF1, SF2, F) as indices into the seed list; the browser's
    decoder. `qf` the run's quarter-final pairs (default Valve's from seed order)."""
    qf = qf or _qf_of(list(range(8)))
    win = [qf[k][(code >> k) & 1] for k in range(4)]
    win.append((win[0], win[1])[(code >> 4) & 1])
    win.append((win[2], win[3])[(code >> 5) & 1])
    win.append((win[4], win[5])[(code >> 6) & 1])
    return win


# ---- the whole Major -------------------------------------------------------------------------
def simulate_event(stages, match_prob, n=10000, seed=None, rules=None, team_sigma=0.0, playoffs=None):
    """The rest of the Major in one run. `stages` in order: each {"state": stage state} (the stage is
    seeded, maybe under way) or {"invited": [8 names, pre-event order], "rules"?}: the invited teams are
    seeds 1-8 and the previous stage's 8 qualifiers seeds 9-16 in their final seed. The last stage feeds
    the playoffs (`playoffs` {"seeds", "qf", "results"} once the bracket is drawn).
    -> per team P(reach / advance from each stage), P(SF / final / champion)."""
    rng = random.Random(seed if seed is not None else 20261124)
    names = []
    for st in stages:
        for t in (st.get("state") or {}).get("teams", []) + st.get("invited", []):
            if t not in names:
                names.append(t)
    cache = {}

    def mp(a, b, bo):
        key = (a, b, bo)
        if key not in cache:
            cache[key] = float(match_prob(a, b, bo))
        return cache[key]
    preps = [prepare(st["state"], mp, st.get("rules") or rules) if st.get("state") else None for st in stages]
    pb = tuple((rules or RULES_DEFAULT).get("playoff_bo", (3, 3, 5)))
    po_qf = po_seeds = po_fixed = None
    if playoffs and playoffs.get("qf"):
        po_seeds = list(playoffs["seeds"])
        pix = {t: i for i, t in enumerate(po_seeds)}
        po_qf = [(pix[a], pix[b]) for a, b in playoffs["qf"]]
        po_fixed = {frozenset((pix[a], pix[b])): pix[w] for a, b, w in playoffs.get("results") or []}
        for t in po_seeds:
            if t not in names:
                names.append(t)
    reach = defaultdict(Counter)
    for _ in range(n):
        z = {t: rng.gauss(0.0, team_sigma) for t in names} if team_sigma else None
        prev = None
        for k, st in enumerate(stages):
            if preps[k] is not None:
                prep = preps[k]
            else:
                teams = list(st["invited"]) + prev
                prep = _prep_light(teams, mp, st.get("rules") or rules)
            zz = [z[t] for t in prep["teams"]] if z else None
            for t in prep["teams"]:
                reach[t][f"s{k + 1}"] += 1
            w, l, opp = _play(prep, rng, zz)
            W = prep["rules"]["wins"]
            prev = [prep["teams"][t] for t in _final_order(prep, w, l, opp) if w[t] >= W]
            for t in prev:
                reach[t][f"a{k + 1}"] += 1
        if po_qf:                      # the bracket is drawn: its pairs and results, not the projection
            prev = po_seeds
        if not prev or len(prev) != 8:
            continue
        pz = (lambda a, b, bo: _sg(_lg(mp(prev[a], prev[b], bo)) + z[prev[a]] - z[prev[b]])) if z else \
            (lambda a, b, bo: mp(prev[a], prev[b], bo))
        win, _ = _bracket(po_qf or _qf_of(list(range(8))), lambda t: t, pz, rng, pb, po_fixed)
        for t in win[:4]:
            reach[prev[t]]["sf"] += 1
        for t in win[4:6]:
            reach[prev[t]]["final"] += 1
        reach[prev[win[6]]]["win"] += 1
    keys = [f"{p}{k + 1}" for k in range(len(stages)) for p in ("s", "a")] + ["sf", "final", "win"]
    return {"n": n, "teams": {t: {k: reach[t][k] / n for k in keys} for t in names}}


def _prep_light(teams, mp, rules):
    """prepare() for a stage built inside a run (no state matches): lookups go through the cache."""
    rules = dict(RULES_DEFAULT, **(rules or {}))
    n = len(teams)
    P = {bo: [[mp(teams[i], teams[j], bo) if i != j else 0.5 for j in range(n)] for i in range(n)]
         for bo in (1, 3)}
    return {"teams": teams, "idx": {t: i for i, t in enumerate(teams)}, "rules": rules, "fixed": {},
            "P": P, "n": n, "match_prob": mp}


# ---- Pick'Em ---------------------------------------------------------------------------------
def norm_rules(rules=None):
    """Pick'Em rules in either spelling (this module's key / hits / threshold, or major_data's k / hit /
    challenge, also wrapped as {"swiss": ...}) -> {"slots": [{"key", "n", "hits"}], "threshold"}."""
    rules = rules or PICKEM_RULES
    if "swiss" in rules and "slots" not in rules:
        rules = rules["swiss"]
    slots = [{"key": str(x.get("key", x.get("k"))), "n": int(x["n"]), "hits": list(x.get("hits", x.get("hit")))}
             for x in rules["slots"]]
    th = rules.get("threshold", rules.get("challenge"))
    return {"slots": slots, "threshold": int(th if th is not None else 5)}


def _slot_classes(rules):
    rules = norm_rules(rules)
    out = []
    for s in rules["slots"]:
        cl = {CLASS_OF[h] for h in s["hits"]}
        cover = {r for r in RECORDS if CLASS_OF[r] in cl}
        if cover != set(s["hits"]):
            raise ValueError(f"slot {s['key']}: hits {s['hits']} split a sample class; the 2-bit sample "
                             "cannot score it (docs/major/simulation.md, format v2)")
        out.append(sorted(cl))
    return out


def marginals(run):
    """[[P(class 0..3)] per team] from the run's records."""
    return [[sum(t["rec"][r] for r in RECORDS if CLASS_OF[r] == c) for c in range(4)] for t in run["teams"]]


def best_expected(run, rules=PICKEM_RULES):
    """The pick set maximising expected correct picks: exact DP over teams x slot counts."""
    rules = norm_rules(rules)
    mg, sc = marginals(run), _slot_classes(rules)
    hit = [[sum(mg[t][c] for c in sc[k]) for k in range(len(sc))] for t in range(len(mg))]
    need = tuple(s["n"] for s in rules["slots"])
    best = {tuple(0 for _ in need): (0.0, ())}
    for t in range(len(mg)):
        nxt = dict(best)
        for used, (v, picks) in best.items():
            for k in range(len(need)):
                if used[k] < need[k]:
                    u = used[:k] + (used[k] + 1,) + used[k + 1:]
                    cand = (v + hit[t][k], picks + ((t, k),))
                    if u not in nxt or cand[0] > nxt[u][0]:
                        nxt[u] = cand
        best = nxt
    v, picks = best[need]
    return _as_picks(run, rules, picks), v


def _as_picks(run, rules, picks):
    out = {s["key"]: [] for s in rules["slots"]}
    for t, k in sorted(picks, key=lambda x: (x[1], x[0])):
        out[rules["slots"][k]["key"]].append(run["names"][t])
    return out


def _masks(run, rows):
    """Per team and class, a bitset over the runs in `rows`."""
    T, cl = len(run["names"]), run["classes"]
    bits = [[[] for _ in range(4)] for _ in range(T)]
    for j, s in enumerate(rows):
        base = s * T
        for t in range(T):
            bits[t][cl[base + t]].append(j)
    out = []
    for t in range(T):
        row = []
        for c in range(4):
            m = 0
            for j in bits[t][c]:
                m |= 1 << j
            row.append(m)
        out.append(row)
    return out


def _count_dist(hmasks, n_rows, max_k):
    """Bit-sliced counter over the pick hit masks -> [P(hits = j) for j in 0..max_k]."""
    full = (1 << n_rows) - 1
    nb = max(1, max_k.bit_length())
    c = [0] * nb
    for m in hmasks:
        carry = m
        for i in range(nb):
            c[i], carry = c[i] ^ carry, c[i] & carry
            if not carry:
                break
    out = []
    for j in range(max_k + 1):
        eq = full
        for i in range(nb):
            eq &= c[i] if (j >> i) & 1 else (full ^ c[i])
        out.append(eq.bit_count() / n_rows)
    return out


def _ge(hmasks, n_rows, k):
    full = (1 << n_rows) - 1
    nb = max(1, len(hmasks).bit_length())
    c = [0] * nb
    for m in hmasks:
        carry = m
        for i in range(nb):
            c[i], carry = c[i] ^ carry, c[i] & carry
            if not carry:
                break
    ge, eq = 0, full                  # count >= k, compared bit by bit from the top
    for i in range(nb - 1, -1, -1):
        if (k >> i) & 1:
            eq &= c[i]
        else:
            ge |= eq & c[i]
            eq &= full ^ c[i]
    return (ge | eq).bit_count()


def best_threshold(run, rules=PICKEM_RULES, k=None, restarts=12, seed=1):
    """The pick set maximising P(correct >= k) on the joint outcomes. Searched on the even runs, the
    chance reported on the odd runs (held out, so the search's luck is not in the number).
    -> (picks, {"search": P on the search half, "holdout": P on the other half, "k": k})."""
    rules = norm_rules(rules)
    k = rules["threshold"] if k is None else k
    sc, need = _slot_classes(rules), [s["n"] for s in rules["slots"]]
    n, T = run["n"], len(run["names"])
    rows_a, rows_b = list(range(0, n, 2)), list(range(1, n, 2))
    ma = _masks(run, rows_a)
    hm = [[_or(ma[t], sc[s]) for s in range(len(sc))] for t in range(T)]
    na = len(rows_a)
    exp_pick, _ = best_expected(run, rules)
    start0 = _from_picks(run, rules, exp_pick)
    rng = random.Random(seed)

    def val(assign):
        return _ge([hm[t][s] for t, s in assign], na, k)

    def climb(assign):
        cur = val(assign)
        while True:
            best, best_a = cur, None
            used = {t for t, _ in assign}
            for i, (t, s) in enumerate(assign):
                for u in range(T):
                    if u not in used:
                        a2 = assign[:i] + [(u, s)] + assign[i + 1:]
                        v = val(a2)
                        if v > best:
                            best, best_a = v, a2
                for j in range(i + 1, len(assign)):
                    u, s2 = assign[j]
                    if s2 != s:
                        a2 = list(assign)
                        a2[i], a2[j] = (u, s), (t, s2)
                        v = val(a2)
                        if v > best:
                            best, best_a = v, a2
            if best_a is None:
                return cur, assign
            cur, assign = best, best_a
    results = [climb(start0)]
    for _ in range(restarts):
        perm = rng.sample(range(T), sum(need))
        a, i = [], 0
        for s, c in enumerate(need):
            a += [(perm[i + j], s) for j in range(c)]
            i += c
        results.append(climb(a))
    v, assign = max(results, key=lambda x: x[0])
    agree = sum(1 for r in results if r[0] == v)
    mb = _masks(run, rows_b)
    hb = [_or(mb[t], sc[s]) for t, s in assign]
    picks = _as_picks(run, rules, assign)
    return picks, {"k": k, "search": v / na, "holdout": _ge(hb, len(rows_b), k) / len(rows_b),
                   "restarts_at_best": agree, "restarts": len(results)}


def _or(row, cls):
    m = 0
    for c in cls:
        m |= row[c]
    return m


def _from_picks(run, rules, picks):
    ix = {t: i for i, t in enumerate(run["names"])}
    out = []
    for s, slot in enumerate(rules["slots"]):
        got = picks.get(slot["key"], [])
        if len(got) != slot["n"]:
            raise ValueError(f"slot {slot['key']}: {len(got)} picks, need {slot['n']}")
        out += [(ix[t], s) for t in got]
    if len({t for t, _ in out}) != len(out):
        raise ValueError("a team is picked in two slots")
    return out


def score_picks(run, picks, rules=PICKEM_RULES):
    """Any pick set {"3-0": [...], "adv": [...], "0-3": [...]}: per-pick hit chance, expected correct,
    P(correct = j) and P(correct >= threshold) over the whole run."""
    rules = norm_rules(rules)
    assign = _from_picks(run, rules, picks)
    sc, mg = _slot_classes(rules), marginals(run)
    per = [{"team": run["names"][t], "slot": rules["slots"][s]["key"],
            "hit": sum(mg[t][c] for c in sc[s])} for t, s in assign]
    rows = list(range(run["n"]))
    m = _masks(run, rows)
    dist = _count_dist([_or(m[t], sc[s]) for t, s in assign], len(rows), len(assign))
    th = rules["threshold"]
    return {"picks": per, "expected": sum(p["hit"] for p in per), "dist": dist,
            "p_threshold": sum(dist[th:]), "threshold": th}


def score_actual(picks, records, rules=PICKEM_RULES):
    """Correct picks of a set given the stage's final records {team: "3-1"}."""
    rules = norm_rules(rules)
    out = 0
    for s in rules["slots"]:
        out += sum(1 for t in picks.get(s["key"], []) if records.get(t) in s["hits"])
    return out


def bracket_picks(po, threshold=None, consistent=False):
    """Playoff bracket picks over the joint codes, exhaustive (2,048 sets; 128 when every later pick
    must be one of the picker's earlier winners). -> best expected and best P(>= threshold)."""
    th = PLAYOFF_PICKEM["threshold"] if threshold is None else threshold
    codes, n = po["codes"], po["n"]
    qf = po.get("qf") or _qf_of(list(range(8)))
    wins = [bracket_winners(c, qf) for c in range(128)]
    cnt = Counter(codes)
    best_e, best_t = None, None
    for qmask in range(16):
        q = [qf[k][(qmask >> k) & 1] for k in range(4)]
        s1s = (q[0], q[1]) if consistent else qf[0] + qf[1]
        s2s = (q[2], q[3]) if consistent else qf[2] + qf[3]
        for a in s1s:
            for b in s2s:
                for f in ((a, b) if consistent else range(8)):
                    pk = q + [a, b, f]
                    e, ge = 0.0, 0
                    for c, k_ in cnt.items():
                        h = sum(1 for i in range(7) if wins[c][i] == pk[i])
                        e += h * k_
                        ge += k_ if h >= th else 0
                    if best_e is None or e > best_e[0]:
                        best_e = (e, pk)
                    if best_t is None or ge > best_t[0]:
                        best_t = (ge, pk)
    nm = po["names"]
    return {"expected": {"picks": [nm[x] for x in best_e[1]], "value": best_e[0] / n},
            "threshold": {"picks": [nm[x] for x in best_t[1]], "p": best_t[0] / n, "k": th}}


# ---- the page's lazy file --------------------------------------------------------------------
def pack_classes(run, n_sample=SAMPLE_N):
    """The first n_sample runs, 2 bits per team (team t in byte t // 4 of the run, bits 2(t % 4)),
    ceil(T / 4) bytes a run, base64."""
    T = len(run["names"])
    nb = (T + 3) // 4
    out = bytearray()
    cl = run["classes"]
    for s in range(min(n_sample, run["n"])):
        row = bytearray(nb)
        for t in range(T):
            row[t >> 2] |= cl[s * T + t] << (2 * (t & 3))
        out += row
    return base64.b64encode(bytes(out)).decode("ascii")


def unpack_classes(b64, n_teams):
    raw = base64.b64decode(b64)
    nb = (n_teams + 3) // 4
    return [[(raw[s * nb + (t >> 2)] >> (2 * (t & 3))) & 3 for t in range(n_teams)]
            for s in range(len(raw) // nb)]


def stage_file(run, rules=None, n_sample=SAMPLE_N, opp_top=4, places=4, suggest=True):
    """A simulate_stage result -> the stage's `sim` (data contract 4.1; docs/major/simulation.md, "Browser
    format"): rounded marginals, per-round opponents, the two suggested pick sets, the joint sample."""
    rules = norm_rules(rules)
    r = lambda x: round(x, places)  # noqa: E731
    keys = [x["key"] for x in rules["slots"]]
    out = {"v": 1, "kind": "swiss", "n": run["n"], "first_round": run["first_round"],
           "teams": {t["team"]: {"seed": t["seed"], "adv": r(t["adv"]),
                                 "rec": {k: r(t["rec"][k]) for k in RECORDS},
                                 "w": r(t["exp_w"]), "l": r(t["exp_l"]),
                                 **({"po": {k: r(t["playoffs"][k]) for k in ("sf", "final", "win")}}
                                    if "playoffs" in t else {})}
                     for t in run["teams"]},
           "rounds": {str(k): {tm: {"play": r(v["play"]), "bo3": r(v["bo3"]), "win": r(v["win"]),
                                    "opp": [[o, r(p)] for o, p in v["opp"][:opp_top]]}
                               for tm, v in rr.items()} for k, rr in run["rounds"].items()},
           "pickem": {"slots": rules["slots"], "k": rules["threshold"]},
           "sample": {"k": min(n_sample, run["n"]), "bits": 2, "classes": list(CLASSES),
                      "order": list(run["names"]), "enc": pack_classes(run, n_sample)},
           "pairing": run["stats"]}
    if suggest:
        pe, ve = best_expected(run, rules)
        pt, info = best_threshold(run, rules)
        se, st = score_picks(run, pe, rules), score_picks(run, pt, rules)
        out["pickem"]["best_ev"] = {**{k: pe[k] for k in keys}, "ev": r(ve), "p5": r(se["p_threshold"])}
        out["pickem"]["best_p5"] = {**{k: pt[k] for k in keys}, "ev": r(st["expected"]),
                                    "p5": r(info["holdout"]), "p5_search": r(info["search"])}
    return out


def bracket_file(po, rules=None, places=4):
    """A simulate_playoffs result -> the bracket stage's `sim`: per-team path, the sample (1 byte a run,
    the 7-bit code of bracket_winners over `qf`), the best bracket picks."""
    r = lambda x: round(x, places)  # noqa: E731
    th = (rules or {}).get("challenge", (rules or {}).get("threshold", PLAYOFF_PICKEM["threshold"]))
    th = th if isinstance(th, int) else PLAYOFF_PICKEM["threshold"]
    bp = bracket_picks(po, th)
    return {"v": 1, "kind": "bracket", "n": po["n"],
            "teams": {t["team"]: {"seed": t["seed"], "sf": r(t["sf"]), "final": r(t["final"]), "win": r(t["win"])}
                      for t in po["teams"]},
            "pickem": {"k": th, "best_ev": {"picks": bp["expected"]["picks"], "ev": r(bp["expected"]["value"])},
                       "best_p5": {"picks": bp["threshold"]["picks"], "p5": r(bp["threshold"]["p"])}},
            "sample": {"k": min(SAMPLE_N, po["n"]), "bits": 7, "order": po["names"],
                       "qf": [list(x) for x in po["qf"]],
                       "enc": base64.b64encode(po["codes"][:SAMPLE_N]).decode("ascii")}}


def main(argv=None):
    """Smoke run: a 16-team stage of equal teams (every record chance has a closed form)."""
    import time
    teams = [f"T{i}" for i in range(1, 17)]
    state = {"teams": teams, "matches": [{"round": 1, "t1": teams[k], "t2": teams[k + 8]} for k in range(8)]}
    t0 = time.time()
    run = simulate_stage(state, lambda a, b, bo: 0.5, n=N_SIMS, seed=1)
    exact = {"3-0": 1 / 8, "3-1": 3 / 16, "3-2": 3 / 16, "2-3": 3 / 16, "1-3": 3 / 16, "0-3": 1 / 8}
    gap = max(abs(t["rec"][k] - exact[k]) for t in run["teams"] for k in RECORDS)
    print(f"equal teams, n={run['n']}: worst record gap vs closed form {gap * 100:.2f} pp, "
          f"{time.time() - t0:.1f} s, pairing stats {run['stats']}")
    return 0 if gap < 0.02 else 1


if __name__ == "__main__":
    sys.exit(main())
