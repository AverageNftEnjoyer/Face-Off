#!/usr/bin/env python3
"""
props_sheet.py -- a local price sheet for a sportsbook's CS2 sub-markets (owner tool; nothing reaches the site).

For one match in the local bundle (viewer/data-bundle.json): the model's fair price for every market it can price,
and, for the book's lines pasted in plain text, the book's margin, the de-vigged book chance, the model's chance,
the edge, EV per $1, a LIMIT PRICE (the worst price still worth taking) and green / amber / red. Nothing is thrown
out: every line gets a limit and a colour. Gaps in markets, do your own research: nothing here is proven.

USAGE (repo root)
  python edge/props_sheet.py --match "Vitality vs Falcons"            fair prices only
  python edge/props_sheet.py --match 2ed289a72e76 --lines lines.txt    rate the book's lines (or pipe them on stdin
                                                                       with --lines -)
  python edge/props_sheet.py --match ... --lines lines.txt --log       ... and append each rated line to the log
  python edge/props_sheet.py --settle                                  fill in results of finished matches from the
                                                                       bundle; outcome minus price and ROI by market
                                                                       type, favourite / underdog and colour
  --match takes a fixture id, an event match id (e.g. blast-rivals-fall-2026-2) or "Team A vs Team B" (any alias).

THE LINES FORMAT (one market per line; case, commas, slashes, brackets and "|" are ignored; # starts a comment)
  [scope] <market words> <selection> [line] <price> <selection> [line] <price> ...
  scope      series (default) | map1 | map 2 | m3
  price      American (+190, -244) or decimal (2.90); the last number of a selection is its price, a number
             before it is its line; a selection without a line takes the line given before the first selection
             (handicaps: negated for the other side)
  selection  a team (name or alias: vitality, vit, falcons, navi ...), over / under (o / u), draw (x), a score (2-1)
  Markets and examples:
    winner vitality -244 falcons +190                       series winner (also: ml, moneyline, match winner)
    map1 winner vitality -150 falcons +120                  map winner (map 3 is void if not played)
    total maps over 2.5 +102 under -125                     total maps (also "total maps 2.5 over +102 under -125")
    handicap vitality -1.5 +138 falcons +1.5 -172           series map handicap (also hcap, spread)
    correct score 2-0 +180 2-1 +250 1-2 +400 0-2 +500       scores from the first-named team's view, or name one:
                                                            "correct score falcons 2-1 +450"
    map1 handicap vitality -2.5 -111 falcons +2.5 -116      round handicap on a map (also "map1 round handicap")
    map1 total over 21.5 -109 under -119                    total rounds on a map (overtime counts)
    map1 1x2 vitality -130 draw +600 falcons +154           regulation 1x2 (excl. OT: a 12-12 map is the draw)
    pistol map1 first vitality -132 falcons -103            pistol round: first (round 1) or second (round 13)
    map1 winner & total vitality over 21.5 +600 falcons under 21.5 +900     map winner & total rounds combo
  Sides with no names take the match's order: "map1 handicap (-2.5) -111 / (2.5) -116" is team A, then team B
  (a warning says so). Words the parser does not know are listed, never silently used.

THE NUMBERS (per outcome)
  implied   1 / decimal price.  margin   the book's overround on the market (sum of implied - 1), shown when every
  outcome of the market is pasted.  no-vig   implied scaled to sum to 1 (proportional); with one side pasted, the
  raw implied stands in.  edge   model - no-vig.  EV/$1   model x decimal - 1.
  limit     the worst price at which EV/$1 still clears the market type's safety margin: decimal (1 + margin) / model.
  rating    Green (key green): the offered price is at or better than the limit. Monitor (amber): EV > 0 but inside the
            margin. Pass (red): EV <= 0. The log and --json keep the keys; "word" is the shown label.
  stake backtest   each market's one-line verdict from docs/research/props-stake-backtest-2026-11-10.md (ratings
            unchanged). The one spot that held, BO3 under 2.5 maps (SPOT_UNDER25): its limit is 1 / ((p - 0.06) x 1.082),
            p = props_series' 2-0-either-way chance, Stake's margin 8.2%; at or above it the under is the spot, rated
            Monitor, never Green until the forward log (edge/props_oddslog.py) supports it; the close-match condition
            (book favourite under 60%, Stake's default 1.85 / 1.85) is shown as context, with the correlation note.
  stake     the engine's stake guide (engine/live_ev.stake), as a share of a bank: green 1/4 Kelly at the midpoint of
            the model and its low end (model / (1 + margin)), capped at 1%; amber the smallest of 1/8 Kelly, 0.5% and a
            loss budget; red 0; under +2 points 0. A guide, not advice.

THE BOOK: clash.gg, its lines pasted here by hand; never fetched, and kept apart from the Polymarket work (edge/
  market_*.py, engine/): nothing here reads or writes Polymarket data.

MODELS (an adapter: a market with no pricer shows "no model", never a guess)
  edge/props_series.py (series winner, maps total and handicap, correct score, map winners) and edge/props_rounds.py
  (round totals and handicaps, regulation 1x2, winner & total) when present; a missing or failing module falls back:
  series-level markets to the bundle's own published scoreline and map chances (the "bundle" source, the model the
  site shows), round markets to "no model". Pistol rounds: no model (owner), shown with the book's numbers only.
  With props_series present its per-slot map chance also feeds props_rounds (MAP_FROM_SERIES), so a map's round
  lines and its map-winner price agree.

CORRELATION: lines with positive EV that ride on the same outcome (one team winning, the series going short or long)
are grouped and flagged: count them as one edge and stake the group at most the largest single stake.

THE LOG (--log): one JSON line per rated line, to LOG_PATH (.claude/props/props_log.jsonl: git-ignored and outside
data/, because data/ is synced to Neon by db/datasync.py push). --settle rewrites it with results. Pistol rounds
have no result data in the bundle: they stay open.

Growth: the sheet reads one match; the log grows per line rated (a few hundred bytes each), local only. Stdlib only;
no network.
"""
import argparse
import datetime as dt
import importlib
import json
import math
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402

try:
    import live_ev   # the engine's stake guide; same caps as the Market tab
except Exception:    # pragma: no cover - the sheet still works without it
    live_ev = None

BUNDLE_PATH = os.path.join(paths.VIEWER, "data-bundle.json")
ALIASES_PATH = os.path.join(paths.DATA, "team_aliases.json")
LOG_PATH = os.path.join(paths.ROOT, ".claude", "props", "props_log.jsonl")

# --- the safety margins and the rating rule: model/price_rules.py (SAFETY, DEFAULT_SAFETY, RELIABILITY, safety_for,
# rate, ev_per_dollar), one implementation shared with the simulator (model/sim.py card); imported back here.
from price_rules import SAFETY, DEFAULT_SAFETY, RELIABILITY, ev_per_dollar, safety_for, rate  # noqa: E402,F401
BIG_EDGE = .10   # model minus no-vig at or past this: the row is marked "check" (rating unchanged; nothing is dropped)

# The words a reader sees for the internal ratings (owner, 2026-11-10; the site's MK_WORD and engine/live_alerts.WORD
# say the same): green stays Green, amber is Monitor, red is Pass. Keys in the log and --json stay green/amber/red.
WORD = {"green": "Green", "amber": "Monitor", "red": "Pass"}

# --- the Stake backtest (docs/research/props-stake-backtest-2026-11-10.md) ------------------------------------------
# The spot rule (STAKE_MARGIN, SPOT_UNDER25, its limit and its amber / Monitor cap) is model/price_rules.py's, shared
# with the simulator's card (model/sim.py); imported back here.
from price_rules import STAKE_MARGIN, SPOT_UNDER25, spot_limit, is_spot_market, spot_rating  # noqa: E402,F401
# One line per market type: what the Stake backtest found (same doc). Ratings are unchanged by these notes.
STAKE_VERDICT = {
    "winner":         "failed in holdout: Stake's close beat us at every gap (-6 to -13%)",
    "map_winner":     "failed in holdout (-6% at a 2-point gap, -2% at 8)",
    "total_maps":     "BO3 under 2.5 is the one spot that held (see below); the over and BO5 lines: untested alone",
    "map_handicap":   "failed in holdout (-11 to -14%); favourite -1.5 is the under 2.5 bet again",
    "correct_score":  "watch: +13% [-18, +47] on 80 plays, holdout mixed; Stake's margin here is ~18%",
    "round_handicap": "watch: underdog + rounds at Stake's OPEN only (holdout +12% [-5, +33], 8 fixtures); "
                      "nothing held at the close",
    "total_rounds":   "failed in holdout (-1 to -3%)",
    "reg_1x2":        "untested (Stake's overtime market: no edge, -4%)",
    "pistol":         "untested: no round results to settle on",
    "winner_total":   "untested",
}


