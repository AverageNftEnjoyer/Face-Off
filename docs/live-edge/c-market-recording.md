# Live Edge, Sub-prompt C: market recording

Part of the Live Edge plan (`plan.md`). C records Polymarket prices for every mapped CS2 market
from 2026-10-26 on, so every future match counts toward the pre-registered underdog test
(`docs/research/lookback-model-vs-polymarket-2026-10-26.md`). Backend only: nothing reaches the
site, no comparison is shown to anyone, and the prediction ledger, the model, the Privacy Policy
and the Terms are untouched. Owner-approved 2026-10-26.

## What was built

- **`edge/market_record.py`**: one recording pass, no loop of its own. Run by both refresh
  workflows after the publish, as a soft step.
- **Migration `0006_market_prices.sql`**: two new tables, joined to `market_map` and the ledger
  through `match_key` (no ledger column is added or changed; `checks/ledger_verify.py` is unchanged):
  - `market_prices`: one row per (match_key, market_kind, side, source, observed_at). `book` rows:
    best bid, best ask, spread, USDC within 2 cents of each best price, tick. `history` rows: one
    `/prices-history` price. Each row carries the token id, the Polymarket market id and when it was
    fetched. Insert-only (`ON CONFLICT DO NOTHING`): a stored point is never written twice.
  - `edge_alerts`: the plan's alert log (alert time, match, market kind, side, model probability,
    market price, gap, the rule that raised it, outcome filled later). Created now, **unused until
    the engine exists**.
  - An index `market_map_mapped_start` on mapped rows' scheduled start, so the recorder's reads never
    scan the table.
- **`db/queries.py`**: `market_prices_insert`, `market_book_targets`, `market_history_due`,
  `missing_tables`. Columns: `db/DATA_DICTIONARY.md`.
