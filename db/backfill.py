#!/usr/bin/env python3
"""
backfill.py -- loads the JSON history into Postgres and verifies it.

USAGE (repo root):
    python db/backfill.py [--since YYYY-MM-DD] [--until YYYY-MM-DD] [--month YYYY-MM]
                          [--all] [--table series|maps|player_map_stats|predictions ...]
                          [--dry-run] [--report PATH]

Window: by default the 90 days up to the newest series date in
data/matches.json; --month one calendar month; --since / --until an explicit
range (a missing end is open: the oldest / newest date in the data); --all
the full history (also deletes rows of a source dated outside the data).

Tables run in the order series -> maps -> player_map_stats -> predictions:
  series, maps        queries.upsert_series per source (main = matches.json,
                      lower = matches_lower.json): both tables in one call, so
                      --table series and --table maps each run that step.
  player_map_stats    scoreboard.parse_scoreboard over the cached event pages
                      of the window's series (lpfetch cache only, no network);
                      0 rows today: no source carries per-player K-D yet.
  predictions         the walk-forward out-of-fold picks
                      (walkforward.oof_picks), model_version
                      walkforward-<SHIPPED_FIT_END>, source 'walkforward'.

One transaction per (table, source, month chunk). A failed chunk is rolled
back and reported, the run goes on and exits 1 at the end; every write is an
idempotent upsert / snapshot reconcile, so re-running resumes cleanly.
migrate.migrate() runs first. --dry-run rolls every chunk back (reports what
would change); with no database (unset URL, no driver, unreachable) it
reports the JSON-side counts and exits 0.

Verification report (stdout, and JSON at --report PATH): per table and
source, rows in the JSON window vs rows in Postgres for the window, the
write counts, and a mismatch list (ids missing on either side, record order,
field diffs; every id of the window is compared field by field, through
queries.records_between / pgrows). Exit 0 only when no chunk failed and
every mismatch is explained (a dry run's are).
The DATABASE_URL is read by pgconn only and never printed.
"""
import argparse
import calendar
import json
import os
import sys
import time
from datetime import date, timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402  (puts every code folder on sys.path)

import pgconn  # noqa: E402
import pgrows  # noqa: E402
import queries  # noqa: E402
import scoreboard  # noqa: E402
import walkforward  # noqa: E402

TABLES = ("series", "maps", "player_map_stats", "predictions")
FILES = {"main": "matches.json", "lower": "matches_lower.json"}
MODEL_VERSION = f"walkforward-{walkforward.SHIPPED_FIT_END}"
DEFAULT_DAYS = 90
MAX_LISTED = 50          # mismatch entries listed per table/source (the total is always counted)
PMS_NOTE = "0 rows: no source carries per-player K-D yet"


def log(msg):
    print(msg, file=sys.stderr, flush=True)


# ------------------------------------------------------------------ arguments / window
def _day(s):
    try:
        return date.fromisoformat(s).isoformat()
    except ValueError:
        raise argparse.ArgumentTypeError(f"{s!r} is not YYYY-MM-DD") from None


def _month(s):
    try:
        y, m = s.split("-")
        if len(y) != 4 or len(m) != 2:
            raise ValueError
        date(int(y), int(m), 1)
    except ValueError:
        raise argparse.ArgumentTypeError(f"{s!r} is not YYYY-MM") from None
    return s


def parser():
    ap = argparse.ArgumentParser(
        prog="db/backfill.py", description="Load the JSON history into Postgres and verify it.",
        epilog="series and maps are written together (queries.upsert_series), so --table series or "
               "--table maps runs that step for both. player_map_stats has no data source yet (0 rows). "
               "predictions = the walk-forward out-of-fold picks; computing them takes about a minute "
               "(--all: a few minutes).")
    ap.add_argument("--since", type=_day, help="first day (inclusive)")
    ap.add_argument("--until", type=_day, help="last day (inclusive)")
    ap.add_argument("--month", type=_month, help="one calendar month YYYY-MM")
    ap.add_argument("--all", action="store_true", help="full history")
    ap.add_argument("--table", nargs="+", action="extend", choices=TABLES, metavar="TABLE",
                    help="tables to load: " + ", ".join(TABLES) + " (default: all)")
    ap.add_argument("--dry-run", action="store_true", help="report what would change; write nothing")
    ap.add_argument("--report", metavar="PATH", help="also write the report as JSON to PATH")
    return ap


