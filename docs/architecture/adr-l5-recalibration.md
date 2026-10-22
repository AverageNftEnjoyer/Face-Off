# ADR-L5: Rolling recalibration (Stage 2)

Status: accepted, 2026-10-22, by the owner (the Stage 2 directive and its
preflight answers). The number L4 is taken by the Postgres store
(`adr-l4-ledger-store-postgres.md`), so this is L5. ADR-L1 to L4 stand.
Code: `model/calibration.py` (the map, the artifact, the flag) and
`ledger/ledger_refit.py` (the refit). Contract fields:
`docs/architecture/prediction-ledger.md`, "Calibration (ADR-L5)".

## Pre-registration

Every rule below was fixed in the Stage 2 directive **before any fit quality
was examined**. None was chosen or adjusted after seeing results. The
program plan motivated Stage 2 with a pair of calibration numbers. That pair
was never verified, and it was not used: calibration claims come only from
the ledger's own calibration table (`data/ledger_metrics.json`).

## Decision

The published probability is a versioned, monotone map of the engine's raw
probability. The map is refitted daily on scored ledger entries and ships
only when it improves held-out scoring. The blend, Elo, every predictor
input and `predictor.CONFIG` are untouched. `model_version` does not cover
the map: its version is stamped separately.

1. **Method.**
   - Platt scaling: P(team_a wins) = sigmoid(a · logit(raw) + b), fitted by
     maximum likelihood (Newton's method, stdlib), **with the intercept b
     fixed at 0** (see "Symmetry" below): a one-parameter, slope-only fit.
   - Isotonic regression (pool-adjacent-violators, linear between
     breakpoints) is allowed only when the fit window holds 2,000 or more
     scored entries. The method is selected by window size at fit time,
     never by which method scores better.
   - The fit is on team_a's raw probability against whether team_a won. A
     raw 0 or 1 is clamped to [1e-6, 1 − 1e-6] before the log-odds. A fitted
     map's output is clamped to [0.001, 0.999].
   - The identity map returns its input unchanged, so a flag-off build is
     byte-identical to a pre-Stage-2 build.
2. **Window.** Scored entries whose match is dated in the trailing 180 days
   at refit time, capped at the most recent 1,000.
3. **One entry per match.**
   - The fit uses the latest non-superseded entry published before the
     match's scheduled start: the call the site stood behind. Superseded
     entries, void entries, and entries published after the start never enter.
   - Live and published entries: `published_at` must be before
     `match_ref.start`, or before the match day's 00:00 UTC when there is no
     start time.
   - Reconstructed entries: they have no `published_at`, by design (ADR-L3).
     Their state day stands in for the publish time, under the preflight
     interpretation the owner accepted. The state at day D holds only
     results dated before D (`Timeline.at(D)` replays days < D,
     `model/backtest.py`), so the condition is **state_day ≤ match day**.
     (The preflight wording, "the state day before the match day", meant
     this state. Read as a strict `<`, it would drop all 852 reconstructions,
     whose state day equals the match day.)
   - Multi-entry matches occur among live entries, where the rule applies as
     written.
4. **Leakage.** A refit at time T excludes entries scored after T and
   matches dated after T.
5. **Minimum sample.** With fewer than 300 scored in-window entries (after
   the one-per-match reduction), the artifact is the identity. No exceptions.
6. **Origins.**
   - The shipped fit uses every scored in-window entry, whatever its
     `origin` (ADR-L3 made the backfill the training baseline).
   - Every refit also runs the same steps on `published` + `live` entries
     only, and records both results as the sensitivity line.
   - If the all-origins fit fails the gate but the restricted fit passes,
     the refit prints a warning for the owner. It never resolves that case
     either way.
7. **Ship gate (walk-forward).**
   - The window's matches, in time order, are split into 5 consecutive
     folds. A fold under 30 matches is merged into the next one (the last
     fold into the one before), and the merge is recorded.
   - Each fold is scored raw vs recalibrated. The fold's map is fitted on
     every reduced scored entry dated strictly before the fold's first
     match, never on the fold itself. With nothing before it, a fold's map
     is the identity.
   - The map ships only if all three hold:
     - the pooled log loss improves;
     - no fold's log loss worsens by more than 0.005;
     - the pooled Brier does not worsen.
   - Any failure ships the identity, with the numbers recorded.
8. **Noise rule.** A result whose map differs from the one in force by
   max |Δp| < 0.002 over p in [0.01, 0.99] mints no version.
9. **Versions.**
   - `data/calibration.json` keeps every version ever minted, so an entry
     recorded under version k verifies after k+1, k+2, … ship.
   - Version numbers are monotone integers.
   - Version 0 is the identity. It is built in and needs no file.
   - A gate failure while a fitted map is in force mints an identity version
     with the next number.
   - The first refit writes the artifact even when nothing is minted
     (version 0 in force), so the publish path never meets a missing file.
10. **Cadence.**
    - The refit runs in `daily-refresh.yml` after the ledger step (the
      scorer). Like Stage 1, a failure is red in the log, never blocks the
      data commit, and leaves the artifact in force untouched.
    - A build reads the version in force once, at the start of `build_data`.
      A version minted by a refit applies from the next build: there is no
      mid-build swap.
11. **Publish path.**
    - `build_viewer.compact` maps each format's series win chance (`p`,
      `pf`) and its band (`b`, `bf`), and rescales each side's scorelines
      (`s`, `s5`) to that side's mapped chance.
    - Per-map chances stay raw.
    - The Stats page's recent-calls list is an evaluation of past test rows,
      not a publish, so it stays raw.
