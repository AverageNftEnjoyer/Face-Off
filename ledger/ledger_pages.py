#!/usr/bin/env python3
"""
ledger_pages.py -- the call a committed page build carried: read `out/index.html`
at a commit from git history and take a match's published value from it.

Moved out of ledger/ledger_backfill.py (2026-11-16) so checks/ledger_verify.py
(check B1: a published ledger entry equals the page at its cited commit) no
longer imports the backfill tool. ledger_backfill re-exports these names for
one release. Needs git (a full clone for old commits); stdlib only.
"""
import json
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402

PAGE = "out/index.html"      # the committed page builds (gitignored since; still in history)
DATA_MARK, META_MARK = "const DATA = ", "const META = "


def git(args, binary=False, root=None):
    r = subprocess.run(["git"] + args, cwd=root or paths.ROOT, capture_output=True, timeout=600)
    if r.returncode:
        return None
    return r.stdout if binary else r.stdout.decode("utf-8")


def extract_page(html):
    """(data, meta) embedded in a built page (viewer/build_viewer.py fills
    `const DATA = ...;` and `const META = ...;` in the template)."""
    dec = json.JSONDecoder()
    out = []
    for mark in (DATA_MARK, META_MARK):
        i = html.index(mark) + len(mark)
        out.append(dec.raw_decode(html, i)[0])
    return out[0], out[1]


def page_at(commit, root=None):
    """(data, meta) of the page committed in `commit`, or None."""
    raw = git(["show", f"{commit}:{PAGE}"], binary=True, root=root)
    return extract_page(raw.decode("utf-8")) if raw is not None else None


def published_value(pred, bo):
    """(team_a probability as the page carries it, scoreline), or None for a format with no call."""
    import pgsync
    pick = pgsync.pick_fields(pred, bo)
    return (pick["predicted_prob"], pick["predicted_scoreline"]) if pick else None
