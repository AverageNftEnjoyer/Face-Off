#!/usr/bin/env python3
"""
live_ev.py -- the per-play EV ratings (owner decision 2026-11-04; docs/research/ev-program-2026-11-04.md).

Pure: no network, no database, no clock. engine/live_state.py calls `rate_match` on a poll's prices and
serves the result, so the page and the alerts cannot disagree. Reads one table, engine/ev_table.json.

    logit P(focus team wins) = logit(mid of the focus team) + sum beta_k x_k(play)      all beta 0: the market is right
    sd^2 = x' Cov x; low and high are the estimate at z sd either way; the other side is 1 - P(focus).

  rating   green: the ask with its fee is at or under the low end. amber: under the estimate only. red: otherwise,
           and always above the table's max_ask or under its min_ask, with no limit (skeptic B1).
  limit    limit_now answers at this moment and this quote only: it is redone every poll, because a price that falls
           to it drags the estimate down too. It is shown on green and amber only (B5). `limit` is never shown.
           Limits are untested. `limit` asks whether any price holds up; only logged (ev_moments).
  mid      from the live book, (bid + ask) / 2, half (ask - bid) / 2, never a fixed half; a one-sided book is not rated (B2).
  no fade  the table keeps all its evidence (memory_days null): no ageing here, and the refit that will learn from
           ev_moments is a separate later step.

Growth: the table is one row per situation, fixed; a rating is computed per match and side, from memory, never stored
except at the fixed moments of ev_moments (live_state). Stdlib only.
"""
import hashlib
import json
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402

TABLE_PATH = os.path.join(paths.ROOT, "engine", "ev_table.json")
CLIP = (.02, .98)
HI = math.log(.80 / .20)
Z, MAX_ASK, MIN_ASK, FEE_RATE = 1.645, .90, .15, .05   # used only when the table does not say
MIN_POINTS = .02                 # the owner's bar: +2 points after costs, on the central estimate (alerts, stake guide)
# the stake guide (research staking_fn.py); a share of a bank, advice-free, never an amount
GREEN_CAP, AMBER_CAP, LOSS_BUDGET, MIN_STAKE = .01, .005, .0002, .001
MAX_SPREAD = float(os.environ.get("FACEOFF_ALERT_MAX_SPREAD") or .03)
MIN_DEPTH = float(os.environ.get("FACEOFF_ALERT_MIN_DEPTH") or 500)
NO_ESTIMATE = "No estimate right now"
LABELS = {"pre": "Before the start", "after_m1": "Just after map 1", "dog_won_m1": "Won map 1 as the underdog (unproven)",
          "map2": "Map 2, price dipped", "decider": "1-1, the decider", "decider_dip": "The decider, price dipped",
          "map1_dip": "Map 1, price dipped", "market": "In play"}


def load_table(path=None):
    """The table, or None when it is missing or malformed: every match then rates red with no estimate."""
    try:
        with open(path or TABLE_PATH, encoding="utf-8") as f:
            t = json.load(f)
        return t if isinstance(t, dict) and isinstance(t.get("sits"), dict) and t.get("table_version") else None
    except (OSError, ValueError):
        return None


def bar(t):
    """The +points bar an amber needs to post (the table's `min_points`, written by a refit; else MIN_POINTS)."""
    try:
        return float(t["min_points"]) if t and t.get("min_points") is not None else MIN_POINTS
    except (TypeError, ValueError):
        return MIN_POINTS


def thresholds(t):
    """Every threshold that decides a rating or a post, as the rules version hashes them."""
    t = t or {}
    return {"z": t.get("z", Z), "min_ask": t.get("min_ask", MIN_ASK), "max_ask": t.get("max_ask", MAX_ASK),
            "fee_rate": t.get("fee_rate", FEE_RATE), "min_points": bar(t), "max_spread": MAX_SPREAD,
            "min_depth": MIN_DEPTH}


def rules_version(t):
    """The rules in force: '<table_version>+<8 hex of the thresholds>' (ev_moments / edge_alerts.rules_version, the
    plays record's splits, ledger/ev_refit.py). None without a table."""
    if not t or not t.get("table_version"):
        return None
    h = hashlib.sha256(json.dumps(thresholds(t), sort_keys=True, separators=(",", ":")).encode()).hexdigest()[:8]
    return f"{t['table_version']}+{h}"


def logit(p):
    p = min(max(p, CLIP[0]), CLIP[1])
    return math.log(p / (1 - p))


