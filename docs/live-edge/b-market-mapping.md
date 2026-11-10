# Live Edge, Sub-prompt B: market mapping

Part of the Live Edge plan (`plan.md`). B maps Polymarket CS2 markets to Faceoff matches and
reports coverage. Backend only: nothing reaches the site, no price or +EV is shown to anyone,
and the prediction ledger is not touched. Owner decisions for B (2026-10-26): code in a new
`edge/` folder; map the series winner and every map's winner; the mapping in a new Neon table;
the liquidity floor is TBD (recorded, not judged).

## Polymarket, as read from its docs (2026-10-26)

- **Structure.** CS2 is Gamma sport `cs2`: series `10310`, tag `100780`, resolution source
  `hltv.org`. One event is one series, titled `Counter-Strike: A vs B (BO3) - <tournament>
  <stage>`, with `startTime` and both `teams`. Its markets: `moneyline` ("Match Winner", the
  series), `child_moneyline` ("Map n Winner"), `map_handicap`, `totals`, round handicaps and
  totals, odd/even kills and rounds. B maps the first two kinds.
- **Two APIs, no key for market data.** Gamma (`gamma-api.polymarket.com`) for events and
  markets; CLOB (`clob.polymarket.com`) for order books. A websocket exists for live prices
  (Sub-prompt E).
- **Rate limits** (Cloudflare, per IP, sliding windows; over the limit requests are delayed):
  Gamma `/events` 500 per 10 s, `/markets` 300 per 10 s; CLOB `/books` 500 per 10 s, 500 tokens a
  request.
- **Request budget of a mapping pass:** 1 to 3 Gamma pages (100 events each; 80 open CS2 events
  on 2026-10-26) plus 1 `/books` batch: **2 requests today**, at most 5 + ceil(tokens / 500).
  Backoff with jitter on 429 / 5xx, 3 tries, then the pass stops and writes nothing.
- **Fees.** Sports markets charge takers `fee = shares x 0.05 x p x (1 - p)` (the market's
  `feeSchedule`: rate 0.05, exponent 1): 1.25 cents a share at 0.50, 0.9 cents at 0.76.
- **Markets stay open in play.** A map market closes when its map is decided; the series market
  trades until the series ends.

## The rule (rule version 2)

A Polymarket event is a Faceoff match only when **all** hold; nothing maps by team name
alone:

1. **Team pair.** Both Polymarket team names resolve to this match's two teams. A name resolves
   through, in order: owner-approved `OVERRIDES`; normalisation (`norm`: accents and punctuation
   gone, lower case, a leading "Team" and trailing "Esports", "Gaming", "Club", "Team", "GG"
   dropped; "Academy" and other suffixes kept); Faceoff's page redirects (a renamed team's other
   name: Inner Circle Esports is IC Esports); Liquipedia team-template codes ("navi"). A name
   that could mean two Faceoff teams resolves to none.
