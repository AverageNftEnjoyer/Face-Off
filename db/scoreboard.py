#!/usr/bin/env python3
"""
scoreboard.py -- per-player map scoreboards: the PlayerMapStat shape, a
parser stub and the validator the loader runs before writing
`player_map_stats`.

No source we fetch carries per-player kills and deaths today (no cached
Liquipedia page has them; checked 2026-10-17), so parse_scoreboard() returns
[] and says so once on stderr. The table, its views and the write path
(queries.upsert_player_map_stats) exist so a later data source only has to
fill this parser in.

Pure: no I/O besides that one stderr line.
"""
import sys
from dataclasses import asdict, dataclass

FIELDS = ("series_id", "map_number", "player", "team", "kills", "deaths")
SMALLINT_MAX = 32767
_warned = False


@dataclass(frozen=True)
class PlayerMapStat:
    """One player's line on one map: a `player_map_stats` row (plus_minus is
    computed by the database)."""
    series_id: str      # series.series_id (= match_id)
    map_number: int     # 1-based, as maps.map_number
    player: str         # lowercased handle (the stats_build player key)
    team: str           # team name as in the series row
    kills: int
    deaths: int


def as_dict(row):
    """A PlayerMapStat or a dict with FIELDS, as a plain dict."""
    if isinstance(row, PlayerMapStat):
        return asdict(row)
    return dict(row)


def parse_scoreboard(text):
    """PlayerMapStat rows parsed from a scoreboard page. Always [] for now:
    no known source carries per-player K-D."""
    global _warned
    if not _warned:
        _warned = True
        print("scoreboard: no per-player kills/deaths source yet; parse_scoreboard returns []", file=sys.stderr)
    return []


def _int_ok(v, lo=0):
    return isinstance(v, int) and not isinstance(v, bool) and lo <= v <= SMALLINT_MAX


def validate(rows):
    """Problems with these rows (list of strings, empty = fine): field set,
    types, lowercase player, non-negative kills/deaths, map_number >= 1, and
    duplicates on the key (series_id, map_number, player)."""
    problems = []
    seen = {}
    for i, row in enumerate(rows):
        if isinstance(row, PlayerMapStat):
            d = asdict(row)
        elif isinstance(row, dict):
            d = row
        else:
            problems.append(f"row {i}: not a PlayerMapStat or dict")
            continue
        missing = [f for f in FIELDS if f not in d]
        unknown = [k for k in d if k not in FIELDS]
        if missing:
            problems.append(f"row {i}: missing {', '.join(missing)}")
        if unknown:
            problems.append(f"row {i}: unknown field {', '.join(map(str, unknown))}")
        if missing:
            continue
        for f in ("series_id", "player", "team"):
            if not isinstance(d[f], str) or not d[f].strip():
                problems.append(f"row {i}: {f} must be a non-empty string")
        if isinstance(d["player"], str) and d["player"] != d["player"].lower():
            problems.append(f"row {i}: player {d['player']!r} must be lowercase")
        if not _int_ok(d["map_number"], 1):
            problems.append(f"row {i}: map_number must be an integer >= 1")
        for f in ("kills", "deaths"):
            if not _int_ok(d[f]):
                problems.append(f"row {i}: {f} must be a non-negative integer")
        key = (d["series_id"], d["map_number"], d["player"])
        try:
            if key in seen:
                problems.append(f"row {i}: duplicate of row {seen[key]} on (series_id, map_number, player)")
            else:
                seen[key] = i
        except TypeError:
            pass
    return problems
