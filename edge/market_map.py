#!/usr/bin/env python3
"""
market_map.py -- map Polymarket CS2 markets to Faceoff matches (Live Edge plan, Sub-prompt B;
docs/live-edge/b-market-mapping.md). Backend only: nothing reaches the site.

WHAT IS MAPPED: every upcoming tracked match in the bundle (both teams known, not finished,
starting within HORIZON_DAYS) gets either its Polymarket markets (the series winner, and each
map's winner) or a stated reason why not. Rows go to the Neon table market_map (migration
0005) as deltas; the prediction ledger is never touched.

THE RULE (never a guess; version 2): a Polymarket event is this match only when all hold:
  1. both teams resolve to this match's two teams (as a pair; order recorded per market),
  2. the same best-of,
  3. starts within TIME_TOLERANCE of each other (Faceoff's start when it has one, else its day),
  4. the tournament: with both start times known and within TIME_TOLERANCE, the pair and best-of
     are enough (a pair cannot play two series within 6 h; Polymarket names events its own way:
     "ESL Pro League Stage 1" is ESL Pro League Season 23), and only a qualifier against a main
     event is refused. With a start missing (Faceoff has only the day), the tournament must agree
     (every significant word of Faceoff's event name is in Polymarket's; a qualifier is not its
     main event).
One event: mapped. Several: ambiguous (not mapped). None: a reason code (REASONS).
A team name resolves only to a single Faceoff team: normalised (norm), through Faceoff's own
alias and page-redirect tables, or OVERRIDES; a name that could mean two teams resolves to none.

LIQUIDITY is recorded, never judged: the report shows each side's best bid / ask, spread, depth
and fee-adjusted ask; LIQUIDITY_FLOOR is the owner's to set (engine work). Prices are not stored.

USAGE (repo root):
  python edge/market_map.py --dry-run        map and print the coverage report; write nothing
  python edge/market_map.py [--report PATH]  ... and write the delta to market_map
  options: --bundle PATH (default viewer/data-bundle.json), --now ISO (default now, UTC)
Request budget: polymarket.py (about 2 to 4 requests a pass). Stdlib only (+ psycopg to write).
"""
import argparse
import hashlib
import json
import os
import re
import sys
import unicodedata
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402,F401  (puts every code folder on sys.path)

import collect_liquipedia as C  # noqa: E402
import ledger_contract as LC  # noqa: E402
import polymarket as PM  # noqa: E402

RULE_VERSION = 2              # bump when the matching rule changes (stored on every row)
HORIZON_DAYS = 14             # map matches starting within this many days
PAST_HOURS = 6                # ...or that started this recently and are not finished
TIME_TOLERANCE = timedelta(hours=6)
LIQUIDITY_FLOOR = None        # TBD by the owner: spread and depth a market needs to count as liquid
BUNDLE = os.path.join(paths.VIEWER, "data-bundle.json")

# Polymarket team name -> Faceoff team, for names the rules cannot resolve. Owner-approved only:
# add a line when the report lists an unresolved name and the right team is certain.
OVERRIDES = {}

REASONS = {
    "no_market": "no Polymarket event for this pair",
    "time_mismatch": "an event for this pair starts more than 6 h apart",
    "format_mismatch": "an event for this pair has another best-of",
    "tournament_mismatch": "an event for this pair is in another tournament (or a qualifier vs a main event)",
    "ambiguous": "more than one Polymarket event passes every check",
    "no_series_market": "the event has no series-winner market",
    "no_map_market": "the event has no market for this map (yet)",
    "several_markets": "more than one market claims the same thing (series or map)",
    "no_orientation": "the market's outcomes do not name this match's two teams",
}
_STRIP_TAIL = ("esports", "esport", "gaming", "club", "team", "gg")
_GENERIC = {"group", "stage", "playoffs", "playoff", "season", "regular", "round", "rounds", "the", "of",
            "main", "event", "finals", "final", "a", "b", "c", "d", "e", "f", "2024", "2025", "2026", "2027"}
