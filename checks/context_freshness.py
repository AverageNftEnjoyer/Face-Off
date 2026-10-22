#!/usr/bin/env python3
"""
Context freshness check: the context plane (every S/A/B series, shown on the
team pages; never read by the model) must be current, and a stale or broken
context store must be impossible to miss.

The team pages show every series a team played, from the context store in
Postgres (written by context/context_ingest.py on every daily refresh) and its DQ report
(data/context_dq.json, context/context_quality.py). If ingestion silently stops
(Liquipedia throttling, a crash that leaves the prior store standing), the pages
keep showing an old list with nothing to say so. This check is the guard.

FAILS (exit 1) when any of:
  missing       the store or the DQ report is missing or unreadable
  records old   the store's newest record is more than SLA_DAYS before today
  not refreshed the store was last refreshed more than SLA_DAYS ago
  degraded      the DQ health is "degraded" (ingestion failed, or the wall check)
  isolation     the DQ isolation status (checks/context_wall.py) is not "pass"
Otherwise one OK line: newest record, refreshed, record count and coverage.

SLA_DAYS = 2, as checks/roster_freshness.py and context_api.STALE_DAYS: the
refresh runs four times a day, so two days behind means about eight runs in a
row did not land. Matches are played most days, so a newest record two days
old is already unusual; one quiet day must not turn the run red.

The store is read through the Context API (this module is a
context_contract.SANCTIONED_CONSUMERS entry; checks/context_wall.py), the DQ
report through context_quality.read().

Output is loud on purpose: a banner, one line per problem, GitHub ::error::
annotations and the run summary when in Actions.

USAGE (repo root):  python checks/context_freshness.py [--today YYYY-MM-DD]
"""
import os
import sys
from datetime import date

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402,F401  (puts every code folder on sys.path)

SLA_DAYS = 2


def _age(today, day):
    return (today - date.fromisoformat(day[:10])).days


def assess(store, dq, today):
    """Pure assessment. store: context_store.load() shape (records as
    {match_id: record}) or None; dq: the DQ report or None.
    -> {"asof", "sla_days", "fail": [reason], "newest_record", "refreshed",
        "records", "env_pct", "lineup_pct"}"""
    fail = []
    recs = list(((store or {}).get("records") or {}).values())
    newest = max((r["date"] for r in recs), default=None)
    refreshed = (store or {}).get("refreshed")
    if store is None:
        fail.append("context store missing or unreadable")
    else:
        if not newest:
            fail.append("context store holds no records")
        elif _age(today, newest) > SLA_DAYS:
            fail.append(f"newest context record is {newest} ({_age(today, newest)} days ago; limit {SLA_DAYS} days)")
        if not refreshed:
            fail.append("context store has never been refreshed")
        elif _age(today, refreshed) > SLA_DAYS:
            fail.append(f"context store last refreshed {refreshed} ({_age(today, refreshed)} days ago; "
                        f"limit {SLA_DAYS} days)")
    if dq is None:
        fail.append("context DQ report missing or unreadable")
    else:
        if dq.get("health") != "ok":
            fail.append(f"context DQ health is {dq.get('health')!r}"
                        + (": " + "; ".join(dq["errors"]) if dq.get("errors") else ""))
        iso = (dq.get("isolation") or {}).get("status")
        if iso != "pass":
            v = (dq.get("isolation") or {}).get("violations") or []
            fail.append(f"context isolation status is {iso!r}" + (": " + "; ".join(v) if v else ""))
    return {"asof": today.isoformat(), "sla_days": SLA_DAYS, "fail": fail,
            "newest_record": newest, "refreshed": refreshed, "records": len(recs),
            "env_pct": ((dq or {}).get("environment") or {}).get("resolved_pct"),
            "lineup_pct": ((dq or {}).get("lineups") or {}).get("match_pct")}


def run(today=None):
    """assess() over the repo's files."""
    import context_api as CA
    import context_quality as DQ
    return assess(CA.load().store, DQ.read(), today or date.today())


def report(res, out=sys.stdout, gh=None):
    """Print the verdict: a banner and one line per problem, or one OK line."""
    gh = os.environ.get("GITHUB_ACTIONS") == "true" if gh is None else gh
    if not res["fail"]:
        print(f"context data current: newest record {res['newest_record']}, refreshed {res['refreshed']}, "
              f"{res['records']} records; environment resolved {res['env_pct']}%, "
              f"lineups from the match {res['lineup_pct']}% (limit {res['sla_days']} days)", file=out)
        return
    head = f"CONTEXT DATA STALE: {len(res['fail'])} problem(s) as of {res['asof']}"
    bar = "=" * len(head)
    print(bar, head, bar, sep="\n", file=out)
    for r in res["fail"]:
        print(f"  FAIL {r}", file=out)
        if gh:
            print(f"::error title=Context data stale::{r}", file=out)
    path = os.environ.get("GITHUB_STEP_SUMMARY")
    if gh and path:
        with open(path, "a", encoding="utf-8") as f:
            f.write(f"### {head}\n\n" + "".join(f"- {r}\n" for r in res["fail"]) + "\n")


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    today = date.fromisoformat(argv[argv.index("--today") + 1]) if "--today" in argv else None
    res = run(today)
    report(res)
    return 1 if res["fail"] else 0


if __name__ == "__main__":
    sys.exit(main())
