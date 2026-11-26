#!/usr/bin/env python3
"""
plays_record.py -- the graded record of the live engine's rated plays (Stats > Plays) and the training rows a later
refit of the rating rules learns from (docs/live-edge/plays-record.md).

The engine (engine/live_alerts.py) posts green and amber plays to Discord and logs each one in edge_alerts; it writes
every match's ratings at fixed moments to ev_moments, posted or not. Nothing graded either. This module does, purely:

  * a play is ONE per (match, market, side) (owner, 2026-11-09): the first alert is the entry (its time and its
    price); a later alert on the same market and side (amber -> green, a second situation, an "upgrade" note) is an
    annotation on that play, never a second play. Results posts (rule "result" / "correction") and the engine's
    Discord grade of a play (rule "playresult" / "playcorrection") are not plays; this module grades on its own.
  * the price taken is edge_alerts.market_price: the ask after Polymarket's taker fee (live_alerts.row: the rating's
    `net`; the paused 2026-11-03 rules logged the same ask_net). Per $1 staked at that price a win returns
    1 / price - 1 and a loss -1; outcome minus price is (1 won, 0 lost) - price.
  * the outcome is the CONFIRMED result only (owner, 2026-11-11): the market's settlement (the last 'history' point of
    the side's token at ~1 or ~0, else the last book bid at ~1) AND the series result in our own data (the bundle's
    events, by match_key), the same winner. One source alone (an in-play price at 99c, or our data before the market
    has settled) leaves the play "open"; the two disagreeing read "check". Neither counts in any return.
  * CLV, pre-match plays only: the side's close (its last 'history' point before the scheduled start, no fee) minus
    the price paid after the fee. An in-play play has no close to beat: null.
  * flags: rating (green / amber; plays from the paused 2026-11-03 rules have none: "earlier rule"), phase (pre /
    live: the alert before or after the scheduled start), favourite / underdog (the side's close under 50c, else the
    engine's own pre-match close, else, pre-match, the entry price), event and its tier, the rules version in force
    (ev_moments.table_version of the alert's own moment).
  * every moment (ev_moments), graded apart from the plays: what each rating said at each fixed moment, posted or
    not, against the outcome, at the ask plus the fee; and the estimator against the market mid (Brier).

Stats are for whole stated periods only (all time, 90 / 30 days, one event): never a best stretch.

Growth: plays grow per alert (a few a day), moments ~750 rows a month. The page gets one plays/<v>/<YYYY>m<MM>.json
per month (~400 bytes a play: a few KB a month today, ~40 KB at 10x), fetched when the Stats page's Calls tab opens;
DATA.playix names the months. The summary (windows and splits, events capped at EVENTS_MAX) is dev only: this CLI.

Training rows (`training`) carry every feature the rating used plus the outcome, per play and per moment, versioned by
the rules in force; they are never published (`--training PATH`, refused under data/ or public/).

USAGE (repo root; reads Neon read-only with DATABASE_URL, and viewer/data-bundle.json for our results):
  python ledger/plays_record.py                 the record, as text
  python ledger/plays_record.py --json          the summary file as JSON
  python ledger/plays_record.py --training PATH every play and moment as JSONL, for the refit
Stdlib only (+ psycopg through db/pgconn.py for the read).
"""
import argparse
import json
import os
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402  (puts every code folder on sys.path)
import ledger_contract as LC  # noqa: E402

SCHEMA = 1
# the engine's results posts, their corrections (live_alerts.result_row) and its play grades (play_result_row)
NOT_PLAYS = {"result", "correction", "playresult", "playcorrection"}
UPGRADE = "upgrade"                       # rule prefix of an "upgraded to green" note (live_alerts.upgrade_row)
LEGACY_RULES = {"model", "A", "B"}        # the 2026-11-03 rules, paused 2026-11-04 (ev-program-2026-11-04.md)
LEGACY_VERSION = "2026-11-03"
SETTLE_HI, SETTLE_LO = .98, .02           # a resolved token trades at ~.9995 / ~.0005
WINDOWS = (("all", None), ("90d", 90), ("30d", 30))
EVENTS_MAX = 60                           # events kept in the summary, newest first (each ~1 KB)
WON, LOST, OPEN, CHECK = "won", "lost", "open", "check"


