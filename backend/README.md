# Backend Application

Planned Python + FastAPI modular monolith for **Business-Suite**.

> **Status:** Scaffolding only — application code has not been generated yet.

## Planned Stack

- **Runtime & Framework:** Python + FastAPI
- **ORM & Validation:** SQLAlchemy 2.0 + Pydantic v2
- **Migrations:** Alembic

## Folder Structure

- `app/core/` — Application configuration, security/RBAC, tenant context, logging, and database engine setup.
- `app/common/` — Shared base classes, pagination, exceptions, audit trails, and cross-cutting utilities.
- `app/api/` — Versioned API routers (`/api/v1`) aggregating module endpoints.
- `app/modules/` — Independent domain modules (`authentication`, `organizations`, `users`, `crm`, `sales`, `inventory`, `procurement`, `finance`, `accounting`, `hrms`, `manufacturing`, `projects`, `analytics`, `ai`).
- `app/integrations/` — External service adapters (LLM providers, email/SMS, payment gateways, webhooks, object storage).
- `app/workers/` — Background job definitions, scheduled tasks, and async event consumers.
- `migrations/` — Alembic migration environment and versioned schema revisions.
- `tests/` — Unit, integration, and multi-tenant isolation test suites.
