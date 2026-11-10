#!/usr/bin/env python3
"""
lower_coverage.py -- the B-tier completeness audit: no lower-tier series our
teams played may be missing from data/matches_lower.json (and so from the
context store). Runs once a day in the daily sweep (pipeline/daily_refresh.py,
after pipeline/lower_refresh.py), a soft step that never blocks the data.

Two independent checks, then a fix for what they find:

  1. OUR PAGES (no network). Every match on a tracked lower-tier page
     (data/raw/lp_titles_lower.txt) dated in the run's window (the last
     lower_refresh.WINDOW_HOURS: that day's events plus a buffer) that is
     finished and was played (at least one map result: a forfeit or walkover
     is not a series) must be in data/matches_lower.json (same pair, date
     within a day). A miss here is a build defect, never fixed silently: it
     goes to the issue.
  2. VALVE (data/valve_results.json, the second source; it lists every series
     that counts toward the VRS, about a month late, with no event or tier).
     Every Valve series in the last VALVE_DAYS of its data between two teams
     either plane knows, that neither data/matches.json nor the lower file has
     (pair within GAP_DAYS of the date), is a gap. A gap that is a forfeit on a
     cached page is closed as such. Every other gap is searched on Liquipedia
     (list=search, both team names; at most SEARCHES_PER_RUN a run and
     SEARCH_SECONDS, never retried, stopping at the first refusal; newest
     first, each gap once):
       B-tier page covering the date   -> the page is added to the tracked
                                          list and the lower file rebuilt now
       S/A qualifier page               -> sa_qualifier: excluded from the rated
                                          plane by design, not a gap (the issue
                                          only when the page is on our lower-tier
                                          list, whose series the lower file should hold)
       other S/A-tier page              -> rated: the issue (matches.json misses it)
       another tier / no event page     -> out_of_scope (C-tier, open qualifier...)
       nothing found                    -> unresolved
     A search result is used only when its page actually lists the pair; a
     matching no-map result is a forfeit (so is a match scored FF / W on any
     cached page we track). The search uses the name a page writes ("Mindfreak",
     not "Mindfreak (Australian team)") and the most recently edited pages first.
     Outcomes are kept in data/lower_coverage.json, so a gap is searched once and an
     unresolved one again every RESEARCH_DAYS; a stored "added", "rated" or
     "sa_qualifier" is re-checked against its page on every run. An
     unresolved gap is in the issue once, on the run that searched it (its outcome
     then records `reported`); after that it is a known gap, counted and listed in
     the report's `known` but never in the issue again: Valve-only series (Asian and
     South American ladders) that Liquipedia has no page for cannot be fixed in code.

data/lower_coverage.json: the latest run's counts, the pages it added, the
lines for the issue (our-page misses, rated gaps, S/A qualifier gaps on our
lower-tier list, unresolved gaps of the last ISSUE_DAYS searched this run), the
known gaps (`known`: reported unresolved gaps and S/A qualifier series, both
within the VALVE_DAYS window, so it is bounded like the gaps), and every searched
gap's outcome. The daily workflow opens (or
comments on) one "B-tier coverage gaps" issue while `issue` is not empty.

USAGE (repo root):  python checks/lower_coverage.py [--offline] [--searches N]
"""
import argparse
import json
import os
import re
import sys
import time
from collections import defaultdict
from datetime import date, timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402

REPORT = os.path.join(paths.DATA, "lower_coverage.json")
VALVE_DAYS = 120
GAP_DAYS = 2
SEARCHES_PER_RUN = 15
# searches stop after this many seconds, or at the first refusal (429 / 5xx):
# a search is never retried (the next run asks again), so the audit never waits on Liquipedia
SEARCH_SECONDS = 90
ISSUE_DAYS = 60
# an unresolved gap is searched again this many days after its last search (Liquipedia
# pages of small events often appear or get their results weeks late)
RESEARCH_DAYS = 14
LOWER_SCOPE = ("B",)
RATED = ("S", "A")


def _norm(t):
    import lineups
    return lineups.norm(t or "")


