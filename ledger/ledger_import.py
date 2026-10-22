#!/usr/bin/env python3
"""
ledger_import.py -- the one-off move of the prediction ledger from its file
store to Postgres (ADR-L4): copies the lines of a JSONL ledger, as committed in
git history (data/prediction_ledger.jsonl before the move), into the
prediction_ledger table, line for line.

The file's chain is checked first (ledger_store.read). The table must be empty
or hold an exact prefix of the file (a re-run after an interruption): then the
rest is appended through ledger_store.append, which recomputes each line's seq,
prev and hash. Every line comes out byte-identical to the file's, so the
table's head hash must equal the file's last line hash: that equality is the
proof the chain moved intact, and the import fails without it. A table that
holds anything else is refused, and nothing is written.

Then the reports and data/ledger_checkpoint.json are written
(ledger_refresh.write_reports), and the ledger is ready for the daily refresh.

USAGE (repo root):  python ledger/ledger_import.py --from-git REV | --file PATH [--dry-run]
"""
import argparse
import os
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402
import ledger_contract as LC  # noqa: E402
import ledger_store as LS  # noqa: E402


class ImportRefused(Exception):
    """The import cannot run (source unreadable, the table holds other lines, hashes differ)."""


def source_lines(from_git=None, file=None):
    """The source ledger's lines, chain checked."""
    if file:
        return LS.read(file)
    r = subprocess.run(["git", "show", f"{from_git}:{LC.LEGACY_JSONL}"], cwd=paths.ROOT, capture_output=True,
                       timeout=120)
    if r.returncode:
        raise ImportRefused(f"{LC.LEGACY_JSONL} is not in {from_git} (a full clone is needed: git fetch --unshallow)")
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "ledger.jsonl")
        with open(path, "wb") as f:
            f.write(r.stdout)
        return LS.read(path)


def plan(src, have):
    """The records to append (seq / prev stripped) so the table becomes the source."""
    if len(have) > len(src) or any(LC.canon(a) != LC.canon(b) for a, b in zip(have, src)):
        raise ImportRefused(f"the table holds {len(have)} lines that are not a prefix of the source "
                            f"({len(src)} lines): refusing to mix ledgers")
    return [{k: v for k, v in r.items() if k not in ("seq", "prev")} for r in src[len(have):]]


def run(src, target=LC.LEDGER, dry_run=False):
    """-> report. Raises ImportRefused."""
    have = LS.read(target)
    todo = plan(src, have)
    want = LC.sha256(LC.canon(src[-1])) if src else ""
    rep = {"source_lines": len(src), "already": len(have), "to_add": len(todo), "source_head": want}
    if dry_run:
        return rep
    LS.append(todo, target)
    n, h = LS.head(target)
    rep.update(rows=n, head=h)
    if (n, h) != (len(src), want):
        raise ImportRefused(f"after the import the table has {n} rows, head {h[:12]}; the source has "
                            f"{len(src)}, head {want[:12]}")
    return rep


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.strip().splitlines()[0])
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--from-git", metavar="REV", help=f"read {LC.LEGACY_JSONL} as committed at REV")
    g.add_argument("--file", help="read a JSONL ledger file")
    ap.add_argument("--ledger", default=LC.LEDGER)
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)
    try:
        src = source_lines(a.from_git, a.file)
        rep = run(src, a.ledger, a.dry_run)
        if not a.dry_run:
            import ledger_refresh
            wrote = ledger_refresh.write_reports(a.ledger)
            rep["wrote"] = wrote
    except (ImportRefused, LS.LedgerCorrupt, LS.LedgerUnavailable) as e:
        print(f"::error::ledger import: {e}", file=sys.stderr)
        return 1
    print(f"ledger import: source {rep['source_lines']} lines (head {rep['source_head'][:16]}), "
          f"{rep['already']} already in the table, {rep['to_add']} {'to add (dry run)' if a.dry_run else 'added'}"
          + ("" if a.dry_run else f"; table {rep['rows']} rows, head {rep['head'][:16]}: identical; "
                                   f"wrote {', '.join(rep['wrote']) or 'no report changes'}"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
