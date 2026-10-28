#!/usr/bin/env bash
# Build the site once, on the GitHub runner, and upload it to Vercel as a prebuilt deployment
# (docs/research/build-once-2026-10-27.md).
#
# The refresh workflows already build the bundle (and the daily one the page and the lazy files)
# before they publish. This script finishes that build and uploads it with the Vercel CLI
# (`vercel build` writes the Build Output API v3 folder .vercel/output: public/ as static files,
# vercel.json's headers / cleanUrls as routes, the two api/ Python functions; `vercel deploy
# --prebuilt --prod` uploads it), so Vercel does not build the site a second time.
#
# Never breaks the site: anything that stops a prebuilt deploy (no Vercel secrets, the branch
# moved, data changed after the bundle, Neon holds newer data, a build or upload error) falls back
# to the deploy hook, so Vercel builds from Neon exactly as before. A deployment that fails is
# never promoted: the live site keeps serving the last good one.
#
#   bash scripts/deploy-site.sh inputs           right after the bundle: fingerprint data/ (what it read)
#   bash scripts/deploy-site.sh build [--lazy]   after the publish: check the build is still current,
#                                                then the notes, the page and status.json (--lazy:
#                                                also ctx/ and sim/); GITHUB_OUTPUT built=true|false
#   bash scripts/deploy-site.sh deploy           prebuilt deploy when built=true and the Vercel
#                                                secrets are set; else, or on failure, the deploy hook
#
# Environment. build: HAVE_VERCEL ("true" when the VERCEL_TOKEN secret is set, never the token),
# DATABASE_URL (datasync status; the context export with --lazy). deploy: SITE_BUILT, VERCEL_TOKEN,
# VERCEL_ORG_ID, VERCEL_PROJECT_ID, VERCEL_DEPLOY_HOOK. The token reaches only `vercel pull` and
# `vercel deploy` (as VERCEL_TOKEN in their environment, never on a command line or in a log).
set -uo pipefail
cd "$(dirname "$0")/.." || exit 1

CLI_DIR=scripts/vercel-cli                       # package.json + package-lock.json: the CLI, pinned with integrity
INPUTS="${RUNNER_TEMP:-/tmp}/site-inputs.sha256"
# Data files the site build never reads, or a pure cache (a hit and a miss give the same values):
# a change to them after the bundle, or a newer copy in Neon, does not make the built site stale.
# Anything else that changed sends the deploy to the hook (Vercel rebuilds from Neon).
IGNORE='^(\.datasync\.json|ledger_[^/]*|refresh_status\.json|cc_decisions\.json|veto_dist_cache\.json|.*\.tmp)$'
# files Vercel's own build creates beside the sources, which the functions may therefore carry
GENERATED='viewer/data-bundle.json viewer/notes-inputs.json viewer/ledger-inputs.json api/pyproject.toml api/uv.lock api/.python-version'

note() { echo "::notice::$*"; [ -n "${GITHUB_STEP_SUMMARY:-}" ] && echo "- $*" >> "$GITHUB_STEP_SUMMARY"; return 0; }
warn() { echo "::warning::$*"; [ -n "${GITHUB_STEP_SUMMARY:-}" ] && echo "- **${*}**" >> "$GITHUB_STEP_SUMMARY"; return 0; }

# sha256 + path (relative to data/) of every data file but data/raw/ (the page cache and the images:
# no step after the bundle writes there)
fingerprint() { (cd data && find . -type f ! -path './raw/*' -print0 | LC_ALL=C sort -z | xargs -0 sha256sum) | sed -E 's#^([0-9a-f]{64}) [ *]\./#\1  #'; }

# true when this checkout is the branch tip with no edited tracked file: the deployment then has
# the code a Vercel build of the branch would have
same_code() {
  local ref="${GITHUB_REF_NAME:-main}" tip head
  head=$(git rev-parse HEAD) || return 1
  tip=$(git ls-remote origin "refs/heads/$ref" 2>/dev/null | cut -f1)
  if [ -z "$tip" ] || [ "$tip" != "$head" ]; then
    note "the branch $ref moved during this run (${head:0:7} here, ${tip:0:7} on GitHub): the deploy hook builds the newest code"
    return 1
  fi
  if ! git diff --quiet HEAD --; then
    note "tracked files were edited during this run ($(git diff --name-only HEAD -- | head -5 | tr '\n' ' ')): the deploy hook builds the committed code"
    return 1
  fi
}

