#!/usr/bin/env python3
"""
engine_posts.py -- the guard on the live engine's Discord posts (owner, 2026-11-11; docs/live-edge/g-market-tab.md).

On 2026-11-11 (BLAST Rivals Fall 2026) the engine posted "MOUZ 2-0 G2" (G2 won 2-1): it read MOUZ's in-play best bid at
99c on three 5-second polls as the result, and map 2's live 95.5c as MOUZ's map. It posted Vitality 76.5c / Falcons 23.5c
"before the start" (the close was 67.5 / 32.5): Polymarket had moved the start from 04:30 to 04:15 and the engine read
an in-play price at 04:29. This replays those matches' real stored rows (tests/fixtures/engine_posts.json, built from
Neon and Polymarket's Gamma) through the code that now decides the posts, and fails on any difference:

  * results (2026-11-13 rule): each match posts on Polymarket's settlement with the right winner, alone or with our
    data, and never a wrong score (an unsettled map market leaves the score out); the in-play 99c moment, an unsettled
    series or our data naming the other winner post nothing (live_alerts.settled_result); once our data is in, a
    right post passes and a wrong one gets the correction (live_alerts.check_post); since 2026-11-27 also on
    Polymarket's sports feed (the series market open, its event ended with a finished series score: the right winner
    in either outcome order, nothing on a live or unfinished score, a map market's row or another best-of;
    polymarket.event_final, live_alerts.feed_winner);
  * the price before the start: the documented rule at Polymarket's game start (live_alerts.pre_start_price), and the
    engine's start follows Polymarket's moved gameStartTime (live_state.State.set_gamma);
  * the correction of the wrong MOUZ vs G2 post (live_alerts.correction_message);
  * the FUT Esports alert's price: the best ask plus the taker fee, as posted and as logged, and inside the books
    stored around it (ask_matches_books, the --db check's rule);
  * the plays grader grades only a confirmed result (ledger/plays_record.settle).

--db (Neon, read only): every alert of the last --days days: its logged price against its own rated moment (ask +
fee) and the books stored around it; every results post and play grade (rule "playresult") against our own data (a
wrong one is reported, with whether its correction went out). Exit 1 on a mismatch.

USAGE (repo root):
  python checks/engine_posts.py                 the offline replay (no network)
  python checks/engine_posts.py --db [--days N] the recorded posts against the stored books and our results
Stdlib only (+ psycopg through db/pgconn.py for --db). Nothing is written.
"""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402  (puts every code folder on sys.path)

import live_alerts as LA  # noqa: E402
import live_state as LS  # noqa: E402
import plays_record  # noqa: E402
import polymarket as PM  # noqa: E402

FIXTURE = os.path.join(paths.ROOT, "tests", "fixtures", "engine_posts.json")
TICK = 0.001
# the true outcomes (Liquipedia, Polymarket) and closes (the last book before the game start)
EXPECT = {
    "b9172421e3fdce60": {"winner": "FURIA", "score": (2, 0), "close_a": .275},
    "a4c5a809cc33363e": {"winner": "Team Vitality", "score": (2, 0), "close_a": .675},
    "23f352aa50118fe1": {"winner": "Team Spirit", "score": (2, 1), "close_a": .835},
    "823065167dd39150": {"winner": "G2 Esports", "score": (2, 1), "close_a": .775},
}


def _dt(s):
    return LS._aware(s)


def net(ask, fee_rate):
    """The ask after the taker fee (polymarket.taker_fee, exponent 1)."""
    return ask + (fee_rate or 0.0) * ask * (1 - ask)


