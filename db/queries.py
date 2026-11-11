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
"""
import contextlib
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402,F401  (puts every code folder on sys.path)

import pgconn  # noqa: E402
import pgrows  # noqa: E402
import scoreboard  # noqa: E402
from pgconn import DBError, DBUnavailable  # noqa: E402,F401  (re-exported for callers)

S_COLS = pgrows.SERIES_COLS
M_COLS = pgrows.MAP_COLS
PRED_KEY = ("series_id", "model_version")
PRED_PICK = ("source", "date", "event", "team_a", "team_b", "best_of", "predicted_prob",
             "predicted_scoreline", "interval_lo", "interval_hi", "elo_prob")
PRED_ACTUAL = ("actual_winner", "actual_scoreline")
PRED_COLS = PRED_KEY + PRED_PICK + PRED_ACTUAL
PRED_REQUIRED = ("series_id", "model_version", "source", "date", "team_a", "team_b", "predicted_prob")
PMS_COLS = ("series_id", "map_number", "player", "team", "kills", "deaths")
TABLES = ("series", "maps", "player_map_stats", "predictions", "schema_migrations",
          "prediction_ledger", "ledger_audit_steps",
          "context_records", "context_meta", "data_files",
          "market_map", "market_prices", "edge_alerts")
LEDGER_WRITER = "faceoff_ledger_writer"    # INSERT / SELECT only (migration 0002)
LEDGER_LOCK = 0x6661636531                 # "face1": serialises ledger appends
LEDGER_GUARDS = ("prediction_ledger_extend", "prediction_ledger_no_rewrite", "prediction_ledger_no_truncate")
AUDIT_STEP_COLS = ("from_id", "to_id", "pair_x", "pair_y", "same_match", "class", "p_from", "p_to",
                   "origin_to", "published_at_to", "flag_id", "delta")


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


def series_since(date, source="main", conn=None):
    """JSON records of `source` dated on or after `date` ('YYYY-MM-DD'), in
    file order (same shape as load_records).

    SQL: as load_records with AND date >= %s.
    Rows: 0..all of the source. Raises DBUnavailable / DBError."""
    _source(source)
    with _session(conn) as c, c.cursor() as cur:
        return _records(cur, [("source", "= %s"), ("date", ">= %s::date")], (source, str(date)))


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


def maps_for_series(series_id, conn=None):
    """The maps of one series as dicts keyed by pgrows.MAP_COLS, in play order.

    SQL: SELECT <MAP_COLS> FROM maps WHERE series_id = %s ORDER BY map_number.
    Rows: 0 (unknown series, or no map list) to 5. Raises DBUnavailable / DBError."""
    with _session(conn) as c, c.cursor() as cur:
        cur.execute(f"SELECT {_cols(M_COLS)} FROM maps WHERE series_id = %s ORDER BY map_number", (series_id,))
        return [dict(zip(M_COLS, r)) for r in cur.fetchall()]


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


# ---------------------------------------------------------------- player form

def upsert_player_map_stats(conn, rows):
    """Write scoreboard rows (scoreboard.PlayerMapStat or dicts) to
    player_map_stats.

    SQL: INSERT INTO player_map_stats (series_id, map_number, player, team,
    kills, deaths) VALUES ... ON CONFLICT (series_id, map_number, player) DO
    UPDATE SET team, kills, deaths WHERE (...) IS DISTINCT FROM (excluded ...)
    (executemany). Returns {"inserted", "updated", "unchanged"} row counts.
    Raises ValueError when scoreboard.validate finds problems (nothing is
    written), DBUnavailable / DBError otherwise (a row whose map is not in
    `maps` fails the FK)."""
    rows = list(rows)
    problems = scoreboard.validate(rows)
    if problems:
        raise ValueError(f"{len(problems)} invalid player_map_stats rows: " + "; ".join(problems[:10]))
    if not rows:
        return {"inserted": 0, "updated": 0, "unchanged": 0}
    params = [tuple(scoreboard.as_dict(r)[c] for c in PMS_COLS) for r in rows]
    upd = ("team", "kills", "deaths")
    q = (f"INSERT INTO player_map_stats ({_cols(PMS_COLS)}) VALUES ({', '.join(['%s'] * len(PMS_COLS))})"
         " ON CONFLICT (series_id, map_number, player) DO UPDATE SET "
         + ", ".join(f"{x} = excluded.{x}" for x in upd)
         + f" WHERE ({_cols(upd, 'player_map_stats.')}) IS DISTINCT FROM ({_cols(upd, 'excluded.')})"
         " RETURNING (xmax = 0)")
    with _session(conn) as c, c.cursor() as cur:
        cur.executemany(q, params, returning=True)
        flags = _returning_flags(cur)
    ins = sum(1 for f in flags if f)
    return {"inserted": ins, "updated": len(flags) - ins, "unchanged": len(params) - len(flags)}


def player_form(player, days=90, conn=None):
    """One player's form: mean plus_minus per map over the `days` days to the
    anchor (newest series date) minus their mean over the 365 days before.
    days=90 gives the same numbers as the view player_form_90d.

    SQL: WITH anchor AS (SELECT max(date) FROM series) SELECT team (newest
    recent map), count / avg(plus_minus) FILTER (recent), count / avg FILTER
    (base) FROM player_map_stats JOIN series WHERE player = %s AND date in
    (anchor - days - 365, anchor].
    Rows: always one dict {player, days, anchor, team, maps_recent,
    pm_recent, maps_base, pm_base, form_delta}; with no maps the counts are
    0 and the means None (player_map_stats is empty until a source exists).
    Raises DBUnavailable / DBError."""
    days = int(days)
    if days < 1:
        raise ValueError("days must be >= 1")
    q = ("WITH anchor AS (SELECT max(date) AS d FROM series),"
         " pm AS (SELECT p.team, p.plus_minus, s.date, s.series_id, p.map_number,"
         "        s.date > a.d - %(days)s::integer AS recent"
         "        FROM player_map_stats p JOIN series s ON s.series_id = p.series_id CROSS JOIN anchor a"
         "        WHERE p.player = %(player)s AND s.date > a.d - (%(days)s::integer + 365) AND s.date <= a.d)"
         " SELECT (SELECT d FROM anchor),"
         " (array_agg(team ORDER BY date DESC, series_id DESC, map_number DESC) FILTER (WHERE recent))[1],"
         " count(*) FILTER (WHERE recent), avg(plus_minus) FILTER (WHERE recent)::double precision,"
         " count(*) FILTER (WHERE NOT recent), avg(plus_minus) FILTER (WHERE NOT recent)::double precision"
         " FROM pm")
    with _session(conn) as c, c.cursor() as cur:
        cur.execute(q, {"days": days, "player": str(player).lower()})
        anchor, team, n_r, pm_r, n_b, pm_b = cur.fetchone()
    return {"player": str(player).lower(), "days": days, "anchor": _iso(anchor), "team": team,
            "maps_recent": n_r, "pm_recent": pm_r, "maps_base": n_b, "pm_base": pm_b,
            "form_delta": None if pm_r is None or pm_b is None else pm_r - pm_b}


def team_form_delta(team, event_page, conn=None):
    """A team's summed starter form delta going into an event (view
    team_form_delta; point in time: nothing on or after event_start).

    SQL: SELECT team, event_page, event_start, starters, form_delta FROM
    team_form_delta WHERE team = %s AND event_page = %s.
    Rows: 0 or 1; returns that row as a dict (event_start 'YYYY-MM-DD',
    starters a list), or {..., event_start: None, starters: [], form_delta:
    None} when the team has no scoreboard rows in that event.
    Raises DBUnavailable / DBError."""
    with _session(conn) as c, c.cursor() as cur:
        cur.execute("SELECT team, event_page, event_start, starters, form_delta FROM team_form_delta"
                    " WHERE team = %s AND event_page = %s", (team, event_page))
        r = cur.fetchone()
    if r is None:
        return {"team": team, "event_page": event_page, "event_start": None, "starters": [], "form_delta": None}
    return {"team": r[0], "event_page": r[1], "event_start": _iso(r[2]), "starters": list(r[3] or []),
            "form_delta": r[4]}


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


def record_prediction(series_id, model_version, *, source, date, team_a, team_b, predicted_prob,
                      event=None, best_of=None, predicted_scoreline=None, interval_lo=None,
                      interval_hi=None, elo_prob=None, actual_winner=None, actual_scoreline=None,
                      conn=None):
    """Upsert one pick under the predictions rule (see record_predictions).

    SQL: the record_predictions statement for one row.
    Returns "inserted", "updated" or "unchanged". Raises ValueError /
    DBUnavailable / DBError."""
    row = {"series_id": series_id, "model_version": model_version, "source": source, "date": date,
           "event": event, "team_a": team_a, "team_b": team_b, "best_of": best_of,
           "predicted_prob": predicted_prob, "predicted_scoreline": predicted_scoreline,
           "interval_lo": interval_lo, "interval_hi": interval_hi, "elo_prob": elo_prob,
           "actual_winner": actual_winner, "actual_scoreline": actual_scoreline}
    n = record_predictions([row], conn=conn)
    return next(k for k in ("inserted", "updated", "unchanged") if n[k])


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


# ---------------------------------------------------------------- prediction ledger
# The ledger's store (ADR-L4, migration 0002): append-only, hash-chained. The
# chain itself is computed by ledger/ledger_store.py; these functions only move
# rows. Appends run as LEDGER_WRITER (SET LOCAL ROLE), which can INSERT and
# SELECT the ledger and nothing else; triggers refuse UPDATE / DELETE / TRUNCATE
# for every role and check that each insert extends the chain.

def ledger_rows(conn=None):
    """Every ledger row in chain order.

    Growth: one row per call, status change or score, append-only (~2.4k rows
    in 2026-10, ~3k a year, ~1.3 KB a line). Read whole on purpose: every
    reader materializes the whole ledger, and ledger_store re-checks the full
    hash chain from line 1 on each read, so a rewritten old row is caught.

    SQL: SELECT seq, prev_hash, entry_hash, line FROM prediction_ledger ORDER BY seq.
    Returns [(seq, prev_hash, entry_hash, line)]."""
    with _session(conn) as c, c.cursor() as cur:
        cur.execute("SELECT seq, prev_hash, entry_hash, line FROM prediction_ledger ORDER BY seq")
        return cur.fetchall()


def ledger_head(conn=None):
    """(row count, the head row's entry_hash or '').

    SQL: SELECT count(*), max(seq) FROM prediction_ledger; the head's entry_hash.
    Raises DBError when the count is not the head's seq (a gap: the chain trigger
    makes that impossible unless it was bypassed)."""
    with _session(conn) as c, c.cursor() as cur:
        cur.execute("SELECT count(*), coalesce(max(seq), 0) FROM prediction_ledger")
        n, top = cur.fetchone()
        if n != top:
            raise DBError(f"prediction_ledger: {n} rows but head seq {top}")
        if not n:
            return 0, ""
        cur.execute("SELECT entry_hash FROM prediction_ledger WHERE seq = %s", (top,))
        return n, cur.fetchone()[0]


def ledger_hash_at(seq, conn=None):
    """The entry_hash of row `seq`, or None when there is no such row.

    SQL: SELECT entry_hash FROM prediction_ledger WHERE seq = %s."""
    with _session(conn) as c, c.cursor() as cur:
        cur.execute("SELECT entry_hash FROM prediction_ledger WHERE seq = %s", (seq,))
        r = cur.fetchone()
        return r[0] if r else None


def ledger_begin_append(conn):
    """Start an append on the caller's transaction: switch to the writer role,
    take the append lock, return the head (seq, entry_hash) or (0, '').

    SQL: SET LOCAL ROLE faceoff_ledger_writer; SELECT pg_advisory_xact_lock(%s);
    SELECT seq, entry_hash FROM prediction_ledger ORDER BY seq DESC LIMIT 1.
    The caller commits (which also ends the role switch)."""
    with _session(conn) as c, c.cursor() as cur:
        cur.execute(f"SET LOCAL ROLE {LEDGER_WRITER}")
        cur.execute("SELECT pg_advisory_xact_lock(%s)", (LEDGER_LOCK,))
        cur.execute("SELECT seq, entry_hash FROM prediction_ledger ORDER BY seq DESC LIMIT 1")
        r = cur.fetchone()
        return (r[0], r[1]) if r else (0, "")


def ledger_insert(conn, rows):
    """Insert ledger rows [(seq, prev_hash, entry_hash, line, supersedes)] in
    order, on the caller's transaction (after ledger_begin_append).

    SQL: INSERT INTO prediction_ledger (seq, prev_hash, entry_hash, line,
    supersedes) VALUES (%s, %s, %s, %s, %s), one statement per row (the chain
    trigger reads the row before). Returns the number inserted."""
    with _session(conn) as c, c.cursor() as cur:
        for r in rows:
            cur.execute("INSERT INTO prediction_ledger (seq, prev_hash, entry_hash, line, supersedes) "
                        "VALUES (%s, %s, %s, %s, %s)", r)
        return len(rows)


def ledger_guards(conn=None):
    """What keeps the ledger append-only, as found in the database.

    SQL: pg_trigger for LEDGER_GUARDS (enabled), has_table_privilege of the
    writer role for each privilege, the one-transition index (migration 0012). Returns
    {"triggers": {name: enabled}, "writer": {privilege: bool}, "one_transition": bool}."""
    with _session(conn) as c, c.cursor() as cur:
        cur.execute("SELECT tgname, tgenabled <> 'D' FROM pg_trigger "
                    "WHERE tgrelid = 'prediction_ledger'::regclass AND NOT tgisinternal")
        trig = dict(cur.fetchall())
        priv = {}
        for p in ("SELECT", "INSERT", "UPDATE", "DELETE", "TRUNCATE"):
            cur.execute("SELECT has_table_privilege(%s, 'prediction_ledger', %s)", (LEDGER_WRITER, p))
            priv[p] = cur.fetchone()[0]
        # the one-transition unique index (migration 0012): present, valid and unique
        cur.execute("SELECT i.indisvalid AND i.indisunique FROM pg_index i JOIN pg_class c ON c.oid = i.indexrelid "
                    "WHERE c.relname = 'prediction_ledger_one_transition' "
                    "AND i.indrelid = 'prediction_ledger'::regclass")
        r = cur.fetchone()
        return {"triggers": {t: trig.get(t, False) for t in LEDGER_GUARDS}, "writer": priv,
                "one_transition": bool(r and r[0])}


def ledger_write_audit_steps(rows, conn=None):
    """Replace the audit's comparisons (derived from the ledger, rebuilt whole).

    SQL: DELETE FROM ledger_audit_steps; INSERT INTO ledger_audit_steps
    (AUDIT_STEP_COLS) VALUES (...), delta as jsonb. `rows`: dicts with
    AUDIT_STEP_COLS. Returns the number written."""
    with _session(conn) as c, c.cursor() as cur:
        cur.execute("DELETE FROM ledger_audit_steps")
        cols = ", ".join(AUDIT_STEP_COLS)
        vals = ", ".join("%s::jsonb" if k == "delta" else "%s" for k in AUDIT_STEP_COLS)
        cur.executemany(f"INSERT INTO ledger_audit_steps ({cols}) VALUES ({vals})",
                        [tuple(json.dumps(r[k], sort_keys=True) if k == "delta" else r[k] for k in AUDIT_STEP_COLS)
                         for r in rows])
        return len(rows)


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


# ---- market_map (migration 0005; Live Edge Sub-prompt B, edge/market_map.py) ----
MARKET_MAP_COLS = ("match_key", "market_kind", "match_id", "event_slug", "team_a", "team_b", "best_of",
                   "match_start", "status", "reason", "pm_event_id", "pm_event_slug", "pm_market_id",
                   "pm_condition_id", "pm_question", "pm_start", "token_a", "token_b", "outcome_a",
                   "outcome_b", "fee_schedule", "resolution_source", "rules", "rule_version", "content_hash")
_MARKET_MAP_JSON = ("fee_schedule", "rules")


def market_map_upsert(rows, conn=None, keep_mapped=False):
    """Write market_map rows as deltas: insert a new (match_key, market_kind), update an
    existing one only when its content_hash differs; an unchanged row is not written.
    A mapped row whose scheduled start has passed is never turned into an unmapped one (once a
    match started its Polymarket event closes and drops out of the listing; the row stays the
    record of which market it was). keep_mapped=True (the live refresh, which maps from the
    working copy without the bundle) never changes a mapped row at all: it only adds rows and
    fills unmapped ones; the daily refresh's mapping stays the one that corrects mapped rows.
    -> (inserted, updated). One transaction (the caller's `conn`, or its own).

    SQL: INSERT INTO market_map (<cols>) VALUES (...) ON CONFLICT (match_key, market_kind)
    DO UPDATE SET <cols>, updated_at = now() WHERE market_map.content_hash <>
    EXCLUDED.content_hash AND NOT (market_map.status = 'mapped' AND (EXCLUDED.status <> 'mapped'
    AND COALESCE(market_map.pm_start, market_map.match_start) <= now() [OR keep_mapped]))
    RETURNING (xmax = 0)."""
    cols = ", ".join(MARKET_MAP_COLS)
    vals = ", ".join("%s::jsonb" if c in _MARKET_MAP_JSON else "%s" for c in MARKET_MAP_COLS)
    sets = ", ".join(f"{c} = EXCLUDED.{c}" for c in MARKET_MAP_COLS if c not in ("match_key", "market_kind"))
    sql = (f"INSERT INTO market_map ({cols}) VALUES ({vals}) ON CONFLICT (match_key, market_kind) "
           f"DO UPDATE SET {sets}, updated_at = now() WHERE market_map.content_hash <> EXCLUDED.content_hash "
           f"AND NOT (market_map.status = 'mapped' AND "
           + ("TRUE" if keep_mapped else
              "EXCLUDED.status <> 'mapped' AND COALESCE(market_map.pm_start, market_map.match_start) <= now()")
           + ") RETURNING (xmax = 0)")
    inserted = updated = 0
    with _session(conn) as c, c.cursor() as cur:
        for r in rows:
            cur.execute(sql, tuple(None if r.get(k) is None else json.dumps(r[k], sort_keys=True)
                                   if k in _MARKET_MAP_JSON else r.get(k) for k in MARKET_MAP_COLS))
            got = cur.fetchone()
            if got is not None:
                inserted += got[0]
                updated += not got[0]
    return inserted, updated


# ---- market_prices, edge_alerts (migration 0006; Live Edge Sub-prompt C, edge/market_record.py) ----
MARKET_PRICE_COLS = ("match_key", "market_kind", "side", "source", "observed_at", "token_id", "pm_market_id",
                     "price", "best_bid", "best_ask", "spread", "ask_depth_usd", "bid_depth_usd", "tick",
                     "fetched_at", "fidelity")      # fidelity: migration 0007
MARKET_PRICE_BATCH = 500          # rows per INSERT statement
_MAPPED_COLS = "m.match_key, m.market_kind, m.pm_market_id, m.token_a, m.token_b, COALESCE(m.pm_start, m.match_start)"
_MAPPED_KEYS = ("match_key", "market_kind", "pm_market_id", "token_a", "token_b", "start")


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


def market_record_run_insert(mode, ok, summary, error=None, workflow_run=None, conn=None):
    """One market_record_runs row (migration 0007): a recorder pass that reached the database,
    what it did (`summary`, a JSON object) or the error that stopped it. Insert-only.

    SQL: INSERT INTO market_record_runs (mode, workflow_run, ok, summary, error) VALUES (...)."""
    with _session(conn) as c, c.cursor() as cur:
        cur.execute("INSERT INTO market_record_runs (mode, workflow_run, ok, summary, error) "
                    "VALUES (%s, %s, %s, %s::jsonb, %s)",
                    (mode, workflow_run, bool(ok), json.dumps(summary, sort_keys=True, default=str), error))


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


def llm_spend_month(scope, mode, month, conn=None):
    """USD spent by `scope` runs of `mode` in calendar month `month` ('YYYY-MM', UTC), as a float.

    SQL: SELECT COALESCE(SUM(usd), 0) FROM llm_spend WHERE scope = %s AND mode = %s
    AND run_at >= <month start> AND run_at < <next month start>."""
    y, m = int(month[:4]), int(month[5:7])
    start, end = f"{y:04d}-{m:02d}-01T00:00:00Z", (f"{y + 1:04d}-01-01T00:00:00Z" if m == 12
                                                   else f"{y:04d}-{m + 1:02d}-01T00:00:00Z")
    with _session(conn) as c, c.cursor() as cur:
        cur.execute("SELECT COALESCE(SUM(usd), 0) FROM llm_spend WHERE scope = %s AND mode = %s "
                    "AND run_at >= %s AND run_at < %s", (scope, mode, start, end))
        return float(cur.fetchone()[0])


def market_prices_insert(rows, conn=None):
    """Insert market_prices rows (dicts keyed by MARKET_PRICE_COLS; a missing column is null,
    a missing fetched_at is now), MARKET_PRICE_BATCH rows a statement. A row whose key
    (match_key, market_kind, side, source, observed_at) is stored already is skipped, so
    re-inserting a point is a no-op. Insert-only: nothing is updated or deleted. -> rows inserted.

    SQL: INSERT INTO market_prices (<cols>) VALUES (...), ... ON CONFLICT DO NOTHING."""
    from datetime import datetime, timezone
    now = datetime.now(timezone.utc)
    cols = ", ".join(MARKET_PRICE_COLS)
    one = "(" + ", ".join(["%s"] * len(MARKET_PRICE_COLS)) + ")"
    rows = list(rows)
    inserted = 0
    with _session(conn) as c, c.cursor() as cur:
        for i in range(0, len(rows), MARKET_PRICE_BATCH):
            chunk = rows[i:i + MARKET_PRICE_BATCH]
            cur.execute(f"INSERT INTO market_prices ({cols}) VALUES {', '.join([one] * len(chunk))} "
                        f"ON CONFLICT DO NOTHING",
                        tuple((r.get(k) or now) if k == "fetched_at" else r.get(k)
                              for r in chunk for k in MARKET_PRICE_COLS))
            inserted += max(cur.rowcount, 0)
    return inserted


def market_book_targets(hours_ahead=24, hours_back=3, conn=None):
    """Mapped markets whose scheduled start (Polymarket's, else Faceoff's) is within the next
    `hours_ahead` hours or the last `hours_back`: [{match_key, market_kind, pm_market_id, token_a,
    token_b, start}] by start. Reads only those rows (index market_map_mapped_start).

    SQL: SELECT <cols> FROM market_map m WHERE status = 'mapped' AND COALESCE(pm_start,
    match_start) BETWEEN now() - back AND now() + ahead ORDER BY start, match_key, market_kind."""
    with _session(conn) as c, c.cursor() as cur:
        cur.execute(f"SELECT {_MAPPED_COLS} FROM market_map m WHERE m.status = 'mapped' "
                    f"AND COALESCE(m.pm_start, m.match_start) BETWEEN now() - make_interval(hours => %s) "
                    f"AND now() + make_interval(hours => %s) ORDER BY 6, 1, 2", (hours_back, hours_ahead))
        return [dict(zip(_MAPPED_KEYS, r)) for r in cur.fetchall()]


def market_history_due(hours_back=48, before_hours=6, after_hours=1, limit=40, conn=None):
    """Mapped markets whose closing window (`before_hours` before the scheduled start to
    `after_hours` after it) ended within the last `hours_back` hours and still lacks a stored
    history point on either side: [{match_key, market_kind, pm_market_id, token_a, token_b,
    start}], oldest first, at most `limit`. Reads only those market_map rows (index
    market_map_mapped_start) and probes market_prices by its key; never a table scan.

    SQL: SELECT <cols> FROM market_map m WHERE status = 'mapped' AND start BETWEEN now() - back
    AND now() - after AND (NOT EXISTS (a history point for side a in the window) OR NOT EXISTS
    (... side b)) ORDER BY start LIMIT n."""
    start = "COALESCE(m.pm_start, m.match_start)"
    probe = ("NOT EXISTS (SELECT 1 FROM market_prices p WHERE p.match_key = m.match_key "
             "AND p.market_kind = m.market_kind AND p.side = '{side}' AND p.source = 'history' "
             f"AND p.observed_at BETWEEN {start} - make_interval(hours => %(before)s) "
             f"AND {start} + make_interval(hours => %(after)s))")
    with _session(conn) as c, c.cursor() as cur:
        cur.execute(f"SELECT {_MAPPED_COLS} FROM market_map m WHERE m.status = 'mapped' "
                    f"AND {start} BETWEEN now() - make_interval(hours => %(back)s) "
                    f"AND now() - make_interval(hours => %(after)s) "
                    f"AND ({probe.format(side='a')} OR {probe.format(side='b')}) "
                    f"ORDER BY 6, 1, 2 LIMIT %(limit)s",
                    {"back": hours_back, "before": before_hours, "after": after_hours, "limit": limit})
        return [dict(zip(_MAPPED_KEYS, r)) for r in cur.fetchall()]


def market_map_set_starts(rows, conn=None):
    """Set pm_start on mapped rows to Polymarket's current gameStartTime (edge/market_record.py step 2b). The mapping
    writes pm_start from the event listing once, and a started event drops out of the listing, so a start Polymarket
    moved later (27 of 140 mapped markets, 2026-11-02..11: -15 to +135 min) stayed wrong in market_map, and every
    reader of COALESCE(pm_start, match_start) (the plays record's CLV, close and pre / live phase, the ledger's
    closing line, the price windows) used it. `rows`: [(match_key, market_kind, pm_market_id, start)]; the row must
    still be mapped to that same Polymarket market. content_hash is left as it is: it is the mapping plan's own hash,
    and a later plan that lists the moved start writes the same value. Grows with nothing (an update of existing rows).
    -> rows changed.

    SQL: UPDATE market_map SET pm_start = %s, updated_at = now() WHERE match_key = %s AND market_kind = %s
    AND status = 'mapped' AND pm_market_id = %s AND pm_start IS DISTINCT FROM %s."""
    changed = 0
    with _session(conn) as c, c.cursor() as cur:
        for key, kind, mid, start in rows:
            cur.execute("UPDATE market_map SET pm_start = %s, updated_at = now() WHERE match_key = %s "
                        "AND market_kind = %s AND status = 'mapped' AND pm_market_id = %s "
                        "AND pm_start IS DISTINCT FROM %s", (start, key, kind, mid, start))
            changed += max(cur.rowcount, 0)
    return changed


LEDGER_MARKET_KINDS = ("series", "map1", "map2")
LEDGER_ANCHOR_LEAD_MIN = 15       # the price "when the call went up": from this long before its publish time
LEDGER_ANCHOR_MIN_GAP_MIN = 60    # ... and at least this long before the start, so the price can still move


def ledger_market_prices(calls, kinds=LEDGER_MARKET_KINDS, conn=None):
    """The Polymarket prices the ledger's closing-line metrics read (ledger_metrics.market), for
    `calls` = [(match_key, published_at or None)], one per match. -> {(match_key, kind): {team_a,
    team_b, start, close_a, close_b, close_at, anchor_a, anchor_b, anchor_at}} for every mapped
    market of those matches. Read only; nothing is stored.
      close   each side's last 'history' point (5-minute, traded / mid) before the scheduled start
              (Polymarket's, else Faceoff's): the closing price, as market_history.load_cache reads it;
      anchor  each side's first point from LEDGER_ANCHOR_LEAD_MIN before the call's publish time to
              LEDGER_ANCHOR_MIN_GAP_MIN before the start: its 'history' price, else its 'book' mid (the
              market while the call stood). None for a call with no publish time (a reconstruction).
              Both sides are returned so the reader normalises the anchor exactly as the close.
    Every lookup is one LIMIT-1 range scan of market_prices' key (match_key, market_kind, side,
    source, observed_at), the source fixed in each; never a table scan. Grows per scored match
    (<= 3 rows each), read once a refresh.

    SQL: WITH q AS (unnest(keys, pubs)) SELECT m.match_key, m.market_kind, m.team_a, m.team_b, start,
    close a, close b, anchor a, anchor b FROM q JOIN market_map m (mapped, kind in kinds) LEFT JOIN
    LATERAL (last history point before start, per side) LEFT JOIN LATERAL (first history point in the
    anchor window, per side) LEFT JOIN LATERAL (first book point in the anchor window, per side)."""
    calls = list(calls)
    if not calls:
        return {}
    start = "COALESCE(m.pm_start, m.match_start)"
    key = "p.match_key = m.match_key AND p.market_kind = m.market_kind AND p.side = '{s}' AND p.source = '{src}' "
    close = ("LEFT JOIN LATERAL (SELECT p.price, p.observed_at FROM market_prices p WHERE " + key +
             f"AND p.observed_at < {start} ORDER BY p.observed_at DESC LIMIT 1) c{{s}} ON TRUE ")
    window = ("q.pub IS NOT NULL AND p.observed_at >= q.pub - make_interval(mins => %(lead)s) "
              f"AND p.observed_at <= {start} - make_interval(mins => %(gap)s) ")
    hist = ("LEFT JOIN LATERAL (SELECT p.price, p.observed_at FROM market_prices p WHERE " + key + "AND " + window +
            "AND p.price IS NOT NULL ORDER BY p.observed_at LIMIT 1) h{s} ON TRUE ")
    book = ("LEFT JOIN LATERAL (SELECT (p.best_bid + p.best_ask) / 2 AS price, p.observed_at FROM market_prices p "
            "WHERE " + key + "AND " + window + "AND p.best_bid IS NOT NULL AND p.best_ask IS NOT NULL "
            "ORDER BY p.observed_at LIMIT 1) k{s} ON TRUE ")
    joins = "".join(close.format(s=sd, src="history") + hist.format(s=sd, src="history") + book.format(s=sd, src="book")
                    for sd in ("a", "b"))
    sql = ("WITH q AS (SELECT * FROM unnest(%(keys)s::text[], %(pubs)s::timestamptz[]) AS t(match_key, pub)) "
           f"SELECT m.match_key, m.market_kind, m.team_a, m.team_b, {start}, ca.price, cb.price, ca.observed_at, "
           "COALESCE(ha.price, ka.price), COALESCE(hb.price, kb.price), COALESCE(ha.observed_at, ka.observed_at) "
           "FROM q JOIN market_map m ON m.match_key = q.match_key AND m.status = 'mapped' "
           "AND m.market_kind = ANY(%(kinds)s) " + joins)
    keys = ("team_a", "team_b", "start", "close_a", "close_b", "close_at", "anchor_a", "anchor_b", "anchor_at")
    with _session(conn) as c, c.cursor() as cur:
        cur.execute(sql, {"keys": [k for k, _ in calls], "pubs": [p for _, p in calls], "kinds": list(kinds),
                          "lead": LEDGER_ANCHOR_LEAD_MIN, "gap": LEDGER_ANCHOR_MIN_GAP_MIN})
        out = {}
        for r in cur.fetchall():
            d = dict(zip(keys, r[2:]))
            for k in ("start", "close_at", "anchor_at"):
                d[k] = _iso(d[k])
            out[(r[0], r[1])] = d
        return out


# ---- the live engine and the site build (Live Edge D/E, engine/live_engine.py; owner decision 2026-11-02) ----
ENGINE_TARGET_KEYS = ("match_key", "market_kind", "match_id", "event_slug", "team_a", "team_b", "best_of",
                      "pm_event_slug", "pm_market_id", "token_a", "token_b", "fee_schedule", "start")
ENGINE_TARGET_LIMIT = 2000        # rows a read returns at most (1 + best-of per match: ~400 matches)


def market_engine_targets(hours_back=4, days_ahead=14, limit=ENGINE_TARGET_LIMIT, conn=None):
    """The live engine's mapping: mapped markets whose scheduled start (Polymarket's, else
    Faceoff's) is within the last `hours_back` hours or the next `days_ahead` days, with what the
    engine polls (both tokens) and serves (teams, event, fee schedule): [{ENGINE_TARGET_KEYS}] by
    start, at most `limit`. Reads only those rows (index market_map_mapped_start). Grows per
    upcoming mapped match (market_map maps 14 days ahead), never with history.

    SQL: SELECT <cols> FROM market_map m WHERE status = 'mapped' AND COALESCE(pm_start, match_start)
    BETWEEN now() - back AND now() + ahead ORDER BY start, match_key, market_kind LIMIT n."""
    start = "COALESCE(m.pm_start, m.match_start)"
    with _session(conn) as c, c.cursor() as cur:
        cur.execute(f"SELECT m.match_key, m.market_kind, m.match_id, m.event_slug, m.team_a, m.team_b, m.best_of, "
                    f"m.pm_event_slug, m.pm_market_id, m.token_a, m.token_b, m.fee_schedule, {start} "
                    f"FROM market_map m WHERE m.status = 'mapped' "
                    f"AND {start} BETWEEN now() - make_interval(hours => %s) AND now() + make_interval(days => %s) "
                    f"ORDER BY 13, 1, 2 LIMIT %s", (hours_back, days_ahead, limit))
        return [dict(zip(ENGINE_TARGET_KEYS, r)) for r in cur.fetchall()]


# ---- ev_moments (migration 0014; engine/live_state.py record_moments). Growth: ~750 rows a month, kept (no fade) ----
EV_MOMENT_COLS = ("match_key", "moment", "observed_at", "side", "focus", "sit", "rung", "bo", "dog", "mid", "bid", "ask",
                  "fee_rate", "spread", "ask_depth_usd", "baseline", "pre_close", "model_prob", "model_lo", "model_hi",
                  "table_version", "estimate", "low", "high", "limit_central", "limit_strict", "limit_hold", "rating",
                  "quality", "posted")


RULES_COL = "rules_version"   # migration 0016; written and read only once it exists, so the engine can ship either side of it
_HAS_COL = set()


def _has_column(cur, table, col):
    """Whether `table` has `col` in this schema. A yes is remembered; a no is asked again next time (a migration may
    land while the engine runs). One catalog read, only on the engine's database cycle or an alert."""
    if (table, col) in _HAS_COL:
        return True
    cur.execute("SELECT 1 FROM information_schema.columns WHERE table_schema = current_schema() "
                "AND table_name = %s AND column_name = %s", (table, col))
    if cur.fetchone() is None:
        return False
    _HAS_COL.add((table, col))
    return True