def _dt(s):
    return datetime.fromisoformat(str(s).replace("Z", "+00:00")) if s else None


def _r(x, d=4):
    return None if x is None else round(float(x), d)


def net_price(ask, fee_rate):
    """The ask after Polymarket's taker fee (polymarket.taker_fee: rate x p x (1 - p))."""
    if ask is None:
        return None
    return ask + (fee_rate or 0.0) * ask * (1 - ask)


def our_results(events):
    """{match_key: {"id", "ev", "name", "tl", "winner"}} from the bundle's events (winner None until finished)."""
    out = {}
    for k, e, m in LC.bundle_match_keys(events or []):
        w = None
        if m.get("finished") and m.get("w1") is not None and m.get("w2") is not None and m["w1"] != m["w2"]:
            w = m["t1"] if m["w1"] > m["w2"] else m["t2"]
        out[k] = {"id": m.get("id"), "ev": e.get("slug"), "name": e.get("name"), "tl": e.get("tl"), "winner": w}
    return out


def settle(market, px, ours):
    """-> (winner side 'a' / 'b' or None, how). A winner only when the market and our data agree (how 'both'); one
    source alone gives no winner (how 'market' or 'result': open until the other agrees); 'check' when they disagree."""
    start = _dt(market.get("start"))
    mk = None
    for s in ("a", "b"):
        r = px.get(s) or {}
        after = lambda at: at and (start is None or _dt(at) > start)  # noqa: E731
        if r.get("last") is not None and after(r.get("last_at")):
            if r["last"] >= SETTLE_HI:
                mk = s
            elif r["last"] <= SETTLE_LO and mk is None:
                mk = "b" if s == "a" else "a"
        if mk is None and r.get("bid") is not None and r["bid"] >= SETTLE_HI and after(r.get("bid_at")):
            mk = s
    w = (ours or {}).get("winner")
    us = "a" if w and w == market.get("team_a") else "b" if w and w == market.get("team_b") else None
    if mk and us:
        return (mk, "both") if mk == us else (None, CHECK)
    return (None, "market") if mk else (None, "result") if us else (None, None)


def _event_name(slug):
    words = str(slug or "").replace("-", " ").split()
    return " ".join(w.upper() if w in ("iem", "pgl", "esl", "cct", "blast") else w.capitalize() for w in words)


def _alert_moments(moments):
    return {(x["match_key"], x["moment"], x["side"]): x for x in moments if str(x["moment"]).startswith("alert_")}


def _alert_rating(a, am):
    """The alert's own rated moment (live_state.alert_moment: 'alert_<situation>_<side>'), or None."""
    rule = a["rule"]
    sit = rule.split(":", 1)[1] if rule.startswith(UPGRADE + ":") else rule
    return am.get((a["match_key"], f"alert_{sit}_{a['side']}", a["side"]))


