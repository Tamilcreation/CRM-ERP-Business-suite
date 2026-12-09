"""Liveness and readiness health-check endpoints."""

from fastapi import APIRouter, Response, status

from app.common.schemas import HealthCheckComponent, HealthResponse
from app.core.config import get_settings
from app.core.database import check_database_connectivity
from app.core.redis import check_redis_connectivity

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
    summary="Application readiness probe",
    responses={status.HTTP_503_SERVICE_UNAVAILABLE: {"model": HealthResponse}},
)
async def readiness_check(response: Response) -> HealthResponse:
    """Verify PostgreSQL and Redis connectivity before accepting traffic."""
    settings = get_settings()
    db_ok, db_detail = await check_database_connectivity()
    redis_ok, redis_detail = await check_redis_connectivity()

    all_ready = db_ok and redis_ok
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
        },
    )
