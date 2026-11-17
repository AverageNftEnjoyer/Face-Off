#!/usr/bin/env python3
"""
refresh_scope.py -- which Liquipedia pages a refresh reads: the shared
discovery and scope rules of the refresh jobs (library, no CLI).

Moved out of pipeline/daily_refresh.py (2026-11-16) so the jobs that need these
rules (pipeline/lower_refresh.py, pipeline/box_refresh.py, the since-retired backfill_lower.py,
checks/lower_coverage.py, checks/validate_freshness.py) stop importing a script.
daily_refresh.py re-exports every name below for one release.

  * S/A discovery: the tier categories (tier_members, tier_candidates,
    is_main_event, discover_tiers), stage sub-pages (stage_pages, wanted) and the
    tracked series listings (discover); new titles go to TITLES_FILE.
  * Scope of a run: stale_titles (the daily run: live, recent and upcoming events
    and their team pages), live_titles (the live run: tournaments with a match due,
    under way or overdue; match_window_active), overdue_matches.
  * page_texts: {title: wikitext} through lpfetch, batched.

All requests go through collectors/lpfetch.py. Stdlib only.
"""

import os
import re
import sys
from datetime import date, datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402  (puts every code folder on sys.path)

import lpfetch  # noqa: E402
import events as E  # noqa: E402

event_info, is_stage, SKIP_TIERTYPES = E.event_info, E.is_stage, E.SKIP_TIERTYPES

REFRESH_DAYS = 3
AHEAD_DAYS = 14        # upcoming events are re-read once they are this close
# only S- and A-tier tournaments are tracked
TIERS = ("S", "A")
TIER_CATEGORIES = {"S": "Category:S-Tier Tournaments", "A": "Category:A-Tier Tournaments"}
YEAR_RE = re.compile(r"(?<!\d)(19|20)\d\d(?!\d)")
SERIES = ["Intel Extreme Masters/{y}", "BLAST/Premier/{y}", "BLAST/Open/{y}", "BLAST/Rivals/{y}",
          "BLAST/Bounty/{y}", "PGL/{y}", "StarLadder/StarSeries/{y}", "Thunderpick/World Championship/{y}",
          "Esports World Cup/{y}", "Perfect World/{y}"]
ESL_PL = "ESL/Pro League/Season "
# regional qualifier sub-pages ("PGL/2026/Astana/Europe"); country-named
# events such as "IEM China" are NOT skipped
SKIP_SEGMENTS = {"Qualifier", "Qualifiers", "Open", "Asia", "Europe", "North America", "South America",
                 "Oceania", "East Asia", "West Asia", "Americas", "Global"}
TITLES_FILE = os.path.join(paths.RAW, "lp_titles_selected.txt")


def wanted(title, series_root, stage=False):
    """Main events and their stage pages; not qualifiers or regional sub-events.
    stage=True: `series_root` is the event itself, so only its stage pages
    ("<event>/Stage 1", "<event>/Online Stage/Stage 2") are wanted."""
    rest = title[len(series_root):].strip("/")
    segs = [s for s in rest.split("/") if s]
    if not segs:
        return False
    if stage:
        return (len(segs) <= 2 and not any("Qualifier" in s or "Showmatch" in s or s in SKIP_SEGMENTS
                                           or s.isdigit() for s in segs))
    if any("Qualifier" in s for s in segs):
        return False
    # regions can be the first segment when the year is the event itself
    # ("Thunderpick/World Championship/2026/North America")
    if any(s in SKIP_SEGMENTS for s in segs) or any(s.isdigit() for s in segs[1:]):
        return False
    return len(segs) <= 2          # "<event>" or "<event>/<stage>"


def tier_members(full=False, refresh=True):
    """[(tier letter, title, added timestamp)] from the S/A tier categories,
    newest additions first. full=False reads one page (500) per tier, enough
    for everything added since the previous run; full=True pages through the
    whole category (used once to backfill)."""
    out = []
    for tier, cat in TIER_CATEGORIES.items():
        cont = None
        while True:
            p = {"action": "query", "list": "categorymembers", "cmtitle": cat, "cmnamespace": "0",
                 "cmprop": "title|timestamp", "cmsort": "timestamp", "cmdir": "desc", "cmlimit": "500"}
            if cont:
                p["cmcontinue"] = cont
            resp = lpfetch.query(p, refresh=refresh) or {}
            out += [(tier, r["title"], r.get("timestamp", ""))
                    for r in resp.get("query", {}).get("categorymembers", [])]
            cont = resp.get("continue", {}).get("cmcontinue")
            if not full or not cont:
                break
    return out


def tier_candidates(members, years, since):
    """Titles worth reading: the title names one of `years`, or names no year at
    all ("ESL/Pro League/Season 25", "Stake Ranked/Episode 4") and was added to
    the category on or after `since`. Qualifier pages are dropped by title."""
    out = []
    for _, t, ts in members:
        segs = t.split("/")
        if any("Qualifier" in x for x in segs) or t in out or lpfetch.excluded(t):
            continue
        found = {m.group(0) for m in YEAR_RE.finditer(t)}
        if found & set(years) or (not found and ts >= since):
            out.append(t)
    return out


