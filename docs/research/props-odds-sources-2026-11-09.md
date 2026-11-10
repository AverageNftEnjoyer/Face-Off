# Sportsbook prop odds over time: sources (2026-11-09)

Research only. No collector written, no account made, nothing committed. Vendor facts below
come from vendor pages and blogs read on 2026-11-09; most are marketing and are marked
"vendor claim" where they are not independently confirmed. Every number must be checked with a
real key before anything is built on it.

**Question.** Jack bets CS2 sub-markets at clash.gg and wants a record of sportsbook prices over
time, to test whether the model beats them. Markets of interest: series winner, map winners,
total maps, map handicap, round totals / handicaps, pistol rounds.

## Short answer

| Need | Best source | Cost | Terms risk |
|---|---|---|---|
| (a) Historical backtest now | **OddsPapi** `/v4/historical-odds` (every timestamped snapshot, Pinnacle + 2 more books per call) | Free key: 250 requests/month; paid tiers unpublished (calculator / sales) | Low: an API sold for this; no resale of the data as a product |
| (b) Daily forward log | **OddsPapi**, one `/historical-odds` call per finished match (the full pre-match timeline in one request, no polling) + the Polymarket recorder we already run | Free tier covers about 8 matches/day; more needs a paid tier | Low |
| (c) Sharp reference line | **Pinnacle via OddsPapi** (Pinnacle closed its own public API on 2025-07-23) | as above | Low for us; OddsPapi's own sourcing is undisclosed |
| What Jack actually gets at clash.gg | **Jack's own bet log** (the price on each slip, typed in by hand) | none | None. clash.gg cannot be collected automatically (below) |

**clash.gg itself is not a usable source.** Every request from a non-browser client, including
`/robots.txt`, gets a Cloudflare managed challenge (`HTTP 403`, `cf-mitigated: challenge`,
checked 2026-11-09). Collecting from it would mean defeating a bot check, which is circumvention,
not a public feed; `netsafe` (stdlib HTTPS, fixed hosts) cannot and should not do it. Its terms
page is behind the same challenge, so the scraping clause could not be read; the challenge
itself is the site saying no.

## 1. clash.gg

- **What it is.** A CS2 skin / case-battle site (Cyprus operator per reviews; licence not
  confirmed by reviewers) that added a sportsbook; reviews disagree on whether it has one, but
  Jack's link (`/sports/counter-strike/counter-strike-2/<tournament>/<teams>-<19-digit id>`)
  shows it does.
- **Platform (likely Betby, unconfirmed).** The page could not be loaded to see its scripts.
  Evidence: the URL shape (sport / category / tournament / slug + 19-digit event id) is the
  routing of Betby's embedded sportsbook (`BTRenderer`); its closest peer, CSGOEmpire (also a
  skin site), runs Betby's platform, trading and esports feeds (Betby press, 2024). Jack can
  confirm in 10 seconds: open the match page, DevTools > Network, and look for Betby /
  `BTRenderer` hosts. Inspecting a page he loads himself is fine; turning that into a collector
  is not.
- **Whose prices.** If Betby: odds are Betby's managed trading, shared by every Betby brand
  (each brand can set its own margin). Betby's esports content is "Betby Games" plus Oddin.gg's
  feed (Oddin integrated into Betby, 2021). So clash.gg prices are a shared B2B feed, not
  clash.gg's own book. No odds API we found lists Betby or clash.gg as a bookmaker, so no
  legitimate third-party copy of its prices was found.
- **Public JSON feed.** Not inspectable from here (challenge). Even if the page loads JSON from a
  Betby host, that endpoint serves the operator's embedded widget, not a public API; using it
  from a server would be scraping both clash.gg's and Betby's service.
- **Practical route.** A manual bet log: date/time, market, line, clash.gg decimal odds, stake,
  and the match. That is the only clash.gg price that matters for "does the model beat what I
  bet into", and it costs nothing. Compare each logged price with the Pinnacle line at the same
  time and the Pinnacle close (CLV) from OddsPapi.

## 2. Odds APIs

