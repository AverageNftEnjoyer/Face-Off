# Round-level sub-markets per map: model, backtest, limit prices (2026-11-09)

Owner: Jack. Agent B of the props study (target book: clash.gg). Code: `props/props_rounds.py` (research, local only;
nothing reaches the site). Companion docs: [props-series-maps-2026-11-09.md](props-series-maps-2026-11-09.md) (series and
map markets, agent A) and [props-round-data-sources-2026-11-09.md](props-round-data-sources-2026-11-09.md). Pistol-round
markets are out of scope: we have no round-by-round data.

**Plain answer.** Round markets are mostly base rates. Knowing the teams, their sides or their habits adds nothing we
could measure once the map chance is known. Three structures are real and testable against a book's price:

1. **The first half is much less one-sided than the map.** A 70%+ map favourite wins the first half only 54% of the time
   (49% for a 50-60% favourite). A book that scales the half from the map price overprices the favourite's half.
2. **The map chance fixes the margin.** A naive handicap (map chance times the population margin) underprices the
   favourite at -3.5 to -5.5.
3. **Winner and total are correlated.** A favourite win comes with fewer rounds, so a combo priced as the product of the
   two legs is mispriced.

**Real clash.gg prices are unknown.** Every "beat the book" number below is a simulation against a book that prices from a
stated rule with a 6% margin. It shows where an edge would come from. It does not prove one. Nothing here is proven, and
nothing is rated green except one narrow case at a price.

## Data

- **Round scores.** `collectors/events.discover` over every cached Liquipedia event page in `data/raw/pages/`, with its
  calendar-year window lifted. That gives 5,603 S/A maps from 2023-10-16 to 2026-11-03 with final score, halves by side
  (CT / T), overtime rounds and first side. Every map in `data/matches.json` with round data joined, and 54 unrated
  bracket rows did not. `data/matches.json` and `data/matches_lower.json` hold winners only, no rounds.
- **Map chance (`map_p`).** The predictor's point-in-time per-map chance for the map actually played
  (`predict_match(build_dataset input)["pool_map_probs_exact"]`, the raw BO3 level). 33 maps outside the pool fell back
  to the flat per-map chance. Its weights were fitted on data up to about 2025-10, so maps before 2025-10-08 are
  in-sample for the weights, though not for the features. Results are also shown for 2025-10-08 onward only.
- **Test set.** 3,975 S/A maps from 2025-01-01 to 2026-11-03 (3,274 S, 701 A). The walk-forward refits every quarter on
  maps dated before the quarter. Team features use only maps dated before the match day.
- **Base rates in the test set.** Mean total 21.73 rounds. Over 21.5: 47.3%. Overtime: 12.5%. First half 6-6: 14.7%.

**The raw `map_p` is overconfident.** The best walk-forward temperature on its logit was 0.75 to 0.85 in every refit (for
example, stated 64.8% won 62.3%). The round model works at the calibrated level (`calibrate_map_p`, `MAP_P_TEMP` 0.8).
Agent A's slot chances are already at the published level. This matters for A: the raw `pool_map_probs` should not be
priced as they are.

## Models

All models price from one final-score distribution per map, so every market of a map is coherent.

