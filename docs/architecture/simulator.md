# The match simulator

`model/sim.py`, built 2026-11-10 for item A2 of the rotobot gap plan
([rotobot-gap-plan-2026-11-09.md](../research/rotobot-gap-plan-2026-11-09.md)). It is the
foundation for the C1 cards ("Model 62% · Market needs 55% · in 6,190 of 10,000 sims") and the C2
typical-series replay. Neither card nor replay is on the site yet: both wait for owner review.

## The one-engine rule

The simulator is **not a second model**. It plays the champion's own published numbers, so a sim
number and the model number can only differ by sampling noise. That agreement is the point:
"precision is not accuracy" (plan, section D). The proof of the model is the ledger's calibration and
CLV. The sim makes the numbers watchable and shows that every market comes from one engine.

| Piece | Where it comes from |
|---|---|
| Series P(A) | The published call: `p` (BO3) or `pf` (BO1 / BO5), after the calibration in force (`model/calibration.py`). Roster, form, H2H and stakes enter only through it, because the sim takes them from `predict_match`. Nothing is re-estimated or copied. |
| Per-map shape | `method="point"` (default): the point veto's raw latent map parameters (`ls` / `l5` in bundle v4; legacy bundles use `vp` / `p5`). Published `vp` / `p5` are now calibrated map marginals conditional on reaching the slot, and must never be fed back as latent parameters. The page and simulator share `sim.published_maps` / `_winner_state`, so a card always matches the page. `method="flat"`: one chance on every map, as `props/props_series.py` and the price sheet price (flat scored slightly better on scorelines and map 1, props-series-maps-2026-11-09.md). |
| Level | One logit shift `c` puts the series P(A), with the shock, exactly at the published p. It is the same bisection as `predictor.correlated_scorelines`. |
| Maps in a series | The shared match-day shock `predictor.CONFIG["series_sigma"]` (0.8). Each simulated series draws one shock uniformly from predictor's 41 equal-weight quantile nodes, the very nodes the closed form integrates on, and adds it to every map. |
| Rounds in a map | `model/round_dist.py`, the round model (`RoundModel`: the empirical score distribution conditional on the map chance; the race model when no history is loaded). It is evaluated at the slot's chance given the map is played. The score is drawn conditional on the simulated map winner. |

Rounds are drawn given the winner, not given the shocked chance. The round model was fitted on
point-in-time map chances that carry no shock: its spread at a given chance already holds the real
day-to-day variance. Drawing from the shocked chance would count that variance twice. With this
choice, every per-map round market equals the closed form exactly in expectation. Two links stay
in place: winner, total and margin within a map, and the maps of a series through their winners.
Not modelled: a team that is "on" also winning its maps by more. First-half markets are not
simulated, because the round model's half distribution is not joined to the final score. They stay
closed form (`props/props_rounds.py`).

Inputs: `simulate(match, n=10000, seed=None, ...)` takes any of these:
- a bundle / page match `{bo, t1, t2, pred}` (`call_from_pred`);
- a `predictor.predict_match` result (`call_from_result`, with the calibration in force);
- a raw engine input (`call_from_input`);
- a prepared call.

`seed=None` derives the seed from the call, so a call always gives the same run. A run takes
~0.05 s (BO3, 10,000 series), and nothing is stored.

## Markets: one run, every market

Outcomes of one market sum to 1. Side "a" is t1, and scores put a's maps first. "Given played"
markets are void when the map is not played, as books treat them, and their "X of N" uses the runs
that played it.

