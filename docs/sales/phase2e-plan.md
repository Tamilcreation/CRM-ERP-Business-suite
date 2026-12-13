# Phase 2 — Sub-Phase 2E Implementation Plan: Sales (Catalog, Pricing, Quotes & Orders)

> **Status:** Planning Reference (No application code, migrations, or RLS policies modified in this step).
>
> **Baseline:** `10efc48` on `main`, with [all three CI jobs green](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/49098060262) and Alembic head `20261211_0013`.
>
> **Dependencies:** [Module Roadmap](../requirements/module-roadmap.md), [Product Requirements](../requirements/product-requirements.md), [System Architecture](../architecture/system-architecture.md), [Database Design Guidelines](../database/database-design-guidelines.md), [Security Architecture](../security/security-architecture.md), [Tenant-Safe Schema Pattern](../tenant-safe-schema-pattern.md), [2B Plan §9.2](../crm/phase2b-plan.md#92-recommended-deferrals-do-not-build-in-2b), [2C Plan](../crm/phase2c-plan.md), and [2D Plan](../crm/phase2d-plan.md).

---

## 1. Scope & Deferrals

Sub-Phase 2E completes the **Sales** track of Phase 2 (*Revenue & Customer Operations*) inside the modular monolith (`backend/app/modules/sales/` and `frontend/app/(dashboard)/sales/`), connecting CRM Deals/Accounts/Contacts (2A–2D) to commercial quoting, order capture, and clean Phase 3 Inventory & Finance handoffs.

### 1.1 In Scope for 2E

1. **Product & Service Catalog (`sales_products`):** Tenant-scoped sellable catalog (SKU, name, description, `good` | `service` type, unit of measure, default unit price, ISO 4217 currency, active status).
2. **Price Books & Customer Pricing (`sales_price_books`, `sales_price_book_entries`):** Default organization price books, tiered quantity pricing (`min_quantity`), effective date windows (`valid_from`..`valid_to`), discount caps (`max_discount_pct`), and optional account-specific price books (`crm_accounts`) for customer-negotiated pricing.
3. **Deal Line Items (`sales_deal_lines`):** Attach catalog/priced line items to open `crm_deals` inside the CRM deal workspace with exact quantity/price/discount calculations and currency consistency.
4. **Quotations with Versions & Lines (`sales_quotations`, `sales_quotation_versions`, `sales_quotation_lines`):** Multi-revision quote lifecycle (`draft`, `sent`, `accepted`, `rejected`, `expired`, `cancelled`), immutable snapshotted version lines (`sku_snapshot`, `name_snapshot`, `unit_price`), per-tenant sequential quote numbers (`QT-YYYY-NNNNNN`), and atomic conversion from an accepted quotation into a sales order.
5. **Sales Orders & Lines (`sales_orders`, `sales_order_lines`):** Tenant-scoped sequential order numbers (`SO-YYYY-NNNNNN`), `draft` -> `confirmed` | `cancelled` lifecycle, strict post-confirmation immutability, and an explicit **Invoicing Handoff** contract (`invoicing_status`, `POST /sales/orders/{id}/handoff-invoice`, audit + internal handoff payload) plus fulfillment readiness metadata (`fulfillment_status`) for Phase 3.
6. **Per-Tenant Document Numbering (`sales_number_sequences`):** Concurrency-safe gap-minimized tenant numbering for quotations and sales orders under `FORCE ROW LEVEL SECURITY`.

### 1.2 Explicitly Out of Scope for 2E

- **Inventory Stock, Warehouses & Stock Reservations:** No warehouse masters, on-hand quantities, stock ledgers, lot/serial numbers, or live inventory reservation holds (Phase 3 Inventory consumes confirmed `sales_order_lines`).
- **Accounting Ledger Entries & General Ledger Postings:** No chart-of-accounts postings, revenue recognition journals, or COGS entries (Phase 3 Accounting).
- **Real Invoices, Credit Memos & Payments:** No AR invoice documents, payment allocations, dunning, or bank reconciliation (Phase 3 Finance creates AR invoices from the 2E invoicing handoff contract).
- **Automated Tax Engine:** No VAT/GST/sales-tax jurisdiction engine, nexus lookup, or tax-line ledger breakdown; 2E totals represent net commercial amounts prior to Phase 3 invoice tax calculation.
- **Multi-Step Approval Workflows:** No hierarchical approval chains, escalation queues, or margin-threshold routing; authorization uses single-step RBAC permissions (`sales:quotations:accept`, `sales:orders:confirm`).
- **Server-Side PDF Generation & S3 Attachments:** Deferred until a shared Phase 3/4 document/S3 service exists (browser print-friendly summary view only).
- **FX Rate Tables, Returns/RMAs, Commissions, or Subscriptions:** Deferred beyond Phase 2.

### 1.3 Module Boundary Rule (`crm` vs. `sales`)

Per [System Architecture §3.6](../architecture/system-architecture.md#3-core-architectural-principles), `backend/app/modules/sales/` must **not** reach directly into internal `crm` business workflows or mutate `crm` tables arbitrarily. Shared read-only visibility helpers (`crm/visibility.py` or a thin public CRM parent-resolution interface) resolve visible `CrmAccount`, `CrmContact`, and `CrmDeal` records for `sales` endpoints, while all cross-table relational integrity is enforced at the database layer through composite `(tenant_id, ...)` foreign keys.

---

## 2. Data Model (Tenant-Safe Schema Standard — New Migration `20261213_0014_sales_core`)

All tables in Sub-Phase 2E are created in a **single new Alembic migration** (`20261213_0014_sales_core`, revising `20261211_0013`) and **never** modify existing migrations (`0001`–`0013`) or existing RLS policies. Every table strictly follows [Tenant-Safe Schema Pattern](../tenant-safe-schema-pattern.md):
- `tenant_id UUID NOT NULL` FK -> `organizations(id) ON DELETE CASCADE` (indexed)
- Composite `UNIQUE (tenant_id, id)` target constraint on every parent-referenced table
- Composite foreign keys `FOREIGN KEY (tenant_id, <fk>) REFERENCES <parent>(tenant_id, id)`
- `ENABLE ROW LEVEL SECURITY` + `FORCE ROW LEVEL SECURITY` with `USING (tenant_id = current_app_tenant_id()) WITH CHECK (tenant_id = current_app_tenant_id())`
- Explicit `GRANT SELECT, INSERT, UPDATE, DELETE ... TO app_runtime` in migration `0014` (`db_migrator` retains table ownership)
- Monetary amounts stored strictly in `NUMERIC`: **`NUMERIC(18, 4)`** for `unit_price` and `quantity`, and **`NUMERIC(18, 2)`** for rounded line/header totals (`ROUND_HALF_UP`), paired with explicit ISO 4217 `currency CHAR(3)` validated against `validate_iso_currency` (`schemas.py`).

### 2.1 Table Specifications

#### A. `sales_number_sequences`
- Columns: `id` (UUID PK), `tenant_id` (UUID NOT NULL), `doc_type VARCHAR(24) NOT NULL` (`CHECK (doc_type IN ('quotation', 'sales_order'))`), `prefix VARCHAR(16) NOT NULL` (`'QT'` / `'SO'`), `seq_year INTEGER NOT NULL`, `last_number BIGINT NOT NULL DEFAULT 0` (`CHECK (last_number >= 0)`), `updated_at TIMESTAMPTZ NOT NULL`.
- Constraints: `UNIQUE (tenant_id, doc_type, seq_year)`.
- Concurrency: Sequence numbers are allocated **atomically** at the end of transaction validation via `INSERT ... ON CONFLICT (tenant_id, doc_type, seq_year) DO UPDATE SET last_number = sales_number_sequences.last_number + 1, updated_at = now() RETURNING last_number` under `FORCE RLS`, producing `f"{prefix}-{seq_year}-{next_num:06d}"`. On rollback, PostgreSQL rolls back the increment, keeping sequences gap-resistant and deadlock-free across concurrent requests.

#### B. `sales_products`
- Columns: `id` (UUID PK), `tenant_id`, `sku VARCHAR(64) NOT NULL`, `name VARCHAR(160) NOT NULL`, `description TEXT NULL` (`CHECK (description IS NULL OR char_length(description) <= 10000)`), `product_type VARCHAR(24) NOT NULL DEFAULT 'good'` (`CHECK (product_type IN ('good', 'service'))`), `unit_of_measure VARCHAR(24) NOT NULL DEFAULT 'unit'`, `default_unit_price NUMERIC(18, 4) NOT NULL DEFAULT 0` (`CHECK (default_unit_price >= 0)`), `currency CHAR(3) NOT NULL` (`CHECK (char_length(currency) = 3 AND currency = upper(currency))`), `is_active BOOLEAN NOT NULL DEFAULT true`, `TimestampMixin`, `AuditUserMixin`, `SoftDeleteMixin`.
- Constraints/Indexes: `UNIQUE (tenant_id, id)`; partial unique `uq_sales_products_tenant_lower_sku` on `(tenant_id, lower(sku)) WHERE deleted_at IS NULL`.

#### C. `sales_price_books` & `sales_price_book_entries`
- **`sales_price_books`:** `id`, `tenant_id`, `name VARCHAR(120) NOT NULL`, `code VARCHAR(48) NOT NULL`, `account_id UUID NULL` (composite FK -> `crm_accounts` `ON DELETE RESTRICT`), `currency CHAR(3) NOT NULL`, `is_default BOOLEAN NOT NULL DEFAULT false`, `is_active BOOLEAN NOT NULL DEFAULT true`, `valid_from DATE NULL`, `valid_to DATE NULL`, `version INTEGER NOT NULL DEFAULT 1` (`CHECK (version >= 1)`), `TimestampMixin`, `AuditUserMixin`, `SoftDeleteMixin`.
  - Partial unique indexes (`WHERE deleted_at IS NULL`): `(tenant_id, lower(code))` and `(tenant_id, currency) WHERE is_default = true AND deleted_at IS NULL` (at most one active default book per currency).
  - Checks: `valid_to IS NULL OR valid_from IS NULL OR valid_to >= valid_from`; `NOT (is_default AND account_id IS NOT NULL)` (customer-specific books cannot be tenant defaults).
- **`sales_price_book_entries`:** `id`, `tenant_id`, `price_book_id UUID NOT NULL` (composite FK -> `sales_price_books` `ON DELETE CASCADE`), `product_id UUID NOT NULL` (composite FK -> `sales_products` `ON DELETE RESTRICT`), `min_quantity NUMERIC(18, 4) NOT NULL DEFAULT 1` (`CHECK (min_quantity > 0)`), `unit_price NUMERIC(18, 4) NOT NULL` (`CHECK (unit_price >= 0)`), `max_discount_pct NUMERIC(5, 2) NULL` (`CHECK (max_discount_pct IS NULL OR (max_discount_pct >= 0 AND max_discount_pct <= 100))`), `is_active BOOLEAN NOT NULL DEFAULT true`, `TimestampMixin`, `AuditUserMixin`, `SoftDeleteMixin`.
  - Partial unique index (`WHERE deleted_at IS NULL`): `(tenant_id, price_book_id, product_id, min_quantity)`.

#### D. `sales_deal_lines`
- Columns: `id`, `tenant_id`, `deal_id UUID NOT NULL` (composite FK -> `crm_deals` `ON DELETE CASCADE`), `product_id UUID NOT NULL` (composite FK -> `sales_products` `ON DELETE RESTRICT`), `price_book_entry_id UUID NULL` (composite FK -> `sales_price_book_entries` `ON DELETE RESTRICT`), `line_number INTEGER NOT NULL` (`CHECK (line_number >= 1)`), `description VARCHAR(500) NULL`, `quantity NUMERIC(18, 4) NOT NULL` (`CHECK (quantity > 0)`), `unit_price NUMERIC(18, 4) NOT NULL` (`CHECK (unit_price >= 0)`), `discount_pct NUMERIC(5, 2) NOT NULL DEFAULT 0` (`CHECK (discount_pct >= 0 AND discount_pct <= 100)`), `line_total NUMERIC(18, 2) NOT NULL` (`CHECK (line_total >= 0)`), `currency CHAR(3) NOT NULL`, `TimestampMixin`, `AuditUserMixin`, `SoftDeleteMixin`.
- Constraints/Indexes: `UNIQUE (tenant_id, id)`; partial unique `uq_sales_deal_lines_order` on `(tenant_id, deal_id, line_number) WHERE deleted_at IS NULL`; lookup index `(tenant_id, deal_id, line_number)`.

#### E. `sales_quotations`, `sales_quotation_versions`, `sales_quotation_lines`
- **`sales_quotations`:** `id`, `tenant_id`, `quote_number VARCHAR(32) NOT NULL`, `deal_id UUID NULL` (composite FK -> `crm_deals`), `account_id UUID NOT NULL` (composite FK -> `crm_accounts`), `contact_id UUID NULL` (composite FK -> `crm_contacts`), `owner_membership_id UUID NULL` (composite FK -> `organization_memberships`), `price_book_id UUID NULL` (composite FK -> `sales_price_books`), `status VARCHAR(24) NOT NULL DEFAULT 'draft'` (`CHECK (status IN ('draft', 'sent', 'accepted', 'rejected', 'expired', 'cancelled'))`), `current_version_number INTEGER NOT NULL DEFAULT 1` (`CHECK (current_version_number >= 1)`), `currency CHAR(3) NOT NULL`, `valid_until DATE NULL`, `sent_at TIMESTAMPTZ NULL`, `accepted_at TIMESTAMPTZ NULL`, `rejected_at TIMESTAMPTZ NULL`, `rejection_reason VARCHAR(500) NULL`, `notes TEXT NULL` (`CHECK (notes IS NULL OR char_length(notes) <= 10000)`), `version INTEGER NOT NULL DEFAULT 1` (`CHECK (version >= 1)`), `TimestampMixin`, `AuditUserMixin`, `SoftDeleteMixin`.
  - Partial unique index: `(tenant_id, quote_number) WHERE deleted_at IS NULL`.
  - Checks: `(status = 'accepted' AND accepted_at IS NOT NULL) OR (status <> 'accepted' AND accepted_at IS NULL)`; `(status = 'rejected' AND rejection_reason IS NOT NULL) OR (status <> 'rejected')`.
- **`sales_quotation_versions`:** `id`, `tenant_id`, `quotation_id UUID NOT NULL` (composite FK -> `sales_quotations` `ON DELETE CASCADE`), `version_number INTEGER NOT NULL` (`CHECK (version_number >= 1)`), `status VARCHAR(24) NOT NULL DEFAULT 'draft'` (`CHECK (status IN ('draft', 'issued', 'accepted', 'superseded'))`), `currency CHAR(3) NOT NULL`, `subtotal_amount NUMERIC(18, 2) NOT NULL DEFAULT 0` (`>= 0`), `discount_total NUMERIC(18, 2) NOT NULL DEFAULT 0` (`>= 0`), `grand_total NUMERIC(18, 2) NOT NULL DEFAULT 0` (`>= 0`), `terms_text TEXT NULL` (`<= 10000`), `created_by_membership_id UUID NULL` (composite FK -> `organization_memberships`), `issued_at TIMESTAMPTZ NULL`, `created_at`, `updated_at`.
  - Constraints: `UNIQUE (tenant_id, id)`, `UNIQUE (tenant_id, quotation_id, version_number)`.
- **`sales_quotation_lines`:** `id`, `tenant_id`, `quotation_version_id UUID NOT NULL` (composite FK -> `sales_quotation_versions` `ON DELETE CASCADE`), `product_id UUID NULL` (composite FK -> `sales_products` `ON DELETE RESTRICT`), `line_number INTEGER NOT NULL` (`>= 1`), `sku_snapshot VARCHAR(64) NULL`, `name_snapshot VARCHAR(160) NOT NULL`, `description_snapshot TEXT NULL` (`<= 10000`), `unit_of_measure VARCHAR(24) NOT NULL`, `quantity NUMERIC(18, 4) NOT NULL` (`> 0`), `unit_price NUMERIC(18, 4) NOT NULL` (`>= 0`), `discount_pct NUMERIC(5, 2) NOT NULL DEFAULT 0` (`[0..100]`), `line_total NUMERIC(18, 2) NOT NULL` (`>= 0`), `currency CHAR(3) NOT NULL`.
  - Constraints: `UNIQUE (tenant_id, id)`, `UNIQUE (tenant_id, quotation_version_id, line_number)`.

#### F. `sales_orders` & `sales_order_lines`
- **`sales_orders`:** `id`, `tenant_id`, `order_number VARCHAR(32) NOT NULL`, `quotation_id UUID NULL` (composite FK -> `sales_quotations`), `quotation_version_id UUID NULL` (composite FK -> `sales_quotation_versions`), `deal_id UUID NULL` (composite FK -> `crm_deals`), `account_id UUID NOT NULL` (composite FK -> `crm_accounts`), `contact_id UUID NULL` (composite FK -> `crm_contacts`), `owner_membership_id UUID NULL` (composite FK -> `organization_memberships`), `status VARCHAR(24) NOT NULL DEFAULT 'draft'` (`CHECK (status IN ('draft', 'confirmed', 'cancelled'))`), `invoicing_status VARCHAR(24) NOT NULL DEFAULT 'not_ready'` (`CHECK (invoicing_status IN ('not_ready', 'ready_for_invoicing', 'handed_off', 'invoiced'))`), `fulfillment_status VARCHAR(24) NOT NULL DEFAULT 'pending'` (`CHECK (fulfillment_status IN ('pending', 'ready_for_reservation', 'cancelled'))`), `currency CHAR(3) NOT NULL`, `subtotal_amount NUMERIC(18, 2) NOT NULL DEFAULT 0` (`>= 0`), `discount_total NUMERIC(18, 2) NOT NULL DEFAULT 0` (`>= 0`), `grand_total NUMERIC(18, 2) NOT NULL DEFAULT 0` (`>= 0`), `confirmed_at TIMESTAMPTZ NULL`, `confirmed_by_membership_id UUID NULL` (composite FK -> `organization_memberships`), `invoicing_handoff_at TIMESTAMPTZ NULL`, `external_invoice_ref VARCHAR(64) NULL`, `notes TEXT NULL` (`<= 10000`), `version INTEGER NOT NULL DEFAULT 1` (`>= 1`), `TimestampMixin`, `AuditUserMixin`, `SoftDeleteMixin`.
  - Partial unique indexes (`WHERE deleted_at IS NULL`): `(tenant_id, order_number)` and `(tenant_id, quotation_id) WHERE quotation_id IS NOT NULL` (at most one active order per accepted quote).
  - Checks: `(status = 'confirmed' AND confirmed_at IS NOT NULL) OR (status <> 'confirmed')`; `(invoicing_status IN ('handed_off', 'invoiced') AND status = 'confirmed' AND invoicing_handoff_at IS NOT NULL) OR (invoicing_status NOT IN ('handed_off', 'invoiced'))`.
- **`sales_order_lines`:** `id`, `tenant_id`, `order_id UUID NOT NULL` (composite FK -> `sales_orders` `ON DELETE CASCADE`), `quotation_line_id UUID NULL` (composite FK -> `sales_quotation_lines` `ON DELETE RESTRICT`), `product_id UUID NULL` (composite FK -> `sales_products` `ON DELETE RESTRICT`), `line_number INTEGER NOT NULL` (`>= 1`), `sku_snapshot VARCHAR(64) NULL`, `name_snapshot VARCHAR(160) NOT NULL`, `description_snapshot TEXT NULL` (`<= 10000`), `unit_of_measure VARCHAR(24) NOT NULL`, `quantity NUMERIC(18, 4) NOT NULL` (`> 0`), `unit_price NUMERIC(18, 4) NOT NULL` (`>= 0`), `discount_pct NUMERIC(5, 2) NOT NULL DEFAULT 0` (`[0..100]`), `line_total NUMERIC(18, 2) NOT NULL` (`>= 0`), `currency CHAR(3) NOT NULL`.
  - Constraints: `UNIQUE (tenant_id, id)`, `UNIQUE (tenant_id, order_id, line_number)`.

### 2.2 Entity Relationship Diagram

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
    sales_quotations ||--o| sales_orders : converts_to
    sales_quotation_versions ||--o{ sales_orders : accepted_snapshot
    crm_accounts ||--o{ sales_orders : order_account
    crm_deals ||--o{ sales_orders : optional_deal
    sales_orders ||--o{ sales_order_lines : line_items
    sales_quotation_lines ||--o{ sales_order_lines : copied_from
    sales_products ||--o{ sales_order_lines : catalog_ref
```

---

## 3. Permissions, Role Mappings & Backfill

### 3.1 `SALES_2E_PERMISSIONS` (`<module>:<resource>:<action>`)

| Permission Code | Purpose |
| :--- | :--- |
| `sales:products:read` | View product/service catalog items |
| `sales:products:manage` | Create, update, deactivate, and delete catalog products |
| `sales:price_books:read` | View standard and accessible customer price books and entries |
| `sales:price_books:manage` | Create, update, and delete price books and pricing entries |
| `sales:quotations:read` | View own (and parent-visible) quotations and quote versions |
| `sales:quotations:read_all` | View all tenant quotations (gated on parent CRM record visibility) |
| `sales:quotations:create` | Create draft quotations and new quote versions |
| `sales:quotations:update` | Edit draft quotations/lines and submit revisions |
| `sales:quotations:send` | Mark draft quotation/version as sent to customer |
| `sales:quotations:accept` | Mark sent quotation as accepted (locks commercial snapshot) |
| `sales:quotations:reject` | Mark sent quotation as rejected with reason or cancel |
| `sales:quotations:delete` | Soft-delete draft/cancelled quotations |
| `sales:orders:read` | View own (and parent-visible) sales orders |
| `sales:orders:read_all` | View all tenant sales orders (gated on parent CRM record visibility) |
| `sales:orders:create` | Create draft sales orders or convert accepted quotations |
| `sales:orders:update` | Edit draft order notes/lines prior to confirmation |
| `sales:orders:confirm` | Confirm a draft sales order (locks order and readies handoff) |
| `sales:orders:cancel` | Cancel a draft or un-handed-off order |
| `sales:orders:handoff_invoice` | Trigger invoicing handoff on a confirmed order |
| `sales:orders:delete` | Soft-delete unconfirmed draft/cancelled sales orders |

*(Note: Deal line item CRUD reuses `crm:deals:read` and `crm:deals:update` plus `sales:products:read` / `sales:price_books:read` where referencing catalog items, preserving existing CRM deal ownership controls.)*

### 3.2 Default Role Mapping

| Role | Grants |
| :--- | :--- |
| **Organization Admin** | All `SALES_2E_PERMISSIONS` |
| **Sales Manager** | All `SALES_2E_PERMISSIONS` |
| **Sales Rep** | `sales:products:read`, `sales:price_books:read`, `sales:quotations:read`, `create`, `update`, `send`, `sales:orders:read`, `create`, `update` *(no `read_all`, `manage`, `accept`, `reject`, `confirm`, `cancel`, `handoff_invoice`, or `delete` by default; Admin may opt in via custom role)* |
| **Read-Only** | `sales:products:read`, `sales:price_books:read`, `sales:quotations:read`, `sales:quotations:read_all`, `sales:orders:read`, `sales:orders:read_all` |
| **Member** | None |

### 3.3 Backfill & Catalog Readiness (`backfill_sales_2e.py`)

Follows the exact [2D Backfill CLI](../../backend/app/scripts/backfill_crm_2d.py) architecture:
1. **`python -m app.scripts.backfill_sales_2e --catalog-only`:** Connects via `migration_database_url` (`db_migrator`), upserts `SALES_2E_PERMISSIONS` into global `permissions` (`ON CONFLICT (code) DO NOTHING`), and verifies `sales_permissions_present(session)` before application rollout or CI tenant bootstrap.
2. **`python -m app.scripts.backfill_sales_2e --all-orgs` / `--tenant-id <UUID>`:** Uses `discover_active_organizations` (`POSTGRES_USER`/`POSTGRES_PASSWORD`, failing closed with exit code `1` if `FORCE RLS` blocks discovery), opens one transaction per active non-deleted organization with `set_tenant_context(session, tid)`, locks the organization row `FOR UPDATE`, and synchronizes `SALES_2E_PERMISSIONS` onto canonical system roles (`organization_admin`, `sales_manager`, `sales_rep`, `read_only`) while preserving custom roles.
3. **Output & Readiness:** Reports non-negative `organizations_processed`, `permissions_added`, `roles_created`, `grants_added`, returns `0` additions on a second execution, and rejects empty `--all-orgs` discovery. Extend `/api/v1/health/ready` (or startup probe check matching `report_permissions_present`) to flag missing `SALES_2E_PERMISSIONS` cleanly with `503`.

---

## 4. Record-Level Visibility & Non-Disclosure

Every query runs as `app_runtime` inside `set_tenant_context(session, tenant_id)` under PostgreSQL `FORCE ROW LEVEL SECURITY` and inherits CRM Deal and Account rules from [crm/visibility.py](../../backend/app/modules/crm/visibility.py):

1. **Deal Line Items (`sales_deal_lines`):** Visible **if and only if** the parent `CrmDeal` passes `apply_crm_visibility_filter(..., CrmDeal, principal, read_all_permission="crm:deals:read_all")`. Hidden deal -> identical `404 Not Found` on list, get, create, update, delete.
2. **Quotations & Sales Orders (`sales_quotations`, `sales_orders`):**
   - Caller must hold `sales:<resource>:read` or `sales:<resource>:read_all`, **AND** every linked CRM parent (`account_id`, plus `deal_id` if non-null, plus `contact_id` if non-null) must exist (`deleted_at IS NULL`) and pass its own `apply_crm_visibility_filter` predicate (`crm:accounts:read`/`read_all`, `crm:deals:read`/`read_all`, `crm:contacts:read`/`read_all`).
   - Without `sales:<resource>:read_all`, caller must additionally satisfy `owner_membership_id == principal.membership_id`.
   - With `sales:<resource>:read_all`, the **parent visibility gate still applies** when the caller lacks `crm:accounts:read_all` or `crm:deals:read_all` (mirroring 2C's parent-gate rule for tasks).
3. **Customer Price Books (`sales_price_books` where `account_id IS NOT NULL`):** Visible only when `CrmAccount` passes `apply_crm_visibility_filter`; global price books (`account_id IS NULL`) require only `sales:price_books:read`.
4. **Non-Disclosure Contract:** Creating, reading, updating, deleting, sending, accepting, confirming, or filtering against any hidden, deleted, or cross-tenant Deal, Account, Contact, Quotation, or Order returns identical generic `404 Not Found` (never `403`, never leaking `meta.total`, labels, currencies, or line counts). Contact/Account/Deal links obey 2B consistency (`contact.account_id` must match `account_id` and `deal.account_id` when linked -> `400`/`409` without hidden-record disclosure).

---

## 5. Status Lifecycles, Locking Order & Immutability

### 5.1 Deal Line Items -> Deal Amount Sync
- Adding, updating, or deleting `sales_deal_lines` requires the deal to be **open** (`closed_at IS NULL` -> `409 Conflict` on closed deals) and passes `deal_expected_version` (`409` on mismatch).
- When `sales_deal_lines` are active on a deal, `crm_deals.amount` is recalculated inside the same transaction as `SUM(line_total)` (`ROUND_HALF_UP`), incrementing `crm_deals.version += 1`; every line currency must equal `crm_deals.currency` (`422` otherwise).

### 5.2 Quotations (`sales_quotations` & `sales_quotation_versions`)
- **Transitions:**
  - `draft` -> `sent` (`POST /quotations/{id}/send`, requires >= 1 line on active version, sets `sent_at`, freezes `sales_quotation_versions.status = 'issued'`)
  - `sent` -> `accepted` (`POST /quotations/{id}/accept`, sets `accepted_at = now()`, `status = 'accepted'`, version -> `'accepted'`; rejects expired quote where `valid_until < current_utc_date()` with `409`)
  - `sent` -> `rejected` (`POST /quotations/{id}/reject`, requires non-blank `rejection_reason`, sets `rejected_at`)
  - `draft` | `sent` | `rejected` -> `cancelled` (`POST /quotations/{id}/cancel`)
  - `sent` | `rejected` | `expired` -> `draft` via `POST /quotations/{id}/revise` (marks prior version `'superseded'`, creates `version_number + 1` in `'draft'`, resets `status = 'draft'`, clears `sent_at`/`rejected_at`)
- **Immutability:** Once `status == 'accepted'`, quote header, versions, lines, prices, and terms are **strictly immutable** (`PATCH`, line edits, `/revise`, and `DELETE` return `409 Conflict`).
- **Quote -> Order Conversion (`POST /quotations/{id}/convert-to-order`):** Requires `status == 'accepted'`, copies `account_id`, `contact_id`, `deal_id`, `currency`, `owner_membership_id`, and exact `sales_quotation_lines` snapshots into a new `draft` `sales_order` (`1` order per accepted quote enforced by `uq_sales_orders_tenant_quotation`).

### 5.3 Sales Orders (`sales_orders`)
- **Transitions:**
  - `draft` -> `confirmed` (`POST /orders/{id}/confirm`, requires >= 1 line, sets `confirmed_at = now()`, `confirmed_by_membership_id`, `invoicing_status = 'ready_for_invoicing'`, `fulfillment_status = 'ready_for_reservation'`)
  - `draft` | `confirmed` -> `cancelled` (`POST /orders/{id}/cancel`; **blocked with `409`** if `invoicing_status IN ('handed_off', 'invoiced')`)
  - `confirmed` (`invoicing_status == 'ready_for_invoicing'`) -> `invoicing_status = 'handed_off'` (`POST /orders/{id}/handoff-invoice`, sets `invoicing_handoff_at = now()`)
- **Immutability:** Once `status == 'confirmed'`, order header, currency, account, deal, lines, quantities, unit prices, and discounts are **strictly immutable** (`PATCH` / line changes / `DELETE` return `409 Conflict`).

### 5.4 Concurrency, `expected_version`, `Idempotency-Key` & Lock Order
- Every state-changing `PATCH` and lifecycle action (`send`, `accept`, `reject`, `revise`, `convert-to-order`, `confirm`, `cancel`, `handoff-invoice`) requires **`expected_version: int = Field(ge=1)`**, raising **`409 Conflict`** on mismatch.
- **`Idempotency-Key`:** **Optional** on `POST /sales/products`, `POST /sales/price-books`, `POST /sales/quotations`, `POST /sales/orders`; **REQUIRED (`400 Bad Request` if omitted)** on irreversible financial/lifecycle boundaries: `POST /quotations/{id}/accept`, `POST /quotations/{id}/convert-to-order`, `POST /orders/{id}/confirm`, and `POST /orders/{id}/handoff-invoice` (reusing `idempotency_keys` with `FORCE RLS`, `422` payload mismatch, `409` in-flight).
- **Invariant Lock Order (Parent-First, Ascending ID):**
  `idempotency_keys` -> `crm_accounts` -> `crm_deals` -> `crm_contacts` -> `sales_price_books` -> `sales_products` (sorted `id ASC`) -> `sales_quotations` -> `sales_quotation_versions` -> `sales_orders` -> `sales_number_sequences` (sequence increment runs **only after** all domain checks and parent locks succeed).

---

## 6. API Design, Validation & Audit Events (`/api/v1/...`)

- All POST/PATCH/action schemas use `ConfigDict(extra="forbid")` (`Sales2ERequest`), strip optional text, and apply `_reject_explicit_null` on non-nullable PATCH fields while clearing explicit `null` optional fields via `model_fields_set`.
- Pagination matches `crm/router.py` (`limit: Query(default=50, ge=1, le=100)`, `offset: Query(default=0, ge=0, le=2**63 - 1)`, `PaginatedResponse[T]`); text query `q` capped at `max_length=200` with `escape_like_pattern`.

| Resource / Route | Methods & Actions | Required Permission(s) |
| :--- | :--- | :--- |
| `/api/v1/sales/products` | `GET`, `POST`, `GET/{id}`, `PATCH/{id}`, `DELETE/{id}` | `sales:products:read` / `sales:products:manage` |
| `/api/v1/sales/price-books` | `GET`, `POST`, `GET/{id}`, `PATCH/{id}`, `DELETE/{id}`, `POST/{id}/entries`, `PATCH/{id}/entries/{eid}`, `DELETE/{id}/entries/{eid}` | `sales:price_books:read` / `sales:price_books:manage` |
| `/api/v1/sales/pricing/resolve` | `GET` (`product_id`, `quantity`, `account_id?`, `price_book_id?`, `currency`) | `sales:products:read` + `sales:price_books:read` |
| `/api/v1/crm/deals/{deal_id}/lines` | `GET`, `POST`, `PATCH/{line_id}`, `DELETE/{line_id}` | `crm:deals:read` / `crm:deals:update` (+ `sales:products:read`) |
| `/api/v1/sales/quotations` | `GET`, `POST`, `GET/{id}`, `PATCH/{id}`, `DELETE/{id}`, `/lines` CRUD, `/send`, `/accept`, `/reject`, `/revise`, `/cancel`, `/convert-to-order` | `sales:quotations:*` + `sales:orders:create` (on convert) |
| `/api/v1/sales/orders` | `GET`, `POST`, `GET/{id}`, `PATCH/{id}`, `DELETE/{id}`, `/lines` CRUD, `/confirm`, `/cancel`, `/handoff-invoice` | `sales:orders:*` |

### Sanitized `AUDIT-01` Events
All audit records use `record_audit_event` with strict metadata allowlists (ids, document numbers, currency, totals, status transitions, `changed_fields` — **never** free-form customer notes, terms text, or raw rejection text):
`sales.product.{created,updated,deleted}`, `sales.price_book.{created,updated,deleted}`, `sales.price_book_entry.{created,updated,deleted}`, `sales.deal_line.{created,updated,deleted}`, `sales.quotation.{created,updated,sent,accepted,rejected,revised,cancelled,deleted,converted_to_order}`, `sales.order.{created,updated,confirmed,cancelled,deleted,invoice_handoff_triggered,invoiced}`.

---

## 7. Frontend Plan (R1/R2 Design System & Components)

- **Navigation & Routing:** Add a `"Sales"` sidebar group in `AppShell` (`Products` at `/sales/products`, `Price Books` at `/sales/price-books`, `Quotations` at `/sales/quotations`, `Orders` at `/sales/orders`), each gated by its matching `sales:*:read` permission, plus `Quote` / `Order` detail routes (`/sales/quotations/[id]`, `/sales/orders/[id]`) and a `"Line items & Quotes"` section inside `/crm/deals/[id]`. Direct URL access renders `AccessDenied` when unauthorized.
- **Shared R1/R2 Components Only (Zero New Dependencies):** `PageHeader`, `Breadcrumbs`, `FilterToolbar`, `SearchField`, `Select`, `DateInput`, `DataTable`, `Pagination`, `Card`, `Badge`, `Modal`, `ConfirmDialog`, `Toast`, `Skeleton`, `EmptyState`, `ErrorState`, using semantic CSS tokens (`tokens.css`) across Light and Dark themes (`>= 44 px` touch targets on `< sm`).
- **Domain UX & Safety Rules:**
  - Every currency figure renders explicitly as `{currency} {amount}` in `tabular-nums`; list footers/cards never sum mixed currencies.
  - Accepted quotations and confirmed orders disable line/header edits in UI, show immutable status `Badge`s, and render `"Convert to Order"` or `"Hand Off for Invoicing"` controls gated by exact permissions (`sales:orders:create`, `sales:orders:handoff_invoice`) behind `ConfirmDialog` + generated `Idempotency-Key`.
  - Version conflict (`409`) displays exact API message with one-click refetch/reload; tenant-prefixed TanStack Query keys + `useAuth` cancellation protect against stale responses during organization switches.

---

## 8. Verification & Test Plan

| Layer | Coverage |
| :--- | :--- |
| **Backend Unit & API** | Decimal `ROUND_HALF_UP` totals, currency mismatch `422`, `extra="forbid"` & `model_fields_set` null clearing, quote revision/accept/reject/expiry transitions, immutable accepted quotes & confirmed orders (`409`), deal line sync & closed-deal blocking, `Idempotency-Key` required `400`/replay `200`/`422`/`409`, `AUDIT-01` redaction, permission matrix. |
| **Live PostgreSQL (`app_runtime`)** | Migration `0014` up/down/up reversibility (`db_migrator`); fail-closed `FORCE RLS` (unset context `0` rows, `SET LOCAL row_security = off` -> `InsufficientPrivilege`); cross-tenant composite FK checks (`ForeignKeyViolation`) on every parent & membership FK; concurrent `/accept`, `/convert-to-order`, `/confirm`, `/handoff-invoice` (`[200, 409]`); race-safe `sales_number_sequences` under `asyncio.gather`; full Rep A vs Rep B hidden Deal/Account non-disclosure matrix; `backfill_sales_2e.py --catalog-only` & `--all-orgs` idempotency (`0` second-run inserts). |
| **Frontend Jest & Chromium QA** | Navigation & route gating, Deal lines + Quote + Order forms & immutable views, `409` reload, `Idempotency-Key` transmission, org-switch cache clearing, and full Chromium regression at `1920`, `1440`, `1280`, and `390 px` across Light and Dark themes (`Admin`, `Sales Manager`, `Sales Rep`, `Read-Only`). |

---

## 9. Phase 3 Handoffs (Inventory Reservation & Finance Invoicing)

Sub-Phase 2E keeps Phase 3 completely decoupled while providing concrete, transaction-safe integration seams in `backend/app/modules/sales/`:

1. **Inventory Stock Reservation Handoff (Phase 3 Inventory):**
   - Upon `POST /sales/orders/{id}/confirm`, `sales_orders.fulfillment_status` becomes `'ready_for_reservation'` and emits an internal domain event `sales.order.confirmed` carrying `(tenant_id, order_id, order_number)`.
   - Phase 3 Inventory will read immutable confirmed lines via a public `sales` service contract (`get_confirmed_order_fulfillment_lines(session, tenant_id, order_id)`) returning `(order_line_id, product_id, sku_snapshot, product_type, quantity, unit_of_measure)` — skipping `service` lines and reserving physical `good` SKUs against Phase 3 `inv_warehouses` without modifying 2E unit prices or order totals.
2. **Finance AR Invoicing Handoff (Phase 3 Finance & Accounting):**
   - `POST /api/v1/sales/orders/{id}/handoff-invoice` (gated by `sales:orders:handoff_invoice` + mandatory `Idempotency-Key`, valid only when `status == 'confirmed'` and `invoicing_status == 'ready_for_invoicing'`) locks the order `FOR UPDATE`, transitions `invoicing_status -> 'handed_off'`, records `invoicing_handoff_at`, emits `sales.order.invoice_handoff_triggered` (audit + internal domain event), and returns a self-contained `SalesOrderInvoiceHandoffRead` snapshot (`order_id`, `order_number`, `account_id`, `contact_id`, `deal_id`, `currency`, `subtotal_amount`, `discount_total`, `grand_total`, immutable `lines[]`).
   - Phase 3 Finance/AR will consume that snapshot to create draft/posted AR invoices, then call a dedicated `sales` public service hook `record_order_invoiced(session, tenant_id, order_id, external_invoice_ref)` (validating `invoicing_status == 'handed_off'`, transitioning to `'invoiced'`, and storing `external_invoice_ref`) in the same ACID transaction (`System Architecture §1`).

---

## 10. Risks & Open Decisions

### 10.1 Key Technical Risks
1. **Cross-Module Boundary Leakage (`crm` <-> `sales`):** Importing internal `crm` services directly could trigger circular imports or bypass visibility predicates. *Mitigation:* expose parent resolution (`resolve_visible_account`, `resolve_visible_deal`, `resolve_visible_contact`) cleanly from `crm/visibility.py` and keep `sales` write operations scoped strictly in `backend/app/modules/sales/`.
2. **Quotation Snapshot Drift:** Product descriptions or price book prices edited after a quote is sent could silently alter historical offers. *Mitigation:* always copy `sku_snapshot`, `name_snapshot`, `unit_price`, and totals into `sales_quotation_lines` / `sales_order_lines` at creation/revision time and never re-price `sent`, `accepted`, or `confirmed` records from catalog edits.
3. **Concurrent Number Generation & Lock Contention:** Updating a shared `sales_number_sequences` row early in a slow request locks subsequent creates. *Mitigation:* allocate the sequence number only as the **final write step** right before inserting the document header.

### 10.2 Open Decisions (With Recommended Answers)

1. **Deal Amount Synchronization with `sales_deal_lines`:** Should `sales_deal_lines` overwrite `crm_deals.amount` automatically?
   - **Recommended:** Yes — when a deal has at least one active `sales_deal_lines` row, recompute `crm_deals.amount = SUM(line_total)` inside the same transaction (locking `crm_deals` first and bumping `crm_deals.version`). CRM-only deals with zero lines continue using manual `crm_deals.amount`.
2. **Single-Currency vs. Mixed-Currency Lines:** May one quotation or sales order mix line currencies?
   - **Recommended:** Strict single currency per document (`422` if a product/price book currency mismatches header `currency` or linked open deal currency), keeping totals exact without FX conversion.
3. **Price Resolution Precedence:** How should `GET /sales/pricing/resolve` select a unit price when both customer price books, a selected price book, and catalog defaults exist?
   - **Recommended:** Precedence order for active entries matching `currency` and `valid_from <= today <= valid_to` (picking highest `min_quantity <= requested_qty`): (1) explicit `price_book_id` if provided, else (2) active customer price book matching `account_id`, else (3) org default price book for `currency`, else (4) `sales_products.default_unit_price` when product currency matches.
4. **Revising Sent/Rejected Quotes (`revise` vs. Clone):** Should `revise` add a new `sales_quotation_versions` row under the same `quote_number` or create a new quotation ID?
   - **Recommended:** Add `version_number + 1` on the same quotation (`quote_number` stays `QT-YYYY-NNNNNN` with `current_version_number` display `v2`) before acceptance; once `accepted`, modifications require creating a separate quotation.
5. **Pre-Tax Totals vs. Manual Tax Field:** Should 2E store a manual flat tax field or keep net pre-tax amounts only?
   - **Recommended:** Net pre-tax commercial totals only in 2E (`subtotal_amount`, `discount_total`, `grand_total`); Phase 3 Finance owns tax calculation when generating AR invoices.
6. **Sales Rep Authority on `accept` and `confirm`:** Can Sales Reps accept quotes or confirm orders by default?
   - **Recommended:** No — Sales Reps default to `create`, `update`, and `send` on own quotes/orders; `accept`, `reject`, `confirm`, `cancel`, and `handoff_invoice` default to Organization Admin and Sales Manager (grantable to opt-in custom roles).
7. **Coupling `crm_deals` Win/Close State with Quote Acceptance / Order Confirmation:** Should accepting a quote or confirming an order automatically close the linked CRM deal as Won?
   - **Recommended:** No — keep `POST /crm/deals/{id}/close` (`win_loss_reason` required) decoupled so Sales Managers/Reps explicitly control CRM deal close without blocking order capture or breaking deal reopen rules.
