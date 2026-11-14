# Map-strength candidate: protocol and diagnostic evaluation

Status: protocol frozen before candidate scoring, 2026-11-13. This is development on
already-examined historical data, not an untouched confirmatory holdout. No production
promotion is implied by a favorable historical result.

## Question

Can a small opponent-adjusted map model improve on the current map-shape projection,
especially with sparse or unequal experience, while producing its series probability
from the selected maps instead of forcing every map back to an existing series target?
Missing recorded maps, recorded losses, and actual bans are distinct observations.
The input has 90-day S/A records; it does not establish practice, lower-tier experience,
or which team picked or banned a map. Played-map evaluation cannot validate the
counterfactual outcome of a map that was banned.

## Frozen method

- Inputs: `backtest.build_dataset`, using S/A results and the shipped quarter-weight
  lower-tier Elo. Each date sees earlier dates only. No database, credentials, network,
  or current roster snapshot is introduced by the evaluator.
- Baseline: the current raw BO3 winner probability transformed to a flat map chance.
  The candidate fits an antisymmetric logistic correction, with no intercept, from
  the strength logit, opponent-adjusted map residuals, within-pool residuals, and
  optionally exposure imbalance, zero/low evidence, and persistent nonappearance.
  The last indicator is not called an observed ban. Coefficients are learned, never
  hand-set to force an inexperienced favorite below 50%.
- Fixed candidate grid: residual-only versus residual-plus-exposure features;
  shrinkage prior 10 or 25 maps; ridge penalty 10 or 100. Pick by map log loss on
  the last 90 days of the fold's training data, then refit on all earlier data.
- Outer evaluation: expanding training, calendar-quarter folds from 2025-01-01
  to the latest complete local day; report the post-2025-12-01 diagnostic slice
  separately. Require at least 500 training maps and 50 inner-validation maps.
- Comparators: flat strength, current shape 0.15, and previous shape 0.5. Evaluate
  named maps actually played. An out-of-pool observed map gets the flat comparator,
  and the number of those cases is reported.
- Report map log loss, Brier and mean predicted/observed win rate, by format and
  sparse-experience slices. Bootstrap paired map-loss differences by whole series,
  2,000 replicates with a fixed seed. Do not pretend individual maps are independent.
- Series diagnostic: use the candidate's predicted veto maps and a shared match-day
  shock with sigma 0.8. Preserve each named map's marginal probability, not the old
  series probability. Expose later-map probability conditional on being played
  separately. Score the resulting BO1/BO3/BO5 winner probability.
- Historical gate: candidate map-loss CI upper bound below zero against BOTH current
  and flat; Brier no worse than current; no chronological half worse by more than
  0.005 log loss; series log loss no worse than current by more than 0.005. Failure
  keeps the current production winner model. Passing only warrants a frozen forward
  shadow test because this history has already informed earlier design decisions.

## Reproduction and retained results

`python evaluation/map_strength_eval.py --out <scratch-directory>` writes the frozen
protocol, data/code fingerprints, fold choices, fitted research artifact, compact report,
and per-map/series observations outside `data/` and published site folders. It also
retains `frozen-observations.json.gz`: every precomputed fitting/scoring engine input,
map identity, date, outcome and flat baseline, including training maps absent from the
scored `maps.json`. The input has deduplicated engine-input references. Exact dependency
sources are copied under `sources/`; hashes cover those files, the predictor config,
`matches.json`, `matches_lower.json` and `roster_events.json`. These grow per evaluated
historical map and are research artifacts, never page payloads.

Replay without reading current match/roster history:
`python evaluation/map_strength_eval.py --replay <scratch>/frozen-observations.json.gz --out <new-scratch>`.
Replay verifies dependency source hashes and restores the saved predictor config. If
working sources changed, run the saved `sources/evaluation/map_strength_eval.py` with
the same `--replay` and a new output folder. Match-file loading uses explicit local
JSON paths even if `FACEOFF_DATA_SOURCE=postgres` is set; it never queries Postgres.

The first scored run and subsequent reproducibility verification follow; the protocol above is unchanged.

## First scored run: FAIL, research only

Run: `python evaluation/map_strength_eval.py --until 2026-11-12`. Eight expanding
calendar-quarter folds, 2025-01-01 through 2026-11-12; 4,031 played maps from 1,786
series; 16 observed maps outside the inferred pool received the flat comparator.
Runtime: 16.5 seconds on the local machine. No coefficients, production config,
published probabilities, or calibration artifacts were changed by the evaluator.

| Named-map comparator | Log loss | Brier |
|---|---:|---:|
| Flat strength | 0.653494 | 0.230768 |
| Current shape 0.15 | 0.652743 | 0.230433 |
| Previous shape 0.5 | 0.656000 | 0.231901 |
| Map-strength candidate | 0.654138 | 0.231003 |

Candidate minus current log loss: +0.001395, series-cluster bootstrap 95% CI
[-0.000414, +0.003077]. Candidate minus flat: +0.000644 [-0.000999, +0.002296].
The candidate fails both map-loss gates and the Brier gate. The chronological-half
and series-loss tolerance checks pass. Series log loss is 0.625342 versus the
current raw winner model's 0.624126. **Do not enable this candidate in production.**

On the post-2025-12-01 diagnostic slice (2,285 maps / 1,009 series), candidate map
log loss is 0.653765 versus current 0.652653 and flat 0.653103. Candidate minus
current: +0.001112 [-0.000531, +0.002911]. This later slice likewise does not
support promotion. The all-period BO1/BO3/BO5 map sample sizes are 234 / 3,614 /
183 maps, representing 234 / 1,503 / 49 series. No separately convincing BO1 or
BO5 improvement is demonstrated.

