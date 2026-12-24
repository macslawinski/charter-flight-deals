#!/bin/sh
# Anex blocks GitHub's runners (403), so its crawl runs here, from the home connection.
ENV_FILE=/homeassistant/charter-flight-deals/.env
if [ ! -f "$ENV_FILE" ]; then
    echo "Missing $ENV_FILE with DATABASE_URL=... (Samba: config/charter-flight-deals/.env)"
    exit 1
fi
ln -sf "$ENV_FILE" /app/.env
cd /app || exit 1
python -u -m ingest.run --source anex || exit $?
# Last-minute packages of the same site: only after a clean flights crawl (a 403 must stop everything).
# Off = enabled = false in [sources.anex_lm], config/sources.toml, then deploy.ps1 + Rebuild.
exec python -u -m ingest.last_minute --source anex_lm
