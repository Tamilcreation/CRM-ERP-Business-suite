"""Security primitives: Argon2id, JWT access/refresh tokens, HttpOnly cookies, and CSRF."""

import hashlib
import hmac
import ipaddress
import re
import secrets
from datetime import UTC, datetime, timedelta
from typing import Any, Literal
from urllib.parse import urlsplit
from uuid import UUID

import jwt
from argon2 import PasswordHasher, Type
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from fastapi import Request, Response

from app.core.config import get_settings
from app.core.exceptions import BadRequestError, ForbiddenError, UnauthorizedError

_PASSWORD_HASHER = PasswordHasher(
    time_cost=3,
    memory_cost=65536,
    parallelism=4,
    hash_len=32,
    salt_len=16,
    type=Type.ID,
)

_JWT_ISSUER = "business-suite"
_ALLOWED_JWT_ALGORITHMS = frozenset({"HS256", "HS384", "HS512"})


def _validated_jwt_algorithm(algorithm: str) -> str:
    if algorithm not in _ALLOWED_JWT_ALGORITHMS:
        raise UnauthorizedError("Unsupported JWT signing algorithm.")
    return algorithm


def hash_password(password: str) -> str:
    """Hash a plaintext password using Argon2id."""
    return _PASSWORD_HASHER.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    """Verify a plaintext password against an Argon2id hash in constant time."""
    try:
        return _PASSWORD_HASHER.verify(password_hash, password)
    except (VerifyMismatchError, InvalidHashError, VerificationError):
        return False


def validate_password_strength(password: str) -> None:
    """Validate enterprise password complexity requirements."""
    settings = get_settings()
    errors: list[str] = []
    if len(password) < settings.PASSWORD_MIN_LENGTH:
        errors.append(f"Password must be at least {settings.PASSWORD_MIN_LENGTH} characters long.")
    if not re.search(r"[A-Z]", password):
        errors.append("Password must contain at least one uppercase letter.")
    if not re.search(r"[a-z]", password):
        errors.append("Password must contain at least one lowercase letter.")
    if not re.search(r"\d", password):
        errors.append("Password must contain at least one digit.")
    if not re.search(r"[^A-Za-z0-9]", password):
        errors.append("Password must contain at least one special character.")
    if errors:
        raise BadRequestError("Password does not meet complexity policy.", details=errors)


def hash_token_sha256(raw_token: str) -> str:
    """Hash opaque session/invitation tokens using SHA-256 before database storage."""
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def _sign_csrf_token(nonce: str, *, session_id: UUID) -> str:
    """Compute an HMAC-SHA256 binding a CSRF nonce to a specific session ID."""
    settings = get_settings()
    return hmac.new(
        settings.effective_jwt_secret.encode("utf-8"),
        f"{session_id}:{nonce}".encode(),
        hashlib.sha256,
    ).hexdigest()


def generate_csrf_token(*, session_id: UUID | None = None) -> str:
    """Generate a CSRF double-submit token, HMAC-bound to `session_id` when provided."""
    if session_id is None:
        return secrets.token_urlsafe(32)
    nonce = secrets.token_urlsafe(24)
    sig = _sign_csrf_token(nonce, session_id=session_id)
    return f"{nonce}.{sig}"


def _clamp_expiry(default_exp: datetime, max_expires_at: datetime | None) -> datetime:
    """Clamp token/cookie expiry to the owning session's expires_at ceiling."""
    if max_expires_at is None:
        return default_exp
    ceiling = (
        max_expires_at if max_expires_at.tzinfo is not None else max_expires_at.replace(tzinfo=UTC)
    )
    return min(default_exp, ceiling)


def compute_clamped_cookie_max_age(default_seconds: int, max_expires_at: datetime | None) -> int:
    """Return cookie Max-Age clamped to remaining session lifetime (minimum 1s when active)."""
    if max_expires_at is None:
        return default_seconds
    ceiling = (
        max_expires_at if max_expires_at.tzinfo is not None else max_expires_at.replace(tzinfo=UTC)
    )
    remaining = int((ceiling - datetime.now(UTC)).total_seconds())
    return max(1, min(default_seconds, remaining))


