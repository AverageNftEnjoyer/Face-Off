"""Build data/matches.json from cached Liquipedia wikitext (real results only).

Usage (from D:/Face-Off):  python collectors/collect_liquipedia.py [--offline]

Pipeline
  1. read page titles from data/raw/lp_titles_selected.txt
  2. fetch raw wikitext (action=query&prop=revisions, cached in
     data/raw/pages/, polite rate limit -- see lpfetch.py)
  3. parse every {{Match ...}} template: opponents, date, per-map results
  4. resolve Liquipedia team-template codes (e.g. "tl") to team names via
     the Template:TeamShort/<code> redirects (also cached)
  5. de-duplicate (redirected pages appear under several titles), keep
     finished matches only, write data/matches.json and data/team_aliases.json

Nothing is imputed: a map winner is recorded only when the page gives a
winner or round scores; a series without parsable maps keeps maps=[] and
its winner comes from the series score / winner field, else it is dropped.
"""
import json
import os
import re
import sys
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402  (puts every code folder on sys.path)
DATA = paths.DATA
import lpfetch  # noqa: E402

OFFLINE = "--offline" in sys.argv
# --lower: build data/matches_lower.json (B-tier and below, rating data only)
# from data/raw/lp_titles_lower.txt instead of data/matches.json
LOWER = "--lower" in sys.argv
LOWER_TITLES = os.path.join(DATA, "raw", "lp_titles_lower.txt")
LOWER_OUT = os.path.join(DATA, "matches_lower.json")
TOP_TIERS = ("S", "A")
# Tiers the lower file (context data) may hold: B-tier events, and the qualifiers
# and gap series of S/A events. Any other tier is never taken in.
LOWER_ALLOWED_TIERS = ("S", "A", "B")
# Series dated after today are excluded; only decided series are parsed, so
# today's finished matches count. Override
# with FACEOFF_TODAY=YYYY-MM-DD to reproduce an earlier snapshot exactly.
TODAY = os.environ.get("FACEOFF_TODAY") or datetime.now(timezone.utc).strftime("%Y-%m-%d")
CS2_START = "2023-09-27"   # CS2 official release; earlier matches are CS:GO

MAP_NORMALIZE = {"dust ii": "Dust2", "dust2": "Dust2", "de_dust2": "Dust2",
                 "mirage": "Mirage", "inferno": "Inferno", "nuke": "Nuke",
                 "ancient": "Ancient", "anubis": "Anubis", "vertigo": "Vertigo",
                 "overpass": "Overpass", "train": "Train", "cache": "Cache",
                 "cobblestone": "Cobblestone"}

# Exhibition / showmatch line-ups (national all-star teams, streamer teams,
# legends teams) appear as {{Match}} entries on event pages but are not
# competitive results; they are dropped.
SHOWMATCH_TEAMS = {
    "Team Australia", "Team United Kingdom", "Team Denmark", "Team India",
    "Team Pakistan", "Team Germany", "Team Poland", "Team United States",
    "BLAST Dream Team", "Danish Squad", "Team DD", "Team captainMo", "Team HAI",
    "Team PGL", "Team Winline", "Stream Team", "Team GOAT", "Team VACO",
    "Team StRoGo", "Team buster",
}


_SHOW_LC = {t.lower() for t in SHOWMATCH_TEAMS}


def is_showmatch(name):
    """Applied to the RESOLVED name (case-insensitive) in both online and offline runs."""
    n = name.lower()
    return n in _SHOW_LC or "showmatch" in n


# ---------------------------------------------------------------- parsing
def find_templates(text, name):
    """Yield (start, body) of {{name ...}} templates (exact name), brace-balanced."""
    pat = re.compile(r"\{\{\s*" + re.escape(name) + r"\s*(?=[|\n}])")
    for m in pat.finditer(text):
        i, depth = m.start(), 0
        j = i
        n = len(text)
        while j < n:
            if text.startswith("{{", j):
                depth += 1
                j += 2
            elif text.startswith("}}", j):
                depth -= 1
                j += 2
                if depth == 0:
                    break
            else:
                j += 1
        yield i, text[m.end():j - 2]


