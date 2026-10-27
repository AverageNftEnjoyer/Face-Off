#!/usr/bin/env python3
"""
pgsync.py -- dual-write after a refresh: copy the JSON data into Postgres
(Neon). The JSON files stay authoritative; this never fails a run.

    python db/pgsync.py [--status-file PATH] [--bundle PATH]

Exit code is always 0. Contract: docs/database/postgres-migration.md, "Dual-write".

- DATABASE_URL unset (environment or .env): one line, nothing written, no
  status key: the pipeline behaves exactly as without a database.
- Else, each step its own transaction on one connection:
    migrate        db/migrate.py (a re-run applies nothing)
    series.main    queries.upsert_series(data/matches.json, whole file)
    series.lower   queries.upsert_series(data/matches_lower.json)
    map_rounds     queries.upsert_map_rounds: rounds by half, side and overtime of every
                   map of matches.json, parsed in memory from the cached pages
                   (collectors/map_rounds.py; model data only, nothing under data/);
                   soft: a failure is rolled back and warned, the other steps go on
    picks          the live picks the page published: every event match with
                   a "pred" in viewer/data-bundle.json (the daily workflow
                   builds it; the live workflow does not, so picks are skipped
                   there), recorded under model_version() (live_rows)
    results        predictions with no actual_winner whose series now exists
                   get actual_winner / actual_scoreline (result_rows)
- refresh_status.json["postgres"] = {"ok", "at", "rows", "error", "synced"}
  (read-modify-write; every other key and the file's json.dump(indent=1)
  layout kept). "rows" = table row counts, "synced" = hashes of the two data
  files at the last good sync. The status is rewritten only when ok / rows /
  error / synced change, and "at" is the time of that change, so an unchanged
  run (the live refresh every 15 minutes) leaves the file byte-identical and
  makes no commit. The counts and hashes move only when the data files moved
  (which commit anyway).
- A live run (no bundle) whose data files hash to the last good sync's
  "synced" does not connect at all: nothing can have changed, and the Neon
  compute is not woken every 15 minutes.
- Any error: a "::warning::postgres sync failed ..." line (redacted), status
  ok=false, exit 0.

Live pick -> series_id. The bundle's event matches carry no Liquipedia match
number, which collect_liquipedia.stable_match_id needs (every S/A record has
one). series_index() therefore reads the same cached event pages and computes,
for every {{Match}} template, the id collect_liquipedia gives it (date from
parse_date, team names through its alias table, event = event_name(page),
hltv = the template's hltv), keyed by what the bundle does carry: (the event's
name, day, the two team names as viewer/events.py resolves them, lowercased).
A pick with no or several candidate ids is skipped and counted, never guessed.
Proof (tests/test_db_pipeline.py): every finished event match with a
matches.json record maps to exactly that record's match_id.

The bundle stores the picks rounded (viewer/build_viewer.py round_floats,
PAGE_DECIMALS = 9; pf to 6): recorded as published.
"""
import argparse
import hashlib
import json
import os
import sys
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402  (puts every code folder on sys.path)

import pgconn  # noqa: E402  (psycopg itself is imported lazily inside pgconn)

STATUS_FILE = os.path.join(paths.DATA, "refresh_status.json")
BUNDLE = os.path.join(paths.ROOT, "viewer", "data-bundle.json")
FILES = (("main", "matches.json"), ("lower", "matches_lower.json"))
BO3_KEYS = ("2-0", "2-1", "1-2", "0-2")     # the order of pred["s"] (build_viewer.compact)


# ---------------------------------------------------------------- picks

def model_version():
    """live-<walkforward.SHIPPED_FIT_END>-<sha1(json(predictor.CONFIG, sort_keys))[:8]>.
    CONFIG holds only JSON types, so the dump is deterministic."""
    import predictor
    import walkforward
    blob = json.dumps(predictor.CONFIG, sort_keys=True, default=str)
    return f"live-{walkforward.SHIPPED_FIT_END}-{hashlib.sha1(blob.encode('utf-8')).hexdigest()[:8]}"


def _modal(keys, probs):
    """The most likely scoreline (the first on a tie, as build_bundle.expand_pred)."""
    best = max(range(len(keys)), key=lambda i: probs[i])
    return keys[best]


