# Player ratings from results (W8, 2026-10-27)

**Status: in progress.** Workstream W8 of [ml-program-2026-10-27.md](ml-program-2026-10-27.md):
a point-in-time rating per player, learned only from the maps each player played (map winners
and round margins), tested walk-forward against team Elo before it touches any prediction. No new
data source; nothing written to `data/` or Neon; no site change. Code: `model/player_rating.py`
(the rating), `evaluation/player_rating_eval.py` (this test).

What earlier work already rules out, and is not repeated here: roster continuity, tenure and
roster-reset rules (engine-overhaul H5: `lineup_eval.py` +0.0039, five Elo reset rules, pair
tenure −0.0002 [−0.0009, +0.0005]); a top-tier slope ([top-tier-sharpening](top-tier-sharpening-2026-10-26.md)).
Those were rules about the team. This is a rating of the people: team strength = the sum of
the five who actually play.

## Pre-registration

Written 2026-10-27 before any code of this study existed and before any held-out number of any
candidate was computed. Not edited after the first scored run (bugs excepted, each disclosed under
"Deviations" in the results). The only outcome numbers seen beforehand are Elo-only's, which
`evaluation/ml_eval.py` prints and earlier docs publish (n = 1,312, log loss 0.6159; bands +1.5,
+1.4, −1.2, +3.7, −11.5 pp).

**Rows and folds.** Exactly the walk-forward's: eval rows = BO3 S/A series where both teams have
>= 5 prior series, from `topsharp_eval.eval_rows()` (the same rows as `ml_eval.eval_rows()`, with
the TOP flag attached); folds = `ml_eval.folds` (expanding window, first test block at the date of
eval row 400, 91-day blocks, every training row dated before its block). The held-out set is the
union of the test blocks. **Primary unit: BO3 series. Secondary: maps** (every played map of the
held-out series; reported with CIs, no verdict).

**Player identity.** A player id is the Liquipedia page name lower-cased (`event_lineups`). Valve
handles are lower-cased; a Valve handle that never appears among Liquipedia ids is aliased to a
Liquipedia id when, in series where both sources name the side and differ by exactly one player,
it is paired with the same Liquipedia id at least twice and with no other id (derived from the
data, no names in code). A handle still not resolved keeps its own id and is counted: the report
gives unresolved player-series (player appearances) and handles.

