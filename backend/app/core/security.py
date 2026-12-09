"""Security primitives: Argon2id, JWT access/refresh tokens, HttpOnly cookies, and CSRF."""

import hashlib
import re
import secrets
from datetime import UTC, datetime, timedelta
from typing import Any, Literal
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


def generate_csrf_token() -> str:
    """Generate a cryptographically random CSRF double-submit token."""
    return secrets.token_urlsafe(32)


def create_access_token(
    *,
    user_id: UUID,
    session_id: UUID,
    organization_id: UUID | None,
    jti: str | None = None,
) -> tuple[str, str]:
    """Create a short-lived signed JWT access token and return `(token, jti)`."""
    settings = get_settings()
    algorithm = _validated_jwt_algorithm(settings.JWT_ALGORITHM)
    now = datetime.now(UTC)
    now_ts = int(now.timestamp())
    token_jti = jti or secrets.token_urlsafe(24)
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
        "exp": int((now + timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)).timestamp()),
    }
    encoded = jwt.encode(payload, settings.effective_jwt_secret, algorithm=algorithm)
    return encoded, token_jti


def create_refresh_token(
    *,
    user_id: UUID,
    session_id: UUID,
    family_id: UUID,
    jti: str | None = None,
) -> tuple[str, str]:
    """Create a signed rotating JWT refresh token and return `(token, jti)`."""
    settings = get_settings()
    algorithm = _validated_jwt_algorithm(settings.JWT_ALGORITHM)
    now = datetime.now(UTC)
    now_ts = int(now.timestamp())
    token_jti = jti or secrets.token_urlsafe(32)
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
        "exp": int((now + timedelta(days=settings.REFRESH_TOKEN_EXPIRE_DAYS)).timestamp()),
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
) -> None:
    """Set HttpOnly, Secure, SameSite access/refresh cookies and readable CSRF cookie."""
    settings = get_settings()
    samesite: Literal["lax", "strict", "none"] = settings.COOKIE_SAMESITE

    response.set_cookie(
        key=settings.ACCESS_COOKIE_NAME,
        value=access_token,
        httponly=True,
        secure=settings.COOKIE_SECURE,
        samesite=samesite,
        domain=settings.COOKIE_DOMAIN,
        max_age=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        path="/",
    )
    response.set_cookie(
        key=settings.REFRESH_COOKIE_NAME,
        value=refresh_token,
        httponly=True,
        secure=settings.COOKIE_SECURE,
        samesite=samesite,
        domain=settings.COOKIE_DOMAIN,
        max_age=settings.REFRESH_TOKEN_EXPIRE_DAYS * 24 * 60 * 60,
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
            max_age=settings.REFRESH_TOKEN_EXPIRE_DAYS * 24 * 60 * 60,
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


def verify_csrf_double_submit(request: Request) -> None:
    """Validate matching CSRF cookie and header for cookie-authenticated state mutations."""
    settings = get_settings()
    cookie_token = request.cookies.get(settings.CSRF_COOKIE_NAME)
    header_token = request.headers.get(settings.CSRF_HEADER_NAME)
    if (
        not cookie_token
        or not header_token
        or not secrets.compare_digest(cookie_token, header_token)
    ):
        raise ForbiddenError("CSRF token missing or invalid.")


async def require_csrf_protection(request: Request) -> None:
    """FastAPI dependency enforcing double-submit CSRF validation on write endpoints."""
    verify_csrf_double_submit(request)


def format_permission(module: str, resource: str, action: str) -> str:
    """Format canonical RBAC permission string: `<module>:<resource>:<action>`."""
    return f"{module}:{resource}:{action}"
