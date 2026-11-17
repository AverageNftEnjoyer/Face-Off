#!/usr/bin/env python3
"""
props_oddslog.py -- the forward log of sportsbook prop prices for our S/A matches (Stake, Pinnacle, bet365 through
OddsPapi), so the backtested BO3 under 2.5 spot can be judged on plays it never saw
(docs/research/props-stake-backtest-2026-11-10.md, "What to log going forward"). Owner tool, private: nothing reaches
the site, the page, a lazy file, data/ or Neon. Kept apart from the Polymarket work (edge/market_*.py, engine/): it
reads and writes no Polymarket data and shares no process with the live engine.

WHERE IT RUNS: the Lightsail box, once a day, as its own systemd timer (engine/deploy/faceoff-oddslog.service /
.timer; install: engine/deploy/oddslog-install.sh). Never on GitHub Actions.

ONE RUN (`run`)
  1. Budget, then at most ONE metered call: /v4/fixtures (sportId 17, the last WINDOW_DAYS days, under OddsPapi's
     10-day limit). Before it: our own counter for the month (state.json) must be under MONTHLY_CAP (30, env
     FACEOFF_ODDS_MONTHLY_CAP) and /v4/account (unmetered) must show at least RESERVE requests left on the plan; the
     counter is raised and saved BEFORE the call (OddsPapi counts a request even when it fails). Unreadable account:
     no metered call (fail closed).
  2. Our matches: data/matches.json and data/team_aliases.json read from Neon (`queries.data_get`, the data_files
     record; nothing is written under data/), and the prediction ledger (`queries.ledger_rows`, read only). A fixture
     is ours when both names resolve to the pair of an S/A match (alias map + MANUAL) within a day of its date.
  3. For each of our fixtures that has finished and is not yet logged: the FREE /v4/historical-odds call (bookmakers
     stake, pinnacle, bet365), 5.5 s apart; the raw response is kept (raw/<YYYY-MM>/<fixtureId>.json.gz), then the
     backtest's three data fixes are applied:
       a. in-play burst cut-off: a book's pre-match close is its last active price before the earliest of the listed
          start, trueStartTime and its own detected in-play start (4+ updates in 5 minutes moving 8+ points on the
          series or map-1 winner), minus 2 minutes;
       b. handicap orientation: per book, type and period, team 1's cover chance must rise with its line; OddsPapi
          stores some fixtures' lines as team 2's, which are flipped; a market that cannot be resolved is dropped;
       c. book conflict: Stake and Pinnacle (else bet365) more than 30 points apart on the series winner (swapped
          participants or in-play contamination): team-side markets of that fixture are not logged.
  4. One "px" row per Stake market / line / outcome (in our team_a's orientation): Stake open, T-60, close, no-vig
     open and close, margin; Pinnacle and bet365 close and no-vig close on the same line; our pre-match chance where
     props/props_series prices the market (series, total maps, map handicap, correct score, winning margin, map k
     winner; flat per map with the shared shock, from the ledger's last call published before the start); the rule's
     limit (props/props_sheet: the spot 1 / ((p - 0.06) x 1.082), every other market the doc's 8-point gap, correct
     score 10 points at an 18% margin), whether Stake's close is at or above it and the rating at the close (the spot:
     amber when at the limit; every other market red, as the backtest rates it at Stake). Round markets are logged
     with prices only (props_rounds needs the event-page cache, which the box does not have). One "fx" row per
     fixture with its match, times, cut-offs, the call and the data-fix counts.
  5. Settle: a "res" row (results.jsonl) for each logged match whose result is in matches.json (series score and each
     map's winner by name).

REPORT (`report`): the forward record of the spot (plays at or above the limit: W-L, return per $1 at Stake's close,
90% CI bootstrapping whole fixtures, by month, the close-match cell where Stake's favourite is under 60%, and the
evidence so far: the backtest and the forward plays as one running total with its interval, how many more plays the
interval needs to exclude zero at the observed return, and a label (weak / building / strong) read off that interval,
never a fixed play count), and the same for every other market logged with a model chance. Runs anywhere the store is
(on the box, or on a copy).

SUMMARY (`summary`, and at the end of every `run`): summary.json in the store, AGGREGATES ONLY (per market: rows, plays,
W-L, return, interval; the spot by month with its running record and the combined evidence line; the last plays; the
logger's health). The live engine serves it to a beta key at GET /v1/oddslog and api/oddslog_api.py relays that to the
site's #beta page (the Odds log panel); nothing here reaches the page, a lazy file, data/ or Neon. Growth: one file,
overwritten each run, ~10 KB (the series is capped at SERIES_POINTS points, the last-plays list at LAST_PLAYS rows, and
the market table is one row per market family, ~15), so it does not grow with time or matches.

OTHER COMMANDS: `budget` (the account's count and our counter; unmetered), `catalogue --from FILE` (the market
catalogue, trimmed to the kept types, into the store; or `--fetch`: one metered /v4/markets call).

STORAGE (FACEOFF_ODDS_DIR; default .claude/props/forward/, git-ignored; on the box /var/lib/faceoff-oddslog):
  state.json                  the metered counter per month, fixtures done (pruned after 60 days), last run
  fixtures/<YYYY-MM-DD>.json.gz   each day's /fixtures response
  raw/<YYYY-MM>/<fixture>.json.gz the historical-odds response (~40-300 KB a match), kept so the fixes can be re-run
  log/<YYYY-MM>.jsonl.gz      fx / px rows, appended (one gzip member a run), sharded by the match's month
  results.jsonl               one res row per settled match
  summary.json                the aggregate summary above, rewritten at the end of each run
  markets17.json              the market catalogue (kept types only)
  Growth: per S/A match (~3 to 5 a day): ~250-300 px rows (~6-7 KB gzip, measured) + the raw file (~40-300 KB);
  about 0.2-1.5 MB a day, 0.1-0.5 GB a year on the box's disk (20 GB); the log ~1 MB a month; every file sharded by
  day or month, none past a few MB. Never in data/ (synced
  to Neon wholesale), never in the page, a lazy file or the repo. OddsPapi's terms: internal use only.

SECURITY: the key (ODDSPAPI_KEY, /etc/faceoff/engine.env on the box; .env locally) is sent only to api.oddspapi.io
through collectors/netsafe.py (https, fixed host, no redirect elsewhere, capped bodies) and never printed: no URL is
logged, errors print the status only. Responses are untrusted data: parsed as JSON, a fixture id must match ID_RE
before it names a file. Stdlib (+ psycopg through db/pgconn for the Neon reads).

USAGE (repo root)
  python props/props_oddslog.py run [--dry-run --fixtures-file F --hist-dir D --now ISO] [--store DIR]
  python props/props_oddslog.py report [--store DIR] [--since YYYY-MM-DD]
  python props/props_oddslog.py summary [--store DIR] [--print]   rebuild summary.json (--print: show it, write nothing)
  python props/props_oddslog.py budget
  python props/props_oddslog.py catalogue --from .claude/props/oddspapi/markets17.json
"""
import argparse
import collections
import datetime as dt
import glob
import gzip
import json
import math
import os
import random
import re
import sys
import time
import urllib.error
import urllib.parse

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402

HOST = "api.oddspapi.io"
BASE = f"https://{HOST}/v4/"
BOOKS = "stake,pinnacle,bet365"
SPORT_ID = 17
WINDOW_DAYS = 4                      # the /fixtures window: under OddsPapi's 10-day limit with sportId
MONTHLY_CAP = int(os.environ.get("FACEOFF_ODDS_MONTHLY_CAP") or 30)   # our metered calls a month, hard
RESERVE = int(os.environ.get("FACEOFF_ODDS_RESERVE") or 10)           # plan requests always left for Jack
HIST_GAP_S = 5.5                     # historical-odds cooldown is 5 s
FINISHED_AFTER_H = 3                 # a fixture not marked finished counts as over this long after its start
DONE_KEEP_DAYS = 60
STORE = os.environ.get("FACEOFF_ODDS_DIR") or os.path.join(paths.ROOT, ".claude", "props", "forward")
ENV_FILE = os.path.join(paths.ROOT, ".env")
ID_RE = re.compile(r"^id[0-9]{6,24}$")
WIRE_CAP = 32 * 1024 * 1024
JSON_CAP = 96 * 1024 * 1024

