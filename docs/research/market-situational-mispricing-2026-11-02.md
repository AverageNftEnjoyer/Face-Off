# Where does Polymarket's CS2 price miss, situationally? (2026-11-02)

**Status: done; two forward tests pre-registered 2026-11-02 (rules S1 and S2), fixed by SHA-256. Result: the
market's closing price is close to the outcomes almost everywhere we looked. Stage, finals, third-place matches,
best-of and teams show nothing that holds up. One pattern holds in both halves of the data: favourites priced
80 to 90% win about 3.4 points more often than their price. A second one (favourites in thin tournaments) is
smaller and needs a check the data cannot do.**
Research only, on past traded prices (not best ask), market-only: no model probability, no ledger, no Neon. It
follows the method of [lookback-model-vs-polymarket-2026-10-26.md](lookback-model-vs-polymarket-2026-10-26.md)
and the house rules of [after-map-1-2026-10-26.md](after-map-1-2026-10-26.md).

## Plain-English summary for Jack

- **What was tested.** Every settled Polymarket CS2 series market that exists: 10,956 of them, all tiers, from
  2025-10-15 (when series 10310 started) to 2026-11-01. For each one, how often the favourite won was compared
  with its price just before the scheduled start. The data was split by date before anything was read: up to
  June 2026 to find patterns, July to October 2026 to check them.
- **Overall the price is right.** The favourite was priced at 66.6% on average and won 66.6% of the time (up to
  June), and 1.5 points more than its price from July (interval +0.1 to +2.9, only just above zero). The price is far better than a
  flat "the favourite wins 67%" rule in every slice.
- **Stage and pressure: nothing.** Group stage, playoffs, qualifiers and finals all land within a couple of
  points of their price, with intervals that include zero. Titles never say "final", "third place", "decider"
  or "Swiss", so those were worked out from Polymarket's own match order (method below).
- **Your third-place idea.** Only 40 third-place matches could be found (10 at S/A organisers), 34 of them with
  $1,000 or more traded. Up to June the
  favourite won 69% against a 65% price; from July it won 44% against 63%. The second half points your way, but
  18 matches cannot tell: the interval runs from −42 to +5 points. At about 3 a month, a fair test of a 10-point
  effect needs around 4 years. It is not supported and not ruled out.
- **Teams: no team beats or misses its price reliably.** 135 teams had 30 or more markets. 11 had an interval
  that excluded zero, where chance alone gives about 7. None survives a multiple-comparison correction, and a
  team's gap up to June does not predict its gap after (correlation −0.16). magic looked best up to June
  (+23.5 points over 40 markets) and then fell to −3.3 points over 30.
- **What does hold: strong favourites are priced a little too low.** A favourite priced 0.80 to 0.90 won 87.7%
  of the time against an 84.2% price up to June (+3.4 points, interval +0.9 to +5.9), and 87.6% against 84.2%
  from July (+3.4, interval +0.7 to +6.0). That is the classic favourite-longshot pattern: the underdog at 10 to
  20% is over-priced. The market's calibration slope is about 1.17 in both halves (1 would be perfect): prices
  are a little too cautious. The fee (0.05 × p × (1 − p), about 0.7 points here) leaves about 2.7 points.
  It does not show at S/A organisers alone (too few, and the second half goes the other way).
- **A trap in the volume slices.** The obvious reading of the volume table is "thin markets under-price the
  favourite, big markets over-price it". But a market's trading volume is counted after the match, in-play
  included, and when the favourite lost, the market traded 1.2 to 1.8 times as much. Upsets make volume, so
  slicing by a market's own volume manufactures that pattern. Using a measure known before the match (the
  volume of the tournament's earlier matches) the big-market effect disappears; the thin-tournament one
  shrinks to about +3 to +4 points and holds in both halves.
- **What it means.** The market is hard to beat situationally too. The two surviving patterns are 3 to 4 points
  before costs, measured on traded prices, not the price one could actually buy at. In thin tournaments the
  real buying price can sit several points above the traded price, which could be the whole gap. Both are now
  written down as forward tests (S1, S2) on matches from 2026-11-02 on, and are gap findings about the market,
  not advice.
- **Blocked.** Team region (Liquipedia is not reachable here), and the Swiss-record test (a team at 1-2 or 0-2
  facing elimination), which needs bracket records from Liquipedia or Neon. The exact test is designed below.

## Method

The slices were chosen in the brief before any data was read. The rules below were written to a scratch file
(`RULES.txt`, SHA-256 `3536d3d8977e0f40a1c1d24f9b31505dae9cb44bd879d89b577936eded685e91`, with one amendment
made after seeing titles and before any outcome) before any slice's outcome was computed. Choices made after
outcomes were seen are labelled **post-hoc**.

1. **Markets.** Gamma `/events`, CS2 series 10310, `closed=true`, listed in weekly windows of `startDate` from
   2025-09-15 to 2026-11-03, 100 events a page (as `edge/market_history.py` lists them): 12,380 events in 152
   requests. The series has no history before 2025-09-24, so the brief's 2025-01-01 start was not possible.
   Each event needs exactly one series market (`sportsMarketType` "moneyline"; 10 events did not) settled
   exactly 1/0 (973 settled 50-50 and 1 at 0.925/0.075; all dropped).
