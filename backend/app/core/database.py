"""SQLAlchemy 2.x async engine, session management, and PostgreSQL RLS tenant context."""

from collections.abc import AsyncGenerator
from functools import lru_cache
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.engine import URL
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import NullPool

from app.core.config import get_settings


@lru_cache
def get_async_engine() -> AsyncEngine:
    """Create and cache the primary SQLAlchemy async engine."""
    settings = get_settings()
    engine_kwargs: dict[str, object] = {
        "echo": settings.DB_ECHO_SQL,
        "pool_pre_ping": True,
    }
    if not settings.sqlalchemy_database_url.startswith("sqlite"):
        engine_kwargs.update(
            {
                "pool_size": settings.DB_POOL_SIZE,
                "max_overflow": settings.DB_MAX_OVERFLOW,
                "pool_timeout": settings.DB_POOL_TIMEOUT_SECONDS,
            }
        )
    return create_async_engine(settings.sqlalchemy_database_url, **engine_kwargs)


@lru_cache
def get_session_factory() -> async_sessionmaker[AsyncSession]:
    """Create and cache the async SQLAlchemy session factory."""
    return async_sessionmaker(
        bind=get_async_engine(),
        class_=AsyncSession,
        expire_on_commit=False,
        autoflush=False,
    )


async def get_db_session() -> AsyncGenerator[AsyncSession, None]:
    """Yield an async database session scoped to a single request."""
    session_factory = get_session_factory()
    async with session_factory() as session:
        try:
            yield session
        except Exception:
            await session.rollback()
            raise


async def set_tenant_context(session: AsyncSession, tenant_id: UUID) -> None:
    """Bind PostgreSQL transaction-local tenant_id for Row-Level Security policies.

    SECURITY REQUIREMENTS:
    1. Only call this with a tenant_id derived from the authenticated session and
       verified against organization membership—never from an unverified request header.
    2. Uses `set_config(..., is_local=true)` so the binding is strictly transaction-scoped
       (safe under PgBouncer transaction pooling).
    3. Combined with `app_runtime` (`NOBYPASSRLS`) and `FORCE ROW LEVEL SECURITY`,
       an absent or empty `app.current_tenant_id` fails closed (returns 0 rows).
    """
    if session.get_bind().dialect.name != "postgresql":
        return
    await session.execute(
        text("SELECT set_config('app.current_tenant_id', :tenant_id, true)"),
        {"tenant_id": str(tenant_id)},
    )


async def clear_tenant_context(session: AsyncSession) -> None:
    """Clear PostgreSQL transaction-local tenant_id."""
    if session.get_bind().dialect.name != "postgresql":
        return
    await session.execute(text("SELECT set_config('app.current_tenant_id', '', true)"))


async def set_user_context(session: AsyncSession, user_id: UUID) -> None:
    """Bind PostgreSQL transaction-local authenticated user_id for membership lookup."""
    if session.get_bind().dialect.name != "postgresql":
        return
    await session.execute(
        text("SELECT set_config('app.current_user_id', :user_id, true)"),
        {"user_id": str(user_id)},
    )


async def set_invitation_token_context(session: AsyncSession, token_hash: str) -> None:
    """Bind PostgreSQL transaction-local invitation token hash for secure RLS lookup."""
    if session.get_bind().dialect.name != "postgresql":
        return
    await session.execute(
        text("SELECT set_config('app.invitation_token_hash', :token_hash, true)"),
        {"token_hash": token_hash},
    )


def _sanitize_db_error_detail(exc: Exception) -> str:
    """Return a clear database error summary without exposing DSNs or credentials."""
    import re

    exc_name = exc.__class__.__name__
    raw = " ".join(str(exc).split())
    if "ProactorEventLoop" in raw:
        return (
            f"unavailable: {exc_name} (Windows ProactorEventLoop is incompatible with "
            "psycopg async; start with python run_server.py)"
        )

    sanitized = re.sub(r"[a-zA-Z0-9+._-]+://[^\s'\"]+", "<redacted-dsn>", raw)
    sanitized = re.sub(
        r"(?i)(password|passwd|pwd|secret|token)\s*=\s*[^\s,;'\"]+",
        r"\1=<redacted>",
        sanitized,
    )
    if len(sanitized) > 160:
        sanitized = f"{sanitized[:157]}..."
    if sanitized:
        return f"unavailable: {exc_name}: {sanitized}"
    return f"unavailable: {exc_name}"


async def check_database_connectivity(session: AsyncSession | None = None) -> tuple[bool, str]:
    """Verify relational database connectivity with a lightweight SELECT 1 probe."""
    try:
        if session is not None:
            await session.execute(text("SELECT 1"))
            return True, "ok"

        engine = get_async_engine()
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
        return True, "ok"
    except Exception as exc:
        return False, _sanitize_db_error_detail(exc)


async def check_tenant_discovery_connectivity() -> tuple[bool, bool, bool, str]:
    """Check non-secret configuration and connectivity of the `tenant_discovery` role."""
    settings = get_settings()
    username = settings.TENANT_DISCOVERY_DB_USER.strip()
    password = settings.TENANT_DISCOVERY_DB_PASSWORD.get_secret_value()
    configured = bool(username and password and "replace-with" not in password)
    if not configured:
        return False, False, False, "configured=false, reachable=false"

    url = URL.create(
        drivername="postgresql+psycopg",
        username=username,
        password=password,
        host=settings.POSTGRES_HOST,
        port=settings.POSTGRES_PORT,
        database=settings.POSTGRES_DB,
    )
    engine = create_async_engine(url, poolclass=NullPool)
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
            has_priv = bool(
                await conn.scalar(
                    text(
                        "SELECT to_regclass('public.organizations') IS NOT NULL "
                        "AND has_column_privilege('tenant_discovery', "
                        "'public.organizations', 'id', 'SELECT')"
                    )
                )
            )
            if not has_priv:
                return (
                    False,
                    True,
                    False,
                    "configured=true, reachable=false (missing organizations column grant)",
                )
        return True, True, True, "configured=true, reachable=true"
    except Exception as exc:
        detail = _sanitize_db_error_detail(exc)
        return False, True, False, f"configured=true, reachable=false ({detail})"
    finally:
        await engine.dispose()


async def dispose_database_engine() -> None:
    """Cleanly close database connection pools during application shutdown."""
    if get_async_engine.cache_info().currsize > 0:
        await get_async_engine().dispose()
        get_session_factory.cache_clear()
        get_async_engine.cache_clear()
