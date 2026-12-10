# Business-Suite (Enterprise ERP + CRM Platform)

> **Note:** `Business-Suite` is the temporary working project name. **Phase 1 Core Platform** is implemented on top of the verified Phase 0 foundation (Next.js + FastAPI + SQLAlchemy 2.x + Alembic + Celery/Redis + PostgreSQL/`pgvector` + Docker/CI), providing Multi-Tenant Organizations, Global Users & Invitations, Argon2id/Cookie/CSRF Authentication, Tenant-Scoped RBAC, and Immutable Audit Logs. Business domain modules (CRM, ERP) will be built in Phases 2–5.

## Overview

**Business-Suite** is an integrated, multi-tenant **Enterprise Resource Planning (ERP) + Customer Relationship Management (CRM)** platform built for **SMB** and **Enterprise** organizations across multiple industries. It combines a generic, extensible business core with industry-specific extensions and supports both **Cloud SaaS** and **On-Premise** deployment models.

## Core Modules

- **Foundation & Platform:** Authentication, Organizations (Tenants), Users, RBAC, Administration
- **Customer & Revenue:** CRM, Sales, Analytics
- **Operations & Supply Chain:** Inventory, Procurement, Manufacturing, Projects
- **Finance & People:** Finance, Accounting, HRMS
- **Intelligence:** AI Assistant (LLM workflows, document processing, business intelligence)

## Architectural Principles

1. **Start with a Modular Monolith:** Single deployable backend with strict internal module boundaries to minimize operational overhead early while preserving clear service extraction seams.
2. **API-First Development:** Define versioned OpenAPI contracts and typed schemas (`Pydantic v2` + `TypeScript`) before implementing UI or client integrations.
3. **Support Multi-Tenancy:** Every business entity, workflow, and configuration is tenant-aware from day one.
4. **Enforce Tenant-Level Data Isolation:** Strict tenant scoping at the API middleware, application query, and PostgreSQL database layers.
5. **Use RBAC for Authorization:** Fine-grained, tenant-scoped Role-Based Access Control across modules, actions, and records.
6. **Keep Business Modules Independent:** Modules communicate via explicit internal service interfaces or domain events rather than cross-module database table joins.
7. **Use Shared Reusable UI Components:** Standardize screens and workflows on a unified design system (`Tailwind CSS` + `shadcn/ui`).
8. **Follow Consistent API Conventions:** Uniform RESTful routing, pagination, filtering, error envelopes, and idempotency semantics.
9. **Support Cloud and On-Premise Deployment:** Containerized runtime (`Docker` / `Docker Compose`) with storage and infrastructure abstractions (`AWS` for SaaS, self-hosted / `MinIO` for On-Premise).
10. **Design for Future Scalability:** Stateless application tier, async background workers, read/write separation readiness, and clean module boundaries for future microservice extraction.

## Planned Technology Stack

| Layer | Technologies |
| :--- | :--- |
| **Frontend** | Next.js, React, TypeScript, Tailwind CSS, shadcn/ui, TanStack Query, Zustand |
| **Backend** | Python, FastAPI, SQLAlchemy 2.0, Pydantic v2, Alembic |
| **Database & Storage** | PostgreSQL, Redis, S3-compatible storage / MinIO |
| **AI & Automation** | LLM provider integrations, AI agent workflows, Document processing, Business intelligence |
| **Mobile** | Flutter, Dart |
| **Infrastructure** | Docker, Docker Compose, AWS, GitHub Actions, Nginx |

## Repository Structure

```text
Business-Suite/
├── design/           # Design system, wireframes, screen specs, assets, prototypes
├── frontend/         # Next.js + React + TypeScript web client
├── backend/          # Python + FastAPI modular monolith API & workers
├── database/         # Reference schemas, seeds, ERDs, and database docs
├── infrastructure/   # Docker, AWS cloud, on-premise, Nginx, and monitoring configs
├── docs/             # Architecture, requirements, security, database, and deployment docs
├── scripts/          # Setup, seeding, linting, and release utility scripts
├── tests/            # Cross-cutting end-to-end and system test suites
└── .github/          # CI/CD workflows
```

## Documentation Index

- [System Architecture](docs/architecture/system-architecture.md)
- [Technology Stack](docs/architecture/technology-stack.md)
- [Multi-Tenant Architecture](docs/architecture/multi-tenant-architecture.md)
- [Phase 1 Core Platform Modules](docs/modules/phase1-core-platform.md)
- [Phase 1 API Reference](docs/api/phase1-api.md)
- [Phase 1 Database ERD](docs/database/phase1-erd.md)
- [Product Requirements](docs/requirements/product-requirements.md)
- [Module Roadmap](docs/requirements/module-roadmap.md)
- [Security Architecture](docs/security/security-architecture.md)
- [Database Design Guidelines](docs/database/database-design-guidelines.md)
- [Development Workflow](docs/development/development-workflow.md)
- [Cloud Deployment](docs/deployment/cloud-deployment.md)
- [On-Premise Deployment](docs/deployment/on-premise-deployment.md)

## Quick Start (Local Development)

### Windows (PowerShell, PostgreSQL 16 & Redis installed locally)

On Windows with Python 3.12+, `psycopg` async requires `WindowsSelectorEventLoopPolicy` instead of the default `ProactorEventLoop`, so start the API with `python run_server.py` rather than plain `uvicorn`.

```powershell
# 1. Copy environment template and fill in PostgreSQL, Redis, and JWT secrets
Copy-Item .env.example .env

# 2. Backend virtual environment, dependencies, migrations, and API server
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
alembic upgrade head   # Uses MIGRATION_DATABASE_URL / db_migrator
python run_server.py   # Uses DATABASE_URL / app_runtime (http://127.0.0.1:8000)
```

In a second PowerShell window, start the frontend:

```powershell
cd frontend
npm install
npm run dev            # http://localhost:3000
```

### Linux / macOS (or Docker Compose Backing Services)

1. **Environment:** Copy `.env.example` to `.env` and populate separate passwords for `POSTGRES_PASSWORD` (bootstrap admin), `MIGRATION_DB_PASSWORD` (`db_migrator`), `APP_DB_PASSWORD` (`app_runtime`), Redis, and MinIO.
2. **Backing Services (Docker):**
   ```bash
   docker compose up -d postgres redis minio
   ```
3. **Backend API & Tests (`backend/`):**
   ```bash
   cd backend
   python -m venv .venv
   source .venv/bin/activate
   pip install -e ".[dev]"
   alembic upgrade head   # Uses MIGRATION_DATABASE_URL / db_migrator
   python run_server.py   # Uses DATABASE_URL / app_runtime
   ```
4. **Celery Worker (`backend/`):**
   ```bash
   celery -A app.core.celery_app:celery_app worker --loglevel=info
   ```
5. **Frontend Web (`frontend/`):**
   ```bash
   cd frontend
   npm install
   npm run dev
   ```