def grade(inp, events=None):
    """Every play, graded, oldest first, and the count of alerts folded into an earlier play. inp is
    queries.plays_inputs(); events the bundle's events (our results, page ids, event names and tiers)."""
    ours = our_results(events)
    markets = {(m["match_key"], m["market_kind"]): m for m in inp.get("markets") or []}
    px = {}
    for r in inp.get("prices") or []:
        px.setdefault((r["match_key"], r["market_kind"]), {})[r["side"]] = r
    am = _alert_moments(inp.get("moments") or [])
    pre_close = {}
    for x in inp.get("moments") or []:
        if x.get("pre_close") is not None:
            pre_close.setdefault((x["match_key"], x["side"]), x["pre_close"])
    groups = {}
    for a in sorted(inp.get("alerts") or [], key=lambda a: (a["alert_at"], a["alert_id"])):
        if a["rule"] in NOT_PLAYS:
            continue
        groups.setdefault((a["match_key"], a["market_kind"], a["side"]), []).append(a)
    plays, folded = [], 0
    for (k, kind, side), rows in groups.items():
        a, later = rows[0], rows[1:]
        folded += len(later)
        mkt = markets.get((k, kind)) or {}
        mo = _alert_rating(a, am)
        legacy = mo is None and a["rule"] in LEGACY_RULES
        rating = mo["rating"] if mo and mo["rating"] in ("green", "amber") else None
        o = ours.get(k) or {}
        start = _dt(mkt.get("start"))
        at = _dt(a["alert_at"])
        phase = "pre" if start is None or at < start else "live"
        price = float(a["market_price"])
        win_side, how = settle(mkt, px.get((k, kind)) or {}, o) if mkt else (None, None)
        res = CHECK if how == CHECK else OPEN if win_side is None else WON if win_side == side else LOST
        close = ((px.get((k, kind)) or {}).get(side) or {}).get("close")
        ref = close if close is not None else pre_close.get((k, side)) if kind == "series" else None
        if ref is None and phase == "pre":
            ref = price
        team, opp = (mkt.get("team_a"), mkt.get("team_b")) if side == "a" else (mkt.get("team_b"), mkt.get("team_a"))
        notes = []
        for b in later:
            bm = _alert_rating(b, am)
            br = "green" if b["rule"].startswith(UPGRADE) else bm["rating"] if bm else None
            change = (None if not rating or not br or br == rating else
                      "upgrade" if br == "green" else "downgrade")
            notes.append({"at": b["alert_at"], "sit": b["rule"].split(":", 1)[-1], "rating": br,
                          "px": _r(b["market_price"]), "change": change})
        plays.append({
            "id": f"{k}-{kind}-{side}", "k": k, "mk": kind, "at": a["alert_at"], "start": mkt.get("start"),
            "mid": o.get("id") or mkt.get("match_id"), "ev": o.get("ev") or mkt.get("event_slug"),
            "evn": o.get("name") or _event_name(mkt.get("event_slug")), "tl": o.get("tl"),
            "team": team, "opp": opp, "bo": mkt.get("best_of"), "sit": a["rule"],
            "rules": (a.get("rules_version") or (mo or {}).get("rules_version") or (mo or {}).get("table_version")
                      or (LEGACY_VERSION if legacy else "unknown")),
            "rating": rating, "phase": phase, "dog": None if ref is None else ref < .5,
            "px": _r(price), "est": _r(a["model_prob"]), "res": res, "how": how,
            "omp": None if res not in (WON, LOST) else _r((res == WON) - price),
            "ret": None if res not in (WON, LOST) else _r(1 / price - 1 if res == WON else -1.0),
            "clv": _r(close - price) if close is not None and phase == "pre" else None,
            "cl": _r(close) if phase == "pre" else None, "notes": notes,
            "mins": None if start is None else round((at - start).total_seconds() / 60),
            "_mo": mo,
        })
    plays.sort(key=lambda p: (p["at"], p["id"]))
    return plays, folded


def _runs(ps):
    """Longest losing run and the worst drawdown of the cumulative return ($1 a play), in time order."""
    worst = cur = 0
    peak = cum = 0.0
    dd, frm, to, top_at = 0.0, None, None, ps[0]["at"] if ps else None   # a fall from the start runs from the first play
    for p in ps:
        if p["res"] == LOST:
            cur += 1
            worst = max(worst, cur)
        elif p["res"] == WON:
            cur = 0
        cum += p["ret"]
        if cum >= peak:
            peak, top_at = cum, p["at"]
        elif peak - cum > dd:
            dd, frm, to = peak - cum, top_at, p["at"]
    return {"losing_run": worst, "drawdown": _r(dd), "dd_from": frm, "dd_to": to}


def stats(ps, full=True):
    """The record of a list of plays: counts, hit rate, return per $1 staked, average price, outcome minus price, CLV;
    with full, the losing run and drawdown too."""
    st = [p for p in ps if p["res"] in (WON, LOST)]
    won = sum(1 for p in st if p["res"] == WON)
    clv = [p["clv"] for p in ps if p["clv"] is not None]
    out = {"n": len(ps), "settled": len(st), "won": won, "lost": len(st) - won,
           "open": sum(1 for p in ps if p["res"] == OPEN), "check": sum(1 for p in ps if p["res"] == CHECK),
           "hit": _r(won / len(st)) if st else None,
           "units": _r(sum(p["ret"] for p in st)) if st else None,
           "ret": _r(sum(p["ret"] for p in st) / len(st)) if st else None,
           "avg_px": _r(sum(p["px"] for p in ps) / len(ps)) if ps else None,
           "omp": _r(sum(p["omp"] for p in st) / len(st)) if st else None,
           "clv_n": len(clv), "clv": _r(sum(clv) / len(clv)) if clv else None,
           "clv_beat": _r(sum(1 for c in clv if c > 0) / len(clv)) if clv else None}
    if full:
        out.update(_runs(st))
    return out


