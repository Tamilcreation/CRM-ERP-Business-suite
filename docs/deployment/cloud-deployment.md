# Cloud Deployment Guide (AWS SaaS)

## 1. Overview

The **Cloud SaaS** deployment model hosts **Business-Suite** on **AWS** for multi-tenant SMB and Enterprise customers with automated scaling, high availability, and managed infrastructure.

## 2. Reference AWS Architecture

- **Edge & Ingress:** Route 53 + CloudFront / AWS Application Load Balancer (ALB) with ACM-managed TLS certificates and WAF, fronting Nginx / application services.
- **Frontend Tier:** Containerized Next.js application running on **AWS ECS (Fargate)** or EKS behind the ALB.
- **Backend & Workers Tier:** Containerized FastAPI API containers and async background worker containers running on **AWS ECS (Fargate)** / EKS with auto-scaling policies.
- **Database:** **Amazon RDS for PostgreSQL** (Multi-AZ) with automated backups, point-in-time recovery, and KMS encryption at rest.
- **Cache & Queues:** **Amazon ElastiCache for Redis** (replication group with TLS/auth).
- **Object Storage:** **Amazon S3** with bucket encryption, versioning, lifecycle rules, and tenant-prefixed object keys.
- **Secrets & Observability:** AWS Secrets Manager / Parameter Store, CloudWatch Logs/Metrics, OpenTelemetry tracing, and centralized alerting.

## 3. Deployment Pipeline

1. **Build & Scan:** GitHub Actions builds immutable Docker images from `infrastructure/docker/backend.Dockerfile` and `infrastructure/docker/frontend.Dockerfile`, runs tests and vulnerability scans, and pushes tagged images to Amazon ECR.
2. **Database Bootstrap & Migration:** Provision `pgcrypto`, `pgvector`, `db_migrator`, and `app_runtime` on RDS via `database/schemas/001_extensions_and_roles.sql` (assigning passwords via AWS Secrets Manager), then run `alembic upgrade head` (from `backend/` using `MIGRATION_DATABASE_URL` as `db_migrator`) before rolling new `app_runtime` containers. For Phase `3D-2a`, run `python -m app.scripts.backfill_inventory_gl_3d2a --catalog-only` followed by `python -m app.scripts.backfill_inventory_gl_3d2a --all-orgs` (or `--tenant-id <uuid>`) before enabling Inventory-to-GL on any organization. For Phase `3D-2b`, run `python -m app.scripts.backfill_ap_3d2b --catalog-only` followed by `python -m app.scripts.backfill_ap_3d2b --all-orgs` (or `--tenant-id <uuid>`) to seed AP permissions, `5650`, and reserved `2341`–`2343` COA accounts (collisions are reported without overwriting existing accounts).
3. **Rolling / Blue-Green Rollout:** Deploy updated ECS/EKS services (`frontend`, `backend`, `worker`) with health checks (`/api/v1/health/live`, `/api/v1/health/ready`, and frontend `/api/health`). Prometheus `/metrics` scraping (`infrastructure/monitoring/prometheus.yml`) is pending Phase 1 observability instrumentation.

## 4. Multi-Region & Enterprise Isolation Options

- **Standard SaaS:** Multi-tenant shared cluster with PostgreSQL RLS and tenant-scoped S3/Redis prefixes.
- **Dedicated Enterprise SaaS:** Isolated AWS account / VPC or dedicated RDS database instance using the exact same container images and configuration flags.