cmd_inputs() {
  fingerprint > "$INPUTS" && echo "site inputs: $(wc -l < "$INPUTS") data files fingerprinted"
}

cmd_build() {
  local lazy=0 changed newer st
  [ "${1:-}" = "--lazy" ] && lazy=1
  if [ "${HAVE_VERCEL:-}" != "true" ]; then
    note "VERCEL_TOKEN is not set: the deploy hook rebuilds the site on Vercel (as before)"
    return 0
  fi
  same_code || return 0
  # 1. the data the bundle read is what this run published (notes excepted: rebuilt below)
  if [ -s "$INPUTS" ]; then
    changed=$(diff "$INPUTS" <(fingerprint) | sed -n 's/^[<>] [0-9a-f]\{64\}  //p' | LC_ALL=C sort -u | grep -v '^notes_' | grep -Ev "$IGNORE")
    if [ -n "$changed" ]; then
      note "data changed after the bundle was built ($(echo "$changed" | head -5 | tr '\n' ' ')): the deploy hook rebuilds the site from Neon"
      return 0
    fi
  else
    note "no fingerprint of the bundle's inputs: the deploy hook rebuilds the site from Neon"
    return 0
  fi
  # 2. Neon holds nothing newer (another workflow may have published while this one ran)
  if [ -z "${DATABASE_URL:-}" ]; then
    note "no DATABASE_URL to compare with Neon: the deploy hook rebuilds the site"
    return 0
  fi
  st=$(python db/datasync.py status) || { warn "datasync status failed: the deploy hook rebuilds the site"; return 0; }
  newer=$(echo "$st" | sed -nE 's/^  (only in the database|deleted in the database|changed in the database|changed both sides|deleted here|new here|changed here) +//p' | grep -Ev "$IGNORE")
  if [ -n "$newer" ]; then
    note "this copy and Neon differ ($(echo "$newer" | head -5 | tr '\n' ' ')): the deploy hook rebuilds the site from Neon"
    return 0
  fi
  # 3. finish the site: notes (a step after the bundle may have written reads), page, lazy files,
  # status feed. A failure here is a real build error: a red step, and the deploy uses the hook.
  python viewer/build_bundle.py --notes-only viewer/data-bundle.json \
    && python viewer/build_viewer.py public/index.html \
    && { [ "$lazy" = 0 ] || { python context/context_export.py public && python viewer/sim_build.py public; }; } \
    && python viewer/write_status.py public/status.json \
    || { warn "the site build failed: the deploy hook rebuilds the site on Vercel"; return 1; }
  BUILT=true
}

cmd_deploy() {
  local why=""
  if [ "${SITE_BUILT:-}" != "true" ]; then
    why="no prebuilt site from this run (reason in the build step above)"
  elif [ -z "${VERCEL_TOKEN:-}" ] || [ -z "${VERCEL_ORG_ID:-}" ] || [ -z "${VERCEL_PROJECT_ID:-}" ]; then
    why="VERCEL_TOKEN, VERCEL_ORG_ID or VERCEL_PROJECT_ID is not set"
  elif prebuilt; then
    return 0
  else
    warn "the prebuilt deploy failed: falling back to the deploy hook (the live site keeps the last good deployment)"
  fi
  [ -n "$why" ] && echo "$why: the deploy hook rebuilds the site on Vercel."
  if [ -z "${VERCEL_DEPLOY_HOOK:-}" ]; then
    warn "VERCEL_DEPLOY_HOOK secret is missing: the site is not rebuilt with this data"
    return 0
  fi
  curl -fsS -X POST "$VERCEL_DEPLOY_HOOK" > /dev/null && note "Vercel rebuild started (deploy hook)."
}

prebuilt() {
  local t0=$SECONDS rc
  same_code || return 1   # again, right before the upload
  upload; rc=$?
  # always: the moved .vercelignore back, no .vercel/ (project settings, pulled env) or builder files left
  [ -f "$IGN" ] && mv "$IGN" .vercelignore
  rm -rf .vercel
  for f in api/pyproject.toml api/uv.lock api/.python-version; do
    git ls-files --error-unmatch "$f" > /dev/null 2>&1 || rm -f "$f"
  done
  [ "$rc" = 0 ] || return 1
  note "Site deployed prebuilt from this run in $((SECONDS - t0)) s (Vercel did not rebuild it)."
}

