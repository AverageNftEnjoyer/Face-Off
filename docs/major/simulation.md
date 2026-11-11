# The Major Swiss simulator and Pick'Em optimiser

`model/swiss.py` (SIM agent, 2026-11-11), validated by `evaluation/swiss_eval.py`. It is used by
`viewer/major_data.py` (DATA agent, docs/major/data-contract.md) and read by the page through the Major
lazy files (FRONTEND). Rules and product come from docs/major/spec.md.

## One engine

The simulator does not rate any team. Every match chance is the published model's own number, passed
in as `match_prob(hi, lo, best_of)`:

- On the site this is the event's matchup grid (`DATA.epairs[<event>]`, the calls the page shows).
  `swiss.grid_prob(grid)` reads it: BO1 is `pf[0]`, BO3 is `p` and BO5 is `pf[1]`, all with the
  calibration in force.
- `viewer/major_data.prob_fn` uses the match's own call when the match is scheduled, and the grid
  otherwise.
- `hi` is always the higher mid-stage seed: the team that chooses to be Team A or B in the Major veto.

Matches in a stage are drawn independently, given those chances. Correlation between picks comes from
the bracket itself: who meets whom, Bo1 against Bo3, and records feeding the pairings.

### Veto order (owner question: use the Major's order in the Major simulator?)

Major veto (rulebook):

- BO1: A bans 2, B bans 3, A bans 1.
- BO3: A ban, B ban, A pick, B pick, B ban, A ban.

The engine's default orders differ. `predict_match` already takes a `veto_format` input, so
`evaluation/swiss_eval.py` re-ran every past-Major pair both ways: 3,120 BO1 and BO3 calls, with the
higher seed as A.

**The series chance moved in 0 of 3,120 calls.** In the engine:

- the BO1 win chance is the flat map chance ("the BO1 win chance stays the flat q");
- the BO3 chance comes from the series model;
- the veto (and `veto_format`) shapes only which maps are played and the score split.

Advancement, records and Pick'Em depend only on series winners. So the Major order changes no number
the simulator produces. The back-test is therefore "not worse" trivially (it is identical), and the
simulator keeps the published grid as it is. Every published prediction stays byte-identical.

If a later engine makes the series chance depend on the veto, `match_prob(hi, lo, bo)` already tells it
which team holds the A / B choice.

## Rules implemented (sources)

Source: Valve, `ValveSoftware/counter-strike_rules_and_regs`, `major-supplemental-rulebook.md`. The
Swiss text has been the same since the 2024 Majors (versions of 2024-03-21, 2024-05-30, 2025-01-03 and
current, checked). The rules are also in docs/major/spec.md, section 1.

| Rule | Implementation |
|---|---|
| 16 teams; 3 wins advance, 3 losses eliminate; play opponents with the same W-L | `pair_round` groups by (w, l). `rules["wins"]` / `rules["losses"]` (also used for a 2-win test stage) |
| Round 1: 1v9, 2v10, ..., 8v16 | `pair_group`, r = 1 (used only when the state has no round 1) |
| Mid-stage seed: W-L, then Difficulty Score, then initial seed | `seed_order`. Difficulty = the sum of (wins - losses) of every opponent faced, at pairing time |
| Rounds 2-3: highest seed v the lowest available seed with no rematch | `_greedy` with backtracking: a choice that would strand a later pair is undone |
| Rounds 4-5 (groups of 6): top-most row of the 15-row table with no rematch | `PRIORITY_6`. If every row rematches, row 1 is used and counted in `stats["forced_rematch"]` (0 in every run so far) |
| Some pairs of a round already drawn | They are kept, and the rest of the group is completed. A 6-group takes the top-most table row that holds the drawn pairs. Checked: 273 of 273 partial rounds of the past stages complete to the real pairings |
| Bo1 / Bo3 | Taken from the rule table, never hard-coded: `rules["bo"]` is either `{"default", "decisive"}` (decisive = either team on 2 wins or 2 losses) or the contract's table by record (`{"0-0": 1, ..., "2-2": 3}`). A match's own `bo` in the state wins |
| Final stage seed (next stage seeds 9-16, playoffs) | `seed_order` on the final records: W-L, Difficulty, initial seed |
| Playoffs: 1v8, 4v5 (half A), 2v7, 3v6 (half B); single elimination; QF / SF Bo3, final Bo5 | `_qf_of`, `_bracket`. The data's drawn quarter-finals override the rule. The third-place match is not simulated (no pick depends on it) |

