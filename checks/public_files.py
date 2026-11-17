#!/usr/bin/env python3
"""
public_files.py -- the published folder holds only the site, nothing else
(docs/security/02-git-folder.md, 03-supabase-storage.md, 04-price-from-browser.md).

Vercel serves everything in public/ (vercel.json outputDirectory). The build
writes only display files there; this check fails the build if anything else
lands in it, so a source file, a data dump, a .env or a .git folder can never
be served:

  1. every file matches ALLOWED: the page, status.json, images under img/, and
     the lazy JSON shards under pairs/, h2h/, vd/, rt/, plays/, major/, notes/, ctx/ and sim/;
  2. no path part starts with a dot (.git, .env, .DS_Store);
  3. no file looks like a credential (secret_scan.PATTERNS), and none holds the
     literal value of a secret env var present at build time (DATABASE_URL on
     Vercel); only the variable's name is printed;
  4. no market price, book or token is published in a file: no market field
     (GATED_KEYS) and no Polymarket token id in any file, and no module that
     builds the site (BUILDER_DIRS) imports an edge/ or props/ module
     (FORBIDDEN_DIRS; props/ holds the owner's private sportsbook tools). Since the owner's
     decision of 2026-11-02 market prices are public, shown to every visitor in
     the matchup's Market tab, but they change every few seconds and grow with
     time, so they are never inlined or written as a lazy file: the browser
     fetches them from the live engine (engine/live_http.py, its own host). The
     page carries only DATA.mkt (market_index.market_index: which matches have
     a mapped market; keys "k", "ev", "n", none of them a GATED_KEYS name), read
     from market_map through db/market_queries.py, not edge/, so both rules stand
     unchanged and still catch a price or token that leaks into public/.
     One stated exception (Jack, 2026-11-10; CLAUDE.md): the Stats page's
     live calls (plays/, lazy_shards.plays_file) give each posted play
     the one price it was posted at in Discord and, pre-match, its close:
     a record of what was said, a few a day, sharded by month, never a
     book, depth, token or price series (no GATED_KEYS name in it);
     Gated data (beta, later paid) is still served only by an api/ endpoint
     behind _beta.check, never in the page or a lazy file, because every
     published file is public by URL;
  5. nothing points a reader at hidden source or switches on hidden code
     (docs/security/17-source-maps.md): no sourceMappingURL / sourceURL
     comment, no `debugger` statement, no browser-side key shape the commit
     scan does not cover (PAGE_KEYS: JWT, Google, Stripe secret, Slack), and
     every URL query switch the page reads is in QUERY_SWITCHES (each one may
     accept only localhost values or harmless display options).

A new kind of published file (a new lazy folder) is added to ALLOWED in the
same change that writes it.

USAGE (repo root):  python checks/public_files.py public
Runs at the end of the Vercel build, in ci.yml and the pre-push hook. Stdlib only.
"""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402  (puts every code folder on sys.path)
import secret_scan  # noqa: E402

# keys only Live Edge price / book / token data has (edge/, market_map / market_prices / edge_alerts, the
# engine's answers), as JSON keys: public since 2026-11-02, but served live by the engine, never as a file
GATED_KEYS = re.compile(r'"(?:best_ask|best_bid|market_price|market_prices|market_map|edges|edge_alerts?|'
                        r'token_a|token_b|clob_token_ids|pm_event|ask_depth|bid_depth)"\s*:')
TOKEN_ID = re.compile(r'"\d{60,80}"')          # a Polymarket CLOB token id (~77 digits)
BUILDER_DIRS = ("viewer", "context", "model", "collectors", "insights")   # the code the site build runs (scripts/vercel-build.sh)
FORBIDDEN_DIRS = ("edge", "props")   # no BUILDER_DIRS module imports one of these (rule 4)

# source maps, debug hooks and browser-side key shapes (docs/security/17-source-maps.md); the
# commit-side shapes are secret_scan.PATTERNS, which this check also runs
SOURCE_REF = re.compile(r"[#@]\s*source(?:Mapping)?URL\s*=")
DEBUGGER = re.compile(r"(?<![\w.$])debugger\s*;")
PAGE_KEYS = [
    ("JWT", re.compile(r"(?<![A-Za-z0-9_-])eyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}")),
    ("Google API key", re.compile(r"(?<![A-Za-z0-9_-])AIza[0-9A-Za-z_-]{35}")),
    ("Stripe secret key", re.compile(r"(?<![A-Za-z0-9])[sr]k_(?:live|test)_[A-Za-z0-9]{16,}")),
    ("Slack token", re.compile(r"(?<![A-Za-z0-9])xox[abposr]-[A-Za-z0-9-]{10,}")),
]
# URL query switches the page may read (URLSearchParams(...).get("name")); a new one is
# reviewed here first: it accepts only localhost values or display options, never a gate
QUERY_SWITCHES = {"notesapi"}   # dev override, regex-pinned to http://127.0.0.1 / localhost
QUERY_GET = re.compile(r"URLSearchParams\([^)]*\)\s*\.\s*(?:get|has|getAll)\(\s*['\"`]([^'\"`]+)")

