# Monte Carlo challenger: current-ledger gate review

Date: 2026-11-09. Models: `sim-v1` and shadow-only
`sim-v1-gate-total20-shadow`. Run timestamp fixed to
`2026-11-09T00:00:00Z` for reproduction.

## Verdict

The original gate's challenger loses. The principled shadow gate's challenger
beats the champion on the identical 410-row subset:

| Gate / model | Publishable N | Log loss | Brier |
|---|---:|---:|---:|
| Original challenger | 60 | 0.70579 | 0.25204 |
| Original paired champion | 60 | 0.69257 | 0.24866 |
| Total-20 shadow challenger | 410 | 0.62442 | 0.21830 |
| Total-20 paired champion | 410 | 0.62757 | 0.21928 |

The shadow result improves both coverage and paired metrics, so it does not
fail the stated coverage/accuracy rule. It remains a challenger finding, not
authority to replace the champion, activate the daily pipeline, publish Pro
outputs, or apply the result-table migration. The historical champion
benchmark of 0.6248 is on a different corpus; the shadow challenger's 0.62442
is numerically lower, but only the paired 410-row comparison supports a
winner/loser claim.

## Coverage waterfall

The current database held 943 scored champion entries, including 802 BO3s
with recorded point-in-time engine input.

| Rule | Killed alone | Killed next | Remaining |
|---|---:|---:|---:|
| S/A rated plane | 0 | 0 | 802 |
| 90-day window | not identifiable | not identifiable | — |
| At least 20 total maps per team | 381 | 381 | 421 |
| At least 3 plays on 5/7 maps | 486 | 108 | 313 |
| At least 3 plays on veto-selected maps | 735 | 251 | 62 |
| PRIVATE roster | 0 | 0 | 62 |

The binding rule is the veto-selected-map minimum. Standalone counts ask
whether a rule fails without considering the others; sequential counts apply
the rules in table order. The S/A rule defines the ledger universe rather than
acting as a filter here: context-plane data is never admitted. The ledger
snapshot contains only already-truncated 90-day aggregates, so it cannot
measure the counterfactual number excluded by the 90-day cutoff. That requires
historical rated-plane map events and is not guessed.

Under the original gate, 740 rows were insufficient, 60 were publishable, and
2 were simulation/exact-check defects. Under the shadow gate, 381 rows were
insufficient, 410 were publishable, and 11 were simulation/exact-check
defects. Gate-pass coverage before the seeded check therefore rises from
62/802 (7.7%) to 421/802 (52.5%); publishable coverage rises from 60/802
(7.5%) to 410/802 (51.1%).

## Veto ablation on the original 60 rows

The no-veto challenger uses the mean of all seven map estimates as one fixed
per-map probability. This removes map selection while retaining the estimator.

| Same 60 rows | Log loss | Brier |
|---|---:|---:|
| Champion | 0.69257 | 0.24866 |
| Challenger, no veto | 0.69846 | 0.24898 |
| Challenger, with veto | 0.70579 | 0.25204 |
| Exact probability, no veto | 0.70058 | 0.25017 |
| Exact probability, with veto | 0.70802 | 0.25312 |

Both challenger forms lose to the champion, and veto is worse than no veto.
The initial accuracy loss is therefore not explained by low coverage alone.
The same direction in exact probabilities shows it is not a seeded-RNG
artifact.

## Exact-probability follow-up on every gate-passing row

The 10,000-run acceptance check randomly suppresses occasional rows. The
model comparison therefore also scores exact BO3 probabilities on all rows
that pass the evidence gate, while continuing to suppress failed simulation
outputs from publication.

| Gate / exact probability | N | Log loss | Brier |
|---|---:|---:|---:|
| Original paired champion | 62 | 0.68858 | 0.24691 |
| Original no veto | 62 | 0.69376 | 0.24726 |
| Original predicted veto | 62 | 0.70052 | 0.24991 |
| Total-20 paired champion | 421 | 0.62678 | 0.21894 |
| Total-20 no veto | 421 | 0.61907 | 0.21603 |
| Total-20 predicted veto | 421 | 0.62256 | 0.21749 |

