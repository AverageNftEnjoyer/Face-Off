#!/usr/bin/env python3
"""
notes_facts.py -- the web-fact schema of the matchup notes (fact schema v2,
docs/site/notes-contracts.md section 1): validation, ids and point-in-time
selection. v2 only adds optional fields and one news type, so every v1 fact
(data/notes_facts.json before 2026-11-03) still validates with the same id. Stdlib only, no I/O: the fetcher (collectors/notes_fetch.py)
validates on write, the rule engine (notes.py) validates again on read, and a
fact that fails is dropped, never repaired.

Facts are display context only; nothing here is read by the predictor.
"""
import hashlib
import json
import re
from datetime import date, datetime, timedelta, timezone

FACT_SCHEMA = 2
READ_SCHEMAS = (1, 2)     # stores this module reads (v1 facts are valid v2 facts)

FORM_TTL_DAYS = 14        # a form observation counts this long after it was read
RUMOR_TTL_DAYS = 90       # a roster rumor is shown this long after its date
STAND_IN_LEAD_DAYS = 3    # a stand-in shows this many days before its date
STAND_IN_DEFAULT_DAYS = 21  # a stand-in with no `until` applies this long
ABSENCE_DEFAULT_DAYS = 14   # an absence with no `until` applies this long (also shown 3 days before)
PRUNE_DAYS = 400          # observations older than this are dropped from the file
RATING_RANGE = (0.3, 2.5)
MAPS_RANGE = (0, 80)
EVENT_MAPS_RANGE = (1, 40)  # maps one player played at one event (a full Major run is ~25)

COMMON = ("id", "team", "player", "observed_at", "source_url", "source", "method")
FORM_REQ = ("rating_last30", "rating_baseline", "baseline", "maps_last30")
FORM_OPT_V1 = ("rating_version",)
# v2: the player's form at the team's current / most recent event, all three or none;
# `event_url` (optional) is the page those three came from when it is not `source_url`.
FORM_EVENT = ("event", "rating_event", "maps_event")
FORM_OPT = FORM_OPT_V1 + FORM_EVENT + ("event_url",)
NEWS_REQ = ("type", "date")
NEWS_OPT_V1 = ("replaced", "until", "event", "move", "other_team")
NEWS_OPT = NEWS_OPT_V1 + ("reason",)
NEWS_TYPES = ("stand_in", "roster_rumor", "absence")
RULE_NEWS_TYPES = ("stand_in", "roster_rumor")   # live_news's default: the types v1 readers expect
ABSENCE_REASONS = ("illness", "injury", "visa", "personal", "other")
METHODS = ("scrape", "web_search")
BASELINES = ("last12m", "career")

_TS = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
_DAY = re.compile(r"^\d{4}-\d{2}-\d{2}$")
# Facts come from a model that read the open web, so their text is untrusted
# (docs/security/09-prompt-injection.md): a source must be one of these sites (form facts:
# HLTV only), and every name is short and plain, so a planted page cannot put a sentence,
# markup or a link to its own site into a note. A new site goes here, with Jack's approval.
SOURCE_HOSTS = {"news": ("hltv.org", "liquipedia.net", "dust2.us", "dexerto.com"), "form": ("hltv.org",)}
_NAME = re.compile(r"^[\w .\-'!&?]{1,30}$")      # player handles, team names
_LABEL = re.compile(r"^[\w .\-'!&?:()#/]{1,80}$")  # an event name, the source's name


def parse_ts(s):
    """'YYYY-MM-DDTHH:MM:SSZ' -> aware UTC datetime."""
    return datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


def fmt_ts(dt):
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def cutoff_of(asof):
    """asof 'YYYY-MM-DD' (start of that day, UTC) or a timestamp -> aware
    datetime. Raises ValueError on anything else."""
    if isinstance(asof, datetime):
        return asof if asof.tzinfo else asof.replace(tzinfo=timezone.utc)
    if isinstance(asof, date):
        return datetime(asof.year, asof.month, asof.day, tzinfo=timezone.utc)
    s = str(asof)
    if _DAY.match(s):
        d = date.fromisoformat(s)
        return datetime(d.year, d.month, d.day, tzinfo=timezone.utc)
    if _TS.match(s):
        return parse_ts(s)
    raise ValueError(f"not a date or UTC timestamp: {asof!r}")


def _identity(f):
    # The v1 keys always (absent = null), a v2 key only when the fact has it: a v1 fact keeps its id.
    if "rating_last30" in f:
        keys = ("team", "player", "rating_last30", "rating_baseline", "baseline", "maps_last30", "rating_version")
        keys += tuple(k for k in FORM_EVENT + ("event_url",) if k in f)
    else:
        keys = ("type", "team", "player", "date") + NEWS_OPT_V1
        keys += tuple(k for k in ("reason",) if k in f)
    return {k: f.get(k) for k in keys} | {"observed_at": f.get("observed_at"), "source_url": f.get("source_url")}


