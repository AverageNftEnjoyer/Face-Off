# ADR-L4: The prediction ledger's store is Postgres (Neon)

Status: accepted, 2026-10-22, by the owner. Supersedes ADR-L1 §1's "one file"
(the storage engine) and its git-prefix check. ADR-L1's semantics stand:
- one append-only, hash-chained sequence of lines, never rewritten;
- corrections and supersessions are new lines;
- detection by `checks/ledger_verify.py`;
- idempotency on (match_key, state_hash, model_key).

ADR-L2 and ADR-L3 are unchanged. Contract:
`docs/architecture/prediction-ledger.md`, "Store".

## Context

The ledger was `data/prediction_ledger.jsonl`, committed by every refresh, with
its audit `data/ledger_audit.json` (the full state delta of every comparison).
After the backfill, the two held about 75,000 lines, mostly the audit. The
audit file is regenerated whole whenever it changes, so git keeps every copy,
and both files grow for good. Stages 2–5 will query the ledger constantly:
rolling windows, per-team and per-origin slices, challenger scoring. A flat
file is the wrong permanent store for that. The project already runs Neon
Postgres (`db/`).

## Decision

1. **The store is the table `prediction_ledger`** (`db/migrations/0002`).
   - One row per ledger line, holding the canonical line exactly as
     `ledger_store` writes it, plus `seq`, `prev_hash` and `entry_hash`. The
     chain is the same one a file of those lines has: the same `canon`, the
     same sha256.
   - Every other column is generated from the line, so a queried column can
     never disagree with the hashed text.
   - `supersedes` is the one column that is not in the line. Being outside
     the hash, it changes nothing that `ledger_verify` recomputes.
2. **Append-only, enforced by the database, twice:**
   - **Permission:** the pipeline writes as `faceoff_ledger_writer`, a
     no-login role with INSERT and SELECT on the table only. The connecting
     role switches to it with `SET LOCAL ROLE` for each append, so no second
     secret is needed.
   - **Triggers:** every role's UPDATE, DELETE and TRUNCATE are refused, and
     each insert must extend the chain (seq = head + 1, prev_hash = the head's
     entry_hash, entry_hash = sha256(line)).
3. **Idempotency key:** a unique index on (match_key, state_hash, model_key,
   supersedes) over entries.
   - A re-run inserts nothing, and a raw duplicate is refused.
   - A call that changes and later changes back is still recorded, because
     it replaces a different entry.
4. **Checkpoints keep the git-verifiable property.**
   - Each refresh, and the bootstrap, writes `data/ledger_checkpoint.json`
     `{row_count, head_entry_hash, computed_at}`, committed with the data.
   - The verifier holds the table to it: the working checkpoint must be the
     head, and HEAD's committed checkpoint must still be a row of the table.
   - The refresh refuses to append when the table does not hold the
     committed checkpoint, which catches a wrong, reset or rewritten database.
5. **No file fallback.** A missing `DATABASE_URL`, a missing driver or an
   unreachable database fails the ledger step loudly. The step never blocks
   the data commit (as before), and the run goes red.
6. **The audit's detail moves to the table `ledger_audit_steps`**, rebuilt
   from the ledger each refresh. `data/ledger_audit.json` keeps only the
   summary: counts, classes, flags with their dispositions.
   `data/ledger_metrics.json` is unchanged. Neither is read by the site.
7. **Bootstrap by import, not re-run.** The backfill had already been run and
   verified as a file (`2fc585a`). `ledger/ledger_import.py`, run by the
   "Ledger bootstrap" workflow, copies those lines into the table and fails
   unless the table's head hash equals the file's last line hash. The file is
   then removed from the tree; it stays in git history.

## Consequences

- **The ledger is the exception to "the JSON files stay authoritative"**
  (`docs/database/postgres-migration.md`). For the ledger the database is the record,
  and git holds its checkpoint.
- **A clone without the secret cannot read the ledger.** Tests use JSONL
  fixtures through the same store interface. The live tests (N1–N4) run
  against a throwaway Postgres service in CI.
- **The table owner can still disable the triggers.** A rewrite then needs a
  deliberate `ALTER TABLE`. The verifier fails while a trigger is disabled or
  the writer role has extra privileges. A rewrite of committed rows also
  breaks the checkpoint check.
- **Storage:** about 6.5 MB for the 861-entry backfill (the line plus its
  generated JSONB columns), well inside Neon's free tier.