def ev_moments_insert(rows, conn=None):
    """Insert ev_moments rows (dicts keyed by EV_MOMENT_COLS). A moment already stored for that match and side is
    skipped, so a restart repeats nothing. Insert-only. -> rows inserted.

    SQL: INSERT INTO ev_moments (<cols>) VALUES (...), ... ON CONFLICT DO NOTHING."""
    rows = list(rows)
    inserted = 0
    with _session(conn) as c, c.cursor() as cur:
        names = EV_MOMENT_COLS + ((RULES_COL,) if rows and _has_column(cur, "ev_moments", RULES_COL) else ())
        cols = ", ".join(names)
        one = "(" + ", ".join(["%s"] * len(names)) + ")"
        for i in range(0, len(rows), MARKET_PRICE_BATCH):
            chunk = rows[i:i + MARKET_PRICE_BATCH]
            cur.execute(f"INSERT INTO ev_moments ({cols}) VALUES {', '.join([one] * len(chunk))} ON CONFLICT DO NOTHING",
                        [r.get(k) for r in chunk for k in names])
            inserted += cur.rowcount
    return inserted


def edge_alert_insert(row, conn=None):
    """Log one raised alert (migration 0006; `rules_version` once migration 0016 is in). Later only outcome / outcome_at
    are filled."""
    with _session(conn) as c, c.cursor() as cur:
        rv = RULES_COL in row and _has_column(cur, "edge_alerts", RULES_COL)
        cur.execute("INSERT INTO edge_alerts (alert_at, match_key, market_kind, side, model_prob, market_price, gap, rule"
                    + (", rules_version" if rv else "") + ") VALUES (%(alert_at)s, %(match_key)s, %(market_kind)s, "
                    "%(side)s, %(model_prob)s, %(market_price)s, %(gap)s, %(rule)s" + (", %(rules_version)s" if rv else "")
                    + ") ON CONFLICT DO NOTHING", row)