12. **Recording and verification (schema 3).**
    - Every new entry stamps `raw_probability`, `published_probability`
      (= `prob_a`, the value the site consumes) and `calibration_version`.
    - Idempotency adds the calibration version, so a new map supersedes the
      open entries whose published value it changes.
    - The verifier recomputes raw from the snapshot under the stamped model,
      applies the stamped version's map, and compares the result with the
      stored published value.
    - Entries before schema 3 are verified explicitly under the identity
      (`raw_prob_a`, `calibration_version` in `ledger_contract`). They are
      never edited.
13. **Rollback.** Set `CONFIG["calibration_enabled"] = False` in
    `model/calibration.py`. From then on, every build publishes the raw
    probability (version 0), whatever the artifact holds. A missing or
    unreadable artifact also degrades to the identity, with a `::error::`
    line, never a crash. The procedure is also written into the artifact
    (`rollback`).

## Symmetry (owner decision, 2026-10-22, before version 1 was consumed)

The directive pre-registered a two-parameter Platt fit. The fit is in team_a
orientation, and team_a is the event page's listing order, which carries no
meaning for the outcome. A non-zero intercept b therefore makes the map tilt
every call toward or away from whichever team happens to be listed first. The
first two-parameter fit gave b = −0.061, which publishes a true 50.0 as about
48.5 for the first-listed team. At n = 577 that term is within noise of zero.

The owner ruled that a listing-order tilt on coin flips must not go live. The
intercept is fixed at 0, so the map is symmetric: map(1 − p) = 1 − map(p), and
0.5 stays 0.5. Everything else in this ADR is unchanged: the window, the
reduction, the minimum, the gate, the noise rule and the method-by-size rule.
The ruling came after the two-parameter fit was seen. It narrows the method's
form and does not tune any threshold, and both fits are recorded here. No
entry was ever stamped with the two-parameter map, which was never committed,
so the slope-only fit took version number 1.

The isotonic path (only from 2,000 entries) is fitted in team_a orientation
too. It is dormant at this corpus size. When it can fire, it should get the
same symmetry treatment, fitting on both orientations of each match. That is
recorded here for that future decision and is not built.

Test C3's miscalibrated corpus follows the same symmetry. Its raw values
overstate the favourite by 0.08: p + 0.08 when p ≥ 0.5, p − 0.08 below. A
uniform +0.08 on team_a is a listing-order bias, which a symmetric map cannot
correct and by this decision must not.

## Consequences

- At go-live, the first refit on the 2026-10-22 corpus minted version 1. The
  outcome, as recorded in that version:
  - Corpus: 577 in-window matches (568 reconstructed, 9 published).
  - Fit: slope-only Platt, a = 0.8594, b = 0.
  - Gate: passed. Pooled log loss went from 0.63272 to 0.63180, Brier from
    0.22112 to 0.22075. The worst fold worsened by 0.0011 (tolerance 0.005).
  - The largest shift is 0.034.
  - The restricted fit had 9 entries, so it is the identity (under the
    minimum).
- For comparison, the two-parameter fit that was not shipped had a = 0.875,
  b = −0.061. It also passed, but narrowly: pooled log loss went from 0.63272
  to 0.63237, Brier from 0.22112 to 0.22101, and the worst fold worsened by
  0.0048.
- On this corpus the gate is conservative. On synthetic corpora with an
  0.08 miscalibration and ~120 matches per fold, sampling noise alone often
  makes one fold miss the 0.005 tolerance. Map changes will therefore be
  rare until the corpus grows, which is the intended bias.
- The map can move the site's win chances by up to ~3.4 points (version 1)
  and never moves a coin flip.