def ask_matches_books(ask, at, books, gap_s=120):
    """Was `ask` on the book at `at`? books: [(observed_at, bid, ask)] stored for that side. The engine polls every 5 s
    but writes a side at most once a minute while hot, only when its quote changed, so a quote between two writes is
    not stored: the engine's ask must lie between the last stored ask at or before `at` and the first one after it
    (within gap_s each; inclusive, half a tick of slack), or equal the one there is."""
    before = [b for b in books if b[0] <= at and (at - b[0]).total_seconds() <= gap_s and b[2] is not None]
    after = [b for b in books if b[0] > at and (b[0] - at).total_seconds() <= gap_s and b[2] is not None]
    near = ([before[-1][2]] if before else []) + ([after[0][2]] if after else [])
    if not near:
        return False, near
    return min(near) - TICK / 2 <= ask <= max(near) + TICK / 2, near


def _pre(m):
    return {s: {"book": (_dt(v["book"][0]), v["book"][1], v["book"][2]) if v["book"] else None,
                "chart": (_dt(v["chart"][0]), v["chart"][1]) if v["chart"] else None} for s, v in m["pre_start"].items()}


def replay(fx):
    fails = []

    def ok(cond, what):
        if not cond:
            fails.append(what)

    for k, m in fx["matches"].items():
        rows = [dict(r, start=_dt(r["start"])) for r in m["market_map"]]
        c = LA.candidates(rows)[k]
        gamma = m["gamma"]
        ours = LA.our_result(m["ours"], c["team_a"], c["team_b"], c["bo"])
        want = EXPECT[k]
        got = LA.settled_result(c, gamma, ours)
        ok(got["ok"] and got["checked"] and got["winner"] == want["winner"] and got["score"] == want["score"],
           f"{k}: settled {got}, want {want['winner']} {want['score']}")
        # Polymarket's settlement alone posts, with the right winner and never a wrong score
        alone = LA.settled_result(c, gamma, None)
        ok(alone["ok"] and not alone["checked"] and alone["winner"] == want["winner"]
           and alone["score"] in (want["score"], None), f"{k}: on Polymarket's settlement alone {alone}")
        sid = str(c["pm_market_id"])
        unsettled = {i: g for i, g in gamma.items() if i != sid}      # the series market not closed yet: absent
        ok(LA.settled_result(c, unsettled, ours)["state"] == LA.WAIT, f"{k}: posts before Polymarket settled")
        loser = c["team_b"] if want["winner"] == c["team_a"] else c["team_a"]
        ok(LA.settled_result(c, gamma, {"winner": loser, "score": None})["state"] == LA.DISAGREE,
           f"{k}: posts when our data names the other winner")
        if c["maps"]:
            n = max(c["maps"])
            gap = {i: g for i, g in gamma.items() if i != str(c["maps"][n]["pm_market_id"])}
            got_gap = LA.settled_result(c, gap, None)
            ok(got_gap["ok"] and got_gap["score"] in (want["score"], None),
               f"{k}: map {n} unsettled gives {got_gap}")
        # the check once our data is in: the posted winner passes, the other winner gets the correction
        ws = "a" if want["winner"] == c["team_a"] else "b"
        ok(LA.check_post({ws}, ours, c["team_a"], c["team_b"]) == ("ok", ws), f"{k}: a right post fails the check")
        ok(LA.check_post({"b" if ws == "a" else "a"}, ours, c["team_a"], c["team_b"]) == (LA.DISAGREE, ws),
           f"{k}: a wrong post passes the check")
        ok(LA.check_post({ws}, None, c["team_a"], c["team_b"])[0] == LA.WAIT, f"{k}: checked without our data")
        # the price before the start, at Polymarket's game start
        start = _dt(gamma[sid]["game_start"]) or c["start"]
        close, why = LA.pre_start_price(_pre(m), start)
        ok(close is not None and abs(close["a"] - want["close_a"]) < 1e-9,
           f"{k}: price before the start {close} ({why}), want a {want['close_a']}")
        if not got["ok"]:
            continue
        r = {"k": k, "mid": c["mid"], "event": c["event"], "a": c["team_a"], "b": c["team_b"], "side": got["side"],
             "winner": got["winner"], "loser": got["loser"], "score": got["score"], "close": close}
        text, _hit = LA.result_message(r, None)
        ok(f"{want['winner']} {want['score'][0]}-{want['score'][1]} " in text, f"{k}: post reads {text!r}")
        ok(f"{c['team_a']} {close['a'] * 100:.1f}¢, {c['team_b']} {close['b'] * 100:.1f}¢" in text,
           f"{k}: price line reads {text!r}")
        sides, fixed = LA.posted_results([(k, s, rule) for s, _p, rule in m["posted"]], k)
        if sides and got["side"] not in sides:            # the wrong 2026-11-11 post: one correction
            call = LA.call_from_post(m["posted"], c)
            ctext, chit = LA.correction_message(dict(r, call_known=True), call, sorted(sides)[0])
            said = c["team_a"] if sorted(sides)[0] == "a" else c["team_b"]
            ok(k == "823065167dd39150", f"{k}: a correction for a post that was right")
            ok("CORRECTION" in ctext and f"it said {said} won" in ctext and chit is False
               and f"{want['winner']} won {want['score'][0]}-{want['score'][1]}" in ctext, f"{k}: correction reads {ctext!r}")
        elif k == "823065167dd39150":
            fails.append(f"{k}: the wrong post is not corrected")

    # MOUZ vs G2 at 11:20: MOUZ's series bid at 99c, map 2 at 95.5c; Polymarket had settled only map 1 (closed 10:33)
    k = "823065167dd39150"
    m = fx["matches"][k]
    c = LA.candidates([dict(r, start=_dt(r["start"])) for r in m["market_map"]])[k]
    at_1120 = {str(c["maps"][1]["pm_market_id"]): m["gamma"][str(c["maps"][1]["pm_market_id"])]}
    spike = [b for b in m["in_play_books"] if b[0] == "series" and b[1] == "a" and b[3] is not None and b[3] >= .99]
    ok(bool(spike), "fixture: the 99c moment is missing")
    ok(LA.settled_result(c, at_1120, None)["state"] == LA.WAIT, "MOUZ vs G2: a result at the in-play 99c moment")

    # Polymarket's sports feed (2026-11-27): the series market still open, its event ended with a finished series score
    # (polymarket.event_final); the winner by token index, in either outcome order, never from a live score or a map
    for k, m in fx["matches"].items():
        c = LA.candidates([dict(r, start=_dt(r["start"])) for r in m["market_map"]])[k]
        want, sid, bo = EXPECT[k], str(c["pm_market_id"]), c["bo"]
        wa = want["winner"] == c["team_a"]
        sa, sb = want["score"] if wa else want["score"][::-1]
        open_ = {i: g for i, g in m["gamma"].items() if i != sid}
        for order in ("ab", "ba"):
            toks = [str(c["token_a"]), str(c["token_b"])] if order == "ab" else [str(c["token_b"]), str(c["token_a"])]
            fin = (sa, sb, bo) if order == "ab" else (sb, sa, bo)
            g = dict(open_, **{sid: {"kind": "moneyline", "tokens": toks, "final": fin}})
            got = LA.settled_result(c, g, None)
            ok(got["ok"] and got["source"] == LA.ENDED and got["winner"] == want["winner"]
               and got["score"] in (want["score"], None), f"{k}: feed ended ({order}) gives {got}")
            ok(LA.settled_result(c, g, {"winner": c["team_b"] if wa else c["team_a"], "score": None})["state"]
               == LA.DISAGREE, f"{k}: feed post when our data names the other winner")
        live = dict(open_, **{sid: {"kind": "moneyline", "tokens": [str(c["token_a"]), str(c["token_b"])], "final": None}})
        ok(LA.settled_result(c, live, None)["state"] == LA.WAIT, f"{k}: posts while the feed has no finished series")
        a_map = dict(open_, **{sid: {"kind": "child_moneyline", "tokens": [str(c["token_a"]), str(c["token_b"])],
                                     "final": (sa, sb, bo)}})
        ok(LA.settled_result(c, a_map, None)["state"] == LA.WAIT, f"{k}: the feed read from a map market's row")
        other_bo = dict(open_, **{sid: {"kind": "moneyline", "tokens": [str(c["token_a"]), str(c["token_b"])],
                                        "final": (sa, sb, bo + 2)}})
        ok(LA.settled_result(c, other_bo, None)["state"] == LA.WAIT, f"{k}: the feed's best-of is not the match's")
    for score, final in (("000-000|2-1|Bo3", (2, 1, 3)), ("000-000|1-1|Bo3", None), ("000-000|0-0|Bo3", None),
                         ("12-4|0-1|Bo1", (0, 1, 1)), ("000-000|3-1|Bo3", None), ("bad", None)):
        ev = {"events": [{"ended": True, "live": False, "score": score}]}
        ok(PM.event_final(ev) == final, f"event_final({score!r}) = {PM.event_final(ev)}, want {final}")
    ok(PM.event_final({"events": [{"ended": True, "live": True, "score": "000-000|2-0|Bo3"}]}) is None,
       "event_final on a live event")
    ok(PM.event_final({"events": [{"ended": False, "live": False, "score": "000-000|2-0|Bo3"}]}) is None,
       "event_final before the event ended")

    # Polymarket moved Vitality vs Falcons to 04:15; the engine's start (tier, pre / live, close, moments) follows
    k = "a4c5a809cc33363e"
    m = fx["matches"][k]
    row = dict(next(r for r in m["market_map"] if r["market_kind"] == "series"), start="2026-11-11T04:30:00+00:00")
    st = LS.State()
    st.set_targets([row], _dt("2026-11-11T04:00:00+00:00"))
    at = _dt("2026-11-11T04:20:00+00:00")
    ok(LS.match_state(st.markets[(k, "series")].start, at) == "pre", "fixture: the mapped start is not 04:30")
    st.set_gamma({str(row["pm_market_id"]): m["gamma"][str(row["pm_market_id"])]})
    ok(LS.match_state(st.markets[(k, "series")].start, at) == "live", "Vitality vs Falcons: still 'pre' at 04:20")
    st.set_targets([row], at)                               # a later mapping read keeps Polymarket's start
    ok(st.markets[(k, "series")].start == _dt("2026-11-11T04:15:00+00:00"), "a mapping read undid the moved start")

    # the FUT Esports alert (map 2, in play): best ask 15c + the 5% fee rate, as posted, logged and on the book
    obs, side, bid, ask, rate, spread, depth, rating, sit = fx["alert_moment"]
    logged = next(a for a in fx["edge_alerts"] if a[6] == "map2")
    price = net(ask, rate)
    ok(abs(price - PM.taker_fee(ask, fx["alert_fee"]) - ask) < 1e-12, "the fee rule differs from polymarket.taker_fee")
    ok(abs(round(price, 4) - logged[4]) < 1e-9, f"FUT alert: logged {logged[4]}, ask + fee {price:.4f}")
    books = [(_dt(b[2]), b[3], b[4]) for b in fx["alert_books"]]
    hit, near = ask_matches_books(ask, _dt(obs), books)
    ok(hit, f"FUT alert: ask {ask} not on the stored books {near}")
    play = {"team": "FUT Esports", "opp": "Team Spirit", "q": {"best_ask": ask, "spread": spread, "ask_depth_usd": depth},
            "rate": {"rating": rating, "net": round(price, 4), "estimate": logged[3], "low": .1126, "high": .2786,
                     "points": logged[5], "ev": .1, "limit_now": .17, "stake": 0}}
    snap = {"start": "2026-11-11T06:30:00Z", "sit": {"label": "Map 2"}, "mid": "blast-rivals-fall-2026-3"}
    text = LA.message(play, snap, _dt(obs))
    ok("FUT Esports to beat Team Spirit · 15.6¢" in text, f"FUT alert reads {text.splitlines()[0]!r}")

    # the plays grader: one source alone grades nothing
    mk = {"team_a": "Team Spirit", "team_b": "FUT Esports", "start": "2026-11-11T06:30:00+00:00"}
    px = {"a": {"last": .9995, "last_at": "2026-11-11T09:32:00+00:00"}, "b": {"last": .0005, "last_at": "2026-11-11T09:32:00+00:00"}}
    ok(plays_record.settle(mk, px, None) == (None, "market"), "plays: graded on the market alone")
    ok(plays_record.settle(mk, px, {"winner": "Team Spirit"}) == ("a", "both"), "plays: not graded when both agree")
    ok(plays_record.settle(mk, px, {"winner": "FUT Esports"}) == (None, plays_record.CHECK), "plays: a disagreement graded")
    return fails