def edge_alerts_raised(days=30, conn=None):
    """What has been raised lately, so a restart never posts it again: {(match_key, side, rule)}."""
    with _session(conn) as c, c.cursor() as cur:
        cur.execute("SELECT match_key, side, rule FROM edge_alerts WHERE alert_at > now() - make_interval(days => %s)", (days,))
        return {tuple(r) for r in cur.fetchall()}


# ---- results posts (engine/live_engine.py results_pass, in its database cycle; owner 2026-11-11). Read only ----
RESULT_CAND_KEYS = ("match_key", "market_kind", "match_id", "event_slug", "team_a", "team_b", "best_of", "pm_market_id",
                    "token_a", "token_b", "start")


def results_candidates(hours_back=48, settle_min=20, conn=None):
    """The matches whose result the engine may post: every mapped market (series and maps) of a match whose series
    market's scheduled start is between `hours_back` hours and `settle_min` minutes ago. -> [{RESULT_CAND_KEYS}].
    Growth: per mapped match in a 2-day window (~10 to 40 matches, ~4 rows each), never with history (index
    market_map_mapped_start).

    SQL: SELECT <cols> FROM market_map m WHERE status = 'mapped' AND match_key IN (SELECT match_key FROM market_map
    WHERE market_kind = 'series' AND status = 'mapped' AND COALESCE(pm_start, match_start) BETWEEN now() - back AND
    now() - settle)."""
    start = "COALESCE({p}.pm_start, {p}.match_start)"
    with _session(conn) as c, c.cursor() as cur:
        cur.execute(f"SELECT m.match_key, m.market_kind, m.match_id, m.event_slug, m.team_a, m.team_b, m.best_of, "
                    f"m.pm_market_id, m.token_a, m.token_b, {start.format(p='m')} FROM market_map m "
                    f"WHERE m.status = 'mapped' AND m.match_key IN (SELECT s.match_key FROM market_map s "
                    f"WHERE s.market_kind = 'series' AND s.status = 'mapped' AND {start.format(p='s')} BETWEEN "
                    f"now() - make_interval(hours => %s) AND now() - make_interval(mins => %s)) "
                    f"ORDER BY 11, 1, 2", (hours_back, settle_min))
        return [dict(zip(RESULT_CAND_KEYS, r)) for r in cur.fetchall()]


