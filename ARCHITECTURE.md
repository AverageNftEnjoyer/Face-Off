# Architecture

Faceoff is a fan-analytics site for CS2: win probabilities, map veto
simulation and calibrated confidence for every tracked S/A-tier series. It is
stdlib-only Python plus one static HTML page, rebuilt by GitHub Actions and
served by Vercel.

One rule governs the design: **`data/matches.json` is the only thing ingested
as results; every number on the site is a pure function of the published data,
recomputed at build time.**

**Where the data lives.** Neon (Postgres) is the record for every data file: the table
`data_files` holds each file under `data/` (compressed, with its sha256), and `data/` on a
machine or a runner is only a working copy that `db/datasync.py` pulls before a run and
pushes back after it. Git holds no data except the images (`data/raw/media/`) and
`data/SOURCES.md`. Design and the cut-over: `docs/data-in-neon.md`.

**The wall.** Two data planes: the *rated plane* (`data/matches.json`) is the
only input to Elo, the prediction blend and every published probability; the
*context plane* (`context/`, the Postgres context store: B-tier and below)
may only decide whether a pick is published and what context is shown. It
never moves a rating, a probability or a pick's direction. `model/` and
`evaluation/` import nothing from `context/`; `checks/context_wall.py` and
`tests/test_context_plane.py` enforce it (docs/architecture/).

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
├── db/                 Postgres (Neon): schema, migrations, connection, the only SQL, the data store + sync
├── context/            context plane (B-tier and below): store, ingestion, API, data quality; never a model input
├── ledger/             prediction ledger: append-only record of every published call, scoring, metrics, state audit
├── tests/              unittest suite (python -m unittest discover -s tests)
├── data/               working copy of the data in Neon (gitignored) + the images (data/raw/media/, in git); no code
├── .github/workflows/  daily refresh, live refresh, freshness validation
├── scripts/vercel-build.sh  the Vercel site build; vercel.json's buildCommand runs this file
└── vercel.json         site build: pull from Neon -> bundle -> page -> status feed, served from public/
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
          ├─ pipeline/lower_refresh.py ─► data/matches_lower.json   (daily only)
          ├─ checks/lower_coverage.py (evening sweep) ─► data/lower_coverage.json (+ pages it finds)
          └─ context/context_ingest.py ─► Postgres context_records / context_meta + data/context_dq.json
                (context plane, no network; read only through context/context_api.py;
                 no consumer yet: shadow mode, context_contract.CONSUMERS)
          │
          ▼
 checks/data_gates.py   schema, duplicates, counts, names, Elo bounds, cross-source
          │             FAIL ─► publish blocked + GitHub issue with the report
          ▼ pass
 pipeline/ledger_refresh.py ─► Postgres prediction_ledger   (daily refresh, after the bundle,
          │      DATABASE_URL required: the build's calls for unplayed rated matches +
          │      viewer/ledger-inputs.json, scored from matches.json; data/ledger_metrics.json,
          │      data/ledger_audit.json (summary) + table ledger_audit_steps,
          │      data/ledger_checkpoint.json (the table's head, published);
          │      checks/ledger_verify.py; never blocks the data)
          │      ledger/ledger_cc.py shadow: the active challenger's shadow entries for
          │      the calls just recorded, same state snapshot (ADR-L6; never published)
          │      ledger/ledger_refit.py: the calibration map refitted on the scored
          │      ledger ─► data/calibration.json (only when a version is minted; read
          │      by the next build's publish path, model/calibration.py; never blocks)
          │      ledger/ledger_cc.py control: the paired comparison and the pre-registered
          │      promote / reject / auto-demote ─► data/cc_champion.json (read by the next
          │      build, model/champion.py), data/cc_registry.json, data/cc_decisions.json;
          │      the reports again + checks/ledger_verify.py; never blocks
          │      ledger/ledger_import.py (Ledger bootstrap workflow, once): the file ledger
          │      committed at 2fc585a (the 2026 backfill) copied in line for line
          ▼
 db/pgsync.py ─► Postgres (Neon) series / maps tables (queryable): series, maps, live picks
          │      from the bundle, results; never fails the run; "postgres" key in
          │      data/refresh_status.json (skipped without the DATABASE_URL secret)
          ▼
 db/datasync.py push ─► Neon data_files (every changed data file, compare and set)
          │      (before the run: db/datasync.py pull ◄─ Neon; the working copy is kept
          │       between runs in the Actions cache, so a quiet live run never wakes Neon)
          ▼  Vercel deploy hook (secret VERCEL_DEPLOY_HOOK) ─► Vercel build (vercel.json):
          │      db/datasync.py pull --build (no page cache: FACEOFF_DATA_STORE=neon reads
          │      cached pages one by one through data/raw/pages_index.json)
 viewer/build_bundle.py ─► viewer/data-bundle.json  (Elo, form, pools, H2H,
          │                                          predictions, veto, track record,
          │                                          notes: viewer/notes_data.py + model/notes.py
          │                                          over data/notes_facts.json, display only;
          │                                          stats: viewer/stats_build.py over matches,
          │                                          events, lineups.json, Elo trace)
          ▼
 viewer/build_viewer.py ─► public/index.html + public/img/   (renders only from the bundle)
          │                 + public/notes/inputs-<v>.json   (static copy of the notes snapshot)
          │                 + public/pairs/<v>/[e/<event>/]<team>.json   (the matchup grids, fetched on demand)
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
| `model/calibration.py` | The calibration layer (Stage 2, ADR-L5): the versioned, monotone map from the engine's raw probability to the published one (`apply`: identity, Platt or isotonic; outputs clamped to [0.001, 0.999], the identity untouched), `load` / `get` of `data/calibration.json` (version 0 = the identity, built in), `in_force()` for the publish path (identity with a loud line when the file is missing or broken), and `CONFIG["calibration_enabled"]`, the one-config rollback. Not part of `model_version`: the engine and its inputs are untouched. |
| `model/champion.py` | The champion's predictor config (Stage 3, ADR-L6): a variant is a named delta over `predictor.CONFIG`'s existing knobs (`delta_problems`: same keys and types, no `map_pool`, no feature-builder constants), its identity the sha256 of the full effective config; `load_registry` (`data/cc_registry.json`) / `load_pointer` (`data/cc_champion.json`, version 0 = the production default, built in), `resolve`, `in_force()` (the production default with a loud line when an artifact is broken), `apply_in_force()` for the publish path, `using(config)` for a shadow call. `predictor.py` itself is untouched. |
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
| `evaluation/newcomer_check.py` | Pre-registered walk-forward check of how new teams are priced: lever A the starting Elo (`backtest.NEWCOMER_OFFSET`), lever B the engine's newcomer factor (`predictor` CONFIG `w_newcomer`, factor 7b, off), scored on newcomer and graded BO3 rows with acceptance N1-N3; reports, never edits the model. Writes `data/newcomer_report.json` (gitignored). |
| `evaluation/elo_decay_ablation.py` | Walk-forward ablation of the Elo decay candidates (shipped blend weights frozen) with the gap / VRS-collapse stress slices and the ship gate; also the evidence behind the divergence thresholds. Writes `data/elo_decay_report.json`. |
| `evaluation/form_ablation.py` | Walk-forward ablation of form: status quo vs opponent-adjusted form as a blend term vs form as a band-only uncertainty signal, with gap / schedule stress slices; also the evidence behind the form guardrails. Writes `data/form_ablation_report.json`. |
| `evaluation/fit_weights.py` | Fits factor multipliers on the train split. |
| `evaluation/leakage_check.py` | Proves every feature is strictly pre-match (scramble / truncate tests with canaries); test 8 covers the matchup notes. |
| `evaluation/notes_eval.py` | Fire rate of each matchup-notes rule over the last 12 months and its threshold sweep (informational, not a signal test); writes `data/notes_eval_report.json`. |

### `collectors/`: sources to `data/`

| File | Role |
|---|---|
| `collectors/lpfetch.py` | Polite, cached Liquipedia API fetcher (`data/raw/pages/`), throttling and stale-page ledger; `EXCLUDED_EVENTS` / `excluded()` (tournaments the site never tracks: the Esports Nations Cup, national-team rosters), which every title-list reader and discovery step honours; the cache's title index (`write_index` -> `data/raw/pages_index.json`, with the files the whole-cache scans read), which a site build uses to read pages on demand from Neon (`FACEOFF_DATA_STORE=neon`). |
| `collectors/collect_liquipedia.py` | Parses cached tournament wikitext into `data/matches.json`, `team_aliases.json`, `matches_lower.json`. `cached_team_icons()`: the icon each `{{Team|code}}` template shows, from the cached expansions. |
| `collectors/rosters.py` | Stand-in / missing-IGL roster events from team pages (supervised: builds a candidate). |
| `collectors/event_lineups.py` | Per-team, per-event lineups from cached tournament pages (no network). |
| `collectors/lineups.py` | Per-match five-man lineups from the per-roster pages in Valve's public repository. |
| `collectors/valve_results.py` | Second, independent results source (Valve rows) used only as a cross-check. |
| `collectors/vrs.py` | Valve Regional Standings global tables as dated snapshots (`data/vrs_snapshots.json`): incremental in the daily refresh (published = first seen), `--from-clone` rebuild from a git clone (published = first commit). Reference signal only, never the site's ranking. |
| `collectors/valve_repo.py` | Read access to Valve's public GitHub repository (one tree call per process, raw pages) for `lineups.py` and `valve_results.py`. |
| `collectors/notes_fetch.py` | Web facts for the matchup notes (player form, stand-ins, roster rumours) for teams playing in the next 3 days: one OpenAI Responses API call per team (`web_search`, form + news in one strict JSON answer), at most once per 24 h; validated with `notes_facts`, appended to `data/notes_facts.json`; per-run manifest + log; call cap and a hard monthly budget (`FACEOFF_NOTES_BUDGET_USD`, summed from the log); `--dry-run` on recorded fixtures (`tests/fixtures/notes_fetch/`). Display context only. |
| `collectors/notes_summarize.py` | AI-written match writing: post-match recaps for matches finished in the last 3 days (3-4 sentences: why it was won, the map that decided it, the model check) and a short, human pre-match read for scheduled matches (a 4-10 word take, 2-3 sentences, two "what decides it" keys, how the underdog wins it; report-speak rejected), from the model's own numbers for the match's own format (BO1 / BO3 / BO5: win chance, range, scorelines, veto maps; `bo` stored on the read), a per-team brief (rank, Elo trend, last series with opponent ranks, run at this event, rest, 90-day map pool, roster), the event (tier, prize, stage, format) and the notes (no web search); its own model (`FACEOFF_SUMMARY_MODEL`, default gpt-5-mini, medium reasoning); grounding check rejects any number not in the input; rewrites on changed input or `PROMPT_VERSION`; own monthly budget (`FACEOFF_SUMMARY_BUDGET_USD`, default $10). Writes `data/notes_summaries.json`. |

### `pipeline/`: scheduled jobs

| File | Role |
|---|---|
| `pipeline/daily_refresh.py` | The refresh the workflows run: discovery, page refresh (`--live` for running events), rebuild, rosters, assets, lineups, second source, lower tier, event lineups, context plane (`refresh_context`); `--check-status` turns long outages red. |
| `pipeline/lower_refresh.py` | Lower-tier results (B-tier main events, closed qualifiers of S/A events; rating data and team pages only; failure only warns): discovery from the B-tier category, then only the last 30 hours (`WINDOW_HOURS`): pages of events on in that window are re-read, a page fetched under 3 hours ago is not fetched again, and `rebuild()` drops a series listed on two pages (`dedup`: same day, pair, winner and maps), so no series is stored twice. Once a day the sweep (`FACEOFF_LOWER_SWEEP=1` / `--sweep`, the evening run): the category's additions of the last 30 hours, every running event's stages re-listed, budget 60 requests. |
| `pipeline/backfill_lower.py` | Slow, resumable one-off backfill of 2025 lower-tier results. |
| `pipeline/roster_watch.py` | Diffs the roster candidate against the live roster file for the review issue. |
| `pipeline/promote_rosters.py` | Rebuilds and promotes the reviewed roster candidate (`--yes`). |
| `pipeline/roster_edit.py` | Adds, changes or removes one hand-confirmed stand-in entry (team, tournament page, stand-in, replaced player, missing IGL) in `data/roster_events.json` when the page does not list it; run by the "Roster edit" workflow. |
| `pipeline/ledger_refresh.py` | The prediction ledger's refresh step (daily refresh, after the bundle, `DATABASE_URL` required): refuse unless the table holds the committed checkpoint, record the build's calls, score finished matches, `write_reports` (`data/ledger_metrics.json`, the `data/ledger_audit.json` summary, the `ledger_audit_steps` rows, `data/ledger_checkpoint.json`); exit 1 when a call cannot be recorded, a result disagrees with its event page, or the database is unavailable. |

### `checks/`: quality and freshness

| File | Role |
|---|---|
| `checks/data_gates.py` | Gates a rebuilt `matches.json` against the published one; blocks the publish on failure. |
| `checks/cross_source_check.py` | Agreement report between `matches.json` and `valve_results.json`. |
| `checks/vrs_divergence.py` | The Elo-vs-VRS guardrail: flags rank divergence, stale ratings and published matchups whose favourite sits far below the underdog on VRS; GitHub warnings + run summary in the daily refresh (never blocks). |
| `checks/validate_freshness.py` | Independent schedule: Liquipedia vs repo vs deployed site; restarts the live refresh when behind. Check E: the evaluation reports cover the newest series (starts the daily refresh). Splits problems into hard (overdue results, long-stale pages, stale reports, site) and healable (a live page behind); a Liquipedia refusal means unverified, not a failure. |
| `checks/lower_coverage.py` | The B-tier completeness audit (the evening sweep, a soft step): every played match on our in-scope lower-tier pages in the last 30 hours must be in `matches_lower.json`; every Valve series (the second source) between known teams that neither results file has is classified: forfeit, or searched on Liquipedia once (B-tier page: added to the tracked list and the lower file rebuilt; S/A page or not found: the issue; other tier: out of scope). `data/lower_coverage.json`; the workflow opens one "B-tier coverage gaps" issue. |
| `checks/results_complete.py` | Every finished match on a running or recent (14 days) S/A tournament page must be in `data/matches.json` with its maps: the two parsers of a tournament page (`events.py` for the site, `collect_liquipedia.py` for the rated data) are compared for every event, so a played match can never silently drop out of Elo, map records, the veto and recent results. `data/results_coverage.json`; the daily refresh fails and opens one "Played matches missing from the data" issue, the live refresh warns. |
| `checks/context_freshness.py` | Context freshness check: fails (issue in the daily run) when the newest context record or the store's refresh is more than 2 days old, the DQ report is degraded, or the isolation check failed. |
| `checks/roster_freshness.py` | Roster freshness check: teams with a match in the next 14 days must have their Liquipedia team page verified within 2 days, squad data and site roster matching it, and no card note read from lineups older than the last squad move. Fails the daily run (issue); the site build prints it and shows failing teams. |
| `checks/context_wall.py` | The rated/context wall (V1, V2): `static_violations()` (no `model/`/`evaluation/` module imports `context/`; only sanctioned consumers import `context_api`, only the wall check imports `context_store` from outside `context/`; the lower-tier weight and mode are ADR-001 amendment 2's, 0.25 / `"stale"`), run by every ingestion into the DQ report; no module imports `viewer/sim_build.py` and only `backtest.py` / `sim_build.py` name the all-tier history (the simulator stays off the rated plane); `--bundle` builds the site data on the real and a mutated context store (winners flipped, synthetic series, lineups and environments changed) and fails if any model number differs. |
| `checks/roster_overrides_check.py` | Validates `data/roster_overrides.json` names against known players and teams. |
| `checks/page_smoke.py` | Refuses to ship a broken page: placeholders filled, data inlined, the page script parses (`node --check`), and every event participant counts as a team (the page's own `isTeamSlot` run on the built data). Runs after every page build (Vercel, `daily-refresh.yml`, `ci.yml`, the pre-push hook); a failure fails the build so the last good deployment keeps serving. |
| `checks/ledger_verify.py` | The prediction ledger's integrity pass: hash chain and canonical lines (and, in Postgres, the stored seq / prev_hash / entry_hash), status rules, state / input hashes, every probability under the current model recomputed from its stored engine input and mapped by its stamped calibration version (immutability; entries before schema 3 under the identity), origin rules and caveats, each published entry against its cited commit's page (when that commit is in the clone), scores recomputed; Postgres: the chain / rewrite / truncate triggers enabled and the writer role INSERT + SELECT only, `data/ledger_checkpoint.json` equal to the head and HEAD's committed checkpoint still a row of the table (a file: the committed file a byte prefix of the working one); names the entry, exit 1. |
| `checks/run_summary.py` | Last step of the refresh workflows: writes each failed step with its last output lines, plus stale pages and skipped steps from `refresh_status.json`, to the run's summary page. |

### `viewer/`: the site

| File | Role |
|---|---|
| `viewer/build_bundle.py` | Emits `viewer/data-bundle.json`, the single versioned derived-data bundle, and beside it `viewer/ledger-inputs.json` (the engine input behind each unplayed match's call, `build_viewer.PUBLISHED_INPUTS`) for the prediction ledger. `--notes-only`: recompute only the `notes` section (and `viewer/notes-inputs.json`) of an existing bundle from the current facts, equal to a full rebuild's notes (the notes workflow, after fetching). |
| `viewer/notes_data.py` | The bundle's `notes` section = the notes snapshot: engine inputs from `data/`, cleaned web facts, freshness, next fixtures, `inputs_version`; `write_inputs` writes `viewer/notes-inputs.json`; `page_payload` is the page's small `NOTES` (no notes: the page asks `api/notes_api.py`). |
| `viewer/build_viewer.py` | Computes everything from the data (`build_data`; the calibration version in force is read once at its start and `compact` publishes each series win chance, its band and its scorelines under that map, ADR-L5) and renders the static page from `template.html` + the bundle; inlines the images, event logo colours (`IMG.evcolor`) and the generated tournament art (`IMG.evgen`, written to `img/` as hashed SVGs). The matchup grids (`DATA.pairs`, `DATA.epairs`) are not inlined: `pair_shards` writes them to `pairs/<v>/<team slug>.json` and `pairs/<v>/e/<event slug>/<team slug>.json` (one team 1 per file, `<v>` a hash of the grids, older versions removed), keeps inline only the calls the Matches list needs at first paint (a match with no stored call) and lists the files in `DATA.pshard`; the page reads them through one accessor (`pairCode`). |
| `viewer/map_record.py` | Map records with provenance for the page (`data.maplog`): counted maps (S/A events, the model's map records) and reference maps (Liquipedia lower tier, never counted), dated, by event; `record()` gives a day's counted / all-events record and coverage. Display only; nothing in `model/` imports it. |
| `viewer/sim_build.py` | `python viewer/sim_build.py OUT_DIR [--check]`: the matchup simulator's odds (ADR-001 amendment 1). The engine on an all-tier history (`History.all_tier`, B-tier series at 0.25 in Elo, fully in form, maps and veto evidence) for every site matchup team plus B-tier regulars (20+ series in 180 days); writes `OUT_DIR/sim/index.json` and `OUT_DIR/sim/teams/<slug>.json` (one team's pairs as team 1), never the bundle. Full run in the Vercel build (`scripts/vercel-build.sh`, about 25 s on 4 cores); `--check` (3 teams) in CI, the daily refresh and pre-push. The page shows these odds with no pick; nothing reads them back (`checks/context_wall.py`). |
| `viewer/stats_build.py` | The bundle's `data.stats` (`build()`): records, streaks, scorelines, per-map n/w + rounds/sides/handicap, weekly Elo history and peak rank, lineup eras, player team histories (key = lowercase handle), global map meta, Elo rank movement. Pure counting over matches.json, the parsed events, lineups.json and the Elo trace; no model math. Contract: `docs/bundle-schema.md`. |
| `viewer/events.py` | Tournament discovery and parsing from cached pages (infobox, format, brackets, schedule); the site's one ranking rule (`rank_active` / `ranked_teams`: a Faceoff Elo and a series of any tier in the last 90 days), shared by `build_viewer`, `stats_build`, `fetch_assets` and `context/team_index.py`. |
| `viewer/event_art.py` | Generated per-tournament key art: a small seeded SVG per event (beams, glow, pattern) in its logo's colours. |
| `viewer/fetch_assets.py` | Logos, map art, flags and team-page roster data from Liquipedia into `viewer/assets.json`; `icons`: the team-template icon of every other team the page can name (`site_teams`: S/A teams, event teams, lower-tier opponents on team pages), so every team shows a logo. |
| `viewer/team_colors.py` | Team colours from logo pixels (stdlib PNG decoder). |
| `viewer/veto_cache.py` | Content-addressed cache of veto distributions (`data/veto_dist_cache.json`), fingerprinted on model code. |
| `viewer/write_status.py` | Writes `public/status.json`, the small feed the page polls for new results. |

Non-code viewer files: `viewer/template.html` (the whole front end: HTML, CSS,
JS) and `viewer/assets.json` (asset index, committed). Every image lives under
`data/raw/media/`: `teams/`, `maps/`, `flags/`, `events/` (Liquipedia),
`backgrounds/` (the page background `site-background.webp`, plus unused
alternatives), and optional tournament art supplied by hand:
`data/raw/media/art/events/<event slug>.<jpg|png|webp>` (one event); without it an
event gets key art generated from its logo (`viewer/event_art.py`), and an event
with no logo falls back to map art from its pool.
Pinned logos: `data/raw/media/overrides/events/<event slug>.<ext>` replaces that event's
downloaded logo in every build (`build_viewer.pinned_logos`); the daily image refresh
re-downloads `events/` and would otherwise undo a hand fix (IEM Kraków 2026 is pinned to
the white-text IEM logo).

### `api/`: serverless functions (Vercel)

| File | Role |
|---|---|
| `api/notes_api.py` | `GET /api/notes_api`: matchup / team notes on request from the snapshot `viewer/notes-inputs.json` via `model/notes.py`; structured errors, version pinning (409), CDN cache headers, in-instance LRU; `--serve` runs it locally. Decision record: `docs/notes-contracts.md` section 4. |

### `db/`: Postgres (Neon)

The only code that needs a package outside the stdlib (`psycopg`,
`requirements.txt`), imported lazily in `db/pgconn.py` only, so every module
imports without it. The data store (`data_files`, migration 0004) makes the
database the record for every data file: the refreshes and the site build need
it (`docs/data-in-neon.md`); tests and the model read the working copy. Contracts:
`docs/postgres-migration.md`; tables and columns: `db/DATA_DICTIONARY.md`.
The model reads Postgres only when `FACEOFF_DATA_SOURCE=postgres`
(`backtest.load_matches` / `read_lower`, real files only): it compares
`queries.load_records` with the JSON in the checkout and uses it only when
equal, else a `WARNING` and the JSON. Unset (the default) is the JSON path.

| File | Role |
|---|---|
| `db/pgconn.py` | `connect()` (URL from `DATABASE_URL` or `.env`, one retry for a Neon cold start, `FACEOFF_PG_SCHEMA` -> search_path, non-public schemas on the direct host because the pooler drops `SET search_path`), `DBError` / `DBUnavailable`, `redact()`, `drop_schema()` for test schemas. |
| `db/migrate.py` | Applies `db/schema.sql` (version 0001) then `db/migrations/NNNN_*.sql`, each in its own transaction, recorded with a checksum in `schema_migrations`; re-run = no-op, a changed applied file is an error. `--status`. |
| `db/queries.py` | The only SQL used by the model, refresh and build: `load_records`, `series_since`, `maps_for_series`, `upsert_series` (COPY into temp tables, snapshot reconcile, `IS DISTINCT FROM`), `table_counts`, `record_prediction(s)`, the ledger's rows (`ledger_rows`, `ledger_head`, `ledger_hash_at`, `ledger_begin_append` as the writer role under the append lock, `ledger_insert`, `ledger_guards`, `ledger_write_audit_steps`), `prediction_history`, `player_form`, `team_form_delta`, `upsert_player_map_stats`; for the backfill `records_between`, `window_counts`, `delete_predictions`. |
| `db/pgrows.py` | Pure, lossless JSON record <-> `series` / `maps` row mapping (`SERIES_COLS`, `MAP_COLS`, `to_rows`, `from_rows`); byte-identical round trip of both match files. |
| `db/scoreboard.py` | `PlayerMapStat` shape, `parse_scoreboard()` stub (no per-player K-D source yet: returns []), `validate()` for `player_map_stats` rows. |
| `db/backfill.py` | CLI loader + verification report: `--since/--until/--month/--all` (default: 90 days to the newest series), `--table`, `--dry-run`, `--report PATH`; migrate first, one transaction per (table, source, month chunk), failed chunks rolled back and reported, re-run resumes (idempotent upserts). Loads series/maps from both match files, player_map_stats via `scoreboard.parse_scoreboard` over cached event pages (0 rows today), predictions = `walkforward.oof_picks()` as `walkforward-<SHIPPED_FIT_END>`; compares every id of the window JSON vs Postgres field by field. |
| `db/datastore.py` | Which data files live in Neon (`managed`: everything under `data/` but the images, the Valve page cache, `SOURCES.md` and local-only outputs; `archive/` for kept research reports), gzip + sha256, the working copy's sync state (`data/.datasync.json`: sha and publish time per file, `synced_at` for the freshness check), `fetch` / `fetch_all` (on-demand reads with `FACEOFF_DATA_STORE=neon`), `remote` (the published version: the baseline of `data_gates --old-store` and `ledger_verify --base store`). |
| `db/datasync.py` | CLI: `pull [--build] [--reset]` (download what differs), `push [--only PREFIX] [--dry-run]` (upload what this copy changed, compare and set; a file another run changed is skipped and named, exit 3; rewrites the page index first), `status`, `local` (changed since the last sync, no database: the live refresh's quiet-run test), `import [--from-git REV]` (the cut-over), `archive FILE...`. |
| `db/pgsync.py` | Dual-write after a refresh, always exits 0: migrate, `upsert_series` for both match files, the live picks of `viewer/data-bundle.json` (event matches with a `pred`; `series_id` from the cached event pages via `series_index()`, the id `collect_liquipedia` gives the series; unmatched picks skipped and counted) as `live-<SHIPPED_FIT_END>-<config hash>`, then results for picks whose series exists. Writes `refresh_status.json["postgres"]` only when it changes; a live run with unchanged data files does not connect. `--status-file`, `--bundle`. |

Non-code db files: `db/schema.sql` (migration 0001: tables, indexes, views),
`db/migrations/` (`0002_prediction_ledger.sql`: the ledger's tables, triggers and writer role, ADR-L4; `0003_context_store.sql`: the context store's `context_records` and `context_meta`; `0004_data_files.sql`: `data_files`, every data file), `db/DATA_DICTIONARY.md`.

### `context/`: context plane

B-tier and lower series as context: coverage, roster continuity, map-pool depth
and new-team history for the gate, the page and the notes. Never a model input
(the wall, above). Contracts frozen in `context/context_contract.py`; design and
ADRs in `docs/architecture/`.

| File | Role |
|---|---|
| `context/context_contract.py` | Frozen contracts: store schema (`STORE_SCHEMA`), API version (`API_VERSION`), canonical record fields, environment and lineup-source enums, insufficient-data flags, Phase 3 rollout flags (`CONSUMERS`: presentation and ledger on; `enabled()`, `FACEOFF_CONTEXT_<NAME>=1`), sanctioned consumers and store readers; `check_record()`. |
| `context/context_store.py` | C2: the context store in Postgres (`context_records` by `match_id`, the header in `context_meta`; migration 0003): records with lineage (source page, retrieved_at, env page, rev), idempotent `upsert()` (unchanged = no-op, changed = rev + 1, gone = `absent_since`, never shrinks); `load()` / `save()` (only changed records are written; a JSON file path for tests and the isolation checks); the one-time carry-over of the last `data/context_store.json`. |
| `context/context_ingest.py` | C1: `matches_lower.json` -> canonical records for event pages with a tracked-pool team (rated in 365 days or scheduled), environment from the infobox `type` chain (never inferred), lineups with their source (event page / squad as of the date / missing); writes the store and the DQ report; a failure keeps the prior store. Writes the Postgres store; the first run against an empty database carries the old JSON over and deletes it; `fresh_store()` builds a store from the committed sources alone (the isolation checks). |
| `context/context_api.py` | C3, Context API v1: `coverage`, `roster_together`, `map_depth`, `team_context_profile`, all point-in-time (`as_of`), indexed once at load; `unknown` is a result (None, never 0); degraded (no store / DQ degraded) answers rated-only and flags `context_unavailable`. |
| `context/team_index.py` | Every team in either plane with its rating state from the rated plane only (`unrated`: no S/A series, Elo null shown "N/A"; `provisional`: 1-4; `rated`: 5+), the site's Elo and rank (`self_check` against the bundle: Elo, rank, series count and newest result), context series, last played, logo flag (`build(api, rated, as_of)`). Recomputed every build, so a team is rated from its first S/A series. |
| `context/context_export.py` | `python context/context_export.py OUT_DIR [--asof]`: writes `OUT_DIR/ctx/index.json` (team_index) and `OUT_DIR/ctx/teams/<slug>.json` per team (every series of both planes newest first with tier / plane / environment / maps, 365-day map table rated vs all vs LAN/online, coverage, roster, profile). D = the site's day (newest S/A date + 1). Runs after every page build and fails it (exit 1) when a team's Elo, rank, series count or newest result disagrees with the bundle; display data only. Contract: `docs/architecture/context-site-contract.md`. |
| `context/context_quality.py` | C4: `data/context_dq.json` per refresh: records added/revised/lineage-refreshed, pool size, environment resolution, lineup-source shares, lineage gaps, isolation check status, health. |

### `ledger/`: prediction ledger

Every call the site publishes for an unplayed rated match, recorded before the
match with the state it was computed from, scored from `data/matches.json`
once played; plus a one-off backfill of every finished rated series from
2026-01-01 on, each entry labelled by origin (`live`, `published` from the
committed page builds in git history, `reconstructed` by the current model
over point-in-time inputs) with its point-in-time caveats. Append-only,
changes no prediction. Stored in the Postgres table `prediction_ledger`
(append-only by permission and trigger; its head committed as
`data/ledger_checkpoint.json`). Contract: `docs/architecture/prediction-ledger.md`;
ADR-L1 (append-only), ADR-L2 (state hash, audit), ADR-L3 (the backfill,
superseding ADR-L1's no-retroactivity rule), ADR-L4 (the Postgres store) and
ADR-L5 (the calibration layer, Stage 2) in `docs/architecture/`.

| File | Role |
|---|---|
| `ledger/ledger_contract.py` | Frozen contract: entry schema (`SCHEMA_VERSION` 3: `raw_probability`, `published_probability`, `calibration_version`; `raw_prob_a` / `calibration_version` read older entries as the identity), origins (`live` / `published` / `reconstructed`), `BACKFILL_FLOOR`, `PIT_CAVEATS` and `pit_caveats()`, statuses and transitions, the reserved `gate_state`, `canon` / `state_hash` / `input_hash`, `match_key` (event, teams, stage, ordinal: the page id is positional) and `bundle_match_keys`, `model_version` (content hash of the model files + `predictor.CONFIG` hash + git HEAD), `SHADOW_SCHEMA` 4 and `is_shadow` (a challenger's shadow entry, ADR-L6; champion entries stay schema 3), log loss / Brier, metric windows and calibration buckets. |
| `ledger/ledger_store.py` | S1-C1: one canonical hash-chained line per entry / status / score, in the Postgres table `prediction_ledger` (target `LC.LEDGER`, the default; `LedgerUnavailable` without a database, never a file) or a JSONL file (fixtures); `read` (chain check, stored hashes checked), `append` (one transaction as the writer role; `supersedes` from the batch), `head`, `hash_at`, `guards`, `write_audit_steps`, the checkpoint (`write_checkpoint`, `read_checkpoint`), `materialize`, `in_force` (champion entries only: a shadow is never in force), `write_json` (reports, rewritten only on change). |
| `ledger/ledger_import.py` | S1-B2: the one-off move to Postgres (ADR-L4): the JSONL ledger as committed at a revision, chain checked, copied into the table line for line (an exact prefix already there is resumed, anything else refused); fails unless the table's head hash equals the file's; then the reports and the checkpoint. |
| `ledger/ledger_record.py` | S1-C2: the recorder. A live publish only (same build, under 2 h old, not before its data, not older than the newest live entry); unplayed, unstarted rated matches; origin `live`; snapshot = engine input + VRS standing + active five + context features via the Context API (sanctioned consumer `ledger`); recompute check: raw from the engine input, mapped by the build's calibration version (`ledger-inputs.json`), against the published value; raw, published and the version stamped; idempotent on (match, state_hash, model, calibration version); a change supersedes. |
| `ledger/ledger_score.py` | S1-C3: the scorer. Open entries whose match finished are joined to their `matches.json` record (`pgsync.resolve_id`), winner checked against the event page, scored (outcome, log loss, Brier); unplayed or unlisted 7 days past their day: void. |
| `ledger/ledger_backfill.py` | S1-B: the historical backfill (ADR-L3), run by hand in a full clone: every finished rated series from `BACKFILL_FLOOR` as an event match joined to `matches.json`; published first (the committed `out/index.html` builds whose embedded `data_hash` matches their commit, the engine input captured by re-running that commit's build in a temporary worktree), else reconstructed (`build_viewer.predict` on the point-in-time `Timeline`); full snapshot; appended, idempotent, scored by `ledger_score`; reports rewritten. |
| `ledger/ledger_metrics.py` | S1-C4: `data/ledger_metrics.json`: 30-day / 90-day / all-time accuracy, log loss, Brier, a 10-bucket calibration table (published probability), the same on the raw probability (`raw`, the calibration layer's effect), the Elo pick-the-favourite baseline on the same set, per-origin counts, the gate scoreboard (reserved field), coverage defects by name (go-live = the first live entry) and backfill gaps; all of it champion entries only, plus the `champion_challenger` comparison section (`ledger_cc.section`). |
| `ledger/ledger_refit.py` | S2-C2: the daily calibration refit (ADR-L5, rules pre-registered): scored entries known by now, one per match (the latest published before the start; a reconstruction's state day not after the match day), the trailing 180 days capped at 1,000, identity under 300; Platt on the raw log-odds, slope only (intercept 0: symmetric in team order; isotonic from 2,000); a 5-fold walk-forward gate; a published + live sensitivity fit; mints a version in `data/calibration.json` only when the map moves by 0.002 or more; red on failure, the map in force untouched. |
| `ledger/ledger_cc.py` | Stage 3, champion / challenger (ADR-L6, rules pre-registered): `commission` (the first daily run with no registry and no shadow entry admits the null challenger itself), `admit` (a registry act; the first one also writes the production record and champion version 0; banned configs refused), `shadow` (S3-C2: the active variant's call on each champion entry this build recorded, same state snapshot, as a schema-4 shadow entry), `paired` / `evaluate` (live entries only, one per model per match recorded before the start; promote at n >= 60, >= 14 days, mean dLL <= -0.005 with the 95% CI below 0 and dBrier <= 0, else reject; the incumbent's auto-demote at n >= 50, dLL >= +0.005, CI above 0, its stand-down at 120 without one; the null variant's defect check, its rejection banning nothing), `control` (S3-C4: acts only on a decision, appends `data/cc_decisions.json`, flips `data/cc_champion.json`), `section` (S3-C3: the `champion_challenger` block of `data/ledger_metrics.json`); `CONFIG["champion_challenger_enabled"]`. |
| `ledger/ledger_audit.py` | S1-C5 (champion entries; shadows are not audited): the audit (`summary()` → `data/ledger_audit.json`, `step_rows()` → the table `ledger_audit_steps`): every pairing with more than one entry, in match order (day, start), the state delta between consecutive entries (Elo, form, roster, maps, VRS, head-to-head, context) beside both probabilities; flags (same probability with a changed state, or a changed probability with the same input) with standing (ADR-L2) or written dispositions (`data/ledger_dispositions.json`). |

### `tests/`

One `test_<area>.py` per area, `unittest` only, for the large baseline
guarantees and what can break unnoticed (leakage, probability coherence, data
gates, page smoke, refresh resilience, the wall, spend caps and secrets); not
for one past incident or numbers pinned to live data (the 2026-10-21 audit that set this bar is in git history: `docs/test-audit.md`).
`test_architecture.py` keeps
this document and the layout in step.

---

## Data files (`data/`)

Every file below lives in Neon's `data_files` table (`db/datastore.py`); `data/` is the
working copy (`python db/datasync.py pull`), gitignored, except the images under
`raw/media/` and `SOURCES.md`, which stay in git. Research reports kept for later are in the
table under `archive/` only (`docs/data-archive.md`).

| File | Written by | Notes |
|---|---|---|
| `matches.json` | `collect_liquipedia` | Source of truth for S/A results. |
| `matches_lower.json` | `collect_liquipedia` via `lower_refresh` | Lower-tier results, never shown as events; the context plane's source. Its results move the Elo of stale teams (no S/A series in 90 days) at 0.25 (`backtest.LOWER_TIER_ELO_WEIGHT`, mode `"stale"`, ADR-001 amendment 2), pinned by `checks/context_wall.py`. |
| `lower_coverage.json` | `checks/lower_coverage.py` (evening sweep) | The B-tier completeness audit: counts, the pages it added, the lines for the "B-tier coverage gaps" issue, and every searched gap's outcome (so a gap is searched once). The context store itself is in Postgres (`context_records`; `context_store.json` until 2026-10-22, in git history). |
| `results_coverage.json` | `checks/results_complete.py` (daily and live refresh) | The S/A completeness check: events and finished matches checked, matches missing from `matches.json` and matches whose maps are short. |
| `context_dq.json` | `context/context_quality.py` | The context plane's DQ report (measured each refresh) and health flag. |
| `team_aliases.json` | `collect_liquipedia` | Output only. |
| `roster_events.json` | `promote_rosters` | Human-confirmed; never auto-applied. |
| `roster_overrides.json` | by hand | Dated manual lineup moves (`checks/roster_overrides_check.py`). |
| `team_logos.json` | by hand | Hand-picked team logos (team -> file in `raw/media/teams/`, where it came from), used in both themes in place of Liquipedia's (`fetch_assets.local_logos`): wordmark-only teams (Fnatic) and teams whose Liquipedia template has only the default silhouette. |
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
| `veto_dist_cache.json` | `viewer/build_viewer.py` | Build cache, published so Vercel builds stay warm (a build reads it and never writes it back). |
| `backtest_report.json`, `walkforward_report.json` | `backtest`, `walkforward` | Read by the viewer's track record and the Stats backtest panel. Rewritten by every daily refresh (`refresh_reports`, ~2 min); `validate_freshness` check E goes red when either trails the newest series by more than 3 days. |
| `veto_fixtures.json` | by hand | Test fixtures for the veto engine. |
| `notes_eval_report.json` | `evaluation/notes_eval.py` | Notes rule fire rates + threshold sweeps (informational). |
| `notes_facts.json` | `collectors/notes_fetch.py` | Web facts for the matchup notes (fact schema v1, append-only, 400-day prune). Never read by the model. |
| `notes_manifest.json` | `collectors/notes_fetch.py` | Latest fetch run: scope, calls, tokens, estimated cost, monthly budget, rejected facts, failures, the `checked` ledger (24 h TTL). |
| `notes_manifest_log.jsonl` | `collectors/notes_fetch.py` | One compact summary line per fetch run (history; the monthly budget is summed from it). |
| `notes_summaries.json` | `collectors/notes_summarize.py` (notes workflow; daily refresh `--missing-only`) | AI pre-match reads (`summaries`: headline, summary, keys, underdog path) and post-match recaps (`recaps`), by event match id (kept 120 days). Display only. |
| `notes_summary_log.jsonl` | `collectors/notes_summarize.py` | One line per summary run: calls, tokens, cost, rejections (the budget is summed from it). |
| `ledger_checkpoint.json` | `pipeline/ledger_refresh.py`, `ledger/ledger_import.py`, `ledger/ledger_backfill.py` | The prediction ledger's published head (ADR-L4): `{row_count, head_entry_hash, computed_at}` of the Postgres table `prediction_ledger`, rewritten when the head moves; `checks/ledger_verify.py` holds the table to it. The ledger itself is not a data file any more (until 2026-10-22: `prediction_ledger.jsonl`, in git history). |
| `ledger_metrics.json` | `pipeline/ledger_refresh.py` | Live metrics over the scored ledger (windows, calibration, baseline, gate, coverage); rewritten only when it changes. |
| `ledger_audit.json` | `pipeline/ledger_refresh.py` | State-delta audit summary: pairings, comparisons, classes, every flag with its disposition; the comparisons themselves are rows of the Postgres table `ledger_audit_steps`; rewritten only when it changes. |
| `calibration.json` | `ledger/ledger_refit.py` | The calibration map (ADR-L5): `{schema, in_force, versions, rollback}`, every version ever minted (method, parameters, the window and counts, the walk-forward gate that authorized it, the published + live sensitivity fit); version 0, the identity, is built in. Read by the site build (`model/calibration.py`) and by `checks/ledger_verify.py`; rewritten only when a version is minted. |
| `cc_registry.json` | `ledger/ledger_cc.py` (`admit`, `control`) | The variant registry (ADR-L6): `{schema, variants, banned}`, one record per variant ever admitted (id, description, delta, full effective config kept forever, config hash, status, role, admission / activation / decision times, history) and the rejected or demoted config hashes. Read by the site build (`model/champion.py`) and `checks/ledger_verify.py`. |
| `cc_champion.json` | `ledger/ledger_cc.py` (`admit`, `control`) | The champion pointer (ADR-L6): `{schema, in_force, versions, rollback}`; version 0 is the production default. Rollback = set `in_force` to the previous version. Read by the site build and the recorder (`champion.apply_in_force`). |
| `cc_decisions.json` | `ledger/ledger_cc.py` (`control`) | The decision log (ADR-L6): one immutable record per promote / reject / auto-demote (old and new champion, paired n, mean dLL, CI, dBrier, each condition, eligibility, raw sensitivity, the paired matches); no-decision evaluations live in `data/ledger_metrics.json` only. |
| `ledger_dispositions.json` | by hand | Written dispositions of audit flags with no standing disposition (`{flag id: {disposition, by, date}}`); absent until the first one. |
| `SOURCES.md` | by hand | Where every record comes from, and the terms followed. |
| `data/raw/pages_index.json` | `lpfetch.write_index` (before every `datasync push`) | The page cache's title index: title -> the cache file with its newest text, missing pages, and the files the whole-cache scans read; a site build reads pages through it, one by one. |
| `raw/pages/`, `raw/media/`, `raw/*.txt` | `lpfetch`, `fetch_assets`, `daily_refresh` | Fetch cache, images (in git), tracked page titles. Images are named by what they are: `raw/media/teams/<team>.png` (`-light` / `-dark` when the two themes differ), `maps/<map>`, `flags/<country code>`, `events/<event>` (`fetch_assets.download` / `file_slug`). |

Generated and never published: `viewer/data-bundle.json`, `viewer/notes-inputs.json`, `viewer/ledger-inputs.json`, `public/`, roster and
fill-in candidates, `data/.datasync.json` (the working copy's sync state), local research reports.

---

## Automation

| Workflow | Cadence | Does |
|---|---|---|
| `daily-refresh.yml` | 06:17, 12:17, 18:17 UTC + 8 pm New York (a `gate` job lets only the one of its two crons that is 8 pm in New York run) | data working copy from the Actions cache → `db/datasync.py pull --reset` → `pipeline/daily_refresh.py` (`DATABASE_URL`: the context store; evaluation reports rebuilt by the evening run and manual runs, on the others only when more than a day behind, `FACEOFF_EVAL_REPORTS=daily`; the evening run and manual runs also do the B-tier sweep and the coverage audit, `FACEOFF_LOWER_SWEEP=1`) → `checks/data_gates.py --old-store` → bundle → `checks/vrs_divergence.py` (warnings) → tests → page build check + `context/context_export.py` + `viewer/sim_build.py --check` → `collectors/notes_summarize.py --missing-only` (AI reads for matches with none yet; never blocks) → `pipeline/ledger_refresh.py` + `checks/ledger_verify.py` (prediction ledger in Postgres, `DATABASE_URL` required; never blocks, a "Daily refresh needs attention" issue on failure, never a red run) → `ledger/ledger_cc.py shadow` (champion / challenger shadow entries, ADR-L6) → `ledger/ledger_refit.py` (calibration refit, `data/calibration.json`; never blocks, a "Daily refresh needs attention" issue on failure, never a red run) → `ledger/ledger_cc.py control` + `checks/ledger_verify.py` (promotion controller; never blocks, a "Daily refresh needs attention" issue on failure, never a red run) → `db/pgsync.py` (series / maps tables, never blocks) → `db/datasync.py push` (publish to Neon) → new images committed (the one git push) → Vercel deploy hook → cache saved → roster-review issue → `--check-status` → `checks/roster_freshness.py` (issue when stale) → `checks/context_freshness.py` (issue when stale) → "B-tier coverage gaps" issue when `data/lower_coverage.json` lists gaps; `checks/results_complete.py` after the gates (never blocks the publish; a played match missing from the data fails the run and opens a "Played matches missing from the data" issue) |
| `live-refresh.yml` | every 15 min | data working copy from the Actions cache (pulled from Neon only when there is none) → `daily_refresh.py --live` while a tracked event runs → `db/datasync.py local` (no database) → `checks/results_complete.py` (warnings only) → only when it changed a file: gates → `db/pgsync.py` (no picks: no bundle) → `datasync push` → deploy hook → cache saved |
| `roster-edit.yml` | manual (Run workflow: team, page, stand-in, replaced, missing IGL, remove) | `db/datasync.py pull --build` → `pipeline/roster_edit.py` → `datasync push --only roster_events.json` → deploy hook |
| `notes-facts.yml` | daily 06:47 UTC | bundle (for the 3-day scope) → `collectors/notes_fetch.py` (`OPENAI_API_KEY` secret) → `build_bundle.py --notes-only` → `collectors/notes_summarize.py` (AI pre-match reads + recaps) → tests → `datasync push --only notes_` → deploy hook; issue on failure (starts from the cached copy + `datasync pull --reset`) |
| `matchup-reads.yml` | by hand | "Run workflow": writes the pre-match read for every scheduled matchup up to N days ahead at once (inputs: days, max reads, rewrite existing, a spend cap for the run): pull from Neon → bundle → `collectors/notes_summarize.py --why-only --days N [--force]` (same monthly cap as every other run) → `datasync push --only notes_` → deploy hook; shares the notes queue |
| `validate.yml` | hourly | data working copy from the Actions cache (no database; pulled only when there is none) → `checks/validate_freshness.py` (publish times from the sync state); restarts the live refresh when behind, the daily refresh when the evaluation reports are behind. Healable: waits for that refresh and re-checks, red only if it fails or does not heal. Hard: red at once. Each red run comments on the one open "Freshness check failures" issue |
| `ci.yml` | every push to main (not image-only) + pull requests | `datasync pull --reset` (`DATABASE_URL`) → full test suite → bundle + page build + `viewer/sim_build.py --check` → `checks/page_smoke.py`; job `ledger-postgres`: the ledger's live Postgres tests (and the dual-write's) on a throwaway `postgres:18` service; the code gate (branch protection can require it) |
| `ledger-bootstrap.yml` | by hand, once | Move the prediction ledger into Postgres (ADR-L4): `DATABASE_URL` secret required → `db/migrate.py` → `ledger/ledger_import.py --from-git <source_rev>` (default `2fc585a`, full clone) → `checks/ledger_verify.py` → `datasync push --only ledger_` (checkpoint + reports); shares the refresh concurrency group; a re-run changes nothing |

Both refresh workflows share one concurrency group, so two runs never write
the cache together (`notes-facts.yml` has its own: it publishes only the
`data/notes_*` files, compare and set). Every workflow keeps the data working copy in the
Actions cache (`data-<run>` keys, the newest restored), saved only after a successful
publish. Vercel rebuilds on a push (code, new images) and on the deploy hook the refreshes
call after publishing (secret `VERCEL_DEPLOY_HOOK`); its build (`scripts/vercel-build.sh`, which `buildCommand` runs) pulls from Neon
first (`DATABASE_URL` in Vercel's environment; no database = a failed build, and the last
good site stays up). Every workflow and the build install `requirements.txt` (psycopg).

## Running locally

```sh
python db/datasync.py pull                       # the data from Neon (DATABASE_URL in .env); first, always
python db/datasync.py push                       # publish a data file changed by hand (e.g. roster_overrides.json)
python db/datasync.py status                     # what differs between this copy and Neon
python -m unittest discover -s tests            # full suite
python viewer/build_bundle.py viewer/data-bundle.json
python viewer/build_viewer.py out/index.html     # open out/index.html   # local only, gitignored
python pipeline/daily_refresh.py --live          # backstop refresh from a home connection
python db/migrate.py [--status]                  # Postgres schema (needs DATABASE_URL + requirements.txt)
python db/backfill.py [--all] [--dry-run]        # load the JSON history into Postgres + verification report
python db/pgsync.py [--status-file PATH]         # the refresh's dual-write (exits 0; no URL -> skipped)
FACEOFF_DATA_SOURCE=postgres python viewer/build_bundle.py   # build from Postgres (falls back to JSON)
```

---

## Change log

Newest first. One line per change that touches structure, data flow, a data
file, a workflow or a public behaviour of the site.
- **2026-10-25**: Pinned tournament logos: a file in `data/raw/media/overrides/events/<slug>.<ext>` replaces the downloaded logo in every build (`viewer/build_viewer.py pinned_logos`), so the daily image refresh can no longer undo a hand fix; IEM Kraków 2026 is pinned to the white-text IEM logo (the refresh had brought the black-text one back).
- **2026-10-25**: Asian Champions League 2026 pinned to a wide logo (emblem + wordmark, cut from the owner's supplied artwork, transparent background) in place of Liquipedia's tall emblem whose text was unreadable.
- **2026-10-24**: The daily refresh is never red for a problem that did not stop the publish: the ledger, calibration refit, champion / challenger, live-page staleness, roster and context checks and the new played-matches check report through issues (one "Daily refresh needs attention" issue for the soft steps) and warnings; red is left for a run that could not publish (the refresh crashed, the data gates held the data back). The live refresh's stale-page step is a warning. Champion / challenger: when the champion's config changes in code, the stale null control is retired and a fresh null is admitted on the champion in force (`ledger_cc.refresh_null`), instead of reporting a pipeline defect on every run (the 2026-10-23 stand-in penalty change had made the null differ by 0.043).
- **2026-10-24**: New `checks/results_complete.py` (daily refresh after the gates; live refresh as warnings): every finished match on a running or recent S/A tournament page must be in `data/matches.json` with its maps, for any tournament; a gap fails the daily run and opens a "Played matches missing from the data" issue. `data/results_coverage.json`.
- **2026-10-24**: The map spotlight's per-team Tournaments list (`mapLog` events) lists the most recent first: an event still running above finished ones, then the last day the team played there, newest first (it was sorted by maps played, so a finished event could sit above the one the team is playing now).
- **2026-10-24**: Coming up / Upcoming Picks arrows step to the exact start of the next card (or page of cards); scrolling by the row's width stopped between two cards on phones.
- **2026-10-24**: Analytics tab: the Map pool sub-tab ("Map by map", `anMaps`) is gone, it repeated the map numbers shown elsewhere; Analytics keeps Matchup and Recent form.
- **2026-10-23**: The Coming up / Upcoming Picks arrows hold the page where it is while the card row scrolls (iOS Safari could jump to the top of a match page).
- **2026-10-23**: Stats, Teams & best calls: the three columns line up row for row (same title, toolbar strip, header row, row height and page size; Most consistent and Best calls gain column headers); Every team's headers explain themselves on hover or focus (`TEAM_COLS`). Home's "Coming up" is now "Upcoming Picks".
- **2026-10-23**: Finished-match page: the top panel shows that series' maps (`hoMapsPlayed`: one tile a map with its art, name, both logos and the score, the winner lit in its colour, OT tagged) instead of the tournament's other matches; Overview puts the Recap where the simulated veto sits (`recapPanel`) and keeps The Read exactly as before the match (`matchNotes(..., pre)`); the Overview box takes its own height there. Pre-match pages and Home are unchanged.
- **2026-10-23**: Matchup court: logos, names and the big percentages are sized by the court's own width (container units, desktop), so on laptop widths the percentage no longer runs under the middle bar and team 2's text no longer sits under its logo. Tournament logos on the court are sized by area, not one box: `viewer/build_viewer.py` emits each event logo's width/height (`IMG.evar`, read from the PNG header) and `evHead` scales its height, so wide or dense marks (EWC, FPG) shrink and tall emblems (Asian Champions League) grow. IEM Kraków 2026 uses the white IEM logo (`data/raw/media/events/`), as the other IEM events do.
- **2026-10-23**: Page size ceiling: `checks/page_smoke.py` fails the build when the page passes `MAX_BYTES` (6 MB; ~4 MB today), so a store that grows with teams or pairs can no longer be inlined unnoticed; CLAUDE.md gains "Build for scale" (inline only first paint, shard what grows, the `pair_shards` / `pairCode` pattern for lazy data).
- **2026-10-23**: Page payload: the matchup grids (`DATA.pairs`, every rated pair today, and `DATA.epairs`, each tournament's own grid; 10.4 MB of the 14.4 MB page) move out of the page into `pairs/<v>/<team slug>.json` and `pairs/<v>/e/<event slug>/<team slug>.json` (`viewer/build_viewer.py pair_shards`; `<v>` hashes the grids; served immutable, `vercel.json`). The page fetches one file the first time a view needs a pair (an event's Build a matchup tab, the home court's S/A fallback, the chat's matchup card) through `pairCode`; first paint fetches nothing (the 8 calls the Matches list falls back to stay inline); a failed file shows the no-call state. Page 14.4 MB -> 4.1 MB (gzip 3.4 -> 0.9 MB); no value changed. `tests/test_pair_shards.py`.
- **2026-10-23**: Every page keeps the same 4rem gap above the site footer (the Matches page's); Home, the match and team pages, Tournaments and Stats no longer trim it. Stats has two tabs: Calls (every call | the season chart with By tournament under it again, its pager kept) and Teams & best calls (every team | Most consistent | Best calls, 10-20 rows a page fitted to the box, with pagers); the Highlights tab, Least consistent and Worst misses are gone.
- **2026-10-23**: Veto simulation tab: the map strip is a row of compact art tiles (the map name centred on its art, the step number top-left, the BAN / PICK / DECIDER chip and team top-right, each team's win rate on that map along the bottom, N/A when it never played it) and the "If it were played (from the best-of-five veto)" line is gone.
- **2026-10-23**: The matchup card's faded copy of each team logo (`ho-ghost`, behind the real logo) is gone, on desktop and phone; the glowing hexagon plate behind each logo stays.
- **2026-10-23**: Veto spotlight: each team card shows its numbers on the left and the tournaments they come from on the right (stacked under the numbers when the panel is narrow; the old collapsible list and its `mapEventsHtml` are gone); the detail panel's step line ("Step 3 of 7 · PICK · team") carries the "Map win chance" title at its right end in the page-title type (the one "Home" uses), with the two percentages under it; no names row and no "Played as map" sentence.
- **2026-10-23**: Map records never read "too few to rate" or "–": a team that played a map in the 90 days shows its percentage (0% included) with the number of maps, one that never did shows N/A (`mapCountedText`, the veto spotlight cards); opening a team's Tournaments in the veto spotlight no longer grows the image and the tab: the cards scroll inside it.
- **2026-10-23**: Veto simulation tab: the map image takes a third less width and the space goes to the map's detail, rebuilt from cards: a step / BAN-PICK-DECIDER / team header, the map win chance split by team (or a plain note when the map is banned in every format), and one card per team with its win rate on the map in large type, a bar and the maps it is based on (`spotlight` in `viewer/template.html`).
- **2026-10-23**: Veto simulation tab: one box instead of a panel inside the tab's panel; the map spotlight takes the height that is left, so the tab fills its space without scrolling (`.vt-tab` in `viewer/template.html`).
- **2026-10-23**: New manual workflow `matchup-reads.yml` (Run workflow): writes the read for every scheduled matchup up to N days ahead in one go, for days with many matches or after a prompt change; `collectors/notes_summarize.py` gains `--days N`, `--force` (rewrite fresh reads too) and `--why-only`.
- **2026-10-23**: Build warnings that never go away are closed: `checks/roster_freshness.py` no longer warns that the published five-man lineups (Valve's monthly files) end before a squad move once the team page, the squad history and the roster the site shows all agree on the latest five (the lag is nothing to act on; a real disagreement is still a failure), and the build prints one line for the teams left off the site for having no lineup, naming only those with a match coming up (`viewer/build_viewer`).
- **2026-10-23**: The Esports Nations Cup (national teams, no club lineups, no call possible) is no longer tracked: `lpfetch.EXCLUDED_EVENTS` is honoured by discovery (`daily_refresh.tier_candidates` and its title append, `lower_refresh.discover_qualifiers` / `write_titles`) and by every reader of the title lists (`collect_liquipedia.read_titles`, `event_lineups`, `viewer/events.load_texts`, `fetch_assets`), so it cannot come back; its titles are gone from `lp_titles_selected.txt`, `lp_titles_lower.txt` and the kinds file, its 35 qualifier series from `matches_lower.json`, and its national teams from the event lineups. `db/datastore.norm`: text data files are hashed and stored with LF endings, so a rebuild on Windows no longer looks changed against the Linux runners'. "The read" no longer restates the page's numbers: prompt version 4 (`collectors/notes_summarize`: tell the matchup story, fold in the cautions, no factor-name keys; `REPEATS` / `FACTOR_WORDS` reject Elo-gap prose) and `viewer/notes_data.MIN_READ_PROMPT` hides reads from older prompts until the daily refresh rewrites them (`--missing-only` now also rewrites an older prompt's read); the plain fallback text drops its factor-by-factor list (that is the Analytics tab's job).
- **2026-10-23**: Contact address for the Privacy Policy and Terms of Service changed to faceoffanalytics@gmail.com (ToS "Last updated" now October 23, 2026).
- **2026-10-23**: Overview tab: the Notes panel is gone (and `hoNotes` with it), the "AI" tag on the read and recap headings is gone, the series score distribution is a compact column (no stretching to the panel height) and the read takes the freed width, flowing in two columns when wide so the tab fits its panel without scrolling at 1440 and 1920 px.
- **2026-10-23**: Stats page (`#record`) in three tabs under the headline numbers, one fixed-height box like the home page's tabs (no page scroll on desktop; phones stack): Calls (`#record`: every call, 10 a page, one line each, and the season chart), Tournaments & teams (`#record.teams`: by tournament, every team 10 a page) and Highlights (`#record.highlights`: most / least consistent 5 a page, best calls and worst misses 3 each). Matchup court: the predicted series score in the team colours replaces VS, the tournament logo heads the centre, the uncertainty moved into The Read; the policy popups close from their X alone.
- **2026-10-23**: Rankings count every team that is playing (owner's call): a team is ranked when it has a Faceoff Elo (at least one rated S/A series) and a series of any tier, S/A or lower-tier (`data/matches_lower.json`), in the last 90 days; before, only a rated series in 90 days counted, which left out active teams that now play B-tier events (Eternal Fire, HEROIC, SAW, Virtus.pro, ENCE, FlyQuest, OG...). One rule, `events.rank_active` / `ranked_teams`, now used by `build_viewer` (`teams[t].rank`), `stats_build` (`stats.elo_rank` and its 30-day movement), `context/team_index.py` (`rk`) and `fetch_assets` (every ranked team gets a page; `events.elo_top_teams` and the extra top-16 pool are gone, the pool is every event team plus every ranked team). The low-confidence flag (`thinTeam`) keeps its meaning, no S/A series in 90 days, now from the newest rated result instead of the rank. The model is unchanged (`backtest.ACTIVE_DAYS`, the VRS anchor pool, still counts rated series only). Rankings page: the "Faceoff Elo from every tracked series" line and the team count are gone; on phones (≤640px) the table is one card per team (rank and 30-day move, logo, name, Elo, 30-day series record, no lineup) and the whole card opens the team page. Desktop keeps the table.
- **2026-10-23**: Vercel previews really off: `git.deploymentEnabled` uses `"**": false` (the old `"*"` did not match branch names with a slash, so `claude/...` pushes still built a preview, which fails without the database, and emailed), and `ignoreCommand` skips any build whose branch is not `main`.
- **2026-10-23**: Stronger roster penalties (owner's call, a direct `predictor.CONFIG` change, not a Stage 3 promotion): stand-in 0.92 -> 0.85, missing IGL 0.88 -> 0.77, stand-in for the IGL 0.84 -> 0.68. On 265 rated series with a stand-in or missing IGL the short side won 39.2% against 46.0% stated. Every call with a roster flag moves (Vitality vs 9z at PGL Masters Bucharest, jL for apEX: 77.0% -> 73.8%); calls without one are unchanged. The model code hash changes, so the next daily refresh re-records the open ledger calls under the new model_key.
- **2026-10-23**: Roster edit: new `pipeline/roster_edit.py` and workflow `roster-edit.yml` (manual) add a hand-confirmed stand-in to `data/roster_events.json` in Neon when the tournament page does not list it, then rebuild the site; the model's stand-in / missing-IGL multipliers and the match-card note read it as usual. First use: Team Vitality at PGL Masters Bucharest 2026 (`PGL/2026/Belgrade`), jL for apEX, mezii calling (missing IGL).
- **2026-10-23**: Privacy Policy: a "Privacy Policy" link beside "Terms of Service" in the footer opens `#privDlg` (any `[data-privacy]` control; links between the two documents swap popups). It covers no accounts, no sale or sharing, no ad cookies; hosting logs, cookie-free Vercel Web Analytics, Google Fonts, browser-only storage (the one `faceoff_tos` cookie), AI chat and alerts going straight from the browser to third parties, use, sharing, DNT / GPC, retention, security and Pennsylvania breach notice, children under 13, state privacy rights and EEA / UK rights. Contact faceoffcs@gmail.com. Terms section 14 and the acceptance bar now point to it.
- **2026-10-22**: Terms of Service: a "Terms of Service" link at the right end of the footer strip opens a popup (`#tosDlg` in `viewer/template.html`, any `[data-tos]` control, every click) with the full Terms: an analytics-only site (no liability for how the information is used), no minimum age to view (minors through a parent or guardian; never gambling under the legal age), information and entertainment only, not betting or professional advice, no gambling services and responsible-gambling resources, data and AI-output accuracy, browser-only features, acceptable use, IP, third-party licenses (Liquipedia CC BY-SA 3.0) and trademarks (not affiliated with Valve), privacy, warranty disclaimer, limitation of liability, release, indemnity, individual AAA arbitration with class action and jury trial waivers and a 30-day opt-out, Pennsylvania law (negligence named in the release, limitation and indemnity; fraud, intent and recklessness carved out; AAA fees above a court filing fee paid by us; one-year claim limit under 42 Pa.C.S. § 5501; E-SIGN / Pennsylvania UETA); contact faceoffcs@gmail.com. An acceptance bar along the bottom of the screen ("Agree") shows on every visit until accepted, then never again on that device (`localStorage` `faceoff.tos` plus a one-year `faceoff_tos` cookie, per Terms version).
- **2026-10-22**: Champion / challenger, Stage 3 (ADR-L6): new `model/champion.py` (variant = a delta over `predictor.CONFIG`'s knobs; the champion pointer, version 0 = the production default) and `ledger/ledger_cc.py` (admission, shadow runner, paired comparison, promotion controller, metrics section; rules pre-registered, live evidence only, `champion_challenger_enabled` flag); new data files `data/cc_registry.json`, `data/cc_champion.json`, `data/cc_decisions.json`; ledger schema 4 for shadow entries only (`entry_kind`, `variant`, `shadow_of`; champion entries unchanged); shadows excluded explicitly from `in_force`, the publish guard, the calibration refit, the headline metrics and the audit; `ledger_metrics.json` gains a `champion_challenger` section; `ledger_verify` recomputes shadow entries and past champions' entries under their registered configs; the site build, the simulator and the recorder run under the champion pointer (`champion.apply_in_force`; version 0 changes nothing); `daily-refresh.yml` gains the shadow step (after the ledger) and the controller step (after the refit), both never blocking; the first such run admits the null challenger on its own (commissioning); an incumbent never demoted stands down after 120 paired matches. No published probability changes.
- **2026-10-22**: Vercel builds `main` only: `vercel.json` `git.deploymentEnabled` turns off preview deployments for every other branch (they could not build without the database URL, and the site is checked by CI instead).
- **2026-10-22**: Actions run on Node 24: `actions/cache/restore` and `actions/cache/save` move from v4 (Node 20, deprecated) to v5 in every workflow. The form guardrail and the "published lineups end before the squad move" roster lines are `::notice::` annotations, not warnings: both describe states the site already handles (the call is labelled on its match card; the site uses the squad history), so a run's warnings are left for things that need attention.
- **2026-10-22**: B-tier results now rate stale teams (ADR-001 amendment 2): `backtest.LOWER_TIER_ELO_WEIGHT = 0.25`, mode `"stale"` (`LOWER_STALE_DAYS = 90`): a lower-tier series moves the Elo of a side with no S/A series in the 90 days before it, never an active side's. Eternal Fire 1578 -> 1443, DENDELE 1294 -> 1394, Nemiga 1406 -> 1502; Eternal Fire vs MIBR goes from 75% Eternal Fire to about even. Form, maps, head-to-head, veto evidence and stats stay S/A; picks only for S/A matches. `checks/context_wall.py` pins the weight and mode; its V1 check mutates only the context store; the leakage check's lower-tier canary targets stale-team days. The simulator keeps every series moving both sides (`sim_build` sets its own mode).
- **2026-10-22**: Daily-run warnings: the form guardrail no longer lists a match still unplayed 7 days before the data's last day (a forfeit Liquipedia marks `score=FF`, such as FaZe at PGL Bucharest 2026 in April, stayed "scheduled" forever); the tests that exercise `checks/validate_freshness.py` capture its `::warning::` lines, so a fixture page ("Live Cup") no longer shows up as a warning on real runs.
- **2026-10-22**: Matchup simulator with every tier (ADR-001 amendment 1): new `viewer/sim_build.py` writes `sim/index.json` + `sim/teams/<slug>.json` beside the page (Vercel build; `--check` in CI, daily refresh and pre-push) from an all-tier history (`backtest.History.all_tier`: B-tier series at 0.25 in Elo, fully in form, map records and veto evidence). The home court's free matchup shows those odds with no pick ("Simulation · all tiers · not a prediction", sim Elo, form of every tier), adds B-tier regulars to the team picker, and shows the official call when the two teams have a real upcoming match. Published picks, the ledger, rankings and stats stay S/A only; `checks/context_wall.py` fails if anything imports the simulator or switches on the all-tier history.
- **2026-10-22**: Actions runners pinned to `ubuntu-24.04`. `ubuntu-latest` is moving to Ubuntu 26 through 19 November 2026, and that label prints a migration warning on every run; the jobs stay on the image they already use.
- **2026-10-22**: Vercel Web Analytics records every screen, not one row per kind of page. A second team, player, match or event each sends its own view, and so does a section such as `matches.live` or a tournament tab.
- **2026-10-22**: The Vercel site build moved into `scripts/vercel-build.sh`. `buildCommand` in `vercel.json` is capped at 256 characters and the inline command was 302; the command itself is unchanged.
- **2026-10-22**: Vercel Web Analytics on the page. The static HTML snippet in `viewer/template.html` (no npm package: the Vercel build installs nothing) reports one page view per hash route from `go()`, grouped (`/home`, `/matches`, `/stats`, `/team/[team]`, `/match/[match]`, and the other sections). Nothing is recorded until Web Analytics is enabled on the Vercel project.
- **2026-10-22**: Repo cleanup: removed the finished overhaul plan (`docs/OVERHAUL_PLAN.md`), the 2026-10-13 improvements report and the one-off test audit (`docs/test-audit.md`), all in git history; change-log entries up to 2026-10-19 moved to `docs/changelog-archive.md`; `db/migrations/.gitkeep` dropped.
- **2026-10-22**: Neon is the record for every data file; git holds no data but the images. Migration `0004_data_files.sql` (`data_files`: each file under `data/` gzip-compressed with its sha256); new `db/datastore.py` (what is managed, the sync state, on-demand reads) and `db/datasync.py` (`pull` / `push` compare-and-set / `status` / `local` / `import` / `archive`); SQL in `db/queries.py` (`data_index`, `data_get`, `data_put`, `data_force`, `data_delete`). Every workflow pulls from Neon (through an Actions cache of the working copy, so a quiet live or validate run never wakes Neon), publishes what it changed and starts the site with a Vercel deploy hook; the only git push left is new images. `vercel.json` pulls from Neon before the build (no page cache: `FACEOFF_DATA_STORE=neon` reads pages one by one through the new `data/raw/pages_index.json`, `lpfetch.write_index`; a simulated build from an empty copy fetched 105 of 667 pages and produced a byte-identical bundle). `data_gates --old-store` and `ledger_verify --base store` (the default) compare with Neon's published copy instead of git; `validate_freshness` reads publish times from the sync state. Removed: `data/faceoff.db` and `pipeline/build_db.py` (nothing read them). The 22 local research reports moved to Neon under `archive/` (`docs/data-archive.md`). Design and the cut-over: `docs/data-in-neon.md`.
- **2026-10-22**: Calibration layer, Stage 2 (ADR-L5): published probability = a versioned map of the engine's raw probability. New `model/calibration.py` (the map, `data/calibration.json`, the `calibration_enabled` rollback flag) and `ledger/ledger_refit.py` (daily refit after the scorer, rules pre-registered: 180-day window capped at 1,000, identity under 300, Platt with the intercept fixed at 0 so the map is symmetric in team order, 5-fold walk-forward gate, 0.002 noise rule); new data file `data/calibration.json` (version 1: slope-only Platt a 0.859 on 577 scored matches); `daily-refresh.yml` gains the refit step (never blocks, a "Daily refresh needs attention" issue on failure, never a red run); `build_viewer.compact` publishes each series win chance, its band and scorelines under the version in force at the build's start (per-map chances stay raw), `ledger-inputs.json` carries that version; ledger schema 3 stamps `raw_probability`, `published_probability`, `calibration_version` (older entries verify as the identity; none rewritten); `ledger_metrics` adds a raw-probability line per window; `ledger_verify` recomputes raw from the snapshot and applies the stamped map. The site's win chances move by up to 3.4 points; a coin flip stays 50/50.
- **2026-10-22**: Matchup pages flag a low-confidence call: when a team has no S/A-tier series in the last 90 days (unranked), the court's predicted pick carries a caution mark instead of the spark and the win percentages are dimmed, Notes says when its last S/A series was, its form dots include its B-tier series (ringed), and a veto map with too few counted maps shows the all-events record (B-tier included, dimmed, labelled). Display only: the model still counts S/A only (the lower-tier Elo re-test of 2026-10-22 failed its ship rule again; `backtest.py` records it).
- **2026-10-22**: Time caps so a throttled Liquipedia never stalls the daily run: the lower-tier step stops asking after 180 s (sweep: 300 s), and the B-tier coverage audit's searches stop after 90 s or at the first 429/5xx, never retried (`searches_stopped` in data/lower_coverage.json).
- **2026-10-22**: Lower tier: every run works on the last 30 hours only (pages of events on in that window are re-read, not the last 3 days; a page fetched under 3 hours ago is not fetched again); the evening sweep reads the category's additions of the last 30 hours (not back to January 2025) with a 60-request budget (was 150); the rebuild drops a series listed on two event pages (2 in today's file), so no series is stored twice; the coverage audit's own-page check uses the same window.
- **2026-10-22**: Context plane in Postgres + a daily B-tier sweep and completeness audit: migration `0003_context_store.sql` (`context_records`, `context_meta`); `context/context_store.py` reads and writes Postgres (no JSON; the first refresh carries `data/context_store.json` over and removes it; a missing database degrades the Context API to rated-only, as a missing file did); the daily refresh, the site build check and the context freshness check get `DATABASE_URL` (the Vercel build needs it too, or team pages show rated series only); `pipeline/lower_refresh.py` gains the evening sweep; new `checks/lower_coverage.py` + `data/lower_coverage.json` (our pages vs the lower file, Valve's series vs both files, gaps searched on Liquipedia and B-tier pages added automatically) and a "B-tier coverage gaps" issue step; `context_ingest.fresh_store()` feeds the isolation checks.
- **2026-10-22**: Match pages, "Maps played": slim fixed-height map tiles (three across on desktop, two on a phone: map number, name, the first team's score in white and the second's in gold on every match (fixed, not the logo colours), the winner as the tile's edge, a small "OT" instead of the overtime pill); a tap swaps the tile to its halves (CT / T / OT per team, who started on which side, VOD) in place, so the panel never grows. AI match reads: shorter and written in a human voice (PROMPT_VERSION 3: a 4-10 word take, 2-3 sentences, two keys; recaps 3-4 sentences; report-speak rejected); written with the numbers of the match's own format, and shown for BO1 and BO5 matches too (before, BO3 only); every daily refresh writes reads for matches that have none yet (`notes_summarize.py --missing-only`), so a matchup set during the day (a final) gets its read within hours.
- **2026-10-22**: Simulated veto cards: a team with fewer than `MAP_MIN` maps on a map shows just its map count ("3 maps"), no ", too few"; the dash and the card's tooltip ("too few to rate") still say why there is no percentage.
- **2026-10-22**: More Actions minutes: `daily-refresh.yml`'s `gate` job runs only for the two 8 pm crons (the 06:17 / 12:17 / 18:17 and manual runs skip it); `notes-facts.yml` refreshes the bundle's notes with the new `viewer/build_bundle.py --notes-only` (under a second, byte-identical to a full rebuild's notes) instead of a second full build. Nothing on the site changes.
- **2026-10-22**: Actions minutes (the repo is private): `daily-refresh.yml` runs 4 full refreshes a day instead of 6 (06:17, 12:17, 18:17 UTC and one 8 pm New York run; a `gate` job stops the off-season 8 pm cron in seconds); `pipeline/daily_refresh.py` rebuilds the evaluation reports once a day (the evening run and manual runs; otherwise only when they trail the newest series by more than a day, inside validate's 3 days); `ci.yml` runs on pushes to main and on pull requests (a PR's commits no longer run twice); `validate.yml` runs hourly instead of every 30 minutes. Nothing on the site changes.
- **2026-10-22**: `db/schema.sql` restored byte for byte to the version applied on Neon as migration 0001 (the rebrand had edited its header comment, so `db/migrate.py` refused the database and both the Postgres sync and the ledger bootstrap failed); the stray `data/prediction_ledger.jsonl` a pre-merge refresh wrote is removed again (the ledger is in Postgres, ADR-L4; the file stays in history at `ef24971`).
- **2026-10-22**: Prediction ledger store moves to Postgres (ADR-L4, superseding ADR-L1's one file and git-prefix check): migration `db/migrations/0002_prediction_ledger.sql` (table `prediction_ledger`: the canonical line + seq / prev_hash / entry_hash, every other column generated from the line, `supersedes`; unique idempotency index; chain, no-rewrite and no-truncate triggers; role `faceoff_ledger_writer` with INSERT / SELECT only; table `ledger_audit_steps`); ledger SQL in `db/queries.py`; `ledger_store` writes the table by default (no file fallback; a JSONL path for fixtures); new `ledger/ledger_import.py` and workflow `ledger-bootstrap.yml` copy the committed backfill in line for line; `data/prediction_ledger.jsonl` removed (in history at `2fc585a`); new `data/ledger_checkpoint.json`; `data/ledger_audit.json` is now the summary (73,401 lines → 11), its comparisons in `ledger_audit_steps`; `daily-refresh.yml` passes `DATABASE_URL` to the ledger step and fails it when missing; `ci.yml` job `ledger-postgres` runs the live tests on a `postgres:18` service. Nothing on the site changes.
- **2026-10-22**: Prediction ledger backfill (ADR-L3, superseding ADR-L1 §3): new `ledger/ledger_backfill.py` appends every finished rated series from 2026-01-01 to `data/prediction_ledger.jsonl`, labelled `published` (the committed `out/index.html` builds in git history whose embedded `data_hash` matches their commit, the engine input captured by re-running that commit's build) or `reconstructed` (the current model over point-in-time inputs), with `pit_caveats` (`matches_known_now`, `roster_events_unverified`); schema 2 adds `origin`, `source`, `recorded_at`, `pit_caveats` (live entries: `origin: live`); `ledger_metrics` reports per-origin counts per window, takes go-live from live entries only and lists backfill gaps; `ledger_audit` orders pairings by match day and start; the recorder's publish-time guard compares live entries only; `checks/ledger_verify.py` checks origins, caveats and each published entry against its commit. Nothing on the site changes.
- **2026-10-22**: Prediction ledger, Stage 1 (docs/architecture/prediction-ledger.md, ADR-L1, ADR-L2): new code folder `ledger/` (contract, store, recorder, scorer, metrics, audit), `pipeline/ledger_refresh.py`, `checks/ledger_verify.py`; new data files `data/prediction_ledger.jsonl` (append-only, hash-chained), `data/ledger_metrics.json`, `data/ledger_audit.json`, optional `data/ledger_dispositions.json`; `viewer/build_bundle.py` also writes `viewer/ledger-inputs.json` (gitignored) from `build_viewer.predict(keep=...)`; `daily-refresh.yml` records, scores, reports and verifies after the site build (never blocks the data); `context_contract`: consumer `ledger` on, `ledger_record` sanctioned. The live refresh does not record (a call changed by a live push is recorded at the next daily run). No prediction and nothing on the site changes (bundle byte-identical).
- **2026-10-21**: Simulated veto cards (Home and match pages): the BAN / PICK / DECIDER tag and team-name strip is gone; every card has the same neutral border, and the team that took the step has its name in red (banned the map) or green (picked it), the decider neither; the map image takes the freed space, and the step and team stay in the card's tooltip and screen-reader label.
- **2026-10-21**: Team pages: the Maps table is plain numbers (Map, Record, Win rate, Veto right); the bars and their colours are gone.
- **2026-10-21**: Stats: the "Through the season" chart is drawn like the team Elo chart (smooth line, gradient fill, dashed grid, outlined latest value, month / day labels, the same hover tooltip); the line and its fill are green above 50% and red below it (the fill runs between the line and the 50% line). Team pages: in Match history and Model's picks one number is coloured, the series' winning score, green when the page's team won and red when it lost; the other number stays white; the list scrollbars keep their room, so rows no longer shift when the scrollbar appears on hover.
- **2026-10-21**: Team pages: the Elo chart loses its glow (heading "Elo rating", an outlined value marker, a larger peak label); Match history rows drop the map chips and tier badge and show W / L as a quiet tinted label; Maps drops LAN / Online and fills its panel, and "Veto right" now scores bans as well as picks (right when the simulated veto had the map in and it was played, or out and it was not; an unreached decider is not judged), so always-banned maps like Cache get a value; the Model's picks and Match history scrollbars show only while the pointer is over the panel. `context/context_export.py` now checks every team on the site against the bundle (Elo, rank, series count, newest result) and fails the build on a mismatch, so a finished series shows on every page or on none.
- **2026-10-21**: Site text no longer qualifies numbers with "S/A" ("S/A events", "S/A series", "no S/A series yet") or "all tiers": team pages, the matchup veto and map tooltips, Analytics, the newcomer factor label and the roster/map coverage notes just say series and maps. Filters keep their tier labels (Match history All / S/A / B-tier, Tournaments S-tier / A-tier, Matches tier).
- **2026-10-21**: Simulate leaves the top tabs: it opens from the Profile page (`#user`, the avatar), which gains a Simulate section (picks made / still to play, Open Simulate). `#simulate` still works and carries a Profile / Simulate breadcrumb.
- **2026-10-21**: Fix: the team PRIVATE (1win Private Club #2) was read as an empty bracket slot by the page's name-only placeholder rule, which hid its matches (1win dropped out of Home's Coming up once its other fixtures were TBD) and left it out of team counts and the Tournaments preview. `isTeamSlot` now trusts the data (a participant or a team with results is always a team; the build already writes empty slots as null); the preview's team tiles show every team in the field (unrated ones link to their context page) and are compact enough to show an 8-team field; teams outside the site's ranking show as unranked rather than with the context index's rank. `checks/page_smoke.py` now fails a build in which any event participant would be hidden.
- **2026-10-21**: The matchup court (Home and match pages) is mirrored: the right team's name, rank, form, win probability and Change button are right-aligned against its logo, so the two sides read logo-info | info-logo with even space at both ends.
- **2026-10-21**: The matchup court (Home and match pages): team names are about 15% larger, and Home's Change button sits under Win probability (under the form when there is no call) instead of beside the Elo. Match pages still have no Change button, since their two teams are fixed.
- **2026-10-21**: Team pages (`#t-<slug>`) rebuilt as one screen of the home page's panels, no tabs: the shared title row (name, breadcrumb at the right), an identity strip with every stat tile, Next match (the Up next card), an interactive Elo chart (7D / 30D / 90D / Season, hover for the series behind each point), Roster (the matchup page's HLTV player cards), Match history from the context files (`ctx/teams/<slug>.json`, S/A + B-tier, shown only), Maps (the current pool: record from the context files plus how often the simulated veto had each map right) and the Model's picks in the Latest results rows (`hoResRow`). The rated plane still drives Elo, the picks and the veto. Every team in `ctx/index.json` gets a page and a search entry; unrated teams show Elo as N/A. Desktop fits the window (`tmFit`); lists scroll inside their panels.
- **2026-10-21**: Head-to-head tab pages through a matchup's meetings (now up to the last 30, was 10, in `viewer/build_viewer.py`): as many whole rows as the tab body holds, with prev/next arrows and a "1-9 of 11" count in the panel header, so a long history no longer runs off the bottom. Stacked (narrow) layouts show every meeting. The tab now fits its panel at every desktop width without scrolling: lineup and meetings sit side by side down to a 700px-wide tab, half-width lineups wrap to two rows of three, the meetings list drops the repeated logos and pages by real row heights.
- **2026-10-21**: Head-to-head list no longer shows the per-map score chips (they overflowed the panel). Tournament/event names and the date lines on the coming-up cards, results, match rows and the tournaments list wrap onto a second line instead of ending in an ellipsis.
- **2026-10-21**: Simulated veto map cards: each team shows one win-rate figure with a bar and the sample size spelled out ("13 maps") instead of the unlabelled "13 · 69%" pair; teams with no or too few maps say so. The map name is centred on the art, larger, with the BAN / PICK / DECIDER tag centred under it. Redesigned again: each card now reads top-down as who + action (BAN / PICK chip and the team, DECIDER alone), then the map name centred on the art, then the numbers; the old footer line is gone.
- **2026-10-21**: "Elo rankings" panel (Home and match pages): both matchup teams always get a row at their real rank, W-L and form, highlighted in their team colour with a dashed rule where the rank jumps, so the gap to the leaders shows. The glowing diagonal streaks beside the VS row on the matchup card are removed.
- **2026-10-21**: Phone layout of the Home matchup card: the teams are stacked, team 1 with a big logo top-left and team 2 with a big logo bottom-right, each with its info on the opposite side and the bar and pick between them; the Change buttons move to a two-button row under the card ("Change <team>"); the faded background logos are hidden so each logo shows once.
- **2026-10-21**: Tournaments page fits the screen without scrolling: rows per page are measured from the real row height and the room above the footer (re-measured on font load and resize) instead of a fixed estimate; the page keeps a tight bottom edge.
- **2026-10-21**: The Home title now sits at the same height as every other page title (top padding matched, the slack taken off the bottom), so it no longer jumps when switching tabs.
- **2026-10-21**: Header: the bell and settings-gear buttons are gone and the user icon is now a plain link to a new `#user` Profile page (same page title and panels as the other pages) holding the alert summary, Alert settings / Settings buttons and the followed tournaments (kept in this browser only). The old popover is removed; the icon has no hover or click ring.
- **2026-10-21**: Favicon is now the flat italic "F" alone (gradient, transparent, no tile); the footer no longer shows the F mark, only the "Faceoff Analytics" text.
- **2026-10-21**: The site and all docs/code strings are now spelled "Faceoff" (was "FaceOff" / "Face-Off"): page title, brand, Ask Faceoff chat and its prompt, alerts, User-Agent strings. The repo folder, GitHub URLs and `FACEOFF_*` env vars are unchanged.
- **2026-10-21**: `out/` (local preview build, incl. `out/img` hashed images) is no longer tracked in git; it is fully ignored. Vercel builds into `public/` as before.

- **2026-10-21**: The roster caution triangle badge is gone from every card, result row and the court (the reasons stay in Overview's Notes and on team pages). The series score distribution shows the predicted scoreline's label and percentage in amber (Bo1, Bo3 and Bo5) and fills its column's height.
- **2026-10-21**: Match pages (`#m-...`) use the home page's width and spacing, so the dashboard lines up with Home exactly; the breadcrumb moves to the right end of the title row.
- **2026-10-21**: Match pages and the home matchup: the "Treat with caution" and "Roster" panels are replaced by one thin caution line (yellow icon, one short item per flagged team, no source names) in Overview only; how long each five has played together and the recent roster moves now sit inside each team's lineup box in Head-to-head (players who just joined carry a "New" tag), on one row with the coach; a whole player card opens the player's HLTV page; no separate roster panel. A map's Tournaments list reads "Won 1/2" instead of "2 · 1-1". Link text across the site is underlined on hover instead of turning the accent green. Analytics shows neither. The Head-to-head tab puts the two lineups stacked on the left and the meetings on the right at the same height (stacked on narrow screens), with Stats-page headings, filling the tab; lineup boxes show just the team name (no "lineup at ..." note) and player cards stack flag + handle, real name, then tags so nothing overlaps; every meeting shows a scoreline (1:0 to the winner when no score is on record), no W/L chips, and the maps of each meeting (map, rounds, OT) at the right of its row; player tags (IGL, New, Stand-in) sit beside the handle. "What moves the number" moves from Overview to Analytics (Matchup), replacing "Head-to-head by map"; its form evidence and warnings open from a plain-text Evidence link as a popup. Overview's lower left is now the series score distribution as a narrow stacked column plus a Notes panel holding the roster cautions and low map-coverage warnings (no separate caution strip on top); the "S/A events coverage" lines are gone from the matchup views.
- **2026-10-21**: Stats page: the by-month table and the summary line under the trend chart are gone; By tournament (with its arrows) now sits inside the "Through the season" panel, under the chart. Every team moved up into the third column beside them (full width below the two columns on mid-size screens); the three panels share a height, and By tournament pages 10 at a time. In the three-column layout Every team hides its log-loss Elo pair so it fits. Every call's filters now match Every team: a Team search box and a Filters button that opens the rest (tournament, format, model said, dates, winner, exact score, Download CSV) in a popup. Every call: both teams of a match are plain, only the model's pick is bold, with the predicted score and chance under it. Link text on the Stats page (tournament, team and match names, call cards) turns the accent colour on hover; Most/Least consistent rows spread to fill their panels. The Map meta and Leaderboards tabs are removed (Stats is one page again; `#record.maps` / `#record.leaders` show the model record). The Backtest panel (walk-forward, shipped model vs Elo only) is removed from the page; the bundle still carries `track.backtest`.
- **2026-10-21**: Home page: the matchup court opens on a live match, or the next match starting by tomorrow; only when there is none does it fall back to the Team Falcons vs Team Spirit example.
- **2026-10-22**: Context data for every team (docs/architecture/context-site-contract.md): ingestion takes every S/A/B lower-tier record (the tracked-pool filter is gone: 8,979 records); new `context/team_index.py` (rating state unrated / provisional / rated, Elo N/A when unrated) and `context/context_export.py` (site files `ctx/index.json` + `ctx/teams/<slug>.json`, every result of both planes), run after every page build (Vercel, `ci.yml`, `daily-refresh.yml`, pre-push); new `checks/context_freshness.py` with a daily-refresh step and a "Context data is stale" issue; the DQ report gains `freshness`; `context_contract.CONSUMERS["presentation"]` on. Display only: the model reads nothing new.
- **2026-10-21**: Context data is S-, A- and B-tier only: `collect_liquipedia.build_lower` keeps only those tiers (`LOWER_ALLOWED_TIERS`), `context_ingest` ingests and purges to them (`context_contract.TIERS`); `matches_lower.json` went from 9,226 to 8,979 series. The tier probe in `pipeline/backfill_lower.py` is removed.
- **2026-10-21**: The rest of the art moves under `data/raw/media/`: `assets/backgrounds/*` and `viewer/media/site_bg.jpg` -> `data/raw/media/backgrounds/` (`old-site-background.jpg`), hand-supplied tournament art -> `data/raw/media/art/events/`; `assets/` and `viewer/media/` are gone. The page is unchanged.
- **2026-10-21**: Hand-picked logos move next to the others: `assets/logos/fnatic.png` -> `data/raw/media/teams/fnatic.png`, listed with its source in the new `data/team_logos.json` (replaces `fetch_assets.LOCAL_ICONS`); hand-picked teams are not downloaded from Liquipedia.
- **2026-10-21**: Images renamed by what they are: `data/raw/media/<url hash>.png` -> `data/raw/media/{teams,maps,flags,events}/<name>.png` (the old files moved, none re-downloaded); the page background is `assets/backgrounds/site-background.webp`. The page is unchanged (its images are named by content).
- **2026-10-21**: Every team gets a logo: `viewer/assets.json` gains `icons` (the icon of each team's Liquipedia team template, for teams with no team page such as BBL Esports and PRIVATE, or none fetched), and the page's logos now cover every team it names (`build_viewer.team_logos`), including teams left off the site for having no current lineup (3DMAX, Gaimin Gladiators, the national teams). Teams with neither keep the initials badge.
- **2026-10-21**: Test suite cut from 530 to 133 tests (docs/test-audit.md: every test scored 1-10, everything <= 5 removed): ten files deleted (`test_build_db`, `test_db_backfill`, `test_db_backfill_live`, `test_db_live`, `test_db_parity`, `test_elo_decay`, `test_stats_build`, `test_tenure`, `test_viewer_veto`, `test_vrs_divergence`), live-data pins and the randomized monotonicity sweeps removed, the fuzz test cut to 300 cases.
- **2026-10-21**: New-team pricing: the engine's new factor 7b "newcomer" (`predictor` CONFIG `w_newcomer` 0.3, flat) marks down a team with fewer than 5 prior S/A series that arrived after the data began (`backtest.History.newcomer_prior` -> inputs `newcomer_a`/`newcomer_b`); it shows on the match card as "New to S/A". Only those calls change (graded rows carry no newcomer input). Evidence and the rejected larger starting Elo: `evaluation/newcomer_check.py` (new).
- **2026-10-21**: Context plane (docs/architecture/): new code folder `context/` (`context_contract`, `context_store`, `context_ingest`, `context_api`, `context_quality`) and `checks/context_wall.py`; new data files `data/context_store.json` and `data/context_dq.json`, written by a new daily-refresh soft step after the event lineups ("context plane"). Shadow mode: no consumer reads the API (`context_contract.CONSUMERS` all off); no model input, output or page changes.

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

Older entries (2026-10-14 to 2026-10-19): `docs/changelog-archive.md`.
