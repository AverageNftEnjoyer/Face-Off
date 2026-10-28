#!/usr/bin/env python3
"""
datasync.py -- keep data/ (the working copy) and Neon's data_files (the record) in step.

  python db/datasync.py pull [--build]       # download what changed in the database
  python db/datasync.py push [--only P ...]  # upload what this run changed (compare and set)
  python db/datasync.py status               # what differs, both ways; changes nothing
  python db/datasync.py local                # what changed here since the last sync (no database)
  python db/datasync.py import [--from-git REV] [--force-overwrite]   # one-time: the files as git last held them (refused on a non-empty database without the flag)
  python db/datasync.py archive FILE ...     # keep a local research report under archive/, then remove it

pull: every managed file whose sha256 differs from the working copy is downloaded; with
--build the page cache (raw/pages/, read on demand by a build: FACEOFF_DATA_STORE=neon)
and the archive are skipped. A file the database no longer has is removed locally when it
is unchanged since the last sync.

push: a file is written only when it differs from the database, naming the sha256 this
working copy last synced (compare and set): a file another run changed meanwhile is a
conflict: that file is skipped and named, the rest is written (exit 3). Files deleted
locally since the last sync are deleted. A conflict found while writing rolls the whole
push back (exit 2). --only limits the push to path prefixes (the notes workflow pushes
only its notes_* files). With GITHUB_OUTPUT set, writes `changed=true|false`.

import: writes every managed file unconditionally (the cut-over from git; db/migrate.py
first). --from-git REV takes the files from a commit instead of the working copy.

Needs DATABASE_URL and psycopg (requirements.txt); exits 1 without them.
"""
import argparse
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402  (puts every code folder on sys.path)

import datastore as DS  # noqa: E402
import pgconn  # noqa: E402
import queries  # noqa: E402

BATCH = 200   # files per download query


def _by():
    run = os.environ.get("GITHUB_RUN_ID")
    wf = os.environ.get("GITHUB_WORKFLOW")
    return f"{wf} #{run}" if run else os.environ.get("FACEOFF_DATA_BY", "local")


def _mb(n):
    return f"{n / 1048576:.1f} MB"


def _in_scope(p, build):
    if p.startswith(DS.ARCHIVE):
        return False
    return not (build and p.startswith(DS.BUILD_SKIP))


def pull(build=False, reset=False, conn=None):
    remote = queries.data_index(conn=conn)
    local = DS.scan()
    state = DS.load_state()
    want = {p: v[0] for p, v in remote.items() if DS.managed(p) and _in_scope(p, build)}
    todo = sorted(p for p, h in want.items() if local.get(p) != h)
    # a file edited here since the last sync is never overwritten (push it first), unless --reset
    kept = [] if reset else [p for p in todo if p in local and p in state and local[p] != state[p]]
    for p in kept:
        print(f"::warning::datasync pull: {p} was changed here and in the database; kept this copy", file=sys.stderr)
    todo = [p for p in todo if p not in kept]
    got_bytes = 0
    for i in range(0, len(todo), BATCH):
        got = queries.data_get(todo[i:i + BATCH], conn=conn)
        for p, (h, body) in got.items():
            data = DS.unpack(body, h)
            DS.write_local(p, data)
            got_bytes += len(body)
    gone = [p for p in state if p not in remote and _in_scope(p, build) and (reset or local.get(p) == state[p])]
    if reset:   # files the database never had (an unpublished run's output) go too
        gone += [p for p in local if p not in remote and p not in state and _in_scope(p, build)]
    for p in gone:
        if os.path.exists(DS.local(p)):
            os.remove(DS.local(p))
    entries = {p: v for p, v in DS._entries().items() if p not in gone}
    entries.update({p: (h, remote[p][2]) for p, h in want.items() if p not in kept})
    DS.save_state(entries)
    print(f"datasync pull: {len(want)} files in scope, {len(todo)} downloaded ({_mb(got_bytes)} compressed), "
          f"{len(gone)} removed locally")
    return len(todo)


def derive():
    """Rewrite the files derived from others before they are pushed: the page cache's title
    index (collectors/lpfetch.py INDEX_FILE), so a build reads only the pages it needs."""
    import lpfetch
    if os.path.isdir(lpfetch.CACHE) and os.listdir(lpfetch.CACHE):
        lpfetch.write_index()


