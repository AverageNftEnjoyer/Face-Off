# In-play model: P(series | map score) learned from real series (2026-10-27)

**Status: closed, FAIL. Nothing exported; no model, site or data change.** None of the three
pre-registered candidates beats the independent-maps rule out of sample. Results below the
pre-registration. Workstream W7 of
[ml-program-2026-10-27.md](ml-program-2026-10-27.md); plan Sub-prompts I and J
([docs/live-edge/plan.md](../live-edge/plan.md)). The problem is in
[after-map-1-2026-10-26.md](after-map-1-2026-10-26.md): maps of a series are not independent. The
map-1 winner won the series 80.2% of the time, while the independent-maps rule said about 76% and
the market 75.4%. This study asks whether a model learned from real map-by-map series predicts the
series better than the independent-maps rule, out of sample. Code: `evaluation/inplay_train.py`
(training code; reads data, writes nothing to `data/` or Neon).

> **Code removed 2026-10-27** (the study failed; Jack's call). This write-up is the record. The code
> it names (`evaluation/inplay_train.py`, `evaluation/ml_eval.py`, `evaluation/ml_features.py`, `collectors/map_rounds.py`) is in git at commit `09b52d6` on branch
> `claude/ml-rebuild-plan-continue-npjj4l`. The pre-registration hash is plain SHA-256 of the section's
> text (LF line endings) and can be recomputed with any tool.

## Pre-registration

Written before any held-out row was scored. Before writing it, only row counts were looked at
(1,711 eval series, all BO3 with 2 or 3 maps played; 1,312 in the held-out blocks; round scores
parsed for 5,484 of 5,486 rated maps): no outcome, rate or model score. Not edited after the first
held-out run; bugs and deviations are disclosed under "Deviations" in the results.

**Series and folds.** Exactly `evaluation/ml_eval.py`'s: eval rows = `ml_eval.eval_rows()` (BO3
S/A series from `backtest.build_dataset(load_matches(), load_lower())` where both teams have >= 5
prior series), folds = `ml_eval.folds` (= `walkforward.blocks`: expanding window, first test block
at the date of eval row 400, 91-day blocks, every training series dated before its block). A
series is eligible when its first two maps in `data/matches.json` have a winner that is one of the
two teams (a forfeit map counts as played, its rounds missing). Label y = 1 when team a won the
series.

**State rows.** Per eligible series, one row after map 1 (team a up 1-0 or down 0-1), and one more
after map 2 when the score is 1-1. A 2-0 after map 2 is decided and has no row. The row for the
state after map k is built from the `ml_features.map_table` row of map k + 1 (its `won_before_a`
/ `won_before_b` are the state; its pre-match columns are point-in-time; its `map_rate_*`,
`map_n_*`, `map_in_pool` describe map k + 1, which is always played when the row exists, so its
name leaks nothing). Round features come from `collectors/map_rounds.build(matches)` (built in
memory; in production `queries.map_rounds_rows` reads the same rows from the table `map_rounds`),
joined by match_id, oriented to team a, maps 1..k only.

**States for the per-state verdicts (Sub-prompt J)**, from the pre-match Elo favourite's view
(the team with `p_elo` >= 0.5; team a at exactly 0.5): **up 1-0** (the Elo favourite won map 1),
**down 0-1** (it lost map 1), **1-1**. Each after-map-1 row falls in exactly one of the first two.

**Baseline (B).** The independent-maps rule on the point-in-time Elo series probability, exactly
the after-map-1 doc's "Elo conditional": p = `predictor.flat_map_prob(p_elo, 3)`; after map 1
P(a) = p(2 - p) if team a won it, p² if it lost; at 1-1 P(a) = p. No fitting.

**Secondary baseline (descriptive, no verdict).** The same rule on the shipped engine's raw series
probability (`predictor.predict_match(input)["p_a_exact"]`, `predictor.CONFIG` as of today, no
calibration layer), scored only on held-out series dated after 2025-10-08 (its weights were fitted
on earlier data), beside B and the candidates on the same rows.

**Candidates (three, no more).** All are antisymmetric in the two teams: trained on every
training row and its mirror (teams swapped, y flipped), and the probability for a row and its
mirror sum to 1. L = logit(B) on the row.
- **C1, state logistic.** After map 1: logit P = a1·L + b1·u + c1·u·U, with u = +1 if team a won
  map 1, -1 if it lost, and U = 1 when the map-1 winner was the pre-match Elo underdog
  (`p_elo` < 0.5 from its side), else 0. At 1-1: logit P = a2·L + b2·w, w = +1 if team a won
  map 2, else -1. No intercept. Five parameters, fitted per fold by penalised maximum likelihood
  on the fold's training rows (mirrored), L2 penalty 1.0 · ((a - 1)² + b² + c²) on the summed
  log loss.
