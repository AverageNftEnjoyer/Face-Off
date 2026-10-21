#!/usr/bin/env python3
"""
context_api.py -- C3, the Context API v1 (context_contract.API_VERSION): the
only read path into the context plane. Read-only; a consumer imports it only
when it is listed in context_contract.SANCTIONED_CONSUMERS and its rollout
flag is on (checks/context_wall.py).

POINT-IN-TIME. Every function takes `as_of` (ISO day or date; default today):
the answer for a match played that day. Results count when dated < as_of;
a squad move counts when dated <= as_of (roster_state's rule).

  coverage(team, window=90)   {counted_maps, all_maps, counted_matches, all_matches}
                              counted = rated plane (S/A); all = both planes;
                              over [as_of - window, as_of)
  roster_together(team)       {status: known|unknown, matches, maps,
                               by_environment: {lan, online, unknown: {matches, maps}},
                               span: [from, to] | None, five}
                              series of either plane whose known lineup is within
                              the five active on as_of (roster_state.Index.state).
                              unknown (no squad history, fewer than 5 active):
                              counts are None, never 0 (ADR-003)
  map_depth(team, map)        {played, won, by_plane: {rated, context: {played, won}},
                               by_environment: {lan, online, unknown: {played, won}}}
  team_context_profile(team)  {first_seen, last_played, freshness, dq_flags}

  Read helpers for the site export (context_export, additive to v1):
  teams()                     every team either plane names, sorted
  results(team)               [{date, opponent, won, score, event, event_page,
                                tier, plane, environment, maps: [(map, won)]}]
                              every series of either plane, newest first
  map_table(team, window=365) {map: {rated, all, lan, online, unknown:
                                     [played, won]}} over [as_of - window, as_of)

DEGRADED (no store, unreadable store, DQ health degraded): the rated plane
still answers; context-only fields are None and every profile carries
"context_unavailable" (an insufficient-data flag, context_contract).

Everything is indexed once at load (per-team date-sorted lists); a query is a
bisect plus a walk over that team's slice.
"""
import bisect
import os
import sys
from collections import defaultdict
from datetime import date, timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402,F401
import context_contract as CC  # noqa: E402

STALE_DAYS = 2      # a store refreshed longer ago than this is flagged context_stale


def _day(as_of):
    if as_of is None:
        return date.today().isoformat()
    return as_of.isoformat() if isinstance(as_of, date) else str(as_of)[:10]


def _sub(day, n):
    return (date.fromisoformat(day) - timedelta(days=n)).isoformat()