**Lineup per side (the five who played).** In order: (1) Valve's five (`data/lineups.json`);
(2) else a `data/roster_overrides.json` entry governing that team and date; (3) else the
Liquipedia five (`event_lineups.lineup`: the event participant list, else the squad history).
When (3) gives six players, the five of them with the most appearances in that team's earlier
fives are taken (ties: alphabetical). Sources (2) and (3) are flagged "inferred". No five -> the
side has no player strength and every candidate uses `p_elo` for that row. The five of the series
being predicted is treated as a pre-match fact (lineups are announced before a match; Liquipedia
participant lists are the repo's accepted pre-match source); only results are restricted in
time. Caveat stated now: a late substitution recorded by Valve but not announced makes this
slightly optimistic. Descriptive (no verdict): P2 with the predicted series' five taken from
source (3) only, where (3) exists.

**The rating (`model/player_rating.py`).** Online Bayesian logistic plus-minus with a diagonal
Gaussian per player (an extended-Kalman / assumed-density update), map by map:
- Model: logit P(team A wins a map) = sum of A's five means − sum of B's five means.
- A player first seen gets mean `m0` and variance `s0^2` (the L2 prior). Between maps a player's
  variance grows by `q` per day since their last map, capped at `s0^2` (decay toward the prior's
  uncertainty, not toward a value).
- Prediction for a map: `s = sum mu_A − sum mu_B`, `V = sum of the ten variances`,
  `p = sigmoid(s / sqrt(1 + pi V / 8))`. Series (BO3): `p^2 (3 − 2p)`.
- Update after a map with target `t`: `h = p0 (1 − p0)`, `p0 = sigmoid(s)`; each player `i` with
  sign `x_i` (+1 for A, −1 for B): `mu_i += var_i x_i (t − p0) / (1 + h V)`,
  `var_i −= var_i^2 h / (1 + h V)`.
- Target: `t = 1` / `0` (map win), or with round margins `t = (1 − g) * win + g * rounds_a /
  (rounds_a + rounds_b)` (rounds from `collectors/map_rounds.build`, in memory; a map without
  rounds uses `g = 0`).
- Point in time: day D's strengths are taken after every map dated before D and before any map
  dated D. Every S/A series of any format with both fives known updates the ratings; lower-tier
  series never do (ADR-001: rated plane only).

**Hyperparameter grid (fixed now; 36 configs).** `s0` in {0.15, 0.25, 0.40}; `q` in {0, 5e-5,
2e-4} per day; `m0` in {0, −0.10}; `g` in {0, 0.5}. Chosen inside each fold from that fold's
training rows only: since the ratings are online, a training row's player strength is itself
point in time, so the selection score is the candidate's log loss on the fold's training eval rows
(ties: first in grid order, `s0`, `q`, `m0`, `g` ascending as listed).

**Candidates (three, no more).** `p_elo` = the row's point-in-time Elo series expectation;
`p_pl` = the rating's BO3 series probability.
- **P1, players alone:** `p = p_pl`. Config chosen per fold by training log loss.
- **P2, players on top of Elo:** `logit p = logit(p_elo) + w * (logit(p_pl) − logit(p_elo))`,
  `w` in [0, 1], one value per fold, fitted by maximum likelihood on the fold's training rows
  (golden-section search; config and `w` chosen jointly: for each config fit `w`, keep the lowest
  training log loss).
- **P3, P2 gated on lineup change:** as P2, but the player term applies only on rows where either
  side's five differs from that team's 30-day core (the five players with most appearances in the
  team's known fives dated in [D − 30, D), ties by most recent appearance, then alphabetical; with
  no such series, the team's last known five before D); elsewhere `p = p_elo`. `w` and config
  fitted on training rows the same way (rows with the gate off contribute `p_elo`).

**Slices (fixed now).**
- **Roster-change slice (RC):** held-out rows where either side's five differs (as a set) from
  that team's five in its previous S/A series with a known five (any format). A team with no
  earlier five is no change.
- **Top tier (TOP):** both teams top-20 in the site's ranking rule as of D − 1 (`topsharp_eval`).
- **Inferred:** rows where either side's five is inferred (descriptive).

**Multiplicity and bootstrap.** Three candidates: Bonferroni, two-sided alpha 0.05 / 3, so
**98.33% CIs**. Paired bootstrap of the per-row log-loss difference (candidate minus Elo-only),
`ml_eval.paired_ll`, 10,000 resamples, seed 20261027, percentile interval; each slice's CI
resamples that slice's rows.

**Pass bar (each candidate, against Elo-only).** All must hold:
- **B1** pooled out-of-fold series log-loss delta over all held-out rows: the 98.33% CI lies
  entirely below zero.
- **B2** roster-change slice: point estimate <= 0 (its 98.33% CI reported).
- **B3** calibration, favourite view (`ml_eval.bands`), all held-out rows: in every band with
  n >= 30, |actual − stated| <= 3.0 pp, or no larger than Elo-only's own |gap| in the same band
  (Elo-only already misses 80-90% and 90-100% on these rows; a candidate is not failed for a miss
  it inherits and does not widen).
- **B4** (P2, P3) `w` above its floor (> 0.001) in a majority of folds.

The study **passes** if at least one candidate passes (preference if several: P2, then P3, then
P1). Otherwise it **fails**. A fail is reported as a fail: no candidate, grid value, slice, band
or threshold is added or changed after the first scored run.

**Reported without verdict.** TOP slice deltas with 98.33% CIs; the map-level secondary (map
probability from the rating, and for P2/P3 `w` refitted on training maps, against Elo's map
probability `bt.map_prob_from_series(p_elo)`); per-fold chosen config and `w`; coverage (eval
rows with both fives, with any inferred five, unresolved identities); Brier.

**Descriptive (no verdict).** (a) The top 20 players by rating after every map to date, under
the config P2 selects in the last fold, with their S/A series counts. (b) Known roster events:
the `roster_overrides.json` entry (Astralis, 2026-10-13), and the three teams highest in team Elo
today whose five most recently changed in a S/A series (by date of the first series with the new
five): the team's player strength and Elo before and after the change.

**Leakage check.** For 10 held-out days D sampled with seed 20261027: invert the winner of every
S/A series dated >= D (series and maps, `topsharp_eval.flip`) and swap its round scores, rerun
the ratings under every grid config: every day-D side's (sum of means, sum of variances) must be
bit-identical. A deliberately leaky build (day D's maps folded in before day D's strengths) must
change some under the same perturbation. Elo's own point-in-time check is `topsharp_eval`'s.

**Outputs.** Printed report only; nothing written to `data/` or Neon.

## Checkability

- SHA-256 of the "Pre-registration" section (`ml_eval.section_sha256(doc, "Pre-registration")`:
  from the line `## Pre-registration` up to, not including, `## Checkability`; LF line endings;
  8,274 bytes): `caf320785dfbcbe6335a7e138739858b4db30bc6debf93b67acb8e3c1b87f05e`.
  Taken 2026-10-27T04:02:22Z, before any code of this study was written.

## Results

(Not yet run.)
