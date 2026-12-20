"""Fail-closed database, role, and Redis/Celery target verification guard.

Prevents migrations, backfills, discovery queries, or QA runs from silently
falling back to `.env` or mutating an unintended PostgreSQL database or Redis index.
Never prints or includes credentials or raw DSNs in error messages or summaries.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal
from urllib.parse import urlparse

from sqlalchemy import text
from sqlalchemy.engine import URL, Connection, make_url
from sqlalchemy.ext.asyncio import AsyncConnection, create_async_engine

RoleKind = Literal["runtime", "migration", "discovery"]

_SECRET_RE = re.compile(r"[a-zA-Z0-9+._-]+://[^\s'\"]+")
_DEFAULT_DEV_REDIS_DBS = frozenset({0, 1, 2})


class DatabaseTargetGuardError(RuntimeError):
    """Raised when a configured or live DB/Redis target fails safety verification."""


def is_dotenv_disabled(env: Mapping[str, str] | None = None) -> bool:
    """Return True when implicit `.env` loading must be disabled (QA or explicit mode)."""
    source = env if env is not None else os.environ
    return source.get("DISABLE_DOTENV") == "1" or source.get("QA_MODE") == "1"


def is_target_guard_required(env: Mapping[str, str] | None = None) -> bool:
    """Return True when fail-closed target verification must execute."""
    source = env if env is not None else os.environ
    if source.get("REQUIRE_DB_TARGET_GUARD") == "1" or source.get("QA_MODE") == "1":
        return True
    return any(
        source.get(key)
        for key in (
            "EXPECTED_DATABASE_NAME",
            "EXPECTED_DB_HOST",
            "EXPECTED_DB_PORT",
            "EXPECTED_RUNTIME_DB_USER",
            "EXPECTED_MIGRATION_DB_USER",
            "EXPECTED_DISCOVERY_DB_USER",
            "EXPECTED_REDIS_DB",
            "EXPECTED_CELERY_BROKER_DB",
            "EXPECTED_CELERY_RESULT_DB",
        )
    )


def redact_dsn(raw_dsn: str) -> str:
    """Return a credential-free `scheme://user@host:port/db` summary."""
    try:
        parsed = make_url(raw_dsn)
        user = parsed.username or "<unset>"
        host = parsed.host or "<socket>"
        port = f":{parsed.port}" if parsed.port is not None else ""
        db = parsed.database or "<unset>"
        return f"{parsed.drivername}://{user}@{host}{port}/{db}"
    except Exception:
        return _SECRET_RE.sub("<redacted-dsn>", raw_dsn)


def redact_redis_url(raw_url: str) -> str:
    """Return a credential-free Redis URL summary showing host, port, and DB index."""
    try:
        parsed = urlparse(raw_url)
        host = parsed.hostname or "<unset>"
        port = f":{parsed.port}" if parsed.port is not None else ""
        db_part = parsed.path or "/0"
        return f"{parsed.scheme}://{host}{port}{db_part}"
    except Exception:
        return _SECRET_RE.sub("<redacted-redis-url>", raw_url)


def _parse_redis_db_index(raw_url: str, label: str) -> int:
    parsed = urlparse(raw_url)
    if parsed.scheme not in {"redis", "rediss"}:
        raise DatabaseTargetGuardError(f"{label} must use redis:// or rediss:// scheme.")
    path = (parsed.path or "").lstrip("/")
    if not path:
        return 0
    if not path.isdigit():
        raise DatabaseTargetGuardError(
            f"{label} has invalid Redis DB index: {redact_redis_url(raw_url)}"
        )
    return int(path)


@dataclass(frozen=True, slots=True)
class ExpectedTargetSpec:
    """Explicit expected identity invariants for DB, roles, and Redis/Celery."""

    database_name: str | None = None
    db_host: str | None = None
    db_port: int | None = None
    runtime_db_user: str | None = None
    migration_db_user: str | None = None
    discovery_db_user: str | None = None
    redis_db: int | None = None
    celery_broker_db: int | None = None
    celery_result_db: int | None = None
    qa_mode: bool = False


def load_expected_target_spec(env: Mapping[str, str] | None = None) -> ExpectedTargetSpec:
    """Parse expected target constraints from process environment without reading `.env`."""
    source = env if env is not None else os.environ
    qa_mode = source.get("QA_MODE") == "1"

    def _opt_str(name: str) -> str | None:
        val = (source.get(name) or "").strip()
        return val or None

    def _opt_int(name: str) -> int | None:
        val = _opt_str(name)
        if val is None:
            return None
        try:
            return int(val)
        except ValueError as exc:
            raise DatabaseTargetGuardError(f"{name} must be an integer.") from exc

    spec = ExpectedTargetSpec(
        database_name=_opt_str("EXPECTED_DATABASE_NAME"),
        db_host=_opt_str("EXPECTED_DB_HOST"),
        db_port=_opt_int("EXPECTED_DB_PORT"),
        runtime_db_user=_opt_str("EXPECTED_RUNTIME_DB_USER"),
        migration_db_user=_opt_str("EXPECTED_MIGRATION_DB_USER"),
        discovery_db_user=_opt_str("EXPECTED_DISCOVERY_DB_USER"),
        redis_db=_opt_int("EXPECTED_REDIS_DB"),
        celery_broker_db=_opt_int("EXPECTED_CELERY_BROKER_DB"),
        celery_result_db=_opt_int("EXPECTED_CELERY_RESULT_DB"),
        qa_mode=qa_mode,
    )

    if qa_mode:
        missing = [
            name
            for name, value in (
                ("EXPECTED_DATABASE_NAME", spec.database_name),
                ("EXPECTED_DB_HOST", spec.db_host),
                ("EXPECTED_DB_PORT", spec.db_port),
                ("EXPECTED_RUNTIME_DB_USER", spec.runtime_db_user),
                ("EXPECTED_MIGRATION_DB_USER", spec.migration_db_user),
                ("EXPECTED_REDIS_DB", spec.redis_db),
                ("EXPECTED_CELERY_BROKER_DB", spec.celery_broker_db),
                ("EXPECTED_CELERY_RESULT_DB", spec.celery_result_db),
            )
            if value is None
        ]
        if missing:
            raise DatabaseTargetGuardError(
                f"QA_MODE=1 requires explicit target variables: {', '.join(missing)}"
            )
        for env_key in (
            "DATABASE_URL",
            "MIGRATION_DATABASE_URL",
            "REDIS_URL",
            "CELERY_BROKER_URL",
            "CELERY_RESULT_BACKEND",
        ):
            if not _opt_str(env_key):
                raise DatabaseTargetGuardError(
                    f"QA_MODE=1 requires explicit process env {env_key} (no implicit fallback)."
                )
        if spec.database_name == "business_suite":
            raise DatabaseTargetGuardError(
                "QA_MODE=1 refuses to target the default development database 'business_suite'."
            )
    return spec


def _assert_url_matches_spec(
    parsed: URL,
    *,
    label: str,
    spec: ExpectedTargetSpec,
    expected_user: str | None,
) -> None:
    if spec.database_name is not None and parsed.database != spec.database_name:
        raise DatabaseTargetGuardError(
            f"{label} database mismatch: got '{parsed.database}', expected '{spec.database_name}'."
        )
    if spec.db_host is not None and parsed.host != spec.db_host:
        raise DatabaseTargetGuardError(
            f"{label} host mismatch: got '{parsed.host}', expected '{spec.db_host}'."
        )
    if spec.db_port is not None and parsed.port != spec.db_port:
        raise DatabaseTargetGuardError(
            f"{label} port mismatch: got '{parsed.port}', expected '{spec.db_port}'."
        )
    if expected_user is not None and parsed.username != expected_user:
        raise DatabaseTargetGuardError(
            f"{label} user mismatch: got '{parsed.username}', expected '{expected_user}'."
        )


def validate_static_targets(
    *,
    runtime_url: str,
    migration_url: str,
    redis_url: str,
    celery_broker_url: str,
    celery_result_backend: str,
    discovery_url: str | None = None,
    spec: ExpectedTargetSpec | None = None,
    env: Mapping[str, str] | None = None,
) -> dict[str, str]:
    """Validate URLs, role separation, and Redis/Celery isolation without connecting."""
    effective_spec = spec if spec is not None else load_expected_target_spec(env)
    rt = make_url(runtime_url)
    mig = make_url(migration_url)

    _assert_url_matches_spec(
        rt, label="runtime", spec=effective_spec, expected_user=effective_spec.runtime_db_user
    )
    _assert_url_matches_spec(
        mig,
        label="migration",
        spec=effective_spec,
        expected_user=effective_spec.migration_db_user,
    )

    if rt.database != mig.database:
        raise DatabaseTargetGuardError(
            f"runtime and migration database names differ ('{rt.database}' vs '{mig.database}')."
        )
    if rt.host != mig.host or rt.port != mig.port:
        raise DatabaseTargetGuardError(
            "runtime and migration host/port do not match."
        )
    if rt.username and mig.username and rt.username == mig.username:
        raise DatabaseTargetGuardError(
            f"runtime and migration roles must be distinct (both set to '{rt.username}')."
        )

    summary: dict[str, str] = {
        "runtime": redact_dsn(runtime_url),
        "migration": redact_dsn(migration_url),
    }

    if discovery_url is not None:
        disc = make_url(discovery_url)
        _assert_url_matches_spec(
            disc,
            label="discovery",
            spec=effective_spec,
            expected_user=effective_spec.discovery_db_user,
        )
        if disc.database != mig.database or disc.host != mig.host or disc.port != mig.port:
            raise DatabaseTargetGuardError(
                "discovery connection must match migration host, port, and database."
            )
        summary["discovery"] = redact_dsn(discovery_url)

    redis_db = _parse_redis_db_index(redis_url, "REDIS_URL")
    broker_db = _parse_redis_db_index(celery_broker_url, "CELERY_BROKER_URL")
    result_db = _parse_redis_db_index(celery_result_backend, "CELERY_RESULT_BACKEND")

    if effective_spec.redis_db is not None and redis_db != effective_spec.redis_db:
        raise DatabaseTargetGuardError(
            f"REDIS_URL DB index mismatch: got /{redis_db}, expected /{effective_spec.redis_db}."
        )
    if effective_spec.celery_broker_db is not None and broker_db != effective_spec.celery_broker_db:
        raise DatabaseTargetGuardError(
            f"CELERY_BROKER_URL DB index mismatch: got /{broker_db}, "
            f"expected /{effective_spec.celery_broker_db}."
        )
    if effective_spec.celery_result_db is not None and result_db != effective_spec.celery_result_db:
        raise DatabaseTargetGuardError(
            f"CELERY_RESULT_BACKEND DB index mismatch: got /{result_db}, "
            f"expected /{effective_spec.celery_result_db}."
        )
    if effective_spec.qa_mode:
        for label, idx in (
            ("REDIS_URL", redis_db),
            ("CELERY_BROKER_URL", broker_db),
            ("CELERY_RESULT_BACKEND", result_db),
        ):
            if idx in _DEFAULT_DEV_REDIS_DBS:
                raise DatabaseTargetGuardError(
                    f"QA_MODE=1 forbids default dev Redis DB index /{idx} on {label}."
                )
        if len({redis_db, broker_db, result_db}) != 3:
            raise DatabaseTargetGuardError(
                "QA_MODE=1 requires distinct Redis DB indices for cache, broker, and results."
            )

    summary["redis"] = redact_redis_url(redis_url)
    summary["celery_broker"] = redact_redis_url(celery_broker_url)
    summary["celery_result"] = redact_redis_url(celery_result_backend)
    return summary


def validate_single_url_for_role(
    raw_url: str,
    *,
    role_kind: RoleKind,
    spec: ExpectedTargetSpec | None = None,
    env: Mapping[str, str] | None = None,
) -> None:
    """Validate one DSN against expected target invariants for its role."""
    effective_spec = spec if spec is not None else load_expected_target_spec(env)
    parsed = make_url(raw_url)
    expected_user = {
        "runtime": effective_spec.runtime_db_user,
        "migration": effective_spec.migration_db_user,
        "discovery": effective_spec.discovery_db_user,
    }[role_kind]
    _assert_url_matches_spec(
        parsed, label=role_kind, spec=effective_spec, expected_user=expected_user
    )


def _check_identity_and_role_privileges(
    *,
    role_kind: RoleKind,
    current_db: str,
    current_user: str,
    session_user: str,
    server_addr: str | None,
    server_port: int | None,
    rolsuper: bool,
    rolbypassrls: bool,
    rolcreaterole: bool,
    rolcreatedb: bool,
    rolcanlogin: bool,
    spec: ExpectedTargetSpec,
) -> dict[str, object]:
    if spec.database_name is not None and current_db != spec.database_name:
        raise DatabaseTargetGuardError(
            f"Live {role_kind} database mismatch: got '{current_db}', "
            f"expected '{spec.database_name}'."
        )
    expected_user = {
        "runtime": spec.runtime_db_user,
        "migration": spec.migration_db_user,
        "discovery": spec.discovery_db_user,
    }[role_kind]
    if expected_user is not None and (
        current_user != expected_user or session_user != expected_user
    ):
        raise DatabaseTargetGuardError(
            f"Live {role_kind} role mismatch: current='{current_user}', "
            f"session='{session_user}', expected='{expected_user}'."
        )
    if spec.db_port is not None and server_port is not None and server_port != spec.db_port:
        raise DatabaseTargetGuardError(
            f"Live {role_kind} port mismatch: got '{server_port}', expected '{spec.db_port}'."
        )
    if spec.qa_mode and spec.database_name == "business_suite":
        raise DatabaseTargetGuardError("QA_MODE=1 refuses default development database.")
    if not rolcanlogin:
        raise DatabaseTargetGuardError(f"Live {role_kind} role '{current_user}' lacks LOGIN.")

    if role_kind == "runtime":
        if rolsuper or rolbypassrls or rolcreaterole or rolcreatedb:
            raise DatabaseTargetGuardError(
                f"Unsafe runtime role '{current_user}' privileges "
                f"(super={rolsuper}, bypassrls={rolbypassrls}, "
                f"createrole={rolcreaterole}, createdb={rolcreatedb})."
            )
    elif role_kind == "migration":
        if rolsuper or rolbypassrls or rolcreaterole or rolcreatedb:
            raise DatabaseTargetGuardError(
                f"Unsafe migration role '{current_user}' privileges "
                f"(super={rolsuper}, bypassrls={rolbypassrls}, "
                f"createrole={rolcreaterole}, createdb={rolcreatedb})."
            )
    elif role_kind == "discovery":
        # Discovery needs cross-tenant read-only visibility; forbid superuser/DDL flags in QA.
        if spec.qa_mode and (rolsuper or rolcreaterole or rolcreatedb):
            raise DatabaseTargetGuardError(
                f"Unsafe QA discovery role '{current_user}' privileges "
                f"(super={rolsuper}, createrole={rolcreaterole}, createdb={rolcreatedb})."
            )

    return {
        "role_kind": role_kind,
        "database": current_db,
        "current_user": current_user,
        "session_user": session_user,
        "server_addr": server_addr,
        "server_port": server_port,
        "rolsuper": rolsuper,
        "rolbypassrls": rolbypassrls,
    }


_IDENTITY_SQL = text(
    """
    SELECT
        current_database(),
        current_user,
        session_user,
        inet_server_addr()::text,
        inet_server_port(),
        r.rolsuper,
        r.rolbypassrls,
        r.rolcreaterole,
        r.rolcreatedb,
        r.rolcanlogin
    FROM pg_roles r
    WHERE r.rolname = current_user
    """
)


def verify_sync_connection_target(
    connection: Connection,
    *,
    role_kind: RoleKind,
    spec: ExpectedTargetSpec | None = None,
    env: Mapping[str, str] | None = None,
) -> dict[str, object] | None:
    """Verify a live synchronous SQLAlchemy PostgreSQL connection (no-op on SQLite)."""
    if connection.dialect.name != "postgresql":
        return None
    effective_spec = spec if spec is not None else load_expected_target_spec(env)
    row = connection.execute(_IDENTITY_SQL).one()
    return _check_identity_and_role_privileges(
        role_kind=role_kind,
        current_db=str(row[0]),
        current_user=str(row[1]),
        session_user=str(row[2]),
        server_addr=str(row[3]) if row[3] is not None else None,
        server_port=int(row[4]) if row[4] is not None else None,
        rolsuper=bool(row[5]),
        rolbypassrls=bool(row[6]),
        rolcreaterole=bool(row[7]),
        rolcreatedb=bool(row[8]),
        rolcanlogin=bool(row[9]),
        spec=effective_spec,
    )


async def verify_async_connection_target(
    connection: AsyncConnection,
    *,
    role_kind: RoleKind,
    spec: ExpectedTargetSpec | None = None,
    env: Mapping[str, str] | None = None,
) -> dict[str, object] | None:
    """Verify a live async SQLAlchemy PostgreSQL connection (no-op on SQLite)."""
    if connection.dialect.name != "postgresql":
        return None
    effective_spec = spec if spec is not None else load_expected_target_spec(env)
    row = (await connection.execute(_IDENTITY_SQL)).one()
    return _check_identity_and_role_privileges(
        role_kind=role_kind,
        current_db=str(row[0]),
        current_user=str(row[1]),
        session_user=str(row[2]),
        server_addr=str(row[3]) if row[3] is not None else None,
        server_port=int(row[4]) if row[4] is not None else None,
        rolsuper=bool(row[5]),
        rolbypassrls=bool(row[6]),
        rolcreaterole=bool(row[7]),
        rolcreatedb=bool(row[8]),
        rolcanlogin=bool(row[9]),
        spec=effective_spec,
    )


async def verify_all_live_targets(
    *,
    runtime_url: str,
    migration_url: str,
    redis_url: str,
    celery_broker_url: str,
    celery_result_backend: str,
    discovery_url: str | None = None,
    spec: ExpectedTargetSpec | None = None,
) -> dict[str, object]:
    """Run static checks and live identity/privilege probes on all configured DB connections."""
    effective_spec = spec if spec is not None else load_expected_target_spec()
    static_summary = validate_static_targets(
        runtime_url=runtime_url,
        migration_url=migration_url,
        redis_url=redis_url,
        celery_broker_url=celery_broker_url,
        celery_result_backend=celery_result_backend,
        discovery_url=discovery_url,
        spec=effective_spec,
    )
    probes: dict[str, object] = {}
    targets: list[tuple[RoleKind, str]] = [
        ("runtime", runtime_url),
        ("migration", migration_url),
    ]
    if discovery_url is not None:
        targets.append(("discovery", discovery_url))

    for role_kind, url in targets:
        engine = create_async_engine(url)
        try:
            async with engine.connect() as conn:
                probes[role_kind] = await verify_async_connection_target(
                    conn, role_kind=role_kind, spec=effective_spec
                )
        finally:
            await engine.dispose()

    return {"static": static_summary, "live": probes}


def _cli_main() -> None:
    from app.core.config import get_settings
    from app.core.windows_loop import configure_windows_event_loop

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--include-discovery", action="store_true")
    args = parser.parse_args()

    configure_windows_event_loop()
    get_settings.cache_clear()
    settings = get_settings()
    discovery_url: str | None = None
    if args.include_discovery:
        disc_user = settings.TENANT_DISCOVERY_DB_USER
        disc_pw = settings.TENANT_DISCOVERY_DB_PASSWORD.get_secret_value()
        discovery_url = make_url(settings.migration_database_url).set(
            username=disc_user, password=disc_pw or None
        ).render_as_string(hide_password=False)

    try:
        result = asyncio.run(
            verify_all_live_targets(
                runtime_url=settings.sqlalchemy_database_url,
                migration_url=settings.migration_database_url,
                redis_url=settings.REDIS_URL,
                celery_broker_url=settings.CELERY_BROKER_URL,
                celery_result_backend=settings.CELERY_RESULT_BACKEND,
                discovery_url=discovery_url,
            )
        )
    except DatabaseTargetGuardError as exc:
        parser.exit(1, f"DB target guard FAILED: {exc}\n")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    _cli_main()