IGN="${RUNNER_TEMP:-/tmp}/vercelignore.moved"

# every command checked on its own (set -e does not apply inside a function whose status is tested)
upload() {
  local cli="${RUNNER_TEMP:-/tmp}/vercel-cli" vc url
  vc="$cli/node_modules/.bin/vercel"
  # the CLI outside the checkout (its node_modules must not end up in a function), every package
  # checked against the lockfile's integrity hashes, no install scripts
  rm -rf "$cli" && mkdir -p "$cli" && cp "$CLI_DIR/package.json" "$CLI_DIR/package-lock.json" "$cli/" || return 1
  npm ci --prefix "$cli" --ignore-scripts --no-audit --no-fund --loglevel=error || return 1
  # uv: @vercel/python installs the functions' requirements with it (the version its builder pins)
  python -m pip install --disable-pip-version-check --require-hashes --only-binary=:all: -q -r "$CLI_DIR/uv-requirements.txt" || return 1
  "$vc" --version || return 1
  # project settings + production env into .vercel/ (the env file is deleted after the build)
  "$vc" pull --yes --environment=production > /dev/null || { echo "::error::vercel pull failed"; return 1; }
  # the same builders as Vercel's own build; vercel-build.sh only checks the prebuilt public/
  # (header_trust, page_smoke, public_files). No token: building needs none.
  env -u VERCEL_TOKEN -u VERCEL_AUTH_TOKEN FACEOFF_PREBUILT=1 "$vc" build --prod || { echo "::error::vercel build failed"; return 1; }
  rm -f .vercel/.env.*
  # the functions carry only the code and the files Vercel's own build would have (no stray
  # local file, never a secret)
  python - "$GENERATED" <<'PY' || return 1
import glob, json, subprocess, sys
tracked = set(subprocess.run(["git", "ls-files", "-z"], capture_output=True, check=True).stdout.decode().split("\0"))
allowed = tracked | set(sys.argv[1].split())
bad, funcs = [], []
for cfg in sorted(c.replace("\\", "/") for c in glob.glob(".vercel/output/functions/**/.vc-config.json", recursive=True)):
    funcs.append(cfg.split("/functions/")[1].rsplit("/", 1)[0])
    bad += [f"{funcs[-1]}: {k}" for k in json.load(open(cfg)).get("filePathMap", {})
            if not k.startswith("_vendor/") and k not in allowed]
print("functions:", ", ".join(funcs) or "none")
if not funcs or not glob.glob(".vercel/output/static/index.html"):
    print("::error::the build output has no functions or no index.html")
    sys.exit(1)
if bad:
    print("::error::unexpected files in a function:", *bad[:30], sep="\n  ")
    sys.exit(1)
PY
  # .vercelignore (a manual upload from a local copy: docs/security/02-git-folder.md) would drop the
  # functions' generated files (viewer/notes-inputs.json, vercel.json includeFiles) from a prebuilt
  # upload; Vercel's own build has them. The check above allows only those and tracked code, so
  # the upload goes without it (put back by prebuilt).
  if [ -f .vercelignore ]; then mv .vercelignore "$IGN" || return 1; fi
  url=$(timeout 900 "$vc" deploy --prebuilt --prod) || { echo "::error::vercel deploy failed"; return 1; }
  case "$url" in https://*) echo "deployed $url" ;; *) echo "::error::vercel deploy printed no deployment URL"; return 1 ;; esac
}

case "${1:-}" in
  inputs) cmd_inputs ;;
  build)
    shift; BUILT=false; cmd_build "$@"; rc=$?
    echo "built=$BUILT"; [ -n "${GITHUB_OUTPUT:-}" ] && echo "built=$BUILT" >> "$GITHUB_OUTPUT"
    exit $rc ;;
  deploy) cmd_deploy ;;
  *) echo "usage: bash scripts/deploy-site.sh inputs | build [--lazy] | deploy" >&2; exit 2 ;;
esac
