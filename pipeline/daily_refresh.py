#!/usr/bin/env python3
"""
Daily data refresh for the Faceoff hub (run by .github/workflows/daily-refresh.yml).

1. Discover new tournament pages. Main source: Liquipedia's tier categories
   ("S-Tier Tournaments", "A-Tier Tournaments"), newest additions first (one
   request per tier per run). B-tier and lower are not tracked. A candidate is
   kept only when its own infobox says S or A tier (`liquipediatier`), it is not a
   qualifier / showmatch / weekly / monthly / misc / points-circuit page
   (`liquipediatiertype`), it starts this year or next and it lasts at most
   events.MAX_DAYS days. A tiered sub-page of another event that is dated
   apart from it (ESL Challenger League cups, Thunderpick regional events)
   feeds that event and is skipped like a qualifier. Stage sub-pages ("<event>/Stage 1") come from one
   `allpages` listing per parent path. Second source (unchanged): `allpages`
   listings for the tracked series (a page there whose own infobox names a
   tier below A is dropped). Main events and their stage pages are
   appended to data/raw/lp_titles_selected.txt.
2. Mark pages that can still change as stale for this run: every live
   tournament, anything that ended in the last REFRESH_DAYS days or starts in
   the next AHEAD_DAYS days, their stage pages, and the team pages of every
   team in them (rosters, stand-ins, logos). Everything else keeps being
   served from the cache.
3. Rebuild, in order: data/matches.json (collect_liquipedia), data/
   roster_events.json (rosters --candidate, then pipeline/roster_watch.py
   auto_promote: applied unless a run has more than AUTO_MAX prediction-moving
   changes, which are held for a "roster-review" issue), viewer/assets.json + new images
   (fetch_assets), data/lineups.json (per-series five-man lineups from the
   detail pages of Valve's public repository on GitHub, incremental: only
   snapshots newer than the file's newest one are read, so most runs
   download nothing; a failure here is reported and never stops the refresh), data/valve_results.json (the second
   results source for the cross_source gate: the match rows of those pages,
   incremental the same way, a failure only warns), data/vrs_snapshots.json
   (Valve's global standings tables as dated snapshots, collectors/vrs.py: new
   tables only, published = the day this refresh first sees them; reference
   signal for checks/vrs_divergence.py, a failure only warns), and last
   data/matches_lower.json (pipeline/lower_refresh.py: B-tier results for team
   pages and rating data, never events; own request budget; a failure only
   warns and never blocks the S/A data; once a day, FACEOFF_LOWER_SWEEP=1, the
   deeper sweep plus checks/lower_coverage.py, the B-tier completeness audit),
   then the context store in Postgres (DATABASE_URL) and data/context_dq.json
   (context/context_ingest.py: the context plane, never a model input; no
   network; a failure keeps the prior store and only warns).

The site itself is built from these files on each deploy
(python viewer/build_viewer.py public/index.html, see vercel.json).

All requests go through collectors/lpfetch.py: descriptive User-Agent, gzip, at most
one request every 2.5 s, no action=parse. A typical run is 15-50 requests.

LIVE MODE (python pipeline/daily_refresh.py --live, run every 10 minutes by
.github/workflows/live-refresh.yml): only while a tracked tournament is on (its
dates, one day either side) the event's pages are read again and matches.json is
rebuilt, 1-3 requests and no assets. Outside a tournament it exits at once.

A page that was meant to be refreshed but could only be served from the cache
(Liquipedia refused us) is retried after a pause and, if it stays stale, listed
in data/refresh_status.json so the workflow fails loudly instead of reporting a
green run with old results.

USAGE (from the repo root):  python pipeline/daily_refresh.py [--dry-run] [--live]
"""

import os
import sys
from datetime import date, datetime, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402,F401  (puts every code folder on sys.path)

import lpfetch  # noqa: E402

# the discovery and scope rules live in pipeline/refresh_scope.py (shared with lower_refresh,
# box_refresh, lower_coverage, validate_freshness); re-exported here for one release
from refresh_scope import (  # noqa: E402,F401
    event_info, is_stage, SKIP_TIERTYPES, REFRESH_DAYS, AHEAD_DAYS, TIERS, TIER_CATEGORIES, YEAR_RE,
    SERIES, ESL_PL, SKIP_SEGMENTS, TITLES_FILE, wanted, tier_members, tier_candidates,
    is_main_event, page_texts, stage_pages, discover_tiers, discover, stale_titles,
    LIVE_WINDOW_DAYS, OVERDUE_ALERT, OVERDUE_GIVE_UP, match_window_active, overdue_matches,
    live_titles, _now,
)


