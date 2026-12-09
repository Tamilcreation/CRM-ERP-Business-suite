"""Tests for SQLAlchemy 2.x async connectivity, security settings, and Redis key helpers."""

import os
import uuid

import pytest
from app.core.config import Settings
from app.core.database import check_database_connectivity
from app.core.redis import tenant_cache_key
from pydantic import SecretStr, ValidationError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine


@pytest.mark.asyncio
async def test_sqlalchemy_async_session_connectivity() -> None:
    """Verify SQLAlchemy 2.x async session executes SELECT 1 cleanly."""
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    session_factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)

    async with session_factory() as session:
        ok, detail = await check_database_connectivity(session)
        assert ok is True
        assert detail == "ok"

    await engine.dispose()


@pytest.mark.asyncio
async def test_live_postgresql_connectivity_if_enabled() -> None:
    """Run live PostgreSQL connectivity check when RUN_LIVE_DB_TESTS=1 is set."""
    if os.getenv("RUN_LIVE_DB_TESTS") != "1":
        pytest.skip("RUN_LIVE_DB_TESTS != 1; live PostgreSQL server not required in Phase 0.")

    ok, detail = await check_database_connectivity()
    assert ok is True, f"PostgreSQL connectivity failed: {detail}"


def test_production_settings_reject_insecure_defaults() -> None:
    """Verify production config rejects insecure cookies, debug mode, or weak secrets."""
    with pytest.raises(ValidationError):
        Settings(
            APP_ENV="production",
            DEBUG=False,
            COOKIE_SECURE=False,
            JWT_SECRET_KEY=SecretStr("short"),
        )

    valid_prod = Settings(
        APP_ENV="production",
        DEBUG=False,
        COOKIE_SECURE=True,
        ALLOWED_ORIGINS=["https://app.example.com"],
        JWT_SECRET_KEY=SecretStr("a-strong-unique-secret-key-with-at-least-32-chars"),
    )
    assert valid_prod.COOKIE_SECURE is True


def test_samesite_none_requires_secure_cookie_in_all_environments() -> None:
    """Verify SameSite=None without Secure=True is rejected even in development."""
    with pytest.raises(ValidationError):
        Settings(
            APP_ENV="development",
            COOKIE_SAMESITE="none",
            COOKIE_SECURE=False,
        )

    valid_dev = Settings(
        APP_ENV="development",
        COOKIE_SAMESITE="none",
        COOKIE_SECURE=True,
    )
    assert valid_dev.COOKIE_SAMESITE == "none"
    assert valid_dev.COOKIE_SECURE is True


def test_postgres_url_encodes_passwords_and_separates_roles() -> None:
    """Verify URL-encoding of special chars, empty DSN fallback, and role separation."""
    settings = Settings(
        APP_ENV="development",
        POSTGRES_HOST="postgres",
        POSTGRES_PORT=5432,
        POSTGRES_DB="business_suite",
        APP_DB_USER="app_runtime",
        APP_DB_PASSWORD=SecretStr("p@ss:w/o#rd?%1"),
        MIGRATION_DB_USER="db_migrator",
        MIGRATION_DB_PASSWORD=SecretStr("mig@pass/2"),
        DATABASE_URL="",  # type: ignore[arg-type]
        MIGRATION_DATABASE_URL="",  # type: ignore[arg-type]
    )

    runtime_url = settings.sqlalchemy_database_url
    migration_url = settings.migration_database_url

    assert runtime_url.startswith("postgresql+psycopg://app_runtime:")
    assert "@postgres:5432/business_suite" in runtime_url
    assert "p%40ss%3Aw%2Fo%23rd%3F%251" in runtime_url

    assert migration_url.startswith("postgresql+psycopg://db_migrator:")
    assert "mig%40pass%2F2" in migration_url

    redacted = settings.redacted_database_target()
    assert redacted == "postgresql+psycopg://app_runtime@postgres:5432/business_suite"
    assert "p@ss" not in redacted
    assert "p%40ss" not in redacted


def test_tenant_cache_key_prefixes_tenant_id() -> None:
    """Verify Redis cache keys always include the tenant namespace prefix."""
    tenant_id = uuid.uuid4()
    key = tenant_cache_key(tenant_id, "rbac", "permissions")
    assert key == f"tenant:{tenant_id}:rbac:permissions"
