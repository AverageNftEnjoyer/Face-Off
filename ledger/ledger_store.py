#!/usr/bin/env python3
"""
ledger_store.py -- S1-C1, the append-only prediction ledger (ADR-L1; the store
is Postgres since ADR-L4, docs/architecture/adr-l4-ledger-store-postgres.md).

One canonical JSON line per record, never rewritten:
  {"seq": n, "prev": sha256 of line n-1 ("" for line 1), "kind": ..., ...}
  kind "entry"   a published prediction (ledger_contract's ENTRY, status open)
  kind "status"  {prediction_id, status: superseded | void, at, reason, by}
  kind "score"   {prediction_id, outcome, scored_at, log_loss, brier}

An entry is never edited: its status and score are later lines, and
materialize() folds them into the record ledger_contract describes. The hash
chain makes any edit to an earlier line detectable (read() fails naming the
line); append() only ever adds lines after the existing ones.

Where the lines live is the `target` every function takes:
  LC.LEDGER ("postgres", the default everywhere)  the prediction_ledger table
      (db/migrations/0002): each row holds the canonical line, its seq, prev_hash
      and entry_hash, the same chain as a file of those lines. Appends run as
      the INSERT / SELECT-only writer role; triggers refuse every rewrite.
      No DATABASE_URL (or no driver, or no connection) raises LedgerUnavailable:
      there is no file fallback.
  a file path  a JSONL file of the same lines (test fixtures, the one-off
      import's source).
"""
import json
import os
import sys
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402,F401
import ledger_contract as LC  # noqa: E402


class LedgerCorrupt(Exception):
    """The ledger fails its chain, its schema or a status rule."""


class LedgerConflict(Exception):
    """Another writer appended after the lines this writer decided from (append's `after`): nothing
    was written; read the ledger again and decide again (docs/security/11-race-condition.md)."""


class LedgerUnavailable(Exception):
    """The ledger's database cannot be reached (unset DATABASE_URL, no driver,
    network, auth). Never answered with a file."""


def is_db(target):
    return target == LC.LEDGER


_CONN = {}


def _conn():
    """One migrated connection per (database, schema) for this process."""
    import migrate
    import pgconn
    if not pgconn.configured():
        raise LedgerUnavailable("DATABASE_URL is not set: the prediction ledger lives in Postgres (ADR-L4), "
                                "there is no file fallback")
    key = (pgconn.database_url(), pgconn.schema_name())
    c = _CONN.get(key)
    if c is not None and not c.closed:
        return c
    try:
        c = pgconn.connect()
        migrate.ensure(c)             # checks production, migrates a test schema (db/migrate.py)
    except pgconn.DBUnavailable as e:
        raise LedgerUnavailable(f"prediction ledger database unavailable: {e}") from None
    _CONN[key] = c
    return c


def _q(fn, *args):
    """Run one queries.* read on the cached connection, ending its transaction."""
    c = _conn()
    try:
        out = fn(*args, c)
        c.commit()
        return out
    except Exception:
        c.rollback()
        raise


def _check(texts, stored=None):
    """Parse and chain-check canonical lines -> records. `stored`: the
    (seq, prev_hash, entry_hash) the database holds beside each line."""
    out, prev = [], ""
    for i, text in enumerate(texts, 1):
        try:
            rec = json.loads(text)
        except ValueError as e:
            raise LedgerCorrupt(f"line {i}: not JSON ({e})")
        if rec.get("seq") != i:
            raise LedgerCorrupt(f"line {i}: seq {rec.get('seq')!r}, expected {i}")
        if rec.get("prev") != prev:
            raise LedgerCorrupt(f"line {i} ({_who(rec)}): chain broken, line {i - 1} was changed or removed")
        if LC.canon(rec) != text:
            raise LedgerCorrupt(f"line {i} ({_who(rec)}): not in canonical form (edited by hand?)")
        if rec.get("kind") not in LC.KINDS:
            raise LedgerCorrupt(f"line {i}: unknown kind {rec.get('kind')!r}")
        h = LC.sha256(text)
        if stored is not None and tuple(stored[i - 1]) != (i, prev, h):
            raise LedgerCorrupt(f"row {i} ({_who(rec)}): stored seq / prev_hash / entry_hash disagree with its line")
        out.append(rec)
        prev = h
    return out


def read(target=LC.LEDGER):
    """Every line in order, chain checked. A missing file / an empty table is an empty ledger."""
    if is_db(target):
        import queries
        rows = _q(queries.ledger_rows)
        return _check([r[3] for r in rows], [r[:3] for r in rows])
    if not os.path.exists(target):
        return []
    with open(target, "rb") as f:
        raw = f.read()
    return _check([ln for ln in raw.decode("utf-8").split("\n") if ln])


def _who(rec):
    return rec.get("prediction_id") or f"seq {rec.get('seq')}"


def _chain(records, seq, prev):
    """[(seq, prev, hash, text)] for records (dicts without seq / prev) after a head."""
    out = []
    for r in records:
        seq += 1
        text = LC.canon(dict(r, seq=seq, prev=prev))
        h = LC.sha256(text)
        out.append((seq, prev, h, text))
        prev = h
    return out


def _tip(lines):
    """(line count, last line's hash or '') of lines as read()."""
    return len(lines), (LC.sha256(LC.canon(lines[-1])) if lines else "")


