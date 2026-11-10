# Round-by-round CS2 data for pistol and round props: sources compared (2026-11-09)

**Status: research only. No collector, no sign-up, no key, no paid call, no request to HLTV.**
Builds on [player-stat-sources-2026-10-27.md](player-stat-sources-2026-10-27.md) (read that for
GRID / PandaScore / Abios / bo3.gg background; this doc covers only what is new for round data and
corrects two points in it). Not legal advice.

## How sure each fact is

- **[F]** = read on the vendor's own page on 2026-11-09 (this session could open
  `developers.pandascore.co`, `pandascore.co`, `grid.gg`, `grid.helpjuice.com`,
  `docs.api.prodb.eslgaming.com`, `liquipedia.net/api-terms-of-use`, `bo3.gg/robots.txt`).
- **[S]** = web-search summary only; the page was not opened.
- **[L]** = checked locally in this repo.
- **[none]** = no written source found; per the repo rule that is **not** permission.

Pages that refused this session: `hltv.org/terms` and `hltv.org/robots.txt` (403, not retried),
`liquipedia.net/api` (403; it is an HTML page, which the API terms do not let us read by machine
anyway), the CounterQuant dataset card on Hugging Face (401).

## Plain-English summary for Jack

- **What we hold today is not enough to price a pistol round.** Liquipedia gives, per map, which
  side each team started on and the rounds each team won on each side and in overtime [L]. That tells
  us **who played CT in rounds 1 and 13**, never **who won them**. No field anywhere in our 1,153
  cached pages carries a round winner [L].
- **The only confirmed source of round winners for S/A matches is PandaScore's Historical plan
  (from EUR 400 a month for CS).** Its "Get a game" endpoint returns a `rounds` array (round number,
  CT team, T team, winner team, winner side, outcome: elimination / bomb / defuse / time) for every
  game flagged `detailed_stats=true`, and its team stats endpoints return `pistol_round_wins`,
  `ct_pistol_round_wins`, `t_pistol_round_wins` per map [F]. Economy per round needs the Live plan
  (from EUR 1,000) [F].
- **Two blockers on PandaScore, both new since the 2026-10-27 doc:**
  1. The pricing page says the stats plans "are only available to customers with non
     betting-related usage" [F]. Pricing pistol props to compare with a market is very likely
     "betting-related" in their eyes. **Needs a written answer before anything else.**
  2. The Terms (Art. 6.5) say that on termination the customer must "immediately cease all use of
     the PandaScore database", with a EUR 500 per day penalty (Art. 7) [F]. **The earlier plan
     "pay one month, backfill, cancel, keep the data" does not work.** It is a subscription or
     nothing.
- **GRID Open Access is uncertain now.** `grid.gg/open-access/` today shows GRID's commercial plans
  page ("Every plan on this page is commercial and custom-priced") [F]. GRID's help centre still
  documents Open Access: Central Data API plus Series State API, where "you can dig deeper into
  games (maps) and segments (rounds)"; File Download, Series Events and Stats Feed are **not**
  included; at least 2 years of history per title [F]. GRID also bought Bayes' assets (Sept 2025)
  and is the exclusive data distributor for ESL FACEIT Group (IEM, ESL Pro League) [S]. So GRID is
  the official round-data owner for most S-tier CS, but whether a free door still exists only an
  email answers.
- **Everything else is out or worse:** bo3.gg's robots.txt disallows `/api/` and nested match
  pages [F]; ESL's ProDB API is partner-only (credentials "provided via email") [F]; Valve, FACEIT,
  Steam, Leetify and Scope.gg carry no pro round data; demos are the richest data but every bulk
  source is HLTV or an HLTV mirror, and no organiser grants reuse in writing [none].
- **Size of the prize:** 5,605 S/A maps since 2023-10 [L] = about 11,200 pistol rounds; about
  2,350 maps (4,700 pistols) in the last 12 months [L]. A top team plays 130 to 230 maps a year [L],
  about 260 to 460 pistols: enough for a team's overall pistol rate (plus or minus 3 to 5 points),
  **not** enough for team x map x side (about 15 to 40 rounds a cell, plus or minus 8 to 13 points).
  Expect pistol prices to be mostly map/side base rates plus a small, heavily shrunk team effect;
  conversion and first-to-N props have more signal than the pistol itself.

