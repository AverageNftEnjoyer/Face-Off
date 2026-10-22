#!/usr/bin/env python3
"""
context_ingest.py -- C1, context ingestion: data/matches_lower.json -> the
context store (Postgres, context/context_store.py), then the DQ report
(context_quality). The first run against an empty database carries the last
data/context_store.json over (lineage and revisions) and deletes the file.

Runs inside the daily refresh, after the lower-tier results and the event
lineups (pipeline/daily_refresh.py, a soft step). No network: every input is
already in the repo or the Liquipedia page cache.

SCOPE: every lower-tier record of a tier in context_contract.TIERS (S, A,
B) is ingested, whichever teams play it (docs/architecture/
context-site-contract.md: every team's full data is shown). A lower-tier
record whose match_id is also a rated series belongs to the rated plane and
is skipped. The tracked pool (teams with a rated S/A series in the trailing
POOL_DAYS, plus teams with a scheduled rated match,
checks/roster_freshness.scope) is still computed and stored as information
(the DQ report shows its size); it no longer filters anything.

ENVIRONMENT (ADR-002): the |type= of the tournament infobox on the record's
event page, or on the nearest ancestor page that has one ("Cup/Stage 1" has
none; "Cup" says Online). Offline -> lan, Online -> online, anything else
(Online/Offline, a missing page) -> unknown. Never inferred.

LINEUPS, per team (event_lineups.json, the same store roster_state reads):
  match        the participant list of the record's event page (or the
               nearest ancestor that lists the team): the players that team
               registered for that event
  roster_asof  else the squad history active on the record's date (5-6 players)
  missing      else; players []. Nothing is backfilled.

USAGE (from D:/Face-Off):  python context/context_ingest.py [--dry]
"""
import json
import os
import sys
from datetime import date, timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402,F401
import context_contract as CC  # noqa: E402
import context_store as CS  # noqa: E402

POOL_DAYS = 365


def tracked_pool(matches, today, scheduled=()):
    lo = (today - timedelta(days=POOL_DAYS)).isoformat()
    pool = {t for m in matches if m["date"] >= lo for t in (m["team_a"], m["team_b"])}
    return pool | set(scheduled)


def _parents(page):
    while page:
        yield page
        page = page.rsplit("/", 1)[0] if "/" in page else None


def environment(page, texts):
    """(environment, page it was read from or None)."""
    import events as E
    for p in _parents(page):
        t = texts.get(p)
        typ = E.infobox(t, "Infobox league").get("type", "").strip() if t else ""
        if typ:
            return CC.INFOBOX_TYPE.get(typ.lower(), "unknown"), p
    return "unknown", None


def lineup(el, team, page, day):
    for p in _parents(page):
        got = el.get("pages", {}).get(p, {}).get(team)
        if got:
            return {"players": sorted(got), "source": "match"}
    rows = el.get("squads", {}).get(team)
    if rows:
        act = sorted({p for p, j, e in rows if j <= day and (not e or e > day)})
        if 5 <= len(act) <= 6:
            return {"players": act, "source": "roster_asof"}
    return {"players": [], "source": "missing"}


def to_record(m, env, el, retrieved):
    a, b = m["team_a"], m["team_b"]
    return {"match_id": m["match_id"], "date": m["date"], "event": m.get("event", ""),
            "event_page": m["event_page"], "tier": m.get("tier", ""), "kind": m.get("kind", ""),
            "environment": env[0], "teams": [a, b], "winner": m["winner"],
            "best_of": m.get("best_of"), "maps": [{"map": x.get("map"), "winner": x.get("winner")}
                                                  for x in m.get("maps") or []],
            "lineups": {t: lineup(el, t, m["event_page"], m["date"]) for t in (a, b)},
            "lineage": {"source_page": m["event_page"], "retrieved_at": retrieved,
                        "env_page": env[1], "rev": None}}


