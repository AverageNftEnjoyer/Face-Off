# Postgres migration (Neon): contracts

Manager-owned. Every builder works to the contract for its part; a change to a
contract is made here first. Scope: infrastructure only. No model math, weights,
veto, scoreline logic or site UI changes.

## Facts the contracts rest on (checked 2026-10-17)

- `data/matches.json`: 2,416 S/A series, `data/matches_lower.json`: 9,140
  lower-tier series. Every record has `match_id` (12-hex,
  `collect_liquipedia.stable_match_id`), unique, no overlap between the files,
  none null. Keys, in file order: `match_id, date, event, team_a, team_b,
  winner, best_of, maps, event_page, ext_match_id, tier` (+ `kind` in lower).
  `maps` = `[{map, winner}]` (no round scores). `ext_match_id` may be null
  (205 lower rows). Both files are written `json.dump(x, f, indent=1,
  ensure_ascii=False)`.
- The model reads series only through `backtest.load_matches()` /
  `read_lower()` / `load_lower()`. ORDER MATTERS: `load_matches` sets
  `id = file index` and sorts by `(date, id)`; `read_lower` sets
  `id = ("L", i)`. A Postgres source must reproduce file order exactly.
- No cached Liquipedia page carries per-player kills/deaths. `player_map_stats`
  ships as schema + interface only (Jack, 2026-10-17); the data source is a
  later project.
- There is no stored log of published picks. Published picks are the event
  matches' `pred` in the bundle (`viewer/data-bundle.json`, built by the daily
  refresh; `p` = P(t1) BO3 at full precision, `b` = BO3 interval,
  `s` = [2-0, 2-1, 1-2, 0-2], `pf`/`bf` = BO1/BO5 chance/interval, `q` = Elo-only).
- Vercel installs nothing today. Jack chose: Vercel installs `psycopg`; the
  build must still succeed with JSON when the database or the driver is missing.

## Folder and modules (`db/`, added to `paths.CODE_DIRS`)

| file | role | owner |
|---|---|---|
| `db/schema.sql` | migration 0001: every table, index, view | Agent 1 |
| `db/migrations/NNNN_*.sql` | later migrations (none yet) | Agent 1 |
| `db/DATA_DICTIONARY.md` | every table/view: purpose, PK, indexes, upsert rule, writer, reader | Agent 1 |
| `db/pgconn.py` | `connect()`, `DBUnavailable`, `.env` reading, schema selection | Agent 1 |
| `db/migrate.py` | applies migrations, records them, re-run = no-op | Agent 1 |
| `db/queries.py` | the ONLY place with SQL used by model / refresh / build | Agent 1 |
| `db/scoreboard.py` | `PlayerMapStat` shape, `parse_scoreboard()`, `validate()` | Agent 1 (stub, see Agent 2) |
| `db/pgrows.py` | pure JSON-record <-> row mapping, lossless | Agent 3 |
| `db/backfill.py` | CLI loader + verification report | Agent 3 |
| `db/pgsync.py` | dual-write after a refresh; never fails a run | Agent 4 |

Module names are unique repo-wide (flat import namespace). Every script starts
with the `paths` bootstrap. `psycopg` is imported lazily inside `pgconn` only:
importing any `db/` module without the driver installed must work.

## Connection contract (`pgconn`)

- URL: `os.environ["DATABASE_URL"]`, else a `DATABASE_URL=` line in the repo
  root `.env` (quotes stripped). Empty = unset.
- `configured() -> bool`; `connect(timeout=15) -> psycopg.Connection`
  (autocommit off, one retry after 3 s for a Neon cold start).
- Every failure (unset URL, driver missing, network, auth, SQL error at
  connect) raises `DBUnavailable(reason)` (subclass of `DBError`, itself an
  `Exception`). The URL and password never appear in a message or log; redact
  with `pgconn.redact(text)`.
- Schema: `FACEOFF_PG_SCHEMA` (default `public`) sets `search_path`. Tests use
  a throwaway `t_<random>` schema and drop it.

## Schema contract (Postgres 18, stock, no extensions)

`series` (one row per series, both files)
- PK `series_id text` (= `match_id`).
- `source text NOT NULL CHECK (source IN ('main','lower'))`,
  `ord integer NOT NULL` (index in its file), `date date NOT NULL`,
  `event text`, `event_page text`, `tier text`, `kind text` (lower only),
  `best_of smallint`, `team_a text NOT NULL`, `team_b text NOT NULL`,
  `winner text NOT NULL`, `ext_match_id text`, `extra jsonb` (any key not
  listed above, NULL normally), `updated_at timestamptz NOT NULL DEFAULT now()`.
