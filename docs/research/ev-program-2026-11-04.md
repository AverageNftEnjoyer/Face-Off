# The EV program: per-play ratings (2026-11-04)

Owner: Jack. What shipped from it: `engine/live_ev.py`, `engine/ev_table.json`, the Market tab and the Discord alerts
(`docs/live-edge/g-market-tab.md`). **Plain answer: nothing here is proven.** The ratings are the best honest reading of
past prices, and the record to test them forward (`ev_moments`) starts now.

## Owner's decisions

- Every match gets a rating from its price against a limit. No fixed EV numbers.
- Alerts post only at +2 points or more after costs, on the central estimate.
- The learned model keeps all history, with no fade.
- Old alerts are paused (model +5%, case B, past returns: all removed).
- Green is earned on price, not on years of proof, with small stakes.

## The estimator

`logit P(focus team wins) = logit(mid) + sum beta_k x_k(play)`, with all betas 0 meaning the market is right; `sd^2 = x' Cov x`;
low and high are `z = 1.645` sd either way. One row of coefficients per situation:

| Situation | When | Focus team | Inputs the engine has |
|---|---|---|---|
| `pre` | before the start | the favourite, fixed once per match | price, the published chance and range, BO1 flag |
| `map1_dip` | map 1 undecided, 5+ cents under the close | the side that fell | price |
| `after_m1` | T1 + 5 to 15 min | the map-1 winner | price, underdog flag |
| `dog_won_m1` | T1 + 5 to 15 min, see below | the map-1 winner | price (a single shift) |
| `map2` | T1 + 5 to 70 min, map 2 undecided, 3+ cents under the baseline | the map-1 winner | price, baseline, underdog flag |
| `decider` | T2 + 5 to 15 min at 1-1 | the map-1 winner | price, underdog flag |
| `decider_dip` | during the decider, 10+ cents under the T2 + 5 price | the side that fell | price |

Inputs the table knows but the engine cannot see yet count as 0 ("no opinion"): map score margin, map strength on remaining
maps, whose pick a map was, big-underdog and close-map flags. Started matches in no situation get the **market-right estimate**
(the mid, no range, always red). **BO1 and BO5 have no in-play estimate**: red, no estimate, once started.

Table: `engine/ev_table.json`, `table_version` `2026-11-04.1`, starting from the research's current table (fit on discovery, learned
through holdout day by day, widened by how far holdout disagreed, aged to 2026-11-03 under the old 18-month memory). From here
`memory_days` is null: no fade. **The earlier fade remains baked into the starting numbers**, which is why they start wider than
"no fade from day one" would have been.

For the record, the evaluated (frozen) table's values on the same four posted plays were TYLOO 36.97, BetBoom 72.84, FURIA 80.86, Falcons
66.81; the current table gives 36.19, 70.28, 76.53, 65.56. Only the current table ships.

## Results, honestly

**The frozen test (holdout, one read, engine inputs only).** Amber returned +1.4 points [-4.4, +7.2]; red -2.7 [-4.3, -1.1]; amber
minus red +4.1 [-3.1, +11.8], which includes zero. Pooled log-loss against the market: +0.0004 per series [-0.0154, +0.0160], so the
estimator **does not measurably beat the market's price**. It never rated anything green in the test.

**Claimed points did not sort realised points at the top.** Holdout, frozen table: claims of +1 to +2 points realised +3.1 [-6.4,
+12.9] (161 plays); claims of **+2 to +4, the alert bar, realised -0.2 [-10.7, +10.7] (73 plays)**; +4 to +8 realised -10.6 (6). The
+2 bar is the owner's decision, not a finding.

**The current table on past prices:** no situation in the table rates green at any recorded moment. The only green is `dog_won_m1`.