def our_series_result(team_a, team_b, start, conn=None):
    """Our own result of a match (Neon `series` / `maps`, written from Liquipedia by every refresh's db/pgsync.py):
    the series between the two teams dated within a day of `start`. -> {"winner", "maps": [map winners in play order],
    "series_id"} or None (not in our data yet, or two such series: ambiguous, so nothing is confirmed). Probes the
    series_team_a_date index; one row a match.

    SQL: SELECT series_id, date, winner, (SELECT array_agg(winner ORDER BY map_number) FROM maps ...) FROM series WHERE
    {team_a, team_b} = {a, b} AND date BETWEEN start::date - 1 AND start::date + 1."""
    with _session(conn) as c, c.cursor() as cur:
        cur.execute("SELECT s.series_id, s.date, s.winner, (SELECT array_agg(x.winner ORDER BY x.map_number) FROM maps x "
                    "WHERE x.series_id = s.series_id) FROM series s WHERE ((s.team_a = %s AND s.team_b = %s) OR "
                    "(s.team_a = %s AND s.team_b = %s)) AND s.date BETWEEN (%s::timestamptz AT TIME ZONE 'UTC')::date - 1 "
                    "AND (%s::timestamptz AT TIME ZONE 'UTC')::date + 1",
                    (team_a, team_b, team_b, team_a, start, start))
        rows = cur.fetchall()
    if not rows:
        return None
    from datetime import timezone
    day = start.astimezone(timezone.utc).date()
    same = [r for r in rows if r[1] == day]
    pick = same if same else rows
    if len(pick) != 1:
        return None
    sid, _d, winner, maps = pick[0]
    return {"series_id": sid, "winner": winner, "maps": list(maps or [])}


