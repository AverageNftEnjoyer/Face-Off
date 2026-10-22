#!/usr/bin/env python3
"""
ledger_refresh.py -- the prediction ledger's refresh step, run by both refresh
workflows right after the bundle they publish is built
(docs/architecture/prediction-ledger.md):

  1. record   ledger_record: the build's calls for unplayed rated matches (S1-C2)
  2. score    ledger_score: results from data/matches.json close open entries (S1-C3)
  3. metrics  ledger_metrics -> data/ledger_metrics.json (S1-C4)
  4. audit    ledger_audit -> data/ledger_audit.json (S1-C5)

Appends to data/prediction_ledger.jsonl only; the reports are rewritten only
when they change. Changes no prediction and nothing the site shows.
Exit 1 when a call could not be recorded (its published value does not follow
from its engine input) or a result disagrees with its event page; a build
that is not a live publish records nothing and only warns.

USAGE (repo root):  python pipeline/ledger_refresh.py [--bundle PATH] [--ledger PATH] [--metrics PATH] [--audit PATH]
"""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402
import ledger_audit as LA  # noqa: E402
import ledger_contract as LC  # noqa: E402
import ledger_metrics as LM  # noqa: E402
import ledger_record as LR  # noqa: E402
import ledger_score as LSC  # noqa: E402
import ledger_store as LS  # noqa: E402


def run(bundle_path, ledger=LC.LEDGER_PATH, metrics=LC.METRICS_PATH, audit=LC.AUDIT_PATH):
    """-> (problems, summary line)."""
    import backtest as bt
    import pgsync
    with open(bundle_path, encoding="utf-8") as f:
        bundle = json.load(f)
    inputs = LR.load_inputs(bundle_path)
    index = pgsync.series_index()
    recs, rrep = LR.record(bundle, inputs, LS.read(ledger), index=index)
    if rrep["refused"]:
        print(f"::warning::prediction ledger: nothing recorded: {rrep['refused']}")
    LS.append(recs, ledger)
    srecs, srep = LSC.score(LS.read(ledger), bundle, bt.load_matches(), index=index)
    LS.append(srecs, ledger)
    entries = LS.materialize(LS.read(ledger))
    wrote = []
    if entries:
        if LS.write_json(LM.report(entries, bt.load_matches()), metrics):
            wrote.append(os.path.basename(metrics))
        if LS.write_json(LA.audit(entries, LA.load_dispositions()), audit):
            wrote.append(os.path.basename(audit))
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
    ap.add_argument("--ledger", default=LC.LEDGER_PATH)
    ap.add_argument("--metrics", default=LC.METRICS_PATH)
    ap.add_argument("--audit", default=LC.AUDIT_PATH)
    a = ap.parse_args(argv)
    bad, summary = run(a.bundle, a.ledger, a.metrics, a.audit)
    for b in bad:
        print(f"::error::prediction ledger: {b}", file=sys.stderr)
    print(summary)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
