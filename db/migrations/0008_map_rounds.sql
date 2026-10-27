-- 0008: per-map round scores of every rated (S/A) series (ML program, workstream W1;
-- docs/research/ml-program-2026-10-27.md). A model input only: the site never reads it.
--
-- map_rounds: one row per row of `maps` of a `main` series (data/matches.json), same key
--   (series_id, map_number 1-based in play order). Rounds by half and side, team_a's
--   first-half side and overtime, parsed from the cached Liquipedia page the series came from
--   (collectors/map_rounds.py) and oriented to the series' team_a / team_b. A map whose page
--   gives no rounds keeps a row with status 'missing' (rounds NULL), so coverage is a query.
--   Written by db/pgsync.py after each refresh as deltas (queries.upsert_map_rounds): a row is
--   inserted, or updated only when its rounds changed (IS DISTINCT FROM); rows of maps that no
--   longer exist go with the map (ON DELETE CASCADE) or the snapshot reconcile.
--   Point in time: a row is the outcome of its series on series.date; a feature for a match on
--   day D reads only rows of series dated before D.
-- Growth: per rated map played: about 2,000 rows a year (~900 S/A series a year), ~100 bytes a
--   row; 5,486 rows on 2026-10-27.

CREATE TABLE map_rounds (
    series_id      text NOT NULL,
    map_number     smallint NOT NULL CHECK (map_number >= 1),
    status         text NOT NULL CHECK (status IN ('ok', 'score_only', 'partial', 'forfeit', 'missing')),
    rounds_a       smallint CHECK (rounds_a >= 0),
    rounds_b       smallint CHECK (rounds_b >= 0),
    a_t_rounds     smallint CHECK (a_t_rounds >= 0),
    a_ct_rounds    smallint CHECK (a_ct_rounds >= 0),
    b_t_rounds     smallint CHECK (b_t_rounds >= 0),
    b_ct_rounds    smallint CHECK (b_ct_rounds >= 0),
    a_first_side   text CHECK (a_first_side IN ('t', 'ct')),
    ot_count       smallint NOT NULL DEFAULT 0 CHECK (ot_count >= 0),
    ot_rounds_a    smallint NOT NULL DEFAULT 0 CHECK (ot_rounds_a >= 0),
    ot_rounds_b    smallint NOT NULL DEFAULT 0 CHECK (ot_rounds_b >= 0),
    ot_rounds      jsonb NOT NULL DEFAULT '[]'::jsonb CHECK (jsonb_typeof(ot_rounds) = 'array'),
    missing        boolean GENERATED ALWAYS AS (rounds_a IS NULL OR rounds_b IS NULL) STORED,
    source_page    text,
    source_fetched timestamptz,
    parser_version smallint NOT NULL,
    updated_at     timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (series_id, map_number),
    FOREIGN KEY (series_id, map_number) REFERENCES maps (series_id, map_number) ON DELETE CASCADE,
    CHECK ((rounds_a IS NULL) = (rounds_b IS NULL)),
    CHECK ((status IN ('ok', 'score_only')) = (rounds_a IS NOT NULL)),
    CHECK (status <> 'ok' OR (a_t_rounds IS NOT NULL AND a_ct_rounds IS NOT NULL
                              AND b_t_rounds IS NOT NULL AND b_ct_rounds IS NOT NULL)),
    CHECK (status = 'ok' OR (ot_count = 0 AND ot_rounds_a = 0 AND ot_rounds_b = 0)),
    CHECK (jsonb_array_length(ot_rounds) = ot_count)
);