def expit(x):
    return 1 / (1 + math.exp(-x))


def fee(a, rate=FEE_RATE):
    return rate * a * (1 - a)


def _gap(r):
    if r.get("m") is None:
        return 0.0
    return max(min(logit(r["m"]) - logit(r["p"]), 2.0), -2.0)


def _x_below_range(r, c):
    """The model leans to the underdog and the underdog's price is under the model's range for it."""
    if r.get("m") is None or r.get("mhi") is None:
        return 0.0
    return min(_gap(r), 0.0) if (1 - r["p"]) < (1 - r["mhi"]) else 0.0


def _val(key):
    def f(r, c):
        v = r.get(key)
        return 0.0 if v is None else float(v)
    return f


# Unknown features count 0 (no opinion): the engine does not know mstr_rem, mstr_dec, pick, big_dog or close_map yet.
X = {"int": lambda r, c: 1.0,
     "slope": lambda r, c: logit(r["p"]) - c["L0"],
     "hi80": lambda r, c: max(0.0, logit(r["p"]) - HI),
     "dog": lambda r, c: 1.0 if r.get("dog") else 0.0,
     "depth": lambda r, c: max(0.0, logit(r["B"]) - logit(r["p"])) - c["d0"],   # a price above its baseline is no dip
     "hi_base": lambda r, c: 1.0 if r.get("B") is not None and r["B"] >= .90 else 0.0,
     "model_dog": lambda r, c: min(_gap(r), 0.0),
     "model_fav": lambda r, c: max(_gap(r), 0.0),
     "below_range": _x_below_range,
     "bo1": lambda r, c: 1.0 if r.get("bo") == 1 else 0.0,
     "mstr_rem": _val("mstr_rem"), "mstr_dec": _val("mstr_dec"), "pick": _val("pick"),
     "big_dog": _val("big_dog"), "close_map": _val("close_map")}


def _bounds(t):
    return t.get("min_ask", MIN_ASK), t.get("max_ask", MAX_ASK)


def estimate(t, sit, r, side="focus"):
    """-> (estimate, low, high) for that side at the play's price r["p"] (the focus team's mid)."""
    s = t["sits"][sit]
    z = t.get("z", Z)
    x = [X[k](r, s["c"]) for k in s["spec"]]
    eta = logit(r["p"]) + sum(b * v for b, v in zip(s["beta"], x))
    var = sum(x[i] * s["cov"][i][j] * x[j] for i in range(len(x)) for j in range(len(x)))
    sd = math.sqrt(max(var, 0.0))
    if side == "focus":
        return expit(eta), expit(eta - z * sd), expit(eta + z * sd)
    return 1 - expit(eta), 1 - expit(eta + z * sd), 1 - expit(eta - z * sd)


def edge(t, sit, r, side, ask, half, strict=False, rate=FEE_RATE):
    """The estimated edge at an ask, in points of $1, on the central or the low-end estimate. A fill at this ask means
    the market moved there, so the estimate uses the price ask - half."""
    mid = ask - half
    q = dict(r, p=mid if side == "focus" else 1 - mid)
    ph, lo, _ = estimate(t, sit, q, side)
    return (lo if strict else ph) - ask - fee(ask, rate)


def rating(t, sit, r, side, ask, half, rate=FEE_RATE):
    """green: the ask clears on the low end. amber: on the central estimate only. red: not, or outside the floor and cap."""
    floor, cap = _bounds(t)
    if ask > cap or ask < floor:
        return "red"
    if edge(t, sit, r, side, ask, half, True, rate) >= 0:
        return "green"
    if edge(t, sit, r, side, ask, half, False, rate) >= 0:
        return "amber"
    return "red"


def limit_now(t, sit, r, side, rate=FEE_RATE):
    """At the current mid (r["p"]): the highest ask whose cost with fee is at most the estimate and the low end, capped
    at max_ask. -> (central, strict), each None under min_ask. For this quote only; the page caps it at the ask."""
    floor, cap = _bounds(t)
    ph, lo, _ = estimate(t, sit, r, side)

    def solve(f):
        a, b = 0.0, cap
        if b + fee(b, rate) <= f:
            return b
        for _ in range(40):
            c = (a + b) / 2
            if c + fee(c, rate) <= f:
                a = c
            else:
                b = c
        return a if a >= floor else None
    return solve(ph), solve(lo)


