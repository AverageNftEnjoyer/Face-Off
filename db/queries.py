#!/usr/bin/env python3
"""
queries.py -- every SQL statement the model, the refresh and the build run
against Postgres. Nothing else in the repo writes SQL for these tables.

Each function takes an optional `conn` (a pgconn.connect() connection). With
conn=None it opens its own, commits on success and closes it. With a conn
passed in it never commits: the caller owns the transaction. Failures raise
pgconn.DBUnavailable (no usable database) or pgconn.DBError (anything else),
with redacted messages; a function never returns a silent None. Bad input
(an unknown source, an invalid record) raises ValueError before any SQL.

The record <-> row mapping lives in db/pgrows.py (SERIES_COLS / MAP_COLS).
Schema and column meanings: db/schema.sql, db/DATA_DICTIONARY.md.

Split on 2026-11-16: the prediction ledger's SQL is db/ledger_queries.py and the Live
Edge SQL (markets, the live engine, the plays record) db/market_queries.py, both on
this module's helpers (_session, _iso); queries.<name> still reaches them (see _MOVED).
"""
import contextlib
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402,F401  (puts every code folder on sys.path)

import pgconn  # noqa: E402
import pgrows  # noqa: E402
from pgconn import DBError, DBUnavailable  # noqa: E402,F401  (re-exported for callers)

S_COLS = pgrows.SERIES_COLS
M_COLS = pgrows.MAP_COLS
PRED_KEY = ("series_id", "model_version")
PRED_PICK = ("source", "date", "event", "team_a", "team_b", "best_of", "predicted_prob",
             "predicted_scoreline", "interval_lo", "interval_hi", "elo_prob")
PRED_ACTUAL = ("actual_winner", "actual_scoreline")
PRED_COLS = PRED_KEY + PRED_PICK + PRED_ACTUAL
PRED_REQUIRED = ("series_id", "model_version", "source", "date", "team_a", "team_b", "predicted_prob")
TABLES = ("series", "maps", "player_map_stats", "predictions", "schema_migrations",
          "prediction_ledger", "ledger_audit_steps",
          "context_records", "context_meta", "data_files",
          "market_map", "market_prices", "edge_alerts")


@contextlib.contextmanager
def _session(conn):
    own = conn is None
    c = None
    try:
        c = pgconn.connect() if own else conn
        yield c
        if own:
            c.commit()
    except Exception as e:
        if own and c is not None:
            try:
                c.rollback()
            except Exception:
                pass
        raise pgconn.as_db_error(e) from None
    finally:
        if own and c is not None:
            c.close()


def _cols(cols, prefix=""):
    return ", ".join(prefix + c for c in cols)


def _source(source):
    if source not in pgrows.SOURCES:
        raise ValueError(f"source must be one of {pgrows.SOURCES}, not {source!r}")
    return source


def _iso(v):
    return v.isoformat() if hasattr(v, "isoformat") and not isinstance(v, str) else v


def _returning_flags(cur):
    """The boolean first column of every result set of an executemany(returning=True)."""
    out = []
    while True:
        if cur.pgresult is not None and cur.description is not None:
            out += [r[0] for r in cur.fetchall()]
        if not cur.nextset():
            break
    return out


# ---------------------------------------------------------------- series / maps

def _records(cur, conds, params):
    """conds: [(series column, SQL condition on it)], ANDed."""
    where = " AND ".join(f"s.{col} {cond}" for col, cond in conds)
    cur.execute(f"SELECT {_cols(S_COLS, 's.')} FROM series s WHERE {where} ORDER BY s.ord, s.series_id", params)
    srows = cur.fetchall()
    cur.execute(f"SELECT {_cols(M_COLS, 'm.')} FROM maps m JOIN series s ON s.series_id = m.series_id"
                f" WHERE {where} ORDER BY s.ord, m.map_number", params)
    return pgrows.from_rows(srows, cur.fetchall())


def load_records(source, conn=None):
    """The JSON records of one source in file order, == json.load of
    data/matches.json (source "main") or data/matches_lower.json ("lower").

    SQL: SELECT <pgrows.SERIES_COLS> FROM series WHERE source = %s ORDER BY ord;
         SELECT <pgrows.MAP_COLS> FROM maps JOIN series ... WHERE source = %s
         ORDER BY ord, map_number; then pgrows.from_rows.
    Rows: one record per series of that source (2,416 main / 9,140 lower on
    2026-10-17); [] on an empty table. Raises DBUnavailable / DBError."""
    _source(source)
    with _session(conn) as c, c.cursor() as cur:
        return _records(cur, [("source", "= %s")], (source,))