def _pair(a, b):
    return frozenset((_norm(a), _norm(b)))


def _near(dates, d, days):
    x = date.fromisoformat(d)
    return any(abs((date.fromisoformat(y) - x).days) <= days for y in dates)


def series_index(records):
    """{normalised pair: [dates]} over series records (matches.json / matches_lower.json)."""
    idx = defaultdict(list)
    for m in records:
        idx[_pair(m["team_a"], m["team_b"])].append(m["date"])
    return idx


FORFEIT_SCORES = {"FF", "W", "L", "DQ"}


def forfeits_on(title, txt, alias):
    """(day, t1, t2) of every match on the page decided by forfeit: an opponent scored
    FF / W / L / DQ, or a walkover, with no map played. events.parse_matches leaves
    these unfinished (no winner field, no maps), yet Valve lists them as series."""
    import collect_liquipedia as C
    import events as E
    out = []
    for _, body in C.find_templates(txt, "Match"):
        _, nm = C.split_params(body)
        k1, c1, s1 = C.parse_opponent(nm.get("opponent1"))
        k2, c2, s2 = C.parse_opponent(nm.get("opponent2"))
        if k1 != "TeamOpponent" or k2 != "TeamOpponent" or not (c1 and c2):
            continue
        scores = {(s1 or "").strip().upper(), (s2 or "").strip().upper()}
        if not (scores & FORFEIT_SCORES or nm.get("walkover")):
            continue
        if any(E.parse_map(nm[k]) and E.parse_map(nm[k]).get("w") in (1, 2) for k in nm if k[:3] == "map"):
            continue
        day, _ = E.parse_when(nm.get("date"))
        if day:
            out.append((day, alias.get(c1, c1), alias.get(c2, c2)))
    return out


def page_matches(titles, texts, alias):
    """Every named match on the pages: (title, day, t1, t2, played, forfeit)."""
    import events as E
    out = []
    for t in titles:
        txt = texts.get(t)
        if not txt:
            continue
        for m in E.parse_matches(t, txt, alias):
            if not (m["t1"] and m["t2"] and m["day"] and m["finished"]):
                continue
            played = any(x.get("w") in (1, 2) for x in m["maps"])
            out.append((t, m["day"], m["t1"], m["t2"], played, not played))
        out += [(t, d, a, b, False, True) for d, a, b in forfeits_on(t, txt, alias)]
    return out


def in_scope(title, texts, listed):
    """Does the lower file take this page's matches? The builder's rule
    (collect_liquipedia.build_lower): the event's tier (the page's infobox or its
    nearest ancestor's) is B, or S / A on a qualifier or gap page; never C or below."""
    import events as E
    chain = [title] + [title[:i] for i in range(len(title) - 1, 0, -1) if title[i] == "/"]
    tier = next((E.event_info(texts[c])[0] for c in chain if texts.get(c) and E.event_info(texts[c])[0]), "")
    if tier in LOWER_SCOPE:
        return True
    if tier not in RATED:
        return False
    if any(c in listed for c in chain):
        return True
    return any(E.event_info(texts[c])[1].lower() == "qualifier" for c in chain if texts.get(c))


def internal_misses(today, lower, titles, texts, alias, listed=None):
    """Played matches on our in-scope lower-tier pages in the run's window that the lower file lacks."""
    import lower_refresh as LR
    lo = LR.window_start(today).isoformat()
    idx = series_index(lower)
    scoped = [t for t in titles if in_scope(t, texts, listed or {})]
    return [f"{d} {t}: {a} vs {b}" for t, d, a, b, played, _ in page_matches(scoped, texts, alias)
            if played and lo <= d <= today.isoformat() and not _near(idx.get(_pair(a, b), []), d, 1)]