def append(records, target=LC.LEDGER, after=None):
    """Add records (dicts without seq / prev) after the existing lines. -> lines added.
    Database: one transaction as the writer role, under the append lock; each
    entry a status line in the same batch supersedes gets that line's id as its
    `supersedes` (the idempotency key's last part, not in the hashed line).
    `after`: the lines (as read()) the records were decided from; when the ledger no
    longer ends where they did (another writer appended meanwhile), nothing is written
    and LedgerConflict is raised, checked under the lock (docs/security/11)."""
    if not records:
        return 0
    if is_db(target):
        import queries
        c = _conn()
        try:
            seq, prev = queries.ledger_begin_append(c)
            if after is not None and (seq, prev) != _tip(after):
                raise LedgerConflict(f"the ledger moved from line {len(after)} to {seq} after it was read")
            replaced = {r["by"]: r["prediction_id"] for r in records
                        if r.get("kind") == "status" and r.get("status") == "superseded" and r.get("by")}
            rows = [(s, p, h, t, replaced.get(r.get("prediction_id")) if r.get("kind") == "entry" else None)
                    for (s, p, h, t), r in zip(_chain(records, seq, prev), records)]
            queries.ledger_insert(c, rows)
            c.commit()
        except Exception:
            c.rollback()
            raise
        return len(rows)
    old = b""
    if os.path.exists(target):
        with open(target, "rb") as f:
            old = f.read()
    have = read(target)
    if after is not None and _tip(have) != _tip(after):
        raise LedgerConflict(f"the ledger moved from line {len(after)} to {len(have)} after it was read")
    prev = LC.sha256(LC.canon(have[-1])) if have else ""
    add = [t for _, _, _, t in _chain(records, len(have), prev)]
    new = old + ("\n".join(add) + "\n").encode("utf-8")
    assert new.startswith(old)
    os.makedirs(os.path.dirname(os.path.abspath(target)), exist_ok=True)
    tmp = target + ".tmp"
    with open(tmp, "wb") as f:
        f.write(new)
    os.replace(tmp, target)
    return len(add)


def head(target=LC.LEDGER):
    """(line count, the last line's hash or '')."""
    if is_db(target):
        import queries
        return _q(queries.ledger_head)
    lines = read(target)
    return len(lines), (LC.sha256(LC.canon(lines[-1])) if lines else "")


def hash_at(seq, target=LC.LEDGER):
    """The hash of line `seq`, or None when the ledger is shorter."""
    if is_db(target):
        import queries
        return _q(queries.ledger_hash_at, seq)
    lines = read(target)
    return LC.sha256(LC.canon(lines[seq - 1])) if 1 <= seq <= len(lines) else None


def guards(target=LC.LEDGER):
    """The database's append-only guards (queries.ledger_guards); None for a file."""
    if not is_db(target):
        return None
    import queries
    return _q(queries.ledger_guards)


def write_audit_steps(rows, target=LC.LEDGER):
    """Replace the audit's comparison rows (database only) -> rows written, or None for a file."""
    if not is_db(target):
        return None
    import queries
    c = _conn()
    try:
        n = queries.ledger_write_audit_steps(rows, c)
        c.commit()
    except Exception:
        c.rollback()
        raise
    return n


def write_checkpoint(target=LC.LEDGER, path=LC.CHECKPOINT_PATH, now=None):
    """data/ledger_checkpoint.json = {row_count, head_entry_hash, computed_at},
    rewritten only when the head moved (computed_at is when it moved). -> the doc."""
    n, h = head(target)
    old = read_checkpoint(path)
    if old and (old.get("row_count"), old.get("head_entry_hash")) == (n, h):
        return old
    doc = {"row_count": n, "head_entry_hash": h,
           "computed_at": (now or datetime.now(timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ")}
    write_json(doc, path)
    return doc


def read_checkpoint(path=LC.CHECKPOINT_PATH):
    if not os.path.exists(path):
        return None
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def materialize(lines):
    """{prediction_id: entry} with status, outcome and scores folded in, in
    ledger order. Raises LedgerCorrupt on an unknown id or a status change the
    contract does not allow."""
    entries = {}
    for rec in lines:
        kind, pid = rec["kind"], rec.get("prediction_id")
        if kind == "entry":
            if pid in entries:
                raise LedgerCorrupt(f"line {rec['seq']}: prediction {pid} entered twice")
            e = {k: v for k, v in rec.items() if k not in ("seq", "prev", "kind")}
            e.update(status="open", outcome=None, scored_at=None, log_loss=None, brier=None, seq=rec["seq"])
            entries[pid] = e
            continue
        if pid not in entries:
            raise LedgerCorrupt(f"line {rec['seq']}: {kind} for unknown prediction {pid}")
        e = entries[pid]
        to = "scored" if kind == "score" else rec.get("status")
        if to not in LC.TRANSITIONS.get(e["status"], ()):
            raise LedgerCorrupt(f"line {rec['seq']}: prediction {pid} cannot go {e['status']} -> {to}")
        e["status"] = to
        if kind == "score":
            e.update(outcome=rec["outcome"], scored_at=rec["scored_at"], log_loss=rec["log_loss"], brier=rec["brier"])
        else:
            e.update(status_at=rec.get("at"), status_reason=rec.get("reason"), superseded_by=rec.get("by"))
    return entries


def in_force(entries):
    """{match_key: the champion's open entry} (one per match: a re-publish
    supersedes). Shadow entries (ADR-L6) are never in force: a challenger's
    open entries are ledger_cc.open_shadows."""
    out = {}
    for e in entries.values():
        if e["status"] == "open" and not LC.is_shadow(e):
            if e["match_key"] in out:
                raise LedgerCorrupt(f"two open entries for match {e['match_key']}: "
                                    f"{out[e['match_key']]['prediction_id']}, {e['prediction_id']}")
            out[e["match_key"]] = e
    return out


def write_json(doc, path):
    """Write a report (indented, sorted keys) only when its content differs, so an
    unchanged refresh makes no commit. -> True when written."""
    text = json.dumps(doc, indent=1, sort_keys=True, ensure_ascii=False) + "\n"
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            if f.read() == text:
                return False
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    return True
