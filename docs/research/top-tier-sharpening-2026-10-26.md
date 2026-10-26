# Top-tier sharpening (2026-10-26)

**Status: closed, FAIL. Nothing shipped; no model, weight or calibration changed.** Both
pre-registered variants fail every part of the bar, against raw Elo and on top of the calibration
layer. Results below the pre-registration.

The engine-overhaul study ([engine-overhaul-2026-10-14.md](engine-overhaul-2026-10-14.md),
section 2 and section 7, item 1) found one systematic Elo error: between two top-20 teams the Elo
favourite wins more often than Elo says (+5.2 pp in the 50-60% band, n = 304; +4.2 pp at 70-80%,
n = 157). This study tests, out of sample, whether one "sharpen top-tier matches" adjustment
fixes it. Code: `evaluation/topsharp_eval.py` (reads data, writes nothing to `data/`).

## Pre-registration

Written before any run of the evaluation. Not edited after the first run (bugs excepted, each
disclosed under "Deviations" in the results).

**Rows and folds.** Exactly `evaluation/walkforward.py`'s: the S/A dataset from
`backtest.build_dataset(load_matches(), load_lower())`, eval rows = BO3 series where both teams
have >= 5 prior series (`backtest.select_eval`), folds from `walkforward.blocks` (expanding
window, first test block at the date of eval row 400, 91-day blocks, every training row dated
before its block). Features of day D use only results dated before D. The held-out set is the
union of the test blocks. Because the rows are BO3 only, there is no format variant.

**Baseline.** Elo-only: `p_elo`, the point-in-time Elo expectation in each row's `meta`, no
fitting. Its pooled out-of-fold log loss is reported first (the overhaul had 0.6156 on n = 1,266
at commit `acd0ac6`; the data has grown since, so the number will differ).

**Top-20 (TOP rows).** On match day D, a team's rank is its position in the site's ranking rule
as of the end of day D-1: the teams `viewer/events.rank_active` admits (at least one rated S/A
series before D, and a series of any tier in the 90 days before D), ordered by series Elo after
every result dated before D, best first, ties by name. Computed inside `build_dataset`'s
`on_day` hook, which runs before day D's features and before day D is folded in. A TOP row is one
where both teams rank 1-20. A team outside the ranking has no rank and is never TOP.

**Variants (two, no more).**
- **V1, flat.** On TOP rows only: `logit p = s * logit(p_elo)`; every other row keeps `p_elo`.
  `s >= 1`, one value per fold, fitted by maximum likelihood on that fold's training TOP rows
  only (golden-section search on [1, 4]; a best fit below 1 is set to 1).
- **V2, rank-smooth.** On every row: `logit p = s * logit(p_elo)` with
  `s = 1 + c * w`, `w = max(0, 1 - (r_max - 1) / 40)`, where `r_max` is the worse (larger) of
  the two teams' ranks; `w = 0` when either team is unranked. So two rank-1 teams get the full
  `c`, a rank-21 weaker side gets half, rank 41 or worse gets none. `c >= 0`, one value per fold,
  fitted by maximum likelihood on all of that fold's training rows (golden-section search on
  [0, 4]; a best fit below 0 is set to 0).

