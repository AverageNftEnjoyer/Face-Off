# Map markets and lower tiers: more model-vs-Polymarket comparisons? (2026-10-26)

**Status: done. Result: map 1 markets add about 79 comparisons a month on the matches we already
track, and they tell the same story as the series markets: the market is better than the model.
Lower tiers have no model calls to compare (by design), so they add nothing today.**
Research only, read-only. It follows `lookback-model-vs-polymarket-2026-10-26.md` and uses its
matched series, its ledger read and its method.

## Plain-English summary for Jack

- **Map 1 markets are real markets.** On the S/A series we already compared, 757 had a "Map 1 Winner"
  market (every BO3 and BO5; a BO1 has no map market, the series is the map). The median one traded
  about $170,000, a quarter of the series market. Only 89 traded under $10,000.
- **Who was better on map 1.** The market again (log loss 0.6533 against the model's 0.6715). The
  difference is significant, and about the same size as on series. Elo alone was also worse than the market.
- **The gaps.** When the model and the map 1 price disagreed, map 1 landed where the market said, at
  every gap size.
- **The underdog gap shows up again, and is again not proven.** Where the model rated the market's
  map 1 underdog 5 points or more above its price (218 matches), the underdog won 2.2 points more often
  than its price said. Every interval includes zero. On the favourite side it is flat or negative,
  as on series.
- **How much faster this makes the underdog test.** Map 1 gives about 24 qualifying matches a month,
  as many as series. But map 1 and the series are mostly the same event (the map 1 winner won the
  series 81% of the time), so together they are worth about 1.4 times the series data alone, not 2
  times. And the test we registered today is about series only: map 1 can only be a second,
  separate test, registered before it sees new data.
- **Lower tiers.** The model makes no calls on B-tier or qualifier matches, and the ledger holds
  none. That is the two-plane rule (ADR-001), not a gap. Polymarket lists about 1,040 CS2 series a
  month that we do not compare. Most are small: about half of them traded under $10,000. About 30 a month
  traded over $200,000 (DraculaN, Stake Pulse Beat, IEM global qualifiers, CCT Global, NODWIN). Making
  calls there is an owner decision with a real cost to the two-plane design; it is set out below.
- **One gap in our own coverage.** The BLAST Bounty online qualifier (32 series in January and July,
  top teams such as Liquid, Falcons, Aurora, Spirit) is in neither of our data files, though its
  Polymarket markets traded $26.8 million. Those are S/A teams the model knows well.

## Method

1. **Series.** The look-back's 869 matched S/A calls (ledger, scored, champion, not shadow), with their
   series closing prices and Polymarket events.
2. **Map markets.** In each matched event, the one `child_moneyline` market titled "Map 1 Winner"
   (and "Map 2 Winner" for an exploratory check), oriented to team A with `edge/market_map._orient`.
   757 of 869 have one: all 732 BO3 and 25 BO5. No BO1 has one. Map 3+ markets exist on 78 of 10,957
   events and were not used.
3. **When a map market closes.** Map 1 starts when the series starts, so map 1's closing price is the
   last price at or before Polymarket's scheduled series start, the same rule as the look-back
   (CLOB `/prices-history`, 6 h before to 1 h after, 5-minute points; 1,514 requests). Median age 4.7
   minutes, none over 60. Map 2 starts mid-series, after map 1 is known. Its price just before map 2
   knows the map 1 result and the model's pre-series number does not, so that comparison would be
   unfair to the model. Map 2 is therefore only compared at the series start (both sides know the
   same things), as an exploratory row.
4. **Outcome.** Polymarket's settlement of the map 1 market. Cross-check: for all 755 matches that
   `data/matches.json` lists with a map 1 winner, the settlement agrees.
5. **The model's map 1 chance.** The ledger records only the series probability, not per-map chances.
   The model has its own rule for one map when the map is not known: `predictor.flat_map_prob`, the
   one per-map chance that gives the series chance (BO3: series = p²(3 − 2p), inverted). That is
   exactly how it publishes a BO1 chance. It is applied to the published `prob_a` (after
   calibration) for BO3 and BO5 calls; Elo the same way from `baseline_prob_a`. No model change.
   Limitation: it gives every map the same chance, so it ignores which map is played, and the market
   usually knows the map 1 pick when it closes.
6. **Veto-aware version (exploratory).** Each ledger entry stores its point-in-time engine input.
   The current model was replayed on those 879 inputs (read-only Neon read; it reproduces the
   recorded raw probability for all live and published calls, and within 0.001 for 758 of 852
   reconstructed ones; the other 94 differ a little because the model changed after they were
   recorded). The replayed simulated veto gives per-map chances. Where the map actually played first
   (from `matches.json`) is one of the simulated veto's maps (493 of 755), its chance was taken and
   all maps shifted together so the series chance equals the published one, as `_scoreline_maps` does.
7. **Scoring.** As in the look-back: log loss clipped to [0.01, 0.99], paired differences, 95%
   bootstrap intervals (5,000 resamples); positive = model worse than market.
8. **Lower tiers.** Every closed Polymarket CS2 event with a series market (10,955, 2026-01-15 to
   2026-10-28) was classed by whether its teams resolve to our team names and its pair, best-of and day
   (±1) match a series in `data/matches.json` (rated) or `data/matches_lower.json` (context). Per-month
   figures are the mean of February to September, the full months.

## Results: map 1

| Slice | n | Market | Model | Model minus market [95% CI] | Elo minus market [95% CI] |
|---|---|---|---|---|---|
| All | 757 | 0.6533 | 0.6715 | **+0.0182 [+0.0043, +0.0322]** | +0.0140 [+0.0012, +0.0266] |
| S-tier | 590 | 0.6478 | 0.6596 | +0.0118 [−0.0040, +0.0273] | +0.0088 [−0.0056, +0.0231] |
| A-tier | 167 | 0.6726 | 0.7136 | +0.0410 [+0.0085, +0.0721] | +0.0322 [−0.0002, +0.0625] |
| BO3 | 732 | 0.6544 | 0.6732 | +0.0188 [+0.0042, +0.0331] | +0.0137 [+0.0005, +0.0274] |
| BO5 | 25 | 0.6200 | 0.6222 | +0.0022 [−0.0427, +0.0505] | +0.0219 [−0.0243, +0.0652] |
| Map 1 volume under $10k | 89 | 0.6827 | 0.6930 | +0.0104 [−0.0312, +0.0533] | +0.0109 [−0.0299, +0.0539] |
| $10k–50k | 56 | 0.5552 | 0.6336 | +0.0784 [+0.0234, +0.1304] | +0.0874 [+0.0332, +0.1391] |
| $50k–200k | 277 | 0.6418 | 0.6665 | +0.0248 [+0.0014, +0.0481] | +0.0118 [−0.0111, +0.0333] |
| Over $200k | 335 | 0.6714 | 0.6763 | +0.0049 [−0.0161, +0.0250] | +0.0043 [−0.0132, +0.0219] |
| First half (by date) | 378 | 0.6431 | 0.6704 | +0.0273 [+0.0067, +0.0478] | +0.0243 [+0.0050, +0.0438] |
| Second half | 379 | 0.6635 | 0.6727 | +0.0092 [−0.0105, +0.0279] | +0.0037 [−0.0141, +0.0206] |
| *Series market, same 757 matches* | 757 | 0.6004 | 0.6227 | +0.0223 [+0.0046, +0.0403] | +0.0249 [+0.0088, +0.0416] |

No slice shows the model ahead of the map 1 price. On map 1 the model is not better than Elo alone
either (the flat map chance loses some of the model's series edge over Elo). The thinnest markets
(under $10k) are not where the model does best; the gap there is within noise.

**Veto-aware version (exploratory, 493 matches where the played map 1 was in the simulated veto).**
Flat chance minus market +0.0060 [−0.0105, +0.0229]; veto-aware minus market +0.0175 [+0.0005,
+0.0344]. Knowing the map made the model's map 1 chance worse, not better. The simulated veto's
first map was the map actually played first in only 125 of 730 BO3s (17%).

**Gaps on map 1** (on the side the model rates higher; won minus price):

| Gap size | n | Outcome minus market price [95% CI] |
|---|---|---|
| 0 to 3 points | 186 | +0.009 [−0.058, +0.078] |
| 3 to 6 points | 204 | +0.005 [−0.058, +0.068] |
| 6 to 10 points | 187 | −0.001 [−0.073, +0.071] |
| 10 to 15 points | 110 | −0.006 [−0.094, +0.084] |
| Over 15 points | 70 | +0.028 [−0.083, +0.139] |

None differs from zero; bigger gaps do not do better.

**The underdog split on map 1.** Every threshold here is exploratory: the pre-registered rule is
about series, not maps. The 5-point row mirrors it.

| Model rates the market's map 1 underdog higher by at least | n | Underdog's price | Underdog won | Won minus price [95% CI] |
|---|---|---|---|---|
| 0 points | 379 | 0.370 | 0.396 | +0.025 [−0.020, +0.073] |
| 3 points | 288 | 0.368 | 0.396 | +0.028 [−0.025, +0.080] |
| 5 points | 218 | 0.363 | 0.385 | +0.022 [−0.040, +0.086] |
| 8 points | 147 | 0.359 | 0.381 | +0.022 [−0.054, +0.098] |
| 10 points | 111 | 0.352 | 0.360 | +0.008 [−0.077, +0.099] |
| 15 points | 54 | 0.319 | 0.370 | +0.051 [−0.072, +0.172] |

When the model rates the market's map 1 favourite higher instead: −0.016, −0.013 and +0.005 at 0, 5
and 10 points (all intervals include zero). The veto-aware version gives +0.009, +0.030 and +0.031 at
0, 5 and 10 points (n 273, 154, 78), also all within noise. The direction matches the series
finding: about 2 points above the price, on the underdog side only. It does not grow with the gap
here, and nothing is significant.

**Map 2, priced at the series start (exploratory).** 757 matches, median map 2 volume $232,000
(it includes trading during the series). Model minus market +0.0074 [−0.0059, +0.0205]; Elo +0.0098
[−0.0029, +0.0224]. Within noise, but a price at the series start is not where map 2 trades: most of
its volume comes after map 1, and that later price is not a fair comparison for a pre-series model.

**Volumes.** Map 1 markets on S/A series: median $170,500, quarter under $75,700, quarter over
$338,500. 89 of 757 under $10,000, 145 under $50,000. Map 1 volume is a median 24% of its series
market's volume.

## How many extra comparisons per month

| Comparison | Per month (Feb–Sep mean) |
|---|---|
| S/A series (look-back) | 93 |
| S/A map 1 (new) | 79 (62 with map 1 volume of $50k or more) |
| Underdog rule, 5 points or more: series | 24 |
| Underdog rule, 5 points or more: map 1 | 24 (147 of the 218 are the same matches as series qualifiers) |

Map 1 and its series are strongly linked: the map 1 winner won the series 80.8% of the time, and
the correlation between the two (won minus price) values is 0.57. Taken together per match, series
plus map 1 tighten the underdog estimate as much as about 1.38 times as many series would (standard
error 0.026 against 0.030 on the same 757 matches). So map 1 speeds the underdog question up by about
a third, not by half.

## Results: lower tiers

**The model makes no point-in-time calls below A-tier.** All 1,141 entries in the ledger are S or A
(808 S, 333 A); the bundle's fixtures are tracked S/A events only; `matches_lower.json` reaches the
rated plane only through the stale-team Elo rule (ADR-001 amendment 2), which still makes picks only
for S/A matches. The matchup simulator (amendment 1) covers B-tier regulars but is today's odds,
labelled "Simulation, not a prediction", never recorded per match and read by nothing. Rebuilding
past "calls" from it would be inventing them, so none were made and no lower-tier comparison was run.

**What Polymarket lists that we do not compare** (10,955 events with a series market):

| Class | Events | Per month | Median series volume | Share ≥ $50k | Median map 1 volume |
|---|---|---|---|---|---|
| S/A, compared in the look-back | 872 | 93.0 | $658,444 | 89% | $170,311 |
| S/A in `matches.json`, no ledger call | 11 | 0.1 | $447,761 | 91% | $133,651 |
| `matches_lower.json`: B-tier main events | 2,765 | 287.6 | $20,395 | 27% | $3,641 |
| `matches_lower.json`: B-tier qualifiers | 438 | 49.2 | $47,160 | 49% | $7,240 |
| `matches_lower.json`: qualifiers for A-tier events | 105 | 9.8 | $114,943 | 72% | $10,469 |
| Both teams known to us, series in neither file | 3,303 | 351.1 | $9,978 | 17% | $1,426 |
| A team unknown to our data | 3,461 | 346.8 | $3,065 | 7% | $774 |

Per month by series volume (February to September):

| Class | Under $10k | $10k–50k | $50k–200k | Over $200k |
|---|---|---|---|---|
| S/A compared | 9.6 | 2.0 | 5.6 | 75.8 |
| In `matches_lower.json` | 113.2 | 124.1 | 88.6 | 20.6 |
| Not in our data | 418.5 | 193.2 | 75.9 | 10.2 |

Their map 1 markets are thin: of about 330 a month in `matches_lower.json`, 1 a month traded over
$200,000 and 17 between $50,000 and $200,000.

**Who runs them.** In `matches_lower.json`, by count: NODWIN Clutch Series, DraculaN, Roman
Imperium Cup, ESL Challenger League, CCT Europe Series, ROG Journey, BC Game Masters; by volume:
NODWIN ($16.3M), DraculaN ($11.9M), Stake Pulse Beat ($11.1M over II and III), Super DraculaN, CCT.
Qualifiers with the most volume: PGL Masters Bucharest and StarLadder StarSeries European
qualifiers, Esports World Cup qualifiers, IEM Beijing / Atlanta global qualifiers. Not in our data:
CCT Europe, ESEA Advanced, NODWIN, BetBoom Storm, Parken, CIS LAN, United21 by count, and the BLAST
Bounty qualifier by volume. Of the 3,303 "series in neither file" with both teams known, only 88
have the same pair within a week in our files, so these are coverage gaps, not matching misses.

**What it would take to make lower-tier calls (owner decision).** Three ways, each with a cost:

1. **Bring B-tier into the rated plane.** This is ADR-001's rejected alternative: it changes every
   S/A rating and pick to gain thin, noisy markets. Not recommended.
2. **A separate lower-tier call track, kept off the site.** A new, labelled kind of ledger entry for
   B-tier matches with a Polymarket market, made by the engine on the all-tier history the simulator
   already uses (`lower_w = 0.25`), recorded point-in-time before the start, scored only against
   itself and never pooled with S/A results. Cost: it makes the simulator's history a prediction
   source, which amendment 1 forbids ("nothing reads its output"), so it needs an ADR-001 amendment,
   changes to `checks/context_wall.py`, the V1 test and the ledger contract, and its own calibration
   (the calibration map is fitted on S/A). It would take months of live recording before a first
   reading, and only about 110 such series a month trade over $50,000.
3. **Do nothing below A-tier, and close the coverage gap above it.** The BLAST Bounty online
   qualifier is top teams on a high-volume event; adding it to the rated data would be a data-scope
   change inside today's rules, not a wall change.

The model's data is weakest exactly there (new teams, thin map pools, no S/A history), so even with
more comparisons, a gap there would be harder to read.

## What this means for the pre-registered underdog test

- **The registered test stays as written: series only.** Adding map 1 to it now would change a rule
  after seeing the data that suggested it. That would not be valid.
- **Map 1 can be a second test, registered before it sees new data.** For example: on matches after
  2026-10-26, for the market's map 1 underdog where the model's map 1 chance (`flat_map_prob` of the
  published probability) is 5 points or more above the map 1 closing price, the mean of (won minus
  price) is above zero, one-sided 95%. It must be reported beside the series test, never pooled into
  it as independent evidence, and with a note that two tests are being run. The joint gain is about
  1.4 times the evidence, not 2 times.
- **Lower tiers cannot speed it up today**: there are no calls to test. A lower-tier track (option 2
  above) would be a different population, so it would need its own pre-registered test, not
  more data for this one.
- **Today's map 1 numbers are in-sample** (the same months as the series finding). They cannot count
  toward any forward test.

## Caveats

- **Prices are not best ask**, and no fees are applied (as in the look-back).
- **The map 1 chance is the model's flat per-map rule**, not a per-map prediction the site recorded.
  The veto-aware replay uses today's model on the stored inputs; it was worse, not better.
- **Most calls are reconstructed** (ADR-L3), so if anything this flatters the model.
- **Volume is lifetime volume**, in-play trading included. For map 2 most of it is in-play.
- **Scheduled start.** A late start lets a market trade a little longer than the price used here.
- **Lower-tier classing is by team names and dates.** Some unknown names are teams we do track under
  another spelling, so the "not in our data" rows are an upper bound on what is missing.

## Next steps (owner's decisions)

1. **Register a map 1 underdog test now, if wanted** (wording above), and have the live mapper record
   the map 1 market's price at the start alongside the series price. It costs one more token per
   mapped match.
2. **Leave lower tiers alone** unless the lower-tier call track (option 2) is wanted as a project of
   its own. It needs an ADR-001 amendment first.
3. **Decide whether the BLAST Bounty online qualifier belongs in the rated data**: top teams, high
   volume, inside today's two-plane rules.
4. **Do not use in-play map prices (map 2 and later) against the pre-series model.** An in-play
   comparison needs an in-play model; that is the separate after-map-1 study.

Data and scripts: one-off, in the session's scratch folder (`maps/`). Re-running needs the
look-back's files, one read-only ledger read, and about 1,500 Polymarket price requests.
