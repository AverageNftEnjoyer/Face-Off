# Look-back: the model vs Polymarket's closing price (2026-10-26)

**Status: done. Result: the market is better than the model, and the model adds nothing to it.**
Research only. This is not the Live Edge plan's Sub-prompt F gate, which needs prices recorded live
with best ask, fees and depth. It is the cheapest early answer to F's question, and the answer is no.

## Plain-English summary for Jack

- **What was tested.** Every scored S/A call in the ledger (879 calls, 2026-01-22 to 2026-10-26) was
  compared with Polymarket's last price before the match started. 869 were usable.
- **Who was better.** Polymarket's closing price was better than the model, and the difference is
  significant (log loss 0.6015 against 0.6243). Elo alone was a little worse again (0.6276).
- **The gaps.** When the model and the market disagreed, by any amount from 0 to over 15 points, the
  outcomes landed on average where the market said, not where the model said.
- **Combining the two.** A mix of the model and the market, fitted on January to June, did no better
  than the market alone on June to October.
- **What it means.** On pre-match S/A series, the model has not found information the market lacks.
  The plan's own rule (section 5, Sub-prompt F) says Phase 1 display and Phase 2 do not proceed
  unless the model beats the market. This look-back says it does not, today.
- **Trading volume.** These markets are not thin. The median market traded about $666,000 (a
  quarter traded under $330,000). Under 10% traded less than $50,000. For S/A series, the
  liquidity floor matters little; it would matter for map markets and lower tiers.

## Method

1. **Calls.** Read once from the ledger (Neon, read-only): champion entries with status scored, not
   shadow. 879 calls: 852 reconstructed (the current model over point-in-time inputs, ADR-L3), 18
   live, 9 published. S 658, A 221; BO3 740, BO1 114, BO5 25. Model probability = `prob_a` (the
   published probability, after calibration); Elo = `baseline_prob_a`.
2. **Markets.** Gamma `/events`, CS2 series 10310, closed, start 2026-01-15 to 2026-10-28, in weekly
   windows: 10,957 events, 130 requests.
