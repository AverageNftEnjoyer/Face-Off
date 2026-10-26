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
- **`edge/market_map.py`** report fix: the two report lists ("names no rule resolves", "events in
  tracked tournaments not mapped") now count an event the way rule version 2 matches: its
  tournament text agrees, or it starts within 6 h of an in-scope match and names that match's pair
  (for an unresolved name: one of its teams). The mapping rule itself is unchanged. The unresolved
  list is a review list: it can name the opponent in another event of a tracked team that plays
  within 6 h (on 2026-10-26, "Brute", Team Nemesis's NODWIN opponent).

## One pass

0. **Local gate.** From the data working copy alone (the bundle, else `viewer/events.discover`): if no
   tracked match starts within 24 h or started within 48 h, stop with no request and no database
   connection. With `--live` (the live refresh) the gate is the closing window only: a match
   starting within 6 h or started within 3 h. The window is widened by the mapping's 6 h tolerance
   (the stored start is Polymarket's).
1. **Mapping** (daily refresh only: it needs the bundle): `market_map.plan`, written as deltas.
   The live refresh uses the stored mapping.
2. **Books:** one `/books` request for both sides of every mapped market whose scheduled start
   (Polymarket's, else Faceoff's) is within the next 24 h or the last 3 h. A side with neither a
   bid nor an ask (a closed market) is skipped. `observed_at` is the book's own timestamp, so an
   unchanged book seen twice is stored once.
3. **Closing windows:** mapped markets whose window (6 h before the scheduled start to 4 h after: the 4 h keep the price just after map 1, which the
   pre-registered map-1 test in `docs/research/after-map-1-2026-10-26.md` reads)
   ended within the last 48 h and is not stored on both sides: `/prices-history` at 5-minute
   fidelity for both tokens. At most 40 markets a pass, oldest first; the rest wait for the next.

Exit 0 always: Polymarket unreachable, the database unavailable or the tables missing print a
warning; what was written before a failure is kept. The workflow step also has
`continue-on-error` and a short timeout.

## Cadence, and why

- **The closing price is what matters, and it can be read afterwards.** CS2 markets trade mostly in
  the last hours before a match (Jack). GitHub's schedules are best effort (about 6 live runs a day
  arrive), so a pass rarely lands in the closing window. But CLOB `/prices-history` serves past
  points for any token, settled ones too (870 of 872 non-empty in the look-back), so the closing
  window is filled after the start: on the first pass that runs at least 4 h after it, and within
  48 h. With 4 daily runs plus the live runs, every mapped market's window gets filled.
- **Books only when a run happens.** Depth and spread cannot be recovered later. Every pass keeps a
  snapshot of the markets near their start, so the record has as many books as runs happened. Most
  are hours before the start, not at the close. Close-time depth needs the engine (D / E).
- **Neon is not woken for nothing.** The local gate means a quiet run makes no connection. The live
  refresh's narrower gate keeps its passes to the hours around a match, when that workflow is
  usually writing Neon anyway.
- **Map markets that appear late** (map 3) are mapped by the daily refresh's next pass. The live
  refresh does not re-map (it has no bundle).

## Request budget (plan section 8)

Per pass: mapping 1 to 3 Gamma `/events` pages (at most 5); books ceil(tokens / 500) `/books`
requests (1 today); closing windows 2 `/prices-history` requests per market filled (at most 80).
A typical pass is about 5 to 25 requests and the worst case is 86 (before retries). Polymarket's
limits are `/books` 500 per 10 s and `/prices-history` 1,000 per 10 s, and requests are sequential.
A gated pass makes none. Back-off with jitter on 429 / 5xx, 3 tries, then the pass stops
(`polymarket.py`). A market whose token never traded in its window returns no points and is asked
again on later passes until it is 48 h old: at most 2 requests a pass each.

## Neon growth

- **History:** 120 points (10 h at 5 minutes) x 2 sides = 240 rows a market. About 150 tracked
  matches a month x about 3.5 mapped markets (series and maps) = **~126k rows a month**.
- **Books:** about 40 rows a pass (20 markets near their start x 2 sides) x about 10 passes a day =
  **~12k rows a month**.
- Total about 140k rows (~35 MB with the key index) a month, about 420 MB a year. The 0.25 CU plan's
  compute is the scarcer resource: the reads are indexed and return only the rows needed, and the
  writes are deltas (500-row inserts). A later compaction (e.g. dropping history points other than
  the closing one once a match is scored) is an owner decision.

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
- **Polymarket unreachable:** a warning and exit 0.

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