def records_between(source, date_from=None, date_to=None, conn=None):
    """JSON records of `source` dated in [date_from, date_to] ('YYYY-MM-DD',
    inclusive; None = open end), in file order (same shape as load_records).
    The backfill's verification read.

    SQL: as load_records with AND date >= %s::date AND date <= %s::date.
    Rows: 0..all of the source. Raises DBUnavailable / DBError."""
    _source(source)
    conds, params = [("source", "= %s")], [source]
    if date_from is not None:
        conds.append(("date", ">= %s::date"))
        params.append(str(date_from))
    if date_to is not None:
        conds.append(("date", "<= %s::date"))
        params.append(str(date_to))
    with _session(conn) as c, c.cursor() as cur:
        return _records(cur, conds, tuple(params))


def window_counts(date_from=None, date_to=None, model_version=None, conn=None):
    """Row counts of every data table restricted to series / picks dated in
    [date_from, date_to] (inclusive; None = open end).

    SQL: SELECT source, count(*) FROM series WHERE <window> GROUP BY source;
         the same over maps JOIN series; SELECT count(*) FROM player_map_stats
         JOIN series WHERE <window>; SELECT count(*) FROM predictions WHERE
         <window> [AND model_version = %s].
    Returns {"series.main", "series.lower", "maps.main", "maps.lower",
    "player_map_stats", "predictions"}: ints, 0 when empty.
    Raises DBUnavailable / DBError."""
    p = {"lo": date_from, "hi": date_to, "mv": model_version}
    win = "(%(lo)s::date IS NULL OR {d} >= %(lo)s::date) AND (%(hi)s::date IS NULL OR {d} <= %(hi)s::date)"
    sw = win.format(d="s.date")
    out = {}
    with _session(conn) as c, c.cursor() as cur:
        cur.execute(f"SELECT s.source, count(*) FROM series s WHERE {sw} GROUP BY s.source", p)
        by = dict(cur.fetchall())
        cur.execute(f"SELECT s.source, count(*) FROM maps m JOIN series s ON s.series_id = m.series_id"
                    f" WHERE {sw} GROUP BY s.source", p)
        bym = dict(cur.fetchall())
        for s in pgrows.SOURCES:
            out[f"series.{s}"] = by.get(s, 0)
            out[f"maps.{s}"] = bym.get(s, 0)
        cur.execute(f"SELECT count(*) FROM player_map_stats x JOIN series s ON s.series_id = x.series_id"
                    f" WHERE {sw}", p)
        out["player_map_stats"] = cur.fetchone()[0]
        cur.execute(f"SELECT count(*) FROM predictions WHERE {win.format(d='date')}"
                    " AND (%(mv)s::text IS NULL OR model_version = %(mv)s::text)", p)
        out["predictions"] = cur.fetchone()[0]
    return out


