-- =============================================================================
-- Business Suite - PostgreSQL Bootstrap: Extensions, Roles & RLS Helper
-- =============================================================================
-- Executed by the PostgreSQL bootstrap administrator (via 001_init_roles.sh or
-- RDS admin bootstrap). Never use the bootstrap admin or db_migrator for runtime
-- FastAPI/Celery connections. Role passwords are supplied separately via psql
-- variables or your secret manager — never hardcode passwords here.

-- 1. Required extensions (UUID/crypto + pgvector for tenant-isolated AI RAG)
CREATE EXTENSION IF NOT EXISTS pgcrypto;
CREATE EXTENSION IF NOT EXISTS vector;

-- 2. Dedicated Alembic migration role (owns schema migrations; no SUPERUSER/BYPASSRLS)
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'db_migrator') THEN
        CREATE ROLE db_migrator
            LOGIN
            NOSUPERUSER
            NOCREATEDB
            NOCREATEROLE
            NOINHERIT
            NOBYPASSRLS;
    END IF;
END
$$;

-- 3. Dedicated runtime role for FastAPI and Celery (strictly non-owner, NOBYPASSRLS)
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_runtime') THEN
        CREATE ROLE app_runtime
            LOGIN
            NOSUPERUSER
            NOCREATEDB
            NOCREATEROLE
            NOINHERIT
            NOBYPASSRLS;
    END IF;
END
$$;

-- 4. Database and schema privilege separation
DO $$
DECLARE
    current_db text := current_database();
BEGIN
    EXECUTE format('GRANT CONNECT ON DATABASE %I TO db_migrator', current_db);
    EXECUTE format('GRANT CONNECT ON DATABASE %I TO app_runtime', current_db);
END
$$;

GRANT USAGE, CREATE ON SCHEMA public TO db_migrator;
GRANT USAGE ON SCHEMA public TO app_runtime;

-- Allow app_runtime DML on tables/sequences created by db_migrator, without ownership or DDL
ALTER DEFAULT PRIVILEGES FOR ROLE db_migrator IN SCHEMA public
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO app_runtime;

ALTER DEFAULT PRIVILEGES FOR ROLE db_migrator IN SCHEMA public
    GRANT USAGE, SELECT ON SEQUENCES TO app_runtime;

-- Repeatability: ensure grants apply if tables/sequences already exist
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO app_runtime;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO app_runtime;

-- 5. Fail-closed tenant context helper (NULL when unset/blank -> 0 rows under RLS)
CREATE OR REPLACE FUNCTION current_app_tenant_id()
RETURNS uuid
LANGUAGE sql
STABLE
AS $$
    SELECT NULLIF(current_setting('app.current_tenant_id', true), '')::uuid;
$$;

GRANT EXECUTE ON FUNCTION current_app_tenant_id() TO db_migrator;
GRANT EXECUTE ON FUNCTION current_app_tenant_id() TO app_runtime;

-- 6. Mandatory RLS pattern for every tenant-owned table created by db_migrator in Phase 1+:
--   ALTER TABLE <table_name> ENABLE ROW LEVEL SECURITY;
--   ALTER TABLE <table_name> FORCE ROW LEVEL SECURITY;
--   CREATE POLICY tenant_isolation_policy ON <table_name>
--       USING (tenant_id = current_app_tenant_id())
--       WITH CHECK (tenant_id = current_app_tenant_id());