def pre_start_rows(match_key, start, window_min=15, conn=None):
    """The series market's last stored rows before `start`, per side: the engine's last 'book' row and the last
    'history' (Polymarket chart) point, each within `window_min` minutes before it. -> {"a": {"book": (at, bid, ask) or
    None, "chart": (at, price) or None}, "b": {...}}. Four primary-key probes.

    SQL: VALUES (side, source) x 4 LEFT JOIN LATERAL (SELECT observed_at, best_bid, best_ask, price FROM market_prices
    WHERE match_key = k AND market_kind = 'series' AND side = s AND source = src AND observed_at < start AND
    observed_at >= start - window ORDER BY observed_at DESC LIMIT 1)."""
    out = {"a": {"book": None, "chart": None}, "b": {"book": None, "chart": None}}
    with _session(conn) as c, c.cursor() as cur:
        cur.execute("SELECT v.side, v.src, p.observed_at, p.best_bid, p.best_ask, p.price FROM (VALUES ('a', 'book'), "
                    "('b', 'book'), ('a', 'history'), ('b', 'history')) AS v(side, src) LEFT JOIN LATERAL (SELECT "
                    "observed_at, best_bid, best_ask, price FROM market_prices WHERE match_key = %s AND "
                    "market_kind = 'series' AND side = v.side AND source = v.src AND observed_at < %s AND "
                    "observed_at >= %s::timestamptz - make_interval(mins => %s) ORDER BY observed_at DESC LIMIT 1) p "
                    "ON TRUE", (match_key, start, start, window_min))
        for side, src, at, bid, ask, price in cur.fetchall():
            if at is None:
                continue
            if src == "book":
                out[side]["book"] = (at, bid, ask)
            else:
                out[side]["chart"] = (at, price)
    return out


