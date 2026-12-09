#!/usr/bin/env bash
set -euo pipefail

# Executed by the official PostgreSQL Docker entrypoint as the bootstrap admin ($POSTGRES_USER).
# Assigns role passwords securely from environment variables without hardcoding secrets.

: "${MIGRATION_DB_PASSWORD:?MIGRATION_DB_PASSWORD must be set for db_migrator initialization}"
: "${APP_DB_PASSWORD:?APP_DB_PASSWORD must be set for app_runtime initialization}"

psql -v ON_ERROR_STOP=1 \
  --username "$POSTGRES_USER" \
  --dbname "$POSTGRES_DB" \
  -f /opt/db-init/001_extensions_and_roles.sql

psql -v ON_ERROR_STOP=1 \
  --username "$POSTGRES_USER" \
  --dbname "$POSTGRES_DB" \
  -v migrator_pw="$MIGRATION_DB_PASSWORD" \
  -v runtime_pw="$APP_DB_PASSWORD" <<'EOSQL'
ALTER ROLE db_migrator WITH PASSWORD :'migrator_pw';
ALTER ROLE app_runtime WITH PASSWORD :'runtime_pw';
EOSQL