_SYNONYMS = (("intel extreme masters", "iem"),)
_TITLE = re.compile(r"\((?:BO|Bo|bo)(\d)\)\s*-\s*(.+)$")
_MAPN = re.compile(r"^Map (\d) Winner$")


def norm(name):
    """A team name as the rules compare it: accents and punctuation gone, lower case, a leading
    "team" and trailing "esports" / "gaming" / "club" / "team" / "gg" dropped (never "academy")."""
    s = unicodedata.normalize("NFKD", name or "").encode("ascii", "ignore").decode().lower().replace("&", " and ")
    words = re.findall(r"[a-z0-9]+", s)
    if len(words) > 1 and words[0] == "team":
        words = words[1:]
    while len(words) > 1 and words[-1] in _STRIP_TAIL:
        words = words[:-1]
    return "".join(words)


def _words(name):
    s = " " + unicodedata.normalize("NFKD", name or "").encode("ascii", "ignore").decode().lower() + " "
    for a, b in _SYNONYMS:
        s = s.replace(f" {a} ", f" {b} ")
    return set(re.findall(r"[a-z0-9]+", s))


_QUALIFIER = {"qualifier", "qualifiers", "qualification"}


def same_stage(pm_tour, faceoff_event):
    """Both or neither are a qualifier (a qualifier is not its main event)."""
    return bool(_QUALIFIER & _words(faceoff_event)) == bool(_QUALIFIER & _words(pm_tour))


def tournament_agrees(pm_tour, faceoff_event):
    """Every significant word of Faceoff's event name appears in Polymarket's tournament text,
    and same_stage."""
    want, got = _words(faceoff_event) - _GENERIC, _words(pm_tour)
    return bool(want) and want <= got and same_stage(pm_tour, faceoff_event)


class Teams:
    """Polymarket name -> the one Faceoff team it can mean, or None."""

    def __init__(self, faceoff_names, aliases=None, redirects=None, overrides=None):
        self.by = {}
        names = set(faceoff_names)

        def add(key, team):
            if key:
                self.by.setdefault(key, set()).add(team)
        for n in names:
            add(norm(n), n)
        for src, dst in (redirects or {}).items():       # a renamed team's other page name
            if dst in names:
                add(norm(src), dst)
        for code, page in (aliases or {}).items():         # Liquipedia team-template codes ("navi")
            if page in names:
                add(norm(code), page)
        self.overrides = {norm(k): v for k, v in (overrides or {}).items()}

    def resolve(self, pm_name):
        k = norm(pm_name)
        if k in self.overrides:
            return self.overrides[k]
        got = self.by.get(k) or set()
        return next(iter(got)) if len(got) == 1 else None


def _ts(s):
    """An aware datetime from ISO 8601, "Z", or Postgres-style "2026-10-26 15:00:00+00"; None if unreadable."""
    s = (s or "").strip().replace(" ", "T")
    if not s:
        return None
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    if re.search(r"[+-]\d{2}$", s):
        s += ":00"
    try:
        t = datetime.fromisoformat(s)
    except ValueError:
        return None
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)


def _pm_start(ev):
    """A Polymarket event's scheduled start: its startTime, else a market's game start."""
    for s in [ev.get("startTime")] + [m.get(k) for m in ev.get("markets") or [] for k in ("gameStartTime", "eventStartTime")]:
        t = _ts(s)
        if t:
            return t.astimezone(timezone.utc)
    return None