def upsert_series(conn, source, records, date_from=None, date_to=None):
    """Reconcile `series` and `maps` of one source with a snapshot.

    `records` is the WHOLE file in file order (ord = index in it). With
    date_from / date_to ('YYYY-MM-DD', inclusive) only records in that range
    are written and only rows of that source in that range can be deleted (a
    chunked backfill); without them the whole source is reconciled.

    SQL (one transaction; the caller commits when it passed conn):
      COPY the rows into temp tables _fo_series / _fo_maps;
      DELETE FROM series WHERE source = %s [AND date in range] AND series_id
        not in the snapshot (their maps go by ON DELETE CASCADE);
      DELETE FROM maps of snapshot series whose map_number is not in the snapshot;
      INSERT INTO series SELECT ... ON CONFLICT (series_id) DO UPDATE SET ...,
        updated_at = now() WHERE (cols) IS DISTINCT FROM (excluded cols);
      the same for maps on (series_id, map_number).
    Unchanged rows are not rewritten. Returns {"series": {"inserted",
    "updated", "deleted", "unchanged"}, "maps": {...}} (row counts; maps
    "deleted" includes cascaded ones). Raises ValueError for records pgrows
    cannot map, DBUnavailable / DBError otherwise."""
    _source(source)
    srows, mrows = pgrows.to_rows(records, source)
    di = S_COLS.index("date")
    if date_from or date_to:
        lo, hi = str(date_from or "0000-00-00"), str(date_to or "9999-99-99")
        srows = [r for r in srows if lo <= r[di] <= hi]
        keep = {r[0] for r in srows}
        mrows = [r for r in mrows if r[0] in keep]
    ei = S_COLS.index("extra")
    srows = [r[:ei] + (None if r[ei] is None else json.dumps(r[ei], ensure_ascii=False),) + r[ei + 1:]
             for r in srows]
    upd_s = [c for c in S_COLS if c != "series_id"]
    upd_m = [c for c in M_COLS if c not in ("series_id", "map_number")]
    counts = {}
    with _session(conn) as c, c.cursor() as cur:
        for t, like, cols, rows in (("_fo_series", "series", S_COLS, srows), ("_fo_maps", "maps", M_COLS, mrows)):
            cur.execute(f"DROP TABLE IF EXISTS pg_temp.{t}")
            cur.execute(f"CREATE TEMP TABLE {t} (LIKE {like} INCLUDING DEFAULTS) ON COMMIT DROP")
            with cur.copy(f"COPY {t} ({_cols(cols)}) FROM STDIN") as cp:
                for r in rows:
                    cp.write_row(r)
            cur.execute(f"ANALYZE {t}")

        cur.execute(
            "WITH gone AS (DELETE FROM series s WHERE s.source = %(src)s"
            " AND (%(lo)s::date IS NULL OR s.date >= %(lo)s::date)"
            " AND (%(hi)s::date IS NULL OR s.date <= %(hi)s::date)"
            " AND NOT EXISTS (SELECT 1 FROM _fo_series t WHERE t.series_id = s.series_id)"
            " RETURNING s.series_id)"
            " SELECT (SELECT count(*) FROM gone),"
            " (SELECT count(*) FROM maps m WHERE m.series_id IN (SELECT series_id FROM gone))",
            {"src": source, "lo": date_from, "hi": date_to})
        s_del, m_cascade = cur.fetchone()
        cur.execute("DELETE FROM maps m USING _fo_series t WHERE m.series_id = t.series_id"
                    " AND NOT EXISTS (SELECT 1 FROM _fo_maps x"
                    " WHERE x.series_id = m.series_id AND x.map_number = m.map_number)")
        m_del = cur.rowcount + m_cascade

        for name, t, cols, key, upd, n, deleted in (
                ("series", "_fo_series", S_COLS, ("series_id",), upd_s, len(srows), s_del),
                ("maps", "_fo_maps", M_COLS, ("series_id", "map_number"), upd_m, len(mrows), m_del)):
            sets = ", ".join(f"{x} = excluded.{x}" for x in upd)
            if name == "series":
                sets += ", updated_at = now()"
            cur.execute(f"INSERT INTO {name} ({_cols(cols)}) SELECT {_cols(cols)} FROM {t}"
                        f" ON CONFLICT ({_cols(key)}) DO UPDATE SET {sets}"
                        f" WHERE ({_cols(upd, name + '.')}) IS DISTINCT FROM ({_cols(upd, 'excluded.')})"
                        " RETURNING (xmax = 0)")
            flags = [r[0] for r in cur.fetchall()]
            ins = sum(1 for f in flags if f)
            counts[name] = {"inserted": ins, "updated": len(flags) - ins, "deleted": deleted,
                            "unchanged": n - len(flags)}
        cur.execute("DROP TABLE IF EXISTS pg_temp._fo_series, pg_temp._fo_maps")
    return counts


def table_counts(conn=None):
    """Row count of every table, plus series per source.

    SQL: SELECT count(*) FROM <each table>; SELECT source, count(*) FROM
    series GROUP BY source.
    Returns {"series", "series.main", "series.lower", "maps",
    "player_map_stats", "predictions", "schema_migrations"}: ints, 0 when
    empty. Raises DBUnavailable / DBError (a missing table: run db/migrate.py)."""
    with _session(conn) as c, c.cursor() as cur:
        out = {}
        for t in TABLES:
            cur.execute(f"SELECT count(*) FROM {t}")
            out[t] = cur.fetchone()[0]
        cur.execute("SELECT source, count(*) FROM series GROUP BY source")
        by = dict(cur.fetchall())
        for s in pgrows.SOURCES:
            out[f"series.{s}"] = by.get(s, 0)
        return out