| Provider | CS2 | Props depth (CS2) | History | Free tier | Paid | Notes |
|---|---|---|---|---|---|---|
| **OddsPapi** (`api.oddspapi.io`, key as `apiKey` query param) | Yes, sportId 17; 300+ books catalogue; named CS2 books: Pinnacle, bet365, 1xbet, Stake, Duel, Roobet, Polymarket, Kalshi, Betfair Exchange | Winner, map 1-5 winners, total maps 2.5-8.5, map handicap -3.5..+3.5, round handicap (map 1-2), total rounds (map 1), pistol rounds 1 and 13, overtime, odd/even, kills (vendor claim); Stake ~124 markets per tier-1 match | `/v4/historical-odds`: every snapshot, max 3 books/call; "current and previous season", depth by sport (vendor claim). Example: Pinnacle opened 11 h before a series, 36 snapshots. In a 306-series sample: Pinnacle priced 186, bet365 166, 1xbet 257 | **250 requests/month, history included** (vendor claim; one competitor says no permanent free tier) | Unpublished: calculator / sales | Terms: personal key; no resale as a standalone product; "we monitor for scraping"; may revoke anytime. Website display not addressed: keep internal. Historical calls want ~5 s spacing. Its own sourcing undisclosed |
| **Odds-API.io** (`api.odds-api.io/v3`) | Yes; top books bet365, GG.BET, Thunderpick, Rivalry, Betway, 1xBet, Stake, Unibet, Betano (Pinnacle not listed for CS2) | Match, map handicap, total maps, correct score, map 1-3 winners, **round handicap, total rounds, pistol round winner**, first blood, race to X | "Historical esports odds data available", depth not stated | New free keys paused | £49/mo (2 books), £99 (5), £179 (10), £229 (15); 5,000 req/h; WebSocket doubles the price | Best prop menu on paper; pay only if OddsPapi's prop coverage is thin |
| **The Odds API** | **No esports** on its sport list | n/a | Historical at 10x credits | 500 credits | $30-249/mo | Not usable for CS2 |
| **Pinnacle** | Yes (the sharp line) | Main lines, map lines, some rounds | n/a | **Public API closed 2025-07-23** (official GitHub docs); access now for selected partners via api@pinnacle.com | n/a | Scraping pinnacle.com is not an option. Use Pinnacle through OddsPapi |
| SharpAPI | Pinnacle only on "Sharp" $399/mo; esports not mentioned | ? | Long-term history Enterprise only | DK/FD only | $79-399/mo | Not esports-focused |
| OpticOdds | Yes, incl. rounds, first blood, props | Deep | Every tick, open to settlement | None | Quote only (~$5,000/mo per sport, community report) | Built for sportsbooks; too expensive |
| BetsAPI | bet365 mirror; CS2 not confirmed | bet365's menu | Unclear | $1 one-day trial | Plans unpublished here | bet365's own terms risk; skip |
| PandaScore | Stats, not bookmaker odds; its odds product is B2B for operators | n/a | Stats history plans are for non-betting use only | - | ~€400/mo per title (competitor claim) | Not a price source for us |
| GRID (+ Bayes assets, 2025) | Official data / B2B odds for operators | n/a | n/a | Open Access is stats, non-betting | Enterprise | Not a price source for us |
| Abios (Kambi) | B2B | n/a | n/a | - | Enterprise | Not a price source for us |
| Oddin.gg / Betby | The feed behind Betby books | n/a | n/a | - | B2B only | Sells to operators, not bettors |
| SportsDataIO | Esports scores/stats (LoL, CS:GO); no CS2 odds found | n/a | n/a | - | - | Skip |
| OddsJam | US sports focus; esports not confirmed | - | - | - | ~$hundreds+/mo | Skip |
| Betfair Exchange | Lists CS2 match odds | Match / maps | Historic data site (free BASIC = 1-min last traded) but esports coverage unconfirmed | Needs a Betfair account (not open to US residents) | - | Only if Jack has an account in an allowed country |

**Rounds and pistols.** Only OddsPapi (pistol rounds 1/13, round handicap/totals on some books)
and Odds-API.io (round handicap, total rounds, pistol winner) list them. Pinnacle's own round /
pistol coverage on CS2 could not be confirmed; expect the sharp reference to stop at maps and
map handicaps on most matches, with round lines only on bigger matches.

## 3. Polymarket (already collected)

Checked live on Gamma (`series_id=10310`, 400 recent closed + 100 open CS2 events, 2026-11-09).
`sportsMarketType` values and median volume per market:

| Type | Markets | Events | Median vol | p90 vol |
|---|---|---|---|---|
| `moneyline` (series) | 500 | 500 | $7,658 | $102,108 |
| `child_moneyline` (Map n Winner) | 818 | 403 | $3,287 | $66,818 |
| `map_handicap` (-1.5) | 481 | 343 | $52 | $8,984 |
| `totals` (O/U 2.5 maps) | 409 | 403 | $53 | $1,892 |
| `round_over_under_game_1..5` (21.5 / 24.5 / 18.5 / 27.5 / 30.5 ...) | ~1,850 | ~320 | $0 | $0-575 |
| `round_handicap_game_1..5` (-3.5 / -6.5 / -9.5 ...) | ~1,800 | ~300 | $0 | $0-296 |
| `cs2_odd_even_total_rounds` / `_kills` | 286 each | 100 (open only) | $0-11 | $86 |

No pistol-round markets. Round and odd/even markets exist on most series but almost never
trade: their prices are not a market signal. Map handicap and total maps trade on bigger
matches only. Our recorder keeps `moneyline` and `child_moneyline` (`edge/market_history.py`
filter); extending it to `map_handicap` and `totals` is free (same hosts, same
`/prices-history`) but only worth it on the liquid tail.