SPLITS = (("rating", lambda p: p["rating"] or "earlier", ("green", "amber", "earlier")),
          ("phase", lambda p: p["phase"], ("pre", "live")),
          ("side", lambda p: "unknown" if p["dog"] is None else "dog" if p["dog"] else "fav", ("fav", "dog", "unknown")))


def block(ps):
    out = stats(ps)
    out["splits"] = {name: {v: stats([p for p in ps if f(p) == v], full=False) for v in vals
                            if any(f(p) == v for p in ps)} for name, f, vals in SPLITS}
    out["splits"]["rules"] = {v: stats([p for p in ps if p["rules"] == v], full=False)
                              for v in sorted({p["rules"] for p in ps})}
    return out


def moments_view(inp, events=None):
    """Every ev_moments row graded at the ask plus the fee ($1 a row), by rating (all rows and the rows whose price passed
    the alerts' quality test) and by situation; and the estimator against the market mid (Brier, settled rows with
    both). Rows of one match are not independent: counts say how many matches they come from."""
    ours = our_results(events)
    markets = {(m["match_key"], m["market_kind"]): m for m in inp.get("markets") or []}
    px = {}
    for r in inp.get("prices") or []:
        px.setdefault((r["match_key"], r["market_kind"]), {})[r["side"]] = r
    rows = []
    for x in inp.get("moments") or []:
        mkt = markets.get((x["match_key"], "series"))
        w, how = settle(mkt, px.get((x["match_key"], "series")) or {}, ours.get(x["match_key"])) if mkt else (None, None)
        out = None if w is None else 1.0 if w == x["side"] else 0.0
        rows.append((x, out, net_price(x.get("ask"), x.get("fee_rate"))))

    def agg(rs):
        st = [(x, o, p) for x, o, p in rs if o is not None and p is not None and 0 < p < 1]
        return {"rows": len(rs), "matches": len({x["match_key"] for x, _, _ in rs}), "settled": len(st),
                "hit": _r(sum(o for _, o, _ in st) / len(st)) if st else None,
                "omp": _r(sum(o - p for _, o, p in st) / len(st)) if st else None,
                "ret": _r(sum((1 / p - 1) if o else -1.0 for _, o, p in st) / len(st)) if st else None}
    by_rating = {}
    for r in ("green", "amber", "red"):
        rs = [t for t in rows if t[0]["rating"] == r]
        if rs:
            by_rating[r] = {"all": agg(rs), "quality": agg([t for t in rs if t[0]["quality"]]),
                            "posted": agg([t for t in rs if t[0]["posted"]])}
    by_sit = {s: agg([t for t in rows if t[0]["sit"] == s]) for s in sorted({t[0]["sit"] for t in rows})}
    est = [(x, o) for x, o, _ in rows if o is not None and x.get("estimate") is not None and x.get("mid") is not None]
    vs = None
    if est:
        vs = {"n": len(est), "matches": len({x["match_key"] for x, _ in est}),
              "brier_est": _r(sum((x["estimate"] - o) ** 2 for x, o in est) / len(est), 5),
              "brier_mid": _r(sum((x["mid"] - o) ** 2 for x, o in est) / len(est), 5)}
    return {"rows": len(rows), "matches": len({t[0]["match_key"] for t in rows}),
            "settled": sum(1 for t in rows if t[1] is not None),
            "by_rating": by_rating, "by_sit": by_sit, "vs_market": vs}


def _public(p):
    return {k: v for k, v in p.items() if not k.startswith("_") and k != "k"}