def split_params(body):
    """Split a template body at top-level '|' -> (positional list, named dict)."""
    parts, depth_c, depth_s, cur = [], 0, 0, []
    i = 0
    while i < len(body):
        if body.startswith("{{", i):
            depth_c += 1; cur.append("{{"); i += 2; continue
        if body.startswith("}}", i):
            depth_c -= 1; cur.append("}}"); i += 2; continue
        if body.startswith("[[", i):
            depth_s += 1; cur.append("[["); i += 2; continue
        if body.startswith("]]", i):
            depth_s -= 1; cur.append("]]"); i += 2; continue
        ch = body[i]
        if ch == "|" and depth_c == 0 and depth_s == 0:
            parts.append("".join(cur)); cur = []
        else:
            cur.append(ch)
        i += 1
    parts.append("".join(cur))
    pos, named = [], {}
    for p in parts[1:] if parts and parts[0].strip() == "" else parts:
        p2 = re.sub(r"<!--.*?-->", "", p, flags=re.S)
        if "=" in p2 and re.match(r"^\s*[\w ]+\s*=", p2):
            k, v = p2.split("=", 1)
            named[k.strip()] = v.strip()
        else:
            pos.append(p2.strip())
    return pos, named


def parse_opponent(s):
    """Return (kind, code, score) from '{{TeamOpponent|tl|score=2}}' etc."""
    if not s:
        return None, None, None
    for kind in ("TeamOpponent", "LiteralOpponent", "TBDOpponent"):
        for _, body in find_templates(s, kind):
            pos, named = split_params(body)
            code = named.get("template") or (pos[0] if pos else None)
            sc = named.get("score")
            return kind, (code.strip().lower() if code else None), sc
    return None, None, None


def _int(x):
    try:
        return int(str(x).strip())
    except (TypeError, ValueError):
        return None


def _finished(fin):
    """Liquipedia's `finished` flag, tolerant of editor typos ("t", "trur", "trie",
    "y", "reyw" occur in the raw cache). Anything not explicitly unplayed counts;
    callers still require a decided winner (winner field or round scores)."""
    return fin.strip().lower() not in ("", "skip", "false", "f", "no", "n", "0")


def parse_map(s):
    """Return dict(map, winner in {1,2}) or None if not a played/decided map."""
    for _, body in find_templates(s, "Map"):
        pos, nm = split_params(body)
        fin = nm.get("finished", "").lower()
        mname = nm.get("map", "").strip()
        if fin in ("skip", "") and not nm.get("winner"):
            return None
        if not mname:
            return None
        mapn = MAP_NORMALIZE.get(mname.lower(), mname)
        w = _int(nm.get("winner"))
        # a forfeited map is written score1=W|score2=FF (or the reverse); its
        # round scores, when present, are from before the forfeit and are ignored
        ff = (nm.get("score1", "").strip().upper(), nm.get("score2", "").strip().upper())
        if w not in (1, 2) and ff in (("W", "FF"), ("FF", "W")):
            w = 1 if ff[0] == "W" else 2
        if w not in (1, 2):
            s1 = _int(nm.get("score1"))
            s2 = _int(nm.get("score2"))
            if s1 is None or s2 is None:
                keys1 = [k for k in nm if re.fullmatch(r"(o\d+)?t1(t|ct)", k)]
                keys2 = [k for k in nm if re.fullmatch(r"(o\d+)?t2(t|ct)", k)]
                if not keys1 or not keys2:
                    return None
                v1 = [_int(nm[k]) for k in keys1]
                v2 = [_int(nm[k]) for k in keys2]
                if None in v1 or None in v2:
                    return None
                s1 = sum(v for v in v1 if v is not None)
                s2 = sum(v for v in v2 if v is not None)
            if s1 == s2:
                return None
            w = 1 if s1 > s2 else 2
        if not _finished(fin) and not nm.get("winner"):
            return None
        return {"map": mapn, "w": w}
    return None


