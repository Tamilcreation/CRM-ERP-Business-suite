"""Unit tests for fail-closed database, role, and Redis/Celery target safety guard."""

import pytest
from app.core.config import get_settings
from app.core.db_target_guard import (
    DatabaseTargetGuardError,
    ExpectedTargetSpec,
    _check_identity_and_role_privileges,
    is_dotenv_disabled,
    is_target_guard_required,
    load_expected_target_spec,
    redact_dsn,
    redact_redis_url,
    validate_static_targets,
)


def _valid_qa_env() -> dict[str, str]:
    return {
        "QA_MODE": "1",
        "DISABLE_DOTENV": "1",
        "EXPECTED_DATABASE_NAME": "business_suite_qa",
        "EXPECTED_DB_HOST": "127.0.0.1",
        "EXPECTED_DB_PORT": "5432",
        "EXPECTED_RUNTIME_DB_USER": "qa_runtime",
        "EXPECTED_MIGRATION_DB_USER": "qa_migrator",
        "EXPECTED_DISCOVERY_DB_USER": "qa_discovery",
        "EXPECTED_REDIS_DB": "15",
        "EXPECTED_CELERY_BROKER_DB": "14",
        "EXPECTED_CELERY_RESULT_DB": "13",
        "DATABASE_URL": "postgresql+psycopg://qa_runtime:secret-rt@127.0.0.1:5432/business_suite_qa",
        "MIGRATION_DATABASE_URL": (
            "postgresql+psycopg://qa_migrator:secret-mig@127.0.0.1:5432/business_suite_qa"
        ),
        "REDIS_URL": "redis://127.0.0.1:6379/15",
        "CELERY_BROKER_URL": "redis://127.0.0.1:6379/14",
        "CELERY_RESULT_BACKEND": "redis://127.0.0.1:6379/13",
    }


def test_redaction_never_leaks_credentials() -> None:
    redacted_pg = redact_dsn("postgresql+psycopg://qa_runtime:super-secret@127.0.0.1:5432/qa_db")
    assert "super-secret" not in redacted_pg
    assert redacted_pg == "postgresql+psycopg://qa_runtime@127.0.0.1:5432/qa_db"

    redacted_rd = redact_redis_url("redis://:redis-secret@127.0.0.1:6379/15")
    assert "redis-secret" not in redacted_rd
    assert redacted_rd == "redis://127.0.0.1:6379/15"


def test_valid_qa_targets_pass_static_validation() -> None:
    env = _valid_qa_env()
    assert is_dotenv_disabled(env) is True
    assert is_target_guard_required(env) is True
    spec = load_expected_target_spec(env)
    summary = validate_static_targets(
        runtime_url=env["DATABASE_URL"],
        migration_url=env["MIGRATION_DATABASE_URL"],
        discovery_url="postgresql+psycopg://qa_discovery:secret-d@127.0.0.1:5432/business_suite_qa",
        redis_url=env["REDIS_URL"],
        celery_broker_url=env["CELERY_BROKER_URL"],
        celery_result_backend=env["CELERY_RESULT_BACKEND"],
        spec=spec,
    )
    assert "secret-rt" not in str(summary)
    assert "secret-mig" not in str(summary)
    assert "secret-d" not in str(summary)
    assert summary["runtime"].endswith("/business_suite_qa")
    assert summary["redis"].endswith("/15")


def test_qa_mode_rejects_default_dev_database_and_missing_env() -> None:
    env = _valid_qa_env()
    env["EXPECTED_DATABASE_NAME"] = "business_suite"
    with pytest.raises(DatabaseTargetGuardError, match="business_suite"):
        load_expected_target_spec(env)

    missing_env = _valid_qa_env()
    del missing_env["MIGRATION_DATABASE_URL"]
    with pytest.raises(DatabaseTargetGuardError, match="MIGRATION_DATABASE_URL"):
        load_expected_target_spec(missing_env)


