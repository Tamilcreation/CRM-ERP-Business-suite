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
Incoming Request (Subdomain / Custom Domain / X-Tenant-ID / JWT Claim)
        │
        ▼
[ Tenant Resolution Middleware ]
  - Resolves organization from host or auth token
  - Validates tenant status (active, suspended, trial)
        │
        ▼
[ Request Context Binding ]
  - Binds tenant_id + user_id + permissions into request-scoped context
  - Sets PostgreSQL session context (e.g., SET LOCAL app.current_tenant_id = ...)
        │
        ▼
[ Module Service & ORM Layer ]
  - Enforces tenant_id filtering on every query and mutation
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
