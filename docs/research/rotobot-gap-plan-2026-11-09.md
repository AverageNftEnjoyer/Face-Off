# RotoBot for CS2: what Faceoff has, what it lacks, and the plan

Date: 2026-11-09. Source: [rotobot-model-research-2026-11-09.md](rotobot-model-research-2026-11-09.md)
(the RotoBot dissection), checked item by item against Faceoff's code (`model/predictor.py`,
`model/veto.py`, `model/backtest.py`, `ledger/`, `edge/`, `engine/`) and earlier research.

## What is proven and what is not

- **Proven: the product playbook.** RotoBot went from ~3K to 134K followers on X in weeks by
  posting simulated games as content, with a simple card on each prop ("Our model 57% · the price
  needs 54% · over in 65% of 10,000 sims"), an app, and a paid Pro tier. That shows the format
  attracts an audience.
- **Proven: the modelling framework.** Model vs the de-vigged price, a closed form checked by a
  Monte Carlo sim, shrinkage of small samples, calibration and closing-line value (CLV). That is
  standard practice (SportsLine, Predictium, Unabated).
- **Not proven: that RotoBot makes money.** No method, no backtest, no independent record; its only
  record is one self-published graphic. Copy the format, not the claims.
- **Faceoff's own evidence says the edge is the hard part.** Polymarket's closing price beats the
  model on series and map winners (log loss: series 0.6323 vs 0.6162 on 1,087 matches, map 1 0.6748
  vs 0.6573; props-series-maps-2026-11-09.md), and the learned-model overhaul did not beat the market
  either (model-overhaul-2026-10-27.md). The real leads are structural mispricings in derived
  markets (total maps, handicaps, round lines), not a better winner pick.

So: copy RotoBot's product and presentation, build its framework properly, and sell trust with a
verifiable record, which RotoBot does not have and Faceoff already does.

## Item by item

Priority: P1 now (small, evidence in hand), P2 next, P3 later or needs a decision.
"Gate" is the test a model change must pass before it ships: the champion / challenger pipeline
(ADR-L6) on held-out data, as every model change already does.

### A. The model

| # | RotoBot document says | Faceoff today | Gap and action | Pri |
|---|---|---|---|---|
| A1 | Maps in a series are linked; a sim captures what the closed form assumes away | Shipped 2026-11-09 by owner decision: `predictor.CONFIG["series_sigma"] = 0.8` applies the shared match-day shock to published BO3 / BO5 scorelines | Held-out: 41.3% predicted three-map series vs 41.7% actual; exact score 36.7% -> 39.9%; every series win chance unchanged | done |
| A2 | Closed form first, 10,000-run Monte Carlo as a cross-check that must agree within 1-2pp | No simulator. Every number is closed form | Build `model/sim.py`: rounds within a map (side, half, overtime from our half splits), maps within a series with the shared shock. Every market comes from one run (series score, total maps, handicaps, round totals, map 1x2 incl. 12-12). A check fails the build when sim and closed form disagree by more than 2pp | P2 |
| A3 | Rating uncertainty (Glicko-2 rating deviation), widened after roster changes | Series Elo, K 32, no uncertainty. Decay candidates exist and are off (`model/backtest.py ELO_DECAY`). Roster changes enter as stand-in / IGL multipliers only | Challenger: Glicko-2 style uncertainty that widens with inactivity and on a 2+ player roster change, so new lineups move faster and their calls are less sure. Gate: held-out log loss and calibration by uncertainty band | P2 |
| A4 | Per-map Beta-Binomial shrinkage toward the global rating | Map rates are shrunk (comfort `n/(n+k)`), but the per-map signal has no held-out value for the series winner (`w_veto` 0, fitted negative) | Keep the winner as is. Use shrunk map rates where they matter: map-winner and round markets once the map is known (after the veto), which is when books re-price. Test a rating-anchored prior (the document's formula) against the current comfort shrink on map-level log loss | P2 |
| A5 | Model the veto; a naive 65% favourite can be 51% after it | Exact veto simulation exists; it names the real map 1 only 16.9% of the time (props-series-maps) | Fit veto behaviour from real vetoes (permabans, pick order by team, last 90 days) and score it on map identity. Until it beats "flat", props stay priced flat per map. Live: re-price maps the moment the real veto is known (the engine already polls in play) | P2 |
| A6 | Patch and map-pool changes make records stale | No pool-change or patch handling | Date-weight map records and reset a map's record when it enters the pool or is reworked (a list of dated pool / rework events in a data file, hand-kept like roster overrides) | P3 |
| A7 | Player-level inputs | None in the model (earlier research: player-ratings-2026-10-27.md, player-stat-sources-2026-10-27.md) | Blocked on a licensed data source (HLTV forbids scraping; PandaScore's stats plans exclude betting use). Revisit with GRID's answer | P3 |

### B. Prices and benchmarks

| # | RotoBot document says | Faceoff today | Gap and action | Pri |
|---|---|---|---|---|
| B1 | Always compare with the de-vigged price | The props price sheet de-vigs (`props/props_sheet.py`); the Market tab rates against ask + fee | Done for props. Keep one shared odds module (`props/props_series.py` has it) and use it everywhere | done |
| B2 | Track CLV from day one: the credibility metric | Not tracked. The ledger scores calls against results only | Add CLV to the ledger metrics: each published call vs Polymarket's closing price (series, map 1/2), by tier and favourite / underdog; later vs Pinnacle closes (OddsPapi). Show it on the Stats page | P1 |
| B3 | Edge threshold at CS2 margins: 4-5pp vs fair, more on thin markets | Price sheet safety margins 3-12% by market type, starting guesses | Set them from logged results: once ~150 lines per market type are settled, fit the margin that keeps outcome-minus-price positive | P2 |
| B4 | Calibrate walk-forward and publish losing periods | Walk-forward calibration (ADR-L5) and a hash-chained, pre-registered ledger (Stage 1) exist | Publish more of it: calibration curve by bucket, Brier and log loss vs the market close, worst run and drawdown, all on the Stats page, plain words | P1 |

### C. The product (RotoBot's proven playbook)

| # | RotoBot | Faceoff today | Action | Pri |
|---|---|---|---|---|
| C1 | One card per market: model %, price needs %, sim % | Match pages show win probability and a series-score distribution; the Market tab shows prices and ratings | A "card" block per market on match pages and in posts: **Model 62% · Market needs 55% · in 6,190 of 10,000 sims**. The sim number comes from A2 and must agree with the model number (that agreement is the selling point RotoBot can't show) | P2 |
| C2 | Watchable "most typical game" sim videos drive growth | None | From A2: the most typical simulated series (map by map, half scores, overtime) rendered as a shareable image card first, short video later. Posted per big match | P2 |
| C3 | Props coverage | Series and map markets; the props research and price sheet are local only | Bring proven prop markets (total maps, handicaps, round totals) onto match pages once their logged results support them (B3) | P3 |
| C4 | AI chat over the data | Deferred (chatbot plan, $5/month cap) | Now affordable on Groq's free plan for the notes; a chat that answers from Faceoff's own tools (data first, as planned) | P3 |
| C5 | App + Pro subscription | Site; invited beta for Live Edge | Needs the user system (security checklist first: docs/security/README.md "Before the user system ships"), Terms and Privacy updates, payments | P3 |
| C6 | Social distribution on X | Discord alerts only | An X account posting the C1 cards and C2 sims for big matches. Posting by API costs money on X; start by hand | P3 |
| C7 | A verifiable pick record (RotoBot has none) | The ledger already is one: every call pre-registered and hash-chained | Lead with it: "every call timestamped before the match, none deleted", with the CLV from B2. This is Faceoff's advantage over RotoBot | P1 |

### D. Launch and distribution (owner's teardown notes, 2026-11-09)

Owner decisions so far: a paid tier like RotoBot Pro is planned; an AI agent will post on X later,
not now.

| RotoBot mechanic | Faceoff version | When |
|---|---|---|
| One fixed card format in every post | C1: model % · market needs % · sim %, the same layout everywhere (site, Discord, X) | with C1 |
| Free sims for weeks, then a pinned post that moves them to the paid tier | Free sim cards and replays before launch; the paid tier launches with a pinned post | at C5 |
| Sim output as content ("the most typical game") | C2 as a **typical-series replay**: the most likely veto, the map sequence, the series-score spread (Faceoff computes all three) | with C2 |
| Creator codes (free-week codes per creator) | Trackable free-trial codes per creator, decided on the server | at C5 |
| Category bio ("Home of the original sims") | A one-line claim, e.g. "The CS2 sims, every call on record" | at C6 |
| Always-on match-day presence | The X agent posts cards and results while matches run | at C6 |

**Never:**
- Highlight a best week or a best slice. RotoBot's featured week (+57.6u) is larger than its whole
  season (+36.3u), so the rest lost money. Faceoff shows the full record, losing runs included,
  every time; any graphic of results covers a stated, whole period.
- Self-published record graphics without a pick list: link every result graphic to the ledger.
- A black-box method: publish what the model uses and how it is tested.
- "10,000 sims" as proof: precision is not accuracy; the proof is calibration and CLV.
- Prices that change monthly and promo codes no one can verify.

Caution on the teardown: its "65% favourite drops to 51.4% after the veto" example comes from a
source whose numbers are unverified, and Faceoff's own held-out test found the per-map signal adds
nothing to the series winner (`w_veto` 0). Map-by-map simulation is for props and the replay, not a
claim of sharper winner picks.

## Wording

Faceoff's standing rule for the site is "gaps in markets, do your own research": no bet / lock /
pick wording and no trade buttons. RotoBot uses "Best Plays" and parlays. Any change to that rule
is the owner's call (C1, C3, C6 are written to fit the current rule).

## Order of work

1. **P1, shipped 2026-11-09:** A1 (correlated maps in the published distribution), B2 (CLV in
   the ledger), B4 + C7 (publish the record and calibration plainly on the Stats page). New live
   ledger entries also record direct Map 1 / Map 2 calls for forward evidence; older map rows
   remain explicitly derived from their series calls.
2. **P2, next:** A2 the simulator (the foundation for C1, C2 and every prop), then C1 cards,
   A3 rating uncertainty, A4 / A5 map and veto work, B3 thresholds from logged lines.
3. **P3, later / decisions:** A6 pool changes, A7 player data, C3 props on the site, C4 chat,
   C5 Pro, C6 X.

Each model change goes through the champion / challenger gate; nothing ships on argument alone.

## Decisions for the owner

1. P1 (A1, B2, B4 / C7): approved and shipped 2026-11-09.
2. Build the simulator (A2)? It is the largest piece and unlocks the card and the sim content.
3. Keep "do your own research" wording, or move toward RotoBot-style plays for a paid tier?
4. An X account for sim cards (by hand at first)?
5. Licensed data: email GRID (template in props-round-data-sources-2026-11-09.md) and get an
   OddsPapi key for Pinnacle closes (props-odds-sources-2026-11-09.md).
