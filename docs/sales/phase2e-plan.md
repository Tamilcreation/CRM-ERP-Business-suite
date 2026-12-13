# Phase 2 — Sub-Phase 2E Implementation Plan: Sales (Catalog, Pricing, Quotes & Orders)

> **Status:** Approved with Final Amendments A–I (Backend implementation authorized; no application code, migrations, or RLS policies modified in this docs step).
>
> **Baseline:** `6708ca4` on `main`, with [all three CI jobs green](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/49109594534) and Alembic head `20261211_0013`.
>
> **Dependencies:** [Module Roadmap](../requirements/module-roadmap.md), [Product Requirements](../requirements/product-requirements.md), [System Architecture](../architecture/system-architecture.md), [Database Design Guidelines](../database/database-design-guidelines.md), [Security Architecture](../security/security-architecture.md), [Tenant-Safe Schema Pattern](../tenant-safe-schema-pattern.md), [2B Plan §9.2](../crm/phase2b-plan.md#92-recommended-deferrals-do-not-build-in-2b), [2C Plan](../crm/phase2c-plan.md), and [2D Plan](../crm/phase2d-plan.md).

---

## 1. Scope & Deferrals

Sub-Phase 2E completes the **Sales** track of Phase 2 (*Revenue & Customer Operations*) inside the modular monolith (`backend/app/modules/sales/` and `frontend/app/(dashboard)/sales/`), connecting CRM Deals, Accounts, and Contacts (2A–2D) to commercial quoting, order capture, and clean Phase 3 Inventory & Finance handoffs.

### 1.1 In Scope for 2E

1. **Product & Service Catalog (`sales_products`):** Tenant-scoped sellable catalog (SKU, name, description, `good` | `service` type, unit of measure, default unit price, ISO 4217 currency, active status).
2. **Price Books & Customer Pricing (`sales_price_books`, `sales_price_book_entries`):** Organization default price books (without expiry windows), customer-specific price books (`crm_accounts` link, at most one active book per `(tenant_id, account_id, currency)`), quantity-break tiers (`min_quantity`), discount bounds (`max_discount_pct`), and deterministic price resolution.
3. **Deal Line Items (`sales_deal_lines`):** Attach catalog/priced line items (up to 200 active lines per deal) to open `crm_deals` inside the CRM deal workspace with price/discount enforcement and automatic `crm_deals.amount` synchronization.
4. **Quotations with Versions & Lines (`sales_quotations`, `sales_quotation_versions`, `sales_quotation_lines`):** Multi-revision quote lifecycle (`draft`, `sent`, `accepted`, `rejected`, `expired`, `cancelled`), optional copying of open deal line items on creation (`copy_deal_lines=true`), immutable snapshotted version lines, UTC sequential numbers (`QT-YYYY-NNNNNN`), daily Celery expiry sweep, and atomic conversion from an accepted quotation into a sales order.
5. **Sales Orders & Lines (`sales_orders`, `sales_order_lines`):** Tenant-scoped sequential order numbers (`SO-YYYY-NNNNNN`), `draft` -> `confirmed` | `cancelled` lifecycle, strict post-confirmation immutability, Phase 3 `sales.order.confirmed` / `sales.order.cancelled` fulfillment hooks, and an explicit **Invoicing Handoff** contract (`invoicing_status`, `POST /sales/orders/{id}/handoff-invoice`, audit + domain handoff payload).
6. **Per-Tenant Document Numbering (`sales_number_sequences`):** Race-safe per-tenant UTC-year numbering starting at `1` (`000001`) under `FORCE ROW LEVEL SECURITY`.

### 1.2 Explicitly Out of Scope for 2E

- **Inventory Stock, Warehouses & Stock Reservations:** No warehouse masters, on-hand quantities, stock ledgers, lot/serial numbers, or live inventory reservation holds (Phase 3 Inventory consumes confirmed and cancelled order hooks).
- **Accounting Ledger Entries & General Ledger Postings:** No chart-of-accounts postings, revenue recognition journals, or COGS entries (Phase 3 Accounting).
- **Real Invoices, Credit Memos & Payments:** No AR invoice documents, payment allocations, dunning, or bank reconciliation (Phase 3 Finance creates AR invoices from the 2E invoicing handoff contract).
- **Automated Tax Engine:** No VAT/GST/sales-tax jurisdiction engine, nexus lookup, or tax-line ledger breakdown; 2E totals represent **pre-tax net commercial amounts** only.
- **Multi-Step Approval Workflows:** No hierarchical manager/VP discount-approval state machine or routing queues; price/discount overrides use explicit single-step RBAC (`sales:quotations:override_price`).
- **Server-Side PDF Generation & S3 Attachments:** Deferred until a shared Phase 3/4 document/S3 service exists (browser print-friendly summary view only).
- **FX Rate Tables, Returns/RMAs, Commissions, or Subscriptions:** Deferred beyond Phase 2.

### 1.3 Module Boundary Rule (`crm` vs. `sales`)

Per [System Architecture §3.6](../architecture/system-architecture.md#3-core-architectural-principles), `backend/app/modules/sales/` resolves `CrmAccount`, `CrmContact`, and `CrmDeal` visibility through shared public CRM helpers (`crm/visibility.py`), while SQL integrity across module boundaries is enforced via composite `(tenant_id, ...)` foreign keys. Deal amount/version updates triggered by `sales_deal_lines` invoke a clean public CRM deal-sync helper or run inside one service transaction obeying the unified lock order in §5.5.

---

## 2. Data Model (Tenant-Safe Schema Standard — New Migration `20261213_0014_sales_core`)

All Sub-Phase 2E tables are created in a **single new Alembic migration** (`20261213_0014_sales_core`, revising `20261211_0013`) and **never** edit existing migrations (`0001`–`0013`) or existing RLS policies. Every table conforms strictly to [Tenant-Safe Schema Pattern](../tenant-safe-schema-pattern.md):
- `tenant_id UUID NOT NULL` FK -> `organizations(id) ON DELETE CASCADE` (indexed)
- Composite `UNIQUE (tenant_id, id)` target constraint on every parent-referenced table
- Composite foreign keys `FOREIGN KEY (tenant_id, <fk>) REFERENCES <parent>(tenant_id, id)`
- `ENABLE ROW LEVEL SECURITY` + `FORCE ROW LEVEL SECURITY` with `USING (tenant_id = current_app_tenant_id()) WITH CHECK (tenant_id = current_app_tenant_id())`
- Explicit `GRANT SELECT, INSERT, UPDATE, DELETE ... TO app_runtime` in migration `0014` (`db_migrator` retains table ownership)

### 2.1 Numeric Bounds, Line Caps & Exact Money Arithmetic (Aligned Across Pydantic, Service & PostgreSQL)

All inputs and computed values enforce identical bounds across Pydantic v2 (`Field(...)`), service logic (`AppError(..., 422)`), and PostgreSQL `CHECK` constraints so overflows return **`422 Unprocessable Entity`**, never `500` (verified against `CrmDeal.amount` `Numeric(18, 2)` in [crm/models.py#L702-L704](../../backend/app/modules/crm/models.py#L702-L704) and `Money` `max_digits=18, decimal_places=2` in [crm/schemas.py#L30](../../backend/app/modules/crm/schemas.py#L30)):
- **`MAX_LINES_PER_DOCUMENT = 200`** across `sales_deal_lines` (active rows per deal), `sales_quotation_lines` (per version), and `sales_order_lines` (per order). `CHECK (line_number >= 1 AND line_number <= 200)`.
- **`quantity` (`NUMERIC(18, 4)`):** `> 0` and `<= 1000000` (`1,000,000.0000`).
- **`unit_price` & `default_unit_price` (`NUMERIC(18, 4)`):** `>= 0` and **`<= 9999999.9999`** (max per-line `gross = 9,999,999,999,999.99`, so summing `200` max lines gives `1,999,999,999,999,998.00`, guaranteed never to overflow `NUMERIC(18, 2)` or `crm_deals.amount`!).
- **`discount_pct` & `max_discount_pct` (`NUMERIC(5, 2)`):** `>= 0` and `<= 100`.
- **`subtotal_amount`, `discount_total`, `grand_total`, `line_total`, and `crm_deals.amount` (`NUMERIC(18, 2)`):** `>= 0` and `<= 9999999999999999.99` (`max_digits=18, decimal_places=2`).
- **ISO 4217 Currency (`CHAR(3)`):** Validated via `validate_iso_currency` (`CHECK (char_length(currency) = 3 AND currency = upper(currency))`).
- **Exact Decimal Arithmetic (`ROUND_HALF_UP`):**
  1. `gross = (quantity * unit_price).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)`
  2. `line_discount = (gross * discount_pct / Decimal("100")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)`
  3. `line_total = gross - line_discount`
  4. Header `subtotal_amount = sum(gross for all lines)`
  5. Header `discount_total = sum(line_discount for all lines)`
  6. Header `grand_total = subtotal_amount - discount_total`
  - Enforced by PostgreSQL `CHECK (grand_total = subtotal_amount - discount_total AND discount_total <= subtotal_amount)` on `sales_quotation_versions` and `sales_orders`.

### 2.2 Table Specifications

#### A. `sales_number_sequences`
- Columns: `id` (UUID PK), `tenant_id`, `doc_type VARCHAR(24) NOT NULL` (`CHECK (doc_type IN ('quotation', 'sales_order'))`), `prefix VARCHAR(16) NOT NULL`, `seq_year INTEGER NOT NULL` (`CHECK (seq_year >= 2020 AND seq_year <= 9999)`), `last_number BIGINT NOT NULL DEFAULT 1` (`CHECK (last_number >= 1)`), `updated_at TIMESTAMPTZ NOT NULL`.
- Constraints: `UNIQUE (tenant_id, doc_type, seq_year)`.
- Allocation Rule: Uses the **UTC calendar year** (`datetime.now(UTC).year`). The **first `INSERT`** for a new `(tenant_id, doc_type, seq_year)` sets `last_number = 1` (`VALUES (..., 1) ON CONFLICT (tenant_id, doc_type, seq_year) DO UPDATE SET last_number = sales_number_sequences.last_number + 1, updated_at = now() RETURNING last_number`), guaranteeing the first document of a tenant/year is always `QT-YYYY-000001` / `SO-YYYY-000001`.

#### B. `sales_products`
- Columns: `id` (UUID PK), `tenant_id`, `sku VARCHAR(64) NOT NULL`, `name VARCHAR(160) NOT NULL`, `description TEXT NULL` (`CHECK (description IS NULL OR char_length(description) <= 10000)`), `product_type VARCHAR(24) NOT NULL DEFAULT 'good'` (`CHECK (product_type IN ('good', 'service'))`), `unit_of_measure VARCHAR(24) NOT NULL DEFAULT 'unit'`, `default_unit_price NUMERIC(18, 4) NOT NULL DEFAULT 0` (`CHECK (default_unit_price >= 0 AND default_unit_price <= 9999999.9999)`), `currency CHAR(3) NOT NULL`, `is_active BOOLEAN NOT NULL DEFAULT true`, `TimestampMixin`, `AuditUserMixin`, `SoftDeleteMixin`.
- Constraints/Indexes: `UNIQUE (tenant_id, id)`; partial unique `uq_sales_products_tenant_lower_sku` on `(tenant_id, lower(sku)) WHERE deleted_at IS NULL`.

#### C. `sales_price_books` & `sales_price_book_entries`
- **`sales_price_books`:** `id`, `tenant_id`, `name VARCHAR(120) NOT NULL`, `code VARCHAR(48) NOT NULL`, `account_id UUID NULL` (composite FK -> `crm_accounts` `ON DELETE RESTRICT`), `currency CHAR(3) NOT NULL`, `is_default BOOLEAN NOT NULL DEFAULT false`, `is_active BOOLEAN NOT NULL DEFAULT true`, `valid_from DATE NULL`, `valid_to DATE NULL`, `version INTEGER NOT NULL DEFAULT 1` (`CHECK (version >= 1)`), `TimestampMixin`, `AuditUserMixin`, `SoftDeleteMixin`.
  - Partial unique indexes (`WHERE deleted_at IS NULL`):
    - `(tenant_id, lower(code))`
    - `(tenant_id, currency) WHERE is_default = true AND deleted_at IS NULL` (at most one default book per currency)
    - `(tenant_id, account_id, currency) WHERE account_id IS NOT NULL AND is_active = true AND deleted_at IS NULL` (at most one active customer-specific price book per account and currency)
  - Checks:
    - `valid_to IS NULL OR valid_from IS NULL OR valid_to >= valid_from`
    - `NOT (is_default AND account_id IS NOT NULL)` (customer books cannot be tenant defaults)
    - **`NOT is_default OR (valid_from IS NULL AND valid_to IS NULL)`** (default price books **cannot** carry validity windows so standard pricing never expires silently).
- **`sales_price_book_entries`:** `id`, `tenant_id`, `price_book_id UUID NOT NULL` (composite FK -> `sales_price_books` `ON DELETE CASCADE`), `product_id UUID NOT NULL` (composite FK -> `sales_products` `ON DELETE RESTRICT`), `min_quantity NUMERIC(18, 4) NOT NULL DEFAULT 1` (`CHECK (min_quantity > 0 AND min_quantity <= 1000000)`), `unit_price NUMERIC(18, 4) NOT NULL` (`CHECK (unit_price >= 0 AND unit_price <= 9999999.9999)`), `max_discount_pct NUMERIC(5, 2) NULL` (`CHECK (max_discount_pct IS NULL OR (max_discount_pct >= 0 AND max_discount_pct <= 100))`), `is_active BOOLEAN NOT NULL DEFAULT true`, `TimestampMixin`, `AuditUserMixin`, `SoftDeleteMixin`.
  - An entry's currency is its **price book's currency** (`sales_products.currency` only governs the `default_unit_price` fallback, so multi-currency price books can price any product without requiring `product.currency == book.currency`).
  - Partial unique index (`WHERE deleted_at IS NULL`): `(tenant_id, price_book_id, product_id, min_quantity)`.

#### D. `sales_deal_lines`
- Columns: `id`, `tenant_id`, `deal_id UUID NOT NULL` (composite FK -> `crm_deals` `ON DELETE CASCADE`), `product_id UUID NOT NULL` (composite FK -> `sales_products` `ON DELETE RESTRICT`), `price_book_entry_id UUID NULL` (composite FK -> `sales_price_book_entries` `ON DELETE RESTRICT`), `line_number INTEGER NOT NULL` (`CHECK (line_number >= 1 AND line_number <= 200)`), `description VARCHAR(500) NULL`, `quantity NUMERIC(18, 4) NOT NULL`, `unit_price NUMERIC(18, 4) NOT NULL`, `discount_pct NUMERIC(5, 2) NOT NULL DEFAULT 0`, `line_total NUMERIC(18, 2) NOT NULL`, `currency CHAR(3) NOT NULL`, `TimestampMixin`, `AuditUserMixin`, `SoftDeleteMixin`.
- Constraints/Indexes: `UNIQUE (tenant_id, id)`; partial unique `(tenant_id, deal_id, line_number) WHERE deleted_at IS NULL`; `(tenant_id, deal_id, line_number)` lookup index.

#### E. `sales_quotations`, `sales_quotation_versions`, `sales_quotation_lines`
- **`sales_quotations`:** `id`, `tenant_id`, `quote_number VARCHAR(32) NOT NULL`, `deal_id UUID NULL` (composite FK -> `crm_deals`), `account_id UUID NOT NULL` (composite FK -> `crm_accounts`), `contact_id UUID NULL` (composite FK -> `crm_contacts`), `owner_membership_id UUID NULL` (composite FK -> `organization_memberships`), `price_book_id UUID NULL` (composite FK -> `sales_price_books`), `status VARCHAR(24) NOT NULL DEFAULT 'draft'` (`CHECK (status IN ('draft', 'sent', 'accepted', 'rejected', 'expired', 'cancelled'))`), `current_version_number INTEGER NOT NULL DEFAULT 1` (`CHECK (current_version_number >= 1)`), `currency CHAR(3) NOT NULL`, `valid_until DATE NULL`, `sent_at TIMESTAMPTZ NULL`, `accepted_at TIMESTAMPTZ NULL`, `rejected_at TIMESTAMPTZ NULL`, `rejection_reason VARCHAR(500) NULL`, `notes TEXT NULL` (`<= 10000`), `version INTEGER NOT NULL DEFAULT 1` (`>= 1`), `TimestampMixin`, `AuditUserMixin`, `SoftDeleteMixin`.
  - Partial unique index: `(tenant_id, quote_number) WHERE deleted_at IS NULL`.
  - Checks: `(status = 'accepted' AND accepted_at IS NOT NULL) OR (status <> 'accepted' AND accepted_at IS NULL)`; `(status = 'rejected' AND rejection_reason IS NOT NULL) OR (status <> 'rejected')`.
- **`sales_quotation_versions`:** `id`, `tenant_id`, `quotation_id UUID NOT NULL` (composite FK -> `sales_quotations` `ON DELETE CASCADE`), `version_number INTEGER NOT NULL` (`>= 1`), `status VARCHAR(24) NOT NULL DEFAULT 'draft'` (`CHECK (status IN ('draft', 'issued', 'accepted', 'superseded'))`), `currency CHAR(3) NOT NULL`, `subtotal_amount NUMERIC(18, 2) NOT NULL DEFAULT 0`, `discount_total NUMERIC(18, 2) NOT NULL DEFAULT 0`, `grand_total NUMERIC(18, 2) NOT NULL DEFAULT 0`, `terms_text TEXT NULL` (`<= 10000`), `created_by_membership_id UUID NULL` (composite FK -> `organization_memberships`), `issued_at TIMESTAMPTZ NULL`, `created_at`, `updated_at`.
  - Constraints: `UNIQUE (tenant_id, id)`, `UNIQUE (tenant_id, quotation_id, version_number)`, `CHECK (grand_total = subtotal_amount - discount_total AND discount_total <= subtotal_amount)`.
- **`sales_quotation_lines`:** `id`, `tenant_id`, `quotation_version_id UUID NOT NULL` (composite FK -> `sales_quotation_versions` `ON DELETE CASCADE`), `product_id UUID NULL` (composite FK -> `sales_products` `ON DELETE RESTRICT`), `price_book_entry_id UUID NULL` (composite FK -> `sales_price_book_entries` `ON DELETE RESTRICT`), `line_number INTEGER NOT NULL` (`CHECK (line_number >= 1 AND line_number <= 200)`), `sku_snapshot VARCHAR(64) NULL`, `name_snapshot VARCHAR(160) NOT NULL`, `description_snapshot TEXT NULL` (`<= 10000`), `unit_of_measure VARCHAR(24) NOT NULL`, `quantity NUMERIC(18, 4) NOT NULL`, `unit_price NUMERIC(18, 4) NOT NULL`, `discount_pct NUMERIC(5, 2) NOT NULL DEFAULT 0`, `line_total NUMERIC(18, 2) NOT NULL`, `currency CHAR(3) NOT NULL`.
  - Constraints: `UNIQUE (tenant_id, id)`, `UNIQUE (tenant_id, quotation_version_id, line_number)`.

#### F. `sales_orders` & `sales_order_lines`
- **`sales_orders`:** `id`, `tenant_id`, `order_number VARCHAR(32) NOT NULL`, `quotation_id UUID NULL` (composite FK -> `sales_quotations`), `quotation_version_id UUID NULL` (composite FK -> `sales_quotation_versions`), `deal_id UUID NULL` (composite FK -> `crm_deals`), `account_id UUID NOT NULL` (composite FK -> `crm_accounts`), `contact_id UUID NULL` (composite FK -> `crm_contacts`), `owner_membership_id UUID NULL` (composite FK -> `organization_memberships`), `status VARCHAR(24) NOT NULL DEFAULT 'draft'` (`CHECK (status IN ('draft', 'confirmed', 'cancelled'))`), `invoicing_status VARCHAR(24) NOT NULL DEFAULT 'not_ready'` (`CHECK (invoicing_status IN ('not_ready', 'ready_for_invoicing', 'handed_off', 'invoiced'))`), `fulfillment_status VARCHAR(24) NOT NULL DEFAULT 'pending'` (`CHECK (fulfillment_status IN ('pending', 'ready_for_reservation', 'cancelled'))`), `currency CHAR(3) NOT NULL`, `subtotal_amount NUMERIC(18, 2) NOT NULL DEFAULT 0`, `discount_total NUMERIC(18, 2) NOT NULL DEFAULT 0`, `grand_total NUMERIC(18, 2) NOT NULL DEFAULT 0`, `confirmed_at TIMESTAMPTZ NULL`, `confirmed_by_membership_id UUID NULL` (composite FK -> `organization_memberships`), `invoicing_handoff_at TIMESTAMPTZ NULL`, `external_invoice_ref VARCHAR(64) NULL`, `notes TEXT NULL` (`<= 10000`), `version INTEGER NOT NULL DEFAULT 1` (`>= 1`), `TimestampMixin`, `AuditUserMixin`, `SoftDeleteMixin`.
  - Partial unique indexes (`WHERE deleted_at IS NULL`):
    - `(tenant_id, order_number)`
    - **`(tenant_id, quotation_id) WHERE quotation_id IS NOT NULL AND status <> 'cancelled' AND deleted_at IS NULL`** (at most one active `draft` or `confirmed` order per accepted quote; cancelling that order frees the accepted quote to be converted again).
  - Checks:
    - `grand_total = subtotal_amount - discount_total AND discount_total <= subtotal_amount`
    - `(status = 'confirmed' AND confirmed_at IS NOT NULL) OR (status <> 'confirmed')`
    - `(status = 'cancelled' AND fulfillment_status = 'cancelled' AND invoicing_status = 'not_ready') OR (status <> 'cancelled')`
    - `(invoicing_status IN ('handed_off', 'invoiced') AND status = 'confirmed' AND invoicing_handoff_at IS NOT NULL) OR (invoicing_status NOT IN ('handed_off', 'invoiced'))`
- **`sales_order_lines`:** `id`, `tenant_id`, `order_id UUID NOT NULL` (composite FK -> `sales_orders` `ON DELETE CASCADE`), `quotation_line_id UUID NULL` (composite FK -> `sales_quotation_lines` `ON DELETE RESTRICT`), `product_id UUID NULL` (composite FK -> `sales_products` `ON DELETE RESTRICT`), `price_book_entry_id UUID NULL` (composite FK -> `sales_price_book_entries` `ON DELETE RESTRICT`), `line_number INTEGER NOT NULL` (`CHECK (line_number >= 1 AND line_number <= 200)`), `sku_snapshot VARCHAR(64) NULL`, `name_snapshot VARCHAR(160) NOT NULL`, `description_snapshot TEXT NULL` (`<= 10000`), `unit_of_measure VARCHAR(24) NOT NULL`, `quantity NUMERIC(18, 4) NOT NULL`, `unit_price NUMERIC(18, 4) NOT NULL`, `discount_pct NUMERIC(5, 2) NOT NULL DEFAULT 0`, `line_total NUMERIC(18, 2) NOT NULL`, `currency CHAR(3) NOT NULL`.
  - Constraints: `UNIQUE (tenant_id, id)`, `UNIQUE (tenant_id, order_id, line_number)`.

### 2.3 Entity Relationship Diagram

```mermaid
erDiagram
    organizations ||--o{ sales_number_sequences : scopes
    organizations ||--o{ sales_products : owns
    organizations ||--o{ sales_price_books : owns
    crm_accounts ||--o{ sales_price_books : "customer pricing"
    sales_price_books ||--o{ sales_price_book_entries : contains
    sales_products ||--o{ sales_price_book_entries : priced_in
    crm_deals ||--o{ sales_deal_lines : itemized_by
    sales_products ||--o{ sales_deal_lines : supplies
    sales_price_book_entries ||--o{ sales_deal_lines : references
    crm_accounts ||--o{ sales_quotations : billed_account
    crm_deals ||--o{ sales_quotations : optional_deal
    crm_contacts ||--o{ sales_quotations : optional_contact
    sales_quotations ||--o{ sales_quotation_versions : revisions
    sales_quotation_versions ||--o{ sales_quotation_lines : snapshots
    sales_products ||--o{ sales_quotation_lines : catalog_ref
    sales_quotations ||--o| sales_orders : converts_to_active
    sales_quotation_versions ||--o{ sales_orders : accepted_snapshot
    crm_accounts ||--o{ sales_orders : order_account
    crm_deals ||--o{ sales_orders : optional_deal
    sales_orders ||--o{ sales_order_lines : line_items
    sales_quotation_lines ||--o{ sales_order_lines : copied_from
    sales_products ||--o{ sales_order_lines : catalog_ref
```

---

## 3. Permissions, Role Mappings & Backfill

### 3.1 `SALES_2E_PERMISSIONS` (`<module>:<resource>:<action>`, 23 Permissions Total)

Canonical catalog in [rbac/catalog.py#L330-L493](../../backend/app/modules/rbac/catalog.py#L330-L493):
*(Note: catalog management uses `sales:products:manage` and `sales:price_books:manage` rather than split `:create/:update/:delete` codes, and quotation cancellation uses `sales:quotations:reject` rather than a separate `:cancel` code.)*

| Permission Code | Purpose |
| :--- | :--- |
| `sales:products:read` | View product/service catalog items |
| `sales:products:manage` | Create, update, deactivate, and soft-delete catalog products |
| `sales:price_books:read` | View default and accessible customer price books and entries |
| `sales:price_books:manage` | Create, update, and soft-delete price books and pricing entries |
| `sales:quotations:read` | View own (and parent-visible) quotations and quote versions |
| `sales:quotations:read_all` | View all tenant quotations (including unassigned quotes; parent CRM gate still applies) |
| `sales:quotations:create` | Create draft quotations and new quote versions |
| `sales:quotations:update` | Edit draft quotations/lines and submit revisions |
| `sales:quotations:send` | Mark draft quotation/version as sent to customer |
| `sales:quotations:accept` | Mark sent quotation as accepted (locks commercial snapshot) |
| `sales:quotations:reject` | Mark sent quotation as rejected with reason or cancel |
| `sales:quotations:assign` | Reassign quotation ownership across active members |
| `sales:quotations:override_price` | Supply custom `unit_price` differing from resolved price, or `discount_pct` above `max_discount_pct` (including `max_discount_pct IS NULL`), on deal lines, quote lines, and direct order lines |
| `sales:quotations:delete` | Soft-delete draft/cancelled quotations |
| `sales:orders:read` | View own (and parent-visible) sales orders |
| `sales:orders:read_all` | View all tenant sales orders (including unassigned orders; parent CRM gate still applies) |
| `sales:orders:create` | Create draft sales orders or convert accepted quotations |
| `sales:orders:update` | Edit draft order notes/lines prior to confirmation |
| `sales:orders:confirm` | Confirm a draft sales order (locks order and readies Phase 3 handoffs) |
| `sales:orders:cancel` | Cancel a draft or un-handed-off order |
| `sales:orders:assign` | Reassign sales order ownership across active members |
| `sales:orders:handoff_invoice` | Trigger invoicing handoff on a confirmed order |
| `sales:orders:delete` | Soft-delete unconfirmed draft/cancelled sales orders |

### 3.2 Default Role Mapping & Read-Only Verification

| Role | Grants |
| :--- | :--- |
| **Organization Admin** | All `SALES_2E_PERMISSIONS` |
| **Sales Manager** | All `SALES_2E_PERMISSIONS` |
| **Sales Rep** | `sales:products:read`, `sales:price_books:read`, `sales:quotations:read`, `create`, `update`, `send`, `sales:orders:read`, `create`, `update` *(no `read_all`, `manage`, `override_price`, `accept`, `reject`, `confirm`, `cancel`, `assign`, `handoff_invoice`, or `delete` by default; Admin may opt in via custom role)* |
| **Read-Only** | `sales:products:read`, `sales:price_books:read`, `sales:quotations:read`, `sales:quotations:read_all`, `sales:orders:read`, `sales:orders:read_all` |
| **Member** | None |

**Verified Read-Only CRM Role Check ([rbac/catalog.py#L600-L620](../../backend/app/modules/rbac/catalog.py#L600-L620)):**
- `READ_ONLY_PERMISSION_CODES` **already grants** `crm:accounts:read`, `crm:accounts:read_all`, `crm:contacts:read`, `crm:contacts:read_all`, `crm:deals:read`, and `crm:deals:read_all`. Therefore, default Read-Only users can view all tenant products, global and customer price books, deal line items, quotations, and sales orders without leaking hidden records.
- For **custom** roles holding `sales:quotations:read` or `sales:orders:read` **without** `crm:accounts:read_all` or `crm:deals:read_all`, the CRM parent visibility gate (§4) strictly hides quotes/orders linked to inaccessible accounts or deals.

### 3.3 Backfill & Catalog Readiness (`backfill_sales_2e.py`)

Follows [2D Backfill CLI](../../backend/app/scripts/backfill_crm_2d.py):
1. **`python -m app.scripts.backfill_sales_2e --catalog-only`:** Upserts `SALES_2E_PERMISSIONS` into global `permissions` via `migration_database_url` and checks `sales_permissions_present(session)` prior to deployment/CI bootstrap.
2. **`python -m app.scripts.backfill_sales_2e --all-orgs` / `--tenant-id <UUID>`:** Discovers active non-deleted organizations via `discover_active_organizations` (failing closed with exit code `1` if `FORCE RLS` blocks discovery), enters one transaction per organization with `set_tenant_context(session, tid)`, locks the organization row `FOR UPDATE`, and synchronizes `SALES_2E_PERMISSIONS` onto canonical system roles while leaving custom roles intact.
3. **Idempotency & Health Check:** Prints `organizations_processed`, `permissions_added`, `roles_created`, `grants_added` (second run adds `0`); readiness probe flags missing `SALES_2E_PERMISSIONS` with `503`.

---

## 4. Record-Level Visibility, Pricing Enforcement & Ownership Lifecycle

Every query runs as `app_runtime` under `set_tenant_context(session, tenant_id)` and `FORCE ROW LEVEL SECURITY`, reusing [crm/visibility.py](../../backend/app/modules/crm/visibility.py):

1. **Deal Line Items (`sales_deal_lines`):** Visible iff `CrmDeal` passes `apply_crm_visibility_filter(..., CrmDeal, principal, read_all_permission="crm:deals:read_all")`. Hidden deal -> identical `404 Not Found`.
2. **Quotations & Sales Orders (`sales_quotations`, `sales_orders`):**
   - Must pass linked CRM parent visibility: `CrmAccount` (`crm:accounts:read`/`read_all`), optional `CrmDeal` (`crm:deals:read`/`read_all`), and optional `CrmContact` (`crm:contacts:read`/`read_all`).
   - With `sales:<resource>:read_all` (Organization Admin, Sales Manager, Read-Only): sees all records whose linked CRM parents are visible (including **unassigned** quotes/orders where `owner_membership_id IS NULL`).
   - Without `sales:<resource>:read_all` (Sales Rep): sees **only** `owner_membership_id == principal.membership_id` (and **never** sees unassigned quotes/orders until a Manager/Admin reassigns them).
3. **Price Books & Customer Pricing Resolution:**
   - Global books (`account_id IS NULL`) require `sales:price_books:read`. Customer books (`account_id IS NOT NULL`) additionally require the linked `CrmAccount` to pass `apply_crm_visibility_filter`; inaccessible customer books return `404`.
   - **Deterministic Per-Product Price Resolution Order (`GET /sales/pricing/resolve` & line validation):** Considering only active (`is_active = true`, `deleted_at IS NULL`) entries in books matching target `currency` and active date window (`(valid_from IS NULL OR valid_from <= today_utc) AND (valid_to IS NULL OR valid_to >= today_utc)`), resolution falls through **per product**:
     1. Explicit `price_book_id` if provided (`404` if missing/hidden/deleted, `422` if book currency/inactive/outside validity dates; if the book has no active matching entry for this product+qty, **fall through** to step 2);
     2. Active customer price book matching `(tenant_id, account_id, currency)` (if no matching active entry for this product+qty, **fall through** to step 3; tie-break `valid_from DESC NULLS LAST, code ASC, id ASC`);
     3. Active org default price book matching `(tenant_id, currency, is_default = true)` (if no matching active entry for this product+qty, **fall through** to step 4);
     4. Fallback to `sales_products.default_unit_price` **when `product.currency == currency`** (`422` if no price book entry matched AND `product.currency != currency`).
   - **Within matching price-book entries:** Select highest `min_quantity <= qty`, tie-broken deterministically by `(min_quantity DESC, unit_price ASC, id ASC)`.
   - **Inactive Products Rule:** Deactivated products (`is_active = false`) cannot be added to **new or changed** deal, quotation, or order lines (`409 Conflict`). Existing snapshotted or unchanged lines remain unaffected.
   - **Price & Discount Override Rule (New or Changed Lines Only):**
     - Price and discount validation runs **only on lines being created or modified** (`POST`/`PATCH` line items, or initial lines on `POST /quotations` / `POST /orders`). Lines copied by `/revise`, `copy_deal_lines=true`, and `/convert-to-order`, as well as unchanged lines, **preserve their existing snapshot and are never re-priced**.
     - On new or changed lines, `unit_price` MUST equal the resolved price, and `discount_pct` MUST satisfy `0 <= discount_pct <= max_discount_pct` (**where `max_discount_pct IS NULL` — or fallback to `product.default_unit_price` with no book entry — means `discount_pct == 0` ONLY**), **UNLESS** the caller holds **`sales:quotations:override_price`** (`403 Forbidden` otherwise).
4. **Ownership, Member Deactivation & Bulk Reassignment:**
   - **Initial Ownership Rule:** On `POST /sales/quotations` and `POST /sales/orders`, `owner_membership_id` defaults to `principal.membership_id` (the creator). Only callers holding `sales:quotations:assign` / `sales:orders:assign` may specify another active `owner_membership_id` (`403 Forbidden` otherwise). Reassigning a CRM deal (`PATCH /crm/deals/{id}` or CRM bulk reassign) does **not** alter ownership of its quotations or orders.
   - **Membership Deactivation:** Extending member deactivation (`unassign_crm_records_for_membership` + sales deactivation hook inside the same transaction): unassigns mutable quotations (`status IN ('draft', 'sent')`, `deleted_at IS NULL`) and `draft` orders (`status = 'draft'`, `deleted_at IS NULL`) owned by `target_membership_id` (`owner_membership_id = NULL, version += 1`), leaves `accepted`/`rejected`/`expired`/`confirmed`/`cancelled` immutable, and audits counts in `sales.ownership.unassigned_on_member_deactivation` (and `crm.ownership.unassigned_on_member_deactivation`).
   - **`POST /api/v1/sales/ownership/reassign`:** Supports `entity_type: "quotation" | "order"` (requiring `sales:quotations:assign` or `sales:orders:assign`), validates active target membership, checks target assignee can view linked `account_id`/`deal_id` (generic `400`, zero disclosure), locks rows `ORDER BY id ASC FOR UPDATE`, updates `owner_membership_id`, increments `version += 1`, and emits `sales.ownership.bulk_reassigned`.

---

## 5. Status Lifecycles, Quote Expiry, Lock Order & Immutability

### 5.1 Deal Line Items -> `crm_deals` Synchronization
- `POST/PATCH/DELETE` on `/crm/deals/{deal_id}/lines` locks `crm_deals` (`FOR UPDATE`) **first**, checks `deal.closed_at IS NULL` (`409` on closed deals) and `deal_expected_version == deal.version` (`409 Conflict`: `"Deal was updated concurrently; refresh the deal and retry."`), checks `<= 200` active lines (`422`), checks currency == `deal.currency` (`422`), recomputes `deal.amount = SUM(line_total)` (`ROUND_HALF_UP`), and increments `deal.version += 1` (returning updated `deal_version` and `deal_amount` so UI/Kanban refreshes immediately).
- **2B `update_deal` Sync Guard:** While `active_deal_line_count > 0`, `PATCH /crm/deals/{id}` changing `amount` or `currency` returns **`409 Conflict`** (`"Deal amount and currency are managed by active deal line items; edit or remove the line items instead."`). Deleting the **last** active line leaves `crm_deals.amount` at its latest numeric value and unlocks manual `amount` and `currency` edits again.
- **Kanban Move Interaction (`move_deal_stage`):** Moving a deal uses `deal.version`; concurrent Kanban drag + deal-line edit contend on `crm_deals FOR UPDATE`, causing the second writer to receive **`409 Conflict`** with the shared Refresh prompt (no stale board overwrites, no deadlocks).

### 5.2 Quotations, Deal Copying & Expiry
- **Quote Creation from a Deal & Account Consistency:** `POST /api/v1/sales/quotations` accepts optional `deal_id` and `copy_deal_lines: bool = True` (default `True` when `deal_id` is supplied). Whenever `deal_id` is set, the linked `deal.account_id` must be non-null and match `quotation.account_id` (and `contact.account_id` if `contact_id` is set) on **create and update** (`400 Bad Request` / `409 Conflict` if changed or mismatched), and is **re-checked on `POST /sales/quotations/{id}/convert-to-order`** (`409 Conflict` if the deal's `account_id` later diverged in CRM). If `copy_deal_lines=True`, active `sales_deal_lines` keep their existing snapshotted prices/discounts when copied into `v1` `sales_quotation_lines` without re-pricing. **Single Source of Truth Afterwards:** Once created, `sales_quotation_lines` and `sales_deal_lines` are completely independent — edits to one never silently mutate the other.
- **`valid_until` Nullability:** `valid_until` remains nullable in the API (`None` = no expiration).
- **Transitions:** `draft` -> `sent` (`/send`, requires `>= 1` line, sets `sent_at`, freezes version -> `'issued'`) -> `accepted` (`/accept`, sets `accepted_at`, version -> `'accepted'`, rejects `valid_until < today_utc` with `409`) | `rejected` (`/reject`, mandatory `rejection_reason`); `sent` | `rejected` | `expired` -> `draft` via `/revise` (`version_number + 1`, copying prior version's snapshots without re-pricing); `draft` | `sent` | `rejected` -> `cancelled` (`/cancel`).
- **Immutability:** Once `status == 'accepted'`, quote header, versions, lines, prices, and terms are **strictly immutable** (`409 Conflict`).
- **Quote Expiry (Selected Mechanism: Daily Idempotent Celery Beat Task + `/accept` Guard):**
  - **Daily Celery Beat Task (`business_suite.sales.expire_overdue_quotations`, 00:05 UTC daily in `celery_app.py`):** Iterates active organizations, opens one transaction per org with `set_tenant_context(session, tid)`, locks `SELECT ... FROM sales_quotations WHERE status = 'sent' AND valid_until < :today_utc AND deleted_at IS NULL ORDER BY id ASC FOR UPDATE`, transitions `status -> 'expired'`, increments `version += 1`, and emits sanitized `sales.quotation.expired` audit events via `record_audit_event(..., actor_user_id=None, actor_membership_id=None)` (verified valid because `audit_logs.actor_user_id` and `actor_membership_id` are nullable in [20261210_0006](../../backend/migrations/versions/20261210_0006_audit_logs_and_immutability.py#L26-L27) and [AuditLog](../../backend/app/modules/audit/models.py#L28-L36)). Re-running the same day finds zero matching `'sent'` rows (100% idempotent).
  - *Why Celery over lazy write-on-GET:* Keeps all `GET` endpoints strictly side-effect-free (safe under read-only queries and repeatable reads); `/accept` additionally enforces `valid_until >= today_utc` (`409`) and the frontend derives an expired visual badge when `valid_until < today_utc` during any window prior to the 00:05 UTC job.

### 5.3 Sales Orders, Order Cancellation & Handoffs
- **Transitions:** `draft` -> `confirmed` (`/confirm`, requires `>= 1` line, sets `confirmed_at`, `confirmed_by_membership_id`, `invoicing_status = 'ready_for_invoicing'`, `fulfillment_status = 'ready_for_reservation'`); `draft` | `confirmed` -> `cancelled` (`/cancel`, **blocked with `409` once `invoicing_status IN ('handed_off', 'invoiced')`**); `confirmed` (`ready_for_invoicing`) -> `handed_off` (`/handoff-invoice`, sets `invoicing_handoff_at`).
- **Cancellation Effects on `invoicing_status` & `fulfillment_status`:** Cancelling a `draft` or un-handed-off `confirmed` order transitions `status -> 'cancelled'`, resets `invoicing_status -> 'not_ready'`, sets `fulfillment_status -> 'cancelled'`, increments `version += 1`, emits audit event `sales.order.cancelled`, and emits internal domain event **`sales.order.cancelled`** (`(tenant_id, order_id, order_number, was_confirmed)`) so Phase 3 Inventory can release reservations cleanly.
- **Re-Convert Accepted Quote After Order Cancel:** Because `uq_sales_orders_tenant_quotation` filters `status <> 'cancelled' AND deleted_at IS NULL`, cancelling a converted order permits converting that same accepted quotation again via `POST /sales/quotations/{id}/convert-to-order`.
- **Immutability:** Once `status == 'confirmed'`, order header, currency, lines, quantities, unit prices, and discounts are **strictly immutable** (`409 Conflict`).

### 5.4 Concurrency, `expected_version` & `Idempotency-Key`
- `expected_version: int = Field(ge=1)` is required on all `PATCH` and state-transition routes (`/send`, `/accept`, `/reject`, `/revise`, `/cancel`, `/convert-to-order`, `/confirm`, `/handoff-invoice`, and `deal_expected_version` on deal-line mutations).
- **`Idempotency-Key` REQUIRED (`400 Bad Request` if omitted):** `POST /sales/quotations`, `POST /sales/orders`, `POST /sales/quotations/{id}/accept`, `POST /sales/quotations/{id}/convert-to-order`, `POST /sales/orders/{id}/confirm`, and `POST /sales/orders/{id}/handoff-invoice` (because creates consume sequence numbers and lifecycle transitions trigger irreversible snapshots/handoffs). Optional on `POST /sales/products` and `POST /sales/price-books`.

### 5.5 Global Lock Order Reconciliation (2A / 2B / 2C vs. 2E)

Inspection of the current CRM codebase established the following actual lock orders:
- **2A/2B `convert_lead` (`crm/service.py`):** `idempotency_keys` -> `crm_leads (FOR UPDATE)` -> `crm_accounts (FOR UPDATE/INSERT)` -> `crm_contacts (FOR UPDATE/INSERT)` -> `crm_pipelines`/`crm_pipeline_stages` -> `crm_deals (INSERT)`.
- **2B `update_deal` (`crm/deals_service.py`):** `crm_deals (FOR UPDATE)` -> `crm_pipeline_stages` -> `crm_accounts` / `crm_contacts` (FK `FOR KEY SHARE` on updates).
- **2B `move_deal_stage` (`crm/deals_service.py`):** target `crm_deals (FOR UPDATE)` -> target `crm_pipeline_stages (FOR UPDATE SHARE)` -> all non-deleted stage `crm_deals (ORDER BY kanban_rank ASC, id ASC FOR UPDATE)`.
- **2C `create_task` & `update_task` (`crm/task_service.py`):** `parent (FOR SHARE)` -> `idempotency_keys` (on create) or `crm_tasks (FOR UPDATE)` (on update).

**Conflicts Identified & Resolved:**
1. **`crm_accounts` vs. `crm_deals` inversion:** Locking `crm_accounts FOR UPDATE` before `crm_deals FOR UPDATE` would deadlock with 2B `update_deal` (`crm_deals FOR UPDATE` -> `crm_accounts` FK `FOR KEY SHARE`). **Resolution:** In 2E, whenever both `crm_deals` and `crm_accounts`/`crm_contacts` are touched, **lock `crm_deals` BEFORE `crm_accounts` (`FOR SHARE`) BEFORE `crm_contacts` (`FOR SHARE`)** (`convert_lead` only *inserts* a brand-new deal after locking an account, so no pre-existing deal can collide).
- **Unified 2E Write Execution & Lock Order (Strict Rule: Visibility Check -> Idempotency -> Locks -> Sequence Last; Zero Lock Upgrades):**
  1. Perform caller RBAC & CRM parent visibility checks via plain `SELECT` (`404`/`403` — never holding locks or polluting `idempotency_keys` on unauthorized requests).
  2. Call `begin_idempotency(...)` when `Idempotency-Key` is provided/required (serializing duplicate-key retries early on `(tenant_id, scope, key_hash)`).
  3. Acquire row locks strictly in parent-first order: `crm_deals` (`FOR UPDATE` directly when updating deal/lines; `FOR SHARE` directly when only linking a quote/order — **never `FOR SHARE` followed by `FOR UPDATE` on the same row**) -> `crm_accounts (FOR SHARE)` -> `crm_contacts (FOR SHARE)` -> `sales_price_books (FOR SHARE)` -> `sales_products (FOR SHARE, ORDER BY id ASC)` -> `sales_quotations` -> `sales_quotation_versions` -> `sales_orders (ORDER BY id ASC)`.
  4. Allocate `sales_number_sequences` **last**, immediately before `INSERT`.

---

## 6. API Design, Exact Permissions & Audit Events (`/api/v1/...`)

All request models enforce `ConfigDict(extra="forbid")`, strip optional text, apply `_reject_explicit_null` on non-nullable PATCH fields, clear explicit JSON `null` fields via `model_fields_set`, paginate via `PaginatedResponse[T]` (`limit: Query(default=50, ge=1, le=100)`, `offset: Query(default=0, ge=0, le=2**63 - 1)`), and cap `q` at `max_length=200` with `escape_like_pattern`.

Route-to-permission table generated directly from [sales/router.py](../../backend/app/modules/sales/router.py), [crm/router.py](../../backend/app/modules/crm/router.py), and service-layer permission gates (all 44 Sub-Phase 2E routes):

| Method | Path (under `/api/v1`) | Router Permission Dependency | Service-Layer Permission Gate(s) & Key Preconditions |
| :--- | :--- | :--- | :--- |
| `GET` | `/sales/products` | `sales:products:read` | Paginated search/filter (`is_active`, `product_type`, `currency`, `q`) |
| `POST` | `/sales/products` | `sales:products:manage` | Optional `Idempotency-Key`; unique active lower SKU -> `409` |
| `GET` | `/sales/products/{product_id}` | `sales:products:read` | Single catalog item (`404` if missing/deleted) |
| `PATCH` | `/sales/products/{product_id}` | `sales:products:manage` | Edit metadata/default price (`409` duplicate SKU) |
| `DELETE` | `/sales/products/{product_id}` | `sales:products:manage` | Soft-delete (`409` if active deal lines/price entries/draft quotes/draft orders link it) |
| `GET` | `/sales/price-books` | `sales:price_books:read` | Customer books filtered via visible `CrmAccount`; globals always shown |
| `POST` | `/sales/price-books` | `sales:price_books:manage` | Optional `Idempotency-Key`; validates visible `account_id` if set (`404`); default book rejects validity dates (`422`) |
| `GET` | `/sales/price-books/{price_book_id}` | `sales:price_books:read` | Returns book + active entries (`404` if linked account hidden) |
| `PATCH` | `/sales/price-books/{price_book_id}` | `sales:price_books:manage` | Requires `expected_version` (`409` on mismatch) |
| `DELETE` | `/sales/price-books/{price_book_id}` | `sales:price_books:manage` | Soft-delete (`404` if hidden; blocks `is_default=true` or active draft quote refs `409`) |
| `POST` | `/sales/price-books/{price_book_id}/entries` | `sales:price_books:manage` | Create `(product_id, min_quantity)` tier; entry inherits book currency |
| `PATCH` | `/sales/price-books/{price_book_id}/entries/{entry_id}` | `sales:price_books:manage` | Update price/tier/discount cap/active flag on entry |
| `DELETE` | `/sales/price-books/{price_book_id}/entries/{entry_id}` | `sales:price_books:manage` | Soft-delete entry |
| `GET` | `/sales/pricing/resolve` | `sales:products:read` **AND** `sales:price_books:read` | Deterministic resolved `unit_price`, `price_book_entry_id`, `max_discount_pct` |
| `GET` | `/crm/deals/{deal_id}/lines` | `crm:deals:read` \| `crm:deals:read_all` | Deal-visibility gated (`404` if deal hidden) |
| `POST` | `/crm/deals/{deal_id}/lines` | `crm:deals:update` **AND** `sales:products:read` | `sales:quotations:override_price` if overriding; open deal + `deal_expected_version` |
| `PATCH` | `/crm/deals/{deal_id}/lines/{line_id}` | `crm:deals:update` **AND** `sales:products:read` | `sales:quotations:override_price` if price/discount changed; syncs `crm_deals.amount` |
| `DELETE` | `/crm/deals/{deal_id}/lines/{line_id}` | `crm:deals:update` **AND** `sales:products:read` | Requires `deal_expected_version`; returns `200 OK` (`DealLinesCollectionRead`) |
| `GET` | `/sales/quotations` | `sales:quotations:read` \| `sales:quotations:read_all` | Paginated; scoped by parent CRM visibility + owner vs `read_all` |
| `POST` | `/sales/quotations` | `sales:quotations:create` | `sales:quotations:override_price` if overriding lines; `sales:quotations:assign` if assigning another owner; **requires `Idempotency-Key`** (`400`) |
| `GET` | `/sales/quotations/{quotation_id}` | `sales:quotations:read` \| `sales:quotations:read_all` | Returns header, versions, lines (`404` if hidden) |
| `PATCH` | `/sales/quotations/{quotation_id}` | `sales:quotations:update` | Requires `expected_version`; draft only (`409` once accepted) |
| `POST` | `/sales/quotations/{quotation_id}/lines` | `sales:quotations:update` | `sales:quotations:override_price` if overriding; draft version only; max 200 lines (`422`) |
| `PATCH` | `/sales/quotations/{quotation_id}/lines/{line_id}` | `sales:quotations:update` | `sales:quotations:override_price` if changing price/discount; draft version only |
| `DELETE` | `/sales/quotations/{quotation_id}/lines/{line_id}` | `sales:quotations:update` | Requires `expected_version`; draft version only |
| `POST` | `/sales/quotations/{quotation_id}/send` | `sales:quotations:send` | Requires `expected_version`; freezes version -> `'issued'` |
| `POST` | `/sales/quotations/{quotation_id}/accept` | `sales:quotations:accept` | **Requires `Idempotency-Key`** + `expected_version`; locks commercial snapshot (`409` if expired) |
| `POST` | `/sales/quotations/{quotation_id}/reject` | `sales:quotations:reject` | Requires `expected_version` + `rejection_reason` |
| `POST` | `/sales/quotations/{quotation_id}/revise` | `sales:quotations:update` | Requires `expected_version`; creates `version_number + 1` in `draft` without re-pricing |
| `POST` | `/sales/quotations/{quotation_id}/cancel` | `sales:quotations:reject` | Requires `expected_version`; `draft` \| `sent` \| `rejected` only |
| `DELETE` | `/sales/quotations/{quotation_id}` | `sales:quotations:delete` | Draft/cancelled only (`409` if `sent`/`accepted`) |
| `POST` | `/sales/quotations/{quotation_id}/convert-to-order` | (`sales:quotations:read` \| `sales:quotations:read_all`) **AND** `sales:orders:create` | `sales:orders:assign` if assigning another owner; **requires `Idempotency-Key`** + `expected_version`; creates `SO-YYYY-NNNNNN` |
| `GET` | `/sales/orders` | `sales:orders:read` \| `sales:orders:read_all` | Paginated; scoped by parent CRM visibility + owner vs `read_all` |
| `POST` | `/sales/orders` | `sales:orders:create` | `sales:quotations:override_price` if overriding lines; `sales:orders:assign` if assigning another owner; **requires `Idempotency-Key`** (`400`) |
| `GET` | `/sales/orders/{order_id}` | `sales:orders:read` \| `sales:orders:read_all` | Returns order + lines (`404` if hidden) |
| `PATCH` | `/sales/orders/{order_id}` | `sales:orders:update` | Requires `expected_version`; `draft` only (`409` once confirmed) |
| `POST` | `/sales/orders/{order_id}/lines` | `sales:orders:update` | `sales:quotations:override_price` if overriding; `draft` only; max 200 lines (`422`) |
| `PATCH` | `/sales/orders/{order_id}/lines/{line_id}` | `sales:orders:update` | `sales:quotations:override_price` if changing price/discount; `draft` only |
| `DELETE` | `/sales/orders/{order_id}/lines/{line_id}` | `sales:orders:update` | Requires `expected_version`; `draft` only |
| `POST` | `/sales/orders/{order_id}/confirm` | `sales:orders:confirm` | **Requires `Idempotency-Key`** + `expected_version`; locks order & readies Phase 3 |
| `POST` | `/sales/orders/{order_id}/cancel` | `sales:orders:cancel` | Requires `expected_version`; blocked `409` if `handed_off`/`invoiced` |
| `POST` | `/sales/orders/{order_id}/handoff-invoice` | `sales:orders:handoff_invoice` | **Requires `Idempotency-Key`** + `expected_version`; transitions `ready_for_invoicing` -> `handed_off` |
| `DELETE` | `/sales/orders/{order_id}` | `sales:orders:delete` | Unconfirmed draft/cancelled only (`409` if confirmed) |
| `POST` | `/sales/ownership/reassign` | `require_active_organization` | Service enforces `sales:quotations:assign` (`entity_type="quotation"`) or `sales:orders:assign` (`entity_type="order"`); validates target parent visibility |

### Sanitized `AUDIT-01` Events
All writes log allowlisted metadata (`id`, `quote_number`/`order_number`, `currency`, totals, `status`, `changed_fields` — never raw notes, rejection reasons, or terms text):
`sales.product.{created,updated,deleted}`, `sales.price_book.{created,updated,deleted}`, `sales.price_book_entry.{created,updated,deleted}`, `sales.deal_line.{created,updated,deleted}`, `sales.quotation.{created,updated,sent,accepted,rejected,revised,expired,cancelled,deleted,converted_to_order}`, `sales.order.{created,updated,confirmed,cancelled,deleted,invoice_handoff_triggered,invoiced}`, `sales.ownership.{unassigned_on_member_deactivation,bulk_reassigned}`.

---

## 7. Frontend Plan (R1/R2 Design System & Endpoint-Aligned Gating)

- **Shared Design System Only:** Reuses `AppShell`, `PageHeader`, `Breadcrumbs`, `FilterToolbar`, `SearchField`, `Select`, `DateInput`, `DataTable`, `Pagination`, `Card`, `Badge`, `Modal`, `ConfirmDialog`, `Toast`, `Skeleton`, `EmptyState`, `ErrorState`, and `tokens.css` (Light + Dark themes, `>= 44 px` touch targets on `< sm`, zero new dependencies).
- **Display & Cache Rules:** Monetary amounts always display `{currency} {amount}` in `tabular-nums` (never summed across currencies); accepted quotes and confirmed orders disable line/header inputs and show exact `409` Reload prompts; TanStack Query keys carry `[organizationId, membershipId, sessionId]` and abort/clear via `useAuth`.

### 7.1 Exact Screen & Action -> API -> Permission Matrix

| Screen / Control | API Endpoint(s) | Exact Permission Gate |
| :--- | :--- | :--- |
| Sidebar `"Products"` & `/sales/products` | `GET /sales/products`, `GET /sales/products/{product_id}` | `sales:products:read` |
| New / Edit / Delete Product buttons | `POST /sales/products`, `PATCH /sales/products/{product_id}`, `DELETE /sales/products/{product_id}` | `sales:products:manage` |
| Sidebar `"Price Books"` & `/sales/price-books` | `GET /sales/price-books`, `GET /sales/price-books/{price_book_id}` | `sales:price_books:read` |
| New / Edit / Delete Price Book & Entry buttons | `POST/PATCH/DELETE /sales/price-books*`, `POST/PATCH/DELETE /sales/price-books/{price_book_id}/entries*` | `sales:price_books:manage` |
| Live price resolution preview | `GET /sales/pricing/resolve` | `sales:products:read` **AND** `sales:price_books:read` |
| Deal Detail `"Line items"` section (`/crm/deals/[id]`) | `GET /crm/deals/{deal_id}/lines` | `crm:deals:read` \| `crm:deals:read_all` |
| Deal Detail Add / Edit / Remove Line (+ override fields) | `POST /crm/deals/{deal_id}/lines`, `PATCH/DELETE /crm/deals/{deal_id}/lines/{line_id}` | `crm:deals:update` **AND** `sales:products:read` (price/discount override fields unlocked only with `sales:quotations:override_price`; disabled on closed deals) |
| Deal Detail `"Create Quotation"` button | `POST /sales/quotations` (`copy_deal_lines=true`) | `sales:quotations:create` |
| Sidebar `"Quotations"` & `/sales/quotations`, `/sales/quotations/[id]` | `GET /sales/quotations`, `GET /sales/quotations/{quotation_id}` | `sales:quotations:read` \| `sales:quotations:read_all` |
| `"New Quotation"` button & form | `POST /sales/quotations` (`Idempotency-Key`; + `GET /sales/pricing/resolve` if `price_books:read`) | `sales:quotations:create` (+ `sales:quotations:override_price` for custom price/discount, + `sales:quotations:assign` to pick non-self owner) |
| Edit Draft / Lines / `"New Revision"` buttons | `PATCH /sales/quotations/{quotation_id}`, `POST/PATCH/DELETE .../lines*`, `POST .../revise` | `sales:quotations:update` (+ `sales:quotations:override_price` for custom price/discount) |
| `"Send Quotation"` button | `POST /sales/quotations/{quotation_id}/send` | `sales:quotations:send` |
| `"Accept Quotation"` button | `POST /sales/quotations/{quotation_id}/accept` (`Idempotency-Key`) | `sales:quotations:accept` |
| `"Reject Quotation"` & `"Cancel Quotation"` buttons | `POST /sales/quotations/{quotation_id}/reject`, `POST /sales/quotations/{quotation_id}/cancel` | `sales:quotations:reject` |
| `"Delete Quotation"` button | `DELETE /sales/quotations/{quotation_id}` | `sales:quotations:delete` |
| `"Convert to Order"` button (on accepted quote) | `POST /sales/quotations/{quotation_id}/convert-to-order` (`Idempotency-Key`) | (`sales:quotations:read` \| `sales:quotations:read_all`) **AND** `sales:orders:create` (+ `sales:orders:assign` to pick non-self owner) |
| Sidebar `"Orders"` & `/sales/orders`, `/sales/orders/[id]` | `GET /sales/orders`, `GET /sales/orders/{order_id}` | `sales:orders:read` \| `sales:orders:read_all` |
| `"New Order"` button & form | `POST /sales/orders` (`Idempotency-Key`) | `sales:orders:create` (+ `sales:quotations:override_price` for overrides, + `sales:orders:assign` to pick non-self owner) |
| Edit Draft / Order Lines controls | `PATCH /sales/orders/{order_id}`, `POST/PATCH/DELETE /sales/orders/{order_id}/lines*` | `sales:orders:update` (+ `sales:quotations:override_price` for overrides) |
| `"Confirm Order"` button | `POST /sales/orders/{order_id}/confirm` (`Idempotency-Key`) | `sales:orders:confirm` |
| `"Cancel Order"` button | `POST /sales/orders/{order_id}/cancel` | `sales:orders:cancel` |
| `"Hand Off for Invoicing"` button | `POST /sales/orders/{order_id}/handoff-invoice` (`Idempotency-Key`) | `sales:orders:handoff_invoice` |
| `"Delete Order"` button | `DELETE /sales/orders/{order_id}` | `sales:orders:delete` |
| Bulk Reassign Ownership control | `POST /sales/ownership/reassign` | `sales:quotations:assign` (quotations) / `sales:orders:assign` (orders) |

---

## 8. Verification & Test Plan

| Layer | Acceptance Coverage |
| :--- | :--- |
| **Backend Unit & API** | Exact money arithmetic with awkward decimals (`qty=3.3333`, `unit_price=19.9950`, `discount_pct=12.50`, checking `grand_total == subtotal_amount - discount_total`), numeric overflows (`unit_price > 9999999.9999`) & `>200` lines returning `422` (never `500`), per-product price resolution fall-through (`explicit book -> customer book -> default book -> product default_unit_price`, plus non-book-currency entry test), price/discount enforcement (`override_price` allowed vs `403` without it, `NULL max_discount_pct` denying `>0%` discount without override on both deal lines and quote lines, inactive product rejected `409` on new/changed lines while existing snapshots remain intact), deal `amount`/`currency` `409` lock while lines exist & unlock after deleting last line, `copy_deal_lines=true` quote creation without re-pricing & post-create independence, deal/account mismatch rejected on create/update and `409` on convert, UTC sequence first-of-year `000001` + Jan 1 rollover, daily Celery `expire_overdue_quotations` idempotency + nullable-actor `sales.quotation.expired` audit, quote cancel -> re-convert cycle, order cancel resetting `invoicing_status`/`fulfillment_status` + `sales.order.cancelled`, mandatory `Idempotency-Key` `400` on creates/accept/convert/confirm/handoff, `expected_version` `409`, `AUDIT-01` redaction, and member deactivation + bulk reassignment tests (verifying unassigned quote/order `read_all`-only visibility & deal reassignment not moving quotes). |
| **Live PostgreSQL (`app_runtime`)** | Migration `0014` up/down/up (`db_migrator`); fail-closed `FORCE RLS` (no-context `0` rows, `SET LOCAL row_security = off` -> `InsufficientPrivilege`); cross-tenant composite FKs (`ForeignKeyViolation`) on all parent/membership FKs; `CHECK (grand_total = subtotal_amount - discount_total)` & bound checks; concurrent `POST/PATCH /crm/deals/{id}/lines` vs `PATCH /crm/deals/{id}` & Kanban `move-stage` (`409` / zero deadlocks); concurrent `/accept`, `/convert-to-order`, `/confirm`, `/handoff-invoice` (`[200, 409]`); concurrent first-of-year `sales_number_sequences` (`000001`, `000002`, ...); full Rep A vs Rep B hidden Deal/Account non-disclosure matrix; `backfill_sales_2e.py --catalog-only` & `--all-orgs` idempotency. |
| **Frontend Jest & Chromium QA** | Exact screen/button permission matrix gating (Sales Rep, Read-Only, Sales Manager, Admin, custom `override_price` role), Deal line editor + locked Deal amount notice, Quote revision/accept/convert & Order confirm/cancel/handoff flows, `Idempotency-Key` headers, `409` reload, org-switch abort/cache clear, and full Chromium QA at `1920`, `1440`, `1280`, and `390 px` across Light and Dark themes. |

---

## 9. Phase 3 Handoffs (Inventory Reservation & Finance Invoicing)

1. **Inventory Stock Reservation & Release (Phase 3 Inventory):**
   - `POST /sales/orders/{id}/confirm` sets `fulfillment_status = 'ready_for_reservation'`, emits `sales.order.confirmed`, and exposes `get_confirmed_order_fulfillment_lines(session, tenant_id, order_id)` for Phase 3 warehouse reservations (`good` lines).
   - `POST /sales/orders/{id}/cancel` sets `fulfillment_status = 'cancelled'`, `invoicing_status = 'not_ready'`, and emits **`sales.order.cancelled`** (`(tenant_id, order_id, order_number, was_confirmed)`) so Phase 3 Inventory cleanly releases reservations made for that order.
2. **Finance AR Invoicing Handoff (Phase 3 Finance & Accounting):**
   - `POST /api/v1/sales/orders/{id}/handoff-invoice` (`sales:orders:handoff_invoice` + mandatory `Idempotency-Key`) transitions `invoicing_status` from `'ready_for_invoicing'` to `'handed_off'`, records `invoicing_handoff_at`, emits `sales.order.invoice_handoff_triggered`, and returns immutable `SalesOrderInvoiceHandoffRead`. Phase 3 Finance calls `record_order_invoiced(session, tenant_id, order_id, external_invoice_ref)` (`handed_off` -> `'invoiced'`) inside one ACID transaction.

---

## 10. Risks, Decided Architecture & Remaining Open Decisions

### 10.1 Key Technical Risks
1. **Cross-Module Deadlocks (`crm` <-> `sales`):** Mitigated by the unified lock order in §5.5 (`crm_deals` before `crm_accounts FOR SHARE`) and concurrency tests against `move_deal_stage` / `update_deal`.
2. **Commercial Snapshot Drift:** Mitigated by storing `sku_snapshot`, `name_snapshot`, `unit_price`, and line totals on `sales_quotation_lines` / `sales_order_lines` and locking accepted quotes / confirmed orders.
3. **Numbering Contention & Exhaustion:** Mitigated by allocating `sales_number_sequences` last inside the write transaction and enforcing mandatory `Idempotency-Key` on `POST /quotations` and `POST /orders`.

### 10.2 Final Decisions *(DECIDED)*

1. **Deal Amount Sync (`crm_deals.amount`):** **DECIDED (Yes).** While a deal has active `sales_deal_lines`, `crm_deals.amount` is recalculated automatically from active lines, and manual `crm_deals.amount` edits or `crm_deals.currency` changes return `409 Conflict`. Deleting the last active line keeps the current `crm_deals.amount` and unlocks manual edits again.
2. **Single-Currency Documents:** **DECIDED.** Strict single ISO 4217 currency per deal, quotation, and sales order (`422` on mismatch).
3. **Price Resolution Precedence:** **DECIDED.** Falls through per product: active explicit `price_book_id` -> active customer account book (`(tenant_id, account_id, currency)`) -> active org default book (`is_default=true`, no validity windows) -> `sales_products.default_unit_price` (`product.currency == currency` fallback only), with deterministic `(min_quantity DESC, unit_price ASC, id ASC)` tier selection and `(valid_from DESC NULLS LAST, code ASC, id ASC)` tie-break. Price book entries inherit their book's currency regardless of `sales_products.currency`.
4. **Revising Sent/Rejected Quotes:** **DECIDED.** Revise in place (`version_number + 1`) on the same `quote_number` prior to acceptance; copied lines keep their snapshot and are never re-priced.
5. **Pre-Tax Totals:** **DECIDED.** Net pre-tax commercial totals only in 2E; tax engines live in Phase 3 Finance.
6. **Sales Rep Authority & Quote Ownership:** **DECIDED.** Creator becomes initial owner (`owner_membership_id`); only `assign` allows assigning another owner. Deal reassignment does not move its quotes. Sales Reps default to `create`, `update`, and `send` on own quotes/orders; `accept`, `reject`, `confirm`, `cancel`, `handoff_invoice`, `assign`, `override_price`, and `delete` stay with Organization Admin and Sales Manager.
7. **Decoupled CRM Deal Won Close:** **DECIDED.** Accepting a quote or confirming an order does **not** auto-close the linked CRM deal as Won (`POST /crm/deals/{id}/close` stays explicit).
8. **Quotation Null `valid_until` & Deal Account Match:** **DECIDED (Amendments F & I).** `valid_until` stays nullable in the API; when `deal_id` is set, `quotation.account_id` (and `contact.account_id`) must match `deal.account_id` on create/update and is re-checked (`409`) on convert.

### 10.3 Remaining Open Decisions
None for Sub-Phase 2E backend implementation; all 8 architectural/behavioral decisions above are locked. *(Frontend UI default conveniences such as suggesting `today_utc + 30 days` in the quote form remain non-breaking client UX choices.)*
