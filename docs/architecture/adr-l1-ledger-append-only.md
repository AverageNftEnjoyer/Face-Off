# ADR-L1: The prediction ledger is append-only, with no retroactive entries

Status: accepted, 2026-10-22 (Stage 1, Prediction Ledger & Live Scoring).
§3 (no retroactivity) superseded 2026-10-22 by ADR-L3
(`adr-l3-ledger-backfill.md`): historical entries are entered, labelled by
origin. §3's rules still govern the live recorder. §1's storage (one file)
and §2's git-prefix check superseded 2026-10-22 by ADR-L4
(`adr-l4-ledger-store-postgres.md`): the store is the Postgres table
`prediction_ledger`, append-only by permission and trigger, its head
committed as `data/ledger_checkpoint.json`. The semantics of §1, §2 and §4
stand.
Contract: `docs/architecture/prediction-ledger.md`.

## Context

The site publishes a call for every upcoming rated match. Until now, nothing
kept those calls once a match was played. The track record on Stats is a
walk-forward backtest: every call in it was recomputed after the fact from
point-in-time state. That is a sound way to evaluate the model. It is not a
record of what the site actually said before the match.

The Postgres copy (`db/pgsync.py`, table `predictions`) stores live picks, but
it is not a ledger:
- it upserts on (series_id, model_version), so a re-published call
  overwrites the earlier one;
- it holds no state;
- it is optional (no `DATABASE_URL`, no rows).

Later stages (rolling recalibration, champion/challenger, drift alarms) learn
only from scored, forward predictions. Their input must be trustworthy by
construction.

## Decision

1. **One file, appended to, never rewritten:** `data/prediction_ledger.jsonl`.
   - Each line is one canonical JSON object (sorted keys, compact) with
     `seq` and `prev`, where `prev` is the sha256 of the previous line.
   - A prediction is an `entry` line, which is never edited.
   - Later facts about it are new lines: a `status` line (superseded or void)
     or a `score` line (outcome, log loss, Brier).
   - `ledger_store.materialize()` folds them into the record the contract
     describes.
   - A re-published call (the state or the model changed) is a new entry, and
     the old one is marked superseded. Nothing is deleted.

2. **Detection, not trust.** `checks/ledger_verify.py` fails, naming the
   entry, when any of these hold:
   - the chain is broken, or a line is not in canonical form;
   - a hash does not match its snapshot;
   - a probability recomputed from its stored engine input under its stamped
     model differs at full precision;
   - a score does not follow from its probability and outcome;
   - the committed file at `--base` (HEAD) is not a byte prefix of the
     working file.

   The daily refresh runs it after every recording, before the commit.

3. **No retroactivity.** *(Superseded by ADR-L3; kept as the record of the
   original rationale and as the live recorder's rules.)* Go-live is the first entry. Historical matches are
   never entered: backtests stay in `model/backtest.py` and
   `evaluation/walkforward.py`, labelled as simulations. The recorder enters
   a match only when all three hold:
   - the match is unplayed and not yet started at publish time;
   - it is in a live publish: the bundle and its engine inputs come from the
     same build, the build is less than 2 h old, not dated before its own
     data, not in the future, and not older than the newest entry;
   - the published value is reproduced exactly from the stored engine input.

   A replay against past dates records nothing.

4. **Idempotent.** A re-run with the same `(match_key, state_hash,
   model_key)` as the match's open entry writes nothing.

## Consequences

- The file only grows: about 3.8 KB per entry. One match collects an entry
  per state change before it starts, typically 1 to 4. At about 650 rated
  series a year, that is a few MB a year.
- **Superseded entries are not scored.** Scoring uses the entry in force when
  the match started.
- **Older entries can't be recomputed in CI.** An entry stamped with an older
  model can only be recomputed with that model's code. The refresh checks out
  one commit (shallow), so the verify pass counts those entries rather than
  recomputing them; `model_version.git` names the commit.
- **Hand edits are visible.** A hand edit, even a reformat, fails the chain
  check. A correction is a new line, never an edit.