KIND_LABEL = {"winner": "Series winner", "map_winner": "Map winner", "total_maps": "Total maps",
              "map_handicap": "Map handicap", "correct_score": "Correct score", "round_handicap": "Round handicap",
              "total_rounds": "Total rounds", "reg_1x2": "1x2 excl. OT", "pistol": "Pistol",
              "winner_total": "Map winner & total"}
TEAM_KINDS = {"winner", "map_winner", "map_handicap", "round_handicap", "pistol"}
LINE_KINDS = {"total_maps", "map_handicap", "round_handicap", "total_rounds", "winner_total"}
# Owner, 2026-11-09: pistol lines have no model; they are read, shown with the book's numbers, logged, never priced.
UNPRICED = {"pistol"}
MAP_KINDS = {"map_winner", "round_handicap", "total_rounds", "reg_1x2", "pistol", "winner_total"}


# --- odds math (edge/props_series.py owns the shared math; the sheet uses its devig and the same formulas) ----------
try:
    import props_series as _PS
except Exception:   # missing or half-written: the formulas below stand alone
    _PS = None


def american_to_decimal(a):
    a = float(a)
    if -100 < a < 100:
        raise ValueError(f"not an American price: {a}")
    return 1 + a / 100 if a > 0 else 1 + 100 / -a


def decimal_to_american(d):
    if d is None or d <= 1:
        return None
    return (d - 1) * 100 if d >= 2 else -100 / (d - 1)


def fmt_american(d):
    a = decimal_to_american(d)
    if a is None:
        return "  n/a"
    a = round(a)
    return f"+{a}" if a > 0 else str(a)


def devig(implied):
    """Proportional de-vig: each implied chance over their sum (props_series.devig when it is present)."""
    if _PS is not None and hasattr(_PS, "devig"):
        try:
            return _PS.devig(implied, "proportional")
        except Exception:
            pass
    s = sum(implied)
    return [x / s for x in implied] if s > 0 else implied


def stake_share(word, d, p, low):
    """The engine's stake guide on a book price: net cost 1 / d, model p, low end `low`."""
    if live_ev is None:
        return 0.0
    try:
        return live_ev.stake(word, 1 / d, p, low)
    except Exception:
        return 0.0


# --- the bundle ------------------------------------------------------------------------------------------------------
def load_bundle(path=None):
    with open(path or BUNDLE_PATH, encoding="utf-8") as f:
        return json.load(f)


def _simplify(s):
    s = re.sub(r"[^a-z0-9 ]+", " ", (s or "").lower())
    return " ".join(s.split())


def team_aliases(name):
    """Every lower-case phrase that names `name`: the name, its aliases file entries, and the name without a leading
    "team" or trailing esports / gaming."""
    out = {_simplify(name)}
    try:
        with open(ALIASES_PATH, encoding="utf-8") as f:
            al = json.load(f).get("aliases", {})
    except (OSError, ValueError):
        al = {}
    out.update(_simplify(a) for a in al.get(name, []))
    w = _simplify(name).split()
    if len(w) > 1 and w[0] == "team":
        out.add(" ".join(w[1:]))
    while len(w) > 1 and w[-1] in ("esports", "gaming", "team", "club", "gg"):
        w = w[:-1]
        out.add(" ".join(w))
    return {a for a in out if a}


def _all_teams(bundle):
    names = set(bundle.get("data", {}).get("teams", {}))
    for f in bundle.get("fixtures", []):
        names.update((f.get("team_a"), f.get("team_b")))
    names.discard(None)
    return names


def resolve_team(text, bundle):
    """A typed team name -> the bundle's name, or None (none or several match)."""
    t = _simplify(text)
    hits = [n for n in _all_teams(bundle) if t in team_aliases(n)]
    if len(hits) == 1:
        return hits[0]
    if not hits:
        hits = [n for n in _all_teams(bundle) if any(t in a.split() or a.startswith(t) for a in team_aliases(n))]
    return hits[0] if len(hits) == 1 else None


def _scorelines(bo):
    """Scorelines in the bundle's order (team A's view): A wins with B on 0..w-1 maps, then B wins, A on w-1..0."""
    w = bo // 2 + 1
    return [f"{w}-{k}" for k in range(w)] + [f"{k}-{w}" for k in range(w - 1, -1, -1)]


def _from_fixture(f):
    p = f.get("prediction") or {}
    return {"source": "fixture", "fixture_id": f.get("fixture_id"), "event_id": None, "event": f.get("event"),
            "team_a": f["team_a"], "team_b": f["team_b"], "best_of": f.get("best_of") or 3, "when": f.get("when"),
            "day": f.get("day"), "finished": False, "p_a": p.get("win_prob_a"),
            "scoreline": p.get("scoreline_probs") or {}, "map_probs": p.get("map_win_prob_a") or [],
            "maps": p.get("veto_maps") or [], "reliability": p.get("reliability") or "M", "ci_90": p.get("ci_90"),
            "raw": f}


def _from_event(e, m, vmaps=None):
    p = m.get("pred") or {}
    bo = m.get("bo") or 3
    # Use the same actual-format expansion as fixtures: BO3 vp / p are not
    # BO1 or BO5 probabilities, and published marginals are not latent inputs.
    from build_bundle import expand_pred
    expanded = expand_pred(p, bo, vmaps) if p else {}
    return {"source": "event", "fixture_id": None, "event_id": m.get("id"), "event": e.get("name"),
            "team_a": m.get("t1"), "team_b": m.get("t2"), "best_of": bo, "when": m.get("when"), "day": m.get("day"),
            "finished": bool(m.get("finished")), "p_a": expanded.get("win_prob_a"),
            "scoreline": expanded.get("scoreline_probs") or {}, "map_probs": expanded.get("map_win_prob_a") or [],
            "maps": expanded.get("veto_maps") or [], "reliability": p.get("r") or "M", "ci_90": expanded.get("ci_90"), "raw": m,
            "result": m if m.get("finished") else None}


def _event_matches(bundle):
    for e in bundle.get("data", {}).get("events", []):
        for m in e.get("matches", []):
            if m.get("t1") and m.get("t2"):
                yield e, m


def find_match(bundle, query):
    """A fixture id, event match id or "A vs B" -> the match (prefer unfinished, then the soonest); None if not found.
    Fixture and event entries for the same match are joined (the fixture's prediction, the event's id)."""
    q = query.strip()
    for f in bundle.get("fixtures", []):
        if f.get("fixture_id") == q:
            return _join(bundle, _from_fixture(f))
    for e, m in _event_matches(bundle):
        if m.get("id") == q:
            return _join(bundle, _from_event(e, m, bundle.get("data", {}).get("vmaps") or []))
    parts = re.split(r"\s+(?:vs\.?|v|-|x|@)\s+", q, flags=re.I)
    if len(parts) != 2:
        return None
    ta, tb = resolve_team(parts[0], bundle), resolve_team(parts[1], bundle)
    if not ta or not tb:
        raise SystemExit(f"team not recognised: {parts[0] if not ta else parts[1]!r}")
    pair = {ta, tb}
    cands = [_from_fixture(f) for f in bundle.get("fixtures", []) if {f.get("team_a"), f.get("team_b")} == pair]
    cands += [_from_event(e, m, bundle.get("data", {}).get("vmaps") or [])
              for e, m in _event_matches(bundle) if {m["t1"], m["t2"]} == pair]
    if not cands:
        return None
    live = sorted((c for c in cands if not c["finished"]),
                  key=lambda c: ((c.get("when") or c.get("day") or "")[:16], c["source"] != "fixture"))
    done = sorted((c for c in cands if c["finished"]), key=lambda c: c.get("when") or "", reverse=True)
    return _join(bundle, (live or done)[0])


