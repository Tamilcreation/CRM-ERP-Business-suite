"""Celery application configuration backed by Redis for async ERP & AI workloads."""

from celery import Celery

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
    )
    return celery


celery_app = create_celery_app()
