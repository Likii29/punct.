#!/usr/bin/env bash
# Runs the auth service (9999), API (8000), background worker, web app (3000) and, if it's
# installed, a local video server (7880). Ctrl+C stops them all.
set -euo pipefail
cd "$(dirname "$0")/.."
trap 'trap - INT TERM EXIT; kill 0' INT TERM EXIT
if grep -q '^SUPABASE_URL=http://localhost:9999' apps/api/.env; then
  (cd apps/api && exec uv run python ../../dev/auth_server.py) &
fi
(cd apps/api && exec uv run uvicorn app.main:app --port 8000 --reload) &
(cd apps/api && exec uv run python -m app.worker) &
if grep -q '^LIVEKIT_URL=ws://localhost:7880' apps/api/.env; then
  if command -v livekit-server >/dev/null; then livekit-server --dev --bind 127.0.0.1 >/dev/null 2>&1 &
  else echo "Video is off: livekit-server isn't installed. On a Mac: brew install livekit"; fi
fi
(cd apps/web && exec npm run dev) &
echo "Punct. is starting at http://localhost:3000"
wait