def build(lower, matches, today, scheduled, el, pages):
    """(records, envs, pool). pages: {title: (fetched, wikitext)} (lpfetch.cached_pages)."""
    pool = tracked_pool(matches, today, scheduled)
    rated_ids = {m["match_id"] for m in matches}
    by_page = {}
    for m in lower:
        if m.get("event_page") and m.get("match_id") and m["match_id"] not in rated_ids:
            by_page.setdefault(m["event_page"], []).append(m)
    texts = {k: v[1] for k, v in pages.items()}
    envs = {}
    for p in sorted(set(by_page) | {m["event_page"] for m in matches if m.get("event_page")}):
        envs[p] = list(environment(p, texts))
    recs = []
    for p, ms in by_page.items():
        got = pages.get(p)
        for m in ms:
            recs.append(to_record(m, envs[p], el, got[0] if got else None))
    return recs, envs, sorted(pool)


def _scheduled(today):
    import events as E
    import roster_freshness as RFR
    return RFR.scope(E.discover(), today)


def run(today=None, path=None, dq_path=None, dry=False, scheduled=None):
    """Ingest and write the store and the DQ report. A failure leaves the store
    as it was, writes a degraded DQ report and re-raises (the refresh's soft
    step records it). -> the DQ report."""
    import backtest as bt
    import event_lineups as EL
    import lpfetch
    import context_quality as DQ
    today = today or date.today()
    path = path or CS.STORE_PATH
    try:
        try:
            store = CS.load(path)
        except FileNotFoundError:
            store = CS.empty()
        notes = []
        if scheduled is None:
            try:
                scheduled = _scheduled(today)
            except Exception as e:   # noqa: BLE001
                scheduled = {}
                notes.append(f"scheduled matches unavailable ({type(e).__name__}); pool is rated-only")
        recs, envs, pool = build([m for m in bt.read_lower() if m.get("tier") in CC.TIERS],
                                 bt.load_matches(), today, scheduled, EL.load(), lpfetch.cached_pages())
        bad = [(r["match_id"], p) for r in recs for p in CC.check_record(dict(r, lineage=dict(r["lineage"], rev=0)))]
        if bad:
            raise ValueError(f"{len(bad)} records fail the contract, first: {bad[:3]}")
        store["records"] = {k: r for k, r in store["records"].items() if r.get("tier") in CC.TIERS}
        stats = CS.upsert(store, recs, today.isoformat())
        store.update(refreshed=today.isoformat(), pool=pool, envs=envs,
                     schema=CC.STORE_SCHEMA, api=CC.API_VERSION)
        if not dry:
            moved = store.get("_legacy")
            CS.save(store, path)
            if moved and CS.is_db(path) and os.path.exists(CS.LEGACY_PATH):
                os.remove(CS.LEGACY_PATH)     # the database holds it now; the refresh commits the removal
                notes.append("context store moved to Postgres; data/context_store.json removed")
        rep = DQ.report(store, stats, today, notes=notes)
    except Exception as e:   # noqa: BLE001
        rep = DQ.failed(path, today, e)
        if not dry:
            DQ.write(rep, dq_path)
        raise
    if not dry:
        DQ.write(rep, dq_path)
    return rep


def fresh_store(today=None, scheduled=None):
    """A store built from the committed sources alone (no database, no network):
    what the isolation checks mutate. -> store (context_store.load() shape)."""
    import backtest as bt
    import event_lineups as EL
    import lpfetch
    today = today or date.today()
    recs, envs, pool = build([m for m in bt.read_lower() if m.get("tier") in CC.TIERS], bt.load_matches(), today,
                             scheduled if scheduled is not None else {}, EL.load(), lpfetch.cached_pages())
    store = CS.empty()
    CS.upsert(store, recs, today.isoformat())
    store.update(refreshed=today.isoformat(), pool=pool, envs=envs)
    return store


def main(argv=None):
    import context_quality as DQ
    rep = run(dry="--dry" in (argv if argv is not None else sys.argv[1:]))
    print(DQ.summary(rep))
    return 0 if rep["health"] == "ok" else 1


if __name__ == "__main__":
    sys.exit(main())
