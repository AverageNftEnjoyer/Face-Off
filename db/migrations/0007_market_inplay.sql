-- 0007: in-play market recording and the recorder's run log (Live Edge C upgrade, ML program W3,
-- approved by the owner 2026-10-27; docs/live-edge/c-market-recording.md). market_prices gains
-- one column; one new table. The prediction ledger is not touched.
--
-- market_prices.fidelity: the minutes between /prices-history points a `history` row was fetched
--   at (NULL on `book` rows). The recorder reads the pre-match window (T-6h..T) at 5 minutes and
--   the in-play window (T..T+4h) at 1 minute; the market-history backfill (W2) writes the same
--   way. Polymarket's 1-minute and 5-minute grids do not share timestamps, so a 5- and a 1-minute
--   point never collide on the key; `fidelity` says which grid a point is from. History rows
--   written before this migration were all 5-minute (0006), and are marked so.
-- Growth of market_prices with this change: per mapped market, per point. History: (72 points
--   at 5 min + 240 at 1 min) x 2 sides = 624 rows a market (was 240). Books: one row per side per
--   market from 24 h before the start to 4 h after it, per recorder pass, plus 2 extra in-play
--   snapshots a pass. At ~150 tracked matches a month x ~3.5 mapped markets: ~330k history rows
--   + ~20k book rows a month, ~330 bytes a row with the key index: ~115 MB a month
--   (edge/market_record.py states the arithmetic).
--
-- market_record_runs: one row per recorder pass that reached the database (a pass the local gate
--   stops makes no connection and no row), with what it did or the error that stopped it, so a
--   silent zero is a query: SELECT * FROM market_record_runs ORDER BY run_at DESC LIMIT 10.
--   Insert-only (queries.market_record_run_insert). Growth: per connected pass, about 10 a day:
--   ~300 rows (~100 KB) a month.

ALTER TABLE market_prices ADD COLUMN fidelity smallint CHECK (fidelity BETWEEN 1 AND 1440);
UPDATE market_prices SET fidelity = 5 WHERE source = 'history' AND fidelity IS NULL;
ALTER TABLE market_prices ADD CONSTRAINT market_prices_fidelity_history
    CHECK ((source = 'history') = (fidelity IS NOT NULL));

CREATE TABLE market_record_runs (
    run_id        bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    run_at        timestamptz NOT NULL DEFAULT now(),
    mode          text NOT NULL CHECK (mode IN ('daily', 'live', 'manual')),
    workflow_run  text,
    ok            boolean NOT NULL,
    summary       jsonb NOT NULL,
    error         text,
    CHECK (ok = (error IS NULL))
);
CREATE INDEX market_record_runs_at ON market_record_runs (run_at);