def result_posts(match_key, conn=None):
    """The results posts logged for one match: [(side, model_prob, rule)] (rules "result" / "correction"), oldest
    first. Index edge_alerts_match."""
    with _session(conn) as c, c.cursor() as cur:
        cur.execute("SELECT side, model_prob, rule FROM edge_alerts WHERE match_key = %s AND rule IN ('result', 'correction') "
                    "ORDER BY alert_at", (match_key,))
        return [tuple(r) for r in cur.fetchall()]


def posts_audit_inputs(days=30, conn=None):
    """What checks/engine_posts.py --db compares (read only): every edge_alerts row of the last `days` days with its
    market's teams, start and fee schedule, the alert's own ev_moments row (moment 'alert_<situation>_<side>'), and the
    side's stored 'book' rows from 3 minutes before to 3 minutes after it. -> {"alerts": [dict]}, each with "moment"
    (dict or None) and "books" [(observed_at, best_bid, best_ask)]. Growth: per alert (a few a day); every lookup probes
    an index (edge_alerts by time, ev_moments and market_prices by key)."""
    out = []
    with _session(conn) as c, c.cursor() as cur:
        cur.execute("SELECT a.alert_at, a.match_key, a.market_kind, a.side, a.model_prob, a.market_price, a.rule, m.team_a, "
                    "m.team_b, COALESCE(m.pm_start, m.match_start), m.fee_schedule FROM edge_alerts a LEFT JOIN market_map m "
                    "ON m.match_key = a.match_key AND m.market_kind = a.market_kind "
                    "WHERE a.alert_at > now() - make_interval(days => %s) ORDER BY a.alert_at, a.alert_id", (days,))
        keys = ("alert_at", "match_key", "market_kind", "side", "model_prob", "market_price", "rule", "team_a", "team_b",
                "start", "fee_schedule")
        rows = [dict(zip(keys, r)) for r in cur.fetchall()]
        for a in rows:
            sit = a["rule"].split(":", 1)[1] if a["rule"].startswith("upgrade:") else a["rule"]
            cur.execute("SELECT observed_at, bid, ask, fee_rate, rating FROM ev_moments WHERE match_key = %s AND moment = %s "
                        "AND side = %s LIMIT 1", (a["match_key"], f"alert_{sit}_{a['side']}", a["side"]))
            mo = cur.fetchone()
            a["moment"] = dict(zip(("observed_at", "bid", "ask", "fee_rate", "rating"), mo)) if mo else None
            cur.execute("SELECT observed_at, best_bid, best_ask FROM market_prices WHERE match_key = %s AND market_kind = %s "
                        "AND side = %s AND source = 'book' AND observed_at BETWEEN %s::timestamptz - interval '3 minutes' "
                        "AND %s::timestamptz + interval '3 minutes' ORDER BY observed_at",
                        (a["match_key"], a["market_kind"], a["side"], a["alert_at"], a["alert_at"]))
            a["books"] = [tuple(r) for r in cur.fetchall()]
            out.append(a)
    return {"alerts": out}


