-- =============================================================================
-- Business Suite - Provision Dedicated Read-Only Tenant Discovery Role
-- =============================================================================
-- Idempotently creates or updates role `tenant_discovery` with ONLY:
--   - CONNECT on the current database
--   - USAGE on schema public
--   - SELECT (id, status, deleted_at) on public.organizations (when present)
-- Run with the PostgreSQL bootstrap admin (never db_migrator / Alembic).
-- Intentionally creates NO pg_default_acl entries so future tables remain hidden.

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'tenant_discovery') THEN
        CREATE ROLE tenant_discovery
            LOGIN
            NOSUPERUSER
            NOCREATEDB
            NOCREATEROLE
            NOINHERIT
            BYPASSRLS;
    ELSE
        ALTER ROLE tenant_discovery
            WITH LOGIN
            NOSUPERUSER
            NOCREATEDB
            NOCREATEROLE
            NOINHERIT
            BYPASSRLS;
    END IF;
END
$$;

ALTER ROLE tenant_discovery SET default_transaction_read_only = on;

DO $$
DECLARE
    current_db text := current_database();
BEGIN
    EXECUTE format('REVOKE ALL ON DATABASE %I FROM tenant_discovery', current_db);
    EXECUTE format('GRANT CONNECT ON DATABASE %I TO tenant_discovery', current_db);
END
$$;

REVOKE ALL ON SCHEMA public FROM tenant_discovery;
REVOKE ALL ON ALL TABLES IN SCHEMA public FROM tenant_discovery;
REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM tenant_discovery;
REVOKE ALL ON ALL FUNCTIONS IN SCHEMA public FROM tenant_discovery;
GRANT USAGE ON SCHEMA public TO tenant_discovery;

DO $$
BEGIN
    IF to_regclass('public.organizations') IS NOT NULL THEN
        GRANT SELECT (id, status, deleted_at) ON TABLE public.organizations TO tenant_discovery;
    END IF;
END
$$;