**Recommendation:** do not build anything yet. Jack sends two emails (GRID, PandaScore; texts at the
end) and decides when both answer. If PandaScore says yes to this use, it is the shortest path
(about 2 days of collector work); if GRID's Open Access is alive and covers IEM / BLAST / EPL, it is
free and official and wins.

## What a pistol or round prop needs

| Prop | Minimum data | We have it? |
|---|---|---|
| Pistol round winner (R1, R13) | Winner of round 1 and 13 per map, side of each team | Sides yes [L], winners **no** |
| Round 2 / 14 after pistol (conversion) | Winner of rounds 1-2 and 13-14 | No |
| First to N rounds (e.g. first to 5) | Full round sequence, or a round model calibrated on sequences | Half totals only; a model is possible but cannot be checked |
| Round-by-round events (bomb plant, win type) | Per-round outcome | No |
| Economy-aware in-play | Per-round money / buy type | No (Live-tier data) |

## Comparison

| Source | Round fields | S/A coverage | History | Access / price | Automated use and redistribution | Rate limit |
|---|---|---|---|---|---|---|
| **Liquipedia** (in use) | First side, rounds per side per half, overtime halves; **no round winners, no pistols** [L] | All S/A events | Years | Free MediaWiki API (in use); LPDB API by approved request, free only for "Non-Commercial Public Websites" and education [S] | API only, no HTML; cache; CC BY-SA 3.0 with attribution [F] | 1 per 2 s; `parse` 1 per 30 s; LPDB per plan [F] |
| **PandaScore Historical** | Per game `rounds[]`: `round`, `ct`, `terrorists`, `winner_team`, `winner_side`, `outcome` (when `detailed_stats=true`); team stats `pistol_round_wins`, `ct_/t_pistol_round_wins`, `ct_/t_round_wins` per map [F] | Which CS tournaments have `detailed_stats` is unknown [none]; the flag is visible per tournament / match | "2015 to now" marketing claim [S]; CS2 depth unknown | From EUR 400 per game per month [F] | **Non-betting use only** [F]; raw data not passed on "as is", no direct database access from our site, "Source: PandaScore" credit, stop all use on termination [F] | 10,000 per hour [F] |
| **PandaScore Live Basic / Pro** | Adds the rounds list endpoint with per-player `round_start_economy`, `freeze_time_economy`, kills, HP; Pro adds play-by-play events (`kill`, `round_start`, `round_end`) [F] | Live-supported tournaments | Post-game too | From EUR 1,000; Pro by quote [F] | Same terms | 10,000 per hour [F] |
| **GRID Open Access** | Series State: games and "segments (rounds)" [F]; exact CS2 fields behind login | "Select" tournaments [S]; GRID distributes EFG, BLAST and 70+ organisers [S] | At least 2 years per title [F] | Free if still offered; public page now shows commercial plans only [F] | Terms not public [none] | Separate article, not read [none] |
| **GRID commercial** (incl. ex-Bayes) | Full state, round economy, play-by-play; File Download gives Series State JSON and Series Events JSONL [F] | Official for most S-tier | 2+ years [F] | Quote; "Media" plan not for betting [F] | Per contract | Per contract |
| **ESL ProDB API** | CS2 events `ROUND_STARTED`, `ROUND_ENDED` (round number), bomb plant / defuse [F]; winner via score events, not checked | ESL events | Unknown | Credentials "provided via email"; accounts restricted per game and data [F]; no public sign-up found | No public terms [none]; EFG data is distributed through GRID [S] | 5 requests per second [F] |
| **Abios** (Kambi) | Round data via its feeds [S] | Top events | "365 days historical" [S] | Quote, bookmaker product | Quote | 10 per second [S] |
| **bo3.gg** | Round-by-round on site; third-party wrappers read its internal API [S] | Wide | Unknown | No public API | **robots.txt disallows `/api/` and nested `/matches/` paths; also `ai-train=no`** [F]. Off. | n/a |
| **Cito "CS2 API"** (cs2-api.org) | Claims round-by-round [S] | Unknown | "Full archive" on paid plans [S] | USD 0-100 a month [S] | **Data provenance undisclosed** [S]; almost certainly derived from HLTV or bo3.gg. Off unless they show a licence. | 500 calls a month free [S] |
| **HLTV** (incl. demos) | Everything | Complete | 2012 on | No API | Project rule: never contacted. Terms page 403 this session, not re-read. Robots blocks dated stats pages (2026-10-14) [L] | n/a |
| **HLTV demo mirrors** (CounterQuant on Hugging Face, GoScrape) | Raw `.dem` of tier 1-2, parse with awpy / demoparser2 | Tier 1-2 | Ongoing | Free download | Collected from HLTV by a third party [S]; a mirror's licence cannot grant rights it does not hold [none]. Off. | n/a |
| **Organiser demos** (ESL, BLAST.tv pages) | Full, once parsed | Their own events | Varies | Free to watch | No written permission for bulk reuse found [none]. Possible only with a written yes. | n/a |
| **Valve** (VRS repo, Steam, GOTV) | VRS repo: series results only [L]; Steam Web API: own-account match codes, no pro matches [S]; Valve keeps matchmaking demos ~30 days, no pro archive [S] | None for rounds | n/a | Free | n/a | n/a |
| **FACEIT Data API** | Match stats for FACEIT-hosted games | Not S/A LAN events [L] | Years | Free key | Terms not re-read | ~10,000 per hour [S] |
| **Leetify / Scope.gg** | Matchmaking / FACEIT games of their users; Leetify API needs "Data provided by Leetify" credit [S] | No pro coverage found | n/a | n/a | n/a | n/a |

