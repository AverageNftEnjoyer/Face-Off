# Series and map sub-markets: what the model can price, and where the signal is (2026-11-09)

**Status: done. Result: one thing holds up, and it isn't team strength. Maps inside a CS2 series are
not independent: a 2-0 happens about 5 to 6 points more often than the independent-maps rule says, in
every era, every price band and both tiers. Any book that prices "total maps" or "-1.5 maps" from the
series price with that rule leaves the under 2.5 and the favourite -1.5 too long. On team strength
(series, map 1, map 2) the model still loses to Polymarket's closing price.**
Research only. Target book: clash.gg (the owner's; it is kept separate from Polymarket). Polymarket's
past prices were read only as a check. Nothing Polymarket-related was changed. Pistol rounds are out of
scope (no data). Code: `props/props_series.py` (pricer and shared odds math). The price sheet is
`props/props_sheet.py` (agent E), and round markets are `props/props_rounds.py` (agent B).

## Plain-English summary for Jack

- **Markets priced** (`props_series.price`): series winner, exact score, total maps (BO3 2.5; BO5 3.5
  and 4.5), map handicaps (±1.5, BO5 also ±2.5), "wins at least one map", map 1 / 2 / 3 (/4 / 5)
  winner given that map is played, whether map 3 (4, 5) is played, and the win chance on each named
  map once it is known. BO1 and BO5 included. The series number is always the site's published one.
- **The finding: sweeps are more common than the model's plain rule says.** On 1,946 S/A BO3s from
  2024 to 2026, the plain rule ("each map is an independent coin at the per-map chance") put P(3 maps)
  at 47.3%. The real rate was 41.7%. Polymarket's own prices fed through the same rule say 46.0%, and
  the real rate there was 42.0%. A shared "form on the day" term on every map of a series (`SIGMA` =
  0.8 in logit, fitted on 2024-01 to 2025-09) fixes it on later data: 41.1% predicted, 41.7% actual.
- **What that is worth.** If clash.gg prices under 2.5 maps from the series price with the plain
  rule, the under wins about **4 points more often than its fair price** (Polymarket check: +4.0
  [+0.8, +7.3], n 898). That's close to a 5% book margin, so it pays only where the line is a little
  generous. The same applies to the favourite -1.5. The other sides of those lines (over 2.5, underdog
  +1.5, underdog "wins a map") lean the wrong way under that rule: avoid them.
- **We do not know how clash.gg prices totals.** Books have their own data and may already price
  sweeps right. The test is to collect clash's lines for a few weeks and compare their under 2.5 /
  -1.5 with `props_series` (sigma) and with the plain rule. Until then this is **amber**.
- **Team strength: still red.** Series: model log loss 0.6323 against Polymarket's 0.6162 (n 1,087).
  Map 1: 0.6748 against 0.6573 (n 880). Map 2: 0.6438 against 0.6377 (n 883). The underdog split is
  about +1 to +2 points with every interval including zero, as in the earlier studies.
- **The simulated veto does not know which map is played.** It named the real map 1 on 16.9% of BO3s
  and the real decider on 26.5%. The real map 1 was one of its two picks on 47.2%. So map winner
  markets are priced "flat" (one per-map chance), which scored better than the veto's maps on map 1.

## Method

1. **Calls.** Today's model (champion version 0, calibration in force: Platt slope 0.839) on
   point-in-time inputs (`viewer/build_viewer.Timeline` + `predict`, the event's own map pool) for every
   S/A series in `data/matches.json` from 2024-01-01: 2,318 calls. These are reconstructions, not
   recorded calls. The engine's weights and the calibration were fitted on part of this period, so
   series-level numbers flatter the model. The structure finding (sweeps) does not depend on them,
   because it holds on Polymarket's prices too. Joined to the EV research dataset (cut 2026-11-03:
   tiers, map order, Polymarket closes from `/prices-history`, traded or mid prices, not best ask).
   The ledger itself is in Neon and was not read. On the 897 ledger-covered series my raw probability
   differs from the recorded one by a median of 1.7 points (the model changed after 2026-10-22, e.g.
   B-tier Elo at 1/4).
2. **Eras.** The sweep term was fitted on 2024-01-01 to 2025-09-30 (987 BO3s, before any Polymarket
   price). Every "held-out" number below is 2025-10-01 to 2026-11-03 (959 BO3s, 163 BO1, 34 BO5).
   The registered forward population (from 2026-10-27) is inside this window for the calibration
   tables. The Polymarket tables use only `discovery` and `holdout` (to 2026-10-26).
3. **Pricing.** Each per-map chance is shifted by one logit constant so the series chance equals the
   published one. A shared N(0, sigma²) shock is added to every map of the series and integrated over
   41 quantile nodes, with the shift re-solved so the series chance does not move. Score, totals,
   handicaps and "map k winner given played" all come out of the same distribution, so a sheet's lines
   never contradict each other.
4. **Scoring.** Brier and log loss (clipped to [0.01, 0.99]), reliability buckets, and won minus price
   with 95% bootstrap intervals (3,000 resamples, seed 11). Favourite / underdog by the series price.

## Fitting the sweep term (2024-01 to 2025-09, BO3, mean log loss of the exact score)

| sigma | 0 | 0.5 | 0.7 | **0.8** | 0.9 | 1.0 | 1.2 | 1.4 |
|---|---|---|---|---|---|---|---|---|
| flat maps | 1.3114 | 1.3067 | 1.3050 | **1.3049** | 1.3055 | 1.3067 | 1.3110 | 1.3177 |
| point veto maps | 1.3158 | 1.3101 | 1.3077 | 1.3072 | 1.3073 | 1.3081 | 1.3116 | 1.3176 |

Flat beats the point veto at every sigma, and on map 1 (log loss 0.6547 against 0.6620 at sigma 0.8).
Defaults: `method="flat"`, `SIGMA = 0.8`.

## Held-out calibration (2025-10-01 to 2026-11-03)

"sigma" = shipped pricer; "plain" = independent maps (sigma 0); "veto" = point veto maps, sigma 0.

| Market | Pricer | n | Mean p | Actual | Brier | Log loss |
|---|---|---|---|---|---|---|
| BO3 over 2.5 maps | sigma | 959 | 0.411 | 0.417 | 0.2431 | 0.6792 |
| | plain | 959 | 0.471 | 0.417 | 0.2460 | 0.6851 |
| | veto | 959 | 0.480 | 0.417 | 0.2473 | 0.6876 |
| | constant 41% | 959 | 0.410 | 0.417 | 0.2432 | 0.6794 |
| BO3 favourite -1.5 (2-0) | sigma | 959 | 0.406 | 0.396 | 0.2322 | 0.6568 |
| | plain | 959 | 0.365 | 0.396 | 0.2331 | 0.6588 |
| BO3 underdog wins ≥ 1 map | sigma | 959 | 0.594 | 0.604 | 0.2322 | 0.6568 |
| | plain | 959 | 0.635 | 0.604 | 0.2331 | 0.6588 |
| BO3 exact score (4 outcomes each) | sigma | 959 | | | 0.1764 | 0.5333 |
| | plain | 959 | | | 0.1772 | 0.5353 |
| BO3 map 1 winner (series favourite) | sigma | 959 | 0.611 | 0.575 | 0.2416 | 0.6762 |
| | plain | 959 | 0.601 | 0.575 | 0.2409 | 0.6746 |
| | veto | 959 | 0.613 | 0.575 | 0.2471 | 0.6884 |
| BO3 map 2 winner (series favourite) | sigma | 959 | 0.611 | 0.635 | 0.2249 | 0.6413 |
| | veto | 959 | 0.586 | 0.635 | 0.2318 | 0.6560 |
| BO3 map 3 winner, given played | sigma | 400 | 0.588 | 0.578 | 0.2376 | 0.6678 |
| BO3 series (favourite) | published | 959 | 0.646 | 0.637 | 0.2194 | 0.6288 |
| BO1 series (favourite) | published | 163 | 0.595 | 0.620 | 0.2215 | 0.6341 |
| BO5 series (favourite) | published | 34 | 0.669 | 0.676 | 0.2145 | 0.6237 |
| BO5 over 3.5 / over 4.5 | sigma | 34 | 0.613 / 0.264 | 0.559 / 0.176 | | 0.6726 / 0.4727 |

By tier (sigma): over 2.5 S 0.407 vs 0.407 (n 739), A 0.425 vs 0.450 (n 220). Favourite -1.5 S 0.419
vs 0.417, A 0.362 vs 0.327. Map 1 favourite S 0.622 vs 0.595, A 0.574 vs 0.505: on map 1 the model
over-rates favourites, most of all at A-tier.

Reliability buckets (sigma, held out): over 2.5, predicted 0.3 to 0.4: 0.374 vs 0.385 (n 301); 0.4 to
0.5: 0.428 vs 0.432 (n 658). Favourite -1.5: 0.2 to 0.3: 0.290 vs 0.301 (103); 0.3 to 0.4: 0.347 vs
0.351 (399); 0.4 to 0.5: 0.445 vs 0.402 (251); 0.5 to 0.6: 0.529 vs 0.524 (206). Exact scores: 0 to
0.2: 0.149 vs 0.148 (1,258); 0.2 to 0.3: 0.239 vs 0.246 (1,722). Map 1 favourite 0.6 to 0.7: 0.646 vs
0.570 (307), the weakest bucket.

**How much the model knows about totals.** Almost nothing team-specific: the sigma pricer's log loss
on over 2.5 (0.6792) equals a constant 41% (0.6794). The value is in the *level* (41 to 42%, not 47%),
not in telling one match from another. Map 1 and map 2 average out (0.575 and 0.635 against 0.611
each). Which slot the favourite does better in depends on who picks first, which we can't see.

**The sweep gap in every price band** (all 1,946 BO3s, plain rule; favourite by model / by Polymarket close):

| Favourite's price | n (model) | P(3) plain | P(3) actual | n (Polymarket) | P(3) plain | P(3) actual |
|---|---|---|---|---|---|---|
| 0.50-0.55 | 376 | 0.499 | 0.439 | 136 | 0.499 | 0.456 |
| 0.55-0.60 | 374 | 0.495 | 0.388 | 183 | 0.495 | 0.432 |
| 0.60-0.65 | 316 | 0.485 | 0.440 | 141 | 0.485 | 0.418 |
| 0.65-0.70 | 265 | 0.472 | 0.487 | 121 | 0.472 | 0.380 |
| 0.70-0.75 | 240 | 0.453 | 0.417 | 124 | 0.453 | 0.468 |
| 0.75-0.80 | 349 | 0.427 | 0.370 | 60 | 0.428 | 0.433 |
| 0.80+ | 26 | 0.401 | 0.192 | 135 | 0.346 | 0.348 |

The gap is largest for close matches (5 to 10 points) and shrinks past a 75% favourite.

## Map identity: does the simulated veto know which map is played? (1,946 BO3s)

| Check | Rate |
|---|---|
| Simulated map 1 = real map 1 | 16.9% |
| Simulated map 2 = real map 2 | 16.8% |
| Real map 1 is one of the simulated picks | 47.2% |
| Same two picks (either order) | 18.7% |
| Simulated decider = real map 3 (812 three-map series) | 26.5% |
| Real first two maps inside the simulated picks | 1.27 of 2 on average |
| Veto distribution: mean log P(real map 1 picked) | -1.75 (uniform over the pool: -1.95) |

The veto distribution carries some information about *which maps get played*, but not about the
order. A "map 1 winner" bet is on whatever map is played first, so it should be priced flat until the
real veto is known. Once the veto is public, `map_on:<Map>` gives the named-map chance. The earlier
study found that a veto-aware map chance scored worse than flat against Polymarket, so map_on is red too.

## Polymarket check: outcome minus price (the closest real test of edge)

Polymarket has series and map 1 / map 2 markets (map 3+ only on BO5); no totals, handicap or exact
score. Prices are closing traded or mid prices, no fees. "Model side" = the side the model rates higher
than the close, by at least the gap. Won minus that side's price, points, 95% CI, discovery + holdout
(2025-10 to 2026-10-26):

| Market | LL market / model | Gap | Model side = market underdog | Model side = market favourite |
|---|---|---|---|---|
| Series (n 1,087) | 0.6162 / 0.6323 | 0+ | +1.1 [-2.1, +4.5] (691) | -0.1 [-5.3, +4.9] (349) |
| | | 5+ | +1.7 [-2.6, +6.1] (412) | -0.8 [-8.4, +6.8] (152) |
| | | 10+ | +0.5 [-5.3, +6.5] (213) | -4.0 [-19.3, +10.6] (43) |
| Map 1 (n 880) | 0.6573 / 0.6748 | 0+ | +1.6 [-2.8, +6.0] (458) | -2.2 [-7.4, +2.8] (375) |
| | | 5+ | +1.6 [-4.0, +7.6] (258) | -1.8 [-9.1, +5.5] (179) |
| | | 10+ | +2.8 [-5.5, +11.4] (119) | -7.7 [-21.0, +5.7] (53) |
| Map 2 (n 883) | 0.6377 / 0.6438 | 0+ | +0.1 [-3.8, +4.1] (557) | +2.0 [-3.9, +8.0] (279) |
| | | 5+ | +1.0 [-4.0, +6.0] (319) | +4.6 [-4.9, +14.2] (97) |
| | | 10+ | +3.6 [-4.2, +11.9] (128) | -4.3 [-29.7, +21.3] (16) |

Split by period, series underdogs at a 5+ gap: discovery -0.7 [-5.6, +4.3] (305), holdout +8.6 [-0.3,
+17.8] (107). Map 2 underdogs at 10+: holdout +18.5 [+2.6, +35.0] (32), discovery -1.3. About 50 cells
were read, so one or two clearing zero is what chance gives, and none holds in both periods.

**The structure test on Polymarket prices** (BO3, series close fed into the pricer):

| Source of P(3 maps) | n | Predicted | Actual | Log loss |
|---|---|---|---|---|
| Series close, sigma pricer | 898 | 0.400 | 0.420 | 0.6818 |
| Series close, plain rule | 898 | 0.460 | 0.420 | 0.6842 |
| Map 1 x map 2 closes, independent | 852 | 0.460 | 0.415 | 0.6830 |

Under 2.5 bought at the plain rule's fair price: won minus price **+4.0 [+0.8, +7.3]** (n 898). This is
the one number here whose interval clears zero. It measures a pricing *rule*, not a book: it pays only
if clash.gg uses that rule.

## Limit prices and ratings (per play, at the book's offered decimal price `d`)

A two-way market with a 5% margin prices each side at about fair x 1.05 in probability. To break even,
our chance must be 5% higher (relative) than the book's fair chance: about +2.5 points at 50%, +1.5 at
30%. The **required edge** below is EV per $1 at our price, set from the measured error of each
pricer: the model's log-loss gap to Polymarket for team-strength markets, and the held-out calibration
error for the structure markets. The rule: **take only when `d >= limit_decimal(p, e) = (1 + e) / p`**,
p from `props_series.price` (sigma, flat). Nothing is thrown out: a red market has a limit too; it is
just far.

| Market | Required edge e | Example (p) → fair / limit decimal | Rating | Why |
|---|---|---|---|---|
| BO3 under 2.5 maps | 4% | even match p 0.57 → 1.75 / 1.82 | **amber** | Structure holds in every era, band and both tiers; the Polymarket-derived test clears zero. Unproven against clash.gg's real lines; the edge (~4 pts) is the size of a margin |
| BO3 favourite -1.5 maps | 5% | 65% fav, p 0.40 → 2.50 / 2.63 | **amber** | Same structure (plain rule too low by 3 pts); calibrated with sigma; A-tier over-rated by 3.5 pts |
| BO3 over 2.5 / underdog +1.5 / underdog wins ≥ 1 map | 8% | p 0.41 → 2.44 / 2.64 | red | The plain rule over-prices these; value only if a book *also* over-corrects |
| Exact score (BO3) | 10% | 2-0 fav p 0.40 → 2.50 / 2.75 | red, 2-0 lines amber | Calibrated (exact-score log loss 0.5333 vs 0.5353 plain), 4-way books carry 10 to 20% margins; only the sweep scores carry the structure |
| Series winner (BO1 / BO3 / BO5) | 8% | p 0.55 → 1.82 / 1.96 | red | Model loses to the market (log loss +0.016); underdog split +1 to +2 pts, CI includes zero |
| Map 1 / map 2 winner | 8% | p 0.60 → 1.67 / 1.80 | red | Model loses to Polymarket on map 1 (+0.018) and map 2 (+0.006); map 1 favourite over-rated by 3.6 pts |
| Map 3 winner (given played) | 8% | p 0.59 → 1.70 / 1.83 | red | Calibrated (0.588 vs 0.578, n 400), no price to test against |
| Named map (`map_on`), after the veto | 10% | | red | No evidence; a veto-aware map chance was worse than flat |
| BO5 totals / handicaps | 10% | | red | 34 held-out BO5s; over 4.5 0.264 vs 0.176 hints sigma is still too low for BO5 |

**Green needs** clash.gg's own lines: at least ~150 BO3s with their under 2.5 (or -1.5) price
recorded before the start, and won minus implied price (after their margin) above zero at the low end.
`props/props_sheet.py` logs lines; that log is the record to use. At ~4 points of true edge, about 400
plays give a CI that clears zero.

## Caveats

- **Reconstructed calls.** Today's model and calibration on past inputs (in-sample for the weights and
  part of the calibration). The sweep term was fitted only on 2024-01 to 2025-09 and checked after.
- **Polymarket prices are traded or mid, not best ask, no fees.** They are a reference here, not the
  target book. clash.gg's lines and margin are not in our data.
- **Map order** is Liquipedia's slot order (Polymarket's map 1 / map 2 settlements agree on all 907).
- **The structure could be priced in already.** Big books price totals from their own map-level
  history; if clash.gg does, the amber cases are worth nothing. Only their lines can tell.
- **Correlation.** Under 2.5, favourite -1.5 and the favourite's 2-0 are largely the same bet; never
  stack them as separate plays.

## Reproducing

Scratch scripts (not in the repo): `gen_preds.py` (2,318 calls, about 70 s), `fit.py` (sigma grid,
about 2.5 min), `bt.py` (held-out tables), `pm.py` (identity and Polymarket checks), in the session
scratch folder. They read the EV research dataset of 2026-11-03 (its own scratch folder). No request,
no database.
