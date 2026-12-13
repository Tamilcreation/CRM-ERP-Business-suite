"""Redis-backed authentication and invitation rate limiters with local fallback."""

import hashlib
import time
from collections import defaultdict
from uuid import UUID

from app.core.config import get_settings
from app.core.exceptions import AppError, ServiceUnavailableError
from app.core.redis import get_redis_client

_LOCAL_WINDOWS: dict[str, list[float]] = defaultdict(list)


class RateLimitExceededError(AppError):
    """Raised when attempts exceed the configured sliding-window threshold."""

    def __init__(self, retry_after_seconds: int, *, message: str | None = None) -> None:
        super().__init__(
            message or "Too many authentication attempts. Please try again later.",
            code="rate_limit_exceeded",
            status_code=429,
            details={"retry_after_seconds": retry_after_seconds},
        )


def _login_rate_limit_key(ip_address: str, email: str) -> str:
    digest = hashlib.sha256(f"{ip_address}:{email.strip().lower()}".encode()).hexdigest()
    return f"ratelimit:login:{digest}"


def _hashed_scope_key(prefix: str, value: str) -> str:
    digest = hashlib.sha256(value.encode("utf-8")).hexdigest()
    return f"{prefix}:{digest}"


async def _enforce_redis_window_limit(
    *,
    key: str,
    max_attempts: int,
    window_sec: int,
    message: str,
    require_redis: bool = False,
) -> None:
    try:
        client = get_redis_client()
        count = int(await client.incr(key))
        ttl = int(await client.ttl(key))
        if count == 1 or ttl < 0:
            await client.expire(key, window_sec)
            ttl = window_sec
        if count > max_attempts:
            raise RateLimitExceededError(max(ttl, 1), message=message)
        return
    except RateLimitExceededError:
        raise
    except Exception:
        if require_redis:
            raise ServiceUnavailableError("The report export is temporarily unavailable.") from None
        # Fallback when Redis is offline (e.g., isolated unit tests)
        now = time.monotonic()
        cutoff = now - window_sec
        recent = [ts for ts in _LOCAL_WINDOWS[key] if ts > cutoff]
        recent.append(now)
        _LOCAL_WINDOWS[key] = recent
        if len(recent) > max_attempts:
            raise RateLimitExceededError(window_sec, message=message) from None


async def enforce_login_rate_limit(ip_address: str, email: str) -> None:
    """Enforce per-IP+email login attempt limits via Redis or local window fallback."""
    settings = get_settings()
    await _enforce_redis_window_limit(
        key=_login_rate_limit_key(ip_address, email),
        max_attempts=settings.LOGIN_RATE_LIMIT_ATTEMPTS,
        window_sec=settings.LOGIN_RATE_LIMIT_WINDOW_SECONDS,
        message="Too many authentication attempts. Please try again later.",
    )


async def enforce_invitation_accept_rate_limit(
    *,
    ip_address: str,
    user_id: UUID,
    token_hash: str,
) -> None:
    """Enforce per-IP, per-account, and per-token rate limits on invitation acceptance."""
    settings = get_settings()
    max_attempts = settings.INVITATION_ACCEPT_RATE_LIMIT_ATTEMPTS
    window_sec = settings.INVITATION_ACCEPT_RATE_LIMIT_WINDOW_SECONDS
    msg = "Too many invitation acceptance attempts. Please try again later."

    for key in (
        _hashed_scope_key("ratelimit:invite_accept:ip", ip_address),
        _hashed_scope_key("ratelimit:invite_accept:user", str(user_id)),
        f"ratelimit:invite_accept:token:{token_hash}",
    ):
        await _enforce_redis_window_limit(
            key=key,
            max_attempts=max_attempts,
            window_sec=window_sec,
            message=msg,
        )


def reset_local_rate_limits() -> None:
    """Clear in-memory fallback rate-limit counters (for deterministic tests)."""
    _LOCAL_WINDOWS.clear()
