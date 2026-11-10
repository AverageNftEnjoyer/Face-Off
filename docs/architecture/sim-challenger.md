# Monte Carlo BO3 challenger

Status: built 2026-11-09; production CLI available, daily activation deferred.
The original gate remains the production default. A revised gate exists only
as an explicit shadow-validation config pending owner review.

This is deterministic code, not an LLM feature. It is a challenger and content
layer beside the champion; it never emits a pick and never changes a published
probability. Only the rated-plane state already captured by the prediction
ledger is accepted. No context-plane record, odds fetch, bookmaker API, order
placement or parlay builder is involved.

## Inputs

`model/sim.py` consumes an existing
`prediction_ledger.state_snapshot.engine_input`, not a new repo format:

- `team_a`, `team_b`
- `rating_a`, `rating_b` (the existing rating units: Elo is
  `1500 + (rating - 1) * 2000`)
- `map_pool` (exactly seven maps)
- `maps_raw_a`, `maps_raw_b` (`{map: [90-day win rate, maps played]}`)
- `roster_a`, `roster_b` (`standin`, `missing_igl`)

The caller also supplies `match_id`, integer `seed`, and optionally the
de-vigged probability of team A. The module never fetches a price.

## Estimator and assumptions

1. The Elo series expectation is inverted through `P = p²(3 - 2p)` to get the
   map-neutral head-to-head chance.
2. For each team and map, observed wins get a Beta prior centred on that
   team's pooled 90-day map rate. The prior strength is 10 maps:
   `alpha = 10 * prior + wins`, `beta = 10 * (1-prior) + losses`. This is the
   existing Faceoff map shrinkage strength. An 8–14 map sample therefore gets
   44–58% of the posterior weight, appropriate for the stated thin slice.
3. Each team's map logit residual from its own pool average is added to the
   neutral head-to-head map logit. This residual weight is 1.0, an unfitted
   challenger assumption.
4. The reported uncertainty is the Beta posterior variance propagated to the
   matchup chance with the delta method, shown as an approximate central 80%
   interval. Elo and roster uncertainty are not invented.
5. Roster odds multipliers are applied here and nowhere else:
   stand-in 0.85, missing IGL 0.77, both 0.68. These are the current measured
   owner values, not the superseded 0.92/0.88/0.84 values.
6. Veto order is configurable and defaults to
   A ban, B ban, A pick, B pick, A ban, B ban, decider. A team bans the
   opponent's strongest remaining map and picks its own strongest. It is
   deterministic; computing it once is equivalent to repeating it in every
   run.
7. Maps are conditionally independent in v1. The champion's correlated
   scoreline shock is deliberately not copied into this independent
   challenger.

The often-repeated “65% favourite becomes 51.4% after veto” number is an
unverified research example. The acceptance fixture requires the same
direction and rough magnitude, not that decimal in production.

## Data-sufficiency gate

The module is silent unless both teams have:

- at least 20 total maps in the 90-day records;
- at least five pool maps with three or more maps of evidence; and
- at least three maps of evidence on every map selected by the veto.

A match involving `PRIVATE` is always gated. A gated envelope contains
`insufficient_data: true`, reason codes and `result: null`; it contains no
probability, scoreline or edge.

These thresholds are product assumptions, not fitted cut points. Twenty maps
prevents a pooled prior from being built on a handful of results, five maps
prevents the veto from being driven mostly by missing values, and three on a
selected map is the smallest sample allowed to survive shrinkage. Validation
reports coverage so tightening the gate cannot be hidden.

`REVISED_GATE_CONFIG` is a shadow-only candidate: it keeps the 20-total-map
floor but removes the five-of-seven and selected-map minima. Beta shrinkage
already handles thin map evidence: an unplayed map adds no map-specific
residual and retains maximum uncertainty. Twenty maps bounds the pooled
prior's worst-case raw standard error at `sqrt(0.25 / 20) = 11.2pp`. This
config has a separate model version and does not mutate `CONFIG`, the writer,
refresh wiring, or any published output.

