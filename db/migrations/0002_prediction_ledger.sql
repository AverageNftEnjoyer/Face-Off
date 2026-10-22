-- 0002: the prediction ledger's store (ADR-L4, docs/architecture/prediction-ledger.md, "Store").
--
-- prediction_ledger: one row per ledger line (entry / status / score), append-only.
--   seq, prev_hash, entry_hash, line   the hash chain, exactly as ledger_store computes it:
--                                      line = the canonical JSON (ledger_contract.canon) of the
--                                      record with its seq and prev; entry_hash = sha256(line);
--                                      prev_hash = the previous row's entry_hash ('' for seq 1)
--   every other column                 GENERATED from line, so a column can never disagree
--                                      with the hashed text
--   supersedes                         the one column not in the line: the prediction_id the
--                                      entry replaced (null for a first call), part of the
--                                      idempotency key so a call that changes back is recorded
-- Rewrites are refused twice over: the writer role has INSERT / SELECT only, and triggers
-- reject UPDATE, DELETE and TRUNCATE for every role. A third trigger checks each insert
-- extends the chain (seq = head + 1, prev_hash = head's entry_hash, entry_hash = sha256(line)).
--
-- ledger_audit_steps: the state-delta audit's comparisons (ledger_audit), rebuilt by each
-- refresh from the ledger; derived data, rewritten as a whole.

-- text -> timestamptz / date for generated columns. The ledger writes ISO 8601 with an
-- explicit offset (Z or +hh:mm) and dates as YYYY-MM-DD, which parse the same under any
-- TimeZone / DateStyle, so declaring these immutable is safe for this table's values.
CREATE FUNCTION ledger_ts(t text) RETURNS timestamptz
    LANGUAGE plpgsql IMMUTABLE STRICT AS $$ BEGIN RETURN t::timestamptz; END $$;
CREATE FUNCTION ledger_date(t text) RETURNS date
    LANGUAGE plpgsql IMMUTABLE STRICT AS $$ BEGIN RETURN to_date(t, 'YYYY-MM-DD'); END $$;

CREATE TABLE prediction_ledger (
    seq             bigint PRIMARY KEY CHECK (seq >= 1),
    prev_hash       text NOT NULL,
    entry_hash      text NOT NULL UNIQUE,
    line            text NOT NULL,
    supersedes      text,
    kind            text GENERATED ALWAYS AS (line::jsonb ->> 'kind') STORED,
    prediction_id   text GENERATED ALWAYS AS (line::jsonb ->> 'prediction_id') STORED,
    schema_version  integer GENERATED ALWAYS AS ((line::jsonb ->> 'schema')::integer) STORED,
    match_key       text GENERATED ALWAYS AS (line::jsonb ->> 'match_key') STORED,
    origin          text GENERATED ALWAYS AS (CASE WHEN line::jsonb ->> 'kind' = 'entry'
                                              THEN coalesce(line::jsonb ->> 'origin', 'live') END) STORED,
    source          jsonb GENERATED ALWAYS AS (line::jsonb -> 'source') STORED,
    recorded_at     timestamptz GENERATED ALWAYS AS (ledger_ts(line::jsonb ->> 'recorded_at')) STORED,
    pit_caveats     jsonb GENERATED ALWAYS AS (line::jsonb -> 'pit_caveats') STORED,
    match_ref       jsonb GENERATED ALWAYS AS (line::jsonb -> 'match_ref') STORED,
    source_id       text GENERATED ALWAYS AS (line::jsonb -> 'match_ref' ->> 'source_id') STORED,
    event           text GENERATED ALWAYS AS (line::jsonb -> 'match_ref' ->> 'event') STORED,
    event_slug      text GENERATED ALWAYS AS (line::jsonb -> 'match_ref' ->> 'event_slug') STORED,
    tier            text GENERATED ALWAYS AS (line::jsonb -> 'match_ref' ->> 'tier') STORED,
    stage           text GENERATED ALWAYS AS (line::jsonb -> 'match_ref' ->> 'stage') STORED,
    team_a          text GENERATED ALWAYS AS (line::jsonb -> 'match_ref' ->> 'team_a') STORED,
    team_b          text GENERATED ALWAYS AS (line::jsonb -> 'match_ref' ->> 'team_b') STORED,
    best_of         integer GENERATED ALWAYS AS ((line::jsonb -> 'match_ref' ->> 'best_of')::integer) STORED,
    match_day       date GENERATED ALWAYS AS (ledger_date(line::jsonb -> 'match_ref' ->> 'day')) STORED,
    match_start     timestamptz GENERATED ALWAYS AS (ledger_ts(line::jsonb -> 'match_ref' ->> 'start')) STORED,
    published_at    timestamptz GENERATED ALWAYS AS (ledger_ts(line::jsonb ->> 'published_at')) STORED,
    model_version   jsonb GENERATED ALWAYS AS (line::jsonb -> 'model_version') STORED,
    model_key       text GENERATED ALWAYS AS ((line::jsonb -> 'model_version' ->> 'code') || '-' ||
                                              (line::jsonb -> 'model_version' ->> 'config')) STORED,
    probability     double precision GENERATED ALWAYS AS ((line::jsonb ->> 'probability')::double precision) STORED,
    prob_a          double precision GENERATED ALWAYS AS ((line::jsonb ->> 'prob_a')::double precision) STORED,
    baseline_prob_a double precision GENERATED ALWAYS AS ((line::jsonb ->> 'baseline_prob_a')::double precision) STORED,
    pick            text GENERATED ALWAYS AS (line::jsonb ->> 'pick') STORED,
    scoreline       text GENERATED ALWAYS AS (line::jsonb ->> 'scoreline') STORED,
    gate_state      jsonb GENERATED ALWAYS AS (line::jsonb -> 'gate_state') STORED,
    state_snapshot  jsonb GENERATED ALWAYS AS (line::jsonb -> 'state_snapshot') STORED,
    state_hash      text GENERATED ALWAYS AS (line::jsonb ->> 'state_hash') STORED,
    input_hash      text GENERATED ALWAYS AS (line::jsonb ->> 'input_hash') STORED,
    status          text GENERATED ALWAYS AS (line::jsonb ->> 'status') STORED,
    status_at       timestamptz GENERATED ALWAYS AS (ledger_ts(line::jsonb ->> 'at')) STORED,
    status_reason   text GENERATED ALWAYS AS (line::jsonb ->> 'reason') STORED,
    status_by       text GENERATED ALWAYS AS (line::jsonb ->> 'by') STORED,
    outcome         jsonb GENERATED ALWAYS AS (line::jsonb -> 'outcome') STORED,
    outcome_winner  text GENERATED ALWAYS AS (line::jsonb -> 'outcome' ->> 'winner') STORED,
    outcome_date    date GENERATED ALWAYS AS (ledger_date(line::jsonb -> 'outcome' ->> 'date')) STORED,
    scored_at       timestamptz GENERATED ALWAYS AS (ledger_ts(line::jsonb ->> 'scored_at')) STORED,
    log_loss        double precision GENERATED ALWAYS AS ((line::jsonb ->> 'log_loss')::double precision) STORED,
    brier           double precision GENERATED ALWAYS AS ((line::jsonb ->> 'brier')::double precision) STORED,
    CHECK ((seq = 1) = (prev_hash = '')),
    CHECK (line::jsonb ->> 'kind' IN ('entry', 'status', 'score'))
);

-- the idempotency key (match_key, state_hash, model_key), plus the entry it replaced
CREATE UNIQUE INDEX prediction_ledger_idem ON prediction_ledger
    (match_key, state_hash, model_key, coalesce(supersedes, '')) WHERE kind = 'entry';
CREATE UNIQUE INDEX prediction_ledger_entry_id ON prediction_ledger (prediction_id) WHERE kind = 'entry';
CREATE INDEX prediction_ledger_pid ON prediction_ledger (prediction_id);
CREATE INDEX prediction_ledger_match_day ON prediction_ledger (match_day);
CREATE INDEX prediction_ledger_origin ON prediction_ledger (origin);
CREATE INDEX prediction_ledger_team_a ON prediction_ledger (team_a);
CREATE INDEX prediction_ledger_team_b ON prediction_ledger (team_b);

CREATE FUNCTION prediction_ledger_extend() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    head_seq bigint;
    head_hash text;
BEGIN
    SELECT seq, entry_hash INTO head_seq, head_hash FROM prediction_ledger ORDER BY seq DESC LIMIT 1;
    IF NEW.seq <> coalesce(head_seq, 0) + 1 OR NEW.prev_hash <> coalesce(head_hash, '') THEN
        RAISE EXCEPTION 'prediction_ledger: seq % does not extend the chain (head seq %)', NEW.seq, coalesce(head_seq, 0);
    END IF;
    IF NEW.entry_hash <> encode(sha256(convert_to(NEW.line, 'UTF8')), 'hex') THEN
        RAISE EXCEPTION 'prediction_ledger: seq % entry_hash is not sha256 of its line', NEW.seq;
    END IF;
    IF (NEW.line::jsonb ->> 'seq')::bigint IS DISTINCT FROM NEW.seq
       OR (NEW.line::jsonb ->> 'prev') IS DISTINCT FROM NEW.prev_hash THEN
        RAISE EXCEPTION 'prediction_ledger: seq % line carries another seq / prev', NEW.seq;
    END IF;
    RETURN NEW;
END $$;

CREATE FUNCTION prediction_ledger_refuse() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'prediction_ledger is append-only: % refused (a correction is a new row)', TG_OP;
END $$;

CREATE TRIGGER prediction_ledger_extend BEFORE INSERT ON prediction_ledger
    FOR EACH ROW EXECUTE FUNCTION prediction_ledger_extend();
CREATE TRIGGER prediction_ledger_no_rewrite BEFORE UPDATE OR DELETE ON prediction_ledger
    FOR EACH ROW EXECUTE FUNCTION prediction_ledger_refuse();
CREATE TRIGGER prediction_ledger_no_truncate BEFORE TRUNCATE ON prediction_ledger
    FOR EACH STATEMENT EXECUTE FUNCTION prediction_ledger_refuse();

CREATE TABLE ledger_audit_steps (
    from_id         text NOT NULL,
    to_id           text NOT NULL,
    pair_x          text NOT NULL,
    pair_y          text NOT NULL,
    same_match      boolean NOT NULL,
    class           text NOT NULL,
    p_from          double precision NOT NULL,
    p_to            double precision NOT NULL,
    origin_to       text,
    published_at_to text,
    flag_id         text,
    delta           jsonb NOT NULL,
    computed_at     timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (from_id, to_id)
);
CREATE INDEX ledger_audit_steps_pair ON ledger_audit_steps (pair_x, pair_y);

-- the pipeline's ledger writer: INSERT / SELECT on the ledger, nothing else. A role
-- without login: the connecting role (DATABASE_URL) is granted it and switches to it
-- (SET LOCAL ROLE) for every ledger write (ledger_store). Roles are cluster-wide, so a
-- second schema (a test's scratch schema) reuses it.
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'faceoff_ledger_writer') THEN
        CREATE ROLE faceoff_ledger_writer NOLOGIN;
    END IF;
    EXECUTE format('GRANT faceoff_ledger_writer TO %I', current_user);
    EXECUTE format('GRANT USAGE ON SCHEMA %I TO faceoff_ledger_writer', current_schema());
END $$;
REVOKE ALL ON prediction_ledger FROM PUBLIC;
GRANT SELECT, INSERT ON prediction_ledger TO faceoff_ledger_writer;
