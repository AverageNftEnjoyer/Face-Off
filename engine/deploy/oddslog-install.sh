#!/usr/bin/env bash
# Install (or update) the props odds forward log's timer on the Lightsail instance (props/props_oddslog.py).
#   sudo bash /opt/faceoff/app/engine/deploy/oddslog-install.sh [path to markets17.json]
# Uses the commit already checked out in /opt/faceoff/app (engine/deploy/deploy.sh puts it there). It never
# touches faceoff-live (the engine) or Caddy: it installs faceoff-oddslog.service + .timer, the market catalogue
# when given, and enables the timer. The first run waits for the timer (or: sudo systemctl start faceoff-oddslog).
set -euo pipefail
[ "$(id -u)" = 0 ] || { echo "run with sudo"; exit 1; }
APP=/opt/faceoff/app
VENV=/opt/faceoff/venv
STATE=/var/lib/faceoff-oddslog
ENVF=/etc/faceoff/engine.env

[ -f "$APP/props/props_oddslog.py" ] || { echo "$APP has no props/props_oddslog.py: deploy a commit that has it first"; exit 1; }
grep -q '^ODDSPAPI_KEY=.\+' "$ENVF" || { echo "add ODDSPAPI_KEY=... to $ENVF first (sudo nano $ENVF)"; exit 1; }
grep -q '^DATABASE_URL=.\+' "$ENVF" || { echo "$ENVF has no DATABASE_URL"; exit 1; }

sudo -u faceoff -H "$VENV/bin/python" -I -B -c "import ast, sys; [ast.parse(open(f).read(), f) for f in sys.argv[1:]]" \
    "$APP"/props/props_oddslog.py "$APP"/props/props_series.py "$APP"/props/props_sheet.py "$APP"/props/odds_math.py "$APP"/model/predictor.py "$APP"/model/veto.py "$APP"/model/price_rules.py \
    "$APP"/collectors/netsafe.py "$APP"/db/pgconn.py "$APP"/db/queries.py "$APP"/db/market_queries.py "$APP"/db/ledger_queries.py "$APP"/db/datastore.py

install -d -m 700 -o faceoff -g faceoff "$STATE"
if [ -n "${1:-}" ]; then
    install -m 600 -o faceoff -g faceoff "$1" "$STATE/markets17.json"
    echo "market catalogue installed"
fi
[ -s "$STATE/markets17.json" ] || echo "note: no $STATE/markets17.json yet: copy it in (see the steps) before the first run"

install -m 644 "$APP/engine/deploy/faceoff-oddslog.service" /etc/systemd/system/faceoff-oddslog.service
install -m 644 "$APP/engine/deploy/faceoff-oddslog.timer" /etc/systemd/system/faceoff-oddslog.timer
systemctl daemon-reload
systemctl enable --now faceoff-oddslog.timer
systemctl list-timers faceoff-oddslog.timer --no-pager
echo "installed. Run once now:  sudo systemctl start faceoff-oddslog && journalctl -u faceoff-oddslog -n 30 --no-pager"
