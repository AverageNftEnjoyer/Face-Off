#!/usr/bin/env python3
"""
ledger_queries.py -- the prediction ledger's SQL (ADR-L4, migration 0002): its rows, head
and appends, the audit steps, and the Polymarket prices its closing-line metrics read.

Split out of db/queries.py on 2026-11-16; queries re-exports every name below for one
release. Same contract as queries.py: each function takes an optional `conn` (None:
its own connection, committed and closed; given: the caller owns the transaction) and
raises pgconn.DBUnavailable / pgconn.DBError with redacted messages.
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402,F401  (puts every code folder on sys.path)

from pgconn import DBError  # noqa: E402
from queries import _iso, _session  # noqa: E402  (the shared session and row helpers)

LEDGER_WRITER = "faceoff_ledger_writer"    # INSERT / SELECT only (migration 0002)
LEDGER_LOCK = 0x6661636531                 # "face1": serialises ledger appends
LEDGER_GUARDS = ("prediction_ledger_extend", "prediction_ledger_no_rewrite", "prediction_ledger_no_truncate")
AUDIT_STEP_COLS = ("from_id", "to_id", "pair_x", "pair_y", "same_match", "class", "p_from", "p_to",
                   "origin_to", "published_at_to", "flag_id", "delta")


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