## Sample match: Vitality vs Falcons, ESL Pro League Season 24, 2026-10-05

Best source we may read for free today is Liquipedia (cached page fetched 2026-10-14) [L]:

```
|opponent1={{TeamOpponent|vit}}|opponent2={{TeamOpponent|falcons}}
|map1={{Map|map=Anubis|t1firstside=ct|t1t=4|t1ct=5|t2t=7|t2ct=6|stats=240780}}
|map2={{Map|map=Dust II|t1firstside=t|t1t=9|t1ct=4|t2t=1|t2ct=3|stats=240785}}
|map3={{Map|map=Mirage|t1firstside=ct|t1t=5|t1ct=8|t2t=4|t2ct=4|stats=240790}}
|hltv=2398739
```

Decoded:

| Map | R1 CT side | Half 1 | R13 CT side | Half 2 | Final | Pistol winners |
|---|---|---|---|---|---|---|
| Anubis | Vitality | Vitality 5 - 7 Falcons | Falcons | Vitality 4 - 6 Falcons | 9-13 Falcons | **unknown** |
| Dust II | Falcons | Vitality 9 - 3 Falcons | Vitality | Vitality 4 - 1 Falcons | 13-4 Vitality | **unknown** |
| Mirage | Vitality | Vitality 8 - 4 Falcons | Falcons | Vitality 5 - 4 Falcons | 13-8 Vitality | **unknown** |

So the free source gives the side of each of the 6 pistol rounds and the half margins, never the
pistol result. A 9-3 half is *probably* a won pistol, but that is a guess, and pricing a market off
it would be circular.

What PandaScore Historical returns for the same thing (not fetched: needs a paid key). Its own
public documentation example, Liquid's recent games, has this shape [F]:

```
"rounds": [ {"round": 1,  "ct": 3213, "terrorists": 131561, "winner_team": 3213,   "winner_side": "ct", "outcome": "eliminated"},
            ...
            {"round": 13, "ct": 131561, "terrorists": 3213, "winner_team": 131561, "winner_side": "ct", "outcome": "defused"} ]
```