def valve_gaps(valve, rated, lower, days=VALVE_DAYS):
    """Valve series between known teams that neither file has -> [(date, a, b)], newest first."""
    known = {_norm(t) for m in rated + lower for t in (m["team_a"], m["team_b"])}
    names = {}
    for m in rated + lower:
        for t in (m["team_a"], m["team_b"]):
            names.setdefault(_norm(t), t)
    if not valve:
        return [], None
    through = max(r["date"] for r in valve)
    lo = (date.fromisoformat(through) - timedelta(days=days)).isoformat()
    idx = series_index(rated + lower)
    out = []
    for r in valve:
        a, b = _norm(r["team_a"]), _norm(r["team_b"])
        if r["date"] < lo or a not in known or b not in known or a == b:
            continue
        if not _near(idx.get(frozenset((a, b)), []), r["date"], GAP_DAYS):
            out.append((r["date"], names[a], names[b]))
    return sorted(set(out), reverse=True), through


def gap_key(g):
    d, a, b = g
    return "|".join([d] + sorted([a, b]))


def is_qualifier(title, texts=None):
    """Is the page a qualifier: a "Qualifier" segment in its path below the series
    name, or the qualifier tier type on its own infobox or its nearest ancestor's
    (`texts`: page texts by title)."""
    import events as E
    if any("Qualifier" in seg for seg in title.split("/")[1:]):
        return True
    chain = [title] + [title[:i] for i in range(len(title) - 1, 0, -1) if title[i] == "/"]
    return any(E.event_info(texts[c])[1].lower() == "qualifier" for c in chain if (texts or {}).get(c))


def page_gap_status(gap, title, text, alias):
    """Whether `title` actually lists this Valve gap.

    Search results are not evidence by themselves: a team called PRIVATE, for
    example, matches every "Private Club" event title.  A matching old Valve
    result with no played map is a forfeit / walkover, not a missing series.
    """
    import events as E
    d, a, b = gap
    matches = E.parse_matches(title, text, alias)
    near = [m for m in matches if m.get("day") and _pair(m.get("t1"), m.get("t2")) == _pair(a, b)
            and abs((date.fromisoformat(m["day"]) - date.fromisoformat(d)).days) <= GAP_DAYS]
    if near:
        return "played" if any(x.get("w") in (1, 2) for m in near for x in m.get("maps", [])) else "forfeit"
    return "absent" if matches else "unknown"


def _within(d, lo, hi):
    """Is day `d` inside lo..hi, give or take GAP_DAYS (Valve dates a series in UTC, the page in local time)?"""
    try:
        x = date.fromisoformat(d)
        return date.fromisoformat(lo) - timedelta(days=GAP_DAYS) <= x <= date.fromisoformat(hi) + timedelta(days=GAP_DAYS)
    except ValueError:
        return False


def cached_pairs(idx, alias):
    """{normalised pair: [cached page titles that list it]} over every cached page with
    matches: the first place a gap is looked for (no request)."""
    import events as E
    out = defaultdict(set)
    for t, (_, txt) in idx.items():
        if not txt or "{{Match" not in txt:
            continue
        try:
            ms = E.parse_matches(t, txt, alias)
        except Exception:   # noqa: BLE001  one odd page never stops the audit
            continue
        for m in ms:
            if m.get("t1") and m.get("t2"):
                out[_pair(m["t1"], m["t2"])].add(t)
    return out


