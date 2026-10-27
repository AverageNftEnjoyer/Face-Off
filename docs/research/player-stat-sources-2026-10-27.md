# Where to get per-player CS2 statistics: a priced comparison (2026-10-27)

**Status: research only. Nothing integrated, no sign-ups, no keys, no paid calls.** This is
workstream W6 of [ml-program-2026-10-27.md](ml-program-2026-10-27.md). Player stats are deferred
(Jack's answer 1); this doc is what he chooses from later. Not legal advice.

## How sure each fact is (read this first)

On 2026-10-27 the sandbox could not open the vendors' own pages (the network proxy refused
`pandascore.co`, `grid.gg`, `liquipedia.net`: "host not allowed"). Every external fact below comes
from a **web-search summary of that page, read 2026-10-27**, and is tagged:

- **[S]** = stated in a search summary of the named URL. The page itself was not opened. Treat as
  "probably right, confirm before paying".
- **[L]** = checked locally in this repo (`data/raw/pages/`, `data/SOURCES.md`).
- **[none]** = no written source found. Per the repo rule, this is **not** treated as permission.

Nothing here is a confirmed permission. Every "may we display / store / derive" answer needs
written confirmation from the vendor before a build.

## Plain-English summary for Jack

- **The cheapest legitimate path is GRID Open Access: free.** It is historical only, for CS2 and
  Dota 2, from "select" tournaments. It is aimed at startups before revenue, students, independent
  developers and fans. That fits us. The unknowns: does it cover our S/A events back to 2024, which
  player fields it has, and whether we may show derived numbers on a public site. Only an application
  (and an email to their team) answers those. [S]
- **The easy paid path is PandaScore, Historical tier, from EUR 400 a month for CS2.** Kills,
  deaths, assists, headshots, ADR, KAST and an HLTV-style game rating per player per game are in its
  data model; data lands about 15 minutes after the match. The free tier has no stats. Its
  pricing page says betting products may not use these plans. We are not a bookmaker, but the site
  compares a model to Polymarket prices, so **ask them in writing first**. One month is enough to
  pull all 2,500 past series (then cancel). Ongoing it is EUR 400 a month, which is more than the
  whole Neon budget. [S]
- **Abios, Bayes, GRID commercial:** price "not published, quote required". Built for bookmakers.
  Probably too expensive for no revenue. Ask only if the two above fail.
- **bo3.gg:** has stats pages and an unofficial third-party wrapper, but **no public API and no
  published terms found**. Do not build on it without a written yes from them. [S]
- **Liquipedia: no per-player stats** (we hold its map rounds already). **HLTV: no public API; the
  project does not scrape it and this doc does not recommend it.** The `|stats=NNNNNN` number on
  every Liquipedia map is an **HLTV map-stats id** (checked locally). Useful as a join key only.
- **Demos plus a free parser** (awpy, demoinfocs) give every number we could want, including opening
  duels, but the demos come from HLTV or organisers' sites whose terms say nothing we found in
  writing. Large effort. Last resort, and only for events whose organiser allows it in writing.
- **Pick/ban order** is a separate gap. PandaScore and GRID both model matches, but no source found
  confirms either serves the veto sequence. Ask when contacting them. [none]

**What Jack should do, in order:** (1) apply to GRID Open Access and email them three questions;
(2) email PandaScore sales the same questions and ask for a one-month historical pull; (3) decide
after both answer. Details at the end.

## What we need

| Need | Detail |
|---|---|
| Fields | rating, ADR, KAST, kills, deaths, opening kills and deaths, per player per map |
| Coverage | Our rated S/A-tier events (about 2,500 past series since 2024, about 150 a month) |
| History | Back to 2024-01, then ongoing |
| Point in time | Each row dated to its match, so a model only uses what was known before |
| Use | Model features (internal). Maybe later a few numbers on the public site, so display rights matter |
| Budget | Neon is already EUR 4-20 a month and there is no revenue |

## Comparison

Prices in EUR as the vendor shows them. "Q" = not published, quote required.