class ContextAPI:
    """store: context_store.load() or None (degraded); rated: matches.json
    records; el: event_lineups.load(); dq: the last DQ report or None."""

    def __init__(self, store, rated, el, dq=None):
        import context_ingest as CI
        self.version = CC.API_VERSION
        self.store = store
        self.dq = dq
        self.degraded = store is None or (dq or {}).get("health") == "degraded"
        self.squads = el.get("squads") or {}
        envs = (store or {}).get("envs", {})
        self.rows = defaultdict(list)         # team -> [(date, plane, env, maps[(map, won)], lineup)]
        self.series = defaultdict(list)       # team -> [result dict] (results(); same order as rows)
        for m in rated:
            env = (envs.get(m.get("event_page")) or ["unknown"])[0]
            for t in (m["team_a"], m["team_b"]):
                lu = CI.lineup(el, t, m.get("event_page"), m["date"])
                self.rows[t].append((m["date"], "rated", env,
                                     [(x.get("map"), x.get("winner") == t) for x in m.get("maps") or []],
                                     lu["players"], m["winner"] == t))
                self.series[t].append(_result(t, m["team_b"] if t == m["team_a"] else m["team_a"], m["date"],
                                              m["winner"], m.get("maps"), m.get("event"), m.get("event_page"),
                                              m.get("tier"), "rated", env))
        if store and not self.degraded:
            # a record the source no longer lists (absent_since), or one that is now a rated
            # series (same id, or same day and teams), is not served: no series is shown twice
            rated_ids = {m.get("match_id") for m in rated}
            rated_keys = {(m["date"], frozenset((m["team_a"], m["team_b"]))) for m in rated}
            for r in store["records"].values():
                if "absent_since" in r.get("lineage", {}) or r["match_id"] in rated_ids                         or (r["date"], frozenset(r["teams"])) in rated_keys:
                    continue
                for t in r["teams"]:
                    self.rows[t].append((r["date"], "context", r["environment"],
                                         [(x.get("map"), x.get("winner") == t) for x in r["maps"]],
                                         r["lineups"][t]["players"], r["winner"] == t))
                    o = r["teams"][1] if t == r["teams"][0] else r["teams"][0]
                    self.series[t].append(_result(t, o, r["date"], r["winner"], r["maps"], r.get("event"),
                                                  r.get("event_page"), r.get("tier"), "context", r["environment"]))
        self.dates = {}
        for t, rs in self.rows.items():
            rs.sort(key=lambda x: x[0])
            self.dates[t] = [x[0] for x in rs]
            self.series[t].sort(key=lambda x: x["date"])   # stable: same order as rows

    def _before(self, team, day, lo=None):
        rs, ds = self.rows.get(team, []), self.dates.get(team, [])
        i = bisect.bisect_left(ds, day)
        j = bisect.bisect_left(ds, lo) if lo else 0
        return rs[j:i]

    def coverage(self, team, window=90, as_of=None):
        day = _day(as_of)
        rs = self._before(team, day, _sub(day, window))
        rated = [r for r in rs if r[1] == "rated"]
        out = {"counted_maps": sum(len(r[3]) for r in rated), "counted_matches": len(rated),
               "all_maps": sum(len(r[3]) for r in rs), "all_matches": len(rs)}
        if self.degraded:
            out.update(all_maps=None, all_matches=None)
        return out

    def roster_together(self, team, as_of=None):
        import roster_state as RS
        day = _day(as_of)
        rows = self.squads.get(team)
        five = RS.five_on(rows, day) if rows else []
        if len(five) < 5:
            return {"status": "unknown", "matches": None, "maps": None, "by_environment": None,
                    "span": None, "five": five or None,
                    "reason": "no squad history" if not rows else f"{len(five)} active players"}
        fs = set(five)
        env = {e: {"matches": 0, "maps": 0} for e in CC.ENVIRONMENTS}
        dates = []
        for d, plane, e, maps, lu, _ in self._before(team, day):
            if len(lu) >= 5 and set(lu) <= fs:
                env[e]["matches"] += 1
                env[e]["maps"] += len(maps)
                dates.append(d)
        return {"status": "known", "matches": len(dates), "maps": sum(v["maps"] for v in env.values()),
                "by_environment": env, "span": [dates[0], dates[-1]] if dates else None, "five": five}

    def map_depth(self, team, map_name, as_of=None):
        key = (map_name or "").casefold()
        z = lambda: {"played": 0, "won": 0}  # noqa: E731
        out = {"played": 0, "won": 0, "by_plane": {"rated": z(), "context": z()},
               "by_environment": {e: z() for e in CC.ENVIRONMENTS}}
        for d, plane, e, maps, lu, _ in self._before(team, _day(as_of)):
            for mp, won in maps:
                if (mp or "").casefold() == key:
                    for b in (out, out["by_plane"][plane], out["by_environment"][e]):
                        b["played"] += 1
                        b["won"] += won
        if self.degraded:
            out["by_plane"]["context"] = None
        return out

    def team_context_profile(self, team, as_of=None):
        day = _day(as_of)
        rs = self._before(team, day)
        flags = []
        if self.degraded:
            flags.append("context_unavailable")
        refreshed = (self.store or {}).get("refreshed")
        # D (the site's day) can be tomorrow when a series finished today
        if refreshed and refreshed < _sub(day, STALE_DAYS) and day <= (date.today() + timedelta(days=1)).isoformat():
            flags.append("context_stale")
        if not rs:
            flags.append("no_history")
        elif not any(r[1] == "context" for r in rs) and not self.degraded:
            flags.append("no_context_history")
        if self.roster_together(team, day)["status"] == "unknown":
            flags.append("roster_unknown")
        recent = [r for r in rs if r[0] >= _sub(day, 180)]
        if recent and sum(1 for r in recent if not r[4]) * 2 > len(recent):
            flags.append("lineups_mostly_missing")
        if recent and sum(1 for r in recent if r[2] == "unknown") * 2 > len(recent):
            flags.append("environment_mostly_unknown")
        last = rs[-1][0] if rs else None
        return {"first_seen": rs[0][0] if rs else None, "last_played": last,
                # a past-dated answer never carries a refresh date from after its day
                "freshness": {"store_refreshed": refreshed if refreshed and refreshed < day else None, "health": "degraded" if self.degraded else "ok",
                              "days_since_played": (date.fromisoformat(day) - date.fromisoformat(last)).days
                              if last else None},
                "dq_flags": flags}

    def teams(self):
        """Every team either plane names (context only when not degraded), sorted."""
        return sorted(self.rows)

    def results(self, team, as_of=None):
        """Every series of either plane dated < as_of, newest first (a copy)."""
        i = bisect.bisect_left(self.dates.get(team, []), _day(as_of))
        return [dict(r, maps=list(r["maps"])) for r in reversed(self.series.get(team, [])[:i])]

    def map_table(self, team, window=365, as_of=None):
        """{map: {"rated"|"all"|"lan"|"online"|"unknown": [played, won]}} over
        [as_of - window, as_of); maps with no name are left out."""
        day = _day(as_of)
        out = {}
        for d, plane, e, maps, lu, _ in self._before(team, day, _sub(day, window)):
            for mp, won in maps:
                if not mp:
                    continue
                row = out.setdefault(mp, {k: [0, 0] for k in ("rated", "all") + CC.ENVIRONMENTS})
                for k in ("all", e) + (("rated",) if plane == "rated" else ()):
                    row[k][0] += 1
                    row[k][1] += int(won)
        return out


