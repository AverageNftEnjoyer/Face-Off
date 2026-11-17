#!/usr/bin/env python3
"""
odds_math.py -- the props tools' one copy of the odds math: American / decimal / implied
probability conversions, the book margin (overround), vig removal (proportional, power, Shin),
EV per unit, Kelly and limit prices. Pure functions, stdlib only, no I/O.

Moved out of props/props_series.py on 2026-11-16 (props_series re-exports every name), so
props_series, props_sheet (its devig and American conversion) and props_oddslog (its no-vig
books) share one implementation. Research and the owner's private sportsbook tools only:
nothing here reaches the site (checks/public_files.py forbids a site-building module to
import props/).
"""
import math


def american_to_decimal(american):
    a = float(american)
    if -100 < a < 100:
        raise ValueError("American odds are +100 or more, or -100 or less")
    return 1.0 + (a / 100.0 if a > 0 else 100.0 / -a)


def american_to_prob(american):
    """Implied probability (vig included) of American odds: -150 -> 0.6, +150 -> 0.4."""
    return 1.0 / american_to_decimal(american)


def decimal_to_prob(decimal):
    d = float(decimal)
    if d <= 1.0:
        raise ValueError("decimal odds are above 1")
    return 1.0 / d


def prob_to_decimal(p):
    """Fair decimal odds of probability p (no margin)."""
    if not 0.0 < p < 1.0:
        raise ValueError("probability must be in (0, 1)")
    return 1.0 / p


def decimal_to_american(decimal):
    d = float(decimal)
    if d <= 1.0:
        raise ValueError("decimal odds are above 1")
    return round((d - 1.0) * 100.0) if d >= 2.0 else round(-100.0 / (d - 1.0))


def prob_to_american(p):
    return decimal_to_american(prob_to_decimal(p))


def overround(implied):
    """Book margin of one market: sum of implied probabilities minus 1 (0.05 = 5%)."""
    return sum(implied) - 1.0


def devig(implied, method="proportional"):
    """Vig-free probabilities from one market's implied probabilities (all outcomes).
    proportional: q_i / sum(q). power: q_i ** k with k solved so they sum to 1 (puts more of
    the margin on longshots). shin: Shin's (1993) insider-trading model, z solved by bisection."""
    q = [float(x) for x in implied]
    if any(x <= 0 for x in q):
        raise ValueError("implied probabilities must be positive")
    s = sum(q)
    if method == "proportional" or abs(s - 1.0) < 1e-12:
        return [x / s for x in q]
    if method == "power":
        lo, hi = 0.01, 100.0
        for _ in range(200):
            k = (lo + hi) / 2.0
            if sum(x ** k for x in q) > 1.0:
                lo = k
            else:
                hi = k
        k = (lo + hi) / 2.0
        r = [x ** k for x in q]
        t = sum(r)
        return [x / t for x in r]
    if method == "shin":
        if s < 1.0:
            return [x / s for x in q]

        def probs(z):
            return [(math.sqrt(z * z + 4.0 * (1.0 - z) * x * x / s) - z) / (2.0 * (1.0 - z)) for x in q]
        lo, hi = 0.0, 0.999
        for _ in range(200):
            z = (lo + hi) / 2.0
            if sum(probs(z)) > 1.0:
                lo = z
            else:
                hi = z
        r = probs((lo + hi) / 2.0)
        t = sum(r)
        return [x / t for x in r]
    raise ValueError(f"unknown devig method {method!r}")


def ev(p, decimal):
    """Expected profit per 1 unit staked at decimal odds, if p is the true chance."""
    return p * float(decimal) - 1.0


def kelly(p, decimal, fraction=1.0):
    """Kelly stake as a share of the bank (0 when the bet has no edge), times `fraction`."""
    b = float(decimal) - 1.0
    if b <= 0:
        return 0.0
    f = (p * b - (1.0 - p)) / b
    return max(0.0, f) * fraction


def limit_decimal(p, edge_needed):
    """The worst decimal price still worth taking: EV per unit >= edge_needed at chance p,
    i.e. fair odds x (1 + edge_needed)."""
    return (1.0 + edge_needed) / p


def limit_american(p, edge_needed):
    return decimal_to_american(limit_decimal(p, edge_needed))
