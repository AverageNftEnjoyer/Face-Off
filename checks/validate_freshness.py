#!/usr/bin/env python3
"""
Freshness check for the Faceoff site, run on its own schedule by
.github/workflows/validate.yml (separate from the refresh that updates the data).

The refresh job cannot be the only thing that notices it failed: on 2026-10-09
GitHub skipped scheduled runs for nine hours and one run reported success with
old data. This script looks from the outside and answers three questions.

  A. LIVE PAGES  Does Liquipedia hold newer content for a live tournament than
                 the published page cache? (one request per run, only while a tracked
                 tournament is on; none otherwise)
  A2. OVERDUE    Is any tracked match unfinished in the data 12+ hours after its
                 start? (a missing result; no network, starts a forced live refresh)
  B. REFRESH     Did the last refresh say it could not update a live page?
                 (data/refresh_status.json)
  E. REPORTS     Do the evaluation reports the Stats page shows (backtest,
                 walk-forward track record) cover the newest series? They are
                 rewritten by the DAILY refresh, which the verdict starts.
                 (no network)
  C. SITE        Is the deployed site built from the published (Neon) current
                 data/matches.json? (its page carries a data_hash; a mismatch
                 right after a push is a deploy in progress, not a failure)

Exit code 0 = everything current. 1 = the data is behind Liquipedia or the
refresh reported stale pages (the workflow then starts the live refresh and
fails the run). 2 = only the deployed site is behind the published data. When running in
GitHub Actions the verdict is also written to $GITHUB_OUTPUT.

USAGE (repo root):  python checks/validate_freshness.py [--site URL] [--no-liquipedia]
"""
import hashlib
import json
import os
import re
import sys
import tempfile
import urllib.request
from datetime import date, datetime, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402,F401  (puts every code folder on sys.path)

SITE = "https://faceoffcs.com/"
RECENT_REFRESH_MIN = 25      # a data commit younger than this means the refresh is working; skip the Liquipedia request
DEPLOY_GRACE_MIN = 20      # a data commit younger than this may still be building on the host
STALE_FAIL_MIN = 30        # a live page refused this long fails the run; before that the live refresh is started (heal)
REPORT_LAG_DAYS = 3        # a report may trail the newest series by this much (its last eval row is a BO3 with history)


def local_hash():
    with open(os.path.join(ROOT, "data", "matches.json"), "rb") as f:
        return hashlib.sha1(f.read().replace(b"\r\n", b"\n")).hexdigest()[:12]


def site_hash(url):
    """data_hash of the page at `url`, '' when the page predates the stamp."""
    req = urllib.request.Request(url, headers={"User-Agent": "Faceoff-freshness-check/1.0"})
    with urllib.request.urlopen(req, timeout=60) as r:
        html = r.read(40_000_000).decode("utf-8", "replace")
    m = re.search(r'"data_hash":"([0-9a-f]{12})"', html)
    return m.group(1) if m else ""


def minutes_since_data_update(path="matches.json"):
    """Minutes since `path` under data/ ("" = any data file) was last published to Neon, as
    the working copy's sync state records it (db/datastore.py; no database access: the
    workflow restores the refreshes' cached copy); 1e9 when unknown."""
    try:
        import datastore
        at = datastore.synced_at(path)
    except (OSError, ValueError):
        return 1e9
    if at is None:
        return 1e9
    return (datetime.now(timezone.utc) - at).total_seconds() / 60.0


def live_pages_behind(live, current=None):
    """Live pages whose Liquipedia content differs from the repo's cached copy, or
    None when Liquipedia could not be read this run (HTTP 429 / 5xx, a timeout,
    no network): the pages are then unverified, which is not a failure (the next
    check, 30 min later, asks again). Fetched into a scratch cache so the repo's
    cache is untouched. `current` (a set), when given, receives the pages read
    fresh from Liquipedia and found equal to the cached copy."""
    try:
        return _live_pages_behind(live, current)
    except (OSError, ValueError) as e:     # urllib's HTTPError / URLError are OSErrors
        print(f"::warning::could not read Liquipedia ({type(e).__name__}: {e}); "
              f"the live pages are unverified this run", file=sys.stderr)
        return None