def fact_id(f):
    raw = json.dumps(_identity(f), sort_keys=True, ensure_ascii=False)
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:12]


def kind_of(f):
    return "news" if "type" in f else "form"


def validate_fact(f, teams=None):
    """-> list of problems (empty = valid). `teams`: the bundle's team names;
    a fact naming another team is rejected."""
    if not isinstance(f, dict):
        return ["not an object"]
    errs = []
    kind = kind_of(f)
    req = COMMON + (NEWS_REQ if kind == "news" else FORM_REQ)
    allowed = set(req) | set(NEWS_OPT if kind == "news" else FORM_OPT)
    for k in req:
        if f.get(k) in (None, ""):
            errs.append(f"missing {k}")
    for k in sorted(set(f) - allowed):
        errs.append(f"unknown field {k}")
    if errs:
        return errs
    for k in ("team", "player", "source", "source_url"):
        if not isinstance(f[k], str) or not f[k].strip():
            errs.append(f"{k} not a string")
    try:
        parse_ts(str(f["observed_at"]))
    except ValueError:
        errs.append("observed_at not a valid YYYY-MM-DDTHH:MM:SSZ")
    for k in ("source_url", "event_url"):
        if f.get(k) is None:
            continue
        if not str(f[k]).startswith("https://"):
            errs.append(f"{k} not https")
        elif not _host_allowed(str(f[k]), SOURCE_HOSTS[kind]):
            errs.append(f"{k} host not allowed")
        if len(str(f[k])) > 300:
            errs.append(f"{k} too long")
    for k in ("player", "replaced", "other_team"):
        if f.get(k) is not None and not _NAME.match(str(f[k])):
            errs.append(f"{k} is not a plain name (1-30 letters, digits, spaces, .-'!&?)")
    for k in ("event", "source"):
        if f.get(k) is not None and not _LABEL.match(str(f[k])):
            errs.append(f"{k} is not a plain label (1-80 characters, no markup)")
    if f["method"] not in METHODS:
        errs.append(f"method not in {METHODS}")
    if teams is not None and f["team"] not in teams:
        errs.append(f"team {f['team']!r} not in the bundle")
    if kind == "form":
        for k in ("rating_last30", "rating_baseline"):
            v = f[k]
            if isinstance(v, bool) or not isinstance(v, (int, float)) or not RATING_RANGE[0] <= v <= RATING_RANGE[1]:
                errs.append(f"{k} {v!r} outside {RATING_RANGE}")
        n = f["maps_last30"]
        if isinstance(n, bool) or not isinstance(n, int) or not MAPS_RANGE[0] <= n <= MAPS_RANGE[1]:
            errs.append(f"maps_last30 {n!r} not an int in {MAPS_RANGE}")
        if f["baseline"] not in BASELINES:
            errs.append(f"baseline not in {BASELINES}")
        have = [k for k in FORM_EVENT if f.get(k) is not None]
        if have and len(have) < len(FORM_EVENT):
            errs.append(f"event form needs all of {FORM_EVENT}")
        elif have:
            v = f["rating_event"]
            if isinstance(v, bool) or not isinstance(v, (int, float)) or not RATING_RANGE[0] <= v <= RATING_RANGE[1]:
                errs.append(f"rating_event {v!r} outside {RATING_RANGE}")
            n = f["maps_event"]
            if isinstance(n, bool) or not isinstance(n, int) or not EVENT_MAPS_RANGE[0] <= n <= EVENT_MAPS_RANGE[1]:
                errs.append(f"maps_event {n!r} not an int in {EVENT_MAPS_RANGE}")
        elif f.get("event_url") is not None:
            errs.append("event_url without event form")
    else:
        if f["type"] not in NEWS_TYPES:
            errs.append(f"type not in {NEWS_TYPES}")
        for k in ("date", "until"):
            if f.get(k) is not None:
                try:
                    if not _DAY.match(str(f[k])):
                        raise ValueError
                    date.fromisoformat(str(f[k]))
                except ValueError:
                    errs.append(f"{k} not a valid YYYY-MM-DD")
        if f.get("move") is not None and f["move"] not in ("in", "out"):
            errs.append("move not in/out")
        if f["type"] != "stand_in" and f.get("replaced"):
            errs.append("stand-in fields on a non-stand-in")
        if f["type"] == "roster_rumor" and any(f.get(k) for k in ("until", "event")):
            errs.append("until/event on a roster_rumor")
        if f["type"] == "absence":
            if f.get("reason") not in ABSENCE_REASONS:
                errs.append(f"reason not in {ABSENCE_REASONS}")
        elif f.get("reason") is not None:
            errs.append("absence fields on a non-absence")
        if f["type"] != "roster_rumor" and any(f.get(k) for k in ("move", "other_team")):
            errs.append("rumor fields on a non-rumor")
    if not errs and f["id"] != fact_id(f):
        errs.append("id does not match the fact")
    return errs


