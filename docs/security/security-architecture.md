# Security Architecture

## 1. Security Objectives

As an enterprise ERP + CRM handling financial, HR, customer, and proprietary operational data, **Business-Suite** enforces defense-in-depth across identity, tenant isolation, transport, storage, and operations.

## 2. Authentication & Identity

- **HttpOnly Cookie Strategy:** Access and refresh tokens are issued in `HttpOnly`, `Secure` (enforced in staging/production, and enforced in **all** environments when `COOKIE_SAMESITE="none"`), and `SameSite` cookies (`bs_access_token`, `bs_refresh_token`) paired with Redis refresh-token rotation and revocation tracking.
- **CSRF Protection:** State-changing requests (`POST`, `PUT`, `PATCH`, `DELETE`) using cookie authentication enforce matching double-submit CSRF tokens (`bs_csrf_token` cookie + `X-CSRF-Token` header), validated via constant-time comparison (`verify_csrf_double_submit` / `require_csrf_protection` FastAPI dependency).
- **Password Security:** Argon2id password hashing (`argon2-cffi`) with configurable password minimum length (`PASSWORD_MIN_LENGTH`, default `12`), generic login failure responses, and Redis-backed per-IP+email login rate limiting.
- **MFA & Enterprise SSO:** TOTP-based multi-factor authentication and extensible SAML 2.0 / OIDC SSO integration for enterprise tenants.
- **Service & API Keys:** Scoped, revocable API credentials for integrations with per-key rate limits.

## 3. Authorization (RBAC)

- **Tenant-Scoped RBAC:** Permissions follow a `<module>:<resource>:<action>` convention (e.g., `sales:invoice:approve`, `hrms:payroll:read`).
- **Default Deny:** All endpoints require explicit authentication and permission checks unless explicitly marked public (e.g., health check, login).
- **Record-Level & Scope Controls:** Support organization-wide, department/branch-scoped, or owner-only access rules where required (e.g., sales reps viewing only assigned leads).

## 4. Tenant Data Isolation

- **Trusted Identity Only (No Header Trust):** A raw `X-Tenant-ID` request header never establishes trusted tenant identity or database authorization. Tenant identity is derived strictly from the authenticated `auth_sessions.active_organization_id` record, validated against active `(user_id, tenant_id)` organization membership, and mismatched `X-Tenant-ID` headers are rejected with HTTP `403`. Request correlation (`X-Request-ID`) remains strictly separate from authorization context (`tenant_id_ctx`).
- **PostgreSQL 3-Role Privilege Separation:** Database initialization uses a bootstrap admin (`POSTGRES_USER`), Alembic migrations run as `db_migrator` (`NOSUPERUSER`, `NOBYPASSRLS`, table owner), and FastAPI/Celery run as `app_runtime` (`NOSUPERUSER`, `NOBYPASSRLS`, non-owner DML-only).
- **Application Layer:** Mandatory tenant context dependency injected into every service call.
- **Database Layer:** PostgreSQL `FORCE ROW LEVEL SECURITY` policies enforce `tenant_id = current_app_tenant_id()` (which returns `NULL` via `NULLIF(..., '')` when unset/blank, failing closed with zero rows).
- **Storage & Cache:** Strict tenant prefixing on all Redis keys and S3/MinIO object paths; short-lived pre-signed URLs for file downloads.

## 5. Data Protection & Secrets Management

- **In Transit:** TLS 1.2+ enforced at Nginx / AWS ALB for all external traffic and internal service-to-database connections where supported.
- **At Rest:** Database volume encryption, S3/MinIO server-side encryption, and envelope encryption for sensitive tenant secrets (e.g., third-party API credentials).
- **Zero Secrets in Source Control:** `.env` files, private keys, certificates, and credentials are strictly excluded via `.gitignore` and injected via environment variables or secret managers (AWS Secrets Manager / KMS).

## 6. Auditability & Input Safety

- **Immutable Audit Logs:** Track who performed what action, on which entity, in which tenant, when, from what IP/user-agent, and redacted metadata (`sanitize_metadata`). Database privileges (`REVOKE UPDATE, DELETE, TRUNCATE` from `app_runtime`) and trigger `trg_audit_logs_immutable` keep `audit_logs` strictly append-only.
- **Input Validation:** Strict `Pydantic v2` schema validation on all API inputs; parameterized SQLAlchemy 2.0 queries to prevent SQL injection; strict XSS/CSRF protections on the Next.js frontend.
- **AI Security:** Tenant-isolated retrieval context, prompt-injection safeguards, PII redaction options for external LLM providers, and support for private/on-premise LLMs.