def create_access_token(
    *,
    user_id: UUID,
    session_id: UUID,
    organization_id: UUID | None,
    jti: str | None = None,
    max_expires_at: datetime | None = None,
) -> tuple[str, str]:
    """Create a short-lived signed JWT access token and return `(token, jti)`."""
    settings = get_settings()
    algorithm = _validated_jwt_algorithm(settings.JWT_ALGORITHM)
    now = datetime.now(UTC)
    now_ts = int(now.timestamp())
    token_jti = jti or secrets.token_urlsafe(24)
    exp_dt = _clamp_expiry(
        now + timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES),
        max_expires_at,
    )
    payload: dict[str, Any] = {
        "iss": _JWT_ISSUER,
        "aud": settings.JWT_AUDIENCE,
        "sub": str(user_id),
        "sid": str(session_id),
        "org_id": str(organization_id) if organization_id else None,
        "jti": token_jti,
        "type": "access",
        "iat": now_ts,
        "nbf": now_ts,
        "exp": int(exp_dt.timestamp()),
    }
    encoded = jwt.encode(payload, settings.effective_jwt_secret, algorithm=algorithm)
    return encoded, token_jti


def create_refresh_token(
    *,
    user_id: UUID,
    session_id: UUID,
    family_id: UUID,
    jti: str | None = None,
    max_expires_at: datetime | None = None,
) -> tuple[str, str]:
    """Create a signed rotating JWT refresh token and return `(token, jti)`."""
    settings = get_settings()
    algorithm = _validated_jwt_algorithm(settings.JWT_ALGORITHM)
    now = datetime.now(UTC)
    now_ts = int(now.timestamp())
    token_jti = jti or secrets.token_urlsafe(32)
    exp_dt = _clamp_expiry(
        now + timedelta(days=settings.REFRESH_TOKEN_EXPIRE_DAYS),
        max_expires_at,
    )
    payload: dict[str, Any] = {
        "iss": _JWT_ISSUER,
        "aud": settings.JWT_AUDIENCE,
        "sub": str(user_id),
        "sid": str(session_id),
        "fid": str(family_id),
        "jti": token_jti,
        "type": "refresh",
        "iat": now_ts,
        "nbf": now_ts,
        "exp": int(exp_dt.timestamp()),
    }
    encoded = jwt.encode(payload, settings.effective_jwt_secret, algorithm=algorithm)
    return encoded, token_jti


def decode_jwt_token(token: str, *, expected_type: Literal["access", "refresh"]) -> dict[str, Any]:
    """Decode and validate a signed JWT token for expected token type."""
    settings = get_settings()
    algorithm = _validated_jwt_algorithm(settings.JWT_ALGORITHM)
    try:
        payload = jwt.decode(
            token,
            settings.effective_jwt_secret,
            algorithms=[algorithm],
            issuer=_JWT_ISSUER,
            audience=settings.JWT_AUDIENCE,
            options={
                "require": ["exp", "iat", "nbf", "iss", "aud", "sub", "sid", "jti", "type"],
            },
        )
    except jwt.PyJWTError as exc:
        raise UnauthorizedError("Invalid or expired authentication token.") from exc

    if payload.get("type") != expected_type:
        raise UnauthorizedError("Invalid authentication token type.")
    return dict(payload)


def set_auth_cookies(
    response: Response,
    *,
    access_token: str,
    refresh_token: str,
    csrf_token: str | None = None,
    max_expires_at: datetime | None = None,
) -> None:
    """Set HttpOnly, Secure, SameSite access/refresh cookies and readable CSRF cookie."""
    settings = get_settings()
    samesite: Literal["lax", "strict", "none"] = settings.COOKIE_SAMESITE
    access_max_age = compute_clamped_cookie_max_age(
        settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        max_expires_at,
    )
    refresh_max_age = compute_clamped_cookie_max_age(
        settings.REFRESH_TOKEN_EXPIRE_DAYS * 24 * 60 * 60,
        max_expires_at,
    )

    response.set_cookie(
        key=settings.ACCESS_COOKIE_NAME,
        value=access_token,
        httponly=True,
        secure=settings.COOKIE_SECURE,
        samesite=samesite,
        domain=settings.COOKIE_DOMAIN,
        max_age=access_max_age,
        path="/",
    )
    response.set_cookie(
        key=settings.REFRESH_COOKIE_NAME,
        value=refresh_token,
        httponly=True,
        secure=settings.COOKIE_SECURE,
        samesite=samesite,
        domain=settings.COOKIE_DOMAIN,
        max_age=refresh_max_age,
        path=f"{settings.API_V1_PREFIX}/auth",
    )
    if csrf_token:
        response.set_cookie(
            key=settings.CSRF_COOKIE_NAME,
            value=csrf_token,
            httponly=False,
            secure=settings.COOKIE_SECURE,
            samesite=samesite,
            domain=settings.COOKIE_DOMAIN,
            max_age=refresh_max_age,
            path="/",
        )