Pick'Em (spec section 2; `major_data.PICKEM_RULES`; unverified for Singapore until Valve publishes):

- each Swiss stage: 2 x "3-0", 6 x "advances" (3-1 or 3-2 only; a 3-0 does not count), 2 x "0-3";
- a team sits in one slot only;
- 5 or more correct passes;
- playoffs: 7 bracket winner picks (4 QF, 2 SF, 1 final).

Rules are data: `norm_rules` reads either spelling (`key` / `hits` / `threshold`, or the contract's
`k` / `hit` / `challenge`).

## Interface for the DATA agent (what `viewer/major_data.py` calls)

```python
import swiss
state = {"teams": [names, seed 1 first],              # 16
         "matches": [{"round": 1, "t1": a, "t2": b, "bo": 1, "winner": a}, ...],   # no winner = still to play
         "rules": {"wins": 3, "losses": 3, "bo": {"default": 1, "decisive": 3}}}   # or the record table
run = swiss.simulate_stage(state, prob, n=20000, seed=<int>, rules=state["rules"], playoffs=False)
sim = swiss.stage_file(run)             # the stage's lazy-file "sim" (format below)
po  = swiss.simulate_playoffs(seeds8, prob, n=20000, seed=<int>, results={k: winner} | [(a, b, w)], qf=None)
bf  = swiss.bracket_file(po)            # bracket "sim" with the best bracket picks + 1-byte-a-run sample
ev  = swiss.simulate_event([{"state": s1, "rules": r}, {"invited": [8 names], "rules": r}, ...],
                           prob, n=10000, seed=<int>, playoffs={"seeds", "qf", "results"} | None)
```

- `prob(a, b, bo)` gives P(a beats b). It is called with the higher seed first. It must be defined for
  `bo` 1 and 3 on every ordered pair of the stage (5 for the final).
- A finished match must carry its winner. Matches with a `t1` / `t2` of `None` are left out by the
  caller.
- `simulate_stage(..., playoffs=True)` (Stage 3) adds each team's playoff path.
- Seed rule: the same input and seed give the same output, byte for byte.
- `simulate_stage` raw result: `teams` (a list in seed order), each with:
  - `rec` {"3-0" .. "0-3"};
  - `adv`, `exp_w`, `exp_l`;
  - `final_seed` {position among the 8 qualifiers: P};
  - `playoffs` {qf, sf, final, win} when asked.

  It also carries `rounds` {r: {team: {play, bo3, win, opp: [[opponent, P(meet)], ...]}}} for every
  round not yet fully played, plus `first_round`, `names`, `classes` (bytes, one class per team per
  run) and `stats`.
- `simulate_playoffs(results=...)` takes `{match index: winner}` (0-3 QF in bracket order, 4-5 SF,
  6 final) or a list of `(team, team, winner)`.
- Note for DATA: data-contract.md section 4 still describes `simulate_stage(stage_object, prob)`. The
  code (`major_data.stage_sim`, `playoff_sim`, `event_sim`) adapts the 3.2 objects itself and calls
  the functions above. Please align the contract text with that, or tell SIM to add object-level
  wrappers. `major_data.playoff_sim` can switch to `swiss.bracket_file(po)` to get the best bracket
  picks.

Runtime (one core, stdlib):

- `simulate_stage` at n = 20,000: median 5.9 s, max 6.7 s (with the evaluation running alongside; about
  4.5 s alone).
- `best_threshold`: 0.3 s.
- `simulate_playoffs` at 20,000: 0.14 s.
- `simulate_event` at 10,000 (Stage 1 to champion): 8 s.