def market_site_index(hours_back=4, days_ahead=14, limit=ENGINE_TARGET_LIMIT, conn=None):
    """The site build's market index (viewer/build_viewer.py market_index): which upcoming or
    in-play matches have a mapped market, and of which kinds. Identity only: no token, no price.
    -> [{match_key, market_kind, pm_event_slug}] by start, at most `limit` (index
    market_map_mapped_start). Grows per upcoming mapped match, bounded by market_map's 14-day horizon.

    SQL: SELECT match_key, market_kind, pm_event_slug FROM market_map m WHERE status = 'mapped' AND
    COALESCE(pm_start, match_start) BETWEEN now() - back AND now() + ahead ORDER BY start LIMIT n."""
    start = "COALESCE(m.pm_start, m.match_start)"
    with _session(conn) as c, c.cursor() as cur:
        cur.execute(f"SELECT m.match_key, m.market_kind, m.pm_event_slug FROM market_map m WHERE m.status = 'mapped' "
                    f"AND {start} BETWEEN now() - make_interval(hours => %s) AND now() + make_interval(days => %s) "
                    f"ORDER BY {start}, 1, 2 LIMIT %s", (hours_back, days_ahead, limit))
        return [{"match_key": r[0], "market_kind": r[1], "pm_event_slug": r[2]} for r in cur.fetchall()]


