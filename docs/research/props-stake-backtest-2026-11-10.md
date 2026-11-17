# Stake props backtest: where our price beats Stake's close (2026-11-10)

Research only. Nothing reaches the site, nothing is committed, no repo code changed. Raw OddsPapi data and
the scripts live under `.claude/props/` (git-ignored, outside `data/`, which syncs to Neon). The question is
RotoBot-style: **in which spots does our price beat Stake's?** It is not whether we beat Stake on average.

## Plain answer

- **Stake is a sharp book on the main markets.** Its de-vigged close scores as well as Pinnacle's, or
  better, on series winner, map winner and map handicap. Our model loses to it on all three, and so does
  the `model/sim.py` challenger. No spot in those markets held up.
- **One spot holds up in both periods: BO3 under 2.5 maps.** Stake's prices imply that 45.7% of BO3s go
  to a third map. The real rate is 39.7%. In close matches (Stake favourite under 60%) Stake posts
  1.85 / 1.85 by default, which means 50%. The real under rate there is 62%. This is the sweep finding of
  `props-series-maps-2026-11-09.md`, now measured on a real book's prices.
  - Under 2.5 when our price (`props_series`, sigma) beats Stake's no-vig by 6+ points: **+13.2% per $1
    [+4.3, +21.7]** (352 plays). Discovery +15.8%, **holdout +8.0% [-7.1, +23.5]**.
  - Rating: **amber, the best candidate we have.** It is the only rule that is positive in both periods,
    and it was named before Stake's prices were seen. The holdout interval still includes zero.
- **Round markets: too little history to call.** OddsPapi keeps Stake's round lines only from
  2026-10-09, which gives 96 fixtures. One pattern stood out: Stake's opening round handicaps on the
  underdog getting rounds. It came mostly from a few badly mis-set opening lines in early October, and in
  holdout it fell to +12% [-5, +33] with CLV -5%. **Watch it, don't play it.**
- **Pistol rounds cannot be tested.** Neither OddsPapi's `/settlements` (HTTP 500) nor `/scores` (series
  score only) returns round results, and Liquipedia has none. Stake quotes round-1 pistols at an 8.2%
  margin on 99 fixtures.
- **Stake's margin is about 8.2% on every two-way market** (median 0.082; Pinnacle 0.05 to 0.06; bet365
  0.08 to 0.10). Correct score is 17.7%. A play needs roughly 4 points of true edge just to break even.

## State found (2026-11-10)

- The owner committed `props/props_series.py`, `props/props_rounds.py` and `props/props_sheet.py`
  (58e0b7c, 1adeabc). Other agents added `model/sim.py` with `evaluation/sim_validation.py`, and a
  rated-plane correction in `model/backtest.py`. All of them were used as committed. This backtest
  changed none of them.
- Collected before the pause, and complete:
  - 28 fixture windows. Windows 01 to 27 came from this task; window 28 is the probe's 11-01 to 11-09 file.
  - 917 historical-odds files (`.claude/props/oddspapi/hist/`, 34 MB gzip): 913 fetched here plus 4
    from the probe. 883 of them returned 200 with data.
  - `matched.json`: 914 of 938 local S/A matches since 2026-01-01 matched to an OddsPapi fixture.
- **Metered calls used by this task: 29.** That is 27 fixture windows, 1 `/settlements` and 1 `/scores`.
  Add the probe's ~5 and the month stands at ~34 of 250. Historical-odds calls are free and were spaced
  5.5 s apart.

## Data and method

- **Fixtures.** `/v4/fixtures?sportId=17` over 27 windows of 9 d 23 h covered every S/A match date since
  2026-01-21. Each fixture was matched to `data/matches.json` by team pair and date (±1 day). Names were
  resolved through `data/team_aliases.json`, plus a few manual aliases (1Win Team, Last Bullet,
  THUNDERdOWNUNDER, Lynn Vision, NAVI, Vitality, NiP).
- **Prices.** `/v4/historical-odds` for Stake, Pinnacle and bet365 (full timelines). Two prices were taken:
  - **Close**: the last *active* price before the cut-off. The cut-off is the earliest of the scheduled
    start, `trueStartTime`, and the book's own detected in-play start, minus 2 minutes.
  - **Open**: the first active price.
- **Point-in-time model.** Series and map markets come from the bundle's pre-match `pred`
  (`viewer/data-bundle.json`, 2026-11-03 build: today's model, each match with features from earlier
  days only), priced by `props_series.price` (flat, `SIGMA` 0.8).
