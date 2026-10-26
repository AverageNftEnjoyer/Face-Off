-- 0005: Polymarket CS2 markets mapped to Faceoff matches (Live Edge plan, Sub-prompt B;
-- docs/live-edge/b-market-mapping.md). Identity only: which Polymarket market is which Faceoff
-- match, which outcome token is which team, and how the market resolves. Prices and order books
-- are not stored here (they change every second; Sub-prompt E records them). The prediction
-- ledger is not touched.
--
-- market_map: one row per Faceoff match and market kind: `series` (the series winner, Polymarket
--   "moneyline") or `map1`..`map9` (that map's winner, "child_moneyline"). A tracked match with no
--   mapped series market keeps one `series` row with status `unmatched` or `ambiguous` and a reason
--   code, so coverage is a query. `match_key` is ledger_contract.match_key, the ledger's own match
--   identity. Written by edge/market_map.py as deltas: a row is inserted, or updated only when its
--   content changed (`content_hash`); unchanged rows are not written.
-- Growth: per tracked match at most 1 + best-of rows (about 150 tracked matches a month: under
--   1,000 rows a month, a few hundred bytes each). Rows are kept as the record of what was mapped.

CREATE TABLE market_map (
    match_key         text NOT NULL,
    market_kind       text NOT NULL CHECK (market_kind ~ '^(series|map[1-9])$'),
    match_id          text NOT NULL,
    event_slug        text NOT NULL,
    team_a            text NOT NULL,
    team_b            text NOT NULL,
    best_of           smallint,
    match_start       timestamptz,
    status            text NOT NULL CHECK (status IN ('mapped', 'unmatched', 'ambiguous')),
    reason            text,
    pm_event_id       text,
    pm_event_slug     text,
    pm_market_id      text,
    pm_condition_id   text,
    pm_question       text,
    pm_start          timestamptz,
    token_a           text,
    token_b           text,
    outcome_a         text,
    outcome_b         text,
    fee_schedule      jsonb,
    resolution_source text,
    rules             jsonb,
    rule_version      smallint NOT NULL,
    content_hash      text NOT NULL CHECK (content_hash ~ '^[0-9a-f]{64}$'),
    first_seen        timestamptz NOT NULL DEFAULT now(),
    updated_at        timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (match_key, market_kind),
    CHECK ((status = 'mapped') = (pm_market_id IS NOT NULL AND token_a IS NOT NULL AND token_b IS NOT NULL)),
    CHECK ((status = 'mapped') = (reason IS NULL))
);
CREATE INDEX market_map_pm_market ON market_map (pm_market_id);
CREATE INDEX market_map_event ON market_map (event_slug);
