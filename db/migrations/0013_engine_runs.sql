-- 0013: the live engine's heartbeat (Live Edge D/E, owner decision 2026-11-02;
-- docs/live-edge/d-engine.md). market_record_runs.mode gains 'engine': the always-on process
-- (engine/live_engine.py) writes one row per database cycle (every ~10 minutes while a mapped
-- market is within 24 h of its start or in play, hourly otherwise), with its counts (markets
-- polled, Polymarket requests, book rows written, rows still queued) or the error that stopped
-- the cycle. Its book rows go to market_prices as source 'book' like the recorder's (no change
-- there). Growth of market_record_runs with this change: per engine cycle, at most 144 a day,
-- ~4.4k rows (~1.5 MB) a month in a month of daily matches; hourly (~720 a month) when idle.
-- The prediction ledger is not touched.
ALTER TABLE market_record_runs DROP CONSTRAINT market_record_runs_mode_check;
ALTER TABLE market_record_runs ADD CONSTRAINT market_record_runs_mode_check
    CHECK (mode IN ('daily', 'live', 'manual', 'engine'));