3. **Matching** (B's rules, `edge/market_map.py`): both teams resolve to the call's pair, same
   best-of, start times within 6 h; the tournament check is applied only when a start time is
   missing (see "Finding for B" below). One candidate only, else unmatched. 872 of 879 matched (5 with
   no market, 2 only on another day: rematches). Check: for all 869 analysed matches, Polymarket's
   settlement named the same winner as the ledger.
4. **Prices.** CLOB `/prices-history` for team A's token, from 6 h before Polymarket's scheduled start
   to 1 h after, 5-minute points: 872 requests. Closing price = the last point at or before the
   scheduled start. Median age of that point: 4.8 minutes; none older than 60 minutes. Window chosen
   because these markets get their volume only in the final hours (Jack, 2026-10-26).
5. **Scoring.** Log loss with probabilities clipped to [0.01, 0.99]. Differences are paired
   (same match), with 95% bootstrap intervals (5,000 resamples). Positive = model worse than market.

## Results

| Slice | n | Market | Model | Model minus market [95% CI] | Elo minus market [95% CI] |
|---|---|---|---|---|---|
| All | 869 | 0.6015 | 0.6243 | **+0.0227 [+0.0064, +0.0390]** | +0.0261 [+0.0107, +0.0419] |
| S-tier | 653 | 0.5925 | 0.6093 | +0.0168 [−0.0010, +0.0348] | +0.0214 [+0.0047, +0.0382] |
| A-tier | 216 | 0.6287 | 0.6696 | +0.0409 [+0.0008, +0.0765] | +0.0401 [−0.0005, +0.0765] |
| BO3 | 732 | 0.6015 | 0.6230 | +0.0215 [+0.0032, +0.0394] | +0.0238 [+0.0066, +0.0405] |
| BO1 | 112 | 0.6093 | 0.6350 | +0.0257 [−0.0189, +0.0702] | +0.0340 [−0.0097, +0.0802] |
| BO5 | 25 | 0.5679 | 0.6135 | +0.0456 [−0.0418, +0.1502] | +0.0559 [−0.0079, +0.1324] |
| Reconstructed calls | 842 | 0.6013 | 0.6251 | +0.0238 [+0.0070, +0.0406] | +0.0268 [+0.0105, +0.0430] |
| Volume under $10k | 75 | 0.6540 | 0.6558 | +0.0017 [−0.0813, +0.0711] | −0.0032 [−0.0826, +0.0638] |
| Volume $50k–200k | 49 | 0.4173 | 0.4970 | +0.0797 [+0.0386, +0.1200] | +0.1095 [+0.0627, +0.1544] |
| Volume $200k–1M | 437 | 0.5710 | 0.5924 | +0.0214 [−0.0008, +0.0430] | +0.0222 [+0.0018, +0.0429] |
| Volume over $1M | 292 | 0.6597 | 0.6825 | +0.0228 [−0.0050, +0.0503] | +0.0288 [+0.0052, +0.0521] |

Live (18) and published (9) calls are too few to read on their own. No slice shows the model ahead
of the market. The model is ahead of Elo-only in most slices, as the ledger already shows.

**Gaps (model minus closing price), measured on the side the model rates higher.** The number is
how often that side won minus the price the market gave it. Zero means the market was right about
those matches on average.

| Gap size | n | Outcome minus market price [95% CI] |
|---|---|---|
| 0 to 3 points | 209 | +0.017 [−0.043, +0.075] |
| 3 to 6 points | 206 | +0.009 [−0.052, +0.071] |
| 6 to 10 points | 191 | −0.013 [−0.081, +0.053] |
| 10 to 15 points | 144 | +0.030 [−0.043, +0.104] |
| Over 15 points | 119 | +0.013 [−0.073, +0.098] |

None differs from zero, and bigger gaps do not do better. A bigger disagreement is not a better signal.

**Price movement in the last 3 hours.** Where the model differed from the price 3 hours before the
start by 3 points or more (629 matches), the price moved toward the model by +0.0021 on average
[−0.0016, +0.0057]: 39% of prices moved toward it, 33% away. Not significant.

**Combining.** `logit p = logit(market) + w (logit(model) − logit(market))`. Fitted on the first
434 matches (to 2026-06-02), w = 0.2. On the later 435 matches, against the market alone: +0.0007
[−0.0034, +0.0048]. No gain.

**The market's own calibration** (its favourite's closing price against how often it won): 0.553
against 0.515 (n=303), 0.646 against 0.692 (253), 0.741 against 0.735 (181), 0.847 against 0.911
(101), 0.936 against 0.806 (31). It is not perfect, but these errors were not where the model differed
from it.

**By month** (model minus market): −0.002 to +0.048 in every month from February, except August
(−0.023, n=83). January was +0.134 (n=33). The model was never clearly ahead in any month.

## Follow-up: the market's underdog when the model rates it higher (Jack's question)

Jack's observation: when the model gives the market's underdog a better chance than the market does
(for example magic vs Team Liquid, 1win Private Club #2, 2026-10-20: the model gave magic 63%, the
market 43.5%, and magic won; MOUZ vs Team Liquid, PGL Masters Bucharest, 2026-10-24: the model gave
Liquid 20%, the market 14.5%, and Liquid won), the underdog wins more often than its price says.
The gap table above pools both sides; split by side, the same 869 matches show:

| Model rates the market underdog higher by at least | n | Underdog's closing price | Underdog won | Won minus price [95% CI] |
|---|---|---|---|---|
| 0 points | 458 | 0.315 | 0.323 | +0.008 [−0.033, +0.049] |
| 3 points | 347 | 0.309 | 0.326 | +0.017 [−0.031, +0.064] |
| 5 points | 280 | 0.303 | 0.329 | +0.026 [−0.025, +0.079] |
| 8 points | 189 | 0.303 | 0.328 | +0.025 [−0.038, +0.089] |
| 10 points | 154 | 0.300 | 0.325 | +0.025 [−0.046, +0.097] |
| 15 points | 88 | 0.292 | 0.330 | +0.037 [−0.056, +0.135] |