- Indexes: `(source, ord)`, `(date)`, `(team_a, date)`, `(team_b, date)`,
  `(event_page)`.
- Upsert: `ON CONFLICT (series_id) DO UPDATE ... WHERE (cols) IS DISTINCT FROM
  (excluded cols)` (unchanged rows are not rewritten, `updated_at` moves only
  on change). Snapshot reconcile: a sync of source S deletes S rows absent
  from the snapshot (scoped to the chunk's date range for a chunked backfill).

`maps`
- PK `(series_id, map_number)`; `series_id` FK -> `series` ON DELETE CASCADE.
- `map_name text NOT NULL`, `winner text`, `score_a smallint`,
  `score_b smallint` (NULL: the JSON has no round scores yet).
- Upsert as `series`; a series' maps beyond its current count are deleted.

`player_map_stats` (empty until a data source exists)
- PK `(series_id, map_number, player)`; FK `(series_id, map_number)` -> `maps`
  ON DELETE CASCADE. `player text` = lowercased handle (the stats_build player
  key). `team text NOT NULL`, `kills smallint NOT NULL`,
  `deaths smallint NOT NULL`, `plus_minus smallint GENERATED ALWAYS AS
  (kills - deaths) STORED`. Indexes `(player)`, `(team)`.

`predictions`
- PK `(series_id, model_version)`. No FK: a pick can precede its series row.
- `source text NOT NULL CHECK (source IN ('walkforward','live'))`,
  `date date NOT NULL`, `event text`, `team_a text NOT NULL`,
  `team_b text NOT NULL`, `best_of smallint`, `predicted_prob double
  precision NOT NULL` (P(team_a) at the match's best_of),
  `predicted_scoreline text` (modal, e.g. `2-0`), `interval_lo`,
  `interval_hi double precision`, `elo_prob double precision`,
  `actual_winner text`, `actual_scoreline text`,
  `created_at timestamptz NOT NULL DEFAULT now()`, `updated_at ...`.
- Indexes `(model_version, date)`, `(date)`, `(team_a)`, `(team_b)`.
- Upsert: while `actual_winner IS NULL` the pick fields update to the newest
  published pick; once a result is attached the pick fields are frozen and
  only `actual_*` may be written. `created_at` never changes.
- `model_version`: live = `live-<walkforward.SHIPPED_FIT_END>-<sha1(json(predictor.CONFIG, sort_keys))[:8]>`;
  backfill = `walkforward-<SHIPPED_FIT_END>`.

`schema_migrations(version text PK, name text, checksum text, applied_at timestamptz)`.

Views (empty while `player_map_stats` is empty; anchor date =
`(SELECT max(date) FROM series)` so results are deterministic):
- `player_form_90d(player, team, maps_90d, pm_90d, maps_base, pm_base,
  form_delta)`: mean plus_minus per map over the 90 days to the anchor, minus
  the player's mean over the 365 days before that window.
- `team_form_delta(team, event_page, event_start, starters, form_delta)`: for
  each team and event, the sum over the five players with the most maps for
  that team in that event of (mean plus_minus per map in the 90 days before
  `event_start`, minus their mean over the 365 days before that). Point in
  time: nothing on or after `event_start` is used.

## Query interface (`queries`)

Every function takes an optional `conn`, documents its SQL and expected row
counts in its docstring, and raises `DBUnavailable` / `DBError`, never returns
a silent `None`.
- `series_since(date, source="main")`, `maps_for_series(series_id)`
- `load_records(source)` -> the list of JSON records in file order,
  `==` to `json.load` of that file (used by the model source switch)
- `player_form(player, days=90)`, `team_form_delta(team, event_page)`
- `record_prediction(...)`, `prediction_history(model_version=None)`

## Row mapping (`pgrows`, pure, no I/O)

`to_rows(records, source) -> (series_rows, map_rows)` and
`from_rows(series_rows, map_rows) -> records`. Contract:
`from_rows(*to_rows(x)) == x` for both real files, AND
`json.dumps(from_rows(...), indent=1, ensure_ascii=False)` is byte-identical
to the file (key order preserved; unknown keys round-trip through `extra`).

## Model source switch (Agent 4)

`backtest.load_matches()` / `read_lower()` read Postgres only when
`FACEOFF_DATA_SOURCE=postgres`; default (unset) is today's JSON path, byte for
byte. In postgres mode: read via `queries.load_records`, compare with the JSON
file in the checkout; equal -> use the Postgres records (`print` one line);
different or `DBUnavailable` -> `WARNING` on stderr, JSON records. JSON stays
authoritative until cutover. The ordering/`id` assignment is unchanged.

## The prediction ledger (ADR-L4) and the context store

The two stores where Postgres is the record, not a copy. The context store
(`context_records`, `context_meta`, migration 0003, `context/context_store.py`)
replaced `data/context_store.json`. The ledger: the tables
`prediction_ledger` and `ledger_audit_steps` (migration 0002), written by the
ledger's own modules through `ledger/ledger_store.py`, never by `pgsync`.
Append-only by permission (role `faceoff_ledger_writer`) and by trigger; its
head is committed as `data/ledger_checkpoint.json`. Contract:
`docs/architecture/prediction-ledger.md`, "Store".

## Dual-write (`pgsync`, Agent 4)

- `python db/pgsync.py` runs as a workflow step after "Build the SQLite copy"
  in daily-refresh.yml and live-refresh.yml, `env: DATABASE_URL:
  ${{ secrets.DATABASE_URL }}`, before the commit step. Always exits 0.
- Unset URL -> prints one line, writes nothing, no status key (the pipeline
  behaves exactly as today).
- Otherwise: migrate, reconcile `series`/`maps` for both sources, record live
  picks from `viewer/data-bundle.json` when present, attach results; one
  transaction per table. Writes `refresh_status.json["postgres"] =
  {"ok", "at", "rows": {...}, "error"}` (read-modify-write, other keys untouched).
- Any error -> `::warning::` line (redacted), status ok=false, exit 0.
- Workflows install `requirements.txt` with `|| echo "::warning::..."` so a
  PyPI outage never fails a run. Vercel: `installCommand` installs it the same
  way; Vercel env `FACEOFF_DATA_SOURCE=postgres` + `DATABASE_URL` (Jack sets).

## Backfill (`backfill`, Agent 3)

`python db/backfill.py [--since YYYY-MM-DD] [--until YYYY-MM-DD] [--month YYYY-MM]
[--all] [--table series|maps|player_map_stats|predictions ...] [--dry-run]
[--report PATH]`. Default window: last 90 days to the newest series. `--all`:
full history (needed for the model source switch and the parity gate). One
transaction per (table, month chunk); a failed chunk rolls back and re-running
it resumes cleanly. Report: per table and source, rows in JSON window vs rows
in Postgres window, and a mismatch list (must be empty or explained).
Predictions backfill: the walk-forward out-of-fold picks
(`walkforward` exposes them without changing its math or its report).

## Tests (Agent 5)

Offline (always run): pgrows round trip + byte identity on the real files,
schema/dictionary agreement (every table/column in schema.sql is in the
dictionary and back), fallback (unset URL, bogus URL -> pgsync exit 0, warning,
JSON path; source switch falls back), scoreboard validator, import without
psycopg. Live (only when `FACEOFF_PG_TESTS=1` and a URL is set, scratch
schema): migrate twice = no-op, backfill twice = zero diff, chunk resume after
a forced failure, row-count parity, 50 random rows spot-checked, and the
**Elo parity gate**: predictions for every eval series (>= 200, known upsets
included) computed JSON vs Postgres source; every probability, scoreline and
interval must be exactly equal (`==`, no tolerance).

## Setup Jack does (Agent 4 notes, not a contract change)

1. GitHub: repository secret `DATABASE_URL` (the Neon pooler URL is fine; the
   workflows read it only in the "Sync the Postgres copy" step). Without it
   both refresh workflows print `postgres: DATABASE_URL not set, skipped` and
   behave exactly as before.
2. Vercel: env `DATABASE_URL` plus `FACEOFF_DATA_SOURCE=postgres` to have the
   build read Postgres (`backtest.load_matches` / `read_lower` compare it with
   the JSON in the checkout and use it only when equal; otherwise a `WARNING`
   in the build log and the JSON). Leave `FACEOFF_DATA_SOURCE` unset to build
   from JSON as today. `installCommand` installs `requirements.txt` and falls
   back to an echo when pip fails, so a missing driver never fails a deploy.
   `api/requirements.txt` (comments only) keeps psycopg out of the notes
   function's bundle.
3. Status: `data/refresh_status.json` gains `"postgres": {"ok", "at", "rows",
   "error", "synced"}` once the secret is set. It is rewritten only when
   ok / rows / error / synced change (`at` = when it last changed), so quiet
   live runs commit nothing; a live run (no bundle) whose data files match
   `synced` skips without connecting, so Neon is not woken every 15 minutes.
