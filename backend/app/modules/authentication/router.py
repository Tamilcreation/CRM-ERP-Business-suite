"""Authentication, session management, and organization-switching API endpoints."""

from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.database import get_db_session
from app.core.exceptions import UnauthorizedError
from app.core.security import (
    clear_auth_cookies,
    compute_clamped_cookie_max_age,
    decode_jwt_token,
    require_csrf_protection,
    set_auth_cookies,
)
from app.modules.authentication.dependencies import PrincipalContext, get_current_principal
from app.modules.authentication.schemas import (
    AuthContextResponse,
    AuthSessionRead,
    LoginRequest,
    RegisterRequest,
    SwitchOrganizationRequest,
)
from app.modules.authentication.service import (
    build_auth_context,
    list_user_sessions,
    login_with_password,
    revoke_auth_session,
    rotate_refresh_session,
    switch_session_organization,
)
from app.modules.users.schemas import UserRead
from app.modules.users.service import create_global_user, get_user_with_profile

router = APIRouter(prefix="/auth", tags=["Authentication"])


@router.post(
    "/register",
    response_model=UserRead,
    status_code=status.HTTP_201_CREATED,
    summary="Register a global user identity",
)
async def register(
    payload: RegisterRequest,
    db: AsyncSession = Depends(get_db_session),
) -> UserRead:
    """Create a global user account decoupled from organization memberships."""
    user, _profile = await create_global_user(
        db,
        email=str(payload.email),
        password=payload.password,
        full_name=payload.full_name,
    )
    await db.commit()
    return await get_user_with_profile(db, user_id=user.id)


@router.post(
    "/login",
    response_model=AuthContextResponse,
    summary="Authenticate with email and password",
)
async def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db_session),
) -> AuthContextResponse:
    """Verify credentials via Argon2id and issue HttpOnly access/refresh + CSRF cookies."""
    context, tokens = await login_with_password(db, payload=payload, request=request)
    await db.commit()
    set_auth_cookies(
        response,
        access_token=tokens.access_token,
        refresh_token=tokens.refresh_token,
        csrf_token=tokens.csrf_token,
        max_expires_at=tokens.session_expires_at,
    )
    return context


@router.post(
    "/refresh",
    response_model=AuthContextResponse,
    dependencies=[Depends(require_csrf_protection)],
    summary="Rotate refresh token and renew access session",
)
async def refresh_session(
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db_session),
) -> AuthContextResponse:
    """Rotate refresh token with reuse detection and renew HttpOnly cookies."""
    settings = get_settings()
    raw_refresh = request.cookies.get(settings.REFRESH_COOKIE_NAME)
    if not raw_refresh:
        raise UnauthorizedError("Refresh token cookie missing.")

    try:
        context, tokens = await rotate_refresh_session(
            db,
            raw_refresh_token=raw_refresh,
            request=request,
        )
    except UnauthorizedError:
        clear_auth_cookies(response)
        raise

    await db.commit()
    set_auth_cookies(
        response,
        access_token=tokens.access_token,
        refresh_token=tokens.refresh_token,
        csrf_token=tokens.csrf_token,
        max_expires_at=tokens.session_expires_at,
    )
    return context


@router.post(
    "/logout",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(require_csrf_protection)],
    summary="Revoke current session and clear auth cookies",
)
async def logout(
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db_session),
) -> Response:
    """Revoke the current authentication session and expire cookies.

    SESS-02: If the short-lived access token has already expired, fall back cleanly to
    the refresh token to revoke the server-side session, and always clear auth cookies.
    """
    settings = get_settings()
    raw_access = request.cookies.get(settings.ACCESS_COOKIE_NAME)
    raw_refresh = request.cookies.get(settings.REFRESH_COOKIE_NAME)

    payload: dict[str, object] | None = None
    if raw_access:
        try:
            payload = decode_jwt_token(raw_access, expected_type="access")
        except UnauthorizedError:
            payload = None

    if payload is None and raw_refresh:
        try:
            payload = decode_jwt_token(raw_refresh, expected_type="refresh")
        except UnauthorizedError:
            payload = None

    if payload is not None:
        user_id = UUID(str(payload["sub"]))
        session_id = UUID(str(payload["sid"]))
        await revoke_auth_session(
            db,
            session_id=session_id,
            user_id=user_id,
            reason="logout",
            request=request,
        )
        await db.commit()

    clear_auth_cookies(response)
    response.status_code = status.HTTP_204_NO_CONTENT
    return response


@router.get(
    "/me",
    response_model=AuthContextResponse,
    summary="Get authenticated user, organizations, and active permissions",
)
async def get_me(
    principal: PrincipalContext = Depends(get_current_principal),
    db: AsyncSession = Depends(get_db_session),
) -> AuthContextResponse:
    """Return current user, active organization context, memberships, and RBAC permissions."""
    return await build_auth_context(
        db,
        user_id=principal.user_id,
        session_id=principal.session_id,
        active_organization_id=principal.active_organization_id,
    )


@router.post(
    "/switch-organization",
    response_model=AuthContextResponse,
    dependencies=[Depends(require_csrf_protection)],
    summary="Switch active organization context after membership validation",
)
async def switch_organization(
    payload: SwitchOrganizationRequest,
    request: Request,
    response: Response,
    principal: PrincipalContext = Depends(get_current_principal),
    db: AsyncSession = Depends(get_db_session),
) -> AuthContextResponse:
    """Switch active tenant for the current session after verifying active membership."""
    settings = get_settings()
    context, new_access_token, session_expires_at = await switch_session_organization(
        db,
        user_id=principal.user_id,
        session_id=principal.session_id,
        target_organization_id=payload.organization_id,
        request=request,
    )
    await db.commit()
    response.set_cookie(
        key=settings.ACCESS_COOKIE_NAME,
        value=new_access_token,
        httponly=True,
        secure=settings.COOKIE_SECURE,
        samesite=settings.COOKIE_SAMESITE,
        domain=settings.COOKIE_DOMAIN,
        max_age=compute_clamped_cookie_max_age(
            settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
            session_expires_at,
        ),
        path="/",
    )
    return context


@router.get(
    "/sessions",
    response_model=list[AuthSessionRead],
    summary="List current user's authentication sessions",
)
async def get_sessions(
    limit: int = 50,
    offset: int = 0,
    principal: PrincipalContext = Depends(get_current_principal),
    db: AsyncSession = Depends(get_db_session),
) -> list[AuthSessionRead]:
    """List active and recent authentication sessions for the authenticated user."""
    sessions = await list_user_sessions(
        db,
        user_id=principal.user_id,
        limit=min(max(limit, 1), 100),
        offset=max(offset, 0),
    )
    return [AuthSessionRead.model_validate(s) for s in sessions]


@router.post(
    "/sessions/{session_id}/revoke",
    response_model=AuthSessionRead,
    dependencies=[Depends(require_csrf_protection)],
    summary="Revoke a specific user session",
)
async def revoke_session(
    session_id: UUID,
    request: Request,
    response: Response,
    principal: PrincipalContext = Depends(get_current_principal),
    db: AsyncSession = Depends(get_db_session),
) -> AuthSessionRead:
    """Revoke a session owned by the authenticated user."""
    revoked = await revoke_auth_session(
        db,
        session_id=session_id,
        user_id=principal.user_id,
        reason="user_revoked",
        request=request,
    )
    await db.refresh(revoked)
    result = AuthSessionRead.model_validate(revoked)
    await db.commit()
    if session_id == principal.session_id:
        clear_auth_cookies(response)
    return result
