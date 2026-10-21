#!/usr/bin/env python3
"""
context_store.py -- C2, the context store: data/context_store.json.

Canonical context records (context_contract, 5.1) keyed by match_id, each
with its lineage (source page, the cache time that page was retrieved, the
page its environment came from, a revision number), plus the environment of
every event page either plane names ("envs", so the API can split rated maps
by environment too).

Upsert (5.3): a record whose content is unchanged is a no-op except a lineage
refresh (a newer retrieved_at); a changed record gets rev + 1 and
lineage.revised; a record the source no longer lists is kept with
lineage.absent_since (the store is durable, never shrinks on a bad run).

Writes are atomic (temp file + replace) and one record per line, so the daily
commit diff is the records that changed. Only the modules in
context_contract.STORE_READERS import this (checks/context_wall.py).

File:
  {"schema": 1, "api": "1.0", "refreshed": "YYYY-MM-DD",
   "pool": [team, ...], "envs": {page: [env, env_page]},
   "records": [record, ...]}            # sorted by (date, match_id)
"""
import hashlib
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402,F401
import context_contract as CC  # noqa: E402

STORE_PATH = os.path.join(paths.DATA, "context_store.json")


def empty():
    return {"schema": CC.STORE_SCHEMA, "api": CC.API_VERSION, "refreshed": None,
            "pool": [], "envs": {}, "records": {}}


def load(path=None):
    """The store with records as {match_id: record}. Raises on a missing,
    unreadable or wrong-schema file (the caller decides how to degrade)."""
    with open(path or STORE_PATH, encoding="utf-8") as f:
        s = json.load(f)
    if s.get("schema") != CC.STORE_SCHEMA:
        raise ValueError(f"context store schema {s.get('schema')!r}, expected {CC.STORE_SCHEMA}")
    s["records"] = {r["match_id"]: r for r in s["records"]}
    return s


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
    """Write atomically, one record per line."""
    path = path or STORE_PATH
    head = {k: v for k, v in store.items() if k != "records"}
    recs = sorted(store["records"].values(), key=lambda r: (r["date"], r["match_id"]))
    dump = lambda x: json.dumps(x, sort_keys=True, separators=(",", ":"), ensure_ascii=False)  # noqa: E731
    lines = [dump(head)[:-1] + ',"records":[']
    lines += [dump(r) + ("," if i < len(recs) - 1 else "") for i, r in enumerate(recs)]
    lines.append("]}")
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(lines) + "\n")
    os.replace(tmp, path)
