# Security Architecture

## 1. Security Objectives

As an enterprise ERP + CRM handling financial, HR, customer, and proprietary operational data, **Business-Suite** enforces defense-in-depth across identity, tenant isolation, transport, storage, and operations.

## 2. Authentication & Identity

- **Token & Session Management:** Short-lived signed access tokens paired with secure refresh token rotation and revocation tracking in Redis.
- **Password Security:** Strong adaptive password hashing (Argon2id / bcrypt) with configurable password complexity and lockout policies.
- **MFA & Enterprise SSO:** TOTP-based multi-factor authentication and extensible SAML 2.0 / OIDC SSO integration for enterprise tenants.
- **Service & API Keys:** Scoped, revocable API credentials for integrations with per-key rate limits.

## 3. Authorization (RBAC)

- **Tenant-Scoped RBAC:** Permissions follow a `<module>:<resource>:<action>` convention (e.g., `sales:invoice:approve`, `hrms:payroll:read`).
- **Default Deny:** All endpoints require explicit authentication and permission checks unless explicitly marked public (e.g., health check, login).
- **Record-Level & Scope Controls:** Support organization-wide, department/branch-scoped, or owner-only access rules where required (e.g., sales reps viewing only assigned leads).

## 4. Tenant Data Isolation

- **Application Layer:** Mandatory tenant context dependency injected into every service call.
- **Database Layer:** PostgreSQL Row-Level Security (RLS) policies enforce `tenant_id = current_setting('app.current_tenant_id')::uuid` as a secondary safety net.
- **Storage & Cache:** Strict tenant prefixing on all Redis keys and S3/MinIO object paths; short-lived pre-signed URLs for file downloads.

## 5. Data Protection & Secrets Management

- **In Transit:** TLS 1.2+ enforced at Nginx / AWS ALB for all external traffic and internal service-to-database connections where supported.
- **At Rest:** Database volume encryption, S3/MinIO server-side encryption, and envelope encryption for sensitive tenant secrets (e.g., third-party API credentials).
- **Zero Secrets in Source Control:** `.env` files, private keys, certificates, and credentials are strictly excluded via `.gitignore` and injected via environment variables or secret managers (AWS Secrets Manager / KMS).

## 6. Auditability & Input Safety

- **Immutable Audit Logs:** Track who performed what action, on which entity, in which tenant, when, from what IP/user-agent, and before/after diffs for sensitive financial and permission changes.
- **Input Validation:** Strict `Pydantic v2` schema validation on all API inputs; parameterized SQLAlchemy 2.0 queries to prevent SQL injection; strict XSS/CSRF protections on the Next.js frontend.
- **AI Security:** Tenant-isolated retrieval context, prompt-injection safeguards, PII redaction options for external LLM providers, and support for private/on-premise LLMs.
