#!/usr/bin/env bash
set -euo pipefail

# Executed by the official PostgreSQL Docker entrypoint as the bootstrap admin ($POSTGRES_USER),
# or directly during cluster bootstrap (e.g. CI/RDS) with PGHOST/PGPORT/PGPASSWORD set.
# Assigns role passwords securely from environment variables without hardcoding secrets.

: "${POSTGRES_USER:=postgres}"
: "${POSTGRES_DB:=business_suite}"
: "${MIGRATION_DB_PASSWORD:?MIGRATION_DB_PASSWORD must be set for db_migrator initialization}"
: "${APP_DB_PASSWORD:?APP_DB_PASSWORD must be set for app_runtime initialization}"
: "${TENANT_DISCOVERY_DB_PASSWORD:?TENANT_DISCOVERY_DB_PASSWORD must be set for tenant_discovery initialization}"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SQL_FILE="${DB_INIT_SQL_PATH:-/opt/db-init/001_extensions_and_roles.sql}"
if [[ ! -f "$SQL_FILE" ]]; then
  SQL_FILE="$SCRIPT_DIR/001_extensions_and_roles.sql"
fi

psql -v ON_ERROR_STOP=1 \
  --username "$POSTGRES_USER" \
  --dbname "$POSTGRES_DB" \
  -f "$SQL_FILE"

psql -v ON_ERROR_STOP=1 \
  --username "$POSTGRES_USER" \
  --dbname "$POSTGRES_DB" \
  -v migrator_pw="$MIGRATION_DB_PASSWORD" \
  -v runtime_pw="$APP_DB_PASSWORD" \
  -v discovery_pw="$TENANT_DISCOVERY_DB_PASSWORD" <<'EOSQL'
ALTER ROLE db_migrator WITH PASSWORD :'migrator_pw';
ALTER ROLE app_runtime WITH PASSWORD :'runtime_pw';
ALTER ROLE tenant_discovery WITH PASSWORD :'discovery_pw';
EOSQL
