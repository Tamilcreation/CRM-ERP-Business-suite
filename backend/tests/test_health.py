"""Tests for liveness, readiness, request correlation, and error envelopes."""

import pytest
from app.api.v1 import health as health_module
from app.core.exceptions import NotFoundError
from app.core.logging import tenant_id_ctx
from httpx import AsyncClient


@pytest.mark.asyncio
async def test_liveness_probe_returns_ok_and_request_id(async_client: AsyncClient) -> None:
    response = await async_client.get("/api/v1/health/live")
    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "ok"
    assert payload["service"] == "Business Suite"
    assert "X-Request-ID" in response.headers


@pytest.mark.asyncio
async def test_raw_tenant_header_does_not_set_tenant_context(
    async_client: AsyncClient,
) -> None:
    response = await async_client.get(
        "/api/v1/health/live",
        headers={"X-Tenant-ID": "11111111-1111-1111-1111-111111111111"},
    )
    assert response.status_code == 200
    assert tenant_id_ctx.get() is None


@pytest.mark.asyncio
async def test_root_health_probe_returns_ok(async_client: AsyncClient) -> None:
    response = await async_client.get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    (
        "report_present",
        "sales_present",
        "inventory_present",
        "procurement_present",
        "finance_present",
        "ar_present",
        "ap_present",
        "aging_present",
        "discovery_ok",
        "debug_mode",
    ),
    [
        (True, True, True, True, True, True, True, True, True, False),
        (False, True, True, True, True, True, True, True, True, False),
        (True, False, True, True, True, True, True, True, True, False),
        (True, True, False, True, True, True, True, True, True, False),
        (True, True, True, False, True, True, True, True, True, False),
        (True, True, True, True, False, True, True, True, True, False),
        (True, True, True, True, True, False, True, True, True, False),
        (True, True, True, True, True, True, False, True, True, False),
        (True, True, True, True, True, True, True, False, True, False),
        (True, True, True, True, True, True, True, True, False, True),
        (True, True, True, True, True, True, True, True, False, False),
    ],
)
async def test_readiness_probe_checks_permission_catalogs(
    async_client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
    report_present: bool,
    sales_present: bool,
    inventory_present: bool,
    procurement_present: bool,
    finance_present: bool,
    ar_present: bool,
    ap_present: bool,
    aging_present: bool,
    discovery_ok: bool,
    debug_mode: bool,
) -> None:
    from app.core.config import get_settings

    async def mock_db_ok() -> tuple[bool, str]:
        return True, "ok"

    async def mock_redis_ok() -> tuple[bool, str]:
        return True, "ok"

    async def mock_report_catalog() -> tuple[bool, str]:
        return report_present, "ok" if report_present else "Required report permissions missing."

    async def mock_sales_catalog() -> tuple[bool, str]:
        return sales_present, "ok" if sales_present else "Required sales permissions missing."

    async def mock_inventory_catalog() -> tuple[bool, str]:
        return (
            inventory_present,
            "ok" if inventory_present else "Required inventory permissions missing.",
        )

    async def mock_procurement_catalog() -> tuple[bool, str]:
        return (
            procurement_present,
            "ok" if procurement_present else "Required procurement permissions missing.",
        )

    async def mock_finance_catalog() -> tuple[bool, str]:
        return (
            finance_present,
            "ok" if finance_present else "Required finance permissions missing.",
        )

    async def mock_ar_catalog() -> tuple[bool, str]:
        return (
            ar_present,
            "ok" if ar_present else "Required AR permissions missing.",
        )

    async def mock_ap_catalog() -> tuple[bool, str]:
        return (
            ap_present,
            "ok" if ap_present else "Required AP permissions missing.",
        )

    async def mock_receipts_catalog() -> tuple[bool, str]:
        return (
            True,
            "ok",
        )

    async def mock_supplier_payments_catalog() -> tuple[bool, str]:
        return (
            True,
            "ok",
        )

    async def mock_aging_catalog() -> tuple[bool, str]:
        return (
            aging_present,
            "ok" if aging_present else "Required aging permissions missing.",
        )

    async def mock_discovery() -> tuple[bool, bool, bool, str]:
        if discovery_ok:
            return True, True, True, "configured=true, reachable=true"
        return False, False, False, "configured=false, reachable=false"

    monkeypatch.setattr(health_module, "check_database_connectivity", mock_db_ok)
    monkeypatch.setattr(health_module, "check_redis_connectivity", mock_redis_ok)
    monkeypatch.setattr(health_module, "check_report_permission_catalog", mock_report_catalog)
    monkeypatch.setattr(health_module, "check_sales_permission_catalog", mock_sales_catalog)
    monkeypatch.setattr(
        health_module, "check_inventory_permission_catalog", mock_inventory_catalog
    )
    monkeypatch.setattr(
        health_module, "check_procurement_permission_catalog", mock_procurement_catalog
    )
    monkeypatch.setattr(health_module, "check_finance_permission_catalog", mock_finance_catalog)
    monkeypatch.setattr(health_module, "check_ar_permission_catalog", mock_ar_catalog)
    monkeypatch.setattr(health_module, "check_ap_permission_catalog", mock_ap_catalog)
    monkeypatch.setattr(
        health_module, "check_receipts_permission_catalog", mock_receipts_catalog
    )
    monkeypatch.setattr(
        health_module,
        "check_supplier_payments_permission_catalog",
        mock_supplier_payments_catalog,
    )
    monkeypatch.setattr(
        health_module,
        "check_aging_permission_catalog",
        mock_aging_catalog,
    )
    monkeypatch.setattr(health_module, "check_tenant_discovery_connectivity", mock_discovery)
    settings_obj = get_settings()
    monkeypatch.setattr(settings_obj, "DEBUG", debug_mode)

    response = await async_client.get("/api/v1/health/ready")
    all_ok = (
        report_present
        and sales_present
        and inventory_present
        and procurement_present
        and finance_present
        and ar_present
        and ap_present
        and aging_present
        and (discovery_ok or debug_mode)
    )
    assert response.status_code == (200 if all_ok else 503)
    payload = response.json()
    assert payload["status"] == ("ok" if all_ok else "degraded")
    assert payload["checks"]["crm_report_permissions"]["status"] == (
        "ok" if report_present else "unavailable"
    )
    assert payload["checks"]["sales_permissions"]["status"] == (
        "ok" if sales_present else "unavailable"
    )
    assert payload["checks"]["inventory_permissions"]["status"] == (
        "ok" if inventory_present else "unavailable"
    )
    assert payload["checks"]["procurement_permissions"]["status"] == (
        "ok" if procurement_present else "unavailable"
    )
    assert payload["checks"]["finance_permissions"]["status"] == (
        "ok" if finance_present else "unavailable"
    )
    assert payload["checks"]["ar_permissions"]["status"] == (
        "ok" if ar_present else "unavailable"
    )
    assert payload["checks"]["ap_permissions"]["status"] == (
        "ok" if ap_present else "unavailable"
    )
    assert payload["checks"]["supplier_payments_permissions"]["status"] == "ok"
    assert payload["checks"]["aging_permissions"]["status"] == (
        "ok" if aging_present else "unavailable"
    )
    assert payload["checks"]["tenant_discovery"]["status"] == (
        "ok" if discovery_ok else "unavailable"
    )
    assert payload["checks"]["tenant_discovery"]["configured"] is discovery_ok
    assert payload["checks"]["tenant_discovery"]["reachable"] is discovery_ok
    assert payload["checks"]["database"]["status"] == "ok"
    assert payload["checks"]["redis"]["status"] == "ok"


