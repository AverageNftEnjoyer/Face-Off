# Faceoff data pipeline

Fan-analytics CS2 prediction hub. One principle governs everything below:
**`data/matches.json` is the only thing ingested; every other number is a pure
function of it, recomputed at build time.** Every data file lives in Neon (`data_files`);
`data/` is the working copy a run pulls first and pushes back (`docs/database/data-in-neon.md`).

## Data flow

```
Liquipedia (MediaWiki API)          Valve's public CS repository (git)
        |                                          |
        v                                          v
collectors/lpfetch.py ── polite cached fetch   collectors/valve_repo.py ──► lineups.py,
(2.5s gap, retries w/ backoff,                       valve_results.py (read-only pull)
 STALE_SERVED ledger when throttled)
        |
        v
pipeline/daily_refresh.py ── tournament discovery ──► data/raw/lp_titles_selected.txt
(tier categories + series listings;                  (tracked S/A-tier pages)
 live mode: --live refreshes only pages
 of in-progress events)
        |
        v
collectors/collect_liquipedia.py ── parse {{Match}} ──► data/matches.json  (FULL REBUILD
templates, de-dupe by (date, teams,              every run: re-running is inherently
hltv id), finished series only                   idempotent) + data/team_aliases.json
                                                 (output only, never read back)
        |
        +── collectors/rosters.py ──► data/roster_events.json (stand-ins; candidate staged,
        |                       promoted by pipeline/roster_watch.py auto_promote; a batch of
        |                       more than 8 prediction-moving changes is held for a roster-review
        |                       issue, then `python pipeline/promote_rosters.py --yes`)
        +── collectors/fetch_assets.py ──► viewer/assets.json (logos, map art)
        +── collectors/lineups.py ──► data/lineups.json (incremental; failure-tolerant,
        |                       never breaks the refresh)
        +── collectors/valve_results.py ──► data/valve_results.json (second results
                                source, Valve's standings match rows; incremental;
                                a failure only warns; read-only cross-check)
        |
        v
checks/data_gates.py ── quality gates on the rebuilt data ──► BLOCKS the publish
(schema, duplicate IDs, sane counts,                     on failure and opens a
 team-name resolution, Elo-delta bounds,                 GitHub issue with the report
 cross-source agreement)
        |
        v (gates pass)
viewer/build_bundle.py ──► viewer/data-bundle.json   (versioned; see
(recomputes EVERYTHING from                        docs/site/bundle-schema.md;
 matches.json: Elo, form, map pools,               GITIGNORED: rebuilt by CI
 H2H, predictions, veto sims,                      and by Vercel's buildCommand
 track record)                                     on every deploy)
        |
        v
db/datasync.py push ──► Neon data_files (what the run changed) ──► Vercel deploy hook
        |
        v
viewer/build_viewer.py ──► static HTML (bundle inlined: DATA + FIXTURES +
(renders EXCLUSIVELY from        RESULTS + META) ──► Vercel builds (pulling from Neon first)
 the bundle; fails loud
 on missing/corrupt/
 foreign-version bundle)
```

## Lower-tier results (`data/matches_lower.json`)

B-tier events and closed qualifiers of tracked S/A events are never
tournaments on the site (no page, listing, fixture or prediction:
`collectors/events.py` reads only `lp_titles_selected.txt`). Their results are
kept for the teams that played them:

- **Daily refresh** (`pipeline/lower_refresh.py`, called by
  `daily_refresh.py::refresh_lower` as the LAST step of the daily run, never in
  `--live`): new events from the `LOWER_TIERS` tier categories (newest 500
  additions, one request per tier; the same candidate rule and infobox checks as
  the S/A discovery, leagues up to `LOWER_MAX_DAYS`), closed qualifiers of
  tracked S/A events from the cached `allpages` listings, a re-read of running
  lower-tier pages (stage listings again when older than `RELIST_DAYS`), then a
  rebuild from the cache. Its own budget (`REQUEST_BUDGET`, 40) and a single
  short retry; on a throttled run it asks for nothing. The file is written
  only when it passes the schema check and keeps >= 98% of the old series.
  ANY failure is a `WARNING lower tier:` line; the S/A data and the publish go
  on. Measured 2026-10-13: 16 requests (first run after six days; 8 of them
  stage re-listings of running events).
