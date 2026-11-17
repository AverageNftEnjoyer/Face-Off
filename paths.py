"""Where everything lives (the one place the folder layout is written down in code).

Every script and test starts with the same two lines:

    sys.path.insert(0, <repo root>)
    import paths  # noqa: E402

Importing this puts each code folder on sys.path, so modules import each other
by their flat names (`import backtest`, `import lpfetch`, `import events`) from
anywhere in the repo. A new code folder goes in CODE_DIRS (and in
ARCHITECTURE.md; tests/test_architecture.py checks both).
"""
import os
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(ROOT, "data")          # inputs, caches, committed outputs: no code
RAW = os.path.join(DATA, "raw")            # fetched pages, standings files, media
VIEWER = os.path.join(ROOT, "viewer")      # site builder + its template and media

CODE_DIRS = (
    "model",        # predictor, veto, rating/feature history
    "evaluation",   # walk-forward, weight fitting, leakage checks
    "research",     # by-hand studies and failed-gate candidates; nothing outside research/ imports them
    "insights",     # display-only match insight: notes engine, roster/tenure/round displays, AI match writing; never a model input
    "collectors",   # Liquipedia / Valve fetchers and parsers -> data/*.json
    "pipeline",     # scheduled refresh jobs and data maintenance
    "checks",       # data gates and freshness / consistency checks
    "viewer",       # bundle + static page builder
    "api",          # Vercel serverless functions (the on-demand notes endpoint)
    "db",           # Postgres (Neon) schema, migrations, connection and queries
    "context",      # context plane (B-tier and below): store, ingestion, API, data quality
    "ledger",       # prediction ledger: append-only record of published calls, scoring, metrics, audit
    "edge",         # Live Edge (docs/live-edge/): Polymarket client, market mapping and recording
    "props",        # the owner's private sportsbook tools (pricer, price sheet, odds log, odds math); never the site
    "engine",       # the always-on live engine: Polymarket books -> memory, Neon, the Market tab's endpoint
)

for _d in reversed(CODE_DIRS):
    _p = os.path.join(ROOT, _d)
    if _p not in sys.path:
        sys.path.insert(0, _p)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