Building the Singapore Major (Stage 1 and the event) adds about 20 s to the bundle step. Finished
stages are skipped.

## Browser format (FRONTEND): the stage's `sim`

`swiss.stage_file(run)` returns a JSON-able dict with floats at 4 decimals. Singapore Stage 1 today is
42.7 KB (22 KB gzip); 26.7 KB of that is the sample.

```
{"v": 1, "kind": "swiss", "n": 20000, "first_round": 1,
 "teams": {"PARIVISION": {"seed": 2, "adv": 0.745,
                          "rec": {"3-0": 0.25, "3-1": .., "3-2": .., "2-3": .., "1-3": .., "0-3": 0.046},
                          "w": 2.56, "l": 1.2,                     // expected wins / losses
                          "po": {"sf": .., "final": .., "win": ..}}},   // Stage 3 only
 "rounds": {"2": {"HEROIC": {"play": 1.0, "bo3": 0.0, "win": 0.576,     // P(plays round r), P(it is a Bo3 | plays), P(wins it | plays)
                             "opp": [["Chinggis Warriors", 0.18], ...]}}},   // top 4 opponents, P(meet)
 "pickem": {"slots": [{"key": "30", "n": 2, "hits": ["3-0"]}, {"key": "adv", "n": 6, "hits": ["3-1", "3-2"]},
                      {"key": "03", "n": 2, "hits": ["0-3"]}], "k": 5,
            "best_ev": {"30": [..2], "adv": [..6], "03": [..2], "ev": 3.40, "p5": 0.216},
            "best_p5": {"30": [..], "adv": [..], "03": [..], "ev": 3.39, "p5": 0.221, "p5_search": 0.215}},
 "sample": {"k": 5000, "bits": 2, "classes": ["3-0", "3-1/3-2", "2-3/1-3", "0-3"],
            "order": [16 names, seed order], "enc": "<base64>"},
 "pairing": {}}                                                    // forced_rematch / odd_group counts (normally empty)
```

**Scoring a visitor's set in the browser:**

1. Decode `enc` (base64) to bytes. Each run is `ceil(16 / 4) = 4` bytes.
2. The class of team `t` (its index in `order`) in run `s` is
   `(bytes[4*s + (t >> 2)] >> (2 * (t & 3))) & 3`.
3. A pick hits when the class is one of its slot's hit classes:
   - 3-0 -> class 0;
   - advances -> class 1;
   - 0-3 -> class 3.
4. Count hits per run. The share of runs with `>= k` hits is P(5+), and the histogram is the 0-10
   distribution.
5. Per-pick hit chance and expected correct use the `rec` marginals (from all 20,000 runs).

5,000 runs are about 5 ms of JavaScript, so the score can update on every pick change. Standard error:
at most 0.71 pp on P(5+).

**Suggested sets:**

- `best_ev`: the set with the highest expected correct. It is exact (a DP over teams and slot counts).
- `best_p5`: the set with the highest P(5+). Picks are correlated, so it is searched on the joint runs:
  - bitset hill climbing (moves: replace a team, swap two picks across slots), from the `best_ev` set
    plus 12 random starts;
  - the search runs on the even runs and `p5` is reported on the odd runs, so the search's luck is not
    in the number (`p5_search` is the in-sample value).
- Owner decision: everything is free during the Major, so both sets and the sample are public.

**Bracket stage** (`swiss.bracket_file(po)`):

- `teams` {team: {seed, sf, final, win}};
- `pickem` {k, best_ev {picks: 7 names in the order QF1..QF4, SF1, SF2, F; ev}, best_p5 {picks, p5}}:
  exhaustive over all 2,048 pick sets;
- `sample` {k, bits: 7, order, qf, enc}: one byte per run. Bit j is set when the second team of match
  j won. Matches 0-3 are the `qf` pairs in bracket order, 4 is SF1 (winners of 0 and 1), 5 is SF2
  (winners of 2 and 3), 6 is the final. `swiss.bracket_winners(code, qf)` is the reference decoder.