- **C2, C1 plus the map just played.** C1's terms plus, for the map just played (map 1 after
  map 1, map 2 at 1-1, separate coefficients per state): its round margin m = (team a's rounds -
  team b's rounds) / 10, overtime included, and o·s, o = 1 if it went to overtime and s = +1 if
  team a won it, else -1. A map without rounds (status not "ok") gets m = 0 and o = 0. Nine
  parameters, same fit and penalty (each new term toward 0).
- **C3, small LightGBM with Elo offset.** Binary LightGBM, `init_score` = L, on mirrored training
  rows. Features (team-a view): state (`won_before_a`, `won_before_b`), L, for each map already
  played its round margin, overtime count, a_t, a_ct, b_t, b_ct and team a's first side (+1 CT,
  -1 T), missing = NaN; pre-match `logit_elo`, `elo_diff`, `hist_a/b`, `form30_a/b`, `form5_a/b`,
  `volatility_a/b`; next map `map_rate_a/b`, `map_n_a/b`, `map_in_pool`. Fixed parameters:
  learning_rate 0.03, num_leaves 4, max_depth 2, min_data_in_leaf 80, lambda_l2 20,
  feature_fraction 0.8, bagging off, num_threads 1, deterministic, seed 7. The number of trees is
  picked per fold from {0, 25, 50, 100, 200} by log loss on the last 20% of the fold's training
  series by date after fitting on the first 80% (0 trees = B), then refit on all training rows.
  Prediction: logit P = L + (f(x) - f(mirror x)) / 2, f = the trees' sum.

**Primary metric and bar.** Pooled out-of-fold log loss (repo log loss, `ml_eval.row_ll` without
clip) over all held-out state rows (after map 1 and at 1-1 together), candidate minus B. CIs: a
series-cluster paired bootstrap (resample held-out series, 10,000 resamples, seed
`ml_eval.SEED`; the delta is the summed row differences over the summed rows of the resample),
percentile intervals. **Multiplicity:** three candidates, so Bonferroni: verdicts use **98.33%**
intervals (two-sided alpha 0.05 / 3); 95% intervals are printed for comparison only.

A candidate **passes** only if all hold:
- **P1** pooled delta: the 98.33% cluster CI lies entirely below zero.
- **P2** no state (up 1-0, down 0-1, 1-1) is significantly worse: no state's 98.33% CI (paired
  bootstrap over that state's rows, one per series) lies entirely above zero.
- **P3** calibration, favourite view (`ml_eval.bands`, 10-point bands on the pooled held-out
  rows): every band with n >= 30 passes walkforward's A3 rule (|actual - stated| <= 10 pp and its
  Wilson 95% interval contains the stated mean).

If more than one passes, the simplest (C1, then C2, then C3) is chosen, unless a more complex
passing candidate beats it with a pooled paired 98.33% cluster CI below zero. The study **fails**
if none passes. A fail is reported as a fail; no candidate, feature, parameter, band or window is
added or changed after the first held-out run.

**Per-state verdicts (Sub-prompt J).** For every candidate and state: n, log loss of B and the
candidate, delta with 98.33% and 95% CIs, and the verdict "better" (98.33% CI below 0), "worse"
(above 0) or "no measured difference". A state with no measured improvement gets no alerts from
this model. Also per state: mean predicted vs won for the map-1 winner (after map 1) and for the
map-2 winner (at 1-1), for B and each candidate.

**Leakage check.** (1) For every eval series and every map k, perturb maps k, k+1, ... (flip the
winner, swap the two teams' rounds, sides and overtime rounds) and rebuild the state rows: every
feature of the rows for states after maps 1..k-1 must be bit-identical. (2) Teeth: the same test
on a deliberately leaky builder that adds map k + 1's round margin to the state-after-map-k row
must fail. (3) `ml_features.state_check(matches)` must report 0 violations and
`ml_features.leakage` (the cross-day perturbation test for the pre-match columns) must report
clean identical on all days with teeth. (4) `walkforward.blocks` asserts every training series
predates its block.

**Acceptance (Sub-prompt I), reported with the results.** (a) Base math: the independent-maps rule
for a team with per-map 60% and 70% down 0-1 (36.0% and 49.0%), and up 1-0, beside what each
candidate gives for the same pre-match strength. (b) Replay of one real series state by state:
MOUZ vs Liquid, 2026-10-24 (named in the after-map-1 doc), or, if it is not an eval row, the latest
held-out series that reached 1-1: pre-match, after map 1, after map 2, with B and each candidate.

**BO5 (reported apart, descriptive, no verdict).** S/A BO5 series where both teams have >= 5 prior
series, dated on or after the first held-out block's start: n per state (after map k for every
map score with the series undecided) and B's independent-maps conditional (BO5 binomial from
`flat_map_prob(p_elo, 5)`) against the won rate. No candidate is fitted on BO5.

