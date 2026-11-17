# Faceoff Live Edge — Master Plan Prompt (sub-prompts + phases)

## 1. What we are building

- A live edge system for Faceoff Analytics. Pre-match market comparison first, in-play second. The ledger judges everything. Nothing user-facing until its gate passes.
- The system detects when the model disagrees with the Polymarket price by more than the model's measured uncertainty, and raises an edge alert for review. An alert is "look into it", never an auto-play.
- Non-goals for this entire plan: no auto-betting, no order placement, no trade buttons, no parlay construction, no public +EV display until the owner lifts the beta gate, no HLTV scorebot scraping, no live polling of Liquipedia.

## 2. Architecture (the shape every sub-prompt shares)

- Live engine: one small always-on Python process on a cheap host (about $5 a month). It polls live match state every 10 to 30 seconds while a tracked match is on, and idles otherwise. It subscribes to Polymarket's real-time price stream for mapped CS2 markets. It runs the existing predictor in memory, plus an in-play adjustment once that exists.
- Storage: the engine writes only changes (deltas) to Neon, small rows, never files, never full-table rewrites. It serves a small live JSON or server-sent-events endpoint.
- Site: reads that endpoint live. The page stops needing a Vercel rebuild to show a new score or price. Rebuilds go back to being for slow-changing things only.
- GitHub Actions keeps the batch work it is good at: daily refresh, B-tier collection, ledger, calibration, site rebuilds. Fewer runs than now, since live updates no longer go through it.
- Cost guardrails: host about $5 a month, Neon inside the $20 cap (spend is checked nightly). The engine never repeats the October 2026 egress lesson: no full-table reads on a loop.

## 3. Global constraints (every sub-prompt inherits these, no exceptions)

- Branch-only work, no merge, no deploy. The owner merges. Each sub-prompt is one agent session with its own branch.
- Ledger rules: append-only plus hash chain untouched. Market prices go in NEW columns beside the published call. Model calls are never overwritten. Alert outcomes are logged in the ledger.
- No rule ships from one tournament's sample. A pattern seen in three matches is a hypothesis to test on full ledger history, never a rule to build on.
- Uncertainty band is measured from ledger calibration (model error against the market over time). Never a fixed number.
- The live model must be in-play adjusted: map score first, then current-map round differential, then the matchup for maps still to come. Never compare a stale pre-match model to a live market. That comparison manufactures fake edges on every map-1 loss.
- Market price means best ask net of fees, with a liquidity floor (tight spread). Thin quotes are excluded from edge stats, not averaged in.
- Alerts are a review queue. Every alert and its outcome is logged, and alert precision (what fraction were real edges) is validated before any threshold is trusted.
- Edge alert, not hedge. No position is held, so nothing is being protected. The name matters because it keeps the design honest.
- Beta-only: any +EV display is visible to beta-allowlisted users only, enforced server-side, never hidden in the UI alone.
- Terms gate: the site's Terms (Section 5, no wagering facilitation of any kind) get rewritten and legally reviewed BEFORE any user, beta included, sees a +EV play. Beta gating limits who sees it. It does not change what the feature is.
- Governance: the owner approves each gate, owns merges, owns the beta list, owns the live feed decision, and owns lifting the beta gate. No sub-prompt decides any of those.

## 4. Phase map and gates (run in order, do not skip gates)

- Foundation (build first): F1 beta gating infrastructure plus Terms draft, then F2 market mapping, then F3 ledger extension, then F4 engine skeleton.
- Phase 1 (pre-match edge): P1 price poller, then P2 market scoring, then GATE: the ledger must prove the model beats the market, else stop, then P3 beta display.
- Phase 2 (in-play, gated on the P2 edge proof AND a live feed decision): I1 feed selection, then I2 in-play model, then I3 in-play ledger validation, then I4 in-play beta display.
- Each sub-prompt ends with a report and an acceptance check. The owner signs off before the next sub-prompt starts.

## 5. Sub-prompts

### Sub-prompt A — Beta gating infrastructure and Terms draft

