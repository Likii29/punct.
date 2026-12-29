#!/usr/bin/env bash
# One-time setup: dependencies, environment files, database, demo data.
set -euo pipefail
cd "$(dirname "$0")/.."
for tool in uv node npm psql; do
  command -v "$tool" >/dev/null || { echo "Missing: $tool. See README.md, Requirements." >&2; exit 1; }
done
if ! psql "${PG_ADMIN_URL:-postgresql://punct:punct@localhost:5432/postgres}" -qc 'select 1' >/dev/null 2>&1; then
  docker compose up -d --wait db
fi
[ -f apps/api/.env ] || cp apps/api/.env.example apps/api/.env
[ -f apps/web/.env.local ] || cp apps/web/.env.example apps/web/.env.local
(cd apps/api && uv sync)
(cd apps/web && npm ci)
(cd apps/extension && npm ci && npm run build)
dev/db.sh punct
(cd apps/api && uv run python ../../dev/seed.py)
echo "Done. Start everything with: dev/start.sh"