# market types logged (the backtest's extract.py), and the round-period moneylines kept (pistols only)
KEEP = {"moneyline", "totals", "spreads", "correctscore", "winningmargin", "totals-rounds", "spreads-rounds",
        "teamtotals-rounds-team1", "teamtotals-rounds-team2", "overtime"}
PISTOL_PERIODS = {f"p{k}r{r}" for k in range(1, 6) for r in (1, 13)}
SERIES_MODEL_TYPES = {"moneyline", "totals", "spreads", "correctscore", "winningmargin"}
TEAM_SIDE = {"moneyline", "spreads", "spreads-rounds", "correctscore", "winningmargin", "teamtotals-rounds-team1",
             "teamtotals-rounds-team2"}

# OddsPapi name -> ours (the backtest's manual aliases, after its unmatched list)
MANUAL = {
    "natusvincere": "Natus Vincere", "navi": "Natus Vincere", "vitality": "Team Vitality",
    "virtuspro": "Virtus.pro", "1winteam": "1w Team", "1win": "1w Team", "lastbullet": "Last Bullet (Chinese team)",
    "thunderdownunder": "THUNDERdOWNUNDER", "lynnvision": "Lynn Vision Gaming", "nip": "Ninjas in Pyjamas",
    "ninjasinpyjamas": "Ninjas in Pyjamas",
}


class Stop(Exception):
    """The run stops here (budget, quota, no key); what is done so far is kept."""


# --- time and files ------------------------------------------------------------------------------------------------
def ts(s):
    return dt.datetime.fromisoformat(str(s).replace("Z", "+00:00"))


def iso(t):
    return t.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _p(store, *parts):
    return os.path.join(store, *parts)


def _read_json(path, default=None):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def _write_json(path, doc):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(doc, f, indent=1, sort_keys=True)
    os.replace(tmp, path)


def load_state(store):
    return _read_json(_p(store, "state.json"), {}) or {}


def save_state(store, state):
    _write_json(_p(store, "state.json"), state)


def append_gz(path, rows):
    """Append rows as one gzip member (a multi-member gzip file reads back as one stream)."""
    if not rows:
        return
    os.makedirs(os.path.dirname(path), exist_ok=True)
    data = "".join(json.dumps(r, separators=(",", ":"), ensure_ascii=False) + "\n" for r in rows).encode("utf-8")
    with open(path, "ab") as f:
        f.write(gzip.compress(data, mtime=0))


def read_gz_lines(path):
    with gzip.open(path, "rt", encoding="utf-8") as f:
        for ln in f:
            if ln.strip():
                yield json.loads(ln)


# --- OddsPapi ------------------------------------------------------------------------------------------------------
def api_key():
    """ODDSPAPI_KEY from the environment (the box: /etc/faceoff/engine.env through systemd), else the local .env."""
    k = (os.environ.get("ODDSPAPI_KEY") or "").strip()
    if not k and os.path.exists(ENV_FILE):
        with open(ENV_FILE, encoding="utf-8") as f:
            for line in f:
                if line.startswith("ODDSPAPI_KEY="):
                    k = line.split("=", 1)[1].strip().strip('"').strip("'")
    if not k:
        raise Stop("ODDSPAPI_KEY is not set")
    return k


def _redact(text, key):
    return str(text).replace(key, "***") if key else str(text)


def get(path, params, tries=3, opener=None):
    """(status, parsed JSON or None) for one OddsPapi GET. The key rides as the apiKey query parameter (OddsPapi's
    scheme), so the URL is never printed; an error prints its status only."""
    import netsafe
    key = api_key()
    q = dict(params)
    q["apiKey"] = key
    url = BASE + path + "?" + urllib.parse.urlencode(q)
    status, body = None, b""
    for t in range(tries):
        try:
            with (opener or netsafe.open)(url, {HOST}, headers={"Accept-Encoding": "gzip",
                                                                 "User-Agent": "faceoff-oddslog"},
                                          timeout=120, max_bytes=WIRE_CAP) as r:
                body = r.read()
                status = getattr(r, "status", 200)
                if (r.headers.get("Content-Encoding") or "").lower() == "gzip":
                    body = netsafe.gunzip(body, JSON_CAP)
        except urllib.error.HTTPError as e:
            status = e.code
            try:
                body = e.read()[:4096]
            except Exception:
                body = b""
        except Exception as e:   # network: the type only (a message could carry the URL)
            print(f"oddspapi {path}: {type(e).__name__}; retry {t + 1}/{tries}", file=sys.stderr)
            time.sleep(10)
            continue
        if status == 429 and b"REQUEST_LIMIT_EXCEEDED" in body:
            raise Stop("OddsPapi quota exhausted (REQUEST_LIMIT_EXCEEDED): no further call this month")
        if status == 429:
            time.sleep(8 + 4 * t)
            continue
        break
    try:
        data = json.loads(body) if body else None
    except ValueError:
        data = None
    if status != 200:
        msg = data.get("error", {}).get("code") if isinstance(data, dict) and isinstance(data.get("error"), dict) else ""
        print(f"oddspapi {path}: HTTP {status} {_redact(msg, key)}", file=sys.stderr)
    return status, data


def account(opener=None):
    """(requests used, plan limit) from /v4/account (unmetered), or None when unreadable. The active subscription with
    the largest limit counts."""
    try:
        st, data = get("account", {}, opener=opener)
    except Stop:
        raise
    except Exception as e:  # noqa: BLE001
        print(f"oddspapi account: {type(e).__name__}", file=sys.stderr)
        return None
    if st != 200 or not isinstance(data, (dict, list)):
        return None
    subs = data.get("subscriptions") if isinstance(data, dict) else data
    if isinstance(subs, dict):
        subs = [subs]
    best = None
    for s in subs or []:
        if not isinstance(s, dict) or s.get("is_active") is False:
            continue
        try:
            n, lim = int(s.get("request_count")), int(s.get("request_limit"))
        except (TypeError, ValueError):
            continue
        if best is None or lim > best[1]:
            best = (n, lim)
    return best


def metered(state, store, path, params, now, dry=False, opener=None, acct=None):
    """One metered call under both caps: our counter for the month < MONTHLY_CAP and the plan's remaining >= RESERVE.
    The counter is raised and saved before the call."""
    month = now.strftime("%Y-%m")
    used = state.setdefault("metered", {}).get(month, 0)
    if used >= MONTHLY_CAP:
        raise Stop(f"monthly cap reached: {used} of {MONTHLY_CAP} metered calls this month")
    if dry:
        raise Stop("dry run: no metered call")
    acct = acct if acct is not None else account(opener)
    if acct is None:
        raise Stop("/v4/account unreadable: no metered call (fail closed)")
    if acct[1] - acct[0] < RESERVE:
        raise Stop(f"plan nearly used: {acct[0]} of {acct[1]} requests (reserve {RESERVE})")
    state["metered"][month] = used + 1
    state.setdefault("calls", []).append({"at": iso(now), "path": path})
    state["calls"] = state["calls"][-120:]
    save_state(store, state)
    return get(path, params, opener=opener)


# --- the market catalogue -------------------------------------------------------------------------------------------
def trim_catalogue(cat):
    return [x for x in cat if isinstance(x, dict) and x.get("marketType") in KEEP]


def load_catalogue(store):
    cat = _read_json(_p(store, "markets17.json"))
    if not cat:
        raise Stop(f"no market catalogue at {_p(store, 'markets17.json')}: run `catalogue --from FILE` "
                   "(or --fetch, one metered call)")
    return {str(x["marketId"]): x for x in cat}


# --- our matches (Neon, read only) ----------------------------------------------------------------------------------
def norm(s):
    s = (s or "").lower().replace("&", "and")
    s = re.sub(r"[^a-z0-9]", "", s)
    for suf in ("esports", "esport", "gaming", "team", "clan", "club", "cs"):
        if s.endswith(suf) and len(s) > len(suf) + 2:
            s = s[: -len(suf)]
        if s.startswith(suf) and len(s) > len(suf) + 2:
            s = s[len(suf):]
    return s