def parse_date(s):
    if not s:
        return None
    s = re.sub(r"\{\{.*?\}\}", "", s)
    s = s.split(" - ")[0].strip()
    for fmt in ("%B %d, %Y", "%Y-%m-%d", "%b %d, %Y", "%d %B %Y"):
        try:
            return datetime.strptime(s, fmt).strftime("%Y-%m-%d")
        except ValueError:
            pass
    return None


def showmatch_spans(text):
    """(start, end) spans of showmatch sections: from a '{{show match' infobox or a
    '{{Stage|Showmatch}}' heading to the next level-2 heading (or end of page)."""
    spans = []
    for m in re.finditer(r"\{\{\s*show ?match\b|\{\{\s*Stage\s*\|\s*Showmatch\s*\}\}", text, flags=re.I):
        nxt = re.compile(r"\n==[^=]").search(text, m.end())
        spans.append((m.start(), nxt.start() if nxt else len(text)))
    return spans


def parse_page(title, text):
    out = []
    spans = showmatch_spans(text)
    for start, body in find_templates(text, "Match"):
        if any(a <= start < b for a, b in spans):
            continue   # exhibition match, not a competitive result
        pos, nm = split_params(body)
        k1, c1, s1 = parse_opponent(nm.get("opponent1"))
        k2, c2, s2 = parse_opponent(nm.get("opponent2"))
        if k1 != "TeamOpponent" or k2 != "TeamOpponent" or not c1 or not c2:
            continue
        date = parse_date(nm.get("date"))
        maps_raw = sorted([k for k in nm if re.fullmatch(r"map\d+", k)], key=lambda k: int(k[3:]))
        maps = []
        for k in maps_raw:
            pm = parse_map(nm[k])
            if pm:
                maps.append(pm)
        n_slots = len(maps_raw)
        bo = _int(nm.get("bestof"))
        if bo is None:
            bo = n_slots if n_slots in (1, 3, 5) else (3 if n_slots == 2 else None)
        if nm.get("walkover") or "walkover" in body.lower() and not maps:
            continue
        w1 = sum(1 for m in maps if m["w"] == 1)
        w2 = sum(1 for m in maps if m["w"] == 2)
        need = (bo // 2 + 1) if bo else None
        winner = None
        if need and (w1 >= need or w2 >= need):
            winner = 1 if w1 > w2 else 2
        else:
            # fall back to series score / winner field given on the page
            mw = _int(nm.get("winner"))
            a, b = _int(s1), _int(s2)
            if mw in (1, 2) and _finished(nm.get("finished", "")):
                winner = mw
            elif a is not None and b is not None and need and max(a, b) >= need:
                winner = 1 if a > b else 2
            if winner and maps and need is not None and (w1 + w2) < need:
                maps_complete = False
        if not winner or not date:
            continue
        out.append({"date": date, "page": title, "c1": c1, "c2": c2, "winner": winner,
                    "best_of": bo, "maps": maps, "hltv": nm.get("hltv")})
    return out


def stable_match_id(date, team_a, team_b, event, hltv):
    """Deterministic 12-hex ID for a series, stable across rebuilds: the same
    real-world series always gets the same ID, so re-runs, backfills and the
    data gates can key on it. Teams are order-canonical (sorted)."""
    import hashlib
    a, b = sorted([team_a, team_b])
    raw = "|".join([date, a, b, event or "", hltv or ""])
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:12]


def _parse_expansion(wikitext, alias):
    for line in wikitext.split(chr(10)):
        m = re.match(r"@@(.*?)@@(.*)", line)
        if not m:
            continue
        link = re.search(r'team-template-text">\[\[([^|\]]+)', m.group(2))
        if link:
            alias.setdefault(m.group(1), link.group(1).strip())