| Sim key | Market | Price sheet key (`sheet_key`) | Sheet type (`SAFETY`) |
|---|---|---|---|
| `series` | series winner (BO1: the map) | `winner` | winner |
| `score` | exact series score | `correct_score` | correct_score |
| `maps_total:<L>` | total maps (BO3 2.5; BO5 3.5, 4.5) | `total_maps[L]` | total_maps |
| `maps_hcap:<a\|b>:-<h>` | map handicap | `map_handicap[±h]` (team a's line) | map_handicap |
| `at_least_one_map:<a\|b>` | wins a map | none | map_handicap |
| `map:<k>` | map k winner, given played | `map_winner@m<k>` | map_winner |
| `map_played:<k>` | map k played (k > need) | none | total_maps |
| `r<k>:total:<L>` | rounds on map k, OT included | `total_rounds@m<k>[L]` | total_rounds |
| `r<k>:hcap_a:<H>` | round handicap on map k | `round_handicap@m<k>[H]` | round_handicap |
| `r<k>:team_total_a\|b:<L>` | a team's rounds on map k | none | total_rounds |
| `r<k>:reg_1x2`, `r<k>:ot` | regulation 1x2 (draw = 12-12), overtime | `reg_1x2@m<k>` / none | reg_1x2 |
| `r<k>:winner_total:<L>` | map winner & total | `winner_total@m<k>[L]` | winner_total |
| `r<k>:score`, `r<k>:map_winner` | exact map score, map winner | none / `map_winner@m<k>` | correct_score / map_winner |
| `series_total:<L>`, `series_hcap_a:<H>` | rounds over the series, series round handicap | none | total_rounds / round_handicap |

Series keys are `props/props_series.py`'s. Per-map keys are `props/props_rounds.py`'s `map_markets`
keys with the prefix `r<k>:`. Default lines come from `round_dist` (totals 17.5 to 26.5, handicaps
-7.5 to +7.5, and so on). Pass `lines=` to add more.

## Closed form and the cross-check rule

`exact(prepare(call))` computes the closed form of every market:
- the series score is `predictor.correlated_scorelines` itself;
- map k winner and played come from the same shock mixture (identical to `props_series.price`);
- each played map's rounds are the round model at that slot's chance (identical to
  `props_rounds.map_markets`);
- series round totals convolve the per-map distributions along every winner path.

**Rule (plan A2):** at n = 10,000 the sim and the closed form agree within **2 pp** on every outcome.
`cross_check(run)` reports the worst gap and the failures. A gap fails when it is over 2 pp **and**
over 5 standard errors of the sim's estimate.

- On an unconditional market, the standard error at n = 10,000 is at most 0.5 pp. There, 2 pp is
  already 4 standard errors, so the 2 pp rule binds.
- A market given a map is played (map 3 of a BO3, played in about 40% of runs; maps 4 and 5 of a
  BO5) has only 2,000 to 4,000 runs behind it. There, a 2 to 3 pp gap is ordinary noise, and the
  standard-error clause keeps it from failing the build. A real bug (wrong key, wrong orientation,
  wrong shift) gives a gap of many standard errors, and the check still catches it.

`checks/sim_check.py` runs the check in the Vercel build (after the bundle) and the pre-push hook.
It uses a fixed sample of 20 calls (12 BO3, 4 BO1, 4 BO5), the race round model and seeds derived
from each call. It takes about 1 s and exits 1 on any failure.

## Verification (2026-11-10)

The sample was 200 finished matches from the bundle (170 BO3, 20 BO1, 10 BO5). Each used the
`RoundModel` point in time: history before the match day, 5,637 maps in all. Scratch script, not kept. The runs
used method "flat", the default then. The default is "point" since the owner's decision below;
`checks/sim_check.py` passes in point mode, and the closed form's identities hold in both modes.

| Check | Result |
|---|---|
| Sim vs closed form, 131,925 outcomes | median gap 0.22 pp; p95 0.90; p99 1.29; worst 3.91 pp; 0 cross-check failures |
| Unconditional markets only (97,226 outcomes) | worst 1.94 pp, none over 2 pp |
| Gaps over 2 pp (156) | all on maps played in only 2k to 4k runs: map 5 of a BO5 (79), map 3 (73), map k winner (4); all within noise |
| Closed form vs `props_series.price` (4,580 outcomes) | max 0.000000 pp (identical) |
| Closed form vs `props_rounds.map_markets` (108,460 outcomes) | max 0.000000 pp (identical) |
| Runtime per match (10,000 series) | median 0.049 s, max 0.10 s; `RoundModel` build once per process ~35 to 50 s |

Calibration on the same held-out matches. The model column is the closed form, the sim column is
the sim, both scored on the actual result. They match by construction; the remaining differences are
sampling noise.

| Market | n | log loss closed / sim | (1 - p)² closed / sim |
|---|---:|---:|---:|
| series | 200 | 0.6200 / 0.6205 | 0.2156 / 0.2157 |
| score | 200 | 1.2147 / 1.2174 | 0.4693 / 0.4702 |
| maps_total:2.5 | 170 | 0.6567 / 0.6583 | 0.2321 / 0.2328 |
| map:1 | 200 | 0.6431 / 0.6434 | 0.2263 / 0.2263 |
| r1:total:21.5 | 200 | 0.6889 / 0.6892 | 0.2479 / 0.2480 |
| r1:hcap_a:-3.5 | 200 | 0.6383 / 0.6388 | 0.2249 / 0.2250 |
| r1:ot | 200 | 0.3925 / 0.3927 | 0.1160 / 0.1161 |
| series_total:50.5 | 169 | 0.6801 / 0.6814 | 0.2435 / 0.2442 |

The sim is never better calibrated than the closed form, and it cannot be: it is the same
distribution plus noise. The card's model % is therefore the closed form, and the sim supplies only
"X of 10,000".

## The page uses the simulator's math (owner, 2026-11-10)

The page's published series-score split (`s`, BO5 `s5`) used to be the engine's split at the raw
chance, with each side rescaled to the calibrated chance. Since 2026-11-10, `build_viewer.compact`
re-solves it at the published (calibrated) chance with `sim.published_split`. That is
`predictor.correlated_scorelines` on the point veto's raw map chances, with the shared shock.

- It equals the simulator's closed form in point mode exactly, so the card and the page show one
  number.
- With the identity calibration nothing changes.
- The template mirror (`corrScorelines`, used when the page builds a split from map chances) already
  solved at the published chance. It agrees with Python to 8.6e-13 on 300 random cases.

What moved, on the 958 calls of the 2026-11-10 bundle (old vs new). Every other field is
byte-identical, including the series, BO1 and BO5 win chances and their bands.

| | median | p90 | max |
|---|---:|---:|---:|
| BO3 score split | 0.76 pp | 2.00 pp | 2.59 pp |
| BO5 split (29 calls) | | | 3.37 pp |

The predicted (modal) scoreline changed on 4 calls, all of them finished. On the 806 finished BO3s in
the bundle (each match's own call), the new split is no worse than the old on every measure:

| Split | score log loss | P(3 maps) Brier | mean P(3 maps) (actual 0.4169) | exact-score hit |
|---|---:|---:|---:|---:|
| old (rescaled) | 1.2955 | 0.2431 | 0.4115 | 40.7% |
| **new (re-solved, point)** | **1.2948** | **0.2429** | **0.4183** | **40.7%** |
| re-solved, flat (props) | 1.2939 | 0.2427 | 0.4104 | 40.2% |

Ledger impact. `model_key` hashes `model/predictor.py`, `model/veto.py` and `predictor.CONFIG`, and
none of them changed. So:
- no open entry is superseded;
- every recorded probability is unchanged;
- the champion / challenger null control does not restart.

Only the `scoreline` field of entries recorded from now on follows the new split. Open entries keep
theirs: the re-record check does not compare that field, and no metric scores it. This is a change to
published output, not to the engine.

## The card (C1) and the typical series (C2)

`card(run, key, outcome, prices=None)` returns the card for one outcome. It runs in point mode by
default, so its model % is the page's number:
- the model % (closed form);
- `sims` and `of` ("in 6,190 of 10,000 sims");
- with `prices`, also:
  - "market needs %": the proportional de-vig when every outcome's price is given, else 1 / price;
  - EV per 1;
  - the limit price;
  - the rating.

The rating uses the price sheet's rule, now in `model/price_rules.py` and shared with
`props/props_sheet.py`. The margin is `SAFETY[type] × RELIABILITY[H/M/L]` and the limit is
(1 + margin) / p. The rating is green at or past the limit, amber when EV > 0, red otherwise.
Readers see **Green / Monitor / Pass** (`label`); the internal keys stay green / amber / red. Nothing
passes or fails at a fixed number: every price gets a limit and a colour.

The card applies the sheet's full rule, caps included (`price_rules.rate_full`, owner 2026-11-10). The
BO3 under-2.5 spot (`SPOT_UNDER25`) takes its own limit, 1 / ((p - 0.06) x 1.082), and is Monitor at
most, never Green, until the forward log supports it. The sheet, the card and later Discord share that
one rule.

The card's p is the page's (point) and the sheet's is props_series' (flat), so their limits can differ
slightly: 1.85 vs 1.84 on BIG vs Sangal. The rule is the same.

`run["typical"]` holds the C2 replay:
- the modal series score;
- its modal map-winner path;
- the point veto's maps in order;
- each map's modal round score on that path, with an overtime flag.

## What was removed and why (owner decision, 2026-11-10)

The first BO3 challenger (commit 58e0b7c) was removed: "Rebuild per plan and get rid of the bad old
model that isn't being used." It failed the plan's one-engine rule:
- its own Beta(k = 10) map estimator instead of the champion's numbers;
- a fixed deterministic veto;
- BO3 only, with independent maps;
- roster literals copied from the predictor;
- a fixed 4.5 pp "+EV" boolean.

Removed: `model/sim.py` (rewritten), `ledger/sim_record.py`, `evaluation/sim_validation.py`,
`tests/test_sim.py`, `docs/architecture/sim-challenger.md`, `docs/architecture/sim-result.schema.json`,
`docs/research/sim-validation-2026-11-09.md` and the `simulation_results` queries in
`db/queries.py`. Git history keeps all of them. Migration 0015 (`simulation_results`) had been
applied in Neon on 2026-11-10 at 01:27 UTC, before the removal. Its file stays, because applied
migrations never change, and the table is empty and unused (`db/DATA_DICTIONARY.md`). Dropping it
would take a new migration.

What the old challenger's validation found (summary of the removed research doc):
- **Coverage.** The original gate kept only 60 of 802 BO3 ledger entries (7.5%). Its binding rule
  was "at least 3 plays on the veto-selected maps". A total-20-maps gate kept 410 (51.1%).
- **Accuracy.** On the original 60, the challenger lost to the paired champion (log loss 0.7058 vs
  0.6926). On the 410-row shadow gate it edged it (0.6244 vs 0.6276). Neither result was
  out-of-sample or owner-reviewed.
- **The veto hurt.** With a deterministic predicted veto, exact log loss was 0.7005 vs 0.6938
  without it on the original rows, and 0.6226 vs 0.6191 on the shadow rows. This matches the props
  study's finding that flat map chances beat the point veto.
- **Lesson kept.** Exact formulas are the source of truth, and 10,000 draws are a presentation and
  diagnostic layer. The rebuild applies this: the sim exists to agree with the model, not to compete
  with it. A better map estimator, if one exists, goes through the champion / challenger gate (A4 / A5).

## Decisions

Settled by the owner, 2026-11-10:
1. The page's score split uses the simulator's math (above).
2. The empty `simulation_results` table stays.
3. The card follows the price sheet's full rule, caps included.

Open:
1. **Map-identity markets.** The sim plays slots, not named maps. Named-map prices (`map_on`) stay
   closed form and red until a veto model beats flat (A5).
2. **Flat or point for the page.** Flat scored slightly better on the held-out BO3s (log loss
   1.2939 vs 1.2948). Point keeps the page's own map chances behind its score. Moving both the page and
   the card to flat is a one-argument change.
