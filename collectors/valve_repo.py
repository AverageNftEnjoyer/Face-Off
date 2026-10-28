#!/usr/bin/env python3
"""
Read access to Valve's public Counter-Strike repository on GitHub, the source
of the per-series lineups (collectors/lineups.py) and of the second results
source (collectors/valve_results.py). Only its live/<year>/details/ pages are
read; nothing here ranks teams (the site's rankings are its own Elo).

Requests: one GitHub API call per process (the repository tree, shared by
both collectors in the same daily refresh) and raw-file downloads. In GitHub
Actions the workflow's GITHUB_TOKEN is sent to the API to avoid the shared
unauthenticated rate limit.
"""

import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402,F401  (puts every code folder on sys.path)
import netsafe  # noqa: E402

REPO = "ValveSoftware/counter-strike_regional_standings"
TREE_URL = f"https://api.github.com/repos/{REPO}/git/trees/main?recursive=1"
RAW_URL = f"https://raw.githubusercontent.com/{REPO}/main/"
HOSTS = {"api.github.com", "raw.githubusercontent.com"}
UA = "Faceoff-CS2-insights/0.2 (non-commercial fan analytics; https://github.com/AverageNftEnjoyer/Face-Off)"
# Response caps (docs/security/14). The tree grows per file in the repository (about 20,500
# entries, 6.6 MB of JSON on 2026-10-28; GitHub truncates a tree past 100,000 entries / 7 MB of
# array, which tree() refuses), so 32 MB leaves room; one raw file (a details page, a global
# standings table) is tens to hundreds of KB.
TREE_MAX_BYTES = 32 * 1024 * 1024
FILE_MAX_BYTES = 4 * 1024 * 1024


def _get(url, api=False):
    headers = {"User-Agent": UA}
    if api and os.environ.get("GITHUB_TOKEN"):
        headers["Authorization"] = "Bearer " + os.environ["GITHUB_TOKEN"]
    # fixed hosts, no redirect to another host: the token never leaves GitHub (docs/security/14)
    with netsafe.open(url, HOSTS, headers=headers, timeout=60,
                      max_bytes=TREE_MAX_BYTES if api else FILE_MAX_BYTES) as r:
        return r.read().decode("utf-8")


_TREE = []


def tree():
    """The repository tree (one GitHub API call per process)."""
    if not _TREE:
        t = json.loads(_get(TREE_URL, api=True))
        if t.get("truncated"):
            raise ValueError("GitHub returned a truncated repository tree")
        _TREE.append(t)
    return _TREE[0]