def classify(gap, search, texts_of, alias=None):
    """One gap -> {outcome, page, tier}: search Liquipedia for a page with both
    teams, verify that the page really lists that pair, keep the one whose event
    (its own infobox or its nearest ancestor's) covers the date, and sort it by
    tier.  A matching result with no played maps is a forfeit."""
    import events as E
    if alias is None:
        import collect_liquipedia as C
        alias = C.cached_aliases()
    d, a, b = gap
    titles = search(a, b)
    if not titles:
        return {"outcome": "unresolved", "page": None, "tier": None}
    texts = texts_of(sorted({x for t in titles for x in [t] + [t[:i] for i in range(len(t)) if t[i] == "/"]}))
    cands = []
    for t in titles:
        chain = [t] + [t[:i] for i in range(len(t) - 1, 0, -1) if t[i] == "/"]
        info = next((E.event_info(texts[c]) for c in chain if texts.get(c) and E.event_info(texts[c])[2]), None)
        status = page_gap_status(gap, t, texts.get(t, ""), alias)
        if info and _within(d, info[2], info[3] or info[2]) and status != "absent":
            cands.append((t, info[0], status))
    if not cands:
        return {"outcome": "unresolved", "page": None, "tier": None}
    best = next((c for c in cands if c[1] in LOWER_SCOPE + RATED), cands[0])
    t, tier, status = best
    if status == "forfeit":
        return {"outcome": "forfeit", "page": t, "tier": tier or None}
    if any("Open" in seg.split() for seg in t.split("/")[1:]):
        return {"outcome": "out_of_scope", "page": t, "tier": tier or None}
    if tier in LOWER_SCOPE:
        return {"outcome": "added", "page": t, "tier": tier}
    if tier in RATED:
        return {"outcome": "sa_qualifier" if is_qualifier(t, texts) else "rated", "page": t, "tier": tier}
    return {"outcome": "out_of_scope", "page": t, "tier": tier or None}


def search_name(team):
    """The name a page's text carries: "Mindfreak (Australian team)" is written "Mindfreak"."""
    return re.sub(r"\s*\([^)]*\)\s*$", "", team).strip() or team


# search hits that are never an event page: standings tables, team / player sub-pages
NOT_EVENT = re.compile(r"^Valve Regional Standings/|/(Matches|Results|Coaching)$")


def live_search(a, b, limit=30):
    """Pages naming both teams, most recently edited first: by relevance, a pair's
    old seasons fill the list and the event Valve dated last month is not in it."""
    import lpfetch
    resp = lpfetch.query({"action": "query", "list": "search", "srnamespace": "0", "srprop": "",
                          "srsearch": f'"{search_name(a)}" "{search_name(b)}"', "srsort": "last_edit_desc",
                          "srlimit": str(limit)}) or {}
    return [r["title"] for r in resp.get("query", {}).get("search", []) if not NOT_EVENT.search(r["title"])]


def live_texts(titles):
    import daily_refresh as DR
    return DR.page_texts(titles)