def limit(t, sit, r, side, ask_now, half, strict=False, rate=FEE_RATE):
    """The highest ask, to the tenth of a cent, that clears cost in the stretch that holds or lies under the current ask;
    None when no price between the floor and the cap does. Never shown (B5); logged to test limits later."""
    bottom, top = _bounds(t)
    if r.get("B") is not None and sit in ("map2", "decider_dip", "map1_dip"):   # no dip above its baseline
        if side == "focus":
            top = min(top, r["B"] + half)
        else:
            bottom = max(bottom, 1 - r["B"] + half)
    a, lo, now = int(round(top * 1000)), int(round(bottom * 1000)), int(round(ask_now * 1000))
    i = min(a, now)
    if i >= lo and edge(t, sit, r, side, i / 1000, half, strict, rate) >= 0:
        while i + 1 <= a and edge(t, sit, r, side, (i + 1) / 1000, half, strict, rate) >= 0:
            i += 1
        return i / 1000
    while i >= lo:
        if edge(t, sit, r, side, i / 1000, half, strict, rate) >= 0:
            return i / 1000
        i -= 1
    return None


def stake(word, net, est, low):
    """The stake guide, a share of a bank (research staking_fn.py, rules in order). red 0; under the +2 bar 0; green a
    quarter Kelly at the midpoint of the estimate and the low end, at most GREEN_CAP (owner: green is earned on price);
    amber the smallest of an eighth Kelly, AMBER_CAP and the stake whose expected loss at the low end is LOSS_BUDGET.
    Under MIN_STAKE: 0. The research's day caps (3% amber, 8% in all) span matches, so the page states them instead."""
    if word not in ("green", "amber") or est - net < MIN_POINTS or net >= 1:   # the stake guide keeps the owner's bar
        return 0.0
    if word == "green":
        s = min(.25 * ((est + low) / 2 - net) / (1 - net), GREEN_CAP)
    else:
        loss = max(net - low, 0.0) / net
        s = min(.125 * (est - net) / (1 - net), LOSS_BUDGET / loss if loss > 0 else AMBER_CAP, AMBER_CAP)
    return round(s, 4) if s >= MIN_STAKE else 0.0


def quality(q):
    """A price worth an alert: live, and with money behind it (a snapshot side, live_state.State._side)."""
    return (not q["stale"] and q["best_ask"] is not None and q["best_bid"] is not None
            and q["spread"] is not None and q["spread"] <= MAX_SPREAD
            and q["ask_depth_usd"] is not None and q["ask_depth_usd"] >= MIN_DEPTH)


def call_for(raw, team_a, team_b):
    """The published call (live_alerts.read_calls, viewer build's mkt-calls.json) turned to this market's team a:
    {"p", "lo", "hi"}, or None. No call, or a malformed one, means no model input, never an error."""
    try:
        p, lo, hi = float(raw["p"]), float(raw["lo"]), float(raw["hi"])
        if not (0 <= lo <= p <= hi <= 1):
            return None
        if (raw["a"], raw["b"]) == (team_a, team_b):
            return {"p": p, "lo": lo, "hi": hi}
        if (raw["b"], raw["a"]) == (team_a, team_b):
            return {"p": 1 - p, "lo": 1 - hi, "hi": 1 - lo}
    except (KeyError, TypeError, ValueError):
        pass
    return None


def _block(word, reason, est=None, low=None, high=None, net=None, lim=None, share=0.0):
    r4 = lambda v: None if v is None else round(v, 4)  # noqa: E731
    return {"rating": word, "estimate": r4(est), "low": r4(low), "high": r4(high),
            "points": None if est is None or net is None else round(est - net, 4),
            "ev": None if est is None or net is None or net <= 0 else round(est / net - 1, 4),
            "limit_now": r4(lim), "net": r4(net), "stake": share, "reason": reason}


def _book(q):
    """(bid, ask), both real and in order, or None (a one-sided or crossed book is not rated)."""
    try:
        bid, ask = float(q["bid"]), float(q["ask"])
    except (KeyError, TypeError, ValueError):
        return None
    return (bid, ask) if 0 < bid <= ask < 1 and math.isfinite(bid + ask) else None