def parse_args(argv=None):
    ap = parser()
    a = ap.parse_args(argv)
    if a.month and (a.since or a.until or a.all):
        ap.error("--month cannot be combined with --since / --until / --all")
    if a.all and (a.since or a.until):
        ap.error("--all cannot be combined with --since / --until")
    if a.since and a.until and a.since > a.until:
        ap.error("--since is after --until")
    a.tables = [t for t in TABLES if t in (a.table or TABLES)]
    return a


def load_files():
    out = {}
    for source, name in FILES.items():
        with open(os.path.join(paths.DATA, name), encoding="utf-8") as f:
            out[source] = json.load(f)
    return out


def window(a, files):
    """(since, until, full): the inclusive date window. full = --all."""
    dates = [r["date"] for recs in files.values() for r in recs]
    if a.all:
        return min(dates), max(dates), True
    if a.month:
        y, m = map(int, a.month.split("-"))
        return date(y, m, 1).isoformat(), date(y, m, calendar.monthrange(y, m)[1]).isoformat(), False
    if a.since or a.until:
        return a.since or min(dates), a.until or max(dates), False
    newest = max(r["date"] for r in files["main"])
    return (date.fromisoformat(newest) - timedelta(days=DEFAULT_DAYS - 1)).isoformat(), newest, False


def month_chunks(since, until):
    """[(lo, hi)]: the calendar months of [since, until], clipped to it."""
    lo, end = date.fromisoformat(since), date.fromisoformat(until)
    out = []
    while lo <= end:
        last = date(lo.year, lo.month, calendar.monthrange(lo.year, lo.month)[1])
        hi = min(last, end)
        out.append((lo.isoformat(), hi.isoformat()))
        lo = last + timedelta(days=1)
    return out


def chunk_bounds(chunks, i, full):
    """The date_from / date_to a chunk writes and reconciles; with --all the
    first and last chunk are open-ended so rows outside the data go too."""
    lo, hi = chunks[i]
    if full:
        lo = None if i == 0 else lo
        hi = None if i == len(chunks) - 1 else hi
    return lo, hi


def _inside(d, lo, hi):
    return (lo is None or d >= lo) and (hi is None or d <= hi)


# ------------------------------------------------------------------ rows
def prediction_rows(picks):
    """walkforward.oof_picks() dicts -> predictions rows (queries.PRED_COLS)."""
    out = []
    for p in picks:
        lo, hi = p["interval"] if p.get("interval") else (None, None)
        out.append({"series_id": p["match_id"], "model_version": MODEL_VERSION, "source": "walkforward",
                    "date": p["date"], "event": p["event"], "team_a": p["team_a"], "team_b": p["team_b"],
                    "best_of": p["best_of"], "predicted_prob": p["p"], "predicted_scoreline": p["scoreline"],
                    "interval_lo": lo, "interval_hi": hi, "elo_prob": p["p_elo"],
                    "actual_winner": p["winner"], "actual_scoreline": p["actual_scoreline"]})
    return out


def scoreboard_rows(files, lo, hi):
    """(rows, pages_found, pages_wanted): parse_scoreboard over the cached
    event pages of the window's series (cache only, never the network)."""
    import lpfetch
    pages = sorted({r["event_page"] for recs in files.values() for r in recs
                    if r.get("event_page") and _inside(r["date"], lo, hi)})
    cache = lpfetch.cached_pages()
    rows, found = [], 0
    for title in pages:
        hit = cache.get(title)
        if hit is None:
            continue
        found += 1
        rows += scoreboard.parse_scoreboard(hit[1])
    return rows, found, len(pages)


# ------------------------------------------------------------------ verification
def _diff_records(js, pg):
    """Field diffs between two records of one id (maps compared map by map)."""
    out = []
    if list(js) != list(pg):
        out.append({"field": "__keys__", "json": list(js), "postgres": list(pg)})
    for k in js:
        if k == "maps":
            a, b = js.get("maps") or [], pg.get("maps") or []
            for n in range(max(len(a), len(b))):
                x = a[n] if n < len(a) else None
                y = b[n] if n < len(b) else None
                if x != y:
                    out.append({"field": f"maps[{n + 1}]", "json": x, "postgres": y})
        elif js.get(k) != pg.get(k) or type(js.get(k)) is not type(pg.get(k)):
            out.append({"field": k, "json": js.get(k), "postgres": pg.get(k)})
    return out


