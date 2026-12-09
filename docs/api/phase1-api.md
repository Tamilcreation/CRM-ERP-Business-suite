# Phase 1 Core Platform API Reference (`/api/v1`)

All Phase 1 endpoints are versioned under `/api/v1`, validate requests with Pydantic v2, return structured error envelopes (`{ "error": { "code", "message", "details", "request_id" } }`), and enforce HttpOnly cookies + CSRF double-submit tokens (`X-CSRF-Token` matching `bs_csrf_token`) on authenticated write operations (`POST`, `PUT`, `PATCH`, `DELETE`).

## Authentication & Sessions

| Method | Path | Auth / CSRF | Description |
| :--- | :--- | :--- | :--- |
| `POST` | `/api/v1/auth/register` | Public | Register a global `users` + `user_profiles` identity (`Argon2id` password hash). |
| `POST` | `/api/v1/auth/login` | Public (rate-limited) | Verify password, issue `bs_access_token` (`HttpOnly`), `bs_refresh_token` (`HttpOnly`), and `bs_csrf_token`. |
| `POST` | `/api/v1/auth/refresh` | Refresh cookie + CSRF | Rotate refresh JTI; reuse of a previously rotated JTI revokes the entire `token_family_id`. |
| `POST` | `/api/v1/auth/logout` | Access/Refresh + CSRF | Revoke current session and clear auth cookies (`204 No Content`). |
| `GET` | `/api/v1/auth/me` | Authenticated | Return current user, active organization context, memberships, roles, and effective permission codes. |
| `POST` | `/api/v1/auth/switch-organization` | Authenticated + CSRF | Validate active membership on backend and re-bind session `active_organization_id`. |
| `GET` | `/api/v1/auth/sessions` | Authenticated | List sessions belonging to the authenticated user. |
| `POST` | `/api/v1/auth/sessions/{session_id}/revoke` | Authenticated + CSRF | Revoke a specific session belonging to the user. |

## Organizations, Settings & Branches

| Method | Path | Required Permission / Auth | Description |
| :--- | :--- | :--- | :--- |
| `GET` | `/api/v1/organizations` | Authenticated user | List paginated organizations where the user has an active membership. |
| `POST` | `/api/v1/organizations` | Authenticated + CSRF | Create organization, default settings, HQ branch, default roles, and active admin membership (supports `Idempotency-Key` via Redis). |
| `GET` | `/api/v1/organizations/current` | `organizations:organization:read` | Fetch active organization profile (`active_organization_id`). |
| `PATCH` | `/api/v1/organizations/current` | `organizations:organization:update` + CSRF | Update organization metadata or status (`active`, `suspended`, `archived`). |
| `GET` | `/api/v1/organizations/current/settings` | `organizations:settings:read` | Read organization settings (`currency`, `timezone`, `feature_flags`, `security_settings`). |
| `PATCH` | `/api/v1/organizations/current/settings` | `organizations:settings:update` + CSRF | Update organization settings. |
| `GET` | `/api/v1/organizations/current/branches` | `organizations:branches:read` | List paginated branches within active tenant. |
| `POST` | `/api/v1/organizations/current/branches` | `organizations:branches:manage` + CSRF | Create a branch within active tenant. |
| `PATCH` | `/api/v1/organizations/current/branches/{branch_id}` | `organizations:branches:manage` + CSRF | Update branch fields or status within active tenant. |

## Users, Memberships & Invitations

| Method | Path | Required Permission / Auth | Description |
| :--- | :--- | :--- | :--- |
| `GET` | `/api/v1/users/me` | Authenticated | Read authenticated user identity and profile. |
| `PATCH` | `/api/v1/users/me` | Authenticated + CSRF | Update authenticated user's profile (`full_name`, `job_title`, `phone`, `timezone`, `locale`). |
| `GET` | `/api/v1/memberships` | `users:membership:read` | List paginated memberships in the active organization. |
| `PATCH` | `/api/v1/memberships/{membership_id}` | `users:membership:manage` + CSRF | Update membership lifecycle status (`active`, `suspended`, `revoked`). |
| `GET` | `/api/v1/invitations` | `users:invitation:read` | List paginated organization invitations. |
| `POST` | `/api/v1/invitations` | `users:invitation:create` + CSRF | Create SHA-256 hashed invitation token with expiry (`INVITATION_EXPIRE_HOURS`). |
| `POST` | `/api/v1/invitations/{invitation_id}/revoke` | `users:invitation:manage` + CSRF | Revoke a pending invitation. |
| `POST` | `/api/v1/invitations/accept` | Authenticated + CSRF | Validate token hash + user email match, create active membership + default role assignment. |

## RBAC & Immutable Audit Logs

| Method | Path | Required Permission / Auth | Description |
| :--- | :--- | :--- | :--- |
| `GET` | `/api/v1/permissions` | Authenticated | List canonical system permissions (`<module>:<resource>:<action>`). |
| `GET` | `/api/v1/roles` | `rbac:role:read` | List tenant roles and their granted permission codes. |
| `POST` | `/api/v1/roles` | `rbac:role:manage` + CSRF | Create custom role in active organization. |
| `PATCH` | `/api/v1/roles/{role_id}` | `rbac:role:manage` + CSRF | Update role metadata or permission bindings. |
| `PUT` | `/api/v1/memberships/{membership_id}/roles` | `rbac:assignment:manage` + CSRF | Replace assigned roles for a membership in the active tenant. |
| `GET` | `/api/v1/audit-logs` | `audit:log:read` | List paginated, tenant-scoped append-only audit log entries. |

## Health Probes

| Method | Path | Auth | Description |
| :--- | :--- | :--- | :--- |
| `GET` | `/health` | Public | Root API liveness indicator. |
| `GET` | `/api/v1/health/live` | Public | API liveness check with `X-Request-ID`. |
| `GET` | `/api/v1/health/ready` | Public | Readiness check verifying live PostgreSQL (`app_runtime`) and Redis connectivity. |
