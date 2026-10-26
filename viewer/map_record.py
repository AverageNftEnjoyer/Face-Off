"""
map_record.py -- the site's map records with their provenance
(docs/fixes/fix-map-data-provenance.md). Display only.

COUNTED maps come from data/matches.json (tracked S/A-tier main events): exactly
the maps behind the model's 90-day map records (backtest.History.team_feats
maps_raw, the veto's inputs). REFERENCE maps come from data/matches_lower.json
(Liquipedia: B-tier events, closed qualifiers, online cups): shown beside the
counted record, labelled "reference only, not counted", never counted.

Isolation: this module only reads the two files and writes the bundle's
`maplog`; nothing in model/ imports viewer/, and the model reads matches_lower
only through backtest.History.add_lower, which touches nothing but series Elo at
LOWER_TIER_ELO_WEIGHT (0: off). tests/test_map_provenance.py proves a reference
map moves no rating, input or probability.

The log is one dated list per site team, so the page can compute any day's
record point in time (maps dated before the day only), with its tournaments:
  {"base": first date, "ev": [event names], "mp": [map names],
   "t": {team: [[days after base, event index, map index, won 0/1, reference 0/1], ...]}}
"""
from datetime import date, timedelta

WINDOW_DAYS = 90         # the same window as the model's map records
LOW_COVERAGE = 0.70      # counted / all maps below this: the veto carries a low-coverage flag
MIN_COUNTED = 5          # fewer counted maps on a map: "insufficient tracked data", no percentage


def _rows(m, team):
    a_side = m["team_a"] == team
    if not (a_side or m["team_b"] == team):
        return []
    return [(x["map"], x.get("winner") == team) for x in m.get("maps") or [] if x.get("map") and x.get("winner")]


def build(matches, lower, teams):
    """The bundle's maplog for `teams` (site teams) from S/A series (counted)
    and lower-tier series (reference)."""
    teams = set(teams)
    recs = []
    for src, ref in ((matches, 0), (lower or [], 1)):
        for m in src:
            for t in (m["team_a"], m["team_b"]):
                if t in teams:
                    for mp, won in _rows(m, t):
                        recs.append((m["date"], t, m.get("event") or "", mp, int(won), ref))
    if not recs:
        return {"base": None, "ev": [], "mp": [], "t": {}}
    recs.sort()
    base = date.fromisoformat(recs[0][0])
    ev = sorted({r[2] for r in recs})
    mp = sorted({r[3] for r in recs})
    ei, mi = {e: i for i, e in enumerate(ev)}, {m: i for i, m in enumerate(mp)}
    out = {}
    for d, t, e, m, won, ref in recs:
        out.setdefault(t, []).append([(date.fromisoformat(d) - base).days, ei[e], mi[m], won, ref])
    return {"base": base.isoformat(), "ev": ev, "mp": mp, "t": out}


def record(log, team, day, window=WINDOW_DAYS):
    """A team's map record in [day - window, day), point in time:
    {"counted": {map: [won, n]}, "all": {map: [won, n]} (counted + reference),
     "events": {map: [[event, won, n, reference 0/1], ...]},
     "maps": [counted maps, all maps], "coverage": counted / all or None}.
    The page's mapLog() computes the same thing."""
    out = {"counted": {}, "all": {}, "events": {}, "maps": [0, 0], "coverage": None}
    if not log.get("base") or team not in log["t"]:
        return out
    base = date.fromisoformat(log["base"])
    hi = (day - base).days
    lo = ((day - timedelta(days=window)) - base).days
    by_ev = {}
    for d, e, m, won, ref in log["t"][team]:
        if not lo <= d < hi:
            continue
        mp, ev = log["mp"][m], log["ev"][e]
        for key in (("all",) if ref else ("all", "counted")):
            r = out[key].setdefault(mp, [0, 0])
            r[0] += won
            r[1] += 1
        b = by_ev.setdefault((mp, ev, ref), [0, 0])
        b[0] += won
        b[1] += 1
        out["maps"][1] += 1
        out["maps"][0] += 0 if ref else 1
    for (mp, ev, ref), (w, n) in sorted(by_ev.items(), key=lambda kv: (kv[0][0], kv[0][2], -kv[1][1], kv[0][1])):
        out["events"].setdefault(mp, []).append([ev, w, n, ref])
    if out["maps"][1]:
        out["coverage"] = out["maps"][0] / out["maps"][1]
    return out