def plan(only=None):
    """(writes [(path, expected, sha, size, body)], deletes [(path, expected)], conflicts [str])."""
    remote = {p: v[0] for p, v in queries.data_index().items()}
    local = DS.scan()
    state = DS.load_state()
    ok = (lambda p: any(p.startswith(o) for o in only)) if only else (lambda p: True)
    writes, deletes, conflicts = [], [], []
    for p, h in sorted(local.items()):
        if not ok(p) or remote.get(p) == h:
            continue
        expected = state.get(p)
        if expected != remote.get(p):
            conflicts.append(f"{p}: the database has {(remote.get(p) or 'no file')[:12]}, "
                             f"this copy was synced at {(expected or 'nothing')[:12]}")
            continue
        with open(DS.local(p), "rb") as f:
            data = DS.norm(p, f.read())
        writes.append((p, expected, h, len(data), DS.pack(data)))
    for p, h in sorted(state.items()):
        if ok(p) and p not in local and p in remote:
            if remote[p] == h:
                deletes.append((p, h))
            else:
                conflicts.append(f"{p}: deleted here but changed in the database")
    return writes, deletes, conflicts


def push(only=None, dry_run=False):
    """(exit code, changed): 0 all written, 3 written except the conflicting files (each
    named; another run changed them since this copy synced: it keeps its version), 2 a
    conflict while writing (nothing written)."""
    if not only or any("raw/pages_index.json".startswith(o) for o in only):
        derive()
    writes, deletes, conflicts = plan(only)
    for c in conflicts:
        print(f"::warning::datasync push: skipped {c}", file=sys.stderr)
    size = sum(len(w[4]) for w in writes)
    print(f"datasync push: {len(writes)} to write ({_mb(size)} compressed), {len(deletes)} to delete"
          + (" [dry run]" if dry_run else ""))
    for w in writes[:40]:
        print(f"  {'new ' if w[1] is None else 'upd '} {w[0]}")
    for d in deletes[:40]:
        print(f"  del  {d[0]}")
    rc = 3 if conflicts else 0
    if dry_run or not (writes or deletes):
        return rc, False
    conn = pgconn.connect()
    try:
        queries.data_put(conn, writes, by=_by())
        queries.data_delete(conn, deletes)
        conn.commit()
    except queries.DataConflict as e:
        conn.rollback()
        print(f"::error::datasync push: {e}; nothing written", file=sys.stderr)
        return 2, False
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
    upd = {w[0]: w[2] for w in writes}
    upd.update({d[0]: None for d in deletes})
    DS.note_state(upd)
    return rc, True


def local_changes():
    """Managed files changed, added or deleted here since the last sync. No database access:
    a live run that changed nothing never wakes Neon. With GITHUB_OUTPUT: `dirty=true|false`."""
    local, state = DS.scan(), DS.load_state()
    rows = [("changed", p) for p, h in local.items() if p in state and state[p] != h]
    rows += [("new", p) for p in local if p not in state]
    rows += [("deleted", p) for p in state if p not in local and not p.startswith(DS.BUILD_SKIP)]
    for k, p in sorted(rows, key=lambda r: r[1]):
        print(f"  {k:8} {p}")
    print(f"datasync local: {len(rows)} changed since the last sync" + ("" if state else " (never synced)"))
    out = os.environ.get("GITHUB_OUTPUT")
    if out:
        with open(out, "a", encoding="utf-8") as f:
            f.write(f"dirty={'true' if rows or not state else 'false'}\n")
    return 0


def status():
    remote = {p: v[0] for p, v in queries.data_index().items()}
    local = DS.scan()
    state = DS.load_state()
    rows = []
    for p in sorted(set(remote) | set(local)):
        if p.startswith(DS.ARCHIVE):
            continue
        r, l, s = remote.get(p), local.get(p), state.get(p)
        if r == l:
            continue
        if l is None:
            rows.append(("only in the database" if s is None else "deleted here", p))
        elif r is None:
            rows.append(("new here" if s is None else "deleted in the database", p))
        elif s == r:
            rows.append(("changed here", p))
        elif s == l:
            rows.append(("changed in the database", p))
        else:
            rows.append(("changed both sides", p))
    for k, p in rows:
        print(f"  {k:24} {p}")
    archived = sum(1 for p in remote if p.startswith(DS.ARCHIVE))
    print(f"datasync status: {len(remote)} files in the database ({archived} archived), "
          f"{len(local)} here, {len(rows)} differ")
    return 0