- **Ratings**: `backtest.LOWER_TIER_ELO_WEIGHT` (one place; rationale and
  evidence there). Lower-tier series move series Elo only, K x best-of weight x
  that weight; day D is folded S/A first, then lower, so day-D features see
  only series dated < D. `build_dataset(matches, load_lower())`,
  `walkforward.py`, `fit_weights.py`, the bundle (`build_viewer.Timeline`,
  team Elo, trace), `build_db.py` and `fetch_assets.py` share that history.
  The data gates' Elo bounds stay S/A-only (lower-tier data must not block an
  S/A publish). **Currently 0 (off)**: the 2026-10-13 re-run of the
  pre-registered test failed the ship rule's half-window condition (L2).
- **Display**: team pages list them in "Recent results" with a tier label
  (`data.teams[].lower`, docs/site/bundle-schema.md).
- **Gate**: `lower_tier` in `checks/data_gates.py` reports schema problems;
  it never blocks. `backtest.read_lower` skips malformed records.
- **Leakage**: `leakage_check.py` test 7 (scramble / truncate lower-tier
  outcomes from day D on, with canaries), run at the candidate weight while
  the setting is off.

## Second results source (cross-check, not a backup feed)

`collectors/valve_results.py` turns the per-roster match rows of Valve's public
repository (the same repository `lineups.py` reads, both through
`valve_repo.py`) into one record per series, in the `matches.json` shape with every field
Valve does not publish (event, maps, best-of, tier) set to null. It only knows
date, the two teams and the winner. Team names are derived (our names and
`team_aliases.json` codes after `lineups.norm`, plus date-only inference for the
few that do not normalise); tolerances live in one block at the top of the file.

- **Gate** (`cross_source` in `checks/data_gates.py`): the new data and the
  published data are both compared with the same `valve_results.json`; the gate
  fails when the update ADDS a winner disagreement or an identity mismatch (same
  day, same team and result, different opponent). Discrepancies already
  published are reported, not re-failed. No second-source file: skipped with a
  note, never a failure.
- **Report**: `python checks/cross_source_check.py --write` writes
  `data/cross_source_report.json` (agreement, coverage, pending, identity
  mismatches, freshness). Measured 2026-10-12: 2,191 of 2,227 overlapping series
  matched, 0 winner disagreements, 17 identity mismatches to review.
- **Freshness**: Valve publishes about monthly and lists an event once it is over,
  so a series reaches this source weeks after it is played. It cannot stand in
  for the primary source when the primary refuses the runner; that problem still
  has only the backstop described below.
- **Fill-in** (off by default, review only): `--fill-candidates` writes
  `data/valve_fill.candidate.json` (gitignored), the second-source series newer
  than the newest primary series. Nothing reads or merges it: a record with no
  maps, best-of or event would fail the schema gate and starve the map model, so
  merging is not offered.

## Querying the data (Neon)

The SQLite copy (`data/faceoff.db`, `pipeline/build_db.py`) was removed on
2026-10-22: nothing read it, and Neon holds the same results as rows (`series`,
`maps`; `db/DATA_DICTIONARY.md`) next to every data file (`data_files`).

## Schedules (`.github/workflows/`)

| Workflow | Cadence | Job |
|---|---|---|
| `daily-refresh.yml` | 06:17 / 12:17 / 18:17 UTC + 8 pm ET (gated) | pull from Neon → full refresh → gates → bundle → build check → publish to Neon → deploy hook → Vercel rebuild |
| `live-refresh.yml` | every 15 min | `--live`: while a tracked event is on, re-read its pages (1–3 requests); publish to Neon and start a rebuild only when something changed |
| `validate.yml` | hourly | independent freshness check (Liquipedia vs repo vs deployed site); restarts live refresh when behind; fails red |