On the revised cohort, the challenger beats the paired historical champion,
but deterministic veto gives back 0.00349 log loss and 0.00146 Brier versus
the same estimator without veto. No-veto is the stronger challenger. The
historical champion snapshots in this report predate ADR-001 amendment 4 and
therefore contain the then-current lower-tier Elo contribution; this report
does not measure the corrected S/A-only champion.

As a limited estimator diagnostic, the harness joins current
`matches.json` map order by Liquipedia id. All three observed maps exist only
for series that reached a decider: the resulting oracle is outcome-selected
(173 rows, log loss 0.67325) and is not a valid promotion comparison. Full
veto validation remains blocked because Liquipedia does not provide bans,
picker identity, veto starter, or an unplayed decider.

## Revised gate rationale

The shadow candidate keeps the S/A hard wall, PRIVATE silence, and the
20-total-map floor. It removes both per-map count rules and lets the existing
Beta shrinkage (`k=10`) handle thin and absent maps. This was specified from
the estimator and evidence precision, not selected by scanning outcomes:

- with 20 total maps, the worst-case raw standard error of the pooled team
  prior is `sqrt(0.25 / 20) = 11.2pp`;
- an unplayed map contributes no map-specific residual, remains at the pooled
  prior, and carries the widest uncertainty;
- requiring five observed maps and then requiring observations on every
  selected map duplicates the purpose of shrinkage and lets an endogenous
  veto become the dominant availability gate.

The hard 90-day cutoff is unchanged because the available ledger cannot
evaluate recency weighting. A recency-weighted alternative needs historical
S/A map events and is a separate shadow experiment.

## Calibration

Favourite confidence is bucketed in five-point bands. Sparse original-gate
buckets are descriptive only.

| Challenger | N | Stated | Realized |
|---|---:|---:|---:|
| Original 50–55% | 8 | 52.72% | 75.00% |
| Original 55–60% | 9 | 57.35% | 33.33% |
| Original 60–65% | 16 | 62.62% | 50.00% |
| Original 65–70% | 9 | 67.23% | 77.78% |
| Original 70–75% | 8 | 71.88% | 62.50% |
| Original 75–80% | 4 | 77.97% | 25.00% |
| Original 80–85% | 2 | 82.34% | 100.00% |
| Original 85–90% | 2 | 86.94% | 100.00% |
| Original 90–95% | 2 | 92.15% | 50.00% |
| Shadow 50–55% | 71 | 52.53% | 57.75% |
| Shadow 55–60% | 57 | 57.35% | 57.89% |
| Shadow 60–65% | 76 | 62.40% | 55.26% |
| Shadow 65–70% | 62 | 67.43% | 70.97% |
| Shadow 70–75% | 48 | 72.38% | 66.67% |
| Shadow 75–80% | 37 | 77.38% | 70.27% |
| Shadow 80–85% | 29 | 82.15% | 79.31% |
| Shadow 85–90% | 21 | 86.96% | 95.24% |
| Shadow 90–95% | 9 | 92.62% | 88.89% |

## Fixed-p acceptance

At 10,000 runs:

| Per-map p | Exact BO3 | Simulated | Absolute error |
|---:|---:|---:|---:|
| 0.40 | 0.3520 | 0.3445 | 0.75pp |
| 0.50 | 0.5000 | 0.5047 | 0.47pp |
| 0.60 | 0.6480 | 0.6451 | 0.29pp |

All pass the ±1pp acceptance bound. Corpus defects are plausible tail events
under that hard roughly-two-standard-error bound; the product rule remains to
flag them and publish no simulation rather than silently accept divergence.

## Interpretation

- The original gate is too restrictive and its veto-selected-map rule is the
  binding exclusion.
- Veto hurts the original 60-row cohort. That remains a model concern even
  though the wider shadow cohort beats its paired champion.
- The total-20 candidate is principled and passes this retrospective check,
  but requires owner review and a future out-of-sample shadow run.
- The exact formulas remain the probability source of truth; 10,000 draws are
  a reproducible presentation and diagnostic layer.
- No production migration, pipeline activation, or Pro use is approved by
  this report.

Command and full report shape:

```text
python evaluation/sim_validation.py --ledger postgres --output scratch/sim-validation.json
```
