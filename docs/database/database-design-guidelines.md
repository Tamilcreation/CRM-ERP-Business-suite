# Database Design Guidelines

## 1. Core Principles

- **Primary Engine:** PostgreSQL is the single source of truth for transactional ERP and CRM state.
- **Schema Governance:** All schema changes must be managed through **Alembic** migrations—never manual production DDL edits.
- **Multi-Tenant First:** Every tenant-owned table must include a `tenant_id` column (`UUID`, `NOT NULL`) and appropriate composite indexes.

## 2. Naming & Modeling Conventions

- **Tables:** `snake_case`, plural nouns (e.g., `organizations`, `sales_orders`, `journal_entries`).
- **Module Prefixing (where helpful for clarity):** Distinct business domain tables should be unambiguous across modules (e.g., `crm_leads`, `inv_warehouses`, `acc_ledger_entries`).
- **Primary Keys:** Use `UUID` (preferably UUIDv7 or time-ordered UUIDs for index locality) as primary keys across business entities.
- **Standard Audit Columns:** Every core business table should include:
  - `id` (`UUID`, PK)
  - `tenant_id` (`UUID`, FK -> `organizations.id`, indexed)
  - `created_at` (`TIMESTAMPTZ`, default UTC now)
  - `updated_at` (`TIMESTAMPTZ`, auto-updated)
  - `created_by` (`UUID`, nullable for system jobs)
  - `updated_by` (`UUID`, nullable)
  - `deleted_at` (`TIMESTAMPTZ`, nullable for soft-delete where business audit requires retention)

## 3. Financial & Numeric Precision

- **Monetary Values:** Never use floating-point types (`FLOAT`, `DOUBLE`). Always use `NUMERIC(18, 4)` (or higher precision where currency/unit pricing requires) paired with an explicit ISO 4217 currency code (`CHAR(3)`).
- **Quantities & Rates:** Use `NUMERIC` with explicit scale for inventory quantities, tax rates, and exchange rates.
- **Immutability for Posted Transactions:** Posted accounting journal entries and stock ledger movements must be append-only; corrections are recorded via reversing/adjustment entries, never silent updates or deletes.

## 4. Indexing, Performance & Extensibility

- **Tenant-Leading Composite Indexes:** Index `(tenant_id, <lookup_column>)` for high-frequency queries (e.g., `(tenant_id, status)`, `(tenant_id, created_at DESC)`).
- **Unique Constraints:** Scope business identifiers per tenant (e.g., `UNIQUE (tenant_id, invoice_number)` instead of global uniqueness).
- **Custom Fields:** Use a `custom_fields` `JSONB` column (with GIN indexing only where filtered) backed by tenant field metadata definitions for industry extensions.
- **Row-Level Security (RLS):** Define PostgreSQL RLS policies on tenant-scoped tables and verify isolation in automated tests.

## 5. Migrations & Seeding

- Migrations must be backward-compatible during rolling Cloud SaaS deployments (expand-and-contract pattern).
- Reference seeds (`database/seeds/`) must be idempotent so both fresh Cloud SaaS tenants and On-Premise installations initialize cleanly.
