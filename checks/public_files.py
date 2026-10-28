#!/usr/bin/env python3
"""
public_files.py -- the published folder holds only the site, nothing else
(docs/security/02-git-folder.md, 03-supabase-storage.md, 04-price-from-browser.md).

Vercel serves everything in public/ (vercel.json outputDirectory). The build
writes only display files there; this check fails the build if anything else
lands in it, so a source file, a data dump, a .env or a .git folder can never
be served:

  1. every file matches ALLOWED: the page, status.json, images under img/, and
     the lazy JSON shards under pairs/, notes/, ctx/ and sim/;
  2. no path part starts with a dot (.git, .env, .DS_Store);
  3. no file looks like a credential (secret_scan.PATTERNS), and none holds the
     literal value of a secret env var present at build time (DATABASE_URL on
     Vercel); only the variable's name is printed;
  4. no gated (beta / Live Edge) data is published: no market field
     (GATED_KEYS) and no Polymarket token id in any file, and no module that
     builds the site (BUILDER_DIRS) imports an edge/ module. Gated data is served
     only by an api/ endpoint behind _beta.check, never in the page or a lazy
     file, because every published file is public by URL.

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

# keys only Live Edge data has (edge/, market_map / market_prices / edge_alerts), as JSON keys
GATED_KEYS = re.compile(r'"(?:best_ask|best_bid|market_price|market_prices|market_map|edges|edge_alerts?|'
                        r'token_a|token_b|clob_token_ids|pm_event|ask_depth|bid_depth)"\s*:')
TOKEN_ID = re.compile(r'"\d{60,80}"')          # a Polymarket CLOB token id (~77 digits)
BUILDER_DIRS = ("viewer", "context", "model")    # the code the site build runs (scripts/vercel-build.sh)

IMG = r"\.(?:png|jpe?g|webp|svg|gif|ico|avif|woff2)"   # woff2: the self-hosted fonts (build_viewer.font_faces)
ALLOWED = [re.compile(p + r"\Z") for p in (
    r"index\.html",
    r"status\.json",
    r"img/[A-Za-z0-9._/-]+" + IMG,
    r"pairs/[A-Za-z0-9._/-]+\.json",     # matchup grids (build_viewer pair_shards)
    r"notes/[A-Za-z0-9._/-]+\.json",     # notes inputs snapshot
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
    return out, len(files)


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
    """Site-building modules that import an edge/ module (gated data could reach the page)."""
    import ast
    edge = {f[:-3] for f in os.listdir(os.path.join(paths.ROOT, "edge")) if f.endswith(".py")}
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
                        out.append(f"{d}/{f}:{node.lineno}: imports edge module {n} (gated data must not reach the site build)")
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
    print(f"public_files: OK ({n} files, all expected, no credentials, no gated data)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