def _host_allowed(url, hosts):
    """The URL's host is one of `hosts` or a subdomain of one (www.hltv.org)."""
    from urllib.parse import urlsplit
    try:
        h = (urlsplit(url).hostname or "").lower()
    except ValueError:
        return False
    return any(h == x or h.endswith("." + x) for x in hosts)


def make_fact(**fields):
    """A fact dict with its id filled in (fields as in the schema)."""
    f = {k: v for k, v in fields.items() if v is not None}
    f["id"] = fact_id(f)
    return f


# ---- point-in-time selection (the engine's view) ---------------------------
def live_form(facts, cutoff):
    """{(team, player): newest form fact observed < cutoff and within
    FORM_TTL_DAYS of it}."""
    c = cutoff_of(cutoff)
    out = {}
    for f in facts:
        t = parse_ts(f["observed_at"])
        if not (t < c and c - t <= timedelta(days=FORM_TTL_DAYS)):
            continue
        k = (f["team"], f["player"])
        if k not in out or (f["observed_at"], f["id"]) > (out[k]["observed_at"], out[k]["id"]):
            out[k] = f
    return out


def live_news(facts, cutoff, types=RULE_NEWS_TYPES):
    """News facts of `types` observed < cutoff and active on cutoff's day; one
    per (type, team, player, date), the newest observation. The default is the
    v1 types, so a reader written for v1 never meets an `absence`
    (live_absences, or types=NEWS_TYPES, for those)."""
    c = cutoff_of(cutoff)
    day = c.date()
    out = {}
    for f in facts:
        if f["type"] not in types or not parse_ts(f["observed_at"]) < c:
            continue
        d = date.fromisoformat(f["date"])
        if f["type"] in ("stand_in", "absence"):
            dflt = STAND_IN_DEFAULT_DAYS if f["type"] == "stand_in" else ABSENCE_DEFAULT_DAYS
            end = date.fromisoformat(f["until"]) if f.get("until") else d + timedelta(days=dflt)
            if not (d - timedelta(days=STAND_IN_LEAD_DAYS) <= day <= end):
                continue
        elif not (0 <= (day - d).days < RUMOR_TTL_DAYS):
            continue
        k = (f["type"], f["team"], f["player"], f["date"])
        if k not in out or (f["observed_at"], f["id"]) > (out[k]["observed_at"], out[k]["id"]):
            out[k] = f
    return [out[k] for k in sorted(out)]


def live_absences(facts, cutoff):
    """Absence facts active on cutoff's day (same window as a stand-in: from
    3 days before `date` to `until`, or `date` + ABSENCE_DEFAULT_DAYS)."""
    return live_news(facts, cutoff, types=("absence",))


def clean(store, teams=None):
    """(valid form facts, valid news facts, [(id, problems)] rejected) from a
    parsed notes_facts.json; anything malformed is dropped."""
    form, news, bad = [], [], []
    for key, out in (("form", form), ("news", news)):
        for f in (store or {}).get(key) or []:
            errs = validate_fact(f, teams)
            if not errs and kind_of(f) != key:
                errs = [f"{kind_of(f)} fact in {key}"]
            (bad.append(((f or {}).get("id") if isinstance(f, dict) else None, errs)) if errs else out.append(f))
    return form, news, bad


def merge(store, new_facts, now):
    """Append valid new facts (no duplicate ids), prune observations older
    than PRUNE_DAYS before `now`; returns the new store (sorted, stable)."""
    store = {"fact_schema": FACT_SCHEMA, "updated_at": store.get("updated_at") if store else None,
             "form": list((store or {}).get("form") or []), "news": list((store or {}).get("news") or [])}
    seen = {f["id"] for k in ("form", "news") for f in store[k]}
    for f in new_facts:
        if f["id"] not in seen:
            store[kind_of(f)].append(f)
            seen.add(f["id"])
    lo = cutoff_of(now) - timedelta(days=PRUNE_DAYS)
    for k in ("form", "news"):
        store[k] = sorted((f for f in store[k] if parse_ts(f["observed_at"]) >= lo),
                          key=lambda f: (f["team"], f["player"], f["observed_at"], f["id"]))
    store["updated_at"] = fmt_ts(cutoff_of(now))
    return store
