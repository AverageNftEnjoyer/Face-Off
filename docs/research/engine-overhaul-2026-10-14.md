# Engine overhaul (2026-10-14): nothing beats Elo-only

**Status: closed, negative result. Nothing shipped; no weights changed.** Findings kept from the
local branch `engine-overhaul` (commits `fea148a` pre-registration, `318e9c1` result), closed
2026-10-26 without merging. The code (`overhaul_eval.py`, `overhaul_proof.py`) and raw numbers
(`data/overhaul_report.json`, `data/overhaul_proof.json`) were not kept: this page is the record.
The evaluation was pre-registered in `overhaul_eval.py` before its first run, branched from
`acd0ac6`, and used `evaluation/walkforward.py`'s rows and folds (BO3, both teams with 5 or more
prior series, expanding window, 91-day blocks from eval row 400; each candidate fitted as
`logit p = logit(Elo) + w x` with an L2 penalty, one candidate at a time against Elo-only;
pass = log-loss CI below zero overall and top-tier, calibration within 3 pp).

**What it means now:**
- The model stays Elo-led; extra factors (form, head-to-head, map depth) are context for readers,
  not signal. The veto factor is measurably harmful, which is why `w_veto` stays 0.
- Open leads, each needing its own pre-registered test: top-tier sharpening (section 7, item 1),
  deep-run hangover with more seasons (item 2), player data (item 3, a sourcing decision).
- Related: [stage4-preflight-2026-10-25.md](stage4-preflight-2026-10-25.md) (Candidate A, player
  form, stopped for the same missing data).

## Bottom line

**Nothing beats Elo-only.** Fourteen candidates were tested one at a time against it, with the same walk-forward folds and the pre-registered bar:

- **No candidate passed.** None got a log-loss CI below zero, overall or on top-tier-vs-top-tier.
- **Disagreements with Elo are wrong more often than right.** Every model that ever picks against Elo, including the shipped engine, is right on only about a third of those calls.
- **The engine's knowledge did not grow.** It knows nothing new it can prove. What this work adds is a measured list of what does *not* help, so nobody retries it.

No weights changed and nothing ships. `map_shape`, the BO3 frozen fields and the probability are untouched.

## 1. Baseline, reproduced first