## Output contract

The formal contract is
[`sim-result.schema.json`](sim-result.schema.json). An eligible result is JSON
schema version 1 and contains:

- identity: `match_id`, `teams`, `inputs_hash`, `model_version`;
- reproducibility: `sims_run` (10,000), `seed`, `generated_at`;
- veto/map inputs: ordered map 1, map 2 and decider, each exact probability,
  team samples, posterior rates and uncertainty;
- results: both series win counts/probabilities, all four scoreline
  counts/probabilities, most common scoreline, and per-map win counts;
- exact check: exact BO3 probability and simulation error, which must be at
  most 1 percentage point;
- market comparison: supplied de-vigged team-A probability, both edges in
  points, the 4.5-point threshold and a +EV boolean for each side.

There is intentionally no `pick` field. “Team X wins N of 10,000 sims” is a
simulation count, not a replacement for the champion's evidence rule.
`model.sim.validate_result` is the stdlib contract validator. Canonical JSON of
the model inputs, supplied price and effective config is SHA-256 hashed as
`inputs_hash`.

## Reproduction and commands

Pure file input:

```text
python model/sim.py scratch/sim-input.json --generated-at 2026-11-09T00:00:00Z
```

The file is `{match_id, engine_input, seed, de_vigged_price_a?}`. Reusing the
logged engine input, price, seed and generated timestamp reproduces the whole
JSON result. The modeled fields reproduce without fixing the timestamp.

Persist beside a champion entry:

```text
python ledger/sim_record.py PREDICTION_ID --seed 123 --price-a 0.55 --dry-run
python ledger/sim_record.py PREDICTION_ID --seed 123 --price-a 0.55
```

The writer verifies the champion input hash, refuses a gate or failed exact
check, and refuses state-purity defects. Postgres supplies `recorded_at`.
Migration 0015 stores the result in append-only `simulation_results`, anchored
to the champion entry's immutable `entry_hash`. It does not alter the
`prediction_ledger` chain.

Validation:

```text
python evaluation/sim_validation.py --ledger postgres --output scratch/sim-validation.json
```

It evaluates scored BO3 champion entries from 2026-01-01 using each entry's
recorded point-in-time input. Challenger and champion log loss/Brier use the
identical eligible subset; calibration, a rule-level gate waterfall, and a
veto/no-veto ablation are included. The report keeps production `CONFIG`
beside a shadow-only candidate that retains the 20-total-map floor but removes
the redundant per-map floors; it does not activate that candidate. Each
variant's verdict says plainly whether the challenger wins, loses or ties. The
full current ledger metric is reference only because the gate changes the
subset. The snapshots contain already-truncated 90-day aggregates, so this
ledger-only report cannot measure the 90-day cutoff's counterfactual
exclusions. Exact probabilities are scored on every gate-passing row,
including seeded simulations rejected by the ±1pp publication check. A
matches-known-now observed-map diagnostic is reported separately and never
treated as a promotion comparison.

## Refresh wiring (not activated)

The eventual daily step belongs after `pipeline/ledger_refresh.py` has recorded
new champion entries and before reports/checkpoint publication:

1. an approved server-side component supplies a de-vigged team-A price;
2. derive a stable seed from the champion prediction id and model version;
3. call `ledger/sim_record.py` for each new eligible champion entry;
4. expose results only through the future authenticated Pro API.

No step is active now because there is no approved supplied-price artifact.
The module must not solve that boundary by fetching odds itself.

## Acceptance

- Fixed-p simulations agree with `p²(3-2p)` within 1 point at 10,000 runs.
- The synthetic veto fixture moves a naive ~65% series favourite toward ~51%.
- Thin samples move toward the prior.
- Fixed input, seed and timestamp produce identical JSON.
- Thin and `PRIVATE` cases contain no modeled numbers.
- A worked supplied price has correct edge and +EV flags.
- Current-corpus validation reports paired metrics and an explicit verdict;
  database unavailability is a blocker, never a reason to invent a result.
