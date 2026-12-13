"""Unit tests for Celery multi-tenant discovery isolation, beat config, and loud failures."""

import ast
import logging
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from app.core.celery_app import celery_app
from app.core.config import Settings
from app.modules.sales.quotations_service import expire_all_overdue_quotations
from app.workers import tasks as worker_tasks
from app.workers.tenant_discovery import TenantDiscoveryError, discover_active_organization_ids
from pydantic import SecretStr


def test_fastapi_app_never_imports_worker_dispatcher() -> None:
    """Verify FastAPI modules never import `app.workers` or the tenant_discovery dispatcher."""
    app_dir = Path(__file__).resolve().parents[1] / "app"
    for py_path in app_dir.rglob("*.py"):
        if "workers" in py_path.parts:
            continue
        tree = ast.parse(py_path.read_text(encoding="utf-8"), filename=str(py_path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert not alias.name.startswith("app.workers"), (
                        f"{py_path} must not import {alias.name}"
                    )
            elif isinstance(node, ast.ImportFrom) and node.module:
                assert not node.module.startswith("app.workers"), (
                    f"{py_path} must not import from {node.module}"
                )


def test_celery_beat_schedule_uses_dispatchers() -> None:
    """Verify beat schedule targets per-tenant dispatcher tasks instead of dead 0-tenant tasks."""
    schedule = celery_app.conf.beat_schedule
    assert (
        schedule["cleanup-expired-idempotency-keys-hourly"]["task"]
        == "crm.dispatch_cleanup_expired_idempotency_keys"
    )
    assert (
        schedule["expire-overdue-sales-quotations-daily-utc"]["task"]
        == "sales.dispatch_expire_overdue_quotations"
    )
    assert "crm.cleanup_expired_idempotency_keys_for_tenant" in celery_app.tasks
    assert "sales.expire_overdue_quotations_for_tenant" in celery_app.tasks


@pytest.mark.asyncio
async def test_discover_active_organizations_fails_loudly_without_credentials(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Missing or placeholder TENANT_DISCOVERY_DB_PASSWORD logs ERROR and raises loudly."""
    caplog.set_level(logging.ERROR)
    placeholder_settings = Settings(
        APP_ENV="test",
        DEBUG=False,
        TENANT_DISCOVERY_DB_USER="tenant_discovery",
        TENANT_DISCOVERY_DB_PASSWORD=SecretStr("replace-with-tenant-discovery-password"),
    )
    with pytest.raises(TenantDiscoveryError, match="not configured"):
        await discover_active_organization_ids(settings=placeholder_settings)
    assert any(rec.levelno >= logging.ERROR for rec in caplog.records)
    assert "replace-with-tenant-discovery-password" not in caplog.text


def test_dispatchers_fail_loudly_and_isolate_per_tenant_errors(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """One failing tenant dispatch logs cleanly and never blocks remaining tenants."""
    caplog.set_level(logging.ERROR)
    t1 = uuid4()
    t2 = uuid4()
    t3 = uuid4()

    async def fake_discover() -> list[UUID]:
        return [t1, t2, t3]

    dispatched: list[str] = []

    class _FakeTask:
        def delay(self, tid: str) -> None:
            if tid == str(t1):
                raise RuntimeError("transient error on tenant 1")
            dispatched.append(tid)

    monkeypatch.setattr(worker_tasks, "_discover_tenants_with_loop", fake_discover)
    monkeypatch.setattr(
        worker_tasks, "cleanup_expired_idempotency_keys_for_tenant_task", _FakeTask()
    )

    with pytest.raises(TenantDiscoveryError, match="failed for 1 of 3"):
        worker_tasks.dispatch_cleanup_expired_idempotency_keys()

    assert dispatched == [str(t2), str(t3)]
    assert any(rec.levelno >= logging.ERROR for rec in caplog.records)


@pytest.mark.asyncio
async def test_expire_all_overdue_quotations_refuses_postgresql_without_explicit_tenants() -> None:
    """Prevent silent zero-tenant runs if invoked on PostgreSQL without dispatcher tenant IDs."""

    class _FakeDialect:
        name = "postgresql"

    class _FakeBind:
        dialect = _FakeDialect()

    class _FakeSession:
        def get_bind(self) -> _FakeBind:
            return _FakeBind()

        async def __aenter__(self) -> "_FakeSession":
            return self

        async def __aexit__(self, *args: object) -> None:
            return None

    def _fake_factory() -> _FakeSession:
        return _FakeSession()

    with pytest.raises(RuntimeError, match="tenant_discovery"):
        await expire_all_overdue_quotations(_fake_factory)