def _live_pages_behind(live, current=None):
    import lpfetch
    have = lpfetch.cached_pages()
    saved = lpfetch.CACHE
    behind, same = [], set()
    served = len(lpfetch.STALE_SERVED)
    with tempfile.TemporaryDirectory() as tmp:
        lpfetch.CACHE = tmp
        lpfetch.FRESH_TITLES |= set(live)
        try:
            titles = sorted(live)
            for i in range(0, len(titles), 20):
                got = lpfetch.wikitext(titles[i:i + 20], strict=False)
                for t, txt in got.items():
                    if txt is not None and (t not in have or have[t][1] != txt):
                        behind.append(t)
                    elif txt is not None:
                        same.add(t)
        finally:
            lpfetch.CACHE = saved
    if len(lpfetch.STALE_SERVED) > served:
        print("could not reach Liquipedia for a fresh read; treating the live pages as unverified",
              file=sys.stderr)
    elif current is not None:
        current |= same
    return sorted(behind)


def report_problems(data_dir=None):
    """Evaluation reports the site shows that end more than REPORT_LAG_DAYS before
    the newest Bo3 series in data/matches.json (2026-10-19: both had sat at 10-07 for
    twelve days while results kept coming in). A missing or unreadable report is a
    problem too: the Stats page would lose its panel."""
    data_dir = data_dir or os.path.join(ROOT, "data")
    try:
        with open(os.path.join(data_dir, "matches.json"), encoding="utf-8") as f:
            # the reports score Bo3 series only (backtest.select_eval): a run of Bo1-only days
            # (2026-11-24/25, the Major's Stage 1) leaves them rightly behind the newest series
            newest = max(m["date"] for m in json.load(f) if m.get("best_of") == 3)
    except (OSError, ValueError, KeyError):
        return []          # no series data: the data gates report that, not this check
    out = []
    for name, field in (("backtest_report.json", lambda r: r["data"]["test_range"][1]),
                        ("walkforward_report.json", lambda r: r["oof_range"][1])):
        try:
            with open(os.path.join(data_dir, name), encoding="utf-8") as f:
                through = field(json.load(f))
            lag = (date.fromisoformat(newest) - date.fromisoformat(through)).days
        except (OSError, ValueError, KeyError, TypeError, IndexError) as e:
            out.append(f"data/{name} could not be read ({type(e).__name__}); the Stats page loses its panel")
            continue
        if lag > REPORT_LAG_DAYS:
            out.append(f"data/{name} covers series to {through}, the data to {newest} ({lag} days behind): "
                       f"the Stats page shows old scores")
    return out


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    url = argv[argv.index("--site") + 1] if "--site" in argv else SITE
    problems, site_only = [], []
    hard = []         # real staleness: red at once (the workflow still starts a refresh)
    notes = []        # worth knowing, never red: unverified pages, steps the refresh skipped
    heal = False      # B: a fresh refusal -> start the live refresh without failing the run
    current = set()   # A: live pages this run read from Liquipedia and found equal to the published copy

    # A. live pages against Liquipedia
    import refresh_scope as rs
    if "--no-liquipedia" not in argv:
        live = rs.live_titles(date.today())
        recent = minutes_since_data_update("")
        if live and recent < RECENT_REFRESH_MIN:
            # the live refresh just ran and published: asking Liquipedia again adds a request and tells us nothing
            print(f"data was refreshed {recent:.0f} min ago: not asking Liquipedia again")
        elif live:
            behind = live_pages_behind(live, current)
            if behind is None:
                notes.append(f"Liquipedia could not be read; live pages unverified this run: {sorted(live)}")
            elif behind:
                # healable: a live match moves faster than the 15-min refresh; the workflow
                # starts the live refresh and only goes red if that does not fix it
                problems.append(f"Liquipedia has newer content than the published data for: {behind}")
            else:
                print(f"live pages current with Liquipedia: {sorted(live)}")
        else:
            print("no match is due, under way or overdue: nothing to ask Liquipedia")

    # A2. results the site is missing no matter what the live window says: a series that
    # started 12+ hours ago and is still unfinished in the data (2026-10-15: Legacy-FURIA)
    overdue = rs.overdue_matches() if "--no-liquipedia" not in argv else []
    for o in overdue:
        msg = f"no result recorded for a match that started 12+ hours ago: {o}"
        problems.append(msg)
        hard.append(msg)

    # B. what the last refresh reported
    try:
        with open(os.path.join(ROOT, "data", "refresh_status.json"), encoding="utf-8") as f:
            st = json.load(f)
        stale = [p for p in st.get("stale_pages") or [] if p not in current]
        if current & set(st.get("stale_pages") or []):
            print(f"the last refresh could not update {sorted(current & set(st['stale_pages']))}, but this "
                  f"check read them from Liquipedia and the published copy is current")
        if stale:
            # one refusal is healed by starting the live refresh at once; a page that has
            # stayed stale for STALE_FAIL_MIN (retries keep failing) fails the run, but it is
            # still HEALABLE, never hard (issue #25, 2026-10-31): a Liquipedia refusal leaves
            # the page unverified, and the live refresh this run starts is what fixes it. The
            # workflow waits for that refresh and re-checks; the run is red only when the
            # page is still stale after it (Liquipedia kept refusing) or the refresh failed.
            try:
                since = datetime.strptime(str(st.get("stale_since")), "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
                age = (datetime.now(timezone.utc) - since).total_seconds() / 60
            except (TypeError, ValueError):
                age = float("inf")
            if age >= STALE_FAIL_MIN:
                problems.append(f"the last refresh could not update {stale} for {age:.0f} min")
            else:
                heal = True
                print(f"::warning::Liquipedia refused {st['stale_pages']} {age:.0f} min ago; starting the live "
                      f"refresh now (fails only after {STALE_FAIL_MIN} min)")
        for e in st.get("errors") or []:
            notes.append(f"the last refresh skipped step '{e.get('step')}' at {e.get('at')}: "
                         f"{e.get('error_type')}: {e.get('message')}")
    except (OSError, ValueError):
        pass

    # E. evaluation reports against the series data (the daily refresh rewrites them)
    rep_bad = report_problems()
    problems.extend(rep_bad)
    hard.extend(rep_bad)
    daily_bad = rep_bad                    # what only the daily refresh can fix

    # C. the deployed site against the published data
    try:
        theirs, mine = site_hash(url), local_hash()
        if theirs == mine:
            print(f"site is built from the published data ({mine})")
        elif minutes_since_data_update() < DEPLOY_GRACE_MIN:
            print(f"site shows {theirs or 'no stamp'}, Neon has {mine}: data was published in the last "
                  f"{DEPLOY_GRACE_MIN} minutes, so a deploy is probably still running")
        else:
            site_only.append(f"the site is built from data {theirs or '(no stamp)'} but Neon has {mine}; "
                             f"check the Vercel deployment")
    except (OSError, ValueError) as e:
        site_only.append(f"could not read the site at {url}: {e}")

    hard.extend(site_only)
    for p in problems + site_only:
        print("FAIL:", p, file=sys.stderr)
    for n in notes:
        print("NOTE:", n, file=sys.stderr)
    code = 1 if problems else 2 if site_only else 0
    out = os.environ.get("GITHUB_OUTPUT")
    if out:
        with open(out, "a", encoding="utf-8") as f:
            f.write(f"code={code}\nneeds_refresh={'true' if heal or len(problems) > len(daily_bad) else 'false'}\n")
            f.write(f"needs_daily_refresh={'true' if daily_bad else 'false'}\n")
            f.write(f"force_refresh={'true' if overdue else 'false'}\n")
            f.write(f"hard={'true' if hard else 'false'}\n")
    write_summary(code, problems + site_only, hard, notes, heal)
    return code


def write_summary(code, fails, hard, notes, heal):
    """The verdict and every reason on the run page ($GITHUB_STEP_SUMMARY), so nobody
    has to open the logs (or have admin access) to know why a run is red."""
    path = os.environ.get("GITHUB_STEP_SUMMARY")
    if not path:
        return
    verdict = ("current" if code == 0 else "behind: hard (red)" if hard
               else "behind: healable (the live refresh was started; the run re-checks after it)")
    lines = [f"### Freshness check: {verdict}", ""]
    lines += [f"- **FAIL{' (hard)' if f in hard else ''}:** {f}" for f in fails]
    if heal and not fails:
        lines.append("- a fresh Liquipedia refusal: the live refresh was started")
    lines += [f"- note: {n}" for n in notes]
    if len(lines) == 2:
        lines.append("- Liquipedia, the published data and the deployed site agree.")
    with open(path, "a", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n\n")


if __name__ == "__main__":
    sys.exit(main())