# ---- the plays record (ledger/plays_record.py; the site build's Stats > Plays tab). Read only ----
PLAY_ALERT_COLS = ("alert_id", "alert_at", "match_key", "market_kind", "side", "model_prob", "market_price", "gap", "rule")
PLAY_MARKET_COLS = ("match_key", "market_kind", "match_id", "event_slug", "team_a", "team_b", "best_of", "start")
PLAY_PRICE_COLS = ("match_key", "market_kind", "side", "close", "close_at", "last", "last_at", "bid", "bid_at")


def plays_inputs(conn=None):
    """What the plays grader reads (ledger/plays_record.py): every edge_alerts row, every ev_moments row, the
    market_map row of each market they name, and per side of those markets the closing price (the last 'history'
    point before the scheduled start), the last 'history' point (the settlement: Polymarket's price runs to ~1 or ~0
    once the market resolves) and the last 'book' best bid (the same, from the engine's books). -> {"alerts",
    "moments", "markets", "prices"}, lists of dicts (timestamps as ISO strings). Read only.
    Growth: edge_alerts per alert (a few a day), ev_moments ~750 rows a month (both kept forever), markets and prices
    per alerted or rated market (one row a market, two a side). Every price lookup probes market_prices by its key;
    never a table scan. Read once a site build (~10k moments a year: well under a second for years).

    SQL: SELECT ... FROM edge_alerts; SELECT ... FROM ev_moments; WITH k AS (the alerted / rated markets) SELECT
    market_map row, LATERAL (last history point before start), LATERAL (last history point), LATERAL (last book bid)."""
    mcols = ", ".join(EV_MOMENT_COLS)
    start = "COALESCE(m.pm_start, m.match_start)"
    last = ("LEFT JOIN LATERAL (SELECT p.{v} AS v, p.observed_at FROM market_prices p WHERE p.match_key = m.match_key "
            "AND p.market_kind = m.market_kind AND p.side = s.side AND p.source = '{src}' AND p.{v} IS NOT NULL {cond} "
            "ORDER BY p.observed_at DESC LIMIT 1) {name} ON TRUE ")
    with _session(conn) as c, c.cursor() as cur:
        rv = {t: RULES_COL if _has_column(cur, t, RULES_COL) else f"NULL AS {RULES_COL}" for t in ("edge_alerts", "ev_moments")}
        cur.execute(f"SELECT {', '.join(PLAY_ALERT_COLS)}, {rv['edge_alerts']} FROM edge_alerts ORDER BY alert_at, alert_id")
        alerts = [dict(zip(PLAY_ALERT_COLS + (RULES_COL,), r)) for r in cur.fetchall()]
        cur.execute(f"SELECT {mcols}, {rv['ev_moments']} FROM ev_moments ORDER BY observed_at, moment_id")
        moments = [dict(zip(EV_MOMENT_COLS + (RULES_COL,), r)) for r in cur.fetchall()]
        keys = sorted({(a["match_key"], a["market_kind"]) for a in alerts} | {(x["match_key"], "series") for x in moments})
        markets, prices = [], []
        if keys:
            q = ("WITH k AS (SELECT * FROM unnest(%s::text[], %s::text[]) AS t(match_key, market_kind)) "
                 f"SELECT m.match_key, m.market_kind, m.match_id, m.event_slug, m.team_a, m.team_b, m.best_of, {start} "
                 "FROM k JOIN market_map m USING (match_key, market_kind)")
            args = ([k for k, _ in keys], [x for _, x in keys])
            cur.execute(q, args)
            markets = [dict(zip(PLAY_MARKET_COLS, r)) for r in cur.fetchall()]
            cur.execute("WITH k AS (SELECT * FROM unnest(%s::text[], %s::text[]) AS t(match_key, market_kind)) "
                        "SELECT m.match_key, m.market_kind, s.side, c.v, c.observed_at, l.v, l.observed_at, b.v, b.observed_at "
                        "FROM k JOIN market_map m USING (match_key, market_kind) CROSS JOIN (VALUES ('a'), ('b')) AS s(side) "
                        + last.format(v="price", src="history", cond=f"AND p.observed_at < {start}", name="c")
                        + last.format(v="price", src="history", cond="", name="l")
                        + last.format(v="best_bid", src="book", cond="", name="b"), args)
            prices = [dict(zip(PLAY_PRICE_COLS, r)) for r in cur.fetchall()]
    for rows, cols in ((alerts, ("alert_at",)), (moments, ("observed_at",)), (markets, ("start",)),
                       (prices, ("close_at", "last_at", "bid_at"))):
        for r in rows:
            for k in cols:
                r[k] = _iso(r[k])
    return {"alerts": alerts, "moments": moments, "markets": markets, "prices": prices}