2. **Closing price.** CLOB `/prices-history` for the first outcome's token, from 6 h before Polymarket's
   scheduled start (`startTime`, else a market's game start) to 1 h after, at 5-minute fidelity: 11,396
   requests, none failed, none retried. Close = the last point at or before the start. 440 markets had no point
   in the window and were dropped. Median age of the close 4.8 minutes, 3 older than 60 minutes. **10,956 markets**
   remain, 6,347 up to 2026-06-30 (discovery) and 4,609 from 2026-07-01 (holdout).
3. **Population.** Pre-specified: lifetime series volume of $1,000 or more (8,786 markets); markets under $1,000
   shown as a reference row. Close exactly 0.50 has no favourite and is left out of the favourite rows (454
   markets; 183 in the primary population). See "The volume trap" for why the volume filter itself turned out
   to be biased; the surviving findings are restated without it.
4. **Metric.** Everything is from the favourite's side (close above 0.50). **Gap** = mean of (favourite won −
   its close), in points; positive = the favourite was priced too low. 95% bootstrap intervals, 5,000 resamples,
   seed 11, percentile. **After fee** = |gap| − mean fee, the fee being 0.05 × p × (1 − p) per share (the brief's
   rate; Gamma lists 0.05, 0.03 or no fee schedule on these markets, so this is the higher case). **Log loss**
   (clipped to [0.01, 0.99]) of the price against a constant: "the favourite wins 66.58%", the favourite win rate
   of the discovery primary population. **Calibration slope** b from logit P(favourite wins) = a + b · logit(close):
   1 is perfect, above 1 means the price is too cautious (favourites too cheap, longshots too dear).
5. **Candidate rule** (binding, from the brief): discovery interval excludes zero **and** the holdout gap has
   the same sign. About 50 slices and two metrics were tested, so a few "passes" are expected from chance alone
   (roughly 5 discovery hits, half of which then match the holdout sign).
6. **Not betting advice.** Every number is a gap between traded prices and outcomes.

### Stage classes: which title patterns map to which class

The stage text is everything after "(BOn) - " in the title (case-insensitive regexes). Counts are of the 10,956
markets; the tables give the primary-population n per half.

| Class | Rule | Markets |
|---|---|---|
| unknown | no stage text (every event from 2025-10-15 to 2026-01-16: titles had no tournament then) | 1,052 |
| qualifier | `qualif` (checked first); split into qualifier playoffs (`playoff`) 591, group (`group|play-in|stage`) 637, other 41 | 1,269 |
| playoffs | `playoff` (includes "Regular Playoffs") | 3,706 |
| group | `group|regular season|play-?ins?|stage \d|main stage|contenders stage|swiss|online stage` | 4,924 |
| other | none of the above (all five are the typo "United21 Gorup A") | 5 |
| named "Last Chance" | `last chance|lcq` (all 28 are the FiReSPORTS Last Chance event, a tournament name, not a match type) | 28 |
| named Swiss | `swiss` | **0** |
| named final / third / bronze / decider / elimination | in the stage words | **0** |