def audit(days):
    import queries
    got = queries.posts_audit_inputs(days)["alerts"]
    bad, notes = [], []
    corrected = {(a["match_key"]) for a in got if a["rule"] == LA.CORRECTION}
    play_fixed = {(a["match_key"], a["side"]) for a in got if a["rule"] == LA.PLAY_CORRECTION}
    for a in got:
        tag = f"{a['alert_at']:%Y-%m-%d %H:%M} {a['match_key']} {a['side']} {a['rule']}"
        if a["rule"] in (LA.PLAY_RESULT, LA.PLAY_CORRECTION):   # a play's grade: HIT iff our data's winner is its side
            team = a["team_a"] if a["side"] == "a" else a["team_b"]
            said = "HIT" if a["gap"] + a["market_price"] > .5 else "MISS"
            ours = queries.our_series_result(a["team_a"], a["team_b"], a["start"]) if a["start"] else None
            if not ours:
                notes.append(f"{tag}: {said} on {team} - not in our data yet")
            elif (ours["winner"] == team) != (said == "HIT"):
                fixed = a["rule"] == LA.PLAY_RESULT and (a["match_key"], a["side"]) in play_fixed
                (notes if fixed else bad).append(f"{tag}: posted {said} on {team}, our data has {ours['winner']}"
                                                 + (" (corrected)" if fixed else " (NOT corrected)"))
            continue
        if a["rule"] in ("result", LA.CORRECTION):
            team = a["team_a"] if a["side"] == "a" else a["team_b"]
            ours = queries.our_series_result(a["team_a"], a["team_b"], a["start"]) if a["start"] else None
            if not ours:
                notes.append(f"{tag}: {team} - not in our data yet")
            elif ours["winner"] != team:
                (notes if a["rule"] == "result" and a["match_key"] in corrected else bad).append(
                    f"{tag}: posted {team}, our data has {ours['winner']}"
                    + (" (corrected)" if a["match_key"] in corrected else " (NOT corrected)"))
            continue
        mo = a["moment"]
        if mo is None or mo["ask"] is None:
            notes.append(f"{tag}: no rated moment to compare")
            continue
        price = net(mo["ask"], mo["fee_rate"])
        if abs(round(price, 4) - a["market_price"]) > 1e-4:
            bad.append(f"{tag}: logged {a['market_price']:.4f}, its moment's ask + fee {price:.4f}")
        hit, near = ask_matches_books(mo["ask"], mo["observed_at"], a["books"])
        if not hit:
            bad.append(f"{tag}: ask {mo['ask']} not on the stored books around it {near}")
    return bad, notes


def main(argv=None):
    ap = argparse.ArgumentParser(description="Replay / audit the live engine's Discord posts.")
    ap.add_argument("--db", action="store_true", help="audit the recorded posts in Neon (read only)")
    ap.add_argument("--days", type=int, default=30)
    a = ap.parse_args(argv)
    if a.db:
        bad, notes = audit(a.days)
        for x in notes:
            print("note:", x)
        for x in bad:
            print("MISMATCH:", x)
        print(f"engine posts: {len(bad)} mismatch(es), {len(notes)} note(s)")
        return 1 if bad else 0
    with open(FIXTURE, encoding="utf-8") as f:
        fails = replay(json.load(f))
    for x in fails:
        print("FAIL:", x)
    print(f"engine posts replay: {'OK' if not fails else f'{len(fails)} failure(s)'}")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
