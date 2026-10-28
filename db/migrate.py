#!/usr/bin/env python3
"""
migrate.py -- applies the Postgres schema: db/schema.sql as version 0001,
then db/migrations/NNNN_<name>.sql in version order.

Each migration runs in its own transaction and is recorded in
schema_migrations (version, name, sha1 checksum of the file with \\r\\n
normalised). A re-run applies nothing. A recorded migration whose file has
changed is an error and is not re-applied: add a new migration instead.
Runs serialise on a transaction-scoped advisory lock.

USAGE (repo root):  python db/migrate.py [--status]
Schema: FACEOFF_PG_SCHEMA (default public). Library: migrate(conn) -> the
versions applied by this call; ensure(conn) for code that only needs the
schema current (the context store, the ledger, the market recorder).

Who applies migrations to production (docs/security/06-open-database.md): only
this script run as the owner, and the refresh workflows' first step
(DATABASE_URL_ADMIN). ensure() migrates a test's scratch schema but only checks
the public schema, so no other script, local run or CI job can change the
production schema with a migration file nobody has applied on purpose.
"""
import argparse
import hashlib
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402,F401  (puts every code folder on sys.path)

import pgconn  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
SCHEMA_SQL = os.path.join(HERE, "schema.sql")
MIGRATIONS_DIR = os.path.join(HERE, "migrations")
LOCK_KEY = 0x6661636530   # "face0": pg_advisory_xact_lock key
_NAME_RE = re.compile(r"^(\d{4})_([A-Za-z0-9_]+)\.sql$")


def checksum(path):
    with open(path, "rb") as f:
        return hashlib.sha1(f.read().replace(b"\r\n", b"\n")).hexdigest()


def migrations():
    """[(version, name, path)] in apply order."""
    out = [("0001", "schema", SCHEMA_SQL)]
    names = sorted(os.listdir(MIGRATIONS_DIR)) if os.path.isdir(MIGRATIONS_DIR) else []
    for fn in names:
        if not fn.endswith(".sql"):
            continue
        m = _NAME_RE.match(fn)
        if not m:
            raise pgconn.DBError(f"migration file {fn}: name must be NNNN_<name>.sql")
        if any(v == m.group(1) for v, _, _ in out):
            raise pgconn.DBError(f"migration file {fn}: version {m.group(1)} is already taken")
        out.append((m.group(1), m.group(2), os.path.join(MIGRATIONS_DIR, fn)))
    return out


def _recorded(cur):
    cur.execute("SELECT to_regclass('schema_migrations') IS NOT NULL")
    if not cur.fetchone()[0]:
        return {}
    cur.execute("SELECT version, name, checksum, applied_at FROM schema_migrations")
    return {r[0]: r for r in cur.fetchall()}


def _check_unchanged(version, path, rec):
    if rec[2] != checksum(path):
        raise pgconn.DBError(f"migration {version} ({os.path.basename(path)}) changed since it was applied "
                             "on this database; add a new migration instead")


def migrate(conn=None):
    """Apply every pending migration; returns the versions applied (in order).
    Raises DBUnavailable / DBError (a changed applied migration included)."""
    own = conn is None
    if own:
        conn = pgconn.connect()
    applied = []
    try:
        for version, name, path in migrations():
            with open(path, encoding="utf-8") as f:
                text = f.read()
            with conn.cursor() as cur:
                cur.execute("SELECT pg_advisory_xact_lock(%s)", (LOCK_KEY,))
                done = _recorded(cur)
                if version in done:
                    conn.rollback()
                    _check_unchanged(version, path, done[version])
                    continue
                cur.execute("SELECT has_schema_privilege(current_schema(), 'CREATE')")
                if not cur.fetchone()[0]:      # a read-only role (the site build's, migration 0008)
                    raise pgconn.DBError(f"migration {version} ({name}) is pending and this role is "
                                         "read-only: the daily refresh's pgsync applies migrations")
                cur.execute(text)
                cur.execute("INSERT INTO schema_migrations (version, name, checksum) VALUES (%s, %s, %s)",
                            (version, name, checksum(path)))
            conn.commit()
            applied.append(version)
    except Exception as e:
        try:
            conn.rollback()
        except Exception:
            pass
        raise pgconn.as_db_error(e) from None
    finally:
        if own:
            conn.close()
    return applied


def ensure(conn):
    """The schema is current: a non-public (test) schema is migrated; the public schema is only
    checked, and a pending or changed migration raises DBError naming `python db/migrate.py`."""
    if pgconn.schema_name() != pgconn.DEFAULT_SCHEMA:
        return migrate(conn)
    try:
        with conn.cursor() as cur:
            done = _recorded(cur)
        conn.rollback()
    except Exception as e:
        conn.rollback()
        raise pgconn.as_db_error(e) from None
    pending = []
    for version, name, path in migrations():
        if version in done:
            _check_unchanged(version, path, done[version])
        else:
            pending.append(f"{version} ({name})")
    if pending:
        raise pgconn.DBError(f"migration(s) {', '.join(pending)} not applied to the database: the owner "
                             "applies them with `python db/migrate.py` (or the refresh's migrate step)")
    return []


def status(conn=None):
    """[(version, name, state, applied_at)], state one of applied / pending / CHANGED."""
    own = conn is None
    if own:
        conn = pgconn.connect()
    try:
        with conn.cursor() as cur:
            done = _recorded(cur)
        conn.rollback()
    except Exception as e:
        raise pgconn.as_db_error(e) from None
    finally:
        if own:
            conn.close()
    out = []
    for version, name, path in migrations():
        rec = done.get(version)
        if rec is None:
            out.append((version, name, "pending", None))
        else:
            out.append((version, name, "applied" if rec[2] == checksum(path) else "CHANGED", rec[3]))
    known = {v for v, _, _ in migrations()}
    for version in sorted(set(done) - known):
        out.append((version, done[version][1], "applied (file missing)", done[version][3]))
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description="apply db/schema.sql and db/migrations/*.sql")
    ap.add_argument("--status", action="store_true", help="list migrations and their state; change nothing")
    a = ap.parse_args(argv)
    schema = pgconn.schema_name()
    try:
        if a.status:
            for version, name, state, at in status():
                print(f"{version}  {name:<24} {state:<10} {at.isoformat(timespec='seconds') if at else ''}")
            return 0
        applied = migrate()
    except pgconn.DBError as e:
        print(f"migrate: {e}", file=sys.stderr)
        return 1
    print(f"schema {schema}: applied {', '.join(applied)}" if applied else f"schema {schema}: up to date")
    return 0


if __name__ == "__main__":
    sys.exit(main())