def _git_files(rev):
    out = subprocess.run(["git", "ls-tree", "-r", "--name-only", rev, "data/"], cwd=paths.ROOT,
                         capture_output=True, check=True).stdout.decode("utf-8").splitlines()
    for name in out:
        r = name[len("data/"):]
        if DS.managed(r):
            data = subprocess.run(["git", "show", f"{rev}:{name}"], cwd=paths.ROOT,
                                  capture_output=True, check=True).stdout
            yield r, data


def _local_files():
    for r in DS.scan():
        with open(DS.local(r), "rb") as f:
            yield r, DS.norm(r, f.read())


def do_import(rev=None, force=False):
    if not force:
        conn = pgconn.connect()
        try:
            n = len(queries.data_index("", conn))
        finally:
            conn.close()
        if n:      # import overwrites every file unconditionally: never by accident (docs/security/11)
            print(f"datasync import: the database already holds {n} files and import overwrites them all, "
                  "whatever a refresh wrote since; use `push` for changes, or pass --force-overwrite",
                  file=sys.stderr)
            return 2
    if not rev:
        derive()
    rows, shas = [], {}
    for r, data in (_git_files(rev) if rev else _local_files()):
        h = DS.sha256(data)
        rows.append((r, h, len(data), DS.pack(data)))
        shas[r] = h
    conn = pgconn.connect()
    try:
        queries.data_force(conn, rows, by=_by() + (f" import {rev}" if rev else " import"))
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
    if rev:
        for r, data in _git_files(rev):
            DS.write_local(r, data)
    DS.note_state(shas)
    raw = sum(r[2] for r in rows)
    packed = sum(len(r[3]) for r in rows)
    print(f"datasync import: {len(rows)} files ({_mb(raw)} raw, {_mb(packed)} compressed)"
          + (f" from {rev}" if rev else " from the working copy"))
    return 0


def archive(files):
    rows = []
    for f in files:
        r = DS.ARCHIVE + os.path.basename(f)
        with open(f, "rb") as fh:
            data = DS.norm(r, fh.read())
        rows.append((r, DS.sha256(data), len(data), DS.pack(data)))
    conn = pgconn.connect()
    try:
        queries.data_force(conn, rows, by=_by() + " archive")
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
    for f in files:
        os.remove(f)
    for r in rows:
        print(f"  archived {r[0]} ({r[2]} bytes)")
    print(f"datasync archive: {len(rows)} files")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.strip().splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("pull")
    p.add_argument("--build", action="store_true", help="skip the page cache and the archive (a site build)")
    p.add_argument("--reset", action="store_true", help="discard local changes: match the database exactly (CI)")
    p = sub.add_parser("push")
    p.add_argument("--only", nargs="*", help="path prefixes under data/ to push (default: all)")
    p.add_argument("--dry-run", action="store_true")
    sub.add_parser("status")
    sub.add_parser("local", help="what changed here since the last sync (no database access)")
    p = sub.add_parser("import")
    p.add_argument("--from-git", metavar="REV")
    p.add_argument("--force-overwrite", action="store_true",
                   help="import even though the database already holds files (overwrites them all)")
    p = sub.add_parser("archive")
    p.add_argument("files", nargs="+")
    a = ap.parse_args(argv)
    try:
        if a.cmd == "pull":
            pull(a.build, a.reset)
            return 0
        if a.cmd == "push":
            rc, changed = push(a.only, a.dry_run)
            out = os.environ.get("GITHUB_OUTPUT")
            if out:
                with open(out, "a", encoding="utf-8") as f:
                    f.write(f"changed={'true' if changed else 'false'}\n")
            return rc
        if a.cmd == "status":
            return status()
        if a.cmd == "local":
            return local_changes()
        if a.cmd == "import":
            return do_import(a.from_git, a.force_overwrite)
        return archive(a.files)
    except pgconn.DBError as e:
        print(f"::error::datasync {a.cmd}: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
