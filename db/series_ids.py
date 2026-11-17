#!/usr/bin/env python3
"""
series_ids.py -- an event match (the bundle's event name, day and team names) to
the series_id collect_liquipedia gives that series in data/matches.json.

Moved out of db/pgsync.py (2026-11-16): pgsync's live picks, the prediction
ledger (ledger_record, ledger_score, ledger_backfill, pipeline/ledger_refresh) and
edge/market_history all join event matches to series this way. pgsync re-exports
these names for one release.

The bundle's event matches carry no Liquipedia match number, which
collect_liquipedia.stable_match_id needs (every S/A record has one).
series_index() therefore reads the same cached event pages and computes, for
every {{Match}} template, the id collect_liquipedia gives it (date from
parse_date, team names through its alias table, event = event_name(page),
hltv = the template's hltv), keyed by what the bundle does carry: (the event's
name, day, the two team names as collectors/events.py resolves them, lowercased).
A pick with no or several candidate ids is skipped and counted, never guessed.
Proof (tests/test_db_pipeline.py): every finished event match with a
matches.json record maps to exactly that record's match_id.

No database, no network: reads the page cache only. Stdlib only.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402,F401  (puts every code folder on sys.path)


def _key(event_name, day, t1, t2):
    return (event_name, day, frozenset((t1.lower(), t2.lower())))


def series_index():
    """{(event name, day, frozenset of lowercased team names): {series_id}}
    over every {{Match}} template of the cached event pages, the id being the
    one collect_liquipedia.build gives that series (see the module doc)."""
    import collect_liquipedia as C
    import events as E
    titles, texts = E.load_texts()
    owner = E.owners(titles, texts)
    alias_c = C.cached_aliases()                       # collect_liquipedia.resolve_codes, offline
    alias_e = dict(alias_c)                            # collectors/events.discover's team names
    names = set(alias_e.values())
    for src, dst in C.cached_page_redirects().items():
        if src not in names:
            alias_e.setdefault(src, dst)
    for n in sorted(names):
        alias_e.setdefault(n.lower(), n)
    top_name = {}
    idx = {}
    for t, txt in texts.items():
        top = owner.get(t, t)
        if top not in top_name:
            ib = E.infobox(texts.get(top, ""), "Infobox league")
            top_name[top] = E.strip_markup(ib.get("name", "")) or top
        event = C.event_name(t, texts)
        show = C.showmatch_spans(txt)
        for start, body in C.find_templates(txt, "Match"):
            if any(a <= start < b for a, b in show):
                continue
            _, nm = C.split_params(body)
            k1, c1, _ = C.parse_opponent(nm.get("opponent1"))
            k2, c2, _ = C.parse_opponent(nm.get("opponent2"))
            if k1 != "TeamOpponent" or k2 != "TeamOpponent" or not c1 or not c2:
                continue
            day = C.parse_date(nm.get("date"))
            if not day:
                continue
            sid = C.stable_match_id(day, alias_c.get(c1) or c1, alias_c.get(c2) or c2, event,
                                    nm.get("hltv") or "")
            idx.setdefault(_key(top_name[top], day, alias_e.get(c1, c1), alias_e.get(c2, c2)), set()).add(sid)
    return idx


def resolve_id(index, event_name, day, t1, t2, known=()):
    """(series_id, None) or (None, reason) for one event match. Several
    candidates resolve only when exactly one of them is a known series id."""
    cands = index.get(_key(event_name, day, t1, t2), set())
    if not cands:
        return None, "unmatched"
    if len(cands) > 1:
        cands = cands & set(known)
    if len(cands) == 1:
        return next(iter(cands)), None
    return None, "ambiguous"