| Source | Per-player fields | S/A coverage | History | Latency | Live in-play | Price | Terms for us |
|---|---|---|---|---|---|---|---|
| **GRID Open Access** | CS2 "player statistics" listed for the commercial product; Open Access field list is behind the portal login [S] | "Select" CS2 tournaments only [S] | Historical only [S]; depth unknown | Post-match | No (live is commercial partners only) [S] | **Free** [S] | Free for pre-revenue startups, academics, independent developers, fans [S]; display and derived-data terms not found [none] |
| **GRID commercial** | Full match state, round economy, player statistics [S] | Official data partner of some organisers | Not stated | Live and post | **Yes** | Q | Q |
| **PandaScore** | kills, deaths, assists, headshots, ADR, KAST, flash assists, first-kills difference, game rating (`hltv_game_rating` in averages) [S]; **no separate opening-kill or opening-death count found** | Broad, many tiers | Historical tier "includes computed statistics"; start date for CS2 not found | About 15 min after the match [S] | Live tier only | Free: no stats. **Historical and Post-Match: from EUR 400 per game per month. Live: from EUR 1,000.** 10% off annually [S] | "Betting-related products ... not permitted" on these plans [S]; display and storage terms not found [none] |
| **Abios** | Player KDA, items, historical data [S] | Real-time CS2 via Bayes for top events (BLAST, ESL Pro League, IEM) [S] | "365 days historical" listed on packaging page (may be tier-specific) [S] | Live and post | Yes | Q, "custom pricing" [S] | Q |
| **Bayes Esports** | Official tournament data feeds | Same organisers as above | Q | Live | Yes | Not published [S] | Q |
| **bo3.gg** | Player and team stats shown on site; unofficial wrapper `cs2api` (MIT, v0.1.3, Jul 2025) reads them [S] | Wide | Unknown | Post and live | Live scores on site | No public price | **No public API or terms found [none]. Wrapper licence is not site permission.** |
| **Liquipedia** | **None.** Rounds by half and overtime only [L] | S/A tiers | Years | Hours | No | Free MediaWiki API; DB API on approved request [S] | API: 1 request per 2 s, `action=parse` 1 per 30 s, LiquipediaDB 60 per hour, cache, attribute, CC BY-SA 3.0, no scraping of HTML [S] |
| **HLTV** | Everything we want | Complete | 2012 on | Minutes | No | No API | **No public API. We send it no requests (Cloudflare 403; robots.txt blocks the dated stats pages, checked 2026-10-14 [L]). Not recommended.** |
| **FACEIT Data API** | Match stats for FACEIT-hosted matches | **FACEIT-run games only, not the S/A tournaments** [L] | Years | Minutes | Some | Free key [S] | Rate cap reported as 10,000 per hour (secondhand) [S]; terms not read [none] |
| **Demos + parser** (awpy, demoinfocs) | Anything: rating, ADR, KAST, opening duels, per round, plus economy | Whatever demos exist | Demos for most pro maps | After the match (demo file) | No | Parsers free (both MIT) [S]; compute and storage ours | Parser licence is fine [S]. **Demo source terms: none found [none].** |
| **Steam Web API** | No pro match data found [S, L] | None | None | n/a | No | Free | n/a |

## Source notes

### GRID (Open Access and commercial)

- Open Access gives free access to official **historical** CS2 and Dota 2 data from select
  tournaments, through GraphQL APIs and data feeds, with a single schema across titles. Eligible:
  pre-revenue startups, academic institutions, independent developers, fans. Live data is for
  commercial partners only. [S] https://grid.gg/open-access/ (read 2026-10-27, via search summary)
- GRID's CS2 page says historical data includes full match state, round economy and player
  statistics; that page describes the **commercial** offer. [S] https://grid.gg/data/games/counter-strike-2/
- Unknown, must be asked: which CS2 events are "select"; the exact player fields (is there ADR,
  KAST, opening duels?); how far back; rate limits; whether public display of derived numbers is
  allowed; whether a site with a model-vs-market page counts as "commercial".
- Effort: GraphQL client in stdlib `urllib` is easy (about 1-2 days). The field mapping is the work.
- Why it is first: it is the only free, official route. If the Terms say "non-commercial only",
  the site stays free of ads and payments, so it may fit; Jack should still get this in writing.

### PandaScore

- Pricing is per game. Free plan: 1,000 requests an hour, static data, calendar, pre-match only.
  Historical and Post-Match: from EUR 400 per game a month, 10,000 requests an hour, computed
  statistics for players and teams. Live: from EUR 1,000. [S] https://pandascore.co/pricing
