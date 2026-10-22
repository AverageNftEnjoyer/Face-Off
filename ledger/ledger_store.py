#!/usr/bin/env python3
"""
ledger_store.py -- S1-C1, the append-only prediction ledger:
data/prediction_ledger.jsonl (ADR-L1, docs/architecture/adr-l1-ledger-append-only.md).

One canonical JSON object per line, never rewritten:
  {"seq": n, "prev": sha256 of line n-1 ("" for line 1), "kind": ..., ...}
  kind "entry"   a published prediction (ledger_contract's ENTRY, status open)
  kind "status"  {prediction_id, status: superseded | void, at, reason, by}
  kind "score"   {prediction_id, outcome, scored_at, log_loss, brier}

An entry is never edited: its status and score are later lines, and
materialize() folds them into the record ledger_contract describes. The hash
chain makes any edit to an earlier line detectable (read() fails naming the
line); append() only ever adds bytes after the existing ones.
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402,F401
import ledger_contract as LC  # noqa: E402


class LedgerCorrupt(Exception):
    """The ledger file fails its chain, its schema or a status rule."""


def _lines(raw):
    return [ln for ln in raw.decode("utf-8").split("\n") if ln]


def read(path=LC.LEDGER_PATH):
    """Every line in order, chain checked. A missing file is an empty ledger."""
    if not os.path.exists(path):
        return []
    with open(path, "rb") as f:
        raw = f.read()
    out, prev = [], ""
    for i, text in enumerate(_lines(raw), 1):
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
        out.append(rec)
        prev = LC.sha256(text)
    return out


def _who(rec):
    return rec.get("prediction_id") or f"seq {rec.get('seq')}"


def append(records, path=LC.LEDGER_PATH):
    """Add records (dicts without seq / prev) after the existing lines. The new
    file is the old bytes plus the new lines, written atomically. -> lines added."""
    if not records:
        return 0
    old = b""
    if os.path.exists(path):
        with open(path, "rb") as f:
            old = f.read()
    have = read(path)
    prev = LC.sha256(LC.canon(have[-1])) if have else ""
    seq = len(have)
    add = []
    for r in records:
        seq += 1
        rec = dict(r, seq=seq, prev=prev)
        text = LC.canon(rec)
        add.append(text)
        prev = LC.sha256(text)
    new = old + ("\n".join(add) + "\n").encode("utf-8")
    assert new.startswith(old)
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "wb") as f:
        f.write(new)
    os.replace(tmp, path)
    return len(add)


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
    """{match_key: the open entry} (one per match: a re-publish supersedes)."""
    out = {}
    for e in entries.values():
        if e["status"] == "open":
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
