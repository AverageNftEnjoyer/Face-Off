#!/usr/bin/env bash
# Deploy one pinned commit of the live engine on the Lightsail instance (docs/live-edge/d-engine.md).
#   sudo bash /opt/faceoff/app/engine/deploy/deploy.sh <full 40-character commit sha>
# 1. fetch and check out exactly that commit (detached; no branch is trusted to stay put);
# 2. install requirements.txt into /opt/faceoff/venv with --require-hashes --only-binary=:all:
#    (only the pinned psycopg wheels; docs/security/07);
# 3. compile-check the engine, install the systemd unit and the Caddyfile from that commit;
# 4. restart the engine, reload Caddy, and wait for /health to answer 200;
# 5. install and start the live tournament refresh timer (faceoff-refresh.timer, every 5 minutes).
# A failure at any step stops the script; the running engine keeps going until step 4.
set -euo pipefail
[ "$(id -u)" = 0 ] || { echo "run with sudo"; exit 1; }
SHA="${1:-}"
[[ "$SHA" =~ ^[0-9a-f]{40}$ ]] || { echo "usage: deploy.sh <full 40-character commit sha>"; exit 2; }
APP=/opt/faceoff/app
VENV=/opt/faceoff/venv
as_faceoff() { sudo -u faceoff -H "$@"; }

as_faceoff git -C "$APP" fetch --quiet origin
as_faceoff git -C "$APP" -c advice.detachedHead=false checkout --quiet --detach "$SHA"
[ "$(as_faceoff git -C "$APP" rev-parse HEAD)" = "$SHA" ] || { echo "checkout did not land on $SHA"; exit 1; }

[ -x "$VENV/bin/python" ] || as_faceoff python3 -m venv "$VENV"
as_faceoff "$VENV/bin/pip" install --quiet --disable-pip-version-check --require-hashes --only-binary=:all: \
    -r "$APP/requirements.txt"
as_faceoff "$VENV/bin/python" -I -B -c "import ast, sys; [ast.parse(open(f).read(), f) for f in sys.argv[1:]]" \
    "$APP"/engine/*.py "$APP"/edge/polymarket.py "$APP"/collectors/netsafe.py "$APP"/db/pgconn.py "$APP"/db/queries.py
bash -n "$APP/engine/deploy/live-refresh.sh"

[ -s /etc/faceoff/engine.env ] || { echo "/etc/faceoff/engine.env is empty: fill it in first"; exit 1; }
install -m 644 "$APP/engine/deploy/faceoff-live.service" /etc/systemd/system/faceoff-live.service
install -m 644 "$APP/engine/deploy/Caddyfile" /etc/caddy/Caddyfile
install -m 644 "$APP/engine/deploy/faceoff-refresh.service" /etc/systemd/system/faceoff-refresh.service
install -m 644 "$APP/engine/deploy/faceoff-refresh.timer" /etc/systemd/system/faceoff-refresh.timer
# the live refresh writes only the data working copy (faceoff-refresh.service ReadWritePaths)
install -d -o faceoff -g faceoff -m 700 "$APP/data"
caddy validate --config /etc/caddy/Caddyfile --adapter caddyfile >/dev/null
systemctl daemon-reload
systemctl enable --quiet faceoff-live
systemctl restart faceoff-live
systemctl restart caddy        # admin is off in the Caddyfile, so a restart (not a reload) applies it

for _ in $(seq 1 30); do
    if curl -fsS -o /dev/null http://127.0.0.1:8080/health; then
        echo "deployed $SHA: engine healthy"
        curl -fsS http://127.0.0.1:8080/health; echo
        systemctl enable --quiet --now faceoff-refresh.timer
        grep -q '^VERCEL_DEPLOY_HOOK=.' /etc/faceoff/engine.env \
            || echo "WARNING VERCEL_DEPLOY_HOOK is empty in /etc/faceoff/engine.env: live results will reach Neon but not rebuild the site"
        echo "live refresh timer: $(systemctl is-active faceoff-refresh.timer) (logs: journalctl -u faceoff-refresh)"
        exit 0
    fi
    sleep 2
done
echo "the engine did not answer /health within 60 s: journalctl -u faceoff-live -n 50"
exit 1