def run(today=None, offline=False, searches=SEARCHES_PER_RUN, report_path=REPORT, search=None, texts_of=None,
        rebuild=True):
    """The audit -> report (also written to `report_path`)."""
    import backtest as bt
    import collect_liquipedia as C
    import lower_refresh as LR
    import lpfetch
    import valve_results as VR
    today = today or date.today()
    old = {}
    if os.path.exists(report_path):
        with open(report_path, encoding="utf-8") as f:
            old = json.load(f)
    searched = dict(old.get("searched") or {})
    rated, lower = bt.load_matches(), bt.read_lower()
    titles = LR.read_lines(LR.TITLES)
    idx = lpfetch.cached_pages()
    texts = {t: idx[t][1] for t in titles if t in idx}
    alias = C.cached_aliases()
    kinds = {}
    if os.path.exists(LR.KINDS):
        with open(LR.KINDS, encoding="utf-8") as f:
            kinds = json.load(f)
    listed = {t: k for k in ("qualifier", "sa_gap") for t in kinds.get(k, [])}
    ancestors = {t[:i] for t in titles for i in range(len(t)) if t[i] == "/"}
    texts.update({t: idx[t][1] for t in ancestors if t in idx and t not in texts})
    internal = internal_misses(today, lower, titles, texts, alias, listed)
    vr = VR.load()
    gaps, through = valve_gaps(vr["series"] if vr else [], rated, lower)
    # Repair stored classifications made before search results were verified
    # against the pair.  This also recognizes a no-map Valve result as a
    # walkover even when Liquipedia does not mark the match as finished.
    for g in gaps:
        key = gap_key(g)
        res = searched.get(key) or {}
        p = res.get("page")
        if res.get("outcome") not in ("rated", "sa_qualifier", "added") or not p or p not in idx:
            continue
        status = page_gap_status(g, p, idx[p][1], alias)
        if status == "forfeit":
            searched[key] = dict(res, outcome="forfeit")
        elif status == "absent":
            searched[key] = dict(res, outcome="unresolved", page=None, tier=None,
                                 reported=res.get("reported") or res.get("at") or today.isoformat())
    # forfeits on any cached page we track (rated or lower): a walkover is not a missing series
    import daily_refresh as DR
    all_titles = titles + LR.read_lines(DR.TITLES_FILE)
    ff = series_index([{"team_a": a, "team_b": b, "date": d}
                       for _, d, a, b, _, forfeit in page_matches(all_titles, {t: idx[t][1] for t in all_titles
                                                                              if t in idx}, alias) if forfeit])
    forfeits = [g for g in gaps if _near(ff.get(_pair(g[1], g[2]), []), g[0], 1)]
    added, stopped = [], None

    def record(g, res):
        prev = searched.get(gap_key(g)) or {}
        # a gap searched again and still unresolved was reported already: not in the issue again
        keep = {"reported": prev["reported"]} if prev.get("reported") and res["outcome"] == "unresolved" else {}
        searched[gap_key(g)] = dict(res, at=today.isoformat(), **keep)
        if res["outcome"] == "added" and res["page"] not in titles and res["page"] not in added:
            added.append(res["page"])

    # every open gap is looked for on the cached pages first (no request): a page some
    # other step fetched often holds it, and a search by team name misses pages that
    # write the team's template code
    unknown = [g for g in gaps if g not in forfeits
               and (searched.get(gap_key(g)) or {}).get("outcome", "unresolved") == "unresolved"]
    if unknown:
        pairs = cached_pairs(idx, alias)
        local = lambda a, b: sorted(pairs.get(_pair(a, b), ()))  # noqa: E731
        for g in unknown:
            res = classify(g, local, lambda ts: {t: idx[t][1] for t in ts if t in idx}, alias)
            if res["outcome"] != "unresolved":
                record(g, res)
    again = (today - timedelta(days=RESEARCH_DAYS)).isoformat()
    todo = [g for g in gaps if g not in forfeits and gap_key(g) not in searched]
    todo += [g for g in gaps if g not in forfeits and (searched.get(gap_key(g)) or {}).get("outcome") == "unresolved"
             and (searched[gap_key(g)].get("at") or "") <= again]
    if not offline:
        search = search or live_search
        texts_of = texts_of or live_texts
        deadline = time.monotonic() + SEARCH_SECONDS
        saved = list(lpfetch.RETRY_BACKOFF)
        lpfetch.RETRY_BACKOFF[:] = []
        try:
            for g in todo[:searches]:
                if time.monotonic() >= deadline or lpfetch._THROTTLED[0]:
                    stopped = "time limit" if time.monotonic() >= deadline else "Liquipedia throttled"
                    break
                try:
                    res = classify(g, search, texts_of, alias)
                except Exception as e:   # noqa: BLE001  one failed search never stops the audit
                    if getattr(e, "code", None) in (429, 500, 502, 503, 504):
                        stopped = f"Liquipedia answered {e.code}"
                        break
                    continue
                record(g, res)
        finally:
            lpfetch.RETRY_BACKOFF[:] = saved
    rebuilt = None
    if added:
        LR.write_titles(added, [])
        if rebuild:
            rep = {"warnings": []}
            LR.rebuild(rep)
            rebuilt = {k: rep.get(k) for k in ("series", "added_series", "written", "warnings", "duplicates_dropped")}
    forfeits += [g for g in gaps if g not in forfeits
                 and (searched.get(gap_key(g)) or {}).get("outcome") == "forfeit"]
    open_gaps = [g for g in gaps if g not in forfeits]
    day = today.isoformat()
    for g in open_gaps:
        res = searched.get(gap_key(g)) or {}
        # outcomes stored before the S/A qualifier class (2026-11-02): the page title tells
        if res.get("outcome") == "rated" and res.get("page") and is_qualifier(res["page"]):
            searched[gap_key(g)] = res = dict(res, outcome="sa_qualifier")
        # an unresolved gap is reported on the run that searched it; one stored before
        # `reported` existed (2026-11-02) has been in every issue comment since its search
        if res.get("outcome") == "unresolved" and not res.get("reported"):
            searched[gap_key(g)] = dict(res, reported=res.get("at") or day)
    outcome = lambda g: (searched.get(gap_key(g)) or {}).get("outcome", "pending")  # noqa: E731
    page = lambda g: (searched.get(gap_key(g)) or {}).get("page")  # noqa: E731
    recent = (today - timedelta(days=ISSUE_DAYS)).isoformat()
    tracked = set(titles)
    new_unresolved = lambda g: (outcome(g) == "unresolved"  # noqa: E731
                                and searched[gap_key(g)]["reported"] == day and g[0] >= recent)
    issue = [f"our page, not in matches_lower.json: {x}" for x in internal]
    issue += [f"rated event, not in matches.json: {g[0]} {g[1]} vs {g[2]} ({page(g)})"
              for g in open_gaps if outcome(g) == "rated"]
    issue += [f"B-tier page we track, not in matches_lower.json: {g[0]} {g[1]} vs {g[2]} ({page(g)})"
              for g in open_gaps if outcome(g) == "added" and page(g) in tracked and page(g) not in added]
    # an S/A qualifier is out of the rated plane by design: a gap only when the page is on
    # our lower-tier list, whose series matches_lower.json should then hold
    issue += [f"S/A qualifier on our lower-tier list, not in matches_lower.json: {g[0]} {g[1]} vs {g[2]} ({page(g)})"
              for g in open_gaps if outcome(g) == "sa_qualifier" and page(g) in tracked]
    issue += [f"not found on Liquipedia: {g[0]} {g[1]} vs {g[2]}" for g in open_gaps if new_unresolved(g)]
    # known and not fixable in code: in the report, never in the issue (bounded by the Valve window)
    known = [f"{outcome(g)}: {g[0]} {g[1]} vs {g[2]}" + (f" ({page(g)})" if page(g) else "")
             for g in open_gaps
             if (outcome(g) == "unresolved" and not new_unresolved(g))
             or (outcome(g) == "sa_qualifier" and page(g) not in tracked)]
    counts = defaultdict(int)
    for g in open_gaps:
        counts[outcome(g)] += 1
    report = {"schema": 1, "checked": today.isoformat(), "valve_through": through,
              "internal": {"pages": len(texts), "since": LR.window_start(today).isoformat(), "missing": internal},
              "valve": {"days": VALVE_DAYS, "gaps": len(gaps), "forfeits": len(forfeits), **dict(sorted(counts.items()))},
              "added_pages": added, "searches_stopped": stopped, "rebuilt": rebuilt, "issue": issue, "known": known,
              "searched": dict(sorted(searched.items()))}
    with open(report_path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(report, f, indent=1, ensure_ascii=False, sort_keys=True)
        f.write("\n")
    return report


def summary(rep):
    v = rep["valve"]
    return (f"B-tier coverage: our pages {rep['internal']['pages']}, {len(rep['internal']['missing'])} missing; "
            f"Valve gaps {v['gaps']} (forfeits {v['forfeits']}, added {v.get('added', 0)}, rated {v.get('rated', 0)}, "
            f"S/A qualifier {v.get('sa_qualifier', 0)}, out of scope {v.get('out_of_scope', 0)}, unresolved {v.get('unresolved', 0)}, "
            f"pending {v.get('pending', 0)}); {len(rep['added_pages'])} page(s) added; {len(rep['issue'])} for the issue, "
            f"{len(rep.get('known', []))} known (not repeated)"
            + (f"; searches stopped: {rep['searches_stopped']}" if rep.get("searches_stopped") else ""))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.strip().splitlines()[0])
    ap.add_argument("--offline", action="store_true", help="no Liquipedia search (classify nothing new)")
    ap.add_argument("--searches", type=int, default=SEARCHES_PER_RUN)
    a = ap.parse_args(argv)
    rep = run(offline=a.offline, searches=a.searches)
    print(summary(rep))
    for x in rep["issue"][:20]:
        print(f"  {x}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
