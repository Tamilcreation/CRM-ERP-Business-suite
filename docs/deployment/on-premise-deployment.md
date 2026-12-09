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

1. **Configure Environment:** Copy `.env.example` to `.env` and populate site-specific secrets, database credentials, MinIO keys, domain name, and license/tenant settings.
2. **Start Core Services:** Launch `postgres`, `redis`, `minio`, `backend`, `workers`, `frontend`, and `nginx` via `infrastructure/on-premise/` Compose manifests.
3. **Initialize Database & Seeds:** Execute Alembic migrations and idempotent initial seed scripts to create the primary organization and admin account.
4. **Verify Health:** Confirm Nginx TLS routing, API `/health` endpoints, MinIO bucket connectivity, and scheduled backup jobs.

## 5. Backup, Upgrades & Operations

- **Backups:** Schedule automated `pg_dump` / physical PostgreSQL snapshots, MinIO bucket mirroring, and encrypted off-site archival.
- **Upgrades:** Pull (or load offline tarballs for) versioned release images, back up PostgreSQL before upgrading, run Alembic migrations, and restart services cleanly.
- **Monitoring:** Export Prometheus/OpenTelemetry metrics and structured JSON logs into the customer's existing SIEM or monitoring stack (`infrastructure/monitoring/`).