- **Round markets.** `props_rounds.RoundModel(history_rows(), as_of=match day)`, the kernel model on maps
  dated before the match. Its map chance is `props_series`' slot chance. Two variants:
  - **"flat"**: no map name. This is the default, because we cannot tell whether Stake priced after the
    veto.
  - **"named"**: the map actually played.

  The two never differed by more than about a point. Series total rounds come from
  `props_rounds.series_markets` (the decider factor applies).
- **Sim challenger.** `model/sim.py` with `REVISED_GATE_CONFIG` (shadow gate) on `backtest.build_dataset`
  inputs: its map estimates, its deterministic veto and its sufficiency gate. The scorelines are computed
  exactly over its veto order, which is what its Monte Carlo estimates. Only BO3s are covered: 389 had
  enough data and 345 were rejected by its gate. It prices winner, scores, total maps, map handicap and
  map winners.
- **Evaluation.** Each Stake market was de-vigged with `props_series.devig` (proportional). A play is
  every outcome where model minus de-vigged Stake ≥ T (T = 2, 4, 6, 8 points), bet at Stake's close.
  - Return per $1 = price x won - 1. Pushes and unplayed maps are void.
  - 90% CIs bootstrap whole fixtures, because lines within a match correlate.
  - CLV = Pinnacle no-vig close x Stake price - 1.
  - Discovery is the earliest 70% of fixtures per market family and holdout the latest 30%. For series
    markets the holdout starts 2026-09-17; for round markets, 2026-10-29.
  - The "pin" variant swaps the model for Pinnacle's no-vig price, as a model-free line-shopping test.

### Data problems found and fixed (these matter for any future collector)

1. **OddsPapi labels handicap lines inconsistently.** On some fixtures the stored handicap is team 1's
   line; on others it is team 2's. A coherence check (team 1's cover chance must rise with its line)
   flipped 528 Stake handicap markets and dropped 7 it could not resolve. Before the fix, Stake's map
   handicap looked absurdly bad (log loss 0.73).
2. **In-play prices start before the "start time".** On early-starting matches, Stake's map-1 round
   totals were already at 1.02 / 10.0 before the scheduled start. A burst detector (4+ updates within
   5 minutes, moving 8+ points of implied chance, on the series or map-1 winner) sets each book's in-play
   start. It caught 83 Stake fixtures before the listed start.
3. **Book orientation conflicts.** On 9 fixtures, Stake and Pinnacle had the winner on opposite teams by
   more than 30 points. These are swapped participant order or in-play contamination, and the fixtures
   were dropped from team-side markets.
4. Stake quotes only the BO3 scores of "Correct Map Score" (catalogue length 10), so partial markets were
   accepted. Stake does not quote "Maps Winning Margin".
5. Pinnacle's pre-match prices update often, so its detected cut-off is sometimes 15 to 60 minutes early.
   Its "close" can therefore be slightly stale. CLV numbers below are a rough yardstick, not proof.

## Sample sizes (Stake markets with a result)

| Family | Fixtures (S / A) | Dates | Outcome rows |
|---|---|---|---|
| Series winner | 636 (451 / 185) | 2026-03-06 .. 11-03 | 1,272 |
| Total maps | 534 | 03-06 .. 11-03 | 1,098 |
| Map handicap | 521 | 03-06 .. 11-03 | 2,144 |
| Map 1 / 2 / 3 winner | 537 | 03-06 .. 11-03 | 2,160 |
| Correct score, OT, round totals, round handicaps, team round totals | 96 (77 / 19) | 10-09 .. 11-03 | 392 / 474 / 2,848 / 7,306 / 5,220 |
| Series total rounds | 81 | 10-15 .. 11-03 | 2,686 |

There is no Stake history before March for series markets, and none before 2026-10-09 for round markets.

## How sharp is each price? (mean log loss on the same rows; lower is better)

| Market | Ours | Stake close | Pinnacle (subset) | Stake on that subset | Sim (subset) / Stake |
|---|---|---|---|---|---|
| Series winner | 0.6298 | **0.6086** | 0.6151 | 0.6073 | 0.6354 / 0.6201 |
| Total maps | **0.6700** | 0.6770 | 0.6760 | 0.6795 | 0.6934 / 0.6900 |
| Map handicap | 0.5621 | **0.5525** | 0.5558 | 0.5506 | 0.5567 / 0.5488 |
| Map winner | 0.6636 | **0.6471** | 0.6576 | 0.6498 | 0.6795 / 0.6531 |
| Correct score | 0.5289 | 0.5358 | | | 0.5467 / 0.5414 |
| Round totals | 0.5842 | 0.5832 | 0.5878 | 0.5899 | |
| Round handicaps | 0.4406 | 0.4466 | 0.5326 | 0.5295 | |
| Team round totals | 0.6208 | 0.6263 | 0.6769 | 0.6727 | |
| Overtime | 0.3627 | 0.3669 | | | |
| Series total rounds | 0.6506 | 0.6430 | | | |