def _join(bundle, m):
    """Fill the other id (fixture <-> event match) for the same pair and day."""
    pair, day = {m["team_a"], m["team_b"]}, (m.get("when") or m.get("day") or "")[:10]
    if not m.get("event_id"):
        for e, em in _event_matches(bundle):
            if {em["t1"], em["t2"]} == pair and (em.get("when") or em.get("day") or "")[:10] == day:
                m["event_id"] = em.get("id")
                m["finished"] = m["finished"] or bool(em.get("finished"))
                if em.get("finished"):
                    m["result"] = em
    if not m.get("fixture_id"):
        for f in bundle.get("fixtures", []):
            if {f.get("team_a"), f.get("team_b")} == pair and (f.get("when") or f.get("day") or "")[:10] == day:
                m["fixture_id"] = f.get("fixture_id")
                if not m.get("scoreline"):
                    m.update({k: v for k, v in _from_fixture(f).items() if k in ("scoreline", "map_probs", "p_a")})
    return m


# --- markets ---------------------------------------------------------------------------------------------------------
def market_key(kind, mp=0, line=None):
    """The canonical key: kind, @m<map>, [line]. Handicap lines are team A's. Pistol's line is the half (1 or 2)."""
    k = kind + (f"@m{mp}" if mp else "")
    return k + (f"[{line:g}]" if line is not None else "")


def parse_key(key):
    m = re.fullmatch(r"([a-z_0-9]+?)(?:@m(\d))?(?:\[([-+0-9.]+)\])?", key)
    if not m:
        return None
    return m.group(1), int(m.group(2) or 0), (float(m.group(3)) if m.group(3) else None)


def outcome_label(match, kind, out, line):
    a, b = match["team_a"], match["team_b"]
    name = {"a": a, "b": b}
    if kind in ("map_handicap", "round_handicap"):
        ln = line if out == "a" else -line
        return f"{name[out]} {ln:+g}"
    if kind in ("total_maps", "total_rounds"):
        return f"{out} {line:g}"
    if kind == "winner_total":
        t, ou = out.split("_")
        return f"{name[t]} & {ou} {line:g}"
    if kind == "reg_1x2" and out == "draw":
        return "draw (12-12)"
    if kind == "correct_score":
        x, y = out.split("-")
        return f"{a} {x}-{y}" if int(x) > int(y) else f"{b} {y}-{x}"
    return name.get(out, out)


# --- the bundle's own pricer (series-level markets from the published scoreline) -------------------------------------
def bundle_series(match, kind, mp, line):
    """{outcome: p} for series-level markets from the scoreline the site publishes, or None."""
    sl = {k: v for k, v in (match.get("scoreline") or {}).items() if v is not None}
    if kind == "map_winner":
        mps = match.get("map_probs") or []
        if 1 <= mp <= len(mps) and mps[mp - 1] is not None:
            return {"a": mps[mp - 1], "b": 1 - mps[mp - 1]}
        return None
    if not sl:
        return None
    tot = sum(sl.values())
    cells = [(int(k.split("-")[0]), int(k.split("-")[1]), v / tot) for k, v in sl.items()]
    if kind == "winner":
        pa = sum(p for x, y, p in cells if x > y)
        return {"a": pa, "b": 1 - pa}
    if kind == "total_maps" and line is not None:
        over = sum(p for x, y, p in cells if x + y > line)
        return None if float(line).is_integer() else {"over": over, "under": 1 - over}
    if kind == "map_handicap" and line is not None and not float(line).is_integer():
        pa = sum(p for x, y, p in cells if x + line > y)
        return {"a": pa, "b": 1 - pa}
    if kind == "correct_score":
        return {f"{x}-{y}": p for x, y, p in cells}
    return None


# --- the adapters for the pricers -------------------------------------------------------------------------------------
# props_series (agent A) keys: series, score, maps_total:<L>, maps_hcap:<a|b>:-<h>, map:<k>. props_rounds (agent B), per
# map: total:<L>, hcap_a:<H>, reg_1x2, winner_total:<L>. Pistol is never priced (UNPRICED). A module that is missing
# or fails leaves its markets to the bundle source or "no model"; it never stops the sheet.
# Which map chance feeds the round model: props_series' slot chance (MAP_FROM_SERIES True), so a map's round lines and
# its map-winner price come from the same number. props_series prices slots "flat" (its backtest: the simulated veto
# names the first map played about 1 time in 5), so the map is not named to props_rounds then (its population CT edge).
MAP_FROM_SERIES = True


def _import(name):
    try:
        return importlib.import_module(name)
    except ImportError:
        return None
    except Exception as e:   # a half-written module must not stop the sheet
        print(f"note: {name} did not load ({type(e).__name__}: {e}); its markets fall back", file=sys.stderr)
        return None


def _series_input(match, bundle, ps):
    """The match in props_series' input shape: {"bo", "t1", "t2", "pred"} with t1 = team A."""
    raw = match.get("raw") or {}
    if match["source"] == "event" and raw.get("pred"):
        pred = raw["pred"]
    else:   # a fixture: its prediction in the page's pred field names
        p = raw.get("prediction") or {}
        sl = p.get("scoreline_probs") or {}
        pred = {"p": p.get("win_prob_a"), "s": [sl.get(k) for k in _scorelines(match["best_of"])],
                "vm": p.get("veto_maps"), "vp": p.get("map_win_prob_a"),
                "ls": p.get("map_slot_latent_a")}
        # A fixture can be read without its event entry. Its readable fields
        # already use the actual format, so restore that format's target and
        # latent parameters instead of treating every fixture as a BO3.
        if match["best_of"] == 1:
            pred["pf"] = [p.get("win_prob_a"), None]
        elif match["best_of"] == 5:
            pred.update({"pf": [None, p.get("win_prob_a")],
                         "p5": p.get("map_win_prob_a"), "l5": p.get("map_slot_latent_a"),
                         "m5": p.get("veto_maps"), "s5": pred["s"]})
        for e, m in _event_matches(bundle):   # the event entry carries pf / vd when there is one
            if m.get("id") == match.get("event_id") and m.get("pred"):
                pred = m["pred"]
    if hasattr(ps, "decode_pred"):
        try:
            pred = ps.decode_pred(pred, bundle.get("data", {}).get("vmaps") or [])
        except Exception:
            pass
    return {"bo": match["best_of"], "t1": match["team_a"], "t2": match["team_b"], "pred": pred}


def series_book(match, bundle):
    """props_series' markets in canonical keys."""
    ps = _import("props_series")
    if not ps or not hasattr(ps, "price"):
        return {}
    try:
        raw = ps.price(_series_input(match, bundle, ps))
    except Exception as e:
        print(f"note: props_series failed on this match ({type(e).__name__}: {e})", file=sys.stderr)
        return {}
    out = {}
    for k, v in (raw or {}).items():
        part = k.split(":")
        if k == "series":
            out[market_key("winner")] = v
        elif k == "score":
            out[market_key("correct_score")] = v
        elif part[0] == "maps_total" and len(part) == 2:
            out[market_key("total_maps", 0, float(part[1]))] = v
        elif part[0] == "maps_hcap" and len(part) == 3:
            h = float(part[2])                       # <team> starts at h; canonical lines are team A's
            out[market_key("map_handicap", 0, h if part[1] == "a" else -h)] = {"a": v["a"], "b": v["b"]}
        elif part[0] == "map" and len(part) == 2 and part[1].isdigit():
            out[market_key("map_winner", int(part[1]))] = v
    return {k: (v, "props_series") for k, v in out.items()}


def _map_rows(bundle):
    """Past maps with round and side scores from the bundle's events, in props_rounds.Tendencies' row shape."""
    rows = []
    for e, m in _event_matches(bundle):
        if not m.get("finished"):
            continue
        for mp in m.get("maps") or []:
            if mp.get("s1") is None or not mp.get("map"):
                continue
            rows.append({"date": m.get("day") or (m.get("when") or "")[:10], "map": mp["map"], "t1": m["t1"],
                         "t2": m["t2"], "s1": mp["s1"], "s2": mp["s2"], "side1": mp.get("side1"),
                         "side2": mp.get("side2")})
    return rows