def clear_auth_cookies(response: Response) -> None:
    """Expire authentication and CSRF cookies on logout."""
    settings = get_settings()
    response.delete_cookie(settings.ACCESS_COOKIE_NAME, path="/", domain=settings.COOKIE_DOMAIN)
    response.delete_cookie(
        settings.REFRESH_COOKIE_NAME,
        path=f"{settings.API_V1_PREFIX}/auth",
        domain=settings.COOKIE_DOMAIN,
    )
    response.delete_cookie(settings.CSRF_COOKIE_NAME, path="/", domain=settings.COOKIE_DOMAIN)


def _extract_request_origin(raw_url: str) -> str | None:
    parsed = urlsplit(raw_url.strip())
    if not parsed.scheme or not parsed.netloc:
        return None
    return f"{parsed.scheme.lower()}://{parsed.netloc.lower()}"


def resolve_client_ip(request: Request | None) -> str:
    """Resolve client IP securely, honoring forwarded headers only from trusted proxies."""
    if request is None or request.client is None or not request.client.host:
        return "unknown"

    peer_raw = request.client.host.strip()
    try:
        peer_addr = ipaddress.ip_address(peer_raw)
    except ValueError:
        return "unknown"

    settings = get_settings()
    trusted_nets = []
    for cidr in settings.TRUSTED_PROXY_CIDRS:
        try:
            trusted_nets.append(ipaddress.ip_network(cidr, strict=False))
        except ValueError:
            continue

    if not any(peer_addr in net for net in trusted_nets):
        return str(peer_addr)

    forwarded_for = request.headers.get("X-Forwarded-For")
    if forwarded_for:
        hops = [part.strip() for part in forwarded_for.split(",") if part.strip()]
        for hop in reversed(hops):
            try:
                hop_addr = ipaddress.ip_address(hop)
            except ValueError:
                continue
            if not any(hop_addr in net for net in trusted_nets):
                return str(hop_addr)

    real_ip = request.headers.get("X-Real-IP")
    if real_ip:
        try:
            return str(ipaddress.ip_address(real_ip.strip()))
        except ValueError:
            pass

    return str(peer_addr)


def _extract_session_id_from_cookies(request: Request) -> UUID | None:
    """Extract verified `sid` from access or refresh cookie (allowing expired access on refresh)."""
    settings = get_settings()
    algorithm = _validated_jwt_algorithm(settings.JWT_ALGORITHM)
    for cookie_name in (settings.ACCESS_COOKIE_NAME, settings.REFRESH_COOKIE_NAME):
        raw_token = request.cookies.get(cookie_name)
        if not raw_token:
            continue
        try:
            payload = jwt.decode(
                raw_token,
                settings.effective_jwt_secret,
                algorithms=[algorithm],
                issuer=_JWT_ISSUER,
                audience=settings.JWT_AUDIENCE,
                options={"verify_exp": False, "require": ["iss", "aud", "sub", "sid"]},
            )
            return UUID(str(payload["sid"]))
        except (jwt.PyJWTError, ValueError):
            continue
    return None


def verify_csrf_double_submit(request: Request) -> None:
    """Validate Origin/Referer allow-list, double-submit token, and session HMAC binding."""
    settings = get_settings()
    allowed_origins = {origin.rstrip("/").lower() for origin in settings.ALLOWED_ORIGINS}

    raw_origin = request.headers.get("Origin") or request.headers.get("Referer")
    if raw_origin:
        parsed_origin = _extract_request_origin(raw_origin)
        if parsed_origin is None or parsed_origin not in allowed_origins:
            raise ForbiddenError("Request origin is not permitted.")

    cookie_token = request.cookies.get(settings.CSRF_COOKIE_NAME)
    header_token = request.headers.get(settings.CSRF_HEADER_NAME)
    if (
        not cookie_token
        or not header_token
        or not secrets.compare_digest(cookie_token, header_token)
    ):
        raise ForbiddenError("CSRF token missing or invalid.")

    session_id = _extract_session_id_from_cookies(request)
    if session_id is not None:
        if "." not in cookie_token:
            raise ForbiddenError("CSRF token is not bound to the active session.")
        nonce, presented_sig = cookie_token.split(".", 1)
        expected_sig = _sign_csrf_token(nonce, session_id=session_id)
        if not nonce or not secrets.compare_digest(presented_sig, expected_sig):
            raise ForbiddenError("CSRF token is not bound to the active session.")


async def require_csrf_protection(request: Request) -> None:
    """FastAPI dependency enforcing double-submit CSRF validation on write endpoints."""
    verify_csrf_double_submit(request)


def format_permission(module: str, resource: str, action: str) -> str:
    """Format canonical RBAC permission string: `<module>:<resource>:<action>`."""
    return f"{module}:{resource}:{action}"