**Growth:** per stage and bounded. 16 teams, 5 rounds, a 5,000-run sample at 4 bytes a run (1 byte for
the bracket). That is one file per stage, at most 4 per Major. It never grows with time, pairs or
seasons. A new Major means new files, and old Majors' finished stages are not simulated.

**Format version:** `v: 1`, 2 bits a team. A Pick'Em rule that splits 3-1 from 3-2 cannot be scored
from the 2-bit sample (`_slot_classes` raises). That would need format v2 with 3 bits a team (~40 KB).

## Validation (`python evaluation/swiss_eval.py`, 2026-11-11)

**Setup:**

- 13 Swiss stages:
  - Copenhagen 2024 and Shanghai 2024: Opening and Elimination stages;
  - Austin 2025, Budapest 2025 and Cologne 2026: Stages 1-3.
- 208 team-stages, 429 series.
- Seeds come from each stage page's Swiss table, checked against round 1 (i v i+8) on every stage.
- Engine calls are point in time at the stage's first day (`backtest.Replay`: earlier days only), with
  the calibration in force applied as the page applies it.
- Stage 3 of Austin and Budapest was Bo1 for non-decisive matches. Cologne's Stage 3 was all Bo3, as
  Singapore's will be.

**Caveats:**

- The engine's weights were fitted on series up to about 2025-10 (the walk-forward's clean window
  starts 2025-10-08). So Copenhagen, Shanghai and Austin are in-sample for the weights.
- The calibration in force (Platt a = 0.83) was fitted on 2026-05..11 calls, with Cologne inside that
  window.
- Budapest 2025 is the cleanest set.
- 13 stages is a small sample. Every Pick'Em difference below is inside the noise: the standard
  deviation of one stage's hits is about 1.4.

### 1. Rules