def pick_fields(pred, bo):
    """The predictions pick columns from one page pred at its best_of, or
    None for a format the page has no call for (only BO1 / BO3 / BO5).
    BO3: p, b, s; BO1: pf[0], bf[0], 1-0 / 0-1; BO5: pf[1], bf[1], s5 (the
    six BO5 scorelines, present on BO5 matches)."""
    bo = bo or 3
    if bo == 3:
        p, iv = pred["p"], pred["b"]
        sc = _modal(BO3_KEYS, pred["s"])
    elif bo == 1:
        p, iv = pred["pf"][0], pred["bf"][0]
        sc = "1-0" if p >= 0.5 else "0-1"
    elif bo == 5:
        import predictor
        p, iv = pred["pf"][1], pred["bf"][1]
        keys = tuple(k[2:].replace("_", "-") for k in predictor.BO5_KEYS)   # p_3_0 -> 3-0
        sc = _modal(keys, pred["s5"]) if pred.get("s5") else None
    else:
        return None
    return {"best_of": bo, "predicted_prob": p, "interval_lo": iv[0], "interval_hi": iv[1],
            "predicted_scoreline": sc, "elo_prob": pred.get("q")}


def _key(event_name, day, t1, t2):
    return (event_name, day, frozenset((t1.lower(), t2.lower())))


def series_index():
    """{(event name, day, frozenset of lowercased team names): {series_id}}
    over every {{Match}} template of the cached event pages, the id being the
    one collect_liquipedia.build gives that series (see the module doc)."""
    import collect_liquipedia as C
    import events as E
    titles, texts = E.load_texts()
    owner = E.owners(titles, texts)
    alias_c = C.cached_aliases()                       # collect_liquipedia.resolve_codes, offline
    alias_e = dict(alias_c)                            # viewer/events.discover's team names
    names = set(alias_e.values())
    for src, dst in C.cached_page_redirects().items():
        if src not in names:
            alias_e.setdefault(src, dst)
    for n in sorted(names):
        alias_e.setdefault(n.lower(), n)
    top_name = {}
    idx = {}
    for t, txt in texts.items():
        top = owner.get(t, t)
        if top not in top_name:
            ib = E.infobox(texts.get(top, ""), "Infobox league")
            top_name[top] = E.strip_markup(ib.get("name", "")) or top
        event = C.event_name(t, texts)
        show = C.showmatch_spans(txt)
        for start, body in C.find_templates(txt, "Match"):
            if any(a <= start < b for a, b in show):
                continue
            _, nm = C.split_params(body)
            k1, c1, _ = C.parse_opponent(nm.get("opponent1"))
            k2, c2, _ = C.parse_opponent(nm.get("opponent2"))
            if k1 != "TeamOpponent" or k2 != "TeamOpponent" or not c1 or not c2:
                continue
            day = C.parse_date(nm.get("date"))
            if not day:
                continue
            sid = C.stable_match_id(day, alias_c.get(c1) or c1, alias_c.get(c2) or c2, event,
                                    nm.get("hltv") or "")
            idx.setdefault(_key(top_name[top], day, alias_e.get(c1, c1), alias_e.get(c2, c2)), set()).add(sid)
    return idx


def resolve_id(index, event_name, day, t1, t2, known=()):
    """(series_id, None) or (None, reason) for one event match. Several
    candidates resolve only when exactly one of them is a known series id."""
    cands = index.get(_key(event_name, day, t1, t2), set())
    if not cands:
        return None, "unmatched"
    if len(cands) > 1:
        cands = cands & set(known)
    if len(cands) == 1:
        return next(iter(cands)), None
    return None, "ambiguous"


def live_rows(bundle, index, version, known=()):
    """(rows for queries.record_predictions, {skip reason: count}) from the
    bundle's event matches that carry a pred."""
    rows, skipped, seen = [], {}, set()
    for e in bundle["data"]["events"]:
        for m in e["matches"]:
            if "pred" not in m:
                continue
            reason = None
            if not (m.get("t1") and m.get("t2") and m.get("day")):
                reason = "no teams or day"
            else:
                sid, reason = resolve_id(index, e["name"], m["day"], m["t1"], m["t2"], known)
            pick = None
            if not reason:
                try:
                    pick = pick_fields(m["pred"], m.get("bo"))
                    reason = None if pick else "format"
                except (KeyError, IndexError, TypeError, ValueError):
                    reason = "malformed pred"
            if not reason and sid in seen:
                reason = "duplicate"
            if reason:
                skipped[reason] = skipped.get(reason, 0) + 1
                continue
            seen.add(sid)
            rows.append({"series_id": sid, "model_version": version, "source": "live", "date": m["day"],
                         "event": e["name"], "team_a": m["t1"], "team_b": m["t2"], **pick})
    return rows, skipped


