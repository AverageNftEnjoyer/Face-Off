"""
Tournament discovery and parsing for the Faceoff hub, from the Liquipedia
pages already cached by collectors/collect_liquipedia.py (no network).

An event is a top-level tournament page (plus its stage subpages, e.g.
".../Cologne/Stage 1"). For each one we read the infobox, format, prize pool,
map pool, participants with their event lineups ({{TeamParticipants}} or the
older {{TeamCard}}), and every {{Match}} with per-map round scores.
"""

import json
import os
import re
import sys
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402,F401  (puts every code folder on sys.path)

import collect_liquipedia as C  # noqa: E402
import lpfetch  # noqa: E402

MAX_DAYS = 45          # longer "events" are season circuits, not tournaments
ID_PREFIX_LEN = 24     # event-slug characters at the front of a match id (short page links);
                       # dedupe_match_ids lengthens it only for events that would clash
AHEAD_DAYS = 120       # show next year's tournaments once they are this close


_TIER_LETTER = {"1": "S", "2": "A", "3": "B", "4": "C", "5": "D"}


def tier_letter(value):
    """Liquipedia's `liquipediatier` as one letter: "S-Tier" / "1" -> "S",
    "A-Tier" / "2" -> "A", "B-Tier" / "3" -> "B" (C and D likewise); "" when
    the infobox gives no recognisable tier."""
    v = strip_markup(value or "").strip().lower()
    if v in _TIER_LETTER:
        return _TIER_LETTER[v]
    m = re.fullmatch(r"([sabcd])(?:[- ]?tier)?", v)
    return m.group(1).upper() if m else ""


def in_window(sd, today):
    """This calendar year's tournaments, plus any starting within AHEAD_DAYS."""
    from datetime import date, timedelta
    t = date.fromisoformat(today)
    return sd[:4] == today[:4] or (today <= sd <= (t + timedelta(days=AHEAD_DAYS)).isoformat())
# Match times on Liquipedia carry a zone as {{Abbr/XXX}}. Every abbreviation the cached pages use,
# with the offset Liquipedia's own template gives it (expanded through the API, 2026-10-26: "CST"
# is China Standard Time, "CT" US Central Standard, "IST" Indian Standard Time, "THA" Indochina).
# A zone missing here was read as UTC: EET (Europe's winter time) put every PGL Masters Bucharest
# match from 2026-10-25 two hours late. An abbreviation not in this table is still read as UTC but
# is reported (unknown_zones, printed by discover), so a new one is noticed.
TZ_OFFSETS = {"UTC": "+00:00", "WET": "+00:00",
              "CET": "+01:00", "WEST": "+01:00", "BST": "+01:00", "WAT": "+01:00",
              "CEST": "+02:00", "EET": "+02:00", "SAST": "+02:00",
              "EEST": "+03:00", "MSK": "+03:00", "AST": "+03:00", "TRT": "+03:00",
              "GST": "+04:00", "GET": "+04:00",
              "ALMT": "+05:00", "UZT": "+05:00", "PKT": "+05:00", "IST": "+05:30",
              "KGT": "+06:00",
              "THA": "+07:00", "ICT": "+07:00", "WIB": "+07:00",
              "SGT": "+08:00", "CST": "+08:00", "ULAT": "+08:00", "HKT": "+08:00", "PHT": "+08:00",
              "TST": "+08:00", "MYT": "+08:00",
              "KST": "+09:00", "JST": "+09:00",
              "AEST": "+10:00", "AEDT": "+11:00",
              "BRT": "-03:00", "ART": "-03:00",
              "EDT": "-04:00", "EST": "-05:00", "CDT": "-05:00", "CT": "-06:00",
              "PDT": "-07:00", "MST": "-07:00", "PST": "-08:00"}
unknown_zones = set()   # abbreviations parse_when met that TZ_OFFSETS lacks (read as UTC)


def batched(xs, n):
    for i in range(0, len(xs), n):
        yield xs[i:i + n]


def strip_markup(s):
    s = re.sub(r"<ref[^>]*/>|<ref[^>]*>.*?</ref>", "", s or "", flags=re.S)
    s = re.sub(r"<!--.*?-->", "", s, flags=re.S)
    s = re.sub(r"\{\{abbr\|([^|}]*)\|[^}]*\}\}", r"\1", s, flags=re.I)
    s = re.sub(r"\[\[(?:[^|\]]*\|)?([^\]]*)\]\]", r"\1", s)
    s = re.sub(r"\[\S+\s+([^\]]+)\]", r"\1", s)
    s = re.sub(r"\{\{[^{}]*\}\}", "", s)
    return s.replace("&nbsp;", " ").replace("'''", "").replace("''", "").strip()


def infobox(txt, name):
    for variant in (name, name[:8] + name[8:].capitalize(), name[:8] + name[8:].lower(), "HiddenDataBox"):
        for _, body in C.find_templates(txt or "", variant):
            return C.split_params(body)[1]
    return {}


# liquipediatiertype values that are not a tournament main event of their own
SKIP_TIERTYPES = {"qualifier", "showmatch", "weekly", "monthly", "misc", "points"}


def event_info(text):
    """(tier letter, tiertype, sdate, edate) from a page's own infobox."""
    ib = infobox(text or "", "Infobox league")
    return (tier_letter(ib.get("liquipediatier", "")), strip_markup(ib.get("liquipediatiertype", "")),
            ib.get("sdate", "").strip()[:10], ib.get("edate", "").strip()[:10])


