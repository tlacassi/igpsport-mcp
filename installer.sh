#!/bin/sh
# Crée la clé de chiffrement (hors du volume de données), prépare .env et démarre le serveur.
set -eu
cd "$(dirname "$0")"
CLE="${IGP_CLE_HOTE:-/etc/igpsport-mcp/cle}"

if [ ! -s "$CLE" ]; then
    mkdir -p "$(dirname "$CLE")"
    (umask 077; head -c 32 /dev/urandom | base64 | tr '+/' '-_' > "$CLE")
    chown 10001:10001 "$CLE"
    chmod 400 "$CLE"
    echo "Clé créée dans $CLE (à conserver à part des sauvegardes du volume)."
fi
[ -f .env ] || cp .env.example .env
chmod 600 .env

docker compose up -d --build
echo "Démarré. Identifiants : docker exec -it igpsport-mcp python -m igpsport_mcp connexion"
