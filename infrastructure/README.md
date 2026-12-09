# Infrastructure & Deployment

Deployment configurations and observability setup supporting both **Cloud SaaS (AWS)** and **On-Premise** customer environments.

## Folder Structure

- `docker/` — Dockerfiles and Docker Compose configurations for local and containerized deployments.
- `cloud/` — AWS infrastructure definitions (IaC, ECS/EKS, RDS, ElastiCache, S3, networking).
- `on-premise/` — Self-hosted deployment bundles, offline/air-gapped installation manifests, and MinIO configurations.
- `nginx/` — Reverse proxy, TLS termination, rate limiting, and routing configurations.
- `monitoring/` — Metrics, logging, tracing, alerting rules, and health dashboards.
