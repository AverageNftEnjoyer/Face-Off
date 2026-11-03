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
  fetches its match (unless the last answer is under 5 s old), that market's chart points (`/v1/h`, again every
  5 minutes) and the other matches' prices (`/v1/board`, every 30 s); while the tab stays on screen and the
  page is visible it asks again every 5 s from 15 minutes before the start through play, and every 2 minutes before that;
  nothing while the page is hidden or after the tab is left. `credentials: "omit"`,
  `referrerPolicy: "no-referrer"`. One reader, `mktSnap`: the snapshot, `null` (no origin, a failed
  fetch, the engine holds no such match) or `undefined` (on its way). A failed first fetch is not retried
  in the visit; a failed refresh keeps the last prices, which then age into "stale".

## What the tab shows (rebuilt 2026-11-03)

Owner decision (Jack, 2026-11-03): charts and plays, little text, like Polymarket's own page.

- **The two prices**, large, in team colours: each team's best ask with its fee, and its move over the chosen range.
- **Series / Map n, and 1H / 6H / 1D / All**.
- **The chart**: both teams' market price, right-hand axis, dotted grid, a live dot at the end of each line. The model's
  chance is a thin dashed line for the team with the better model EV, up to the start only. Scrub with the pointer, a
  finger or the arrow keys.
- **One line of stats**: volume, spread, updated (stale marked).
- **Plays** on this match, and **plays on other matches** (starting within 24 h, or in play; five at most; a row opens that
  match on this tab). Series market only.
- **Two short lines**: what the numbers are and that none is proven; attribution, the event link, restrictions, 18+, help.

**Plays come from two places, never from a pre-match number against a live price:**

- **Model EV, before the start only**: the model's published series chance / the best ask with its fee - 1. A play needs **+5% or
  more and a price below the model's likely range** (plan section 1: a gap wider than the model's uncertainty). Where two numbers
  differ, one side is always above zero, so EV alone is no play; anything else shows "Pass". None on a price under 3 or over 97 cents. A team at 99 cents in play says nothing about the other team's value, so once a match starts
  there is no model EV at all.
- **Cases**: rules tested on past matches, showing what the rule returned there, after the fee and before the spread. All
  have forward tests running; none is proven.

| Case | When | Past return | n | Source |
|---|---|---|---|---|
| A, won map 1 | BO3, T1 + 5 to 15 min, the map-1 winner near its baseline | +5.4% | 718 | `after-map-1`, baseline row |
| B, dipped in map 2 | BO3, to T1 + 70 min, 10+ points below the baseline, not below 50 cents | +7.7% | 387 | `after-map-1`, "drop of 10" (the row has no 50-cent floor; the rule does) |
| U, underdog | before the start, market under 50 cents, model 5+ points above it | +5.1% | 280 | `lookback`, 5-point row: (+0.026 - fee 0.0106) / 0.303; its interval includes zero |

T1, the baseline and A / B are worked out by the engine from the map 1 and series prices (`live_state.case_for`). Favourites
at 0.80-0.90 (rule S1) are not a case: the study found they do not hold at S/A organisers, which is all the site tracks.

**UI**: the tab bar's own flat underlines, no pills or hover boxes. Green and red carry a sign, so never colour alone.

## Discord alerts (Sub-prompt K, owner decision 2026-11-03)

One channel, one webhook, nothing stored per reader (Jack chose Discord over the Telegram of HANDOFF 1A). The engine posts a play the moment it qualifies
(`engine/live_alerts.py`; a pass every 15 s, from memory): **model** EV of +5% or more with the price below the model's range,
within 3 h of the start, and case **B** in play. Case A is off, because every BO3 has a map-1 winner. Both need a published call
(`mkt-calls.json`, written by the site build, re-read every 10 minutes, so alerts and page agree), a spread of 3 cents or less
and $500 offered within 2 cents. One post per match, team and rule, ever; 12 an hour at most; logged in `edge_alerts` first,
so a restart never repeats one. Settings: `FACEOFF_ALERT_MIN_EV`, `_WINDOW_H`, `_MAX_SPREAD`, `_MIN_DEPTH`, `_RULES`.
The secret `FACEOFF_DISCORD_WEBHOOK` lives in `/etc/faceoff/engine.env`; without it nothing posts. Whoever holds that URL can
post to the channel: never in the repo, a chat or a log; if it leaks, delete the webhook in Discord and make a new one.
Filling `edge_alerts.outcome` is not built yet.

## Legal text (applied 2026-11-02; EV 2026-11-03)

2026-11-03: Terms Section 5 describes the chart, EV and the list, and no longer says a gap is "not a measure of
value": an EV figure is arithmetic that assumes the model is right. Privacy Policy Section 2 names the new requests.
Effective November 3, 2026; `TOS_VERSION` "2026-11-03". Earlier text:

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
