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

- **The ticket** (redone 2026-11-10, Jack: less text, easier to read): a plain table, one row per team with a bar in its
  chart colour: Price (its best ask with its fee), Change over the chosen range, Our chance (the rating's estimate, else
  the page's chance before the start) with its range under it, and Rating (the word and points, then one short line:
  the reason on a Pass; EV, the "up to" price and the stake guide on Green and Monitor). Map markets show "Series only".
  The market's mid is not shown (it read as a second price). Header tooltips say what Price and each rating mean. Phones:
  name, price and change, then Our chance and Rating with small labels. On desktop the tab fits the panel; the chart
  takes the height left.
- **Toolbar** over the chart: Series / Map n on the left, 1H / 6H / 1D / All on the right (6H when the match is in play).
- **The chart**: both teams' market price on a faint solid grid, right-hand axis with each line's last price as a tag in
  its colour, a live dot at the end of each line. Our chance is a thin dashed line, up to the start only, at the same
  number the ticket shows. Scrub with the pointer, a finger or the arrow keys.
- **Map results** (2026-11-10): on the series chart, a blip on the winner's line where each map ended, tagged "Map 1 ·
  FUT". The end and the winner come from that map's own winner market (`/v1/h` of `map<n>`, fetched while the tab is
  open once the match has started), by the engine's rule (`live_state._trigger`: two points in a row at 95 cents or
  more, from 15 minutes after the start); the page's map list adds the map's name and score. Hovering it shows each
  team's series price ten minutes before and five after. Nothing else is marked: the engine has no score feed and no
  trades, so a move inside a map or before the start has no cause we can show.
- **Status line** under the chart: the situation, volume, spread, updated (stale marked), and "Prices: Polymarket"
  (no link; the tab links to no market site).
- **Plays on other matches**, beside the chart: from the engine's board, green first, then amber (Monitor) at +2 points or
  more; starting within 24 h, or in play; five at most (four on desktop); a row opens that match on this tab. Series
  market only.
- No small print in the tab (removed 2026-11-10, Jack): the Terms carry the caveats, restrictions, 18+ and help line.

**Ratings (owner decision 2026-11-04; rules, numbers and caveats in `docs/research/ev-program-2026-11-04.md`).** The engine works them out
(`engine/live_ev.py`, `engine/ev_table.json`) and the tab only shows them, so the page and the alerts cannot disagree. Every match gets one. The engine's values stay `green` / `amber` / `red`; readers see Green, Monitor (since
2026-11-10, Jack) and Pass, on the page and in Discord:

| Word | Means | The tab shows |
|---|---|---|
| **Green** | the ask with its fee is at or under the low end of the range (still unproven) | estimate, range, points, EV, "up to X at this moment", stake guide |
| **Monitor** (engine: amber) | at or under the estimate only: the range includes a loss | the same |
| **Pass** (red) | neither, or above 90 cents or under 15 cents, or a one-sided or stale book | the reason, and the estimate when there is one |

No estimate (a BO1 or BO5 once started, a one-sided book, an engine without ratings) says so; a match is never blank. A started BO3 in no
known situation uses the market's own price, no range, always Pass. Situations are read from live prices only (`live_state.case_for`). The
"up to" is `limit_now`: the highest price with its fee worth paying at this quote, redone every poll, limits untested.
The stake guide is a share of a bank, never an amount.

`/v1/m`: `markets[series].a.rate` and `.b.rate`: `{rating, estimate, low, high, points, ev, limit_now, net, stake, reason, quality}`, and
`sit: {key, label, team}`, `table_version`. `/v1/board`: `best`: the word only on red, the better side's block on green or amber.

The dashed model line stays on the chart up to the start, for the team with more points after costs.

**UI**: the tab bar's own flat underlines, no pills or hover boxes. Colour always comes with the word.

## Results posts (owner decision 2026-11-07; confirmation rule 2026-11-11; settlement first 2026-11-13)

**Since 2026-11-13** (owner: posts waited hours for our data, which lands only with a refresh): the engine posts as soon
as Polymarket has **settled** the series market (`live_alerts.settled_result`), and checks the post against our own
result once it is in (`live_alerts.check_post`):

- Polymarket's settlement alone is enough to post (never a live price; the 99c rule stays gone). Our result, when it is
  already in and names the other winner, holds the post (logged, retried each cycle).
