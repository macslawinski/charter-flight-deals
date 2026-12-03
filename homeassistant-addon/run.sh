#!/bin/sh
# Anex blocks GitHub's runners (403), so its crawl runs here, from the home connection.
ENV_FILE=/homeassistant/charter-flight-deals/.env
if [ ! -f "$ENV_FILE" ]; then
    echo "Missing $ENV_FILE with DATABASE_URL=... (Samba: config/charter-flight-deals/.env)"
    exit 1
fi
ln -sf "$ENV_FILE" /app/.env
cd /app || exit 1
exec python -u -m ingest.run --source anex