def load_ours(data_dir=None):
    """(matches, aliases, ledger lines): matches.json and team_aliases.json from Neon's data_files (or a local data
    folder), and the prediction ledger's lines. Nothing is written."""
    import pgconn
    import queries
    conn = pgconn.connect()
    try:
        if data_dir:
            with open(os.path.join(data_dir, "matches.json"), encoding="utf-8") as f:
                matches = json.load(f)
            with open(os.path.join(data_dir, "team_aliases.json"), encoding="utf-8") as f:
                aliases = json.load(f).get("aliases", {})
        else:
            import datastore
            got = queries.data_get(["matches.json", "team_aliases.json"], conn=conn)
            if "matches.json" not in got:
                raise Stop("matches.json is not in data_files")
            matches = json.loads(datastore.unpack(got["matches.json"][1], got["matches.json"][0]))
            aliases = {}
            if "team_aliases.json" in got:
                sha, body = got["team_aliases.json"]
                aliases = json.loads(datastore.unpack(body, sha)).get("aliases", {})
        lines = [json.loads(r[3]) for r in queries.ledger_rows(conn)]
        conn.rollback()
    finally:
        conn.close()
    return matches, aliases, lines


def calls_index(lines):
    """{source_id or pair-day key: [champion entries]} from ledger lines: published calls only (live / published
    origin, never a challenger's shadow or a reconstruction)."""
    out = collections.defaultdict(list)
    for e in lines:
        if e.get("kind") != "entry" or e.get("entry_kind") == "shadow":
            continue
        if e.get("origin", "live") not in ("live", "published") or not e.get("published_at"):
            continue
        ref = e.get("match_ref") or {}
        if ref.get("source_id"):
            out[("id", ref["source_id"])].append(e)
        if ref.get("team_a") and ref.get("team_b") and ref.get("day"):
            out[("pair", frozenset((ref["team_a"], ref["team_b"])), ref["day"])].append(e)
    return out


def call_before(calls, match, start):
    """The ledger's last published call for this match before its start, or None."""
    cands = list(calls.get(("id", match["match_id"]), []))
    if not cands:
        for dd in (0, -1, 1):
            d = (dt.date.fromisoformat(match["date"]) + dt.timedelta(days=dd)).isoformat()
            cands += calls.get(("pair", frozenset((match["team_a"], match["team_b"])), d), [])
    cands = [e for e in cands if ts(e["published_at"]) <= start]
    return max(cands, key=lambda e: (e["published_at"], e.get("seq", 0))) if cands else None


class Resolver:
    def __init__(self, matches, aliases):
        self.key2team = {}
        for t in {t for m in matches for t in (m.get("team_a"), m.get("team_b")) if t}:
            self.key2team.setdefault(norm(t), t)
            for a in aliases.get(t, []):
                self.key2team.setdefault(norm(a), t)
        self.key2team.update(MANUAL)

    def __call__(self, name):
        return self.key2team.get(norm(name))


def match_fixtures(fixtures, matches, resolve, since="2026-01-01"):
    """[(fixture, match, f1a)] for every fixture that is one of our S/A matches (pair within a day of its date)."""
    byday = collections.defaultdict(list)
    for m in matches:
        if m.get("tier") in ("S", "A") and m.get("date", "") >= since:
            byday[m["date"]].append(m)
    out, used = [], set()
    for f in sorted(fixtures, key=lambda f: f.get("startTime") or ""):
        if not isinstance(f, dict) or not ID_RE.match(str(f.get("fixtureId") or "")):
            continue
        if f.get("statusId") == 3 or f.get("statusName") == "Cancelled":
            continue
        a, b = resolve(f.get("participant1Name")), resolve(f.get("participant2Name"))
        if not a or not b or a == b:
            continue
        d = (f.get("startTime") or "")[:10]
        try:
            day = dt.date.fromisoformat(d)
        except ValueError:
            continue
        hit = None
        for dd in (0, -1, 1):
            for m in byday.get((day + dt.timedelta(days=dd)).isoformat(), []):
                if {m["team_a"], m["team_b"]} == {a, b} and m["match_id"] not in used:
                    hit = m
                    break
            if hit:
                break
        if hit:
            used.add(hit["match_id"])
            out.append((f, hit, a))
    return out


def finished(f, now):
    if f.get("statusId") == 2 or f.get("statusName") in ("Finished", "Ended"):
        return True
    try:
        return f.get("statusId") != 1 and ts(f["startTime"]) < now - dt.timedelta(hours=FINISHED_AFTER_H)
    except (KeyError, ValueError):
        return False


# --- the three fixes and the prices ---------------------------------------------------------------------------------
def _points(o):
    pts = [p for p in ((o.get("players") or {}).get("0") or []) if isinstance(p, dict) and p.get("createdAt")]
    return sorted(pts, key=lambda p: p["createdAt"])


def live_start(book, lo):
    """Fix (a): a book's in-play start from its series / map-1 winner prices: the first burst of 4+ active updates
    within 5 minutes moving 8+ points of implied chance, after `lo` (backtest livecheck.py)."""
    best = None
    for mid in ("171", "1747"):
        m = (book.get("markets") or {}).get(mid)
        if not m:
            continue
        for o in (m.get("outcomes") or {}).values():
            pts = [(ts(p["createdAt"]), 1 / p["price"]) for p in _points(o)
                   if p.get("price") and p.get("active") and p["price"] > 0 and ts(p["createdAt"]) >= lo]
            for i in range(len(pts)):
                j, w = i, [pts[i][1]]
                while j + 1 < len(pts) and pts[j + 1][0] - pts[i][0] <= dt.timedelta(minutes=5):
                    j += 1
                    w.append(pts[j][1])
                if len(w) >= 4 and max(w) - min(w) >= 0.08:
                    if best is None or pts[i][0] < best:
                        best = pts[i][0]
                    break
    return best


def book_prices(book, cut0, cat):
    """{mid: {oid: {open, close, t60, open_t, close_t, n, oname}}} before the book's cut-off, and the cut-off."""
    ls = live_start(book, cut0 - dt.timedelta(hours=6))
    cut = min(cut0, ls) - dt.timedelta(minutes=2) if ls else cut0
    c60 = cut - dt.timedelta(minutes=60)
    out = {}
    for mid, m in (book.get("markets") or {}).items():
        c = cat.get(str(mid))
        if not c or c["marketType"] not in KEEP:
            continue
        per = c["period"]
        if c["marketType"] == "moneyline" and per.startswith("p") and "r" in per and per not in PISTOL_PERIODS:
            continue
        for oid, o in (m.get("outcomes") or {}).items():
            pre = [p for p in _points(o) if isinstance(p.get("price"), (int, float)) and p["price"] > 1
                   and ts(p["createdAt"]) < cut]
            act = [p for p in pre if p.get("active")]
            if not act:
                continue
            t60 = [p for p in act if ts(p["createdAt"]) <= c60]
            out.setdefault(str(mid), {})[str(oid)] = {
                "open": act[0]["price"], "open_t": act[0]["createdAt"], "close": act[-1]["price"],
                "close_t": act[-1]["createdAt"], "t60": t60[-1]["price"] if t60 else None, "n": len(act),
                "susp": not pre[-1].get("active"),
                "oname": next((str(x["outcomeName"]) for x in c["outcomes"] if str(x["outcomeId"]) == str(oid)), None)}
    return out, cut, ls


def _devig(imp):
    """Proportional no-vig chances (odds_math.devig; every chance here is already checked positive)."""
    import odds_math
    return odds_math.devig(imp, "proportional")


