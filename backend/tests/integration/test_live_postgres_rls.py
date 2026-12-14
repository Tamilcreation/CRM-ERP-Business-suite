"""Live PostgreSQL 16, pgvector, role separation, and RLS tenant-isolation tests.

Executed only when RUN_LIVE_INFRA_TESTS=1 against a live PostgreSQL instance
initialized with database/schemas/001_extensions_and_roles.sql and Alembic.
All runtime tenant-isolation assertions connect strictly as `app_runtime`.
"""

import os
import uuid
from collections.abc import AsyncIterator

import pytest
import pytest_asyncio
from app.core.config import get_settings
from app.core.database import (
    check_database_connectivity,
    dispose_database_engine,
    set_tenant_context,
)
from app.core.redis import close_redis_client
from app.main import create_app
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, ProgrammingError
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

pytestmark = [
    pytest.mark.asyncio,
    pytest.mark.skipif(
        os.getenv("RUN_LIVE_INFRA_TESTS") != "1",
        reason="RUN_LIVE_INFRA_TESTS != 1; skipping live PostgreSQL/RLS integration tests.",
    ),
]

TEST_TABLE = "rls_phase0_test_records"


@pytest_asyncio.fixture
async def rls_test_table() -> AsyncIterator[None]:
    """Create a temporary tenant-scoped table as db_migrator and clean it up afterwards."""
    get_settings.cache_clear()
    settings = get_settings()
    migrator_engine = create_async_engine(settings.migration_database_url)
    try:
        async with migrator_engine.begin() as conn:
            await conn.execute(text("DROP TABLE IF EXISTS rls_phase0_test_records;"))
            await conn.execute(
                text(
                    """
                    CREATE TABLE rls_phase0_test_records (
                        id UUID PRIMARY KEY,
                        tenant_id UUID NOT NULL,
                        label TEXT NOT NULL
                    );
                    ALTER TABLE rls_phase0_test_records ENABLE ROW LEVEL SECURITY;
                    ALTER TABLE rls_phase0_test_records FORCE ROW LEVEL SECURITY;
                    CREATE POLICY tenant_isolation_policy ON rls_phase0_test_records
                        USING (tenant_id = current_app_tenant_id())
                        WITH CHECK (tenant_id = current_app_tenant_id());
                    """
                )
            )
        yield
    finally:
        async with migrator_engine.begin() as conn:
            await conn.execute(text("DROP TABLE IF EXISTS rls_phase0_test_records;"))
        await migrator_engine.dispose()


@pytest_asyncio.fixture
async def runtime_engine(rls_test_table: None) -> AsyncIterator[AsyncEngine]:
    """Yield an async engine connected strictly as app_runtime."""
    settings = get_settings()
    engine = create_async_engine(
        settings.sqlalchemy_database_url,
        pool_size=1,
        max_overflow=0,
    )
    try:
        yield engine
    finally:
        await engine.dispose()


async def test_postgresql_roles_extensions_and_alembic_ownership() -> None:
    """Verify extensions, 3-role separation, runtime role identity, and Alembic state."""
    get_settings.cache_clear()
    ok, detail = await check_database_connectivity()
    assert ok is True, f"PostgreSQL connectivity failed: {detail}"

    settings = get_settings()
    engine = create_async_engine(settings.sqlalchemy_database_url)
    try:
        async with engine.connect() as conn:
            current_user = (await conn.execute(text("SELECT current_user"))).scalar_one()
            assert current_user == "app_runtime"

            exts = {
                row[0]
                for row in (
                    await conn.execute(
                        text(
                            "SELECT extname FROM pg_extension "
                            "WHERE extname IN ('pgcrypto', 'vector')"
                        )
                    )
                ).all()
            }
            assert exts == {"pgcrypto", "vector"}

            roles = {
                row[0]: {
                    "canlogin": row[1],
                    "super": row[2],
                    "bypassrls": row[3],
                    "createdb": row[4],
                    "createrole": row[5],
                    "inherit": row[6],
                }
                for row in (
                    await conn.execute(
                        text(
                            "SELECT rolname, rolcanlogin, rolsuper, rolbypassrls, "
                            "rolcreatedb, rolcreaterole, rolinherit "
                            "FROM pg_roles WHERE rolname IN ('db_migrator', 'app_runtime')"
                        )
                    )
                ).all()
            }
            assert set(roles.keys()) == {"db_migrator", "app_runtime"}

            assert roles["db_migrator"] == {
                "canlogin": True,
                "super": False,
                "bypassrls": False,
                "createdb": False,
                "createrole": False,
                "inherit": False,
            }
            assert roles["app_runtime"] == {
                "canlogin": True,
                "super": False,
                "bypassrls": False,
                "createdb": False,
                "createrole": False,
                "inherit": False,
            }

            alembic_owner = (
                await conn.execute(
                    text(
                        "SELECT tableowner FROM pg_tables "
                        "WHERE schemaname = 'public' AND tablename = 'alembic_version'"
                    )
                )
            ).scalar_one()
            assert alembic_owner == "db_migrator"

            alembic_rev = (
                await conn.execute(text("SELECT version_num FROM alembic_version"))
            ).scalar_one()
            assert alembic_rev == "20261214_0015"
    finally:
        await engine.dispose()
        await dispose_database_engine()


