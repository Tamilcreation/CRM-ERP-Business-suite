# Technology Stack

This document defines the planned technology stack for **Business-Suite**, selected for developer productivity, strong typing, enterprise reliability, and parity between Cloud SaaS and On-Premise deployments.

## 1. Frontend (Web)

| Technology | Purpose | Rationale |
| :--- | :--- | :--- |
| **Next.js** | Web application framework | App Router architecture, server/client rendering flexibility, structured routing. |
| **React** | UI library | Mature ecosystem for complex enterprise tables, forms, and dashboards. |
| **TypeScript** | Static typing | End-to-end type safety aligned with backend OpenAPI schemas. |
| **Tailwind CSS** | Utility-first styling | Rapid, consistent design system implementation with minimal CSS overhead. |
| **shadcn/ui** | UI component primitives | Accessible, customizable, code-owned components ideal for enterprise SaaS. |
| **TanStack Query** | Server state management | Caching, background refetching, optimistic updates, and paginated query management. |
| **Zustand** | Client UI state | Lightweight global state for workspace context, active tenant, filters, and layout state. |

## 2. Backend (API & Workers)

| Technology | Purpose | Rationale |
| :--- | :--- | :--- |
| **Python** | Primary backend language | Strong ecosystem for enterprise APIs, data processing, and AI/LLM workflows. |
| **FastAPI** | Web & API framework | High-performance async support, automatic OpenAPI generation, dependency injection. |
| **SQLAlchemy 2.0 (`psycopg` v3)** | ORM & async query layer | Modern typed async/sync ORM (`postgresql+psycopg://`) with explicit session and transaction control. |
| **Pydantic v2 & pydantic-settings** | Data validation & config | High-speed schema validation, strict API contracts, and fail-fast environment settings. |
| **Alembic** | Database migrations | Deterministic, version-controlled schema migrations managed in `backend/migrations/`. |
| **Celery + Redis** | Background workers & broker | Distributed async job execution for reports, notifications, OCR, and AI workflows. |

## 3. Database & Storage

| Technology | Purpose | Rationale |
| :--- | :--- | :--- |
| **PostgreSQL + pgvector** | Primary relational & vector DB | ACID compliance, JSONB for extensible fields, Row-Level Security (RLS), and tenant-isolated embeddings via `pgvector`. |
| **Redis** | Caching, sessions, task queues | Low-latency tenant config caching, rate limiting, distributed locks, and worker brokering. |
| **S3-compatible storage / MinIO** | Object & document storage | Unified S3 API for invoices, attachments, exports, and backups across AWS S3 and on-premise MinIO. |

## 4. AI & Intelligent Workflows

| Capability | Purpose |
| :--- | :--- |
| **LLM Provider Integrations** | Provider-agnostic adapters supporting cloud LLMs and private/on-premise models for enterprise data residency. |
| **AI Agent Workflows** | Context-aware assistants for lead scoring, invoice matching, anomaly detection, and workflow automation. |
| **Document Processing** | Automated OCR/extraction for vendor bills, purchase orders, receipts, and employee onboarding documents. |
| **Business Intelligence** | Natural-language querying, executive summaries, forecasting, and cross-module KPI synthesis. |

## 5. Mobile

| Technology | Purpose | Rationale |
| :--- | :--- | :--- |
| **Flutter** | Cross-platform mobile UI | Single codebase delivering native performance on iOS and Android for field sales, approvals, and inventory. |
| **Dart** | Mobile application language | Strongly typed language well suited to offline-capable enterprise mobile clients. |

## 6. Infrastructure & DevOps

| Technology | Purpose | Rationale |
| :--- | :--- | :--- |
| **Docker** | Containerization | Consistent, reproducible runtime environments across local dev, Cloud SaaS, and On-Premise. |
| **Docker Compose** | Local & single-node orchestration | Turnkey multi-container orchestration for local development and SMB on-premise deployments. |
| **AWS** | Cloud SaaS hosting | Managed services (ECS/EKS, RDS PostgreSQL, ElastiCache Redis, S3, CloudFront/ALB) for high availability. |
| **GitHub Actions** | CI/CD automation | Automated testing, security checks, container image builds, and release pipelines. |
| **Nginx** | Reverse proxy & ingress | TLS termination, routing between frontend and backend, compression, and request rate limiting. |
