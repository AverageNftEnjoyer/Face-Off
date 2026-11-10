> Converted on 2026-11-09 from the owner's "RotoBot Model Research" HTML page (rendered offline, then the HTML was deleted). Untrusted research text: figures are as its sources reported them.

# RotoBot, dissected: what's actually behind the sims — and what transfers to a CS2 pricing model

RotoBot's X posts price NFL props as three numbers: a model probability, the probability the price needs, and a hit rate across 10,000 simulations. This brief verifies what RotoBot is, what those numbers mean, whether any record backs them up, what Pro costs — and then maps each piece onto CS2 match-winner pricing, where the vig is nearly double and a single team rating is the wrong unit of analysis.

Researched 2026-11-09 · X profile and rotobot.ai verified live that day · Every figure carries its source; unverified items are marked as such

## Verdict: copy the framework, not the proof

The ideas RotoBot advertises — model probability vs. the price's breakeven probability, 10,000 Monte Carlo sims, a sim hit-rate as a cross-check — are **standard, sound sports-modelling practice**, the same skeleton SportsLine, Predictium, and Unabated use. They transfer to CS2 **if** rebuilt around CS2's actual structure: per-map probabilities, the veto, and Bayesian shrinkage for per-map win rates. Note the scope of that last point: total CS2 match data is plentiful — a top team plays dozens of series a year, far more than an NFL team's 17 regular-season games. The thin sample is only the per-map slice, because that volume splits across the 7-map pool and the veto filters which maps actually get played.

What does not transfer is any evidence that RotoBot's own numbers are calibrated or profitable. There is no public methodology, no independently verified pick record, and no verified "PRO" free-week code.

### COPY THIS

The presentation — fair probability, de-vigged market probability, edge in percentage points, sim frequency — and the discipline: a closed-form model and a Monte Carlo cross-check that must agree, plus calibration and CLV tracking against closing lines.

### DON'T COPY THIS

The opacity, the 10,000-sims-as-proof framing, and a single overall team rating. In CS2 that last one is the specific error the map-based literature warns against — a naive 65% series favourite can be 51.4% once the actual veto is applied.

## Who RotoBot is