def is_stage(sub, parent, text=None):
    """Is a sub-page (its event_info) a stage of the parent page (its
    event_info), or a tournament of its own?

    Not a stage: a qualifier / showmatch page, or a page with a tier other
    than the parent's (an online stage of a lower tier, a lower-tier regional event).
    A stage: a page naming a stage type ("Online Stage"), a page with no tier
    or dates of its own (HiddenDataBox stage pages), or one whose dates
    overlap the parent's. Otherwise -- tiered, dated apart from the parent, no
    tier type (an ESL Challenger League cup before the league finals,
    "BetBoom RUSH B! Summit 2026: Part Deux") -- it is a tournament of its own.
    With `text` (discovery), a page without any {{Match}} is not a stage yet."""
    tier, ttype, sd, ed = sub
    if ttype.lower() in SKIP_TIERTYPES or (text is not None and "{{Match" not in text):
        return False
    if tier and parent[0] and tier != parent[0]:
        return False
    if ttype or not tier or not sd or not ed or not parent[2] or not parent[3]:
        return True
    return sd <= parent[3] and ed >= parent[2]


def owners(titles, texts):
    """{title: the top-level event page it belongs to}. A page belongs to its
    nearest listed ancestor's event when it is a stage of that ancestor
    (is_stage), else it is a top-level event itself."""
    have = set(titles)
    out = {}
    for t in sorted(titles, key=lambda t: t.count("/")):
        anc = [t[:i] for i in range(len(t) - 1, 0, -1) if t[i] == "/" and t[:i] in have]
        if anc and is_stage(event_info(texts.get(t)), event_info(texts.get(anc[0]))):
            out[t] = out[anc[0]]
        else:
            out[t] = t
    return out


def load_texts():
    titles = [l.strip() for l in open(os.path.join(ROOT, "data", "raw", "lp_titles_selected.txt"),
                                      encoding="utf-8") if l.strip() and not lpfetch.excluded(l.strip())]
    texts = {}
    for b in batched(titles, 8):
        # strict=False: titles added by the daily refresh may not be fetched yet
        texts.update({k: v for k, v in lpfetch.wikitext(b, offline=True, strict=False).items() if v})
    return titles, texts


def slug(s):
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")


# ------------------------------------------------------------------ matches
def parse_when(s):
    d = C.parse_date(s)
    tm = re.search(r"-\s*(\d{1,2}):(\d{2})", s or "")
    tz = re.search(r"Abbr/([A-Z]+)", s or "")
    if not d or not tm:
        return d, None
    zone = tz.group(1) if tz else "UTC"
    if zone not in TZ_OFFSETS:
        unknown_zones.add(zone)
    off = TZ_OFFSETS.get(zone, "+00:00")
    return d, f"{d}T{int(tm.group(1)):02d}:{tm.group(2)}:00{off}"


def _rounds(nm, team):
    sides, ot = {"ct": 0, "t": 0}, 0
    for k, v in nm.items():
        mm = re.fullmatch(r"(o\d+)?t%d(t|ct)" % team, k)
        n = C._int(v)
        if not mm or n is None:
            continue
        if mm.group(1):
            ot += n
        else:
            sides[mm.group(2)] += n
    return sides["ct"] + sides["t"] + ot, sides


# A map's VOD link comes from Liquipedia wikitext, which anyone can edit, so it is kept only when it is
# an https URL on a known video site (security item 19: no javascript: link, no phishing site labelled
# "VOD"). The hosts are the ones the cached {{Map}} templates use (2026-10-28: youtu.be, youtube.com,
# blast.tv, bilibili.com, kick.com) plus their www./m. forms and Twitch. viewer/web/js/core.js `EXT_HOSTS.vod`
# and checks/page_smoke.py hold the same list; anything else is stored as None (no link).
VOD_HOSTS = frozenset({
    "youtu.be", "www.youtu.be", "youtube.com", "www.youtube.com", "m.youtube.com",
    "twitch.tv", "www.twitch.tv", "m.twitch.tv", "kick.com", "www.kick.com",
    "blast.tv", "www.blast.tv", "bilibili.com", "www.bilibili.com", "m.bilibili.com"})


def safe_vod(url):
    """A VOD URL kept only if it is https on VOD_HOSTS (no userinfo, no port); else None."""
    from urllib.parse import urlsplit
    u = (url or "").strip()
    if not u or len(u) > 500 or any(c.isspace() or ord(c) < 32 for c in u):
        return None
    try:
        p = urlsplit(u)
        port = p.port
    except ValueError:
        return None
    if p.scheme != "https" or p.username is not None or p.password is not None or port is not None:
        return None
    return u if (p.hostname or "") in VOD_HOSTS and p.netloc.lower() == p.hostname else None