def novig_book(prices, cat, bo):
    """{(mid, which): ({oid: no-vig}, margin)} for every complete market (correct score / margin: partial accepted)."""
    out = {}
    need = {1: 2, 3: 4, 5: 6}.get(bo, 4)
    for mid, outs in prices.items():
        c = cat[mid]
        if len(outs) != c["marketLength"] and not (c["marketType"] in ("correctscore", "winningmargin")
                                                    and len(outs) >= need):
            continue
        for which in ("close", "open"):
            imp = [1 / outs[o][which] for o in sorted(outs)]
            if any(not (0 < x < 1.0001) for x in imp):
                continue
            out[(mid, which)] = (dict(zip(sorted(outs), _devig(imp))), sum(imp) - 1)
    return out


def orientation(prices, nv, cat):
    """Fix (b): {(type, period): +1 | -1 | 0} -- does team 1's cover chance rise with the stored line (+1), fall (-1:
    the lines are team 2's), or is it unknown (0: dropped)."""
    hl = collections.defaultdict(list)
    for (mid, which), (q, _) in nv.items():
        c = cat[mid]
        if which == "close" and c["marketType"] in ("spreads", "spreads-rounds"):
            one = [o for o in q if prices[mid][o]["oname"] == "1"]
            if one:
                hl[(c["marketType"], c["period"])].append((c["handicap"], q[one[0]]))
    conv = {}
    for k, v in hl.items():
        v.sort()
        inc = sum(1 for a, b in zip(v, v[1:]) if b[1] > a[1])
        dec = sum(1 for a, b in zip(v, v[1:]) if b[1] < a[1])
        conv[k] = 1 if inc > dec else (-1 if dec > inc else 0)
    return conv


def lookup(prices, nv, conv, cat):
    """{(type, period, team-1 line, outcome name): (close price, close no-vig)} for one book."""
    out = {}
    for mid, outs in prices.items():
        c = cat[mid]
        h = c["handicap"]
        if c["marketType"] in ("spreads", "spreads-rounds"):
            k = conv.get((c["marketType"], c["period"]), 0)
            if not k:
                continue
            h *= k
        q = (nv.get((mid, "close")) or ({}, None))[0]
        for oid, r in outs.items():
            out[(c["marketType"], c["period"], h, r["oname"])] = (r["close"], q.get(oid))
    return out


# --- our side: orientation, model chance, settlement ----------------------------------------------------------------
def family(typ, per):
    if typ == "moneyline":
        return "winner" if per == "result" else ("pistol" if "r" in per[1:] else "map_winner")
    if typ == "totals-rounds":
        return "series_rounds" if per == "result" else "rounds_total"
    return {"totals": "total_maps", "spreads": "map_hcap", "correctscore": "correct_score",
            "winningmargin": "win_margin", "spreads-rounds": "rounds_hcap", "overtime": "overtime",
            "teamtotals-rounds-team1": "team_total", "teamtotals-rounds-team2": "team_total"}.get(typ, typ)


def ours(typ, h1, oname, f1a):
    """(line in our team_a's terms, outcome in ours) from OddsPapi's team-1 terms. Outcomes: a / b, over / under,
    "x-y" (a's maps first), "a:k" / "b:k" (wins by k), yes / no; team totals carry the team in the outcome
    ("a:over")."""
    def side(n):
        return ("a" if f1a else "b") if n == "1" else ("b" if f1a else "a")
    if typ in ("moneyline",):
        return 0.0, side(oname)
    if typ in ("spreads", "spreads-rounds"):
        return (h1 if f1a else -h1), side(oname)
    if typ in ("totals", "totals-rounds"):
        return h1, oname.lower()
    if typ.startswith("teamtotals"):
        team = side("1" if typ.endswith("team1") else "2")
        return h1, f"{team}:{oname.lower()}"
    if typ == "correctscore":
        x, y = oname.split(":")
        return None, f"{x}-{y}" if f1a else f"{y}-{x}"
    if typ == "winningmargin":
        t, _, k = oname.split(" ")
        return None, f"{side(t)}:{int(k)}"
    if typ == "overtime":
        return None, oname.lower()
    return h1, oname


def settle(typ, line, out, x, y):
    """1 won, 0 lost, None push, on a series score (x for a, y for b)."""
    if typ == "moneyline":
        return 1 if (x > y) == (out == "a") else 0
    if typ == "totals":
        t = x + y
        return None if t == line else (1 if (t > line) == (out == "over") else 0)
    if typ == "spreads":
        d = x - y + line
        return None if d == 0 else (1 if (d > 0) == (out == "a") else 0)
    if typ == "correctscore":
        return 1 if out == f"{x}-{y}" else 0
    if typ == "winningmargin":
        t, k = out.split(":")
        return 1 if (x > y) == (t == "a") and abs(x - y) == int(k) else 0
    raise ValueError(typ)


def model_chance(dist, typ, line, out):
    w = pu = 0.0
    for (x, y), q in dist.items():
        s = settle(typ, line, out, x, y)
        if s is None:
            pu += q
        elif s:
            w += q
    return w / (1 - pu) if pu < 1 - 1e-9 else None


def series_model(call, bo, team_a):
    """props_series' markets for our team_a from the ledger call (flat per map with the shared shock): (score dist
    {(x, y): p}, map chances [P(a wins map k)])."""
    import props_series as PS
    p = call["prob_a"] if call["match_ref"]["team_a"] == team_a else 1 - call["prob_a"]
    pred = {"p": p} if bo == 3 else {"pf": [p, None]} if bo == 1 else {"pf": [None, p]}
    ps = PS.price({"bo": bo, "pred": pred}, maps=False)
    if not ps:
        return None, None
    dist = {tuple(map(int, k.split("-"))): v for k, v in ps["score"].items()}
    return dist, [ps[f"map:{k + 1}"]["a"] for k in range(bo) if f"map:{k + 1}" in ps]


def rule_for(fam, typ, per, line, out, bo):
    """(rule name, gap, margin, rating at the limit) -- props/props_sheet's spot and the doc's table."""
    import props_sheet as SH
    sp = SH.SPOT_UNDER25
    if fam == "total_maps" and bo == sp["best_of"] and line == sp["line"] and out == sp["outcome"]:
        return "under25", sp["gap"], sp["margin"], sp["rating"]
    if fam == "correct_score":
        return "cs10", 0.10, 0.18, "red"
    return "gap8", 0.08, SH.STAKE_MARGIN, "red"