def rounds_book(match, bundle, wanted, series):
    """props_rounds' per-map markets in canonical keys, at its default lines and the pasted ones. `series` is
    series_book's result: its map chances feed the round model when MAP_FROM_SERIES."""
    pr = _import("props_rounds")
    if not pr or not hasattr(pr, "map_markets"):
        return {}
    names = match.get("maps") or []
    mps = []
    for i in range(match["best_of"]):
        s = series.get(market_key("map_winner", i + 1))
        if MAP_FROM_SERIES and s:
            mps.append((s[0]["a"], None))
        elif i < len(match.get("map_probs") or []):
            mps.append((match["map_probs"][i], names[i] if i < len(names) else None))
    tend = None
    if hasattr(pr, "Tendencies"):
        try:
            tend = pr.Tendencies(_map_rows(bundle), as_of=(match.get("when") or match.get("day") or "")[:10])
        except Exception as e:
            print(f"note: props_rounds tendencies failed ({type(e).__name__}: {e}); population values", file=sys.stderr)
    want = [w for w in (parse_key(k) for k in wanted) if w]
    out = {}
    for i, (p, name) in enumerate(mps):
        n = i + 1
        extra = {kind: {w[2] for w in want if w[0] == kind and w[1] == n and w[2] is not None}
                 for kind in ("total_rounds", "round_handicap", "winner_total")}
        lines = {"total": sorted(set(getattr(pr, "TOTAL_LINES", [])) | extra["total_rounds"]),
                 "hcap": sorted(set(getattr(pr, "HCAP_LINES", [])) | extra["round_handicap"]),
                 "winner_total": sorted(set(getattr(pr, "WT_LINES", [])) | extra["winner_total"])}
        try:
            mk = pr.map_markets(p, name, match["team_a"], match["team_b"], tend, lines)
        except Exception as e:
            print(f"note: props_rounds failed on map {n} ({type(e).__name__}: {e})", file=sys.stderr)
            continue
        for k, v in mk.items():
            kind, _, ln = k.partition(":")
            ck = {"total": "total_rounds", "hcap_a": "round_handicap", "reg_1x2": "reg_1x2",
                  "winner_total": "winner_total"}.get(kind)
            if ck:
                out[market_key(ck, n, float(ln) if ln else None)] = (v, "props_rounds")
    return out


def model_book(match, bundle, wanted=()):
    """{canonical key: ({outcome: p}, source)}: props_series for series and map-winner markets, props_rounds for
    round markets; the bundle source (model_probs) fills series markets when props_series is missing."""
    series = series_book(match, bundle)
    book = dict(series)
    book.update(rounds_book(match, bundle, wanted, series))
    return book


def normalise_market(key, outs, match):
    """A pricer's (key, {outcome: p}) -> (canonical key, {canonical outcome: p}) or None. Understands the canonical
    form and the usual spellings: map1_total_rounds_21.5, series_winner, total_maps:2.5, ..."""
    ck = parse_key(key) if isinstance(key, str) else None
    s = str(key).lower()
    if not ck or ck[0] not in KIND_LABEL:
        mp = re.search(r"map[ _]?(\d)|m(\d)(?=[_\]:|@ ]|$)", s)
        mp = int(mp.group(1) or mp.group(2)) if mp else 0
        ln = re.findall(r"(?<![a-z\d])([-+]?\d+\.5|[-+]?\d+\.0)(?![\d])", s)
        line = float(ln[-1]) if ln else None
        if "pistol" in s:
            kind = "pistol"
            line = 2.0 if re.search(r"second|2nd|half2|_2$|r13|round13", s) else 1.0
        elif ("winner" in s and "total" in s) or "combo" in s:
            kind = "winner_total"
        elif "1x2" in s or "regulation" in s or "reg" in s.split("_"):
            kind = "reg_1x2"
        elif "correct" in s or "scoreline" in s:
            kind = "correct_score"
        elif "handicap" in s or "spread" in s or "hcap" in s:
            kind = "round_handicap" if (mp or "round" in s) else "map_handicap"
        elif "total" in s or "over" in s:
            kind = "total_maps" if ("maps" in s or not mp) and "round" not in s else "total_rounds"
        elif "win" in s or "moneyline" in s:
            kind = "map_winner" if mp else "winner"
        else:
            return None
        ck = (kind, mp, line)
    kind, mp, line = ck
    a, b = match["team_a"], match["team_b"]
    aa, ab = team_aliases(a), team_aliases(b)

    def side(o):
        t = _simplify(str(o)).replace(" ", "_")
        if t in ("a", "team_a", "teama", "1", "home") or _simplify(str(o)) in aa:
            return "a"
        if t in ("b", "team_b", "teamb", "2", "away") or _simplify(str(o)) in ab:
            return "b"
        return None
    res = {}
    for o, p in (outs or {}).items():
        if not isinstance(p, (int, float)):
            continue
        t = _simplify(str(o)).replace(" ", "_")
        if kind in ("total_maps", "total_rounds"):
            c = "over" if t.startswith("o") else "under" if t.startswith("u") else None
        elif kind == "reg_1x2" and t in ("draw", "x", "tie", "d"):
            c = "draw"
        elif kind == "correct_score":
            c = re.sub(r"[^0-9-]", "", str(o).replace(":", "-")) or None
        elif kind == "winner_total":
            sd = side(t.split("_")[0]) or side(re.split(r"_?(?:over|under)", t)[0].rstrip("_&"))
            ou = "over" if "over" in t else "under" if "under" in t else None
            c = f"{sd}_{ou}" if sd and ou else None
        else:
            c = side(o)
        if c:
            res[c] = float(p)
    return (market_key(kind, mp, line), res) if res else None


def model_probs(match, bundle, book, kind, mp, line):
    """({outcome: p}, source) for one market, or (None, None): the pricers' book first, then the bundle's own."""
    if kind in UNPRICED:
        return None, None
    key = market_key(kind, mp, line)
    if key in book:
        return book[key]
    if kind in ("winner", "map_winner", "total_maps", "map_handicap", "correct_score"):
        p = bundle_series(match, kind, mp, line)
        if p:
            return p, "bundle"
    return None, None


# --- the lines parser -------------------------------------------------------------------------------------------------
KEYWORDS = {"winner", "win", "wins", "to", "ml", "moneyline", "match", "series", "total", "totals", "maps", "map",
            "rounds", "round", "handicap", "hcap", "hc", "spread", "ah", "1x2", "3way", "3", "way", "excl", "excluding",
            "ot", "overtime", "reg", "regulation", "incl", "including", "pistol", "pistols", "first", "1st", "second",
            "2nd", "correct", "score", "combo", "and", "&", "the", "of", "line", "odds", "half", "result", "mr12"}
PRICE_RE = re.compile(r"^[+-]?\d+(?:\.\d+)?$")


def _tokenise(text, match):
    t = text.lower().split("#")[0]
    t = re.sub(r"[(),/|:;]", " ", t)
    t = t.replace("&", " & ")
    t = re.sub(r"\bmap\s+(\d)\b", r"map\1", t)
    t = re.sub(r"\bm(\d)\b", r"map\1", t)
    t = re.sub(r"\b([ou])(\d+(?:\.\d+)?)\b", lambda m: ("over " if m.group(1) == "o" else "under ") + m.group(2), t)
    t = re.sub(r"\b3[- ]way\b", "3way", t)
    phrases = []
    for side, name in (("@a", match["team_a"]), ("@b", match["team_b"])):
        phrases += [(a, side) for a in team_aliases(name)]
    for a, side in sorted(phrases, key=lambda x: -len(x[0])):
        t = re.sub(r"(?<![a-z0-9])" + re.escape(a) + r"(?![a-z0-9])", f" {side} ", t)
    return t.split()


