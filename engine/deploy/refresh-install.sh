#!/usr/bin/env bash
# Install (or update) the box live refresh on the Lightsail instance (pipeline/box_refresh.py; docs/major/tech.md 1.4).
#   sudo bash /opt/faceoff/app/engine/deploy/refresh-install.sh
# Uses the commit already checked out in /opt/faceoff/app (engine/deploy/deploy.sh puts it there): run it after every
# deploy.sh so both checkouts hold the same code. It never touches faceoff-live (the engine), faceoff-oddslog or Caddy:
# 1. /var/lib/faceoff-refresh/app: a writable shallow checkout of that same commit, fetched from the local engine
#    checkout (no network, no second deploy key); its data/ (gitignored) is kept across updates;
# 2. the root-only /etc/faceoff/refresh.env (created empty the first time; the owner fills it in);
# 3. the first `datasync pull --reset` (the data working copy from Neon, as the faceoff user, the secrets read by
#    systemd from refresh.env, never on a command line);
# 4. faceoff-liverefresh.service + .timer, the timer enabled (every 3 min; FACEOFF_REFRESH_MODE decides shadow / live).
set -euo pipefail
[ "$(id -u)" = 0 ] || { echo "run with sudo"; exit 1; }
APP=/opt/faceoff/app
VENV=/opt/faceoff/venv
BASE=/var/lib/faceoff-refresh
RAPP=$BASE/app
ENVF=/etc/faceoff/refresh.env
as_faceoff() { sudo -u faceoff -H "$@"; }

[ -f "$APP/pipeline/box_refresh.py" ] || { echo "$APP has no pipeline/box_refresh.py: deploy a commit that has it first"; exit 1; }
SHA=$(as_faceoff git -C "$APP" rev-parse HEAD)

# 1. the writable checkout at the engine's commit
install -d -m 700 -o faceoff -g faceoff "$BASE" "$BASE/state"
[ -d "$RAPP/.git" ] || { install -d -m 700 -o faceoff -g faceoff "$RAPP"; as_faceoff git -C "$RAPP" init --quiet; }
as_faceoff git -C "$RAPP" fetch --quiet --depth 1 "file://$APP" HEAD
as_faceoff git -C "$RAPP" -c advice.detachedHead=false checkout --quiet --force --detach FETCH_HEAD
[ "$(as_faceoff git -C "$RAPP" rev-parse HEAD)" = "$SHA" ] || { echo "the refresh checkout did not land on $SHA"; exit 1; }
as_faceoff git -C "$RAPP" gc --quiet --prune=now || true
as_faceoff "$VENV/bin/python" -I -B -c "import ast, sys; [ast.parse(open(f).read(), f) for f in sys.argv[1:]]" \
    "$RAPP"/pipeline/box_refresh.py "$RAPP"/pipeline/daily_refresh.py "$RAPP"/pipeline/refresh_scope.py "$RAPP"/collectors/lpfetch.py \
    "$RAPP"/collectors/collect_liquipedia.py "$RAPP"/collectors/netsafe.py "$RAPP"/collectors/events.py \
    "$RAPP"/db/datasync.py "$RAPP"/db/datastore.py "$RAPP"/db/pgsync.py "$RAPP"/db/series_ids.py "$RAPP"/db/pgconn.py "$RAPP"/db/queries.py "$RAPP"/db/market_queries.py "$RAPP"/db/ledger_queries.py \
    "$RAPP"/checks/data_gates.py "$RAPP"/checks/results_complete.py "$RAPP"/edge/market_record.py
echo "refresh checkout at $SHA"

# 2. the secrets file
[ -f "$ENVF" ] || install -m 600 -o root -g root /dev/null "$ENVF"
chmod 600 "$ENVF"
if ! grep -q '^DATABASE_URL=.\+' "$ENVF"; then
    echo "fill in $ENVF first (keys: $RAPP/engine/deploy/refresh.env.example; sudo nano $ENVF), then run this again"
    exit 1
fi
grep -q '^VERCEL_DEPLOY_HOOK=.\+' "$ENVF" || echo "note: no VERCEL_DEPLOY_HOOK in $ENVF: a live run publishes to Neon but never starts a build"
MODE=$(sed -n 's/^FACEOFF_REFRESH_MODE=//p' "$ENVF" | tail -1)
echo "mode: ${MODE:-shadow (unset)}"

# 3. the data working copy, once (later runs pull only what changed)
if [ ! -s "$RAPP/data/.datasync.json" ]; then
    echo "first pull of the data from Neon (a few minutes)..."
    systemd-run --quiet --wait --pipe --collect --uid=faceoff --gid=faceoff \
        -p EnvironmentFile="$ENVF" -p WorkingDirectory="$RAPP" -p MemoryMax=40% \
        "$VENV/bin/python" -I -B "$RAPP/db/datasync.py" pull --reset
fi

# 4. the unit and the timer
install -m 644 "$RAPP/engine/deploy/faceoff-liverefresh.service" /etc/systemd/system/faceoff-liverefresh.service
install -m 644 "$RAPP/engine/deploy/faceoff-liverefresh.timer" /etc/systemd/system/faceoff-liverefresh.timer
systemctl daemon-reload
systemctl enable --now faceoff-liverefresh.timer
systemctl list-timers faceoff-liverefresh.timer --no-pager
echo "installed. One run now:  sudo systemctl start faceoff-liverefresh && journalctl -u faceoff-liverefresh -n 20 --no-pager"
echo "the last run in full:    sudo cat $BASE/state/last.json"