@pytest.mark.parametrize(
    ("mutator", "match_text"),
    [
        (lambda e: e.__setitem__("EXPECTED_DATABASE_NAME", "other_db"), "database mismatch"),
        (lambda e: e.__setitem__("EXPECTED_DB_HOST", "db.internal"), "host mismatch"),
        (lambda e: e.__setitem__("EXPECTED_DB_PORT", "5433"), "port mismatch"),
        (lambda e: e.__setitem__("EXPECTED_RUNTIME_DB_USER", "app_runtime"), "user mismatch"),
        (
            lambda e: e.__setitem__(
                "MIGRATION_DATABASE_URL",
                "postgresql+psycopg://qa_runtime:secret@127.0.0.1:5432/business_suite_qa",
            ),
            "user mismatch",
        ),
        (lambda e: e.__setitem__("REDIS_URL", "redis://127.0.0.1:6379/0"), "DB index mismatch"),
        (
            lambda e: (
                e.__setitem__("EXPECTED_REDIS_DB", "0"),
                e.__setitem__("REDIS_URL", "redis://127.0.0.1:6379/0"),
            ),
            "default dev Redis DB index",
        ),
        (
            lambda e: (
                e.__setitem__("EXPECTED_CELERY_BROKER_DB", "15"),
                e.__setitem__("CELERY_BROKER_URL", "redis://127.0.0.1:6379/15"),
            ),
            "distinct Redis DB indices",
        ),
    ],
)
def test_static_guard_rejects_mismatches(mutator: object, match_text: str) -> None:
    env = _valid_qa_env()
    mutator(env)  # type: ignore[operator]
    spec = load_expected_target_spec(env)
    with pytest.raises(DatabaseTargetGuardError, match=match_text):
        validate_static_targets(
            runtime_url=env["DATABASE_URL"],
            migration_url=env["MIGRATION_DATABASE_URL"],
            redis_url=env["REDIS_URL"],
            celery_broker_url=env["CELERY_BROKER_URL"],
            celery_result_backend=env["CELERY_RESULT_BACKEND"],
            spec=spec,
        )


def test_runtime_and_migration_same_role_rejected_without_expected_user() -> None:
    spec = ExpectedTargetSpec(database_name="business_suite_qa")
    with pytest.raises(DatabaseTargetGuardError, match="must be distinct"):
        validate_static_targets(
            runtime_url="postgresql+psycopg://same_role:x@127.0.0.1:5432/business_suite_qa",
            migration_url="postgresql+psycopg://same_role:x@127.0.0.1:5432/business_suite_qa",
            redis_url="redis://127.0.0.1:6379/15",
            celery_broker_url="redis://127.0.0.1:6379/14",
            celery_result_backend="redis://127.0.0.1:6379/13",
            spec=spec,
        )


@pytest.mark.parametrize(
    ("role_kind", "rolsuper", "rolbypassrls", "rolcreaterole", "rolcreatedb"),
    [
        ("runtime", True, False, False, False),
        ("runtime", False, True, False, False),
        ("runtime", False, False, True, False),
        ("runtime", False, False, False, True),
        ("migration", True, False, False, False),
        ("migration", False, True, False, False),
        ("discovery", True, True, False, False),
    ],
)
def test_live_privilege_checks_reject_unsafe_roles(
    role_kind: str,
    rolsuper: bool,
    rolbypassrls: bool,
    rolcreaterole: bool,
    rolcreatedb: bool,
) -> None:
    spec = load_expected_target_spec(_valid_qa_env())
    user = {
        "runtime": "qa_runtime",
        "migration": "qa_migrator",
        "discovery": "qa_discovery",
    }[role_kind]
    with pytest.raises(DatabaseTargetGuardError, match="Unsafe"):
        _check_identity_and_role_privileges(
            role_kind=role_kind,  # type: ignore[arg-type]
            current_db="business_suite_qa",
            current_user=user,
            session_user=user,
            server_addr="127.0.0.1",
            server_port=5432,
            rolsuper=rolsuper,
            rolbypassrls=rolbypassrls,
            rolcreaterole=rolcreaterole,
            rolcreatedb=rolcreatedb,
            rolcanlogin=True,
            spec=spec,
        )


def test_discovery_role_allows_bypassrls_in_qa_when_non_superuser() -> None:
    spec = load_expected_target_spec(_valid_qa_env())
    res = _check_identity_and_role_privileges(
        role_kind="discovery",
        current_db="business_suite_qa",
        current_user="qa_discovery",
        session_user="qa_discovery",
        server_addr="127.0.0.1",
        server_port=5432,
        rolsuper=False,
        rolbypassrls=True,
        rolcreaterole=False,
        rolcreatedb=False,
        rolcanlogin=True,
        spec=spec,
    )
    assert res["database"] == "business_suite_qa"
    assert res["current_user"] == "qa_discovery"


