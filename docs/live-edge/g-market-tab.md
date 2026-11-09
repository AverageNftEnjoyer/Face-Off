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

Owner decision (Jack, 2026-11-03): charts and plays, little text, like Polymarket's own page. Ratings replaced the plays' model EV and
past-return cases on 2026-11-04.

- **The ticket** (compact since 2026-11-09): one line per team, in team colours: its best ask with its fee, its move over
  the chosen range, "Model x% · Market y%" (the rating's estimate, else the page's chance before the start; the market's
  mid), and the rating word with points and EV, then one short line: why, the range, the "up to" price and stake guide.
  Map markets show "Series only" for the rating. On desktop the whole tab fits the panel without scrolling; the chart
  takes the height left.
- **Series / Map n, and 1H / 6H / 1D / All**, on one row with the stats and a small inline early-price / not-updating note.
- **The chart**: both teams' market price, right-hand axis, dotted grid, a live dot at the end of each line. The model's
  chance is a thin dashed line, up to the start only. Scrub with the pointer, a
  finger or the arrow keys.
  The axis zooms to the data with padding, each line's last price is marked on it, and the model line is labelled
  with its team.
- **Stats**: volume, spread, updated (stale marked), on the selector row.
- **Plays on other matches**, beside the chart: from the engine's board, green first, then amber at +2 points or more;
  starting within 24 h, or in play; five at most (four on desktop); a row opens that match on this tab. Series market only.
- **Two short lines**: estimates, not proven, limits untested, do your own research, the stake guide's day caps; attribution, the
  event link, restrictions, 18+, help.

**Ratings (owner decision 2026-11-04; rules, numbers and caveats in `docs/research/ev-program-2026-11-04.md`).** The engine works them out
(`engine/live_ev.py`, `engine/ev_table.json`) and the tab only shows them, so the page and the alerts cannot disagree. Every match gets one:

| Word | Means | The tab shows |
|---|---|---|
| **Green** | the ask with its fee is at or under the low end of the range (still unproven) | estimate, range, points, EV, "up to X at this moment", stake guide |
| **Amber** | at or under the estimate only: the range includes a loss | the same |
| **Pass** (red) | neither, or above 90 cents or under 15 cents, or a one-sided or stale book | the reason, and the estimate when there is one |

No estimate (a BO1 or BO5 once started, a one-sided book, an engine without ratings) says so; a match is never blank. A started BO3 in no
known situation uses the market's own price, no range, always Pass. Situations are read from live prices only (`live_state.case_for`). The
"up to" is `limit_now`: the highest price with its fee worth paying at this quote, redone every poll, limits untested.
The stake guide is a share of a bank, never an amount.

`/v1/m`: `markets[series].a.rate` and `.b.rate`: `{rating, estimate, low, high, points, ev, limit_now, net, stake, reason, quality}`, and
`sit: {key, label, team}`, `table_version`. `/v1/board`: `best`: the word only on red, the better side's block on green or amber.

The dashed model line stays on the chart up to the start, for the team with more points after costs.

**UI**: the tab bar's own flat underlines, no pills or hover boxes. Colour always comes with the word.

## Results posts (owner decision 2026-11-07)

When a mapped match's series market settles, the engine posts its result to the same Discord channel
(`live_state.results`, `live_alerts.result_message`, the rate pass every 15 s):

    ✅ HIT | IEM Beijing 2026: The MongolZ 2-0 Natus Vincere
    Faceoff called The MongolZ 2-0 (63.4% to win). Exact score.
    Polymarket before the start: The MongolZ 58.0¢, Natus Vincere 42.0¢.

- **Settled**: one side's best bid at 99 cents or more on 3 polls in a row after the scheduled start (15 s while hot); after
  a restart, a market whose book is gone and whose last chart price is 99 cents or more. Never before the start.
- **Map score**: from Polymarket's map-winner markets (last price 95 cents or more); a BO3 at 1-1 after two maps is 2-1 (there is
  no map 3 market); otherwise the post says "beat" without a score.
- **Call**: the pick and predicted series score the page published, read from `mkt-calls.json` (`score`, from
  `build_viewer.predicted_score`, the template's `scoreSet` + `predictedIdx` rule). HIT when the pick won, MISS when not, RESULT
  when the site had no call. "Exact score" when the pick won with the predicted score.
- **Price before the start**: each team's last chart price before the scheduled start (a traded or mid price).
- One post per match (`edge_alerts`, rule `result`, logged first); at most 30 an hour; `FACEOFF_ALERT_RESULTS=off` stops them.
  Matches are followed to 6 hours after the scheduled start (`IN_PLAY`), so a late start or overtime still gets its post.

## Discord alerts (Sub-prompt K; rules replaced 2026-11-04)

One channel, one webhook, nothing stored per reader (Jack chose Discord over the Telegram of HANDOFF 1A). `engine/live_alerts.py`, a pass
every 15 s, from memory, reading the snapshot's own rating:

- **Posts** green, and amber at **+2 points or more after costs** on the central estimate. Old rules (model +5%, case B, past returns) are gone.
- **The price must be real**: not stale, a spread of 3 cents or less, $500 offered within 2 cents; before the start, within 3 h of it.
- **One post per match, team and situation, ever**: a rating that flips and flips back does not post again. 12 an hour at most. Logged in
  `edge_alerts` first, so a restart never repeats one (`rule` is the situation).
- **Copy** leads with points and range, EV second; a circle and the colour word only on green or amber; "at this moment", limits untested,
  not proven, do your own research, 18+. Never bet, lock, pick, guaranteed or wager.

Settings: `FACEOFF_ALERT_RULES` (default `green,amber`; `none` posts nothing), `_WINDOW_H`, `_MAX_SPREAD`, `_MIN_DEPTH`. The published calls
(`mkt-calls.json`) feed the pre-match estimate and are read every 10 minutes **whether or not a webhook is set**; no call means no model
input, not an error. The secret `FACEOFF_DISCORD_WEBHOOK` lives in `/etc/faceoff/engine.env`; without it nothing posts. Whoever holds that
URL can post to the channel: never in the repo, a chat or a log; if it leaks, delete the webhook in Discord and make a new one.
Filling `edge_alerts.outcome` is not built yet.

## Legal text (applied 2026-11-02; EV 2026-11-03; ratings 2026-11-04)

2026-11-04: Terms Section 5 describes exactly what ships: the ratings, estimates and ranges, points, EV, the "up to" price and stake guide,
how they are worked out, the alert rules, that all of it including green is unproven and that limits are untested. Privacy Policy
Section 2 names the ratings record (`ev_moments`, nothing about visitors) and the board's ratings, and two sentences that had drifted into
the Discord paragraph are back under live prices. Effective November 4, 2026; `TOS_VERSION` "2026-11-04".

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