- CS2 endpoints use the `/csgo/` prefix. Per-player post-game stats need the Historical plan or
  above and appear about 15 minutes after the match. [S]
  https://www.pandascore.co/blog/cs2-live-stats-api-dashboard-developer-guide ,
  https://developers.pandascore.co/docs/getting-started
- Per-game player fields in the generated SDK model: adr, assists, deaths, first_kills_diff,
  flash_assists, headshots, k_d_diff, kast, kills, rating-type field. Averages model names it
  `hltv_game_rating`. [S] https://hub.liblab.com/panda-score/panda-score-api/2.0.0/python/1.0.0/models/CsgoGamePlayer
  and `.../CsgoPlayerStatsGameAverages`. Third-party SDK, not PandaScore's own docs.
- Gap: no opening-kills count found, only `first_kills_diff`. Ask.
- Veto: a third-party veto tool credits PandaScore for map data (https://csdb.gg/veto-simulator/);
  whether the API serves the pick/ban order is **not confirmed** [none].
- Terms: "betting-related products, including sportsbooks and fantasy platforms, are not permitted"
  on these plans [S]. A competitor's blog repeats the multi-game price maths
  (https://oddspapi.io/blog/pandascore-api-alternative-free-esports-odds/), not independent proof.
  Storage, display and attribution terms: not found [none]. Contact: sales@pandascore.co (per the
  search summary, confirm on the page).
- Cost shape: one month of Historical (EUR 400) to backfill 2,500 series is about 2,500 x a few
  calls, far inside 10,000 per hour. After that, either stop (keep what we stored, if the terms
  allow keeping it after cancelling: **ask**) or pay about EUR 4,800 a year for about 150 series a
  month. Plan as one month, not a subscription.
- Live Edge: the Live tier (from EUR 1,000 a month) is the one for in-play data. See
  `docs/live-edge/plan.md`, Sub-prompt H, which asks for that comparison separately. Too dear for now.

### Abios and Bayes

- Abios: pricing is quote-based; a packaging page lists player KDA, items and historical data,
  10 requests a second, and 365 days historical. [S] https://abiosgaming.com/packaging ,
  https://datarade.ai/data-providers/abios. Official live CS2 data comes through Bayes.
  https://www.gamblinginsider.com/news/25977/abios-expands-esports-data-access-with-extended-bayes-esports-partnership
- Bayes: no pricing published. [S] https://datarade.ai/data-providers/bayes-esports-solutions/profile
- Both sell mainly to bookmakers. No small-developer tier found. Rank low.

### bo3.gg

- No official API documentation or developer terms found. The PyPI package `cs2api` is an
  unofficial wrapper (MIT, last release 3 Jul 2025) that reads bo3.gg stats. [S]
  https://pypi.org/project/cs2api/ . Using it means reading a site that has not said we may. A
  wrapper's licence covers the wrapper, not bo3.gg's data. Not recommended until bo3.gg answers an
  email in writing. An email costs nothing and they may have a partner API.

### Liquipedia

- Confirmed locally: the cached pages hold no per-player stats. Each map carries rounds by half and
  side, overtime, `|stats=` and `|hltv=` ids, and sometimes a `5ewin` id (5E Play). [L]
- API terms: `action=parse` at most 1 per 30 s, other MediaWiki calls 1 per 2 s, LiquipediaDB API
  60 per hour and by approval, cache, attribute, CC BY-SA 3.0, no automated reading of generated
  HTML. [S] https://liquipedia.net/api-terms-of-use . Our existing collector terms are in
  `data/SOURCES.md`.

### HLTV

- No public API. Our rule: the project does not request HLTV pages and this doc does not recommend
  doing so. The repo already records that plain requests get a Cloudflare 403 and that
  robots.txt disallows the dated stats pages (checked 2026-10-14, `data/SOURCES.md`). I could not
  open HLTV's terms of service this session, so the statement "terms forbid scraping" is **not
  re-verified here**; the repo's rule stands regardless.
- What the stats id is: the `|stats=NNNNNN` on each Liquipedia map is the HLTV **map-stats id**
  (3 pages carry the full `https://www.hltv.org/stats/matches/mapst...` URL in that slot [L]). The
  ids are sequential, 189,151 on 2024-12-05 to 242,638 on 2026-10-22 [L]. It is **not** ESL or
  FACEIT. It is useful only as a join key to a vendor that maps HLTV ids (ask if PandaScore or
  GRID can match on it; otherwise match on date, teams and map).

### FACEIT, Steam, demos

- FACEIT Data API: free keys; reported cap 10,000 requests an hour. It only covers FACEIT-hosted
  matches (the repo already ruled it out for S/A events). [S] / [L]
  https://docs.rs/crate/faceit/latest
- Steam Web API: no pro match results (repo note, `data/SOURCES.md`; nothing found to the contrary).
  Valve keeps its own match demos only for about 30 days. [S]
  https://csdb.gg/blog/guides/how-to-download-and-watch-a-cs2-demo
- Demos and parsers: awpy and demoinfocs-golang are MIT-licensed. [S]
  https://github.com/akiver/demoinfocs-golang , https://awpy.readthedocs.io/en/stable/license.html
  (awpy's stable and latest docs disagree on which parser it uses; check `pyproject.toml`.)
  Pro demos are downloaded from HLTV's "rewatch" or organiser sites. [S] Their terms on
  downloading and reuse: **not found [none]**. Parsing every demo for 2,500 series means about
  7,500 demo files of hundreds of MB each: heavy compute, so the effort is weeks, not days. The
  payoff is the richest data (opening duels, trades, economy). Only if both APIs fail and an
  organiser grants written permission.

## Map veto and pick/ban order

| Source | Pick/ban order | Evidence |
|---|---|---|
| Liquipedia | A few events only [L] | `ml-program-2026-10-27.md` |
| PandaScore | Not confirmed | Veto simulator credits it for map data; no endpoint found [none] |
| GRID | Not confirmed | "Match state" claimed; no veto field found [none] |
| Others | Not confirmed | |

A valid best-of-3 order is ban, ban, pick, pick, ban, ban, decider; best-of-5 is ban, ban, then
four alternating picks. Any source's veto data can be checked against these. Put the question in
both emails.

## Recommendation, ranked for Jack

Goal: the cheapest legitimate path to point-in-time player stats for about 2,500 past S/A series
plus about 150 a month.

| Rank | Path | Cost | Why / risk |
|---|---|---|---|
| 1 | **GRID Open Access** | Free | Official source; built for people like us. Risk: "select" tournaments may not cover our list; fields and display terms unknown. |
| 2 | **PandaScore Historical, one month** | EUR 400 once (EUR 400 a month to keep fresh) | Fields confirmed in the data model; 15-minute latency; easy REST. Risk: the betting clause; whether stored data may be kept after cancelling. Get a written answer first. |
| 3 | **Ask bo3.gg for a partner or data licence** | Unknown, free to ask | Might be cheap. Never build on it unasked. |
| 4 | **Abios / Bayes / GRID commercial quote** | Q | Probably over budget. Useful as a price check. |
| 5 | **Demos + awpy** | Compute and weeks of work | Only with written organiser permission. |
| Out | HLTV scraping, bo3.gg scraping, Liquipedia HTML scraping | n/a | Ruled out by the project or by the source's terms. |

**What Jack does (nothing for me to do without him):**

1. **GRID:** open https://grid.gg/open-access/ and apply (free). In the application or a reply
   email ask: (a) which CS2 events and dates are covered, and does that include S/A events since
   2024-01; (b) which per-player fields per map (rating, ADR, KAST, kills, deaths, opening duels);
   (c) may a public website show numbers derived from the data, and may we store it; (d) the pick/ban
   order; (e) rate limits. Say plainly: no revenue, no ads, a model that compares to Polymarket
   prices.
2. **PandaScore:** email sales@pandascore.co (confirm the address on the pricing page): (a) is a
   one-month Historical plan allowed for a non-betting analytics site that compares model
   probabilities to Polymarket; (b) may we keep and use the data after the plan ends; (c) how far
   back does CS2 go; (d) opening kills and deaths; (e) the veto order; (f) display rights.
3. **Do not sign up for a paid plan** until (1) and (2) answer in writing. A reply email is the
   written source the repo rule wants; save it under `docs/` when it arrives.
4. Optional: one email to bo3.gg asking if a data licence exists.

Whatever is chosen, the build follows the repo's scale rules: one sharded file per event or month,
under 500 KB each, lazy-loaded, nothing inlined, and a terms and privacy update if player numbers
ever show on the site.