def is_main_event(info, years):
    """S/A-tier, not a qualifier / showmatch / weekly / monthly / misc /
    points page, starting in one of `years` and no longer than MAX_DAYS.
    Undated pages wait (they are read again on later runs)."""
    tier, ttype, sd, ed = info
    if tier not in TIERS or ttype.lower() in SKIP_TIERTYPES:
        return False
    if not sd or sd[:4] not in years:
        return False
    try:
        if sd and ed and (date.fromisoformat(ed) - date.fromisoformat(sd)).days > E.MAX_DAYS:
            return False      # a season-long league / circuit, not a tournament
    except ValueError:
        return False
    return True


def page_texts(titles, batch=20):
    """{title: wikitext} through lpfetch (already cached pages cost nothing);
    a page left out of a large batch response is asked for on its own."""
    out = {}
    for i in range(0, len(titles), batch):
        out.update(lpfetch.wikitext(titles[i:i + batch], strict=False))
    for t in [t for t in titles if out.get(t) is None]:
        out.update(lpfetch.wikitext([t], strict=False))
    return out


def stage_pages(events, have, refresh=True):
    """Stage sub-pages ("<event>/<stage>", "<event>/<stage>/<part>") of the
    given main events: one allpages listing per parent path, then the same
    filter as the series discovery. Sub-pages with their own qualifier /
    showmatch infobox are dropped once read."""
    found = []
    for parent in sorted({e.rsplit("/", 1)[0] + "/" if "/" in e else e + "/" for e in events}):
        listing = lpfetch.prefix(parent, refresh=refresh)
        for e in events:
            if not (e + "/").startswith(parent):
                continue
            # listing cut off at 500: ask for this event's own pages instead
            own = lpfetch.prefix(e + "/", refresh=refresh) if len(listing) >= 500 else listing
            for t in own:
                if t.startswith(e + "/") and t not in have and t not in found and wanted(t, e, stage=True):
                    found.append(t)
    if refresh:
        # a stage page cached before its bracket was filled in is read again
        idx = lpfetch.cached_pages()
        lpfetch.FRESH_TITLES |= {t for t in found if t in idx and "{{Match" not in idx[t][1]}
    texts = page_texts(found + [e for e in events])
    out = []
    for t in found:
        e = max((e for e in events if t.startswith(e + "/")), key=len)
        if texts.get(t) and is_stage(event_info(texts[t]), event_info(texts.get(e)), texts[t]):
            out.append(t)
    return out


def discover_tiers(have, today, full=False):
    """New S/A-tier main events (this year and next) and their stage pages."""
    years = (str(today.year), str(today.year + 1))
    # pages are often created a year or more ahead: the backfill reads every
    # undated-title page added since the start of the year before last
    since = f"{today.year - 2}-01-01" if full else (today - timedelta(days=120)).isoformat()
    members = tier_members(full=full, refresh=not full)
    listed = {t for _, t, _ in members}
    cands = [t for t in tier_candidates(members, years, since) if t not in have]
    # a candidate cached while still undated is read again
    idx = lpfetch.cached_pages()
    if not full:
        lpfetch.FRESH_TITLES |= {t for t in cands if t in idx and not event_info(idx[t][1])[2]}
    texts = page_texts(cands)
    mains = [t for t in cands if texts.get(t) and is_main_event(event_info(texts[t]), years)]
    # sub-pages of another tiered, tracked or kept page: a stage of it is
    # picked up with its stages below; a regional sub-page ("/North America",
    # "/Europe/2") is a regional qualifier; anything else is its own event
    parents = listed | have | set(mains)
    keep = []
    for t in mains:
        anc = [t[:i] for i in range(len(t) - 1, 0, -1) if t[i] == "/" and t[:i] in parents]
        if anc:
            tail = [x for x in t[len(anc[0]) + 1:].split("/")]
            if any(x in SKIP_SEGMENTS for x in tail) and all(x in SKIP_SEGMENTS or x.isdigit() for x in tail):
                continue
            pinfo = event_info(texts.get(anc[0]) or (idx[anc[0]][1] if anc[0] in idx else ""))
            # an undated parent is a series overview page ("Esports World Cup"), not an event
            if pinfo[2] and is_stage(event_info(texts[t]), pinfo):
                continue
        keep.append(t)
    mains = keep
    return mains, stage_pages(mains, have | set(mains), refresh=not full)


