# Rated-plane correction: S/A-only Elo

Date: 2026-11-09. Decision: ADR-001 amendment 4.

**Reversed 2026-11-10 (ADR-001 amendment 5, owner's decision):** the 0.25 lower-tier Elo
weight is back. This page is kept as the measured cost of weight zero.

## Decision

`data/matches.json` (S/A series) is again the sole input to champion Elo, the
blend and every probability. `data/matches_lower.json` remains context and
display data only. Existing append-only ledger entries are historical records
and are not rewritten.

The correction is contractual, not a backtest promotion. The prior B-tier Elo
path performed slightly better on held-out proper scoring rules, so that cost
is reported rather than hidden.

## Paired impact

Both variants use the same 703-match chronological test set
(2025-12-11 through 2026-11-03), predictor weights and S/A features. The only
difference is lower-tier series Elo weight 0.25 versus 0.

| Raw engine | B-tier Elo 0.25 | S/A-only Elo | S/A-only minus prior |
|---|---:|---:|---:|
| Accuracy | 64.86% | 65.29% | +0.43pp |
| Log loss | 0.62513 | 0.62832 | +0.00319 |
| Brier | 0.21778 | 0.21918 | +0.00139 |
| ECE10 | 0.03414 | 0.04374 | +0.00960 |

The S/A-only probabilities differ by 2.70pp mean absolute and 1.25pp median
absolute. The 90th percentile change is 7.71pp, the maximum is 31.98pp, and
47/703 winner directions flip. This is a material model-state correction.

## Weight and calibration checks

The existing stdlib fitting workflow selected L2 lambda 100 on the S/A-only
train/validation split. It proposed reducing only meaningful base weight:
`w_base` 0.7955 to 0.7113. On the untouched test set it changed log loss from
0.6283 to 0.6257 and Brier from 0.2192 to 0.2181, but the paired intervals
included no improvement (log-loss difference 95% CI
`[-0.0056, +0.0004]`; Brier `[-0.0022, +0.0000]`). The proposed weights are
therefore not shipped.

Applying the currently published slope-only calibration coefficient
(`a = 0.8394179339`) to the S/A-only test probabilities gives log loss
0.62551, Brier 0.21794 and ECE10 0.01681. This is only a compatibility
diagnostic: that coefficient was fitted later from ledger calls spanning
multiple model states, so it is not a clean held-out S/A-only calibration
claim. The calibration artifact and its history are not rewritten.

## Operational consequences

- New calls are built from S/A-only point-in-time state and receive different
  input hashes where lower-tier Elo previously mattered.
- Open calls may be superseded normally by the ledger recorder; old calls and
  their honest `recorded_at` remain unchanged.
- The free matchup simulator computes odds from S/A history too. It may still
  show clearly labelled lower-tier form as context.
- No Monte Carlo migration, daily shadow activation or Pro use is part of this
  correction.