async def test_live_readiness_endpoint_against_postgres_and_redis() -> None:
    """Verify GET /api/v1/health/ready returns 200 OK with live Postgres and Redis."""
    get_settings.cache_clear()
    app = create_app()
    try:
        async with AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://testserver",
        ) as client:
            response = await client.get("/api/v1/health/ready")
    finally:
        await close_redis_client()
        await dispose_database_engine()

    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "ok"
    assert payload["checks"]["database"] == {"status": "ok", "detail": "ok"}
    assert payload["checks"]["redis"] == {"status": "ok", "detail": "ok"}
    assert payload["checks"]["tenant_discovery"]["status"] == "ok"
    assert payload["checks"]["tenant_discovery"]["configured"] is True
    assert payload["checks"]["tenant_discovery"]["reachable"] is True


async def test_rls_table_ownership_and_force_rls_enabled(
    runtime_engine: AsyncEngine,
) -> None:
    """Verify test table is owned by db_migrator (not app_runtime) with FORCE RLS."""
    async with runtime_engine.connect() as conn:
        owner = (
            await conn.execute(
                text(
                    "SELECT tableowner FROM pg_tables "
                    "WHERE schemaname = 'public' AND tablename = :tbl"
                ),
                {"tbl": TEST_TABLE},
            )
        ).scalar_one()
        assert owner == "db_migrator"

        flags = (
            await conn.execute(
                text(
                    "SELECT relrowsecurity, relforcerowsecurity "
                    "FROM pg_class WHERE relname = :tbl"
                ),
                {"tbl": TEST_TABLE},
            )
        ).one()
        assert flags == (True, True)