Since `s >= 1`, neither variant can change which team is the favourite: both have zero
disagreement calls with Elo by construction. The underdog column is reported anyway (calls
against the Elo favourite, and the Elo favourite's TOP hit rate).

**Multiplicity.** Two variants. The overhaul used 97.5% CIs; with two variants the CIs here are
Bonferroni-tightened to **98.75%** (two-sided alpha 0.0125). Paired bootstrap: 10,000 resamples
(seed 20261026) of the per-row log-loss difference (variant minus baseline), percentile interval;
TOP CIs resample TOP rows, ALL CIs resample all held-out rows. 97.5% intervals are printed too,
for comparison only; verdicts use 98.75%.

**Pass bar (primary: against raw Elo-only).** A variant passes only if all hold:
- **P1** TOP log-loss delta: the 98.75% CI lies entirely below zero.
- **P2** ALL log-loss delta: point estimate <= 0 (not worse on all rows).
- **P3** TOP calibration: in the favourite view (stated = max(p, 1 - p), actual = the favourite's
  win rate), every band 50-60, 60-70, 70-80, 80-90, 90-100% that holds >= 30 TOP rows under the
  variant has |actual - stated| <= 3.0 pp.

The study **passes** if at least one variant passes (if both do, V1 is preferred as the simpler).
It **fails** otherwise, including: P1's CI touching or crossing zero; the ALL point estimate
above zero; any scored TOP band off by more than 3 pp; or `s` (V1) / `c` (V2) at its floor in a
majority of folds. A fail is reported as a fail; no variant, band, threshold or window is added
or changed after the first run.

**Interaction with the calibration layer (secondary, reported for both variants).** The site
publishes `calibration.apply(version, raw)`; the version in force is 4 (`data/calibration.json`:
Platt slope-only, a = 0.85405, b = 0), a global softening of the engine's raw probability.
- Baseline-with-layer: `sigmoid(a * logit(p_elo))`.
- Variant-with-layer: the layer applied after the sharpening,
  `sigmoid(a * s * logit(p_elo))`, with `s` (V1) or `c` (V2) **refitted per fold on training rows
  with the layer in place** (same bounds).
- The same P1-P3 bar is applied and reported. A variant that passes the primary bar but fails
  here is labelled "passes against raw Elo only; not shippable on top of the current layer".
- Caveat stated up front: version 4 was fitted on ledger entries from the last 180 days, which
  overlap the latest test blocks, and it was fitted on the shipped engine's raw probability, not
  Elo-only. It is the same fixed map in both arms, so the sharpening comparison stays fair.

**Descriptive only (no verdict).** Per fold: fitted `s` / `c`, and walkforward's global Elo
Platt slope (`fit_platt` on the fold's training rows) for context. The shipped engine
(`predictor.CONFIG` as of today) raw and with the layer: TOP favourite-view calibration on the
clean window after 2025-10-08 (its weights were fitted on data before then).

**Leakage check.** (1) For 10 eval days D sampled with a fixed seed, invert the winner of every
S/A and lower-tier series dated >= D and rebuild: every day-D row's `p_elo`, ranks and TOP flag
must be bit-identical. (2) A deliberately leaky build (day D's S/A results folded in before day
D's features and ranks) must change some of them under the same perturbation, so the check has
teeth. (3) `walkforward.blocks` asserts every training row predates its test block.

**Outputs.** Printed report only; nothing written to `data/`.

## Results

**Verdict: FAIL.** Neither variant passes P1, P2 or P3, against raw Elo or with the layer.
Sharpening fitted on past top-tier matches made later top-tier forecasts slightly *worse*.

**Checkability.**
- Pre-registration written 2026-10-26, first run 2026-10-26T22:44:51Z.
- SHA-256 of the whole doc as it stood before the first run (LF line endings):
  `0951bcdd190ed6fc584d0b34f15529f4a0c3e6075af92f79e7e14b6d42bcd749`. Taken at 2026-10-26T22:43:17Z.
- SHA-256 of the "Pre-registration" section alone, from the line `## Pre-registration` up to (not
  including) the line `## Results`, LF line endings (5,758 bytes), which a reader can recompute:
  `50cbcf504df75d04a75648e1b400f01e0777a51637d6a1e2c1dbe5c123656b2a`.
- SHA-256 of `evaluation/topsharp_eval.py` at the first run:
  `d7ce2bb28f41aa104a7d3eda50ee4e0f433d3ce896a456b24059f53a4387c9f9`.

**Deviations.** None in the method. After the first run one print line was extended to show the
ALL log loss before and after (display only); every number was identical in the second, full run.
The first fold trains on 399 rows, not 400: that is `walkforward.blocks` cutting at the date of
eval row 400, so same-day rows go to the test block, as in the overhaul.

### 1. Baseline, reproduced

| Run | Held-out window | n ALL | n TOP | Elo-only log loss, ALL | TOP |
|---|---|---|---|---|---|
| Overhaul, commit `acd0ac6` | to 2026-10-14 | 1,266 | 799 | 0.6156 | n/a |
| This study, current data | 2024-11-02 to 2026-10-26 | 1,310 | 733 | **0.6153** | **0.6208** |

- ALL reproduces closely; the 44 extra rows are the data that arrived since.
- TOP has fewer rows (733 vs 799). The overhaul's code was not kept, so its top-20 rule is
  unknown; this study uses the site's ranking rule (pre-registered above), which leaves out teams
  without a recent series.
- On these rows the Elo top-tier gap is still there in the coin-flip band (+4.4 pp, n = 293) but
  smaller elsewhere (70-80%: +1.5 pp, n = 139, against +4.2 pp in the overhaul).

### 2. Log-loss change against Elo-only (negative is better), 98.75% paired-bootstrap CIs

| Variant | Arm | ALL | TOP | P1 | P2 | P3 | Result |
|---|---|---|---|---|---|---|---|
| V1 flat | raw Elo | +0.0009 [−0.0013, +0.0035] | +0.0017 [−0.0024, +0.0064] | no | no | no | **FAIL** |
| V2 rank-smooth | raw Elo | +0.0008 [−0.0006, +0.0025] | +0.0009 [−0.0016, +0.0039] | no | no | no | **FAIL** |
| V1 flat | with layer v4 | +0.0003 [−0.0041, +0.0052] | +0.0006 [−0.0074, +0.0093] | no | no | no | **FAIL** |
| V2 rank-smooth | with layer v4 | +0.0005 [−0.0032, +0.0046] | +0.0004 [−0.0060, +0.0076] | no | no | no | **FAIL** |

- Every point estimate is above zero: sharpening made held-out forecasts worse, though no
  difference is significant. At 97.5% the intervals are barely narrower (V1 raw TOP:
  [−0.0020, +0.0059]).
- Log loss, raw arm: ALL 0.6153 → 0.6162 (V1), 0.6161 (V2); TOP 0.6208 → 0.6225 (V1),
  0.6217 (V2).
- Log loss, layer arm: ALL 0.6168 → 0.6171 (V1), 0.6173 (V2); TOP 0.6225 → 0.6231 (V1),
  0.6229 (V2).
- **Disagreement calls: 0 for every variant**, as pre-registered (s ≥ 1 never flips the
  favourite). The Elo favourite won 491 of 733 TOP matches (67.0%); no variant changes that.
- The floor rule was not the cause: V1 raw sat at s = 1 in 2 of 8 folds, V2 raw at c = 0 in 3 of
  8, so the fits did move off the floor.

### 3. Fitted coefficients per fold (training rows only)

| Test block from | Train (TOP) | Test (TOP) | Global Elo slope | V1 s, raw | V1 s, layer | V2 c, raw | V2 c, layer |
|---|---|---|---|---|---|---|---|
| 2024-11-02 | 399 (263) | 59 (38) | 0.817 | 1.000 | 1.007 | 0.000 | 0.000 |
| 2025-02-01 | 458 (301) | 222 (139) | 0.898 | 1.000 | 1.127 | 0.000 | 0.096 |
| 2025-05-03 | 680 (440) | 147 (78) | 1.026 | 1.099 | 1.287 | 0.076 | 0.351 |
| 2025-08-02 | 827 (518) | 146 (86) | 1.103 | 1.264 | 1.481 | 0.261 | 0.566 |
| 2025-11-01 | 973 (604) | 106 (61) | 1.025 | 1.159 | 1.358 | 0.078 | 0.348 |
| 2026-01-31 | 1,079 (665) | 235 (141) | 0.999 | 1.111 | 1.301 | 0.022 | 0.282 |
| 2026-05-02 | 1,314 (806) | 181 (78) | 1.030 | 1.096 | 1.284 | 0.025 | 0.284 |
| 2026-08-01 | 1,495 (884) | 214 (112) | 1.028 | 1.034 | 1.210 | 0.000 | 0.226 |

- V1's fitted s peaked at 1.26 in mid-2025 and has fallen back toward 1 as data grew (1.03 in the
  last fold), so the training data itself now asks for almost no sharpening.
- The layer-arm coefficients are larger because they first have to undo the layer's softening
  (a = 0.854; 1 / 0.854 ≈ 1.17).

### 4. Calibration by band (favourite view: stated → actual, gap)

Bands with n ≥ 30 are scored; the 90-100% band is below that on TOP for every model.

| Model | Rows | 50-60% | 60-70% | 70-80% | 80-90% |
|---|---|---|---|---|---|
| Elo-only | ALL | n=514, **+1.6** | n=384, +1.4 | n=251, −1.0 | n=130, +3.7 |
| Elo-only | TOP | n=293, **+4.4** | n=227, +0.9 | n=139, +1.5 | n=66, +1.0 |
| V1 flat | ALL | n=492, +0.9 | n=377, +1.6 | n=252, −0.7 | n=147, +0.3 |
| V1 flat | TOP | n=271, **+3.3** | n=220, +1.3 | n=140, +2.0 | n=83, **−4.4** |
| V2 rank-smooth | ALL | n=502, +1.8 | n=380, +0.1 | n=254, −0.6 | n=138, +3.6 |
| V2 rank-smooth | TOP | n=286, **+4.4** | n=218, −0.8 | n=146, +2.8 | n=70, +0.4 |
| Elo + layer v4 | ALL | n=589, +3.5 | n=398, +1.2 | n=226, +3.2 | n=89, +4.5 |
| Elo + layer v4 | TOP | n=338, **+6.0** | n=234, +2.0 | n=121, +2.9 | n=39, **+3.4** |
| V1 flat + layer | TOP | n=275, **+3.6** | n=220, +1.4 | n=138, +1.8 | n=81, **−3.7** |
| V2 rank-smooth + layer | TOP | n=288, **+4.8** | n=222, −0.0 | n=142, +1.5 | n=68, −0.4 |

Gaps in percentage points; bold marks a scored band outside ±3 pp.

- **Why sharpening cannot fix it:** the top-tier error sits almost entirely in the coin-flip
  band. Stretching every top-tier probability enough to fix the 50-60% band overshoots the
  80-90% band (V1: +1.0 → −4.4 pp), so one slope trades one miss for another.
- The miss is also unstable over time. On the clean window (after 2025-10-08, TOP n = 421) the
  Elo-only TOP gaps are +1.3 (50-60%) and **−6.6** (70-80%), the opposite sign from the overhaul's
  +4.2 pp.

### 5. Interaction with the calibration layer in force

- Version 4 is a global slope 0.854: it softens every probability. On Elo-only it widens the
  top-tier coin-flip gap from +4.4 to +6.0 pp and costs 0.0015 log loss on ALL (0.6153 → 0.6168).
- That is expected rather than a fault: the layer was fitted on the shipped engine's raw output,
  not on Elo-only. The site publishes `layer(shipped engine)`, not `layer(Elo)`.
- Descriptive (clean window, n = 792, TOP 421; no verdict):
  - Log loss: shipped engine 0.6233, shipped + layer 0.6221, Elo-only 0.6218.
  - TOP gaps, shipped raw: +1.9 / +0.6 / −7.2 / −5.5 pp (50-60 / 60-70 / 70-80 / 80-90).
  - TOP gaps, shipped + layer: −0.7 / +2.1 / −0.7 / −0.9 pp (the 80-90 band holds n = 5).
  - So the number the site actually publishes is already within ±3 pp in every scored top-tier
    band on the clean window. Sharpening it would push it the wrong way: the shipped engine is
    over-confident on top-tier favourites, not under-confident.
- With the layer in place, the refitted sharpening still loses (section 2), so there is no
  version of this change that helps on top of the current layer.

### 6. Leakage

- **Clean build:** on 10 seeded held-out days, inverting every S/A and lower-tier result dated on
  or after D left all 36 day-D rows bit-identical: `p_elo`, both Elo values, both ranks, the TOP
  flag and the prior-series counts.
- **Leaky build** (day D folded in before day D's features and ranks): the same perturbation
  changed 36 of 36 rows, so the check has teeth.
- Every fold asserts that its last training date is before its test block.

### 7. What would have shipped (not done)

Nothing; the test failed. Had V1 passed, the change would have been one coefficient applied to
the Elo expectation for top-20 pairs before the engine's blend, with its fitted value and
pre-registered evidence recorded next to the CONFIG entry, and the calibration layer refitted
afterwards. That is not proposed.

### 8. Follow-up

- **Do not retry a slope.** The training data now asks for s ≈ 1.03, and the band pattern is one
  that no single slope can fix.
- **If anything, a coin-flip-band test.** The one persistent miss is the top-tier 50-60% band
  (+4.4 pp here, +5.2 pp in the overhaul). It is small, it changes sign in other bands over
  time, and it disappears in the published (shipped + layer) number. A new test would need its
  own pre-registration and more seasons. It is not recommended now.

## Plain-English summary for Jack

- **The idea failed.** It was: "when two top-20 teams meet, trust the favourite a bit more than
  Elo does."
- **What happened:** the boost was learned from past matches and tried on later ones. The later
  forecasts got slightly worse, not better, both on raw Elo and on top of the site's calibration.
- **Why:** the "favourites win more than Elo says" pattern is mostly in near-coin-flip top-tier
  games, and it comes and goes over time. Boosting every top-tier favourite fixes the coin flips
  a little but makes the strong favourites overconfident.
- **What the site shows today is already fine on top-tier games:** after the calibration layer,
  the published top-tier numbers are within 3 points of reality in every band with enough
  matches.
- **No change made, none recommended.**