STATUS_FILE = os.path.join(ROOT, "data", "refresh_status.json")
# Steps that failed this run: {"step", "error_type", "message", "at"}. Written into
# refresh_status.json ("errors") so the freshness check and the run summary can say
# exactly what went wrong without anyone opening the logs.
STEP_ERRORS = []


def record_error(step, e):
    STEP_ERRORS.append({"step": step, "error_type": type(e).__name__, "message": str(e)[:300],
                        "at": _now().strftime("%Y-%m-%dT%H:%M:%SZ")})
    print(f"WARNING {step}: refresh skipped ({type(e).__name__}: {e})", file=sys.stderr)


def soft_step(step, fn, *args, **kwargs):
    """Run an optional step: a failure (Liquipedia refusing a page with no cached
    copy, a network error, a parser bug) is recorded and the run goes on, so the
    data that did refresh still publishes. Returns fn's result, or None."""
    try:
        return fn(*args, **kwargs)
    except (Exception, SystemExit) as e:   # noqa: BLE001
        record_error(step, e)
        return None
RETRY_PAUSES = (120,)      # full daily run: wait this long (seconds) before asking Liquipedia again for refused pages
# Live runs fire every 10 minutes, so the next run IS the retry: one short try,
# no waiting loop. (A patient loop held the shared queue for 22 minutes when
# Liquipedia refused the runner's address.)
LIVE_RETRY_BACKOFF = [20]
LIVE_MAX_RETRY_AFTER = 60
STALE_FAIL_MINUTES = 30    # live runs turn red only after pages have been stale this long


def stale_live(live):
    """Live pages that a refresh asked for and only the cache could answer."""
    served = set()
    for entry in lpfetch.STALE_SERVED:
        served |= set(str(entry).split("|"))
    return sorted(t for t in live if t in served)


def refresh_live(live, collect, pauses=RETRY_PAUSES):
    """Refresh the live pages, rebuild matches.json, and retry pages Liquipedia
    refused after each pause in `pauses`; returns the live pages still stale."""
    import time
    import collect_liquipedia
    lpfetch.FRESH_TITLES |= live
    lpfetch.STALE_SERVED.clear()
    collect()
    stale = stale_live(live)
    for pause in pauses:
        if not stale:
            break
        print(f"live pages still stale after the refresh: {stale}; trying again in {pause}s")
        time.sleep(pause)
        lpfetch._THROTTLED[0] = False
        lpfetch.STALE_SERVED.clear()
        lpfetch.RUN_STARTED = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())  # a copy fetched now counts as fresh
        lpfetch._CONFIRMED.clear()
        collect()
        stale = stale_live(live)
    return stale