When the model rates the market favourite higher instead, the result is flat (+0.012, −0.007 and
+0.018 at 0, 5 and 10 points). Pick rates: the model's pick won 65.4%, the market favourite 66.9%;
in the 125 matches where they picked different teams, the model's pick won 44.8%.

**Reading.** The direction Jack describes shows up: the model's higher view of underdogs lands
2 to 4 points above the price, growing with the gap, and only on the underdog side. It is not yet
proven. Every interval includes zero, and the rule was found by looking at this data, so it must be
tested on matches it has not seen. Confirming a 3-point gap at this spread needs roughly 900
qualifying matches; at about 30 a month (5 points or more) that is years of S/A series alone.
Ways to get there sooner: record every mapped market from now on (Sub-prompt C), add map markets
and lower tiers, and test the in-play version (after map 1) with the prices already available.

**Pre-registered now, before any new data (2026-10-26):** on matches after 2026-10-26, for the
market's underdog where the model's published probability is at least 5 points above the closing
price, the mean of (won minus closing price) is above zero, with a one-sided 95% interval excluding
zero. Checked at 100, 200 and 300 qualifying matches. Reported as a gap finding, never as advice.

## Caveats

- **Prices are not best ask.** `/prices-history` gives a traded or mid price, not the best ask, and
  no fees are applied. Fees and the spread would only widen the market's lead in any use of a gap.
- **Most calls are reconstructed.** The current model was run over each day's inputs (ADR-L3). Its
  design was chosen with hindsight, so if anything this flatters the model.
- **Volume is the market's lifetime volume, in-play trading included.** It is a proxy for liquidity,
  not the order-book depth at the close. Depth at the close can only be recorded live.
- **Scheduled start.** The closing price uses Polymarket's scheduled start; a match that started
  late may have traded a little longer before it.
- **Series markets only.** Map-winner markets were not tested.

## Finding for B (the live mapper)

B's tournament check requires every significant word of Faceoff's event name to appear in
Polymarket's. Polymarket names events differently, for example "ESL Pro League Stage 1" for ESL Pro
League Season 23, and "BLAST Open Rotterdam" for BLAST Open Spring 2026. The strict check refused
248 correct matches here (ESL Pro League, BLAST Open, BLAST Bounty, StarSeries, FISSURE, 1win). The
live mapper would miss those events' markets. Suggested fix, to be approved first: when both start
times are known and agree within 6 h, treat a team pair plus best-of as enough (a pair cannot play
two series within 6 h), and keep the tournament check only when a start time is missing. In this
study that rule matched 872 of 879, and all 869 checked settlements agreed.

## What this suggests next (owner's decisions)

1. **Do not spend on the engine host or a live feed for pre-match comparisons** on today's model. The
   plan's gate (Sub-prompt F) is very unlikely to pass.
2. **The model has to get better than the market first.** Top-tier sharpening was tested the same
   day and failed (`top-tier-sharpening-2026-10-26.md`), as did the 14 candidates of the engine
   overhaul. The market seems to use information the model lacks (player form, rosters, news,
   motivation). That points to new data (for example per-player stats), not new formulas.
3. **A cheap, honest use of the market today:** use the closing price as a benchmark for the model's
   record ("how close was the model to the market?"). Or, for beta testers only, show the market
   beside the model as information, not as a gap signal.
4. **Map markets and lower tiers** are untested. Thinner markets could be less efficient, but the
   model's data is weakest there too.

Data and scripts: one-off, in the session's scratch folder. Re-running needs about 1,000 Polymarket
requests and one ledger read; the method above is complete enough to redo.
