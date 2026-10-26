-- 0006: Polymarket prices recorded for mapped markets, and the edge alert log (Live Edge plan,
-- Sub-prompt C; docs/live-edge/c-market-recording.md). New tables only: the prediction ledger and
-- its columns are not touched; both tables join to it (and to market_map) through `match_key`.
--
-- market_prices: one row per (match_key, market_kind, side, source, observed_at). Two sources:
--   `book`    a CLOB /books snapshot of one outcome token, taken when a recorder pass runs: best
--             bid / ask, spread, USDC within 2 cents of each best price, tick. Depth and spread
--             cannot be read back later, so each pass that runs keeps what it saw.
--   `history` a CLOB /prices-history point (5-minute fidelity, a traded / mid price, not the best
--             ask): the closing window T-6h..T+1h around Polymarket's scheduled start, filled once
--             the window has passed (prices-history serves settled markets too).
--   `side` a / b is market_map's team_a / team_b token. Insert-only from code
--   (queries.market_prices_insert, ON CONFLICT DO NOTHING): re-inserting a stored point is a no-op.
-- Growth: per mapped market, per point. History: 84 points (7 h at 5 min) x 2 sides = 168 rows a
--   market; about 150 tracked matches a month x ~3.5 mapped markets (series + maps) = ~90k rows a
--   month. Books: one row per side per mapped market starting within 24 h (or started within 3 h)
--   per recorder pass: ~40 rows a pass x ~10 passes a day = ~12k rows a month. ~100k rows a month,
--   about 250 bytes each with the key index: ~25 MB a month. Rows are the record the pre-registered
--   test is scored on; a compaction (e.g. history beyond the closing point after scoring) is a
--   later owner decision.
--
-- edge_alerts: the plan's alert log (section 3: every alert and its outcome is logged). Created now,
--   unused until the engine (Sub-prompts D / E / K) raises alerts; only `outcome` / `outcome_at` are
--   filled later. Growth: per alert raised (none today).

CREATE TABLE market_prices (
    match_key     text NOT NULL,
    market_kind   text NOT NULL CHECK (market_kind ~ '^(series|map[1-9])$'),
    side          text NOT NULL CHECK (side IN ('a', 'b')),
    source        text NOT NULL CHECK (source IN ('book', 'history')),
    observed_at   timestamptz NOT NULL,
    token_id      text NOT NULL,
    pm_market_id  text NOT NULL,
    price         double precision CHECK (price BETWEEN 0 AND 1),
    best_bid      double precision CHECK (best_bid BETWEEN 0 AND 1),
    best_ask      double precision CHECK (best_ask BETWEEN 0 AND 1),
    spread        double precision,
    ask_depth_usd double precision,
    bid_depth_usd double precision,
    tick          double precision,
    fetched_at    timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (match_key, market_kind, side, source, observed_at),
    CHECK ((source = 'history') = (price IS NOT NULL)),
    CHECK (source = 'book' OR (best_bid IS NULL AND best_ask IS NULL AND spread IS NULL
                               AND ask_depth_usd IS NULL AND bid_depth_usd IS NULL AND tick IS NULL))
);

-- the recorder's reads select mapped markets by their scheduled start (Polymarket's, else Faceoff's)
CREATE INDEX market_map_mapped_start ON market_map ((COALESCE(pm_start, match_start))) WHERE status = 'mapped';

CREATE TABLE edge_alerts (
    alert_id      bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    alert_at      timestamptz NOT NULL,
    match_key     text NOT NULL,
    market_kind   text NOT NULL CHECK (market_kind ~ '^(series|map[1-9])$'),
    side          text NOT NULL CHECK (side IN ('a', 'b')),
    model_prob    double precision NOT NULL CHECK (model_prob BETWEEN 0 AND 1),
    market_price  double precision NOT NULL CHECK (market_price BETWEEN 0 AND 1),
    gap           double precision NOT NULL,
    rule          text NOT NULL,
    outcome       text CHECK (outcome IN ('won', 'lost', 'void')),
    outcome_at    timestamptz,
    CHECK ((outcome IS NULL) = (outcome_at IS NULL)),
    UNIQUE (match_key, market_kind, side, rule, alert_at)
);
CREATE INDEX edge_alerts_match ON edge_alerts (match_key);