def build_rows(fx, match, f1a_team, hist, cat, call, now):
    """The fx row and the px rows of one fixture."""
    import props_series as PS
    team_a = call["match_ref"]["team_a"] if call else match["team_a"]
    team_b = match["team_b"] if team_a == match["team_a"] else match["team_a"]
    f1a = f1a_team == team_a
    bo = match.get("best_of") or 3
    cut0 = ts(fx["startTime"])
    if fx.get("trueStartTime"):
        cut0 = min(cut0, ts(fx["trueStartTime"]))
    books, cuts, nvs, looks, convs, ins = {}, {}, {}, {}, {}, {}
    for bk, b in ((hist.get("bookmakers") or {}).items()):
        if not isinstance(b, dict):
            continue
        pr, cut, ls = book_prices(b, cut0, cat)
        books[bk], cuts[bk], ins[bk] = pr, iso(cut), (iso(ls) if ls else None)
        nvs[bk] = novig_book(pr, cat, bo)
        convs[bk] = orientation(pr, nvs[bk], cat)
        looks[bk] = lookup(pr, nvs[bk], convs[bk], cat)
    sq = (looks.get("stake") or {}).get(("moneyline", "result", 0.0, "1"), (None, None))[1]
    rq = (looks.get("pinnacle") or {}).get(("moneyline", "result", 0.0, "1"), (None, None))[1]
    if rq is None:
        rq = (looks.get("bet365") or {}).get(("moneyline", "result", 0.0, "1"), (None, None))[1]
    conflict = sq is not None and rq is not None and abs(sq - rq) > 0.3          # fix (c)
    fav = None
    for bk in ("stake", "pinnacle"):
        q1 = (looks.get(bk) or {}).get(("moneyline", "result", 0.0, "1"), (None, None))[1]
        if q1 is not None:
            fav = round(max(q1, 1 - q1), 4)
            break
    dist, map_ps = series_model(call, bo, team_a) if call else (None, None)
    stats = collections.Counter()
    rows = []
    st = books.get("stake") or {}
    for mid, outs in st.items():
        c = cat[mid]
        typ, per, h = c["marketType"], c["period"], c["handicap"]
        if typ in ("spreads", "spreads-rounds"):
            k = convs["stake"].get((typ, per), 0)
            if not k:
                stats["hcap_unresolved"] += 1
                continue
            stats["hcap_flipped"] += k < 0
            h *= k
        if conflict and typ in TEAM_SIDE:
            stats["conflict_dropped"] += 1
            continue
        fam = family(typ, per)
        nv = nvs["stake"].get((mid, "close"), ({}, None))
        nvo = nvs["stake"].get((mid, "open"), ({}, None))[0]
        slot = int(per[1]) if per.startswith("p") and per[1:2].isdigit() else None
        for oid, r in outs.items():
            if r["oname"] is None:
                continue
            try:
                line, out = ours(typ, h, r["oname"], f1a)
            except (ValueError, IndexError):
                stats["bad_outcome"] += 1
                continue
            row = {"k": "px", "fid": fx["fixtureId"], "mid": mid, "fam": fam, "typ": typ, "per": per, "line": line,
                   "out": out,
                   "st": {"o": r["open"], "t60": r["t60"], "c": r["close"], "nv": _r(nv[0].get(oid)),
                          "nvo": _r(nvo.get(oid)), "m": _r(nv[1]), "n": r["n"], "ct": r["close_t"], "ot": r["open_t"]}}
            for bk in ("pinnacle", "bet365"):
                got = (looks.get(bk) or {}).get((typ, per, h, r["oname"]))
                if got:
                    row[bk[:3]] = {"c": got[0], "nv": _r(got[1])}
            p = None
            if dist is not None and per == "result" and typ in SERIES_MODEL_TYPES:
                p = model_chance(dist, typ, line, out)
            elif map_ps and typ == "moneyline" and fam == "map_winner" and slot and slot <= len(map_ps):
                p = map_ps[slot - 1] if out == "a" else 1 - map_ps[slot - 1]
            if p is not None:
                name, gap, margin, word = rule_for(fam, typ, per, line, out, bo)
                lim = PS.limit_vs_book(p, gap, margin)
                at = bool(lim and r["close"] >= lim - 1e-9)
                row.update(p=_r(p), rule=name, lim=_r(lim), at=at, rate=word if at else "red",
                           ev=_r(p * r["close"] - 1))
            rows.append(row)
            stats["rows"] += 1
    fxrow = {"k": "fx", "fid": fx["fixtureId"], "match_id": match["match_id"], "date": match["date"],
             "tier": match.get("tier"), "event": match.get("event"), "bo": bo, "a": team_a, "b": team_b,
             "start": fx.get("startTime"), "true_start": fx.get("trueStartTime"), "f1": fx.get("participant1Name"),
             "f2": fx.get("participant2Name"), "f1a": f1a, "books": sorted(books), "cut": cuts, "inplay": ins,
             "conflict": conflict, "fav": fav, "logged_at": iso(now),
             "call": ({"p_a": _r(call["prob_a"] if call["match_ref"]["team_a"] == team_a else 1 - call["prob_a"]),
                       "at": call["published_at"], "id": call.get("prediction_id"), "origin": call.get("origin", "live")}
                      if call else None),
             "stats": dict(stats)}
    return fxrow, rows


def _r(x, n=5):
    return None if x is None else round(float(x), n)


def result_row(match, now):
    """The settled result of one match from matches.json: maps won by name, each map's winner in play order."""
    maps = [{"map": m.get("map"), "w": m.get("winner")} for m in match.get("maps") or []]
    return {"k": "res", "match_id": match["match_id"], "winner": match.get("winner"), "a": match["team_a"],
            "b": match["team_b"], "maps": maps, "at": iso(now)}


# --- the run --------------------------------------------------------------------------------------------------------
def run(store, now=None, dry=False, fixtures_file=None, hist_dir=None, data_dir=None, window_days=WINDOW_DAYS,
        opener=None):
    now = now or dt.datetime.now(dt.timezone.utc)
    os.makedirs(store, exist_ok=True)
    state = load_state(store)
    cat = load_catalogue(store)
    rep = collections.Counter()
    stop = None        # why the metered call was skipped (the free calls still run)
    halt = None        # OddsPapi refused everything (quota exhausted): no call at all
    # 1. fixtures: a saved file (dry run) or one metered call
    if fixtures_file:
        with gzip.open(fixtures_file, "rt", encoding="utf-8") as f:
            got = json.load(f)
        fixtures = got.get("data") if isinstance(got, dict) else got
    else:
        frm, to = now - dt.timedelta(days=window_days), now
        try:
            stc, data = metered(state, store, "fixtures", {"sportId": SPORT_ID, "from": iso(frm), "to": iso(to)},
                                now, dry=dry, opener=opener)
            rep["metered"] += 1
            fixtures = data if (stc == 200 and isinstance(data, list)) else []
            if stc == 200:
                p = _p(store, "fixtures", now.strftime("%Y-%m-%d") + ".json.gz")
                os.makedirs(os.path.dirname(p), exist_ok=True)
                with gzip.open(p, "wt", encoding="utf-8") as f:
                    json.dump({"_status": stc, "from": iso(frm), "to": iso(to), "data": data}, f)
        except Stop as e:
            stop, fixtures = str(e), []
            if "REQUEST_LIMIT_EXCEEDED" in stop:
                halt = stop
    # keep unfinished fixtures of ours for the next run (a missed day does not lose them)
    pending = state.get("pending") or {}
    seen = {f["fixtureId"]: f for f in fixtures if isinstance(f, dict) and ID_RE.match(str(f.get("fixtureId") or ""))}
    for fid, f in pending.items():
        seen.setdefault(fid, f)
    matches, aliases, lines = load_ours(data_dir)
    resolve = Resolver(matches, aliases)
    calls = calls_index(lines)
    done = state.setdefault("done", {})
    pairs = match_fixtures(list(seen.values()), matches, resolve,
                           since=(now - dt.timedelta(days=40)).date().isoformat())
    rep["fixtures"], rep["ours"] = len(seen), len(pairs)
    new_pending = {}
    for f, m, f1a_team in pairs:
        fid = f["fixtureId"]
        if fid in done:
            continue
        if not finished(f, now):
            new_pending[fid] = f
            continue
        if halt and not hist_dir:
            new_pending[fid] = f
            continue
        start = ts(f["startTime"])
        if f.get("trueStartTime"):
            start = min(start, ts(f["trueStartTime"]))
        # 3. the free historical odds (or the saved file)
        if hist_dir:
            fn = os.path.join(hist_dir, fid + ".json.gz")
            if not os.path.exists(fn):
                rep["no_hist_file"] += 1
                continue
            with gzip.open(fn, "rt", encoding="utf-8") as fh:
                got = json.load(fh)
            stc, hist = got.get("_status"), got.get("data")
        else:
            t0 = time.time()
            try:
                stc, hist = get("historical-odds", {"fixtureId": fid, "bookmakers": BOOKS}, opener=opener)
            except Stop as e:
                halt = stop = str(e)
                new_pending[fid] = f
                continue
            rep["hist_calls"] += 1
            if stc == 200 and not dry:
                rp = _p(store, "raw", start.strftime("%Y-%m"), fid + ".json.gz")
                os.makedirs(os.path.dirname(rp), exist_ok=True)
                with gzip.open(rp, "wt", encoding="utf-8") as fh:
                    json.dump({"_status": stc, "data": hist}, fh)
            time.sleep(max(0.0, HIST_GAP_S - (time.time() - t0)))
        if stc != 200 or not isinstance(hist, dict):
            rep[f"hist_status_{stc}"] += 1
            if stc in (None, 429) or (isinstance(stc, int) and stc >= 500):
                new_pending[fid] = f          # try again next run
            continue
        call = call_before(calls, m, start)
        fxrow, rows = build_rows(f, m, f1a_team, hist, cat, call, now)
        append_gz(_p(store, "log", start.strftime("%Y-%m") + ".jsonl.gz"), [fxrow] + rows)
        done[fid] = {"at": iso(now), "match_id": m["match_id"], "start": f["startTime"]}
        rep["logged"] += 1
        rep["rows"] += len(rows)
        rep["with_call"] += call is not None
        spot = [r for r in rows if r.get("rule") == "under25"]
        rep["spot_rows"] += len(spot)
        rep["spot_plays"] += sum(1 for r in spot if r["at"])
    # 5. settle: results for logged matches that have none
    settled = {r["match_id"] for r in _results(store)}
    by_id = {m["match_id"]: m for m in matches}
    res = [result_row(by_id[v["match_id"]], now) for v in done.values()
           if v["match_id"] not in settled and v["match_id"] in by_id and by_id[v["match_id"]].get("maps")]
    if res:
        with open(_p(store, "results.jsonl"), "a", encoding="utf-8") as fo:
            for r in res:
                fo.write(json.dumps(r, separators=(",", ":"), ensure_ascii=False) + "\n")
    rep["settled"] = len(res)
    cutoff = iso(now - dt.timedelta(days=DONE_KEEP_DAYS))
    state["done"] = {k: v for k, v in done.items() if v["at"] >= cutoff}
    state["pending"] = new_pending
    state["last_run"] = {"at": iso(now), "report": dict(rep), "stop": stop, "dry": dry}
    if not dry or fixtures_file:
        save_state(store, state)
        write_summary(store, now)
    month = now.strftime("%Y-%m")
    print(f"oddslog {iso(now)}: {dict(rep)}; metered this month {state.get('metered', {}).get(month, 0)}/"
          f"{MONTHLY_CAP}" + (f"; stopped: {stop}" if stop else ""))
    return rep, stop