| Run | n | Elo-only | Refitted engine | Shipped engine (clean window) |
|---|---|---|---|---|
| Commit `7d6d8e9` (the brief's numbers) | 1,134 | **0.6104** | **0.6163** | 0.6128 vs Elo 0.6143 |
| Commit `acd0ac6` (this branch) | 1,266 | **0.6156** | **0.6219** | 0.6246 vs Elo 0.6235 |

- **Exact match:** the brief's 0.6104 vs 0.6163 reproduces exactly.
- **Correction to the brief:** 0.6163 is *worse* than Elo-only, not "nothing". The six non-Elo factors, refitted walk-forward, raise log loss.
- **Current data:** the shipped engine is also slightly worse than Elo-only on the clean window. Neither difference is significant.

## 2. Results, one candidate at a time

Each row shows the log-loss change against Elo-only (negative is better), with 97.5% paired-bootstrap CIs.

- **Rows:** ALL = 1,266 held-out BO3s; TOP = 799 matches between two top-20 teams.
- **Underdog column:** the candidate's calls against the Elo favourite, shown as hits / calls.

| Candidate | ALL | TOP | Underdog calls | Calibration |
|---|---|---|---|---|
| H1 within-event form | −0.0001 [−0.0025, +0.0025] | +0.0018 [−0.0017, +0.0059] | 6 / 18 | ok |
| H1b recent residual (14 d) | +0.0004 [−0.0005, +0.0014] | +0.0010 [−0.0003, +0.0023] | 3 / 11 | TOP fails |
| H2 persistent Elo residual | +0.0001 [−0.0024, +0.0027] | +0.0011 [−0.0023, +0.0044] | 11 / 31 | TOP fails |
| H2b residual vs similar opponents | −0.0003 [−0.0017, +0.0011] | −0.0006 [−0.0025, +0.0012] | 1 / 10 | TOP fails |
| H4 recency / margin rating | +0.0024 [−0.0020, +0.0070] | +0.0023 [−0.0033, +0.0080] | 22 / 63 | ok |
| H5 CUSUM break detector | +0.0005 [−0.0012, +0.0020] | +0.0002 [−0.0019, +0.0025] | 3 / 20 | TOP fails |
| H6/7 map-level residuals | +0.0000 [−0.0012, +0.0013] | +0.0001 [−0.0014, +0.0017] | 5 / 15 | TOP fails |
| H8 schedule load (7 d) | +0.0005 [−0.0010, +0.0020] | +0.0000 [−0.0020, +0.0021] | 4 / 15 | ok |
| H8b deep-run hangover | −0.0018 [−0.0060, +0.0023] | −0.0011 [−0.0075, +0.0049] | 5 / 13 | TOP fails |
| Existing: 30-day form | +0.0010 [−0.0002, +0.0023] | +0.0006 [−0.0010, +0.0023] | 6 / 16 | TOP fails |
| Existing: last 5 | +0.0006 [−0.0006, +0.0019] | +0.0004 [−0.0011, +0.0021] | 4 / 15 | TOP fails |
| Existing: head-to-head | +0.0003 [−0.0009, +0.0015] | −0.0006 [−0.0022, +0.0011] | 2 / 9 | TOP fails |
| **Existing: veto** | **+0.0012 [+0.0004, +0.0020]** | +0.0008 [−0.0000, +0.0017] | 2 / 10 | TOP fails |
| Existing: map depth | −0.0000 [−0.0014, +0.0014] | +0.0003 [−0.0014, +0.0021] | 8 / 23 | TOP fails |

- **Leakage:** for every new feature, inverting every result dated on or after D left all day-D features bit-identical on 10 sampled days. A leaky variant (day D folded in first) changed 39 rows, so the test has teeth. The existing factors are covered by `leakage_check.py`.
- **Multiplicity:** 14 candidates at 97.5% each. Even a lone marginal pass would have been weak evidence, and there was none.

### "TOP fails" is a property of Elo, not the candidates

Elo-only *itself* misses the ±3pp rule on top-tier matches:

| Favourite's stated chance | n | Gap, ALL | n | Gap, TOP |
|---|---|---|---|---|
| 50–60% | 482 | +3.0pp | 304 | **+5.2pp** |
| 60–70% | 377 | −0.9pp | 255 | −1.7pp |
| 70–80% | 243 | +1.0pp | 157 | **+4.2pp** |
| 80–90% | 132 | +1.2pp | 72 | +0.7pp |

Between two top-20 teams, the Elo favourite wins *more* often than Elo says, by about 5 points in the coin-flip band. That is the one systematic Elo error this work found (see Follow-ups). It also means the TOP calibration requirement cannot be met by any additive term on top of the current Elo.

## 3. Falsification log (every hypothesis killed)

**H1, within-event form vs expectation.**
- **Tried:** each team's sum of (result − Elo expectation) over its earlier series at the same event.
- **Measured:** −0.0001 overall [−0.0025, +0.0025], +0.0018 on top-tier.
- **Telling detail:** the fitted weight came out *negative* in 7 of 8 folds (down to −0.21). A team beating its rating early in an event does slightly *worse* than Elo expects afterwards.
- **Why it failed:** this is regression to the mean, the opposite of the "Elo lags" hypothesis. Elo already updates after every series in an event (K = 32), so the lag the brief expected isn't there.
- **H1b**, the decayed 14-day variant across events, behaves the same (+0.0004).

**H2, Elo residuals.**
- **Tried:** a team's shrunk mean residual over its last 40 series, plus a "against whom" version using only past opponents of similar strength.
- **Measured:** +0.0001 and −0.0003.
- **Underdog calls:** 11 of 31 right, and 1 of 10 for the bracket version.
- **Why it failed:** residuals don't persist, so a team that beat its rating last month is not likely to keep doing it. The "against whom" split leaves too few series per team to carry a signal. Style matchups (anti-eco discipline and so on) would need round-level data the pipeline doesn't have.

**H3, player-level form with star concentration.**
- **Killed on data, not built.** The pipeline holds five-man lineups (Valve) and squad histories (Liquipedia) but no per-player performance at all: no rating, ADR, KAST or kills.
- **Why it can't proceed:** the brief rules out new data vendors, so the hypothesis cannot be tested here.
- **What it would take:** a player-stats source, for example HLTV match pages, which is a sourcing decision for Jack.

**H4, recency-weighted / margin-aware rating (as a replacement for the base).**
- **Tried:** 16 configurations, combining inactivity decay toward 1500 (half-life 90/180/365 days or none), K ×1 or ×1.5, and updating on series result or on map share (2–0 counting more than 2–1). The best on each fold's training data was then used for its test block.
- **Measured:** +0.0024 overall.
- **Full-window log loss of each config:**
  - vanilla Elo **0.6156**
  - map-share 0.6177
  - K ×1.5 0.6173
  - 365-day decay 0.6199 to 0.6226
- **Why it failed:** the current Elo is already well tuned for this data. Decay hurts because teams keep their strength through breaks, and the map score adds noise rather than signal at series level. Training-set selection picked K ×1.5 in 7 of 8 folds and it lost out of sample, a small overfit.

**H5, regime detection.**
- **Roster regimes were already tested this month and failed:**
  - stand-in and continuity factors (`lineup_eval.py`, +0.0039)
  - five Elo reset rules after roster changes (`scripts/roster_rating_check.py`, none passed)
  - pair tenure (`tenure_eval.py` on branch `tenure-factor`, −0.0002 [−0.0009, +0.0005])
- **New here, a CUSUM break detector on each team's residuals:** +0.0005, with 3 of 20 underdog calls right.
- **IGL changes** aren't recorded anywhere in the data, so they couldn't be tested.
- **Why it failed:** apparent "breaks" in a team's residual stream are mostly noise at 5–15 series per month.

**H6/H7, head-to-head as style; veto as signal.**
- **Tried:** each team's map-level residual (map wins vs the map chance its series Elo implied, 180 days, shrunk), weighted by the maps both teams actually play.
- **Measured:** +0.0000.
- **The existing veto factor is the only result in this report that is significant, and it is significantly harmful:** +0.0012 [+0.0004, +0.0020]. That is the evidence for keeping `w_veto` at 0 and the veto display-only.
- **Head-to-head as a record:** +0.0003.
- **Why the pair-specific "style" version was not built:** most pairs meet only a handful of times a year, too few to estimate a matchup effect.

**H8, schedule and fatigue.**
- **Tried:** series played in the last 7 days.
- **Measured:** +0.0005, weight slightly negative, meaning busier teams do fractionally worse.
- **Deep-run hangover:** a previous event ending at most 4 days earlier after 4 or more series there. This had the best point estimate of the whole study (−0.0018), but the CI [−0.0060, +0.0023] is wide, with only 13 underdog calls (5 right) and failing top-tier calibration.
- **Verdict:** the effect may be real but small. With roughly two years of S/A data the sample can't separate it from zero. It is the one worth re-testing as more seasons accumulate.

## 4. The proof artifact: where models disagree with Elo

On the held-out rows, the only matches where a model can show it "knows something" are those where it backs the Elo underdog.

| Model | Calls against the Elo favourite | Right | Hit rate |
|---|---|---|---|
| Shipped engine | 16 | 6 | **37.5%** |
| H1 event form | 18 | 6 | **33.3%** |
| H4 rating | 63 | 22 | **34.9%** |

Every disagreement slice is right *less* than half the time, so on these matches Elo's favourite was the better call. This is in line with the site's 41.67% underdog record.

**Verdict on acceptance item 4:** no underdog improvement. With the data available, nothing tested here makes underdog calls better than chance.

### The ten biggest S-tier upsets, and the chance each model gave the winner

| Date | Upset | Event | Elo | Shipped | H1 | H4 |
|---|---|---|---|---|---|---|
| 2026-05-12 | BetBoom over Vitality | IEM Atlanta 2026 | 6.6% | 18.6% | 6.4% | 4.2% |
| 2026-09-17 | NRG over MOUZ | StarSeries Fall 2026 | 7.8% | 18.3% | 7.8% | 7.8% |
| 2026-06-12 | 9z over Vitality | IEM Cologne Major 2026 | 8.4% | 18.7% | 7.2% | 7.6% |
| 2026-08-27 | IC Esports over Vitality | BLAST Open Fall 2026 | 8.9% | 20.2% | 8.9% | 8.9% |
| 2026-08-14 | B8 over Vitality | EWC 2026 | 9.0% | 19.4% | 8.7% | 9.0% |
| 2025-10-04 | Gentle Mates over Vitality | EPL S22 | 9.5% | 20.6% | 7.1% | 8.9% |
| 2025-08-20 | HEROIC over Spirit | EWC 2025 | 10.5% | 16.6% | 10.5% | 6.7% |
| 2026-01-23 | PARIVISION over Spirit | BLAST Bounty Winter 2026 | 11.0% | 18.6% | 11.0% | 9.5% |
| 2026-03-21 | 9z over MOUZ | BLAST Open Spring 2026 | 12.3% | 18.8% | 11.0% | 15.4% |
| 2026-08-26 | M80 over NaVi | BLAST Open Fall 2026 | 12.5% | 17.9% | 12.5% | 12.5% |

**No model called any of them.**
- **The shipped engine:** it gives upset winners about 18–20% instead of Elo's 7–12%. That isn't knowledge: its uncertainty shrinkage pulls every probability toward 50%. It "helps" on upsets and costs exactly as much on every favourite that wins, which is why it is not better overall.
- **What the brief asked for:** a list of famous upsets "the new engine calls correctly" cannot honestly be produced, because there is no new engine that calls them. Hand-picking matches where some candidate happened to lean the right way would be cherry-picking, and the 33–38% disagreement hit rates show why.

## 5. MOUZ–Vitality retrodiction

ESL Pro League Season 24 final, 2026-10-11, BO5.

- **Before the match:** the engine had Vitality at **71.1%**, Elo-only at 63.5%.
- **Scoreline chances:** 3–0 **28.1%**, 3–1 25.9%, 3–2 17.1%, 2–3 15.3%, 1–3 9.8%, 0–3 3.8%.
- **Actual result:** **Vitality 3–0** (Cache, Inferno, Dust2).

The modal 3–0 was right, and at 28% it was not overconfident. "Softening" it would have moved the forecast *away* from what happened, so acceptance item 6 rests on a premise the data contradicts.

The brief also says `map_shape: 0.75` is live, but CONFIG on this branch has **`map_shape: 0.5`**. That is left untouched.

## 6. Final weights and rationale

**Unchanged.** No candidate earned a weight under the bar.

- **Strongest single fact:** the existing veto signal is significantly harmful, which confirms `w_veto = 0`.
- **Not done, Jack's call:**
  - The refitted engine and the shipped engine both sit slightly *above* Elo-only on log loss, though neither difference is significant.
  - Setting every non-base weight to 0 (an Elo-only probability plus the existing uncertainty display) would be the evidence-led simplification. It is a product decision, not a passed test, so it is not made here.

## 7. Follow-ups worth a pre-registration

1. **Top-tier sharpening.** Elo is underconfident between top-20 teams (+5.2pp at 50–60%, +4.2pp at 70–80%). A single "sharpen top-tier matches" coefficient is the one systematic Elo error found. It needs its own pre-registered test, so it was not added after seeing this.
2. **Hangover, re-tested with more seasons.** It has the best point estimate here, but too few cases.
3. **Player data.** H3 is the only hypothesis that never got a fair test, because the data doesn't exist in the pipeline.

## Corrections to the brief's premises

- **0.6163 vs 0.6104 means the factors hurt.** The refitted engine is worse than Elo-only, not equal to it.
- **The MOUZ–Vitality 3–0 happened**, and the engine's modal 3–0 was correct.
- **`map_shape` is 0.5 on main, not 0.75.**
- **"Roster change in last 90 days" was already tested three ways this month and failed.** It was cited here, not re-run.

## Plain-English summary for Jack

**What the engine knows now that it didn't before:** nothing new that survives a fair test. That is the result, stated plainly.

What this work does establish:

- **Elo picks favourites about as well as anything built on this data can.** Every alternative was tested on matches it hadn't seen: rating tweaks, within-event form, schedule fatigue, map-level edges and regime detectors. Whenever one disagreed with Elo, it was wrong about two times in three.
- **The site's existing extra factors don't add accuracy.** Form, head-to-head and map depth are neutral; the veto factor makes predictions slightly worse. They're useful context for readers, not signal.
- **Upsets in this data aren't predictable from results alone.** The ten biggest S-tier upsets got 4–15% from every model. The information that might have foreseen them (player form, practice, illness, motivation) isn't in the pipeline.
- **One real lead:** among top-20 teams, Elo's favourites win about 5 points more often than Elo says. A dedicated test could turn that into slightly sharper top-tier calls. It's the next thing worth trying.
