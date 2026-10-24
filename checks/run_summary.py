#!/usr/bin/env python3
"""
run_summary.py -- why a workflow run went red, on the run page itself.

Writes to $GITHUB_STEP_SUMMARY (the summary shown on the run page and linked
from GitHub's failure email): every step that failed, with the last lines of its
output, plus any step the refresh skipped (data/refresh_status.json "errors").
Job logs need admin access to read through the API; the summary does not.

The workflow passes its steps' outcomes as STEPS_JSON (`${{ toJSON(steps) }}`)
and each step it wants quoted tees its output to /tmp/steplog-<step id>.txt.

USAGE (in a workflow, as the last step):
    if: always()
    env: { STEPS_JSON: "${{ toJSON(steps) }}", RUN_TITLE: "Daily data refresh" }
    run: python checks/run_summary.py
Stdlib only.
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402

TAIL = 30


def summary(steps, title, logdir="/tmp", status_path=None):
    """-> markdown for the run page."""
    failed = [k for k, v in (steps or {}).items() if (v or {}).get("outcome") == "failure"]
    lines = [f"### {title}: {'needs attention' if failed else 'passed'}", ""]
    for k in failed:
        lines.append(f"**Step that needs attention:** `{k}`")
        p = os.path.join(logdir, f"steplog-{k}.txt")
        if os.path.exists(p):
            with open(p, encoding="utf-8", errors="replace") as f:
                tail = f.read().splitlines()[-TAIL:]
            lines += ["", "```", *tail, "```", ""]
    status_path = status_path or os.path.join(paths.DATA, "refresh_status.json")
    try:
        with open(status_path, encoding="utf-8") as f:
            st = json.load(f)
    except (OSError, ValueError):
        st = {}
    if st.get("stale_pages"):
        lines.append(f"- live pages stale since {st.get('stale_since')}: {st['stale_pages']}")
    for e in st.get("errors") or []:
        lines.append(f"- step skipped by the refresh: **{e.get('step')}** ({e.get('error_type')}: {e.get('message')})")
    return "\n".join(lines) + "\n"


def main():
    try:
        steps = json.loads(os.environ.get("STEPS_JSON") or "{}")
    except ValueError:
        steps = {}
    text = summary(steps, os.environ.get("RUN_TITLE") or "Run")
    path = os.environ.get("GITHUB_STEP_SUMMARY")
    if path:
        with open(path, "a", encoding="utf-8") as f:
            f.write(text)
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