# ---------------------------------------------------------------- results

def actual_scoreline(rec):
    """Series score from team_a's view: backtest.actual_scoreline for a BO3,
    the same count for BO1 / BO5; None when the maps do not add up."""
    bo = rec.get("best_of")
    if bo in (None, 3):
        import backtest
        return backtest.actual_scoreline(rec)
    maps = rec.get("maps") or []
    a = sum(1 for x in maps if x["winner"] == rec["team_a"])
    b = sum(1 for x in maps if x["winner"] == rec["team_b"])
    if not maps or max(a, b) != bo // 2 + 1 or a + b > bo:
        return None
    return f"{a}-{b}"


def result_rows(history, records):
    """(rows, {skip reason: count}): every stored prediction with no
    actual_winner whose series is in `records` ({series_id: record}), with
    actual_winner (in the pick's own team spelling) and actual_scoreline from
    the pick's team_a view."""
    rows, skipped = [], {}
    for h in history:
        if h.get("actual_winner") is not None or h["series_id"] not in records:
            continue
        rec = records[h["series_id"]]
        pa, pb = h["team_a"].lower(), h["team_b"].lower()
        ra, rb = rec["team_a"].lower(), rec["team_b"].lower()
        if (pa, pb) == (ra, rb):
            flip = False
        elif (pa, pb) == (rb, ra):
            flip = True
        else:
            skipped["teams differ"] = skipped.get("teams differ", 0) + 1
            continue
        a_won = (rec["winner"] == rec["team_a"]) != flip
        sc = actual_scoreline(rec)
        if sc and flip:
            sc = "-".join(reversed(sc.split("-")))
        row = {k: h.get(k) for k in _pred_cols()}
        row["actual_winner"] = h["team_a"] if a_won else h["team_b"]
        row["actual_scoreline"] = sc
        rows.append(row)
    return rows, skipped


def _pred_cols():
    import queries
    return queries.PRED_COLS


# ---------------------------------------------------------------- status

def now_iso():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def file_hash(path):
    with open(path, "rb") as f:
        return hashlib.sha1(f.read().replace(b"\r\n", b"\n")).hexdigest()[:12]


def read_status(path):
    """The status dict, or None when the file is missing or unreadable."""
    try:
        with open(path, encoding="utf-8") as f:
            st = json.load(f)
        return st if isinstance(st, dict) else None
    except (OSError, ValueError):
        return None


def write_status(path, pg):
    """Set status["postgres"] = pg (+ "at") unless only "at" would change.
    Same layout as pipeline/daily_refresh.write_status. Returns True when the
    file was written. A missing or unreadable status file is left alone."""
    st = read_status(path)
    if st is None:
        print(f"postgres: {os.path.basename(path)} missing or unreadable, status not written", file=sys.stderr)
        return False
    old = dict(st.get("postgres") or {})
    old.pop("at", None)
    if old == pg:
        return False
    new = {"ok": pg["ok"], "at": now_iso()}
    new.update({k: v for k, v in pg.items() if k != "ok"})
    st["postgres"] = new
    with open(path, "w", encoding="utf-8") as f:
        json.dump(st, f, indent=1)
        f.write("\n")
    return True


# ---------------------------------------------------------------- run

def sync_map_rounds(conn, records, log=print):
    """Step map_rounds: the round scores of every map of data/matches.json (`records`), parsed
    in memory from the cached pages by collectors/map_rounds.py, written to the map_rounds table
    (migration 0008) as deltas. Soft: a parse or database failure is rolled back and logged as a
    warning, and the other steps go on. Returns the counts, or None on failure."""
    try:
        import map_rounds
        import pgrows
        import queries
        series = map_rounds.build(records)
        rows = pgrows.map_round_rows(series, map_rounds.PARSER_VERSION)
        n = queries.upsert_map_rounds(conn, rows)
        conn.commit()
        log(f"postgres: map_rounds: {_fmt(n)}; {map_rounds.summary(series)}")
        return n
    except Exception as e:
        try:
            conn.rollback()
        except Exception:
            pass
        log(f"::warning::postgres map_rounds skipped: {pgconn.redact(f'{type(e).__name__}: {e}')}")
        return None


