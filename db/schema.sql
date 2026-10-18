-- Migration 0001: the Face-Off Postgres schema (Postgres 18, stock, no extensions).
-- Applied by db/migrate.py in one transaction and recorded in schema_migrations;
-- never edit this file once applied anywhere (the runner refuses a changed
-- checksum): add db/migrations/NNNN_<name>.sql instead.
-- Every table and column is described in db/DATA_DICTIONARY.md.

-- One row per series of data/matches.json (source main) and
-- data/matches_lower.json (source lower). Mapping: db/pgrows.py.
CREATE TABLE series (
    series_id    text PRIMARY KEY,
    source       text NOT NULL CHECK (source IN ('main', 'lower')),
    ord          integer NOT NULL,
    date         date NOT NULL,
    event        text,
    event_page   text,
    tier         text,
    kind         text,
    best_of      smallint,
    team_a       text NOT NULL,
    team_b       text NOT NULL,
    winner       text NOT NULL,
    ext_match_id text,
    extra        jsonb,
    updated_at   timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX series_source_ord_idx ON series (source, ord);
CREATE INDEX series_date_idx ON series (date);
CREATE INDEX series_team_a_date_idx ON series (team_a, date);
CREATE INDEX series_team_b_date_idx ON series (team_b, date);
CREATE INDEX series_event_page_idx ON series (event_page);

-- One row per map of a series, 1-based in play order.
CREATE TABLE maps (
    series_id  text NOT NULL REFERENCES series (series_id) ON DELETE CASCADE,
    map_number smallint NOT NULL,
    map_name   text NOT NULL,
    winner     text,
    score_a    smallint,
    score_b    smallint,
    PRIMARY KEY (series_id, map_number)
);

-- Per-player kills and deaths per map. Empty until a data source exists.
CREATE TABLE player_map_stats (
    series_id  text NOT NULL,
    map_number smallint NOT NULL,
    player     text NOT NULL CHECK (player = lower(player)),
    team       text NOT NULL,
    kills      smallint NOT NULL CHECK (kills >= 0),
    deaths     smallint NOT NULL CHECK (deaths >= 0),
    plus_minus smallint GENERATED ALWAYS AS (kills - deaths) STORED,
    PRIMARY KEY (series_id, map_number, player),
    FOREIGN KEY (series_id, map_number) REFERENCES maps (series_id, map_number) ON DELETE CASCADE
);
CREATE INDEX player_map_stats_player_idx ON player_map_stats (player);
CREATE INDEX player_map_stats_team_idx ON player_map_stats (team);

-- Published picks (live) and walk-forward out-of-fold picks, one per series
-- and model version. No FK to series: a pick can precede its series row.
CREATE TABLE predictions (
    series_id           text NOT NULL,
    model_version       text NOT NULL,
    source              text NOT NULL CHECK (source IN ('walkforward', 'live')),
    date                date NOT NULL,
    event               text,
    team_a              text NOT NULL,
    team_b              text NOT NULL,
    best_of             smallint,
    predicted_prob      double precision NOT NULL,
    predicted_scoreline text,
    interval_lo         double precision,
    interval_hi         double precision,
    elo_prob            double precision,
    actual_winner       text,
    actual_scoreline    text,
    created_at          timestamptz NOT NULL DEFAULT now(),
    updated_at          timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (series_id, model_version)
);
CREATE INDEX predictions_model_version_date_idx ON predictions (model_version, date);
CREATE INDEX predictions_date_idx ON predictions (date);
CREATE INDEX predictions_team_a_idx ON predictions (team_a);
CREATE INDEX predictions_team_b_idx ON predictions (team_b);

-- Applied migrations (db/migrate.py).
CREATE TABLE schema_migrations (
    version    text PRIMARY KEY,
    name       text NOT NULL,
    checksum   text NOT NULL,
    applied_at timestamptz NOT NULL DEFAULT now()
);

-- Each player's mean plus_minus per map over the 90 days to the anchor
-- (the newest series date), against their mean over the 365 days before that.
-- Window: recent = (anchor - 90, anchor], base = (anchor - 455, anchor - 90].
-- team = the player's team on their newest map in the recent window.
CREATE VIEW player_form_90d AS
WITH anchor AS (
    SELECT max(date) AS d FROM series
), pm AS (
    SELECT p.player, p.team, p.plus_minus, s.date, s.series_id, p.map_number,
           s.date > a.d - 90 AS recent
    FROM player_map_stats p
    JOIN series s ON s.series_id = p.series_id
    CROSS JOIN anchor a
    WHERE s.date > a.d - 455 AND s.date <= a.d
), agg AS (
    SELECT player,
           (array_agg(team ORDER BY date DESC, series_id DESC, map_number DESC)
                FILTER (WHERE recent))[1] AS team,
           count(*) FILTER (WHERE recent) AS maps_90d,
           avg(plus_minus) FILTER (WHERE recent)::double precision AS pm_90d,
           count(*) FILTER (WHERE NOT recent) AS maps_base,
           avg(plus_minus) FILTER (WHERE NOT recent)::double precision AS pm_base
    FROM pm
    GROUP BY player
)
SELECT player, team, maps_90d, pm_90d, maps_base, pm_base, pm_90d - pm_base AS form_delta
FROM agg
WHERE maps_90d > 0;

-- Per team and event (event_page): the five players with the most maps for
-- that team in that event (ties: player name), and the sum of their form
-- deltas: mean plus_minus per map in the 90 days before event_start minus
-- their mean over the 365 days before that. Point in time: only series dated
-- before event_start (the event's first series date) are used; a starter
-- without maps in both windows adds nothing to the sum.
CREATE VIEW team_form_delta AS
WITH ev AS (
    SELECT event_page, min(date) AS event_start
    FROM series
    WHERE event_page IS NOT NULL
    GROUP BY event_page
), apps AS (
    SELECT p.team, s.event_page, p.player, count(*) AS maps
    FROM player_map_stats p
    JOIN series s ON s.series_id = p.series_id
    WHERE s.event_page IS NOT NULL
    GROUP BY p.team, s.event_page, p.player
), starters AS (
    SELECT team, event_page, player,
           row_number() OVER (PARTITION BY team, event_page ORDER BY maps DESC, player) AS rn
    FROM apps
), form AS (
    SELECT st.team, st.event_page, e.event_start, st.player, st.rn, w.pm_recent, w.pm_base
    FROM starters st
    JOIN ev e ON e.event_page = st.event_page
    CROSS JOIN LATERAL (
        SELECT avg(p.plus_minus) FILTER (WHERE s.date >= e.event_start - 90)::double precision AS pm_recent,
               avg(p.plus_minus) FILTER (WHERE s.date < e.event_start - 90)::double precision AS pm_base
        FROM player_map_stats p
        JOIN series s ON s.series_id = p.series_id
        WHERE p.player = st.player
          AND s.date >= e.event_start - 455
          AND s.date < e.event_start
    ) w
    WHERE st.rn <= 5
)
SELECT team, event_page, event_start,
       array_agg(player ORDER BY rn) AS starters,
       sum(pm_recent - pm_base) AS form_delta
FROM form
GROUP BY team, event_page, event_start;
