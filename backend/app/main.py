"""FastAPI application factory, middleware stack, and lifecycle management."""

import logging
import time
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware

from app.api.v1.router import api_v1_router
from app.common.schemas import HealthResponse
from app.core.config import get_settings
from app.core.database import dispose_database_engine
from app.core.exceptions import register_exception_handlers
from app.core.logging import configure_logging, request_id_ctx
from app.core.redis import close_redis_client
from app.core.windows_loop import configure_windows_event_loop
from app.modules.crm.reports.core import REPORT_PREFIX

configure_windows_event_loop()

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    """Initialize structured logging on startup and release pools on shutdown."""
    settings = get_settings()
    configure_logging(log_level=settings.LOG_LEVEL, log_format=settings.LOG_FORMAT)
    logger.info(
        "Starting Business Suite API",
        extra={"extra_fields": {"environment": settings.APP_ENV, "version": settings.APP_VERSION}},
    )
    yield
    await close_redis_client()
    await dispose_database_engine()
    logger.info("Business Suite API shutdown complete")


def create_app() -> FastAPI:
    """Create and configure the FastAPI application instance."""
    settings = get_settings()

    app = FastAPI(
        title=settings.APP_NAME,
        version=settings.APP_VERSION,
        description="Multi-tenant Enterprise ERP + CRM Business Suite API.",
        docs_url="/docs" if settings.APP_ENV != "production" else None,
        redoc_url="/redoc" if settings.APP_ENV != "production" else None,
        openapi_url=f"{settings.API_V1_PREFIX}/openapi.json",
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.ALLOWED_ORIGINS,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=[
            "Authorization",
            "Content-Type",
            settings.CSRF_HEADER_NAME,
            "X-Request-ID",
            "X-Tenant-ID",
            "Idempotency-Key",
        ],
    )

    @app.middleware("http")
    async def request_context_middleware(
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        # Keep request correlation strictly separate from tenant authorization.
        # Raw headers like X-Tenant-ID must never populate trusted tenant_id_ctx;
        # Phase 1 auth middleware will bind tenant_id_ctx only after session +
        # organization membership verification.
        request_id = request.headers.get("X-Request-ID") or str(uuid.uuid4())
        req_token = request_id_ctx.set(request_id)
        start = time.perf_counter()

        try:
            response = await call_next(request)
        finally:
            duration_ms = round((time.perf_counter() - start) * 1000, 2)
            request_id_ctx.reset(req_token)

        response.headers["X-Request-ID"] = request_id
        if request.url.path.startswith(f"{settings.API_V1_PREFIX}{REPORT_PREFIX}/"):
            response.headers["Cache-Control"] = "private, no-store"
        logger.info(
            "HTTP request processed",
            extra={
                "extra_fields": {
                    "method": request.method,
                    "path": request.url.path,
                    "status_code": response.status_code,
                    "duration_ms": duration_ms,
                    "request_id": request_id,
                }
            },
        )
        return response

    register_exception_handlers(app)
    app.include_router(api_v1_router, prefix=settings.API_V1_PREFIX)

    @app.get("/health", response_model=HealthResponse, tags=["Health"], include_in_schema=False)
    async def root_health() -> HealthResponse:
        return HealthResponse(
            status="ok",
            service=settings.APP_NAME,
            version=settings.APP_VERSION,
            environment=settings.APP_ENV,
        )

    return app


app = create_app()