# ---------------------------------------------------------------- predictions

def _pred_sql():
    pick = [f"CASE WHEN predictions.actual_winner IS NULL THEN excluded.{x} ELSE predictions.{x} END"
            for x in PRED_PICK]
    actual = [f"COALESCE(excluded.{x}, predictions.{x})" for x in PRED_ACTUAL]
    new = pick + actual
    old = [f"predictions.{x}" for x in PRED_PICK + PRED_ACTUAL]
    sets = ", ".join(f"{x} = {v}" for x, v in zip(PRED_PICK + PRED_ACTUAL, new))
    return (f"INSERT INTO predictions ({_cols(PRED_COLS)}) VALUES ({', '.join(['%s'] * len(PRED_COLS))})"
            f" ON CONFLICT (series_id, model_version) DO UPDATE SET {sets}, updated_at = now()"
            f" WHERE ({', '.join(old)}) IS DISTINCT FROM ({', '.join(new)})"
            " RETURNING (xmax = 0)")


def record_predictions(rows, conn=None):
    """Upsert picks (dicts keyed by PRED_COLS; PRED_REQUIRED must be present).

    Rule: while a row's actual_winner IS NULL its pick fields (PRED_PICK)
    update to the newest pick; once a result is attached they are frozen and
    only actual_winner / actual_scoreline change (a None never clears one).
    created_at never changes; updated_at moves only when something changed.

    SQL: INSERT INTO predictions (...) VALUES (...) ON CONFLICT (series_id,
    model_version) DO UPDATE SET pick = CASE WHEN predictions.actual_winner
    IS NULL THEN excluded.pick ELSE predictions.pick END, actual =
    COALESCE(excluded.actual, predictions.actual) WHERE (old) IS DISTINCT
    FROM (new) RETURNING (xmax = 0)  (executemany).
    Returns {"inserted", "updated", "unchanged"}. Raises ValueError for a
    row missing a required field, DBUnavailable / DBError otherwise."""
    params = []
    for i, r in enumerate(rows):
        missing = [k for k in PRED_REQUIRED if r.get(k) is None]
        unknown = [k for k in r if k not in PRED_COLS]
        if missing or unknown:
            raise ValueError(f"prediction {i}: missing {missing}, unknown {unknown}")
        params.append(tuple(str(r[k]) if k == "date" else r.get(k) for k in PRED_COLS))
    if not params:
        return {"inserted": 0, "updated": 0, "unchanged": 0}
    with _session(conn) as c, c.cursor() as cur:
        cur.executemany(_pred_sql(), params, returning=True)
        flags = _returning_flags(cur)
    ins = sum(1 for f in flags if f)
    return {"inserted": ins, "updated": len(flags) - ins, "unchanged": len(params) - len(flags)}


def delete_predictions(conn, model_version, keep_ids, date_from=None, date_to=None):
    """Snapshot reconcile of one model_version's picks: delete its rows dated
    in [date_from, date_to] (inclusive; None = open end) whose series_id is
    not in `keep_ids` (the backfill drops walk-forward picks that are no
    longer out-of-fold picks).

    SQL: DELETE FROM predictions WHERE model_version = %s AND <window> AND
    NOT (series_id = ANY(%s)).
    Returns the number of rows deleted. Raises DBUnavailable / DBError."""
    if not model_version:
        raise ValueError("model_version is required")
    p = {"mv": model_version, "lo": date_from, "hi": date_to, "keep": sorted(set(keep_ids))}
    with _session(conn) as c, c.cursor() as cur:
        cur.execute("DELETE FROM predictions WHERE model_version = %(mv)s"
                    " AND (%(lo)s::date IS NULL OR date >= %(lo)s::date)"
                    " AND (%(hi)s::date IS NULL OR date <= %(hi)s::date)"
                    " AND NOT (series_id = ANY(%(keep)s::text[]))", p)
        return cur.rowcount


