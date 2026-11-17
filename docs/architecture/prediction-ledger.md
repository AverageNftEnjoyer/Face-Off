# Prediction ledger: contract (Stage 1)

Status: frozen 2026-10-22 and extended by owner decision 2026-11-09. Live
champion entries use schema version 5 (`ledger/ledger_contract.py`): 2 adds
`origin`, `source`, `recorded_at`, `pit_caveats`; 3 adds `raw_probability`,
`published_probability`, `calibration_version` (ADR-L5); 4 is reserved for
challenger shadows; 5 adds direct publish-time Map 1 / Map 2 calls. Historical
backfill remains schema 3 and shadows remain schema 4.
Decisions are in ADR-L1 (`adr-l1-ledger-append-only.md`), ADR-L2
(`adr-l2-state-hash.md`), ADR-L3 (`adr-l3-ledger-backfill.md`, the
historical backfill, superseding ADR-L1 §3) and ADR-L4
(`adr-l4-ledger-store-postgres.md`, the Postgres store, superseding ADR-L1's
file and git-prefix check) and ADR-L5 (`adr-l5-recalibration.md`, the
calibration layer, Stage 2).

The ledger records every call the site publishes for an unplayed rated match,
scores each one once the match is played, and reports live metrics from those
scores. A one-off backfill (see "Backfill") also holds every finished rated
series from 2026-01-01 on, labelled by origin, as the training baseline for
the later stages. It changes no prediction and nothing the site shows.

## Components

| ID | Module | Does |
|---|---|---|
| S1-C1 | `ledger/ledger_store.py` | Append-only store, the Postgres table `prediction_ledger` (see "Store"; a JSONL file for fixtures): hash-chained lines, `materialize()` to entries, `in_force()` (one open entry per match), the checkpoint. |
| S1-C2 | `ledger/ledger_record.py` | Recorder: the build's calls for unplayed, unstarted rated matches → entries (snapshot, recompute check, idempotent only when schema and direct map calls also match, otherwise supersede). |
| S1-C3 | `ledger/ledger_score.py` | Scorer: results from `data/matches.json` → score lines (outcome, log loss, Brier); void for cancelled or unlisted matches. |
| S1-C4 | `ledger/ledger_metrics.py` | Metrics report `data/ledger_metrics.json`. |
| S1-C5 | `ledger/ledger_audit.py` | State-delta audit (ADR-L2): summary `data/ledger_audit.json`, comparisons in the table `ledger_audit_steps`. |
| S1-B | `ledger/ledger_backfill.py` | Historical backfill (ADR-L3): one pass, published calls from git history first, point-in-time reconstructions second, appended and scored. |
| — | `ledger/ledger_contract.py` | This contract in code: constants, hashes, `model_version`, `match_key`, scoring rules. |
| S1-B2 | `ledger_import.py` (retired 2026-11-16, in git history) | The one-off move of the file ledger into the table (ADR-L4): line for line, head hash checked. |
| — | `checks/ledger_verify.py` | Integrity pass: chain, hashes, immutability recompute, scores, origins, the database's guards, the checkpoint. |
| — | `pipeline/ledger_refresh.py` | The refresh step: record → score → metrics → audit → checkpoint. |

## Where it runs

`build_viewer.predict(keep=...)` keeps a JSON copy of the engine input behind
each unplayed event match's call. `build_bundle.py` writes these next to the
bundle as `viewer/ledger-inputs.json` (gitignored), stamped with the bundle's
`generated_at` and `data_hash`.

`.github/workflows/daily-refresh.yml`, step "Record and score the prediction
ledger", runs after the bundle and site build and before the data commit, with
the `DATABASE_URL` secret:

```
python pipeline/ledger_refresh.py && python checks/ledger_verify.py
```

The ledger lives in Postgres. The reports and `data/ledger_checkpoint.json`
are committed with the data. A failure never blocks the data commit; a final
step turns the run red.

The publish event is the bundle build. Vercel rebuilds the same bundle from
the pushed commit; the build is deterministic, so the calls are the same.