**Secondary: market comparison (pre-registered, not decisive).** If W2's Polymarket price
history is available (the local cache in the W2 scratch folder, or the Neon tables), for held-out
after-map-1 rows that it covers: the market's series price 5 minutes after map 1 by the
after-map-1 doc's rules (Method steps 3 to 5: map-1 winner from the Map 1 Winner market's
settlement, T1 = first point at which the map-1 winner's token reaches 0.95 and stays there, with
its 15-minute and 4-hour exclusions; the last series-token point in the 5 minutes after T1, else
the first point up to 15 minutes after). Compared with `ml_eval.vs_market` (won minus price after
the fee on the side the model rates above the price, all / underdog / favourite, and log loss
model minus market clipped to [0.01, 0.99]) for B and for the chosen candidate (C1 if none
passes), on the same series. If the cache lacks the series or the Map 1 Winner market at 1-minute
fidelity, the comparison is not run and that is said.

**Export (only if a candidate passes).** Refit the chosen candidate on all eligible series; write a
plain-Python model file (the `faceoff-gbt` format for C3, a small JSON of coefficients for C1 / C2)
and a stdlib predictor `model/inplay.py`. Nothing reads it yet; the site does not change.

**Outputs.** Printed report only; nothing written to `data/` (except a passing model file under
50 KB) or Neon.

## Checkability

- SHA-256 of the section "Pre-registration" alone, from its `## ` heading line up to (not
  including) this heading, LF line endings (9,499 bytes), recomputable with
  `ml_eval.section_sha256(path, "Pre-registration")`:
  `a22d745fb8e3de551c85bf70936d0ab1ef5c9249a0fc731192b76140ac92f1dc`. Taken at 2026-10-27T04:01:27Z,
  before the first held-out run.
- SHA-256 of `evaluation/inplay_train.py` at the first held-out run (2026-10-27T04:04:26Z):
  `738ea383634b3e98fa591b76753fab184765e56a5d29c9de8e93f6bc010d6658`.

## Results

**Verdict: FAIL.** No candidate passes P1. C1 and C2 are not distinguishable from the baseline;
C3 is significantly worse. The independent-maps rule stays the in-play rule.

**Deviations.** None in the method. Before the held-out run the code was dry-run once on the first
fold's training series only (399 series, all dated before 2024-11-02, none held out) to catch bugs;
no held-out row was scored then. The market comparison (secondary) was not run: see below.

**Rows.** 1,312 held-out series (2024-11-02 to 2026-10-26, 8 folds), 1,853 state rows: 1,312
after map 1 (809 Elo favourite up 1-0, 503 down 0-1) and 541 at 1-1. Round scores by half on all
1,853 rows.

### 1. Pooled log loss, candidate minus baseline (negative is better), series-cluster bootstrap

Baseline B (Elo, independent maps): log loss 0.5285, Brier 0.1759.

| Candidate | Log loss | Minus B | 98.33% CI (verdict) | 95% CI | P1 | P2 | P3 | Result |
|---|---|---|---|---|---|---|---|---|
| C1 state logistic | 0.5299 | +0.0014 | [−0.0009, +0.0037] | [−0.0005, +0.0033] | no | yes | no | FAIL |
| C2 + rounds of the map just played | 0.5307 | +0.0021 | [−0.0017, +0.0061] | [−0.0011, +0.0053] | no | yes | yes | FAIL |
| C3 LightGBM, Elo offset | 0.5325 | +0.0040 | [+0.0004, +0.0076] | [+0.0010, +0.0070] | no | no | no | FAIL |

### 2. Per state (Sub-prompt J), delta vs B with 98.33% CI

| State | n | B | C1 | C2 | C3 |
|---|---|---|---|---|---|
| Up 1-0 (Elo favourite won map 1) | 809 | 0.3771 | −0.0000 [−0.0031, +0.0034] | +0.0003 [−0.0035, +0.0044] | **+0.0035 [+0.0002, +0.0073] worse** |
| Down 0-1 (Elo favourite lost map 1) | 503 | 0.6165 | +0.0006 [−0.0025, +0.0039] | +0.0043 [−0.0004, +0.0090] | +0.0030 [−0.0024, +0.0088] |
| 1-1 | 541 | 0.6731 | +0.0043 [−0.0024, +0.0111] | +0.0029 [−0.0099, +0.0161] | +0.0055 [−0.0003, +0.0117] |