Total maps is the one market where we beat both books. Round markets are about even with Stake.

## Plays at a gap (model minus Stake no-vig ≥ T; return per $1 at Stake's close; 90% CI)

| Market (pricer) | T | Plays (fixtures) | All | Discovery | Holdout | CLV vs Pinnacle |
|---|---|---|---|---|---|---|
| **Total maps (props_series)** | 4 | 453 (439) | +7.1 [-0.4, +14.8] | +9.3 [+0.1, +18.1] | +2.6 [-10.6, +16.0] | -2.0 |
| **Total maps (props_series)** | **6** | **352 (338)** | **+13.2 [+4.3, +21.7]** | **+15.8 [+4.9, +26.4]** | **+8.0 [-7.1, +23.5]** | -1.4 |
| Total maps (props_series) | 8 | 130 (123) | +1.3 [-12.9, +16.8] | +5.9 | -6.0 | +2.0 |
| Total maps (sim) | 2 | 114 | -18.8 [-34.0, -3.8] | -15.6 | -26.8 | -7.2 |
| Series winner (props_series) | 2 / 4 / 6 / 8 | 498 / 382 / 292 / 212 | -8.3 / -7.2 / -9.1 / -5.4 | -6.4 / -6.1 / -8.5 / -5.4 | -12.7 / -9.6 / -10.7 / -5.5 | -5 to -2 |
| Series winner (sim) | 2 / 4 | 219 / 163 | -15.9 / -11.4 | -13.7 / -13.7 | -20.5 / -5.8 | -6 |
| Map handicap (props_series) | 2 / 4 / 8 | 773 / 536 / 243 | -0.7 / -3.5 / -5.1 | +4.0 / +0.5 / -0.2 | -11.4 / -11.9 / -14.3 | -4 to +3 |
| Map handicap (sim) | 4 / 6 | 285 / 172 | -8.8 / -12.1 | -8.6 / -12.3 | -9.4 / -11.7 | |
| Map winner (props_series) | 2 / 8 | 843 / 310 | -8.8 / +2.6 | -10.4 / +5.1 | -6.1 / -1.8 | -3 / +3 |
| Map winner (sim) | 2 / 8 | 488 / 288 | -7.8 / -5.5 | -14.8 / -17.8 | +2.7 / +16.1 | -4 / -2 |
| Correct score (props_series) | 4 / 8 | 80 / 49 | +13.0 [-17.7, +46.8] / +23.2 [-10.3, +62.1] | +10.7 / +44.7 | +18.0 / -8.0 | |
| Round totals (flat) | 2 / 4 | 493 / 86 | -3.9 / -3.2 | -4.5 / -4.3 | -2.8 / -1.3 | -7 / -6 |
| Round handicaps (flat) | 2 / 4 / 8 | 2,649 / 1,608 / 407 | +0.3 / +2.0 / +15.1 [-5.9, +37.2] | +0.8 / +4.1 / +15.7 | -0.8 / -1.7 / +14.4 | -6 / -6 / -5 |
| Team round totals (flat) | 4 / 8 | 1,258 / 552 | +6.8 [-5.0, +19.8] / +9.9 [-10.8, +29.2] | +6.6 / +3.1 | +7.3 / +17.7 | -5 / -4 |
| Overtime (flat) | 2 / 4 | 180 / 44 | -4.2 / +1.4 | -4.2 / -2.8 | -4.3 / +9.5 | |
| Series total rounds | 4 / 6 | 897 / 536 | -2.5 / +3.0 | +4.5 / +14.3 | -14.8 / -13.8 | |
| Pinnacle no-vig vs Stake (no model) | 2 | winner 184, map winner 313, map handicap 264, team totals 389 | -28.0 / -5.2 / -14.1 / -10.2 | | | |

Betting Stake wherever Pinnacle's no-vig price is higher **loses**, on every market. Stake's close is
not stale against Pinnacle here; if anything Pinnacle's cut-off is the earlier one (problem 5 above).

### Splits (rules picked on discovery, holdout reported honestly)