**RotoBot AI** is an AI sports-research assistant for fantasy football and sports betting — player props, parlays, a "Best Plays" feed, an Insights Feed, a Parlay Generator, a Stat Explorer, and player profiles — at [rotobot.ai](https://rotobot.ai/). The company is RotoBot Inc. (App Store seller) / Rotobot AI LLC (Google Play developer), based in Boston, MA. Sports covered: NFL, NBA, WNBA, MLB, NHL, UFC, college basketball, and F1; the fantasy tools are NFL-focused.

- **134K** — Followers on X ([@rotobot_ai](https://x.com/rotobot_ai)), verified live 2026-11-09
- **Jun 2024** — X account joined · 13.3K posts as of 2026-11-09
- **4.6★** — App Store, 2.3K ratings · published 29 Sep 2024
- **22K** — Google Play installs · 4.3★ / 519 ratings

The X bio reads *"Predicting the future of sports. Home of the original sims."* Growth has been very fast and third-party snapshots disagree: ~3K followers in crawler snapshots ~270–298 days before the research date, ~97–100K ~13–14 days before, 134K live on 2026-11-09. Treat 134K as the verified figure; the trajectory suggests a viral sim-video surge in autumn 2026, not a long-established large audience.

### Who runs it

Founded by **CEO Aishik Lala, CTO David Zinland, and Head of Data Ayan Chowdhury**, with ** — Julian Mastroianni** as Head of Experience / Founding Product Designer (Jan 2024–present), per [The Grueling Truth (22 May 2026)](https://thegruelingtruth.com/football/fantasy/company-rotobot-ai-aishik-lala-sports-tech/). The product launched in 2024 — 10,000 downloads in the 2024 fantasy season, 50,000 by Oct 2025 — with an earlier origin as a simple web app in 2023 promoted via TikTok livestreams (Betting Startups Podcast Ep. 161, Mar 2025).

### The sims are new — and they're the Pro product

The pinned X post (5 Nov 2026) states: *"We posted our first NFL SIM on October 14th. You loved them. We delivered. NFL SIMs are now LIVE on RotoBot Pro."* Recent sim posts pull real reach: Bills at Vikings simulated 10,000 times (177K views), Buccaneers at Bears (408K views, 8 Nov), Bengals at Falcons (332K views, 7 Nov).
**UNVERIFIED PHRASE**

**"Built on RotoBot Data"** was not found verbatim on rotobot.ai or in indexed posts. The closest official wording, from the chat features page: *"Built on live data, not stale training data. RotoBot reasons from RotoBot's live database and model outputs every time."* Treat the phrase as a paraphrase / social-post tagline, not a documented product claim.

## How the model format works

**THE CARD FORMAT — CALEB WILLIAMS OVER 31.5 PASS ATTEMPTS**
Our model: **57%** The price needs: **54%** Over in **65%** of 10,000 sims
Format as quoted in the post that prompted this research. See the discrepancy flag below — the research could not find this exact three-number format in any indexed post.

### "Our model: 57%. The price needs 54%"

This is the standard model-vs-market comparison, and RotoBot's own chat page confirms the vocabulary: *"Live odds and de-vigged edges baked into every response."*

- **"Our model: 57%"** — RotoBot's estimated true probability that the bet wins.
- **"The price needs 54%"** — the implied probability / breakeven win rate embedded in the book's odds. American odds: a −X price implies X/(X+100); +X implies 100/(X+100); decimal odds imply 1/decimal. So −110 ⇒ 52.4%, −120 ⇒ 54.5%, and "needs 54%" is roughly a −117 price.
- **Edge = 57% − 54% = 3 percentage points.** At −117 (risk $117 to win $100), a true 57% gives EV ≈ 0.57×100 − 0.43×117 ≈ **+$6.70 per $117 staked (~+5.7%)** — positive-EV *if* the 57% is well-calibrated. The exact EV depends on the actual odds, not the rounded "needs" figure.

**De-vigging matters.** Raw implied probabilities sum to more than 100% — a −110/−110 market sums to 104.8%; the extra 4.8pp is the vig. The fair, de-vigged probability is each side's implied probability divided by the total. RotoBot says it bakes in de-vigged edges, so its "price needs" figure may or may not already be de-vigged — **this is not specified anywhere the research found**, and it changes the edge by ~2pp at standard juice.

### "Over in Z% of our 10,000 sims"

Monte Carlo: run the game 10,000 times from probabilistic inputs and count how often the event occurs — the same method used by SportsLine, Predictium (*"Every matchup is simulated 10,000 times"*), OpeningLine Analytics, and Unabated's Massey-Peabody futures sim. RotoBot's own claim, live on X on 9 Nov 2026, is that this is a **snap-by-snap simulation**, not a draw from a final-stat distribution:

>  "We simulated Bills at Vikings 10,000 times. Every snap is built from this season's real plays: coverages, pressure, routes, run schemes, 4th-down habits and the clock… Here's the most typical game." — @rotobot_ai on X, live 2026-11-09. The post plays one "typical game" as a 7:41 video with a box score.

Corroborating numbers from the 8 Nov 2026 Bucs at Bears sims on Instagram: Bears win 66% of sims vs 34% Bucs; Bears cover −6 in 42%; typical total 47; Loveland anytime-TD in 50% of sims vs a 37% market price (+13pp); Swift over 62.5 rush yards in 79% of sims; Godwin under 32.5 receiving yards 66%; Williams over 245.5 pass yards 60%. Earlier sims were smaller: a 15 Oct 2026 Seahawks at Broncos post was "Simmed 2000 Times!" — Seattle wins 66%, covers −2.5 60%, Under hits 71%.

### What 10,000 sims actually buys you

Monte Carlo standard error is √[p(1−p)/N]. At p ≈ 0.5:

| Sims (N) | Std. error | 95% band | Use |
|---|---|---|---|
| 100 | 5.00pp | ±9.8pp | Noise — never publish |
| 1,000 | 1.58pp | ±3.1pp | Debugging only |
| 10,000 | 0.50pp | ±1.0pp | Publishing default (RotoBot's choice) |
| 100,000 | 0.16pp | ±0.3pp | Final pricing of close edges |

10,000 is a conventional, practical choice — not a quality guarantee. As one explainer cited in the research puts it: *"More runs don't fix a bad model… a million runs will hand you a very precise wrong answer."* Sims shrink sampling noise only; they do nothing for a biased rating underneath.
**DISCREPANCY — READ BEFORE COPYING**

The exact three-number format *"Our model: X%. The price needs Y%. Over in Z% of our 10,000 sims"* could **not** be found in any indexed X post, Instagram post, or rotobot.ai page. The verified sim posts give **sim % vs. market %** (e.g. 50% of sims vs 37% market), not a separate model % alongside a sim %.

That matters: the two percentages **should be the same number** (within ~0.5–1pp of Monte Carlo noise) if they estimate the same event from the same model. A card showing model 57% but sims 65% — as in the Williams post above — means one of three things: (a) different estimators, model versions, or lines; (b) one of them is miscalibrated; or (c) the "model %" is a closed-form projection and the sim % is the Monte Carlo count, and they disagree — which is itself a diagnostic that something is wrong. ** — Do not treat both numbers as true simultaneously.**

### Data feeds — and what's missing

Per rotobot.ai's FAQ and chat page: *"A live pipeline of box scores, play-by-play logs, official injury reports, sportsbook lines, and curated news. Stats are current to the minute."* The App Store listing adds drive-level and play-level breakdowns, defensive vulnerabilities, usage shifts, pace data, hit rates, matchup flags, and situational stats — target shares, snap counts, red-zone usage. **Not listed anywhere:** weather, referee, travel/rest, or any specific statistical model family. No feature list, training window, or validation method is published.
**BLACK BOX**

**The methodology is effectively a black box with a "shows its work" chat layer on top.** No methodology page exists on rotobot.ai — the "how it works" is a 3-step chat flow (ask → RotoBot pulls live data and runs its models → decisive, source-backed answer with the edge). The explanations are natural-language rationales with selected stats, and LeagueLoom (checked 25 Sep 2026) notes the questions are routed to ** — OpenAI and Google Gemini** — the reasoning layer is LLM-generated on top of undisclosed prop models. No backtest, calibration curve, Brier/log-loss, walk-forward validation, or model-vs-closing-line comparison is published anywhere the research found.

## Track record: one graphic, no verification

The only record found anywhere is RotoBot's own promotional graphic — Instagram [@rotobotai, 30 Sep 2026](https://www.instagram.com/p/Dd7I2fVBe2l/), "NFL PROPS 2026 SEASON", tagged *"EVERY PICK DOCUMENTED."* The account had 642 followers; the post had 2 likes and 0 comments.

214–174Self-reported record · 55.2% hit rate
- **+36.3** — uSelf-reported units · avg odds −104 (51.0% breakeven)

122–67Week 2 alone · +57.6u — more than the season total
- **0** — Independent tracking entries found · no CLV figure anywhere

The headline arithmetic checks out (214/388 = 55.2% ≈ 55%; −104 breakeven = 104/204 = 51.0%). The internals don't:

- **Week 2 (+57.6u) exceeds the season total (+36.3u)** — implying every other week combined lost −21.3u.
- **Week 2 is 189 of the 388 total picks (49%)** — an extremely high-volume single week, and the best week is the one highlighted.
- No pick list, timestamps, book/odds source, or grading rule accompanies the graphic. "Every pick documented" is asserted, not shown. There is no linked record page on rotobot.ai.
- **No CLV (closing-line value) figure was found anywhere** — the single most standard credibility metric for a pricing model is simply absent.

### Third-party checks

- **No independent pick tracking exists.** Searches found no PickMonitor, Betstamp, Pikkit-public, or DubClub-verified entry for RotoBot.
- **BetSmart Verified (4.5/5)** is the closest independent check, but it is *not* pick verification: *"Tested on live markets. We use it with real money… It's not a scam, not a cash grab."* BetSmart's own AI-tools guide warns in the same breath: *"A pick generator is only as trustworthy as its published results"* and *"'AI picks' with no published track record are worth exactly what you can verify, which is often nothing."*
- BetSmart's hands-on review (15 Oct 2026) adds a substantive limit: *"there is no devigging or arbitrage layer, and one-tap deep links only cover DraftKings and FanDuel"* — which sits awkwardly with the site's "de-vigged edges" claim in §02.
- A competitor's internal doc (sooth.bet, GitHub, 21 Aug 2026) groups RotoBot with *"pick-sellers monetizing unverifiable claims"* — self-interested and low weight, but the only third-party characterisation of the record question found.

### Complaints

Google Play reviews (via AppBrain / Play, Oct 2026) include billing complaints — *"the app/site said my card was declined but when I checked my bank account seconds later, the 10.79 had been taken"*; *"it said I had a 3-day trial, but it charged me for a month before my trial"* — and losing-pick complaints: *"it gives props that have a 50% or higher chance of hitting and those are the plays that have been losing, the majority of the time."* A positive counterpoint (24 May 2026): *"Join the discord and watch the wins section."*

These are **unverified user complaints about billing and losing picks, not evidence of fraud**. No regulator action, no Trustpilot/BBB entry, and no scam exposé was found. The billing pattern is consistent with a known subscription-trial UX risk (weekly plans have no trial; monthly/annual have a 3-day trial). The structural problem is cherry-picking risk: with only a self-published graphic highlighting the best week, plus Discord "wins" screenshots, selective reporting cannot be ruled out — and the Week 2 arithmetic above is exactly the pattern selective reporting produces.

## RotoBot Pro: price, tiers, and the "PRO" code

Pro is the paid tier that now houses the NFL sims (pinned X post, 5 Nov 2026). Per the chat page: *"You can start chatting for free. RotoBot Pro unlocks higher limits and live-odds freshness."* The free tier is a browsable NFL Stat Explorer (no signup), limited chat (no credit card), and Best Plays / insights in limited form. Paid tiers add the AI chat, full prop/parlay tools, league sync, and — since Nov 2026 — the sims. The exact Pro-vs-Standard feature split is **not documented on the public website**; it is only visible in App Store in-app-purchase names.

### Price — changing fast; snapshots disagree

| Source / date | Tier | Weekly | Monthly | Yearly |
|---|---|---|---|---|
| LeagueLoomchecked 25 Sep 2026 | Fantasy Pass | $9.99 | — | $79.99 |
| LeagueLoomchecked 25 Sep 2026 | Full Access (AI chat) | $14.99 | $39.99 | $179.99 |
| BetSmart15 Oct 2026 | Full Access | — | $39.99 | — |
| **App Store**live fetch 9 Nov 2026, IAP list | ** — RotoBot Pro** | **$29.99** | **$79.99** | **$399.99** |
| App Storelive fetch 9 Nov 2026 | RotoBot Standard | — | $39.99 | — |
| App Storelive fetch 9 Nov 2026 | Fantasy Pass | $9.99 | — | $79.99 |

The App Store description text in the same 9 Nov fetch still only names "Full Access / Fantasy Pass" — the Pro IAPs appear to be **very recent (post-October)** and not yet reflected in the store copy. Treat the Pro prices as current App Store IAPs, not a stable published price list. Google Play (22 Oct 2026): *"Monthly and annual plans start with a 3-day free trial for new subscribers; weekly plans have no trial."*
CODE "PRO" — NOT VERIFIED

- A search for `"RotoBot" "code PRO"` returned **no RotoBot result at all**. What *is* documented is a pattern of **influencer-specific codes, each giving a free week / 7-day trial**, via rotobot.ai/c/<CODE> links: ** — GRACE** ("Use code GRACE for a 7 day FREE trial"), ** — GBREAK** (GameBreak, YouTube), **3F** (YouTube), ** — BELLYUP** (Belly Up Fantasy podcast), ** — TAIL** (Instagram, 22 Jun 2026). ** — BETSMART** exists too but does not cut the price — it tags the account; the 3-day trial is the saving.

There is also no promo-code field visible on the web: rotobot.ai/get redirects to the homepage and "Get RotoBot" opens only an app-download QR dialog. **Conclusion:** the free-week-via-code mechanism is real, but the codes are affiliate codes and "PRO" specifically is unconfirmed — plausible as a new generic code for the new Pro tier, equally possibly expired, affiliate-only, or invented. The documented standing offer is the **3-day free trial on monthly/annual plans** (weekly: no trial).

## Transfer to CS2: what maps, what breaks

### 5.1 The vig problem comes first

Everything downstream depends on this: CS2 prices carry roughly double the NFL's margin. A Dozor measurement on 6 Oct 2026 (248 esports matches, 25 bookmakers) found a **typical match-winner margin of 8.2% (median 8.15%), CS2 specifically 8.1%** across 129 matches, ranging from 5.5% (Pinnacle) to 9.5% at casual books. Elobetting puts esports overround at 5–12% generally, tighter on tier-1 match-winner.

NFL −110 / −110

4.8%
CS2 — Pinnacle

5.5%
CS2 — median book

8.15%
CS2 — casual books

9.5%

Margins as overround. Sources: Dozor margin study, 6 Oct 2026; standard −110 arithmetic (104.8% total implied).

Worked example from the esports-odds literature: prices of 1.65 / 2.35 imply 60.6% + 42.6% = 103.2% (a thin 3.2% margin); de-vigged fair is 58.7% / 41.3%. At typical CS2 juice the gap is far wider. **Consequence: a 3pp edge against the raw implied price — RotoBot's headline example — is a much weaker signal in CS2, because ~4pp of it can be vig.** Always compare the model to the de-vigged fair probability, and preferably to the Pinnacle / sharp closing line as the market benchmark.

### Calculator — de-vig & edge

Enter your model's probability for Team A and both decimal prices. It de-vigs the market and measures your edge the way a CS2 model should: against fair, not against the raw price.

- Model prob — Team A (%) `57`
- Decimal odds — Team A `1.85`
- Decimal odds — Team B `1.95`

- **54.1%** — Raw implied prob, Team A ("price needs")
- **51.3%** — De-vigged fair prob, Team A
- **+5.7pp** — Edge vs fair (model − fair)
- **+$5.45** — EV per $100 staked on A at model prob

Market overround: 5.3%. The raw implied price overstates Team A's chance by 2.7pp versus fair — that slice is vig, not information, which is why the edge above is measured against fair. Edge vs fair clears the 4–5pp CS2 starting threshold from §5.8 — a bet candidate, subject to calibration and CLV tracking.

### 5.2 Monte Carlo sims — rebuild at the right level

RotoBot simulates a game snap-by-snap. The CS2 analogue is **round-by-round / map-by-map**, not match-by-match:

- **Level 1 (minimum viable):** per-map win probabilities p₁, p₂, p₃ from the veto, then the BO3 tree (§5.4). This has a closed form — Monte Carlo adds nothing except a cross-check.
- **Level 2 (where sims earn their keep):** simulate rounds within a map — pistol-round win → economy → force-buy/eco states → CT/T side bias — and maps within a series with momentum/economy carryover. This is the only way sims capture correlations a closed-form tree assumes away (losing map 1 on your own pick tilting map 2).
- **Level 3 (optional):** player-level round simulation from HLTV Rating / KPR / ADR / opening-duel rates.

Keep 10,000 as the publishing default; use 100,000 for final pricing of close edges. And keep the framing honest: 10,000-run Monte Carlo is standard practice (SportsLine, Predictium, Unabated). What is distinctive about RotoBot is packaging the sim as *watchable content* — a 7-minute "most typical game" video. That's a marketing device, not a modelling advance. Don't confuse the video with validation.

### 5.3 The sim as cross-check — the most valuable habit to copy

Use the sim the way RotoBot's format implies but doesn't enforce: as a **diagnostic**, not a second opinion to average. The closed-form probability and the Monte Carlo frequency must agree within ~1–2pp (Monte Carlo SE at 10k is ≈0.5pp, so 2pp is ~4 standard errors). If they diverge, the sim's round/momentum assumptions or the closed form's independence assumption is wrong — investigate; don't publish the more flattering number.

The sim also produces the full distribution from one engine run — series scores (2-0 / 2-1 / 1-2 / 0-2), total maps, map handicaps — with internally consistent correlations. That's the genuine advantage of a sim over independent per-market models, and the same argument made for play-by-play NFL sims: one engine, every market at once.

Then add the step RotoBot skips: **calibration**. A sim that says 60% must win ~60% of the time historically. Track Brier score and calibration curves by probability bucket, walk-forward (train through event N−1, predict event N), and against closing lines — the hardest benchmark. A CS2 model that publishes this is already more trustworthy than RotoBot.

### Calculator — BO3 closed form vs. Monte Carlo cross-check

Enter Team A's win probability on each map of the veto. The closed form prices the series exactly; the button then runs 10,000 Monte Carlo series and checks the two agree — the §5.3 rule, live.

- Map 1 — A win prob (%) `62` e.g. B's pick, A's weak map
- Map 2 — A win prob (%) `58` e.g. A's pick
- Map 3 — A win prob (%) `50` Decider, if needed

- **60.0%** — Closed-form series win prob, A
- **48.1%** — P(over 2.5 maps) = p₁+p₂−2p₁p₂
- **60.1%** — Monte Carlo series prob (10,000 runs)
- **0.1pp apart** — Agreement check (must be ≤ 2pp)
- 2–0: 36% · 2–1: 24% · 1–2: 24% · 0–2: 16%

Cross-check passes: closed form and Monte Carlo agree within 2pp (expected noise at 10,000 runs is ~0.5pp). This is the agreement RotoBot's format implies but never demonstrates.

### 5.4 The part the template gets wrong if copied literally: one rating per team

A single overall team rating is **the** error to avoid. EsportsMath's map-based model states it bluntly: quoting an unconditioned series win probability is *"a fundamental modeling error"*, because team strength is a **seven-dimensional vector across the map pool** (Mirage, Inferno, Nuke, Dust II, Ancient, Anubis, Vertigo) and the series is decided by a **sequential ban-and-pick veto**. Its worked example: a naive 65% series favourite drops to **51.4%** once the actual veto is applied (opponent's Ancient pick, own Dust II pick, Mirage decider), and its Map 1 win probability collapses to 38.2%.

**CS2 model skeleton** (framework reference from that source — its own backtest claims of +6.8–12.4% edge are unverified, see the caution below):

- **Global rating:** Glicko-2 preferred over Elo — it carries a Rating Deviation for uncertainty. Calibration anchor: 200 Elo points ≈ 76% map win probability.
- **Map offset:** effective map rating R(A,k) = R(A) + Δ(A,k), with Δ zero-centred across the 7 maps, derived from the Bayesian-smoothed map win rate.
- **Bayesian shrinkage (essential — per map only):** CS2's total match volume is large, but it fragments: an elite team plays only **8–14 maps on a given map in a 3-month cycle**, because its dozens of series split across the 7-map pool and the veto filters which maps get played. On that one map, a 4-0 raw record is not 100%. Use a Beta-Binomial posterior (formula and live demo in §5.5).
- **Veto simulation:** model each team's ban/pick behaviour (permabans, pick preferences) from historical veto rates, or as a minimax game, to get the actual map sequence — then per-map p₁, p₂, p₃.
- **Series probability (closed form, BO3):**

P(series) = p₁p₂ + p₃(p₁ + p₂ − 2p₁p₂) · P(over 2.5 maps) = p₁ + p₂ − 2p₁p₂

- **Side bias:** CT/T splits differ by map — Ancient ~55.8% CT / 44.2% T; Anubis ~45.2% CT / 54.8% T (2024–2026 table in that source) — and pistol-round conversion (~71–79%) feeds the economy. Winning both pistols corresponds to a ~74% map-win rate in its glossary.
- **Momentum:** Monte Carlo handles the correlated effects the tree assumes away — that source models a tilt parameter λ ≈ 0.015–0.035 per round-margin, plus pistol-round economy carryover.

**SOURCE CAUTION**

EsportsMath presents very precise backtest claims (45,210 maps, +6.8–12.4% edge, +8–15% ROI) with no verifiable data or code. Use it as a **framework reference**, not as evidence that those edges exist.

### 5.5 Bayesian shrinkage — why a 4-0 map record isn't 100%

This is a per-map problem, not a data-volume problem. CS2 teams play far more matches than NFL teams — dozens of series a year against the NFL's 17 regular-season games — so overall team ratings rest on plenty of data. What stays thin is each individual map's win rate: split the volume seven ways across the pool, let the veto filter out the maps a team avoids, and a single map is left with single-digit or low-teen samples per quarter. Shrinkage applies to that slice.
p̂(k) = (w + α) / (n + α + β) — prior from the global rating; as n grows, the sample dominates

### Calculator — map win-rate shrinkage

A team's record on one map over a quarter, shrunk toward what its global rating implies. Prior strength k = α+β, expressed in "phantom maps" — the research's framework uses the global rating as the prior mean.

- Map wins (w) `4`
- Maps played (n) `4`
- Prior mean (%) `55` From global rating
- Prior strength k `10` Phantom maps

- **100.0%** — Raw win rate (w/n) — what not to price
- **67.9%** — Shrunk estimate p̂ — what to price
- **32.1pp** — Pulled toward prior by

n = 4 is inside the 8–14 maps-per-quarter range elite teams actually play on one map — exactly the regime where the raw rate is noise and the prior has to do real work. Price the shrunk number.

### 5.6 Data inputs that exist in CS2

| CS2 input | NFL analogue in RotoBot | Note |
|---|---|---|
| Valve Regional Standings (VRS) | Team power rating | Official and **roster-based**: a roster keeps its ranking only while ≥3 of 5 players stay together; a new lineup can be ranked separately under the same org. |
| HLTV world ranking | Team ranking | **No official API; HLTV's terms forbid scraping.** Use licensed APIs (e.g. PandaScore, Cito/CS2 API) instead. |
| HLTV Rating 2.0 / 3.0, K/D, ADR, KAST, impact, opening duels, clutch | Player prop projections / usage | Rating 2.0 synthesises kills, deaths, damage, economy; >1.15 above average, <0.95 underperforming. Rating 3.0 adds round-swing; its formula is not public. |
| Per-map win rates, map-pool depth, permabans, veto history | Matchup / defensive splits | HLTV team map stats; Cito API team/map-stats endpoints. |
| Recent form (last 10, last 3 months), H2H, LAN vs online, event tier | Recent form / situational splits | Form windows matter — a 2-map form average is noise. |
| Pistol-round win %, CT/T side splits, economy | Drive / play-level data | Map-specific; pistol conversion ~74% map-win rate when winning both pistols (EsportsMath glossary). |
| Roster / transfer data, coach, stand-ins | Injury reports | Cito API Transfers endpoint; HLTV news. |

### 5.7 CS2-specific pitfalls

- **Small samples — per map, not overall.** Total CS2 match data is plentiful: top teams play dozens of series a year, each 2–3 maps — far more matches than an NFL team's 17-game season. The thin slice is per-map: 8–14 maps on one given map per quarter for elite teams (the volume splits across the 7-map pool and the veto filters which maps get played); far fewer for tier-2/3. Raw per-map win rates are noise — shrinkage is mandatory, not optional.
- **Roster changes reset the signal.** HLTV's betting guide: a team that recently made roster changes is a high-risk bet; a 2022 study found performance dropped initially, then slowly recovered, after a player switch. VRS explicitly re-ranks rosters, not orgs. Rule: after a change, widen the Glicko RD, shrink hard toward the prior, and down-weight or exclude pre-change maps.
- **The veto is endogenous.** Teams ban the opponent's best map and pick their own, so an unconditional map win rate overstates the favourite's series probability (the 65% → 51.4% example). Model the veto, don't ignore it. BO1s are veto-dominated and high-variance; BO5s dilute map-specific edges.
- **Vig.** 8.2% typical match-winner margin vs 4.8% at NFL −110; higher still on props, map handicaps, and live markets. A model that beats NFL vig by 3pp can lose money in CS2.
- **Patch / map-pool changes.** Valve updates change weapons and maps; a Mirage record from before a major rework is stale. Date-weighting and pool-change handling are required.
- **Liquidity and limits.** Lower-tier CS2 has thin markets; closing lines are less informative and limits lower — CLV is a weaker validator there, and a tier-1 backtest does not generalise to tier-2.
- **Data access.** No public HLTV API and scraping is blocked/forbidden — budget for a licensed feed (PandaScore / GRID / Cito-style APIs) and check the licence before building a commercial product on it.

### 5.8 Edge threshold for CS2

RotoBot publishes no threshold. Don't import the NFL one. A defensible starting rule, to be calibrated on backtest: require **model − de-vigged fair ≥ 4–5pp** (or EV ≥ ~5% after vig) for a bet, ≥2pp to flag for review, and a larger threshold on low-liquidity / lower-tier matches where the margin runs 8–12%. Validate the threshold by backtesting — not by copying the 57%-vs-54% example, which is 3pp at NFL juice.

### 5.9 Standard vs. distinctive — summary

| Element | Standard practice? | RotoBot distinctive? |
|---|---|---|
| Model prob vs. market implied prob / breakeven | **Standard** — the basis of +EV betting | No |
| De-vigging the market | **Standard** | No — and BetSmart says the app has "no devigging layer", conflicting with the site's claim |
| 10,000 Monte Carlo sims | **Standard** (SportsLine, Predictium, Unabated) | No — the number is conventional |
| Sim frequency as cross-check vs. closed form | **Standard** good practice | No |
| Snap/play-by-play sim (not just a distribution draw) | Less common, but done by others | **Partly** — RotoBot's version is video-first |
| Sims presented as watchable "typical game" videos on X | — | **Yes** — marketing/content, not modelling |
| AI chat (LLM) wrapper over prop models + fantasy in one app | Common in 2025–26 AI tools | **Partly** — the fantasy+betting combination is its niche |
| No published methodology, backtest, or verified record | Unfortunately common among pick-sellers | No — but it's the reason not to trust the numbers |

## Build checklist — what changes vs. copying RotoBot

1.
**Closed-form map model first, Monte Carlo second** — Glicko-2 + Beta-Binomial map shrinkage + veto model produces the price. The sim is a cross-check that must agree within ~1–2pp — if it doesn't, debug the sim, don't publish both numbers.
2.
**De-vig every market; benchmark against Pinnacle closes** — Compare the model to the de-vigged fair probability, never the raw implied price. Track CLV from day one — it's the credibility metric RotoBot entirely lacks.
3.
**Calibrate walk-forward, and publish the backtest** — Brier score, log-loss, calibration curves by bucket; train through event N−1, predict event N. Publish losing periods too.
4.
**Handle roster changes as regime breaks** — Widen the Glicko RD, shrink to the prior, exclude stale maps. Re-validate after patches and map-pool changes.
5.
**Set the edge threshold at CS2 vig levels** — Start at ~4–5pp vs. de-vigged fair, calibrated on the backtest — not RotoBot's 3pp NFL example. Higher still for low-liquidity tiers.
6.
**Pre-register the pick record** — Timestamped, full-slate, stated odds source. Exactly the thing RotoBot does not provide — and the cheapest trust advantage available.
7.
**License the data feed** — HLTV has no public API and forbids scraping. PandaScore / GRID / Cito-style APIs, licence checked before anything commercial.

## Open questions — what the research could not verify

- **The exact X-post format** ("Our model: X%. The price needs Y%. Over in Z% of our 10,000 sims") — not found verbatim in any indexed post or page. Whether "model %" and "sim %" are the same estimator is unresolved.
- **Code "PRO"** for a free week — no source found. See §04.
- **Raw vs. de-vigged "price needs"** — the site claims de-vigged edges; BetSmart's hands-on review says there is "no devigging… layer". Unresolved contradiction.
- **Sim internals** — distributions, play-call model, training window, calibration: nothing public.
- **Any verified pick record, ROI, or CLV** — none found; the Instagram 214–174 / +36.3u graphic is the only record and is self-published.
- **The Pro feature split vs. Standard** — only App Store IAP names confirm the tier exists; no public feature list.
- **Sim reproducibility** — the two Instagram versions of the same Bucs–Bears sim give different "typical game" sim numbers (#7,797 in the reel vs. #1,797 in the carousel, both ending 27–10), suggesting the sim content is re-rendered rather than a single reproducible run. Noted, not proven.
- **Follower history** — the 3K → ~100K → 134K trajectory comes from third-party snapshot sites (Instalker/TwStalker) of varying crawl dates; only the live 134K (9 Nov 2026) is verified.

## Sources

- X — @rotobot_ai: [x.com/rotobot_ai](https://x.com/rotobot_ai) — verified live 2026-11-09: 134K followers, joined Jun 2024, 13.3K posts; pinned 5 Nov 2026 post (first NFL SIM 14 Oct; sims live on Pro); Bills/Vikings, Bucs/Bears, Bengals/Falcons 10,000-sim posts.
- rotobot.ai: [rotobot.ai](https://rotobot.ai/) and [rotobot.ai/features/chat](https://rotobot.ai/features/chat) — "live odds and de-vigged edges", "RotoBot Pro unlocks higher limits and live-odds freshness", data-pipeline description; live browser view 2026-11-09 (/get redirects to homepage; "Get RotoBot" is an app QR dialog only).
- App Store: [RotoBot AI — Sports Insights](https://apps.apple.com/us/app/rotobot-ai-sports-insights/id6502530085) — live fetch 2026-11-09: Pro $29.99/wk, $79.99/mo, $399.99/yr; Standard $39.99/mo; Fantasy Pass $9.99/wk, $79.99/yr; 4.6★, 2.3K ratings.
- Google Play: [RotoBot on Google Play](https://play.google.com/store/apps/details?id=ai.rotobot.app&hl=en-us&gl=us) — 22K installs, 4.3★/519, Rotobot AI LLC; 3-day trial on monthly/annual, no trial on weekly.
- The Grueling Truth, 22 May 2026: [Company profile — RotoBot AI](https://thegruelingtruth.com/football/fantasy/company-rotobot-ai-aishik-lala-sports-tech/) — founders, Boston, "processes live odds, play-by-play logs, and defensive splits".
- LeagueLoom, checked 25 Sep 2026: [Best AI fantasy football tools](https://leagueloom.com/best-ai-fantasy-football) — pricing as of Sep 2026; questions routed to OpenAI / Google Gemini.
- BetSmart: [best sports betting app (15 Oct 2026)](https://www.betsmart.co/articles/best-sports-betting-app) — Full Access $39.99/mo, "no devigging or arbitrage layer"; [BetSmart Verified](https://www.betsmart.co/verified) — RotoBot 4.5/5; [AI-backed picks guide](https://www.betsmart.co/features/ai-backed) — "only as trustworthy as its published results".
- Instagram @rotobotai, 30 Sep 2026: [NFL Props 2026 season graphic](https://www.instagram.com/p/Dd7I2fVBe2l/) — 214-174, +36.3u, Week 2 122-67 (+57.6u), avg −104, 55% hit rate.
- Instagram @rotobot.ai, 8 Nov 2026: [Bucs at Bears sim reel](https://www.instagram.com/reel/Dffe_lnTiHO/) and [carousel](https://www.instagram.com/p/Dfffm66HXO5/) — 10,000 sims, Bears 66%, prop sim percentages.
- Instagram @rotobot.viz, 15 Oct 2026: [Seahawks at Broncos](https://www.instagram.com/reel/DehhVxjB9zz/) — "Simmed 2000 Times".
- Promo-code pattern: [GRACE (beacons.ai)](https://beacons.ai/gracesporttakes); GBREAK, 3F, BELLYUP, TAIL via YouTube / podcast / Instagram posts as cited in §04. No source found for code "PRO".
- Implied probability & vig: [MarketMath odds-converter guide](https://marketmath.io/blog/odds-converter-guide) (−110 ⇒ 52.4%); [StatsBench — how to remove the vig](https://blog.statsbench.com/how-to-remove-the-vig/).
- Monte Carlo: [Predictium — about / methodology](https://www.predictium.ai/nfl/about) (10,000 drive-level sims, walk-forward); [TipsterCompetition — Monte Carlo explained](https://tipstercompetition.com/article/football-supercomputer-predictions-monte-carlo-explained) ("More runs don't fix a bad model").
- CS2 map model: [EsportsMath — map-based win probability](https://www.esportsmath.org/en/learn/map-based-win-probability/) and [glossary](https://www.esportsmath.org/en/learn/glossary/) — framework only; that source's backtest claims are not independently verified.
- CS2 margins: [Dozor — bookmaker margin explained](https://medium.com/@dozorbet/bookmaker-margin-explained-how-to-calculate-the-overround-esports-examples-99d8d6576975) (median 8.15%, CS2 8.1%, 6 Oct 2026); [Elobetting — how esports odds are calculated](https://www.elobetting.com/how-esports-odds-are-calculated/) (5–12% esports overround; 1.65/2.35 example).
- CS2 data & roster rules: [Cito API — CS2 rankings (VRS)](https://docs.citoapi.com/docs/api/cs2/rankings/); [Cito — HLTV API note](https://docs.citoapi.com/hltv-api/) (no HLTV API, scraping forbidden); [HLTV betting guide](https://www.hltv.org/betting/guides/how-to-bet-on-csgo) (roster-change risk).

Research compiled 2026-11-09 from the sources above. Figures are as reported by those sources on that date; items the research could not verify are flagged in-line and collected in §07. The original page had three in-browser calculators (de-vig and edge, best-of-three closed form vs. Monte Carlo, shrinkage); this copy shows them with their default inputs and results, and their formulas are in the text.
