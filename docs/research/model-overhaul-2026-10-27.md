# Model overhaul: learned pre-match models against today's engine (O2, 2026-10-27)

**Status: closed, FAIL. Nothing shipped or exported; no model, weight, calibration, page or data
file changed.** No learned candidate beats today's shipped engine, or Elo alone; the best (M1)
is +0.0030 log loss worse than Shipped [-0.0080, +0.0145], and the LightGBM candidate (M2) is
significantly worse than both. Results below the pre-registration. Research only. Code: `evaluation/overhaul_train.py`
(training code; ML libraries allowed). Features: `evaluation/ml_features.py` (47 columns) and
O1's `evaluation/ml_features_plus.py` (point-in-time extras, proved by O1's own leakage check).

Background: Jack wants the prediction algorithm overhauled with machine learning, backdated over
the history, shown beside today's model for every past match, with honest out-of-sample proof of
whether it is better. Lessons already learned and built in: a raw LightGBM on ~1,300 series lost
to Elo by about +0.040 (overconfident); single extra features against Elo all failed
([engine-overhaul](engine-overhaul-2026-10-14.md), [top-tier-sharpening](top-tier-sharpening-2026-10-26.md),
[player ratings](player-ratings-2026-10-27.md)). So every candidate here starts from an offset
(Elo or the engine) and only learns a correction to it, under strong regularisation, with every
hyperparameter tuned inside each fold's training rows (nested walk-forward).

