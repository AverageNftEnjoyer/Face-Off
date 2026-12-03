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
2026-11-10, Jack) and Pass on the page; Discord posts label them "🟢⚡ Live Call" and "🟡⚡ Monitor" (2026-11-29, Jack:
the bolt marks a live call, so a grade is never read as the pre-match model's call; `live_alerts.LABEL`, Discord only):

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

## Results posts (owner decision 2026-11-07; confirmation rule 2026-11-11; settlement first 2026-11-13; feed first 2026-11-27)

**Since 2026-11-27** (owner: "results must show much quicker, faster after the call finishes"). Measured on
100 Thieves 2-1 M80 (PGL Major Singapore, 2026-11-27): the last map ended about 14:57 UTC (the series book sat at
99.95c from then), Polymarket's oracle settled the series market at 15:16 (its CS2 markets resolve automatically: a
proposal, then a 15-minute liveness; map 1 ended ~12:48 and settled 13:07, map 2 ~14:02 and settled 14:19), and the
engine read Gamma only in its database cycle, every 10 minutes while a market is near (hourly when none is). So a post
came 20 to 30 minutes after the match, and later when a proposal stalled (some smaller CS2 series stay "ended" with no
proposal for a long while: of 200 recent ones, several settled 7 to 14 hours after a BO3's start). Now:

- **Polymarket's sports feed first**: Gamma embeds the market's event in `/markets`, and the event says `ended: true`,
  `live: false` and the series score (`"000-000|2-1|Bo3"`: the current map's rounds, the maps, the best-of) a few
  minutes after the last map. A finished series (the winner at best-of // 2 + 1 maps, the loser below, the best-of the
  match's own) on the **series** market's event posts the result (`polymarket.event_final`,
  `live_alerts.feed_winner`, source `ended`). It is Polymarket's match data, not a price: an in-play 99c, a 1-1 or a
  live event never posts (`checks/engine_posts.py`). The winner's token is read by index: the score's first number is
  the first outcome and `clobTokenIds[0]` (checked on 187 settled CS2 series 2026-11-24..27, all agreeing with the
  settlement), never by name. A settled map market that contradicts the feed holds the post. A 0-0 "ended" (walkover,
  cancelled, resolved 50 / 50) never posts.
- **Settlement still counts**: a settled series market (below) posts too, when the feed had nothing.
- **Watched every 30 s**: the engine's results watch (`live_engine.results_watch`, history loop, Gamma only, no Neon)
  reads the series markets in play with no post yet and wakes the database cycle once per match the moment the feed
  says it ended or the market closed; the post goes out in that cycle (the Live Call grades follow, below). Expected: about 4 to 5
  minutes after the last map (Gamma flags the event ended 3 to 4 minutes after it, plus at most 30 s), down from
  20 to 30. Seen live 2026-11-27: Rune Eaters 2-1 LPH Gaming ended ~15:48 UTC (series book at 99.95c), Gamma said
  `ended` with 2-1 between 15:51:40 and 15:52:10, together with the series market's proposal.
- **Checked twice**: a post read from the feed is checked against Polymarket's settlement while our data is not in,
  then against our data; the first naming the other winner gets the one `⚠️ CORRECTION` (and the play grades their
  `playcorrection`).
- Score: Polymarket's settled map markets, the feed's series score and our maps; when two of them differ, no score.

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

- **Play grades (owner, 2026-11-26; described 2026-11-29; Live Calls only, with map scorelines, 2026-12-03)**: each
  🟢⚡ Live Call posted on a finished match gets its own post, graded by the same series winner the results post names
  (`live_alerts.play_grades`). A 🟡⚡ Monitor gets **no grade post**, neither HIT nor MISS (owner: "never send a miss for
  just a monitor call, that's DYOR type of stuff"; posting only its hits would be cherry-picking). The plays record
  (`ledger/plays_record.py`) still grades every play, Monitors included, from `edge_alerts`. A Monitor later upgraded
  ("🟢⚡ Now a Live Call") is graded as the Live Call at the price of its upgrade note (the `upgrade:<situation>`
  row's `market_price`: the note is where the Live Call was made), the Monitor's first price named.
  The post, from data only (`_grade_body`): the result with each map ("MOUZ won 2-1 · Mirage 13-9 MOUZ, Nuke 16-14
  100 Thieves (OT), Ancient 13-7 MOUZ"), when the call was made (its logged situation, with the map already over named:
  "Called during map 2, after a price drop, with MOUZ 1-0 up."), how the maps went after it (opener, levelled,
  closed out, decider; overtime, a close 13-10 / 13-11 map, a one-sided 13-5 or wider), and what it meant ("The 25.9¢
  price paid out, from 0-1 down." / "did not pay out: 100 Thieves needed both remaining maps and won one."):

      ❌ MISS | 🟢⚡ Live Call: 100 Thieves at 25.9¢ vs MOUZ
      MOUZ won 2-1 · Mirage 13-9 MOUZ, Nuke 16-14 100 Thieves (OT), Ancient 13-7 MOUZ
      Called during map 2, after a price drop, with MOUZ 1-0 up.
      100 Thieves levelled it on Nuke in overtime, but MOUZ won the decider on Ancient.
      The 25.9¢ price did not pay out: 100 Thieves needed both remaining maps and won one.
      <https://faceoffcs.com/#m-...>

  **The hold** (`live_engine.grades_pass`): a grade waits until our match data has the maps (names and rounds,
  `queries.our_series_result` `map_rows`), at most `GRADE_HOLD_H` (6 h, env `FACEOFF_GRADE_HOLD_H`) after the results
  post, then posts with what is known: Polymarket's feed rounds (`polymarket.event_maps`, numbers, no names: "Map 2
  16-14 100 Thieves"), else the settled map markets' winners, else the result alone with "Map scores were not in our
  data when this was posted." The results post itself never waits; it adds the map line when every map's rounds are
  known at that moment. Why (measured 2026-12-03 on Gamma's closed CS2 events): map **names** exist only in our data
  (Liquipedia), which lands with the scheduled refreshes (01:07, 06:17, 12:17, 18:17 UTC; the box's live refresh is
  off), whose next run finishes within 3 h of a match's end for 49% of 239 matches, 4 h 64%, 6 h 96%. Polymarket's
  feed has had per-map rounds since 2026-11-30 for 45 of 108 events (7 of 21 tier 1); 4 were malformed ("5-2,5-13,13-6",
  "13-4,missing,NA") and are refused (each map a finished MR12 / overtime score, the winners adding up to the series).
  Neither the feed nor the map markets' titles name the map.
  Logged first in `edge_alerts` (rule `playresult`: the play's side, estimate and graded price, gap won minus price),
  once per play ever, inside the same 30-an-hour cap and `FACEOFF_ALERT_RESULTS=off`. When the match's result is
  corrected, a grade that went out the other way gets one `⚠️ CORRECTION` (rule `playcorrection`) right after the
  match's correction (a Live Call still held posts with it); an ungraded Monitor gets none. Neither is a play
  (`live_alerts.NOT_PLAYS`, `plays_record.NOT_PLAYS`).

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
- **Copy** (plain words since 2026-11-26, Jack: "a human-to-understand quick prompt of why it's a good buy"; 2026-11-27, Jack: the
  post must show the same chance as the site, with richer reasons, and no start time, "above that, skip", "Unproven", "do your own
  research" or "18+"; 2026-11-29, Jack: "a real description anyone can read and get", no stiff phrasing such as "Our chance from here",
  "fair value", "Decision:", "clear value"; those go from Discord only, the Market tab keeps its wording). Three to five short lines and
  the link, never bet, lock, pick, trade, guaranteed or wager; a line with nothing to say is left out:
  1. the label (`LABEL`: "🟢⚡ Live Call" or "🟡⚡ Monitor"), the team, "to beat" the opponent, the price;
  2. before the start, the strongest reasons as sentences: up to two facts in the team's favour from the published call (`why`,
     `market_index.call_reasons`, strongest first: the opponent's stand-in or missing IGL, last-5 form, 30-day wins above the rating's
     expectation, a head-to-head lead, a favoured BO3 veto map with its chance, the 90-day record on a veto map, strong maps in the pool,
     the Elo gap, more rest, level form for the underdog; facts the page shows, no price), each given its subject (`_sentence`: the team,
     then "They"), plus the low end of the model's range when it is above the price. In play instead: the situation, named for its team
     (`_situation`, from the engine's own situation key and label), and for an underdog that won map 1 what the table found in past
     matches (`_dog_fact`, `ev_table.json` `cases.dog_won_m1`: n, won, avg_price);
  3. **the chance sentence** (`_chance_line`), one number per thing: before the start "Our model gives X a Y% chance to win, more than the
     Z¢ price suggests", Y the match page's own number for that side (the published call `p` in `mkt-calls.json`, rendered as the page
     renders it: `_page_pct`, two places); in play "We give X a Y% chance to win from here" (the Market tab's "Our chance"), with "Going by
     N past BO3s at this point" when the situation line has not said what it rests on (`ev_table.json` `sits[...].n`). No call: our
     estimate alone;
  4. in play, the pre-match call named as such and why it differs, in one sentence (`_pre_clause`): the in-play estimate is the live price
     shifted by what past BO3s in the same situation did (`engine/live_ev.py`), and the pre-match model is not an input, so a call that
     was under 50% before and over 50% now reads "Before the match our model had X at 36.27%, so this call rests on the map 1 result, not
     on X being the better team.";
  5. the most worth paying (`limit_now`, `_decide`): Live Call "Worth it up to X."; Monitor "One to watch, the edge is thin: worth it only
     up to X."; before the start, when the rating's estimate (which starts from the market's price and moves only part of the way to the
     model) is half a point or more under the model's number, "We stop short of our Y% because the market is often right." (`_gap_clause`);
  6. the link. The range, EV, points, spread and depth and the stake guide are not in the post (the Market tab still shows them).

  ```
  🟢⚡ Live Call · Ninjas in Pyjamas to beat Natus Vincere · 21.4¢
  Ninjas in Pyjamas won 4 of their last 5 series (Natus Vincere: 3 of 5). They are 6-3 in the last 30 days, 1.3 more wins than their rating expected.
  Our model gives Ninjas in Pyjamas a 25.10% chance to win, more than the 21.4¢ price suggests.
  Worth it up to 23.9¢. We stop short of our 25.10% because the market is often right.
  <https://faceoffcs.com/#m-...>

  🟢⚡ Live Call · Imperial Esports to beat PARIVISION · 64.2¢
  Imperial won map 1 as the underdog. In 283 past BO3s, underdogs who won map 1 went on to take the series 69% of the time, while the market had them at about 62%.
  We give Imperial a 69.5% chance to win from here, more than the 64.2¢ price suggests.
  Before the match our model had Imperial at 36.27%, so this call rests on the map 1 result, not on Imperial being the better team.
  Worth it up to 69.5¢.
  <https://faceoffcs.com/#m-...>
  ```

  The amber-then-green note reads "🟢⚡ Now a Live Call · <team> to beat <opponent> · <price>", "Same team as the Monitor posted
  earlier; at this price the edge is now big enough for a Live Call.", the in-play situation if any, the same chance sentence, the
  limit, then the link.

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