| Check | Result |
|---|---|
| Rule pairings vs the real pairings, rounds 1-5 of 13 stages | **65 / 65** |
| Bo1 / Bo3 by record vs the real Bo of every series | 429 / 429 (Stage 3 tables as above) |
| Partial rounds (k of a round's pairs given, the rest by the rules) | 273 / 273 |
| Playoff quarter-finals from the final Stage seeds (W-L, Difficulty, seed; 1v8, 4v5, 2v7, 3v6) | **5 / 5** Majors |
| Forced rematches | 0 |

### 2. Monte Carlo vs closed form

| Case | Result |
|---|---|
| 16 equal teams (closed form 3-0 1/8, 3-1 3/16, 3-2 3/16, 2-3 3/16, 1-3 3/16, 0-3 1/8), n = 20,000 | worst gap 0.60 pp over 96 outcomes (standard error ~0.23 pp) |
| 8-team 2-win Swiss with unequal chances, every result path enumerated exactly through the same pairing code, vs n = 200,000 | worst gap 0.19 pp (probability mass 1.000000) |
| `best_threshold` hill climb vs exhaustive search over the top-7 / top-10 candidates (Singapore Stage 1 and a Stage 3 field) | same optimum both times; 13 / 13 restarts reached it |

### 3. Calibration (before the stage = Pick'Em lock; n = 20,000 per stage)

| Outcome | Brier (base rate) | log loss (base rate) |
|---|---|---|
| P(3-0), base 2/16 | 0.0979 (0.1094) | 0.3287 (0.3768) |
| P(advance), base 8/16 | 0.2105 (0.2500) | 0.6089 (0.6931) |
| P(0-3), base 2/16 | 0.1002 (0.1094) | 0.3320 (0.3768) |
| Six-way record | | 1.6554 (equal teams 1.7753) |

By bin, before the stage (mean forecast / observed rate, n):

- **P(advance):**
  - 0.30 / 0.23 (62);
  - 0.49 / 0.56 (80);
  - 0.70 / 0.65 (51);
  - 0.85 / 0.92 (12).
- **P(3-0):**
  - 0.06 / 0.06 (106);
  - 0.14 / 0.09 (64);
  - 0.24 / 0.38 (29);
  - 0.34 / 0.33 (9).
- **P(0-3):**
  - 0.06 / 0.05 (88);
  - 0.15 / 0.15 (82);
  - 0.23 / 0.28 (36).

Within the noise of 13 stages, with a hint that the favourites' 3-0 chances are too low. Live
re-simulation sharpens as results come in:

| | P(advance) Brier | P(advance) log loss |
|---|---|---|
| before the stage | 0.2105 | 0.6089 |
| after round 1 | 0.2004 | 0.5831 |
| after round 2 | 0.1823 | 0.5349 |
| after round 3 | 0.1526 | 0.4469 |

**Team-strength shock.** `team_sigma` is a per-team logit shock per run, to widen the tails. It is
not better:

| sigma | 3-0 log loss | advance log loss | 0-3 log loss |
|---|---|---|---|
| 0 | 0.3287 | 0.6089 | 0.3320 |
| 0.25 | 0.3296 | 0.6086 | 0.3337 |
| 0.5 | 0.3319 | 0.6123 | 0.3350 |

The default stays 0, which is the one-engine number.

**Raw engine vs calibration in force** (`--cal identity`). The raw engine is slightly better on
every measure before the stage:

| | 3-0 log loss | advance log loss | 0-3 log loss | six-way |
|---|---|---|---|---|
| raw engine | 0.3256 | 0.6082 | 0.3277 | 1.6499 |
| calibration in force | 0.3287 | 0.6089 | 0.3320 | 1.6554 |

The calibration's shrink (Platt a = 0.83, fitted on all 2026 calls) makes Major favourites a little
too timid. The page publishes the calibrated calls, and the simulator uses them (one engine). A
Major-specific calibration would be a change to the published model and goes through the champion /
challenger gate, not this module.

### 4. Pick'Em on the real records (10 picks, 5+ passes)

| Set | mean hits | stages passed (5+) | model's own E[hits] | model's mean P(5+) |
|---|---|---|---|---|
| model, max expected (`best_ev`) | 4.46 | 6 / 13 | 3.74 | 0.292 |
| model, max P(5+) (`best_p5`) | 4.31 | 6 / 13 | 3.73 | 0.294 (hold-out 0.294) |
| favourites (model's average Bo3 chance against the field: top 2 -> 3-0, next 6 -> advance, bottom 2 -> 0-3) | 4.31 | 7 / 13 | 3.71 | 0.284 |
| seeds (1-2 -> 3-0, 3-8 -> advance, 15-16 -> 0-3) | 4.38 | 5 / 13 | 3.40 | 0.215 |

Per stage (model max expected): 3, 4, 4, 5, 5, 2, 6, 4, 4, 5, 5, 7, 4.

Per stage, plainly. Diagnostic run with seed 11 and the calibration in force; the pass counts move by
±1 with the seed, because near-tied picks swap. "P5" is the model's P(5+) for that set.

| Stage | model set: hits (P5) | seed set: hits (P5) |
|---|---|---|
| Copenhagen 2024 Opening | 3 (0.34) | 3 (0.29) |
| Copenhagen 2024 Elimination | 4 (0.32) | **6** (0.26) |
| Shanghai 2024 Opening | 4 (0.29) | 3 (0.24) |
| Shanghai 2024 Elimination | **5** (0.30) | **5** (0.25) |
| Austin 2025 Stage 1 | **5** (0.19) | **6** (0.13) |
| Austin 2025 Stage 2 | 2 (0.22) | 3 (0.11) |
| Austin 2025 Stage 3 | **6** (0.36) | 3 (0.32) |
| Budapest 2025 Stage 1 | 4 (0.25) | **6** (0.21) |
| Budapest 2025 Stage 2 | 4 (0.22) | 4 (0.09) |
| Budapest 2025 Stage 3 | **5** (0.36) | 4 (0.30) |
| Cologne 2026 Stage 1 | **5** (0.28) | 4 (0.15) |
| Cologne 2026 Stage 2 | **7** (0.30) | **7** (0.23) |
| Cologne 2026 Stage 3 | 4 (0.38) | 3 (0.22) |
| **Passed** | **6 / 13** (mean P5 0.29: about 3.8 expected) | **5 / 13** (mean P5 0.21: about 2.8 expected) |

**Why the model's P(5+) is below the realised rate.** Hits by slot, model sets over 13 stages
(expected / real):

| Slot | calibration in force | raw engine |
|---|---|---|
| 3-0 | 6.9 / **11** | 7.7 / 10 |
| advance | 35.5 / 40 | 36.9 / 41 |
| 0-3 | 6.3 / 7 | 6.9 / 7 |

So the shortfall is in the per-pick marginals, mostly the 3-0 picks (favourites swept more often than
forecast). It is not in the joint sample: P(5+) from the sample matches the closed forms (section 2)
and is consistent with E[hits] in every stage.

About a third of the gap is the calibration shrink. The raw engine gives mean P5 0.35 against 0.29.
The rest is +1.5 to 2 standard errors on 130 picks: suggestive, not established.

The Stage 1 "6.1%" in the FRONTEND's screenshots came from a throwaway Elo function. With the
published calls, Singapore Stage 1's best set is at **21.6% to 22.1%**.

Read honestly:

1. **No method beats another beyond noise.** With a hits standard deviation of ~1.4 per stage, the
   standard error of a 13-stage mean is ~0.4.
2. **Real hits ran above the model's expectation** (4.46 against 3.74), and passes above its P(5+)
   (6 of 13 against ~3.8). That points to the same underconfidence as the 3-0 bins. It is a 1.5 to
   2 standard error effect, not established.
3. **The max-P(5+) set is almost always the max-expected set or one swap from it.** On Singapore
   Stage 1 the gain is 0.2 pp (21.6% to 21.8%); on a Stage 3 field it is 0. The two answers to the
   spec's "(a) vs (b)" are nearly the same in practice. The page can say so instead of presenting two
   very different sets.

### 5. Today's numbers (Singapore Stage 1, grid of 2026-11-11, n = 20,000)

- PARIVISION: P(3-0) 25.0%, P(advance) 74.5%.
- Eternal Fire: P(3-0) 24.2%, P(advance) 73.1%.
- BC.Game Esports: P(0-3) 21.8%.
- `best_ev`:
  - 3-0: PARIVISION, Eternal Fire;
  - advance: NiP, HEROIC, FaZe, Liquid, 9z, Imperial;
  - 0-3: BC.Game, FlyQuest;
  - expected correct 3.40, P(5+) 21.6%.
- `best_p5`: M80 in place of 9z, P(5+) 22.1% on held-out runs.

A coin-flip P(5+) is low for every set (about 1 in 5 in Stage 1, about 2 in 5 in an all-Bo3 Stage 3
of strong teams). The page should show it as such.

## Not modelled / open

- **Cross-stage coin outlook** (P(Silver / Gold / Diamond)): not built. The coin's points per level
  are unverified (spec), and viewer-pass challenges add points the model cannot see. Each stage's
  picks are also made at a different time, with the next stage's field unknown. A number would rest
  on assumptions, so the page shows per-stage P(5+) only.
- **Finished stages** (Cologne) carry `sim: null` in the build: `major_data` skips finished stages and
  events by design. To show Cologne's back-tested pre-stage odds on the page (owner Q7), DATA would run
  `simulate_stage` on the stage cut to round 1 (`state_after(st, 0)` in `evaluation/swiss_eval.py`)
  over that event's point-in-time grid, which `build_data` computes at the event's start.

- Live map state: a series in progress is treated as unplayed. Its live map score is not used.
- No team-strength correlation beyond the published chances (see `team_sigma`).
- The third-place match is not simulated.
- The playoff Pick'Em threshold and consistency rule are unverified (spec).
  `bracket_picks(consistent=True)` restricts the search to the 128 self-consistent brackets.
- No `checks/` guard yet. `python model/swiss.py` is a 6-second smoke test (equal teams vs the closed
  form). A build guard on the rule replay could be added to `checks/` if wanted.
