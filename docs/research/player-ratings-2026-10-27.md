# Player ratings from results (W8, 2026-10-27)

**Status: closed, FAIL. Nothing shipped; no model, weight or prediction changed.** No candidate
clears the pre-registered bar; the best (P2) is −0.0027 log loss against Elo with a 98.33% CI
that crosses zero. Results below the pre-registration.

Background: Workstream W8 of [ml-program-2026-10-27.md](ml-program-2026-10-27.md):
a point-in-time rating per player, learned only from the maps each player played (map winners
and round margins), tested walk-forward against team Elo before it touches any prediction. No new
data source; nothing written to `data/` or Neon; no site change. Code: `model/player_rating.py`
(the rating), `evaluation/player_rating_eval.py` (this test).

What earlier work already rules out, and is not repeated here: roster continuity, tenure and
roster-reset rules (engine-overhaul H5: `lineup_eval.py` +0.0039, five Elo reset rules, pair
tenure −0.0002 [−0.0009, +0.0005]); a top-tier slope ([top-tier-sharpening](top-tier-sharpening-2026-10-26.md)).
Those were rules about the team. This is a rating of the people: team strength = the sum of
the five who actually play.

> **Code removed 2026-10-27** (the study failed; Jack's call). This write-up is the record. The code
> it names (`model/player_rating.py`, `evaluation/player_rating_eval.py`, `evaluation/ml_eval.py`, `evaluation/ml_features.py`) is in git at commit `09b52d6` on branch
> `claude/ml-rebuild-plan-continue-npjj4l`. The pre-registration hash is plain SHA-256 of the section's
> text (LF line endings) and can be recomputed with any tool.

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
  Taken 2026-10-27T04:02:22Z, before any code of this study was written. The same section is in
  commit `2d45715` (2026-10-27T04:03:48Z), before the first scored run (04:05:19Z).

## Results

**Verdict: FAIL.** All three candidates fail B1 (no overall CI below zero). P2 and P3 meet B2
(roster-change point estimate <= 0); P1 and P2 meet B3; P3 misses B3 (70-80% band at −3.0 pp
where Elo-only is −1.2; 90-100% at −8.5 is inside Elo's −11.5 and passes the relative rule).
Every point estimate on all rows except P3's is below zero, and none is significant.

**Run.** First and only scored run 2026-10-27T04:05:19Z (2 min 20 s, all checks included).
SHA-256 at that run: `evaluation/player_rating_eval.py`
`c171ea7a9d96ac9bb6b7e4e517a09b3fad34f6b45f957c8597f23fdacd9b19c6`, `model/player_rating.py`
`4ec82b027bf4cb9ff76de043611f4da8a9c98848b0805b323ef6d219fdebf842`.

**Deviations.** None in the method. Two readings disclosed: (1) descriptive (b) asks for "the
three teams highest in team Elo today whose five most recently changed"; the code takes the
top 10 by final Elo (Astralis excluded, already listed) and keeps the three with the latest
change date. (2) The identity rule aliases only Valve handles that are not Liquipedia ids; a
handle that is also some other Liquipedia id is not aliased, which splits three players across
two ids (Coverage, below). Not fixed after the run.

### 1. Rows and coverage

- Held-out: 1,312 BO3 series, 2024-11-02 to 2026-10-26, 8 folds; Elo-only log loss **0.6159**,
  Brier 0.2137 (reproduces `ml_eval`).
- Slices: roster change (RC) 136; TOP 734; any inferred five 98; P3 gate on 222; rows with a side
  lacking a five 0.
- Lineup source, all 4,912 S/A series sides: Valve 4,285 (87.2%), Liquipedia 625 (12.7%),
  override 0 (the one override, Astralis from 2026-10-13, has no S/A series after its date yet),
  none 2.
- Identity: 5 Valve handles aliased from the data (`martinezsa`, `device`, `topo`, `vsm`,
  `icyvl0ne`). Unresolved (not a Liquipedia id): 2 handles, **2 of 24,550 player-series**.
  Split identities the rule does not catch (handle is another player's Liquipedia id; checked
  after the run, descriptive): `techno`/`techno4k`, `roman`/`rmn`, `expsasiki`/`sasiki`, 20
  player-series under the second id. Negligible for the test; a fix for any production use.

### 2. Series log loss against Elo-only (negative is better), 98.33% paired-bootstrap CIs

| Candidate | ALL (n = 1,312) | Roster change (n = 136) | TOP (n = 734) | Inferred (n = 98) | B1 | B2 | B3 | B4 | Result |
|---|---|---|---|---|---|---|---|---|---|
| P1 players alone | −0.0035 [−0.0133, +0.0061] | +0.0013 [−0.0316, +0.0329] | −0.0013 [−0.0133, +0.0108] | −0.0084 [−0.0379, +0.0196] | no | no | yes | n/a | **FAIL** |
| P2 players on Elo | −0.0027 [−0.0109, +0.0055] | −0.0055 [−0.0337, +0.0211] | −0.0016 [−0.0117, +0.0087] | −0.0088 [−0.0309, +0.0121] | no | yes | yes | yes | **FAIL** |
| P3 P2 gated | +0.0009 [−0.0060, +0.0084] | −0.0029 [−0.0573, +0.0610] | +0.0052 [−0.0044, +0.0163] | +0.0118 [−0.0045, +0.0318] | no | yes | no | yes | **FAIL** |

- Log loss, ALL: Elo 0.6159; P1 0.6124; P2 0.6132; P3 0.6168. Brier: 0.2137; 0.2121; 0.2126; 0.2140.
- RC: Elo 0.5645; P1 0.5658; P2 0.5591; P3 0.5616. The slice is small (136 rows) and its CIs
  are about ±0.03: the rating's supposed home ground is where this data can say least.
- The player rating **alone** (P1) is about as good as team Elo (point estimate slightly
  better), which says a sum of five player ratings carries the team-strength information Elo
  carries; it does not carry clearly more.
- The gate (P3) hurts: switching the player term on only at lineup changes loses the small gain
  P2 gets everywhere, so whatever P2 gains is not concentrated at roster changes.
- Maps (secondary, no verdict; 3,165 held-out maps, Elo map log loss 0.6517): P1 −0.0013
  [−0.0056, +0.0031], P2 −0.0008 [−0.0045, +0.0029], P3 +0.0000 [−0.0037, +0.0039].
- P2 with the predicted series' five from Liquipedia's pre-match list only (descriptive):
  −0.0027 [−0.0118, +0.0064], the same as with Valve's five, so using the five who actually
  played does not inflate the result.

### 3. Calibration (favourite view, all held-out rows; stated → actual gap, pp)

| Model | 50-60% | 60-70% | 70-80% | 80-90% | 90-100% |
|---|---|---|---|---|---|
| Elo-only | n=515, +1.5 | n=384, +1.4 | n=252, −1.2 | n=130, **+3.7** | n=31, **−11.5** |
| P1 | n=525, +1.6 | n=410, +0.8 | n=218, +1.3 | n=123, +2.9 | n=36, **−3.8** (inside Elo's) |
| P2 | n=505, +0.6 | n=410, +0.7 | n=231, +0.8 | n=131, +1.5 | n=35, **−4.4** (inside Elo's) |
| P3 | n=493, −0.2 | n=383, +0.5 | n=256, **−3.0 miss** | n=127, **+3.3** (inside Elo's) | n=53, **−8.5** (inside Elo's) |

- P2 is the best calibrated of the four on every band but the top one.
- P3's 70-80% gap prints as −3.0 pp but is just over the 3.0 pp limit and wider than Elo's 1.2.

### 4. Fitted per fold (training rows only)

| Test block from | Train | Test | P1 config (s0, q, m0, g) | P2 config | P2 w | P3 config | P3 w |
|---|---|---|---|---|---|---|---|
| 2024-11-02 | 399 | 59 | 0.25, 0, 0, 0.5 | 0.40, 0, 0, 0.5 | 0.571 | 0.40, 0, 0, 0 | 1.000 |
| 2025-02-01 | 458 | 222 | 0.15, 0, 0, 0 | 0.25, 2e-4, 0, 0.5 | 0.606 | 0.40, 0, 0, 0 | 0.981 |
| 2025-05-03 | 680 | 147 | 0.15, 2e-4, 0, 0 | 0.15, 2e-4, 0, 0 | 0.963 | 0.40, 2e-4, 0, 0 | 0.805 |
| 2025-08-02 | 827 | 146 | 0.15, 2e-4, 0, 0 | 0.15, 2e-4, 0, 0 | 0.913 | 0.40, 2e-4, 0, 0 | 0.859 |
| 2025-11-01 | 973 | 106 | 0.15, 2e-4, 0, 0 | 0.15, 2e-4, 0, 0 | 0.861 | 0.40, 5e-5, 0, 0 | 0.843 |
| 2026-01-31 | 1,079 | 235 | 0.15, 0, 0, 0 | 0.15, 2e-4, 0, 0 | 0.838 | 0.40, 0, 0, 0 | 0.789 |
| 2026-05-02 | 1,314 | 181 | 0.15, 0, 0, 0 | 0.15, 0, 0, 0 | 0.794 | 0.40, 0, 0, 0 | 0.639 |
| 2026-08-01 | 1,495 | 216 | 0.15, 0, 0, 0 | 0.15, 0, 0, 0 | 0.735 | 0.40, 5e-5, 0, 0 | 0.624 |

- The training data asks for a lot of player weight (P2 w 0.57-0.96), but w has fallen fold on
  fold since mid-2025, as top-tier sharpening's slope did.
- The round-margin target (g = 0.5) won only in the two earliest folds; the newcomer offset
  (m0 = −0.10) never won; the tightest prior (s0 = 0.15) wins once data grows.

### 5. Leakage

- Clean: on 10 seeded held-out days, inverting every S/A result dated >= D (series, maps and
  round scores) left every day-D side's (sum of means, sum of variances) **bit-identical under
  all 36 configs**.
- Leaky canary (day D folded in first): changed **2,088 of 2,088** day-D series-config
  snapshots. Every fold asserts its training rows predate its test block.

### 6. Descriptive (no verdict)

**Top 20 players by rating** after every map to date (config s0 = 0.15, q = 0, m0 = 0, g = 0,
P2's last-fold choice; mean in map-logit units, S/A series counts):

| # | Player | Mean (sd) | Series | Last team |
|---|---|---|---|---|
| 1 | mezii | +0.350 (0.083) | 199 | Team Vitality |
| 2 | donk | +0.340 (0.087) | 175 | Team Spirit |
| 3 | apex | +0.336 (0.083) | 202 | Team Vitality |
| 4 | flamez | +0.335 (0.083) | 205 | Team Vitality |
| 5 | zywoo | +0.335 (0.083) | 205 | Team Vitality |
| 6 | m0nesy | +0.319 (0.080) | 208 | Team Falcons |
| 7 | zont1x | +0.311 (0.089) | 161 | Team Spirit |
| 8 | hunter- | +0.311 (0.081) | 204 | G2 Esports |
| 9 | niko | +0.310 (0.079) | 211 | Team Falcons |
| 10 | spinx | +0.309 (0.080) | 204 | MOUZ |
| 11 | magixx | +0.294 (0.092) | 150 | Team Spirit |
| 12 | chopper | +0.294 (0.098) | 116 | Team Spirit |
| 13 | sh1ro | +0.285 (0.087) | 177 | Team Spirit |
| 14 | ropz | +0.262 (0.078) | 234 | Team Vitality |
| 15 | molodoy | +0.218 (0.093) | 127 | FURIA |
| 16 | torzsi | +0.213 (0.080) | 203 | MOUZ |
| 17 | xertion | +0.213 (0.080) | 203 | MOUZ |
| 18 | yekindar | +0.203 (0.084) | 175 | FURIA |
| 19 | kyxsan | +0.200 (0.083) | 184 | Aurora Gaming |
| 20 | techno | +0.199 (0.088) | 166 | The MongolZ |

- The list is a ranking of **teams' players**, as expected from plus-minus on stable fives:
  Vitality's long-time core shares one value to the third decimal (flamez and zywoo identical,
  205 series each), and players who moved (ropz, m0nesy, niko, hunter-) separate from their
  teammates. It is not a measure of individual play.

**Known roster events** (pre-match values; P(win) for the team named):

| Team, change | Series | Five's strength | Team Elo | P(win) Elo | P(win) players | Result |
|---|---|---|---|---|---|---|
| Astralis, override 2026-10-13 (siuhy, cmtry in; HooXi, jabbi out) | last before: 2026-10-04 vs Nemiga (BO5) | 0.282 | 1510 | 0.47 | 0.51 | W |
| | no S/A series since the change | | | | | |
| Team Vitality, 2026-10-24 (jl for apex; Liquipedia five) | last before: 2026-10-11 vs MOUZ (BO5) | 1.586 | 1836 | 0.63 | 0.75 | W |
| | 2026-10-24 vs 9z | 1.421 | 1851 | 0.88 | 0.84 | W |
| | 2026-10-25 vs The MongolZ | 1.438 | 1855 | 0.84 | 0.83 | W |
| | 2026-10-26 vs FUT | 1.456 | 1860 | 0.79 | 0.78 | L |
| FUT Esports, 2026-10-24 (sunpayus for cmtry) | last before: 2026-08-31 vs Vitality | 0.607 | 1626 | 0.28 | 0.25 | L |
| | 2026-10-24 vs TYLOO | 0.520 | 1617 | 0.81 | 0.76 | W |
| | 2026-10-25 vs Team Liquid | 0.556 | 1623 | 0.82 | 0.74 | W |
| | 2026-10-26 vs Vitality | 0.595 | 1629 | 0.21 | 0.22 | W |
| The MongolZ, 2026-10-19 (nin9, techno4k in; darkmeister, tikuak out) | 2026-08-20 vs Falcons (old five with techno) | 0.501 | 1554 | 0.22 | 0.30 | L |
| | 2026-09-09 vs 5star (cobrazera in for techno) | 0.172 | 1525 | 0.71 | 0.61 | L |
| | 2026-10-19 vs Alliance | 0.055 | 1502 | 0.60 | 0.56 | W |
| | 2026-10-20 vs BIG | 0.116 | 1515 | 0.65 | 0.57 | L |
| | 2026-10-22 vs PARIVISION (BO5) | 0.175 | 1518 | 0.49 | 0.43 | W |

- What the rating does at a change: the incoming player starts at 0 with a wide variance, so a
  strong five that swaps one player loses that player's share at once (Vitality −0.16 for
  apex → jl) while Elo keeps the team's value. Elo then moves on results; the rating moves the
  newcomer.
- The MongolZ shows the identity split: Valve's `techno` (+0.199) and Liquipedia's `techno4k`
  (a fresh 0) are one player, so the 2026-10-19 five is rated as if it had a debutant. The
  rating also marked The MongolZ down from September, when cobrazera stood in, as Elo did only
  after the losses.
- Five examples prove nothing; they show the mechanism, not that it is better.

### 7. What would have shipped (not done)

Nothing; the test failed. Had P2 passed, `model/player_rating.py` would have fed one blended
term, `w * (logit(p_pl) − logit(p_elo))`, into the pre-match model with its fold-fitted `w`
and config recorded, through champion / challenger. That is not proposed.

### 8. Follow-up

- **As a feature for the learned model (wave 3), not a hand rule.** P1 matching Elo on its own
  and P2's consistent (if not significant) gain say the player sum is a reasonable second view
  of team strength. Its place is as one input among many to the boosted-tree model, judged there
  by that model's own pre-registered test; the identity split (three players) would be fixed
  first. No re-test of P1-P3 here.
- **Roster changes cannot be judged on this data alone:** 136 held-out rows give a CI of about
  ±0.03. More seasons, or the forward ledger, are the only way to measure that slice.
- Per-player performance stats (W6's sources) are what would separate players on a stable five;
  results alone cannot.

## Plain-English summary for Jack

- **The idea failed its test.** It was: rate each player from the maps they won and lost, and
  call a team's strength the sum of the five who play.
- **What happened:** on 1,312 later matches, the player-based number was about as good as team
  Elo on its own, and mixing it into Elo made forecasts slightly better (0.6159 → 0.6132 log
  loss), but not by enough to rule out luck. At roster changes, where it should help most, there
  are only 136 matches, too few to tell either way.
- **Why:** players who always play together cannot be told apart from results, so the rating
  mostly rebuilds team Elo. It only differs when a lineup changes, and that is rare.
- **No change made.** It is worth keeping as one input for the coming learned model, not as a
  rule on its own.