That is exactly what the pistol, conversion and first-to-N props need. Whether ESL Pro League
Season 24 is flagged `detailed_stats=true` is the first thing to check if Jack ever holds a key (the
flag is on tournaments and matches, so a free-plan key could check coverage before paying; that
needs a sign-up, which Jack decides).

## How pistol markets could be modelled once round winners exist

1. **Base rate by map and side.** P(CT wins pistol | map) from all S/A maps, shrunk to the
   all-map mean. Five maps carry 82% of play (Dust2 448, Mirage 444, Ancient 360, Inferno 341,
   Nuke 322 maps in the last 12 months [L]), so about 700 to 900 pistols per main map per year:
   tight enough (plus or minus 2 to 4 points) to price the side effect.
2. **Team effect.** A hierarchical logistic model: logit P = map/side base + (team pistol skill -
   opponent pistol skill) + small Elo term, team skills shrunk hard. With 260 to 460 pistols a year
   for a top team, a team's skill is known to plus or minus 3 to 5 points; per map and side it is
   noise. Point-in-time, rolling 6 to 12 months, roster-era aware (`lineups.json`).
3. **Conversion.** P(win R2 | won R1) and P(win R14 | won R13), by map and side, then the same
   with team terms. Published figures put conversion very high (Team Spirit 90.2% in H1 2024 LANs
   [S]); our own number would come from the data. This feeds "first to 3 / 5" and handicap props.
4. **First to N and in-play rounds.** A round-level Markov model (state: score, side, last round
   result as an economy proxy) fitted on full sequences; checked against our existing half totals
   for every map we hold (those are free and already ours, so the check costs nothing).
