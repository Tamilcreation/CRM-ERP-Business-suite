"""Shared Pydantic v2 response envelopes, pagination, and health schemas."""

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class BaseSchema(BaseModel):
    """Base Pydantic v2 DTO schema configured for ORM attribute mapping."""

    model_config = ConfigDict(from_attributes=True, populate_by_name=True)


class ErrorDetail(BaseModel):
    """Structured error payload included in all error responses."""

    code: str
    message: str
    details: Any = None
    request_id: str | None = None


class ErrorResponse(BaseModel):
    """Standard API error envelope."""

    error: ErrorDetail


class HealthCheckComponent(BaseModel):
    """Connectivity status for an individual backing dependency."""

    status: Literal["ok", "unavailable"]
    detail: str
    configured: bool | None = None
    reachable: bool | None = None


class HealthResponse(BaseModel):
    """Health-check response contract for liveness and readiness probes."""

    status: Literal["ok", "degraded"]
    service: str
    version: str
    environment: str
    checks: dict[str, HealthCheckComponent] = Field(default_factory=dict)


class PaginatedMeta(BaseModel):
    """Standard pagination metadata for list endpoints."""

    total: int = Field(ge=0)
    limit: int = Field(ge=1)
    offset: int = Field(ge=0)


class PaginatedResponse[T](BaseSchema):
    """Generic paginated collection envelope."""

    items: list[T]
    meta: PaginatedMeta