- Objective: make beta-only enforcement real before anything user-facing exists.
- Deliverable: server-side beta allowlist (owner-managed list, checked on every +EV endpoint, not UI-only), plus a draft rewrite of the Terms section covering +EV display, marked clearly as a draft for owner review and legal counsel. Nothing publishes.
- Acceptance: a non-beta request to a gated endpoint is rejected server-side. The Terms draft is delivered as a document, not applied.
- Do not do: do not apply new Terms, do not expose any +EV data, do not build order placement.

### Sub-prompt B — Market mapping

- Objective: map Polymarket CS2 markets to Faceoff matches.
- Deliverable: a mapping table (market id, Faceoff match id, team-name normalization rules, market resolution rules) plus a coverage report: what fraction of upcoming matches have a liquid market.
- Acceptance: mapping covers every match in the next tournament round with a stated match or a stated reason for no match. Thin markets are flagged, not silently included.
- Do not do: do not guess mappings, do not map by team name alone where names collide, do not touch the ledger.

### Sub-prompt C — Ledger extension

- Objective: give the ledger room for market data without disturbing what exists.
- Deliverable: new columns for market price (best ask), spread, liquidity flag, and timestamp beside each published call, plus an alert log (alert time, model probability, market probability, gap, outcome). Hash chain and append-only rules intact.
- Acceptance: existing ledger verification passes unchanged. New columns populate on backfill-safe writes only.
- Do not do: do not alter existing columns, do not overwrite model calls, do not rewrite history.

### Sub-prompt D — Engine skeleton

- Objective: stand up the always-on process with no model changes.
- Deliverable: a deployable Python process on the chosen cheap host that idles when no tracked match is on, polls on a 10 to 30 second cadence while a match is on, writes only deltas to Neon, and serves a live JSON or server-sent-events endpoint. Health endpoint included.
- Acceptance: process runs 24 hours without error, idles cleanly between matches, endpoint serves current state, Neon writes are deltas only.
- Do not do: do not change predictions, do not add market logic yet, do not exceed the cost guardrails.

### Sub-prompt E — Pre-match price poller

- Objective: pull Polymarket prices for upcoming mapped matches on a light cadence.
- Deliverable: a poller inside the engine that fetches best ask and spread for mapped pre-match markets and writes them to the ledger columns from Sub-prompt C.
- Acceptance: prices land beside the correct calls with timestamps. Stale prices (older than the poll cadence plus margin) are marked stale, never presented as live.
- Do not do: do not poll at live speed pre-match, do not write to model columns, do not place orders.

### Sub-prompt F — Market scoring

- Objective: answer the only question that matters for Phase 1: does the model beat the market.
- Deliverable: closing-line value and log loss of the model against market prices, computed from the ledger over several weeks of mapped matches, split by liquidity (liquid markets only in the headline number).
- Acceptance: a written verdict with numbers. If the model does not beat the market, Phase 2 does not start and P3 does not ship. No exceptions, no re-framing a miss as a pass.
- Do not do: do not cherry-pick matches, do not include thin markets in the headline number, do not tune the model on the test set.

### Sub-prompt G — Pre-match beta display

- Objective: show the market comparison to beta users only, after the Terms gate passes.
- Deliverable: a beta-gated view reading the live endpoint that shows model probability, market price (best ask), spread, and gap, with a plain statement that the gap is measured against the model's uncertainty band.
- Acceptance: Terms rewrite approved by owner and counsel first. Server-side beta check enforced. No public route serves the view.
- Do not do: do not ship before Sub-prompt F passes and the Terms gate passes. Do not add any trade action.

### Sub-prompt H — Live feed selection

- Objective: pick the in-play data source with real numbers.
- Deliverable: a priced comparison of PandaScore and GRID for live CS2 data (what live fields each provides, free or low tier availability, cost at expected match volume), plus a recommendation.
- Acceptance: the comparison states what each feed covers (map score, round score, economy, side) and what it costs. The owner decides. No feed is integrated in this sub-prompt.
- Do not do: do not scrape HLTV scorebot, do not poll Liquipedia at live speed, do not commit to a paid feed without the owner's decision.

### Sub-prompt I — In-play model

- Objective: build the live-adjusted probability the alert depends on.
- Deliverable: an in-play model that starts from the pre-match probability and updates on map score first, then current-map round differential, then the matchup for maps still to come. Round-level inputs (economy, side) only if the chosen feed provides them.
- Acceptance: the model reproduces the base math (a 60 to 70 percent map team down 0-1 sits around 36 to 49 percent for the series, before matchup adjustments) and updates correctly on a replayed match from the ledger.
- Do not do: do not compare pre-match probabilities to live markets anywhere in this model. Do not ship the model to display before Sub-prompt J validates it.

