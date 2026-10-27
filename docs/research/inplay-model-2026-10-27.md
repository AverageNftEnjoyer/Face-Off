# In-play model: P(series | map score) learned from real series (2026-10-27)

**Status: pre-registered; results below the pre-registration.** Workstream W7 of
[ml-program-2026-10-27.md](ml-program-2026-10-27.md); plan Sub-prompts I and J
([docs/live-edge/plan.md](../live-edge/plan.md)). The problem is in
[after-map-1-2026-10-26.md](after-map-1-2026-10-26.md): maps of a series are not independent. The
map-1 winner won the series 80.2% of the time, while the independent-maps rule said about 76% and
the market 75.4%. This study asks whether a model learned from real map-by-map series predicts the
series better than the independent-maps rule, out of sample. Code: `evaluation/inplay_train.py`
(training code; reads data, writes nothing to `data/` or Neon).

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