> **Code removed 2026-10-27** (the study failed; Jack's call). This write-up is the record. The code
> it names (`evaluation/overhaul_train.py`, `evaluation/ml_features_plus.py`, `evaluation/ml_eval.py`, `evaluation/ml_features.py`, `model/gbt.py`, `evaluation/gbt_convert.py`) is in git at commit `09b52d6` on branch
> `claude/ml-rebuild-plan-continue-npjj4l`. The pre-registration hash is plain SHA-256 of the section's
> text (LF line endings) and can be recomputed with any tool.

## Pre-registration

Written 2026-10-27 (from 14:18Z) before any candidate was trained and before any held-out number
of any candidate or of the shipped-engine baseline was computed. Not edited after the first
scored run (bugs excepted, each disclosed under "Deviations"). Numbers seen beforehand: Elo-only's
published walk-forward log loss (0.6159 on 1,312 BO3 rows, `ml_eval`), the fold sizes, the market
cache's coverage counts (no outcomes) and the names of O1's feature columns.

**Rows.** `backtest.build_dataset(load_matches(), load_lower())` (ranks attached by
`topsharp_eval.build_rows` for the TOP slice). Eligible rows: rated S/A series with best-of 1, 3
or 5 where both teams have >= 5 prior series (`backtest.MIN_HISTORY`). Label: team a (the
source's first-listed team) won the series. Team order is kept as the source gives it (a
pre-match fact); no mirrored rows.

**Folds.** Block dates are exactly `ml_eval.folds` on the BO3 eval rows (`walkforward.blocks`:
first block at the date of BO3 eval row 400, 91-day blocks; 8 blocks, 2024-11-02 to 2026-10-31).
For block [start, end): training = every eligible row (all three formats) dated before start;
test = every eligible row dated in [start, end). **Primary held-out set: the BO3 test rows**,
which must equal `ml_eval`'s held-out set exactly (asserted: same match ids, n = 1,312).
**Secondary: BO1 and BO5 test rows** (reported, no verdict).

**Nested tuning (inside each block's training rows only).** Training rows sorted by date; inner
cut points at 70%, 80% and 90% of them, each moved forward to the next new date (no date is
split). Three inner splits: fit on the rows before cut j, validate on the rows from cut j to the
next cut (the last up to the end of training). Every hyperparameter is chosen by the pooled
inner-validation log loss (all formats; ties: first in grid order). The chosen config is then
refitted on all of the block's training rows and predicts the test block once.

**Baselines (no fitting by this study).**
- **Shipped (the bar):** what the site publishes today for that match: `predictor.predict_match`
  under today's `predictor.CONFIG` on the row's point-in-time input, the probability for the
  row's best-of (`p_a_exact`, `p_a_bo1_exact`, `p_a_bo5_exact`), mapped by the calibration
  version in force (`model/calibration.in_force()`: version 5, Platt slope 0.8211), as
  `viewer/build_viewer.py` publishes it. Caveat stated now: CONFIG's weights were fitted on data
  up to 2025-10-08 and version 5 on ledger calls 2026-04-29 to 2026-10-26, so this baseline is
  partly in-sample; that flatters the bar, never the candidates. The clean window (rows dated
  after 2025-10-08) is reported and is part of the bar (C5).
- **Elo-only:** `p_elo`, the point-in-time Elo series expectation, for every format.
- Descriptive (no verdict): the shipped engine raw (no calibration); the walk-forward engine
  (`walkforward.fold_fits`: the five factor weights refitted on each block's BO3 training rows,
  temperature 1, raw).

**Features.** `ml_features.SERIES` (47 columns) plus every column of
`ml_features_plus.SERIES_COLS` as it stands at the scored run (joined by match id with
`ml_features.join(..., "x")`), except six that combine the factors under CONFIG's fitted
weights: `eng_p`, `eng_p_fmt`, `eng_logit`, `eng_raw`, `eng_shrink`, `eng_sd` (they would carry
CONFIG's in-sample fit into a candidate). The column list and the module's sha256 are recorded
at the run. If `ml_features_plus` cannot be imported at the run, the 47 columns alone are used
and the report says so. No market price is a feature of M1 to M3.

**Candidates (four, no more).**
- **M1, elastic-net logistic on an Elo offset.** `logit p = logit(p_elo) + b + w . x`. Per fit:
  columns all-missing or constant in the fit rows are dropped; missing values imputed with the
  fit rows' median, plus a missing indicator for a column missing in >= 1% of the fit rows;
  standardised by the fit rows' mean and sd, clipped to +-5. Objective: mean log loss +
  `lam * (r * |w|_1 + (1 - r) / 2 * |w|_2^2)`, intercept unpenalised, solved by accelerated
  proximal gradient (FISTA, at most 5,000 steps, tolerance 1e-8). Grid: `lam` in {0.001, 0.003,
  0.01, 0.03, 0.1}, `r` in {0.1, 0.5, 0.9} (15 configs).
- **M2, LightGBM on the walk-forward engine's offset.** `init_score = logit(p_engine_wf)` (the
  block's walk-forward engine, at the row's best-of; its weights are fitted on the block's BO3
  training rows only). Fixed: binary objective, learning rate 0.02, feature fraction 0.7,
  bagging 0.8 every round, `lambda_l2` 20, `max_bin` 63, seed 20261027, deterministic, one
  thread. Monotone constraints (where present): increasing in `p_elo`, `logit_elo`, `elo_diff`,
  `elo_a`, `x_elo_k16_diff`, `x_elo_k48_diff`, `x_elo_hl180_diff`, `x_elo_map_diff`, `x_rr_diff`,
  `x_pl_diff`; decreasing in `elo_b`. Grid: `num_leaves` in {4, 8} x `min_data_in_leaf` in
  {40, 120} x rounds in {0, 50, 100, 200, 400, 800} (24 configs; 0 rounds = the engine offset
  alone). Inside an inner split the offset is the outer block's walk-forward engine, whose
  weights saw that split's validation rows (tuning only; disclosed, never touches test rows).
- **Calibration step (M1, M2).** A Platt map `sigmoid(a * logit(p) + b)`, `a` in [0.25, 4],
  fitted by maximum likelihood on the pooled inner-validation predictions of the chosen config,
  applied to that candidate's test predictions.
- **M3, stack.** `logit p = b + w_e * logit(p_elo) + w_1 * logit(M1) + w_2 * logit(M2)` (M1, M2
  calibrated), `w >= 0`, L2 1e-3 on `w`, fitted by maximum likelihood (L-BFGS-B) on the pooled
  inner-validation predictions of the chosen M1 and M2 configs; applied to their test predictions.
- **M4, market close plus M2 (2026 rows).** `logit p = a * logit(q) + w * (logit(M2) - logit(q))`,
  `q` = the market's closing price for team a (clipped to [0.01, 0.99]), `a` in [0.5, 2],
  `w` in [0, 1], fitted by maximum likelihood on the rows of EARLIER test blocks that have a close
  (their M2 probabilities are out-of-fold; any format). A block is scored only when at least 100
  such rows exist (from the counts: the blocks from 2026-05-02 and 2026-08-01). It predicts at
  the close, so it is judged against the market close.

**Market prices.** W2's store, read from its local cache with `edge/market_history.load_cache`
(read-only; no request). Close = team a's series-market token at its last 5-minute point at or
before Polymarket's scheduled start, oriented to `data/matches.json`'s team a by name; a series
settled 50-50 or with no close has no price.

**Multiplicity and bootstrap.** Four candidates: Bonferroni, two-sided alpha 0.05 / 4, so
**98.75% CIs**. Paired bootstrap of the per-row difference, `ml_eval.paired_ll` / `boot_mean_ci`,
10,000 resamples, seed 20261027, percentile interval; a slice's CI resamples its own rows.

**Pass bar (M1, M2, M3; against Shipped, on the primary BO3 held-out rows).** All must hold:
- **C1** pooled out-of-fold log loss, candidate minus Shipped: 98.75% CI entirely below zero.
- **C2** Brier not worse than Shipped (point estimate).
- **C3** calibration, favourite view (`ml_eval.bands`): in every band with n >= 30,
  |actual - stated| <= 3.0 pp, or no larger than Shipped's own |gap| in that band (a miss it
  inherits and does not widen is not failed).
- **C4** against Elo-only: log-loss point estimate below zero (98.75% CI reported).
- **C5** clean window (rows after 2025-10-08), candidate minus Shipped: point estimate <= 0.

A candidate passes if all five hold. If several pass, the one with the lowest pooled log loss is
the winner. **M4's bar (secondary):** on its scored rows, clipped log loss (`ml_eval.CLIP`) M4
minus market close with a 98.75% CI entirely below zero ("beats the close"). A FAIL is reported
as a FAIL: no candidate, grid value, feature, slice, band or threshold is added or changed after
the first scored run.

**Market comparison (secondary, pre-registered, no verdict beyond M4's).** Rows: held-out rows of
2026 with a close (all formats; BO3 reported too). For Shipped, Elo-only, M1, M2, M3 (and M4 on
its rows): clipped log loss against the close with 98.75% CI; `ml_eval.vs_market` (won minus
price after the fee on the side the model rates above the market, all / underdog / favourite)
at gaps > 0 and > 0.05.

**Slices (reported, no verdict; each candidate against Shipped and against Elo, 98.75% CIs).**
S tier; A tier; TOP (both teams top 20, `topsharp_eval`'s rule); roster change (either side's
five differs from its previous known five, `player_rating_eval.flags`); clean window; 2026;
BO1; BO5. Disagreement calls: rows where the candidate's favourite differs from Shipped's (n,
the candidate's hit rate with Wilson 95%), and rows where it backs Elo's underdog (same).
Per block: chosen configs, Platt maps, stack weights, M4's `a` and `w`.

**Backdate.** For every held-out row (all formats): date, event, teams, best-of, tier, Shipped %,
Shipped raw %, walk-forward engine %, Elo %, M1 %, M2 %, M3 %, M4 % (when scored), market close %
(when present), winner; written as a CSV to the session scratchpad (`o2/backdate.csv`), never
`data/`. Summarised for **the summary model**: the winner if one passes, otherwise M3 (fixed
now): how often its favourite differs from Shipped's, the mean absolute change in percentage
points, the 20 largest changes with outcomes, accuracy, log loss, calibration bands and the hit
rate of its calls against Shipped's favourite.

**Leakage (asserted in code; the run stops on a failure).** (1) Every outer training row is dated
before its block start; every test row inside its block. (2) Every inner fit row is dated
before its inner validation rows, and both sets are inside the outer training rows. (3) No test
match id appears in its block's training or tuning rows. (4) M4's training rows come from
earlier blocks only. (5) The BO3 held-out set equals `ml_eval`'s. Feature point-in-time proofs
are `ml_features.leakage` and O1's `ml_features_plus.leakage`; this study cites them.

**Export (only if a candidate passes).** The winner refitted on all eligible rows with the
config chosen on the last block's training rows: its LightGBM part written through
`evaluation/gbt_convert.py` (faceoff-gbt; parity with LightGBM checked) to the scratchpad, never
`data/`; M1 / stack parts as a JSON of coefficients beside it. Not wired: the champion /
challenger shadow (ADR-L6) is described only.

**Outputs.** Printed report, a JSON report and the CSV in the scratchpad; nothing written to
`data/`, Neon or the page.

## Checkability

- SHA-256 of the "Pre-registration" section (`ml_eval.section_sha256(doc, "Pre-registration")`:
  from the line `## Pre-registration` up to, not including, `## Checkability`; LF line endings;
  10,573 bytes): `5e7b27d53a1d2b764a4b0aedfdc38c2c4b812d2b631f922279f09d9565599d8b`.
  Taken 2026-10-27T14:19:54Z, before `evaluation/overhaul_train.py` existed and before any
  held-out score of any candidate or of the Shipped baseline.

## Results

**Verdict: FAIL.** No candidate meets C1 (no CI below zero; every point estimate is above zero),
C2, C4 or C5. M2 meets only C3. M4 does not beat the market close. The backdated "new model"
(M3, designated in advance) changes the favourite in 11% of matches and is right in 49% of those.

**Run.** First and only scored run 2026-10-27T14:42:33Z (644 s, all assertions included).
SHA-256 at that run: `evaluation/overhaul_train.py`
`b2c33811f5ef747d80c840e9568c9b6230f6bb0a5a9537889de2929115f96439`, `evaluation/ml_features_plus.py`
`f3cb811428ca2896b6360d70b55cfbc3ec138f7312fec2d84c317b4d925f46ea` (O1's commit `56b5681`),
`evaluation/ml_features.py` `90b6da419a2c8dccc8856816be7bd077b29ca06683d3e05803a28db52876661f`.
Before it, the code was exercised only on rows dated before the first block (never held out) and
on random predictions; no candidate or Shipped held-out number was computed before this run.

**Deviations.** None in the method. Disclosed: (1) the market close is oriented by name with
`1 - close` for a flipped series instead of the reader's `close_b`; all 881 cached closes had the
same orientation as `data/matches.json`, so nothing was flipped. (2) Export not run: no winner.

### 1. Rows, features, leakage

- Eligible rows 2,042 (BO3 1,711, BO1 276, BO5 55). Held out: **1,596** (BO3 **1,312**, BO1
  236, BO5 48), 2024-11-02 to 2026-10-26, 8 blocks. The BO3 held-out set equals `ml_eval`'s.
- Features: 146 (47 `ml_features` + 99 O1 columns; the six excluded engine-combination columns
  dropped); every eligible row has O1's extras.
- Leakage: every assertion passed (training before each block; inner fits before their
  validation rows, both inside training; no test match id in training or tuning; M4 trained
  only on earlier blocks). Feature point-in-time proofs: `ml_features.leakage` (W5) and O1's
  `ml_features_plus.leakage` (clean on 10 seeded days, canary changes every day-D row).
- Shipped = CONFIG + calibration version 5 (Platt `a` 0.8211, `b` 0).

### 2. Primary: BO3 held-out (n = 1,312), log loss (negative is better), 98.75% CIs

| Model | Log loss | Brier | Accuracy | vs Shipped | vs Elo-only | Clean window vs Shipped (n = 794) | C1 | C2 | C3 | C4 | C5 | Result |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Shipped (published) | 0.6182 | 0.2144 | 0.662 | | | | | | | | | bar |
| Shipped raw | 0.6178 | 0.2144 | 0.662 | | | | | | | | | descriptive |
| Walk-forward engine | 0.6230 | 0.2167 | 0.649 | | | | | | | | | descriptive |
| Elo-only | **0.6159** | **0.2137** | 0.663 | | | | | | | | | baseline |
| M1 elastic net, Elo offset | 0.6212 | 0.2158 | 0.656 | +0.0030 [−0.0080, +0.0145] | +0.0053 [−0.0032, +0.0137] | +0.0040 [−0.0074, +0.0168] | no | no | no | no | no | **FAIL** |
| M2 LightGBM, engine offset | 0.6293 | 0.2192 | 0.649 | **+0.0111 [+0.0014, +0.0211]** | **+0.0133 [+0.0024, +0.0244]** | +0.0080 [−0.0002, +0.0167] | no | no | yes | no | no | **FAIL** |
| M3 stack | 0.6222 | 0.2163 | 0.655 | +0.0041 [−0.0062, +0.0152] | +0.0063 [−0.0021, +0.0149] | +0.0043 [−0.0063, +0.0159] | no | no | no | no | no | **FAIL** |

- Every candidate is worse than Shipped and than Elo-only on every primary measure. M2 is
  significantly worse than both.
- Shipped itself is behind Elo-only here (0.6182 against 0.6159, as engine-overhaul found), and
  the walk-forward-refitted engine, the honest out-of-sample version of today's engine, is
  further behind (0.6230): CONFIG's in-sample fit flatters Shipped by about 0.005.
- What the tuning chose, inside training only: M1's lasso kept 0 to 10 of ~172 columns (lambda
  0.03 to 0.1 every block), so M1 is close to "Elo plus a Platt map", and the Platt map is what
  costs it. M2 chose 0 boosting rounds (the engine offset alone) in 4 of 8 blocks and at most 200
  rounds of 4-leaf trees. Its inner-validation gain over the offset alone was at most 0.009 and
  did not carry to the test blocks. The stack leaned on M1 and Elo.

**Calibration (favourite view, stated → actual, pp; bands with n >= 30 scored).**

| Model | 50-60% | 60-70% | 70-80% | 80-90% | 90-100% |
|---|---|---|---|---|---|
| Shipped | −0.1 (484) | +1.4 (395) | +3.0 (427) | +18.7 (6) | – |
| Elo-only | +1.5 (515) | +1.4 (384) | −1.2 (252) | +3.7 (130) | −11.5 (31) |
| M1 | +0.3 (519) | +2.2 (387) | −2.8 (236) | +4.2 (130) | **−12.9 (40)** |
| M2 | −0.7 (446) | −0.1 (403) | −2.1 (346) | +0.7 (111) | −25.4 (6) |
| M3 | +0.6 (510) | +1.5 (375) | **−4.9 (256)** | +3.9 (145) | −8.1 (26) |

M1 fails C3 in the 90-100% band and M3 in 70-80% (Shipped has no row above 90%, so neither
miss is inherited). M2 is well calibrated but less sharp, and that is why it loses.

### 3. Slices (candidate minus Shipped, 98.75% CIs; no verdict)

| Slice | n | M1 | M2 | M3 |
|---|---|---|---|---|
| S tier | 1,144 | +0.0026 [−0.0095, +0.0155] | +0.0088 [−0.0016, +0.0196] | +0.0029 [−0.0082, +0.0146] |
| A tier | 168 | +0.0059 [−0.0139, +0.0262] | +0.0266 [−0.0007, +0.0547] | +0.0120 [−0.0101, +0.0347] |
| TOP (both top 20) | 734 | +0.0034 [−0.0102, +0.0180] | +0.0103 [−0.0028, +0.0237] | +0.0046 [−0.0087, +0.0185] |
| Roster change | 136 | +0.0155 [−0.0278, +0.0701] | +0.0159 [−0.0167, +0.0584] | +0.0124 [−0.0263, +0.0628] |
| 2026 | 652 | +0.0047 [−0.0081, +0.0188] | +0.0057 [+0.0001, +0.0117] | +0.0037 [−0.0072, +0.0157] |
| BO1 (secondary) | 236 | +0.0140 [−0.0252, +0.0631] | +0.0080 [−0.0166, +0.0346] | +0.0145 [−0.0207, +0.0571] |
| BO5 (secondary) | 48 | +0.0124 [−0.0569, +0.0923] | −0.0006 [−0.0388, +0.0486] | +0.0075 [−0.0455, +0.0746] |

No slice favours a candidate. The roster-change slice, where player and lineup features should
help most, is the worst for all three. Against Elo-only every slice is also above zero except
M2 and M3 on BO5 (48 rows).

**Calls against the favourite (BO3).** Where the candidate's favourite differs from Shipped's:
M1 62 of 131 right (47%, Wilson 39-56%), M2 58 of 132 (44%, 36-52%), M3 67 of 142 (47%, 39-55%).
Against Elo's favourite: M1 46%, M2 43%, M3 46% (n 123-140). Shipped itself backs Elo's underdog
in 28 series and is right in 13 (46%). As before, disagreeing with Elo loses more often than not.

### 4. Market comparison (2026 held-out rows with a close; secondary)

All formats, n = 767; the close's log loss 0.6081 (clipped). Model minus close, 98.75% CIs:
Shipped +0.0148 [−0.0042, +0.0333]; Elo-only +0.0155 [−0.0029, +0.0337]; M1 **+0.0189 [+0.0002,
+0.0381]**; M2 +0.0193 [−0.0004, +0.0382]; M3 +0.0180 [−0.0008, +0.0369]. BO3 only (n = 648): close
0.6084; Shipped +0.0125, Elo +0.0129, M1 +0.0173, M2 +0.0183, M3 +0.0162, all CIs crossing zero.
Every model is behind the market; the learned ones by more.

**Won minus price after the fee** on the side the model rates above the close (all formats):

| Model | All (n) | Underdog (n) | Favourite (n) | Underdog, gap > 5 pts (n) |
|---|---|---|---|---|
| Shipped | −0.006 [−0.045, +0.034] (767) | −0.006 [−0.056, +0.045] (483) | −0.005 [−0.077, +0.064] (284) | +0.009 [−0.059, +0.077] (275) |
| Elo-only | +0.005 [−0.036, +0.046] | +0.004 [−0.051, +0.061] (420) | +0.007 [−0.053, +0.067] (347) | −0.005 [−0.077, +0.071] (230) |
| M1 | +0.003 [−0.039, +0.044] | +0.001 [−0.053, +0.056] (439) | +0.005 [−0.060, +0.067] (328) | −0.002 [−0.074, +0.070] (263) |
| M2 | −0.016 [−0.056, +0.024] | −0.015 [−0.068, +0.039] (432) | −0.018 [−0.082, +0.047] (335) | +0.003 [−0.062, +0.072] (265) |
| M3 | −0.000 [−0.042, +0.041] | −0.001 [−0.056, +0.056] (430) | +0.001 [−0.061, +0.062] (337) | −0.004 [−0.076, +0.071] (259) |

None differs from zero. No model finds prices the market got wrong.

**M4 (market close plus M2).** Scored on 507 rows (blocks from 2026-05-02; 260 and 505 training
rows). Fitted `w` (the weight on M2's disagreement with the market): 0.000 and 0.026; `a` 1.04
and 1.10 (a slight sharpening of the close). M4 minus close +0.0008 [−0.0025, +0.0045]: **does not
beat the close.** M4 minus Shipped −0.0139 [−0.0399, +0.0137] on the same rows, i.e. the market
beats the model there. Learned from the past, the right weight on our model against the market
is about zero, as the look-back found (w = 0.2, no gain).

### 5. Backdate: today's model against the new one, every held-out match

CSV: `o2/backdate.csv` in the session scratchpad (1,596 rows: date, event, teams, best-of, tier,
Shipped %, Shipped raw %, walk-forward engine %, Elo %, M1-M4 %, market close % for 767 rows,
winner, match id). Not under `data/`.

Summary model M3 (no candidate passed), all 1,596 rows:

| | Shipped (today) | M3 |
|---|---|---|
| Accuracy | 0.650 | 0.647 |
| Log loss | 0.6237 | 0.6294 |
| Brier | 0.2169 | 0.2190 |
| Bands 50-60 / 60-70 / 70-80 / 80-90 / 90-100% | −1.2 / +1.7 / +2.8 / +1.0 (17) / – | −0.2 / 0.0 / −3.4 / +3.0 / −14.3 (33) |

- **Favourite changes:** 173 of 1,596 (10.8%). M3's pick won 84 of them (48.6%, Wilson 41-56%).
- **Size of change:** mean |M3 − Shipped| 5.2 points, median 4.0; 42% of matches move more than 5.
- **The 20 largest changes** are mostly BO1s at Majors, where M3 goes from about 69% to 87-97%
  for the stronger team. Shipped compresses BO1s toward 50% (a flat map chance from the series
  probability, then calibration; no BO1 above 80%); M3 has no such structure and is
  overconfident: 2 of the 6 BO1s it put at 90% or more were lost by its favourite (Legacy over
  Vitality at 96.6%, Lynn Vision over Falcons at 92.2%), and Virtus.pro over MOUZ (88.7%) and
  JiJieHao over Spirit (87.4%) were among the largest changes too. Largest BO3 changes: Aurora vs HEROIC
  (IEM Dallas 2025, 49% → 78%, HEROIC won), Aurora vs BIG (PGL Astana, 47% → 73%, BIG won),
  NIP vs Aurora (55% → 29%, Aurora won), HEROIC vs 3DMAX (EPL S22, 53% → 35%, 3DMAX won).
  Of the 20, M3's favourite won 12 times and Shipped's 13.

### 6. Reading

- **The information is not there yet, not the learner.** With 146 point-in-time features
  (engine factors, Elo variants, round-share and per-map ratings, player strength, form,
  schedule, LAN / prize / stage, VRS, head-to-head), tuned honestly inside each fold, the
  learners' best choice was to stay close to Elo: the lasso dropped almost every column and the
  trees chose zero rounds in half the blocks. What was added on top did not hold out of sample.
  About 2,000 series is small for this, and nothing in these features is something the market
  does not already price.
- **Today's engine is not better than Elo either:** Shipped 0.6182 against Elo 0.6159 on these
  rows, and the walk-forward engine 0.6230. Its edge over Elo in the ledger look-back (0.6243 vs
  0.6276 on 2026 calls) does not reproduce over two years.
- **The market remains the bar.** The close beats every model by 0.012 to 0.019 log loss on
  2026, and the best-fitted blend of model and market puts about zero weight on the model.
- **What would change this:** information the market lacks at the close, not more
  arithmetic on results. Candidates: per-player performance data (W6's sourcing decision), and
  in-play states, where the after-map-1 gap is real.

**Export and champion / challenger.** Not done: no candidate passed. Had one passed, the plan was
the faceoff-gbt file of its LightGBM part (offset = the walk-forward engine's logit, added at
prediction by `model/gbt.py`'s caller) in the scratchpad, run as a shadow challenger under ADR-L6
(scored beside the champion in the ledger, never published) until paired live evidence decides.