### Sub-prompt J — In-play ledger validation

- Objective: prove the in-play model the same way Phase 1 proved the pre-match model.
- Deliverable: backtested in-play edge stats from the ledger (gap vs market at each map-score state, log loss, alert precision by state), with the uncertainty band measured from those results.
- Acceptance: a written verdict with numbers per state (up 1-0, down 0-1, tied 1-1). States with no measured edge get no alerts. The band comes from these numbers, never from a guess.
- Do not do: do not validate on one tournament, do not trust states with thin samples, do not lower the band to manufacture alerts.

### Sub-prompt K — In-play beta display and alerting

- Objective: ship the live edge alert to beta users only.
- Deliverable: a beta-gated live view plus an alert feed. An alert fires only when the live model beats the live market price by more than the measured band, on a liquid market, and it lands as a review item ("look into it") with model probability, market price, spread, and state shown.
- Acceptance: Terms gate already passed, Sub-prompt J passed, server-side beta check enforced, every alert logged with its outcome. No alert fires on a stale model or a stale price.
- Do not do: do not auto-play, do not add order placement, do not alert on thin markets, do not go public.

## 6. Out of scope for this plan (separate owner decision, never add inside a sub-prompt)

- Order placement, trade buttons, auto-trading, and parlay construction. If the owner later wants execution, that is a new plan with its own legal review, not an extension of any sub-prompt here.

## 7. How to run this plan

- Run sub-prompts in order: A, B, C, D, E, F, then G only if F and the Terms gate pass, then H, I, J, then K only if J passes.
- After each sub-prompt, report back: what was built, acceptance pass or fail with the numbers, and the next gate status. Stop at any failed gate and wait for the owner.
- The foundation comes first for a reason: mapping, ledger room, engine skeleton, and beta enforcement are what make every later phase cheap. Skipping foundation to chase the display is how the project breaks.

## 8. Sustainability and operations (applies to every sub-prompt, extends section 3)

### API discipline: never spam a provider

- Every poller and subscriber respects the provider's published rate limits. Limits are read from the provider's docs in the sub-prompt that introduces the call, not assumed.
- On a 429 or 5xx, back off exponentially and retry with jitter. Never retry in a tight loop. Three consecutive failures degrade to stale marking (section 8, failure recovery) instead of a fourth attempt.
- Prefer a websocket subscription over polling wherever the provider offers one. Where polling is the only option, poll at the slowest cadence that still meets the use case, and never poll an unchanged resource: cache the last response with a TTL and skip the request when the cache is fresh.
- Every sub-prompt that adds an outbound call states its request budget (calls per minute at peak, per match, per day). A sub-prompt with no stated budget is incomplete.

### The fat page: the live endpoint does not fix it alone

- The live endpoint serves current live state only: scores, prices, alerts, and their timestamps. It never serves history, pair stores, or event stores. A response that grows with history is a defect, same as the baked-in page was.
- The baked-in pair and event stores (about 14.5 MB on the live page) are a separate track: the payload-diet work (scoping, then sharding). This plan does not claim to fix that track, and no sub-prompt here may assume it is fixed.
- Endpoint responses are capped by design: one object per tracked match, fixed fields, no unbounded lists. If a response needs more, it pages.

### Neon: one read per change, fan out from memory

- The engine holds live state in memory. A state change causes exactly one Neon write (the delta) and, when a read is needed, exactly one Neon read. Subscribers never cause Neon reads.
- The SSE and JSON endpoint fans out from the in-memory state to all subscribers. A new subscriber gets the current snapshot from memory, not a fresh query.
- Connections go through the pooler. The engine handles compute suspend between matches: reconnect cleanly, tolerate cold start, and mark state stale while reconnecting rather than serving an error as data.
- No per-subscriber, per-poll, or per-request Neon queries anywhere in this system. A design that adds one is rejected at review, even if it works in testing.

### Failure recovery and operations

