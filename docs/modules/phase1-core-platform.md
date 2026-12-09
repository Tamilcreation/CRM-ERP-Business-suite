# Phase 1 Core Platform Modules

Phase 1 delivers five foundational backend modules in `backend/app/modules/` along with integrated Next.js screens in `frontend/app/`.

## 1. Organizations & Multi-Tenancy (`organizations`)

- **Entities:** `organizations`, `organization_settings`, `branches`.
- **Lifecycle:** Organizations transition across `active`, `suspended`, and `archived` states (`OrganizationStatus`). Suspended or archived organizations block active tenant API access until reactivated or switched.
- **PostgreSQL Isolation:** Every tenant-owned table has `ENABLE ROW LEVEL SECURITY` and `FORCE ROW LEVEL SECURITY` scoped by `tenant_id = current_app_tenant_id()`. Unset or empty context evaluates to `NULL` and returns zero rows.
- **Zero Header Trust:** Client headers such as `X-Tenant-ID` never establish tenant context; passing a mismatched `X-Tenant-ID` against the session's verified active organization returns HTTP `403`.

## 2. Global Identity & Users (`users`)

- **Entities:** `users`, `user_profiles`, `organization_memberships`, `organization_invitations`.
- **Identity Separation:** A single global `users` record (`email` unique globally) may hold active memberships across multiple organizations without duplicating credentials.
- **Invitations:** Tokens are generated with cryptographic randomness and persisted solely as SHA-256 digests (`token_hash`) with configurable expiration (`INVITATION_EXPIRE_HOURS`).

## 3. Authentication & Sessions (`authentication`)

- **Password Hashing:** `Argon2id` via `argon2-cffi` with password strength checks (`PASSWORD_MIN_LENGTH`, default `12`).
- **Cookies & CSRF:**
  - `bs_access_token` (`HttpOnly`, JWT HS256 carrying `sub`, `sid`, `tid`, `type="access"`).
  - `bs_refresh_token` (`HttpOnly`, JWT HS256 carrying `sub`, `sid`, `fid`, `jti`, `type="refresh"`).
  - `bs_csrf_token` (readable double-submit token checked by `require_csrf_protection` against `X-CSRF-Token`).
- **Refresh Rotation & Reuse Detection:** Rotating refresh tokens updates `current_refresh_jti` on `auth_sessions`. Presenting a superseded JTI revokes the entire `token_family_id`.
- **Login Rate Limiting:** `enforce_login_rate_limit` tracks per-IP+email attempts in Redis (with local in-memory fallback when Redis is unreachable during unit testing).

## 4. Role-Based Access Control (`rbac`)

- **Entities:** `permissions`, `roles`, `role_permissions`, `membership_role_assignments`.
- **Permission Naming Convention:** `<module>:<resource>:<action>` (15 seeded permissions across `organizations`, `users`, `rbac`, and `audit`).
- **Least-Privilege Bootstrap:** Creating an organization creates per-tenant `Organization Admin` (all 15 Phase 1 permissions) and `Member` (read-only org, branch, membership, and role permissions) roles. No unrestricted global superuser account is auto-created.
- **Centralized Dependencies:** Routes declare `require_permission("...")`, which verifies authentication -> session active -> active `(user_id, tenant_id)` membership -> PostgreSQL `SET LOCAL app.current_tenant_id` -> assigned role permission set.

## 5. Immutable Audit Logging (`audit`)

- **Entity:** `audit_logs`.
- **Immutability Enforcement:** Alembic revision `20261210_0006` revokes `UPDATE, DELETE, TRUNCATE` on `audit_logs` from `app_runtime`, installs PostgreSQL trigger `trg_audit_logs_immutable` (`ERRCODE = '42501'`), and exposes only read (`GET /api/v1/audit-logs`) at the API layer.
- **Secret Redaction:** `sanitize_metadata` recursively masks sensitive keys (`password`, `token`, `secret`, `cookie`, `authorization`, `csrf`, `api_key`, etc.) as `"[REDACTED]"` prior to persistence.
