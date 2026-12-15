# Phase 3 — Sub-Phase 3B Implementation Plan: Procurement

> **Status:** Planning Draft (Docs only — no application code, migrations, or RLS policies modified; awaiting review and resolution of Open Decisions §11.2 before 3B backend implementation begins).
>
> **Baseline:** `f1f31eb` on `main`, with all three CI jobs green ([CI run 49582158712](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/49582158712)) and Alembic head `20261214_0015` ([`20261214_0015_inventory_core.py`](../../backend/migrations/versions/20261214_0015_inventory_core.py)).
>
> **Dependencies:** [Phase 3 Plan](phase3-plan.md), [Phase 2E Plan](../sales/phase2e-plan.md), [Project Status](../PROJECT_STATUS.md), [Module Roadmap](../requirements/module-roadmap.md), [Tenant-Safe Schema Pattern](../tenant-safe-schema-pattern.md), and [Design System](../design/design-system.md).

---

## 1. Scope & Deferrals

Sub-Phase 3B delivers the **Procurement** domain (`backend/app/modules/procurement/` and `frontend/app/(dashboard)/procurement/`), connecting internal purchasing requests and supplier orders to physical receiving in 3A Inventory (`inv_warehouses`, `inv_stock_balances`, `inv_stock_ledger`) and catalog SKUs in Sales 2E (`sales_products`).

### 1.1 In Scope for 3B

1. **Suppliers (`proc_suppliers`):** Tenant-wide vendor master records (`code`, `name`, `legal_name`, email/phone/website, primary contact fields, structured `address` JSONB, `payment_terms_days`, `payment_terms_label`, ISO 4217 `currency`, `is_active`, nullable 3C tax placeholders, deletion guards).
2. **Purchase Requisitions (`proc_requisitions`, `proc_requisition_lines`, `PR-YYYY-NNNNNN`):** Internal purchase requests referencing active `good` or `service` items from `sales_products` (up to `200` lines), optional target receiving `warehouse_id` (`inv_warehouses`), `needed_by_date`, single ISO 4217 `currency`, single-step `submit` → `approve` | `reject` lifecycle with Segregation of Duties (SoD), and `convert-to-po` conversion into a draft PO.
3. **Purchase Orders (`proc_purchase_orders`, `proc_purchase_order_lines`, `PO-YYYY-NNNNNN`):** Commercial supplier commitments (`draft` → `approved` → `sent` → `partially_received` → `received` | `closed` | `cancelled`), exact decimal net pricing (`unit_cost` `NUMERIC(18, 4)`, `discount_pct` `NUMERIC(5, 2)`, totals `NUMERIC(18, 2)` via `ROUND_HALF_UP`), per-line `over_receipt_tolerance_pct`, single currency per PO, target `warehouse_id`, optional `requisition_id` link, and SoD approval guard.
4. **Goods Receipt Notes & Reversals (`proc_goods_receipts`, `proc_goods_receipt_lines`, `GRN-YYYY-NNNNNN`; `proc_goods_receipt_reversals`, `proc_goods_receipt_reversal_lines`, `RTS-YYYY-NNNNNN`):** Physical receiving of `good` PO lines into 3A `inv_warehouses` (`draft` → `posted`), partial and multi-GRN receiving against `approved` / `sent` / `partially_received` POs, over-receipt tolerance enforcement, atomic inbound `inv_stock_ledger` (`movement_type = 'receipt'`) posting with PO-line `unit_cost` + Weighted Average Cost (`wac_unit_cost`) updates on `inv_stock_balances`, and immutable Return-to-Supplier reversals (`RTS-YYYY-NNNNNN`) for posted GRNs.
5. **Per-Tenant Document Numbering (`proc_number_sequences`):** Race-safe per-tenant, per-UTC-calendar-year numbering starting at `1` (`PR-YYYY-000001`, `PO-YYYY-000001`, `GRN-YYYY-000001`, `RTS-YYYY-000001`).
6. **Organization Procurement Policy (`organization_settings`):** `allow_self_approval_procurement` (boolean, default `false` — enforces SoD) and `default_over_receipt_tolerance_pct` (`NUMERIC(5, 2)`, default `0.00`).
7. **CSV Exports & Sanitized Audits:** Formula-escaped CSV exports (5,000-row cap, Redis rate-limit) for Suppliers, Purchase Orders, and Goods Receipts, plus `AUDIT-01` metadata-only audit events.

### 1.2 Explicitly Out of Scope for 3B (Do Not Build)

- **AP Bills / Vendor Invoices (`BILL-YYYY-NNNNNN`) & 3-Way Match (PO vs. GRN vs. Bill):** Deferred to **Sub-Phase 3D**.
- **Supplier Payments, Allocations, Debit/Credit Memos & Aging Reports:** Deferred to **Sub-Phase 3D**.
- **General Ledger (GL) Postings, Chart of Accounts, Fiscal Periods & GRNI Accrual Journals:** Deferred to **Sub-Phases 3C and 3D**.
- **GST / VAT / Tax Calculation Engine (`CGST`, `SGST`, `IGST`, TDS/withholding, tax-line breakdowns):** Deferred to **Sub-Phases 3C and 3D** (subject to the pre-3C GST & INR gate); all 3B PR/PO amounts are **pre-tax net procurement totals** only.
- **Multi-Step / Hierarchical / Amount-Threshold Approval Workflows:** No multi-level approval chains or routing rules; PR and PO approvals are strictly a single `approve` step with SoD enforcement.
- **Supplier Portal / External Vendor Login / Automated Outbound Emailing:** `POST /procurement/orders/{id}/send` marks the PO `sent` internally with `sent_at` and audit logging (mirroring Sales 2E quotations `/send`).
- **S3 / MinIO File Attachments (vendor quotes, packing slips, delivery challans):** Deferred beyond Phase 3B.
- **Multi-Currency FX Rate Tables, Landed Costs, Lot/Serial/Expiry Tracking, Blanket POs & Dropship:** Deferred beyond Phase 3B.

---

## 2. Data Model (New Migration `20261215_0016_procurement_core`)

> **Non-Negotiable Constraints:**
> - Never edit existing migrations (`0001`–`0015`) or existing RLS policies. All 3B schema changes ship in **one new Alembic migration** (`20261215_0016_procurement_core`, `down_revision = "20261214_0015"`), executed strictly as `db_migrator`.
> - Every new tenant-scoped table conforms strictly to [Tenant-Safe Schema Pattern](../tenant-safe-schema-pattern.md): `tenant_id UUID NOT NULL` FK → `organizations(id) ON DELETE CASCADE`, `UNIQUE (tenant_id, id)` target constraints, composite `(tenant_id, <fk>)` foreign keys, `ENABLE` + `FORCE ROW LEVEL SECURITY` (`tenant_id = current_app_tenant_id()`), and explicit `app_runtime` grants (`SELECT, INSERT, UPDATE, DELETE` on mutable tables; `SELECT, INSERT` + immutability trigger on `proc_goods_receipt_reversals` and `proc_goods_receipt_reversal_lines`).
> - Preflight checks in `upgrade()` verify unique `(tenant_id, id)` on referenced parents (`organizations`, `organization_memberships`, `inv_warehouses`, `sales_products`) and confirm no 3B columns/tables exist yet.

### 2.1 Numeric Bounds, Line Caps & Exact Money Arithmetic