- The always-on process runs under a supervisor that restarts it on crash. A restart is automatic and needs no human.
- Health checks run continuously. If the engine dies mid-match, an alert fires to the owner (the channel is the owner's choice at deploy time) and the endpoint serves the last-known state marked stale until the engine recovers. Stale data is labeled stale, never presented as live.
- Secrets live in environment variables or the deploy host's secret store. No secret ever lands in the repo, a prompt file, or a log.
- The live endpoint rate-limits its own callers. One abusive client cannot turn the endpoint into a Neon or provider bill.
- Sub-prompt D's deliverable now includes all of the above: supervisor config, health endpoint plus alerting, stale-state fallback, and the in-memory fan-out design. Sub-prompt E's poller inherits the API discipline rules in this section.

## 9. Amendment, 2026-11-02 (owner decisions, Jack)

These supersede the 2026-10-26 decision that market prices never reach the site, and, for market
prices only, the beta-only display rule of sections 3 and 5 (Sub-prompt G):

1. **Market prices are public.** Polymarket prices for mapped matches are shown to every visitor in a
   "Market" tab on a matchup (Home's court, match pages, so a tournament's matches), beside the model's
   published chance and the gap in points, in gap language with "do your own research", the look-back
   result (the market beat the model pre-match: log loss 0.6015 vs 0.6243, so a gap is not a signal),
   attribution, no affiliation and responsible-gambling help. In play the model's number is labelled
   pre-match and not comparable, with no gap (section 3 still holds). No trade buttons, no affiliate
   links, no pre-filled orders, no alerts (section 6 still holds). Spec: `g-market-tab.md`.
2. **Freshness from an always-on engine** (Sub-prompts D and E together), on **AWS Lightsail** in
   us-east-2 (Neon's region), about $5 a month, writing to Neon: `d-engine.md`. It polls CLOB `/books`
   rather than the websocket (reasons and the request budget in `d-engine.md`).
3. **Polymarket's Terms of Use could not be read** (polymarket.com is not reachable from the build
   sandbox, and docs.polymarket.com has no legal text). Jack decided to show the data publicly anyway,
   relying on the public, keyless Gamma / CLOB API. This is an owner decision, **not a confirmed
   permission**; the site's Terms give attribution and state no affiliation, and claim nothing more.
4. The beta gate (`api/_beta.py`, `#beta`; checked through `api/oddslog_api.py` since `api/edge_api.py` was retired on 2026-11-16) stays for future gated features. The
   Sub-prompt F gate (the model must beat the market) still governs any "edge" claim and alerts; the
   public tab makes no such claim.

## 10. Amendment, 2026-11-03 (owner decision, Jack)

The public Market tab shows **expected value (EV)**: the model's chance / the price with its fee - 1, charts, and
a list of the top EV on other matches (`g-market-tab.md`). This supersedes the wording rule's ban on EV language,
and amendment 9's "the public tab makes no such claim", for that figure. It does not lift Sub-prompt F: the ledger
has not shown the model beats the market, the look-back says the market's close is more accurate, and the tab says
so beside the number. Pre-match model against a live price stays out (section 3): in play the EV is frozen at the
last price before the start. No trade buttons, affiliate links, pre-filled orders or alerts (section 6).

Same day, Jack corrected this: no model EV at all once a match starts (a team at 99 cents says nothing about the other's
value). Model EV is before the start only; in-play plays come from the tested cases A and B, showing their past return.

Also 2026-11-03: Jack starts Sub-prompt K's alerts now, on Discord instead of Telegram, ahead of the gates of sections 4 and 7 (F, J), on the plays
above (`g-market-tab.md`). Alerts are still a review item, never a trade, and every alert is logged.

2026-11-04 (Jack): per-play ratings replace all of the above plays. Every match gets a rating from its price against a limit, with no fixed
EV numbers; alerts post only at +2 points or more after costs (central estimate), or on green; the old alerts are paused; the learned model
will keep all history, no fade; green is earned on price, not on years of proof, with small stakes
(`docs/research/ev-program-2026-11-04.md`, `g-market-tab.md`). It does not lift Sub-prompt F: nothing is proven, the estimator did not
measurably beat the market's price on holdout, and the tab says estimates are not proven. In play, estimates come from the market's price and
the situation, never from a pre-match number against a live price.