def parse_map(body):
    for _, mb in C.find_templates(body, "Map"):
        _, nm = C.split_params(mb)
        name = nm.get("map", "").strip()
        if not name:
            return None
        name = C.MAP_NORMALIZE.get(name.lower(), name)
        s1, side1 = _rounds(nm, 1)
        s2, side2 = _rounds(nm, 2)
        ff = (nm.get("score1", "").strip().upper(), nm.get("score2", "").strip().upper())
        if ff in (("W", "FF"), ("FF", "W")):
            # forfeited map: the round scores are from before the forfeit
            return {"map": name, "s1": None, "s2": None, "w": 1 if ff[0] == "W" else 2, "side1": side1,
                    "side2": side2, "ot": 0, "first1": None, "vod": None}
        if not (C._finished(nm.get("finished", "")) and s1 + s2 > 0 and s1 != s2):
            w = C._int(nm.get("winner"))
            if w not in (1, 2) or s1 + s2 > 0:
                return None
            # map decided but no round data on the page
            return {"map": name, "s1": None, "s2": None, "w": w, "side1": side1, "side2": side2,
                    "ot": 0, "first1": None, "vod": None}
        return {"map": name, "s1": s1, "s2": s2, "w": 1 if s1 > s2 else 2,
                "side1": side1, "side2": side2,
                "ot": (s1 + s2) - sum(side1.values()) - sum(side2.values()),
                "first1": nm.get("t1firstside", "").strip().lower() or None,
                "vod": safe_vod(nm.get("vod", ""))}
    return None


ELIM_NAMES = ["Grand final", "Semifinal", "Quarterfinal", "Round of 16", "Round of 32"]


def headings(txt):
    return [(m.start(), len(m.group(1)), strip_markup(re.sub(r"\{\{Stage\|([^}]*)\}\}", r"\1", m.group(2))).strip())
            for m in re.finditer(r"^(=+)([^=\n]+)\1\s*$", txt, re.M)]


def section_label(heads, pos):
    path = {}
    for hpos, level, title in heads:
        if hpos > pos:
            break
        if level <= 2:
            path = {}
            continue
        path = {k: v for k, v in path.items() if k < level}
        path[level] = title
    parts = [v for k, v in sorted(path.items()) if v not in ("Results", "Detailed Results", "Overview")]
    return " ".join(parts)


def parse_matches(title, txt, alias, stage_prefix="", streams=None):
    """`streams` (a list), when given, receives (match dict, [stream URL]) for every match that names
    its own Twitch / Kick channel (match_streams); the match dicts themselves carry no extra key."""
    heads = headings(txt)
    brackets = [(m.start(), m.group(1)) for m in re.finditer(r"\{\{\s*Bracket\s*\|\s*Bracket/([^|\s}]+)", txt)]
    raw = []
    show = C.showmatch_spans(txt)
    for start, body in C.find_templates(txt, "Match"):
        if any(a <= start < b for a, b in show):
            continue      # exhibition matches are not part of the tournament
        _, nm = C.split_params(body)
        k1, c1, _ = C.parse_opponent(nm.get("opponent1"))
        k2, c2, _ = C.parse_opponent(nm.get("opponent2"))
        t1 = alias.get(c1, c1) if (k1 == "TeamOpponent" and c1) else None
        t2 = alias.get(c2, c2) if (k2 == "TeamOpponent" and c2) else None
        if C.is_showmatch(t1 or "") or C.is_showmatch(t2 or ""):
            continue
        day, when = parse_when(nm.get("date"))
        sec = section_label(heads, start)
        key = re.search(r"\|(R\w+?)M(\w+)=\s*$", txt[max(0, start - 40):start])
        bkt = [b for p, b in brackets if p < start]
        slots = sorted([k for k in nm if re.fullmatch(r"map\d+", k)], key=lambda k: int(k[3:]))
        maps = [pm for pm in (parse_map(nm[k]) for k in slots) if pm]
        w1 = sum(1 for m in maps if m["w"] == 1)
        w2 = sum(1 for m in maps if m["w"] == 2)
        bo = C._int(nm.get("bestof")) or (len(slots) if len(slots) in (1, 3, 5) else 3)
        need = bo // 2 + 1
        finished = max(w1, w2) >= need
        if not finished and C._finished(nm.get("finished", "")):
            mw = C._int(nm.get("winner"))
            if mw in (1, 2):           # decided without full map data (e.g. forfeit)
                finished = True
                w1, w2 = (need, w2) if mw == 1 else (w1, need)
        raw.append({"t1": t1, "t2": t2, "day": day, "when": when, "sec": sec,
                    "rkey": key.group(1) if key else None, "mkey": key.group(2) if key else None,
                    "bracket": bkt[-1] if bkt else None,
                    "bo": bo, "finished": finished, "w1": w1, "w2": w2, "maps": maps})
        if streams is not None:
            st = match_streams(nm)
            if st:
                streams.append((raw[-1], st))
    # name bracket rounds: single-elimination brackets ("Bracket/8") count back from the final
    by_bracket = {}
    for m in raw:
        if m["rkey"] and m["rkey"].startswith("R") and m["rkey"][1:].isdigit():
            by_bracket.setdefault((m["sec"], m["bracket"]), []).append(int(m["rkey"][1:]))
    for m in raw:
        base = (stage_prefix + " " + m["sec"]).strip() or "Matches"
        if m["mkey"] == "TP":
            m["stage"], m["kind"] = "Third-place match", "playoffs"
        elif m["rkey"] and m["rkey"][1:].isdigit():
            r = int(m["rkey"][1:])
            top = max(by_bracket[(m["sec"], m["bracket"])])
            single = bool(m["bracket"]) and m["bracket"].isdigit()
            if single and top - r < len(ELIM_NAMES):
                m["stage"] = ELIM_NAMES[top - r]
            else:
                m["stage"] = f"{base}, round {r}"
            m["kind"] = "playoffs"
        else:
            m["stage"], m["kind"] = base, "groups"
        # position in its bracket round (R1M3 -> 3): matches 2k-1 and 2k feed match k next round
        if m["kind"] == "playoffs" and m["mkey"] and m["mkey"].isdigit():
            m["slot"] = int(m["mkey"])
        for k in ("rkey", "mkey", "bracket", "sec"):
            m.pop(k)
    return raw


