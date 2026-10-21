#!/usr/bin/env python3
"""
context_quality.py -- C4, the context plane's data-quality report:
data/context_dq.json, written by every ingestion run (context_ingest.run).

Measured from the store, never assumed:
  store        records, events, schema / API version, refreshed, newest record
  run          added / updated / lineage_refreshed / unchanged / absent
  pool         tracked-pool size
  environment  records per lan / online / unknown and the resolved share
  lineups      team-slots per lineup source (match / roster_asof / missing)
  lineage      records with no retrieved_at (page not in the cache)
  isolation    checks/context_wall.py's static checks (pass / fail + violations)
  freshness    newest record, refreshed, days_behind (today - newest record),
               for the page; checks/context_freshness.py fails past 2 days
  health       "ok", or "degraded" (ingestion failed: the prior store stands;
               or the wall check failed). Consumers read health through
               context_api: degraded -> rated-only behaviour.
"""
import json
import os
import sys
from collections import Counter
from datetime import date

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402,F401
import context_contract as CC  # noqa: E402

DQ_PATH = os.path.join(paths.DATA, "context_dq.json")


def _pct(n, d):
    return round(100.0 * n / d, 1) if d else None


def isolation():
    import context_wall
    v = context_wall.static_violations()
    return {"status": "pass" if not v else "fail", "violations": v}


def report(store, stats, today, notes=()):
    recs = list(store["records"].values())
    env = Counter(r["environment"] for r in recs)
    lu = Counter(r["lineups"][t]["source"] for r in recs for t in r["teams"])
    slots = sum(lu.values())
    iso = isolation()
    newest = max((r["date"] for r in recs), default=None)
    return {
        "generated": today.isoformat(),
        "store": {"records": len(recs), "events": len({r["event_page"] for r in recs}),
                  "schema": store["schema"], "api": store["api"], "refreshed": store["refreshed"],
                  "newest_record": newest},
        "freshness": {"newest_record": newest, "refreshed": store["refreshed"],
                      "days_behind": (today - date.fromisoformat(newest)).days if newest else None},
        "run": stats,
        "pool": len(store["pool"]),
        "environment": {**{e: env.get(e, 0) for e in CC.ENVIRONMENTS},
                        "resolved_pct": _pct(env["lan"] + env["online"], len(recs))},
        "lineups": {**{s: lu.get(s, 0) for s in CC.LINEUP_SOURCES},
                    **{s + "_pct": _pct(lu.get(s, 0), slots) for s in CC.LINEUP_SOURCES}},
        "lineage": {"no_retrieved_at": sum(1 for r in recs if not r["lineage"].get("retrieved_at")),
                    "absent_from_source": sum(1 for r in recs if "absent_since" in r["lineage"])},
        "isolation": iso,
        "health": "ok" if iso["status"] == "pass" else "degraded",
        "notes": list(notes),
        "errors": [],
    }


def failed(store_path, today, err):
    """The report of a failed ingestion: the prior store stands."""
    prev = {}
    try:
        with open(DQ_PATH, encoding="utf-8") as f:
            prev = json.load(f)
    except (OSError, ValueError):
        pass
    return dict(prev, generated=today.isoformat(), health="degraded",
                errors=[f"ingestion failed ({type(err).__name__}: {str(err)[:300]}); "
                        f"{os.path.basename(store_path)} unchanged"])


def write(rep, path=None):
    path = path or DQ_PATH
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        json.dump(rep, f, indent=1, sort_keys=True)
        f.write("\n")
    os.replace(tmp, path)


def read(path=None):
    """The last DQ report, or None."""
    try:
        with open(path or DQ_PATH, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def summary(rep):
    if rep.get("errors"):
        return "context plane DEGRADED: " + "; ".join(rep["errors"])
    s, e, l, r = rep["store"], rep["environment"], rep["lineups"], rep["run"]
    return (f"context plane {rep['health']}: {s['records']} records / {s['events']} events, pool {rep['pool']}; "
            f"+{r['added']} new, {r['updated']} revised, {r['lineage_refreshed']} lineage refreshed; "
            f"environment resolved {e['resolved_pct']}% (lan {e['lan']}, online {e['online']}, unknown {e['unknown']}); "
            f"lineups match {l['match_pct']}% / roster_asof {l['roster_asof_pct']}% / missing {l['missing_pct']}%; "
            f"isolation {rep['isolation']['status']}")
