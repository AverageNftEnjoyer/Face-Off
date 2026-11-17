#!/usr/bin/env python3
"""
ledger_refresh.py -- the prediction ledger's refresh step, run by the daily
refresh workflow (daily-refresh.yml; the live refresh does not record) right
after the bundle it publishes is built (docs/architecture/prediction-ledger.md);
the shadow runner (ledger/ledger_cc.py shadow, ADR-L6), the calibration refit
(ledger/ledger_refit.py, ADR-L5) and the promotion controller (ledger_cc.py
control) are the workflow's next steps:

  1. record   ledger_record: the build's calls for unplayed rated matches (S1-C2)
  2. score    ledger_score: results from data/matches.json close open entries (S1-C3)
  3. metrics  ledger_metrics -> data/ledger_metrics.json (S1-C4), with the
              champion / challenger comparison section (ledger_cc.section, S3-C3)
  4. audit    ledger_audit -> data/ledger_audit.json (the summary) and the
              Postgres table ledger_audit_steps (every comparison) (S1-C5)
  5. checkpoint  data/ledger_checkpoint.json: the table's row count and head hash,
              committed with the data (checks/ledger_verify.py holds the table to it)

The ledger is the Postgres table prediction_ledger (ADR-L4): DATABASE_URL is
required, and without it (or without a reachable database) the step fails;
it never writes a file instead. It also refuses to run before the ledger is
bootstrapped (no data/ledger_checkpoint.json yet; the one-off bootstrap, ledger/ledger_import.py
and the "Ledger bootstrap" workflow, ran on 2026-10-22 and was retired on 2026-11-16: restore both from
git history to bootstrap a new database). Appends only; the reports are rewritten
only when they change. Changes no prediction and nothing the site shows.
Exit 1 when a call could not be recorded (its published value does not follow
from its engine input), a result disagrees with its event page, or the
database is unavailable; a build that is not a live publish records nothing
and only warns.

USAGE (repo root):  python pipeline/ledger_refresh.py [--bundle PATH] [--ledger postgres|PATH] [--metrics PATH] [--audit PATH]
"""
import argparse
import json
import os
import sys
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402
import ledger_audit as LA  # noqa: E402
import ledger_contract as LC  # noqa: E402
import ledger_metrics as LM  # noqa: E402
import ledger_record as LR  # noqa: E402
import ledger_score as LSC  # noqa: E402
import ledger_store as LS  # noqa: E402


def write_reports(ledger=LC.LEDGER, metrics=LC.METRICS_PATH, audit=LC.AUDIT_PATH, checkpoint=LC.CHECKPOINT_PATH):
    """Metrics, the audit (summary file + table rows) and the checkpoint from the
    ledger as it stands -> names of the files rewritten."""
    import backtest as bt
    import ledger_cc as CCX
    entries = LS.materialize(LS.read(ledger))
    wrote = []
    if entries:
        doc = LM.report(entries, bt.load_matches(), prices=market_prices(entries, ledger))
        reg, pointer, decisions = CCX.read_state(log=lambda *_: None)
        doc["champion_challenger"] = CCX.section(entries, reg, pointer, decisions, datetime.now(timezone.utc))
        if LS.write_json(doc, metrics):
            wrote.append(os.path.basename(metrics))
        doc = LA.audit(entries, LA.load_dispositions())
        if LS.write_json(LA.summary(doc), audit):
            wrote.append(os.path.basename(audit))
        LS.write_audit_steps(LA.step_rows(doc), ledger)
    if LS.is_db(ledger):
        before = LS.read_checkpoint(checkpoint)
        if LS.write_checkpoint(ledger, checkpoint) != before:
            wrote.append(os.path.basename(checkpoint))
    return wrote


def market_prices(entries, ledger=LC.LEDGER):
    """Polymarket's closing (and while-the-call-stood) prices for the scored calls, read from the
    market tables (db/queries.ledger_market_prices) for the metrics' market section. None on a file
    ledger, or when the read fails (a warning; the rest of the report is written as before)."""
    if not LS.is_db(ledger):
        return None
    try:
        import queries
        return queries.ledger_market_prices(LM.market_calls(entries))
    except Exception as e:   # the market section is a benchmark: its failure never blocks the ledger step
        print(f"::warning::prediction ledger: market prices unavailable, the metrics' market section is null: "
              f"{type(e).__name__}: {e}")
        return None