def test_disable_dotenv_prevents_settings_env_file_loading(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DISABLE_DOTENV", "1")
    monkeypatch.setenv("POSTGRES_DB", "explicit_qa_db")
    get_settings.cache_clear()
    try:
        settings = get_settings()
        assert settings.POSTGRES_DB == "explicit_qa_db"
    finally:
        get_settings.cache_clear()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("module_path", "kwargs"),
    [
        ("app.scripts.backfill_crm_2a", {"tenant_ids": []}),
        ("app.scripts.backfill_crm_2b", {"tenant_ids": [], "all_orgs": False}),
        ("app.scripts.backfill_crm_2c", {"tenant_ids": [], "all_orgs": False}),
        ("app.scripts.backfill_crm_2d", {"catalog_only": True}),
        ("app.scripts.backfill_sales_2e", {"catalog_only": True}),
        ("app.scripts.backfill_inventory_3a", {"catalog_only": True}),
        ("app.scripts.backfill_procurement_3b", {"catalog_only": True}),
        ("app.scripts.backfill_finance_3c", {"catalog_only": True}),
        ("app.scripts.backfill_ar_3d1", {"catalog_only": True}),
        ("app.scripts.backfill_inventory_gl_3d2a", {"catalog_only": True}),
        ("app.scripts.backfill_ap_3d2b", {"catalog_only": True}),
        ("app.scripts.backfill_payments_3d3a", {"catalog_only": True}),
    ],
)
async def test_all_backfill_scripts_fail_closed_on_mismatched_target(
    monkeypatch: pytest.MonkeyPatch,
    module_path: str,
    kwargs: dict[str, object],
) -> None:
    import importlib

    env = _valid_qa_env()
    env["MIGRATION_DATABASE_URL"] = (
        "postgresql+psycopg://qa_migrator:secret-mig@127.0.0.1:5432/wrong_database"
    )
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    get_settings.cache_clear()
    try:
        mod = importlib.import_module(module_path)
        with pytest.raises(DatabaseTargetGuardError, match="database mismatch"):
            await mod.run_backfill(**kwargs)
    finally:
        get_settings.cache_clear()


def test_env_do_run_migrations_does_not_leave_probe_transaction_open(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Ensure the migration guard probe closes its autobegun transaction before Alembic runs."""
    import importlib.util
    from pathlib import Path
    from unittest.mock import MagicMock

    env_path = Path(__file__).resolve().parents[1] / "migrations" / "env.py"
    spec = importlib.util.spec_from_file_location("alembic_env_probe_test", env_path)
    assert spec is not None and spec.loader is not None
    env_mod = importlib.util.module_from_spec(spec)

    mock_ctx = MagicMock()
    mock_ctx.config = MagicMock()
    mock_ctx.config.config_file_name = None
    mock_ctx.is_offline_mode.return_value = True
    monkeypatch.setattr("alembic.context", mock_ctx)

    # Load module via importlib with patched alembic.context in offline mode to avoid side effects
    monkeypatch.setenv("QA_MODE", "1")
    monkeypatch.setenv("DISABLE_DOTENV", "1")
    monkeypatch.setattr(mock_ctx, "configure", MagicMock())
    monkeypatch.setattr(mock_ctx, "run_migrations", MagicMock())
    monkeypatch.setattr(
        "app.core.config.get_settings",
        lambda: type(
            "S",
            (),
            {
                "migration_database_url": (
                    "postgresql+psycopg://qa_migrator:x@127.0.0.1:5432/business_suite_qa"
                )
            },
        )(),
    )
    for k, v in _valid_qa_env().items():
        monkeypatch.setenv(k, v)
    spec.loader.exec_module(env_mod)

    conn = MagicMock()
    conn.dialect.name = "postgresql"
    conn.in_transaction.return_value = True
    monkeypatch.setattr(
        env_mod,
        "verify_sync_connection_target",
        lambda c, *, role_kind: {"database": "business_suite_qa", "role_kind": role_kind},
    )

    tx_events: list[str] = []

    def _begin_tx() -> object:
        # Assert probe transaction was already closed before Alembic starts its own transaction.
        assert conn.rollback.called or conn.commit.called
        tx_events.append("begin")

        class _CM:
            def __enter__(self) -> None:
                tx_events.append("enter")

            def __exit__(self, *_: object) -> None:
                tx_events.append("exit")

        return _CM()

    mock_ctx.begin_transaction = _begin_tx
    env_mod.do_run_migrations(conn)
    assert tx_events == ["begin", "enter", "exit"]