IMG = r"\.(?:png|jpe?g|webp|svg|gif|ico|avif|woff2)"   # woff2: the self-hosted fonts (page_assets.font_faces)
ALLOWED = [re.compile(p + r"\Z") for p in (
    r"index\.html",
    r"status\.json",
    r"mkt-calls\.json",                  # each mapped match's chance and range, the engine's pre-match model input
    r"img/[A-Za-z0-9._/-]+" + IMG,
    r"pairs/[A-Za-z0-9._/-]+\.json",     # matchup grids (lazy_shards.pair_shards)
    r"h2h/[0-9a-f]{12}/[A-Za-z0-9._-]+\.json",   # head-to-head meetings, per team (lazy_shards.h2h_shards)
    r"vd/[0-9a-f]{12}/[A-Za-z0-9._-]+\.json",    # finished matches' veto chances, per tournament (lazy_shards.vd_shards)
    r"rt/[0-9a-f]{12}/[A-Za-z0-9._-]+\.json",    # round tendencies, per team (lazy_shards.rt_shards)
    r"plays/[0-9a-f]{12}/[0-9]{4}m[0-9]{2}\.json",   # the graded live calls, one file a month (lazy_shards.plays_file)
    r"major/[0-9a-f]{12}/[a-z0-9-]+\.[a-z0-9-]+\.json",   # the Major section, per event and stage (lazy_shards.major_shards)
    r"notes/[0-9a-f]{12}/(?:core|[0-9]{4}q[1-4])\.json",   # notes snapshot: core + quarter shards
    r"ctx/[A-Za-z0-9._/-]+\.json",       # context export (context/context_export.py)
    r"sim/[A-Za-z0-9._/-]+\.json",       # simulator shards (viewer/sim_build.py)
)]


def problems(root):
    out = []
    files = []
    for d, dirs, fs in os.walk(root):
        for x in dirs:
            if x.startswith("."):
                out.append(f"{os.path.relpath(os.path.join(d, x), root)}/: hidden folder")
        dirs[:] = [x for x in dirs if not x.startswith(".")]
        for f in fs:
            rel = os.path.relpath(os.path.join(d, f), root).replace("\\", "/")
            files.append(rel)
            if f.startswith("."):
                out.append(f"{rel}: hidden file")
            elif not any(rx.match(rel) for rx in ALLOWED):
                out.append(f"{rel}: not an expected site file")
    out += secret_scan.scan_files(sorted(files), root, secret_scan.env_values())
    out += gated_data(root, files)
    out += page_leaks(root, files)
    return out, len(files)


def page_leaks(root, files):
    """Source-map references, debug hooks, browser key shapes, unreviewed query switches."""
    out = []
    for rel in files:
        if not rel.endswith((".json", ".html")):
            continue
        with open(os.path.join(root, rel), encoding="utf-8", errors="replace") as fh:
            text = fh.read()
        line = lambda m: text.count("\n", 0, m.start()) + 1  # noqa: E731
        m = SOURCE_REF.search(text)
        if m:
            out.append(f"{rel}:{line(m)}: source map / sourceURL reference")
        if rel.endswith(".html"):
            m = DEBUGGER.search(text)
            if m:
                out.append(f"{rel}:{line(m)}: debugger statement")
            for m in QUERY_GET.finditer(text):
                if m.group(1) not in QUERY_SWITCHES:
                    out.append(f"{rel}:{line(m)}: query switch '{m.group(1)}' not in QUERY_SWITCHES")
        for kind, rx in PAGE_KEYS:
            m = rx.search(text)
            if m:
                out.append(f"{rel}:{line(m)}: looks like a {kind}")
    return out


def gated_data(root, files):
    """Market fields or token ids in published text files."""
    out = []
    for rel in files:
        if not rel.endswith((".json", ".html")):
            continue
        with open(os.path.join(root, rel), encoding="utf-8", errors="replace") as fh:
            text = fh.read()
        m = GATED_KEYS.search(text) or TOKEN_ID.search(text)
        if m:
            out.append(f"{rel}: gated Live Edge data ({m.group(0)[:30]}) in a public file")
    return out


def builder_imports():
    """Site-building modules that import an edge/ or props/ module (gated data or the owner's
    private sportsbook tools could reach the page)."""
    import ast
    edge = {f[:-3] for d in FORBIDDEN_DIRS for f in os.listdir(os.path.join(paths.ROOT, d)) if f.endswith(".py")}
    out = []
    for d in BUILDER_DIRS:
        for f in sorted(os.listdir(os.path.join(paths.ROOT, d))):
            if not f.endswith(".py"):
                continue
            path = os.path.join(paths.ROOT, d, f)
            for node in ast.walk(ast.parse(open(path, encoding="utf-8").read(), path)):
                names = [a.name for a in node.names] if isinstance(node, ast.Import) else                         [node.module or ""] if isinstance(node, ast.ImportFrom) else []
                for n in names:
                    if n.split(".")[0] in edge:
                        out.append(f"{d}/{f}:{node.lineno}: imports {n}, an edge/ or props/ module (gated data and the "
                                   "private props tools must not reach the site build)")
    return out


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    root = argv[0] if argv else "public"
    if not os.path.isdir(root):
        print(f"public_files: {root} is not a folder")
        return 1
    bad, n = problems(root)
    bad += builder_imports()
    if bad:
        print(f"public_files: {len(bad)} problem(s) in {root} (docs/security/02-git-folder.md):")
        for b in bad[:50]:
            print("  " + b)
        return 1
    print(f"public_files: OK ({n} files, all expected, no credentials, no gated data, no source maps)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