def rules(description):
    """Resolution flags read from a market's rules text (the standard CS2 template, 2026-10)."""
    out = {"cancel_or_tie": None, "walkover_before_start": None, "forfeit_mid_match": None, "postpone_days": None}
    for s in re.split(r"(?<=\.)\s+|\n+", description or ""):
        low = s.lower()
        if ("cancel" in low or "tie" in low) and "50-50" in low and "postponed" not in low:
            out["cancel_or_tie"] = "50-50"
        if ("walkover" in low or "withdraws before the start" in low) and "50-50" in low:
            out["walkover_before_start"] = "50-50"
        if "begins but is not completed" in low and "resolve to the team who wins" in low:
            out["forfeit_mid_match"] = "winner"
    m = re.search(r"\((\d+) calendar days", description or "")
    out["postpone_days"] = int(m.group(1)) if m else None
    return out


def _hash(row):
    keep = {k: v for k, v in row.items() if k not in ("content_hash",)}
    return hashlib.sha256(json.dumps(keep, sort_keys=True, default=str).encode("utf-8")).hexdigest()


def _faceoff_start(m):
    t = _ts(m.get("when"))
    return t.astimezone(timezone.utc) if t else None


def in_scope(bundle, now):
    """[(match_key, event, match)] the pass maps: tracked, both teams known, not finished, starting
    within HORIZON_DAYS (or started within PAST_HOURS)."""
    lo, hi = now - timedelta(hours=PAST_HOURS), now + timedelta(days=HORIZON_DAYS)
    out = []
    for key, e, m in LC.bundle_match_keys(bundle["data"]["events"]):
        if m.get("finished"):
            continue
        start = _faceoff_start(m)
        if start is not None:
            ok = lo <= start <= hi
        else:
            ok = m.get("day") and lo.date().isoformat() <= m["day"] <= hi.date().isoformat()
        if ok:
            out.append((key, e, m))
    return out


def _check(e, m, pm_bo, pm_tour, pm_start):
    """The first of checks 2 to 4 this Polymarket event fails for this match, or None."""
    bo = m.get("bo")
    if bo and pm_bo and bo != pm_bo:
        return "format_mismatch"
    start = _faceoff_start(m)
    if start and pm_start:
        if abs(start - pm_start) > TIME_TOLERANCE:
            return "time_mismatch"
        # both times known and agreeing: the pair and best-of are enough; names differ by source
        return None if same_stage(pm_tour, e["name"]) else "tournament_mismatch"
    if pm_start and m.get("day") and abs((pm_start.date() - datetime.fromisoformat(m["day"]).date()).days) > 1:
        return "time_mismatch"
    if not tournament_agrees(pm_tour, e["name"]):
        return "tournament_mismatch"
    return None


def _orient(market, teams, t1, t2):
    """(outcome index of t1, outcome index of t2, outcomes, tokens) or None."""
    try:
        outs, toks = json.loads(market.get("outcomes") or "[]"), json.loads(market.get("clobTokenIds") or "[]")
    except ValueError:
        return None
    if len(outs) != 2 or len(toks) != 2:
        return None
    who = [teams.resolve(o) for o in outs]
    if sorted(who, key=str) != sorted([t1, t2], key=str):
        return None
    return who.index(t1), who.index(t2), outs, toks


def _near_tracked(p, scope, pair):
    """Whether the report counts a Polymarket event as one of a tracked tournament's, the way rule
    version 2 matches: its tournament text agrees with a tracked event's name (the check used when
    a start is missing), or it starts within TIME_TOLERANCE of an in-scope match and names that
    match's two teams (`pair`) or, for an event with a name no rule resolves, one of them
    (Polymarket's own event names need not agree). Report only: the mapping itself is _check."""
    if any(tournament_agrees(p["tour"], e["name"]) for _, e, _ in scope):
        return True
    if p["start"] is None:
        return False
    named = {r for r in p["res"] if r}
    for _, e, m in scope:
        start = _faceoff_start(m)
        teams = {m["t1"], m["t2"]}
        if start and abs(start - p["start"]) <= TIME_TOLERANCE and (named == teams if pair else named & teams):
            return True
    return False