def _result(team, opp, day, winner, maps, event, page, tier, plane, env):
    ms = [(x.get("map"), x.get("winner") == team) for x in maps or []]
    won = sum(1 for _, w in ms if w)
    return {"date": day, "opponent": opp, "won": winner == team,
            "score": f"{won}-{len(ms) - won}" if ms else None, "event": event or "",
            "event_page": page, "tier": tier, "plane": plane, "environment": env, "maps": ms}


_API = {}


def load(store_path=None, dq_path=None):
    """The API over the repo's files (cached per path). A missing or unreadable
    store gives a degraded API, never an exception."""
    key = (store_path, dq_path)
    if key not in _API:
        import backtest as bt
        import context_quality as DQ
        import context_store as CS
        import event_lineups as EL
        try:
            store = CS.load(store_path)
        except (OSError, ValueError, KeyError) as e:
            print(f"WARNING context store unavailable ({type(e).__name__}: {e}); rated-only", file=sys.stderr)
            store = None
        rated, el, dq = bt.load_matches(), EL.load(), DQ.read(dq_path)
        try:
            _API[key] = ContextAPI(store, rated, el, dq)
        except (KeyError, TypeError, ValueError, AttributeError) as e:   # a malformed record: degrade, never crash a build
            print(f"WARNING context store unreadable ({type(e).__name__}: {e}); rated-only", file=sys.stderr)
            _API[key] = ContextAPI(None, rated, el, dq)
    return _API[key]


def coverage(team, window=90, as_of=None):
    return load().coverage(team, window, as_of)


def roster_together(team, as_of=None):
    return load().roster_together(team, as_of)


def map_depth(team, map_name, as_of=None):
    return load().map_depth(team, map_name, as_of)


def team_context_profile(team, as_of=None):
    return load().team_context_profile(team, as_of)
