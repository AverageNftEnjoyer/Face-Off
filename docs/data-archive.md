# Archived research reports (`archive/` in Neon)

Twenty-two research reports that once sat in `data/` as local-only files (gitignored, never
read by the site or the pipeline) are kept in Neon's `data_files` table under the
`archive/` prefix, moved there on 2026-10-22. They are the evidence behind past model
decisions and may be useful again: before revisiting a decision, read the report that
settled it.

## Reading one

```sh
python - <<'EOF'
import sys; sys.path[:0] = ["db"]
import datastore
print(datastore.remote("archive/fit_report.json").decode())
EOF
```

`python db/datasync.py status` counts them. `pull` and `push` leave them alone (they are
never in the working copy). To keep a new research report the same way:
`python db/datasync.py archive data/<report>.json` (it uploads the file under `archive/`
and deletes the local copy).

All numbers below are as of the run that wrote each report (mostly 2026-10-08 to
2026-10-19); the data has moved on since.

## Model evaluation

| File | Written by | What it is |
|---|---|---|
| `backtest_report.md` | `model/backtest.py` | The engine backtest in prose: series counts by best-of, the train/test split, the temperature fitted on train only, accuracy / Brier / log loss on the held-out test. The JSON version (`backtest_report.json`) is live data, not archived. |
| `fit_report.json` | `evaluation/fit_weights.py` | Weight fit for the engine's factors (base Elo, 30-day form, 5-series form, head-to-head, veto, temperature): current vs proposed weights, validation log loss by ridge lambda, test metrics with a reliability table, a roster bootstrap. Its proposal (form and veto weights near zero) was not shipped. |
| `lower_tier_report.json` | `model/backtest.py` (lower-tier variants) | Whether B-tier results should move the rated Elo: variants by lower-tier weight against the S/A primary set, end-of-data ratings per variant, a leakage check. Basis of the context wall (`backtest.LOWER_TIER_ELO_WEIGHT` pinned at 0). |
| `roster_rating_report.json` | (script no longer in the repo) | Roster-change rating resets (e.g. reset Elo on a 3+ player change): variants on 742 primary series, every reset applied with examples, leakage check. `winner: null`: no variant beat the base. |
| `mismatch_report.json` | (script no longer in the repo) | Calibration of mismatched games (large Elo gaps, newcomers): out-of-fold configs, temperature per fold, top-80% / top-75% stated vs actual win rates, an Elo-gap table, acceptance checks. `ALL: false`: nothing shipped. |
| `newcomer_report.json` | `evaluation/newcomer_check.py` | Start Elo for teams new to the data (A) and an engine newcomer factor (B), chosen per walk-forward fold. Live start offset 150. |
| `newcomer_report_feature.json` | `evaluation/newcomer_check.py` (feature mode) | The newcomer offset as a feature: out-of-fold results for newcomers vs everyone, paired tests, log loss by offset, acceptance (`ALL: false`). |
| `lineup_eval_report.json` | (script no longer in the repo) | Does knowing the actual lineup (stand-ins) improve on Elo alone? Strict (known before the match) vs oracle (known after) lineups on 1,134 series. Verdict `FAIL`: no reliable gain. |
| `map_depth_report.json` | (script no longer in the repo) | Map-pool depth / breadth / veto comfort as extra signals: out-of-fold coefficients by fold, paired tests vs the base model (not significant), `ship_primary: false`. |

## Data quality

| File | Written by | What it is |
|---|---|---|
| `cross_source_report.json` | `checks/cross_source_check.py` | Liquipedia results against the second source (Valve's results): overlap window, coverage, winner agreement (100% on 2,191 matched series), opponent-identity mismatches by name (e.g. "Monte" vs "Luminosity Gaming"). The data gates still run this check every refresh; the file is the last full report. |

## Veto model research (veto-v2)

The map-veto simulator was refitted in phases, each a held-out test of one change (split:
train to 2025-11-05, test from 2025-11-07). Phase reports with an `a` suffix are the
re-gated runs after the exclusion alpha changed. What shipped is in `model/predictor.py`
CONFIG (`veto_*`) and ARCHITECTURE.md's change log.

| File | What it is |
|---|---|
| `veto_fit_report.json` | Summary of every phase: config snapshots, the test-evaluation log (13 test evaluations), notes on the overrides. |
| `veto_phase0_report.json` | Baselines: the comfort-simulator reference, a uniform legal veto, chance levels (pick-set hit 2/7, decider 1/7). |
| `veto_phase1_report.json`, `veto_phase1a_report.json` | Phase 1: per-step ban / pick strength parameters. 1a failed the gate (one held-out series at probability 0). |
| `veto_phase2_report.json`, `veto_phase2a_report.json` | Phase 2: refit with exclusion alpha 0.01; log likelihood better, pick-set hit not significantly. |
| `veto_phase3_report.json`, `veto_phase3a_report.json` | Phase 3: team habits (`veto_use_habits`, k 4): pick-set hit significantly better (+2.3 to +2.6 points). |
| `veto_phase6_report.json`, `veto_phase6a_report.json` | Phase 6: best-of-one vetoes (360 series); `passed: false`. |
| `veto_phase7_report.json` | Phase 7: candidate changes such as habit decay (half-life 120 days); none enabled. |
| `ban_patterns_report.json` | (script `scripts/ban_patterns.py`, no longer in the repo) Five questions about ban and pick habits: held-out latent model, strength split, lineup-driven habits, a walk-forward habit feature, the shipped point veto vs played maps; with ranked recommendations (first: recency-decayed habit evidence instead of a flat 90-day window) and caveats (bans are inferred, not in the data). |
