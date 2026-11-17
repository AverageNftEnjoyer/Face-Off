#!/usr/bin/env python3
"""
price_rules.py -- the shared rating rule for a model chance against a price: the safety margin by market
type (SAFETY x the call's RELIABILITY), the limit price (the worst decimal price whose EV per 1 still
clears the margin: (1 + margin) / p) and green / amber / red (shown to readers as Green / Monitor / Pass).
Nothing is thrown out: every line gets a limit and a colour. rate_full() adds the extra caps (the one
backtested spot, BO3 under 2.5, held at amber / Monitor until the forward log supports it), so the card,
the sheet and later Discord share one rule. One implementation, used by the price sheet
(props/props_sheet.py, which imports it back; moved from there on 2026-11-10 so model/ never imports edge/)
and the simulator's card (model/sim.py). Pure, stdlib only, no data.
"""

# --- the safety margins: EV per $1 a line must clear for green, by market type --------------------------------------
# Wider where the model is less tested or the outcome noisier. None of these is fitted; each is a starting guess to be
# replaced by what the log's settled lines show (outcome minus price by type). Multiplied by RELIABILITY below.
SAFETY = {
    "winner":         .03,   # series winner: the published model, walk-forward tested and scored by the ledger
    "map_winner":     .05,   # one map: veto + map ratings; tested less than the series and noisier
    "total_maps":     .05,   # from the scoreline (map chances treated as the model links them); not scored on its own
    "map_handicap":   .05,   # series +/-1.5 maps: same scoreline as total maps
    "correct_score":  .08,   # one cell of the scoreline: small chances, small errors cost a lot of EV
    "round_handicap": .08,   # round margins: newer model, untested against results
    "total_rounds":   .08,   # round totals: newer model, untested; overtime makes the tails fat
    "reg_1x2":        .10,   # regulation draw (12-12): a rare outcome the model has never been scored on
    "pistol":         .10,   # pistol rounds: close to a coin flip, the model knows little beyond team strength
    "winner_total":   .12,   # map winner & total rounds: a joint outcome, two untested pieces multiplied
}
DEFAULT_SAFETY = .10
# The match's reliability letter (prediction "reliability": H / M / L, from data depth): thinner data, wider margin.
RELIABILITY = {"H": 1.0, "M": 1.25, "L": 1.5}


def ev_per_dollar(p, d):
    return p * d - 1


def safety_for(kind, match):
    return SAFETY.get(kind, DEFAULT_SAFETY) * RELIABILITY.get((match.get("reliability") or "M")[:1], 1.25)


def rate(p, d, margin):
    """(EV/$1, limit decimal, word, low end)."""
    ev = ev_per_dollar(p, d)
    lim = (1 + margin) / p if p > 0 else None
    word = "green" if lim and d >= lim - 1e-9 else "amber" if ev > 0 else "red"
    return ev, lim, word, p / (1 + margin)


# --- the Stake backtest's caps (docs/research/props-stake-backtest-2026-11-10.md) -------------------------------------
# Stake's usual two-way margin and the one spot that held in both periods. The spot's limit is the doc's rule: Stake's
# price must be at least 1 / ((p - gap) x (1 + margin)), i.e. our chance beats Stake's no-vig chance by `gap`. Rated
# amber (Monitor) at most, never green, until the forward log (props/props_oddslog.py) supports it.
STAKE_MARGIN = 0.082
SPOT_UNDER25 = {
    "kind": "total_maps", "line": 2.5, "outcome": "under", "best_of": 3, "gap": 0.06, "margin": STAKE_MARGIN,
    "rating": "amber", "close_fav": 0.60, "default_price": 1.85,
    "label": "BO3 under 2.5 — backtested spot (Stake, 352 plays, +13.2%, holdout +8.0%, Monitor)",
}


def limit_vs_book(p, gap, margin):
    """The worst decimal price at which chance p still beats a book's proportional no-vig chance by `gap`, when
    the book's two-way margin is `margin`: price >= 1 / ((p - gap) x (1 + margin)). None when p <= gap
    (props/props_series re-exports it)."""
    if p - gap <= 0:
        return None
    return 1.0 / ((p - gap) * (1.0 + margin))


def spot_limit(p, rule=SPOT_UNDER25):
    """The spot's limit price for our chance p."""
    return limit_vs_book(p, rule["gap"], rule["margin"])


def is_spot_market(kind, line, best_of, rule=SPOT_UNDER25):
    return kind == rule["kind"] and best_of == rule["best_of"] and line is not None and abs(line - rule["line"]) < 1e-9


def spot_rating(outcome, rating, d, probs, rule=SPOT_UNDER25):
    """The spot rule on one outcome of the spot's market, given the usual rating. -> {"spot_p", "spot_limit",
    "spot"} for every outcome, plus "limit_decimal" and "rating" for the rule's outcome: its limit is the spot's;
    at or above it the line is the spot, rated rule["rating"] (amber), never green; below it the usual rating,
    capped at amber. The other outcome keeps its rating."""
    p_rule = (probs or {}).get(rule["outcome"])
    lim = spot_limit(p_rule) if p_rule is not None else None
    out = {"spot_p": p_rule, "spot_limit": lim, "spot": False}
    if outcome != rule["outcome"]:
        return out
    out["spot"] = bool(lim and d >= lim - 1e-9)
    out["limit_decimal"] = lim
    out["rating"] = rule["rating"] if out["spot"] else ("amber" if rating == "green" else rating)
    return out


def rate_full(kind, line, best_of, outcome, p, d, margin, probs=None):
    """rate() with every extra cap. -> (EV/$1, limit decimal, word, low end, extra): `extra` is spot_rating's dict
    on the spot's market (empty elsewhere); the limit and the word are the capped ones."""
    ev, lim, word, low = rate(p, d, margin)
    extra = {}
    if is_spot_market(kind, line, best_of):
        extra = spot_rating(outcome, word, d, probs)
        lim, word = extra.get("limit_decimal", lim), extra.get("rating", word)
    return ev, lim, word, low, extra