833 candidate cells were tried: market x pricer x gap x one split (side, price band, tier, map, slot,
line distance), each with n ≥ 25 plays and ≥ 10 fixtures in discovery. **30 had a discovery 90% CI
above zero. Chance alone would give about 40**, so the list is mostly noise. The cells worth naming:

| Rule | Discovery | Holdout | Read |
|---|---|---|---|
| Total maps, gap ≥ 6, side = under | +16.0 [+6.4, +26.4] (213) | +4.5 [-9.0, +21.6] (114) | Same spot as the headline |
| Total maps, gap ≥ 6, tier S | +17.3 [+6.7, +28.7] (188) | +10.9 [-8.4, +28.2] (79) | Same spot |
| Total maps, gap ≥ 6, price 1.50-2.00 | +14.2 [+4.1, +25.4] (197) | +8.8 [-6.3, +22.5] (104) | Same spot |
| **Under 2.5, Stake favourite < 60% (no model, named in advance)** | +20.2 [+6.4, +34.1] (120) | +6.3 [-12.6, +25.0] (59) | All: +15.6 [+3.5, +27.2] (179) |
| Team round total, favourite under, gap ≥ 4 | +51.3 (68 plays, 12 fx) | +62.1 [+13.6, +134.6] (75, 6 fx) | 18 fixtures in all; the same bet as the dog getting rounds |
| Team round total, map 3, gap ≥ 4 | +42.7 (15 fx) | +58.1 (11 fx) | Tiny |
| Round handicap, map 3, named, gap ≥ 4 | +34.6 (23 fx) | +27.4 [+14.0, +39.8] (14 fx) | Tiny |
| Round handicap / team total on Dust2 or Nuke | +25 to +58 | -4 to -43 | Noise: map cells flipped sign |
| Map handicap, gap ≥ 8, tier S | +22.9 | -33.2 | Failed |
| Map winner, map 2, gap ≥ 8 | +46.0 | -2.5 | Failed |
| Series total rounds, under, gap ≥ 8 | +34.8 | -0.6 | Failed |

### Opening prices (edge against Stake's open, bet at the open)

| Rule | All | Discovery | Holdout |
|---|---|---|---|
| Round handicap, underdog + rounds, gap ≥ 8 | +61.9 [+11.0, +123.6] (217 plays, 21 fx), CLV +56 | +104 [+14, +214] (13 fx), CLV +105 | +12.3 [-5.4, +33.4] (8 fx), CLV -5 |
| Same plays at Stake's close | +8.3 [-12.9, +30.1] | +14.8 | +1.5 |
| Under 2.5, Stake favourite < 60%, at open | | +18.3 [+4.6, +32.1] | +6.6 [-12.3, +25.4] |
| Team round totals, gap ≥ 4, at open | +13.4 [+1.5, +25.6] (96 fx) | +12.1 | +15.4 [-4.2, +35.4] |

On the underdog + rounds plays, Stake's price moved from 2.17 at the open to 1.52 at the close (no-vig
0.584 to 0.649), towards our 0.750; they won 77.4%. Most of that is early-October opening lines that
were badly mis-set: discovery CLV +105%, against holdout CLV -5%. It is evidence that Stake's opening
round lines can be wrong. It is not yet evidence of a lasting edge. Stake's under 2.5 price does not move
between open and close (no-vig 0.540 to 0.543), so that spot is the same at the open as at the close.

## The plays, with rules for the price sheet

