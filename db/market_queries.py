#!/usr/bin/env python3
"""
market_queries.py -- the Live Edge SQL: market_map, market_prices, market_record_runs,
the live engine's reads and writes (ev_moments, edge_alerts, results posts), the site
build's market index and the plays record's inputs.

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

from queries import _iso, _session  # noqa: E402  (the shared session and row helpers)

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



def market_record_run_insert(mode, ok, summary, error=None, workflow_run=None, conn=None):
    """One market_record_runs row (migration 0007): a recorder pass that reached the database,
    what it did (`summary`, a JSON object) or the error that stopped it. Insert-only.

    SQL: INSERT INTO market_record_runs (mode, workflow_run, ok, summary, error) VALUES (...)."""
    with _session(conn) as c, c.cursor() as cur:
        cur.execute("INSERT INTO market_record_runs (mode, workflow_run, ok, summary, error) "
                    "VALUES (%s, %s, %s, %s::jsonb, %s)",
                    (mode, workflow_run, bool(ok), json.dumps(summary, sort_keys=True, default=str), error))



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
    "map_rows": [{"n", "name", "winner", "rounds": (winner's rounds, loser's) or None}] in play order (the play grades'
    map-by-map line, engine/live_alerts.py), "series_id"} or None (not in our data yet, or two such series: ambiguous,
    so nothing is confirmed). Probes the series_team_a_date index, then the maps primary key; one row a match (a
    handful of maps).

    SQL: SELECT series_id, date, winner, team_a, m.* FROM series s LEFT JOIN LATERAL (SELECT array_agg(winner),
    array_agg(map_name), array_agg(score_a), array_agg(score_b) ORDER BY map_number FROM maps ...) m WHERE
    {team_a, team_b} = {a, b} AND date BETWEEN start::date - 1 AND start::date + 1."""
    with _session(conn) as c, c.cursor() as cur:
        cur.execute("SELECT s.series_id, s.date, s.winner, s.team_a, m.w, m.n, m.sa, m.sb FROM series s LEFT JOIN LATERAL "
                    "(SELECT array_agg(x.winner ORDER BY x.map_number) w, array_agg(x.map_name ORDER BY x.map_number) n, "
                    "array_agg(x.score_a ORDER BY x.map_number) sa, array_agg(x.score_b ORDER BY x.map_number) sb "
                    "FROM maps x WHERE x.series_id = s.series_id) m ON TRUE WHERE ((s.team_a = %s AND s.team_b = %s) OR "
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
    sid, _d, winner, sa_team, maps, names, sa, sb = pick[0]
    maps = list(maps or [])
    names, sa, sb = list(names or []), list(sa or []), list(sb or [])
    detail = []
    for i, w in enumerate(maps):
        a_, b_ = (sa[i] if i < len(sa) else None), (sb[i] if i < len(sb) else None)
        rounds = None if a_ is None or b_ is None else (a_, b_) if w == sa_team else (b_, a_)
        detail.append({"n": i + 1, "name": names[i] if i < len(names) else None, "winner": w, "rounds": rounds})
    return {"series_id": sid, "winner": winner, "maps": maps, "map_rows": detail}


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


PLAY_POST_KEYS = ("alert_at", "market_kind", "side", "model_prob", "market_price", "gap", "rule", "rating")


def play_posts(match_key, conn=None):
    """Every edge_alerts row of one match, oldest first, each with the rating of its own rated moment (ev_moments
    'alert_<rule>_<side>'; None for results posts and grades): what engine/live_alerts.py play_grades reads to grade the
    match's plays once its result is posted. -> [{PLAY_POST_KEYS}]. Growth: per alert of one match (a handful); index
    edge_alerts_match, then one ev_moments key probe a row.

    SQL: SELECT a.<cols>, e.rating FROM edge_alerts a LEFT JOIN LATERAL (SELECT rating FROM ev_moments WHERE match_key =
    a.match_key AND moment = 'alert_' || a.rule || '_' || a.side AND side = a.side LIMIT 1) e ON TRUE WHERE a.match_key = k."""
    with _session(conn) as c, c.cursor() as cur:
        cur.execute("SELECT a.alert_at, a.market_kind, a.side, a.model_prob, a.market_price, a.gap, a.rule, e.rating "
                    "FROM edge_alerts a LEFT JOIN LATERAL (SELECT x.rating FROM ev_moments x WHERE x.match_key = a.match_key "
                    "AND x.moment = 'alert_' || a.rule || '_' || a.side AND x.side = a.side LIMIT 1) e ON TRUE "
                    "WHERE a.match_key = %s ORDER BY a.alert_at, a.alert_id", (match_key,))
        return [dict(zip(PLAY_POST_KEYS, r)) for r in cur.fetchall()]


def posts_audit_inputs(days=30, conn=None):
    """What checks/engine_posts.py --db compares (read only): every edge_alerts row of the last `days` days with its
    market's teams, start and fee schedule, the alert's own ev_moments row (moment 'alert_<situation>_<side>'), and the
    side's stored 'book' rows from 3 minutes before to 3 minutes after it. -> {"alerts": [dict]}, each with "moment"
    (dict or None) and "books" [(observed_at, best_bid, best_ask)]. Growth: per alert (a few a day); every lookup probes
    an index (edge_alerts by time, ev_moments and market_prices by key)."""
    out = []
    with _session(conn) as c, c.cursor() as cur:
        cur.execute("SELECT a.alert_at, a.match_key, a.market_kind, a.side, a.model_prob, a.market_price, a.gap, a.rule, "
                    "m.team_a, m.team_b, COALESCE(m.pm_start, m.match_start), m.fee_schedule FROM edge_alerts a LEFT JOIN market_map m "
                    "ON m.match_key = a.match_key AND m.market_kind = a.market_kind "
                    "WHERE a.alert_at > now() - make_interval(days => %s) ORDER BY a.alert_at, a.alert_id", (days,))
        keys = ("alert_at", "match_key", "market_kind", "side", "model_prob", "market_price", "gap", "rule", "team_a",
                "team_b", "start", "fee_schedule")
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
