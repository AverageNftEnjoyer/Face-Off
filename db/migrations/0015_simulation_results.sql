-- 0015: append-only Monte Carlo challenger results beside, never inside, the
-- hash-chained prediction ledger. A row anchors to the exact immutable ledger
-- entry by entry_hash. recorded_at is database time and is never supplied by
-- the simulator.

CREATE TABLE simulation_results (
    simulation_id          text PRIMARY KEY,
    anchor_entry_hash      text NOT NULL,
    champion_prediction_id text NOT NULL,
    match_key              text NOT NULL,
    model_version          text NOT NULL,
    engine_input_hash      text NOT NULL,
    inputs_hash             text NOT NULL,
    seed                    text NOT NULL,
    sims_run                integer NOT NULL CHECK (sims_run = 10000),
    generated_at            timestamptz NOT NULL,
    pricing_hash            text NOT NULL,
    result                  jsonb NOT NULL,
    recorded_at             timestamptz NOT NULL DEFAULT now(),
    UNIQUE (champion_prediction_id, model_version, engine_input_hash, inputs_hash, seed),
    CHECK (result ->> 'match_id' = match_key),
    CHECK (result ->> 'model_version' = model_version),
    CHECK (result ->> 'inputs_hash' = inputs_hash),
    CHECK (result ->> 'seed' = seed),
    CHECK ((result ->> 'sims_run')::integer = sims_run),
    CHECK (coalesce((result ->> 'insufficient_data')::boolean, true) = false),
    CHECK (coalesce((result -> 'cross_check' ->> 'passed')::boolean, false) = true)
);
CREATE INDEX simulation_results_match_recorded
    ON simulation_results (match_key, model_version, recorded_at DESC);
CREATE INDEX simulation_results_prediction
    ON simulation_results (champion_prediction_id, recorded_at DESC);

CREATE FUNCTION simulation_results_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    anchor_prediction text;
    anchor_match text;
    anchor_kind text;
BEGIN
    SELECT prediction_id, match_key, kind
      INTO anchor_prediction, anchor_match, anchor_kind
      FROM prediction_ledger
     WHERE entry_hash = NEW.anchor_entry_hash;
    IF anchor_kind IS DISTINCT FROM 'entry'
       OR anchor_prediction IS DISTINCT FROM NEW.champion_prediction_id
       OR anchor_match IS DISTINCT FROM NEW.match_key THEN
        RAISE EXCEPTION 'simulation result does not match its champion ledger anchor';
    END IF;
    RETURN NEW;
END $$;

CREATE TRIGGER simulation_results_anchor
    BEFORE INSERT ON simulation_results
    FOR EACH ROW EXECUTE FUNCTION simulation_results_guard();
CREATE TRIGGER simulation_results_no_rewrite
    BEFORE UPDATE OR DELETE ON simulation_results
    FOR EACH ROW EXECUTE FUNCTION prediction_ledger_refuse();
CREATE TRIGGER simulation_results_no_truncate
    BEFORE TRUNCATE ON simulation_results
    FOR EACH STATEMENT EXECUTE FUNCTION prediction_ledger_refuse();

REVOKE ALL ON simulation_results FROM PUBLIC;
REVOKE UPDATE, DELETE, TRUNCATE ON simulation_results FROM faceoff_writer;
GRANT SELECT, INSERT ON simulation_results TO faceoff_ledger_writer;