No state has a measured improvement for any candidate, so by Sub-prompt J no state earns an alert
from a learned in-play model. Every state's verdict is "no measured difference" except C3 up 1-0
("worse").

**Winner of the map just played: mean predicted vs won** (held-out rows)

| State | B | C1 | C2 | C3 | Won |
|---|---|---|---|---|---|
| Up 1-0 (the favourite) | 0.847 | 0.855 | 0.856 | 0.848 | 0.873 |
| Down 0-1 (the underdog) | 0.645 | 0.654 | 0.655 | 0.645 | 0.674 |
| 1-1 (the map-2 winner) | 0.505 | 0.531 | 0.531 | 0.504 | 0.494 |

### 3. Calibration, favourite view (stated → actual, gap; A3 rule)

| Band | B | C1 | C2 | C3 |
|---|---|---|---|---|
| 50-60% | 418: 0.550 → 0.596 (+4.5) | 403: 0.547 → 0.623 (+7.6) **fail** | 395: 0.549 → 0.582 (+3.3) | 416: 0.552 → 0.611 (+5.9) **fail** |
| 60-70% | 384: 0.650 → 0.638 (−1.2) | 374: 0.648 → 0.620 (−2.7) | 380: 0.652 → 0.653 (+0.1) | 381: 0.650 → 0.622 (−2.8) |
| 70-80% | 443: 0.751 → 0.765 (+1.4) | 437: 0.752 → 0.769 (+1.7) | 428: 0.752 → 0.752 (+0.0) | 437: 0.752 → 0.764 (+1.2) |
| 80-90% | 424: 0.845 → 0.887 (+4.2) | 432: 0.847 → 0.875 (+2.8) | 438: 0.847 → 0.872 (+2.5) | 426: 0.845 → 0.876 (+3.1) |
| 90-100% | 184: 0.933 → 0.913 (−2.0) | 207: 0.935 → 0.913 (−2.2) | 212: 0.935 → 0.910 (−2.5) | 193: 0.933 → 0.912 (−2.1) |

(The 50-60% failures are the Wilson rule: the stated mean falls outside the actual rate's 95%
interval.)

### 4. Fitted per fold (training rows only)

C1 coefficients (a1 on L, b1 on u, c1 on u·underdog, a2 on L at 1-1, b2 on the map-2 winner) moved
from [0.94, 0.04, −0.01, 0.88, 0.20] (first fold) to [1.04, 0.12, −0.09, 0.94, 0.01] (last). The
early folds learned a momentum term at 1-1 (b2 ≈ 0.2) that the later data took back to about 0;
held out, the map-2 winner won the decider 49.4% against B's 50.5%, so that term cost log loss. C3
picked 0 trees (= B) in 5 of 8 folds, 25, 50 and 200 in the others.

### 5. Secondary: the shipped engine's conditional (descriptive)

Clean window after 2025-10-08: 794 series, 1,133 rows. Log loss: engine-conditional 0.5312, B
0.5339, C1 0.5342, C2 0.5347, C3 0.5369. Candidates minus the engine-conditional (95%): C1 +0.0030
[−0.0031, +0.0094], C2 +0.0035 [−0.0038, +0.0108], C3 +0.0057 [−0.0004, +0.0120].

### 6. Leakage

- In-play perturbation: 0 violations over 3,153 checked state rows; the leaky builder (map k + 1's
  margin added) is caught on 2,432 series, so the test has teeth.
- `ml_features.state_check`: 0 violations. `ml_features.leakage`: clean identical on all 10 days;
  the leaky build changed 58 of 58 series rows and 135 of 135 map rows.
- `walkforward.blocks` / `oof_all` assert every training row predates its block.

### 7. Acceptance (Sub-prompt I)