def compare_series(js_recs, pg_recs):
    """(series mismatches, maps mismatches) between the JSON window and the
    Postgres window of one source."""
    js = {r["match_id"]: r for r in js_recs}
    pg = {r["match_id"]: r for r in pg_recs}
    s_mm, m_mm = [], []
    for sid in js.keys() - pg.keys():
        s_mm.append({"id": sid, "kind": "missing in postgres"})
    for sid in pg.keys() - js.keys():
        s_mm.append({"id": sid, "kind": "missing in json"})
    common = [r["match_id"] for r in js_recs if r["match_id"] in pg]
    if common != [r["match_id"] for r in pg_recs if r["match_id"] in js]:
        s_mm.append({"id": None, "kind": "record order differs from file order"})
    for sid in common:
        d = _diff_records(js[sid], pg[sid])
        sd = [x for x in d if not x["field"].startswith("maps[")]
        md = [x for x in d if x["field"].startswith("maps[")]
        if sd:
            s_mm.append({"id": sid, "kind": "field diff", "fields": sd})
        if md:
            m_mm.append({"id": sid, "kind": "field diff", "fields": md})
    for sid in js.keys() - pg.keys():
        if js[sid].get("maps"):
            m_mm.append({"id": sid, "kind": "missing in postgres", "maps": len(js[sid]["maps"])})
    for sid in pg.keys() - js.keys():
        if pg[sid].get("maps"):
            m_mm.append({"id": sid, "kind": "missing in json", "maps": len(pg[sid]["maps"])})
    return sorted(s_mm, key=lambda x: str(x["id"])), sorted(m_mm, key=lambda x: str(x["id"]))


def compare_predictions(js_rows, pg_rows):
    js = {r["series_id"]: r for r in js_rows}
    pg = {r["series_id"]: r for r in pg_rows}
    mm = [{"id": i, "kind": "missing in postgres"} for i in js.keys() - pg.keys()]
    mm += [{"id": i, "kind": "missing in json"} for i in pg.keys() - js.keys()]
    for i in js.keys() & pg.keys():
        d = [{"field": k, "json": js[i].get(k), "postgres": pg[i].get(k)} for k in queries.PRED_COLS
             if js[i].get(k) != pg[i].get(k) or type(js[i].get(k)) is not type(pg[i].get(k))]
        if d:
            mm.append({"id": i, "kind": "field diff", "fields": d})
    return sorted(mm, key=lambda x: str(x["id"]))


def _entry(table, source, json_n, pg_n, mismatches, explain=None):
    return {"table": table, "source": source, "json": json_n, "postgres": pg_n,
            "mismatches": len(mismatches), "mismatch_list": mismatches[:MAX_LISTED],
            "explained": explain if mismatches or explain else None}


def verify(conn, files, rows_pred, lo, hi, full, tables, dry_run):
    """Report entries for the selected tables (conn None = JSON side only)."""
    vlo, vhi = (None, None) if full else (lo, hi)
    dry = "dry run: nothing was written" if dry_run else None
    out = []
    counts = queries.window_counts(vlo, vhi, MODEL_VERSION, conn=conn) if conn is not None else None
    if "series" in tables or "maps" in tables:
        for source in pgrows.SOURCES:
            js = [r for r in files[source] if _inside(r["date"], vlo, vhi)]
            js_maps = sum(len(r.get("maps") or []) for r in js)
            if conn is None:
                out.append(_entry("series", source, len(js), None, []))
                out.append(_entry("maps", source, js_maps, None, []))
                continue
            pg = queries.records_between(source, vlo, vhi, conn=conn)
            s_mm, m_mm = compare_series(js, pg)
            out.append(_entry("series", source, len(js), counts[f"series.{source}"], s_mm, dry if s_mm else None))
            out.append(_entry("maps", source, js_maps, counts[f"maps.{source}"], m_mm, dry if m_mm else None))
    if "player_map_stats" in tables:
        out.append(_entry("player_map_stats", "-", 0, None if conn is None else counts["player_map_stats"], [],
                          PMS_NOTE))
    if "predictions" in tables and rows_pred is not None:
        if conn is None:
            out.append(_entry("predictions", "walkforward", len(rows_pred), None, []))
        else:
            pg = [r for r in queries.prediction_history(MODEL_VERSION, conn=conn) if _inside(r["date"], vlo, vhi)]
            mm = compare_predictions(rows_pred, pg)
            why = dry
            if mm and not dry_run and all(m["kind"] == "field diff" for m in mm):
                why = ("pick fields frozen by the predictions rule (actual_winner set); delete these "
                       f"{MODEL_VERSION} rows and re-run to rewrite them")
            out.append(_entry("predictions", "walkforward", len(rows_pred), counts["predictions"], mm,
                              why if mm else None))
    return out


# ------------------------------------------------------------------ run
def _add(total, n):
    for k, v in n.items():
        total[k] = total.get(k, 0) + v


