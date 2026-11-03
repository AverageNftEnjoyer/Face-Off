#!/usr/bin/env bash
# The live tournament refresh on the Lightsail instance (docs/live-edge/d-engine.md, "Live results").
# Run by faceoff-refresh.timer every 5 minutes as the faceoff user (faceoff-refresh.service); the same
# steps as .github/workflows/live-refresh.yml, which stays as the manual fallback:
#   1. the data working copy lives in /opt/faceoff/app/data (pulled from Neon once, then kept);
#   2. pipeline/daily_refresh.py --live (1 to 3 Liquipedia requests; exits at once when nothing is live);
#   3. only when a data file changed: the quality gates, the Postgres sync, the compare-and-set publish to
#      Neon (another writer's newer file is skipped and the copy re-pulled), then the Vercel deploy hook.
# A quiet run touches neither Liquipedia nor Neon. No migrations here (the owner login never leaves Jack's
# machine and GitHub). Secrets: DATABASE_URL (writer) and VERCEL_DEPLOY_HOOK from /etc/faceoff/engine.env,
# never printed.
set -uo pipefail
cd /opt/faceoff/app
PY=(/opt/faceoff/venv/bin/python -B)
export FACEOFF_DATA_BY="lightsail live refresh"
OUT=$(mktemp)
trap 'rm -f "$OUT"' EXIT
flag() { grep -E "^$1=" "$OUT" | tail -1 | cut -d= -f2; }

# the working copy, once (or after a failed publish reset it)
if [ ! -s data/.datasync.json ]; then
    echo "no data working copy: pulling it from Neon"
    "${PY[@]}" db/datasync.py pull --reset || { echo "pull failed"; exit 1; }
fi

refresh_ok=1
"${PY[@]}" pipeline/daily_refresh.py --live || { refresh_ok=0; echo "WARNING the live refresh step failed"; }

: > "$OUT"
GITHUB_OUTPUT="$OUT" "${PY[@]}" db/datasync.py local || exit 1
if [ "$refresh_ok" = 1 ]; then
    "${PY[@]}" checks/results_complete.py || echo "WARNING finished matches are missing from the rated data"
fi
if [ "$(flag dirty)" != "true" ]; then
    echo "nothing changed"
    exit 0
fi

"${PY[@]}" checks/data_gates.py --old-store || { echo "ERROR the data quality gates failed: nothing published"; exit 1; }
"${PY[@]}" db/pgsync.py || echo "WARNING the Postgres sync failed (the next run retries)"

: > "$OUT"
rc=0
GITHUB_OUTPUT="$OUT" "${PY[@]}" db/datasync.py push || rc=$?
if [ "$rc" = 3 ]; then
    echo "WARNING some files were changed by another run meanwhile: re-pulling"
    "${PY[@]}" db/datasync.py pull --reset || true
elif [ "$rc" != 0 ]; then
    echo "ERROR the publish failed (exit $rc)"
    exit "$rc"
fi

if [ "$(flag changed)" = "true" ]; then
    if [ -z "${VERCEL_DEPLOY_HOOK:-}" ]; then
        echo "WARNING VERCEL_DEPLOY_HOOK is not set in /etc/faceoff/engine.env: the site is not rebuilt"
    elif curl -fsS -m 30 -X POST "$VERCEL_DEPLOY_HOOK" > /dev/null; then
        echo "Vercel rebuild started"
    else
        echo "WARNING the Vercel deploy hook did not answer"
    fi
fi
"${PY[@]}" pipeline/daily_refresh.py --check-status --max-stale-minutes 30 || echo "WARNING a live tournament page is still stale"
exit 0