def parse_line(text, match):
    """One pasted line -> {"kind", "map", "line", "sels": [(outcome, decimal price, raw price)], "warn": [..]}
    or raises ValueError with a plain reason."""
    toks = _tokenise(text, match)
    if not toks:
        return None
    ws = set(toks)
    warn = []
    mp = next((int(x[3:]) for x in toks if re.fullmatch(r"map\d", x)), 0)
    half = 2 if ws & {"second", "2nd"} else 1
    if ws & {"pistol", "pistols"}:
        kind = "pistol"
    elif ws & {"1x2", "3way", "reg", "regulation", "excl", "excluding"} or "draw" in ws:
        kind = "reg_1x2"
    elif "&" in ws or "combo" in ws or (ws & {"winner", "win"} and ws & {"total", "totals", "over", "under"}):
        kind = "winner_total"
    elif ws & {"correct"} or (any(re.fullmatch(r"\d-\d", x) for x in toks)):
        kind = "correct_score"
    elif ws & {"handicap", "hcap", "hc", "spread", "ah"}:
        kind = "round_handicap" if (mp or "round" in ws or "rounds" in ws) else "map_handicap"
    elif ws & {"total", "totals", "over", "under"}:
        if "maps" in ws or (not mp and "rounds" not in ws and "round" not in ws):
            kind = "total_maps"
        else:
            kind = "total_rounds"
    else:
        kind = "map_winner" if mp else "winner"
    if kind in MAP_KINDS and not mp:
        if kind == "pistol" or kind in ("round_handicap", "total_rounds", "reg_1x2", "winner_total"):
            raise ValueError("which map? add map1 / map2 / map3")
    if kind not in MAP_KINDS:
        mp = 0
    # selections
    header, sels, cur = [], [], None
    unknown = []
    for x in toks:
        sel = None
        if x in ("@a", "@b"):
            sel = ("team", x[1])
        elif x in ("over", "under"):
            sel = ("ou", x)
        elif x in ("draw", "x", "tie"):
            sel = ("draw", "draw")
        elif re.fullmatch(r"\d-\d", x):
            sel = ("score", x)
        if sel:
            # a new selection starts when the current one already has a price, or repeats a selector type
            if cur is None or cur["nums"] or any(s[0] == sel[0] for s in cur["sel"]):
                cur = {"sel": [], "nums": []}
                sels.append(cur)
            cur["sel"].append(sel)
        elif PRICE_RE.match(x):
            (cur["nums"] if cur else header).append(x)
        elif x in KEYWORDS or re.fullmatch(r"map\d", x):
            continue
        else:
            unknown.append(x)
    if unknown:
        warn.append("ignored: " + " ".join(unknown))
    if not sels:   # no named sides: the match's order
        order = {"total_maps": ["over", "under"], "total_rounds": ["over", "under"], "reg_1x2": ["a", "draw", "b"]}.get(
            kind, ["a", "b"])
        nums = header
        need_line = kind in LINE_KINDS
        if need_line and len(nums) == 2 * len(order):
            pairs = [(nums[2 * i], nums[2 * i + 1]) for i in range(len(order))]
        elif len(nums) == len(order) + (1 if need_line else 0):
            ln = nums[0] if need_line else None
            pairs = [(ln, p) for p in nums[1 if need_line else 0:]]
        else:
            raise ValueError(f"cannot read the prices: name the sides (e.g. {match['team_a'].lower()} -1.5 +138 ...)")
        warn.append("no sides named: read in the match's order (" + ", ".join(
            {"a": match["team_a"], "b": match["team_b"]}.get(o, o) for o in order) + ")")
        sels = [{"sel": [("team", o)] if o in "ab" else [("ou", o)] if o in ("over", "under") else [("draw", o)],
                 "nums": [n for n in pr if n is not None]} for o, pr in zip(order, pairs)]
        header = []
    base_line = float(header[-1]) if header else None
    out, line_a = [], None
    for s in sels:
        if not s["nums"]:
            nm = {"a": match["team_a"], "b": match["team_b"]}
            raise ValueError(f"no price after {' '.join(nm.get(v, v) for _, v in s['sel'])}")
        price_tok = s["nums"][-1]
        dec = _price(price_tok)
        ln = float(s["nums"][-2]) if len(s["nums"]) > 1 else None
        kinds = dict(s["sel"])
        team, ou, score = kinds.get("team"), kinds.get("ou"), kinds.get("score")
        if kind in ("map_handicap", "round_handicap"):
            if not team:
                raise ValueError("a handicap needs a team on each side")
            if ln is not None:
                la = ln if team == "a" else -ln
            elif base_line is not None:
                la = base_line if team == "a" else -base_line
                if line_a is not None and la != line_a:
                    la = line_a       # "vitality -2.5 -111 falcons -116": falcons takes +2.5
            elif line_a is not None:
                la = line_a
            else:
                raise ValueError("a handicap needs its line (e.g. -1.5)")
            if line_a is not None and la != line_a:
                raise ValueError(f"the two sides' lines disagree ({line_a:+g} vs {la:+g} for {match['team_a']})")
            line_a = la
            out.append((team, dec, price_tok, la))
        elif kind in ("total_maps", "total_rounds"):
            if not ou:
                raise ValueError("a total needs over / under")
            L = ln if ln is not None else base_line if base_line is not None else line_a
            if L is None:
                raise ValueError("a total needs its line (e.g. over 21.5)")
            if line_a is not None and L != line_a:
                raise ValueError("over and under quote different lines")
            line_a = L
            out.append((ou, dec, price_tok, L))
        elif kind == "winner_total":
            if not (team and ou):
                raise ValueError("a combo needs a team and over / under (e.g. vitality over 21.5 +600)")
            L = ln if ln is not None else base_line if base_line is not None else line_a
            if L is None:
                raise ValueError("a combo needs its rounds line")
            line_a = L
            out.append((f"{team}_{ou}", dec, price_tok, L))
        elif kind == "correct_score":
            if not score:
                raise ValueError("a correct score needs a score like 2-1")
            x, y = score.split("-")
            out.append((f"{x}-{y}" if team in (None, "a") else f"{y}-{x}", dec, price_tok, None))
        elif kind == "reg_1x2":
            o = "draw" if "draw" in kinds else team
            if not o:
                raise ValueError("1x2 needs team / draw / team")
            out.append((o, dec, price_tok, None))
        else:
            if not team:
                raise ValueError("name the team for each price")
            out.append((team, dec, price_tok, None))
    if kind == "total_maps" and any(o[3] is not None and o[3] >= match["best_of"] for o in out):
        raise ValueError(f"a total of {out[0][3]:g} is rounds, not maps: which map? add map1 / map2 / map3")
    # one market per line, except combos (each selection its own line)
    lines = {o[3] for o in out}
    if kind == "pistol":
        line = float(half)
    elif kind == "winner_total":
        line = None
    else:
        line = next(iter(lines)) if lines else None
    return {"kind": kind, "map": mp, "line": line, "sels": out, "warn": warn, "text": text.strip()}


def _price(tok):
    v = float(tok)
    if tok[0] in "+-" or abs(v) >= 100:
        return american_to_decimal(v)
    if 1 < v < 100:
        return v
    raise ValueError(f"not a price: {tok}")


def evaluate(match, bundle, parsed, book):
    """Rows for one parsed line: each selection with the book's and the model's numbers."""
    kind, mp = parsed["kind"], parsed["map"]
    groups = {}
    for o, d, raw, ln in parsed["sels"]:
        L = ln if kind == "winner_total" else parsed["line"]
        groups.setdefault(L, []).append((o, d, raw))
    rows = []
    for L, sels in groups.items():
        probs, src = model_probs(match, bundle, book, kind, mp, L)
        implied = [1 / d for _, d, _ in sels]
        n_out = {"reg_1x2": 3, "winner_total": 4}.get(kind, len(probs) if (kind == "correct_score" and probs) else 2)
        full = len(sels) >= n_out
        margin = sum(implied) - 1 if full else None
        nv = devig(implied) if full else implied
        m = safety_for(kind, match)
        for (o, d, raw), imp, q in zip(sels, implied, nv):
            r = {"kind": kind, "map": mp, "line": L, "key": market_key(kind, mp, L), "outcome": o,
                 "pick": outcome_label(match, kind, o, L) + (f" (map {mp})" if mp else ""),
                 "price_raw": raw, "decimal": round(d, 4), "american": fmt_american(d), "implied": imp,
                 "margin": margin, "novig": q, "novig_full": full, "safety": m, "source": src}
            p = (probs or {}).get(o)
            if p is None:
                r.update(model=None, rating="no model", note="no model" if not probs else "outcome not priced")
            else:
                ev, lim, word, low = rate(p, d, m)
                r.update(model=p, edge=p - q, ev=ev, limit_decimal=lim, limit=fmt_american(lim), rating=word,
                         stake=stake_share(word, d, p, low), fav=q >= .5)
                if is_spot_market(kind, L, match["best_of"]):
                    _apply_spot(r, o, p, d, low, probs)
            r["word"] = WORD.get(r["rating"], r["rating"])
            rows.append(r)
    return rows