## 4. Recommendation

**(a) Backtest now: OddsPapi historical.** One `/v4/historical-odds` request per finished
series returns the whole pre-match price path for up to 3 books (Pinnacle + two). Free tier =
~240 series a month after a few `/fixtures` calls, i.e. about one month of S/A-tier matches.
A larger backtest needs a paid tier (price unpublished: ask). Step one is 20 free requests to
measure what is really there: how far back CS2 history goes, which of the target markets
Pinnacle prices, how often pistol / round markets appear and on which books.

**(b) Daily forward log: same call, after each match.** No polling: once a match finishes,
one request fetches its whole timeline. Plus Polymarket as today. Plus Jack's manual clash.gg
slips.

**(c) Sharp reference: Pinnacle via OddsPapi.** Use its close as the CLV yardstick for every
logged clash.gg bet and for the model.

**Collector shape (when approved; not written):**
- Host for netsafe: `api.oddspapi.io` only (later `api.odds-api.io` if bought). Key in an
  environment variable (never in the repo, the page or a lazy file), sent as the `apiKey`
  query parameter: so never log full URLs.
- Requests: 1 `/fixtures` (CS2, finished, last day) + 1 `/historical-odds` per S/A series
  (3 books) per day, spaced >= 5 s. About 10-20 requests/day for S/A (Polymarket listed ~20 CS2
  series/day in this sample, all tiers). Free tier fits ~8/day; S/A alone may exceed it.
- Storage (estimate, to measure): keep only price changes for a fixed market list (series,
  maps, total maps, map handicap, round totals/handicaps, pistols): about 500-1,500 rows per
  series per book, ~40-100 KB per series for 3 books, so ~0.5-2 MB/day and 0.2-0.7 GB/year in
  Neon. That grows with time, so: a new insert-only table like `market_prices`, never in
  `data/`, the bundle, the page or a lazy file; cap per book/market; consider keeping only the
  open, T-1h and close for the soft books.
- Where it runs: not on GitHub Actions (minutes are scarce). The Lightsail engine box is the
  natural home: a once-a-day job. Actions cost if put there instead: ~1 min/day = ~30 min/month.
- Internal only: OddsPapi's terms forbid redistribution as a product and say nothing about
  display, so no third-party book price reaches the site without checking the licence first,
  and any display needs a Privacy/Terms review per CLAUDE.md.

## 5. Decisions for Jack

1. **OddsPapi free account**: Jack creates it himself (we never sign up) and puts the key in the
   environment. Needed before anything else, to measure real CS2 depth and history.
2. **Paid tier?** Only after the free probe shows how far back CS2 goes and how many S/A series
   a day we need: ask OddsPapi for a quote; Odds-API.io (£49-99/mo) only if pistols / rounds are
   missing at OddsPapi.
3. **clash.gg**: agree that it is never collected automatically, and decide whether he wants a
   simple manual bet-slip log (file or form; internal only).
4. **Confirm the platform** (optional): a quick look at DevTools on his own clash.gg page for
   Betby hosts, which tells us whose prices he is betting into.
5. **Polymarket props**: whether to extend the recorder to `map_handicap` and `totals` (free,
   thin liquidity; round markets not worth it).
6. Jack should also satisfy himself that betting at clash.gg is lawful where he is; that is his
   call, not ours.

## Sources (read 2026-11-09)

- clash.gg: direct requests to `https://clash.gg/robots.txt` and the match page returned the
  Cloudflare challenge. Reviews: cs2pulse.com, cs2gambling.com, skincasereviewer.com.
- Betby: intergameonline.com "Betby provides sportsbook technology to CSGOEmpire";
  sbcnews.co.uk 2024-10-09 "Betby chosen by Moonrail"; yogonet.com 2021-12-16 "Betby inks
  Oddin.gg"; techfusion-docs.pages.dev (BTRenderer integration).
- OddsPapi: oddspapi.io/sports/esports/cs2, /us/docs, /us/legal/terms, blog posts ?p=79,
  ?p=3971, ?p=4414, ?p=5118, ?p=2498, /blog/backtest-betting-model-free-historical-odds.
- Odds-API.io: odds-api.io/esports/cs2, /pricing, docs.odds-api.io.
- The Odds API: the-odds-api.com/sports-odds-data/sports-apis.html.
- Pinnacle: github.com/pinnacleapi/pinnacleapi-documentation (closed 2025-07-23).
- SharpAPI: sharpapi.io/sportsbooks/pinnacle-odds-api. OpticOdds: opticodds.com/esports-odds-provider.
- Bayes / GRID: esports.net "Bayes Esports insolvency leaves GRID dominant".
- Polymarket: gamma-api.polymarket.com `/events?series_id=10310` (counts above).