def prediction_history(model_version=None, conn=None, date_from=None, date_to=None, unresolved=False):
    """Stored picks, optionally of one model_version, dated in [date_from,
    date_to] (inclusive; None = open end) and, with `unresolved`, only those
    with no actual_winner yet, as dicts (every predictions column; date
    'YYYY-MM-DD'), ordered by date, series_id, model_version.

    Growth: one row per (series, model_version), so per match times the model
    versions kept; unbounded, so callers pass the filter they apply (the
    backfill its window, the results step `unresolved`).

    SQL: SELECT * FROM predictions [WHERE model_version = %s AND date >= %s::date
    AND date <= %s::date AND actual_winner IS NULL] ORDER BY date, series_id,
    model_version.
    Rows: 0..all. Raises DBUnavailable / DBError."""
    cols = PRED_COLS + ("created_at", "updated_at")
    q = f"SELECT {_cols(cols)} FROM predictions"
    where, params = [], []
    if model_version is not None:
        where.append("model_version = %s")
        params.append(model_version)
    if date_from is not None:
        where.append("date >= %s::date")
        params.append(date_from)
    if date_to is not None:
        where.append("date <= %s::date")
        params.append(date_to)
    if unresolved:
        where.append("actual_winner IS NULL")
    if where:
        q += " WHERE " + " AND ".join(where)
    q += " ORDER BY date, series_id, model_version"
    with _session(conn) as c, c.cursor() as cur:
        cur.execute(q, tuple(params))
        out = [dict(zip(cols, r)) for r in cur.fetchall()]
    for d in out:
        d["date"] = _iso(d["date"])
    return out


# ---------------------------------------------------------------- context plane
# The context store (migration 0003, context/context_store.py): one row per context
# record (B-tier and lower series), upserted, never deleted; the header in context_meta.

def context_rows(conn=None):
    """Every context record.

    Growth: one row per B-tier and lower series, never deleted (~9k in 2026-10, under 1 KB each with lineage).
    Read whole on purpose: context_store.upsert marks every record a run no
    longer sees (absent_since) and its readers take the whole history, so a
    window would change what they compute. When it outgrows one read, shard
    by date in context_store, not here.

    SQL: SELECT match_id, record::text FROM context_records.
    Returns [(match_id, record JSON text)]."""
    with _session(conn) as c, c.cursor() as cur:
        cur.execute("SELECT match_id, record::text FROM context_records")
        return cur.fetchall()


def context_meta(conn=None):
    """The store header.

    SQL: SELECT key, value::text FROM context_meta. Returns {key: JSON text}."""
    with _session(conn) as c, c.cursor() as cur:
        cur.execute("SELECT key, value::text FROM context_meta")
        return dict(cur.fetchall())


def context_write(rows, meta, conn=None):
    """Upsert context records and the header.

    SQL: INSERT INTO context_records (match_id, record) VALUES (%s, %s::jsonb)
    ON CONFLICT (match_id) DO UPDATE SET record = excluded.record, updated_at = now()
    WHERE context_records.record IS DISTINCT FROM excluded.record; the same for
    context_meta (key, value). `rows`: [(match_id, record JSON)], `meta`:
    [(key, value JSON)]. Returns the number of record rows sent."""
    with _session(conn) as c, c.cursor() as cur:
        cur.executemany("INSERT INTO context_records (match_id, record) VALUES (%s, %s::jsonb) "
                        "ON CONFLICT (match_id) DO UPDATE SET record = excluded.record, updated_at = now() "
                        "WHERE context_records.record IS DISTINCT FROM excluded.record", rows)
        cur.executemany("INSERT INTO context_meta (key, value) VALUES (%s, %s::jsonb) "
                        "ON CONFLICT (key) DO UPDATE SET value = excluded.value, updated_at = now() "
                        "WHERE context_meta.value IS DISTINCT FROM excluded.value", meta)
        return len(rows)


# ---------------------------------------------------------------- data files
# Every file under data/ (migration 0004, db/datastore.py, db/datasync.py): the body
# gzip-compressed, sha256 / size of the uncompressed bytes. Writes are compare-and-set on
# the sha256 the writer read, so two runs never overwrite each other's file unseen.

class DataConflict(DBError):
    """A data file changed in the database since the writer read it."""