**Base math.** Independent maps, favourite with per-map chance p (the C1 / C2 columns use the last
fold's coefficients, trained through 2026-07-31; C2 with a 13-10 map):

| Per-map p | Series pre-match | Up 1-0: B / C1 / C2 | Down 0-1: B / C1 / C2 | 1-1: B / C1 (lost / won map 2) |
|---|---|---|---|---|
| 0.60 | 0.648 | 0.840 / 0.864 / 0.863 | **0.360** / 0.347 / 0.347 | 0.600 / 0.593 / 0.596 |
| 0.65 | 0.718 | 0.877 / 0.897 / 0.897 | 0.423 / 0.411 / 0.411 | 0.650 / 0.640 / 0.644 |
| 0.70 | 0.784 | 0.910 / 0.926 / 0.926 | **0.490** / 0.480 / 0.481 | 0.700 / 0.688 / 0.692 |

A 60-70% per-map team down 0-1 sits at 36.0-49.0% under B, as Sub-prompt I states; the learned
candidates move it about 1 point lower (the map-1 winner effect).

**Replay: MOUZ vs Team Liquid, PGL Masters Bucharest, 2026-10-24** (held-out, out-of-fold
predictions). Pre-match Elo P(MOUZ) 0.906, per-map 0.811. Maps: Ancient 16-13 MOUZ (overtime),
Inferno 12-16 (overtime), Mirage 11-13; Liquid won 2-1.

| State | B | C1 | C2 | C3 |
|---|---|---|---|---|
| Pre-match | 0.906 | | | |
| After map 1, MOUZ 1-0 | 0.964 | 0.972 | 0.971 | 0.964 |
| After map 2, 1-1 | 0.811 | 0.797 | 0.828 | 0.811 |

Each update goes the right way (up after a map won, down after one lost) and lands at the base
math's value (1-1 = the per-map chance under B).

### 8. BO5 (descriptive, no verdict)

S/A BO5 series from 2024-11-02, both teams with >= 5 prior series, from the side ahead (team a
when level): B's conditional vs won.

| Score | n | B | Won |
|---|---|---|---|
| 1-0 | 48 | 0.708 | 0.833 |
| 2-0 | 30 | 0.891 | 0.967 |
| 2-1 | 25 | 0.779 | 0.840 |
| 1-1 | 18 | 0.474 (team a) | 0.278 |
| 2-2 | 8 | 0.470 (team a) | 0.250 |

The side ahead wins more than independent maps say in every BO5 state, the same direction as
after-map-1's 24 BO5 series, but on 25-48 series a state this is not evidence.

### 9. Secondary: market comparison (not run)

W2's price-history cache (`scratchpad/w2/cache`) was still being fetched when this ran (its log:
400 of 2,476 markets), so the pre-registered comparison with the post-map-1 series price was not
run. It needs the Map 1 Winner market and the series token at 1-minute fidelity for the held-out
series; when the store is complete it runs as registered, with no change, against B and C1 (no
candidate passed).

### 10. Exploratory (after the verdict; not part of the bar)

- The map-1 winner effect is real in this larger sample, but smaller than in the Polymarket
  sample: on the 1,312 held-out after-map-1 rows the map-1 winner won 79.6% against B's 77.0%
  (+2.7 points, 95% [+0.6, +4.7]); on rows from 2026-01-22 (after-map-1's window) 80.1% against
  76.5% (+3.6 [+0.6, +6.5]). At 1-1 the map-2 winner has no edge in the decider (−1.2 [−5.4,
  +3.0]).
- So the maps are not independent after map 1, but a 2.7-point bias moves log loss by under 0.001
  per row, less than the noise of fitting even two extra terms per fold; and the extra terms the
  candidates fit at 1-1 and from round margins cost more than the map-1 term gained.

## Plain-English summary for Jack

- **What was tested.** Can a model trained on real map-by-map series predict who wins a BO3 better
  than the simple rule (each map an independent coin weighted by pre-match strength) once map 1
  or map 2 is played? Three models, from a 5-number formula to a small boosted-tree model with
  round scores, written down and hashed before any test, scored on 1,312 later series they never
  saw.
- **Result: no.** None beats the simple rule. The two simple ones tie with it; the boosted trees
  are slightly worse. Nothing is shipped and no model file is written.
- **The map-1 winner effect is there, but small.** Map-1 winners won 79.6% against the simple
  rule's 77.0% (+2.7 points). That is real, but too small for a model to turn into better
  forecasts here, and after 1-1 there is no momentum at all: the map-2 winner wins the decider
  about half the time.
- **For the live alerts.** No map-score state (up 1-0, down 0-1, 1-1) shows a measured improvement,
  so none earns an alert from a learned in-play model. The base math stands: a 60-70% per-map team
  down 0-1 is at 36-49% for the series.
- **Next.** The comparison with Polymarket's post-map-1 price waits for the price-history store
  (W2). The 2.7-point effect may be worth a single fixed adjustment tested forward, rather than a
  learned model; that would need its own pre-registration.