def record(inp, events=None, today=None):
    """-> (summary, {month "YYYYmMM": [plays, newest first]}). today (a date) anchors the 30 / 90-day windows."""
    plays, folded = grade(inp, events)
    today = today or datetime.now(timezone.utc).date()
    wins = {}
    for name, days in WINDOWS:
        cut = None if days is None else (datetime.combine(today, datetime.min.time(), timezone.utc) - timedelta(days=days))
        ps = [p for p in plays if cut is None or _dt(p["at"]) >= cut]
        wins[name] = dict(block(ps), since=None if cut is None else cut.date().isoformat())
    evs = {}
    for p in plays:
        evs.setdefault(p["ev"], []).append(p)
    events_out = sorted(({"slug": s, "name": ps[0]["evn"], "tl": ps[0]["tl"], "first": ps[0]["at"], "last": ps[-1]["at"],
                          **block(ps)} for s, ps in evs.items()), key=lambda e: e["last"], reverse=True)[:EVENTS_MAX]
    months = {}
    for p in reversed(plays):
        d = _dt(p["at"])
        months.setdefault(f"{d.year:04d}m{d.month:02d}", []).append(_public(p))
    summary = {"schema": SCHEMA, "as_of": today.isoformat(), "folded": folded,
               "first": plays[0]["at"] if plays else None, "windows": wins, "events": events_out,
               "months": [{"m": m, "n": len(v)} for m, v in sorted(months.items(), reverse=True)],
               "moments": moments_view(inp, events)}
    return summary, months


# ---- training rows for the rules refit (docs/live-edge/plays-record.md): never published ----
MOMENT_FEATURES = ("moment", "sit", "rung", "focus", "dog", "bo", "mid", "bid", "ask", "fee_rate", "spread",
                   "ask_depth_usd", "baseline", "pre_close", "model_prob", "model_lo", "model_hi", "estimate", "low",
                   "high", "limit_central", "limit_strict", "limit_hold", "rating", "quality", "posted")


def training(inp, events=None):
    """One row per play and per ev_moments row: every input the rating used, the outcome and outcome minus price,
    versioned by the rules in force (`rules_version`, migration 0016, else the table_version for rows logged before it;
    plays of the paused rules: LEGACY_VERSION).
    Plays carry their entry moment's features when the engine logged one."""
    plays, _ = grade(inp, events)
    ours = our_results(events)
    markets = {(m["match_key"], m["market_kind"]): m for m in inp.get("markets") or []}
    px = {}
    for r in inp.get("prices") or []:
        px.setdefault((r["match_key"], r["market_kind"]), {})[r["side"]] = r
    out = []
    for p in plays:
        mo = p["_mo"] or {}
        out.append({"kind": "play", "rules_version": p["rules"], "match_key": p["k"], "market_kind": p["mk"],
                    "side": p["side"] if "side" in p else p["id"].rsplit("-", 1)[1], "at": p["at"], "start": p["start"],
                    "mins_from_start": p["mins"], "phase": p["phase"], "tier": p["tl"], "event": p["ev"],
                    "rule": p["sit"], "rating": p["rating"], "underdog": p["dog"], "price_paid": p["px"],
                    "model_estimate": p["est"], "close": p["cl"], "outcome": None if p["res"] not in (WON, LOST)
                    else int(p["res"] == WON), "result": p["res"], "outcome_minus_price": p["omp"],
                    "return_per_1": p["ret"], "clv": p["clv"], "annotations": len(p["notes"]),
                    **{f: mo.get(f) for f in MOMENT_FEATURES if f not in ("moment",)}})
    for x in inp.get("moments") or []:
        mkt = markets.get((x["match_key"], "series")) or {}
        w, how = settle(mkt, px.get((x["match_key"], "series")) or {}, ours.get(x["match_key"])) if mkt else (None, None)
        price = net_price(x.get("ask"), x.get("fee_rate"))
        start, at = _dt(mkt.get("start")), _dt(x["observed_at"])
        o = None if w is None else int(w == x["side"])
        out.append({"kind": "moment", "rules_version": x.get("rules_version") or x["table_version"], "match_key": x["match_key"],
                    "market_kind": "series", "side": x["side"], "at": x["observed_at"], "start": mkt.get("start"),
                    "mins_from_start": None if start is None else round((at - start).total_seconds() / 60),
                    "phase": "pre" if start is None or at < start else "live",
                    "tier": (ours.get(x["match_key"]) or {}).get("tl"), "event": mkt.get("event_slug"),
                    "price_paid": _r(price), "outcome": o, "result": how,
                    "outcome_minus_price": None if o is None or price is None else _r(o - price),
                    "return_per_1": None if o is None or not price else _r(1 / price - 1 if o else -1.0),
                    **{f: x.get(f) for f in MOMENT_FEATURES}})
    return out