def data_index(prefix="", conn=None):
    """{path: (sha256, size, updated_at ISO)} of every data file under `prefix`.

    SQL: SELECT path, sha256, size, updated_at FROM data_files WHERE path LIKE prefix%."""
    like = prefix.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
    with _session(conn) as c, c.cursor() as cur:
        cur.execute("SELECT path, sha256, size, updated_at FROM data_files WHERE path LIKE %s", (like,))
        return {p: (h, n, u.isoformat()) for p, h, n, u in cur.fetchall()}


def data_get(paths_, conn=None):
    """{path: (sha256, gzip body bytes)} for the paths that exist.

    SQL: SELECT path, sha256, body FROM data_files WHERE path = ANY(%s). Results come in
    binary format: in text format Postgres sends bytea as hex, twice the body's size on the wire."""
    paths_ = list(paths_)
    if not paths_:
        return {}
    with _session(conn) as c, c.cursor(binary=True) as cur:
        cur.execute("SELECT path, sha256, body FROM data_files WHERE path = ANY(%s)", (paths_,))
        return {p: (h, bytes(b)) for p, h, b in cur.fetchall()}


def data_put(conn, rows, by=""):
    """Write data files, compare-and-set. `rows`: [(path, expected sha256 or None,
    new sha256, size, gzip body)]; expected None = the file must not exist yet. One
    statement per row inside the caller's transaction; the first row whose stored sha256
    is not `expected` raises DataConflict (the caller rolls back, nothing is written).

    SQL: UPDATE data_files SET ... WHERE path = %s AND sha256 = %s; INSERT ... ON CONFLICT
    (path) DO NOTHING. Returns the number of rows written."""
    try:
        with conn.cursor() as cur:
            for path, expected, sha, size, body in rows:
                if expected is None:
                    cur.execute("INSERT INTO data_files (path, sha256, size, body, updated_by) "
                                "VALUES (%s, %s, %s, %s, %s) ON CONFLICT (path) DO NOTHING",
                                (path, sha, size, body, by))
                else:
                    cur.execute("UPDATE data_files SET sha256 = %s, size = %s, body = %s, updated_at = now(), "
                                "updated_by = %s WHERE path = %s AND sha256 = %s",
                                (sha, size, body, by, path, expected))
                if cur.rowcount != 1:
                    raise DataConflict(f"{path}: changed in the database since it was read "
                                       f"(expected {expected[:12] if expected else 'no file'})")
    except DBError:
        raise
    except Exception as e:
        raise pgconn.as_db_error(e) from None
    return len(rows)


def data_force(conn, rows, by=""):
    """Write data files unconditionally (the one-time import). `rows`: [(path, sha256,
    size, gzip body)]. SQL: INSERT ... ON CONFLICT (path) DO UPDATE ... WHERE the
    sha256 differs. Returns the number of rows sent."""
    try:
        with conn.cursor() as cur:
            cur.executemany("INSERT INTO data_files (path, sha256, size, body, updated_by) VALUES (%s, %s, %s, %s, %s) "
                            "ON CONFLICT (path) DO UPDATE SET sha256 = excluded.sha256, size = excluded.size, "
                            "body = excluded.body, updated_at = now(), updated_by = excluded.updated_by "
                            "WHERE data_files.sha256 IS DISTINCT FROM excluded.sha256",
                            [(p, h, n, b, by) for p, h, n, b in rows])
    except Exception as e:
        raise pgconn.as_db_error(e) from None
    return len(rows)


def data_delete(conn, rows):
    """Delete data files, compare-and-set. `rows`: [(path, expected sha256)]; a row
    whose stored sha256 differs (or that is gone) raises DataConflict.
    SQL: DELETE FROM data_files WHERE path = %s AND sha256 = %s."""
    try:
        with conn.cursor() as cur:
            for path, expected in rows:
                cur.execute("DELETE FROM data_files WHERE path = %s AND sha256 = %s", (path, expected))
                if cur.rowcount != 1:
                    raise DataConflict(f"{path}: changed or removed in the database since it was read")
    except DBError:
        raise
    except Exception as e:
        raise pgconn.as_db_error(e) from None
    return len(rows)


# ---- schema probes and the AI spend ledger (used by the Live Edge jobs and the AI writers)

