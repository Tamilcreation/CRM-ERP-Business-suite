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

1. **Build & Scan:** GitHub Actions builds immutable Docker images for `frontend`, `backend`, and `workers`, runs tests and vulnerability scans, and pushes tagged images to Amazon ECR.
2. **Schema Migration:** Run `alembic upgrade head` via a controlled one-off migration task before rolling new backend containers (using backward-compatible expand/contract migrations).
3. **Rolling / Blue-Green Rollout:** Deploy updated ECS/EKS services with health checks (`/health/live`, `/health/ready`) and automatic rollback on failure.

## 4. Multi-Region & Enterprise Isolation Options

- **Standard SaaS:** Multi-tenant shared cluster with PostgreSQL RLS and tenant-scoped S3/Redis prefixes.
- **Dedicated Enterprise SaaS:** Isolated AWS account / VPC or dedicated RDS database instance using the exact same container images and configuration flags.