**Other work** (full reports in the program's scratch): 861 S/A series pre-match, 212 rules, 15 passed discovery, none passed holdout
outright, and BH passes 0 of 126. Live: 367 rules, 13 frozen to holdout, no green; Jack's 78% rule is about +1.5 points after costs,
range includes zero. Veto ideas: no value found. Proof sizes: a true +3 points takes about 600 to 750 plays.

## `dog_won_m1`, the first green case. Unproven

BO3; the team was the pre-match underdog (last price before the start under 50c); it won map 1 by the real-time trigger (its map-1 token
at .95 or more on two points in a row); entry 5 to 15 minutes after the trigger; ask 45c to 85c.

Recomputed with a copy of the research script's logic on **discovery + holdout only; `forward_reserved` outcomes were never read**:

| | n | won | average price | logit shift | sd |
|---|---|---|---|---|---|
| Both | **283** | **69.26%** | **62.44** | **+0.3112** | **0.1303** |
| Discovery | 189 | 69.8% | 62.2 | +0.348 | 0.160 |
| Holdout | 94 | 68.1% | 62.8 | +0.238 | 0.224 |

Low-end shift `+0.3112 - 1.645 x 0.1303 = +0.0969`. What that means at an ask, in points after the fee (central / low end):

| Spread | 45c | 50c | 55c | 60c | 65c | 70c | 75c | 80c | 85c |
|---|---|---|---|---|---|---|---|---|---|
| 1c | +6.0 / +0.7 | +6.0 / +0.7 | +5.8 / +0.7 | +5.5 / +0.6 | +5.1 / +0.5 | +4.6 / +0.5 | +4.0 / +0.4 | +3.3 / +0.2 | +2.5 / +0.1 |
| 2c | +5.5 / +0.2 | +5.5 / +0.2 | +5.3 / +0.2 | +5.1 / +0.1 | +4.7 / +0.1 | +4.2 / 0.0 | +3.6 / -0.1 | +2.9 / -0.2 | +2.1 / -0.4 |
| 3c | +5.0 / -0.3 | +5.0 / -0.3 | +4.9 / -0.3 | +4.6 / -0.4 | +4.2 / -0.4 | +3.8 / -0.5 | +3.2 / -0.6 | +2.5 / -0.7 | +1.7 / -0.8 |

So it is **green at a 1c spread across the band** (the usual spread right after map 1, on the few books recorded), green at 2c up to about
65c, and **amber at 3c or more**. The numbers were not tuned to reach green. **The low end clears by a fraction of a point**, so a
tick of spread decides the colour.

Caveats on this case:

- **It was chosen after looking.** The live study listed it as a near miss that failed the earlier screen (range touched zero), and
  the estimate comes from the same data that picked it. Its sd takes no account of that, so the true range is wider than the one shown.
- **Holdout alone does not clear:** +0.238 - 1.645 x 0.224 is below zero.
- Those prices are traded or mid prices, not recorded book asks: the record's price stands in for the live mid.
- 2.1% of triggers name the wrong team, and the trigger can fire before the map is over. Both stay in the record, as they would live.
- It has never run forward. The stake guide reaches its 1% cap whenever this case is green, because the central estimate is far above
  the price: the cap, not the evidence, sets the size.

## Skeptic's fixes applied

- **B1** The floor and cap come from the table (15c, 90c), in the rating, `limit` and `limit_now`: always red, no limit, outside them.
- **B2** Mid and half come from the live book; a one-sided book is not rated.
- **B3** `map2` is rated only 3 cents or more below the baseline.
- **B4** A dip needs the map-2 market open with its token in (.05, .95); otherwise it is 1-1 or decided, never a dip. Points from before
  the match started (and its first 15 minutes, as in the research's trigger) cannot set T1.
- **B5** No limit on red. On green and amber only `limit_now`, "at this moment"; `limit`, which re-estimates at each price, is logged and never shown; limits are untested.
- **Focus:** fixed once per match, from the first price at or after T - 24 h (before that, the first price held stands in, so one switch
  can happen at T - 24 h on thin prices). Getting the orientation wrong moves an estimate by about a point, which is why it is near the
  orientation the table was fitted on (the favourite at T - 1 h) rather than the first thin price 14 days out.

## Stake guide

From the research's `staking_fn.py`, with green following the owner's "earned on price" rather than its `proven` flag: red 0; under +2 points 0;
amber the smallest of 1/8 Kelly, 0.5% and the stake whose expected loss at the low end is 0.02% of the bank; green 1/4 Kelly at the midpoint of the
estimate and the low end, at most 1% while unproven (the research proposed up to 1.5%); under 0.1% it drops to 0. Shown only as a share, labelled a guide. The research's day caps
(3% amber, 8% in all) span matches and are stated on the tab rather than enforced.

## What is not done

**The learning refit is a separate later step, not built.** `ev_moments` records every match's moments, passes included, with everything a refit
needs: mid, bid, ask, fee rate, spread, depth, baseline, pre-match close, the published chance and range, focus, situation, rung, table version,
the estimate and its range, the limits, rating, quality passed, posted. **Outcomes are not in it**: the refit settles them by `match_key`, updates
the table with the research's Newton step (`ee_model.update`, no ageing), and bumps `table_version`. Its own skeptic note: six undamped Newton
steps should be checked for convergence on large batches before it is trusted. `edge_alerts.outcome` is also still unfilled. Comparing the rows
forward is the only thing that can prove or kill these ratings. `forward_reserved` stays unread until then.