2. **Best-of** agrees (from the title's `(BO3)`).
3. **Start** within 6 hours (Faceoff's scheduled start; with only a day, the same day or the
   next or previous one).
4. **Tournament**, by what is known of the start:
   - **Both start times known and within 6 h:** the team pair and best-of are enough (a pair
     cannot play two series within 6 h). Only a qualifier against a main event is refused (one
     title says qualifier and the other does not): a closed qualifier never matches its main
     event, even in the unlikely case of the same pair at the same time.
   - **A start missing** (Faceoff has only the day, or Polymarket gives no start): every
     significant word of Faceoff's event name appears in Polymarket's tournament text, and both
     or neither are a qualifier ("PGL Masters Bucharest 2026" agrees with "PGL Masters Bucharest
     Group Stage").

**Why version 2 (2026-10-26).** Version 1 always required the tournament words. Polymarket names
events its own way ("ESL Pro League Stage 1" for ESL Pro League Season 23, "BLAST Open Rotterdam"
for BLAST Open Spring 2026, "StarLadder StarSeries Playoffs" for StarLadder StarSeries Fall 2026,
"FISSURE PLAYGROUND Group A" for FISSURE Playground #3, "1win Private Club Playoffs" for 1win
Private Club #2), so the strict check refused 248 of 872 correct matches in the 2026 look-back
(`docs/research/lookback-model-vs-polymarket-2026-10-26.md`, "Finding for B"). With known times
the look-back matched 872 of 879, and all 869 checked settlements named the ledger's winner.
Owner-approved. `rule_version` is stored on every row, so the first write after the change
updates every row once (`content_hash` changes); identity columns stay the same where the
mapping is unchanged.

One event passes: **mapped**. Several pass: **ambiguous** (not mapped). None: a reason code
(`no_market`, `time_mismatch`, `format_mismatch`, `tournament_mismatch`). For a mapped event,
each market kind is mapped when exactly one market claims it and its two outcomes resolve to the
two teams (the orientation, which token is which team, is stored); else `no_series_market`,
`no_map_market` (map markets appear later, e.g. map 3), `several_markets` or `no_orientation`.

## The table: `market_map` (migration 0005)

Identity only: Polymarket ids, the token of each team's outcome, the fee schedule and the
resolution rules; no prices (Sub-prompt E records those). Keyed by the ledger's own `match_key`,
so Sub-prompt C joins it to ledger calls without new identity logic. Every pass writes the full
set per match (series and map1 to map<best-of>), mapped or with a reason, as **deltas**: a row
is written only when its content changed (`content_hash`). A market that disappears updates its
row; nothing is read from the table to do it. Columns: `db/DATA_DICTIONARY.md`. The table appears
in production when this is merged: the daily refresh's `pgsync` applies pending migrations.

## Liquidity: recorded, not judged

A price is only real if you could trade at it. Two numbers say how much: the **spread** (best ask
minus best bid: 0.01 means buyers and sellers agree, 0.40 means the price is guesswork) and the
**depth** (dollars offered at or near the best ask: $880 at 0.76 holds for a real trade; $3 does
not). A gap between the model and a thin market is usually the market's thinness, not an edge.
The plan keeps thin markets out of headline numbers; the floor that separates them is the
owner's to set (`market_map.LIQUIDITY_FLOOR`, TBD with the engine work). Until then each pass
reports, per side of every mapped market: best bid, best ask, fee-adjusted ask, spread and USDC
within 2 cents of the best ask (`polymarket.quote`). On 2026-10-26 the six mapped series markets
had spreads of 0.01 to 0.02 and $111 to $13,686 near the ask.

## Resolution: Polymarket vs Faceoff's ledger

Polymarket resolves CS2 from **HLTV**; Faceoff scores from Liquipedia (`data/matches.json`).
The standard series rules (stored per market in `rules`):

| Case | Polymarket | Faceoff ledger |
|---|---|---|
| Cancelled, or a tie | 50-50 | void after 7 days unplayed |
| Walkover / forfeit before the start | 50-50 | not a result (walkovers are skipped): void after 7 days |
| Forfeit once begun | the team that wins | forfeited maps count as won: the same winner |
| Postponed | resolves on the result if rescheduled within 14 days, else 50-50 | void if unplayed 7 days past its day |

The one real difference: a match postponed by 8 to 14 days resolves on Polymarket but is void in
the ledger. Map markets carry shorter rules (no walkover or mid-match forfeit clause). Scoring
(Sub-prompt F) must treat a 50-50 market as no outcome.

## Running it

    python edge/market_map.py --dry-run                 map and print the report; write nothing
    python edge/market_map.py [--report PATH]           ... and write the delta to market_map

Scheduled since Sub-prompt C: `edge/market_record.py` runs the mapping in every daily refresh
(`c-market-recording.md`). Needs `DATABASE_URL` to write.

## Acceptance (2026-10-26)

- **Coverage:** every match in the next round (PGL Masters Bucharest 2026 and Stake Ranked
  Episode 5, the 6 upcoming tracked matches with both teams known) mapped, series plus maps 1
  and 2; map 3 `no_map_market` (not listed yet). The first coverage report (2026-10-26) was removed on 2026-11-10; it is in git history.
- **Rules held on edge cases:** academy and second teams ("Eternal Fire Academy", "BIG Academy",
  "MOUZ NXT", "VP.Future") resolve to no team; no normalised name means two teams; another
  episode, PGL Bucharest vs PGL Masters Bucharest, and a qualifier vs its main event all fail the
  tournament check.
- **Deltas** (scratch schema `edge_b_test`, dropped afterwards; production untouched): first
  pass inserted every row; a repeat pass wrote nothing; removing one Polymarket event updated
  that match's 4 rows to `unmatched: no_market`, and restoring it updated them back; a `mapped`
  row without tokens was refused by the table's check.
- **Requests:** 2 per pass.
- **Thin markets:** not flagged yet, by owner decision (floor TBD); every number is recorded.

## Found on the way

- **Time zones (fixed on main before B, `f1b5ea4`):** match times written in EET, AEDT, WET/WEST,
  ULAT and 20 more zones were read as UTC; PGL Masters Bucharest showed two hours late from
  2026-10-25. After the fix Faceoff's starts equal Polymarket's to the minute. Two live ledger
  calls for that event were published between the real and the mis-read start (the ledger is
  append-only and keeps them).

## Next

- **C (ledger extension):** market price columns beside each published call, joined through
  `match_key`.
- **E (price poller):** prices for mapped tokens on a light cadence, the websocket preferred.
- **Owner:** the liquidity floor (spread and depth); `OVERRIDES` entries when a report lists an
  unresolved name.
