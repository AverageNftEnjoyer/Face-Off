#!/usr/bin/env python3
"""
Roster freshness check: the lineup data behind every upcoming prediction must
be current, and a stale lineup must be impossible to miss.

On 2026-10-20 the site showed The MongolZ with the lineup Valve's monthly
files had through 9 Sep, five weeks after two of those players were benched
(docs/fixes/fix-roster-freshness.md). Nothing said the data was old. This check is
the guard.

SCOPE: every team with an unfinished match in the next SCOPE_DAYS days.

FAILS (exit 1) when, for a team in scope:
  never read    no cached Liquipedia team page and no record that one was
                looked up: the pipeline never asked for it.
  absence stale Liquipedia once answered that the team has no page, but that
                answer is older than SLA_DAYS (not re-checked).
  unverified    its Liquipedia team page was not answered by Liquipedia within
                SLA_DAYS (data/roster_status.json, written by every daily
                refresh; the page's own cache stamp also counts, since a page
                fetched with new content is verified then). Liquipedia is the
                upstream: a page we have not re-read may hold a move we lack.
  not ingested  the five data/event_lineups.json's squad history gives for
                today differs from the active roster on the cached team page:
                a move upstream that the squad data has not taken in.
  site behind   the roster the site shows (viewer/assets.json) differs from
                the cached team page.
  card stale    a roster flag on the site was read from the published five-man
                lineups (Valve, monthly) and those end before the team's last
                squad move: the card describes a lineup that no longer exists.
                That is the 2026-10-20 MongolZ failure; roster_flags now reads
                the squad history, so this fires only if that regresses.
WARNS (printed, never fails) when:
  no team page  Liquipedia answered within SLA_DAYS that the team has no page
                (a lookup that ran and found nothing: lpfetch's missing-page
                record, re-confirmed by roster_status.json). Nothing upstream
                can be read, so the roster is unverified: the site marks it so
                ("absent" in the result). E.g. "PRIVATE", 1win Private Club's
                undisclosed team, whose team template links a page that does
                not exist.
  lineup lag    the newest published five-man lineup (data/lineups.json, Valve,
                monthly) predates the team's last squad move. The site no longer
                reads a lineup change from those files (roster_flags uses the
                squad history), so this is context, not an error.
  no squad      the team has no Liquipedia squad history: its lineup changes
                come only from Valve's monthly files and hand overrides.

SLA_DAYS = 2. The daily refresh re-reads every team page in scope four times a
day (every 6 h), so a page two days old means about eight refreshes in a row
did not reach it (Liquipedia throttling, a broken workflow). Two days still
leaves time to act before most matches: the MongolZ move was 15 days before
the match, and a mid-event stand-in reaches the site through the tournament
page, which the 15-minute live refresh re-reads. A tighter SLA would turn one
throttled day into a red run; a looser one would let a week-old roster stand.

Output is loud on purpose: a banner, one line per team and problem, GitHub
::error:: / ::warning:: annotations and the run summary when in Actions.
The site build (viewer/build_viewer.py) runs the same assessment, prints it
and puts the failing teams on the page; the build itself never fails on it.

USAGE (repo root):  python checks/roster_freshness.py [--today YYYY-MM-DD] [--json]
"""
import json
import os
import sys
from datetime import date, timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402,F401  (puts every code folder on sys.path)

SLA_DAYS = 2
SCOPE_DAYS = 14          # the daily refresh's look-ahead (refresh_scope.AHEAD_DAYS)
STATUS = os.path.join(paths.DATA, "roster_status.json")