### Sparse maps: a lower average prediction is not an accuracy improvement

For a side with 0-2 prior S/A maps facing a side with at least 3, there are 1,291
observations from 889 series. Current predicts 41.59%, candidate 39.78%, and the
side wins 39.58%. The candidate's average is closer, but its log loss is worse:
0.644896 versus 0.643067. Correcting the aggregate average does not establish
better individual probabilities.

### Concrete Spirit-MOUZ diagnostic

Point-in-time input dated 2026-11-13 (outcomes strictly before that date), using
the final outer-fold artifact, trained only through 2026-09-28:

| Map | Spirit's S/A maps, 90 days | MOUZ's S/A maps, 90 days | Candidate P(Spirit) |
|---|---:|---:|---:|
| Ancient | 11 | 10 | 47.56% |
| Anubis | 9 | 0 | 50.83% |
| Cache | 9 | 10 | 47.07% |
| Dust2 | 12 | 12 | 46.31% |
| Inferno | 0 | 11 | 41.54% |
| Mirage | 14 | 20 | 43.26% |
| Nuke | 10 | 14 | 46.04% |

The candidate can favor Spirit on MOUZ's missing-evidence Anubis while retaining
MOUZ as the series favorite. That is an earned feature effect, not an enforced
zero-map rule. The simulated BO3 selects Ancient, Mirage and Dust2, giving Spirit
44.22%; the old raw BO3 winner chance is 44.17%. BO1 Dust2 gives 46.31%; BO5
Ancient/Mirage/Cache/Nuke/Dust2 gives 43.92%. These are research examples, not
published replacements. Anubis is absent from those predicted veto outcomes.

### Interpretation and limitations

- The initial audit independently reproduces the old shape result on the current
  later slice: shape 0.15 minus 0.5 log loss -0.004117, series-cluster 95% CI
  [-0.007415, -0.000810]. Against flat the difference is -0.000451
  [-0.001859, +0.000957]. Smaller spread is justified for the existing feature
  construction; it does not prove map strength cannot be modeled better.
- On that same later slice, favorites with **zero recorded games**, facing an
  opponent with 3+, win 54.05% (37 maps / 30 series; series-cluster CI
  38.24-70.27%). Favorites with **a recorded 0% rate and at least one game** win
  48.33% (60 maps / 58 series; CI 36.07-61.02%). Neither supports an unconditional
  rule that these teams must always be underdogs. There are no zero-game favorites
  against opponents with 10+ games in this slice.
- The model's fixed blend coefficients were fitted through 2025-10-08. Early
  diagnostic folds therefore are not a reconstruction of what parameter estimates
  were available at that historical date, even though all feature rows are pre-day.
  The later slice is reported separately. Historical roster flags retain the
  existing pipeline's known present-day-source caveat; this evaluator adds no
  roster data and does not repair that provenance limitation.
- The primary named-map comparator uses raw BO3-level pool probabilities, as the
  preceding shape study did. It does not validate calibrated format-specific UI
  probabilities or equate shared-shock marginal and conditional-on-play values.
- Real vetoes remain unobserved. All played-map accuracy results are conditional
  on actual historical selection. They do not score maps that never survived it.

### Artifact and integration contract

The retained local run is `D:\Temp\faceoff-map-strength-2026-11-13\`:
`protocol.md`, `provenance.json`, `report.json`, `folds.json`, `maps.json`,
`series.json`, and `research-artifact.json`. Provenance stores the input, source
and protocol hashes before scoring; folds retain every train-only grid choice.
The research artifact is the final outer fold's seven-coefficient fit, not a
silently refitted production model.

After review, reproducibility hardening added the complete frozen observations,
dependency-source copies, roster checksum and offline replay described above. It
does not change candidates, folds, labels, objectives, model fitting or gate rules.
The hardened rerun and replay are retained under
`D:\Temp\faceoff-map-strength-2026-11-13-frozen\` and
`D:\Temp\faceoff-map-strength-2026-11-13-replay\`, respectively. The original run
remains intact. The hardened run reproduced the original map and series metrics
and gate exactly. Replay from `frozen-observations.json.gz` reproduced the
metrics, all fold fits, paired intervals and gate exactly, without rereading
match or roster history. The frozen snapshot is 1,008,599 gzip bytes, with
2,525 engine inputs and 5,660 training/scoring map observations. Snapshot SHA-256:
`f5f3859b12e2f45224b2f0377d8efcf45d4b7e7ba6b8bc03478275e6ef19b5de`.

`map_strength.predict_map(input, map, artifact, baseline=None)` exposes the point,
90-day S/A evidence and an explicitly unvalidated heuristic band. `baseline` is
a flat **map** chance; when omitted it is derived from the raw BO3 factor blend
only while the artifact's pinned predictor/veto source hashes and full baseline
config still match. A changed or unpinned implicit baseline raises an error. For
forward research, supply the explicitly frozen baseline or preserve that pinned
source/config; this work does not deploy a forward shadow service.
`predict_match(input, artifact, best_of=3, baseline=None, maps=None)` uses the
existing veto selection and exposes map marginals, probabilities conditional on
being played, play probabilities, and a freely aggregated series chance.
`aggregate` preserves map marginals under the shared shock, not the old series
winner chance. No artifact is loaded automatically and no production path imports
or enables the candidate as part of this work.
