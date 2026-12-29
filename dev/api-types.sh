#!/usr/bin/env bash
# Regenerate the web app's API types from the FastAPI schema.
set -euo pipefail
cd "$(dirname "$0")/../apps/api"
uv run --quiet python -c "import json; from app.main import app; print(json.dumps(app.openapi()))" > /tmp/punct-openapi.json
cd ../web && npx openapi-typescript /tmp/punct-openapi.json -o lib/api-schema.d.ts
