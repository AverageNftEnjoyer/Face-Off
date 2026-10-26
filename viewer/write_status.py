#!/usr/bin/env python3
"""Write public/status.json: a tiny public feed of the newest finished series, and the
windows in which a tracked match can change.

The page's result alerts poll this file (a few KB) instead of re-downloading the
whole site. The live trigger (scripts/live-trigger) reads "watch" to start the live
refresh only while a match is due, under way or overdue (events.watch_windows, the
rule the live refresh itself applies). It is derived from the data bundle built just
before it, so it can never disagree with the page it ships beside.

  {"generated_at": ..., "data_through": ..., "data_hash": ...,
   "results": [{"id", "event", "stage", "day", "team_a", "team_b",
                "series_score", "winner"}, ...],      newest first, capped
   "watch": [{"from", "start", "to", "event", "match"}, ...]}  windows not yet over
                           at generated_at, earliest first, capped; "start" is the
                           scheduled start (null for a match with a date but no time)

USAGE (repo root):  python viewer/write_status.py [OUT.json] [--bundle PATH]
Stdlib only.
"""
import hashlib
import json
import os
import sys
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import paths  # noqa: E402,F401  (puts every code folder on sys.path)
import events as E  # noqa: E402

CAP = 60
# Watch windows grow with the unfinished matches scheduled from now on (a busy tournament
# day: a few dozen); a window drops out once it is over or its match is finished.
WATCH_CAP = 200


def result_id(r):
    raw = "|".join([r.get("event_slug") or "", r.get("day") or "", r.get("team_a") or "",
                    r.get("team_b") or "", r.get("stage") or ""])
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:12]


def _iso(t):
    return t.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def watch(bundle, now=None):
    """The watch windows (events.watch_windows) of every tracked event in the bundle that
    are not over at `now` (default: the bundle's generated_at), earliest first."""
    if now is None:
        g = bundle.get("generated_at")
        now = datetime.fromisoformat(g.replace("Z", "+00:00")) if g else datetime.now(timezone.utc)
    out = []
    for ev in (bundle.get("data") or {}).get("events") or []:
        for lo, hi, m in E.watch_windows(ev):
            if hi >= now:
                start = E.match_start(m)
                out.append({"from": _iso(lo), "start": _iso(start) if start else None, "to": _iso(hi),
                            "event": ev.get("slug"),
                            "match": f"{m.get('t1') or 'TBD'} vs {m.get('t2') or 'TBD'}"})
    return sorted(out, key=lambda w: (w["from"], w["event"] or "", w["match"]))[:WATCH_CAP]


def build(bundle):
    results = []
    for r in (bundle.get("results") or [])[:CAP]:
        results.append({
            "id": result_id(r), "event": r.get("event"), "stage": r.get("stage"), "day": r.get("day"),
            "team_a": r.get("team_a"), "team_b": r.get("team_b"),
            "series_score": r.get("series_score"), "winner": r.get("winner"),
        })
    return {"generated_at": bundle.get("generated_at"), "data_through": bundle.get("data_through"),
            "data_hash": bundle.get("data_hash"), "results": results, "watch": watch(bundle)}


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    bundle_path = argv[argv.index("--bundle") + 1] if "--bundle" in argv else os.path.join(HERE, "data-bundle.json")
    pos = [a for i, a in enumerate(argv) if not a.startswith("--") and (i == 0 or argv[i - 1] != "--bundle")]
    out_path = pos[0] if pos else os.path.join(os.path.dirname(HERE), "public", "status.json")
    with open(bundle_path, encoding="utf-8") as f:
        bundle = json.load(f)
    status = build(bundle)
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(status, f, separators=(",", ":"), ensure_ascii=False, sort_keys=True)
    print(f"wrote {out_path}: {len(status['results'])} results, {len(status['watch'])} watch windows, "
          f"data through {status['data_through']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
