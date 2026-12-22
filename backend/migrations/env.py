"""Alembic migration environment configured for SQLAlchemy 2.x async engines."""

import asyncio
from logging.config import fileConfig

from alembic import context
from app.common.models import Base
from app.core import idempotency as _idempotency_models  # noqa: F401
from app.core.config import get_settings
from app.core.db_target_guard import (
    is_target_guard_required,
    validate_single_url_for_role,
    verify_sync_connection_target,
)
from app.core.windows_loop import configure_windows_event_loop
from app.modules.ap import models as _ap_models  # noqa: F401
from app.modules.ar import models as _ar_models  # noqa: F401
from app.modules.audit import models as _audit_models  # noqa: F401
from app.modules.authentication import models as _auth_models  # noqa: F401
from app.modules.crm import models as _crm_models  # noqa: F401
from app.modules.finance import models as _finance_models  # noqa: F401
from app.modules.inventory import models as _inventory_models  # noqa: F401
from app.modules.inventory_gl import models as _inventory_gl_models  # noqa: F401
from app.modules.organizations import models as _org_models  # noqa: F401
from app.modules.procurement import models as _procurement_models  # noqa: F401
from app.modules.rbac import models as _rbac_models  # noqa: F401
from app.modules.sales import models as _sales_models  # noqa: F401
from app.modules.users import models as _user_models  # noqa: F401
from sqlalchemy import pool
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import async_engine_from_config

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def get_database_url() -> str:
    """Resolve Alembic migration DSN (db_migrator role) from settings."""
    url = get_settings().migration_database_url
    if is_target_guard_required():
        validate_single_url_for_role(url, role_kind="migration")
    return url


def run_migrations_offline() -> None:
    """Run migrations in 'offline' mode without a live database connection."""
    url = get_database_url()
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
        compare_server_default=True,
    )

    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection: Connection) -> None:
    """Execute migrations synchronously on an open DBAPI connection."""
    if is_target_guard_required():
        verify_sync_connection_target(connection, role_kind="migration")
        # Close the autobegun read-only probe transaction so Alembic owns and commits the DDL tx.
        if connection.in_transaction():
            connection.rollback()
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        compare_type=True,
        compare_server_default=True,
    )

    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations() -> None:
    """Create an async engine and run migrations inside a synchronized transaction."""
    configuration = config.get_section(config.config_ini_section, {})
    configuration["sqlalchemy.url"] = get_database_url()

    connectable = async_engine_from_config(
        configuration,
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )

    async with connectable.connect() as connection:
        await connection.run_sync(do_run_migrations)

    await connectable.dispose()


def run_migrations_online() -> None:
    """Run migrations in 'online' mode."""
    configure_windows_event_loop()
    asyncio.run(run_async_migrations())


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