- Map score: from Polymarket's settled map markets, read from map 1 up to the first one not settled (a map 3 market
  still open never holds a 2-0), else from our maps; when both give a score and they differ, no score.
- Once our result is in: the same winner closes the match; the other winner gets one `⚠️ CORRECTION` naming our
  data's winner and score (`edge_alerts` rule `correction`). Checked each database cycle up to 48 h after the start.
- **Short text (owner, 2026-11-26)**: no source line, the call on one short line, the two prices alone (no line when
  the price failed its checks):

      ✅ HIT | PGL Major Singapore 2026: PARIVISION 1-0 FaZe Clan
      Called PARIVISION 1-0 (58%) · exact score
      PARIVISION 61.5¢, FaZe Clan 38.5¢
      <https://faceoffcs.com/#m-...>

- **Play grades (owner, 2026-11-26)**: right after a match's results post, each Green / Monitor play posted on that
  match gets its own short post, graded by the same series winner (`live_alerts.play_grades`), with no call text:

      ✅ HIT | Green: Chinggis Warriors at 18.7¢ vs BC.Game Esports
      Chinggis Warriors won 2-1.
      <https://faceoffcs.com/#m-...>

  Logged first in `edge_alerts` (rule `playresult`: the play's side, estimate and price, gap won minus price), once
  per play ever, inside the same 30-an-hour cap (a match waits a cycle when its result and grades do not all fit) and
  `FACEOFF_ALERT_RESULTS=off`. When the match's result is corrected, a grade that named the other result gets one
  `⚠️ CORRECTION` (rule `playcorrection`). Neither is a play (`live_alerts.NOT_PLAYS`, `plays_record.NOT_PLAYS`).

The rule below (2026-11-11) held every post until both sources agreed; it is kept for the record (its example is the
text of the time; the short text above replaced it on 2026-11-26).

When a mapped match's result is **confirmed by two sources**, the engine posts it to the same Discord channel
(`live_alerts.confirm_result`, `live_alerts.result_message`, `live_engine.results_pass` in the database cycle):

    ✅ HIT | BLAST Rivals Fall 2026: Team Vitality 2-0 Team Falcons
    Faceoff called Team Vitality 2-0 (65.5% to win). Exact score.
    Polymarket before the start (mid, 04:12 UTC): Team Vitality 67.5¢, Team Falcons 32.5¢.
    Confirmed by Polymarket's settlement and our match data.

Why (2026-11-11): the old rule read a best bid at 99c on 3 polls (15 s) as the result and the map markets' last price
(95c) as map winners. At 11:19 UTC MOUZ's series bid touched 99c with map 2 at 95.5c; G2 came back and won 2-1, but the
post said "MOUZ 2-0". The same rule had posted Vitality vs Falcons 17 minutes before Polymarket settled it.

- **Confirmed**: (1) Polymarket's settlement: the series market closed, `umaResolutionStatus` resolved, one outcome at 1
  (Gamma `/markets?closed=true`; the winning token by its index in `clobTokenIds`, never by name, so the side cannot be
  inverted); (2) our own result: Neon `series` (the two teams, dated within a day of the start; two such series =
  ambiguous = not confirmed) written by every refresh's `db/pgsync.py`. Same winner, or nothing is posted. Never a live
  price, never one source. Not confirmed yet: no post, a log line with the reason when it changes, tried again on the next
  database cycle (10 min while matches are near, else hourly) for up to 48 h after the start. Our data lands with the next
  refresh, so a post can come hours after the match.
- **Map score**: stated only when Polymarket's SETTLED map markets and our maps give the same score. A mapped map market
  not settled yet holds the post; resolved 50 / 50 is a map that was not played. A BO3 at 1-1 after two settled maps
  with no map-3 market is 2-1 (the series settled). When the map markets cannot tell (not mapped) or our maps are
  missing, the post says "beat" without a score; when the two scores differ, nothing is posted.
- **Call**: the pick and predicted series score the page published, read from `mkt-calls.json` and kept by the engine for 3
  days after the file stops listing the match (it drops a match once finished). After a restart that lost it, the post
  says "Faceoff's call is on the match page." (never "no call"). HIT / MISS / RESULT and "Exact score" as before.
- **Price before the start** (`live_alerts.pre_start_price`), the one rule: the start is Polymarket's current
  `gameStartTime` (Polymarket clears the book there; it can move after the mapping was written), else the mapped start.
  Each side's last book the engine stored (`market_prices` source `book`) within 15 min before it; each side's mid
  (bid + ask) / 2; the two mids sum to 1 within 2 points; normalised (a = mid_a / (mid_a + mid_b), b = 1 - a); and
  within 3 points of Polymarket's chart (`history`) for side a when it has a point in the same window. Any check failing:
  no price line (until 2026-11-26: "No checked Polymarket price before the start.").
- **Corrections**: when a later confirmed result names the other winner than an earlier `result` post (the pre-2026-11-11
  rule), one `⚠️ CORRECTION` post names the earlier claim, the confirmed result and the call's real HIT / MISS (`edge_alerts`
  rule `correction`). A post whose winner was right but whose score was wrong cannot be detected (old rows hold no score).
