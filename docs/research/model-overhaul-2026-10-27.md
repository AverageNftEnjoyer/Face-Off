# Model overhaul: learned pre-match models against today's engine (O2, 2026-10-27)

**Status: pre-registered; results below once the single scored run is done.** Research only:
no model, weight, calibration, page or data file changes. Code: `evaluation/overhaul_train.py`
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