def missing_tables(names, conn=None):
    """The names in `names` that are not tables (or views) in the current schema, in order.

    SQL: SELECT n FROM unnest(%s) n WHERE to_regclass(n) IS NULL."""
    with _session(conn) as c, c.cursor() as cur:
        cur.execute("SELECT n FROM unnest(%s::text[]) WITH ORDINALITY AS u(n, i) WHERE to_regclass(n) IS NULL "
                    "ORDER BY i", (list(names),))
        return [r[0] for r in cur.fetchall()]


def missing_columns(table, names, conn=None):
    """The names in `names` that are not columns of `table` (current schema), in order.

    SQL: SELECT n FROM unnest(%s) n WHERE NOT EXISTS (SELECT 1 FROM information_schema.columns
    WHERE table_schema = current_schema() AND table_name = %s AND column_name = n)."""
    with _session(conn) as c, c.cursor() as cur:
        cur.execute("SELECT n FROM unnest(%s::text[]) WITH ORDINALITY AS u(n, i) WHERE NOT EXISTS (SELECT 1 FROM "
                    "information_schema.columns k WHERE k.table_schema = current_schema() AND k.table_name = %s "
                    "AND k.column_name = u.n) ORDER BY i", (list(names), table))
        return [r[0] for r in cur.fetchall()]


def llm_spend_insert(scope, mode, run_at, model, usage, usd, workflow_run=None, conn=None):
    """One llm_spend row (migration 0011): one AI call's cost, inserted as the call returns.
    Insert-only. `usage`: input_tokens / output_tokens / tool_calls (missing = 0).

    SQL: INSERT INTO llm_spend (scope, mode, run_at, model, input_tokens, output_tokens, tool_calls,
    usd, workflow_run) VALUES (...)."""
    with _session(conn) as c, c.cursor() as cur:
        cur.execute("INSERT INTO llm_spend (scope, mode, run_at, model, input_tokens, output_tokens, tool_calls, "
                    "usd, workflow_run) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)",
                    (scope, mode, run_at, model, int(usage.get("input_tokens") or 0),
                     int(usage.get("output_tokens") or 0), int(usage.get("tool_calls") or 0), usd, workflow_run))


# Split on 2026-11-16 (Python reorganisation phase 5): the ledger's SQL is db/ledger_queries.py and
# the Live Edge SQL db/market_queries.py. Every name below stays readable as queries.<name> for one
# release; new code imports the module that owns it. Resolved on first use (PEP 562 module
# __getattr__), not imported here, because both modules import this module's helpers.
_MOVED = {
    "ledger_queries": (
        "AUDIT_STEP_COLS", "LEDGER_ANCHOR_LEAD_MIN", "LEDGER_ANCHOR_MIN_GAP_MIN", "ledger_begin_append",
        "LEDGER_GUARDS", "ledger_guards", "ledger_hash_at", "ledger_head", "ledger_insert", "LEDGER_LOCK",
        "LEDGER_MARKET_KINDS", "ledger_market_prices", "ledger_rows", "ledger_write_audit_steps",
        "LEDGER_WRITER",
    ),
    "market_queries": (
        "edge_alert_insert", "edge_alerts_raised", "ENGINE_TARGET_KEYS", "ENGINE_TARGET_LIMIT",
        "EV_MOMENT_COLS", "ev_moments_insert", "_HAS_COL", "_has_column", "_MAPPED_COLS", "_MAPPED_KEYS",
        "market_book_targets", "market_engine_targets", "market_history_due", "MARKET_MAP_COLS",
        "_MARKET_MAP_JSON", "market_map_set_starts", "market_map_upsert", "MARKET_PRICE_BATCH",
        "MARKET_PRICE_COLS", "market_prices_insert", "market_record_run_insert", "market_site_index",
        "our_series_result", "PLAY_ALERT_COLS", "PLAY_MARKET_COLS", "PLAY_PRICE_COLS", "plays_inputs",
        "posts_audit_inputs", "pre_start_rows", "RESULT_CAND_KEYS", "result_posts", "results_candidates",
        "RULES_COL",
    ),
}


def __getattr__(name):
    for mod, moved in _MOVED.items():
        if name in moved:
            import importlib
            return getattr(importlib.import_module(mod), name)
    raise AttributeError(f"module 'queries' has no attribute {name!r}")