- One post per match (`edge_alerts`, rule `result`, logged first); at most 30 an hour; `FACEOFF_ALERT_RESULTS=off` stops them.
- **Guard**: `python checks/engine_posts.py` replays four BLAST Rivals Fall 2026 matches' real rows and fails on any
  difference; `--db` audits the recorded posts in Neon (read only).

## Discord alerts (Sub-prompt K; rules replaced 2026-11-04)

One channel, one webhook, nothing stored per reader (Jack chose Discord over the Telegram of HANDOFF 1A). `engine/live_alerts.py`, a pass
every 15 s, from memory, reading the snapshot's own rating:

- **Posts** green, and amber at **+2 points or more after costs** on the central estimate. Old rules (model +5%, case B, past returns) are gone.
- **The price must be real**: not stale, a spread of 3 cents or less, $500 offered within 2 cents; before the start, within 3 h of it.
- **The price posted** is the best ask of the side you would buy plus Polymarket's taker fee (the rating's `net`), so it
  reads higher than Polymarket's chart (a mid or last trade); since 2026-11-26 the ask and the fee are no longer shown apart.
  `edge_alerts.market_price` and the alert's own `ev_moments` row record the same book; `checks/engine_posts.py --db`
  compares them with the stored books around the post.
- **One post per match, team and situation, ever**: a rating that flips and flips back does not post again. 12 an hour at most. Logged in
  `edge_alerts` first, so a restart never repeats one (`rule` is the situation).
- **Copy** (plain words since 2026-11-26, Jack: "a human-to-understand quick prompt of why it's a good buy"): four short lines, a circle
  and the colour word only on green or amber (Green / Monitor), never bet, lock, pick, trade, guaranteed or wager:
  1. the colour, the team, "to beat" the opponent, the price;
  2. **Why**: our estimate against the price ("we give them 25% to win, the market only 18.7%"); in play the situation first, named
     for its team (`_situation`, from the engine's own situation key and label); before the start up to two facts in the team's favour
     from the published call (`mkt-calls.json` `why`, `market_index.call_reasons`: the opponent's stand-in or missing IGL, last-5 form,
     30-day results above the rating's expectation, a head-to-head lead, a BO3 veto map where they are favoured, the stronger rating),
     else the model's own pre-match chance when it is above the price;
  3. **Decision**: the limit price (`limit_now`, "right now"), worded apart: Green "clear value up to X. Above that, skip."; Monitor
     "worth watching, a small edge that could still be wrong. Value only up to X right now; above that, skip.";
  4. the start, "Unproven, do your own research · 18+" and the link. The range, EV, points, spread and depth and the stake guide are
     not in the post (the Market tab still shows them).

  ```
  🟡 Monitor · Chinggis Warriors to beat BC.Game Esports · 18.7¢
  Why: we give them 25% to win, the market only 18.7%. Won 4 of their last 5 series (BC.Game Esports: 2 of 5).
  Decision: worth watching, a small edge that could still be wrong. Value only up to 24.9¢ right now; above that, skip.
  Starts in 2h 59m · Unproven, do your own research · 18+ · <https://faceoffcs.com/#m-...>

  🟢 Green · FURIA to beat Team Liquid · 81.6¢
  Why: FURIA won map 1 as the underdog. We give them 85% to win from here, the market only 81.6%.
  Decision: clear value up to 83.8¢ right now. Above that, skip.
  In play · Unproven, do your own research · 18+ · <https://faceoffcs.com/#m-...>
  ```

  The amber-then-green note reads "🟢 Now Green · <team> to beat <opponent> · <price>", "Same play as posted earlier, now clear
  value: ..." with its limit, then the tag and the link.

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