Concurrency: refresh workflows share one queue (`daily-refresh` group) — two runs
never write the cache together.

## Veto distribution cache

`data/veto_dist_cache.json` (published to Neon; a Vercel build pulls it) caches
the per-matchup pick / ban chances that `viewer/build_viewer.py::run_vdist`
otherwise enumerates (about 80% of a bundle build, ~13,500 veto trees). A warm
build only recomputes matchups whose veto inputs changed.

- **Key**: sha1 of the canonical JSON of exactly the fields
  `predictor.veto_distribution` reads: `map_pool, maps_a, maps_b, veto_ev_a,
  veto_ev_b, veto_format, permaban_a, permaban_b, veto_prefix` (whole values,
  floats by repr). Ratings, h2h, form, rosters and names are not read by the
  veto, so a rating-only change is a hit.
- **Fingerprint** (file header): sha1 of `veto.py` (line endings normalised),
  the source of the predictor functions on the veto path, every `CONFIG`
  `veto_*` / `map_*` entry, `VETO_ORDER`, the VD formats and the cache layout.
  Any difference discards the whole file, so a model or CONFIG change can never
  serve a stale answer.
- **Pruning / writes**: after each build only the entries used by that build
  are kept; the file is written atomically (temp file + replace), one entry per
  line with sorted keys so daily diffs stay small. A corrupt, foreign-version or
  other-fingerprint file is ignored with a one-line warning, never fatal.
- **Output is identical** cached or not (the file stores chances in thousandths,
  the precision the page encoding keeps).
- `FACEOFF_NO_VD_CACHE=1` disables reading and writing. `FACEOFF_VD_CACHE_FILE`
  points a build at another cache file (tests, experiments).
- The last line of `run_vdist` reports inputs, hits, computed and seconds.
- The cache is refreshed by whatever run builds the bundle and publishes `data/`
  (the daily refresh, or a developer build and `datasync push`); a site build
  reads it and never writes it back.

## Failure philosophy

- Silent on success, LOUD on failure. A green run must mean the live data is current.
- `data/refresh_status.json` records pages Liquipedia refused; the workflow fails
  instead of shipping a green run with old results.
- Gate failures block the publish AND open a GitHub issue with the gate report —
  never a silent red X, never a bad publish.
- Fallback: if a fresh bundle fails, the site keeps serving the last good bundle
  with its age labeled. Empty/broken is the only unforgivable state.

## Known hard parts

- **Rosters** have no structured feed. Changes are staged as candidates and only
  applied after human confirm — auto-applying them corrupts everything downstream.
- **Liquipedia** lags hours after matches and its HTML drifts. Parsing is isolated
  behind one function; structural parse failures fail the job loudly.
- **HLTV** has no official API; it is not scraped. Liquipedia lag is accepted and
  labeled via `data_through`.

## When Liquipedia refuses the runner

GitHub's hosted runners share IP addresses, and Liquipedia rate-limits by address, so a
request can be refused (HTTP 429) even at one request per run.

- A **live** run (`daily_refresh.py --live`, every 10 minutes) makes one short retry and
  stops. It never waits in a loop: the next scheduled run is the retry. (An earlier
  version waited out three rounds of backoff and held the shared queue for 22 minutes.)
- A **daily** run waits once (2 minutes) and retries, then reports.
- Pages that stayed stale are written to `data/refresh_status.json` with `stale_since`,
  the time the outage started. The file only changes when an outage starts or ends, so
  it does not commit on every run.
- `daily_refresh.py --check-status --max-stale-minutes N` is the last workflow step. The
  live workflow uses 30: a single refusal is only a warning, and the run turns red once
  the pages have been stale for 30 minutes. The daily workflow uses 0 (fail at once).
- Backstop while a tournament is on and GitHub is being refused: run
  `python pipeline/daily_refresh.py --live` from your own machine (a home address is not
  rate-limited the same way), then commit and push the changed `data/` files.
