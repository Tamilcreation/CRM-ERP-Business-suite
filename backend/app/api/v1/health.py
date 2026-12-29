"""Liveness and readiness health-check endpoints."""

from fastapi import APIRouter, Response, status

from app.common.schemas import HealthCheckComponent, HealthResponse
from app.core.config import get_settings
from app.core.database import check_database_connectivity, check_tenant_discovery_connectivity
from app.core.redis import check_redis_connectivity
from app.modules.rbac.service import (
    check_aging_permission_catalog,
    check_ap_permission_catalog,
    check_ar_permission_catalog,
    check_finance_permission_catalog,
    check_inventory_permission_catalog,
    check_procurement_permission_catalog,
    check_receipts_permission_catalog,
    check_report_permission_catalog,
    check_sales_permission_catalog,
    check_supplier_payments_permission_catalog,
)

router = APIRouter(prefix="/health", tags=["Health"])


@router.get("/live", response_model=HealthResponse, summary="Application liveness probe")
async def liveness_check() -> HealthResponse:
    """Confirm the FastAPI process is running and able to serve requests."""
    settings = get_settings()
    return HealthResponse(
        status="ok",
        service=settings.APP_NAME,
        version=settings.APP_VERSION,
        environment=settings.APP_ENV,
    )


@router.get(
    "/ready",
    response_model=HealthResponse,
    response_model_exclude_none=True,
    summary="Application readiness probe",
    responses={status.HTTP_503_SERVICE_UNAVAILABLE: {"model": HealthResponse}},
)
async def readiness_check(response: Response) -> HealthResponse:
    """Verify connectivity and the report permission catalog before accepting traffic."""
    settings = get_settings()
    db_ok, db_detail = await check_database_connectivity()
    redis_ok, redis_detail = await check_redis_connectivity()

    catalog_ok, catalog_detail = (
        await check_report_permission_catalog() if db_ok else (False, "Database unavailable.")
    )
    sales_catalog_ok, sales_catalog_detail = (
        await check_sales_permission_catalog() if db_ok else (False, "Database unavailable.")
    )
    inventory_catalog_ok, inventory_catalog_detail = (
        await check_inventory_permission_catalog() if db_ok else (False, "Database unavailable.")
    )
    procurement_catalog_ok, procurement_catalog_detail = (
        await check_procurement_permission_catalog() if db_ok else (False, "Database unavailable.")
    )
    finance_catalog_ok, finance_catalog_detail = (
        await check_finance_permission_catalog() if db_ok else (False, "Database unavailable.")
    )
    ar_catalog_ok, ar_catalog_detail = (
        await check_ar_permission_catalog() if db_ok else (False, "Database unavailable.")
    )
    ap_catalog_ok, ap_catalog_detail = (
        await check_ap_permission_catalog() if db_ok else (False, "Database unavailable.")
    )
    receipts_catalog_ok, receipts_catalog_detail = (
        await check_receipts_permission_catalog() if db_ok else (False, "Database unavailable.")
    )
    supplier_payments_catalog_ok, supplier_payments_catalog_detail = (
        await check_supplier_payments_permission_catalog()
        if db_ok
        else (False, "Database unavailable.")
    )
    aging_catalog_ok, aging_catalog_detail = (
        await check_aging_permission_catalog() if db_ok else (False, "Database unavailable.")
    )
    discovery_ok, discovery_configured, discovery_reachable, discovery_detail = (
        await check_tenant_discovery_connectivity()
    )
    all_ready = (
        db_ok
        and redis_ok
        and catalog_ok
        and sales_catalog_ok
        and inventory_catalog_ok
        and procurement_catalog_ok
        and finance_catalog_ok
        and ar_catalog_ok
        and ap_catalog_ok
        and receipts_catalog_ok
        and supplier_payments_catalog_ok
        and aging_catalog_ok
        and (discovery_ok or settings.DEBUG)
    )
    if not all_ready:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE

    return HealthResponse(
        status="ok" if all_ready else "degraded",
        service=settings.APP_NAME,
        version=settings.APP_VERSION,
        environment=settings.APP_ENV,
        checks={
            "database": HealthCheckComponent(
                status="ok" if db_ok else "unavailable",
                detail=db_detail,
            ),
            "redis": HealthCheckComponent(
                status="ok" if redis_ok else "unavailable",
                detail=redis_detail,
            ),
            "crm_report_permissions": HealthCheckComponent(
                status="ok" if catalog_ok else "unavailable",
                detail=catalog_detail,
            ),
            "sales_permissions": HealthCheckComponent(
                status="ok" if sales_catalog_ok else "unavailable",
                detail=sales_catalog_detail,
            ),
            "inventory_permissions": HealthCheckComponent(
                status="ok" if inventory_catalog_ok else "unavailable",
                detail=inventory_catalog_detail,
            ),
            "procurement_permissions": HealthCheckComponent(
                status="ok" if procurement_catalog_ok else "unavailable",
                detail=procurement_catalog_detail,
            ),
            "finance_permissions": HealthCheckComponent(
                status="ok" if finance_catalog_ok else "unavailable",
                detail=finance_catalog_detail,
            ),
            "ar_permissions": HealthCheckComponent(
                status="ok" if ar_catalog_ok else "unavailable",
                detail=ar_catalog_detail,
            ),
            "ap_permissions": HealthCheckComponent(
                status="ok" if ap_catalog_ok else "unavailable",
                detail=ap_catalog_detail,
            ),
            "receipts_permissions": HealthCheckComponent(
                status="ok" if receipts_catalog_ok else "unavailable",
                detail=receipts_catalog_detail,
            ),
            "supplier_payments_permissions": HealthCheckComponent(
                status="ok" if supplier_payments_catalog_ok else "unavailable",
                detail=supplier_payments_catalog_detail,
            ),
            "aging_permissions": HealthCheckComponent(
                status="ok" if aging_catalog_ok else "unavailable",
                detail=aging_catalog_detail,
            ),
            "tenant_discovery": HealthCheckComponent(
                status="ok" if discovery_ok else "unavailable",
                detail=discovery_detail,
                configured=discovery_configured,
                reachable=discovery_reachable,
            ),
        },
    )
