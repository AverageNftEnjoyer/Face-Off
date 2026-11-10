#!/usr/bin/env python3
"""Roster diff and promotion: compare the candidate roster events
(data/roster_events.candidate.json, built by `python collectors/rosters.py --candidate`)
against the live data/roster_events.json, and promote what is safe.

The daily refresh promotes the candidate itself (auto_promote, called by
pipeline/daily_refresh.py): a change whose tournament key matches no page we track
(backtest.roster_flags matches the key, its sub-pages and its parents) cannot move
any prediction and is always applied; that is how keys read from citations or
team links ("Astralis @ HLTV") leave the file. Changes that can move a prediction
are applied when a run has at most AUTO_MAX of them; more than that in one run
reads as a scraper or page break, so those are held, written to the report and
the workflow opens a "roster-review" issue (promote by hand with
python pipeline/promote_rosters.py --yes).

USAGE (repo root):  python pipeline/roster_watch.py [--report PATH]
Exit 0 = candidate matches live (or no live file yet and none needed).
Exit 1 = differences found; report written to --report (default
         data/roster_diff.md).
Hand-confirmed entries (`"manual": true`, written by pipeline/roster_edit.py for a
stand-in the team page does not list) are never proposed for removal: keep_manual
carries them into the candidate (collectors/rosters.py does it when it writes one,
and main() again before diffing), so promoting keeps them and the diff stops
listing them as "removed".

Stdlib only. Never touches the network.
"""
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data")
LIVE = os.path.join(DATA, "roster_events.json")
CAND = os.path.join(DATA, "roster_events.candidate.json")


def load(path):
    if not os.path.exists(path):
        return None
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def keep_manual(live, cand):
    """The candidate with every hand-confirmed live entry ("manual": true) kept: an
    entry the candidate lacks is carried over as it is; one the candidate also has
    keeps the hand-confirmed rows first, then any other stand-in the page lists, and
    covers the IGL when either does. A new dict; `cand` is not changed. Grows with the
    hand-made entries only (one per team and page)."""
    out = json.loads(json.dumps(cand or {}))
    for team, tours in (live or {}).items():
        for tour, ev in (tours or {}).items():
            if not (isinstance(ev, dict) and ev.get("manual")):
                continue
            c = out.setdefault(team, {}).get(tour)
            if c is None:
                out[team][tour] = json.loads(json.dumps(ev))
                continue
            rows = [list(r) for r in ev.get("players", [])]
            have = {r[0] for r in rows if r}
            rows += [list(r) for r in c.get("players", []) if r and r[0] not in have]
            out[team][tour] = dict(c, standin=True, manual=True, players=rows,
                                   missing_igl=bool(ev.get("missing_igl") or c.get("missing_igl")))
    return out


def diff_events(live, cand):
    """[(kind, team, tournament, detail)] — kind in added/removed/changed."""
    live = live or {}
    cand = cand or {}
    out = []
    for team in sorted(set(live) | set(cand)):
        lt, ct = live.get(team, {}), cand.get(team, {})
        for tour in sorted(set(lt) | set(ct)):
            l, c = lt.get(tour), ct.get(tour)
            if l is None:
                out.append(("added", team, tour, fmt(c)))
            elif c is None:
                out.append(("removed", team, tour, fmt(l)))
            elif l != c:
                out.append(("changed", team, tour, f"{fmt(l)}  ->  {fmt(c)}"))
    return out


AUTO_MAX = 8


def tracked_titles():
    """Tournament pages a roster key can match: the S/A list and the lower-tier list."""
    out = set()
    for name in ("lp_titles_selected.txt", "lp_titles_lower.txt"):
        path = os.path.join(DATA, "raw", name)
        if os.path.exists(path):
            with open(path, encoding="utf-8") as f:
                out |= {l.strip() for l in f if l.strip()}
    return out


def can_move(tour, titles):
    """Can a key `tour` reach a prediction? backtest.roster_flags matches the page,
    its sub-pages and its parents."""
    return any(t == tour or t.startswith(tour + "/") or tour.startswith(t + "/") for t in titles)


def auto_promote(live, cand, titles, cap=AUTO_MAX):
    """-> (new live dict, applied diffs, held diffs). Every change that cannot move a
    prediction is applied; those that can are applied when there are at most `cap`
    of them, otherwise all of them are held for review. Hand-confirmed entries stay."""
    live = live or {}
    full = keep_manual(live, cand)
    diffs = diff_events(live, full)
    moving = [d for d in diffs if can_move(d[2], titles)]
    held = moving if len(moving) > cap else []
    new = json.loads(json.dumps(live))
    for d in diffs:
        if d in held:
            continue
        kind, team, tour, _ = d
        if kind == "removed":
            new.get(team, {}).pop(tour, None)
            if team in new and not new[team]:
                del new[team]
        else:
            new.setdefault(team, {})[tour] = json.loads(json.dumps(full[team][tour]))
    return new, [d for d in diffs if d not in held], held


def fmt(ev):
    if not ev:
        return "-"
    players = ", ".join(f"{s} for {r}" for s, r in ev.get("players", []))
    igl = " (covers IGL)" if ev.get("missing_igl") else ""
    return f"stand-in: {players}{igl}" if players else "stand-in recorded"


def report_md(diffs):
    lines = ["# Roster watch: candidate differs from live",
             "",
             f"The roster scraper found more than {AUTO_MAX} changes that move predictions in one run,",
             "so the daily refresh held them (everything else was applied). Review each",
             "entry, then promote with: `python pipeline/promote_rosters.py --yes`",
             "(after `python db/datasync.py pull`; it rebuilds the candidate from the page cache),",
             "then publish data/roster_events.json with `python db/datasync.py push`.",
             "",
             f"{len(diffs)} difference(s):", ""]
    for kind, team, tour, detail in diffs:
        lines.append(f"- **{kind}** `{team}` @ `{tour}`: {detail}")
    lines += ["",
              "Candidate file (not committed): `data/roster_events.candidate.json`",
              "Live file: `data/roster_events.json`"]
    return "\n".join(lines) + "\n"


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    report_path = argv[argv.index("--report") + 1] if "--report" in argv else \
        os.path.join(DATA, "roster_diff.md")
    live, cand = load(LIVE), load(CAND)
    if cand is None:
        print("no candidate file; run `python collectors/rosters.py --candidate` first",
              file=sys.stderr)
        return 2
    if live is None:
        print("no live roster_events.json yet; candidate becomes the baseline on first promote")
        return 0
    diffs = diff_events(live, keep_manual(live, cand))
    if not diffs:
        print("roster candidate matches live: no changes to review")
        if os.path.exists(report_path):
            os.remove(report_path)
        return 0
    with open(report_path, "w", encoding="utf-8") as f:
        f.write(report_md(diffs))
    print(f"{len(diffs)} roster difference(s); report at {report_path}")
    return 1


if __name__ == "__main__":
    sys.exit(main())
