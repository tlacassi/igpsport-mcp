#!/bin/sh
# Creates the encryption key (outside the data volume), prepares .env and starts the server.
# With --auto-update, also installs a systemd timer that deploys new commits (see update.sh).
set -eu
cd "$(dirname "$0")"
KEY="${IGP_KEY_HOST:-/etc/igpsport-mcp/key}"

if [ ! -s "$KEY" ]; then
    mkdir -p "$(dirname "$KEY")"
    (umask 077; head -c 32 /dev/urandom | base64 | tr '+/' '-_' > "$KEY")
    chown 10001:10001 "$KEY"
    chmod 400 "$KEY"
    echo "Key created in $KEY (store it apart from backups of the volume)."
fi
[ -f .env ] || cp .env.example .env
chmod 600 .env

docker compose up -d --build
echo "Started. Next: see docs/installation.md (Cloudflare Access, then iGPSPORT sign-in)."

if [ "${1:-}" = "--auto-update" ]; then
    cat > /etc/systemd/system/igpsport-mcp-update.service <<UNIT
[Unit]
Description=Update igpsport-mcp from its Git repository
After=docker.service network-online.target
Wants=network-online.target

[Service]
Type=oneshot
ExecStart=/bin/sh "$(pwd)/update.sh"
UNIT
    cat > /etc/systemd/system/igpsport-mcp-update.timer <<UNIT
[Unit]
Description=Check for igpsport-mcp updates

[Timer]
OnBootSec=5min
OnUnitActiveSec=15min
RandomizedDelaySec=2min

[Install]
WantedBy=timers.target
UNIT
    systemctl daemon-reload
    systemctl enable --now igpsport-mcp-update.timer
    echo "Automatic updates enabled (every 15 minutes)."
fi