- **`edge/polymarket.py`**: `price_history(token, start, end, fidelity=5)`.
- **Upgrade, 2026-10-27 (owner-approved; ML program W3)**: in play too. Migration
  `0007_market_inplay.sql` adds `market_prices.fidelity` (minutes between history points; null on
  books; old history rows marked 5) and the table `market_record_runs` (one row per pass that
  reached Neon: mode, workflow run, ok, the pass's counts, the error). `db/queries.py` gains
  `missing_columns`, `market_record_run_insert`, and `market_map_upsert(..., keep_mapped)`: a mapped
  row whose start has passed is never turned back into an unmapped one, and with `keep_mapped`
  (mapping from the working copy) a mapped row is never changed.
- **`edge/market_map.py`** report fix: the two report lists ("names no rule resolves", "events in
  tracked tournaments not mapped") now count an event the way rule version 2 matches: its
  tournament text agrees, or it starts within 6 h of an in-scope match and names that match's pair
  (for an unresolved name: one of its teams). The mapping rule itself is unchanged. The unresolved
  list is a review list: it can name the opponent in another event of a tracked team that plays
  within 6 h (on 2026-10-26, "Brute", Team Nemesis's NODWIN opponent).

## One pass

0. **Local gate.** From the data working copy alone (the bundle, else `collectors/events.discover`): if no
   tracked match starts within 24 h or started within 48 h, stop with no request and no database
   connection. With `--live` (the live refresh) the gate is the window around a match: one
   starting within 6 h or started within 4 h. The window is widened by the mapping's 6 h tolerance
   (the stored start is Polymarket's).
1. **Schema:** `migrate.migrate` (a re-run applies nothing), then the tables and the `fidelity`
   column are checked. The recorder no longer depends on another step having applied them.
2. **Mapping:** `market_map.plan`, written as deltas. The daily refresh maps from the bundle. The
   live refresh maps from the working copy's events (`collectors/events.discover`, the same events the
   bundle is built from: the planned rows were identical, hash for hash, on 2026-10-27 at five
   moments from -48 h to +72 h) and only adds rows or fills unmapped ones. So a match decided
   since the last daily run, or a map-3 market Polymarket lists late, is still recorded. If Gamma
   is unreachable the pass goes on with the stored mapping (and reports the failure).
3. **Books:** one `/books` request for both sides of every mapped market whose scheduled start
   (Polymarket's, else Faceoff's) is within the next 24 h or the last 4 h. When a market is in play
   (start to start + 4 h), 2 more snapshots of the in-play markets follow, 60 s apart, so each run
   that lands during a match gives a short series of the real in-play spread. A side with neither a
   bid nor an ask (a closed market) is skipped. `observed_at` is the book's own timestamp, so an
   unchanged book seen twice is stored once.
4. **Price windows:** mapped markets whose window (6 h before the scheduled start to 4 h after: the
   4 h keep the price after map 1 and during map 2, which rules A and B in
   `docs/research/after-map-1-2026-10-26.md` read) ended within the last 48 h and is not stored on
   both sides: `/prices-history` for both tokens, the pre-match part (T-6h to T) at 5 minutes and
   the in-play part (T to T+4h) at 1 minute (`fidelity` 5 and 1). All four requests finish before
   anything is written, so a window is never stored half. At most 40 markets a pass, oldest first.

**Never breaks a refresh, never silent.** Every pass prints one summary line, adds it to the run
page's summary, and (when it reached Neon) leaves a `market_record_runs` row. A failure (Polymarket
unreachable, the database unavailable, the tables missing, a crash) is a `::warning::` and exit 1:
the step's `continue-on-error` keeps the run green, and the run summary lists the step as needing
attention. A due match with nothing mapped is a `::notice::`. What was written before a failure is
kept. The step has a short timeout (6 min daily, 5 live).

**Why 5 minutes before the start and 1 minute after.** Before the start the price drifts and the
tests read one point (the close), which 5 minutes resolves. In play a map ends in minutes and rule B
reads the first point of a dip, which needs 1-minute points. 1-minute points before the start would
add 288 rows a market (+46%) that no test reads. The market-history backfill (W2) stores the same
grid, so recorded and backfilled series read the same way.

## Cadence, and why

- **The closing price is what matters, and it can be read afterwards.** CS2 markets trade mostly in
  the last hours before a match (Jack). GitHub's schedules are best effort (about 5 live runs a day
  arrive), so a pass rarely lands in the closing window. But CLOB `/prices-history` serves past
  points for any token, settled ones too (870 of 872 non-empty in the look-back), so the closing
  window is filled after the start: on the first pass that runs at least 4 h after it, and within
  48 h. With 4 daily runs plus the live runs, every mapped market's window gets filled.
- **Books only when a run happens.** Depth and spread cannot be recovered later. Every pass keeps a
  snapshot of the markets near their start, so the record has as many books as runs happened. Most
  are hours before the start, not at the close. In play: at ~9 landed passes a day, about 1.5
  land inside a match's 4 h window on average (3 snapshots each), so the in-play spread is
  sampled, not tracked. Close-time and dip-time depth on every match needs the engine (D / E).
- **Neon is not woken for nothing.** The local gate means a quiet run makes no connection. The live
  refresh's narrower gate keeps its passes to the hours around a match, when that workflow is
  usually writing Neon anyway.
- **Map markets that appear late** (map 3) are mapped by the next pass that lands, daily or live
  (the live refresh maps from the working copy since 2026-10-27).

## Request budget (plan section 8)

Per pass: mapping 1 to 3 Gamma `/events` pages (at most 5); books ceil(tokens / 500) `/books`
requests per snapshot (1 today), at most 3 snapshots; price windows 4 `/prices-history` requests
per market filled (2 sides x 2 fidelities; at most 160). A typical pass is about 5 to 40 requests
and the worst case is 168 (before retries). Per day, at ~18 mapped markets a day and ~9 passes
that land: ~70 history requests plus ~55 mapping and book requests, ~125 a day (worst case ~1,500). Polymarket's
limits are `/books` 500 per 10 s and `/prices-history` 1,000 per 10 s, and requests are sequential.
A gated pass makes none. Back-off with jitter on 429 / 5xx, 3 tries, then the pass stops
(`polymarket.py`). A market whose token never traded in its window returns no points and is asked
again on later passes until it is 48 h old: at most 2 requests a pass each.

## Neon growth (re-estimated 2026-10-27, with the in-play upgrade)

- **History:** (72 points at 5 minutes + 240 at 1 minute) x 2 sides = **624 rows a market**
  (measured on settled CS2 markets: exactly 72 and 240 points a side). About 150 tracked matches a
  month (100 to 148 rated series a month in 2026) x about 3.5 mapped markets = ~525 markets:
  **~330k rows a month**.
- **Books:** ~30 mapped markets from 24 h before to 4 h after their start x 2 sides = ~60 rows a
  snapshot, plus 2 in-play snapshots of ~6 markets; ~9 passes a day: **~20k rows a month**.
- **Runs:** `market_record_runs`, ~300 rows (~100 KB) a month.
- Total **~350k rows, ~115 MB a month** (~330 bytes a row with the key index), ~1.4 GB a year. The
  database is 74 MB today. Side b's price is 1 minus side a's (mean gap 0.0005 to 0.003 on four
  settled BO3s), so storing only side a's history would halve it; dropping in-play points other
  than every 5th once a match is scored would cut it by ~60%. Both are the owner's call. The reads
  are indexed and return only the rows needed, and the writes are deltas (500-row inserts).

## Verified (2026-10-26)

- **Scratch schema** `edge_c_test` (migrated 0001 to 0006, production untouched, dropped
  afterwards; seeded with 6 settled series markets that started 2 to 40 h earlier):
  - first pass: `market_map` 16 rows inserted; books 24 rows (12 markets); closing windows 6
    markets, 1,008 points (84 per side); 14 requests.
  - second pass: `market_map` 0 written (16 unchanged); history **0 new** (nothing due); books 12
    new of 24 (the 12 books whose timestamp changed since; the 12 unchanged ones were skipped by the
    key); 2 requests.
  - `market_history_due` empty afterwards; a `history` row without a price was refused by the check.
  - An empty schema (no tables): printed "migration 0006 not applied yet" and exited 0.
- **Dry run against live Polymarket:** 16 mapping rows, 12 mapped markets near their start, 24 book
  rows, no closing window due; 2 requests; no database connection.
- **Polymarket unreachable:** a warning and exit 0 (changed 2026-10-27: exit 1).

## Verified (2026-10-27, the in-play upgrade)

- **Dry runs against live Polymarket (no database):** daily mode 40 mapping rows, 30 mapped
  markets (10 BO3 series and their maps 1 and 2; map 3 not listed yet), 60 book rows, 2 requests;
  `--live` without the bundle: the same 40 rows from the working copy, 2 requests. With 6 markets
  set in play: 3 snapshots, 84 book rows, 4 requests.
- **Price windows on settled markets:** 624 rows a market (72 + 240 a side), 4 requests each,
  every key unique.
- **A throwaway local Postgres** (never Neon) at 0006 with one old 5-minute history row: the pass
  applied 0007 (and 0008), marked the old row `fidelity` 5, wrote 40 mapping rows, 60 books and 3
  seeded windows (1,872 points); a second pass wrote 0 history and 12 changed books; a history row
  without `fidelity` was refused; a started mapped row was not downgraded; `keep_mapped` left a
  mapped row alone and filled an unmapped one. Database down, Gamma down and tables missing each
  printed one warning and exited 1; Gamma down still recorded the books from the stored mapping.

## Why nothing was recorded until 2026-10-27 (diagnosis)

`market_map` and `market_prices` were empty on 2026-10-27 03:48 UTC although migration 0006 was
applied at 03:03 UTC. The recorder had **never run**:

- The C commits (`0fc956e`, `80a5f1a`) reached `main` only with the push of about 03:03 UTC on
  2026-10-27: no CI run between 40412501722 (22:26 UTC, `dbb9569`) and 40442046844 (03:03:53 UTC,
  `260485d`, the first commit on `main` that has them). 0006 was applied at 03:03:43, ten seconds
  before that CI run, so by something run at push time, most likely the pre-push page check
  (`context/context_export.py` opens the context store, which runs `migrate.migrate` on connect);
  not by a refresh.
- Every refresh before it ran older code: the last daily run (40413935154, 22:38 UTC, `dbb9569`)
  and the last live run (40431766572, 01:18 UTC, `c245cea`) list no "Record Polymarket prices"
  step. No refresh had started since the push.
- `market_map` was empty for the same reason: B's mapping is written only by the recorder (or a
  manual `edge/market_map.py` run, which was only dry-run).

