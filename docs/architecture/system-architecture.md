# System Architecture

## 1. Architectural Style: Modular Monolith

**Business-Suite** adopts a **Modular Monolith** architecture for its initial and medium-term lifecycle. Rather than prematurely distributing domains across microservices, all core ERP and CRM domains live within a single versioned backend deployable (`backend/app/modules/`), while enforcing strict logical and structural boundaries between modules.

### Why Modular Monolith?

- **Deployment Simplicity:** Critical for supporting both **Cloud SaaS** and **On-Premise** customer installations with a single cohesive artifact set.
- **Transactional Integrity:** Cross-module business flows (e.g., Sales Order -> Inventory Reservation -> Accounting Journal Entry) can use ACID transactions when required without distributed two-phase commit complexity.
- **Future Microservice Readiness:** Because modules interact strictly through defined service contracts and internal events, high-load domains (e.g., `ai`, `analytics`, `workers`) can be extracted into standalone services later without rewriting core business logic.

## 2. High-Level System Topology

```text
[ Web Client (Next.js) ]   [ Mobile Client (Flutter) ]   [ External Webhooks / APIs ]
           \                           |                           /
            +--------------------------+--------------------------+
                                       |
                           [ Reverse Proxy (Nginx / ALB) ]
                                       |
               +-----------------------+-----------------------+
               |                                               |
  [ FastAPI Application Tier ]                    [ Background Workers ]
  (Modular Monolith: /api/v1/*)                   (Async Jobs / AI / Reports)
               |                                               |
               +-----------------------+-----------------------+
                                       |
        +------------------------------+------------------------------+
        |                              |                              |
  [ PostgreSQL ]                   [ Redis ]              [ S3 / MinIO Storage ]
 (Primary Relational DB)      (Cache / Queues / Locks)   (Documents / Attachments)
```

## 3. Core Architectural Principles

1. **Modular Monolith First:** Each business capability (`crm`, `sales`, `inventory`, `procurement`, `finance`, `accounting`, `hrms`, `manufacturing`, `projects`, `analytics`, `ai`) resides in an isolated module package with its own routers, schemas, services, and models.
2. **API-First Development:** All client and third-party interactions go through versioned REST APIs (`/api/v1`) documented via OpenAPI. Backend contracts are defined in `Pydantic v2` and mirrored as `TypeScript` types in the frontend.
3. **Multi-Tenancy by Design:** Tenant identity (`tenant_id` / `organization_id`) is resolved on every request and propagated through application context, background jobs, cache keys, and storage paths.
4. **Tenant-Level Data Isolation:** Isolation is enforced across middleware, ORM query scoping, and database constraints/policies.
5. **RBAC Authorization:** Every endpoint and business action validates both authentication identity and tenant-scoped permissions.
6. **Module Independence:**
   - Modules must not directly import another module's internal ORM models or perform cross-module raw SQL joins.
   - Cross-module reads/writes happen through public module service interfaces or asynchronous domain events.
7. **Shared Reusable UI Components:** Frontend modules share a central component library (`frontend/components/`) built on Tailwind CSS and shadcn/ui to maintain consistent UX across ERP and CRM workflows.
8. **Consistent API Conventions:** Standardized pagination, sorting, filtering, HTTP status codes, and structured error payloads across all modules.
9. **Dual Deployment Parity:** Core application code avoids cloud-vendor lock-in by programming against standard interfaces (PostgreSQL, Redis, S3 API) so Cloud SaaS and On-Premise run identically.
10. **Generic Core + Industry Extensions:** Core domain entities support extensible custom fields, configurable workflows, and industry extension hooks without forking core code.

## 4. Internal Module Layering

Each module under `backend/app/modules/<module_name>/` follows a clean layered structure:

- **API / Router Layer:** HTTP request parsing, Pydantic validation, dependency injection, permission checks.
- **Service / Domain Layer:** Business rules, state transitions, orchestration, and tenant-scoped operations.
- **Repository / Data Access Layer:** SQLAlchemy 2.0 queries strictly scoped to the active tenant.
- **Schemas / DTOs:** Input and output contracts decoupled from persistence models.
- **Events / Integrations:** Domain events emitted for audit logging, analytics, notifications, and AI indexing.

## 5. Phase 1 Core Platform Modules (Implemented)

Five platform foundation modules are active under `backend/app/modules/` and wired to `frontend/app/`:

- `organizations`: `organizations`, `organization_settings`, and `branches` with tenant lifecycle states (`active`, `suspended`, `archived`) and PostgreSQL `FORCE ROW LEVEL SECURITY`.
- `users`: Global `users` + `user_profiles` separated from tenant-scoped `organization_memberships` and SHA-256 token `organization_invitations`.
- `authentication`: Argon2id hashing, `HttpOnly` JWT access/refresh cookies, double-submit CSRF validation, refresh JTI rotation + reuse family revocation (`auth_sessions`), Redis login rate limiting, and session management endpoints.
- `rbac`: Canonical `<module>:<resource>:<action>` permissions, tenant-scoped `roles`, `role_permissions`, `membership_role_assignments`, and centralized `require_permission(...)` dependencies.
- `audit`: Append-only `audit_logs` protected by `REVOKE UPDATE, DELETE, TRUNCATE` (`app_runtime`), trigger `trg_audit_logs_immutable`, and metadata redaction.