class StepFailed(Exception):
    def __init__(self, step, exc):
        super().__init__(f"{step}: {pgconn.redact(f'{type(exc).__name__}: {exc}')}")


def _fmt(counts):
    return ", ".join(f"{k} {v}" for k, v in counts.items()) or "none"


def sync(conn, bundle_path, log=print):
    """Run every step on `conn` (one transaction each). Returns table counts."""
    import migrate
    import queries
    step = "migrate"
    try:
        applied = migrate.migrate(conn)
        log(f"postgres: migrate: {'applied ' + ', '.join(applied) if applied else 'up to date'}")
        records, main_records = {}, []
        for source, fn in FILES:
            step = f"series.{source}"
            with open(os.path.join(paths.DATA, fn), encoding="utf-8") as f:
                recs = json.load(f)
            if source == "main":
                main_records = recs
            n = queries.upsert_series(conn, source, recs)
            conn.commit()
            records.update((r["match_id"], r) for r in recs)
            log(f"postgres: {step}: series {_fmt(n['series'])}; maps {_fmt(n['maps'])}")
        step = "map_rounds"
        sync_map_rounds(conn, main_records, log)
        step = "picks"
        if os.path.exists(bundle_path):
            with open(bundle_path, encoding="utf-8") as f:
                bundle = json.load(f)
            rows, skipped = live_rows(bundle, series_index(), model_version(), records)
            n = queries.record_predictions(rows, conn=conn)
            conn.commit()
            log(f"postgres: picks ({rows[0]['model_version'] if rows else model_version()}): {_fmt(n)}"
                f"; skipped {_fmt(skipped)}")
        else:
            log(f"postgres: picks: no {os.path.relpath(bundle_path, paths.ROOT)} (built by the daily refresh only), skipped")
        step = "results"
        rows, skipped = result_rows(queries.prediction_history(conn=conn), records)
        n = queries.record_predictions(rows, conn=conn)
        conn.commit()
        log(f"postgres: results attached: {_fmt(n)}" + (f"; skipped {_fmt(skipped)}" if skipped else ""))
        step = "counts"
        counts = queries.table_counts(conn)
        conn.commit()
        return counts
    except Exception as e:
        try:
            conn.rollback()
        except Exception:
            pass
        raise StepFailed(step, e) from None


def run(status_path=STATUS_FILE, bundle_path=BUNDLE):
    if not pgconn.configured():
        print("postgres: DATABASE_URL not set, skipped")
        return 0
    prev = (read_status(status_path) or {}).get("postgres") or {}
    try:
        synced = {source: file_hash(os.path.join(paths.DATA, fn)) for source, fn in FILES}
        if not os.path.exists(bundle_path) and prev.get("ok") and prev.get("synced") == synced:
            print("postgres: data files unchanged since the last sync and no bundle, skipped")
            return 0
        try:
            conn = pgconn.connect()
        except Exception as e:
            raise StepFailed("connect", e) from None
        try:
            counts = sync(conn, bundle_path)
        finally:
            conn.close()
        pg = {"ok": True, "rows": counts, "error": None, "synced": synced}
        print(f"postgres: ok ({_fmt(counts)})")
    except Exception as e:
        msg = str(e) if isinstance(e, StepFailed) else pgconn.redact(f"{type(e).__name__}: {e}")
        print(f"::warning::postgres sync failed: {msg}")
        pg = {"ok": False, "rows": prev.get("rows") or {}, "error": msg}
    try:
        write_status(status_path, pg)
    except Exception as e:
        print(f"::warning::postgres status not written: {pgconn.redact(f'{type(e).__name__}: {e}')}")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description="copy the JSON data into Postgres after a refresh (always exits 0)")
    ap.add_argument("--status-file", default=STATUS_FILE,
                    help="refresh status file to update (default data/refresh_status.json)")
    ap.add_argument("--bundle", default=BUNDLE, help="bundle with the published picks (default viewer/data-bundle.json)")
    a = ap.parse_args(argv)
    try:
        return run(a.status_file, a.bundle)
    except Exception as e:   # run() handles its own errors; this is the last guard of exit 0
        print(f"::warning::postgres sync failed: {pgconn.redact(f'{type(e).__name__}: {e}')}")
        return 0


if __name__ == "__main__":
    sys.exit(main())