class Loader:
    """Runs the chunked writes on one connection; a failed chunk is rolled
    back (reconnecting when the connection itself broke) and recorded."""

    def __init__(self, conn, dry_run):
        self.conn, self.dry_run = conn, dry_run
        self.failures = []
        self.writes = {}       # (table, source) -> {"inserted", ...}
        self.chunks = 0

    def chunk(self, label, fn):
        t = time.time()
        try:
            res = fn(self.conn)
            if self.dry_run:
                self.conn.rollback()
            else:
                self.conn.commit()
        except Exception as e:
            err = pgconn.redact(str(pgconn.as_db_error(e)))
            try:
                self.conn.rollback()
            except Exception:
                try:
                    self.conn.close()
                except Exception:
                    pass
                self.conn = pgconn.connect()
            self.failures.append({"chunk": label, "error": err})
            log(f"  {label}: FAILED, rolled back ({err})")
            return None
        self.chunks += 1
        log(f"  {label}: {json.dumps(res, sort_keys=True)} ({time.time() - t:.1f}s)")
        return res


def run(a, conn_factory=None):
    """The whole backfill for parsed arguments `a`; returns (exit code, report)."""
    t0 = time.time()
    files = load_files()
    lo, hi, full = window(a, files)
    chunks = month_chunks(lo, hi)
    tables = a.tables
    note = []
    conn = None
    connect = conn_factory or pgconn.connect
    if pgconn.configured() or conn_factory:
        try:
            conn = connect()
        except pgconn.DBError as e:
            if not a.dry_run:
                print(f"backfill: {e}", file=sys.stderr)
                return 2, None
            note.append(f"no database ({e}): JSON-side counts only")
    elif not a.dry_run:
        print("backfill: DATABASE_URL is not set (environment or .env)", file=sys.stderr)
        return 2, None
    else:
        note.append("DATABASE_URL is not set: JSON-side counts only")

    timings = {}
    loader = None
    rows_pred = None
    try:
        if conn is not None:
            import migrate
            if a.dry_run:
                pending = [v for v, _, state, _ in migrate.status(conn) if state == "pending"]
                if pending:
                    note.append(f"migrations {', '.join(pending)} not applied (dry run applies nothing): "
                                "JSON-side counts only")
                    conn.close()
                    conn = None
            else:
                applied = migrate.migrate(conn)
                note.append(f"migrate: applied {', '.join(applied)}" if applied else "migrate: up to date")
        loader = Loader(conn, a.dry_run) if conn is not None else None
        log(f"backfill: window {lo}..{hi}{' (full history)' if full else ''}, {len(chunks)} month chunk(s), "
            f"tables {', '.join(tables)}{', DRY RUN' if a.dry_run else ''}")

        if "series" in tables or "maps" in tables:
            t = time.time()
            for source in pgrows.SOURCES:
                for i, (clo, chi) in enumerate(chunks):
                    if loader is None:
                        break
                    dfrom, dto = chunk_bounds(chunks, i, full)
                    res = loader.chunk(f"series+maps {source} {clo[:7]}",
                                       lambda c, s=source, f=dfrom, u=dto: queries.upsert_series(c, s, files[s], f, u))
                    if res:
                        _add(loader.writes.setdefault(("series", source), {}), res["series"])
                        _add(loader.writes.setdefault(("maps", source), {}), res["maps"])
            timings["series+maps"] = round(time.time() - t, 1)

        if "player_map_stats" in tables:
            t = time.time()
            rows, found, wanted = scoreboard_rows(files, None if full else lo, None if full else hi)
            note.append(f"player_map_stats: parse_scoreboard over {found} of {wanted} cached event pages "
                        f"-> {len(rows)} rows" + (": no source carries per-player K-D yet" if not rows else ""))
            if rows and loader is not None:
                dates = {r["match_id"]: r["date"] for recs in files.values() for r in recs}
                for i, (clo, chi) in enumerate(chunks):
                    part = [x for x in rows if _inside(dates.get(scoreboard.as_dict(x)["series_id"], ""), clo, chi)]
                    if part:
                        res = loader.chunk(f"player_map_stats {clo[:7]}",
                                           lambda c, p=part: queries.upsert_player_map_stats(c, p))
                        if res:
                            _add(loader.writes.setdefault(("player_map_stats", "-"), {}), res)
            timings["player_map_stats"] = round(time.time() - t, 1)

        if "predictions" in tables:
            t = time.time()
            log("predictions: computing the walk-forward out-of-fold picks (about a minute; more with --all)")
            picks = walkforward.oof_picks(since=None if full else lo, until=None if full else hi,
                                          progress=lambda s: log("  " + s))
            rows_pred = prediction_rows(picks)
            log(f"predictions: {len(rows_pred)} picks in the window ({time.time() - t:.1f}s)")
            for i, (clo, chi) in enumerate(chunks):
                if loader is None:
                    break
                dfrom, dto = chunk_bounds(chunks, i, full)
                part = [r for r in rows_pred if _inside(r["date"], dfrom, dto)]

                def write(c, part=part, dfrom=dfrom, dto=dto):
                    n = queries.record_predictions(part, conn=c)
                    n["deleted"] = queries.delete_predictions(c, MODEL_VERSION, [r["series_id"] for r in part],
                                                              dfrom, dto)
                    return n
                res = loader.chunk(f"predictions {clo[:7]}", write)
                if res:
                    _add(loader.writes.setdefault(("predictions", "walkforward"), {}), res)
            timings["predictions"] = round(time.time() - t, 1)

        t = time.time()
        conn = loader.conn if loader is not None else None
        entries = verify(conn, files, rows_pred, lo, hi, full, tables, a.dry_run)
        timings["verify"] = round(time.time() - t, 1)
    finally:
        c = loader.conn if loader is not None else conn
        if c is not None:
            try:
                c.rollback()
                c.close()
            except Exception:
                pass

    for e in entries:
        e["writes"] = (loader.writes.get((e["table"], e["source"])) if loader is not None else None)
    failures = loader.failures if loader is not None else []
    unexplained = sum(e["mismatches"] for e in entries if e["mismatches"] and not e["explained"])
    timings["total"] = round(time.time() - t0, 1)
    report = {"window": [lo, hi], "full_history": full, "month_chunks": len(chunks), "tables": tables,
              "dry_run": bool(a.dry_run), "database": loader is not None,
              "schema": pgconn.schema_name(), "model_version": MODEL_VERSION, "notes": note,
              "entries": entries, "failed_chunks": failures, "unexplained_mismatches": unexplained,
              "timings_s": timings}
    code = 1 if failures or unexplained else 0
    report["exit"] = code
    return code, report