def read_inputs():
    """queries.plays_inputs() over a read-only connection (pgconn: DATABASE_URL or .env)."""
    import pgconn
    import queries
    conn = pgconn.connect(timeout=10, retry_wait=3)
    try:
        conn.read_only = True
        return queries.plays_inputs(conn=conn)
    finally:
        conn.close()


def _bundle_events():
    try:
        with open(os.path.join(paths.VIEWER, "data-bundle.json"), encoding="utf-8") as f:
            return json.load(f)["data"]["events"]
    except (OSError, ValueError, KeyError):
        return []


def _pc(x):
    return "-" if x is None else f"{x * 100:+.1f}"


def text(summary, months):
    lines = [f"Plays record as of {summary['as_of']} ({summary['folded']} later alerts folded into earlier plays)"]
    for name, w in summary["windows"].items():
        lines.append(f"  {name}: {w['n']} plays, {w['settled']} settled ({w['won']}-{w['lost']}), open {w['open']}, "
                     f"check {w['check']}; hit {_pc(w['hit'])}%, return {_pc(w['ret'])}% per $1 ({w['units']} units), "
                     f"avg price {w['avg_px']}, outcome-price {_pc(w['omp'])} pts, CLV {_pc(w['clv'])} pts on "
                     f"{w['clv_n']}; losing run {w['losing_run']}, drawdown {w['drawdown']}")
        for sp, vals in w["splits"].items():
            for v, s in vals.items():
                lines.append(f"      {sp}={v}: {s['n']} ({s['won']}-{s['lost']}), return {_pc(s['ret'])}%, "
                             f"outcome-price {_pc(s['omp'])} pts, avg price {s['avg_px']}")
    for m in summary["months"]:
        for p in months[m["m"]]:
            lines.append(f"  {p['at'][:16]} {p['evn']}: {p['team']} vs {p['opp']} [{p['sit']}, {p['rating'] or 'earlier'}, "
                         f"{p['phase']}] at {p['px']} -> {p['res']} ({_pc(p['omp'])} pts){'' if not p['notes'] else ' +' + str(len(p['notes'])) + ' note(s)'}")
    mv = summary["moments"]
    lines.append(f"Every moment: {mv['rows']} rows from {mv['matches']} matches, {mv['settled']} settled")
    for r, d in mv["by_rating"].items():
        a = d["all"]
        lines.append(f"  {r}: {a['rows']} rows ({a['matches']} matches), hit {_pc(a['hit'])}%, outcome-price "
                     f"{_pc(a['omp'])} pts, return {_pc(a['ret'])}%; posted {d['posted']['rows']}")
    if mv["vs_market"]:
        v = mv["vs_market"]
        lines.append(f"  estimator Brier {v['brier_est']} vs market mid {v['brier_mid']} on {v['n']} rows ({v['matches']} matches)")
    return "\n".join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--json", action="store_true", help="print the summary file as JSON")
    ap.add_argument("--training", metavar="PATH", help="write the training rows as JSONL (never under data/ or public/)")
    a = ap.parse_args(argv)
    inp, events = read_inputs(), _bundle_events()
    if a.training:
        dest = os.path.abspath(a.training)
        for banned in (paths.DATA, os.path.join(paths.ROOT, "public")):
            if os.path.commonpath([dest, os.path.abspath(banned)]) == os.path.abspath(banned):
                raise SystemExit(f"--training: not under {banned} (training rows are never published or synced)")
        rows = training(inp, events)
        with open(dest, "w", encoding="utf-8") as f:
            for r in rows:
                f.write(json.dumps(r, separators=(",", ":")) + "\n")
        print(f"{len(rows)} training rows -> {dest}")
        return 0
    summary, months = record(inp, events)
    print(json.dumps(summary, indent=1) if a.json else text(summary, months))
    return 0


if __name__ == "__main__":
    sys.exit(main())