# ------------------------------------------------------------------ streams
# Stream channels come from Liquipedia wikitext, so a link is built only from a plain channel name on a
# fixed host (docs/security/19): https://www.twitch.tv/<name>, https://kick.com/<name>. A value with a
# space ("StarLadder CS") is a Liquipedia stream-page name, not a channel, and is dropped; so is YouTube,
# whose names do not map to one URL. Both hosts are in VOD_HOSTS (checks/page_smoke.py checks "stream").
_STREAM_URL = {"twitch": ("https://www.twitch.tv/", re.compile(r"[A-Za-z0-9_]{2,25}")),
               "kick": ("https://kick.com/", re.compile(r"[A-Za-z0-9_-]{2,25}"))}


def stream_url(kind, name):
    """A Twitch / Kick channel name as its https URL, or None when it is not a plain channel name."""
    base, rx = _STREAM_URL.get(kind, (None, None))
    name = strip_markup(name or "").strip()
    if not base or not rx.fullmatch(name):
        return None
    return safe_vod(base + name)


def match_streams(nm):
    """[stream URL] a {{Match}} names (twitch=, kick=, twitch2= ...), in a fixed order, deduplicated."""
    out = []
    for kind in _STREAM_URL:
        for k in sorted(k for k in nm if re.fullmatch(kind + r"\d*", k)):
            u = stream_url(kind, nm[k])
            if u and u not in out:
                out.append(u)
    return out


def event_streams(txt):
    """[{"title", "lang", "twitch", "kick"}] from the {{Streams}} tables of an event page (one row per
    language line with at least one channel)."""
    out = []
    for _, body in C.find_templates(txt or "", "Streams"):
        _, nm = C.split_params(body)
        title = strip_markup(nm.get("title", ""))[:40]
        for i in sorted({int(k[4:]) for k in nm if re.fullmatch(r"lang\d+", k)}):
            row = {k: u for k in _STREAM_URL if (u := stream_url(k, nm.get(f"{k}{i}", "")))}
            if row:
                lang = nm.get(f"lang{i}", "").strip().lower()
                out.append({"title": title, "lang": lang if re.fullmatch(r"[a-z]{2,6}", lang) else ""} | row)
    return out