**Not covered: the live refresh.** `live-refresh.yml` pushes data every 15
minutes during events without building a bundle. Vercel rebuilds on each
push, so a call that changes after a live push is recorded only at the next
daily refresh (at most 6 hours later). If the match starts before then, the
ledger holds the earlier call. A pushed model change is covered the same way.

The gap is narrow for results: a match on day D is priced from results before
D, so live results on day D do not change day-D calls. Closing it needs a
recorder step in the live workflow, which commits and pushes the ledger
itself (pending the owner's decision).

## Store (ADR-L4)

**Table `prediction_ledger`** (`db/migrations/0002_prediction_ledger.sql`,
`db/DATA_DICTIONARY.md`): one row per line.
- `line` is the canonical JSON that `ledger_store` writes, `entry_hash` =
  sha256(line), and `prev_hash` = the previous row's `entry_hash`. That is the
  same chain a JSONL file of those lines has (proved by
  `TestPostgresStore.test_n1_chain_is_identical_across_stores`).
- Every other column is generated from `line`. `supersedes`, the entry an
  entry replaced, is the only column not in the hashed line.

**Append-only, twice over:**
- the pipeline appends as `faceoff_ledger_writer`, which has INSERT and
  SELECT only (`SET LOCAL ROLE`, `queries.ledger_begin_append`);
- triggers refuse UPDATE, DELETE and TRUNCATE for every role, and refuse an
  insert that does not extend the chain.

**Idempotency:** a unique index on (match_key, state_hash, model_key,
supersedes) over entries. A re-run inserts nothing, and a call that changes
back is recorded.

**Checkpoint:** `data/ledger_checkpoint.json` `{row_count, head_entry_hash,
computed_at}`.
- It is rewritten when the head moves (refresh, import, backfill) and
  committed with the data.
- `ledger_refresh` appends only when the table still holds the committed
  checkpoint's row.
- `ledger_verify` requires the working checkpoint to equal the head, HEAD's
  committed checkpoint to still be a row of the table, and the triggers and
  role privileges to be as above.

**No file fallback:** without `DATABASE_URL` (or psycopg, or a connection),
`ledger_store` raises `LedgerUnavailable` and the step fails.
`--ledger PATH` reads and writes a JSONL file instead (fixtures).

**Bootstrap** (done 2026-10-22; the workflow and `ledger_import.py` were retired on 2026-11-16 and
live in git history): the "Ledger bootstrap" workflow (`ledger-bootstrap.yml`, run by
hand once):
- applies the migrations;
- imports `data/prediction_ledger.jsonl` as committed at `2fc585a` (the
  ADR-L3 backfill: 861 entries, 1,722 lines) with `ledger_import.py`,
  which fails unless the table's head hash equals the file's last line hash;
- verifies, and commits the checkpoint and the reports.

Until the checkpoint exists, `ledger_refresh` refuses to run.

## Entry (materialized)

| Field | Content |
|---|---|
| `prediction_id` | uuid4 |
| `match_key` | sha256(event slug, sorted teams, stage, ordinal)[:16]. The page's match id is positional and the source id gains the HLTV id later, so neither is stable; the ordinal separates same-stage rematches. |
| `match_ref` | `source_id` (the `matches.json` id resolved at publish time, may be null), `event`, `event_slug`, `tier` (S/A), `stage`, `team_a`, `team_b`, `best_of`, `day`, `start` (scheduled, ISO with offset) |
| `origin` | `live` (the daily refresh's recorder), `published` or `reconstructed` (the backfill); a schema-1 entry without the field is live |
| `source` | live: `{build, data_hash}`; published: `{commit, file, generated_at, data_hash}` of the committed page; reconstructed: `{model_version, input_hash}` |
| `recorded_at` | when the line was appended (UTC); the match's own date is in `match_ref` |
| `pit_caveats` | known point-in-time weaknesses of the inputs (`PIT_CAVEATS`; see "Backfill"), `[]` for live and published entries |
| `published_at` | live: the bundle's `generated_at`; published: the commit's time; reconstructed: null (UTC) |
| `model_version` | `{code, config, git}`; the key is `code-config` (ADR-L2); a published entry carries its commit's model |
| `probability` | the pick's PUBLISHED win probability for the match's format, at full precision: the calibration map of BO3 `p_a_exact`, BO1 `p_a_bo1_exact` or BO5 `p_a_bo5_exact` |
| `prob_a` | the same for team_a |
| `raw_probability` | schema 3: team_a's engine probability before the map |
| `published_probability` | schema 3: team_a's published probability (= `prob_a`) |
| `calibration_version` | schema 3: the map's version (`data/calibration.json`; 0 = the identity). Before schema 3 none of the three exists: raw = published, version 0 |
| `map_calls` | schema 5 live champion entries: `map1` and, for BO3/BO5, `map2`, each with team_a's full-precision raw flat pre-veto probability, method `flat_pre_veto`, and calibration version 0. Held-out evidence favours flat over a guessed veto slot; the value is captured directly from the publish-time engine result rather than reconstructed later from the calibrated ledger series call. The method names a frozen recomputation used by the verifier, so a future method cannot reinterpret old entries. Historical entries have no map calls. |
| `baseline_prob_a` | Elo-only probability for team_a as published (pred `q`). The baseline. |
| `pick` | team_a when the published probability is ≥ 0.5, else team_b (the page's rule) |
| `scoreline` | the published most likely scoreline, from team_a's side |
| `gate_state` | `{"gated": false, "reasons": []}`, reserved for the data-sufficiency gate |
| `state_snapshot` | `{state_day, engine_input, teams: {a, b: {team, vrs, five}}, context: {a, b}}` (ADR-L2) |
| `state_hash`, `input_hash` | sha256 of the canonical snapshot / engine input |
| `outcome` | `{winner, score (team_a side), source_id, date}`, null until scored |
| `scored_at`, `log_loss`, `brier` | written by the scorer only |
| `status` | open, scored, superseded or void. The only transitions are open → scored, superseded or void. |

**Additions to the plan's schema:**
- `match_key`: the identity field.
- `prob_a`: the plan's `probability` read for team_a.
- `baseline_prob_a`: needed for the baseline over the identical set.
- `input_hash`: the model half of the state.

**Deviation from the plan's schema:** `model_version` adds `code` (a content
hash of the model files) to the git sha. The refresh checkout is shallow and
every data commit moves HEAD, so the git sha cannot key idempotency.

## Scoring

The scorer finds an open entry's match again by `match_key`. Once the event
page shows the match finished, the scorer:
1. maps the match to its `matches.json` record with `series_ids.resolve_id`;
2. requires the record's teams and winner to agree with the entry and the
   event page;
3. writes the outcome and the scores.

With `p` the pick's probability and `y` = 1 if the pick won, else 0:
- log loss = −ln(p if y else 1 − p), with p clamped at 1e-15;
- Brier = (p − y)².

A match still unplayed 7 days after its day, or no longer listed and 7 days
past its day, is void.

## Backfill (ADR-L3)

`python ledger/ledger_backfill.py [--dry-run] [--report PATH]`, run by hand
once, in a full clone (`git fetch --unshallow`; a shallow clone is refused).

- **Floor: 2026-01-01** (the owner's decision). Scope: every finished rated
  (S/A) series from the floor on that is an event match on today's event
  pages and resolves to its `data/matches.json` record (`series_ids.resolve_id`).
  The site makes no call for some series: a team in
  `build_viewer.NO_CALL_TEAMS`, or a format other than BO1 / BO3 / BO5.
  These, and series on no event page, are skipped and listed.
- **Published first.** The committed page builds (`out/index.html`, which
  embeds the bundle; 21 commits, 2026-10-16 to 2026-10-21):
  - a build is accepted only when its embedded `data_hash` equals its
    commit's `data/matches.json`;
  - each series takes the call from the last accepted commit made before
    the match started (and built before it), at the page's value
    (`pgsync.pick_fields`);
  - that commit's own build is re-run in a temporary worktree with
    `predict_match` wrapped. The rebuilt call must equal the committed one,
    and exactly one engine input must give it. That input is the snapshot's
    engine input, and `model_version` is the commit's;
  - if no single input can be captured, the series is listed and
    reconstructed instead.

  The published floor is the first accepted build, 2026-10-18 (`77f89a1`);
  the 2026-10-16 build fails the hash check.
- **Reconstructed second.** `build_viewer.predict` (the site's own call) on
  the `Timeline` at the state day (the earlier of the event page's day and
  the series' date), with the event's page and map pool. The result is
  checked against the full-precision engine output.
- **Snapshot.** Every entry carries `ledger_record.snapshot`: engine input,
  VRS standing, active five and context features as of the state day, as
  live entries do.
- **Caveats** (reconstructed only):
  - `matches_known_now`: every reconstructed entry. `data/matches.json` is
    rebuilt from today's Liquipedia;
  - `roster_events_unverified`: the engine input carries stand-in /
    missing-IGL flags from the undated `data/roster_events.json`.
- **Append and score.** Entries are appended published first, then in match
  order, after the existing lines. The existing scorer then closes them
  against today's event pages and `matches.json`, and the reports are
  rewritten.
- **Idempotent.** A series whose match already has a non-superseded entry
  (live or backfilled) gets nothing.

Readers never take line order for match order. Metrics select by the match's
date; the audit orders by match day and start; coverage go-live is the first
live entry; the recorder's publish-time guard compares live entries only.

## Metrics (`data/ledger_metrics.json`)

The report covers scored entries, backfilled ones included, in three windows
by match date, up to the report's day: last 30 days, last 90 days, and all
time.

The report is data only: the site does not show it (the Stats page's Ledger tab,
which read a slimmed copy `rec/<v>/ledger.json`, was removed on 2026-11-10 by the
owner's decision). The refresh still writes it and `ledger/ledger_cc.py` still reads it.

- **origins:** `n_live`, `n_published`, `n_reconstructed`, the window's
  entries by origin.

- **model:** n, accuracy (the pick won), mean log loss, mean Brier, mean
  stated probability.
- **calibration:** 10 buckets of the pick's published probability, each 0.05
  wide over [0.5, 1]. For each bucket: n, stated (mean probability) and
  realized (share won).
- **raw:** `model` and `calibration` again on the RAW probability (before the
  map, ADR-L5), each call's pick being the raw favourite: the calibration
  layer's live effect is the difference from the two lines above.
- **baseline:** pick-the-favourite on the same entries, where the favourite is
  the Elo favourite and its probability is the Elo-only one
  (`baseline_prob_a`). Same metrics; `missing` counts entries without one.
- **live:** `model` and `calibration` of the live entries alone (written by
  the recorder before the match), and their `runs`.
- **runs:** in match order (scheduled start, else the day), the longest run
  of wrong picks and of right picks, and the drawdown: the largest fall of the
  running sum of (won − stated probability), with the matches it spans.
- **market** (`metrics_version` 3, 2026-11-09; null when the refresh could not
  read the market tables, or on a file ledger). Per Polymarket market
  (`series`, `map1`, `map2`) of a scored call's match, from `market_map` /
  `market_prices` (`queries.ledger_market_prices`, read only):
  - the close is each side's last `history` point before the scheduled start
    (Polymarket's, else Faceoff's), the pair normalised to sum to 1 (traded /
    mid prices, no fee);
  - schema-5 live entries use their direct publish-time `map_calls`; older
    schema-3 entries predate map recording and retain
    `predictor.flat_map_prob` of the recorded series probability, labelled
    and counted as `derived` rather than represented as direct calls;
  - the model against the close on the identical set: log loss, Brier,
    calibration of each, by tier;
  - `vs_close`: on the side the call rates above the close, won minus that
    price (points), its total and its worst fall in units, by tier and market
    favourite / underdog;
  - `clv`: on the side the call rates above the price while it stood (each
    side's first point from 15 minutes before `published_at` to 1 hour before
    the start, its history price else its book mid, the pair normalised like
    the close; live and published entries only, a reconstruction has no publish
    time), the closing price minus that price, in points; `beat_share` = the
    close moved to the call; by tier and market favourite / underdog at that
    price.
  `MARKET_RULE` in the report states the same rules.
- **gate:**
  - `gate_field_present` counts entries carrying the field;
  - gated count and share (0 until the gate exists);
  - `would_be`, the model's metrics on gated entries (null while there are
    none).
- **coverage:**
  - `go_live`: the first live entry's day (never a backfilled one);
  - `defects`: by name, every rated `matches.json` series dated after the
    go-live day with no non-superseded entry;
  - `unscored`: series with an entry that is not scored yet;
  - `backfill` (once the ledger has backfilled entries): the floor, and by
    name every rated series from the floor through go-live with no entry.

## Calibration (ADR-L5)

The published probability is `model/calibration.py`'s map of the raw one,
under the version in force when the build started (`data/calibration.json`,
refitted daily by `ledger/ledger_refit.py`). The build stamps that version in
`viewer/ledger-inputs.json`; the recorder recomputes raw from the engine input,
applies that version's map and checks the published value, then stamps all
three fields. A new version supersedes the open entries whose published value
it changes. The verifier recomputes raw from the snapshot, applies the stamped
version's map and compares with the stored published value; every version ever
minted stays in the artifact. Rollback: `CONFIG["calibration_enabled"] = False`.

## Shadow entries (ADR-L6)

A challenger's call is a schema-4 entry with `entry_kind: shadow`, `variant`
`{variant_id, config_hash}` and `shadow_of` (the champion entry whose state
snapshot and `state_hash` it shares). Its model_version config is
`<variant_id>.<hash16>`, `published_at` and `scoreline` are null, and it is
never published. It supersedes only the same variant's open shadow for the
match, and only a later shadow supersedes it. The scorer scores shadow entries
like any other. Nothing else
reads them: in-force, the publish guard, the calibration refit, the headline
metrics, direct map-call recording and the audit skip them explicitly. Live
champion entries are schema 5; historical champion entries remain schema 3.
The comparison is
`ledger/ledger_cc.py`, reported in the metrics' `champion_challenger` section.

## Verification (critical set)

| ID | Test |
|---|---|
| L1 immutability | `tests/test_prediction_ledger.py` `TestL1Immutability` |
| L2 point-in-time purity | `TestL2PointInTime` |
| L3 state purity | `TestL3StatePurity` |
| L4 scoring correctness | `TestL4Scoring` |
| B1 published values | `TestBackfill.test_published_value_is_the_committed_one` (a synthetic git history) |
| B2 reconstruction | `TestBackfill.test_reconstructed_entry_recomputes_from_its_snapshot` |
| B3 chain and growth | `TestBackfill.test_backfill_appends_after_live_lines_and_verifies` |
| B4 idempotency | `TestBackfill.test_rerun_adds_nothing` |
| N1 chain across stores | `TestPostgresStore.test_n1_chain_is_identical_across_stores` (live) |
| N2 rewrites refused | `TestPostgresStore.test_n2_rewrites_fail_by_permission_and_by_trigger` (live) |
| N3 idempotency | `TestPostgresStore.test_n3_rerun_inserts_nothing_and_duplicates_are_refused`, `test_n3_a_call_that_changes_back_is_recorded` (live) |
| N4 checkpoint | `TestPostgresStore.test_n4_checkpoint_round_trip` (live) |
| no fallback | `TestStoreWithoutDatabase` |
| C1 refit leakage | `tests/test_calibration.py` `TestC1Leakage` |
| C2 identity fallback | `TestC2IdentityFallback` |
| C3 gate, both ways | `TestC3Gate` |
| C4 map properties, version round trip | `TestC4MapAndVersions` |

Live tests run with `FACEOFF_PG_TESTS=1` and a `DATABASE_URL`, in a throwaway
schema; CI's `ledger-postgres` job runs them on a `postgres:18` service.