Every line gets a limit and a colour (owner's rule). Stake de-vigs proportionally, so with Stake's
margin m on the market, "our p beats Stake's no-vig by T" is the same as **price ≥ 1 / ((p - T) x (1 + m))**.
At Stake's usual m = 0.082 that is 1 / ((p - T) x 1.082).

| Market | Colour | Rule / limit | Evidence |
|---|---|---|---|
| **BO3 under 2.5 maps** | **amber (best candidate)** | Take when Stake decimal ≥ 1 / ((p - 0.06) x 1.082), p = `props_series.price(...)["maps_total:2.5"]["under"]`. Close match at p 0.58: limit 1.78, so Stake's usual 1.85 clears (EV at 1.85 is +7.3% on our p) | +13.2% [+4.3, +21.7] (352); holdout +8.0 [-7.1, +23.5]; under at Stake's 1.85 when its favourite is under 60%: +15.6% [+3.5, +27.2] (179) |
| BO3 favourite -1.5 maps | red at Stake | Limit 1 / ((p - 0.08) x 1.082) | The same structure in principle, but at Stake every gap failed in holdout (-11 to -14%) |
| Series winner, map winner, map handicap | red | 1 / ((p - 0.08) x 1.082) (the series doc's 8%) | We lose to Stake's close at every gap; the sim challenger loses more |
| Correct score | red | 1 / ((p - 0.10) x 1.18) (Stake margin 17.7%) | +13% [-18, +47] on 80 plays; holdout mixed |
| Round handicap, underdog + rounds, at Stake's open | amber (watch, small) | Open price ≥ 1 / ((p - 0.08) x 1.082), p from `props_rounds.map_markets` (flat) | Holdout +12% [-5, +33], 8 fixtures; the discovery edge was mis-set lines |
| Round totals, round handicaps at close, team totals, OT, series total rounds | red | 1 / ((p - 0.08) x 1.082) | About even with Stake; nothing held in holdout |
| Pistol rounds | no model, no result data | | |

**Correlation.** Under 2.5, the favourite -1.5 and the 2-0 correct score are one bet. So are the
underdog + rounds and the favourite's team total under. Stake at most one play per group.

**Do not use CLV against Pinnacle to judge the under 2.5.** Pinnacle also under-prices sweeps (its no-vig
under is 0.567; the real rate is 0.603), so a correct under play shows slightly negative CLV (-1 to -3%).
Judge it by outcome minus price.

## What to log going forward

1. **Daily, after each S/A match: one free `/historical-odds` call** (stake, pinnacle, bet365) and a
   `/fixtures` call per day or two (metered: about 15 to 30 a month). Store the raw gzip under
   `.claude/props/oddspapi/` (or later a Neon `market_prices` table: it grows per match and with time,
   so never in `data/`, the page or a lazy file). Apply the three fixes above: handicap orientation, the
   in-play burst cut-off, and the book-conflict drop.
2. **For each play the sheet rates: the price we saw and when**, alongside Stake's open, T-60 and close,
   our p and the rule's limit. That record is what can turn amber into green.
3. **The under 2.5 spot.** Log every S/A BO3 where Stake's under is at or above the limit, rated or not:
   no play count is a gate. The beta Odds log page shows the backtest and the forward plays as one running
   total with its interval, how many more plays that interval needs to exclude zero at the return seen
   (about 417 forward plays alone if the return is the holdout's +8%), and a weak / building / strong label.
   Track the close-match cell (Stake favourite under 60%) separately.
4. **Round markets.** Keep collecting: OddsPapi's history only goes back to 2026-10-09. Rerun this test
   when there are 300+ fixtures. Record whether the veto was public when Stake's round lines moved
   (Liquipedia veto time), so the named-map variant can be tested properly.
5. **Pistol results.** No source found: OddsPapi `/settlements` gave HTTP 500 and `/scores` has the
   series score only. A round-by-round source (HLTV round history, GRID) is needed before pistols can be
   priced.

## Caveats

- The model is today's model on point-in-time inputs (the bundle's reconstruction). Its weights saw data
  up to about 2025-10, so 2026 is mostly out of sample for the weights. `props_series`' SIGMA was fitted
  on 2024-01 to 2025-09: out of sample here.
- Stake on OddsPapi is a third-party copy of Stake. It is not clash.gg, whose prices may differ (Betby
  feed, its own margin). The under 2.5 result says *a* big book prices sweeps with the plain rule. Check
  clash.gg's under 2.5 against the same limit.
- Plays within a match are correlated (many round lines per map). The CIs bootstrap whole fixtures, but
  per-line ROI weights a map with 16 lines more than a map with 4.
- 96 fixtures for round markets is small: one tournament run can swing any cell by ±30%.
- Max stake, limits and whether the opening lines took real money are unknown.

## Reproducing (local, git-ignored)

All scripts are in `.claude/props/tools/`:

| Script | What it does |
|---|---|
| `oddspapi_get.py` | Client; key from `.env`, sent only to api.oddspapi.io |
| `match_fixtures.py` | Matches fixtures to our matches → `matched.json` |
| `fetch_hist.py` | Fetches historical odds (free; 5.5 s apart) |
| `livecheck.py` | In-play start per fixture and book → `live_start.json` |
| `extract.py` | Open / close / T-60 prices → `prices.jsonl.gz` |
| `precompute.py` | `history_rows` and `build_dataset` inputs → `cache/pre.pkl` |
| `eval_build.py` | Joins prices, model, sim and results → `cache/plays.jsonl.gz`, `cache/margins.json` |
| `analyze.py` | Tables → `cache/report.txt`, `cache/rules.json` |

Run them in that order; everything after the fetch takes under 3 minutes.