def _load_status():
    import json
    try:
        with open(STATUS_FILE, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def write_status(stale, live, errors=None):
    """data/refresh_status.json: {ok, stale_pages, stale_since}. `stale_since` is
    when the pages FIRST went stale and stays put while they are stale, so the
    file changes (and commits) only when an outage starts or ends, never on every
    run. `--check-status` turns a long outage into a red run."""
    import json
    old = _load_status() or {}
    if stale:
        since = old.get("stale_since") if old.get("stale_pages") else None
        new = {"ok": False, "stale_pages": stale,
               "stale_since": since or _now().strftime("%Y-%m-%dT%H:%M:%SZ")}
    else:
        new = {"ok": True, "stale_pages": [], "stale_since": None}
    errors = STEP_ERRORS if errors is None else errors
    if errors:
        new["errors"] = list(errors)
    if "postgres" in old:   # db/pgsync.py's own key: it runs after this and keeps it current
        new["postgres"] = old["postgres"]
    if old != new:
        with open(STATUS_FILE, "w", encoding="utf-8") as f:
            json.dump(new, f, indent=1)
            f.write("\n")
    if stale:
        print(f"STALE: could not refresh {len(stale)} live tournament page(s): {stale}", file=sys.stderr)


def check_status(max_stale_minutes, now=None):
    """Exit code for the workflows' last step: 0 when current, or stale for less
    than `max_stale_minutes` (a warning only: the next run retries); 1 once the
    pages have been stale that long. 0 minutes = fail on any staleness."""
    st = _load_status() or {}
    if not st.get("stale_pages"):
        print("live pages are current")
        return 0
    since = st.get("stale_since")
    try:
        age = ((now or _now()) - datetime.strptime(str(since), "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)).total_seconds() / 60
    except (TypeError, ValueError):
        age = float("inf")     # no usable timestamp: treat as long stale
    msg = f"Liquipedia refused these live pages {age:.0f} min ago or more: {st['stale_pages']}; the site shows older results"
    if age >= max_stale_minutes:
        print(msg, file=sys.stderr)
        return 1
    print(f"::warning::{msg} (will fail after {max_stale_minutes} min; the next run retries)")
    return 0


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    dry = "--dry-run" in argv
    today = date.today()

    if "--check-status" in argv:
        mins = float(argv[argv.index("--max-stale-minutes") + 1]) if "--max-stale-minutes" in argv else 0.0
        sys.exit(check_status(mins))

    if "--live" in argv:
        live = live_titles(today, force="--force" in argv)
        if not live:
            print("no match is due, under way or overdue: nothing to ask Liquipedia (--force overrides)")
            return
        print(f"live tournament pages: {sorted(live)}")
        import collect_liquipedia
        collect_liquipedia.OFFLINE = False
        # one short retry, no waiting loop: the next scheduled run is the retry
        lpfetch.RETRY_BACKOFF[:] = LIVE_RETRY_BACKOFF
        lpfetch.MAX_RETRY_AFTER = LIVE_MAX_RETRY_AFTER
        stale = soft_step("live pages", refresh_live, live, collect_liquipedia.main, pauses=())
        if stale is None:
            stale = sorted(live)
        write_status(stale, live)
        print(f"live refresh done; Liquipedia API requests sent: {lpfetch.NETWORK_REQUESTS[0]}")
        return

    # stale pages come from the CURRENT cache, before new titles are appended
    titles, teams, soon = stale_titles(today)
    selected, new = discover(today, soon)
    print(f"tracked tournament pages: {len(selected)}; new: {len(new)}")
    for t in new:
        print("  +", t)
    new = [t for t in new if not lpfetch.excluded(t)]
    if new and not dry:
        with open(TITLES_FILE, "a", encoding="utf-8") as f:
            f.write("".join(t + "\n" for t in new))
    titles |= set(new)
    print(f"refreshing {len(titles)} tournament pages and {len(teams)} team pages")
    if dry:
        for t in sorted(titles):
            print("  ~", t)
        print(f"Liquipedia requests sent: {lpfetch.NETWORK_REQUESTS[0]}")
        return
    import collect_liquipedia
    collect_liquipedia.OFFLINE = False
    live = live_titles(today)
    # 1) the live tournament pages alone, first, while Liquipedia's rate budget is
    #    untouched: on 2026-10-14 the bulk refresh got rate-limited and the live page,
    #    fetched in the same batch, was refused with it
    stale = []
    if live:
        stale = soft_step("live pages", refresh_live, live, collect_liquipedia.main, pauses=())
        stale = sorted(live) if stale is None else stale
    # 2) then every other tracked tournament and team page (matches.json is written at
    #    the end of a successful collect, so a crash here leaves the last good file)
    lpfetch.FRESH_TITLES |= titles | teams
    lpfetch._THROTTLED[0] = False
    soft_step("tournament and team pages", collect_liquipedia.main)
    # 3) a live page refused in step 1 gets the full retry (pause, ask again) at the end
    if stale:
        lpfetch._THROTTLED[0] = False
        again = soft_step("live pages (retry)", refresh_live, set(stale), collect_liquipedia.main)
        stale = stale if again is None else again
    write_status(stale, live)

    soft_step("rosters", refresh_rosters)
    soft_step("assets", refresh_assets)
    # which team pages Liquipedia answered this run (checks/roster_freshness.py
    # holds every team with an upcoming match to a verification SLA)
    soft_step("roster status", record_roster_status, teams)

    # lineups are optional input (roster-core features): a failure here must
    # never break the data refresh, so it is reported and the old file is kept
    try:
        import lineups
        lineups.OFFLINE = False
        lineups.main(incremental=True)
    except (Exception, SystemExit) as e:   # noqa: BLE001
        record_error("lineups", e)
        print("lineups: data/lineups.json unchanged", file=sys.stderr)

    # second results source (Valve's per-roster match rows) for the cross_source
    # gate: read-only cross-check, so an outage only warns; the committed file
    # stays and the gate keeps comparing against it
    try:
        import valve_results
        valve_results.main(offline=False, incremental=True)
    except (Exception, SystemExit) as e:   # noqa: BLE001
        record_error("valve_results", e)
        print("valve_results: data/valve_results.json unchanged", file=sys.stderr)
    soft_step("vrs snapshots", refresh_vrs)
    refresh_lower()
    # the daily sweep's completeness audit (FACEOFF_LOWER_SWEEP=1, the evening run): pages it
    # finds are added and the lower file rebuilt here, so the context store below gets them today
    if os.environ.get("FACEOFF_LOWER_SWEEP") == "1":
        soft_step("B-tier coverage audit", refresh_lower_coverage)
        # the rating rules' learning loop, report only (ledger/ev_refit.py): a few seconds, Neon read-only
        soft_step("ev rules refit", refresh_ev_rules)
    # derived files the site reads that no other step rewrites: without these the
    # Stats page's backtest / track-record boxes and the notes' squad tenure stay at
    # the day someone last ran them by hand (2026-10-19: frozen since 10-07 / 10-08)
    soft_step("event lineups", refresh_event_lineups)
    # the context plane (B-tier and below, never a model input): needs the lower tier
    # and the event lineups above; a failure keeps the prior store and marks the DQ
    # report degraded (context/context_ingest.py)
    soft_step("context plane", refresh_context)
    soft_step("evaluation reports", refresh_reports)
    # the final status carries every step error of the run (written again only if it changed)
    write_status(stale, live)
    print(f"refresh done; Liquipedia API requests sent: {lpfetch.NETWORK_REQUESTS[0]}"
          + (f"; {len(STEP_ERRORS)} step(s) failed and were skipped: {[e['step'] for e in STEP_ERRORS]}" if STEP_ERRORS else ""))


def refresh_rosters():
    """Stage the roster candidate from the team pages and promote it
    (roster_watch.auto_promote): changes that cannot move a prediction always, the
    rest when a run has at most roster_watch.AUTO_MAX of them. Held changes go to
    data/roster_diff.md, which the workflow turns into a "roster-review" issue."""
    import json
    import rosters
    import roster_watch as RW
    rosters.OFFLINE = False
    rosters.CANDIDATE = True
    rosters.main()
    live, cand = RW.load(RW.LIVE), RW.load(RW.CAND)
    report = os.path.join(ROOT, "data", "roster_diff.md")
    if cand is None:
        print("roster_watch found no candidate to diff", file=sys.stderr)
        return
    new, applied, held = RW.auto_promote(live, cand, RW.tracked_titles())
    if new != (live or {}):
        with open(RW.LIVE, "w", encoding="utf-8") as f:
            json.dump(new, f, indent=1, ensure_ascii=False, sort_keys=True)
    for kind, team, tour, detail in applied:
        print(f"  roster {kind}: {team} @ {tour}: {detail}")
    print(f"rosters: {len(applied)} change(s) applied to data/roster_events.json, {len(held)} held for review")
    if held:
        with open(report, "w", encoding="utf-8") as f:
            f.write(RW.report_md(held))
        print(f"roster changes need human review: see data/roster_diff.md ({len(held)} held)", file=sys.stderr)
    elif os.path.exists(report):
        os.remove(report)


def refresh_assets():
    import fetch_assets
    fetch_assets.OFFLINE = False
    fetch_assets.main()


ROSTER_STATUS = os.path.join(ROOT, "data", "roster_status.json")


def record_roster_status(teams, today=None, path=ROSTER_STATUS):
    """data/roster_status.json {"checked": {team: last day its Liquipedia page was
    answered}}: the team pages asked for this run that Liquipedia answered
    (lpfetch.VERIFIED; a page served from the cache because of throttling is not
    verified). Day precision, rewritten only when a date moves, so the file
    changes at most once a day."""
    import json
    today = (today or _now().date()).isoformat()
    try:
        with open(path, encoding="utf-8") as f:
            old = json.load(f)
    except (OSError, ValueError):
        old = {}
    checked = dict(old.get("checked") or {})
    for t in sorted(set(teams) & lpfetch.VERIFIED):
        checked[t] = today
    new = {"checked": dict(sorted(checked.items()))}
    if new != old:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(new, f, indent=1, ensure_ascii=False)
            f.write("\n")
    return new


def refresh_vrs():
    """data/vrs_snapshots.json: Valve's newest global standings tables (none on
    most days; Valve publishes about monthly)."""
    import vrs
    vrs.main([])


def refresh_event_lineups():
    """data/event_lineups.json from the pages cached above (no network, ~3 s)."""
    import event_lineups
    event_lineups.main()


REPORTS_ENV = "FACEOFF_EVAL_REPORTS"   # "daily": this run rebuilds the reports only when they are behind
REPORTS_MAX_LAG_DAYS = 1                # ...more than this many days behind the newest series


def reports_lag_days(data_dir=None):
    """Days the evaluation reports trail the newest Bo3 series in data/matches.json
    (the larger of the two; None when a report or the data cannot be read)."""
    import json
    data_dir = data_dir or os.path.join(ROOT, "data")
    try:
        with open(os.path.join(data_dir, "matches.json"), encoding="utf-8") as f:
            # the reports score Bo3 series only (backtest.select_eval), so the newest Bo3 is the bar
            newest = date.fromisoformat(max(m["date"] for m in json.load(f) if m.get("best_of") == 3))
        lags = []
        for name, field in (("backtest_report.json", lambda r: r["data"]["test_range"][1]),
                            ("walkforward_report.json", lambda r: r["oof_range"][1])):
            with open(os.path.join(data_dir, name), encoding="utf-8") as f:
                lags.append((newest - date.fromisoformat(field(json.load(f)))).days)
        return max(lags)
    except (OSError, ValueError, KeyError, TypeError, IndexError):
        return None


def refresh_reports():
    """data/backtest_report.json and data/walkforward_report.json on today's data
    (~3 min). Evaluation only: both score the shipped engine and change no weight.
    Once a day: with FACEOFF_EVAL_REPORTS=daily (the workflow sets it on every run
    but the evening one) they are rebuilt only when they trail the newest series
    by more than REPORTS_MAX_LAG_DAYS (a failed or skipped evening run), well
    inside checks/validate_freshness.py's 3 days."""
    if os.environ.get(REPORTS_ENV) == "daily":
        lag = reports_lag_days()
        if lag is not None and lag <= REPORTS_MAX_LAG_DAYS:
            print(f"evaluation reports: {lag} day(s) behind the newest series; rebuilt by the evening run")
            return
    import backtest
    import walkforward
    backtest.main(["--quiet"])
    walkforward.main([])


def refresh_context():
    """data/context_store.json + data/context_dq.json (context/context_ingest.py)."""
    import context_ingest
    import context_quality
    print(context_quality.summary(context_ingest.run()))


def refresh_ev_rules():
    """The live engine's rating rules refit (ledger/ev_refit.py), evening run only: grades the logged moments and plays
    (read-only), and either reports "not enough plays" or fits a candidate and runs the walk-forward gate. Writes only
    data/ev_rules_report.json (published by this run's datasync push); never applies a version (that is by hand, with
    the engine's deploy). Seconds, no request outside Neon; skipped without DATABASE_URL."""
    import pgconn
    if not pgconn.configured():
        print("ev rules refit: no DATABASE_URL, skipped")
        return
    import ev_refit
    ev_refit.main([])


def refresh_lower_coverage():
    """checks/lower_coverage.py: no B-tier series our teams played may be missing
    (data/lower_coverage.json; the workflow opens an issue for what it cannot fix)."""
    import lower_coverage
    print(lower_coverage.summary(lower_coverage.run()))


def refresh_lower(run=None):
    """Lower-tier results (data/matches_lower.json: Elo data and team-page
    results, never events). Runs LAST in the daily run (never in --live), so it
    can neither delay nor block the S/A data, with its own request budget
    (pipeline/lower_refresh.py). Any failure is a WARNING: the committed file
    stays and the run goes on. Returns the step's report, or None on failure."""
    s0 = lpfetch.NETWORK_REQUESTS[0]
    try:
        import lower_refresh
        rep = (run or lower_refresh.run)()
        print(lower_refresh.report_line(rep))
        for w in rep.get("warnings", []):
            print(f"WARNING lower tier: {w}", file=sys.stderr)
        return rep
    except (Exception, SystemExit) as e:   # noqa: BLE001
        record_error("lower tier", e)
        print(f"lower tier: data/matches_lower.json unchanged; {lpfetch.NETWORK_REQUESTS[0] - s0} "
              f"Liquipedia requests sent by this step", file=sys.stderr)
        return None


if __name__ == "__main__":
    main()