@pytest.mark.asyncio
async def test_readiness_probe_returns_503_when_dependency_unavailable(
    async_client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def mock_db_down() -> tuple[bool, str]:
        return False, "unavailable: ConnectionRefusedError"

    async def mock_redis_ok() -> tuple[bool, str]:
        return True, "ok"

    monkeypatch.setattr(health_module, "check_database_connectivity", mock_db_down)
    monkeypatch.setattr(health_module, "check_redis_connectivity", mock_redis_ok)

    response = await async_client.get("/api/v1/health/ready")
    assert response.status_code == 503
    payload = response.json()
    assert payload["status"] == "degraded"
    assert payload["checks"]["database"]["status"] == "unavailable"
    assert payload["checks"]["redis"]["status"] == "ok"


@pytest.mark.asyncio
async def test_structured_error_envelope(async_client: AsyncClient) -> None:
    exc = NotFoundError("Tenant not found")
    assert exc.status_code == 404
    assert exc.code == "not_found"

    response = await async_client.get("/api/v1/nonexistent-endpoint")
    assert response.status_code == 404
    payload = response.json()
    assert payload["error"]["code"] == "http_error"
    assert "request_id" in payload["error"]


def test_sanitize_db_error_detail_redacts_dsn_and_passwords() -> None:
    from app.core.database import _sanitize_db_error_detail

    err = RuntimeError(
        "could not connect to "
        "postgresql+psycopg://app_runtime:SuperSecretPass@localhost:5432/business_suite "
        "password=rawsecret"
    )
    detail = _sanitize_db_error_detail(err)
    assert "SuperSecretPass" not in detail
    assert "rawsecret" not in detail
    assert "<redacted-dsn>" in detail
    assert "<redacted>" in detail


def test_sanitize_db_error_detail_explains_proactor_loop() -> None:
    from app.core.database import _sanitize_db_error_detail

    err = RuntimeError("Psycopg cannot use the 'ProactorEventLoop' to run in async mode")
    detail = _sanitize_db_error_detail(err)
    assert "ProactorEventLoop" in detail
    assert "run_server.py" in detail


def test_selector_event_loop_factory_returns_selector_loop() -> None:
    import asyncio

    from app.core.windows_loop import selector_event_loop_factory

    loop = selector_event_loop_factory()
    try:
        assert isinstance(loop, asyncio.SelectorEventLoop)
    finally:
        loop.close()
