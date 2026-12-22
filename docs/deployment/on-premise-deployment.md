# On-Premise Deployment Guide

## 1. Overview

The **On-Premise** deployment model enables enterprise and regulated customers to run **Business-Suite** inside their own data centers, private clouds, or air-gapped networks using **Docker**, **Docker Compose**, and **Nginx**.

## 2. Component Parity with Cloud SaaS

| Capability | Cloud SaaS (AWS) | On-Premise |
| :--- | :--- | :--- |
| **Ingress / TLS** | AWS ALB + WAF | Nginx reverse proxy with customer TLS certs |
| **Compute** | ECS / EKS containers | Docker / Docker Compose (or customer Kubernetes) |
| **Relational DB** | Amazon RDS PostgreSQL | Self-hosted PostgreSQL container or customer PG cluster |
| **Cache / Queue** | Amazon ElastiCache | Self-hosted Redis container |
| **Object Storage** | Amazon S3 | **MinIO** (S3-compatible API) |
| **AI / LLM** | Cloud or VPC LLM endpoints | Customer-approved LLM API or local/private LLM server |

## 3. Prerequisites

- Linux host(s) (Ubuntu LTS / RHEL) with Docker Engine and Docker Compose v2+.
- Persistent storage volumes for PostgreSQL data, MinIO object buckets, Redis persistence (if enabled), and logs.
- Valid TLS certificates for Nginx (internal PKI or public CA).
- Optional outbound network access (not required for air-gapped bundles using pre-exported container images).

## 4. Deployment Workflow

1. **Configure Environment:** Copy `.env.example` to `.env` and populate separate passwords for `POSTGRES_PASSWORD` (bootstrap admin), `MIGRATION_DB_PASSWORD` (`db_migrator`), and `APP_DB_PASSWORD` (`app_runtime`), plus MinIO keys, domain name, and `COOKIE_SECURE=true` (when TLS is enabled).
2. **Start Core Services:** Launch `postgres` (`pgvector/pgvector:pg16`), `redis`, `minio`, `backend`, `worker` (Celery), and `frontend` via root `docker-compose.yml` (add `--profile proxy` to launch Nginx with `infrastructure/nginx/default.conf`, which routes `/api/v1/` to FastAPI and `/api/health` + `/` to Next.js; add TLS certificates and rate limiting before public exposure).
3. **Initialize Database & Seeds:** `001_init_roles.sh` + `001_extensions_and_roles.sql` initialize `pgcrypto`, `vector`, `db_migrator`, and `app_runtime`; run `alembic upgrade head` inside `backend/` (as `db_migrator`) to apply schema revisions. For Phase `3D-2a`, run `python -m app.scripts.backfill_inventory_gl_3d2a --catalog-only` followed by `python -m app.scripts.backfill_inventory_gl_3d2a --all-orgs` (or `--tenant-id <uuid>`) before enabling Inventory-to-GL on any organization. For Phase `3D-2b`, run `python -m app.scripts.backfill_ap_3d2b --catalog-only` followed by `python -m app.scripts.backfill_ap_3d2b --all-orgs` (or `--tenant-id <uuid>`) to seed AP permissions, `5650`, and reserved `2341`–`2343` COA accounts (collisions are reported without overwriting existing accounts).
4. **Verify Health:** Confirm Nginx routing, API `/api/v1/health/live` & `/api/v1/health/ready`, frontend `/api/health`, Celery `business_suite.system.ping`, and MinIO bucket connectivity. Note: Prometheus `/metrics` scraping in `infrastructure/monitoring/prometheus.yml` is pending Phase 1 instrumentation.

## 5. Backup, Upgrades & Operations

- **Backups:** Schedule automated `pg_dump` / physical PostgreSQL snapshots, MinIO bucket mirroring, and encrypted off-site archival.
- **Upgrades:** Pull (or load offline tarballs for) versioned release images, back up PostgreSQL before upgrading, run Alembic migrations, and restart services cleanly.
- **Monitoring:** Export Prometheus/OpenTelemetry metrics and structured JSON logs into the customer's existing SIEM or monitoring stack (`infrastructure/monitoring/`).
