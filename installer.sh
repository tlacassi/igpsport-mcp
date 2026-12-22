#!/bin/sh
# Creates the encryption key (outside the data volume), prepares .env and starts the server.
set -eu
cd "$(dirname "$0")"
CLE="${IGP_CLE_HOTE:-/etc/igpsport-mcp/cle}"

if [ ! -s "$CLE" ]; then
    mkdir -p "$(dirname "$CLE")"
    (umask 077; head -c 32 /dev/urandom | base64 | tr '+/' '-_' > "$CLE")
    chown 10001:10001 "$CLE"
    chmod 400 "$CLE"
    echo "Key created in $CLE (store it apart from backups of the volume)."
fi
[ -f .env ] || cp .env.example .env
chmod 600 .env

docker compose up -d --build
echo "Started. Next: see docs/installation.md (Cloudflare Access, then iGPSPORT sign-in)."