def cached_aliases():
    """Code -> team page name from EVERY cached expandtemplates response.
    Independent of how codes were batched, so offline rebuilds do not depend on
    reproducing the exact request text. data/team_aliases.json is an OUTPUT
    only (never read back), so a bad run cannot poison later runs. A site build
    takes it from the page cache's index (lpfetch.index_table) instead."""
    got = lpfetch.index_table("aliases")
    return got if got is not None else _scan_aliases()


def _scan_aliases():
    alias = {}
    lpfetch.scan_ready()
    if os.path.isdir(lpfetch.CACHE):
        for fn in sorted(os.listdir(lpfetch.CACHE)):
            with open(os.path.join(lpfetch.CACHE, fn), encoding="utf-8") as f:
                resp = json.load(f).get("response", {})
            if "expandtemplates" in resp:
                _parse_expansion(resp["expandtemplates"].get("wikitext", ""), alias)
    return alias


# one icon per theme ("team-template-lightmode" / "-darkmode"), or one for both (no suffix)
_ICON = re.compile(r'team-template-image-icon(?: team-template-(lightmode|darkmode))?">\[\[File:([^|\]]+)')


def cached_team_icons():
    """Team page name -> {"lightmode": file, "darkmode": file}: the icon each
    team's {{Team|code}} template shows beside match rows, from every cached
    expandtemplates response. Covers teams with no Liquipedia team page
    (their template carries an icon, or Liquipedia's default one). A site build
    takes it from the page cache's index (lpfetch.index_table) instead."""
    got = lpfetch.index_table("icons")
    return got if got is not None else _scan_team_icons()


def _scan_team_icons():
    out = {}
    lpfetch.scan_ready()
    if os.path.isdir(lpfetch.CACHE):
        for fn in sorted(os.listdir(lpfetch.CACHE)):
            with open(os.path.join(lpfetch.CACHE, fn), encoding="utf-8") as f:
                resp = json.load(f).get("response", {})
            for line in resp.get("expandtemplates", {}).get("wikitext", "").split(chr(10)):
                link = re.search(r'team-template-text">\[\[([^|\]]+)', line)
                icons = {}
                for mode, f in _ICON.findall(line):
                    for k in ([mode] if mode else ["lightmode", "darkmode"]):
                        icons.setdefault(k, f)
                if link and icons:
                    out.setdefault(link.group(1).strip(), icons)
    return out


def cached_page_redirects():
    """Plain page redirects seen in the cache, e.g. a renamed team's old or new
    page name -> the page Liquipedia serves ("Inner Circle Esports" ->
    "IC Esports"). Both the exact and the lower-case source are keys, matching
    how codes and page names are looked up. Namespaced (Template:, File:) and
    sub-page redirects (maps, tournaments) are left out. A site build takes it
    from the page cache's index (lpfetch.index_table) instead."""
    got = lpfetch.index_table("redirects")
    return got if got is not None else _scan_page_redirects()


def _scan_page_redirects():
    out = {}
    lpfetch.scan_ready()
    if os.path.isdir(lpfetch.CACHE):
        for fn in sorted(os.listdir(lpfetch.CACHE)):
            with open(os.path.join(lpfetch.CACHE, fn), encoding="utf-8") as f:
                q = json.load(f).get("response", {}).get("query", {})
            for r in q.get("redirects", []):
                src, dst = r.get("from", ""), r.get("to", "")
                if src and dst and not any(ch in src + dst for ch in ":/"):
                    out.setdefault(src, dst)
                    out.setdefault(src.lower(), dst)
    return out


def scan_tables():
    """The whole-cache scans' results, for the page cache's index (lpfetch.write_index): a
    site build then reads these instead of every cached page. Always a scan of this copy."""
    return {"aliases": _scan_aliases(), "icons": _scan_team_icons(), "redirects": _scan_page_redirects()}


