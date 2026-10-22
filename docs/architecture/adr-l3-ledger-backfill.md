# ADR-L3: Historical backfill of the prediction ledger, labelled by origin

Status: accepted, 2026-10-22, by the owner. Supersedes ADR-L1 §3 ("No
retroactivity"). ADR-L1 §1, §2 and §4 (one append-only, hash-chained file,
detection by `checks/ledger_verify.py`, idempotency) still hold.
Contract: `docs/architecture/prediction-ledger.md`, "Backfill".

## Context

ADR-L1 §3 kept historical matches out of the ledger. Its reasons:
- the ledger should be a record of what the site said before a match;
- a walk-forward backtest recomputes calls after the fact, which is sound as
  evaluation but is not that record;
- later stages should learn only from scored forward predictions, whose
  input is trustworthy by construction.

Stages 2–5 (recalibration, champion/challenger, forward features, continuous
operation) need a training baseline from day one. A forward-only ledger would
start empty and take months to fill, although the site has published calls
all season and the rated history is in the repository.

The repository holds fewer published calls than first assumed. The refresh
workflows commit the data the site is built from, not the bundle or the page
(both gitignored). The only committed copies of published calls are the
local preview builds `out/index.html`, committed with 21 code commits from
2026-10-16 to 2026-10-21 and removed in `2a6b88b`.

## Decision

1. **Historical entries are entered into the main ledger,** in one dedicated
   backfill pass (`ledger/ledger_backfill.py`), appended after the existing
   lines. No line is edited or reordered; the chain extends from its head.
2. **Every entry carries an `origin`:**
   - `live`: the daily refresh's recorder (ADR-L1 §3's rules still govern it);
   - `published`: the call on a committed page, taken from the last commit
     made before the match started. A build counts only when its embedded
     `data_hash` equals its own commit's `data/matches.json`. Its engine input
     is captured by re-running that commit's own build, and that build must
     give the committed call. `source` names the commit; `model_version` is
     that commit's model;
   - `reconstructed`: the current model over the point-in-time input of the
     match day (the same `build_viewer.predict` call the site makes for an
     unplayed match). `source` names the model_version and the input_hash;
     `published_at` is null.
   No third source: a series with neither is skipped and listed.
3. **Floor: 2026-01-01** (the owner's decision). Every finished rated series
   from that day on is entered. Published values cover only the window of the
   committed pages; everything else is reconstructed.
4. **Known point-in-time caveats are recorded on the entry, not hidden**
   (`pit_caveats`, `ledger_contract.PIT_CAVEATS`). Only reconstructed entries
   carry them: a published call's inputs are, by construction, what the site
   knew then.
   - `matches_known_now` (every reconstructed entry): `data/matches.json` is
     rebuilt from today's Liquipedia, so the results before the match day are
     as known now. Late additions and corrections are included.
   - `roster_events_unverified` (reconstructed entries whose engine input
     carries stand-in / missing-IGL flags): `data/roster_events.json` is an
     undated present-day scrape that cannot be tested point-in-time
     (`evaluation/leakage_check.py`, "NOT COVERED"). The flags stay in the
     input, because reconstructing without them would reconstruct a model
     that does not exist.
   The learning stages can weight or exclude caveated entries deliberately.
5. **Readers never assume line order is match order.**
   - Metrics select by the match's date.
   - The audit orders a pairing by match day and start.
   - Coverage go-live is the first *live* entry's day.
   - The recorder's publish-time guard compares live entries only.
6. **Scoring is unchanged.** The existing scorer closes backfilled entries
   against today's event pages and `matches.json`, and the winner must agree
   with the event page, as for live entries.
7. **Idempotent.** A series whose match already has a non-superseded entry
   (live or backfilled) gets nothing. A re-run adds zero lines.

## Consequences

- The ledger holds about 860 scored entries from its first commit. The
  headline windows cover them, and each window reports `n_live`,
  `n_published` and `n_reconstructed`.
- **Reconstructed entries can be recomputed.** They are stamped with the
  model they were reconstructed under, so `checks/ledger_verify.py`
  recomputes them while that model is current.
- **Published entries are checked against git.** They are stamped with an
  older model, so the verifier checks each one against its cited commit's
  page whenever that commit is in the clone. In a shallow clone (the refresh
  checkout) the check is skipped with a note.
- A model change after the backfill leaves the reconstructed entries under
  the model they were made with. A new baseline under a new model would be a
  new, separately labelled pass (not built).
- The backfill needs the full git history (`git fetch --unshallow`) and
  minutes per captured commit. It is run by hand, never by a workflow.