def plan(bundle, events, now, teams):
    """-> (rows for market_map, report facts). Pure: no request, no database."""
    pm = []
    for ev in events:
        t = _TITLE.search(ev.get("title") or "")
        names = [x.get("name") for x in ev.get("teams") or [] if x.get("name")]
        if len(names) != 2:
            vs = re.match(r"^Counter-Strike:\s*(.+?)\s+vs\s+(.+?)\s+\(", ev.get("title") or "")
            names = [vs.group(1), vs.group(2)] if vs else []
        res = [teams.resolve(n) for n in names]
        pm.append({"ev": ev, "names": names, "res": res, "bo": int(t.group(1)) if t else None,
                   "tour": t.group(2).strip() if t else (ev.get("title") or ""), "start": _pm_start(ev)})
    rows, facts, used = [], [], set()
    for key, e, m in in_scope(bundle, now):
        base = {"match_key": key, "match_id": m["id"], "event_slug": e["slug"], "team_a": m["t1"], "team_b": m["t2"],
                "best_of": m.get("bo"), "match_start": _faceoff_start(m).isoformat() if _faceoff_start(m) else None,
                "rule_version": RULE_VERSION}
        pair = [p for p in pm if None not in p["res"] and set(p["res"]) == {m["t1"], m["t2"]}]
        fails = [(p, _check(e, m, p["bo"], p["tour"], p["start"])) for p in pair]
        good = [p for p, why in fails if why is None]
        fact = {"event": e["name"], "match": f"{m['t1']} vs {m['t2']}", "start": base["match_start"] or m.get("day"),
                "bo": m.get("bo"), "kinds": [], "pm": None}
        # every pass writes the full set for the match (series, and map1..map<best-of>), mapped or
        # with a reason, so a market that disappears updates its row without reading the table
        bo = m.get("bo") or 1
        kinds = ["series"] + ([f"map{i}" for i in range(1, bo + 1)] if bo > 1 else [])
        own, why = {}, {}
        if len(good) != 1:
            reason = "ambiguous" if good else (fails[0][1] if fails else "no_market")
            why = {k: ("ambiguous" if good else "unmatched", reason) for k in kinds}
            fact["near"] = [f"{p['ev'].get('title')} @ {p['start'].isoformat() if p['start'] else '?'}" for p, _ in fails]
        else:
            p = good[0]
            used.add(p["ev"].get("id"))
            fact.update(pm=p["ev"].get("title"), pm_start=p["start"].isoformat() if p["start"] else None,
                        pm_slug=p["ev"].get("slug"))
            by_kind = {}
            for mk in p["ev"].get("markets") or []:
                smt, title = mk.get("sportsMarketType"), mk.get("groupItemTitle") or ""
                if smt == "moneyline":
                    by_kind.setdefault("series", []).append(mk)
                elif smt == "child_moneyline" and _MAPN.match(title):
                    by_kind.setdefault(f"map{_MAPN.match(title).group(1)}", []).append(mk)
            for kind in kinds:
                mks = by_kind.get(kind, [])
                if not mks:
                    why[kind] = ("unmatched", "no_series_market" if kind == "series" else "no_map_market")
                    continue
                if len(mks) > 1:      # two markets claim the same thing: map neither
                    why[kind] = ("ambiguous", "several_markets")
                    continue
                mk = mks[0]
                o = _orient(mk, teams, m["t1"], m["t2"])
                if o is None:
                    why[kind] = ("unmatched", "no_orientation")
                    continue
                ia, ib, outs, toks = o
                own[kind] = dict(base, market_kind=kind, status="mapped", reason=None, pm_event_id=str(p["ev"].get("id")),
                                 pm_event_slug=p["ev"].get("slug"), pm_market_id=str(mk.get("id")),
                                 pm_condition_id=mk.get("conditionId"), pm_question=mk.get("question"),
                                 pm_start=p["start"].isoformat() if p["start"] else None,
                                 token_a=toks[ia], token_b=toks[ib], outcome_a=outs[ia], outcome_b=outs[ib],
                                 fee_schedule=mk.get("feeSchedule"), resolution_source=mk.get("resolutionSource"),
                                 rules=rules(mk.get("description")))
                fact["kinds"].append(kind)
        for k in kinds:
            rows.append(own.get(k) or dict(base, market_kind=k, status=why[k][0], reason=why[k][1]))
        if "series" in own:
            fact["status"] = "mapped"
        else:
            fact["status"], fact["reason"] = why["series"]
        fact["missing"] = {k: why[k][1] for k in kinds if k != "series" and k in why}
        facts.append(fact)
    for r in rows:
        for k in ("pm_event_id", "pm_event_slug", "pm_market_id", "pm_condition_id", "pm_question", "pm_start",
                  "token_a", "token_b", "outcome_a", "outcome_b", "fee_schedule", "resolution_source", "rules", "reason"):
            r.setdefault(k, None)
        r["content_hash"] = _hash(r)
    scope = in_scope(bundle, now)
    unresolved = sorted({n for p in pm for n, r in zip(p["names"], p["res"]) if r is None and _near_tracked(p, scope, False)})
    unmatched_pm = [p["ev"].get("title") for p in pm if p["ev"].get("id") not in used and _near_tracked(p, scope, True)]
    return rows, {"matches": facts, "unresolved_names": unresolved, "pm_events": len(pm),
                  "pm_unmatched_in_tracked": unmatched_pm}