Three faults would still have kept the record thin or silent once it ran, all fixed:

1. **Live passes recorded nothing on their own.** The live refresh never mapped (no bundle), so it
   depended on a daily run having mapped the match first. On 2026-10-26 only 5 of 96 live runs and
   4 daily runs landed, so a match decided (or a map-3 market listed) between two daily runs was
   never recorded. And `books: 0 markets` printed as a normal line. Now the live pass maps from the
   working copy and an empty result while matches are due is a notice.
2. **Failures were indistinguishable from success.** The script exited 0 on every failure and the
   step added `|| echo`, so the run summary always showed the step as passed. Now a failure exits
   1 (the run stays green), and every pass that reached Neon leaves a `market_record_runs` row.
3. **The schema came from other steps.** The recorder needed pgsync (daily) or a push's page check
   to have applied its migration; a live run with unchanged data never runs pgsync. It now applies
   its own migrations.

Also guarded: a mapped row whose match has started is never downgraded to unmapped when its
Polymarket event closes and drops out of the listing, so the window is still filled after the
match.

## How the pre-registered test will read it

The test (registered 2026-10-26): on matches after 2026-10-26, for the market's underdog where the
model's published probability is at least 5 points above the closing price, the mean of (won minus
closing price) is above zero, with a one-sided 95% interval excluding zero. It is checked at 100,
200 and 300 qualifying matches and reported as a gap finding.

- **Closing price** = the last `history` row with `observed_at` at or before the scheduled start
  (`market_map.pm_start`, else `match_start`), `market_kind = 'series'`. Side `a` is team_a's token,
  so team_a's closing price is that point; the underdog is the side priced below 0.5. The look-back
  used team A's token only; both sides are stored here, and they should sum to about 1.
- **Model probability** = the ledger's live champion entry for the same `match_key`, published
  before the start (`prob_a`, the published probability).
- **Won** = the ledger's scored outcome. A Polymarket 50-50 resolution, or a ledger void, is no
  outcome (`b-market-mapping.md`, Resolution).
- Books near the start can later split the result by spread and depth once the liquidity floor is set.

## Open items for D / E

- **Close-time books:** only an always-on engine (D) can snapshot the book in the final minutes and
  use the websocket (E). Until then, books are wherever a run happened to land.
- **E's columns:** the plan's "price columns beside each call" are this table, joined by `match_key`
  and time. E writes `book` rows (or a `ws` source, with a new migration widening the check), and
  marks stale prices.
- **Alerts:** `edge_alerts` waits for the engine and a measured band (F / J). No alert is raised
  anywhere today.
- **Liquidity floor:** still Jack's to set. Every number is recorded, and nothing is labelled.
- **Scheduled vs real start:** the window uses Polymarket's scheduled start. A match that started
  late traded a little longer (the look-back's caveat).
