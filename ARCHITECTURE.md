# Architecture

Face-Off is a fan-analytics site for CS2: win probabilities, map veto
simulation and calibrated confidence for every tracked S/A-tier series. It is
stdlib-only Python plus one static HTML page, rebuilt by GitHub Actions and
served by Vercel.

One rule governs the design: **`data/matches.json` is the only thing ingested
as results; every number on the site is a pure function of the committed data,
recomputed at build time.**

> **Keep this file current.** Any change that adds, moves, renames or removes a
> module, a data file, a workflow step or a folder updates the matching section
> here **and** adds a line to the [change log](#change-log) in the same commit.
> `tests/test_architecture.py` fails when a code file is missing from the
> module map, when the map names a file that does not exist, or when code
> appears outside the code folders.

---

## Repository layout

```
Face-Off/
├── paths.py            the folder layout in code; every entry point imports it first
├── model/              the prediction engine and the rating / feature history it reads
├── evaluation/         walk-forward evaluation, weight fitting, leakage proofs
├── collectors/         Liquipedia and Valve-repository fetchers + parsers  ->  data/*.json
├── pipeline/           scheduled refresh jobs and data maintenance
├── checks/             data-quality gates and freshness / consistency checks
├── viewer/             bundle + static page builder, page template, site media
├── api/                Vercel serverless functions: the on-demand notes endpoint
├── db/                 Postgres (Neon) copy: schema, migrations, connection, the only SQL
├── tests/              unittest suite (python -m unittest discover -s tests)
├── data/               inputs, caches and committed outputs: data only, no code
├── assets/             source art (full-size originals; the site uses viewer/media/); logos/ = team icons kept in the repo
├── .github/workflows/  daily refresh, live refresh, freshness validation
└── vercel.json         site build: bundle -> page -> status feed, served from public/
```

Folders hold code by **role**, not by layer of an import graph: `model/` may be
imported by everything, `pipeline/` and `checks/` are the scripts the workflows
run, and `viewer/` turns the data into the site.

### Imports: flat module names via `paths.py`

The folders are not Python packages. Each script and test starts with:

```python
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402  (puts every code folder on sys.path)
```

`paths.py` puts every folder in `paths.CODE_DIRS` on `sys.path`, so modules
import each other by flat name (`import backtest`, `import lpfetch`,
`import events`) wherever they live, and any script runs directly as
`python <folder>/<script>.py` from the repo root. It also exports `ROOT`,
`DATA` (`data/`), `RAW` (`data/raw/`) and `VIEWER`; code that reads or writes
data uses `paths.DATA` rather than a path relative to its own file.

Module names must stay unique across all code folders (they share one
namespace). A new code folder goes in `paths.CODE_DIRS`, `pyrightconfig.json`
and the layout above.

---

## Data flow

```
 Liquipedia (MediaWiki API)                 Valve's public CS repository (GitHub)
          │                                              │
          ▼                                              ▼
 collectors/lpfetch.py  polite cached fetch     collectors/valve_repo.py   tree + raw pages
 (2.5 s gap, retries, stale ledger)             collectors/lineups.py ─────► data/lineups.json
          │                                     collectors/valve_results.py► data/valve_results.json
          ▼                                              (second source, cross-check only)
 pipeline/daily_refresh.py   discovery ─► data/raw/lp_titles_selected.txt
 (--live: only running events)
          │
          ▼
 collectors/collect_liquipedia.py ─► data/matches.json   (full rebuild every run)
                                     data/team_aliases.json
          ├─ collectors/rosters.py ─► roster candidate ─► roster-review issue
          │                           └─ pipeline/promote_rosters.py --yes ─► data/roster_events.json
          ├─ collectors/event_lineups.py ─► data/event_lineups.json
          ├─ viewer/fetch_assets.py ─► viewer/assets.json, data/raw/media/
          ├─ collectors/vrs.py ─► data/vrs_snapshots.json   (Valve standings, dated snapshots)
          └─ pipeline/lower_refresh.py ─► data/matches_lower.json   (last step, daily only)
          │
          ▼
 checks/data_gates.py   schema, duplicates, counts, names, Elo bounds, cross-source
          │             FAIL ─► publish blocked + GitHub issue with the report
          ▼ pass
 pipeline/build_db.py ─► data/faceoff.db   (read-only SQLite copy, committed)
          │
 db/pgsync.py ─► Postgres (Neon) copy: series, maps, live picks from the bundle, results;
          │      never fails the run; "postgres" key in data/refresh_status.json
          │      (skipped without the DATABASE_URL secret)
          ▼  commit data/ + push  ─►  Vercel build (vercel.json)
 viewer/build_bundle.py ─► viewer/data-bundle.json  (Elo, form, pools, H2H,
          │                                          predictions, veto, track record,
          │                                          notes: viewer/notes_data.py + model/notes.py
          │                                          over data/notes_facts.json, display only;
          │                                          stats: viewer/stats_build.py over matches,
          │                                          events, lineups.json, Elo trace)
          ▼
 viewer/build_viewer.py ─► public/index.html + public/img/   (renders only from the bundle)
          │                 + public/notes/inputs-<v>.json   (static copy of the notes snapshot)
          ▼
 api/notes_api.py  (Vercel function) ◄─ viewer/notes-inputs.json (snapshot, written by build_bundle)
          ▲   GET /api/notes_api?v=..&a=..&b=..   notes computed on request, CDN-cached per URL
          └── the page's notes panels
 viewer/write_status.py ─► public/status.json                (result alerts feed)
```

---

## Module map

Every code file, by folder. (Checked by `tests/test_architecture.py`.)

### Root

| File | Role |
|---|---|
| `paths.py` | Folder layout constants (`ROOT`, `DATA`, `RAW`, `VIEWER`, `CODE_DIRS`); puts the code folders on `sys.path`. |

### `model/`: prediction engine

| File | Role |
|---|---|
| `model/predictor.py` | The engine: a log-odds blend of factors (skill, form, H2H, maps/veto, roster, stakes) with `CONFIG` holding every tunable weight. `predict_match(input)` is the entry point. |
| `model/veto.py` | Veto subsystem: an exact probability distribution over legal map vetoes (`CONFIG["veto_mode"]`). |
| `model/backtest.py` | Point-in-time history: loads `matches.json` / `matches_lower.json` / roster events, folds series Elo day by day (`Timeline`, `build_dataset`), and runs the train/test backtest. Shared by the viewer, gates and evaluation. Holds the Elo decay candidates (`ELO_DECAY`: inactivity decay, K scale, return-K, VRS anchor; all off, docs/fix-elo-decay.md) and `form_evidence` (opponent-adjusted, recency-weighted form, series counts, inactivity; in every row's meta, docs/fix-form-windows.md). |
| `model/vrs_ref.py` | Point-in-time access to the VRS snapshots: `snapshot_for(day)` returns only tables published before the day; `pool_ranks` re-ranks VRS among our active teams. |
| `model/lineup_features.py` | Point-in-time lineup features from `data/lineups.json` + manual `data/roster_overrides.json`. |
| `model/roster_flags.py` | Display-only "treat with caution" roster flags shown beside predictions (not a model input). |
| `model/roster_state.py` | Display-only roster state per team per day from the Liquipedia squad history: active five, last squad move, recent moves, series/maps this exact five played together (point-in-time). Feeds `roster_flags`, the match card's Roster panel and the notes; never a model input. |
| `model/tenure.py` | Point-in-time roster tenure (days with the current five, join dates) from dated lineups + squad histories. Display only: tenure failed its held-out test, so it is not a model input; the notes read it. |
| `model/notes.py` | Matchup notes engine and tool: deterministic rules (rest, schedule, tenure, streak, head-to-head, form, stand-ins, rumours) over the bundle's `notes` section; `get_notes` / `get_notes_batch` / `team_notes` + CLI (`docs/notes-tool-manifest.json`). Pure, no I/O; never read by the predictor. |
| `model/notes_facts.py` | Fact schema v1 of the notes' web facts: validation, ids, merge and point-in-time selection (shared by the fetcher and the engine). |

### `evaluation/`: is the model honest?

| File | Role |
|---|---|
| `evaluation/walkforward.py` | Walk-forward fit and evaluation of factor weights; writes `data/walkforward_report.json` (the site's track record). `oof_picks()` exposes the per-series out-of-fold picks through the same fold loop (`fold_fits`) as `run()` (read by `db/backfill.py`). |
| `evaluation/elo_decay_ablation.py` | Walk-forward ablation of the Elo decay candidates (shipped blend weights frozen) with the gap / VRS-collapse stress slices and the ship gate; also the evidence behind the divergence thresholds. Writes `data/elo_decay_report.json`. |
| `evaluation/form_ablation.py` | Walk-forward ablation of form: status quo vs opponent-adjusted form as a blend term vs form as a band-only uncertainty signal, with gap / schedule stress slices; also the evidence behind the form guardrails. Writes `data/form_ablation_report.json`. |
| `evaluation/fit_weights.py` | Fits factor multipliers on the train split. |
| `evaluation/leakage_check.py` | Proves every feature is strictly pre-match (scramble / truncate tests with canaries); test 8 covers the matchup notes. |
| `evaluation/notes_eval.py` | Fire rate of each matchup-notes rule over the last 12 months and its threshold sweep (informational, not a signal test); writes `data/notes_eval_report.json`. |

### `collectors/`: sources to `data/`

| File | Role |
|---|---|
| `collectors/lpfetch.py` | Polite, cached Liquipedia API fetcher (`data/raw/pages/`), throttling and stale-page ledger. |
| `collectors/collect_liquipedia.py` | Parses cached tournament wikitext into `data/matches.json`, `team_aliases.json`, `matches_lower.json`. |
| `collectors/rosters.py` | Stand-in / missing-IGL roster events from team pages (supervised: builds a candidate). |
| `collectors/event_lineups.py` | Per-team, per-event lineups from cached tournament pages (no network). |
| `collectors/lineups.py` | Per-match five-man lineups from the per-roster pages in Valve's public repository. |
| `collectors/valve_results.py` | Second, independent results source (Valve rows) used only as a cross-check. |
| `collectors/vrs.py` | Valve Regional Standings global tables as dated snapshots (`data/vrs_snapshots.json`): incremental in the daily refresh (published = first seen), `--from-clone` rebuild from a git clone (published = first commit). Reference signal only, never the site's ranking. |
| `collectors/valve_repo.py` | Read access to Valve's public GitHub repository (one tree call per process, raw pages) for `lineups.py` and `valve_results.py`. |
| `collectors/notes_fetch.py` | Web facts for the matchup notes (player form, stand-ins, roster rumours) for teams playing in the next 3 days: one OpenAI Responses API call per team (`web_search`, form + news in one strict JSON answer), at most once per 24 h; validated with `notes_facts`, appended to `data/notes_facts.json`; per-run manifest + log; call cap and a hard monthly budget (`FACEOFF_NOTES_BUDGET_USD`, summed from the log); `--dry-run` on recorded fixtures (`tests/fixtures/notes_fetch/`). Display context only. |
| `collectors/notes_summarize.py` | AI-written match writing: post-match recaps for matches finished in the last 3 days (house style: cause first, map by map, the model check, what's next) and a pre-match analyst read for scheduled matches (headline, the read, 2-4 "what decides it" keys, how the underdog wins it), from the model's own numbers, a per-team brief (rank, Elo trend, last series with opponent ranks, run at this event, rest, 90-day map pool, roster), the event (tier, prize, stage, format) and the notes (no web search); its own model (`FACEOFF_SUMMARY_MODEL`, default gpt-5-mini, medium reasoning); grounding check rejects any number not in the input; rewrites on changed input or `PROMPT_VERSION`; own monthly budget (`FACEOFF_SUMMARY_BUDGET_USD`, default $10). Writes `data/notes_summaries.json`. |

### `pipeline/`: scheduled jobs

| File | Role |
|---|---|
| `pipeline/daily_refresh.py` | The refresh the workflows run: discovery, page refresh (`--live` for running events), rebuild, rosters, assets, lineups, second source, lower tier; `--check-status` turns long outages red. |
| `pipeline/lower_refresh.py` | Daily refresh of lower-tier results (rating data only; failure only warns). |
| `pipeline/backfill_lower.py` | Slow, resumable one-off backfill of 2025 lower-tier results. |
| `pipeline/roster_watch.py` | Diffs the roster candidate against the live roster file for the review issue. |
| `pipeline/promote_rosters.py` | Rebuilds and promotes the reviewed roster candidate (`--yes`). |
| `pipeline/build_db.py` | Rebuilds `data/faceoff.db` (read-only SQLite copy with a `schema_doc` table). |

### `checks/`: quality and freshness

| File | Role |
|---|---|
| `checks/data_gates.py` | Gates a rebuilt `matches.json` against the published one; blocks the publish on failure. |
| `checks/cross_source_check.py` | Agreement report between `matches.json` and `valve_results.json`. |
| `checks/vrs_divergence.py` | The Elo-vs-VRS guardrail: flags rank divergence, stale ratings and published matchups whose favourite sits far below the underdog on VRS; GitHub warnings + run summary in the daily refresh (never blocks). |
| `checks/validate_freshness.py` | Independent schedule: Liquipedia vs repo vs deployed site; restarts the live refresh when behind. Check E: the evaluation reports cover the newest series (starts the daily refresh). Splits problems into hard (overdue results, long-stale pages, stale reports, site) and healable (a live page behind); a Liquipedia refusal means unverified, not a failure. |
| `checks/roster_freshness.py` | Roster freshness check: teams with a match in the next 14 days must have their Liquipedia team page verified within 2 days, squad data and site roster matching it, and no card note read from lineups older than the last squad move. Fails the daily run (issue); the site build prints it and shows failing teams. |
| `checks/roster_overrides_check.py` | Validates `data/roster_overrides.json` names against known players and teams. |
| `checks/page_smoke.py` | Refuses to ship a broken page: placeholders filled, data inlined, and the page script parses (`node --check`). Runs after every page build (Vercel, `daily-refresh.yml`, `ci.yml`, the pre-push hook); a failure fails the build so the last good deployment keeps serving. |
| `checks/run_summary.py` | Last step of the refresh workflows: writes each failed step with its last output lines, plus stale pages and skipped steps from `refresh_status.json`, to the run's summary page. |

### `viewer/`: the site

| File | Role |
|---|---|
| `viewer/build_bundle.py` | Emits `viewer/data-bundle.json`, the single versioned derived-data bundle. |
| `viewer/notes_data.py` | The bundle's `notes` section = the notes snapshot: engine inputs from `data/`, cleaned web facts, freshness, next fixtures, `inputs_version`; `write_inputs` writes `viewer/notes-inputs.json`; `page_payload` is the page's small `NOTES` (no notes: the page asks `api/notes_api.py`). |
| `viewer/build_viewer.py` | Computes everything from the data (`build_data`) and renders the static page from `template.html` + the bundle; inlines the images, event logo colours (`IMG.evcolor`) and the generated tournament art (`IMG.evgen`, written to `img/` as hashed SVGs). |
| `viewer/map_record.py` | Map records with provenance for the page (`data.maplog`): counted maps (S/A events, the model's map records) and reference maps (Liquipedia lower tier, never counted), dated, by event; `record()` gives a day's counted / all-events record and coverage. Display only; nothing in `model/` imports it. |
| `viewer/stats_build.py` | The bundle's `data.stats` (`build()`): records, streaks, scorelines, per-map n/w + rounds/sides/handicap, weekly Elo history and peak rank, lineup eras, player team histories (key = lowercase handle), global map meta, Elo rank movement. Pure counting over matches.json, the parsed events, lineups.json and the Elo trace; no model math. Contract: `docs/OVERHAUL_PLAN.md`, `docs/bundle-schema.md`. |
| `viewer/events.py` | Tournament discovery and parsing from cached pages (infobox, format, brackets, schedule). |
| `viewer/event_art.py` | Generated per-tournament key art: a small seeded SVG per event (beams, glow, pattern) in its logo's colours. |
| `viewer/fetch_assets.py` | Logos, map art, flags and team-page roster data from Liquipedia into `viewer/assets.json`. |
| `viewer/team_colors.py` | Team colours from logo pixels (stdlib PNG decoder). |
| `viewer/veto_cache.py` | Content-addressed cache of veto distributions (`data/veto_dist_cache.json`), fingerprinted on model code. |
| `viewer/write_status.py` | Writes `public/status.json`, the small feed the page polls for new results. |

Non-code viewer files: `viewer/template.html` (the whole front end: HTML, CSS,
JS), `viewer/assets.json` (asset index, committed), `viewer/media/site_bg.jpg`
(site background), and optional tournament art supplied by hand:
`viewer/media/events/<event slug>.<jpg|png|webp>` (one event); without it an
event gets key art generated from its logo (`viewer/event_art.py`), and an event
with no logo falls back to map art from its pool.

### `api/`: serverless functions (Vercel)

| File | Role |
|---|---|
| `api/notes_api.py` | `GET /api/notes_api`: matchup / team notes on request from the snapshot `viewer/notes-inputs.json` via `model/notes.py`; structured errors, version pinning (409), CDN cache headers, in-instance LRU; `--serve` runs it locally. Decision record: `docs/notes-contracts.md` section 4. |

### `db/`: Postgres (Neon) copy

Optional: the only code that needs a package outside the stdlib (`psycopg`,
`requirements.txt`), imported lazily in `db/pgconn.py` only, so every module
imports without it and callers fall back to the JSON files. Contracts:
`docs/postgres-migration.md`; tables and columns: `db/DATA_DICTIONARY.md`.
The model reads Postgres only when `FACEOFF_DATA_SOURCE=postgres`
(`backtest.load_matches` / `read_lower`, real files only): it compares
`queries.load_records` with the JSON in the checkout and uses it only when
equal, else a `WARNING` and the JSON. Unset (the default) is the JSON path.

| File | Role |
|---|---|
| `db/pgconn.py` | `connect()` (URL from `DATABASE_URL` or `.env`, one retry for a Neon cold start, `FACEOFF_PG_SCHEMA` -> search_path, non-public schemas on the direct host because the pooler drops `SET search_path`), `DBError` / `DBUnavailable`, `redact()`, `drop_schema()` for test schemas. |
| `db/migrate.py` | Applies `db/schema.sql` (version 0001) then `db/migrations/NNNN_*.sql`, each in its own transaction, recorded with a checksum in `schema_migrations`; re-run = no-op, a changed applied file is an error. `--status`. |
| `db/queries.py` | The only SQL used by the model, refresh and build: `load_records`, `series_since`, `maps_for_series`, `upsert_series` (COPY into temp tables, snapshot reconcile, `IS DISTINCT FROM`), `table_counts`, `record_prediction(s)`, `prediction_history`, `player_form`, `team_form_delta`, `upsert_player_map_stats`; for the backfill `records_between`, `window_counts`, `delete_predictions`. |
| `db/pgrows.py` | Pure, lossless JSON record <-> `series` / `maps` row mapping (`SERIES_COLS`, `MAP_COLS`, `to_rows`, `from_rows`); byte-identical round trip of both match files. |
| `db/scoreboard.py` | `PlayerMapStat` shape, `parse_scoreboard()` stub (no per-player K-D source yet: returns []), `validate()` for `player_map_stats` rows. |
| `db/backfill.py` | CLI loader + verification report: `--since/--until/--month/--all` (default: 90 days to the newest series), `--table`, `--dry-run`, `--report PATH`; migrate first, one transaction per (table, source, month chunk), failed chunks rolled back and reported, re-run resumes (idempotent upserts). Loads series/maps from both match files, player_map_stats via `scoreboard.parse_scoreboard` over cached event pages (0 rows today), predictions = `walkforward.oof_picks()` as `walkforward-<SHIPPED_FIT_END>`; compares every id of the window JSON vs Postgres field by field. |
| `db/pgsync.py` | Dual-write after a refresh (workflow step after `build_db.py`), always exits 0: migrate, `upsert_series` for both match files, the live picks of `viewer/data-bundle.json` (event matches with a `pred`; `series_id` from the cached event pages via `series_index()`, the id `collect_liquipedia` gives the series; unmatched picks skipped and counted) as `live-<SHIPPED_FIT_END>-<config hash>`, then results for picks whose series exists. Writes `refresh_status.json["postgres"]` only when it changes; a live run with unchanged data files does not connect. `--status-file`, `--bundle`. |

Non-code db files: `db/schema.sql` (migration 0001: tables, indexes, views),
`db/migrations/` (later migrations, none yet), `db/DATA_DICTIONARY.md`.

### `tests/`

One `test_<area>.py` per area, `unittest` only. `test_architecture.py` keeps
this document and the layout in step.

---

## Data files (`data/`)

| File | Written by | Notes |
|---|---|---|
| `matches.json` | `collect_liquipedia` | Source of truth for S/A results. |
| `matches_lower.json` | `collect_liquipedia` via `lower_refresh` | Lower-tier rating data, never shown as events. |
| `team_aliases.json` | `collect_liquipedia` | Output only. |
| `roster_events.json` | `promote_rosters` | Human-confirmed; never auto-applied. |
| `roster_overrides.json` | by hand | Dated manual lineup moves (`checks/roster_overrides_check.py`). |
| `inactive_teams.json` | by hand | Teams hidden as inactive on the site. |
| `hltv_players.json` | by hand | HLTV profile id + slug per player handle; a player's name links to that profile (`build_viewer.hltv_profiles` → `players[k].hltv`). |
| `lineups.json` | `collectors/lineups.py` | Incremental; failure-tolerant. |
| `event_lineups.json` | `collectors/event_lineups.py` | Rebuilt by every daily refresh (`refresh_event_lineups`, no network). |
| `valve_results.json` | `collectors/valve_results.py` | Cross-check only. |
| `vrs_snapshots.json` | `collectors/vrs.py` | VRS global tables by as-of date with the date each was published; read through `model/vrs_ref.py` (published < match day only). |
| `elo_decay_report.json` | `evaluation/elo_decay_ablation.py` | Elo decay ablation (by hand, not in the refresh). |
| `form_ablation_report.json` | `evaluation/form_ablation.py` | Form ablation and guardrail evidence (by hand, not in the refresh; gitignored like the other `form_*_report.json`: the numbers are in docs/fix-form-windows.md). |
| `refresh_status.json` | `daily_refresh` | Pages Liquipedia refused, with `stale_since`; `errors`: optional steps that failed and were skipped this run (step, error type, message, time). `postgres` (`db/pgsync.py`, kept by `daily_refresh`): ok, at, rows, error, synced; rewritten only on change. |
| `roster_status.json` | `daily_refresh.record_roster_status` | Last day Liquipedia answered each in-scope team page (`lpfetch.VERIFIED`), for `checks/roster_freshness.py`. |
| `veto_dist_cache.json` | `viewer/build_viewer.py` | Build cache, committed so Vercel builds stay warm. |
| `backtest_report.json`, `walkforward_report.json` | `backtest`, `walkforward` | Read by the viewer's track record and the Stats backtest panel. Rewritten by every daily refresh (`refresh_reports`, ~2 min); `validate_freshness` check E goes red when either trails the newest series by more than 3 days. |
| `veto_fixtures.json` | by hand | Test fixtures for the veto engine. |
| `faceoff.db` | `build_db` | Read-only SQLite copy. |
| `notes_eval_report.json` | `evaluation/notes_eval.py` | Notes rule fire rates + threshold sweeps (informational). |
| `notes_facts.json` | `collectors/notes_fetch.py` | Web facts for the matchup notes (fact schema v1, append-only, 400-day prune). Never read by the model. |
| `notes_manifest.json` | `collectors/notes_fetch.py` | Latest fetch run: scope, calls, tokens, estimated cost, monthly budget, rejected facts, failures, the `checked` ledger (24 h TTL). |
| `notes_manifest_log.jsonl` | `collectors/notes_fetch.py` | One compact summary line per fetch run (history; the monthly budget is summed from it). |
| `notes_summaries.json` | `collectors/notes_summarize.py` | AI pre-match reads (`summaries`: headline, summary, keys, underdog path) and post-match recaps (`recaps`), by event match id (kept 120 days). Display only. |
| `notes_summary_log.jsonl` | `collectors/notes_summarize.py` | One line per summary run: calls, tokens, cost, rejections (the budget is summed from it). |
| `SOURCES.md` | by hand | Where every record comes from, and the terms followed. |
| `raw/pages/`, `raw/media/`, `raw/*.txt` | `lpfetch`, `fetch_assets`, `daily_refresh` | Fetch cache, images, tracked page titles. |

Generated and gitignored: `viewer/data-bundle.json`, `viewer/notes-inputs.json`, `public/`, roster and
fill-in candidates, research reports.

---

## Automation

| Workflow | Cadence | Does |
|---|---|---|
| `daily-refresh.yml` | every 6 h + nightly | `pipeline/daily_refresh.py` → `checks/data_gates.py` → bundle → `checks/vrs_divergence.py` (warnings) → tests → page build check → `pipeline/build_db.py` → `db/pgsync.py` (Postgres copy, `DATABASE_URL` secret, never blocks) → commit + push → roster-review issue → `--check-status` → `checks/roster_freshness.py` (issue when stale) |
| `live-refresh.yml` | every 15 min | `daily_refresh.py --live` while a tracked event runs → gates → db → `db/pgsync.py` (no picks: no bundle) → push |
| `notes-facts.yml` | daily 06:47 UTC | bundle (for the 3-day scope) → `collectors/notes_fetch.py` (`OPENAI_API_KEY` secret) → bundle → `collectors/notes_summarize.py` (AI pre-match reads + recaps) → tests → commit the `notes_*` data files + push; issue on failure |
| `validate.yml` | every 30 min | `checks/validate_freshness.py`; restarts the live refresh when behind, the daily refresh when the evaluation reports are behind. Healable: waits for that refresh and re-checks, red only if it fails or does not heal. Hard: red at once. Each red run comments on the one open "Freshness check failures" issue |
| `ci.yml` | every push (not data-only) + pull requests | Full test suite → bundle + page build → `checks/page_smoke.py`; the code gate (branch protection can require it) |

Both refresh workflows share one concurrency group, so two runs never write
the cache together (`notes-facts.yml` has its own: it writes only the
`data/notes_*` files). Vercel rebuilds on every push using `vercel.json`'s
`buildCommand`; its `installCommand` installs `requirements.txt` (psycopg, for the optional
Postgres source) and falls back to an echo, so the build never depends on it. The refresh
workflows install it the same way (`|| echo ::warning::`).

## Running locally

```sh
python -m unittest discover -s tests            # full suite
python viewer/build_bundle.py viewer/data-bundle.json
python viewer/build_viewer.py out/index.html     # open out/index.html
python pipeline/daily_refresh.py --live          # backstop refresh from a home connection
python db/migrate.py [--status]                  # Postgres schema (needs DATABASE_URL + requirements.txt)
FACEOFF_PG_TESTS=1 python -m unittest tests.test_db_live   # live database tests in a scratch schema
python db/backfill.py [--all] [--dry-run]        # load the JSON history into Postgres + verification report
python db/pgsync.py [--status-file PATH]         # the refresh's dual-write (exits 0; no URL -> skipped)
FACEOFF_DATA_SOURCE=postgres python viewer/build_bundle.py   # build from Postgres (falls back to JSON)
```

---

## Change log

Newest first. One line per change that touches structure, data flow, a data
file, a workflow or a public behaviour of the site.

- **2026-10-20**: Simulate page: the "Simulate any matchup" panel and its "Open the matchup simulator" button are removed.
- **2026-10-20**: Map data provenance (docs/fix-map-data-provenance.md): every map number on the site (veto cards, veto strip, map spotlight, Map pool, Analytics map table, team Map stats) says its basis ("S/A events"), puts the sample before the rate and shows no rate under 5 maps; the all-events record from Liquipedia (qualifiers, online cups) sits beside it as "ref only", with the tournaments behind each map and an S/A coverage line (low-coverage flag under 70%). New bundle fields `maplog`, `mapcfg`, `pred.dy`. No model input or output changes.
- **2026-10-20**: Form windows (docs/fix-form-windows.md): `backtest.History.form_evidence` (opponent-adjusted, recency-weighted, shrunk form; series in 30 days; days since the last series and the gap before it) goes into every call's meta. The match card shows that evidence under "What moves the number" (`pred.ev`), and every site build prints form guardrails for scheduled calls (`pred.g`; thin evidence: < 2 rated series in 30 days; form disagrees with the rating by >= 0.15). The engine's two new form options (`form_mode` "adjusted", `form_uncertainty`) stay off: neither beat the status quo in `evaluation/form_ablation.py`.
- **2026-10-20**: Roster freshness check: a team Liquipedia verifiably has no page for (a lookup ran and answered "missing", re-checked within the 2-day SLA, e.g. PRIVATE at 1win Private Club) warns and is marked "Roster unverified: no Liquipedia team page" on its match cards (`data.rfresh.absent`) instead of failing the run; a page never looked up, or an absence not re-checked, still fails.
- **2026-10-20**: Roster freshness (`docs/fix-roster-freshness.md`): the match card's lineup change now comes from the Liquipedia squad history (`model/roster_state.py`; stints split at bench spells, Loan/Trial players counted, undated former entries closed), not Valve's monthly lineups, which showed The MongolZ five weeks stale on 2026-10-20. New Roster panel per match (series this five played together, last moves, as-of date) and the same state in the notes inputs and AI briefs; display only. `checks/roster_freshness.py` + `data/roster_status.json` hold every team with an upcoming match to a 2-day verification SLA, fail the daily run with an issue, and mark failing teams on the page.
- **2026-10-20**: Elo decay / ranking inertia (docs/fix-elo-decay.md): Valve's global standings are stored as dated snapshots (`collectors/vrs.py` → `data/vrs_snapshots.json`, new daily-refresh step `refresh_vrs`; `model/vrs_ref.py` hands out only tables published before a match). New guardrail `checks/vrs_divergence.py` in the daily refresh (warnings, never blocks): matchup, rank and stale-rating flags against VRS. Four decay candidates sit in `backtest.ELO_DECAY`, all off: none passed the walk-forward ablation (`evaluation/elo_decay_ablation.py`). Leakage check test 9 covers them and the VRS publication dates.
- **2026-10-20**: Player names link out to the player's HLTV profile in a new tab (`plink` / `pext` / `phref` in the page: rosters, lineups, lineup eras, Stats tables and search results), from `data/hltv_players.json` (hand-maintained; every current roster player, 325; IDs found through a web search engine and checked against real name and team, HLTV is never fetched). A player without an entry links to an HLTV search for the handle. The `#p-` player pages still exist but nothing links to them by name. `fetch_assets.active_roster` skips `type=staff` squads, so a team listing only owners / staff (Gaimin Gladiators, RED Canids, Gentle Mates, ...) has no roster instead of staff shown as players.
- **2026-10-20**: AI pre-match reads overhauled: `notes_summarize` sends a per-team brief (rank, Elo trend, last series with opponent ranks, run at this event, rest, 90-day map pool, roster) and the event context, allows numbers that appear in the input, and asks for a headline, the read, 2-4 "what decides it" keys and how the underdog wins it, on its own model (gpt-5-mini, medium reasoning; budget $10 a month). The Read shows the keys and the underdog line; the "Written by AI" footer is gone from the read and the recap. Stored reads are rewritten once (`PROMPT_VERSION`).
- **2026-10-20**: Sideways-scrolling strips (matchup tabs, top nav on phones, Coming up cards, day pickers, veto maps) scroll sideways only: no vertical wiggle when swiped, and the selected-tab underline sits inside the bar.
- **2026-10-20**: Match pages on phones: the "Coming up at <tournament>" header puts its long title on its own row, with View all and the page arrows below it, so the arrows no longer run off the screen.
- **2026-10-20**: No model call for PRIVATE (`build_viewer.NO_CALL_TEAMS`): its matches stay on the tournament pages but carry no prediction, so they are out of Stats and the Home / match-page Latest results, which now list only series the model called. Match pages on phones: the "Coming up at <tournament>" header puts its long title on its own row, with View all and the arrows below it, so the arrows no longer run off the screen.
- **2026-10-20**: Mobile layout fixes: on screens up to 1100px the home / match tab panel grows with its content (it was a fixed 36rem, which cut off the overview's veto, "What moves the number" and "The read", and let Analytics spill over Latest results) and the overview's two halves stack; on phones (up to 640px) Stats' "Every call" rows are stacked cards (date and verdict, match, model's pick) instead of a table you swipe sideways, and every Stats pager (Every call, By tournament, Every team, Most / Least consistent) is the same arrow pair at the right of its panel title; the season range buttons drop under the title on phones; Most / Least consistent lose their subtitles. Matchup card: the court arrows wrap (after the last match comes the first), the "New lineup" badge is no longer on the card (the caution panel still has it), both logo hexagons are the same size on phones, and Fnatic's logo is its icon instead of the wordmark (`assets/logos/fnatic.png`, kept by `fetch_assets.LOCAL_ICONS` across refreshes).
- **2026-10-19**: Rankings are our own Elo everywhere: `stats.elo_rank` (`viewer/stats_build.py`) ranks only teams with a series in the last 90 days, the page uses it as the single rank (`T[t].rank`) for the Home / match-page standings ("Elo rankings"), the matchup hero, team lists, pickers, search, group tables, Match Center importance, event seeds and the team page's world and region ranks. No outside ranking is read or shown any more (the old standings collector, its data files, freshness gate, workflow check, DB table, bundle fields and Rankings tabs are removed; bundle v3). The team pool's extra 50 is the Elo top 50 active teams (`events.elo_top_teams`, shared with `fetch_assets`); a team's region comes from its Liquipedia region (`regionOf` on the page). Lineups and the results cross-check read Valve's public repository through the new `collectors/valve_repo.py`. Site UX: every `<select>` opens a styled list (Match Center's own boxes, `ddEnhance` for the rest), the Match Center list fits the window height, and result rows are one layout (event, date and verdict; teams on one line; scores split by a hairline).
- **2026-10-19**: The daily refresh also rewrites `data/event_lineups.json` and the evaluation reports (`backtest_report.json`, `walkforward_report.json`); before, nothing did, and the Stats page's backtest / track-record boxes sat at 10-07. `validate_freshness` check E fails when a report trails the data; `tests/test_site_inputs.py` requires every data file the site build reads to declare what refreshes it.
- **2026-10-17**: `.githooks/pre-push` drops the test suite (CI runs it on GitHub after the push); it keeps only the quick page build + `page_smoke` check.
- **2026-10-17**: New code folder `db/` (in `paths.CODE_DIRS`): Postgres (Neon) schema `db/schema.sql` (series, maps, player_map_stats, predictions, schema_migrations; views player_form_90d, team_form_delta), `db/migrate.py`, `db/pgconn.py`, `db/queries.py`, `db/pgrows.py`, `db/scoreboard.py`, `db/DATA_DICTIONARY.md`; optional `requirements.txt` (`psycopg`). Nothing in the pipeline or the site reads it yet; JSON stays authoritative. `db/backfill.py` loads the history (month-chunked, resumable, with a JSON-vs-Postgres verification report) and stores the walk-forward out-of-fold picks (`walkforward.oof_picks()`, same fold loop as `run()`, report unchanged) as predictions `walkforward-<SHIPPED_FIT_END>`. `db/pgsync.py` dual-writes after both refresh workflows (new step after the SQLite copy; `requirements.txt` installed with a warning fallback, also as Vercel's `installCommand`; `api/requirements.txt` keeps the notes function stdlib): series, maps, the bundle's live picks and their results; `refresh_status.json` gains a `postgres` key (kept by `daily_refresh.write_status`). `FACEOFF_DATA_SOURCE=postgres` makes `backtest.load_matches` / `read_lower` read Postgres when it equals the JSON.
- **2026-10-17**: Stats page (`#record`) becomes a hub with underlined sub-tabs: Model record (unchanged, plus a Backtest panel from `DATA.track.backtest`: shipped model vs Elo only), Map meta (`#record.maps`: per-map CT/T balance, avg rounds, OT and close rates, most played by / best on it, from `DATA.stats`) and Leaderboards (`#record.leaders`: team and player top-10s from `DATA.stats`).
- **2026-10-17**: `#rankings` (Face-Off Elo with 30-day movement, form, Elo sparkline, streak, peak and lineup) and `#p-<player>` pages (profile, team-history timeline, stints, teammates, current lineup) from `DATA.stats`; player names in lineups, tournament team cards and search now link to the player page.
- **2026-10-17**: Team page (`#t-`) overhaul from `data.stats`: stat tiles (Elo rank and movement, peak rank, weeks in top 10, 90-day record, streak, overtime), a weekly Elo history chart, a 180-day map stats table (rounds, CT/T, round handicap), series scorelines, lineup eras, the newest 12 series with opponent Elo and upcoming matches (replaces the 90-day map pool bars). New matchup tab "Analytics" (home and `#m-`): generated reasons each side could win, map-by-map comparison with the model's veto, history vs model scorelines, head-to-head by map and both teams' last 3 months.
- **2026-10-17**: New `#matches` hub (`viewMatches` in `viewer/template.html`): Upcoming (live pinned, grouped by local day,
  model win % split bar, 0-3 importance stars from tier/stage/Elo ranks; filters tier, format, region, stars, "For you"),
  Results (last 30 days, model hit/miss, UPSET under 35%, map scores, filters incl. misses only) and Pick'em (picks in
  localStorage `fo.picks`, scored vs the model). Spoiler-free "Hide results" (`fo.spoil`) also hides home's latest results.
- **2026-10-17**: `viewer/stats_build.py` adds the optional `data.stats` section to the bundle (still v2): team records,
  streaks, Bo3 scorelines, per-map rounds/sides/handicap, weekly Elo history + peak rank, lineup eras, player team
  histories, global map meta, Elo rank movement, counted from matches.json, the event pages,
  lineups.json and the Elo trace (~250 KB). Schema: `docs/bundle-schema.md`.
- **2026-10-17**: Actions reliability: optional refresh steps (live pages, bulk collect, rosters, assets,
  lineups, Valve results, lower tier) are fail-soft and recorded in `refresh_status.json` `errors`;
  lpfetch backoff gets jitter; the freshness check treats a Liquipedia refusal as unverified, waits for
  the refresh it starts before turning red, and keeps one tracking issue; refresh runs write
  `checks/run_summary.py` to the run page.
- **2026-10-17**: Refresh workflows (daily, live, notes) check out the branch tip, not the triggering
  commit, and rebase with `-X theirs` (a run's own fresh fetch wins a data-file conflict): a run queued
  behind another refresh no longer fails to push.
- **2026-10-17**: Deploy safety: `checks/page_smoke.py` runs after every page build (Vercel build,
  refresh, CI, pre-push) and fails the build on a page that would not run, so the live site stays on
  the last good deployment; new `ci.yml` (tests + build + smoke on every code push); `.githooks/pre-push`
  (enable with `git config core.hooksPath .githooks`).
- **2026-10-17**: `daily-refresh.yml`: code tests no longer block publishing (the data gates and the
  site build do); a red test opens a "Code tests failed" issue. `tests/test_architecture.py` no
  longer checks file names in the change log (history may name deleted files).
- **2026-10-16**: Missing-result fix (Legacy-FURIA of 2026-10-15 reached the site 4.5 h late, with the next
  match already naming Legacy): the live refresh now keeps asking for an unfinished match up to 12 h after its
  scheduled start (24 h once a map is on the page), not 4 h. `checks/validate_freshness.py` gains an overdue
  check (a match unfinished 12+ h after its start fails the run), and starts the live refresh with the new
  `force` input of `live-refresh.yml` so the window cannot hide it.
- **2026-10-16**: Per-tournament generated art: `viewer/event_art.py` draws a seeded SVG per event in its logo's
  colours, inlined as `IMG.evgen`; art order is now `IMG.evart[slug]`, `IMG.evgen[slug]`, then a map from the pool.
  The shared photo (`viewer/media/tournament_bg.jpg`, `IMG.tourbg`) is gone.

- **2026-10-16**: Tournaments list (`#events`) redone after the owner's mockup: a "Tournaments" hero over the
  selected event's art, pill status filters + search + region + tier switches, bordered cards (art thumbnail
  tinted with the event logo's colour, condensed italic title, icon meta row, team logos, status pill) on the
  left and a preview on the right (banner, meta, section tabs, facts, stat tiles, top 5 teams, map pool).
  `build_viewer.py` now inlines `IMG.evcolor` (event logo colours via `team_colors`) and `IMG.tourbg`
  (`viewer/media/tournament_bg.<ext>`, the shared tournament art placeholder).
- **2026-10-16**: Tournaments pages rebuilt from the home page's own components (`viewer/template.html`):
  `#events` is the `.ho` grid with a filter panel (`.seg` status, search, region, tier), the event list
  (a row selects the event into the right column, its arrow opens it) and the selected event's card,
  facts, top teams by Elo, sections and map pool; a tournament page is the match page's layout
  (coming up, event card, `hoCourt` on the live / latest / next match, the current group table,
  section tabs, a fixed right rail of next matches and latest results). New sub-routes
  `#e-<slug>.matches`, `.bracket`, `.standings`, `.maps` (the old match list moves to `.matches`).
  Art order: `IMG.evart[slug]`, then `IMG.tourbg`, then a map from the pool.
- **2026-10-15**: Post-match recaps at the top of a finished match's Notes tab: AI-written
  by `collectors/notes_summarize.py` in the house style (cause-first lede, map by map,
  the model check, what's next), rule-based from the same match data otherwise. The
  "why" text is now plain words with no figures and covers every factor.
- **2026-10-15**: Smoother scrolling: the content panels no longer use a backdrop blur
  (re-blurred every scroll frame; 21-29 ms frames -> 16.7 ms); scroll listeners passive.
  The Notes tab and team facts restyled to the site's panels; the notes list is not shown.
- **2026-10-15**: "Why the model picks X" at the top of the Notes tab: AI-written for
  scheduled matches (`collectors/notes_summarize.py`, step in `notes-facts.yml`,
  `data/notes_summaries.json`, $5/month cap), rule-based from the same factor numbers
  otherwise. Teams Liquipedia lists under `{{FormerParticipants}}` (withdrew / replaced)
  are no longer event participants (`viewer/events.py`; Virtus.pro at Thunderpick 2026).
- **2026-10-15**: Matchup notes move into a **Notes** tab (next to Veto simulation on
  the home and match pages, and in the event matchup tool) and gain an always-filled
  fact sheet (`notes.team_sheet` / `h2h_sheet`, tool 1.1.0); team pages show the
  sheet too. The panel under the match court is gone.
- **2026-10-15**: Notes are generated on request: new `api/` folder with the Vercel
  function `api/notes_api.py` (CDN-cached per URL, pinned to the snapshot's
  `inputs_version`); the page ships no notes and fills its panels from it;
  notes panels also on the home matchup and the event matchup tool. Decision
  record and asof semantics: `docs/notes-contracts.md` section 4.
- **2026-10-15**: Matchup notes (display only, never a model input): rule
  engine + tool `model/notes.py` (contracts `docs/notes-contracts.md`, manifest
  `docs/notes-tool-manifest.json`), fact schema `model/notes_facts.py`, tenure
  ported to `model/tenure.py`, bundle section `notes` (`viewer/notes_data.py`,
  page `NOTES`), web-fact fetcher `collectors/notes_fetch.py` + `notes-facts.yml`
  (`data/notes_facts.json`, manifests), `evaluation/notes_eval.py`, leakage test 8.
  Match pages get a "Matchup context" panel, team pages a "Team context" strip.
- **2026-10-14**: Repository reorganised into role folders: root-level model
  code → `model/` and `evaluation/`; code that lived in `data/` → `collectors/`;
  `scripts/` split into `pipeline/` and `checks/`; background originals →
  `assets/backgrounds/`. One `paths.py` replaces the per-file `sys.path` edits.
  Added this document and `tests/test_architecture.py`. Site output unchanged.
- **2026-10-14**: Refresh fetches live pages first; a single Liquipedia refusal
  heals on the next run instead of failing (`--max-stale-minutes 30` on live).
- **2026-10-14**: UX overhaul: dashboard home, match pages, Stats page,
  site background, inactive teams (`data/inactive_teams.json`).
