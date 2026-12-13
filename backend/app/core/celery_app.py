"""Celery application configuration backed by Redis for async ERP & AI workloads."""

from celery import Celery
from celery.schedules import crontab

from app.core.config import get_settings


def create_celery_app() -> Celery:
    """Instantiate and configure the Celery worker application."""
    settings = get_settings()
    celery = Celery(
        "business_suite",
        broker=settings.CELERY_BROKER_URL,
        backend=settings.CELERY_RESULT_BACKEND,
        include=["app.workers.tasks"],
    )
    celery.conf.update(
        task_serializer="json",
        accept_content=["json"],
        result_serializer="json",
        timezone="UTC",
        enable_utc=True,
        task_acks_late=True,
        worker_prefetch_multiplier=1,
        broker_connection_retry_on_startup=True,
        task_default_queue="default",
        beat_schedule={
            "cleanup-expired-idempotency-keys-hourly": {
                "task": "business_suite.crm.cleanup_expired_idempotency_keys",
                "schedule": 3600.0,
            },
            "expire-overdue-sales-quotations-daily-utc": {
                "task": "business_suite.sales.expire_overdue_quotations",
                "schedule": crontab(minute=5, hour=0),
            },
        },
    )
    return celery


celery_app = create_celery_app()