Gamma metadata (`eventMetadata` is null; tags are only Esports, Games, counter strike 2, Sports, blast;
`groupItemTitle` is "Match Winner") names no stage either. So finer classes were **derived** from Polymarket's
own events. A stage key is the full stage text, split into instances at any gap of more than 30 days (so "ESL
Pro League Playoffs" of one season does not run into the next). Within an instance, in time order, using only
the settlements of *earlier* events:

| Derived class | Rule | Markets |
|---|---|---|
| final | in a playoffs instance with 3+ events, the last one, if it starts after the one before it and both teams won their previous event in the instance | 232 (17 at S/A organisers) |
| third place | in a playoffs instance with a final: a non-final event within 36 h before the final, both teams lost their previous event, neither plays again in the instance | 40 (10 at S/A organisers) |
| both off a loss | any other event whose two teams both lost their previous event in the instance: lower bracket in playoffs, low-record pools or deciders in groups | playoffs 261, group 964, qualifier 118 |
| both off a win | both won their previous event (contrast) | playoffs 973, group 960, qualifier 246 |
| Swiss-shaped stage | a group instance with exactly 33 events and 16 teams (the shape of a 16-team Swiss stage; structure only) | 330 in 10 stages (IEM Cologne Major Stages 2 and 3, ESL Pro League Stages 1 and 2 and its group stage, PGL Astana, Cluj-Napoca and Masters Bucharest group stages, CCT Europe Series #7 and #15) |

The S/A third-place matches found: Spirit–MOUZ (IEM Krakow), TheMongolz–MOUZ (PGL Cluj-Napoca), FUT–Astralis
and Aurora–Spirit (ESL Pro League), 3DMAX–TheMongolz (PGL Bucharest), Falcons–FURIA (IEM Rio), MOUZ–magic (PGL
Astana), Legacy–BetBoom (IEM Atlanta), FURIA–Legacy (Esports World Cup), Vitality–MOUZ (PGL Masters Bucharest).
Each is two semi-final losers on finals day; whether each was a real third-place match (not a show match or a
slot decider) needs Liquipedia to confirm.

**Tier proxy:** S/A organiser if the stage text matches `\b(IEM|Intel Extreme Masters|BLAST|PGL|ESL Pro
League|Major|StarSeries|StarLadder|Esports World Cup|EWC)\b` and is not a qualifier (657 markets); other 9,247;
unknown (no stage text) 1,052. **Tournament** = the stage text with its trailing stage words removed, split
into instances like the stage keys; **tournament volume** = the sum of its series markets' volume.
**Competition region** (the region named in the tournament, not the teams'): South America 3,555, Europe
1,491, Asia-Pacific 352, North America 204, CIS 115, unnamed 5,239.

## Results

Gaps and intervals in points (0.01 = 1 point). "Disc." = up to 2026-06-30, "Hold." = from 2026-07-01. Log loss:
price / the constant. "passes" = meets the candidate rule; what became of each is in "Candidates".

**All**

| Slice | Disc. n | Disc. gap [95% CI] | Disc. log loss (price / const.) | Hold. n | Hold. gap [95% CI] | Hold. log loss | After fee, disc. / hold. | Rule |
|---|---|---|---|---|---|---|---|---|
| Primary (volume ≥ $1k) | 4674 | 0.0 [−1.3, +1.2] | 0.595 / 0.637 | 4112 | +1.5 [+0.1, +2.9] | 0.587 / 0.625 | −1.0 / +0.5 |  |
| Thin markets (volume < $1k), for reference | 1353 | +1.0 [−1.5, +3.4] | 0.593 / 0.635 | 363 | +11.2 [+7.2, +15.0] | 0.506 / 0.561 | −0.1 / +10.1 |  |
| All markets, no volume filter (post-hoc) | 6027 | +0.2 [−0.9, +1.4] | 0.595 / 0.637 | 4475 | +2.3 [+1.0, +3.6] | 0.581 / 0.620 | −0.8 / +1.2 |  |

**Stage (title)**

| Slice | Disc. n | Disc. gap [95% CI] | Disc. log loss (price / const.) | Hold. n | Hold. gap [95% CI] | Hold. log loss | After fee, disc. / hold. | Rule |
|---|---|---|---|---|---|---|---|---|
| group | 1915 | +1.9 [−0.1, +3.8] | 0.576 / 0.621 | 1835 | +1.1 [−0.9, +3.2] | 0.586 / 0.626 | +0.9 / +0.1 |  |
| playoffs | 1530 | −0.5 [−2.8, +1.8] | 0.606 / 0.642 | 1549 | +1.5 [−0.8, +3.7] | 0.590 / 0.628 | −0.6 / +0.4 |  |
| qualifier | 390 | −2.5 [−7.2, +2.0] | 0.603 / 0.661 | 725 | +2.5 [−0.8, +5.6] | 0.584 / 0.616 | +1.5 / +1.4 |  |
| qualifier, group | 165 | +3.4 [−3.5, +10.2] | 0.582 / 0.624 | 392 | +3.3 [−1.2, +7.6] | 0.578 / 0.611 | +2.3 / +2.2 |  |
| qualifier, playoffs | 208 | −6.2 [−12.3, +0.2] | 0.632 / 0.688 | 309 | +3.0 [−2.0, +7.8] | 0.575 / 0.614 | +5.1 / +1.9 |  |
| unknown (no stage text) | 839 | −2.4 [−5.4, +0.7] | 0.615 / 0.654 | 0 | — | — | +1.3 / — |  |

**Pressure (derived from Polymarket's own match order)**

| Slice | Disc. n | Disc. gap [95% CI] | Disc. log loss (price / const.) | Hold. n | Hold. gap [95% CI] | Hold. log loss | After fee, disc. / hold. | Rule |
|---|---|---|---|---|---|---|---|---|
| final | 100 | −0.1 [−9.4, +9.2] | 0.641 / 0.641 | 95 | +3.6 [−5.4, +12.3] | 0.576 / 0.617 | −1.0 / +2.5 |  |
| third place | 16 | +3.9 [−20.3, +25.7] | 0.621 / 0.622 | 18 | −18.2 [−41.7, +5.1] | 0.813 / 0.790 | +2.8 / +17.1 |  |
| third place, S/A organiser | 6 | +37.5 (6 of 6 won) | 0.477 / 0.407 | 3 | −62.2 (0 of 3 won) | 0.982 / 1.096 | — |  |
| both off a loss, playoffs | 95 | −4.5 [−14.1, +5.0] | 0.634 / 0.675 | 119 | +4.2 [−3.6, +11.5] | 0.546 / 0.604 | +3.4 / +3.1 |  |
| both off a loss, group | 366 | +5.6 [+1.0, +10.0] | 0.560 / 0.599 | 366 | +3.9 [−0.7, +8.5] | 0.580 / 0.612 | +4.5 / +2.9 | passes |
| both off a loss, qualifier | 41 | +9.9 [−2.1, +20.8] | 0.483 / 0.558 | 64 | +6.4 [−4.5, +16.4] | 0.573 / 0.590 | +8.9 / +5.3 |  |
| both off a win, playoffs | 395 | −1.3 [−6.1, +3.3] | 0.627 / 0.667 | 448 | +3.0 [−1.4, +7.1] | 0.614 / 0.630 | +0.2 / +1.9 |  |
| both off a win, group | 386 | +2.5 [−2.2, +6.9] | 0.604 / 0.626 | 361 | +5.0 [+0.4, +9.5] | 0.588 / 0.609 | +1.4 / +4.0 |  |
| Swiss-shaped stage | 192 | +2.4 [−3.8, +8.5] | 0.579 / 0.626 | 98 | +0.6 [−8.9, +9.5] | 0.615 / 0.632 | +1.4 / −0.5 |  |
| named "Last Chance" event | 0 | — | — | 27 | −4.1 [−20.0, +10.7] | 0.475 / 0.585 | — / +3.3 |  |

Finals are priced right. Third place: too few to read (see the summary). Groups where both teams come off a
loss pass the rule, but see "Candidates": it rests on the volume filter.

**Best-of**

| Slice | Disc. n | Disc. gap [95% CI] | Disc. log loss (price / const.) | Hold. n | Hold. gap [95% CI] | Hold. log loss | After fee, disc. / hold. | Rule |
|---|---|---|---|---|---|---|---|---|
| BO1 | 450 | +0.9 [−3.2, +4.8] | 0.553 / 0.614 | 513 | +0.1 [−3.8, +4.1] | 0.602 / 0.637 | −0.1 / −1.0 |  |
| BO3 | 4175 | −0.1 [−1.5, +1.2] | 0.600 / 0.640 | 3565 | +1.7 [+0.3, +3.2] | 0.585 / 0.623 | −0.9 / +0.7 |  |
| BO5 | 49 | +0.9 [−11.6, +13.0] | 0.592 / 0.632 | 34 | −3.4 [−18.5, +11.5] | 0.614 / 0.670 | −0.2 / +2.3 |  |

**Favourite's price (favourite-longshot bias)**

| Favourite's close | Disc. n | Disc. gap [95% CI] | Disc. log loss (price / const.) | Hold. n | Hold. gap [95% CI] | Hold. log loss | After fee, disc. / hold. | Rule |
|---|---|---|---|---|---|---|---|---|
| 0.50–0.55 | 791 | −0.2 [−3.6, +3.4] | 0.692 / 0.736 | 624 | +2.6 [−1.3, +6.5] | 0.690 / 0.717 | −1.1 / +1.4 |  |
| 0.55–0.60 | 823 | −3.0 [−6.4, +0.4] | 0.691 / 0.722 | 703 | −2.2 [−5.9, +1.5] | 0.689 / 0.716 | +1.8 / +0.9 |  |
| 0.60–0.65 | 758 | −0.3 [−3.9, +3.1] | 0.664 / 0.669 | 727 | +1.8 [−1.6, +5.3] | 0.652 / 0.654 | −0.9 / +0.6 |  |
| 0.65–0.70 | 635 | +1.3 [−2.2, +4.7] | 0.623 / 0.624 | 608 | +1.6 [−2.1, +5.3] | 0.620 / 0.621 | +0.2 / +0.5 |  |
| 0.70–0.80 | 953 | −0.8 [−3.6, +2.0] | 0.574 / 0.590 | 786 | +2.9 [+0.0, +5.8] | 0.532 / 0.564 | −0.2 / +2.0 |  |
| 0.80–0.90 | 513 | +4.8 [+1.9, +7.4] | 0.356 / 0.482 | 503 | +2.4 [−0.5, +5.3] | 0.392 / 0.499 | +4.1 / +1.8 | passes |
| 0.90–1.00 | 201 | +1.0 [−2.1, +3.7] | 0.185 / 0.441 | 161 | +1.3 [−2.4, +4.5] | 0.211 / 0.445 | +0.8 / +1.0 |  |
| *0.80–0.90, no volume filter (post-hoc; rule S1)* | 657 | **+3.4 [+0.9, +5.9]** | 0.378 / 0.492 | 549 | **+3.4 [+0.7, +6.0]** | 0.376 / 0.492 | +2.8 / +2.7 | passes |

| Favourite's close | BO1 disc. n | BO1 disc. gap | BO1 hold. n | BO1 hold. gap | BO3 disc. n | BO3 disc. gap | BO3 hold. n | BO3 hold. gap |
|---|---|---|---|---|---|---|---|---|
| 0.50–0.60 | 124 | +1.0 [−7.9, +9.5] | 167 | +0.3 [−7.3, +7.8] | 1475 | −1.8 [−4.4, +0.7] | 1149 | +0.1 [−2.8, +3.0] |
| 0.60–0.70 | 117 | −4.1 [−12.8, +5.0] | 164 | −3.1 [−10.5, +4.5] | 1259 | +0.8 [−1.9, +3.4] | 1158 | +2.5 [−0.1, +5.2] |
| 0.70–0.80 | 112 | +0.1 [−8.1, +7.8] | 108 | +3.0 [−4.8, +10.5] | 831 | −1.0 [−3.8, +1.9] | 671 | +2.8 [−0.3, +5.9] |
| 0.80–1.00 | 97 | **+7.5 [+2.8, +11.5]** | 74 | +2.4 [−5.1, +9.0] | 610 | **+3.1 [+0.7, +5.4]** | 587 | +2.1 [−0.6, +4.7] |

Both 0.80+ rows pass the rule; they are the same pattern as the 0.80–0.90 row, inside one format each.

**Volume** (see "The volume trap" before reading this table)

| Slice | Disc. n | Disc. gap [95% CI] | Disc. log loss (price / const.) | Hold. n | Hold. gap [95% CI] | Hold. log loss | After fee, disc. / hold. | Rule |
|---|---|---|---|---|---|---|---|---|
| Market volume $1k–10k | 1675 | +4.0 [+2.0, +6.1] | 0.541 / 0.601 | 1215 | +5.9 [+3.5, +8.2] | 0.522 / 0.581 | +3.0 / +4.9 | passes |
| Market volume $10k–100k | 2114 | −1.2 [−3.2, +0.9] | 0.618 / 0.649 | 1953 | +0.8 [−1.2, +2.9] | 0.596 / 0.628 | +0.1 / −0.2 |  |
| Market volume $100k–1M | 696 | −5.8 [−9.3, −2.2] | 0.638 / 0.683 | 798 | −1.6 [−4.9, +1.7] | 0.642 / 0.668 | +4.7 / +0.5 | passes |
| Market volume $1M or more | 189 | −1.5 [−8.3, +5.2] | 0.653 / 0.655 | 146 | −9.3 [−17.3, −1.1] | 0.714 / 0.704 | +0.4 / +8.2 |  |
| Tournament volume under $100k | 323 | +4.7 [−0.0, +9.5] | 0.560 / 0.605 | 148 | +7.3 [+1.1, +13.2] | 0.455 / 0.551 | +3.7 / +6.3 |  |
| Tournament volume $100k–1M | 1433 | +1.8 [−0.6, +4.1] | 0.571 / 0.617 | 1379 | +2.3 [−0.1, +4.5] | 0.563 / 0.606 | +0.8 / +1.3 |  |
| Tournament volume $1M–10M | 1365 | −2.9 [−5.4, −0.5] | 0.622 / 0.662 | 2022 | +1.2 [−0.8, +3.2] | 0.602 / 0.636 | +1.8 / +0.2 |  |
| Tournament volume $10M or more | 714 | +2.5 [−0.9, +5.8] | 0.585 / 0.623 | 563 | −1.0 [−4.9, +2.8] | 0.629 / 0.650 | +1.4 / −0.0 |  |

**Tier proxy and competition region**

| Slice | Disc. n | Disc. gap [95% CI] | Disc. log loss (price / const.) | Hold. n | Hold. gap [95% CI] | Hold. log loss | After fee, disc. / hold. | Rule |
|---|---|---|---|---|---|---|---|---|
| S/A organiser | 393 | +1.8 [−2.7, +6.3] | 0.583 / 0.619 | 195 | +1.1 [−5.3, +7.3] | 0.601 / 0.612 | +0.8 / +0.1 |  |
| S/A organiser, group | 321 | +1.3 [−3.6, +6.2] | 0.576 / 0.624 | 137 | +1.4 [−6.4, +8.9] | 0.599 / 0.608 | +0.3 / +0.4 |  |
| S/A organiser, playoffs | 72 | +4.1 [−6.7, +14.6] | 0.614 / 0.598 | 58 | +0.4 [−11.6, +12.2] | 0.604 / 0.621 | +3.0 / −0.6 |  |
| Other organisers | 3442 | +0.3 [−1.2, +1.9] | 0.592 / 0.635 | 3917 | +1.5 [+0.1, +2.9] | 0.587 / 0.625 | −0.7 / +0.5 |  |
| Unknown (no stage text) | 839 | −2.4 [−5.4, +0.7] | 0.615 / 0.654 | 0 | — | — | +1.3 / — |  |
| Europe | 314 | +0.2 [−5.0, +5.3] | 0.628 / 0.650 | 625 | +0.3 [−3.3, +3.8] | 0.629 / 0.649 | −0.9 / −0.8 |  |
| South America | 1653 | +0.6 [−1.6, +2.8] | 0.604 / 0.642 | 1492 | +2.3 [−0.0, +4.6] | 0.592 / 0.626 | −0.5 / +1.2 |  |
| North America | 67 | −1.4 [−11.5, +8.6] | 0.524 / 0.613 | 102 | +8.9 [+1.4, +16.0] | 0.454 / 0.549 | +0.5 / +7.9 |  |
| Asia-Pacific | 123 | −1.6 [−9.7, +6.1] | 0.578 / 0.625 | 145 | +3.1 [−3.8, +9.7] | 0.534 / 0.578 | +0.6 / +2.2 |  |
| CIS | 28 | −6.6 [−23.1, +9.4] | 0.576 / 0.678 | 63 | +3.1 [−7.8, +13.2] | 0.506 / 0.571 | +5.6 / +2.2 |  |
| No region named | 2489 | −0.3 [−2.1, +1.5] | 0.588 / 0.633 | 1685 | +0.6 [−1.5, +2.6] | 0.583 / 0.626 | −0.7 / −0.5 |  |

S/A organisers are priced as well as the rest. In the 0.80–0.90 band, S/A organisers alone gave +10.2 [+3.5,
+15.3] (n 59) up to June and −7.0 [−23.2, +6.7] (n 31) after: S1 is not an S/A pattern.

**Calibration slope** (1 = perfect; above 1 = the price is too cautious)

| Slice | Disc. slope [95% CI] | Hold. slope [95% CI] | Rule |
|---|---|---|---|
| Primary (volume ≥ $1k) | 1.17 [1.05, 1.31] | 1.13 [0.99, 1.28] | passes |
| All markets, no volume filter (post-hoc) | 1.17 [1.05, 1.29] | 1.17 [1.04, 1.32] | passes |
| Group | 1.20 [1.00, 1.42] | 1.15 [0.94, 1.38] |  |
| Playoffs | 1.09 [0.87, 1.33] | 1.19 [0.97, 1.44] |  |
| Qualifier | 1.53 [1.07, 2.10] | 0.98 [0.69, 1.34] |  |
| BO1 | 1.38 [1.03, 1.82] | 1.07 [0.70, 1.51] | passes |
| BO3 | 1.14 [1.01, 1.29] | 1.14 [0.99, 1.30] | passes |
| Market volume $1k–10k | 1.48 [1.24, 1.74] | 1.52 [1.24, 1.83] | passes (volume trap) |
| Market volume $10k–100k | 0.99 [0.81, 1.17] | 1.01 [0.83, 1.21] |  |
| Market volume $100k–1M | 1.16 [0.84, 1.54] | 0.98 [0.63, 1.40] |  |
| Market volume $1M or more | 0.51 [−0.13, 1.32] | 0.31 [−0.36, 1.10] |  |
| S/A organiser | 1.07 [0.63, 1.63] | 0.63 [0.03, 1.37] |  |
| Other organisers | 1.20 [1.05, 1.36] | 1.16 [1.02, 1.32] | passes |
| South America | 1.25 [1.01, 1.50] | 1.19 [0.95, 1.45] | passes |
| Europe | 0.94 [0.47, 1.52] | 0.92 [0.57, 1.33] |  |

The slope passes are one fact seen through overlapping slices: across the whole market, prices are slightly too
cautious, most visibly at 0.80–0.90. S/A organisers and Europe show no such slope (wide intervals).

### Teams

135 teams (keyed by `market_map.norm` of Polymarket's name) had 30 or more primary markets up to June. Each
market gives each team (won − its own price).

- 11 intervals exclude zero; 6.75 are expected by chance. **Benjamini-Hochberg (q = 0.10): 0 teams. Bonferroni
  (0.05 / 135): 0 teams.**
- Empirical-Bayes shrinkage: the spread of true team effects is estimated at 2.6 points (τ), against a typical
  standard error of 6.8 points per team, so each team's estimate is shrunk to about 13% of its raw value. The
  biggest shrunk value is +4.3 points (magic).
- Persistence: across the 104 teams with 10+ holdout markets, discovery mean against holdout mean has
  correlation **−0.16 [−0.34, +0.04]**. Teams that beat their price up to June did not keep doing it.
- Of the 11, 4 kept the same sign on the holdout; chance gives about 5.

| Team (Polymarket name) | Disc. n | Won minus price [95% CI] | p | Shrunk | Hold. n | Hold. mean |
|---|---|---|---|---|---|---|
| magic | 40 | +23.5 [+9.8, +36.4] | 0.0012 | +4.3 | 30 | −3.3 |
| Crashers | 38 | −17.6 [−29.4, −5.3] | 0.0060 | −1.3 | 0 | — |
| 9z | 68 | +14.0 [+3.8, +23.6] | 0.0068 | +4.1 | 27 | −7.3 |
| WHITEBIRD | 33 | +21.2 [+4.8, +35.9] | 0.0096 | +3.4 | 0 | — |
| Walczaki | 43 | +15.9 [+3.3, +27.6] | 0.0148 | +3.6 | 15 | −14.5 |
| los kogutos | 49 | +15.8 [+2.9, +28.5] | 0.0180 | +3.4 | 2 | +59.7 |
| TDK | 58 | +13.4 [+2.3, +23.4] | 0.0180 | +3.8 | 3 | −37.8 |
| JiJieHao | 37 | +18.0 [+2.3, +33.2] | 0.0232 | +3.1 | 32 | +4.7 |
| Procyon Gaming | 35 | −13.8 [−27.0, −1.0] | 0.0364 | −0.5 | 40 | +8.7 |
| Team Nemesis | 52 | +12.3 [+0.3, +23.8] | 0.0460 | +3.2 | 49 | +0.6 |
| BetBoom Team | 66 | +10.9 [+0.1, +20.8] | 0.0468 | +3.3 | 23 | +8.1 |

The mean over teams is +1.5 points, not 0, because a team that keeps winning plays more matches and so reaches
30 markets more easily (selection by outcome). Shrinkage pulls toward that mean. **No team is a candidate.**

### The volume trap (post-hoc)

A market's `volumeNum` is its lifetime volume, in-play included, so it is fixed after the outcome. Within a
tournament instance, compared with the instance's median, markets where the favourite lost traded **1.17 times**
as much (favourite at 0.50–0.65), **1.75 times** (0.65–0.80) and **1.81 times** (0.80+) as markets where it won.
Upsets draw in-play trading. So low-volume markets are rich in favourite wins and high-volume ones in upsets,
whatever the price did. That alone produces the volume table's pattern, and it biases the primary population
(volume ≥ $1k) slightly toward upsets as well.

A measure known before the match: the **median volume of earlier settled events in the same tournament
instance** that started at least 6 h before this one (at least 3 such events; 7,433 markets have one):

| Earlier events' median volume | Disc. n | Disc. gap [95% CI] | Hold. n | Hold. gap [95% CI] | After fee, disc. / hold. |
|---|---|---|---|---|---|
| Under $1k | 891 | −0.1 [−3.1, +2.9] | 237 | −1.8 [−8.0, +4.3] | −0.9 / +0.6 |
| $1k–10k (rule S2) | 1199 | **+3.0 [+0.4, +5.6]** | 890 | **+3.9 [+0.9, +6.9]** | +2.0 / +2.9 |
| $10k–100k | 1462 | −0.8 [−3.1, +1.6] | 1884 | +2.6 [+0.5, +4.6] | −0.3 / +1.6 |
| $100k or more | 423 | +1.1 [−3.4, +5.3] | 447 | −2.5 [−7.0, +1.8] | 0.0 / +1.4 |

The "big markets over-price the favourite" reading is gone. The "thin tournaments under-price it" reading
survives at a smaller size. The $1k–10k band also shows a much better price-vs-constant log loss (0.579 /
0.619 and 0.587 / 0.611), so the favourites there are real favourites, not stale 0.5 prices.

## Candidates

| Passed the rule | What became of it |
|---|---|
| Favourite at 0.80–0.90 | **Registered as rule S1**, without the volume filter (the filter is post-outcome). Same in both halves: +3.4 and +3.4. |
| BO1 and BO3 favourites at 0.80+; calibration slope (all, BO1, BO3, other organisers, South America) | The same pattern as S1, seen through overlapping slices. Slope reported as S1's secondary. Not registered separately. |
| Market volume $1k–10k (gap and slope) | Rejected as stated: post-outcome volume. Restated before-the-match as **rule S2**: +3.0 and +3.9. |
| Market volume $100k–1M (favourite over-priced) | Rejected: post-outcome volume; nothing on the before-the-match measure. |
| Both off a loss, group | Not registered. Without the volume filter: +3.3 [−0.8, +7.2] up to June (fails the rule), +4.9 [+0.9, +9.0] after. With earlier-events volume ≥ $10k: +2.0 and +1.5, both within noise. Worth a look again when S2 is decided, since most of it sits in thin tournaments. |

About 100 slice tests were run, so S1 and S2 are flattered. S1's pass is the stronger one: the same size in both
halves, with both intervals excluding zero. Only the forward results count.

## Pre-registered 2026-11-02: rule S1 (strong favourites)

Written before any market with a scheduled start on or after 2026-11-02T00:00:00Z had been read: **no price,
outcome or listing row for such a market was read when this section was written.** The idea comes from this
study's sample (scheduled starts 2025-10-15 to 2026-11-01), where it was found. It is a hypothesis until the test
below is run. Everything is mechanical; a later session computes it with no judgment calls.

**Population.** Polymarket CS2 events (Gamma series 10310) with a scheduled start T on or after
2026-11-02T00:00:00Z, where T is the event's `startTime`, else the first market's `gameStartTime` or
`eventStartTime`. The event has exactly one market with `sportsMarketType` "moneyline", closed and settled
exactly 1/0 (`outcomePrices` ["1","0"] or ["0","1"]); 50-50 and anything else is out. Any tier, best-of,
stage and volume: no volume filter of any kind.

**Price.** CLOB `/prices-history` for the token of the market's first outcome, `startTs` = T − 6 h, `endTs` =
T + 1 h, fidelity 5. Close p0 = the price of the last point with timestamp at or before T. No point in
[T − 6 h, T]: out. Points are never filled, interpolated or carried forward. The favourite's close is
p = max(p0, 1 − p0); p0 = 0.5 exactly: out.

**Entry to the test.** 0.80 ≤ p < 0.90.

**Outcome.** won = 1 if the favourite (the outcome whose close is p) won the series by the settlement, else 0.

**Metric.** Gap = mean of (won − p), before fees: the headline. After fee = mean of (won − p − 0.05 · p ·
(1 − p)). Also reported: log loss of p against the constant 0.6658 (both clipped to [0.01, 0.99]).

**Claim.** The gap is above zero, with a one-sided 95% bootstrap interval that excludes zero: 5,000 resamples of
the qualifying markets, seed 11, and the 5th percentile of the resampled mean above zero.

**Checks.** At 200, 400 and 600 qualifying markets (about 150 a month from August to October 2026; 600 is about
4 months). The test is decided at 600. Power at a true 3.4-point gap (per-market spread 0.33) is about 80% at
600. A pass at 200 or 400 is not a pass. If 600 is not reached, the test stays open and is not decided early.

**Secondary, reported but not decisive.** (1) The calibration slope b over all settled markets of the same
population with p ≠ 0.5 (any price), from logit P(favourite won) = a + b · logit(p), with a 95% bootstrap
interval (5,000, seed 11); the claim's direction is b > 1. (2) The S1 gap at S/A organisers (stage-text regex
of this study's Method) on its own, however few.

**Multiplicity.** S1 and S2 overlap (a strong favourite in a thin tournament is in both). Report each on its own
interval; never pool them, never pick the better one, and a pass of one is no support for the other. They also
sit beside rules A and B of after-map-1 and the underdog test of the look-back; none of them counts for another.

**Reported as a gap finding about the market, never as advice.** Even if it passes, it says only that the
traded price was below the outcome rate. It must still survive the best ask, fees and depth, recorded live,
before anything is built on it (plan Sub-prompt F).

## Pre-registered 2026-11-02: rule S2 (favourites in thin tournaments)

Written before any market with a scheduled start on or after 2026-11-02T00:00:00Z had been read, as for S1. The
idea comes from this study's sample, and the before-the-match volume measure was chosen after a post-outcome
volume slice suggested it. It is a hypothesis until the test below is run.

**Population, price, outcome.** Exactly as rule S1 (population, close p0, favourite's close p, won), with no
price band: every qualifying market with p ≠ 0.5 counts.

**Tournament instance.** The stage text is the title's text after "(BOn) - " (regex
`\((?:BO|Bo|bo)(\d)\)\s*(?:-\s*(.+))?$`, group 2). The tournament is the stage text with trailing stage words
removed, applied up to 3 times, case-insensitive:
`\s*:?\s*(group stage|group [a-h]|playoffs?|regular season|regular playoffs|play-?ins?( group [a-h])?|stage \d|main stage|contenders stage|online stage group stage|group stage|group)\s*$`.
No stage text: out. Events with the same tournament text are one instance until a gap of more than 30 days
between consecutive scheduled starts starts a new one. Earlier events of the instance may start before
2026-11-02 (they are context, not test markets).

**Entry to the test.** The earlier events are the instance's events with a start at least 6 h before T that
meet the same settlement rules (one series market settled 1/0, a close in [T − 6 h, T], close ≠ 0.5). At least
3 of them, and the median of their series markets' `volumeNum` (as Gamma reports it when the test is run) is
at least $1,000 and under $10,000. The market's own volume is never used.

**Metric.** Gap = mean of (won − p) over the qualifying markets, before fees: the headline. After fee as in S1.
Log loss of p against the constant 0.6658 is reported beside it.

**Claim.** The gap is above zero, with a one-sided 95% bootstrap interval that excludes zero (5,000 resamples,
seed 11, 5th percentile above zero).

**Checks.** At 350, 700 and 1,000 qualifying markets (about 280 a month from August to October 2026; 1,000 is
about 4 months). Decided at 1,000. Power at a true 3.5-point gap (per-market spread 0.45) is about 80% at 1,000.
A pass at 350 or 700 is not a pass; if 1,000 is not reached, the test stays open.

**Secondary, reported but not decisive.** (1) The gap for favourites at 0.70 or more within S2. (2) If recorded
order books exist (they do not today for these tiers: the recorder covers mapped S/A matches only), won minus the
best ask at the last snapshot at or before T, net of the fee, with the count that have one.

**Multiplicity and reporting.** As in S1. A gap in thin tournaments is the one most likely to be eaten by the
spread: the traded price there can sit several points under the best ask. A pass says nothing about what could
be bought.

## Checkability: rules S1 and S2

- SHA-256 of the section "Pre-registered 2026-11-02: rule S1 (strong favourites)" alone, from its `## ` heading
  line up to (not including) the next `## ` heading, LF line endings (3,196 bytes):
  `b6b06c8975841450d63a42aa07be1243f170a551dc6669ce62a9fed820659a3a`.
- The same for "Pre-registered 2026-11-02: rule S2 (favourites in thin tournaments)" (2,825 bytes):
  `c01ab3cacafa1907261a4237f43e11f90cfa28d708ca2187b6331e7c55d22bf5`.
- Taken at 2026-11-02T02:10:01Z. Written 2026-11-02, before any market with a start on or after 2026-11-02T00:00:00Z was read.

## Caveats

- **Traded prices, not best ask.** `/prices-history` is a traded or mid price. The spread, worst in thin
  tournaments, can be larger than every gap here. Fees were taken at 0.05 × p × (1 − p), the higher of the
  rates Gamma lists; some of these markets list 0.03 or none.
- **Lifetime volume is post-outcome** (see the trap). Every volume slice by a market's own volume is biased, and
  the primary population's $1,000 floor slightly over-represents upsets. The registered rules use none of it.
- **Derived stage classes rely on Polymarket listing every match.** A missing match makes a team's "previous
  result" wrong. Finals and third-place matches were not checked against Liquipedia.
- **Halves differ in kind.** All 1,052 markets without stage text (to 2026-01-16) are in discovery, and
  Polymarket listed far more lower-tier events in 2026. The holdout favourite won 1.5 to 2.3 points more than
  its price overall, so a positive holdout sign is a little easier to get than a negative one.
- **Scheduled start.** A late start lets a market trade longer than the price used here.
- **Selection in the team table.** Teams that win play more, so reaching 30 markets depends on results.
- **Not advice.** These are gaps between traded prices and outcomes.

## What needs Neon or Liquipedia next

1. **Team region (blocked).** No team-region data exists here and liquipedia.net is not reachable from this
   sandbox. Regions were not invented or hand-assigned. The competition-region table above is the region named
   in the tournament's title, which is not a team's region. Next: join each Polymarket team name to Neon's team
   table (through `market_map.Teams` and the alias tables) and its Liquipedia region, then rerun the region
   slice with the same rules and halves.
2. **Swiss-record pressure (follow-up; designed here, not run).** Needs each Swiss match's entering records
   from Liquipedia or Neon. Polymarket titles never say "Swiss" and the 10 Swiss-shaped stages above were found
   by shape only.
   - *Population:* settled series markets (S1's settlement and price rules) whose match is in a Swiss stage per
     Liquipedia (16 teams, 3 wins advance, 3 losses eliminate), joined to the market by pair, best-of and start
     within 6 h (rule version 2 of `edge/market_map.py`).
   - *Classes, from both teams' records before the match:* elimination-only (both on 2 losses and fewer than
     2 wins: 0-2, 1-2); advancement-only (both on 2 wins and fewer than 2 losses: 2-0, 2-1); decider (2-2);
     neither (0-0, 1-0, 0-1, 1-1). Swiss pairs equal records, so a 1-2 team never meets a 0-2 team; any
     unequal-record pairing is reported apart.
   - *Metric and claim:* the favourite's gap (won − close) per class, with 95% bootstrap intervals (5,000, seed
     11), and the elimination-only minus neither difference. Two-sided, because "pressure" has no fixed
     direction: the claim is that the elimination-only gap differs from zero. Same halves (to 2026-06-30, from
     2026-07-01), then a forward registration if it passes, as here.
   - *Size:* a 16-team Swiss stage has 5 elimination-only matches, 5 advancement-only and 3 deciders. With
     about 12 such stages a year on Polymarket (10 complete ones found from January to October 2026), that is
     about 60 elimination-only matches a year: enough only
     for an effect of about 12 points or more after two years. Pool with the derived "both off a loss, group" class only as an
     exploratory row.
3. **Third-place check.** Confirm the 40 derived third-place matches on Liquipedia and add any missing. At about
   3 a month a 10-point test needs years; this is cheap to keep counting, not worth building on.
4. **Best ask.** S2 can only mean something if the order book is recorded for lower-tier markets too; today's
   recorder (`edge/market_record.py`) covers mapped S/A matches. Extending it is an owner decision with a
   request cost of one `/books` call per market near the start.

Data and scripts: one-off, in the session's scratch folder (`market-research/`). Requests: 11,552 to
Polymarket (Gamma 156: 152 listing pages and 4 probes; CLOB `/prices-history` 11,396), none failed. Re-running
needs the same: one listing pass and one price request per settled series market.