def _apply_spot(r, o, p, d, low, probs, rule=SPOT_UNDER25):
    """The BO3 under 2.5 rule on one total-maps row (price_rules.spot_rating): the under's limit is the spot's, at or
    above it the row is the spot and rated amber (Monitor), never green; below it the usual rating, capped at amber.
    The over keeps its rating; both rows carry the spot's numbers for context."""
    x = spot_rating(o, r["rating"], d, probs, rule)
    lim = x["spot_limit"]
    r.update(spot_p=x["spot_p"], spot_limit=lim, spot_limit_american=fmt_american(lim) if lim else None, spot=x["spot"])
    if o != rule["outcome"]:
        return
    r["limit_decimal"], r["limit"] = lim, fmt_american(lim) if lim else "  n/a"
    r["rating"] = x["rating"]
    r["stake"] = stake_share(r["rating"], d, p, low)


# --- correlation -------------------------------------------------------------------------------------------------------
def lean(match, r):
    """Which way a positive line leans: ('team', a/b, strength) or None."""
    k, o = r["kind"], r["outcome"]
    fav = "a" if (match.get("p_a") or .5) >= .5 else "b"
    dog = "b" if fav == "a" else "a"
    if k in ("winner", "map_handicap"):
        return o
    if k in ("map_winner", "round_handicap", "pistol", "reg_1x2"):
        return o if o in ("a", "b") else None
    if k == "winner_total":
        return o.split("_")[0]
    if k == "correct_score":
        x, y = map(int, o.split("-"))
        return "a" if x > y else "b"
    if k == "total_maps":   # under: a sweep, mostly by the favourite; over: the underdog takes a map
        return fav if o == "under" else dog
    return None


def correlated_groups(match, rows):
    pos = [r for r in rows if r.get("ev") is not None and r["ev"] > 0]
    groups = {}
    for r in pos:
        s = lean(match, r)
        if s:
            groups.setdefault(s, []).append(r)
    # round totals and map 1x2 draws lean on a close map, i.e. towards that map's underdog
    for r in pos:
        if r["kind"] == "total_rounds" or (r["kind"] == "reg_1x2" and r["outcome"] == "draw"):
            mps = match.get("map_probs") or []
            pa = mps[r["map"] - 1] if 1 <= r["map"] <= len(mps) else None
            if pa is not None and (r["kind"] == "reg_1x2" or r["outcome"] == "over"):
                groups.setdefault("b" if pa >= .5 else "a", []).append(r)
            elif pa is not None:
                groups.setdefault("a" if pa >= .5 else "b", []).append(r)
    return {s: g for s, g in groups.items() if len(g) > 1}


# --- printing ----------------------------------------------------------------------------------------------------------
def _pct(x, signed=False):
    return "   -  " if x is None else (f"{x * 100:+5.1f}%" if signed else f"{x * 100:5.1f}%")


def print_header(match, bundle):
    print(f"{match['team_a']} vs {match['team_b']}  BO{match['best_of']}  {match.get('when') or match.get('day')}  "
          f"{match.get('event') or ''}")
    ids = ", ".join(x for x in (match.get("fixture_id"), match.get("event_id")) if x)
    ci = match.get("ci_90")
    print(f"ids: {ids}   model: {match['team_a']} {_pct(match.get('p_a')).strip()}"
          + (f" (90% range {ci[0] * 100:.0f}-{ci[1] * 100:.0f}%)" if ci else "")
          + f"   reliability {match.get('reliability')}   bundle {bundle.get('generated_at')}")
    if match.get("maps"):
        mps = match.get("map_probs") or []
        print("maps (model's veto): " + ", ".join(
            f"{i + 1}. {m} {match['team_a'].split()[-1]} {mps[i] * 100:.0f}%" if i < len(mps) else f"{i + 1}. {m}"
            for i, m in enumerate(match["maps"])))
    if match.get("finished"):
        print("note: this match is finished in the bundle")


def _main_lines(keys, n=2):
    """Per map, the n round-total and n round-handicap lines closest to even, and the winner & total combos at those
    totals: the rest of the ladder is shown only with --all."""
    keep = set()
    for kind, first in (("total_rounds", "over"), ("round_handicap", "a")):
        by = {}
        for k, (probs, _) in keys.items():
            pk = parse_key(k)
            if pk and pk[0] == kind and first in probs:
                by.setdefault(pk[1], []).append((abs(probs[first] - .5), pk[2], k))
        for mp, lst in by.items():
            for _, ln, k in sorted(lst)[:n]:
                keep.add(k)
                if kind == "total_rounds":
                    keep.add(market_key("winner_total", mp, ln))
    return keep


