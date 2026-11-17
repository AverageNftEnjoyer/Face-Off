#!/usr/bin/env python3
"""
roster_state.py -- a team's roster state on a day, DISPLAY ONLY.

For team T and day D: the five Liquipedia lists as active, when that squad
last changed, the moves in and out, and how many series and maps this exact
five has played together. Shown on the match card and in the notes context
next to the prediction, with its as-of date. It is NOT a model input: a
roster-tenure weight failed walk-forward validation in this project, so no
roster-derived term enters the win probability (docs/fixes/fix-roster-freshness.md
has the ablation that would have to pass before that could change).

Sources (read only):
  squads   data/event_lineups.json "squads": Liquipedia team-page squad
           history, one row per stint [player, start, end or ""]; a bench
           spell splits a stint (collectors/event_lineups.squad_rows).
  store    the same file's "pages": the five each team brought to each event
           (event_lineups.lineup), which names a series' lineup without
           waiting for Valve's monthly lineup files.
  series   S/A and lower-tier series (matches.json, matches_lower.json).

POINT-IN-TIME. State for day D uses squad dates <= D (a join or bench dated
D is a fact by the match: event_lineups' rule) and series dated < D. Squad
dates are historical facts, not later knowledge: a join dated before D was
true before D, even if the page was edited later.
"""
from collections import defaultdict
from datetime import date

# a move older than this is not listed among the recent changes (the
# continuity window lineup_features.CONT_DAYS uses)
RECENT_DAYS = 90
# how many recent moves the state keeps (newest first)
MAX_MOVES = 6


def five_on(rows, day):
    """Players active on `day`: a stint with start <= day and no end, or an
    end after day. Sorted ids (may be fewer or more than five)."""
    return sorted({p for p, s, e in rows if s <= day and (not e or e > day)})


def moves(rows, day, since=""):
    """[(date, player, "in" | "out")] dated since <= date <= day, newest first.
    A player who leaves and rejoins on the same day is no move."""
    ev = defaultdict(int)
    for p, s, e in rows:
        if since <= s <= day:
            ev[(s, p)] += 1
        if e and since <= e <= day:
            ev[(e, p)] -= 1
    return sorted(((d, p, "in" if n > 0 else "out") for (d, p), n in ev.items() if n),
                  key=lambda x: (x[0], x[2] == "in", x[1]), reverse=True)


def last_change(rows, day):
    """Date of the newest squad move on or before day (None if none)."""
    m = moves(rows, day)
    return m[0][0] if m else None


class Index:
    """Per-team series list for fast state lookups.
    series  iterable of series records (date, team_a, team_b, event_page, maps)
    store   event_lineups.load() (pages + squads)"""

    def __init__(self, series, store):
        import event_lineups as EL
        self.store = store
        self.squads = store.get("squads") or {}
        self._lineup = EL.lineup
        self._page = EL.page_of
        self.by_team = defaultdict(list)
        for m in series:
            for t in (m["team_a"], m["team_b"]):
                self.by_team[t].append(m)
        for t in self.by_team:
            self.by_team[t].sort(key=lambda m: m["date"])

    def series_lineups(self, team, day):
        """[(date, lineup or None, maps)] of team's series dated < day."""
        out = []
        for m in self.by_team.get(team, ()):
            if m["date"] >= day:
                break
            out.append((m["date"], self._lineup(self.store, team, self._page(m), m["date"]),
                        len(m.get("maps") or [])))
        return out

    def state(self, team, day):
        """Roster state of `team` for a series on `day` (ISO), or None when
        Liquipedia has no squad history for the team or no player is active.
        -> {five, asof, since, days, moves, together: [series, maps],
            after: [series, unknown]}
          five      sorted active player ids
          since     date of the last squad move (None if none is dated)
          days      days from that move to day
          moves     recent moves [[date, player, "in"|"out"]] (RECENT_DAYS, newest first)
          together  series and maps this exact five played together before day
                    (series whose known lineup is within the five)
          after     series since the last move, and how many of them have no
                    known lineup (so "together" may undercount by that much)"""
        rows = self.squads.get(team)
        if not rows:
            return None
        five = five_on(rows, day)
        if not five:
            return None
        since = last_change(rows, day)
        lo = date.fromordinal(date.fromisoformat(day).toordinal() - RECENT_DAYS).isoformat()
        mv = [list(x) for x in moves(rows, day, lo)[:MAX_MOVES]]
        fs = set(five)
        ser = mp = after = unknown = 0
        for d, lu, maps in self.series_lineups(team, day):
            if since and d >= since:
                after += 1
                unknown += lu is None
            if lu and len(lu) >= 5 and set(lu) <= fs:
                ser += 1
                mp += maps
        return {"five": five, "asof": day, "since": since,
                "days": (date.fromisoformat(day) - date.fromisoformat(since)).days if since else None,
                "moves": mv, "together": [ser, mp], "after": [after, unknown]}


def load_index(matches=None, lower=None, store=None):
    """Index over the repo's data files."""
    import backtest as bt
    import event_lineups as EL
    matches = bt.load_matches() if matches is None else matches
    lower = bt.read_lower() if lower is None else lower
    return Index(list(matches) + list(lower), EL.load() if store is None else store)
