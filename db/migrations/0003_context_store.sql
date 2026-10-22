-- 0003: the context plane's store (B-tier and lower series with environment, lineups and
-- lineage; context/context_store.py). Postgres is the record: data/context_store.json is gone
-- (its last version is imported once by the first refresh after this migration).
--
-- context_records: one row per canonical context record (context_contract 5.1), keyed by
--   match_id. `record` holds the record as context_store writes it; every other column is
--   generated from it for queries. Durable: records are upserted, never deleted (a series
--   the source no longer lists keeps its row with lineage.absent_since).
-- context_meta: the store's header (schema, api, refreshed, pool, envs), one row per key.

CREATE TABLE context_records (
    match_id     text PRIMARY KEY,
    record       jsonb NOT NULL,
    date         date GENERATED ALWAYS AS (ledger_date(record ->> 'date')) STORED,
    event        text GENERATED ALWAYS AS (record ->> 'event') STORED,
    event_page   text GENERATED ALWAYS AS (record ->> 'event_page') STORED,
    tier         text GENERATED ALWAYS AS (record ->> 'tier') STORED,
    kind         text GENERATED ALWAYS AS (record ->> 'kind') STORED,
    team_a       text GENERATED ALWAYS AS (record -> 'teams' ->> 0) STORED,
    team_b       text GENERATED ALWAYS AS (record -> 'teams' ->> 1) STORED,
    winner       text GENERATED ALWAYS AS (record ->> 'winner') STORED,
    environment  text GENERATED ALWAYS AS (record ->> 'environment') STORED,
    rev          integer GENERATED ALWAYS AS ((record -> 'lineage' ->> 'rev')::integer) STORED,
    absent_since date GENERATED ALWAYS AS (ledger_date(record -> 'lineage' ->> 'absent_since')) STORED,
    updated_at   timestamptz NOT NULL DEFAULT now(),
    CHECK (record ->> 'match_id' = match_id)
);
CREATE INDEX context_records_date ON context_records (date);
CREATE INDEX context_records_team_a ON context_records (team_a, date);
CREATE INDEX context_records_team_b ON context_records (team_b, date);
CREATE INDEX context_records_event_page ON context_records (event_page);

CREATE TABLE context_meta (
    key        text PRIMARY KEY,
    value      jsonb NOT NULL,
    updated_at timestamptz NOT NULL DEFAULT now()
);
