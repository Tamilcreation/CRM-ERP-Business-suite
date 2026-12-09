"""Baseline Celery background tasks and worker health verification."""

from app.core.celery_app import celery_app


# Celery 5.4 does not ship PEP 561 type stubs, making celery_app.task untyped under mypy --strict.
@celery_app.task(name="business_suite.system.ping")  # type: ignore[untyped-decorator]
def ping_worker() -> dict[str, str]:
    """Verify Celery worker responsiveness and Redis broker connectivity."""
    return {"status": "ok", "worker": "business_suite"}