def _results(store):
    p = _p(store, "results.jsonl")
    if not os.path.exists(p):
        return []
    with open(p, encoding="utf-8") as f:
        return [json.loads(x) for x in f if x.strip()]


# --- the report -----------------------------------------------------------------------------------------------------
def load_log(store, since=None):
    fx, px = {}, []
    for fn in sorted(glob.glob(_p(store, "log", "*.jsonl.gz"))):
        for r in read_gz_lines(fn):
            if r.get("k") == "fx":
                fx[r["fid"]] = r
            elif r.get("k") == "px":
                px.append(r)
    if since:
        fx = {k: v for k, v in fx.items() if (v.get("start") or "") >= since}
        px = [r for r in px if r["fid"] in fx]
    return fx, px


def won(row, fxr, res):
    """1 / 0 / None (push, void or no result data) for one px row."""
    if not res:
        return None
    a, b = fxr["a"], fxr["b"]
    maps = res.get("maps") or []
    x = sum(1 for m in maps if m.get("w") == a)
    y = sum(1 for m in maps if m.get("w") == b)
    typ, per = row["typ"], row["per"]
    if per == "result" and typ in SERIES_MODEL_TYPES:
        return settle(typ, row["line"], row["out"], x, y)
    if typ == "moneyline" and row["fam"] == "map_winner" and per[1:].isdigit():
        k = int(per[1:])
        if k > len(maps) or maps[k - 1].get("w") not in (a, b):
            return None
        return 1 if (maps[k - 1]["w"] == a) == (row["out"] == "a") else 0
    return None   # round markets: no round scores in matches.json


def _ci(by_fx, n_boot=2000, seed=17):
    """90% bootstrap interval of return per $1, resampling whole fixtures. by_fx: [(profit sum, plays)]."""
    if len(by_fx) < 2:
        return None, None
    rng = random.Random(seed)
    out = []
    for _ in range(n_boot):
        s = [by_fx[rng.randrange(len(by_fx))] for _ in by_fx]
        n = sum(x[1] for x in s)
        out.append(sum(x[0] for x in s) / n if n else 0.0)
    out.sort()
    return out[int(0.05 * n_boot)], out[int(0.95 * n_boot) - 1]


def record(plays):
    """{n, w, l, roi, lo, hi, fixtures} for [(fid, won, price)]."""
    plays = [p for p in plays if p[1] is not None]
    if not plays:
        return None
    by = collections.defaultdict(lambda: [0.0, 0])
    for fid, w, price in plays:
        by[fid][0] += price * w - 1
        by[fid][1] += 1
    w = sum(p[1] for p in plays)
    roi = sum(price * x - 1 for _, x, price in plays) / len(plays)
    lo, hi = _ci([tuple(v) for v in by.values()])
    return {"n": len(plays), "w": w, "l": len(plays) - w, "roi": roi, "lo": lo, "hi": hi, "fixtures": len(by),
            "price": sum(p[2] for p in plays) / len(plays)}


def _fmt(rec):
    if not rec:
        return "no settled plays yet"
    ci = f" [{rec['lo'] * 100:+.1f}, {rec['hi'] * 100:+.1f}]" if rec["lo"] is not None else ""
    return (f"{rec['n']:4d} plays ({rec['fixtures']} fx)  {rec['w']}-{rec['l']}  avg price {rec['price']:.2f}  "
            f"return per $1 {rec['roi'] * 100:+.1f}%{ci}")


Z90 = 1.645                          # the 90% interval used everywhere on this page and in the backtest doc
SERIES_POINTS = 120                  # running-record points kept in summary.json (thinned by stride)
LAST_PLAYS = 15                      # the most recent spot plays listed in summary.json
MIN_CLUSTER_N = 30                   # under this many forward plays the spread is borrowed from the backtest
# the backtest the forward log is testing (docs/research/props-stake-backtest-2026-11-10.md, "Plays at a gap", total maps
# T=6, BO3 under 2.5). Fractions per $1; the interval is the doc's 90% bootstrap; se is read back from it.
BACKTEST = {"doc": "props-stake-backtest-2026-11-10", "date": "2026-11-10", "n": 352, "fixtures": 338, "roi": 0.132,
            "lo": 0.043, "hi": 0.217, "holdout_roi": 0.08, "holdout_lo": -0.071, "holdout_hi": 0.235,
            "se": (0.217 - 0.043) / (2 * Z90), "rating": "Monitor"}
# the doc's rating of every market at Stake (its "Limits and colours" table); anything not listed is Pass
VERDICT = {"total_maps": "Pass (other lines; the BO3 under 2.5 spot is Monitor)",
           "rounds_hcap": "Pass (an underdog's opening round handicap is Monitor, small; prices only so far)",
           "map_hcap": "Pass", "winner": "Pass", "map_winner": "Pass", "correct_score": "Pass", "win_margin": "Pass",
           "rounds_total": "Pass", "series_rounds": "Pass", "team_total": "Pass", "overtime": "Pass", "pistol": "Pass"}


def cluster_se(by_fx, roi):
    """Standard error of a mean return per $1 when plays within a fixture move together: sqrt(sum over fixtures of
    (profit_f - roi x plays_f)^2 x G/(G-1)) / N. by_fx: [(profit sum, plays)]. None under 2 fixtures."""
    g, n = len(by_fx), sum(x[1] for x in by_fx)
    if g < 2 or not n:
        return None
    return math.sqrt(sum((p - roi * k) ** 2 for p, k in by_fx) * g / (g - 1)) / n


def forward_se(n, se, bt=BACKTEST):
    """The forward spread to use: the measured one from MIN_CLUSTER_N plays, else the backtest's per-play spread over
    sqrt(n) (a handful of plays says nothing about the spread). None with no plays."""
    if n >= MIN_CLUSTER_N and se:
        return se
    return bt["se"] * math.sqrt(bt["n"] / n) if n else None


def combine(n, roi, se, bt=BACKTEST):
    """The backtest and the forward plays as one running total: {n, roi, se, lo, hi, fwd_weight}. The two samples are
    independent, so the SE of their combined sum adds in quadrature; fwd_weight is the forward share of the
    information (inverse variance)."""
    b_n, b_roi, b_se = bt["n"], bt["roi"], bt["se"]
    f_se = forward_se(n, se, bt)
    if not n or f_se is None:
        N, r, sd, w = b_n, b_roi, b_se, 0.0
    else:
        N = b_n + n
        r = (b_n * b_roi + n * roi) / N
        sd = math.sqrt((b_n * b_se) ** 2 + (n * f_se) ** 2) / N
        w = (1 / f_se ** 2) / (1 / f_se ** 2 + 1 / b_se ** 2)
    return {"n": N, "roi": r, "se": sd, "lo": r - Z90 * sd, "hi": r + Z90 * sd, "fwd_weight": w}