def render(rep):
    L = [f"backfill window {rep['window'][0]}..{rep['window'][1]}"
         f"{' (full history)' if rep['full_history'] else ''}: {rep['month_chunks']} month chunk(s), "
         f"schema {rep['schema']}{', DRY RUN' if rep['dry_run'] else ''}"
         f"{'' if rep['database'] else ', no database'}"]
    L += [f"  note: {n}" for n in rep["notes"]]
    L.append("")
    head = f"{'table':<17} {'source':<12} {'json':>7} {'postgres':>8}  {'ins':>6} {'upd':>6} {'del':>6} {'same':>6}  mismatches"
    L += [head, "-" * len(head)]
    for e in rep["entries"]:
        w = e["writes"] or {}
        cell = (lambda k: f"{w[k]:>6}" if k in w else f"{'-':>6}")
        pgn = "-" if e["postgres"] is None else e["postgres"]
        mm = str(e["mismatches"]) + (f" ({e['explained']})" if e["explained"] else "")
        L.append(f"{e['table']:<17} {e['source']:<12} {e['json']:>7} {pgn:>8}  {cell('inserted')} {cell('updated')} "
                 f"{cell('deleted')} {cell('unchanged')}  {mm}")
    for e in rep["entries"]:
        for m in e["mismatch_list"]:
            L.append(f"  {e['table']}/{e['source']}: {m['kind']} {m.get('id') or ''}"
                     + (" " + ", ".join(f["field"] for f in m["fields"]) if m.get("fields") else ""))
        if e["mismatches"] > len(e["mismatch_list"]):
            L.append(f"  {e['table']}/{e['source']}: ... {e['mismatches'] - len(e['mismatch_list'])} more")
    L.append("")
    for f in rep["failed_chunks"]:
        L.append(f"FAILED chunk {f['chunk']}: {f['error']}")
    L.append("timings: " + ", ".join(f"{k} {v}s" for k, v in rep["timings_s"].items()))
    L.append(f"result: {'OK' if rep['exit'] == 0 else 'FAILED'} ({len(rep['failed_chunks'])} failed chunk(s), "
             f"{rep['unexplained_mismatches']} unexplained mismatch(es))")
    return "\n".join(L)


def main(argv=None):
    a = parse_args(argv)
    code, rep = run(a)
    if rep is None:
        return code
    print(render(rep))
    if a.report:
        with open(a.report, "w", encoding="utf-8") as f:
            json.dump(rep, f, indent=1, ensure_ascii=False, default=str)
        print(f"wrote {a.report}")
    return code


if __name__ == "__main__":
    sys.exit(main())