def liquidity(rows):
    """{(match_key, kind): {"a": quote, "b": quote, "fee_a", "fee_b"}} for mapped rows (one books pass)."""
    mapped = [r for r in rows if r["status"] == "mapped"]
    bk = PM.books([t for r in mapped for t in (r["token_a"], r["token_b"])])
    out = {}
    for r in mapped:
        qa, qb = (PM.quote(bk[t]) if t in bk else None for t in (r["token_a"], r["token_b"]))
        out[(r["match_key"], r["market_kind"])] = {
            "a": qa, "b": qb,
            "fee_a": PM.taker_fee(qa and qa["best_ask"], r["fee_schedule"]),
            "fee_b": PM.taker_fee(qb and qb["best_ask"], r["fee_schedule"])}
    return out


def _px(q, fee):
    if not q or q["best_ask"] is None:
        return "no asks"
    return (f"ask {q['best_ask']:.2f} (+fee {fee:.3f}) / bid {q['best_bid'] if q['best_bid'] is not None else '-'}"
            f", spread {q['spread'] if q['spread'] is not None else '-'}, ${q['ask_depth_usd']:,.0f} near ask")


def report(rows, facts, liq, now, wrote=None):
    """The coverage report (markdown)."""
    ms = facts["matches"]
    n_map = sum(1 for f in ms if f["status"] == "mapped")
    by_reason = {}
    for f in ms:
        if f["status"] != "mapped":
            by_reason[f["reason"]] = by_reason.get(f["reason"], 0) + 1
    lines = [f"# Live Edge B: market coverage, {now:%Y-%m-%d %H:%M} UTC", "",
             f"Rule version {RULE_VERSION}. Upcoming tracked matches in scope: **{len(ms)}**; mapped to a "
             f"Polymarket series market: **{n_map}**; not mapped: **{len(ms) - n_map}** "
             f"({', '.join(f'{k} {v}' for k, v in sorted(by_reason.items())) or 'none'}).",
             f"Polymarket CS2 events read: {facts['pm_events']}. Requests made: {PM.REQUESTS[0]}. "
             f"Liquidity floor: {'not set (TBD)' if LIQUIDITY_FLOOR is None else LIQUIDITY_FLOOR}: numbers below are "
             f"recorded, not judged.", ""]
    if wrote is not None:
        lines += [f"market_map delta: {wrote[0]} inserted, {wrote[1]} updated, "
                  f"{len(rows) - wrote[0] - wrote[1]} unchanged (of {len(rows)} rows).", ""]
    lines += ["| Event | Match | Faceoff start | Status | Polymarket | Markets |", "|---|---|---|---|---|---|"]
    for f in sorted(ms, key=lambda f: (f["start"] or "", f["event"])):
        pmc = (f"{f['pm']} @ {f.get('pm_start') or '?'}" if f["pm"] else
               "; ".join(f.get("near") or []) or "-")
        st = f["status"] if f["status"] == "mapped" else f"{f['status']}: {f['reason']} ({REASONS.get(f['reason'], '')})"
        missing = "; ".join(f"{k}: {r}" for k, r in sorted(f.get("missing", {}).items()) if f["status"] == "mapped")
        lines.append(f"| {f['event']} | {f['match']} (Bo{f['bo']}) | {f['start']} | {st} | {pmc} | "
                     f"{', '.join(f['kinds']) or '-'}{f' ({missing})' if missing else ''} |")
    lines += ["", "## Series markets: order books now", "",
              "| Match | Team 1 side | Team 2 side |", "|---|---|---|"]
    for r in rows:
        if r["status"] == "mapped" and r["market_kind"] == "series":
            q = liq.get((r["match_key"], "series"), {})
            lines.append(f"| {r['team_a']} vs {r['team_b']} | {r['outcome_a']}: {_px(q.get('a'), q.get('fee_a', 0))} | "
                         f"{r['outcome_b']}: {_px(q.get('b'), q.get('fee_b', 0))} |")
    lines += ["", "## Polymarket names no rule resolves (tracked tournaments)", ""]
    lines += [f"- {n}" for n in facts["unresolved_names"]] or ["- none"]
    lines += ["", "## Polymarket events in tracked tournaments not mapped to a Faceoff match", ""]
    lines += [f"- {t}" for t in facts["pm_unmatched_in_tracked"]] or ["- none"]
    seen = sorted({json.dumps(r["rules"], sort_keys=True) for r in rows if r["status"] == "mapped"})
    lines += ["", "## Resolution rules seen on mapped markets", ""]
    lines += [f"- `{o}`" for o in seen] or ["- none"]
    return "\n".join(lines) + "\n"


