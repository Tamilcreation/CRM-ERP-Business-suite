"""Baseline Celery background tasks and worker health verification."""

from app.core.celery_app import celery_app


@celery_app.task(name="business_suite.system.ping")
def ping_worker() -> dict[str, str]:
    """Verify Celery worker responsiveness and Redis broker connectivity."""
    return {"status": "ok", "worker": "business_suite"}
