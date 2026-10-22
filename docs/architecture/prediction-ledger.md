# Prediction ledger: contract (Stage 1)

Status: frozen 2026-10-22, schema version 1 (`ledger/ledger_contract.py`
`SCHEMA_VERSION`). Decisions are in ADR-L1 (`adr-l1-ledger-append-only.md`)
and ADR-L2 (`adr-l2-state-hash.md`).

The ledger records every call the site publishes for an unplayed rated match,
scores each one once the match is played, and reports live metrics from those
scores. It changes no prediction and nothing the site shows.

## Components

| ID | Module | Does |
|---|---|---|
| S1-C1 | `ledger/ledger_store.py` | Append-only store `data/prediction_ledger.jsonl`: hash-chained lines, `materialize()` to entries, `in_force()` (one open entry per match). |
| S1-C2 | `ledger/ledger_record.py` | Recorder: the build's calls for unplayed, unstarted rated matches → entries (snapshot, recompute check, idempotent, supersede). |
| S1-C3 | `ledger/ledger_score.py` | Scorer: results from `data/matches.json` → score lines (outcome, log loss, Brier); void for cancelled or unlisted matches. |
| S1-C4 | `ledger/ledger_metrics.py` | Metrics report `data/ledger_metrics.json`. |
| S1-C5 | `ledger/ledger_audit.py` | State-delta audit `data/ledger_audit.json` (ADR-L2). |
| — | `ledger/ledger_contract.py` | This contract in code: constants, hashes, `model_version`, `match_key`, scoring rules. |
| — | `checks/ledger_verify.py` | Integrity pass: chain, hashes, immutability recompute, scores, append-only vs git. |
| — | `pipeline/ledger_refresh.py` | The refresh step: record → score → metrics → audit. |

## Where it runs

`build_viewer.predict(keep=...)` keeps a JSON copy of the engine input behind
each unplayed event match's call. `build_bundle.py` writes these next to the
bundle as `viewer/ledger-inputs.json` (gitignored), stamped with the bundle's
`generated_at` and `data_hash`.

`.github/workflows/daily-refresh.yml`, step "Record and score the prediction
ledger", runs after the bundle and site build and before the data commit:

```
python pipeline/ledger_refresh.py && python checks/ledger_verify.py
```

The ledger and its reports are committed with the data. A failure never blocks
the data commit; a final step turns the run red.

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

## Entry (materialized)

| Field | Content |
|---|---|
| `prediction_id` | uuid4 |
| `match_key` | sha256(event slug, sorted teams, stage, ordinal)[:16]. The page's match id is positional and the source id gains the HLTV id later, so neither is stable; the ordinal separates same-stage rematches. |
| `match_ref` | `source_id` (the `matches.json` id resolved at publish time, may be null), `event`, `event_slug`, `tier` (S/A), `stage`, `team_a`, `team_b`, `best_of`, `day`, `start` (scheduled, ISO with offset) |
| `published_at` | the bundle's `generated_at` (UTC) |
| `model_version` | `{code, config, git}`; the key is `code-config` (ADR-L2) |
| `probability` | the pick's win probability for the match's format, at full precision: BO3 `p_a_exact`, BO1 `p_a_bo1_exact`, BO5 `p_a_bo5_exact` |
| `prob_a` | the same for team_a |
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
1. maps the match to its `matches.json` record with `pgsync.resolve_id`;
2. requires the record's teams and winner to agree with the entry and the
   event page;
3. writes the outcome and the scores.

With `p` the pick's probability and `y` = 1 if the pick won, else 0:
- log loss = −ln(p if y else 1 − p), with p clamped at 1e-15;
- Brier = (p − y)².

A match still unplayed 7 days after its day, or no longer listed and 7 days
past its day, is void.

## Metrics (`data/ledger_metrics.json`)

The report covers scored entries in three windows by match date, up to the
report's day: last 30 days, last 90 days, and all time.

- **model:** n, accuracy (the pick won), mean log loss, mean Brier, mean
  stated probability.
- **calibration:** 10 buckets of the pick's probability, each 0.05 wide over
  [0.5, 1]. For each bucket: n, stated (mean probability) and realized (share
  won).
- **baseline:** pick-the-favourite on the same entries, where the favourite is
  the Elo favourite and its probability is the Elo-only one
  (`baseline_prob_a`). Same metrics; `missing` counts entries without one.
- **gate:**
  - `gate_field_present` counts entries carrying the field;
  - gated count and share (0 until the gate exists);
  - `would_be`, the model's metrics on gated entries (null while there are
    none).
- **coverage:**
  - `defects`: by name, every `matches.json` series dated after the go-live
    day (the first entry's day) with no non-superseded entry;
  - `unscored`: series with an entry that is not scored yet.

## Verification (critical set)

| ID | Test |
|---|---|
| L1 immutability | `tests/test_prediction_ledger.py` `TestL1Immutability` |
| L2 point-in-time purity | `TestL2PointInTime` |
| L3 state purity | `TestL3StatePurity` |
| L4 scoring correctness | `TestL4Scoring` |
