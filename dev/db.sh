#!/usr/bin/env bash
# Recreate a local database from scratch: dev/db.sh [database-name]
set -euo pipefail
cd "$(dirname "$0")/.."
DB="${1:-punct}"
ADMIN="${PG_ADMIN_URL:-postgresql://punct:punct@localhost:5432/postgres}"
case "$ADMIN" in *@localhost*|*@127.0.0.1*) ;; *) echo "Refusing: PG_ADMIN_URL is not local." >&2; exit 1;; esac
TARGET="${ADMIN%/*}/$DB"
psql "$ADMIN" -qv ON_ERROR_STOP=1 -c "drop database if exists \"$DB\" with (force)" -c "create database \"$DB\""
export PGOPTIONS='-c client_min_messages=warning'
psql "$TARGET" -qv ON_ERROR_STOP=1 -f dev/bootstrap.sql
for f in supabase/migrations/*.sql; do psql "$TARGET" -qv ON_ERROR_STOP=1 --single-transaction -f "$f"; done
echo "Database '$DB' is ready."
