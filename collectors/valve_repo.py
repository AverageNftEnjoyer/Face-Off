#!/usr/bin/env python3
"""
Read access to Valve's public Counter-Strike repository on GitHub, the source
of the per-series lineups (collectors/lineups.py) and of the second results
source (collectors/valve_results.py). Only its live/<year>/details/ pages are
read; nothing here ranks teams (the site's rankings are its own Elo).

Requests: a handful of GitHub API calls per process for the tree of live/
(root, live/, then one recursive call per year folder; shared by every
collector in the same daily refresh) and raw-file downloads. In GitHub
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
TREES_URL = f"https://api.github.com/repos/{REPO}/git/trees/"   # + <sha or "main">[?recursive=1]
RAW_URL = f"https://raw.githubusercontent.com/{REPO}/main/"
HOSTS = {"api.github.com", "raw.githubusercontent.com"}
UA = "Faceoff-CS2-insights/0.2 (non-commercial fan analytics; https://github.com/AverageNftEnjoyer/Face-Off)"
# Every caller reads only paths under live/ (lineups.tree_paths), so tree() lists live/ and
# nothing else of the repository's subfolders. Growth: the whole repository tree grows per file
# (20,483 entries, 6.6 MB on 2026-10-28, near GitHub's truncation limit of 100,000 entries /
# 7 MB), but one live/<year>/ subtree grows per snapshot within that year and stops at year end
# (4,200-4,600 entries, ~1.5 MB per full year), so one recursive call per year folder stays far
# below the limit. A subtree that still comes back truncated is listed one level, and each
# of its subfolders fetched the same way (_walk).
SUBTREE = "live"
# Response caps (docs/security/14): 32 MB for one tree response leaves room; one raw file (a
# details page, a global standings table) is tens to hundreds of KB.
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


def _tree_call(ref, recursive=False):
    return json.loads(_get(TREES_URL + ref + ("?recursive=1" if recursive else ""), api=True))


def _walk(sha, prefix, recursive=True):
    """Every entry under tree <sha>, paths prefixed with "<prefix>/". recursive: one
    recursive call; when GitHub truncates it (or recursive is False), list this level and
    walk each subfolder the same way. A truncated listing is refused: no partial tree."""
    if recursive:
        t = _tree_call(sha, recursive=True)
        if not t.get("truncated"):
            return [dict(e, path=f"{prefix}/{e['path']}") for e in t["tree"]]
    t = _tree_call(sha)
    if t.get("truncated"):
        raise ValueError(f"GitHub returned a truncated tree for {prefix}/")
    out = []
    for e in t["tree"]:
        e = dict(e, path=f"{prefix}/{e['path']}")
        out.append(e)
        if e["type"] == "tree":
            out.extend(_walk(e["sha"], e["path"]))
    return out


def tree():
    """The repository tree as {"sha", "tree": [entries], "truncated": False}, in the shape and
    order of GitHub's recursive tree, cut to what callers read: every root entry, plus every
    entry under live/ (SUBTREE); other root folders appear without their contents. Calls (once
    per process): the root, live/, then one recursive call per live/<year>/."""
    if not _TREE:
        root = _tree_call("main")
        if root.get("truncated"):
            raise ValueError("GitHub returned a truncated repository root tree")
        entries = []
        for e in root["tree"]:
            entries.append(e)
            if e["path"] == SUBTREE and e["type"] == "tree":
                entries.extend(_walk(e["sha"], SUBTREE, recursive=False))
        _TREE.append({"sha": root.get("sha"), "url": root.get("url"), "tree": entries, "truncated": False})
    return _TREE[0]