def _read(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def scope(events, today, days=SCOPE_DAYS):
    """{team: first upcoming match day} for teams with an unfinished match
    dated today .. today + days (a match with no day yet counts while its event
    starts within the window)."""
    hi = (today + timedelta(days=days)).isoformat()
    lo = today.isoformat()
    out = {}
    for e in events:
        for m in e["matches"]:
            if m.get("finished") or not (m.get("t1") and m.get("t2")):
                continue
            d = m.get("day") or (e["start"] if e["start"] >= lo else None)
            if d and lo <= d <= hi:
                for t in (m["t1"], m["t2"]):
                    out[t] = min(out.get(t, d), d)
    return out


def missing_pages(teams):
    """{team: date Liquipedia last answered that its page does not exist}, from
    the cached responses (lpfetch's missing-page record; no network)."""
    import lpfetch
    lpfetch.cached_pages()
    return {t: lpfetch._MISSING[t][:10] for t in teams if lpfetch._MISSING.get(t)}


def page_rosters(teams):
    """{team: (sorted active player ids, cache fetched date or None)} from the
    cached Liquipedia team pages (no network)."""
    import lpfetch
    import events as E
    import fetch_assets as FA
    idx = lpfetch.cached_pages()
    out = {}
    for t in teams:
        if t not in idx:
            continue
        players = sorted(p["id"].lower() for p in FA.active_roster(idx[t][1])
                         if p["id"] and not E.is_coach(p["role"]))
        out[t] = (players, (idx[t][0] or "")[:10] or None)
    return out


def assess(today, teams, checked, squads, pages, shown, published=None, cards=None, absent=None):
    """Pure assessment. -> {"asof", "sla_days", "teams": n, "fail": {team: [reason]},
    "warn": {team: [reason]}}
      teams      {team: first upcoming match day}
      checked    {team: last day Liquipedia answered its page} (roster_status.json)
      squads     {team: squad rows} (event_lineups.json "squads")
      pages      {team: (active ids, cache fetched date)} (page_rosters)
      shown      {team: player ids the site shows} (assets.json, coaches out)
      published  {team: date of the newest published five-man lineup} (optional)
      cards      {team: [roster flags the site shows for it today]} (optional)
      absent     {team: date Liquipedia answered that its page does not exist} (optional)
    -> also "absent": {team: reason} for teams verifiably without a page"""
    import roster_state as RS
    day = today.isoformat()
    fail, warn, gone = {}, {}, {}
    absent = absent or {}
    for t in sorted(teams):
        f, w = [], []
        page = pages.get(t)
        seen = max([d for d in (checked.get(t), page[1] if page else None) if d] or [""]) or None
        if not page and t in absent:
            # a lookup ran and found no page: an external absence, not our gap, as long
            # as it was re-confirmed within the SLA (the page may since have been made)
            when = max(d for d in (checked.get(t), absent[t]) if d)
            if (today - date.fromisoformat(when)).days > SLA_DAYS:
                f.append(f"Liquipedia reported no team page on {when}, not re-checked within {SLA_DAYS} days")
            else:
                gone[t] = f"no Liquipedia team page (Liquipedia reported it missing, last checked {when}): roster unverified"
                w.append(gone[t])
        elif not page:
            f.append("no cached Liquipedia team page: its roster has never been read")
        elif not seen or (today - date.fromisoformat(seen)).days > SLA_DAYS:
            age = f"{(today - date.fromisoformat(seen)).days} days ago" if seen else "never"
            f.append(f"team page last verified with Liquipedia {seen or ''} ({age}; limit {SLA_DAYS} days)".replace(" ()", ""))
        rows = squads.get(t)
        if page and page[0]:
            if rows:
                five = RS.five_on(rows, day)
                if five != page[0]:
                    f.append(f"squad data not ingested: the team page lists {', '.join(page[0])}; "
                             f"the squad history gives {', '.join(five) or 'nobody'}")
            if t in shown and sorted(shown[t]) != page[0]:
                f.append(f"site shows {', '.join(sorted(shown[t])) or 'nobody'}; "
                         f"the team page lists {', '.join(page[0])}")
        last = RS.last_change(rows, day) if rows else None
        for fl in (cards or {}).get(t, ()):
            if fl.get("src") == "lineups" and last and (fl.get("thru") or "") < last:
                f.append(f"the match card's roster note comes from five-man lineups known through {fl.get('thru')}, "
                         f"before the {last} squad move: \"{fl.get('r')}\"")
        if not rows and t not in gone:
            w.append("no Liquipedia squad history: lineup changes come only from Valve's monthly files and hand overrides")
        elif published and published.get(t):
            # the published five-man lineups (Valve's monthly files) lag a squad move for weeks. That only
            # matters while the roster the site shows is unverified: once the team page, the squad history
            # and the shown roster all agree on the latest five, the lag is nothing to act on
            verified = bool(page and page[0] and rows and RS.five_on(rows, day) == page[0]
                            and (t not in shown or sorted(shown[t]) == page[0]))
            if last and published[t] < last and not verified:
                w.append(f"published five-man lineups end {published[t]}, before the {last} squad move "
                         f"(the site uses the squad history)")
        if f:
            fail[t] = f
        if w:
            warn[t] = w
    return {"asof": day, "sla_days": SLA_DAYS, "teams": len(teams), "fail": fail, "warn": warn, "absent": gone}


def run(today=None):
    """assess() over the repo's files."""
    import events as E
    import lineup_features as LF
    import backtest as bt
    today = today or date.today()
    teams = scope(E.discover(), today)
    status = _read(STATUS, {})
    store = _read(os.path.join(paths.DATA, "event_lineups.json"), {})
    assets = _read(os.path.join(paths.ROOT, "viewer", "assets.json"), {}).get("teams", {})
    shown = {t: [p["id"].lower() for p in rec.get("roster", []) if not E.is_coach(p.get("role"))]
             for t, rec in assets.items()}
    import roster_flags as RF
    matches = bt.load_matches()
    hist = LF.team_history(matches, LF.load())
    published = {t: rows[-1][0] for t, rows in hist.items() if rows and t in teams}
    fl = RF.load_flagger(matches)
    cards = {t: fl.flags(t, today.isoformat()) for t in teams}
    return assess(today, teams, status.get("checked") or {}, store.get("squads") or {},
                  page_rosters(teams), shown, published, cards, missing_pages(teams))


def report(res, out=sys.stdout, gh=None):
    """Print the verdict: a banner and one line per team and problem."""
    gh = os.environ.get("GITHUB_ACTIONS") == "true" if gh is None else gh
    nf = len(res["fail"])
    head = (f"ROSTER DATA STALE: {nf} of {res['teams']} teams with an upcoming match"
            if nf else f"roster data current: {res['teams']} teams with an upcoming match "
                       f"(team pages verified within {res['sla_days']} days, squad data matches)"
            + (f"; ROSTER UNVERIFIED for {len(res.get('absent') or {})} with no Liquipedia team page: "
               f"{', '.join(sorted(res['absent']))}" if res.get("absent") else ""))
    bar = "=" * len(head)
    print(bar if nf else "", head, bar if nf else "", sep="\n" if nf else "", file=out)
    for t, rs in res["fail"].items():
        for r in rs:
            print(f"  FAIL {t}: {r}", file=out)
            if gh:
                print(f"::error title=Roster data stale::{t}: {r}", file=out)
    for t, rs in res["warn"].items():
        for r in rs:
            print(f"  warn {t}: {r}", file=out)
            if gh:   # handled (the site uses the squad history): a notice, not a warning
                print(f"::notice title=Roster data::{t}: {r}", file=out)
    path = os.environ.get("GITHUB_STEP_SUMMARY")
    if gh and path:
        with open(path, "a", encoding="utf-8") as f:
            f.write(f"### {head}\n\n" + "".join(f"- **{t}**: {r}\n" for t, rs in res["fail"].items() for r in rs)
                    + ("\n" if res["fail"] else ""))


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    today = date.fromisoformat(argv[argv.index("--today") + 1]) if "--today" in argv else None
    res = run(today)
    if "--json" in argv:
        print(json.dumps(res, indent=1, ensure_ascii=False))
    else:
        report(res)
    return 1 if res["fail"] else 0


if __name__ == "__main__":
    sys.exit(main())