def checkpoint_problem(ledger=LC.LEDGER, checkpoint=LC.CHECKPOINT_PATH):
    """Why the database may not be appended to (None when it may): no checkpoint
    yet (not bootstrapped), or the table no longer holds the checkpoint's head
    (a different, reset or rewritten database)."""
    cp = LS.read_checkpoint(checkpoint)
    if cp is None:
        return (f"the ledger is not bootstrapped: no {os.path.basename(checkpoint)} (the bootstrap, "
                "ledger/ledger_import.py + the Ledger bootstrap workflow, was retired 2026-11-16: restore it from git)")
    n, _ = LS.head(ledger)
    if n < cp["row_count"] or LS.hash_at(cp["row_count"], ledger) != cp["head_entry_hash"]:
        return (f"the database does not hold the committed checkpoint (row {cp['row_count']}, "
                f"{cp['head_entry_hash'][:12]}); it has {n} rows: wrong, reset or rewritten database")
    return None


def append_fresh(ledger, decide):
    """Read the ledger, decide the records from it (`decide(lines) -> (records, report)`) and append
    them only if no other writer appended meanwhile; on such a conflict read and decide once more
    (docs/security/11-race-condition.md). -> the report of the attempt that was written."""
    for attempt in (1, 2):
        lines = LS.read(ledger)
        recs, rep = decide(lines)
        try:
            LS.append(recs, ledger, after=lines)
            return rep
        except LS.LedgerConflict as e:
            if attempt == 2:
                raise
            print(f"::warning::prediction ledger: {e}; reading again")


def run(bundle_path, ledger=LC.LEDGER, metrics=LC.METRICS_PATH, audit=LC.AUDIT_PATH, checkpoint=LC.CHECKPOINT_PATH):
    """-> (problems, summary line)."""
    import backtest as bt
    import champion as CH
    import series_ids
    CH.apply_in_force()   # the recorder recomputes each call under the config the build published with (ADR-L6)
    if LS.is_db(ledger):
        why = checkpoint_problem(ledger, checkpoint)
        if why:
            return [why], "prediction ledger: nothing done"
    with open(bundle_path, encoding="utf-8") as f:
        bundle = json.load(f)
    inputs = LR.load_inputs(bundle_path)
    index = series_ids.series_index()
    rrep = append_fresh(ledger, lambda lines: LR.record(bundle, inputs, lines, index=index))
    if rrep["refused"]:
        print(f"::warning::prediction ledger: nothing recorded: {rrep['refused']}")
    matches = bt.load_matches()
    srep = append_fresh(ledger, lambda lines: LSC.score(lines, bundle, matches, index=index))
    wrote = write_reports(ledger, metrics, audit, checkpoint)
    entries = LS.materialize(LS.read(ledger))
    for x in rrep["recorded"]:
        print(f"  recorded  {x}")
    for x in srep["scored"]:
        print(f"  scored    {x}")
    for x in srep["voided"]:
        print(f"  void      {x}")
    summary = (f"prediction ledger: {len(rrep['recorded'])} recorded ({rrep['superseded']} superseding), "
               f"{rrep['unchanged']} unchanged, {len(srep['scored'])} scored, {len(srep['voided'])} void, "
               f"{len(srep['pending'])} open; skipped {rrep['skipped'] or 'none'}; "
               f"{len(entries)} predictions in the ledger; wrote {', '.join(wrote) or 'no report changes'}")
    return rrep["errors"] + srep["errors"], summary


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.strip().splitlines()[0])
    ap.add_argument("--bundle", default=os.path.join(paths.VIEWER, "data-bundle.json"))
    ap.add_argument("--ledger", default=LC.LEDGER, help="postgres (default) or a JSONL file (fixtures)")
    ap.add_argument("--metrics", default=LC.METRICS_PATH)
    ap.add_argument("--audit", default=LC.AUDIT_PATH)
    a = ap.parse_args(argv)
    try:
        bad, summary = run(a.bundle, a.ledger, a.metrics, a.audit)
    except LS.LedgerUnavailable as e:
        print(f"::error::prediction ledger: {e}", file=sys.stderr)
        return 1
    for b in bad:
        print(f"::error::prediction ledger: {b}", file=sys.stderr)
    print(summary)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
