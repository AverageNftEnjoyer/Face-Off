# Postgres data dictionary

Every table and view of the Faceoff Postgres database (Neon, Postgres 18,
no extensions). The DDL is `db/schema.sql` (migration 0001) plus
`db/migrations/NNNN_*.sql`; this file must list exactly the tables, views and
columns defined there. Contracts: `docs/database/postgres-migration.md`.

The database is the record for every data file: `data_files` (migration 0004) holds each
file under `data/`, and `data/` is a working copy (`db/datasync.py`, `docs/database/data-in-neon.md`).
`series` / `maps` are the same results as rows, written after each refresh
(`db/pgsync.py`) or by the backfill (`db/backfill.py`). The prediction ledger
(`prediction_ledger`, `ledger_audit_steps`, migration 0002, ADR-L4) and the context
store (`context_records`, `context_meta`, migration 0003) are records of
their own (the ledger's head is published as a checkpoint file). All SQL lives in `db/queries.py` and, since 2026-11-16, its two domain modules `db/ledger_queries.py` (the ledger) and `db/market_queries.py` (Live Edge), still reachable as `queries.<name>`; the JSON record <-> row
mapping in `db/pgrows.py`. Schema selection: `FACEOFF_PG_SCHEMA` (default
`public`), see `db/pgconn.py`.

## Tables

### series

One row per series of `data/matches.json` (source `main`) and
`data/matches_lower.json` (source `lower`).

- **PK**: `series_id`
- **Indexes**: `(source, ord)`, `(date)`, `(team_a, date)`, `(team_b, date)`, `(event_page)`
- **Upsert rule**: `queries.upsert_series`: snapshot reconcile per source.
  `ON CONFLICT (series_id) DO UPDATE ... WHERE (cols) IS DISTINCT FROM
  (excluded cols)`, so unchanged rows are not rewritten and `updated_at` moves
  only on change; rows of that source missing from the snapshot are deleted
  (only inside `date_from..date_to` for a chunked backfill).
- **Written by**: `db/pgsync.py`, `db/backfill.py` (via `queries.upsert_series`)
- **Read by**: `queries.load_records` (the model source switch in `backtest`), the views

| column | type | meaning |
|---|---|---|
| `series_id` | text NOT NULL | The record's `match_id` (12-hex, `collect_liquipedia.stable_match_id`). |
| `source` | text NOT NULL | `main` (matches.json) or `lower` (matches_lower.json); CHECK. |
| `ord` | integer NOT NULL | Index of the record in its file; `load_records` orders by it (file order matters to the model). |
| `date` | date NOT NULL | Match day (event-local, no start time). |
| `event` | text | Event name. |
| `event_page` | text | Liquipedia page the series was read from (stage pages included). |
| `tier` | text | Event tier (`S`, `A`; lower also `B`, `C`). |
| `kind` | text | Lower only: `main`, `qualifier` or `sa_gap`; NULL for main. |
| `best_of` | smallint | 1, 3 or 5. |
| `team_a` | text NOT NULL | First team as listed (not a home side). |
| `team_b` | text NOT NULL | Second team. |
| `winner` | text NOT NULL | Series winner. |
| `ext_match_id` | text | Match number printed on the event page; NULL when none. |
| `extra` | jsonb | Record keys not listed above, plus `__keys__` (the record's own key order) whenever its keys differ from the standard set or order. NULL normally. |
| `updated_at` | timestamptz NOT NULL | When the row last changed (default `now()`). |

### maps

One row per map of a series, in play order.

- **PK**: `(series_id, map_number)`; `series_id` FK -> `series` ON DELETE CASCADE
- **Indexes**: the PK only
- **Upsert rule**: as `series`, in the same `queries.upsert_series` call:
  `IS DISTINCT FROM` on `(map_name, winner, score_a, score_b)`; maps of a
  snapshot series beyond its current map list are deleted.
- **Written by**: `db/pgsync.py`, `db/backfill.py` (via `queries.upsert_series`)
- **Read by**: `queries.load_records`

| column | type | meaning |
|---|---|---|
| `series_id` | text NOT NULL | Series (`series.series_id`). |
| `map_number` | smallint NOT NULL | 1-based position in the series. |
| `map_name` | text NOT NULL | Map name (the record's `maps[].map`). |
| `winner` | text | Team that won the map. |
| `score_a` | smallint | Rounds won by team_a; NULL (the JSON has no round scores yet). |
| `score_b` | smallint | Rounds won by team_b; NULL for now. |

### player_map_stats

Per-player kills and deaths per map. Empty: no fetched page carries
per-player K-D, and no code writes it (the stub parser `db/scoreboard.py` and
`queries.upsert_player_map_stats` were removed 2026-11-16). Kept for a future source.

- **PK**: `(series_id, map_number, player)`; FK `(series_id, map_number)` -> `maps` ON DELETE CASCADE
- **Indexes**: `(player)`, `(team)`
- **Written by**: nothing
- **Read by**: views `player_form_90d`, `team_form_delta`

| column | type | meaning |
|---|---|---|
| `series_id` | text NOT NULL | Series of the map. |
| `map_number` | smallint NOT NULL | Map within the series (`maps.map_number`). |
| `player` | text NOT NULL | Lowercased handle (the `stats_build` player key); CHECK `player = lower(player)`. |
| `team` | text NOT NULL | Team the player played for in that series. |
| `kills` | smallint NOT NULL | Kills on the map; CHECK >= 0. |
| `deaths` | smallint NOT NULL | Deaths on the map; CHECK >= 0. |
| `plus_minus` | smallint | Generated: `kills - deaths` (stored). |

### predictions

One pick per series and model version: live published picks and
walk-forward out-of-fold picks. No FK to `series` (a pick can precede its
series row).

- **PK**: `(series_id, model_version)`
- **Indexes**: `(model_version, date)`, `(date)`, `(team_a)`, `(team_b)`
- **Upsert rule**: `queries.record_predictions`: while `actual_winner IS
  NULL` the pick fields (`source` .. `elo_prob`) update to the newest
  published pick; once a result is attached they are frozen and only
  `actual_*` may be written (a NULL never clears one). `created_at` never
  changes; `updated_at` moves only on change.
- **Written by**: `db/pgsync.py` (live picks from `viewer/data-bundle.json`, results), `db/backfill.py` (walk-forward picks)
- **Read by**: `queries.prediction_history`
- **Live picks** (`source = 'live'`, `db/pgsync.py`): one row per event match
  with a `pred` in the bundle, recorded as the page published it. The bundle
  rounds the pick (`build_viewer.PAGE_DECIMALS` = 9 decimals; `pf` 6), so
  `predicted_prob` / `interval_*` / `elo_prob` are those rounded values, not
  the engine's full precision. BO3: `p`, `b`, modal of `s`; BO1: `pf[0]`,
  `bf[0]`, `1-0` / `0-1`; BO5: `pf[1]`, `bf[1]`, modal of `s5`; `elo_prob` =
  `q` (the Elo expectation, as published, not converted to the format).
  `series_id` = the id `collect_liquipedia` gives the series, found from the
  cached event page (`series_ids.series_index`); a pick with no or several
  candidate ids is skipped and counted. `actual_winner` uses the pick's own
  team spelling; `actual_scoreline` is from `team_a`'s view.

| column | type | meaning |
|---|---|---|
| `series_id` | text NOT NULL | Series (`series.series_id` once it exists; for a live pick, the event match's id). |
| `model_version` | text NOT NULL | `live-<SHIPPED_FIT_END>-<sha1(json(predictor.CONFIG, sort_keys))[:8]>` or `walkforward-<SHIPPED_FIT_END>`. |
| `source` | text NOT NULL | `walkforward` or `live`; CHECK. |
| `date` | date NOT NULL | Match day. |
| `event` | text | Event name. |
| `team_a` | text NOT NULL | First team. |
| `team_b` | text NOT NULL | Second team. |
| `best_of` | smallint | Format the pick is for. |
| `predicted_prob` | double precision NOT NULL | P(team_a wins) at the match's best_of, full precision. |
| `predicted_scoreline` | text | Modal scoreline, e.g. `2-0`. |
| `interval_lo` | double precision | Lower end of the pick's interval. |
| `interval_hi` | double precision | Upper end of the pick's interval. |
| `elo_prob` | double precision | Elo-only P(team_a). |
| `actual_winner` | text | Series winner once known. |
| `actual_scoreline` | text | Actual scoreline once known. |
| `created_at` | timestamptz NOT NULL | First recorded (default `now()`; never changes). |
| `updated_at` | timestamptz NOT NULL | Last change (default `now()`). |

### prediction_ledger

The prediction ledger (ADR-L4, `docs/architecture/prediction-ledger.md`): one
row per ledger line (entry, status or score), append-only and hash-chained.
The canonical JSON `line` is versioned independently of the SQL columns:
historical champion entries are schema 3, challenger shadows schema 4, and
new live champion entries schema 5 with direct publish-time `map_calls` for
Map 1 / Map 2. No SQL migration is needed because those calls are inside the
hashed `line`; generated identity columns and indexes are unchanged.
**Authoritative**: unlike the tables above it is not a copy of a JSON file;
`data/ledger_checkpoint.json` is its committed head.

- **PK**: `seq`; UNIQUE `entry_hash`
- **Indexes**: UNIQUE `(match_key, state_hash, model_key, coalesce(supersedes, ''))` WHERE `kind = 'entry'` (the idempotency key); UNIQUE `(prediction_id)` WHERE `kind = 'entry'`; `(prediction_id)`, `(match_day)`, `(origin)`, `(team_a)`, `(team_b)`; `prediction_ledger_one_transition` (unique `prediction_id` where `kind` in score / status, migration 0012: a prediction leaves open once)
- **Upsert rule**: insert only. Triggers: `prediction_ledger_extend` (each insert extends the chain: seq = head + 1, prev_hash = head's entry_hash, entry_hash = sha256(line), the line's own seq / prev agree), `prediction_ledger_no_rewrite` and `prediction_ledger_no_truncate` (UPDATE, DELETE, TRUNCATE refused for every role). Role `faceoff_ledger_writer` (no login): SELECT and INSERT only; the connecting role switches to it for every append (`queries.ledger_begin_append`).
- **Written by**: `ledger/ledger_store.py` (`queries.ledger_insert`): `pipeline/ledger_refresh.py`, `ledger/ledger_backfill.py` (and, once on 2026-10-22, the bootstrap `ledger_import.py`, retired 2026-11-16)
- **Read by**: `ledger/ledger_store.py` (`queries.ledger_rows`, `ledger_head`, `ledger_hash_at`), `checks/ledger_verify.py` (`queries.ledger_guards`)

Every column but `seq`, `prev_hash`, `entry_hash`, `line` and `supersedes` is
`GENERATED ALWAYS AS (...) STORED` from `line` (timestamps and dates through
the immutable helpers `ledger_ts` / `ledger_date`), so none can disagree with
the hashed text.

| column | type | meaning |
|---|---|---|
| `seq` | bigint NOT NULL | Chain position (PK), 1, 2, ...: the line's own `seq`. Not match order. |
| `prev_hash` | text NOT NULL | `entry_hash` of row `seq - 1` (`''` for row 1). |
| `entry_hash` | text NOT NULL | sha256 of `line` (UNIQUE). |
| `line` | text NOT NULL | The canonical JSON line (`ledger_contract.canon`), the hashed record; every generated column below is read from it. |
| `supersedes` | text | The `prediction_id` this entry replaced (null for a first call); the only column not in the line; part of the idempotency key. |
| `kind` | text | Generated: `entry`, `status` or `score`. |
| `prediction_id` | text | Generated: the prediction the line is about. |
| `schema_version` | integer | Generated: the entry's schema (2). |
| `match_key` | text | Generated: the match's identity (`ledger_contract.match_key`). |
| `origin` | text | Generated: `live`, `published` or `reconstructed` for an entry (`live` when absent, schema 1); null otherwise. |
| `source` | jsonb | Generated: where the probability came from (per origin). |
| `recorded_at` | timestamptz | Generated: when the entry was appended. |
| `pit_caveats` | jsonb | Generated: the entry's point-in-time caveats. |
| `match_ref` | jsonb | Generated: the match as published. |
| `source_id` | text | Generated: the `data/matches.json` id (`match_ref.source_id`). |
| `event` | text | Generated: event name. |
| `event_slug` | text | Generated: event slug. |
| `tier` | text | Generated: S or A. |
| `stage` | text | Generated: stage on the event page. |
| `team_a` | text | Generated: first team. |
| `team_b` | text | Generated: second team. |
| `best_of` | integer | Generated: format. |
| `match_day` | date | Generated: the match's day. |
| `match_start` | timestamptz | Generated: scheduled start. |
| `published_at` | timestamptz | Generated: when the call was published (null for reconstructed). |
| `model_version` | jsonb | Generated: `{code, config, git}`. |
| `model_key` | text | Generated: `code-config`. |
| `probability` | double precision | Generated: the pick's probability. |
| `prob_a` | double precision | Generated: team_a's probability. |
| `baseline_prob_a` | double precision | Generated: the Elo-only probability for team_a. |
| `pick` | text | Generated: the picked team. |
| `scoreline` | text | Generated: the most likely scoreline (team_a's side). |
| `gate_state` | jsonb | Generated: reserved (`{gated: false, reasons: []}`). |
| `state_snapshot` | jsonb | Generated: the full input snapshot (engine input, VRS, five, context). |
| `state_hash` | text | Generated: sha256 of the snapshot. |
| `input_hash` | text | Generated: sha256 of the engine input. |
| `status` | text | Generated: `superseded` or `void` (status lines). |
| `status_at` | timestamptz | Generated: when the status was set. |
| `status_reason` | text | Generated: why. |
| `status_by` | text | Generated: the superseding entry's id. |
| `outcome` | jsonb | Generated: `{winner, score, source_id, date}` (score lines). |
| `outcome_winner` | text | Generated: the series winner. |
| `outcome_date` | date | Generated: the series date. |
| `scored_at` | timestamptz | Generated: when it was scored. |
| `log_loss` | double precision | Generated: log loss of the pick. |
| `brier` | double precision | Generated: Brier score of the pick. |

### simulation_results

**Unused (empty).** Created by migration 0015 for the first Monte Carlo BO3 challenger, which was
removed on 2026-11-10 (owner decision; the simulator that replaced it, `model/sim.py`, stores
nothing: docs/architecture/simulator.md). The migration was applied in Neon on 2026-11-10 before
the removal, so the file stays (applied migrations are immutable) and the table exists with 0 rows.
No code reads or writes it. Dropping it would take a new migration; that is the owner's call.

- **PK**: `simulation_id`; the insert trigger validates `anchor_entry_hash`
  against `prediction_ledger.entry_hash`
- **Indexes**: UNIQUE `(champion_prediction_id, model_version, engine_input_hash, inputs_hash, seed)`; `(match_key, model_version, recorded_at DESC)`; `(champion_prediction_id, recorded_at DESC)`
- **Write rule**: insert only (triggers reject UPDATE, DELETE and TRUNCATE); `faceoff_ledger_writer` has SELECT and INSERT only.
- **Written by**: nothing (was `ledger/sim_record.py`, removed)
- **Read by**: nothing

| column | type | meaning |
|---|---|---|
| `simulation_id` | text NOT NULL | SHA-256 identity of the anchor and canonical result (PK). |
| `anchor_entry_hash` | text NOT NULL | Exact immutable champion ledger row, validated by the insert trigger. |
| `champion_prediction_id` | text NOT NULL | Prediction the result sits beside. |
| `match_key` | text NOT NULL | Stable Faceoff match identity. |
| `model_version` | text NOT NULL | Challenger version (`sim-v1`). |
| `engine_input_hash` | text NOT NULL | Champion engine-input hash used for state-purity checks. |
| `inputs_hash` | text NOT NULL | Hash of match input, supplied price and effective sim config. |
| `seed` | text NOT NULL | Logged RNG seed (text accepts the full Python integer range). |
| `sims_run` | integer NOT NULL | Exactly 10,000. |
| `generated_at` | timestamptz NOT NULL | When code generated the result; carried in the result JSON. |
| `pricing_hash` | text NOT NULL | Hash of deterministic map/series/scoreline odds, excluding RNG counts and price. |
| `result` | jsonb NOT NULL | Full validated output contract; must pass its exact cross-check. |
| `recorded_at` | timestamptz NOT NULL | Honest database insertion time (`now()`); never client supplied. |

### ledger_audit_steps

The state-delta audit's comparisons (`ledger/ledger_audit.py`, ADR-L2), one
row per pair of consecutive entries of a pairing in match order. Derived from
the ledger; rebuilt whole by every refresh.

- **PK**: `(from_id, to_id)`
- **Indexes**: `(pair_x, pair_y)`
- **Upsert rule**: replaced whole (`DELETE` + `INSERT`) by `queries.ledger_write_audit_steps`.
- **Written by**: `pipeline/ledger_refresh.py` (`write_reports`)
- **Read by**: nothing in the repo yet (diagnostics, Stages 2–5)

| column | type | meaning |
|---|---|---|
| `from_id` | text NOT NULL | The earlier entry of the comparison. |
| `to_id` | text NOT NULL | The later entry. |
| `pair_x` | text NOT NULL | The team the probabilities are read for. |
| `pair_y` | text NOT NULL | The other team. |
| `same_match` | boolean NOT NULL | Both entries are calls for one match (a re-publish). |
| `class` | text NOT NULL | `healthy`, `identical_state`, `model_changed`, `outside_model`, `ignored_state` or `nondeterministic` (ADR-L2). |
| `p_from` | double precision NOT NULL | pair_x's probability in the earlier entry. |
| `p_to` | double precision NOT NULL | pair_x's probability in the later entry. |
| `origin_to` | text | The later entry's origin. |
| `published_at_to` | text | The later entry's publish time. |
| `flag_id` | text | The flag's id when the comparison is flagged (its disposition is in `data/ledger_audit.json`). |
| `delta` | jsonb NOT NULL | What moved between the two states, per team and for the pair. |
| `computed_at` | timestamptz NOT NULL | When the audit wrote the row (default `now()`). |

### context_records

The context plane's records (B-tier and below, `context/context_store.py`): one
row per series, with environment, per-team lineups and lineage. Authoritative
(no JSON copy since 2026-10-22).

- **PK**: `match_id`
- **Indexes**: `(date)`, `(team_a, date)`, `(team_b, date)`, `(event_page)`
- **Upsert rule**: `queries.context_write`: `ON CONFLICT (match_id) DO UPDATE ... WHERE record IS DISTINCT FROM excluded.record` (only changed records are sent); never deleted (a series the source drops keeps its row with `lineage.absent_since`).
- **Written by**: `context/context_ingest.py` (daily refresh) through `context_store.save`
- **Read by**: `context/context_store.load` (the Context API, `context_export`, `checks/context_freshness.py`)

| column | type | meaning |
|---|---|---|
| `match_id` | text NOT NULL | The series id (`collect_liquipedia.stable_match_id`); CHECK equals `record.match_id`. |
| `record` | jsonb NOT NULL | The canonical record (context_contract 5.1): date, event, event_page, tier, kind, teams, winner, best_of, maps, environment, lineups, lineage. |
| `date` | date | Generated: the series date. |
| `event` | text | Generated: event name. |
| `event_page` | text | Generated: the Liquipedia page the record came from. |
| `tier` | text | Generated: S, A or B. |
| `kind` | text | Generated: `main`, `qualifier` or `sa_gap`. |
| `team_a` | text | Generated: first team (`teams[0]`). |
| `team_b` | text | Generated: second team (`teams[1]`). |
| `winner` | text | Generated: the winner. |
| `environment` | text | Generated: `lan`, `online` or `unknown`. |
| `rev` | integer | Generated: the record's revision (`lineage.rev`). |
| `absent_since` | date | Generated: the day the source stopped listing it (`lineage.absent_since`), else null. |
| `updated_at` | timestamptz NOT NULL | Last write that changed the record (default `now()`). |

### context_meta

The context store's header, one row per key: `schema`, `api`, `refreshed`,
`pool` (the tracked pool, information only), `envs` (environment per event page).

- **PK**: `key`
- **Indexes**: the PK only
- **Upsert rule**: `queries.context_write`, only when the value changed.
- **Written by**: `context/context_ingest.py` through `context_store.save`
- **Read by**: `context/context_store.load`

| column | type | meaning |
|---|---|---|
| `key` | text NOT NULL | `schema`, `api`, `refreshed`, `pool` or `envs`. |
| `value` | jsonb NOT NULL | Its value. |
| `updated_at` | timestamptz NOT NULL | Last change (default `now()`). |

### data_files

Every data file (`docs/database/data-in-neon.md`), one row per path under `data/`; research
reports kept for later under `archive/` (`docs/database/data-archive.md`).

- **PK**: `path`
- **Indexes**: `data_files_updated` (`updated_at`)
- **Upsert rule**: compare and set: `queries.data_put` writes a file only when the stored
  `sha256` is the one the writer last synced (none = must not exist), else `DataConflict`;
  `queries.data_delete` likewise; `queries.data_force` (the one-time import, `archive`)
  writes unconditionally when the content differs.
- **Written by**: `db/datasync.py` (`push`, `import`, `archive`)
- **Read by**: `db/datasync.py` (`pull`, `status`), `db/datastore.py` (`fetch`, `fetch_all`,
  `remote`: `checks/data_gates.py --old-store`, `checks/ledger_verify.py --base store`)

| column | type | meaning |
|---|---|---|
| `path` | text NOT NULL | Path under `data/`, posix (`matches.json`, `raw/pages/<key>.json`, `archive/<report>.json`); no leading `/`, no `..`, no backslash. |
| `sha256` | text NOT NULL | sha256 of the uncompressed bytes (64 hex). |
| `size` | bigint NOT NULL | Uncompressed size in bytes. |
| `body` | bytea NOT NULL | The bytes, gzip-compressed (mtime 0). |
| `updated_at` | timestamptz NOT NULL | Last write (default `now()`). |
| `updated_by` | text NOT NULL | The writer: `<workflow> #<run id>`, `local`, with ` import` / ` archive` for those. |

### market_map

Polymarket CS2 markets mapped to Faceoff matches (Live Edge plan, Sub-prompt B;
`docs/live-edge/b-market-mapping.md`). Identity only: no prices (they change every second).
One row per tracked match and market kind; a match always has its full set (`series` and
`map1`..`map<best-of>`), each mapped or with a reason code.

- **PK**: (`match_key`, `market_kind`)
- **Indexes**: `market_map_pm_market` (`pm_market_id`), `market_map_event` (`event_slug`),
  `market_map_mapped_start` (`COALESCE(pm_start, match_start)` where `status = 'mapped'`; migration 0006)
- **Upsert rule**: delta: `queries.market_map_upsert` inserts a new key and updates an
  existing one only when `content_hash` differs; an unchanged row is not written.
  `first_seen` keeps the first write; `updated_at` the last change.
- **Checks**: `status = 'mapped'` exactly when `pm_market_id`, `token_a` and `token_b` are set,
  and exactly when `reason` is null.
- **Growth**: at most 1 + best-of rows per tracked match (under 1,000 rows a month).
- **Written by**: `edge/market_map.py` (through `edge/market_record.py`, the refreshes' recording pass)
- **Read by**: `edge/market_record.py` (`queries.market_book_targets`, `market_history_due`); the live engine
  `engine/live_engine.py` (`queries.market_engine_targets`: mapped rows starting within 14 days or in play,
  every ~10 minutes while one is near, hourly otherwise); the site build `viewer/build_viewer.py`
  (`queries.market_site_index`: the same rows' match key, kind and event slug only, for the Market tab)

| column | type | meaning |
|---|---|---|
| `match_key` | text NOT NULL | `ledger_contract.match_key`: the ledger's own identity of the match. |
| `market_kind` | text NOT NULL | `series` (series winner, Polymarket `moneyline`) or `map1`..`map9` (that map's winner, `child_moneyline`). |
| `match_id` | text NOT NULL | The page's match id when mapped (positional; for display, not identity). |
| `event_slug` | text NOT NULL | Faceoff event slug. |
| `team_a` | text NOT NULL | Faceoff team 1 (the page's `t1`). |
| `team_b` | text NOT NULL | Faceoff team 2. |
| `best_of` | smallint | Series format. |
| `match_start` | timestamptz | Faceoff's scheduled start (null when only the day is known). |
| `status` | text NOT NULL | `mapped`, `unmatched` or `ambiguous`. |
| `reason` | text | Why not mapped (`edge/market_map.py REASONS`), null when mapped. |
| `pm_event_id` | text | Polymarket event id. |
| `pm_event_slug` | text | Polymarket event slug (its URL). |
| `pm_market_id` | text | Polymarket market id. |
| `pm_condition_id` | text | The market's condition id (on-chain resolution). |
| `pm_question` | text | The market's question as listed. |
| `pm_start` | timestamptz | Polymarket's scheduled start. |
| `token_a` | text | CLOB token id of the outcome for `team_a` (its price is team 1's chance). |
| `token_b` | text | CLOB token id of the outcome for `team_b`. |
| `outcome_a` | text | Polymarket's name for `team_a`'s outcome as listed. |
| `outcome_b` | text | Polymarket's name for `team_b`'s outcome. |
| `fee_schedule` | jsonb | The market's taker fee schedule (`rate`, `exponent`: fee = C x rate x (p(1-p))^exponent). |
| `resolution_source` | text | Where the market resolves from (hltv.org for CS2). |
| `rules` | jsonb | Resolution flags read from the rules text: `cancel_or_tie`, `walkover_before_start`, `forfeit_mid_match`, `postpone_days`. |
| `rule_version` | smallint NOT NULL | `edge/market_map.py RULE_VERSION` of the rule that wrote the row. |
| `content_hash` | text NOT NULL | sha256 of the row's content (the delta test). |
| `first_seen` | timestamptz NOT NULL | First write. |
| `updated_at` | timestamptz NOT NULL | Last change. |

### market_prices

Polymarket prices recorded for mapped markets (Live Edge Sub-prompt C, migration 0006;
`docs/live-edge/c-market-recording.md`). Two sources: `book`, a CLOB `/books` snapshot taken when a
recording pass runs (depth and spread cannot be read back later), and `history`, a CLOB
`/prices-history` point of the price window (T-6h..T at 5 minutes, T..T+4h at 1 minute, T =
Polymarket's scheduled start; `fidelity` says which; migration 0007), filled after the start. Joins `market_map` and the ledger through
`match_key`.

- **PK**: (`match_key`, `market_kind`, `side`, `source`, `observed_at`)
- **Indexes**: the PK only
- **Upsert rule**: insert-only: `queries.market_prices_insert` (`ON CONFLICT DO NOTHING`), so a
  stored point is never written twice and nothing is updated or deleted.
- **Checks**: `price` is set exactly for `history` rows; the book columns are null on `history`
  rows; prices between 0 and 1; `fidelity` is set exactly on `history` rows (0007).
- **Growth**: per mapped market, per point: 624 history rows a market (72 + 240 points x 2 sides), plus
  one book row per side per snapshot from 24 h before to 4 h after the start (2 more snapshots a
  minute apart while in play): about 350k rows (~115 MB) a month. The live engine (2026-11-02) adds
  `book` rows only when a side's quote changed, at most one a minute per side in play, every change
  from T-24 h (polled every 5 min) and one per 3 h from T-14 d: ~0.5k to 1.3k rows a market, ~0.3M to
  0.7M rows (~100 to 230 MB) a month (docs/live-edge/d-engine.md).
- **Written by**: `edge/market_record.py`; `engine/live_engine.py` (`book` rows)
- **Read by**: `edge/market_record.py` (`queries.market_history_due`: by key, which windows are
  stored); later the scoring of the pre-registered test (Sub-prompt F)

| column | type | meaning |
|---|---|---|
| `match_key` | text NOT NULL | `ledger_contract.match_key` (as in `market_map`). |
| `market_kind` | text NOT NULL | `series` or `map1`..`map9` (as in `market_map`). |
| `side` | text NOT NULL | `a` or `b`: `market_map.token_a` (team_a's outcome) or `token_b`. |
| `source` | text NOT NULL | `book` (an order-book snapshot) or `history` (a price-history point). |
| `observed_at` | timestamptz NOT NULL | `book`: the book's own timestamp; `history`: the point's time. |
| `token_id` | text NOT NULL | The CLOB token id the row is about. |
| `pm_market_id` | text NOT NULL | Polymarket market id. |
| `price` | double precision | `history` only: the point's price (a traded / mid price, not the best ask; no fees). |
| `best_bid` | double precision | `book` only: best bid. |
| `best_ask` | double precision | `book` only: best ask (before fees). |
| `spread` | double precision | `book` only: best ask minus best bid. |
| `ask_depth_usd` | double precision | `book` only: USDC offered within 2 cents of the best ask (`polymarket.DEPTH_CENTS`). |
| `bid_depth_usd` | double precision | `book` only: USDC bid within 2 cents of the best bid. |
| `tick` | double precision | `book` only: the market's tick size. |
| `fidelity` | smallint | `history` only: minutes between points (5 before the start, 1 in play; 0007). |
| `fetched_at` | timestamptz NOT NULL | When the recorder fetched it. |

### market_record_runs

One row per recorder pass that reached Neon (migration 0007, ML program W3), so a pass that recorded
nothing is visible.

- **PK**: `run_id` (identity)
- **Indexes**: `market_record_runs_at` (`run_at`)
- **Upsert rule**: insert-only (`queries.market_record_run_insert`).
- **Checks**: `mode` in `daily` / `live` / `manual` / `engine` (`engine`: migration 0013); `ok` exactly when `error` is null.
- **Growth**: per pass: about 300 rows a month; the live engine adds one per database cycle (at most 144 a
  day while matches are near, 24 a day otherwise): up to ~4.4k rows (~1.5 MB) a month.
- **Written by**: `edge/market_record.py`; `engine/live_engine.py` (mode `engine`: its counts, or the error)
- **Read by**: people (`SELECT * FROM market_record_runs ORDER BY run_at DESC LIMIT 5`)

| column | type | meaning |
|---|---|---|
| `run_id` | bigint NOT NULL | Identity. |
| `run_at` | timestamptz NOT NULL | When the pass wrote the row (default now()). |
| `mode` | text NOT NULL | `daily`, `live` or `manual` (the recorder), or `engine` (the live engine's heartbeat, migration 0013). |
| `workflow_run` | text | `GITHUB_RUN_ID` of the run, when there is one. |
| `ok` | boolean NOT NULL | The pass finished without a failure. |
| `summary` | jsonb | The pass's counts (mapping, books, windows, requests). |
| `error` | text | The failure, redacted; null when ok. |

### llm_spend

What each AI call cost, one row per call (migration 0011, docs/security/08-sms-pumping.md): the
monthly budgets of the fact fetcher and the summaries read it, so overlapping runs cannot lose each
other's spend (the published JSONL logs could).

- **PK**: `spend_id` (bigserial)
- **Indexes**: `llm_spend_month` (`scope`, `mode`, `run_at`)
- **Upsert rule**: insert-only (`queries.llm_spend_insert`), one row as each call returns.
- **Checks**: `scope` in `notes_fetch` / `notes_summarize`; tokens, tool calls and `usd` not negative.
- **Growth**: per AI call: a few to ~40 a day (Groq reads), ~15k rows, ~2 MB a year at most.
- **Written by**: `insights/notes_summarize.py` (`llm_common.SpendLedger`; only when the run's env has `DATABASE_URL` and it is live). `notes_fetch` rows are history: that fetcher was retired on 2026-11-11.
- **Read by**: nothing since 2026-11-11 (the dollar budgets it fed were OpenAI's; Groq's free plan is $0 a call). A record of every call.

| column | type | meaning |
|---|---|---|
| `spend_id` | bigint NOT NULL | Serial id. |
| `scope` | text NOT NULL | Which budget: `notes_fetch` or `notes_summarize`. |
| `mode` | text NOT NULL | `live` (a dry run never writes). |
| `run_at` | timestamptz NOT NULL | The run's start; its calendar month (UTC) is the budget's. |
| `model` | text NOT NULL | The model called: `groq/<model id>` since 2026-11-09; OpenAI model ids before. |
| `input_tokens` | integer NOT NULL | Input tokens of the call. |
| `output_tokens` | integer NOT NULL | Output tokens, reasoning included. |
| `tool_calls` | integer NOT NULL | Web searches of the call (the retired fact fetcher; 0 for a read). |
| `usd` | numeric(12,6) NOT NULL | Estimated cost at list price ($0 on Groq's free plan). |
| `workflow_run` | text | `GITHUB_RUN_ID` of the run, when there is one. |
| `recorded_at` | timestamptz NOT NULL | When the row was written (default now()). |

### ev_moments

Each side of a match's series market at a fixed grid of moments, passes included (migration 0014; owner decision 2026-11-04;
docs/research/ev-program-2026-11-04.md): the record a later refit learns from. It carries every input to the estimate; outcomes are not
here, the refit settles them by `match_key` (not built yet).

- **PK**: `moment_id` (identity)
- **Indexes**: `ev_moments_at` (`observed_at`); unique (`match_key`, `moment`, `side`)
- **Upsert rule**: insert-only (`queries.ev_moments_insert`, a repeat is skipped).
- **Checks**: `side` and `focus` in `a` / `b`; `rating` in `red` / `amber` / `green`.
- **Growth**: per match: about 6 moments x 2 sides, at most ~30 x 2. ~60 tracked BO3s a month: ~750 rows, ~250 KB a month. Kept: no fade.
- **Written by**: `engine/live_engine.py`, through `live_state.record_moments`' queue, in the database cycle
- **Read by**: people; the later refit. Never per request.

| column | type | meaning |
|---|---|---|
| `moment_id` | bigint NOT NULL | Identity. |
| `match_key` | text NOT NULL | `ledger_contract.match_key`. |
| `moment` | text NOT NULL | `pre_6h`, `pre_1h`, `pre_5m`; `t1_5` (first moment after map 1), `t2_5` (the decider's); `map2_10`, `decider_dip_10`, `map1_dip_5` (first time at that dip, in cents); `alert_<situation>_<side>` (the row of a post). |
| `observed_at` | timestamptz NOT NULL | When the engine rated it. |
| `side` | text NOT NULL | The market's team `a` or `b`. |
| `focus` | text | The team the table's row was oriented to. |
| `sit` | text NOT NULL | `pre`, `after_m1`, `dog_won_m1`, `map2`, `decider`, `decider_dip`, `map1_dip`, or `market` (no estimate beyond the price). |
| `rung` | double precision | The dip rung reached, when the situation has one. |
| `bo` | smallint | Best of. |
| `dog` | boolean | The focus team was the pre-match underdog (in-play situations). |
| `mid` | double precision | (bid + ask) / 2 of this side's book; null when one-sided or stale. |
| `bid` | double precision | Best bid. |
| `ask` | double precision | Best ask, before the fee. |
| `fee_rate` | double precision | The market's taker fee rate used. |
| `spread` | double precision | Best ask minus best bid. |
| `ask_depth_usd` | double precision | USDC offered within 2 cents of the best ask. |
| `baseline` | double precision | The focus team's price the dip is measured from. |
| `pre_close` | double precision | This side's last price before the start. |
| `model_prob` | double precision | This side's published chance (`mkt-calls.json`), when there is a call. |
| `model_lo` | double precision | Its range, low. |
| `model_hi` | double precision | Its range, high. |
| `table_version` | text NOT NULL | `engine/ev_table.json`'s version (`none` when it could not be read). |
| `rules_version` | text | Migration 0016: `live_ev.rules_version` (table version + thresholds hash); NULL on rows before it. |
| `estimate` | double precision | Our estimate; null: none at this moment. |
| `low` | double precision | Low end of its range; null on the market-right estimate. |
| `high` | double precision | High end. |
| `limit_central` | double precision | `limit_now` on the estimate, before the fee and before the cap at the ask. |
| `limit_strict` | double precision | The same on the low end. |
| `limit_hold` | double precision | `live_ev.limit`: the highest ask that holds up as the price moves there; never shown. |
| `rating` | text NOT NULL | `red`, `amber` or `green`. |
| `quality` | boolean NOT NULL | The price passed the alerts' staleness, spread and depth test. |
| `posted` | boolean NOT NULL | An alert had posted for this match, side and situation. |
| `written_at` | timestamptz NOT NULL | When the row was written (default now()). |

### edge_alerts

The Live Edge alert log (plan section 3: every alert and its outcome is logged; migration 0006).
Written by the engine when it posts a Discord alert (`engine/live_alerts.py`). `rule`: the situation since 2026-11-04 (`pre`,
`dog_won_m1`, `after_m1`, `map2`, `decider`, `decider_dip`, `map1_dip`), with `model_prob` our estimate and `gap` the points after
costs; `result`: a results post (side the winner, `model_prob` the published chance for the winner, `market_price` its
price before the start, 0.5 when unknown; since 2026-11-11 written only once Polymarket's settlement and our own result
agree); `correction`: the one correction of an earlier `result` post that named the other winner (same columns, side
the confirmed winner); `upgrade:<situation>`: the one "upgraded to green" note on a play first posted
amber (an annotation, never a second play); `playresult` (since 2026-11-26): the Discord HIT / MISS post of a play,
right after its match's results post (side the play's side, `model_prob` its estimate, `market_price` its posted price,
`gap` won (1 / 0) minus that price); `playcorrection`: that grade's one correction after the match's `correction` (same
columns); older rows: `model`, `A` or `B`. Graded by `ledger/plays_record.py` (one play per
match, market and side), which leaves `outcome` unfilled: the grade is computed, not written back.

- **PK**: `alert_id` (identity)
- **Indexes**: `edge_alerts_match` (`match_key`); unique (`match_key`, `market_kind`, `side`, `rule`, `alert_at`)
- **Upsert rule**: insert an alert; later only `outcome` and `outcome_at` are filled.
- **Checks**: probabilities between 0 and 1; `outcome` and `outcome_at` set together.
- **Growth**: per alert raised (a few a day, at most 12 an hour).
- **Written by**: the live engine (`engine/live_engine.py alert_pass`, `results_pass`)
- **Read by**: `engine/live_engine.py` (what was raised), `ledger/plays_record.py` (`queries.plays_inputs`), `ledger/ev_refit.py`

| column | type | meaning |
|---|---|---|
| `alert_id` | bigint NOT NULL | Identity. |
| `alert_at` | timestamptz NOT NULL | When the alert was raised. |
| `match_key` | text NOT NULL | `ledger_contract.match_key`. |
| `market_kind` | text NOT NULL | `series` or `map1`..`map9`. |
| `side` | text NOT NULL | `a` or `b` (as in `market_map`). |
| `model_prob` | double precision NOT NULL | The model's probability for that side. |
| `market_price` | double precision NOT NULL | The market price compared with it. |
| `gap` | double precision NOT NULL | `model_prob` minus `market_price`. |
| `rule` | text NOT NULL | The rule and version that raised it. |
| `outcome` | text | `won`, `lost` or `void`, filled after the match. |
| `outcome_at` | timestamptz | When the outcome was filled. |
| `rules_version` | text | Migration 0016: `live_ev.rules_version` in force when it posted (table version + thresholds hash); NULL before. |

### schema_migrations

Applied migrations.

- **PK**: `version`
- **Indexes**: the PK only
- **Upsert rule**: insert only, one row per applied migration; a changed file of an applied migration is an error.
- **Written by**: `db/migrate.py`
- **Read by**: `db/migrate.py` (`--status`), `queries.table_counts`

| column | type | meaning |
|---|---|---|
| `version` | text NOT NULL | `0001` (`db/schema.sql`) or the `NNNN` of `db/migrations/NNNN_<name>.sql`. |
| `name` | text NOT NULL | `schema` or the file's `<name>`. |
| `checksum` | text NOT NULL | sha1 of the file (`\r\n` normalised). |
| `applied_at` | timestamptz NOT NULL | When it was applied (default `now()`). |

## Views

Both are empty while `player_map_stats` is empty.

### player_form_90d

Each player's mean plus_minus per map over the 90 days to the anchor date
`(SELECT max(date) FROM series)`, against their mean over the 365 days
before that window. Recent window `(anchor - 90, anchor]`, base window
`(anchor - 455, anchor - 90]`. Only players with a map in the recent window.

- **Read by**: nothing in code (the view stays for ad-hoc SQL)

| column | type | meaning |
|---|---|---|
| `player` | text | Lowercased handle. |
| `team` | text | The player's team on their newest map in the recent window. |
| `maps_90d` | bigint | Maps in the recent window. |
| `pm_90d` | double precision | Mean plus_minus per map in the recent window. |
| `maps_base` | bigint | Maps in the base window. |
| `pm_base` | double precision | Mean plus_minus per map in the base window (NULL with no maps). |
| `form_delta` | double precision | `pm_90d - pm_base` (NULL without a base). |

### team_form_delta

Per team and event: the five players with the most maps for that team in
that event (ties by player name) and the sum of their form deltas going in.
`event_start` = the event page's first series date. Point in time: only
series dated before `event_start` are used; recent window
`[event_start - 90, event_start)`, base window
`[event_start - 455, event_start - 90)`. A starter without maps in both
windows adds nothing to the sum.

- **Read by**: nothing in code (the view stays for ad-hoc SQL)

| column | type | meaning |
|---|---|---|
| `team` | text | Team. |
| `event_page` | text | Event page (`series.event_page`). |
| `event_start` | date | First series date of that event page. |
| `starters` | text[] | The (up to) five players, most maps first. |
| `form_delta` | double precision | Sum over the starters of recent mean minus base mean plus_minus (NULL when no starter has both). |

## Roles

- `faceoff_ledger_writer` (migration 0002, no login): SELECT and INSERT on `prediction_ledger`; the connecting role switches to it for every ledger append.
- `faceoff_build_reader` (migration 0008): SELECT on every table of the schema, now and later (default privileges), nothing else; no CREATE, so it cannot apply migrations. Created without login; `python db/roles.py reader-url --out .env.reader` gives it a random password and writes its URL for Vercel's `DATABASE_URL` (the site build only reads). docs/security/03-supabase-storage.md.
- `faceoff_writer` (migration 0010): SELECT, INSERT, UPDATE, DELETE on every table but `prediction_ledger` and `schema_migrations` (SELECT only), now and later; USAGE on sequences; member of `faceoff_ledger_writer` for ledger appends; no CREATE, DROP, ALTER or TRUNCATE. The refresh workflows' `DATABASE_URL`.
- `authenticated` / `anonymous` (Neon's Data API roles): no grants (migration 0009); the Data API is off.
- The owner (`neondb_owner`): migrations only: GitHub `DATABASE_URL_ADMIN` on the migrate steps, and the local `.env`.