def faceoff_teams(bundle):
    names = set(bundle["data"].get("teams") or {})
    for e in bundle["data"]["events"]:
        for m in e["matches"]:
            names.update(t for t in (m.get("t1"), m.get("t2")) if t)
    return names


def main(argv=None):
    ap = argparse.ArgumentParser(description="Map Polymarket CS2 markets to Faceoff matches (Live Edge B).")
    ap.add_argument("--dry-run", action="store_true", help="write nothing to Neon")
    ap.add_argument("--report", help="also write the coverage report to this file")
    ap.add_argument("--bundle", default=BUNDLE)
    ap.add_argument("--now", help="ISO time to map as of (default: now, UTC)")
    a = ap.parse_args(argv)
    now = datetime.fromisoformat(a.now.replace("Z", "+00:00")) if a.now else datetime.now(timezone.utc)
    with open(a.bundle, encoding="utf-8") as f:
        bundle = json.load(f)
    teams = Teams(faceoff_teams(bundle), C.cached_aliases(), C.cached_page_redirects(), OVERRIDES)
    since = (now - timedelta(hours=PAST_HOURS)).strftime("%Y-%m-%dT%H:%M:%SZ")
    try:
        events = PM.cs2_events(since)
        rows, facts = plan(bundle, events, now, teams)
        liq = liquidity(rows)
    except PM.PolymarketError as e:
        print(f"market_map: Polymarket unavailable ({e}); nothing written", file=sys.stderr)
        return 1
    wrote = None
    if not a.dry_run:
        import queries
        wrote = queries.market_map_upsert(rows)
    text = report(rows, facts, liq, now, wrote)
    if a.report:
        with open(a.report, "w", encoding="utf-8") as f:
            f.write(text)
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