def _rate_side(t, sit, label, r, side, q):
    """One side's block plus what ev_moments logs beyond it. sit None: the market-right estimate, always red."""
    book = _book(q)
    if q.get("stale"):
        return _block("red", "Price is stale"), {}
    if book is None:
        return _block("red", "One-sided book, no estimate"), {}
    bid, ask = book
    mid, half = (bid + ask) / 2, (ask - bid) / 2
    rate = q["rate"] if q.get("rate") is not None else t.get("fee_rate", FEE_RATE)
    net = ask + fee(ask, rate)
    if sit is None:
        return _block("red", f"{label}: no estimate beyond the market's price", est=mid, net=net), {"mid": mid}
    row = dict(r, p=mid if side == "focus" else 1 - mid)
    est, low, high = estimate(t, sit, row, side)
    word = rating(t, sit, row, side, ask, half, rate)
    central, strict = limit_now(t, sit, row, side, rate)
    extra = {"mid": mid, "limit_central": central, "limit_strict": strict, "row": row, "sit_side": side, "half": half, "rate": rate}
    floor, cap = _bounds(t)
    if ask > cap:
        return _block("red", f"Price above {cap * 100:.0f}¢: a win pays too little", est, low, high, net), extra
    if ask < floor:
        return _block("red", f"Price under {floor * 100:.0f}¢: too thin to rate", est, low, high, net), extra
    if word == "red":
        return _block("red", "Estimate is under the price after costs", est, low, high, net), extra
    # the highest price worth paying now, in the same unit as the price shown, with its fee
    lim = None if central is None else central + fee(central, rate)
    why = "Low end clears costs, unproven" if word == "green" else "Range includes a loss"
    return _block(word, why, est, low, high, net, lim, stake(word, net, est, low)), extra


def _all_red(t, sit, label, focus, reason):
    return {"sit": sit, "label": label, "focus": focus, "table_version": t.get("table_version") if t else None,
            "rules_version": rules_version(t), "a": _block("red", reason), "b": _block("red", reason), "detail": {"a": {}, "b": {}}}


def _rate(t, state, bo, closed, qa, qb, focus, case, call):
    if t is None:
        return _all_red(t, "market", LABELS["market"], focus, NO_ESTIMATE)
    if closed:
        return _all_red(t, "market", "Market closed", focus, "Market closed")
    label, r = None, {}
    if state == "pre":
        sit, label = "pre", LABELS["pre"]
        r = {"bo": bo}
        if call and focus:
            r.update({"m": call["p"], "mlo": call["lo"], "mhi": call["hi"]} if focus == "a"
                     else {"m": 1 - call["p"], "mlo": 1 - call["hi"], "mhi": 1 - call["lo"]})
    elif state != "live":
        return _all_red(t, "market", "Match over", focus, "Match over")
    elif bo != 3:
        # no in-play estimate at all for these: the table's in-play situations are BO3 only
        return _all_red(t, "market", LABELS["market"], focus, f"No in-play estimate for a best of {bo or '?'}")
    elif not case or case.get("sit") in (None, "market"):
        sit, label, focus = None, (case or {}).get("label") or LABELS["market"], (case or {}).get("focus") or focus
    else:
        sit, label, focus = case["sit"], case.get("label") or LABELS.get(case["sit"]), case["focus"]
        r = {"B": case.get("baseline"), "dog": bool(case.get("dog"))}
    if sit is not None and sit not in t["sits"]:
        sit = None
    out = {"sit": sit or "market", "label": label, "focus": focus, "table_version": t["table_version"],
           "rules_version": rules_version(t), "detail": {}}
    for me, q in (("a", qa), ("b", qb)):
        role = "focus" if me == focus else "other"
        out[me], out["detail"][me] = _rate_side(t, sit, label, r, role, q)
    return out


def rate_match(t, state, bo, closed, qa, qb, focus, case=None, call=None):
    """Both sides of one series market. qa, qb: {"bid", "ask", "rate" (fee rate or None), "stale"}. focus: "a" or "b", the
    team the table's pre-match row is oriented to (fixed per match by live_state). case: live_state.case_for. call: call_for.
    -> {"sit", "label", "focus", "table_version", "a": block, "b": block, "detail": what ev_moments logs}.
    Bad data never raises: every side then rates red with no estimate."""
    try:
        return _rate(t, state, bo, closed, qa, qb, focus, case, call)
    except (ArithmeticError, AttributeError, IndexError, KeyError, TypeError, ValueError):
        return _all_red(t, "market", LABELS["market"], focus, NO_ESTIMATE)


def best(rates):
    """The better side for the list of other matches: green, then amber, by points. -> (side, block) or (None, None)."""
    rank = {"green": 0, "amber": 1}
    got = [(s, rates[s]) for s in ("a", "b") if rates[s]["rating"] in rank]
    if not got:
        return None, None
    return min(got, key=lambda x: (rank[x[1]["rating"]], -(x[1]["points"] or 0)))
