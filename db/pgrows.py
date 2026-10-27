#!/usr/bin/env python3
"""
pgrows.py -- lossless mapping between the JSON series records and the
Postgres `series` / `maps` rows. Pure: no I/O, no driver.

    to_rows(records, source)  -> (series_rows, map_rows)
    from_rows(series_rows, map_rows) -> records
    map_round_rows(series, parser_version) -> map_rounds rows (collectors/map_rounds.build())

Contract (docs/database/postgres-migration.md, "Row mapping"): from_rows(*to_rows(x))
== x for both data files, and json.dumps(..., indent=1, ensure_ascii=False)
of the result is byte-identical to the file.

Rows are tuples in the column order of SERIES_COLS / MAP_COLS (the one place
the record <-> column mapping is written down; db/queries.py selects and
writes exactly these columns). `ord` is the record's index in `records`,
so pass the whole file. Keys outside the known ones go to `extra` (jsonb).
jsonb does not keep key order, so whenever a record's keys are not exactly
the standard ones in the standard order, `extra` also holds "__keys__", the
record's own key order. (Key order inside a nested extra value is not kept.)

A value the columns cannot hold exactly (a non-int best_of, a date that is
not YYYY-MM-DD, a map entry other than {map, winner}) raises ValueError
rather than being stored lossily.
"""
import datetime
import json
import re

SOURCES = ("main", "lower")

# record key order in data/matches.json; data/matches_lower.json adds "kind"
MAIN_KEYS = ("match_id", "date", "event", "team_a", "team_b", "winner", "best_of", "maps",
             "event_page", "ext_match_id", "tier")
LOWER_KEYS = MAIN_KEYS + ("kind",)
RECORD_KEYS = {"main": MAIN_KEYS, "lower": LOWER_KEYS}

# series table columns as written and read (updated_at is the database's own)
SERIES_COLS = ("series_id", "source", "ord", "date", "event", "event_page", "tier", "kind", "best_of",
               "team_a", "team_b", "winner", "ext_match_id", "extra")
MAP_COLS = ("series_id", "map_number", "map_name", "winner", "score_a", "score_b")
# map_rounds table columns as written and read (migration 0008; `missing` is generated and
# updated_at is the database's own). MAP_ROUND_LINEAGE is not compared by the delta upsert:
# a row is rewritten only when its rounds (or parser version, or source page) change.
MAP_ROUND_COLS = ("series_id", "map_number", "status", "rounds_a", "rounds_b",
                  "a_t_rounds", "a_ct_rounds", "b_t_rounds", "b_ct_rounds", "a_first_side",
                  "ot_count", "ot_rounds_a", "ot_rounds_b", "ot_rounds",
                  "source_page", "source_fetched", "parser_version")
MAP_ROUND_LINEAGE = ("source_fetched",)

# record key -> series column, for the plain columns
KEY_COL = {"match_id": "series_id", "date": "date", "event": "event", "event_page": "event_page",
           "tier": "tier", "kind": "kind", "best_of": "best_of", "team_a": "team_a",
           "team_b": "team_b", "winner": "winner", "ext_match_id": "ext_match_id"}
KNOWN_KEYS = set(KEY_COL) | {"maps"}
MAP_KEYS = ("map", "winner")
ORDER_KEY = "__keys__"

_REQUIRED = ("match_id", "date", "team_a", "team_b", "winner")
_TEXT = ("event", "event_page", "tier", "kind", "ext_match_id")
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_SI = {c: i for i, c in enumerate(SERIES_COLS)}
_MI = {c: i for i, c in enumerate(MAP_COLS)}


def _bad(i, rec, msg):
    raise ValueError(f"record {i} ({rec.get('match_id') if isinstance(rec, dict) else '?'}): {msg}")


def _is_smallint(v):
    return isinstance(v, int) and not isinstance(v, bool) and -32768 <= v <= 32767