def discover(today, soon=()):
    """(tracked titles, new titles). `soon`: tracked main events that are live
    or start within AHEAD_DAYS; their stage pages are listed again, since
    organisers often create them only shortly before the event."""
    selected = [l.strip() for l in open(TITLES_FILE, encoding="utf-8") if l.strip()]
    have = set(selected)
    mains, stages = discover_tiers(have, today)
    stages += [t for t in stage_pages(list(soon), have | set(mains) | set(stages)) if t not in stages]
    new = []
    for t in mains + stages:
        new.append(t)
        have.add(t)
    for y in (today.year, today.year + 1):
        for pat in SERIES:
            root = pat.format(y=y)
            for t in lpfetch.prefix(root, refresh=True):
                if t not in have and wanted(t, root):
                    new.append(t)
                    have.add(t)
    # ESL Pro League seasons: only seasons after the newest one already tracked
    seasons = [int(m.group(1)) for t in selected for m in [re.match(re.escape(ESL_PL) + r"(\d+)$", t)] if m]
    newest = max(seasons) if seasons else 0
    for t in lpfetch.prefix(ESL_PL, refresh=True):
        m = re.match(re.escape(ESL_PL) + r"(\d+)(/.*)?$", t)
        if m and int(m.group(1)) > newest and t not in have:
            sub = (m.group(2) or "").strip("/")
            if not sub or (sub.count("/") == 0 and sub not in SKIP_SEGMENTS and "Qualifier" not in sub):
                new.append(t)
                have.add(t)
    # series listings are not tier-filtered: drop a page whose own infobox
    # names a tier below A (a page with no tier yet, or a stage page, stays)
    found = new[len(mains) + len(stages):]
    texts = page_texts(found) if found else {}
    low = {t for t in found if event_info(texts.get(t))[0] not in ("",) + TIERS}
    return selected, [t for t in new if t not in low]


def stale_titles(today):
    """Event pages and team pages that may have changed since they were cached,
    and the main events that are live or start within AHEAD_DAYS."""
    evs = E.discover()
    cutoff = (today - timedelta(days=REFRESH_DAYS)).isoformat()
    ahead = (today + timedelta(days=AHEAD_DAYS)).isoformat()
    titles, teams = set(), set()
    for e in evs:
        if e["end"] >= cutoff and e["start"] <= ahead:
            titles.add(e["title"])
            teams |= set(e["participants"])
            teams |= {m["t1"] for m in e["matches"] if m["t1"]} | {m["t2"] for m in e["matches"] if m["t2"]}
    selected = [l.strip() for l in open(TITLES_FILE, encoding="utf-8") if l.strip()]
    soon = sorted(titles)
    titles |= {s for s in selected for t in list(titles) if s.startswith(t + "/")}
    return titles, teams, soon


LIVE_WINDOW_DAYS = 1       # a tournament counts as live this many days before it starts / after it ends


# The match-time rule (MATCH_LEAD, MATCH_TAIL, MATCH_TAIL_STARTED) lives in collectors/events.py
# (watch_windows), shared with status.json "watch", which the site publishes for a live process.
OVERDUE_ALERT = timedelta(hours=12)  # unfinished this long after its start: the data is behind, not the match slow
OVERDUE_GIVE_UP = timedelta(days=2)  # ...and older than this it is a cancelled / unreported match, not a refresh problem


def match_window_active(ev, now):
    """True while one of the event's unfinished matches is about to start, is under
    way, or is overdue (events.watch_windows). Outside these windows nothing on the
    page can change, so there is nothing to ask Liquipedia."""
    return any(lo <= now <= hi for lo, hi, _ in E.watch_windows(ev))


def overdue_matches(now=None, events=None):
    """Unfinished matches of tracked events that started more than OVERDUE_ALERT ago
    (and less than OVERDUE_GIVE_UP): "event: A vs B (scheduled ...)". A series
    does not take 12 hours, so each one is a result the site is missing."""
    now = now or _now()
    out = []
    for e in (events if events is not None else E.discover()):
        for m in e.get("matches", []):
            start = E.match_start(m)
            if m.get("finished") or not start or not (m.get("t1") and m.get("t2")):
                continue
            if OVERDUE_ALERT < now - start < OVERDUE_GIVE_UP:
                out.append(f"{e['name']}: {m['t1']} vs {m['t2']} (scheduled {m['when']})")
    return sorted(out)


def live_titles(today, now=None, force=False):
    """Pages of tracked tournaments with a match due, under way or overdue right now
    (see match_window_active), with their stage pages. `force` skips the match-time
    test and takes every tournament within LIVE_WINDOW_DAYS of today."""
    now = now or _now()
    lo = (today - timedelta(days=LIVE_WINDOW_DAYS)).isoformat()
    hi = (today + timedelta(days=LIVE_WINDOW_DAYS)).isoformat()
    titles = {e["title"] for e in E.discover()
              if e["start"] <= hi and e["end"] >= lo and (force or match_window_active(e, now))}
    selected = [l.strip() for l in open(TITLES_FILE, encoding="utf-8") if l.strip()]
    return titles | {s for s in selected for t in list(titles) if s.startswith(t + "/")}


def _now():
    return datetime.now(timezone.utc)