Aligned with [Phase 2E Plan §2.1](../sales/phase2e-plan.md#21-numeric-bounds-line-caps--exact-money-arithmetic-aligned-across-pydantic-service--postgresql) and [3A `common.py`](../../backend/app/modules/inventory/common.py), enforced identically in Pydantic v2, service logic (`422`), and PostgreSQL `CHECK` constraints:

- **`MAX_LINES_PER_DOCUMENT = 200`** across `proc_requisition_lines`, `proc_purchase_order_lines`, `proc_goods_receipt_lines`, and `proc_goods_receipt_reversal_lines` (`CHECK (line_number >= 1 AND line_number <= 200)`).
- **`quantity`, `quantity_received`, `quantity_returned` (`NUMERIC(18, 4)`):** `> 0` and `<= 1000000` (`1,000,000.0000`), rounded `ROUND_HALF_UP` to 4 decimals.
- **`unit_cost` & `estimated_unit_cost` (`NUMERIC(18, 4)`):** `>= 0` and `<= 9999999.9999`, rounded `ROUND_HALF_UP` to 4 decimals.
- **`discount_pct` & `over_receipt_tolerance_pct` (`NUMERIC(5, 2)`):** `>= 0` and `<= 100`.
- **Line & Header Totals (`NUMERIC(18, 2)`):**
  1. `gross = (quantity * unit_cost).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)`
  2. `line_discount = (gross * discount_pct / Decimal("100")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)`
  3. `line_total = gross - line_discount`
  4. `subtotal_amount = sum(gross)`, `discount_total = sum(line_discount)`, `grand_total = subtotal_amount - discount_total`
  5. Enforced by DB `CHECK (grand_total = subtotal_amount - discount_total AND discount_total <= subtotal_amount)` on `proc_purchase_orders`.
- **ISO 4217 Currency (`CHAR(3)`):** Validated via `validate_iso_currency` (`CHECK (char_length(currency) = 3 AND currency = upper(currency))`).

### 2.2 Extensions to Existing Tables (In Migration `0016`)

1. **`organization_settings`:**
   - `allow_self_approval_procurement BOOLEAN NOT NULL DEFAULT false`
   - `default_over_receipt_tolerance_pct NUMERIC(5, 2) NOT NULL DEFAULT 0.00` (`CHECK (default_over_receipt_tolerance_pct >= 0 AND default_over_receipt_tolerance_pct <= 100)`)
2. **`inv_stock_balances` (3A WAC Support):**
   - `wac_unit_cost NUMERIC(18, 4) NULL` (`CHECK (wac_unit_cost IS NULL OR (wac_unit_cost >= 0 AND wac_unit_cost <= 9999999.9999))`)
   - `cost_currency VARCHAR(3) NULL` (`CHECK (cost_currency IS NULL OR (char_length(cost_currency) = 3 AND cost_currency = upper(cost_currency)))`)
   - `CHECK (wac_unit_cost IS NULL OR cost_currency IS NOT NULL)`
3. **`inv_stock_ledger` (3A Constraint Extension & Composite FK Target):**
   - `UNIQUE (tenant_id, id)` (`uq_inv_stock_ledger_tenant_id_id`) so `proc_goods_receipt_lines` and `proc_goods_receipt_reversal_lines` can reference `inv_stock_ledger(tenant_id, id)` via composite FK.
   - Replace `ck_inv_stock_ledger_movement_type_valid` to add `'receipt'` and `'return_to_supplier'`.
   - Replace `ck_inv_stock_ledger_reference_type_valid` to add `'goods_receipt'` and `'grn_reversal'`.
   - *(All additions and constraint replacements reverse cleanly to the exact 3A definitions in `downgrade()`.)*

### 2.3 New Procurement Tables (`proc_*`)

#### A. `proc_number_sequences`
| Column | Type & Nullability | Default / Rule | Notes |
| :--- | :--- | :--- | :--- |
| `id` | `UUID NOT NULL PK` | UUIDv4 | `UUIDPrimaryKeyMixin` |
| `tenant_id` | `UUID NOT NULL` | FK `organizations(id) ON DELETE CASCADE` | Indexed |
| `doc_type` | `VARCHAR(24) NOT NULL` | `CHECK (doc_type IN ('requisition', 'purchase_order', 'goods_receipt', 'grn_reversal'))` | Sequence discriminator |
| `prefix` | `VARCHAR(16) NOT NULL` | `'PR' \| 'PO' \| 'GRN' \| 'RTS'` | Document prefix |
| `seq_year` | `INTEGER NOT NULL` | `CHECK (seq_year >= 2020 AND seq_year <= 9999)` | UTC calendar year |
| `last_number` | `BIGINT NOT NULL` | `1`, `CHECK (last_number >= 1)` | Atomic `ON CONFLICT DO UPDATE` |
| `updated_at` | `TIMESTAMPTZ NOT NULL` | `now()` | |

Constraints: `UNIQUE (tenant_id, doc_type, seq_year)`.

#### B. `proc_suppliers` *(Tenant-Wide Directory)*
| Column | Type & Nullability | Default / Rule | Notes |
| :--- | :--- | :--- | :--- |
| `id` | `UUID NOT NULL PK` | UUIDv4 | `UUIDPrimaryKeyMixin` |
| `tenant_id` | `UUID NOT NULL` | FK `organizations(id) ON DELETE CASCADE` | Indexed |
| `code` | `VARCHAR(32) NOT NULL` | Trimmed uppercase `^[A-Za-z0-9_-]+$` | e.g. `SUP-ACME` |
| `name` | `VARCHAR(160) NOT NULL` | Trimmed non-empty | Display name |
| `legal_name` | `VARCHAR(200) NULL` | `NULL` | Legal entity name |
| `email` | `VARCHAR(320) NULL` | `NULL` | Primary vendor email |
| `phone` | `VARCHAR(40) NULL` | `NULL` | Primary vendor phone |
| `website` | `VARCHAR(255) NULL` | `NULL` | Vendor website URL |
| `contact_name` | `VARCHAR(120) NULL` | `NULL` | Primary contact person |
| `contact_email` | `VARCHAR(320) NULL` | `NULL` | Contact email |
| `contact_phone` | `VARCHAR(40) NULL` | `NULL` | Contact phone |
| `address` | `JSONB NULL` | `NULL` | Structured address dict |
| `payment_terms_days` | `INTEGER NOT NULL` | `30`, `CHECK (payment_terms_days >= 0 AND payment_terms_days <= 365)` | Net days |
| `payment_terms_label` | `VARCHAR(64) NULL` | `NULL` | e.g. `Net 30`, `Due on Receipt` |
| `currency` | `CHAR(3) NOT NULL` | Org `default_currency` default | `CHECK (char_length(currency) = 3 AND currency = upper(currency))` |
| `tax_id` | `VARCHAR(64) NULL` | `NULL` | **Nullable 3C tax placeholder** (GSTIN/VAT/EIN; unvalidated until 3C GST gate) |
| `tax_registration_type` | `VARCHAR(32) NULL` | `NULL` | **Nullable 3C tax placeholder** (e.g. regular/composition/foreign; no enum CHECK until 3C) |
| `country_code` | `CHAR(2) NULL` | `NULL` | **Nullable 3C tax placeholder** (`CHECK (country_code IS NULL OR (char_length(country_code) = 2 AND country_code = upper(country_code)))`) |
| `state_code` | `VARCHAR(16) NULL` | `NULL` | **Nullable 3C tax placeholder** (place-of-supply for CGST/SGST vs IGST) |
| `notes` | `TEXT NULL` | `NULL` | `CHECK (notes IS NULL OR char_length(notes) <= 10000)` |
| `is_active` | `BOOLEAN NOT NULL` | `true` | `false` blocks new PR/PO links |
| `version` | `INTEGER NOT NULL` | `1`, `CHECK (version >= 1)` | Optimistic concurrency |
| `TimestampMixin`, `AuditUserMixin`, `SoftDeleteMixin` | | | `deleted_at` |

Constraints & Indexes:
- `UNIQUE (tenant_id, id)`
- Partial unique index `(tenant_id, lower(code)) WHERE deleted_at IS NULL`
- Index `(tenant_id, is_active, name) WHERE deleted_at IS NULL`

#### C. `proc_requisitions` & `proc_requisition_lines` (`PR-YYYY-NNNNNN`)
- **`proc_requisitions`:** `id`, `tenant_id`, `pr_number VARCHAR(32) NOT NULL`, `requester_membership_id UUID NOT NULL` (composite FK → `organization_memberships` `ON DELETE RESTRICT`), `warehouse_id UUID NULL` (composite FK → `inv_warehouses` `ON DELETE RESTRICT`), `status VARCHAR(24) NOT NULL DEFAULT 'draft'` (`CHECK (status IN ('draft', 'submitted', 'approved', 'rejected', 'converted'))`), `currency CHAR(3) NOT NULL`, `needed_by_date DATE NULL`, `justification TEXT NULL` (`<= 10000`), `estimated_total NUMERIC(18, 2) NOT NULL DEFAULT 0` (`>= 0`), `submitted_at TIMESTAMPTZ NULL`, `approved_at TIMESTAMPTZ NULL`, `approved_by_membership_id UUID NULL` (composite FK → `organization_memberships` `ON DELETE RESTRICT`), `rejected_at TIMESTAMPTZ NULL`, `rejected_by_membership_id UUID NULL` (composite FK → `organization_memberships` `ON DELETE RESTRICT`), `rejection_reason VARCHAR(500) NULL`, `converted_at TIMESTAMPTZ NULL`, `version INTEGER NOT NULL DEFAULT 1` (`>= 1`), `TimestampMixin`, `AuditUserMixin`, `SoftDeleteMixin`.
  - Checks:
    - `(status = 'rejected' AND rejection_reason IS NOT NULL) OR (status <> 'rejected')`
    - `(status IN ('approved', 'converted') AND approved_at IS NOT NULL AND approved_by_membership_id IS NOT NULL) OR (status NOT IN ('approved', 'converted'))`
  - Partial unique index `(tenant_id, pr_number) WHERE deleted_at IS NULL`; lookup indexes `(tenant_id, status, requester_membership_id) WHERE deleted_at IS NULL`.
- **`proc_requisition_lines`:** `id`, `tenant_id`, `requisition_id UUID NOT NULL` (composite FK → `proc_requisitions` `ON DELETE CASCADE`), `line_number INTEGER NOT NULL` (`1..200`), `product_id UUID NOT NULL` (composite FK → `sales_products` `ON DELETE RESTRICT`), `suggested_supplier_id UUID NULL` (composite FK → `proc_suppliers` `ON DELETE RESTRICT`), `sku_snapshot VARCHAR(64) NOT NULL`, `name_snapshot VARCHAR(160) NOT NULL`, `product_type_snapshot VARCHAR(24) NOT NULL` (`CHECK (product_type_snapshot IN ('good', 'service'))`), `unit_of_measure VARCHAR(24) NOT NULL`, `quantity NUMERIC(18, 4) NOT NULL` (`> 0 AND <= 1000000`), `estimated_unit_cost NUMERIC(18, 4) NOT NULL DEFAULT 0` (`>= 0 AND <= 9999999.9999`), `line_total NUMERIC(18, 2) NOT NULL` (`>= 0`), `currency CHAR(3) NOT NULL`, `notes VARCHAR(500) NULL`.
  - Constraints: `UNIQUE (tenant_id, id)`, `UNIQUE (tenant_id, requisition_id, line_number)`.

#### D. `proc_purchase_orders` & `proc_purchase_order_lines` (`PO-YYYY-NNNNNN`)
- **`proc_purchase_orders`:** `id`, `tenant_id`, `po_number VARCHAR(32) NOT NULL`, `supplier_id UUID NOT NULL` (composite FK → `proc_suppliers` `ON DELETE RESTRICT`), `requisition_id UUID NULL` (composite FK → `proc_requisitions` `ON DELETE RESTRICT`), `warehouse_id UUID NOT NULL` (composite FK → `inv_warehouses` `ON DELETE RESTRICT`), `creator_membership_id UUID NOT NULL` (composite FK → `organization_memberships` `ON DELETE RESTRICT`), `status VARCHAR(24) NOT NULL DEFAULT 'draft'` (`CHECK (status IN ('draft', 'approved', 'sent', 'partially_received', 'received', 'cancelled', 'closed'))`), `currency CHAR(3) NOT NULL`, `payment_terms_days INTEGER NOT NULL DEFAULT 30` (`0..365`), `expected_delivery_date DATE NULL`, `subtotal_amount NUMERIC(18, 2) NOT NULL DEFAULT 0`, `discount_total NUMERIC(18, 2) NOT NULL DEFAULT 0`, `grand_total NUMERIC(18, 2) NOT NULL DEFAULT 0`, `approved_at TIMESTAMPTZ NULL`, `approved_by_membership_id UUID NULL` (composite FK → `organization_memberships` `ON DELETE RESTRICT`), `sent_at TIMESTAMPTZ NULL`, `closed_at TIMESTAMPTZ NULL`, `closed_reason VARCHAR(255) NULL`, `cancelled_at TIMESTAMPTZ NULL`, `cancellation_reason VARCHAR(255) NULL`, `notes TEXT NULL` (`<= 10000`), `version INTEGER NOT NULL DEFAULT 1` (`>= 1`), `TimestampMixin`, `AuditUserMixin`, `SoftDeleteMixin`.
  - Checks:
    - `grand_total = subtotal_amount - discount_total AND discount_total <= subtotal_amount`
    - `(status IN ('approved', 'sent', 'partially_received', 'received') AND approved_at IS NOT NULL AND approved_by_membership_id IS NOT NULL) OR (status IN ('draft', 'cancelled', 'closed'))`
  - Partial unique indexes (`WHERE deleted_at IS NULL`):
    - `(tenant_id, po_number)`
    - `(tenant_id, requisition_id) WHERE requisition_id IS NOT NULL AND status <> 'cancelled' AND deleted_at IS NULL` (cancelling a draft/unreceived PO frees the approved PR for re-conversion, matching Sales 2E `sales_orders.quotation_id`).
- **`proc_purchase_order_lines`:** `id`, `tenant_id`, `purchase_order_id UUID NOT NULL` (composite FK → `proc_purchase_orders` `ON DELETE CASCADE`), `requisition_line_id UUID NULL` (composite FK → `proc_requisition_lines` `ON DELETE RESTRICT`), `product_id UUID NOT NULL` (composite FK → `sales_products` `ON DELETE RESTRICT`), `line_number INTEGER NOT NULL` (`1..200`), `sku_snapshot VARCHAR(64) NOT NULL`, `name_snapshot VARCHAR(160) NOT NULL`, `product_type_snapshot VARCHAR(24) NOT NULL` (`CHECK (product_type_snapshot IN ('good', 'service'))`), `unit_of_measure VARCHAR(24) NOT NULL`, `quantity NUMERIC(18, 4) NOT NULL` (`> 0 AND <= 1000000`), `received_qty NUMERIC(18, 4) NOT NULL DEFAULT 0` (`>= 0`), `over_receipt_tolerance_pct NUMERIC(5, 2) NOT NULL DEFAULT 0` (`0..100`), `unit_cost NUMERIC(18, 4) NOT NULL` (`>= 0 AND <= 9999999.9999`), `discount_pct NUMERIC(5, 2) NOT NULL DEFAULT 0` (`0..100`), `line_total NUMERIC(18, 2) NOT NULL` (`>= 0`), `currency CHAR(3) NOT NULL`.
  - Checks:
    - `CHECK (received_qty >= 0 AND received_qty <= round(quantity * (1 + over_receipt_tolerance_pct / 100.0), 4))`
    - `CHECK (product_type_snapshot = 'good' OR received_qty = 0)` (DB-level guard ensuring `'service'` lines never accumulate `received_qty`)
  - Constraints: `UNIQUE (tenant_id, id)`, `UNIQUE (tenant_id, purchase_order_id, line_number)`.

#### E. `proc_goods_receipts` & `proc_goods_receipt_lines` (`GRN-YYYY-NNNNNN`)
- **`proc_goods_receipts`:** `id`, `tenant_id`, `grn_number VARCHAR(32) NOT NULL`, `purchase_order_id UUID NOT NULL` (composite FK → `proc_purchase_orders` `ON DELETE RESTRICT`), `supplier_id UUID NOT NULL` (composite FK → `proc_suppliers` `ON DELETE RESTRICT`), `warehouse_id UUID NOT NULL` (composite FK → `inv_warehouses` `ON DELETE RESTRICT`), `receiver_membership_id UUID NOT NULL` (composite FK → `organization_memberships` `ON DELETE RESTRICT`), `status VARCHAR(24) NOT NULL DEFAULT 'draft'` (`CHECK (status IN ('draft', 'posted'))`), `supplier_delivery_ref VARCHAR(64) NULL`, `received_date DATE NOT NULL`, `posted_at TIMESTAMPTZ NULL`, `posted_by_membership_id UUID NULL` (composite FK → `organization_memberships` `ON DELETE RESTRICT`), `notes TEXT NULL` (`<= 10000`), `version INTEGER NOT NULL DEFAULT 1` (`>= 1`), `TimestampMixin`, `AuditUserMixin`, `SoftDeleteMixin`.
  - Checks: `(status = 'posted' AND posted_at IS NOT NULL AND posted_by_membership_id IS NOT NULL) OR (status = 'draft')`.
  - Partial unique index `(tenant_id, grn_number) WHERE deleted_at IS NULL`; index `(tenant_id, purchase_order_id, status) WHERE deleted_at IS NULL`.
- **`proc_goods_receipt_lines`:** `id`, `tenant_id`, `goods_receipt_id UUID NOT NULL` (composite FK → `proc_goods_receipts` `ON DELETE CASCADE`), `po_line_id UUID NOT NULL` (composite FK → `proc_purchase_order_lines` `ON DELETE RESTRICT`), `product_id UUID NOT NULL` (composite FK → `sales_products` `ON DELETE RESTRICT`), `line_number INTEGER NOT NULL` (`1..200`), `sku_snapshot VARCHAR(64) NOT NULL`, `name_snapshot VARCHAR(160) NOT NULL`, `unit_of_measure VARCHAR(24) NOT NULL`, `quantity_received NUMERIC(18, 4) NOT NULL` (`> 0 AND <= 1000000`), `returned_qty NUMERIC(18, 4) NOT NULL DEFAULT 0` (`CHECK (returned_qty >= 0 AND returned_qty <= quantity_received)`), `unit_cost NUMERIC(18, 4) NOT NULL` (`>= 0 AND <= 9999999.9999`), `currency CHAR(3) NOT NULL`, `ledger_entry_id UUID NULL` (composite FK → `inv_stock_ledger(tenant_id, id)` `ON DELETE RESTRICT`).
  - Constraints: `UNIQUE (tenant_id, id)`, `UNIQUE (tenant_id, goods_receipt_id, line_number)`, `UNIQUE (tenant_id, goods_receipt_id, po_line_id)`.

#### F. `proc_goods_receipt_reversals` & `proc_goods_receipt_reversal_lines` (`RTS-YYYY-NNNNNN`, Append-Only)
- **`proc_goods_receipt_reversals`:** `id`, `tenant_id`, `reversal_number VARCHAR(32) NOT NULL`, `goods_receipt_id UUID NOT NULL` (composite FK → `proc_goods_receipts` `ON DELETE RESTRICT`), `purchase_order_id UUID NOT NULL` (composite FK → `proc_purchase_orders` `ON DELETE RESTRICT`), `warehouse_id UUID NOT NULL` (composite FK → `inv_warehouses` `ON DELETE RESTRICT`), `actor_membership_id UUID NOT NULL` (composite FK → `organization_memberships` `ON DELETE RESTRICT`), `reason VARCHAR(255) NOT NULL`, `posted_at TIMESTAMPTZ NOT NULL DEFAULT now()`, `created_at TIMESTAMPTZ NOT NULL DEFAULT now()`, `created_by UUID NULL`.
  - DB-enforced immutability: `GRANT SELECT, INSERT ON proc_goods_receipt_reversals TO app_runtime` (no `UPDATE` or `DELETE`) + trigger rejecting `UPDATE`/`DELETE`.
  - Unique: `UNIQUE (tenant_id, id)`, `UNIQUE (tenant_id, reversal_number)`.
- **`proc_goods_receipt_reversal_lines`:** `id`, `tenant_id`, `reversal_id UUID NOT NULL` (composite FK → `proc_goods_receipt_reversals` `ON DELETE CASCADE`), `grn_line_id UUID NOT NULL` (composite FK → `proc_goods_receipt_lines` `ON DELETE RESTRICT`), `po_line_id UUID NOT NULL` (composite FK → `proc_purchase_order_lines` `ON DELETE RESTRICT`), `product_id UUID NOT NULL` (composite FK → `sales_products` `ON DELETE RESTRICT`), `line_number INTEGER NOT NULL` (`1..200`), `quantity_returned NUMERIC(18, 4) NOT NULL` (`> 0 AND <= 1000000`), `unit_cost NUMERIC(18, 4) NOT NULL`, `currency CHAR(3) NOT NULL`, `ledger_entry_id UUID NOT NULL` (composite FK → `inv_stock_ledger(tenant_id, id)` `ON DELETE RESTRICT`).
  - DB-enforced immutability: `GRANT SELECT, INSERT ... TO app_runtime` + trigger rejecting `UPDATE`/`DELETE`.

#### G. Entity Relationship Diagram (3B)

```mermaid
erDiagram
    organizations ||--o{ proc_number_sequences : scopes
    organizations ||--o{ proc_suppliers : owns
    proc_suppliers ||--o{ proc_requisition_lines : suggested_for
    inv_warehouses ||--o{ proc_requisitions : target_warehouse
    sales_products ||--o{ proc_requisition_lines : requests
    proc_requisitions ||--o{ proc_requisition_lines : contains
    proc_requisitions ||--o| proc_purchase_orders : converts_to_active
    proc_suppliers ||--o{ proc_purchase_orders : supplied_by
    inv_warehouses ||--o{ proc_purchase_orders : receives_into
    proc_purchase_orders ||--o{ proc_purchase_order_lines : contains
    proc_requisition_lines ||--o{ proc_purchase_order_lines : sourced_from
    sales_products ||--o{ proc_purchase_order_lines : orders
    proc_purchase_orders ||--o{ proc_goods_receipts : receives_via
    proc_suppliers ||--o{ proc_goods_receipts : from_supplier
    inv_warehouses ||--o{ proc_goods_receipts : into_warehouse
    proc_goods_receipts ||--o{ proc_goods_receipt_lines : contains
    proc_purchase_order_lines ||--o{ proc_goods_receipt_lines : fulfills
    inv_stock_ledger ||--o| proc_goods_receipt_lines : posts_inbound
    proc_goods_receipts ||--o{ proc_goods_receipt_reversals : reversed_by
    proc_goods_receipt_reversals ||--o{ proc_goods_receipt_reversal_lines : contains
    proc_goods_receipt_lines ||--o{ proc_goods_receipt_reversal_lines : returns
    inv_stock_ledger ||--o| proc_goods_receipt_reversal_lines : posts_outbound
```

---

## 3. Document Lifecycles, Tolerance, Service Products & Receiving Rules

### 3.1 Purchase Requisition (`PR`) Lifecycle

States: `draft`, `submitted`, `approved`, `rejected`, `converted`.

| From | Action / Endpoint | To | Guards & Side Effects |
| :--- | :--- | :--- | :--- |
| *(new)* | `POST /requisitions` | `draft` | `>= 1` line (`<= 200`); active `sales_products`; active `inv_warehouses` (if set); allocates `PR-YYYY-NNNNNN`. |
| `draft` | `PATCH /requisitions/{id}` | `draft` | Requires `expected_version`; edits header/lines. Non-draft → `409 Conflict`. |
| `draft` | `DELETE /requisitions/{id}` | *(soft-deleted)* | Draft or rejected only (`409` if `submitted`, `approved`, or `converted`). |
| `draft` | `POST /requisitions/{id}/submit` | `submitted` | Requires `expected_version`, `>= 1` line, sets `submitted_at`. |
| `submitted` | `POST /requisitions/{id}/approve` | `approved` | Requires `expected_version`, `procurement:requisitions:approve`; **SoD check:** `requester_membership_id != principal.membership_id` unless `allow_self_approval_procurement == True` (`403` otherwise). |
| `submitted` | `POST /requisitions/{id}/reject` | `rejected` | Requires `expected_version` + non-empty `rejection_reason` (`<= 500`); terminal (no further edits/convert). |
| `approved` | `POST /requisitions/{id}/convert-to-po` | `converted` | Requires `Idempotency-Key` + `expected_version`; creates `draft` `PO-YYYY-NNNNNN` copying PR lines (`unit_cost` from `estimated_unit_cost` or payload override); sets `converted_at`. If that PO is later `cancelled` before receiving, the partial unique index frees the PR? *Decision:* PR stays `converted` once converted (a user may create a fresh PR if needed) OR remains `converted` and PO itself is re-creatable directly. Keeping PR `converted` as terminal avoids ambiguous double-conversion audit trails. |

### 3.2 Purchase Order (`PO`) Lifecycle

States: `draft`, `approved`, `sent`, `partially_received`, `received`, `cancelled`, `closed`.

| From | Action / Endpoint | To | Guards & Side Effects |
| :--- | :--- | :--- | :--- |
| *(new)* | `POST /orders` | `draft` | Requires `Idempotency-Key`, active `supplier_id`, active `warehouse_id`, `>= 1` active product line (`<= 200`); allocates `PO-YYYY-NNNNNN`; inherits supplier `payment_terms_days` / `currency` if omitted. |
| `draft` | `PATCH /orders/{id}` | `draft` | Requires `expected_version`; edits header/lines (`409` once non-draft). |
| `draft` | `DELETE /orders/{id}` | *(soft-deleted)* | `draft` or `cancelled` (with 0 GRNs) only (`409` otherwise). |
| `draft` | `POST /orders/{id}/approve` | `approved` | Requires `Idempotency-Key` + `expected_version`; **SoD check:** `creator_membership_id != principal.membership_id` unless `allow_self_approval_procurement == True` (`403` otherwise); locks commercial terms, prices, currency, warehouse, and lines. |
| `approved` | `POST /orders/{id}/send` | `sent` | Requires `Idempotency-Key` + `expected_version`; sets `sent_at` (internal mark-as-sent). |
| `approved` \| `sent` \| `partially_received` | *(on GRN `post`)* | `partially_received` \| `received` | Transitions to `received` when **every `good` line** has `received_qty >= quantity` (and PO contains at least one `good` line); otherwise `partially_received`. |
| `draft` \| `approved` \| `sent` | `POST /orders/{id}/cancel` | `cancelled` | Requires `Idempotency-Key` + `expected_version` + `cancellation_reason`. **Blocked (`409 Conflict`)** if any non-deleted `draft` or `posted` GRN exists or any line has `received_qty > 0`. |
| `approved` \| `sent` \| `partially_received` | `POST /orders/{id}/close` | `closed` | Requires `Idempotency-Key` + `expected_version` + `closed_reason`. **Blocked (`409 Conflict`)** if any `draft` (unposted) GRN exists for this PO. Closes out any unreceived remainder (`quantity - received_qty` is forfeited and cannot be received via new GRNs). Already-posted GRNs and their stock ledger entries remain intact. Also the explicit completion transition for **service-only POs**. |

### 3.3 Goods Receipt Note (`GRN`) Lifecycle & Receiving Rules (Requirements `b`, `d`, `e`)

States: `draft`, `posted`.

1. **PO Reference Requirement (Requirement `b`):** Every GRN **must** reference an existing PO whose status is **`approved`, `sent`, or `partially_received`** (`409 Conflict` if PO is `draft`, `received`, `closed`, or `cancelled`). `draft` GRNs inherit `supplier_id` and `warehouse_id` from the PO header so inventory always lands in the ordered warehouse.
2. **Service-Type Products on POs (Requirement `d`):**
   - `product_type == 'service'` lines **may** appear on PRs and POs (alongside `good` lines or on service-only POs), and are included in PO `subtotal_amount` / `grand_total`.
   - Service lines are **never receivable into inventory**: `POST /receipts` and `PATCH /receipts/{id}` reject any `po_line_id` whose `product_type_snapshot == 'service'` with `422 Unprocessable Entity` (`"Service product '{sku}' cannot be received into inventory."`).
   - PO status transitions (`partially_received` → `received`) evaluate **only `good` lines**. When all `good` lines have `received_qty >= quantity`, the PO moves to `received` even if `service` lines exist on the PO. A **service-only PO** (zero `good` lines) cannot have GRNs created (`422`) and transitions `approved` | `sent` → `closed` via `POST /orders/{id}/close`.
3. **Partial Receipts & Over-Receipt Tolerance (Requirement `b`):**
   - Multiple GRNs may be created and posted against the same PO (`partially_received` remains open for further GRNs).
   - Each PO line stores `over_receipt_tolerance_pct` (`NUMERIC(5, 2)`, default copied from `organization_settings.default_over_receipt_tolerance_pct`, initially `0.00`).
   - Maximum receivable quantity for a PO line:
     `max_receivable = (po_line.quantity * (Decimal("1") + po_line.over_receipt_tolerance_pct / Decimal("100"))).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)`
   - On both GRN create/update (advisory) and GRN `post` (authoritative under `proc_purchase_orders FOR UPDATE`): `po_line.received_qty + grn_line.quantity_received <= max_receivable`. Exceeding `max_receivable` rejects with `409 Conflict` naming SKU, `received_qty`, `requested_qty`, and `max_receivable`.
4. **Posted GRN Immutability & Close/Cancel After Partial Receipt (Requirement `b`, `e`):**
   - Once `POST /receipts/{id}/post` commits (`status = 'posted'`), the GRN header and lines are **strictly immutable** (`409 Conflict` on any `PATCH` or `DELETE`).
   - Cancelling a PO after partial receipt is **blocked (`409`)**; the operator must use `POST /orders/{id}/close`, which forfeits unreceived quantities while leaving all posted GRNs, stock balances, and ledger entries untouched.

---

## 4. Stock Integration, Costing (WAC), Currency & GRN Reversal

### 4.1 Inbound Stock Posting (`POST /procurement/receipts/{id}/post`)

Inside a single ACID transaction obeying §6 lock order:
1. Verifies PO status is `approved`, `sent`, or `partially_received` and GRN status is `draft` with `>= 1` line (`409` otherwise).
2. Verifies target `inv_warehouses.is_active == True` (`409` if archived) and all `sales_products` are `product_type == 'good'` (`422` if not; `require_active=False` so deactivating a SKU mid-PO does not strand in-flight goods already ordered).
3. Locks `inv_stock_balances` (`ensure_and_lock_stock_balances(..., pairs=[(wh.id, prod.id) ...])`) in ascending `(warehouse_id, product_id)` order.
4. For each GRN line:
   - Computes effective net receipt unit cost from the PO line (Requirement `c`):
     - `effective_unit_cost = (po_line.line_total / po_line.quantity).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)` when `po_line.discount_pct > 0`, else `po_line.unit_cost`.
     - *(Note: Because GRN `unit_cost` is always derived directly from the PO line, there is **zero** PO-vs-GRN price variance in 3B; vendor invoice price variances against PO/GRN are handled in Sub-Phase 3D AP Bills.)*
   - Checks currency compatibility (§4.2) and updates `inv_stock_balances.wac_unit_cost` + `cost_currency`.
   - Calls 3A `apply_stock_movement(...)` with `movement_type = StockMovementType.RECEIPT`, `quantity_delta = +grn_line.quantity_received`, `unit_cost = effective_unit_cost`, `currency = po.currency`, `reference_type = StockReferenceType.GOODS_RECEIPT`, `reference_id = grn.id`, `reference_number = grn.grn_number`, `reason = "Goods receipt posted"`.
   - Stores `grn_line.ledger_entry_id = ledger.id` and increments `po_line.received_qty += grn_line.quantity_received`.
5. Updates PO status (`received` if all `good` lines have `received_qty >= quantity`, else `partially_received`), increments `po.version += 1`, `grn.status = 'posted'`, `grn.posted_at = now`, `grn.posted_by_membership_id = principal.membership_id`, `grn.version += 1`.

### 4.2 Weighted Average Cost (WAC) & Currency Mismatch Rules (Requirement `c`)

Per [Phase 3 Plan §3 Decision 6](phase3-plan.md#3-approved-decisions--pre-3c-requirements) (WAC per `(warehouse_id, product_id)`) and §4.2 (zero FX conversion tables in Phase 3):

1. **PO Currency vs. Product Currency (`sales_products.currency`):** Allowed to differ (mirrors Sales 2E `sales_price_books`, where `sales_products.currency` only governs Sales `default_unit_price`).
2. **PO Currency vs. Organization `default_currency` & Existing Warehouse WAC (`inv_stock_balances.cost_currency`):**
   - **No silent FX conversion:** `inv_stock_ledger` always records exact `unit_cost` + `currency = po.currency`.
   - **Empty or Zero/Negative Stock Reset (`old_on_hand <= 0` or `balance.cost_currency IS NULL`):** Sets `balance.cost_currency = po.currency` and `balance.wac_unit_cost = effective_unit_cost`.
   - **Matching Currency (`old_on_hand > 0` and `po.currency == balance.cost_currency`):**
     $$\text{new\_wac} = \text{round}_{4}\!\left(\frac{(\text{old\_on\_hand} \times \text{old\_wac}) + (\text{qty\_in} \times \text{effective\_unit\_cost})}{\text{old\_on\_hand} + \text{qty\_in}}\right)$$
     using `ROUND_HALF_UP` to `0.0001`.
   - **Currency Mismatch (`old_on_hand > 0` and `balance.cost_currency IS NOT NULL` and `po.currency != balance.cost_currency`):** Rejects `POST /receipts/{id}/post` with **`409 Conflict`** (`"Cannot blend PO currency {po.currency} into existing {balance.cost_currency} stock valuation for SKU '{sku}' in warehouse '{wh.code}' without FX conversion."`). *(See Open Decision #3 on whether to additionally restrict PO currency to `organization_settings.default_currency` at PO creation.)*
3. **Existing 3A `adjustment_in` / `opening_balance` / `transfer` Interactions:**
   - Extend 3A `apply_stock_movement` so `opening_balance` and `adjustment_in` (when `unit_cost` is supplied) use the same WAC update helper and currency check, keeping 3A + 3B WAC consistent!
   - When `transfer_out` moves stock out of a source warehouse that has `wac_unit_cost`, `transfer_out` / `transfer_in` carry `source_balance.wac_unit_cost` and `source_balance.cost_currency` onto the transfer ledger entries and blend into the destination warehouse's WAC cleanly (same currency guard applies if destination already holds positive stock in a different currency).

### 4.3 GRN Reversal / Return-to-Supplier (`POST /procurement/receipts/{id}/reverse`, Requirement `e`)

Posted GRNs are **never** edited or deleted. Corrections or physical returns to the supplier execute via `POST /procurement/receipts/{id}/reverse` (requiring `Idempotency-Key`, `expected_version`, `reason`, and `lines: [{grn_line_id, quantity_returned}]` — full or partial up to `grn_line.quantity_received - grn_line.returned_qty`):

1. **Immutable Return Document (`RTS-YYYY-NNNNNN`):** Inserts one `proc_goods_receipt_reversals` + `proc_goods_receipt_reversal_lines` record and appends outbound `inv_stock_ledger` entries (`movement_type = 'return_to_supplier'`, `quantity_delta = -quantity_returned`, `unit_cost = grn_line.unit_cost`, `currency = grn_line.currency`, `reference_type = 'grn_reversal'`, `reference_id = reversal.id`, `reference_number = reversal.reversal_number`).
2. **Interaction with Already Sold / Reserved Stock & `allow_negative_stock`:**
   - Reuses 3A `apply_stock_movement(..., allow_negative_stock=allow_negative)` on the locked `inv_stock_balances` row.
   - **When `allow_negative_stock == False`:** If `on_hand_qty - quantity_returned < reserved_qty` (i.e. stock has already been committed to a confirmed Sales Order, transferred out, or adjusted out), `apply_stock_movement` rejects with **`409 Conflict`** naming the SKU, warehouse code, available quantity, and requested return quantity. The operator must first release reservations or adjust/replenish stock before returning to the supplier.
   - **When `allow_negative_stock == True`:** Reversal is permitted even if stock was consumed/sold, driving `on_hand_qty` negative and preserving full ledger traceability.
3. **Effect on PO Line & PO Status:**
   - Decrements `grn_line.returned_qty += quantity_returned` and `po_line.received_qty -= quantity_returned`.
   - If the PO is **not** `closed` (i.e. `received` or `partially_received`): recalculates PO status (`received` → `partially_received`, or → `sent` if `sent_at` is set and all lines now have `received_qty == 0`, else `approved`). If the PO is already `closed`, stock and `returned_qty` still update while the PO stays `closed` (prevents silently reopening a closed order).
4. **Effect on WAC:**
   - If `new_on_hand <= 0`: resets `balance.wac_unit_cost = None` and `balance.cost_currency = None` (next positive receipt establishes fresh WAC).
   - If `new_on_hand > 0` and `balance.wac_unit_cost is not None` and `balance.cost_currency == grn_line.currency`:
     `remaining_value = (old_on_hand * old_wac) - (quantity_returned * grn_line.unit_cost)`
     - If `remaining_value >= 0`: `new_wac = (remaining_value / new_on_hand).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)` (capped at `MAX_INV_UNIT_COST`).
     - If `remaining_value < 0` (possible if intervening receipts lowered average cost below the returned batch): keeps `balance.wac_unit_cost = old_wac` unchanged so WAC never turns negative.

---

## 5. Permissions, Segregation of Duties, Visibility & Backfill

### 5.1 `PROCUREMENT_3B_PERMISSIONS` (23 Permissions) & Role Mappings (Requirement `a`)

Added to `backend/app/modules/rbac/catalog.py`:

| Permission Code | Purpose | Org Admin | Sales Mgr | Sales Rep | Read-Only | Member |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: |
| `procurement:suppliers:read` | View tenant-wide supplier directory | Yes | Yes | — | Yes | — |
| `procurement:suppliers:manage` | Create, update, soft-delete suppliers | Yes | Yes | — | — | — |
| `procurement:suppliers:export` | Export suppliers CSV | Yes | Yes | — | — | — |
| `procurement:requisitions:read` | View own PRs | Yes | Yes | Yes | Yes | — |
| `procurement:requisitions:read_all` | View all tenant PRs | Yes | Yes | — | Yes | — |
| `procurement:requisitions:create` | Create draft PRs | Yes | Yes | Yes | — | — |
| `procurement:requisitions:update` | Edit/delete draft PRs | Yes | Yes | Yes | — | — |
| `procurement:requisitions:submit` | Submit draft PR for approval | Yes | Yes | Yes | — | — |
| `procurement:requisitions:approve` | Approve submitted PR (SoD enforced) | Yes | Yes | — | — | — |
| `procurement:requisitions:reject` | Reject submitted PR with reason | Yes | Yes | — | — | — |
| `procurement:requisitions:convert` | Convert approved PR to draft PO | Yes | Yes | — | — | — |
| `procurement:orders:read` | View own POs | Yes | Yes | — | Yes | — |
| `procurement:orders:read_all` | View all tenant POs | Yes | Yes | — | Yes | — |
| `procurement:orders:create` | Create draft POs | Yes | Yes | — | — | — |
| `procurement:orders:update` | Edit/delete draft POs | Yes | Yes | — | — | — |
| `procurement:orders:approve` | Approve draft PO (SoD enforced) | Yes | Yes | — | — | — |
| `procurement:orders:send` | Mark approved PO as sent | Yes | Yes | — | — | — |
| `procurement:orders:cancel` | Cancel unreceived PO | Yes | Yes | — | — | — |
| `procurement:orders:close` | Close partially received / service PO | Yes | Yes | — | — | — |
| `procurement:orders:export` | Export POs CSV | Yes | Yes | — | — | — |
| `procurement:receipts:read` | View GRNs & reversals (PO-scoped) | Yes | Yes | — | Yes | — |
| `procurement:receipts:create` | Create/edit/delete draft GRNs | Yes | Yes | — | — | — |
| `procurement:receipts:post` | Post GRN into 3A inventory | Yes | Yes | — | — | — |
| `procurement:receipts:reverse` | Reverse posted GRN (`RTS-YYYY-NNNNNN`) | Yes | Yes | — | — | — |
| `procurement:receipts:export` | Export GRNs CSV | Yes | Yes | — | — | — |

*(Total: **25 permissions**. `Sales Rep` receives `procurement:requisitions:read`, `create`, `update`, and `submit` for their own requisitions only—without `read_all`, `approve`, `reject`, `convert`, `suppliers:*`, `orders:*`, or `receipts:*`; `suggested_supplier_id` is omitted or gated behind `procurement:suppliers:read`. Granting `Organization Admin` and `Sales Manager` full 3B permissions enables immediate two-person SoD out of the box—for example, Sales Manager creates a PR/PO and Org Admin approves, or vice versa—while Admins can create specialized custom roles such as `Procurement Buyer` or `Warehouse Receiver` in `/settings/roles`.)*

### 5.2 Segregation of Duties (SoD) Rule (Requirement `a`)

- **PR Approval (`POST /procurement/requisitions/{id}/approve`):** Requires `procurement:requisitions:approve`. Checks `organization_settings.allow_self_approval_procurement` (`FOR SHARE`). If `False` (default) and `pr.requester_membership_id == principal.membership_id`, returns **`403 Forbidden`** (`code="segregation_of_duties_violation"`, `"Requester cannot approve their own purchase requisition while self-approval is disabled."`).
- **PO Approval (`POST /procurement/orders/{id}/approve`):** Requires `procurement:orders:approve`. Checks `organization_settings.allow_self_approval_procurement` (`FOR SHARE`). If `False` (default) and `po.creator_membership_id == principal.membership_id`, returns **`403 Forbidden`** (`code="segregation_of_duties_violation"`, `"Creator cannot approve their own purchase order while self-approval is disabled."`).
- **Org Admin Override Setting:** Exposed via `GET` / `PATCH /api/v1/organizations/current/settings` (`organizations:settings:update`, audited via `organization.settings.updated`) for single-operator organizations or testing.

### 5.3 Visibility, Ownership & Deletion Guards (Requirement `f`)

1. **Suppliers (`proc_suppliers`):** **Tenant-wide** master data (no `owner_membership_id`; any principal with `procurement:suppliers:read` sees all active/inactive non-deleted suppliers in the tenant).
   - **Supplier Soft-Delete Guard (`DELETE /procurement/suppliers/{id}` → `409 Conflict`):** Blocked if any non-deleted `proc_requisition_lines` (`suggested_supplier_id`) on an open PR (`draft`, `submitted`, `approved`), any non-deleted `proc_purchase_orders` in open state (`draft`, `approved`, `sent`, `partially_received`), or any `draft` `proc_goods_receipts` references the supplier. Once all linked POs are `received`, `closed`, or `cancelled` and no `draft` GRNs exist, soft-delete succeeds while preserving historical joins on closed/received records.
2. **Purchase Requisitions (`proc_requisitions`):**
   - With `procurement:requisitions:read_all`: sees all non-deleted tenant PRs.
   - Without `procurement:requisitions:read_all`: sees **only** `requester_membership_id == principal.membership_id`. Hidden PRs return identical `404 Not Found`.
3. **Purchase Orders (`proc_purchase_orders`):**
   - With `procurement:orders:read_all`: sees all non-deleted tenant POs.
   - Without `procurement:orders:read_all`: sees **only** `creator_membership_id == principal.membership_id`. Hidden POs return identical `404 Not Found`.
4. **Goods Receipts & Reversals (`proc_goods_receipts`, `proc_goods_receipt_reversals`):**
   - Visibility inherits from the parent `proc_purchase_orders` (`apply_procurement_po_visibility_filter`): callers without `procurement:orders:read_all` only see GRNs/reversals whose parent PO has `creator_membership_id == principal.membership_id` (and callers without `procurement:orders:read` and `procurement:orders:read_all` see none / `404`). Accessing a GRN whose parent PO is hidden returns identical `404 Not Found`.
5. **Member Deactivation:** Unlike CRM leads/deals, `requester_membership_id` and `creator_membership_id` remain immutable historical/SoD attributes on PRs/POs (never nulled on deactivation, preventing SoD bypasses). Managers/Admins with `read_all` can approve, close, or cancel orphaned open PRs/POs created by deactivated members.

### 5.4 Backfill (`backfill_procurement_3b.py`) & Readiness Check (Requirement `i`)

Mirroring [`backfill_inventory_3a.py`](../../backend/app/scripts/backfill_inventory_3a.py):
1. **`python -m app.scripts.backfill_procurement_3b --catalog-only`:** Upserts `PROCUREMENT_3B_PERMISSIONS` into global `permissions` via `migration_database_url` and feeds `procurement_permissions_present(session)` in `GET /api/v1/health/ready` (`503` if missing).
2. **`python -m app.scripts.backfill_procurement_3b --all-orgs` / `--tenant-id <UUID>`:** Discovers active non-deleted orgs via `discover_active_organizations`, enters one transaction per org with `set_tenant_context(session, tid)`, locks the `organizations` row `FOR UPDATE`, and syncs `PROCUREMENT_3B_PERMISSIONS` onto canonical system roles (`organization_admin`, `sales_manager`, `sales_rep`, `read_only`) while leaving custom roles untouched.
3. **Existing Organizations Guarantee (Requirement `i`):** The 3B backfill seeds **only** permissions and canonical role grants. It **never** creates sample suppliers, **never** changes `allow_negative_stock`, **never** modifies existing `inv_stock_balances` or `inv_stock_ledger` rows, and **never** touches existing CRM or Sales orders. `allow_self_approval_procurement` defaults to `false` for both existing and newly created organizations (`0.00` for `default_over_receipt_tolerance_pct`).

---

## 6. Concurrency, Lock Order, `expected_version` & `Idempotency-Key`

### 6.1 Unified Global Lock Order (Extending 3A §2.6)

Strict rule: **RBAC/Visibility Pre-checks (`SELECT` only) → `begin_idempotency` → Locks in Ascending Order (zero lock upgrades) → `proc_number_sequences` Last**:

1. `organization_settings (FOR SHARE)`
2. `proc_suppliers (FOR SHARE)` *(or `FOR UPDATE` on supplier update/delete)*
3. `proc_requisitions (FOR UPDATE)` *(and `proc_requisition_lines`)*
4. `proc_purchase_orders (FOR UPDATE)` *(and `proc_purchase_order_lines` `ORDER BY id ASC`)*
5. `proc_goods_receipts (FOR UPDATE)` *(and `proc_goods_receipt_lines` `ORDER BY id ASC`)*
6. `inv_warehouses (FOR SHARE, ORDER BY id ASC)`
7. `sales_products (FOR SHARE, ORDER BY id ASC)`
8. `inv_stock_balances (ORDER BY warehouse_id ASC, product_id ASC FOR UPDATE)`
9. `inv_stock_ledger (INSERT)` + `proc_goods_receipt_reversals (INSERT)`
10. `proc_number_sequences` (`PR-`, `PO-`, `GRN-`, `RTS-YYYY-NNNNNN`) allocated **last**, immediately before `INSERT`.

### 6.2 `Idempotency-Key` Scope Strings (`<= 64` chars) & `expected_version` Matrix (Requirement `h`)

All `scope` strings are strictly `<= 64` characters to fit `idempotency_keys.scope VARCHAR(64)` (max UUID length is 36 chars, so prefix + `:` + 36 = `<= 55` chars):

| Endpoint | `Idempotency-Key` | Exact Scope String (Max Len) | `expected_version` |
| :--- | :--- | :--- | :--- |
| `POST /procurement/suppliers` | Optional | `"proc.sup.create"` (`15`) | N/A |
| `PATCH /procurement/suppliers/{id}` | N/A | — | **Required** |
| `POST /procurement/requisitions` | **Required** (`400`) | `"proc.pr.create"` (`14`) | N/A |
| `PATCH /procurement/requisitions/{id}` | N/A | — | **Required** |
| `POST /procurement/requisitions/{id}/submit` | **Required** (`400`) | `f"proc.pr.submit:{pr_id}"` (`51`) | **Required** |
| `POST /procurement/requisitions/{id}/approve` | **Required** (`400`) | `f"proc.pr.approve:{pr_id}"` (`52`) | **Required** |
| `POST /procurement/requisitions/{id}/reject` | **Required** (`400`) | `f"proc.pr.reject:{pr_id}"` (`51`) | **Required** |
| `POST /procurement/requisitions/{id}/convert-to-po` | **Required** (`400`) | `f"proc.pr.convert:{pr_id}"` (`52`) | **Required** |
| `POST /procurement/orders` | **Required** (`400`) | `"proc.po.create"` (`14`) | N/A |
| `PATCH /procurement/orders/{id}` | N/A | — | **Required** |
| `POST /procurement/orders/{id}/approve` | **Required** (`400`) | `f"proc.po.approve:{po_id}"` (`52`) | **Required** |
| `POST /procurement/orders/{id}/send` | **Required** (`400`) | `f"proc.po.send:{po_id}"` (`49`) | **Required** |
| `POST /procurement/orders/{id}/cancel` | **Required** (`400`) | `f"proc.po.cancel:{po_id}"` (`51`) | **Required** |
| `POST /procurement/orders/{id}/close` | **Required** (`400`) | `f"proc.po.close:{po_id}"` (`50`) | **Required** |
| `POST /procurement/receipts` | **Required** (`400`) | `"proc.grn.create"` (`15`) | N/A |
| `PATCH /procurement/receipts/{id}` | N/A | — | **Required** |
| `POST /procurement/receipts/{id}/post` | **Required** (`400`) | `f"proc.grn.post:{grn_id}"` (`50`) | **Required** |
| `POST /procurement/receipts/{id}/reverse` | **Required** (`400`) | `f"proc.grn.rev:{grn_id}"` (`49`) | **Required** |

### 6.3 Concurrent Double-Receive & Over-Receipt Safety

- **Double-Post on Same GRN:** Two concurrent `POST /procurement/receipts/{id}/post` calls with different `Idempotency-Key`s acquire `proc_purchase_orders FOR UPDATE` then `proc_goods_receipts FOR UPDATE`. The first posts (`status = 'posted'`, `version += 1`) and increments `inv_stock_balances.on_hand_qty`; the second sees `status != 'draft'` / `version != expected_version` and fails cleanly with **`409 Conflict`** (zero duplicate ledger entries). Same `Idempotency-Key` returns stored replay (`200`).
- **Concurrent Multi-GRN Over-Receipt Race:** Two different draft GRNs referencing the same PO line race on `proc_purchase_orders FOR UPDATE`. The first increments `po_line.received_qty`; the second observes the committed `received_qty` and rejects with **`409 Conflict`** if `received_qty + qty > max_receivable`.

---

## 7. API Design, String-Length Unit Test, CSV Exports & Audit Events

All request schemas enforce `ConfigDict(extra="forbid")`, strip optional text, apply `_reject_explicit_null` on non-nullable PATCH fields, clear explicit `null`s via `model_fields_set`, paginate via `PaginatedResponse[T]` (`limit` 1..100, `offset >= 0`), and cap `q` at `200` chars with `escape_like_pattern`.

### 7.1 Endpoints (`/api/v1/procurement/...`)

| Method | Path (under `/api/v1`) | Permission Gate | Notes |
| :--- | :--- | :--- | :--- |
| `GET` | `/procurement/suppliers` | `procurement:suppliers:read` | Paginated (`is_active`, `currency`, `q`) |
| `GET` | `/procurement/suppliers/export` | `procurement:suppliers:export` | Formula-escaped CSV, 5,000-row cap, Redis `429`, audit |
| `POST` | `/procurement/suppliers` | `procurement:suppliers:manage` | Optional `Idempotency-Key`; unique lower `code` (`409`) |
| `GET` | `/procurement/suppliers/{supplier_id}` | `procurement:suppliers:read` | `404` if missing/deleted |
| `PATCH` | `/procurement/suppliers/{supplier_id}` | `procurement:suppliers:manage` | Requires `expected_version` |
| `DELETE` | `/procurement/suppliers/{supplier_id}` | `procurement:suppliers:manage` | Soft-delete (`409` if open PRs, open POs, or draft GRNs) |
| `GET` | `/procurement/requisitions` | `procurement:requisitions:read` \| `read_all` | Paginated (`status`, `warehouse_id`, `requester_membership_id`, `q`) |
| `POST` | `/procurement/requisitions` | `procurement:requisitions:create` | **Requires `Idempotency-Key`**; creates `PR-YYYY-NNNNNN` |
| `GET` | `/procurement/requisitions/{pr_id}` | `procurement:requisitions:read` \| `read_all` | Header + lines (`404` if hidden) |
| `PATCH` | `/procurement/requisitions/{pr_id}` | `procurement:requisitions:update` | `draft` only; requires `expected_version` |
| `DELETE` | `/procurement/requisitions/{pr_id}` | `procurement:requisitions:update` | `draft` or `rejected` only (`409` otherwise) |
| `POST` | `/procurement/requisitions/{pr_id}/submit` | `procurement:requisitions:submit` | **Requires `Idempotency-Key`** + `expected_version` |
| `POST` | `/procurement/requisitions/{pr_id}/approve` | `procurement:requisitions:approve` | **Requires `Idempotency-Key`** + `expected_version` + SoD guard |
| `POST` | `/procurement/requisitions/{pr_id}/reject` | `procurement:requisitions:reject` | **Requires `Idempotency-Key`** + `expected_version` + `rejection_reason` |
| `POST` | `/procurement/requisitions/{pr_id}/convert-to-po` | `procurement:requisitions:convert` **AND** `procurement:orders:create` | **Requires `Idempotency-Key`** + `expected_version`; creates `PO-YYYY-NNNNNN` |
| `GET` | `/procurement/orders` | `procurement:orders:read` \| `read_all` | Paginated (`status`, `supplier_id`, `warehouse_id`, `q`) |
| `GET` | `/procurement/orders/export` | `procurement:orders:export` | Formula-escaped CSV, 5,000-row cap, Redis `429`, audit |
| `POST` | `/procurement/orders` | `procurement:orders:create` | **Requires `Idempotency-Key`**; creates `PO-YYYY-NNNNNN` |
| `GET` | `/procurement/orders/{po_id}` | `procurement:orders:read` \| `read_all` | Header + lines (`404` if hidden) |
| `PATCH` | `/procurement/orders/{po_id}` | `procurement:orders:update` | `draft` only; requires `expected_version` |
| `DELETE` | `/procurement/orders/{po_id}` | `procurement:orders:update` | `draft` or `cancelled` (0 GRNs) only |
| `POST` | `/procurement/orders/{po_id}/approve` | `procurement:orders:approve` | **Requires `Idempotency-Key`** + `expected_version` + SoD guard |
| `POST` | `/procurement/orders/{po_id}/send` | `procurement:orders:send` | **Requires `Idempotency-Key`** + `expected_version` |
| `POST` | `/procurement/orders/{po_id}/cancel` | `procurement:orders:cancel` | **Requires `Idempotency-Key`** + `expected_version` + reason (`409` if GRNs exist) |
| `POST` | `/procurement/orders/{po_id}/close` | `procurement:orders:close` | **Requires `Idempotency-Key`** + `expected_version` + reason (`409` if draft GRN) |
| `GET` | `/procurement/receipts` | `procurement:receipts:read` | Paginated (`status`, `purchase_order_id`, `supplier_id`, `warehouse_id`, `q`); PO-visibility filtered |
| `GET` | `/procurement/receipts/export` | `procurement:receipts:export` | Formula-escaped CSV, 5,000-row cap, Redis `429`, audit; PO-visibility filtered |
| `POST` | `/procurement/receipts` | `procurement:receipts:create` | **Requires `Idempotency-Key`**; creates `GRN-YYYY-NNNNNN` (`good` PO lines only) |
| `GET` | `/procurement/receipts/{grn_id}` | `procurement:receipts:read` | Header + lines + reversals (`404` if hidden PO) |
| `PATCH` | `/procurement/receipts/{grn_id}` | `procurement:receipts:create` | `draft` only; requires `expected_version` |
| `DELETE` | `/procurement/receipts/{grn_id}` | `procurement:receipts:create` | `draft` only (`409` once posted) |
| `POST` | `/procurement/receipts/{grn_id}/post` | `procurement:receipts:post` | **Requires `Idempotency-Key`** + `expected_version`; writes 3A ledger + WAC |
| `POST` | `/procurement/receipts/{grn_id}/reverse` | `procurement:receipts:reverse` | **Requires `Idempotency-Key`** + `expected_version` + `reason`; creates `RTS-YYYY-NNNNNN` |

### 7.2 String-Length Unit Test Coverage (Requirement `h`)

Following [`test_inventory_3a_generated_strings_fit_column_lengths`](../../backend/tests/test_inventory_3a.py#L856), add `test_procurement_3b_generated_strings_fit_column_lengths` asserting via AST + SQLAlchemy metadata that:
- Every `begin_idempotency(..., scope=...)` call in `app/modules/procurement/*.py` fits `IdempotencyKey.scope` (`VARCHAR(64)`).
- Every `record_audit_event(..., action=..., resource_type=...)` call fits `AuditLog.action` (`VARCHAR(100)`) and `AuditLog.resource_type` (`VARCHAR(64)`).
- Every `InvStockLedger` `movement_type` (`<= 32`), `reference_type` (`<= 32`), `reference_number` (`<= 32`), and `reason` (`<= 255`) generated by 3B fits DB column lengths.
- Every `ProcNumberSequence` `doc_type` (`<= 24`), `prefix` (`<= 16`), and rendered document number (`PR-`, `PO-`, `GRN-`, `RTS-9999-999999999` `<= 32`) fits `pr_number`, `po_number`, `grn_number`, `reversal_number` (`VARCHAR(32)`).
- Every Pydantic `max_length` across Supplier, PR, PO, GRN, and Reversal schemas matches or is `<=` the DB column length (`code <= 32`, `name <= 160`, `legal_name <= 200`, `email/contact_email <= 320`, `phone/contact_phone <= 40`, `website <= 255`, `contact_name <= 120`, `payment_terms_label <= 64`, `tax_id <= 64`, `tax_registration_type <= 32`, `country_code <= 2`, `state_code <= 16`, `supplier_delivery_ref <= 64`, `rejection_reason <= 500`, `closed_reason/cancellation_reason/reversal.reason <= 255`, `notes/justification <= 10000`, `sku_snapshot <= 64`, `name_snapshot <= 160`, `unit_of_measure <= 24`).

### 7.3 Sanitized Audit Events (`AUDIT-01`)

Allowlisted metadata only (`id`, `code`/`pr_number`/`po_number`/`grn_number`/`reversal_number`, `currency`, `grand_total`, `status`, `changed_fields`, `exported_count` — never free-text `notes`, `justification`, `rejection_reason`, `closed_reason`, or raw PII `email`/`phone`/`address`):
- `procurement.supplier.{created,updated,deleted,exported}`
- `procurement.requisition.{created,updated,deleted,submitted,approved,rejected,converted_to_po}`
- `procurement.purchase_order.{created,updated,deleted,approved,sent,cancelled,closed,exported}`
- `procurement.goods_receipt.{created,updated,deleted,posted,reversed,exported}`

---

## 8. Frontend Plan & CI API Contract Tests

### 8.1 R1/R2 UI Architecture (`/procurement/*`)

Reuses `AppShell`, `PageHeader`, `Breadcrumbs`, `FilterToolbar`, `SearchField`, `Select`, `DateInput`, `DataTable`, `Pagination`, `Card`, `Badge`, `Modal`, `ConfirmDialog`, `Toast`, `Skeleton`, `EmptyState`, `ErrorState`, Light/Dark theme tokens, `>= 44 px` mobile touch targets, and tenant-prefixed TanStack Query keys `['procurement', organizationId, membershipId, sessionId, ...]`.

- **Sidebar `"Procurement"` Section (Permission-Gated in `app-shell.tsx`):**
  - `"Suppliers"` (`/procurement/suppliers`, `/procurement/suppliers/[id]`, `procurement:suppliers:read`)
  - `"Requisitions"` (`/procurement/requisitions`, `/procurement/requisitions/[id]`, `procurement:requisitions:read` | `read_all`)
  - `"Purchase Orders"` (`/procurement/orders`, `/procurement/orders/[id]`, `procurement:orders:read` | `read_all`)
  - `"Goods Receipts"` (`/procurement/receipts`, `/procurement/receipts/[id]`, `procurement:receipts:read`)
- **Settings Integration (`/settings/organizations`):** Admin-only `"Procurement Policy"` card exposing `allow_self_approval_procurement` (with explicit SoD warning banner matching `allow_negative_stock`) and `default_over_receipt_tolerance_pct`.
- **States & Gating:** Every list/detail page implements explicit `Skeleton` loading states, `EmptyState` guidance, `ErrorState` with `Retry`, `ConfirmDialog` for destructive/irreversible transitions (delete draft, reject, cancel, close, post GRN, reverse GRN), and `Toast` notifications. A dedicated `ProcurementRouteGuard` mirrors `InventoryRouteGuard` / `SalesRouteGuard`, hiding unauthorized sidebar items and denying direct URL entry, while action buttons (`New Supplier`, `Approve`, `Convert to PO`, `Post GRN`, `Reverse GRN`, `Export CSV`) bind directly to the §5.1 permissions.
- **Per-Currency Display & SoD UX:** Monetary values display `{currency} {amount}` in `tabular-nums` (never summed across currencies); PR/PO detail disables `"Approve"` with a clear inline SoD notice when `requester_membership_id === currentMembershipId` (or `creator_membership_id === currentMembershipId`) and `allow_self_approval_procurement === false`; every create/submit/approve/reject/convert/send/cancel/close/post/reverse sends `Idempotency-Key` via `useIdempotencyIntent` and handles `409` via reload recovery banners.
- **Every Display Name Included in Backend DTOs:** List and detail DTOs explicitly declare display fields needed by UI (`supplier_code`, `supplier_name`, `warehouse_code`, `warehouse_name`, `requester_name`, `creator_name`, `approver_name`, `receiver_name`, `sku`, `product_name`, `product_type`, `po_number`, `grn_number`) so the frontend never guesses undocumented properties.

### 8.2 API Contract Tests (Requirement `g`)

To prevent schema-vs-TypeScript drift such as the 3A QA defect (`warehouse.address` string vs object and missing `source_warehouse_name` / `destination_warehouse_name` on `StockTransferRead`), 3B enforces an automated **OpenAPI ↔ TypeScript Contract Gate** in CI:

1. **Deterministic OpenAPI Artifact (`backend/tests/test_openapi_contract.py`):**
   - Runs in the `backend` CI job (pure FastAPI `create_app().openapi()` — zero DB/Redis required).
   - Verifies a checked-in `docs/api/openapi.json` snapshot matches `create_app().openapi()` byte-for-byte, failing CI immediately if any backend schema changes without regenerating the contract snapshot.
2. **TypeScript AST ↔ OpenAPI Contract Test (`frontend/tests/procurement-contract.test.ts`):**
   - Runs inside `npm test` in the `frontend` CI job using `typescript`'s built-in compiler API (`ts.createProgram`, zero new npm dependencies).
   - Parses `docs/api/openapi.json` and `frontend/types/procurement.ts` + `frontend/services/procurement.ts` (and extends to `inventory.ts` / `sales.ts`):
     - Asserts every endpoint path + HTTP method called in `services/procurement.ts` exists in `openapi.json`.
     - Asserts every TypeScript request/response interface field matches the OpenAPI `components.schemas` property set, required/optional modifier, nullability (`| null`), array item type, and **nested object/array fields** (e.g., `Supplier.address: Record<string, unknown> | null`, `PurchaseOrderDetail.lines[]`, `GoodsReceiptDetail.reversals[]`, `PaginatedResponse<T>`).
     - Fails if the frontend declares any field (including optional display names) that does not exist in the backend OpenAPI schema, or types a structured JSONB field as a `string`.

---

## 9. Verification & Test Plan

| Layer | Mandatory Acceptance Coverage |
| :--- | :--- |
| **Backend Unit & API (SQLite/FastAPI)** | `NUMERIC(18, 4)` / `NUMERIC(18, 2)` bounds & `ROUND_HALF_UP` totals (`422`, never `500`); `ConfigDict(extra="forbid")`; `test_procurement_3b_generated_strings_fit_column_lengths` (all scopes `<= 64`, actions `<= 100`, doc numbers `<= 32`, schemas `<=` DB columns); SoD enforcement (`403` when `requester == approver` or `creator == approver` with `allow_self_approval_procurement=false` vs allowed when `true`); PR (`draft → submitted → approved/rejected → converted`), PO (`draft → approved → sent → partially_received → received \| closed \| cancelled`), GRN (`draft → posted`) transitions; service-type product allowed on PR/PO, `422` on GRN, excluded from PO receipt completion, service-only PO close flow; over-receipt tolerance boundary (`<= max_receivable` succeeds, `+0.0001` fails `409`); PO cancel blocked `409` after partial receipt & PO close forfeiting remainder while keeping posted GRNs intact; WAC calculation across multiple receipts, currency mismatch `409` against positive stock, and GRN reversal (`RTS-YYYY-NNNNNN`) with `allow_negative_stock=false` (blocked `409` when sold/reserved) vs `true`; supplier delete guard (`409` on open PR/PO/draft GRN); CSV formula escaping, 5,000-row cap, Redis `429`; `PROCUREMENT_3B_PERMISSIONS` RBAC matrix; `AUDIT-01` sanitization; `test_openapi_contract.py` snapshot parity |
| **Live PostgreSQL (`app_runtime`, `FORCE RLS`)** | Migration `0016` `upgrade → downgrade → upgrade` (`db_migrator`); fail-closed `FORCE RLS` (no-context `0` rows); cross-tenant composite FKs (`ForeignKeyViolation`) on suppliers, PRs, POs, GRNs, reversals, and `inv_stock_ledger` link; `proc_goods_receipt_reversals` & lines `UPDATE`/`DELETE` blocked for `app_runtime` (privilege + trigger); hidden-record non-disclosure matrix (`404` on hidden PR/PO/GRN across Rep A / Rep B / Org B); concurrent `POST /receipts/{id}/post` on same GRN (`[200, 409]`); concurrent multi-GRN over-receipt race (`[200, 409]`); concurrent PR `convert-to-po` race (`[201, 409]`); concurrent PR/PO `approve` & `cancel` deadlock-free lock order; `backfill_procurement_3b.py --catalog-only` & `--all-orgs` idempotency; existing-org preservation check (existing balances, ledger, `allow_negative_stock`, and sales orders untouched) |
| **Frontend (Jest / RTL, Contract & Chromium QA)** | `procurement-contract.test.ts` OpenAPI AST parity check; RBAC gating across Admin, Sales Manager, Sales Rep (PR requester only), Read-Only, custom Buyer/Receiver roles; SoD disabled Approve button notice; `Idempotency-Key` headers & double-click protection; `409` reload recovery; org-switch cache clear; responsive Light & Dark Chromium QA (`1920`, `1440`, `1280`, `390 px`, `>= 44 px` mobile targets, `0` console errors / `5xx`) |

---

## 10. Handoffs to 3C (GL) & 3D (AP Bills, 3-Way Match) and Existing-Code Changes

### 10.1 Clean Handoffs to 3C (GL) & 3D (AP Bills & 3-Way Match)

- **To 3C (Core Finance & GL):** `proc_suppliers` carries nullable tax placeholders (`tax_id`, `tax_registration_type`, `country_code`, `state_code`) ready for GST/VAT validation once the pre-3C GST & INR decision lands; `inv_stock_balances.wac_unit_cost` + `inv_stock_ledger` (`receipt`, `return_to_supplier`) provide exact per-warehouse valuation inputs for GL inventory/COGS journals.
- **To 3D (AP Bills & 3-Way Match):** 3B exposes immutable `proc_purchase_orders` / `proc_purchase_order_lines` (ordered qty & unit cost), `proc_goods_receipts` / `proc_goods_receipt_lines` (`quantity_received - returned_qty` = net billable received quantity), and `proc_goods_receipt_reversals` (`RTS-YYYY-NNNNNN`) so 3D AP Bills (`BILL-YYYY-NNNNNN`) can execute PO ↔ GRN ↔ Bill 3-way matching, price variance posting, and GRNI clearing without altering 3B schemas.

### 10.2 Exact 3B Changes Required in Existing Code (Requirement `j`)

| Area | File(s) | Exact Change |
| :--- | :--- | :--- |
| **Migration & Models** | New `backend/migrations/versions/20261215_0016_procurement_core.py` | Creates `proc_*` tables + extends `organization_settings`, `inv_stock_balances`, `inv_stock_ledger` (`CHECK`s + `UNIQUE(tenant_id, id)`). Never touches `0001`–`0015`. |
| **Organizations** | `backend/app/modules/organizations/models.py`, `schemas.py`, `service.py` | Add `allow_self_approval_procurement` and `default_over_receipt_tolerance_pct` to `OrganizationSetting`, `OrganizationSettingRead`, `OrganizationSettingUpdate`, `update_organization_settings`, and `create_organization_for_user`. |
| **Inventory 3A** | `backend/app/modules/inventory/models.py`, `schemas.py`, `stock_service.py`, `transfers_service.py` | Add `RECEIPT`/`RETURN_TO_SUPPLIER` to `StockMovementType`, `GOODS_RECEIPT`/`GRN_REVERSAL` to `StockReferenceType`, `wac_unit_cost` + `cost_currency` to `InvStockBalance` & `StockBalanceRead`, and WAC computation + currency guard in `apply_stock_movement` (and transfer cost pass-through in `transfers_service.py`). |
| **Sales 2E** | `backend/app/modules/sales/catalog_service.py` | Extend `delete_product` guard (`409`) when referenced by non-deleted `proc_requisition_lines` (open PR), `proc_purchase_order_lines` (non-cancelled/non-closed PO), or `proc_goods_receipt_lines` (draft GRN). |
| **RBAC & Readiness** | `backend/app/modules/rbac/catalog.py`, `service.py`; `backend/app/api/v1/health.py`, `router.py` | Register `PROCUREMENT_3B_PERMISSIONS`, `backfill_organization_rbac_3b`, `procurement_permissions_present` in `/health/ready`, and `procurement_router` in `api_v1_router`. |
| **Frontend Shell & Settings** | `frontend/components/layout/app-shell.tsx`, `frontend/app/(dashboard)/settings/organizations/page.tsx`, `frontend/types/organization.ts` (or auth/org types) | Add permission-gated `"Procurement"` sidebar section and `"Procurement Policy"` card in Organization Settings. |
| **CI & Integration Tests** | `.github/workflows/ci.yml`, `backend/tests/integration/test_live_postgres_rls.py` | Add `alembic downgrade 20261214_0015` / `upgrade head` + `backfill_procurement_3b --catalog-only` in `live-infrastructure` CI job; update `test_live_postgres_rls.py` expected Alembic head from `20261214_0015` to `20261215_0016`. |

---

## 11. Risks & Open Decisions

### 11.1 Key Technical Risks

1. **Cross-Module Lock Contention (`procurement` ↔ `inventory` ↔ `sales`):** Posting or reversing a GRN locks `proc_purchase_orders` and `inv_stock_balances`, while Sales Order `/confirm` locks `sales_orders` and `inv_stock_balances`. *Mitigation:* Both modules lock `inv_stock_balances` strictly last in ascending `(warehouse_id, product_id)` order, preventing lock-order cycles.
2. **Single-Operator Deadlock Under Default SoD (`allow_self_approval_procurement = false`):** Solo-admin organizations cannot approve their own PRs/POs until a second approver is invited or self-approval is enabled. *Mitigation:* Surface a clear inline notice in PR/PO approval UI linking Organization Admins to `/settings/organizations` `"Procurement Policy"`.
3. **Mixed-Currency Stock Valuation Without FX:** Receiving a foreign-currency PO into a warehouse already holding stock in another currency cannot compute a single-number WAC without FX rates. *Mitigation:* Fail fast with `409 Conflict` at GRN post (or restrict PO currency to org default per Open Decision #3).

### 11.2 Open Decisions (Numbered)

| # | Question | Options | Recommended Answer | Blocks 3B? |
| :--- | :--- | :--- | :--- | :---: |
| **1** | **Segregation of Duties Default & Override:** Should requester != PR approver and creator != PO approver be enforced by default with an org-level override? | (A) Enforce by default (`organization_settings.allow_self_approval_procurement = false`), toggleable by Org Admin. (B) Always strict with no override. | **(A)** — satisfies audit/SoD controls while unblocking single-user setups when explicitly enabled. | **Yes** |
| **2** | **Over-Receipt Tolerance Policy:** Should tolerance be configurable per PO line with an org default (`0.00%`)? | (A) `organization_settings.default_over_receipt_tolerance_pct` (default `0.00`) copied onto `proc_purchase_order_lines.over_receipt_tolerance_pct` (`0..100`). (B) Hard `0%` everywhere. | **(A)** — `0.00%` default gives strict protection out of the box while allowing tolerated bulk/weight deliveries per PO line. | **Yes** |
| **3** | **Currency Mismatch Rule for PO vs. Warehouse WAC:** How should 3B handle POs in a currency different from `organization_settings.default_currency` or existing warehouse stock `cost_currency`? | (A) Allow any ISO currency on POs (matching 2E price books), and reject GRN post with `409` only when blending into positive stock with a different `cost_currency`. (B) Restrict all POs to `organization_settings.default_currency` until Phase 4 FX. | **(A)** — supports multi-currency vendor POs (e.g. separate warehouse or service POs) while preventing undefined mixed-currency WAC math. | **Yes** |
| **4** | **GRN Reversal Mechanism:** Should reversing a posted GRN create a formal Return-to-Supplier document (`RTS-YYYY-NNNNNN`) or write raw ledger adjustments only? | (A) Atomic immutable `RTS-YYYY-NNNNNN` (`proc_goods_receipt_reversals`) + `return_to_supplier` ledger entries + `grn_line.returned_qty` tracking. (B) Manual `adjustment_out` only. | **(A)** — preserves net received qty (`quantity_received - returned_qty`) needed for 3D AP 3-way match and supplier return auditability. | **Yes** |
| **5** | **Role Mappings vs. New System Role:** Should 3B permissions map onto the 5 existing canonical system roles or introduce a 6th `procurement_manager` system role? | (A) Map onto existing 5 roles (`Organization Admin` + `Sales Manager` full 3B; `Sales Rep` PR requester only; `Read-Only` all reads; `Member` unchanged) + custom roles via `/settings/roles`. (B) Add a 6th system role. | **(A)** — avoids changing global system-role count invariants while giving immediate two-role SoD (`Sales Manager` ↔ `Organization Admin`). | **Yes** |
| **6** | **Supplier Tax Placeholders Under Pending GST/INR Gate:** Which tax fields belong on `proc_suppliers` now vs. 3C? | (A) Add nullable unvalidated placeholders (`tax_id`, `tax_registration_type`, `country_code`, `state_code`) only; defer GSTIN format checks and tax calculations to 3C. (B) Wait for GST gate before creating `proc_suppliers`. | **(A)** — unblocks 3B suppliers cleanly without prejudging the pending 3C GST (`CGST`/`SGST`/`IGST`) and INR decision. | **Yes** |
| **7** | **Service-Only PO Completion:** How should a PO with only `'service'` lines transition past `approved`/`sent`? | (A) Allow `POST /orders/{id}/close` (`approved`/`sent` → `closed`) since service lines never have GRNs. (B) Auto-close on `send`. | **(A)** — explicit `closed` transition keeps PO closure intentional and auditable. | **Yes** |
| **8** | **PR-to-PO Conversion Cardinality:** Should `convert-to-po` convert one approved PR into one PO (1:1) or allow splitting PR lines across multiple supplier POs? | (A) 1:1 PR → single PO in 3B (matching 2E Quote → Order). (B) Multi-supplier line-level splitting in 3B. | **(A)** for 3B — simpler UX and atomic `converted` transition; multi-PO splitting can be added later if needed. | **No** |
