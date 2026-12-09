"""Security primitives for HttpOnly cookies, CSRF checks, and RBAC permission contracts.

NOTE (Phase 0 Status):
`verify_csrf_double_submit` is provided as a tested primitive and is NOT yet
globally enforced by FastAPI middleware. In Phase 1, it must be attached as a
mandatory dependency on all cookie-authenticated state-changing endpoints
(POST, PUT, PATCH, DELETE) excluding initial unauthenticated login/SSO callbacks.
"""

import secrets
from typing import Literal

from fastapi import Request, Response

from app.core.config import get_settings
from app.core.exceptions import ForbiddenError


def generate_csrf_token() -> str:
    """Generate a cryptographically random CSRF double-submit token."""
    return secrets.token_urlsafe(32)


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


def format_permission(module: str, resource: str, action: str) -> str:
    """Format canonical RBAC permission string: `<module>:<resource>:<action>`."""
    return f"{module}:{resource}:{action}"