def plays_to_clear(n, roi, se):
    """How many MORE plays until a 90% interval around `roi` (SE `se` at n plays, falling as 1/sqrt(n)) excludes zero if
    the return stays where it is: 0 when it already does, None when the return is at or under zero or unknown."""
    if roi is None or se is None or n <= 0 or roi <= 0:
        return None
    return max(0, math.ceil(n * (Z90 * se / roi) ** 2 - n))


def evidence_label(c):
    """weak / building / strong / against, read off the combined interval and how much of it the forward plays carry:
    the interval holds zero -> weak; it clears zero but the backtest (its rule was picked in-sample) still carries most
    of the information -> building; it clears zero and the forward plays carry half or more -> strong; entirely under
    zero -> against. No play count is a threshold."""
    if c["hi"] < 0:
        return "against"
    if c["lo"] <= 0:
        return "weak"
    return "strong" if c["fwd_weight"] >= 0.5 else "building"


def _spot_plays(fx, px, res):
    """The spot's plays at or above the limit, oldest first: dicts with fid, start, won (1 / 0 / None), price, lim."""
    out = []
    for r in px:
        if r.get("rule") != "under25" or not r.get("at"):
            continue
        f = fx[r["fid"]]
        out.append({"fid": r["fid"], "start": f.get("start") or "", "won": won(r, f, res.get(f["match_id"])),
                    "price": r["st"]["c"], "lim": r.get("lim"), "a": f["a"], "b": f["b"]})
    out.sort(key=lambda x: (x["start"], x["fid"]))
    return out


def _running(plays):
    """[(settled plays, roi, se)] after each settled play (oldest first), thinned to SERIES_POINTS."""
    by, pts = collections.OrderedDict(), []
    for k, p in enumerate((p for p in plays if p["won"] is not None), 1):
        v = by.setdefault(p["fid"], [0.0, 0])
        v[0] += p["price"] * p["won"] - 1
        v[1] += 1
        roi = sum(x[0] for x in by.values()) / k
        pts.append((k, roi, cluster_se([tuple(x) for x in by.values()], roi)))
    if len(pts) > SERIES_POINTS:
        step = len(pts) / SERIES_POINTS
        pts = [pts[int(i * step)] for i in range(SERIES_POINTS - 1)] + [pts[-1]]
    return pts


def _rec_out(rec):
    if not rec:
        return None
    return {"n": rec["n"], "w": rec["w"], "l": rec["l"], "roi": _r(rec["roi"]), "lo": _r(rec["lo"]),
            "hi": _r(rec["hi"]), "fixtures": rec["fixtures"], "price": _r(rec["price"], 3)}


def summary(store, now=None):
    """The aggregate summary of the forward log (SUMMARY in the docstring); pure over the store's files."""
    now = now or dt.datetime.now(dt.timezone.utc)
    fx, px = load_log(store)
    res = {r["match_id"]: r for r in _results(store)}
    state = load_state(store)

    def outcome(r):
        return won(r, fx[r["fid"]], res.get(fx[r["fid"]]["match_id"]))
    plays = _spot_plays(fx, px, res)
    settled = [p for p in plays if p["won"] is not None]
    rec = record([(p["fid"], p["won"], p["price"]) for p in settled])
    by = collections.defaultdict(lambda: [0.0, 0])
    for p in settled:
        by[p["fid"]][0] += p["price"] * p["won"] - 1
        by[p["fid"]][1] += 1
    n = rec["n"] if rec else 0
    roi = rec["roi"] if rec else None
    f_se = forward_se(n, cluster_se([tuple(v) for v in by.values()], roi) if rec else None)
    comb = combine(n, roi, f_se)
    months = []
    for m in sorted({p["start"][:7] for p in settled}):
        months.append(dict(_rec_out(record([(p["fid"], p["won"], p["price"]) for p in settled
                                            if p["start"][:7] == m])), m=m))
    spot_rows = [r for r in px if r.get("rule") == "under25"]
    every = record([(r["fid"], outcome(r), r["st"]["c"]) for r in spot_rows])
    rate = None                                                   # plays a day, once a week of them exists
    if settled:
        days = max(1.0, (now - ts(settled[0]["start"])).total_seconds() / 86400)
        rate = n / days if days >= 7 else None
    sigma = BACKTEST["se"] * math.sqrt(BACKTEST["n"])             # per-play spread of a return, from the backtest
    need_ref = math.ceil((Z90 * sigma / BACKTEST["holdout_roi"]) ** 2)
    need_fwd = plays_to_clear(n, roi, f_se) if n >= MIN_CLUSTER_N else None   # too few plays to say
    series = []
    for k, r, s in _running(plays):
        c = combine(k, r, s)
        series.append({"n": c["n"], "roi": _r(c["roi"]), "lo": _r(c["lo"]), "hi": _r(c["hi"])})
    fams = collections.defaultdict(list)
    for r in px:
        if r.get("rule") != "under25":
            fams[r["fam"]].append(r)
    markets = []
    for fam in sorted(fams):
        rows = fams[fam]
        rr = record([(r["fid"], outcome(r), r["st"]["c"]) for r in rows if r.get("at")])
        markets.append({"fam": fam, "label": FAM_LABEL.get(fam, fam), "rows": len(rows),
                        "priced_only": all(r.get("p") is None for r in rows), "plays": _rec_out(rr),
                        "verdict": VERDICT.get(fam, "Pass")})
    month = now.strftime("%Y-%m")
    last = state.get("last_run") or {}
    return {
        "v": 1, "at": iso(now),
        "backtest": dict(BACKTEST, se=_r(BACKTEST["se"])),
        "spot": {"label": "BO3 under 2.5 maps at Stake", "rating": BACKTEST["rating"], "logged": len(spot_rows),
                 "plays": len(plays), "open": len(plays) - len(settled), "record": _rec_out(rec), "se": _r(f_se),
                 "months": months, "every": _rec_out(every), "per_day": _r(rate, 3), "series": series,
                 "last": [{"d": p["start"][:10], "m": f"{p['a']} vs {p['b']}", "price": p["price"], "lim": p["lim"],
                           "res": {1: "won", 0: "lost", None: "open"}[p["won"]]} for p in plays[-LAST_PLAYS:]][::-1]},
        "combined": {"n": comb["n"], "roi": _r(comb["roi"]), "lo": _r(comb["lo"]), "hi": _r(comb["hi"]),
                     "fwd_weight": _r(comb["fwd_weight"], 3), "label": evidence_label(comb),
                     "more_plays": plays_to_clear(comb["n"], comb["roi"], comb["se"]), "forward_more_plays": need_fwd,
                     "reference_plays": need_ref, "reference_roi": BACKTEST["holdout_roi"],
                     "reference_days": _r(need_ref / rate, 1) if rate else None,
                     "forward_days": _r(need_fwd / rate, 1) if rate and need_fwd is not None else None},
        "markets": markets,
        "health": {"last_run": last.get("at"), "last_report": last.get("report"), "stop": last.get("stop"),
                   "matches": len(fx), "settled": sum(1 for f in fx.values() if f["match_id"] in res),
                   "first_match": min((f.get("start") or "" for f in fx.values()), default="")[:10] or None,
                   "month": month, "metered": (state.get("metered") or {}).get(month, 0), "cap": MONTHLY_CAP},
    }


def write_summary(store, now=None):
    """Rebuild summary.json in the store (atomic). Never raises: a failure is one log line and the run stands."""
    try:
        doc = summary(store, now)
        _write_json(_p(store, "summary.json"), doc)
        print(f"oddslog summary: {os.path.getsize(_p(store, 'summary.json'))} bytes, spot plays "
              f"{doc['spot']['plays']}, evidence {doc['combined']['label']}")
        return doc
    except Exception as e:  # noqa: BLE001
        print(f"oddslog summary: skipped ({type(e).__name__})", file=sys.stderr)
        return None


