"""Redis client management, health probe, and tenant-isolated key helpers."""

from functools import lru_cache
from typing import cast
from uuid import UUID

from redis.asyncio import Redis

from app.core.config import get_settings


@lru_cache
def get_redis_client() -> Redis:
    """Return cached async Redis client configured from application settings."""
    settings = get_settings()
    # redis 5.3.1 declares Redis.from_url without a return annotation in its typed package.
    return cast(
        Redis,
        Redis.from_url(
            settings.REDIS_URL,
            encoding="utf-8",
            decode_responses=True,
            socket_connect_timeout=2,
            socket_timeout=2,
        ),
    )


def tenant_cache_key(tenant_id: UUID | str, namespace: str, key: str) -> str:
    """Build a strictly tenant-prefixed Redis key to prevent cross-tenant collisions."""
    return f"tenant:{tenant_id}:{namespace}:{key}"


async def check_redis_connectivity() -> tuple[bool, str]:
    """Verify Redis connectivity using PING."""
    try:
        client = get_redis_client()
        pong = await client.ping()
        return (True, "ok") if pong else (False, "unexpected_ping_response")
    except Exception as exc:
        return False, f"unavailable: {exc.__class__.__name__}"


async def close_redis_client() -> None:
    """Close Redis connection pool cleanly on shutdown."""
    if get_redis_client.cache_info().currsize > 0:
        client = get_redis_client()
        try:
            await client.aclose()
        finally:
            get_redis_client.cache_clear()