5. **Honest expectation.** Repo history: every model test against the market so far failed
   (docs/research/*). Pistols are near coin flips, so the room for edge is a few points at most and
   needs market prices to test. Before building, check that the markets exist with liquidity at
   the close (Polymarket CS2 liquidity arrives late, and pistol props may not be listed there at
   all; that is a separate question for the market side).

**History reachable:** with PandaScore, every S/A game it flags `detailed_stats` (unknown share;
the 5,605 maps since 2023-10 are the ceiling). With GRID Open Access, "at least 2 years" of the
tournaments it covers. With Liquipedia alone, zero labelled pistols but all 5,605 maps of
half/side totals, which is enough to fit per-side round-win rates and to validate a round model,
not to price a pistol.

## Build notes for later (not now)

- Per the scale rules: round data grows per map. Store raw sequences off the page (Neon table or
  one file per event, under 500 KB); the page would only ever carry small per-team aggregates,
  lazily, one file per team. A season of round sequences is about 2,350 maps x 24 rounds; tiny as
  data, but never inline.
- If PandaScore: derived numbers only, "Source: PandaScore" on any page that shows them, no raw
  rows in published files, a Privacy Policy / Terms update for the new data source, and a stop
  plan for the day the subscription ends (Art. 6.5 means derived tables must be deletable).
- The HLTV `|stats=` map id on every Liquipedia map is a join key only; never request it.

## Decisions for Jack

1. **Is round data worth EUR 400+ a month (PandaScore), with no way to keep it after cancelling?**
   Only matters if (2) is yes.
2. **Send the PandaScore question**: is a non-bookmaker analytics site that prices pistol / round
   props against Polymarket "betting-related usage" under the stats plans? If yes, PandaScore is out
   at list price.
3. **Send the GRID question**: does Open Access still exist; does it cover IEM, ESL Pro League and
   BLAST CS2 since 2024; does Series State carry per-round winner and side; may a public, ad-free
   site show derived pistol rates; is model-vs-Polymarket "commercial"?
4. **Optional:** ask ESL FACEIT Group (ProDB) and BLAST whether parsing their own published demos
   is allowed; a written yes would open the richest source (economy, opening duels) for those
   organisers' events, at weeks of build effort.
5. **Which props first?** Pistol winner, pistol conversion, or first-to-N. Conversion and first-to-N
   use the same data and probably carry more signal than the pistol itself.
6. **Do the markets exist?** Confirm where pistol / round props are listed and how liquid they are
   at the close before any of this is built.

### Email texts (ready to send)

**To PandaScore (sales@pandascore.co, confirm address on the pricing page):** We run a free,
ad-free CS2 analytics site (no betting operations, no odds sold). We want CS2 Historical data,
specifically per-round winners and pistol stats, to model pistol and round outcomes and compare
them publicly with prediction-market prices. (a) Is that allowed under the Historical plan, or is it
"betting-related usage"? (b) Which CS2 tournaments since 2024 have `detailed_stats`, and do they
include IEM, ESL Pro League, BLAST and Majors? (c) May we show derived aggregates (e.g. a team's
pistol win rate) with "Source: PandaScore"? (d) After a subscription ends, must derived aggregates
be deleted too?

**To GRID (sales@grid.gg or the Open Access contact):** Is GRID Open Access still offered? We are
a pre-revenue, ad-free CS2 analytics site. (a) Which CS2 tournaments and dates does it include
(IEM, ESL Pro League, BLAST, Majors since 2024)? (b) Does Series State give per-round winner, side
and win type for CS2? (c) May we show derived numbers on a public site, and store them? (d) Rate
limits? (e) We compare model probabilities with Polymarket prices: does that count as commercial or
betting use?

## Sources

- PandaScore: [llms.txt index](https://developers.pandascore.co/llms.txt),
  [Get a game](https://developers.pandascore.co/reference/get_csgo_games_csgogameid-1),
  [rounds](https://developers.pandascore.co/reference/get_csgo_games_csgogameid_rounds-1),
  [team stats](https://developers.pandascore.co/reference/get_csgo_teams_teamidorslug_stats-1),
  [match team stats](https://developers.pandascore.co/reference/get_csgo_matches_matchidorslug_teams_teamidorslug_stats-1),
  [plan reference](https://developers.pandascore.co/docs/plan-reference),
  [CS data sample](https://developers.pandascore.co/docs/data-sample-csgo),
  [pricing](https://pandascore.co/pricing), [terms](https://pandascore.co/terms-and-condition),
  changelog [2.62.0](https://developers.pandascore.co/changelog/2620) /
  [2.59.0](https://developers.pandascore.co/changelog/2590) [S]
- GRID: [open-access (now plans page)](https://grid.gg/open-access/),
  [Open Access quick start](https://grid.helpjuice.com/en_US/client-help/open-access-quickstart),
  [historical data depth](https://grid.helpjuice.com/client-help/what-historical-data-does-grid-offer-and-how-far-back-does-it-go),
  [Bayes acquisition](https://www.esports.net/news/grid-acquires-bayes-esports-assets-following-liquidation) [S],
  [EFG exclusive deal](https://esports.gg/news/esports/grid-exclusive-data-partner-efg/) [S]
- ESL ProDB: [docs](https://docs.api.prodb.eslgaming.com/2025-08-28),
  [action types](https://docs.api.prodb.eslgaming.com/2025-08-28/graphql/types/enums/game-event-data-game-action-type)
- Liquipedia: [API terms](https://liquipedia.net/api-terms-of-use); LPDB free-use scope via search [S]
- bo3.gg: [robots.txt](https://bo3.gg/robots.txt)
- Cito / cs2-api.org: [comparison, operator-disclosed](https://cs2-api.org/compare/) [S],
  [apis.io listing](https://apis.io/providers/citoapi/) [S]
- Demos: [CounterQuant dataset](https://huggingface.co/datasets/KEDevO/CounterQuant-CS2-Demos) [S],
  [GoScrape](https://pypi.org/project/goscrape) [S], [csdb demo guide](https://csdb.gg/guides/demo-guide/) [S]
- Conversion figure: [ggscore, Spirit H1 2024](https://ggscore.com/en/csgo/news/59755) [S]
- Leetify: [API developer guidelines](https://leetify.com/blog/leetify-api-developer-guidelines) [S]
- Local: `data/raw/pages/` (1,153 cached Liquipedia responses), `data/matches.json` (2,503 S/A
  series, 5,605 maps, 2023-10-16 to 2026-11-03), `data/SOURCES.md`