def resolve_codes(codes):
    """Map team-template codes -> Liquipedia team page name.

    Known codes come from the cache (cached_aliases). Online, unknown codes are
    resolved with action=expandtemplates on '{{Team|code}}' (100 codes per
    request, spaced >= 30 s like a parse request, cached). Offline, unknown codes
    are an error: we refuse to write a half-resolved dataset.
    """
    import time
    alias = cached_aliases()
    unknown = [c for c in codes if c not in alias]
    if unknown and OFFLINE:
        raise SystemExit("offline: %d team codes not in cache: %s" % (len(unknown), unknown[:20]))
    for i in range(0, len(unknown), 100):
        if i > 0:
            time.sleep(30)
        batch = unknown[i:i + 100]
        text = chr(10).join("@@%s@@{{Team|%s}}" % (c, c) for c in batch)
        resp = lpfetch.query({"action": "expandtemplates", "text": text, "prop": "wikitext"}) or {}
        _parse_expansion(resp.get("expandtemplates", {}).get("wikitext", ""), alias)
    return {c: alias.get(c, c) for c in codes}


def event_name(title, texts):
    t = title
    while True:
        txt = texts.get(t)
        if txt:
            m = re.search(r"\{\{Infobox league.*?\|\s*name\s*=\s*([^\n|]+)", txt, flags=re.S)
            if m:
                return m.group(1).replace('&nbsp;', ' ').strip()
        if "/" not in t:
            return title
        t = t.rsplit("/", 1)[0]


def read_titles(path):
    with open(path, encoding="utf-8") as f:
        return [l.strip() for l in f if l.strip() and not lpfetch.excluded(l.strip())]