def to_rows(records, source):
    """(series_rows, map_rows) for one file's records, in file order."""
    if source not in SOURCES:
        raise ValueError(f"source must be one of {SOURCES}, not {source!r}")
    std = RECORD_KEYS[source]
    series_rows, map_rows = [], []
    seen = set()
    for i, rec in enumerate(records):
        if not isinstance(rec, dict):
            _bad(i, {}, "not an object")
        for k in _REQUIRED:
            if not isinstance(rec.get(k), str) or not rec[k]:
                _bad(i, rec, f"{k} must be a non-empty string")
        if rec["match_id"] in seen:
            _bad(i, rec, "duplicate match_id")
        seen.add(rec["match_id"])
        d = rec["date"]
        try:
            ok = bool(_DATE_RE.match(d)) and datetime.date.fromisoformat(d).isoformat() == d
        except ValueError:
            ok = False
        if not ok:
            _bad(i, rec, f"date {d!r} is not YYYY-MM-DD")
        for k in _TEXT:
            if rec.get(k) is not None and not isinstance(rec[k], str):
                _bad(i, rec, f"{k} must be a string or null")
        if rec.get("best_of") is not None and not _is_smallint(rec["best_of"]):
            _bad(i, rec, "best_of must be an integer or null")
        if ORDER_KEY in rec:
            _bad(i, rec, f"reserved key {ORDER_KEY}")

        keys = list(rec)
        extra = {k: rec[k] for k in keys if k not in KNOWN_KEYS}
        if extra or keys != list(std):
            extra[ORDER_KEY] = keys
        row = [None] * len(SERIES_COLS)
        for k, c in KEY_COL.items():
            row[_SI[c]] = rec.get(k)
        row[_SI["source"]] = source
        row[_SI["ord"]] = i
        row[_SI["extra"]] = extra or None
        series_rows.append(tuple(row))

        if "maps" in rec:
            maps = rec["maps"]
            if not isinstance(maps, list):
                _bad(i, rec, "maps must be a list")
            for n, mp in enumerate(maps, 1):
                if not isinstance(mp, dict) or tuple(mp) != MAP_KEYS:
                    _bad(i, rec, f"map {n} must be {{map, winner}} in that order")
                if not isinstance(mp["map"], str):
                    _bad(i, rec, f"map {n}: map must be a string")
                if mp["winner"] is not None and not isinstance(mp["winner"], str):
                    _bad(i, rec, f"map {n}: winner must be a string or null")
                map_rows.append((rec["match_id"], n, mp["map"], mp["winner"], None, None))
    return series_rows, map_rows


def _as_date(v):
    if isinstance(v, datetime.date):
        return v.isoformat()
    return v


def from_rows(series_rows, map_rows):
    """The JSON records for these rows, ordered by (source main first, ord).

    Accepts rows as tuples in SERIES_COLS / MAP_COLS order or as dicts keyed
    by column; `date` may be a datetime.date or a string, `extra` a dict or
    JSON text. score_a / score_b are not part of the JSON records."""
    def tup(r, cols):
        return tuple(r[c] for c in cols) if isinstance(r, dict) else tuple(r)

    maps = {}
    for r in map_rows:
        r = tup(r, MAP_COLS)
        maps.setdefault(r[_MI["series_id"]], []).append(r)
    rows = [tup(r, SERIES_COLS) for r in series_rows]
    rows.sort(key=lambda r: (SOURCES.index(r[_SI["source"]]), r[_SI["ord"]]))
    out = []
    for r in rows:
        source = r[_SI["source"]]
        extra = r[_SI["extra"]]
        if isinstance(extra, str):
            extra = json.loads(extra)
        extra = dict(extra or {})
        order = extra.pop(ORDER_KEY, None)
        sid = r[_SI["series_id"]]
        values = {k: r[_SI[c]] for k, c in KEY_COL.items()}
        values["date"] = _as_date(values["date"])
        values["maps"] = [{"map": m[_MI["map_name"]], "winner": m[_MI["winner"]]}
                          for m in sorted(maps.get(sid, ()), key=lambda m: m[_MI["map_number"]])]
        values.update(extra)
        keys = order if order is not None else list(RECORD_KEYS[source])
        out.append({k: values[k] for k in keys})
    return out


def map_round_rows(series, parser_version):
    """map_rounds rows (tuples in MAP_ROUND_COLS order, ot_rounds as JSON text) from
    collectors/map_rounds.build()'s {match_id: series}. map_number = map index + 1, the
    `maps` table's numbering. Raises ValueError on a value the columns cannot hold."""
    out = []
    for sid, s in series.items():
        for m in s["maps"]:
            ots = m.get("ots") or []
            if m["status"] != "ok" and ots:
                raise ValueError(f"{sid} map {m['i'] + 1}: overtime rounds on a {m['status']} map")
            row = (sid, m["i"] + 1, m["status"], m["ra"], m["rb"],
                   m["a_t"], m["a_ct"], m["b_t"], m["b_ct"], m["a_first"],
                   m["ot"], sum(o[0] for o in ots), sum(o[1] for o in ots),
                   json.dumps(ots, separators=(",", ":")),
                   s.get("page"), s.get("fetched"), parser_version)
            for c, v in zip(MAP_ROUND_COLS, row):
                if c in ("map_number", "rounds_a", "rounds_b", "a_t_rounds", "a_ct_rounds", "b_t_rounds",
                         "b_ct_rounds", "ot_count", "ot_rounds_a", "ot_rounds_b", "parser_version") \
                        and v is not None and not (_is_smallint(v) and v >= 0):
                    raise ValueError(f"{sid} map {m['i'] + 1}: {c} = {v!r} is not a smallint >= 0")
            out.append(row)
    return out