# ------------------------------------------------------------------ Swiss stages
def parse_swiss(txt, alias):
    """A Swiss stage's table from its page: {{SwissStandings}} (2026 pages: TeamOpponent rows with
    tiebreaker=N, round1= .. roundN=, format=swiss3) or {{SwissTableLeague}} (2024-2025 pages: team<i>=,
    temp_tie<i>=, rounds=). -> {"seeds": [team or None (not decided yet)] in seed order (1 first: the
    highest tiebreaker), "tb": [tiebreaker names], "rounds": n, "wins": wins to advance (= losses to go
    out)} or None when the page has no Swiss table."""
    def team(code):
        code = strip_markup(code or "").strip().lower()
        return alias.get(code, code) if code and code not in ("tbd", "tba") else None

    for _, body in C.find_templates(txt or "", "SwissStandings"):
        pos, nm = C.split_params(body)
        rows = []
        for i, p in enumerate(pos):
            if not re.search(r"\{\{\s*(TeamOpponent|TBDOpponent)", p):
                continue
            _, code, _ = C.parse_opponent(p)
            tb = re.search(r"tiebreaker\s*=\s*(\d+)", p)
            rows.append((-int(tb.group(1)) if tb else 0, i, team(code)))
        rounds = len([k for k in nm if re.fullmatch(r"round\d+", k)])
        fm = re.fullmatch(r"swiss(\d)", nm.get("format", "").strip().lower())
        tbs = re.findall(r"\|\s*([a-z]+)", re.sub(r"^\s*\{\{\s*Json", "", nm.get("tiebreakers", "")))
        return {"seeds": [t for _, _, t in sorted(rows)], "tb": tbs,
                "rounds": rounds or 5, "wins": int(fm.group(1)) if fm else 3}
    for _, body in C.find_templates(txt or "", "SwissTableLeague"):
        _, nm = C.split_params(body)
        rows = []
        for k in nm:
            m = re.fullmatch(r"team(\d+)", k)
            if m:
                i = int(m.group(1))
                rows.append((-(C._int(nm.get(f"temp_tie{i}")) or 0), i, team(nm[k])))
        rounds = C._int(nm.get("rounds")) or 5
        tbs = [{"series": "matchscore"}.get(v, v) for v in
               (nm.get(f"tiebreaker{i}", "").strip().lower() for i in range(1, 6)) if v]
        return {"seeds": [t for _, _, t in sorted(rows)], "tb": tbs, "rounds": rounds, "wins": (rounds + 1) // 2}
    return None


def format_lines(block):
    """[[depth, text]] from the bullet lines of a Format section."""
    fmt_lines = []
    for line in (block.splitlines() if block else []):
        if not line.startswith("*") or "Explained" in line:
            continue
        depth = len(line) - len(line.lstrip("*"))
        text = re.sub(r"\{\{Abbr/Bo(\d)\}\}", r"Bo\1", line.lstrip("* "))
        text = strip_markup(text)
        # ordinal superscripts and a comment opened on this line but closed on a later one
        text = re.sub(r"</?sup>", "", re.sub(r"<!--.*$", "", text)).strip()
        if text:
            fmt_lines.append([depth, text])
    return fmt_lines


# ------------------------------------------------------------------ participants
def parse_participants(txt, alias):
    """{team: {"players": [ids], "coach": [ids], "subs": [ids], "flags": {id: cc}}}"""
    out = {}
    # showmatches, and {{FormerParticipants}}: teams that withdrew or were replaced
    # (Liquipedia moves them there, e.g. Virtus.pro at Thunderpick 2026)
    show = C.showmatch_spans(txt) + [(st, txt.index(body, st) + len(body) + 2)
                                     for st, body in C.find_templates(txt, "FormerParticipants")]
    for start, body in C.find_templates(txt, "Opponent"):
        if any(a <= start < b for a, b in show):
            continue
        pos, nm = C.split_params(body)
        team = (pos[0] if pos else "").strip()
        if re.search(r"<(s|del)>", team, re.I):
            continue      # struck-through entry: the team withdrew or was replaced
        # entries use either the team page name or a short team code ("100t")
        team = alias.get(team.lower(), team)
        # team entries carry a players= list (possibly still empty); player-type
        # opponents elsewhere on a page (awards, solo brackets) do not
        if (not team or "players" not in nm or team.lower() in ("tbd", "tba") or "{" in team
                or C.is_showmatch(team)):
            continue
        rec = {"players": [], "coach": [], "subs": [], "flags": {}}
        for _, pb in C.find_templates(nm.get("players", ""), "Person"):
            ppos, pnm = C.split_params(pb)
            pid = (ppos[0] if ppos else pnm.get("id", "")).strip()
            if not pid:
                continue
            if pnm.get("flag"):
                rec["flags"][pid] = pnm["flag"].strip().lower()
            role = pnm.get("role", "").lower()
            if role == "coach":
                rec["coach"].append(pid)
            elif pnm.get("status", "").lower() == "sub" and pnm.get("played", "").lower() in ("false", "no", "n"):
                rec["subs"].append(pid)
            else:
                rec["players"].append(pid)
        out[team] = rec
    for start, body in C.find_templates(txt, "TeamCard"):
        if any(a <= start < b for a, b in show):
            continue
        _, nm = C.split_params(body)
        team = strip_markup(nm.get("team", ""))
        if not team:
            continue
        team = alias.get(team.lower(), team)
        rec = {"players": [], "coach": [], "subs": [], "flags": {}}
        for i in range(1, 8):
            pid = strip_markup(nm.get(f"p{i}", ""))
            if pid:
                rec["players"].append(pid)
                if nm.get(f"p{i}flag"):
                    rec["flags"][pid] = nm[f"p{i}flag"].strip().lower()
        for k in ("c", "c1", "coach"):
            if strip_markup(nm.get(k, "")):
                rec["coach"].append(strip_markup(nm[k]))
        out.setdefault(team, rec)
    return out


# ------------------------------------------------------------------ events
def dedupe_match_ids(events):
    """Make match ids unique across events, in place.

    A match id is "<first ID_PREFIX_LEN characters of the event slug>-<n>".
    Two events whose slugs share those characters (a long series name whose
    editions differ only after them, such as the year) would hand out
    the same ids, and the page keys every match (its call, its match page) by
    id, so one event's matches silently replaced the other's. Only the events
    in such a clash take a longer prefix: the full slug, then the slug plus the
    start date if even the full slugs clash. Every other id stays as it was,
    so existing links keep working."""
    def prefix(e):
        return e["slug"][:ID_PREFIX_LEN]

    clash = {}
    for e in events:
        clash.setdefault(prefix(e), []).append(e)
    for group in clash.values():
        if len(group) < 2:
            continue
        full = {}
        for e in group:
            full.setdefault(e["slug"], []).append(e)
        for e in group:
            new = e["slug"] if len(full[e["slug"]]) == 1 else f"{e['slug']}-{e['start']}"
            old = prefix(e)
            for m in e["matches"]:
                if m.get("id", "").startswith(old + "-"):
                    m["id"] = new + m["id"][len(old):]
    return events


def discover(alias=None, only=None):
    """Every top-level tournament in the window, parsed. `only` (a set of top-level page titles)
    parses just those, whatever their dates: a past Major for a back-test (model/swiss.py) or a
    fixture (viewer/major_data.py --fixture)."""
    if alias is None:
        alias = C.cached_aliases()
        # a renamed team's other page name ("Inner Circle Esports") resolves to
        # the name the match data uses ("IC Esports"), so the hub lists it once.
        # Skipped when the source name is itself a match-data name.
        names = set(alias.values())
        for src, dst in C.cached_page_redirects().items():
            if src not in names:
                alias.setdefault(src, dst)
        # a page name written in other letter case ("desi boyz") is the same team
        for n in sorted(names):
            alias.setdefault(n.lower(), n)
    titles, texts = load_texts()
    owner = owners(titles, texts)
    tops = [t for t in dict.fromkeys(titles) if owner[t] == t and (only is None or t in only)]
    events, seen = [], set()
    for t in tops:
        txt = texts.get(t, "")
        ib = infobox(txt, "Infobox league")
        name = strip_markup(ib.get("name", "")) or t
        sd, ed = ib.get("sdate", "")[:10], ib.get("edate", "")[:10]
        if not sd or not ed or (name, sd) in seen or (only is None and not in_window(sd, C.TODAY)):
            continue
        try:
            from datetime import date
            if (date.fromisoformat(ed) - date.fromisoformat(sd)).days > MAX_DAYS:
                continue
        except ValueError:
            continue
        subs = [s for s in dict.fromkeys(titles) if s != t and owner[s] == t and texts.get(s)]
        mstreams = []           # (match, [stream URL]): kept beside the matches, never on them
        matches = parse_matches(t, txt, alias, streams=mstreams)
        parts = parse_participants(txt, alias)
        stages = []             # one per stage subpage: its Swiss table, Format lines and matches
        for s in subs:
            sib = infobox(texts[s], "Infobox league")
            prefix = s[len(t) + 1:]
            sm = parse_matches(s, texts[s], alias, stage_prefix=prefix, streams=mstreams)
            matches += sm
            sfmt = re.search(r"^==\s*Format\s*==\s*\n(.*?)\n==", texts[s], re.S | re.M)
            stages.append({"k": slug(prefix), "name": strip_markup(prefix), "title": s,
                           "start": sib.get("sdate", "").strip()[:10], "end": sib.get("edate", "").strip()[:10],
                           "swiss": parse_swiss(texts[s], alias), "fmt": format_lines(sfmt.group(1) if sfmt else ""),
                           "_m": sm})
            for k, v in parse_participants(texts[s], alias).items():
                parts.setdefault(k, v)
        named = {m["t1"] for m in matches if m["t1"]} | {m["t2"] for m in matches if m["t2"]}
        if not parts and not named and sd < C.TODAY:
            continue          # past page with no teams at all: an unfilled placeholder
        seen.add((name, sd))
        fmt = re.search(r"===\s*Format\s*===\n(.*?)\n==", txt, re.S)
        fmt_lines = format_lines(fmt.group(1) if fmt else "")
        prizes, place = [], 1
        for _, body in C.find_templates(txt, "Slot"):
            _, nm = C.split_params(body)
            cnt = C._int(nm.get("count")) or 1
            # "294687.50" or "1,250,000": drop thousands separators, keep the decimal point
            amt = re.sub(r"[^\d.]", "", nm.get("usdprize", "").replace(",", ""))
            try:
                usd = round(float(amt)) if amt else None
            except ValueError:
                usd = None
            prizes.append({"from": place, "to": place + cnt - 1, "usd": usd})
            place += cnt
        pool = []
        for i in range(1, 12):
            mp = ib.get(f"map{i}", "").strip()
            if mp:
                pool.append(C.MAP_NORMALIZE.get(mp.lower(), mp))
        for i, m in enumerate(sorted(matches, key=lambda m: (m["day"] or "9999", m["when"] or ""))):
            m["id"] = f"{slug(name)[:ID_PREFIX_LEN]}-{i + 1}"
        for st in stages:
            # the stage's matches by object, so dedupe_match_ids' renaming carries over (ids read after it)
            st["matches"] = st.pop("_m")
        events.append({
            "title": t, "name": name, "slug": slug(name), "start": sd, "end": ed,
            "tier": ib.get("liquipediatier", "").strip(), "tl": tier_letter(ib.get("liquipediatier", "")),
            "tiertype": ib.get("liquipediatiertype", "").strip(), "type": ib.get("type", "").strip(),
            "city": strip_markup(ib.get("city", "")), "country": strip_markup(ib.get("country", "")),
            "venue": strip_markup(ib.get("venue", "")), "prize": ib.get("prizepoolusd", "").strip(),
            "organizer": strip_markup(ib.get("organizer", "")),
            "logo_file": (ib.get("imagedark") or ib.get("image") or "").strip(),
            "swiss": "swiss" in (fmt.group(1).lower() if fmt else "") or "SwissTable" in txt,
            "format": fmt_lines, "prizes": prizes, "pool": pool,
            "participants": parts, "matches": sorted(matches, key=lambda m: m["id"]),
            # Major section (viewer/major_data.py; never inlined whole: build_viewer copies named keys only)
            "major": strip_markup(ib.get("publishertier", "")).strip().lower() == "major",
            "stages": stages, "streams": event_streams(txt),
            "match_streams": mstreams,
        })
    dedupe_match_ids(events)
    for e in events:        # stage matches and stream channels by match id (plain data from here on)
        e["stages"].sort(key=lambda st: (st["start"] or "9999", st["k"]))
        for st in e["stages"]:
            st["ids"] = [m["id"] for m in st.pop("matches")]
        e["match_streams"] = {m["id"]: urls for m, urls in e["match_streams"]}
    # one spelling per team across events: participant lists written in other
    # letter case ("desi boyz", "Desi Boyz") take the match-data spelling, else
    # the first spelling in sorted order
    canon = {}
    for e in events:
        for m in e["matches"]:
            for t in (m["t1"], m["t2"]):
                if t:
                    canon.setdefault(t.lower(), set()).add(t)
    pick = {k: sorted(v)[0] for k, v in canon.items()}
    for t in sorted({t for e in events for t in e["participants"]}):
        pick.setdefault(t.lower(), t)
    for e in events:
        parts = {}
        for t, v in e["participants"].items():
            parts.setdefault(pick[t.lower()], v)
        e["participants"] = parts
    if unknown_zones:
        print(f"WARNING match times in unknown time zones read as UTC: {', '.join(sorted(unknown_zones))} "
              f"(add them to events.TZ_OFFSETS)", file=sys.stderr)
    return events


# ------------------------------------------------------------------ placements
_ELIM_RANK = {"Round of 32": 995, "Round of 16": 996, "Quarterfinal": 997, "Semifinal": 998,
              "Third-place match": 999, "Grand final": 1000}


def _stage_family(stage):
    """The stage a match belongs to with parallel groups and rounds folded
    together: "Group Stage Group A, round 2" -> "Group Stage", "Stage 1 Round 4
    Low" -> "Stage 1", "Quarterfinal" -> "Playoffs"."""
    if stage in _ELIM_RANK:
        return "Playoffs"
    s = re.sub(r"\s*\bGroup [A-Z]\b", "", stage)
    s = re.sub(r",?\s+[Rr]ound \d+.*$", "", s).strip(" ,")
    return s or "Matches"


def _stage_round(stage):
    """Bracket column / Swiss round of a stage name, comparable inside one family."""
    if stage in _ELIM_RANK:
        return _ELIM_RANK[stage]
    m = re.search(r"[Rr]ound (\d+)", stage)
    return int(m.group(1)) if m else 0


def _losses_to_exit(e, family, stage):
    if family == "Playoffs" or stage in _ELIM_RANK:
        return 1
    if e.get("swiss") and re.search(r"Round \d", stage):
        return 3
    return 2       # double-elimination and GSL groups


def placements(e, status):
    """{team: {"from", "to", "label"}} -- each team's own finish, from results only.

    Every eliminated team gets an exit key: the stage family of its last series
    (families ordered by when they start), that series' round inside the family,
    whether it won it (only the third-place match ends on a win), and how many
    series the team played in the family (separates bracket rounds the page
    names alike). Teams with the same key went out together. Ordered best first --
    champion, final loser, then by exit key -- the groups are laid onto the
    prize slots ({from, to} counts): a group takes the next places, and its label
    is the union of the slots those places touch, so a group that does not line
    up with one slot gets the honest wider range. Teams beyond the last slot
    show the stage they went out in.

    Live events: a team is out once it has lost as many series in its current
    family as that format allows (1 in playoffs, 3 in Swiss, 2 in group
    brackets) and has no series still to play; groups are laid on the slots from
    the bottom, and stop as soon as a group does not end on a slot boundary
    (the places above it then depend on results still to come). Everyone else
    is "Still playing"."""
    if status == "upcoming":
        return {}
    played = [m for m in e["matches"] if m["t1"] and m["t2"]]
    done = sorted([m for m in played if m["finished"]], key=lambda m: (m["day"] or "9999", m["when"] or ""))
    if not done:
        return {}
    fam_start = {}
    for m in sorted(played, key=lambda m: (m["day"] or "9999", m["when"] or "")):
        fam_start.setdefault(_stage_family(m["stage"]), len(fam_start))
    by_team = {}
    for m in done:
        for t in (m["t1"], m["t2"]):
            by_team.setdefault(t, []).append(m)
    pending = {t for m in played if not m["finished"] for t in (m["t1"], m["t2"])}
    won = lambda m, t: (m["w1"] > m["w2"]) == (m["t1"] == t)
    slots = e["prizes"]
    n_slots = slots[-1]["to"] if slots else 0

    def label_of(a, b, fam):
        hit = [s for s in slots if s["from"] <= b and s["to"] >= a]
        if not hit or b > n_slots:
            return {"label": "Play-in" if "play-in" in fam.lower() else
                    "Playoffs" if fam == "Playoffs" else "Group stage"}
        lo, hi = hit[0]["from"], hit[-1]["to"]
        return {"from": lo, "to": hi}

    def exit_key(t):
        ms = by_team[t]
        last = ms[-1]
        fam = _stage_family(last["stage"])
        depth = sum(1 for m in ms if _stage_family(m["stage"]) == fam)
        return (fam_start[fam], _stage_round(last["stage"]), won(last, t), depth), fam

    out = {}
    if status == "finished":
        final = done[-1]
        champ = final["t1"] if won(final, final["t1"]) else final["t2"]
        runner = final["t2"] if champ == final["t1"] else final["t1"]
        out[champ] = {"from": 1, "to": 1}
        out[runner] = {"from": 2, "to": 2}
        rest = [t for t in by_team if t not in (champ, runner)]
        groups = {}
        for t in rest:
            k, fam = exit_key(t)
            groups.setdefault(k, (fam, []))[1].append(t)
        place = 3
        for k in sorted(groups, reverse=True):
            fam, ts = groups[k]
            lab = label_of(place, place + len(ts) - 1, fam)
            for t in ts:
                out[t] = dict(lab)
            place += len(ts)
    else:
        groups = {}
        for t, ms in by_team.items():
            if t in pending:
                continue
            last = ms[-1]
            fam = _stage_family(last["stage"])
            losses = sum(1 for m in ms if _stage_family(m["stage"]) == fam and not won(m, t))
            if won(last, t) or losses < _losses_to_exit(e, fam, last["stage"]):
                continue
            k, fam = exit_key(t)
            groups.setdefault(k, (fam, []))[1].append(t)
        n_teams = len(set(e["participants"]) | set(by_team))
        place, ok = n_teams, n_teams == n_slots
        for k in sorted(groups):
            fam, ts = groups[k]
            a = place - len(ts) + 1
            lab = label_of(a, place, fam) if ok else {"label": "Eliminated"}
            if ok and not any(s["from"] == a for s in slots):
                ok = False       # the group is still filling; places above it are open
            for t in ts:
                out[t] = dict(lab)
            place = a - 1
        for t in set(e["participants"]) | set(by_team):
            out.setdefault(t, {"label": "Still playing"})
    for v in out.values():
        if "from" in v:
            v["label"] = _place_text(v["from"], v["to"])
    return out


def _place_text(a, b):
    o = lambda n: f"{n}{'th' if 10 < n % 100 < 14 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"
    return o(a) if a == b else f"{o(a)}-{o(b)}"


def event_teams(events):
    out = set()
    for e in events:
        out |= set(e["participants"])
        out |= {m["t1"] for m in e["matches"] if m["t1"]} | {m["t2"] for m in e["matches"] if m["t2"]}
    return sorted(out)


def is_coach(role):
    """A Liquipedia squad role that is bench staff, not a player: "Coach", "Head
    Coach", "Interim Coach"... (Loan / Trial / Stand-in entries are players)."""
    return "coach" in (role or "").lower()


RANK_DAYS = 90


def lower_days(lower):
    """team -> dates (ISO) of its lower-tier series (data/matches_lower.json records)."""
    out = {}
    for m in lower:
        for t in (m["team_a"], m["team_b"]):
            out.setdefault(t, []).append(m["date"])
    return out


def rank_active(rated_days, lower_by_team, day, days=RANK_DAYS):
    """The teams in the site's ranking on `day` (ISO): a Faceoff Elo (at least
    one rated S/A series dated before `day`) and a series of any tier, rated or
    lower-tier, in the `days` before it. A team that now plays only B-tier
    events stays ranked; its Elo follows those results (backtest
    LOWER_TIER_MODE "elo": every team's B-tier results count at a quarter step). The model's own active pool (backtest.ACTIVE_DAYS)
    is a separate rule. rated_days / lower_by_team: team -> ISO dates."""
    from datetime import date, timedelta
    since = (date.fromisoformat(day) - timedelta(days=days)).isoformat()
    out = set()
    for t, ds in rated_days.items():
        last = max((d for d in ds if d < day), default=None)
        if last is None:
            continue
        last = max([last] + [d for d in lower_by_team.get(t, ()) if d < day])
        if last >= since:
            out.add(t)
    return out


def ranked_teams(h, lower, as_of, days=RANK_DAYS):
    """The site's one ranking on `as_of` (a date): rank_active teams by series
    Elo, best first, ties by name. h: a backtest Replay run up to as_of; lower:
    every lower-tier record (bt.read_lower(), whatever the Elo weight)."""
    day = as_of.isoformat()
    rated = {t: [g[-1]["date"].isoformat()] for t, g in h.games.items() if g}
    return sorted(rank_active(rated, lower_days(lower), day, days), key=lambda t: (-h.elo[t], t))


# ---- watch windows: when a tracked match can change on the page ----
# The live refresh (pipeline/daily_refresh.py --live) asks Liquipedia only inside these windows,
# and the site publishes them (viewer/write_status.py -> status.json "watch") so a live process
# (the Live Edge engine, docs/live-edge/plan.md) polls exactly then: one rule for both.
MATCH_LEAD = timedelta(minutes=30)   # start asking this long before a match is due
# ...and keep asking until the match is finished, up to this long after its SCHEDULED start.
# Scheduled times slip (earlier series run long, tech pauses, overtime): on 2026-10-15 Legacy-FURIA
# was scheduled 20:50 CEST, was still on map 3 past the old 4 h tail, and its result reached the
# site 4.5 hours late -- with the next match already showing Legacy as the opponent. A match with
# a map already on the page is certainly under way, so it keeps the longer tail.
MATCH_TAIL = timedelta(hours=12)
MATCH_TAIL_STARTED = timedelta(hours=24)


def match_start(m):
    """A match's scheduled start (aware datetime), or None without a parseable time."""
    when = m.get("when")
    if not when:
        return None
    try:
        start = datetime.fromisoformat(when)
    except ValueError:
        return None
    return start if start.tzinfo else start.replace(tzinfo=timezone.utc)


def watch_windows(ev):
    """[(from, to, match)]: for each unfinished match of the event, the span (both ends
    included) in which it can change on the page: MATCH_LEAD before its start until
    MATCH_TAIL after it (MATCH_TAIL_STARTED once a map is on the page). A match with a date
    but no start time yet counts for that whole UTC day; one with neither has no window."""
    out = []
    for m in ev.get("matches", []):
        if m.get("finished"):
            continue
        start = match_start(m)
        if start:
            tail = MATCH_TAIL_STARTED if m.get("maps") else MATCH_TAIL
            out.append((start - MATCH_LEAD, start + tail, m))
        elif not m.get("when") and m.get("day"):
            try:
                day = datetime.fromisoformat(m["day"]).replace(tzinfo=timezone.utc)
            except ValueError:
                continue
            out.append((day, day + timedelta(days=1, microseconds=-1), m))
    return out
