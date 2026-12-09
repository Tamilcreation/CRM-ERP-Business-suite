# Multi-Tenant Architecture

## 1. Overview

**Business-Suite** is built from the ground up to serve multiple organizations (tenants) safely, supporting both **SMB** customers on shared SaaS infrastructure and **Enterprise** customers requiring dedicated deployments or strict logical isolation.

## 2. Tenancy Model

### Default Strategy: Shared Database, Shared Schema with Strict Tenant Isolation

- All tenant-owned tables include a non-null `tenant_id` (referencing `organizations.id`) indexed as part of primary query paths.
- **PostgreSQL Row-Level Security (RLS)** acts as a defense-in-depth guardrail ensuring queries cannot read or mutate rows outside the active `tenant_id` session variable.
- **Enterprise Dedicated Option:** The same codebase supports deploying a single-tenant dedicated database or dedicated On-Premise instance for regulated enterprise customers without altering application logic.

## 3. Tenant Resolution Flow

```text
Incoming Request (HttpOnly bs_access_token Cookie + Optional X-Tenant-ID Sanity Check)
        │
        ▼
[ Authentication & Membership Verification (require_active_organization) ]
  - Verifies JWT access token and active auth_sessions row
  - Resolves session.active_tenant_id (never trusts raw X-Tenant-ID alone)
  - Rejects any mismatched X-Tenant-ID header with HTTP 403
  - Verifies active (user_id, tenant_id) membership and active organization status
        │
        ▼
[ Request & Database Context Binding ]
  - Binds verified tenant_id, user_id, membership_id, and effective permissions
  - Sets PostgreSQL transaction-local context (SET LOCAL app.current_tenant_id = ...)
        │
        ▼
[ Module Service, ORM & PostgreSQL RLS Layer ]
  - Enforces tenant_id filtering in services and FORCE ROW LEVEL SECURITY in PostgreSQL
```

## 4. Cross-Cutting Tenant Isolation Rules

1. **Authentication vs. Membership:** A user identity may belong to one or more organizations; active authorization is always evaluated against the `(user_id, tenant_id)` membership and its assigned roles.
2. **Database Queries:** No ORM query on tenant-scoped entities may execute without an active tenant context (except explicitly marked platform-admin operations with audit logging).
3. **Caching (Redis):** All cache keys must be prefixed with `tenant:{tenant_id}:...` to eliminate cross-tenant cache leakage.
4. **Object Storage (S3 / MinIO):** All uploaded files must be partitioned under `tenants/{tenant_id}/{module}/{resource_id}/...` with pre-signed URLs validated against user permissions.
5. **Background Workers:** Every queued job payload must carry `tenant_id` and `actor_id` so async processing restores the exact tenant context before touching data.
6. **AI & Vector Indexing:** Document embeddings, prompt context, and BI queries must be strictly partitioned by `tenant_id` so one tenant's data never influences another tenant's AI responses.

## 5. Extensibility for Multi-Industry Support

To serve multiple industries from a unified multi-tenant core:

- **Tenant Configuration & Feature Flags:** Organizations enable only the modules and capabilities licensed to their plan or industry profile.
- **Custom Fields (JSONB + Metadata Registry):** Tenants can extend core entities (e.g., Leads, Products, Employees) with typed custom attributes without schema forks.
- **Industry Extension Packs:** Optional workflows, chart-of-accounts templates, and compliance rules are activated per tenant via configuration and module hooks.