async def test_rls_tenant_isolation_and_fail_closed_behavior(
    runtime_engine: AsyncEngine,
) -> None:
    """Verify all 10 live RLS isolation, fail-closed, rollback, and pooling cases."""
    session_factory = async_sessionmaker(
        bind=runtime_engine,
        class_=AsyncSession,
        expire_on_commit=False,
    )
    tenant_a = uuid.uuid4()
    tenant_b = uuid.uuid4()
    rec_a = uuid.uuid4()
    rec_b = uuid.uuid4()

    # 1. Tenant A creates a test record
    async with session_factory() as session:
        async with session.begin():
            await set_tenant_context(session, tenant_a)
            await session.execute(
                text(
                    "INSERT INTO rls_phase0_test_records (id, tenant_id, label) "
                    "VALUES (:id, :tid, 'alpha')"
                ),
                {"id": rec_a, "tid": tenant_a},
            )

    # 2. Tenant B creates a separate test record
    async with session_factory() as session:
        async with session.begin():
            await set_tenant_context(session, tenant_b)
            await session.execute(
                text(
                    "INSERT INTO rls_phase0_test_records (id, tenant_id, label) "
                    "VALUES (:id, :tid, 'beta')"
                ),
                {"id": rec_b, "tid": tenant_b},
            )

    # 3. Tenant A can only read Tenant A records
    async with session_factory() as session:
        async with session.begin():
            await set_tenant_context(session, tenant_a)
            rows_a = (
                await session.execute(
                    text("SELECT id, tenant_id, label FROM rls_phase0_test_records")
                )
            ).all()
            assert [(r[0], r[1], r[2]) for r in rows_a] == [(rec_a, tenant_a, "alpha")]

    # 4. Tenant B can only read Tenant B records
    async with session_factory() as session:
        async with session.begin():
            await set_tenant_context(session, tenant_b)
            rows_b = (
                await session.execute(
                    text("SELECT id, tenant_id, label FROM rls_phase0_test_records")
                )
            ).all()
            assert [(r[0], r[1], r[2]) for r in rows_b] == [(rec_b, tenant_b, "beta")]

    # 5. No tenant context returns zero tenant-scoped rows
    async with session_factory() as session:
        async with session.begin():
            rows_none = (
                await session.execute(text("SELECT id FROM rls_phase0_test_records"))
            ).all()
            assert rows_none == []

    # 6. Empty tenant context returns zero tenant-scoped rows
    async with session_factory() as session:
        async with session.begin():
            await session.execute(text("SELECT set_config('app.current_tenant_id', '', true)"))
            ctx_val = (await session.execute(text("SELECT current_app_tenant_id()"))).scalar_one()
            assert ctx_val is None
            rows_empty = (
                await session.execute(text("SELECT id FROM rls_phase0_test_records"))
            ).all()
            assert rows_empty == []

    # 7. Tenant A cannot insert or update records belonging to Tenant B (WITH CHECK & USING)
    async with session_factory() as session:
        with pytest.raises(DBAPIError):
            async with session.begin():
                await set_tenant_context(session, tenant_a)
                await session.execute(
                    text(
                        "INSERT INTO rls_phase0_test_records (id, tenant_id, label) "
                        "VALUES (:id, :tid, 'cross-tenant-insert')"
                    ),
                    {"id": uuid.uuid4(), "tid": tenant_b},
                )

    async with session_factory() as session:
        async with session.begin():
            await set_tenant_context(session, tenant_a)
            updated = await session.execute(
                text("UPDATE rls_phase0_test_records SET label = 'tampered' WHERE id = :id"),
                {"id": rec_b},
            )
            assert updated.rowcount == 0

    async with session_factory() as session:
        with pytest.raises(DBAPIError):
            async with session.begin():
                await set_tenant_context(session, tenant_a)
                await session.execute(
                    text("UPDATE rls_phase0_test_records SET tenant_id = :tid WHERE id = :id"),
                    {"tid": tenant_b, "id": rec_a},
                )

    # 8. Transaction rollback does not leak tenant context
    async with session_factory() as session:
        await session.begin()
        await set_tenant_context(session, tenant_a)
        visible_before_rb = (
            await session.execute(text("SELECT id FROM rls_phase0_test_records"))
        ).all()
        assert len(visible_before_rb) == 1
        await session.rollback()

        async with session.begin():
            leaked_ctx = (
                await session.execute(text("SELECT current_app_tenant_id()"))
            ).scalar_one()
            assert leaked_ctx is None
            rows_after_rb = (
                await session.execute(text("SELECT id FROM rls_phase0_test_records"))
            ).all()
            assert rows_after_rb == []

    # 9. Reused pooled database connections (pool_size=1) do not leak tenant context
    async with session_factory() as session_one:
        async with session_one.begin():
            await set_tenant_context(session_one, tenant_b)
            rows_pool_1 = (
                await session_one.execute(text("SELECT id FROM rls_phase0_test_records"))
            ).all()
            assert len(rows_pool_1) == 1

    async with session_factory() as session_two:
        async with session_two.begin():
            pooled_ctx = (
                await session_two.execute(text("SELECT current_app_tenant_id()"))
            ).scalar_one()
            assert pooled_ctx is None
            rows_pool_2 = (
                await session_two.execute(text("SELECT id FROM rls_phase0_test_records"))
            ).all()
            assert rows_pool_2 == []

    # 10. Runtime role cannot bypass RLS (SET LOCAL row_security = off raises InsufficientPrivilege)
    from psycopg.errors import InsufficientPrivilege

    async with session_factory() as session:
        async with session.begin():
            with pytest.raises(ProgrammingError) as exc_info:
                async with session.begin_nested():
                    await session.execute(text("SET LOCAL row_security = off"))
                    await session.execute(text("SELECT id FROM rls_phase0_test_records"))

            assert isinstance(exc_info.value.orig, InsufficientPrivilege)
            assert getattr(exc_info.value.orig, "sqlstate", None) == "42501"

            # Savepoint rollback keeps the outer transaction healthy with RLS re-enabled
            rows_after_savepoint = (
                await session.execute(text("SELECT id FROM rls_phase0_test_records"))
            ).all()
            assert rows_after_savepoint == []