| Name | What it is |
|---|---|
| **B0**, population | Totals, OT and 6-6 halves at the training base rate. Handicap = map chance x P(margin > H \| win). Regulation 1x2, half 1x2 and winner & total = the map chance times the base rate, legs independent. This is the "naive book". |
| **B1**, round race | Each round a coin at log-odds x ± e (CT / T half), x a normal mixture with spread sigma, mu solved so P(win) = map chance. Race to 13, MR3 overtime. sigma fitted per refit (0.40 every time). |
| **B1t** | B1 plus the map's CT edge and both teams' side tilts (shrunk, point in time). |
| **K**, kernel | The empirical score distribution of past maps near the same map chance (Gaussian kernel on the logit, bandwidth 0.25 raw, each map mirrored), pinned so P(win) = map chance. |
| **K+** | K plus double weight for the same map and a closeness tilt (the team pair's shrunk mean of actual minus expected total). The closeness weight was fitted to **0 in 7 of 8 refits**. |

**Why the race model is only the fallback.** Fitted by likelihood (2023-10 to 2024-12), a single spread puts too little
mass on overtime and 13-11 and too much on totals of 20-21:

| Total rounds | 13-17 | 18-19 | 20-21 | 22-23 | 24 | OT |
|---|---|---|---|---|---|---|
| Actual | 14.7% | 18.7% | 18.2% | 22.6% | 12.5% | 13.3% |
| Race, sigma 0.42 | 15.1% | 18.0% | 22.1% | 23.1% | 11.1% | 10.6% |
| Race, best scale mixture (half 0, half 0.6) | 13.7% | 16.0% | 21.5% | 24.4% | 12.4% | 12.0% |

A random side effect did not fix it either (e_sd up to 0.5). Real maps have a dip at 20-21 that a coin per round does not
produce. The race model also puts 6-6 halves at about 19% against 14.7% seen. So the shipped default is the kernel
(`RoundModel`, rebuilt on the calibrated scale, bandwidth 0.20 = 0.25 raw), and the race model with the mixture spread is
used only when history cannot be loaded.

**Team and map tendencies.** Side tilts, a team's closeness and the map's CT edge were all built point in time and shrunk.
B1t matched B1 to four decimals on every market, and K+ against K differed by less than 0.001 in log loss. Team
tendencies on top of the map chance carry no measurable signal in this data. They stay in the code (`Tendencies`) for the
fallback, at weights that do nothing harmful.

## Backtest: scores (3,975 maps; mean log loss / Brier; delta = K+ minus the baseline, 90% CI clustered by match)

| Market | Rate | B0 | B1 | K+ | K+ - B0 | K+ - B1 |
|---|---|---|---|---|---|---|
| Over 19.5 | 67.5% | .6304 / .2193 | .6301 / .2192 | .6302 / .2192 | -.0002 [-.0013, +.0009] | +.0001 |
| Over 20.5 | 57.6% | .6815 / .2442 | .6818 / .2443 | .6817 / .2443 | +.0002 [-.0009, +.0012] | .0000 |
| Over 21.5 | 47.3% | .6918 / .2493 | .6922 / .2495 | .6922 / .2495 | +.0004 [-.0006, +.0015] | .0000 |
| Over 22.5 | 35.8% | .6525 / .2300 | .6527 / .2300 | .6525 / .2300 | .0000 [-.0009, +.0008] | -.0001 |
| Over 23.5 | 25.5% | .5678 / .1900 | .5701 / .1908 | .5682 / .1901 | +.0004 [-.0003, +.0010] | -.0019 [-.0039, .0000] |
| Overtime | 12.5% | .3772 / .1095 | .3771 / .1095 | .3768 / .1094 | -.0003 [-.0014, +.0007] | -.0002 |
| Fav -2.5 | 51.9% | .6873 / .2471 | .6868 / .2468 | .6868 / .2468 | -.0005 [-.0011, .0000] | .0000 |
| Fav -3.5 | 43.1% | .6812 / .2440 | .6795 / .2432 | .6797 / .2433 | **-.0015 [-.0028, -.0003]** | +.0002 |
| Fav -4.5 | 34.6% | .6425 / .2252 | .6414 / .2247 | .6412 / .2245 | -.0014 [-.0029, +.0001] | -.0002 |
| Fav -5.5 | 28.3% | .5931 / .2018 | .5922 / .2014 | .5918 / .2013 | -.0013 [-.0029, +.0001] | -.0003 |
| Regulation 1x2 | 3-way | .9502 | .9499 | .9497 | -.0004 [-.0015, +.0007] | -.0002 |
| First half 1x2 | 3-way | .9925 | .9955 | .9907 | -.0018 [-.0037, +.0001] | **-.0048 [-.0075, -.0024]** |
| Winner & total 21.5 | 4-way | 1.3478 | 1.3452 | 1.3449 | **-.0029 [-.0053, -.0006]** | -.0003 |

Fav -1.5 is the map winner itself, since a map is never won by 1 in regulation. From 2025-10-08 onward (2,587 maps) the
picture is the same: totals flat, first half -.0022 against B0 and -.0045 [-.0079, -.0010] against B1, winner & total
-.0034 [-.0062, -.0005] against B0.

**Splits.**
- **A tier (701 maps):** the same, all CIs include 0 except first half against B1 (-.0091).
- **Favourite 70%+ (490 maps):** first half K+ -.0187 [-.0320, -.0067] against B0 and -.0155 against B1. OT seen 8.0%:
  K+ says 10.9% and the race model 9.7%, so K+ loses to B1 by +.0053 here. The base rate (12.6%) is worse still.
- **Favourite 50-60% (2,025 maps):** K+ is slightly worse than B0 on the first half (+.0017). The fav wins the half 49.0%
  where K+ says 45.2%: the kernel's half distribution is not pinned to the map chance.

**Calibration** (8 equal-count bins of K+'s probability, predicted -> seen):
- **Over 21.5:** 0.449 -> 0.476, 0.471 -> 0.439, 0.486 -> 0.531, 0.514 -> 0.473. The model spreads 45-51% across maps that
  all land near 47%: the spread is noise.
- **OT:** 0.106 -> 0.099, 0.130 -> 0.135, 0.151 -> 0.129.
- **Fav -3.5:** 0.331 -> 0.369, 0.398 -> 0.459, 0.478 -> 0.475, 0.517 -> 0.539, slightly low in the middle.
- **B0 fav -3.5** is low in every bin: 0.383 -> 0.457 (+3.4 sd), 0.446 -> 0.483. This is why a naive handicap book loses.

## Backtest: against a simulated book (6% margin, best-EV side per market per map, realised = outcome minus price)

Book prices: implied = book probability x 1.06 (proportional margin). Bets are taken when K+'s EV at that price clears the
threshold. Realised is the return per $1 staked, with a 90% CI clustered by match. **These books are stand-ins. clash.gg's
prices were never seen.**

| Market | Book from | EV bar | Bets | Claimed EV | Realised |
|---|---|---|---|---|---|
| Over / under 21.5 | B0 (base rate) | +3% | 101 | +6.7% | -6.2% [-22.6, +10.7] |
| Over 23.5 | B0 | +3% | 106 | +10.6% | +19.5% [-4.4, +46.3] |
| OT | B0 | +3% | 607 | +8.0% | +1.0% [-15.8, +17.7] |
| Fav -3.5 (all on the fav side) | B0 | +3% | 199 | +4.3% | **+15.0% [+2.9, +27.9]** |
| Fav -4.5 | B0 | +6% | 287 | +8.3% | **+12.5% [+0.8, +24.3]** |
| Fav -5.5 | B0 | 0 | 2,017 | +4.9% | +6.0% [+0.1, +11.7] |
| First half 1x2 | B0 | +3% | 1,409 | +11.9% | **+12.0% [+4.4, +19.1]** |
| First half 1x2 | B1 (race) | +3% | 1,620 | +9.8% | **+8.8% [+2.1, +15.8]** |
| Winner & total 21.5 | B0 (independent legs) | +3% | 1,700 | +8.9% | +7.3% [-0.7, +16.3] |
| Winner & total 21.5 | B1 | +3% | 1,066 | +7.4% | **+15.8% [+7.5, +24.8]** |
| OT yes | B1 | +3% | 3,549 | +13.0% | +5.9% [-2.2, +14.0] |
| Over 23.5 | B1 | +3% | 3,485 | +9.0% | **+7.0% [+2.1, +11.9]** |
| Any market | K (a book with our own model) | +3% | small | | no edge; OT -21% |

**Side and period splits** (bar +3%):

- **First half.** Every bet was on the **map underdog's half** (or a few draws). Against B0: 2025-01 to 10 +12.3%
  [-0.7, +24.9] (533 bets), after 2025-10-08 +13.9% [+3.8, +24.2] (776). Against B1: +2.8% (770), then +14.3% [+5.0, +23.8]
  (850). It holds in both periods against the naive book.
- **Handicaps** against B0 are all on the favourite's side (-3.5: +14.2% before, +17.2% after, small n). Against B1 the
  bets flip to the underdog's +3.5 (+32.6% on 44 before, +11.2% [-5.0, +28.4] on 136 after). So the edge depends on which
  way the book errs. A book with no margin model is beaten on the favourite's -H, a race-model book on the dog's +H.
- **Winner & total.** Against B0 the bets were dog & over (+10.3% [-1.6, +22.4] after) and fav & under. Against B1 they
  were fav & over (+18.3% before, +16.0% after, both CIs above 0).
- **Over 23.5 / OT against B1** is the race model's own error (too little OT). It earns only after 2025-10 (+10.4%,
  +11.5%), not before (+0.6%, -4.0%).

**Series total rounds (BO3, pre-veto, 1,481 series).** The kernel per map at the flat per-map chance, with the decider
scaled by `DECIDER_FACTOR`. The fitted factor was 0.88 to 0.93 by quarter, so independent maps overstate P(3 maps) by
about 11%. The series favourite's strength barely moves P(3 maps): 40.5%, 41.7% and 39.2% for 50-60%, 60-70% and 70%+
favourites. Log loss against the population rate at 44.5 / 48.5 / 52.5: .6724 vs .6727, .6932 vs .6947, .6869 vs .6875.
The model still reads 1.5 to 2.5 points high (over 48.5: 51.6% said, 49.1% seen; totals fell in 2025-26). Simulated book
returns at +3% ranged from -3.4% to +4.9% across lines, which is noise. Without the decider factor the model was 6 points
high and lost about 3%.

## Verdicts and limit-price rules (EV per play; nothing thrown out)

`rate(key, outcome, p, decimal_odds, map_p_a)` in the module applies these rules. "Limit" is the lowest decimal price
worth taking: limit = (1 + EV needed) / p. Green needs the low end p - band to clear the stated EV.

| Family (key) | Rating rule | Amber limit | Green | Why |
|---|---|---|---|---|
| Total rounds (`total:`), team totals | amber at EV ≥ +6%, else red | 1.06 / p | never | A base-rate market. Our number is the population rate, so a price only pays when the book's line is off the population. |
| Series total (`series_total:`) | amber at EV ≥ +6% | 1.06 / p | never | Model ≈ population, and runs high. |
| Overtime (`ot`), regulation 1x2 (`reg_1x2`) | amber at EV ≥ +8%; **red on OT yes / draw when the favourite is 70%+** | 1.08 / p | never | Long odds; the model overstates OT for big favourites (10.9% said, 8.0% seen). |
| Round handicap (`hcap_a:`) | amber at EV ≥ +4% | 1.04 / p | never yet | The map chance -> margin link held in test. Which side pays depends on how the book errs. |
| Series round handicap | amber at EV ≥ +6% | 1.06 / p | never | Untested. |
| Winner & total (`winner_total:`) | amber at EV ≥ +5% | 1.05 / p | never yet | Correlated legs. Edges were real against both stand-in books, but on different sides. |
| **First half 1x2 (`half1_1x2`)** | amber at EV ≥ +3%; **green on the map underdog's half when the price clears (1.02) / (p - 0.03)** | 1.03 / p | (1.02)/(p - 0.03), dog side only | Held before and after 2025-10 against the naive book, and after it against the race book. |
| Exact score, half score | amber at EV ≥ +10% | 1.10 / p | never | High variance, untested. |
| Map winner, series winner, maps played | not rated here | | | props_series owns them. |

**Worked examples** (map chance 0.68 for A on Inferno):

| Outcome | Model p | Amber limit | Green limit |
|---|---|---|---|
| B wins the first half | 31.6% | 3.26 | 3.57 |
| Over 21.5 | 47.3% | 2.24 (needs a book well off the 47% base) | |
| A -3.5 | 47.5% | 2.19 | |
| OT yes at 12.0% | | 8.99 (red if A's chance were 70%+) | |

**On green.** The first-half underdog is the only green, and it is green only on price. Its record is a simulation
against a stand-in book. Since clash.gg's half prices are unknown, the first real step is to paste a few dozen clash.gg
half lines into `props/props_sheet.py` and check whether clash.gg prices the half off the map line (then this applies) or
off its own half model (then the edge may not exist). Stakes follow the program's guide: small, at most 1% while unproven.

## Caveats

- Real book prices are unknown, and the stand-in books are guesses at how a book might price. An edge against B0 or B1
  says only that such a book would lose.
- Many markets x lines x thresholds were looked at. A few CIs above zero are expected by chance. The first-half result is
  the most consistent across periods and books. The handicap and combo results flip side with the book.
- About a third of the test maps predate 2025-10-08, so the predictor's weights saw them in-sample.
- `map_p` comes from today's predictor configuration. A model change moves all of these numbers, so rerun the backtest.
- The kernel's first-half distribution is not pinned to the map chance. At 50-60% favourites it under-rates the
  favourite's half by about 4 points.
- Overtime formats: every map is treated as MR12 with MR3 overtime (the CS2 standard). An event with another format
  would be mispriced.
- Series markets assume independent maps apart from the decider factor. Agent A's shared-shock SIGMA models the same
  effect at the series level. The two are not yet the same mechanism.

## Reproducing

The research scripts lived in scratch and are not kept. The module reproduces the model: `history_rows()` builds the data
(about 10 s), `RoundModel(rows, as_of=D)` is the point-in-time kernel, and `score_vec` is the race model. The walk-forward:
for each quarter from 2025-01, fit on maps dated before it (sigma by likelihood over 0.30 to 0.50, temperature on map_p
over 0.60 to 1.20, closeness weight over 0 to 0.06), then score that quarter's maps with tendencies taken from maps before
each match day.
