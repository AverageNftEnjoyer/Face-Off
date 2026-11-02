# Live Edge, Sub-prompt G (amended): the public Market tab

Owner decision (Jack, 2026-11-02; `plan.md` amendment, HANDOFF 1A): Polymarket prices are shown to
**every visitor** in a "Market" tab on a matchup, not behind the beta key. First use: the IEM event
Polymarket lists about two weeks ahead; the tab lights up by itself once `market_map` maps a match.
The engine behind it: `d-engine.md`.

## Where it appears

On a matchup whose page match has a mapped Polymarket market, as a fifth tab after Overview,
Analytics, Head-to-head and Veto simulation:
- Home's matchup court when it shows a scheduled match (the featured match);
- a match page (`#m-<id>`), which is also where a tournament's matches open.

A simulated pair (no scheduled match) never has it. A match drops out of the index once it is finished.

## Data: nothing priced is in the page

- **`DATA.mkt`** (`viewer/build_viewer.py market_index`): `{o: engine origin or "", m: {page match id:
  {k: match_key, ev: Polymarket event slug, n: [series, map1, ...]}}}`. The Vercel build reads
  `market_map`'s mapped rows for upcoming and in-play matches with its read-only `DATABASE_URL`
  (`queries.market_site_index`) and joins them to the page's matches by the ledger's `match_key`
  (`ledger_contract.bundle_match_keys`, the identity `market_map` is keyed by). Identity only, never a
  price or a token. Growth: per upcoming mapped match, ~100 bytes each, bounded by market_map's 14-day
  horizon (~150 matches, ~15 KB at most today); measured 670 bytes for 7 matches. Neon unreachable,
  the table missing or `FACEOFF_MARKET_INDEX=off`: an empty index, the tab hidden, the build passes.
- **Prices** are fetched from the engine, `GET <DATA.mkt.o>/v1/m/<match_key>`, never inlined and never a
  lazy file: they change every few seconds and grow with time (CLAUDE.md, Build for scale). The origin
  comes from the Vercel env `FACEOFF_LIVE_ORIGIN` (only `https://live.faceoffcs.com`, or a localhost port
  in a local build), and the build adds it to the page's CSP `connect-src`; `checks/page_smoke.py`
  approves it (`ALLOWED_ORIGINS`) and checks `DATA.mkt`'s shape.
- **When it fetches** (template `mktLoad` / `mktSnap` / `mktTick`): never at first paint. Opening the tab
  fetches its match (unless the last answer is under 5 s old); while the tab stays on screen and the
  page is visible it asks again every 5 s from 15 minutes before the start through play, and every 2 minutes before that;
  nothing while the page is hidden or after the tab is left. `credentials: "omit"`,
  `referrerPolicy: "no-referrer"`. One reader, `mktSnap`: the snapshot, `null` (no origin, a failed
  fetch, the engine holds no such match) or `undefined` (on its way). A failed first fetch is not retried
  in the visit; a failed refresh keeps the last prices, which then age into "stale".

## What the tab shows

Per market, the series first, then each map, in the page's team order (the engine's sides are named by
Faceoff team and turned to the page's order; a pair that matches neither order gets no model figure):
- **price**: Polymarket's best ask **including its taker fee** (the market's `feeSchedule`), as a chance;
- under it: the ask before the fee, the best bid, the spread and the dollars offered within 2 cents of
  the ask;
- **updated N s ago** (the engine's age plus the time since the answer came) and **stale** when that is
  older than the tier's cadence + 30 s, or when the engine says its polls are failing ("Prices are not
  updating right now");
- a decided map: "Market closed (decided)";
- on the series market only: **the model's published chance** for the match (`pFor(pred, bo)`, the number
  the court shows) and **the gap** (model minus market, in points). Map markets carry no model figure:
  the research's flat-map rule is not a published number, so it is not shown.
- **in play** (from the scheduled start): live prices, and the model's number labelled "pre-match, not
  comparable in play", with no gap (plan section 3: a pre-match model against a live market makes fake
  gaps).

Fixed lines under it: how the price is computed; "On past S/A-tier matches Polymarket's last pre-match
price was more accurate than this model (log loss 0.6015 against 0.6243; lower is better), so a gap
between the two is not a signal" (`docs/research/lookback-model-vs-polymarket-2026-10-26.md`); what the
model figure is; "Prices from Polymarket; Faceoff is not affiliated with Polymarket" with the
international platform's restrictions and a plain link to the Polymarket event page (`extHref(..., "pm")`,
`polymarket.com` only, never an order or a referral); "1-800-GAMBLER or ncpgambling.org".

No states: "Loading market prices…", and "Market prices aren't available for this match yet" for no
engine origin, the engine down, an unknown match or an empty answer.

**Wording** (HANDOFF section 1, binding): "gaps between the model and the market", "do your own
research"; never bet, lock, pick, guaranteed or +EV; no trade buttons, no affiliate links, no pre-filled
orders. **UI**: the tab bar's own style, a plain grid with hairlines, no pills or hover boxes; on a phone
(container under 560 px) each market's name sits over its two prices.

## Legal text (applied 2026-11-02)

Terms: Section 3 (Market Data for adults), 5 rewritten (the Market tab shown to all; never accepting,
placing or routing wagers or orders; no trade buttons, affiliate links or pre-filled orders; information,
not advice; the look-back result; age; restrictions, Polymarket's international platform close-only in
the US, UK and others; responsible-gambling help), 5A (beta stays for future gated features), 6 (Market
Data accuracy, refresh and stale marks, fee-adjusted prices), 11 (attribution, no affiliation), 23 (may
limit by location). Privacy Policy: Section 1, 2 (the live price server at live.faceoffcs.com on AWS
Lightsail: what it receives, that it keeps the IP in memory for about two minutes and logs no visitors),
4, 6 (AWS as a provider), 8 (retention), 12. Both effective November 2, 2026; `TOS_VERSION` "2026-11-02"
(every visitor sees the Agree bar again). Polymarket's permission is **not** claimed: the text gives
attribution and says Faceoff is not affiliated (`terms-draft.md`).

## Verified (2026-11-02, no real bundle in the sandbox)

- `node --check` on the template's scripts.
- The tab's own code (cut from `viewer/template.html`) run in node on fake snapshots: no-origin no-data
  state with no fetch, exactly one fetch while loading, the flipped orientation, the gap sign and value,
  a closed map, fresh vs stale, in play (model labelled, no gap), polls failing, a side with no offer, an
  unknown pair (no model figure), and no banned word in the output.
- A browser harness (the template's CSS and the tab's JS) against the engine running locally with live
  IEM Beijing books, over real CORS: three initial fetches (one 404 shown as the no-data state), two
  refreshes in 36 s for the in-play match; screenshots at 1440 px and 393 px.
- `build_viewer.market_index` / `live_origin` / `csp_meta` / `market_rows` (local Postgres as the
  reader role; unreachable database: empty, build continues) and `page_smoke`'s `DATA.mkt` rule.
