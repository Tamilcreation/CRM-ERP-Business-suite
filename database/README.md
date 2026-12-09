# Database Assets

Database design, schema definitions, seed data, and entity-relationship diagrams for **Business-Suite** (PostgreSQL + Redis + S3-compatible storage).

## Folder Structure

- `schemas/` — Reference SQL DDL, extensions, and tenant isolation policies (e.g., Row-Level Security).
- `seeds/` — Reference data, default roles/permissions, chart of accounts templates, and industry presets.
- `migrations/` — Cross-environment database migration notes and verification scripts.
- `diagrams/` — ERDs, domain data models, and schema relationship diagrams.
- `documentation/` — Data dictionary, indexing strategy, and partitioning notes.
