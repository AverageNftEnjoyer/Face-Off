#!/usr/bin/env bash
# One-time set-up of a fresh Lightsail Ubuntu 24.04 LTS instance for the live engine
# (docs/live-edge/d-engine.md, "Owner steps"). Run once, as the default `ubuntu` user:
#   curl is NOT used to fetch this file: copy it over with scp, read it, then
#   sudo bash setup.sh
# It adds a 1 GB swap file (the 512 MB plan has 412 MB usable; a full git clone ran out of memory),
# installs updates, unattended-upgrades, git, python3-venv and Caddy (from Caddy's own apt
# repository), turns off SSH passwords and root login, limits the system journal to 14 days,
# turns on a host firewall (22, 80, 443) under the Lightsail one, creates the `faceoff` system user
# with a read-only GitHub deploy key, and the root-only secrets file /etc/faceoff/engine.env.
# It never writes a secret: the owner fills in engine.env by hand afterwards.
set -euo pipefail
[ "$(id -u)" = 0 ] || { echo "run with sudo"; exit 1; }
export DEBIAN_FRONTEND=noninteractive

if [ ! -f /swapfile ]; then
    fallocate -l 1G /swapfile
    chmod 600 /swapfile
    mkswap -q /swapfile
    swapon /swapfile
    echo "/swapfile none swap sw 0 0" >> /etc/fstab
fi

apt-get update -q
apt-get -y -q upgrade
apt-get -y -q install git python3-venv unattended-upgrades ufw debian-keyring debian-archive-keyring \
    apt-transport-https curl gnupg

# security updates every day, unattended; Caddy's repository included
dpkg-reconfigure -f noninteractive unattended-upgrades
cat > /etc/apt/apt.conf.d/20auto-upgrades <<'EOF'
APT::Periodic::Update-Package-Lists "1";
APT::Periodic::Unattended-Upgrade "1";
EOF
cat > /etc/apt/apt.conf.d/52faceoff-unattended <<'EOF'
Unattended-Upgrade::Origins-Pattern:: "site=dl.cloudsmith.io";
EOF

# Caddy (automatic HTTPS) from its official repository (caddyserver.com/docs/install)
curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/gpg.key' \
    | gpg --dearmor --yes -o /usr/share/keyrings/caddy-stable-archive-keyring.gpg
curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/debian.deb.txt' > /etc/apt/sources.list.d/caddy-stable.list
chmod o+r /usr/share/keyrings/caddy-stable-archive-keyring.gpg /etc/apt/sources.list.d/caddy-stable.list
apt-get update -q
apt-get -y -q install caddy

# SSH: keys only, no root login (Lightsail's default image is key-only already; this makes it explicit)
cat > /etc/ssh/sshd_config.d/99-faceoff.conf <<'EOF'
PasswordAuthentication no
KbdInteractiveAuthentication no
PermitRootLogin no
EOF
# Ubuntu 24.04 starts ssh from ssh.socket: when ssh.service is idle, the next connection reads the new config
systemctl is-active --quiet ssh && systemctl reload ssh || true

# the system journal: at most 200 MB, 14 days (the Privacy Policy states 14 days)
mkdir -p /etc/systemd/journald.conf.d
cat > /etc/systemd/journald.conf.d/99-faceoff.conf <<'EOF'
[Journal]
SystemMaxUse=200M
MaxRetentionSec=14day
EOF
systemctl restart systemd-journald

# a host firewall under Lightsail's: the same three ports
ufw default deny incoming
ufw default allow outgoing
ufw allow 22/tcp
ufw allow 80/tcp
ufw allow 443/tcp
ufw --force enable

# the engine's user, its home (/opt/faceoff), a read-only deploy key for the private repository
id faceoff >/dev/null 2>&1 || useradd --system --create-home --home-dir /opt/faceoff --shell /usr/sbin/nologin faceoff
chmod 750 /opt/faceoff
if [ ! -f /opt/faceoff/.ssh/id_ed25519 ]; then
    install -d -m 700 -o faceoff -g faceoff /opt/faceoff/.ssh
    sudo -u faceoff ssh-keygen -q -t ed25519 -N "" -C "faceoff-live deploy key" -f /opt/faceoff/.ssh/id_ed25519
fi
# GitHub's host key, pinned: compare the fingerprint printed here with
# https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/githubs-ssh-key-fingerprints
ssh-keyscan -t ed25519 github.com 2>/dev/null > /opt/faceoff/.ssh/known_hosts
chown faceoff:faceoff /opt/faceoff/.ssh/known_hosts
ssh-keygen -lf /opt/faceoff/.ssh/known_hosts

# the secrets file: root only; the owner fills it in (engine.env.example lists the keys)
install -d -m 700 /etc/faceoff
[ -f /etc/faceoff/engine.env ] || install -m 600 /dev/null /etc/faceoff/engine.env

echo
echo "Set-up done. Next (docs/live-edge/d-engine.md):"
echo " 1. Check the GitHub fingerprint above (SHA256:+DiY3wvvV6TuJJhbpZisF/zLDA0zPMSvHdkr4UvCOqU)."
echo " 2. Add this public key as a READ-ONLY deploy key on GitHub (repo Settings > Deploy keys):"
cat /opt/faceoff/.ssh/id_ed25519.pub
echo " 3. sudo -u faceoff -H git clone --depth 1 --single-branch --branch main git@github.com:AverageNftEnjoyer/Face-Off.git /opt/faceoff/app"
echo " 4. sudo nano /etc/faceoff/engine.env   (keys: /opt/faceoff/app/engine/deploy/engine.env.example)"
echo " 5. sudo bash /opt/faceoff/app/engine/deploy/deploy.sh <commit sha>"
