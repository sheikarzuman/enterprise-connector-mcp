#!/bin/sh
set -e
# Seed demo data on first start only; real deployments mount an existing DB.
if [ ! -f "$ENTERPRISE_DB" ]; then
  python src/seed.py >&2
fi
exec python src/server.py
