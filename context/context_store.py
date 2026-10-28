#!/usr/bin/env python3
"""
context_store.py -- C2, the context store: the Postgres tables context_records and
context_meta (db/migrations/0003; ADR-L4's pattern: the database is the record).

Canonical context records (context_contract, 5.1) keyed by match_id, each
with its lineage (source page, the cache time that page was retrieved, the
page its environment came from, a revision number), plus the environment of
every event page either plane names ("envs", so the API can split rated maps
by environment too).

Upsert (5.3): a record whose content is unchanged is a no-op except a lineage
refresh (a newer retrieved_at); a changed record gets rev + 1 and
lineage.revised; a record the source no longer lists is kept with
lineage.absent_since (the store is durable, never shrinks on a bad run).

Where it lives is STORE_PATH (a target): STORE ("postgres", the default) is the
database; any other value is a JSON file of the old shape (tests and the
isolation checks write mutated copies there):
  {"schema": 1, "api": "1.0", "refreshed": "YYYY-MM-DD",
   "pool": [team, ...], "envs": {page: [env, env_page]},
   "records": [record, ...]}            # sorted by (date, match_id)
In the database a save sends only the records that changed since the load
(one upsert each) and the header. No database (no DATABASE_URL, no driver, no
connection) raises from load(); the Context API then degrades to rated-only.

The move: while the tables are empty, load() reads the last committed
data/context_store.json (LEGACY_PATH) so lineage and revisions carry over; the
first save writes every record, and context_ingest then deletes the file.

Only the modules in context_contract.STORE_READERS import this
(checks/context_wall.py).
"""
import hashlib
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402,F401
import context_contract as CC  # noqa: E402

STORE = "postgres"                                              # the database target
LEGACY_PATH = os.path.join(paths.DATA, "context_store.json")     # the file store before the move
STORE_PATH = STORE                                              # where load / save go by default
HEADER = ("schema", "api", "refreshed", "pool", "envs")


def is_db(target):
    return target == STORE


def _dump(x):
    return json.dumps(x, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def empty():
    return {"schema": CC.STORE_SCHEMA, "api": CC.API_VERSION, "refreshed": None,
            "pool": [], "envs": {}, "records": {}}


def _load_file(path):
    with open(path, encoding="utf-8") as f:
        s = json.load(f)
    if s.get("schema") != CC.STORE_SCHEMA:
        raise ValueError(f"context store schema {s.get('schema')!r}, expected {CC.STORE_SCHEMA}")
    s["records"] = {r["match_id"]: r for r in s["records"]}
    return s


def _load_db():
    import pgconn
    import queries
    if not pgconn.configured():
        raise OSError("DATABASE_URL is not set: the context store lives in Postgres")
    try:
        conn = pgconn.connect()
    except pgconn.DBUnavailable as e:
        raise OSError(f"context store database unavailable: {e}") from None
    try:
        import migrate
        migrate.ensure(conn)          # checks production, migrates a test schema (db/migrate.py)
        rows, meta = queries.context_rows(conn), queries.context_meta(conn)
        conn.commit()
    except pgconn.DBError as e:
        raise OSError(f"context store database error: {e}") from None
    finally:
        conn.close()
    if not rows and os.path.exists(LEGACY_PATH):
        s = _load_file(LEGACY_PATH)
        s["_loaded"] = {}                     # nothing in the database yet: the first save writes all
        s["_legacy"] = True
        return s
    if not rows:
        raise FileNotFoundError("the context store is empty")
    s = {k: json.loads(v) for k, v in meta.items() if k in HEADER}
    if s.get("schema") != CC.STORE_SCHEMA:
        raise ValueError(f"context store schema {s.get('schema')!r}, expected {CC.STORE_SCHEMA}")
    recs = sorted((json.loads(text) for _, text in rows), key=lambda r: (r["date"], r["match_id"]))
    s["records"] = {r["match_id"]: r for r in recs}       # the file's order: readers depend on it for ties
    s["_loaded"] = {mid: _dump(r) for mid, r in s["records"].items()}
    return s


def load(path=None):
    """The store with records as {match_id: record}. Raises on a missing (empty),
    unreachable, unreadable or wrong-schema store (the caller decides how to degrade)."""
    target = path or STORE_PATH
    return _load_db() if is_db(target) else _load_file(target)


def content_hash(r):
    """Hash of a record without its lineage (what an upsert compares)."""
    body = {k: v for k, v in r.items() if k != "lineage"}
    return hashlib.sha1(json.dumps(body, sort_keys=True, separators=(",", ":")).encode()).hexdigest()[:12]


def upsert(store, records, today):
    """Merge `records` (canonical, lineage rev unset) into `store` in place.
    -> {"added", "updated", "lineage_refreshed", "unchanged", "absent"}"""
    have = store["records"]
    seen = set()
    st = dict(added=0, updated=0, lineage_refreshed=0, unchanged=0, absent=0)
    for r in records:
        mid = r["match_id"]
        seen.add(mid)
        old = have.get(mid)
        if old is None:
            r["lineage"]["rev"] = 1
            have[mid] = r
            st["added"] += 1
            continue
        lin = dict(old["lineage"])
        lin.pop("absent_since", None)
        if content_hash(old) != content_hash(r):
            lin.update(r["lineage"], rev=old["lineage"]["rev"] + 1, revised=today)
            have[mid] = dict(r, lineage=lin)
            st["updated"] += 1
        elif (r["lineage"].get("retrieved_at") or "") > (lin.get("retrieved_at") or "") \
                or "absent_since" in old["lineage"]:
            lin["retrieved_at"] = r["lineage"].get("retrieved_at") or lin.get("retrieved_at")
            old["lineage"] = lin
            st["lineage_refreshed"] += 1
        else:
            st["unchanged"] += 1
    for mid, r in have.items():
        if mid not in seen:
            r["lineage"].setdefault("absent_since", today)
            st["absent"] += 1
    return st


def save(store, path=None):
    """Write the store: to the database (changed records + the header), or a file
    atomically, one record per line. -> records written (database) or None."""
    path = path or STORE_PATH
    if is_db(path):
        import pgconn
        import queries
        loaded = store.get("_loaded") or {}
        rows = [(mid, t) for mid, t in ((mid, _dump(r)) for mid, r in sorted(store["records"].items()))
                if loaded.get(mid) != t]
        meta = [(k, _dump(store.get(k))) for k in HEADER]
        conn = pgconn.connect()
        try:
            queries.context_write(rows, meta, conn)
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()
        store["_loaded"] = {mid: _dump(r) for mid, r in store["records"].items()}
        store.pop("_legacy", None)
        return len(rows)
    head = {k: v for k, v in store.items() if k in HEADER}
    recs = sorted(store["records"].values(), key=lambda r: (r["date"], r["match_id"]))
    dump = lambda x: json.dumps(x, sort_keys=True, separators=(",", ":"), ensure_ascii=False)  # noqa: E731
    lines = [dump(head)[:-1] + ',"records":[']
    lines += [dump(r) + ("," if i < len(recs) - 1 else "") for i, r in enumerate(recs)]
    lines.append("]}")
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(lines) + "\n")
    os.replace(tmp, path)