FAM_LABEL = {"winner": "Series winner", "map_winner": "Map winner", "total_maps": "Total maps (over 2.5, BO5)",
             "map_hcap": "Map handicap", "correct_score": "Correct score", "win_margin": "Winning margin",
             "pistol": "Pistol round winner", "rounds_hcap": "Round handicap", "rounds_total": "Round totals",
             "series_rounds": "Series total rounds", "team_total": "Round team totals", "overtime": "Overtime"}


def report(store, since=None, out=sys.stdout):
    fx, px = load_log(store, since)
    res = {r["match_id"]: r for r in _results(store)}
    print(f"FORWARD LOG ({store}): {len(fx)} fixtures, {len(px)} price rows, {sum(1 for f in fx.values() if f['match_id'] in res)} "
          f"with a result; rows with a model chance {sum(1 for r in px if r.get('p') is not None)}", file=out)
    spot = [r for r in px if r.get("rule") == "under25"]
    plays = [r for r in spot if r.get("at")]
    print("\nBO3 UNDER 2.5 (the spot: Stake close >= 1 / ((p - 0.06) x 1.082); rated Monitor, never Green yet)", file=out)
    print(f"  logged BO3s with Stake's under and our chance: {len(spot)}; at or above the limit: {len(plays)}", file=out)

    def trip(rows):
        return [(r["fid"], won(r, fx[r["fid"]], res.get(fx[r["fid"]]["match_id"])), r["st"]["c"]) for r in rows]
    allr = record(trip(plays))
    print(f"  all plays           {_fmt(allr)}", file=out)
    close = [r for r in plays if (fx[r["fid"]].get("fav") or 1) < 0.60]
    print(f"  close match (<60%)  {_fmt(record(trip(close)))}", file=out)
    every = record(trip(spot))
    print(f"  every logged under  {_fmt(every)}  (rated or not: is Stake's under price fair?)", file=out)
    by_m = collections.defaultdict(list)
    for r in plays:
        by_m[(fx[r["fid"]].get("start") or "")[:7]].append(r)
    for mth in sorted(by_m):
        print(f"    {mth}            {_fmt(record(trip(by_m[mth])))}", file=out)
    sm = summary(store)
    c, sp = sm["combined"], sm["spot"]
    print(f"  evidence so far: {c['label']}. Backtest {BACKTEST['n']} plays {BACKTEST['roi'] * 100:+.1f}% + forward "
          f"{(allr or {}).get('n', 0)} plays = {c['n']} plays {c['roi'] * 100:+.1f}% "
          f"[{c['lo'] * 100:+.1f}, {c['hi'] * 100:+.1f}] (forward plays carry {c['fwd_weight'] * 100:.0f}% of it)", file=out)
    print("  plays still needed for the interval to exclude zero at the return seen: combined "
          + ("none" if c["more_plays"] == 0 else "unknown" if c["more_plays"] is None else f"~{c['more_plays']}")
          + "; forward plays alone "
          + ("too early to say" if c["forward_more_plays"] is None else f"~{c['forward_more_plays']}")
          + f"; at the backtest holdout's {BACKTEST['holdout_roi'] * 100:+.0f}%, ~{c['reference_plays']} forward plays"
          + (f" (~{c['reference_days']:.0f} days at {sp['per_day']:.2f} a day)" if c["reference_days"] else "")
          + ". Judge by outcome minus price, not CLV against Pinnacle (it also under-prices sweeps).", file=out)
    print("\nOTHER MARKETS (plays at or above each rule's limit; the backtest rates all of these Pass at Stake)", file=out)
    fams = collections.defaultdict(list)
    for r in px:
        if r.get("p") is None or r.get("rule") == "under25":
            continue
        fams[r["fam"]].append(r)
    for fam in sorted(fams):
        rows = fams[fam]
        at = [r for r in rows if r.get("at")]
        print(f"  {FAM_LABEL.get(fam, fam):<26} rows {len(rows):5d}  {_fmt(record(trip(at)))}", file=out)
    priced_only = collections.Counter(r["fam"] for r in px if r.get("p") is None)
    if priced_only:
        print("  logged with prices only (no model chance or no result data): "
              + ", ".join(f"{k} {v}" for k, v in sorted(priced_only.items())), file=out)
    return {"spot": allr, "close": record(trip(close)), "every": every}


# --- main ------------------------------------------------------------------------------------------------------------
def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("ONE RUN")[0].strip(),
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="one daily pass")
    r.add_argument("--store", default=STORE)
    r.add_argument("--dry-run", action="store_true", help="no metered call (with --fixtures-file / --hist-dir: no "
                   "network at all)")
    r.add_argument("--fixtures-file", help="a saved /fixtures response (gzip JSON) instead of the metered call")
    r.add_argument("--hist-dir", help="a folder of saved historical-odds responses instead of the free calls")
    r.add_argument("--data-dir", help="read matches.json / team_aliases.json from this folder instead of Neon")
    r.add_argument("--now", help="the run's time (ISO), for a dry run on saved data")
    r.add_argument("--window-days", type=float, default=WINDOW_DAYS)
    p = sub.add_parser("report", help="the forward record")
    p.add_argument("--store", default=STORE)
    p.add_argument("--since")
    b = sub.add_parser("budget", help="the plan's request count (unmetered) and our counter")
    b.add_argument("--store", default=STORE)
    sm = sub.add_parser("summary", help="rebuild summary.json (aggregates only) for the beta Odds log page")
    sm.add_argument("--store", default=STORE)
    sm.add_argument("--print", action="store_true", dest="show", help="print it, write nothing")
    c = sub.add_parser("catalogue", help="the market catalogue into the store")
    c.add_argument("--store", default=STORE)
    c.add_argument("--from", dest="src", help="a saved /v4/markets JSON list")
    c.add_argument("--fetch", action="store_true", help="one metered /v4/markets call")
    a = ap.parse_args(argv)
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    try:
        if a.cmd == "run":
            now = ts(a.now) if a.now else None
            if a.window_days >= 10:
                ap.error("--window-days must be under 10 (OddsPapi's limit)")
            _, stop = run(a.store, now=now, dry=a.dry_run, fixtures_file=a.fixtures_file, hist_dir=a.hist_dir,
                          data_dir=a.data_dir, window_days=a.window_days)
            return 0 if not stop or "monthly cap" in stop or "dry run" in stop else 1
        if a.cmd == "report":
            report(a.store, a.since)
            return 0
        if a.cmd == "summary":
            if a.show:
                print(json.dumps(summary(a.store), indent=1))
            else:
                write_summary(a.store)
            return 0
        if a.cmd == "budget":
            st = load_state(a.store)
            month = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m")
            acct = account()
            print(f"our metered calls {month}: {st.get('metered', {}).get(month, 0)} of {MONTHLY_CAP}; plan: "
                  + (f"{acct[0]} of {acct[1]} requests used (reserve {RESERVE})" if acct else "unreadable"))
            return 0
        if a.cmd == "catalogue":
            if a.src:
                with open(a.src, encoding="utf-8") as f:
                    cat = json.load(f)
            elif a.fetch:
                st = load_state(a.store)
                stc, cat = metered(st, a.store, "markets", {"sportId": SPORT_ID}, dt.datetime.now(dt.timezone.utc))
                if stc != 200 or not isinstance(cat, list):
                    raise Stop(f"/v4/markets answered {stc}")
            else:
                ap.error("catalogue needs --from FILE or --fetch")
            keep = trim_catalogue(cat)
            _write_json(_p(a.store, "markets17.json"), keep)
            print(f"catalogue: {len(keep)} of {len(cat)} markets kept in {_p(a.store, 'markets17.json')}")
            return 0
    except Stop as e:
        print(f"oddslog: stopped: {e}", file=sys.stderr)
        return 1
    return 2


if __name__ == "__main__":
    sys.exit(main())