def fair_prices(match, bundle, book, show_all=False):
    """Every market the model can price, with fair American and decimal odds."""
    out = []
    keys = dict(book)
    if not show_all:
        main = _main_lines(keys)
        keys = {k: v for k, v in keys.items()
                if not parse_key(k) or parse_key(k)[0] not in ("total_rounds", "round_handicap", "winner_total")
                or k in main}
    bo = match["best_of"]
    for k, args in [("winner", (0, None))] + [("map_winner", (i + 1, None)) for i in range(bo)] + \
            [("total_maps", (0, bo // 2 + .5 + j)) for j in range(bo // 2)] + \
            [("map_handicap", (0, ln)) for ln in (-1.5, 1.5) if bo == 3] + \
            [("map_handicap", (0, ln)) for ln in (-2.5, -1.5, 1.5, 2.5) if bo == 5] + [("correct_score", (0, None))]:
        p = bundle_series(match, k, *args)
        key = market_key(k, *args)
        if key not in keys and p:
            keys[key] = (p, "bundle")
    order = list(KIND_LABEL)
    for key in sorted(keys, key=lambda x: (parse_key(x)[1], order.index(parse_key(x)[0]), parse_key(x)[2] or 0)
                       if parse_key(x) and parse_key(x)[0] in KIND_LABEL else (9, 0, 0)):
        pk = parse_key(key)
        if not pk:
            continue
        probs, src = keys[key]
        kind, mp, line = pk
        label = KIND_LABEL.get(kind, kind) + (f" map {mp}" if mp else "") + (
            f" (pistol {'first' if line == 1 else 'second'})" if kind == "pistol" else "")
        for o, p in probs.items():
            if p <= 0 or p >= 1:
                continue
            out.append((label, outcome_label(match, kind, o, line), p, src))
    print(f"\nFAIR PRICES (no margin{'' if show_all else '; round lines nearest even, --all for the ladder'})")
    print(f"  {'market':<26} {'pick':<30} {'chance':>7} {'American':>9} {'decimal':>8}  source")
    for label, pick, p, src in out:
        print(f"  {label:<26} {pick:<30} {p * 100:6.1f}% {fmt_american(1 / p):>9} {1 / p:8.2f}  {src}")
    have = {parse_key(k)[0] for k in keys if parse_key(k)}
    missing = [KIND_LABEL[k] for k in KIND_LABEL if k not in have]
    if missing:
        print("  no model: " + ", ".join(missing))
    sp = keys.get(market_key(SPOT_UNDER25["kind"], 0, SPOT_UNDER25["line"]))
    if bo == SPOT_UNDER25["best_of"] and sp and sp[0].get("under") is not None:
        lim = spot_limit(sp[0]["under"])
        print(f"  {SPOT_UNDER25['label']}: our 2-0 either way {sp[0]['under'] * 100:.1f}% -> take the under at "
              + (f"{lim:.2f} ({fmt_american(lim).strip()}) or better" if lim else "no price (chance under the gap)"))


# --- the Stake spot ----------------------------------------------------------------------------------------------------
def close_context(match, rows, rule=SPOT_UNDER25):
    """The close-match condition as context: (text, close?). The book's own winner line when one was pasted (its
    no-vig favourite under rule["close_fav"]), else the book's totals line at its default price for close matches
    (Stake posts 1.85 / 1.85), else the model's favourite."""
    win = [r for r in rows if r["kind"] == "winner" and r.get("novig_full")]
    if win:
        fav = max(r["novig"] for r in win)
        return (f"book's favourite {fav * 100:.0f}% no-vig "
                + ("(< 60%: a close match, the cell that returned +15.6% [+3.5, +27.2] on 179 plays)"
                   if fav < rule["close_fav"] else "(60%+: not the close-match cell)"), fav < rule["close_fav"])
    tot = [r for r in rows if is_spot_market(r["kind"], r["line"], match["best_of"], rule)]
    if len(tot) == 2 and all(abs(r["decimal"] - rule["default_price"]) <= 0.05 for r in tot):
        return ("no winner line pasted; the totals line sits at Stake's close-match default "
                f"{rule['default_price']:.2f} / {rule['default_price']:.2f}: likely a close match", True)
    pa = match.get("p_a")
    if pa is None:
        return "no winner line pasted: paste the book's winner line to check the close-match cell", None
    fav = max(pa, 1 - pa)
    return (f"no winner line pasted; the model's favourite is {fav * 100:.0f}% "
            + ("(under 60%)" if fav < rule["close_fav"] else "(60%+: probably not the close-match cell)"),
            fav < rule["close_fav"])


def print_spot(match, rows, rule=SPOT_UNDER25):
    """The BO3 under 2.5 block: the rule, the limit, whether the pasted price is the spot, the close-match context and
    the correlation note."""
    under = [r for r in rows if is_spot_market(r["kind"], r["line"], match["best_of"], rule)
             and r["outcome"] == rule["outcome"] and r.get("model") is not None]
    if not under:
        return
    r = under[0]
    print(f"\n{rule['label']}")
    lim = r.get("spot_limit")
    print(f"  rule: our 2-0 either way {r['spot_p'] * 100:.1f}% must beat Stake's no-vig by {rule['gap'] * 100:.0f} "
          f"points at Stake's {rule['margin'] * 100:.1f}% margin -> limit "
          + (f"{lim:.2f} ({fmt_american(lim).strip()})" if lim else "none (our chance is under the gap)"))
    if r.get("spot"):
        print(f"  price {r['decimal']:.2f} is at or above the limit: THE SPOT, rated {WORD[rule['rating']]} "
              f"(never {WORD['green']} until the forward log supports it); EV at this price {r['ev'] * 100:+.1f}% on "
              "our chance")
    else:
        print(f"  price {r['decimal']:.2f} is below the limit: not the spot (rated {r['word']} on the usual rule, "
              f"capped at {WORD['amber']})")
    text, _close = close_context(match, rows, rule)
    print(f"  close match: {text}")
    print("  correlation: under 2.5, the favourite -1.5 and the favourite 2-0 are the same bet (a sweep). "
          "Stake at most one of them; never stack.")


def print_rows(match, rows, parsed_lines, errors):
    print("\nBOOK LINES   (no-vig: the book's chance with its margin removed; limit: the worst price worth taking)")
    hdr = (f"  {'pick':<34} {'price':>6} {'impl':>6} {'margin':>6} {'no-vig':>6} {'model':>6} {'edge':>7} "
           f"{'EV/$1':>7} {'limit':>6}  {'rating':<7} {'stake':>6}")
    print(hdr)
    last = None
    for r in rows:
        if r["text"] != last:
            last = r["text"]
            print(f"  -- {KIND_LABEL[r['kind']]}{' map ' + str(r['map']) if r['map'] else ''}: {last}"
                  + (f"   [safety {r['safety'] * 100:.1f}%, model: {r['source']}]" if r.get("source") else ""))
            if STAKE_VERDICT.get(r["kind"]):
                print(f"     stake backtest: {STAKE_VERDICT[r['kind']]}")
            for w in r.get("warn") or []:
                print(f"     ! {w}")
        mg = "" if r["margin"] is None else f"{r['margin'] * 100:5.1f}%"
        nv = _pct(r["novig"]) + ("" if r["novig_full"] else "*")
        if r.get("model") is None:
            print(f"  {r['pick']:<34} {r['american']:>6} {_pct(r['implied'])} {mg:>6} {nv:>6} "
                  f"{r['note']}")
            continue
        st = f"{r['stake'] * 100:.2f}%" if r.get("stake") else "0"
        print(f"  {r['pick']:<34} {r['american']:>6} {_pct(r['implied'])} {mg:>6} {nv:>6} {_pct(r['model'])} "
              f"{_pct(r['edge'], True)} {r['ev']:+7.3f} {r['limit']:>6}  {r['word']:<7} {st:>6}"
              + ("  SPOT" if r.get("spot") else "") + ("  check" if abs(r["edge"]) >= BIG_EDGE else ""))
    for e in errors:
        print(f"  !! could not read: {e}")
    if any(r.get("edge") is not None and abs(r["edge"]) >= BIG_EDGE for r in rows):
        print(f"  check: the model and the book differ by {BIG_EDGE * 100:.0f} points or more. A model miss or a misread "
              "line (other market, other map, OT rules) is likelier than a gift: read the market's rules first")
    if any(not r["novig_full"] for r in rows):
        print("  * one side pasted: no margin to remove, the raw implied chance stands in")
    groups = correlated_groups(match, rows)
    if groups:
        print("\nCORRELATED (positive-EV lines riding on the same outcome: one edge, not several)")
        name = {"a": match["team_a"], "b": match["team_b"]}
        for s, g in groups.items():
            big = max(r.get("stake") or 0 for r in g)
            print(f"  on {name[s]}: " + "; ".join(r["pick"] + (" (loosely: a close map)" if r["kind"] in (
                "total_rounds", "reg_1x2") and r["outcome"] in ("over", "under", "draw") else "") for r in g)
                  + (f"   -> stake the group at most {big * 100:.2f}% in all" if big else "   -> no stake in the guide"))
    print_spot(match, rows)
    rated = [r for r in rows if r.get("model") is not None]
    if rated:
        c = {w: sum(r["rating"] == w for r in rated) for w in ("green", "amber", "red")}
        dog = [r for r in rated if not r["fav"] and r["ev"] > 0]
        print(f"\nsummary: {c['green']} {WORD['green']}, {c['amber']} {WORD['amber']}, {c['red']} {WORD['red']}; "
              f"positive EV on underdogs: {len(dog)}, on favourites: {sum(1 for r in rated if r['fav'] and r['ev'] > 0)}")
    print("Gaps in markets, do your own research. Untested model, a guide only; the stake is a share of a bank.")


# --- log and settle ----------------------------------------------------------------------------------------------------
def append_log(path, match, bundle, rows):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    now = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    n = 0
    with open(path, "a", encoding="utf-8") as f:
        for r in rows:
            rec = {"ts": now, "fixture_id": match.get("fixture_id"), "event_id": match.get("event_id"),
                   "team_a": match["team_a"], "team_b": match["team_b"], "when": match.get("when") or match.get("day"),
                   "best_of": match["best_of"], "bundle": bundle.get("generated_at"),
                   "market": r["key"], "kind": r["kind"], "map": r["map"], "line": r["line"], "outcome": r["outcome"],
                   "pick": r["pick"], "price": r["price_raw"], "decimal": r["decimal"], "implied": round(r["implied"], 5),
                   "novig": round(r["novig"], 5), "model": None if r.get("model") is None else round(r["model"], 5),
                   "ev": None if r.get("ev") is None else round(r["ev"], 5), "limit": r.get("limit"),
                   "rating": r["rating"], "stake": r.get("stake"), "fav": r.get("fav"), "source": r.get("source"),
                   "safety": round(r["safety"], 4), "text": r["text"], "result": None}
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            n += 1
    return n


def _result_match(bundle, rec):
    pair = {rec["team_a"], rec["team_b"]}
    day = (rec.get("when") or "")[:10]
    for e, m in _event_matches(bundle):
        if not m.get("finished"):
            continue
        if m.get("id") == rec.get("event_id") or (
                {m["t1"], m["t2"]} == pair and (m.get("when") or m.get("day") or "")[:10] == day):
            return m
    for r in bundle.get("results", []):
        if {r.get("team_a"), r.get("team_b")} == pair and r.get("day") == day and r.get("maps"):
            return {"t1": r["team_a"], "t2": r["team_b"], "finished": True,
                    "w1": sum(x.get("winner") == r["team_a"] for x in r["maps"]),
                    "w2": sum(x.get("winner") == r["team_b"] for x in r["maps"]),
                    "maps": [{"map": x.get("map"), "s1": x.get("score_a"), "s2": x.get("score_b"),
                              "w": 1 if x.get("winner") == r["team_a"] else 2,
                              "ot": None} for x in r["maps"]]}
    return None


def settle_one(rec, m):
    """'win' / 'loss' / 'push' / 'void' / None (no data for this market)."""
    flip = m["t1"] != rec["team_a"]
    wa, wb = (m.get("w2"), m.get("w1")) if flip else (m.get("w1"), m.get("w2"))
    k, o, L = rec["kind"], rec["outcome"], rec.get("line")

    def team_won(side, a_score, b_score, line=0.0):
        v = (a_score + line) - b_score if side == "a" else (b_score - line) - a_score
        return "push" if v == 0 else "win" if v > 0 else "loss"
    if k == "winner":
        return team_won(o, wa, wb)
    if k == "total_maps":
        n = wa + wb
        return "push" if n == L else "win" if (n > L) == (o == "over") else "loss"
    if k == "map_handicap":
        return team_won(o, wa, wb, L)
    if k == "correct_score":
        return "win" if o == f"{wa}-{wb}" else "loss"
    maps = m.get("maps") or []
    if rec["map"] > len(maps):
        return "void"
    mp = maps[rec["map"] - 1]
    sa, sb = (mp.get("s2"), mp.get("s1")) if flip else (mp.get("s1"), mp.get("s2"))
    if sa is None or sb is None:
        return None
    aw = sa > sb
    if k == "map_winner":
        return "win" if aw == (o == "a") else "loss"
    if k == "total_rounds":
        n = sa + sb
        return "push" if n == L else "win" if (n > L) == (o == "over") else "loss"
    if k == "round_handicap":
        return team_won(o, sa, sb, L)
    if k == "reg_1x2":
        ot = mp.get("ot")
        if ot is None:
            ot = 1 if min(sa, sb) >= 12 and sa + sb > 24 else 0
        if ot:
            return "win" if o == "draw" else "loss"
        return "win" if (o == "a") == aw and o != "draw" else "loss"
    if k == "winner_total":
        t, ou = o.split("_")
        n = sa + sb
        if n == L:
            return "loss"
        return "win" if (aw == (t == "a")) and ((n > L) == (ou == "over")) else "loss"
    return None   # pistol: no round-by-round data


def settle(path, bundle):
    if not os.path.exists(path):
        raise SystemExit(f"no log yet at {path} (rate some lines with --log first)")
    with open(path, encoding="utf-8") as f:
        recs = [json.loads(x) for x in f if x.strip()]
    filled = 0
    for rec in recs:
        if rec.get("result"):
            continue
        m = _result_match(bundle, rec)
        if not m:
            continue
        res = settle_one(rec, m)
        if res:
            rec["result"] = res
            rec["profit"] = {"win": rec["decimal"] - 1, "loss": -1.0}.get(res, 0.0)
            filled += 1
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        for rec in recs:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    os.replace(tmp, path)
    done = [r for r in recs if r.get("result") in ("win", "loss")]
    print(f"settled {filled} new; {len(done)} decided, "
          f"{sum(1 for r in recs if not r.get('result'))} open, {sum(r.get('result') in ('push', 'void') for r in recs)} "
          f"push / void.  Log: {path}")
    if not done:
        return

    def table(title, keyf):
        print(f"\n{title:<26} {'n':>4} {'won':>6} {'price':>6} {'out-price':>9} {'ROI $1':>7} {'model':>6}")
        groups = {}
        for r in done:
            groups.setdefault(keyf(r), []).append(r)
        for g, rs in sorted(groups.items(), key=lambda x: str(x[0])):
            n = len(rs)
            won = sum(r["result"] == "win" for r in rs) / n
            price = sum(r["implied"] for r in rs) / n
            roi = sum(r["profit"] for r in rs) / n
            mod = [r["model"] for r in rs if r.get("model") is not None]
            print(f"  {str(g):<24} {n:4d} {won * 100:5.1f}% {price * 100:5.1f}% {(won - price) * 100:+8.1f}p "
                  f"{roi * 100:+6.1f}% {(sum(mod) / len(mod) * 100 if mod else float('nan')):5.1f}%")
    table("by market type", lambda r: KIND_LABEL.get(r["kind"], r["kind"]))
    table("favourite / underdog", lambda r: "favourite" if r.get("fav") else "underdog")
    table("by rating", lambda r: r.get("rating"))
    table("positive EV only, fav/dog", lambda r: ("favourite" if r.get("fav") else "underdog")
          if (r.get("ev") or 0) > 0 else "not +EV")
    print("\nout-price: the share won minus the average implied price (points). Small samples prove nothing.")


# --- main --------------------------------------------------------------------------------------------------------------
def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("USAGE")[0].strip(),
                                 epilog="USAGE" + __doc__.split("USAGE", 1)[1].split("Growth:")[0],
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--match", help='fixture id, event match id, or "Team A vs Team B"')
    ap.add_argument("--lines", help="a file of the book's lines, or - for stdin")
    ap.add_argument("--log", action="store_true", help="append each rated line to the log")
    ap.add_argument("--log-file", default=LOG_PATH, help=f"the log (default {LOG_PATH})")
    ap.add_argument("--settle", action="store_true", help="settle the log from the bundle and print the record")
    ap.add_argument("--bundle", default=BUNDLE_PATH, help="the data bundle (default viewer/data-bundle.json)")
    ap.add_argument("--all", action="store_true", help="list every round line the model prices, not just the main ones")
    ap.add_argument("--json", action="store_true", help="print the rated rows as JSON (for later alert wiring)")
    a = ap.parse_args(argv)
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    bundle = load_bundle(a.bundle)
    if a.settle:
        settle(a.log_file, bundle)
        return 0
    if not a.match:
        ap.error("--match is required (or --settle)")
    match = find_match(bundle, a.match)
    if not match:
        raise SystemExit(f"no match {a.match!r} in the bundle ({bundle.get('generated_at')})")
    text = ""
    if a.lines:
        text = sys.stdin.read() if a.lines == "-" else open(a.lines, encoding="utf-8").read()
    parsed, errors = [], []
    for ln in text.splitlines():
        if not ln.split("#")[0].strip():
            continue
        try:
            p = parse_line(ln, match)
            if p:
                parsed.append(p)
        except ValueError as e:
            errors.append(f"{ln.strip()}  ({e})")
    wanted = [market_key(p["kind"], p["map"], p["line"]) for p in parsed]
    book = model_book(match, bundle, wanted)
    rows = []
    for p in parsed:
        for r in evaluate(match, bundle, p, book):
            r["text"], r["warn"] = p["text"], p["warn"]
            rows.append(r)
    if a.json:
        print(json.dumps({"match": {k: v for k, v in match.items() if k not in ("raw", "result")}, "rows": rows},
                         indent=1, default=str))
        return 0
    print_header(match, bundle)
    fair_prices(match, bundle, book, a.all)
    if text:
        print_rows(match, rows, parsed, errors)
        if a.log:
            n = append_log(a.log_file, match, bundle, rows)
            print(f"logged {n} lines to {a.log_file}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