def build(titles):
    """(matches, codes, disp) from the given tournament pages: de-duplicated,
    finished series sorted by (date, event, team_a), each with its page tier."""
    texts = {}
    for i in range(0, len(titles), 8):
        batch = titles[i:i + 8]
        res = lpfetch.wikitext(batch, offline=OFFLINE)
        texts.update({k: v for k, v in res.items() if v})
    # parent pages that are not in the selected list (for event names) are optional
    raw = []
    for t, txt in texts.items():
        for m in parse_page(t, txt):
            m["event"] = event_name(t, texts)
            raw.append(m)
    # resolve team codes
    codes = sorted({m["c1"] for m in raw} | {m["c2"] for m in raw})
    alias = resolve_codes(codes)

    def disp(code):
        return alias.get(code) or code

    # tournament tier (S or A) from the page's own infobox; a stage page with no
    # tier of its own takes its parent event's ("IEM/2026/Cologne/Stage 1" -> Cologne)
    tier_cache = {}

    def tier_of(page):
        if page not in tier_cache:
            m_ = re.search(r"\|\s*liquipediatier\s*=\s*([^\n|}]*)", texts.get(page, ""))
            v = (m_.group(1).strip().lower() if m_ else "").replace("-tier", "").replace(" tier", "")
            t = {"1": "S", "2": "A", "3": "B", "4": "C", "5": "D"}.get(v, v.upper() if v in "sabcd" and v else "")
            if not t and "/" in page:
                t = tier_of(page.rsplit("/", 1)[0])
            tier_cache[page] = t
        return tier_cache[page]

    # the event's own dates (infobox sdate / edate; a stage page with none takes its parent's)
    window_cache = {}

    def window_of(page):
        if page not in window_cache:
            txt = texts.get(page, "")
            sd = re.search(r"\|\s*sdate\s*=\s*(\d{4}-\d{2}-\d{2})", txt)
            ed = re.search(r"\|\s*edate\s*=\s*(\d{4}-\d{2}-\d{2})", txt)
            if sd and ed:
                window_cache[page] = (sd.group(1), ed.group(1))
            else:
                window_cache[page] = window_of(page.rsplit("/", 1)[0]) if "/" in page else None
        return window_cache[page]

    # dedupe and normalize
    seen = {}
    fixed = dropped = 0
    for m in raw:
        # a series dated outside its own event (a wrong year typed into the wiki: "October 27, 2025" on the
        # 2026 page) would land in the data as a second series a year away. One year off and inside the
        # window: the year is corrected (it then de-duplicates with the real one); otherwise it is left out.
        d = date_in_window(m["date"], window_of(m["page"]))
        if d != m["date"]:
            print(f"WARNING {m['page']}: series dated {m['date']} is outside the event's dates "
                  f"{window_of(m['page'])}; " + (f"read as {d}" if d else "left out"), file=sys.stderr)
            if not d:
                dropped += 1
                continue
            fixed += 1
            m = dict(m, date=d)
        a, b = disp(m["c1"]), disp(m["c2"])
        if a == b or is_showmatch(a) or is_showmatch(b):
            continue
        key = (m["date"], tuple(sorted([a, b])), m["hltv"] or "")
        if m["date"] < CS2_START or m["date"] > TODAY:   # only decided series reach here, so today's finished matches are kept
            continue
        rec = {"match_id": stable_match_id(m["date"], a, b, m["event"], m["hltv"] or ""),
               "date": m["date"], "event": m["event"], "team_a": a, "team_b": b,
               "winner": a if m["winner"] == 1 else b, "best_of": m["best_of"],
               "maps": [{"map": x["map"], "winner": a if x["w"] == 1 else b} for x in m["maps"]],
               "event_page": m["page"], "ext_match_id": m["hltv"] or None,
               "tier": tier_of(m["page"])}
        k2 = (m["date"], tuple(sorted([a, b])))
        # same pair + same date + same hltv id (or no id) -> duplicate via redirect
        dup = None
        for kk in list(seen):
            if kk[:2] == k2 and (kk[2] == key[2] or not kk[2] or not key[2]):
                if len(seen[kk]["maps"]) == len(rec["maps"]):
                    dup = kk
                    break
        if dup:
            continue
        seen[key] = rec
    matches = sorted(seen.values(), key=lambda r: (r["date"], r["event"], r["team_a"]))
    print(f"pages parsed: {len(texts)}  raw match records: {len(raw)}  unique finished: {len(matches)}"
          f"  dated outside their event: {fixed} year-corrected, {dropped} left out")
    return matches, codes, disp


WINDOW_SLACK_DAYS = 7   # a series may sit a few days outside the infobox dates (a late reschedule, a loose infobox)


def date_in_window(date, window):
    """The series date to keep: `date` when it lies within the event's (sdate, edate) window give or
    take WINDOW_SLACK_DAYS (or the event has no dates); the same day a year earlier or later when that
    lies inside it (a wrong year typed into the wiki); else None (left out)."""
    if not window or not date:
        return date
    try:
        lo = datetime.strptime(window[0], "%Y-%m-%d").toordinal() - WINDOW_SLACK_DAYS
        hi = datetime.strptime(window[1], "%Y-%m-%d").toordinal() + WINDOW_SLACK_DAYS
        d = datetime.strptime(date, "%Y-%m-%d")
    except ValueError:
        return date
    if lo > hi:   # an infobox with its dates the wrong way round says nothing
        return date
    if lo <= d.toordinal() <= hi:
        return date
    for y in (d.year + 1, d.year - 1):
        try:
            alt = d.replace(year=y)
        except ValueError:   # 29 February
            continue
        if lo <= alt.toordinal() <= hi:
            return alt.strftime("%Y-%m-%d")
    return None


