# On-Premise Infrastructure

This directory supports self-hosted and air-gapped enterprise deployments using Docker Compose, Nginx, PostgreSQL (`pgvector`), Redis, and MinIO.

1. Copy `.env.example` from the repository root to `.env` and set customer-specific credentials.
2. Mount TLS certificates into Nginx and enable HTTPS termination before production traffic.
3. Execute `database/schemas/001_extensions_and_roles.sql` during initial PostgreSQL provisioning, then run `alembic upgrade head`.