def main():
    if LOWER:
        return main_lower()
    matches, codes, disp = build(read_titles(os.path.join(DATA, "raw", "lp_titles_selected.txt")))
    with open(os.path.join(DATA, "matches.json"), "w", encoding="utf-8") as f:
        json.dump(matches, f, indent=1, ensure_ascii=False)
    used = {}
    for c in codes:
        used.setdefault(disp(c), set()).add(c)
    with open(os.path.join(DATA, "team_aliases.json"), "w", encoding="utf-8") as f:
        json.dump({"_note": "canonical name -> Liquipedia team-template codes seen; "
                            "resolved via Template:TeamShort/<code> redirects",
                   "aliases": {k: sorted(v) for k, v in sorted(used.items())}},
                  f, indent=1, ensure_ascii=False)
    bo = {}
    for m in matches:
        bo[m["best_of"]] = bo.get(m["best_of"], 0) + 1
    print("best_of counts:", bo)
    print("date range:", matches[0]["date"], "->", matches[-1]["date"])
    print("teams:", len({m['team_a'] for m in matches} | {m['team_b'] for m in matches}))


def main_lower():
    """data/matches_lower.json: finished series from the pages in
    lp_titles_lower.txt (B-tier main events and their stages, closed regional
    qualifiers of S/A events, and S/A main events the hand-picked list does
    not track). Rating data only: the site never reads this file (no events,
    predictions or Stats come from it). A series that is also in matches.json
    (same day, same two teams) is left out. Each series carries "kind":
      "main"       a B-tier main event or a stage of one;
      "qualifier"  a qualifier page (its own or an ancestor's infobox says
                   liquipediatiertype=Qualifier, or it is listed as one in
                   raw/lp_titles_lower_kinds.json); "tier" is the page's own;
      "sa_gap"     an S/A main event listed in lp_titles_lower_kinds.json
                   ("sa_gap") that matches.json does not track.
    Any other page whose infobox says S or A tier is left out (it belongs in
    the main list)."""
    out = build_lower()
    if out is None:
        print("no lower-tier title list; nothing to build")
        return
    write_lower(out)


def write_lower(out, path=LOWER_OUT):
    """Write the lower-tier list (temp file + replace, so a reader never sees
    half a file) and print its counts."""
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(out, f, indent=1, ensure_ascii=False)
    os.replace(tmp, path)
    tiers = {}
    for m in out:
        k = (m["tier"] or "?") + ":" + m["kind"]
        tiers[k] = tiers.get(k, 0) + 1
    print(f"lower-tier series: {len(out)} {dict(sorted(tiers.items()))}"
          + (f" ({out[0]['date']} -> {out[-1]['date']})" if out else ""))


def build_lower():
    """The matches_lower.json records (see main_lower), or None when there is
    no lower-tier title list. Nothing is written."""
    if not os.path.exists(LOWER_TITLES):
        return None
    kinds_path = os.path.join(DATA, "raw", "lp_titles_lower_kinds.json")
    kinds = json.load(open(kinds_path, encoding="utf-8")) if os.path.exists(kinds_path) else {}
    listed = {t: k for k in ("qualifier", "sa_gap") for t in kinds.get(k, [])}
    idx = lpfetch.cached_pages()

    def kind_of(page):
        t = page
        while True:
            if t in listed:
                return listed[t]
            m_ = re.search(r"\|\s*liquipediatiertype\s*=\s*([^\n|}]*)", (idx.get(t) or ("", ""))[1])
            if m_ and m_.group(1).strip().lower() == "qualifier":
                return "qualifier"
            if "/" not in t:
                return "main"
            t = t.rsplit("/", 1)[0]

    matches, _, _ = build(read_titles(LOWER_TITLES))
    with open(os.path.join(DATA, "matches.json"), encoding="utf-8") as f:
        top = {(m["date"], tuple(sorted((m["team_a"], m["team_b"])))) for m in json.load(f)}
    out = []
    for m in matches:
        m["kind"] = kind_of(m["event_page"])
        if m["tier"] not in LOWER_ALLOWED_TIERS:
            continue
        if m["tier"] in TOP_TIERS and m["kind"] == "main":
            continue
        if (m["date"], tuple(sorted((m["team_a"], m["team_b"])))) in top:
            continue
        out.append(m)
    return out


if __name__ == "__main__":
    main()
