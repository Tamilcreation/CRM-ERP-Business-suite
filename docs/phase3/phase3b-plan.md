# Phase 3 — Sub-Phase 3B Implementation Plan: Procurement

> **Status:** Approved (Backend implementation authorized at `2a1495a`; all 8 Open Decisions approved and mandatory safeguards & deployment order recorded below; no code, migrations, or RLS policies modified in this docs step).
>
> **Baseline:** `2a1495a` on `main`, with all three CI jobs green ([CI run 49599934576](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/49599934576)) and Alembic head `20261214_0015` ([`20261214_0015_inventory_core.py`](../../backend/migrations/versions/20261214_0015_inventory_core.py)).
>
> **Dependencies:** [Phase 3 Plan](phase3-plan.md), [Phase 2E Plan](../sales/phase2e-plan.md), [Project Status](../PROJECT_STATUS.md), [Module Roadmap](../requirements/module-roadmap.md), [Tenant-Safe Schema Pattern](../tenant-safe-schema-pattern.md), and [Design System](../design/design-system.md).

---

## 1. Scope & Deferrals

Sub-Phase 3B delivers the **Procurement** domain (`backend/app/modules/procurement/` and `frontend/app/(dashboard)/procurement/`), connecting internal purchasing requests and supplier orders to physical receiving in 3A Inventory (`inv_warehouses`, `inv_stock_balances`, `inv_stock_ledger`) and catalog SKUs in Sales 2E (`sales_products`).

### 1.1 In Scope for 3B

1. **Suppliers (`proc_suppliers`):** Tenant-wide vendor master records (`code`, `name`, `legal_name`, email/phone/website, primary contact fields, structured `address` JSONB, `payment_terms_days`, `payment_terms_label`, ISO 4217 `currency`, `is_active`, nullable 3C tax placeholders, deletion guards).
2. **Purchase Requisitions (`proc_requisitions`, `proc_requisition_lines`, `PR-YYYY-NNNNNN`):** Internal purchase requests referencing active `good` or `service` items from `sales_products` (up to `200` lines), optional target receiving `warehouse_id` (`inv_warehouses`), `needed_by_date`, single ISO 4217 `currency`, single-step `submit` → `approve` | `reject` lifecycle with Segregation of Duties (SoD), and `convert-to-po` conversion into a draft PO.
3. **Purchase Orders (`proc_purchase_orders`, `proc_purchase_order_lines`, `PO-YYYY-NNNNNN`):** Commercial supplier commitments (`draft` → `approved` → `sent` → `partially_received` → `received` | `closed` | `cancelled`), exact decimal net pricing (`unit_cost` `NUMERIC(18, 4)`, `discount_pct` `NUMERIC(5, 2)`, totals `NUMERIC(18, 2)` via `ROUND_HALF_UP`), per-line `over_receipt_tolerance_pct`, single currency per PO, target `warehouse_id`, optional `requisition_id` link, and SoD approval guard.
4. **Goods Receipt Notes & Reversals (`proc_goods_receipts`, `proc_goods_receipt_lines`, `GRN-YYYY-NNNNNN`; `proc_goods_receipt_reversals`, `proc_goods_receipt_reversal_lines`, `RTS-YYYY-NNNNNN`):** Physical receiving of `good` PO lines into 3A `inv_warehouses` (`draft` → `posted`), partial and multi-GRN receiving against `approved` / `sent` / `partially_received` POs, over-receipt tolerance enforcement, atomic inbound `inv_stock_ledger` (`movement_type = 'receipt'`) posting with PO-line `unit_cost` + Weighted Average Cost (`wac_unit_cost` / `wac_status`) updates on `inv_stock_balances`, dispatch-time transfer cost preservation on `inv_stock_transfer_lines`, and immutable Return-to-Supplier reversals (`RTS-YYYY-NNNNNN`) for posted GRNs.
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
> - Note on `db_migrator` (`NOBYPASSRLS`) and `FORCE ROW LEVEL SECURITY`: because `db_migrator` cannot `SELECT` tenant rows without a tenant context, row-scoped Python `SELECT`s are not used for cross-tenant checks in DDL; PostgreSQL's native `ADD CONSTRAINT UNIQUE / FOREIGN KEY / CHECK` DDL validates every row across all tenants atomically inside the migration transaction.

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

### 2.2 Extensions to Existing Tables, FK Prerequisites & Safe Downgrade (In Migration `0016`)

1. **`organization_settings`:**
   - `allow_self_approval_procurement BOOLEAN NOT NULL DEFAULT false`
   - `default_over_receipt_tolerance_pct NUMERIC(5, 2) NOT NULL DEFAULT 0.00` (`CHECK (default_over_receipt_tolerance_pct >= 0 AND default_over_receipt_tolerance_pct <= 100)`)
2. **`inv_stock_balances` (3A WAC Support):**
   - `wac_unit_cost NUMERIC(18, 4) NULL` (`CHECK (wac_unit_cost IS NULL OR (wac_unit_cost >= 0 AND wac_unit_cost <= 9999999.9999))`)
   - `cost_currency VARCHAR(3) NULL` (`CHECK (cost_currency IS NULL OR (char_length(cost_currency) = 3 AND cost_currency = upper(cost_currency)))`)
   - `wac_status VARCHAR(16) NOT NULL DEFAULT 'uninitialized'` (`CHECK (wac_status IN ('uninitialized', 'valid', 'incomplete'))`)
   - `CHECK ((wac_status = 'valid' AND wac_unit_cost IS NOT NULL AND cost_currency IS NOT NULL) OR (wac_status IN ('uninitialized', 'incomplete') AND wac_unit_cost IS NULL AND cost_currency IS NULL))`
3. **`inv_stock_transfer_lines` (Dispatch-Time Transfer Cost Snapshot):**
   - `unit_cost NUMERIC(18, 4) NULL` (`CHECK (unit_cost IS NULL OR (unit_cost >= 0 AND unit_cost <= 9999999.9999))`)
   - `currency VARCHAR(3) NULL` (`CHECK (currency IS NULL OR (char_length(currency) = 3 AND currency = upper(currency)))`)
   - `CHECK (unit_cost IS NULL OR currency IS NOT NULL)`
4. **`inv_stock_ledger` (Constraint Extension & Composite FK Target):**
   - **Composite FK Prerequisite Fix:** Migration `0015` created `inv_stock_ledger` with `PRIMARY KEY (id)` only (no `UNIQUE (tenant_id, id)`). Migration `0016` adds `uq_inv_stock_ledger_tenant_id_id` (`UNIQUE (tenant_id, id)`) before creating `proc_goods_receipt_lines` and `proc_goods_receipt_reversal_lines`.
   - **Verified Existing Composite FK Targets:** `organizations(id)` (`0002`), `organization_memberships(tenant_id, id)` (`uq_org_memberships_tenant_id_id` in `0008`), `inv_warehouses(tenant_id, id)` (`uq_inv_warehouses_tenant_id_id` in `0015`), and `sales_products(tenant_id, id)` (`uq_sales_products_tenant_id_id` in `0014`).
   - Replace `movement_type_valid` `CHECK` to add `'receipt'` and `'return_to_supplier'`.
   - Replace `reference_type_valid` `CHECK` to add `'goods_receipt'` and `'grn_reversal'`.
5. **Safe Transactional `downgrade()` Behavior With Existing Receipt Ledger Data:**
   - Because `inv_stock_ledger` is append-only (`trg_inv_stock_ledger_immutable` blocks `UPDATE`/`DELETE`), restoring the strict 3A `CHECK` constraints (`movement_type IN ('opening_balance', ...)` and `reference_type IN ('adjustment', ...)`) natively validates all rows across all tenants regardless of `FORCE RLS`.
   - **Ordering inside `downgrade()`:** Restore the strict 3A `movement_type_valid` and `reference_type_valid` `CHECK` constraints on `inv_stock_ledger` **FIRST**, before dropping any `proc_*` tables, policies, or columns.
   - If zero `'receipt'`, `'return_to_supplier'`, `'goods_receipt'`, or `'grn_reversal'` ledger rows exist (such as CI's `upgrade -> downgrade -> upgrade` test), the constraint restoration and full table/column cleanup succeed cleanly.
   - If any procurement ledger rows exist, PostgreSQL's `ADD CONSTRAINT ... CHECK` fails immediately with `CheckViolation` inside the single DDL transaction, **atomically aborting the entire `downgrade()`** before any `proc_*` table or data is dropped (never silently deleting immutable ledger rows and never leaving a half-downgraded schema).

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
| `tax_registration_type` | `VARCHAR(32) NULL` | `NULL` | **Nullable 3C tax placeholder** (no enum CHECK until 3C) |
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
    - `(tenant_id, requisition_id) WHERE requisition_id IS NOT NULL AND status <> 'cancelled' AND deleted_at IS NULL`
- **`proc_purchase_order_lines`:** `id`, `tenant_id`, `purchase_order_id UUID NOT NULL` (composite FK → `proc_purchase_orders` `ON DELETE CASCADE`), `requisition_line_id UUID NULL` (composite FK → `proc_requisition_lines` `ON DELETE RESTRICT`), `product_id UUID NOT NULL` (composite FK → `sales_products` `ON DELETE RESTRICT`), `line_number INTEGER NOT NULL` (`1..200`), `sku_snapshot VARCHAR(64) NOT NULL`, `name_snapshot VARCHAR(160) NOT NULL`, `product_type_snapshot VARCHAR(24) NOT NULL` (`CHECK (product_type_snapshot IN ('good', 'service'))`), `unit_of_measure VARCHAR(24) NOT NULL`, `quantity NUMERIC(18, 4) NOT NULL` (`> 0 AND <= 1000000`), `received_qty NUMERIC(18, 4) NOT NULL DEFAULT 0` (`>= 0`), `over_receipt_tolerance_pct NUMERIC(5, 2) NOT NULL DEFAULT 0` (`0..100`), `unit_cost NUMERIC(18, 4) NOT NULL` (`>= 0 AND <= 9999999.9999`), `discount_pct NUMERIC(5, 2) NOT NULL DEFAULT 0` (`0..100`), `line_total NUMERIC(18, 2) NOT NULL` (`>= 0`), `currency CHAR(3) NOT NULL`.
  - Checks:
    - `CHECK (received_qty >= 0 AND received_qty <= round(quantity * (1 + over_receipt_tolerance_pct / 100.0), 4))`
    - `CHECK (product_type_snapshot = 'good' OR received_qty = 0)`
  - Constraints: `UNIQUE (tenant_id, id)`, `UNIQUE (tenant_id, purchase_order_id, line_number)`. Multiple PO lines may share `product_id` (differentiated by `line_number`).

#### E. `proc_goods_receipts` & `proc_goods_receipt_lines` (`GRN-YYYY-NNNNNN`)
- **`proc_goods_receipts`:** `id`, `tenant_id`, `grn_number VARCHAR(32) NOT NULL`, `purchase_order_id UUID NOT NULL` (composite FK → `proc_purchase_orders` `ON DELETE RESTRICT`), `supplier_id UUID NOT NULL` (composite FK → `proc_suppliers` `ON DELETE RESTRICT`), `warehouse_id UUID NOT NULL` (composite FK → `inv_warehouses` `ON DELETE RESTRICT`), `receiver_membership_id UUID NOT NULL` (composite FK → `organization_memberships` `ON DELETE RESTRICT`), `status VARCHAR(24) NOT NULL DEFAULT 'draft'` (`CHECK (status IN ('draft', 'posted'))`), `supplier_delivery_ref VARCHAR(64) NULL`, `received_date DATE NOT NULL`, `posted_at TIMESTAMPTZ NULL`, `posted_by_membership_id UUID NULL` (composite FK → `organization_memberships` `ON DELETE RESTRICT`), `notes TEXT NULL` (`<= 10000`), `version INTEGER NOT NULL DEFAULT 1` (`>= 1`), `TimestampMixin`, `AuditUserMixin`, `SoftDeleteMixin`.
  - Checks: `(status = 'posted' AND posted_at IS NOT NULL AND posted_by_membership_id IS NOT NULL) OR (status = 'draft')`.
  - Partial unique index `(tenant_id, grn_number) WHERE deleted_at IS NULL`; index `(tenant_id, purchase_order_id, status) WHERE deleted_at IS NULL`.
- **`proc_goods_receipt_lines`:** `id`, `tenant_id`, `goods_receipt_id UUID NOT NULL` (composite FK → `proc_goods_receipts` `ON DELETE CASCADE`), `po_line_id UUID NOT NULL` (composite FK → `proc_purchase_order_lines` `ON DELETE RESTRICT`), `product_id UUID NOT NULL` (composite FK → `sales_products` `ON DELETE RESTRICT`), `line_number INTEGER NOT NULL` (`1..200`), `sku_snapshot VARCHAR(64) NOT NULL`, `name_snapshot VARCHAR(160) NOT NULL`, `unit_of_measure VARCHAR(24) NOT NULL`, `quantity_received NUMERIC(18, 4) NOT NULL` (`> 0 AND <= 1000000`), `returned_qty NUMERIC(18, 4) NOT NULL DEFAULT 0` (`CHECK (returned_qty >= 0 AND returned_qty <= quantity_received)`), `unit_cost NUMERIC(18, 4) NOT NULL` (`>= 0 AND <= 9999999.9999`), `currency CHAR(3) NOT NULL`, `ledger_entry_id UUID NULL` (composite FK → `inv_stock_ledger(tenant_id, id)` `ON DELETE RESTRICT`).
  - Constraints: `UNIQUE (tenant_id, id)`, `UNIQUE (tenant_id, goods_receipt_id, line_number)`, `UNIQUE (tenant_id, goods_receipt_id, po_line_id)` (prevents duplicate `po_line_id` within a single GRN).

#### F. `proc_goods_receipt_reversals` & `proc_goods_receipt_reversal_lines` (`RTS-YYYY-NNNNNN`, Append-Only)
- **`proc_goods_receipt_reversals`:** `id`, `tenant_id`, `reversal_number VARCHAR(32) NOT NULL`, `goods_receipt_id UUID NOT NULL` (composite FK → `proc_goods_receipts` `ON DELETE RESTRICT`), `purchase_order_id UUID NOT NULL` (composite FK → `proc_purchase_orders` `ON DELETE RESTRICT`), `warehouse_id UUID NOT NULL` (composite FK → `inv_warehouses` `ON DELETE RESTRICT`), `actor_membership_id UUID NOT NULL` (composite FK → `organization_memberships` `ON DELETE RESTRICT`), `reason VARCHAR(255) NOT NULL`, `posted_at TIMESTAMPTZ NOT NULL DEFAULT now()`, `created_at TIMESTAMPTZ NOT NULL DEFAULT now()`, `created_by UUID NULL`.
  - DB-enforced immutability: `GRANT SELECT, INSERT ON proc_goods_receipt_reversals TO app_runtime` (no `UPDATE` or `DELETE`) + trigger rejecting `UPDATE`/`DELETE`.
  - Unique: `UNIQUE (tenant_id, id)`, `UNIQUE (tenant_id, reversal_number)`.
- **`proc_goods_receipt_reversal_lines`:** `id`, `tenant_id`, `reversal_id UUID NOT NULL` (composite FK → `proc_goods_receipt_reversals` `ON DELETE CASCADE`), `grn_line_id UUID NOT NULL` (composite FK → `proc_goods_receipt_lines` `ON DELETE RESTRICT`), `po_line_id UUID NOT NULL` (composite FK → `proc_purchase_order_lines` `ON DELETE RESTRICT`), `product_id UUID NOT NULL` (composite FK → `sales_products` `ON DELETE RESTRICT`), `line_number INTEGER NOT NULL` (`1..200`), `quantity_returned NUMERIC(18, 4) NOT NULL` (`> 0 AND <= 1000000`), `commercial_unit_cost NUMERIC(18, 4) NOT NULL` (`>= 0 AND <= 9999999.9999`), `currency CHAR(3) NOT NULL` (historical PO/GRN commercial currency), `valuation_unit_cost NUMERIC(18, 4) NULL` (`>= 0 AND <= 9999999.9999`), `valuation_currency CHAR(3) NULL` (inventory WAC currency backed out of `inv_stock_balances`, or `NULL` when uncosted/`incomplete`), `ledger_entry_id UUID NOT NULL` (composite FK → `inv_stock_ledger(tenant_id, id)` `ON DELETE RESTRICT`).
  - Checks: `CHECK (valuation_unit_cost IS NULL OR valuation_currency IS NOT NULL)`.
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
| `draft` \| `rejected` | `DELETE /requisitions/{id}` | *(soft-deleted)* | Draft or rejected only (`409` if `submitted`, `approved`, or `converted`). |
| `draft` | `POST /requisitions/{id}/submit` | `submitted` | Requires `Idempotency-Key` + `expected_version`, `>= 1` line, sets `submitted_at`. |
| `submitted` | `POST /requisitions/{id}/approve` | `approved` | Requires `Idempotency-Key` + `expected_version`, `procurement:requisitions:approve`; **SoD check:** `requester_membership_id != principal.membership_id` unless `allow_self_approval_procurement == True` (`403` otherwise). |
| `submitted` | `POST /requisitions/{id}/reject` | `rejected` | Requires `Idempotency-Key` + `expected_version` + non-empty `rejection_reason` (`<= 500`); terminal. |
| `approved` | `POST /requisitions/{id}/convert-to-po` | `converted` | Requires `Idempotency-Key` + `expected_version`; creates `draft` `PO-YYYY-NNNNNN` copying PR lines (`unit_cost` from `estimated_unit_cost` or payload override); sets `converted_at`. |

### 3.2 Purchase Order (`PO`) Lifecycle

States: `draft`, `approved`, `sent`, `partially_received`, `received`, `cancelled`, `closed`.

| From | Action / Endpoint | To | Guards & Side Effects |
| :--- | :--- | :--- | :--- |
| *(new)* | `POST /orders` | `draft` | Requires `Idempotency-Key`, active `supplier_id`, active `warehouse_id`, `>= 1` active product line (`<= 200`); allocates `PO-YYYY-NNNNNN`; inherits supplier `payment_terms_days` / `currency` if omitted. |
| `draft` | `PATCH /orders/{id}` | `draft` | Requires `expected_version`; edits header/lines (`409` once non-draft). |
| `draft` \| `cancelled` | `DELETE /orders/{id}` | *(soft-deleted)* | `draft` or `cancelled` (with 0 GRNs) only (`409` otherwise). |
| `draft` | `POST /orders/{id}/approve` | `approved` | Requires `Idempotency-Key` + `expected_version`; **SoD check:** `creator_membership_id != principal.membership_id` unless `allow_self_approval_procurement == True` (`403` otherwise); locks commercial terms, prices, currency, warehouse, and lines. |
| `approved` | `POST /orders/{id}/send` | `sent` | Requires `Idempotency-Key` + `expected_version`; sets `sent_at` (internal mark-as-sent). |
| `approved` \| `sent` \| `partially_received` | *(on GRN `post`)* | `partially_received` \| `received` | Transitions to `received` when **every `good` line** has `received_qty >= quantity` (and PO contains at least one `good` line); otherwise `partially_received`. |
| `draft` \| `approved` \| `sent` | `POST /orders/{id}/cancel` | `cancelled` | Requires `Idempotency-Key` + `expected_version` + `cancellation_reason`. **Blocked (`409 Conflict`)** if any non-deleted `draft` or `posted` GRN exists or any line has `received_qty > 0`. |
| `approved` \| `sent` \| `partially_received` | `POST /orders/{id}/close` | `closed` | Requires `Idempotency-Key` + `expected_version` + `closed_reason`. **Blocked (`409 Conflict`)** if any `draft` (unposted) GRN exists for this PO. Forfeits any unreceived remainder while keeping already-posted GRNs and stock ledger entries intact. Also the explicit completion transition for **service-only POs**. |

### 3.3 Goods Receipt Note (`GRN`) Lifecycle & Receiving Invariants (Requirements `b`, `d`, `e`)

States: `draft`, `posted`.

1. **PO Reference Requirement:** Every GRN **must** reference an existing PO whose status is **`approved`, `sent`, or `partially_received`** (`409 Conflict` if `draft`, `received`, `closed`, or `cancelled`). `draft` GRNs inherit `supplier_id` and `warehouse_id` from the PO header.
2. **Service-Type Products on POs:**
   - `product_type == 'service'` lines **may** appear on PRs and POs and count toward PO `subtotal_amount` / `grand_total`.
   - Service lines are **never receivable into inventory**: `POST /receipts` and `PATCH /receipts/{id}` reject any `po_line_id` whose `product_type_snapshot == 'service'` with `422 Unprocessable Entity` (`"Service product '{sku}' cannot be received into inventory."`).
   - PO receipt status (`partially_received` → `received`) evaluates **only `good` lines**. A **service-only PO** (zero `good` lines) cannot have GRNs created (`422`) and completes explicitly via `POST /orders/{id}/close`.
3. **Cumulative Receipt, Tolerance & Duplicate-Line Invariants:**
   - **No duplicate `po_line_id` in one GRN:** Enforced in Pydantic (`422`) and DB (`UNIQUE (tenant_id, goods_receipt_id, po_line_id)`). Multiple lines on the *same PO* may reference the same `product_id` (each `po_line_id` maps 1:1 to at most one GRN line per GRN).
   - **Tolerance Bound:** For each `good` PO line `L`:
     $$\text{max\_receivable}(L) = \text{round}_{4}\!\left(L.\text{quantity} \times \left(1 + \frac{L.\text{over\_receipt\_tolerance\_pct}}{100}\right)\right)$$
     using `ROUND_HALF_UP`. At all times, $0 \le L.\text{received\_qty} \le \text{max\_receivable}(L)$, where $L.\text{received\_qty} = \sum(\text{posted } \text{quantity\_received}) - \sum(\text{posted } \text{returned\_qty})$.
   - **Authoritative & Advisory Check:** Both draft GRN save (advisory) and `POST /receipts/{id}/post` (authoritative under `proc_purchase_orders FOR UPDATE`) reject `L.received_qty + grn_line.quantity_received > max_receivable(L)` with **`409 Conflict`** naming SKU, `received_qty`, `requested_qty`, and `max_receivable`.
   - **Receipt Eligibility After Reaching Ordered Quantity:** Once every `good` line on a PO has `received_qty >= quantity`, the PO transitions to **`received`** and **no new GRNs may be created or posted** (`409 Conflict`: `"Purchase order is already fully received."`). Over-receipt within tolerance is valid **only on a delivery made while the PO is still `approved` / `sent` / `partially_received`** (e.g., receiving `103` on a `100`-unit line with `5%` tolerance when prior `received_qty < 100`). If a subsequent GRN reversal reduces a line below `quantity`, the PO steps back to `partially_received` and becomes eligible again.
4. **Posted GRN Immutability vs. `returned_qty` / `version` Tracking:**
   - Once `POST /receipts/{id}/post` commits (`status = 'posted'`), **all core GRN commercial and physical receipt fields are permanently immutable**: header (`purchase_order_id`, `supplier_id`, `warehouse_id`, `receiver_membership_id`, `supplier_delivery_ref`, `received_date`, `notes`, `posted_at`, `posted_by_membership_id`) and every line (`po_line_id`, `product_id`, `quantity_received`, `unit_cost`, `currency`, `ledger_entry_id`) can **never** be edited or deleted (`409` on `PATCH` / `DELETE`).
   - Only `POST /procurement/receipts/{id}/reverse` may increment `proc_goods_receipt_lines.returned_qty` (cumulative returned quantity bounded `0 <= returned_qty <= quantity_received`) and increment `proc_goods_receipts.version += 1` (serving strictly as the optimistic concurrency lock token against concurrent reversals of the same GRN).

---

## 4. Stock Integration, Costing (WAC), Currency & GRN Reversal

### 4.1 Safe WAC Initialization for Existing 3A Stock

Pre-3B `inv_stock_balances` rows may contain stock added with `unit_cost = NULL` (allowed in 3A on `opening_balance`, `adjustment_in`, and `transfer_in`). Unknown historical cost must **never** be treated as `0.0000`, and a new receipt must **never** silently assign its `unit_cost` to pre-existing uncosted stock:

- `inv_stock_balances` adds `wac_unit_cost NUMERIC(18, 4) NULL`, `cost_currency VARCHAR(3) NULL`, and `wac_status VARCHAR(16) NOT NULL DEFAULT 'uninitialized'` (`'uninitialized' | 'valid' | 'incomplete'`).
- **Backfill Initialization (`backfill_procurement_3b.py` per-org with `set_tenant_context`):** Lock each `inv_stock_balances` row `FOR UPDATE` and initialize **only** when `wac_status == 'uninitialized'` (never overwriting `'valid'`, `'incomplete'`, or newer WAC calculations). Replay its `inv_stock_ledger` strictly in `(occurred_at ASC, created_at ASC, id ASC)` order:
  - If `on_hand_qty <= 0`: keep `wac_status = 'uninitialized'`, `wac_unit_cost = NULL`, `cost_currency = NULL`.
  - If `on_hand_qty > 0` and **every** inbound row since the last `balance_after <= 0` carried a non-null `unit_cost` in the same currency (and zero uncosted `opening_balance` / `adjustment_in` / `transfer_in` rows occurred in that positive run): compute the exact moving WAC across that run and set `wac_status = 'valid'`, `wac_unit_cost`, `cost_currency`.
  - Otherwise (any inbound row in the active positive run has `unit_cost IS NULL`, or mixed currencies occurred in pre-3B ledger history): set `wac_status = 'incomplete'`, `wac_unit_cost = NULL`, `cost_currency = NULL`.
- **Conservative Runtime Guard (Pre-Backfill Safety):** If `apply_stock_movement` encounters an unbackfilled row with `old_on_hand > 0` and `wac_status == 'uninitialized'`, it treats the row conservatively as `'incomplete'` (`wac_unit_cost = NULL`) so existing uncosted stock is never silently valued using a new receipt's cost.
- **Recovery from `'incomplete'`:** An `'incomplete'` balance continues accepting physical receipts and issues (recording each movement's exact `unit_cost` on `inv_stock_ledger`), while keeping `wac_status = 'incomplete'` and `wac_unit_cost = NULL` until `on_hand_qty` drains to `<= 0` and a fresh costed inbound layer resets it to `'valid'` (or future 3C valuation tools establish an explicit opening cost layer).

### 4.2 Unified WAC Rules & Single-Authority Mutation (`apply_stock_movement`)

To **prevent double WAC application**, `inv_stock_balances.wac_unit_cost`, `cost_currency`, and `wac_status` are mutated **exclusively inside 3A's `apply_stock_movement`** (`backend/app/modules/inventory/stock_service.py`) — `procurement/receipts_service.py` never writes WAC fields directly:

| Movement Category | Pre-Condition (`old_on_hand`, `wac_status`) | Post-Condition (`new_on_hand`, `wac_unit_cost`, `cost_currency`, `wac_status`) |
| :--- | :--- | :--- |
| **Inbound Costed** (`receipt`, `opening_balance` / `adjustment_in` with `unit_cost != None`, `transfer_in` with `unit_cost != None`) | `old_on_hand <= 0` (empty or negative stock) | If `new_on_hand > 0`: `wac_unit_cost = unit_cost`, `cost_currency = currency`, `wac_status = 'valid'`. If `new_on_hand <= 0` (partial cover of negative stock): `wac_unit_cost = NULL`, `cost_currency = NULL`, `wac_status = 'uninitialized'`. |
| **Inbound Costed** | `old_on_hand > 0` & `wac_status == 'valid'` | If `currency != cost_currency` → **`409 Conflict`**: `"Cannot blend {currency} stock cost into existing {effective_currency} valuation for SKU '{product_sku}' in warehouse '{warehouse_code}' without FX conversion."` (**Admin way out:** issue/amend PO in `{effective_currency}`, receive into another warehouse, or drain stock to `<= 0` first to reset `wac_status = 'uninitialized'`). Else `new_wac = ((old_on_hand * old_wac) + (qty_in * unit_cost)) / new_on_hand` (`ROUND_HALF_UP` to 4 decimals); `wac_status = 'valid'`. |
| **Inbound Costed** | `old_on_hand > 0` & `wac_status == 'incomplete'` (or unbackfilled) | Ledger records `unit_cost` & `currency`; balance keeps `wac_status = 'incomplete'`, `wac_unit_cost = NULL`, `cost_currency = NULL` (never assumes old stock = `0` and never overwrites old stock cost). |
| **Inbound Uncosted** (`opening_balance` / `adjustment_in` / `transfer_in` with `unit_cost == None`) | Any | If `new_on_hand > 0`: `wac_status = 'incomplete'`, `wac_unit_cost = NULL`, `cost_currency = NULL`. If `new_on_hand <= 0`: `'uninitialized'`. |
| **Standard Outbound** (`adjustment_out`, `transfer_out`, `reservation_fulfill`) | Any | Unit WAC is unchanged while `new_on_hand > 0` (`valid` stays `valid` with `old_wac`; `incomplete` stays `incomplete`). If `new_on_hand <= 0`: resets to `wac_status = 'uninitialized'`, `wac_unit_cost = NULL`, `cost_currency = NULL`. |
| **Return to Supplier** (`return_to_supplier`) | Any | Outbound inventory valuation backs out at **current inventory WAC** (`valuation_unit_cost = old_wac` when `wac_status == 'valid'`, else `NULL`). While `new_on_hand > 0`, `wac_unit_cost` stays exact (`old_wac` or `incomplete`); if `new_on_hand <= 0`, resets to `'uninitialized'`. |

- **Dispatch-Time Transfer Cost & Currency Preservation:**
  - `inv_stock_transfer_lines` stores nullable `unit_cost` and `currency`.
  - On `dispatch_transfer`: snapshot `src_balance.wac_unit_cost` and `src_balance.cost_currency` (when `wac_status == 'valid'`, else `None`) onto `inv_stock_transfer_lines` and pass them to `apply_stock_movement(..., TRANSFER_OUT)`.
  - On `receive_transfer`: pass the **snapshotted** `ln.unit_cost` and `ln.currency` to `apply_stock_movement(..., TRANSFER_IN)` (even if source WAC changed while `in_transit`).
  - On `cancel_transfer` (while `in_transit`): pass the **snapshotted** `ln.unit_cost` and `ln.currency` to `apply_stock_movement(..., ADJUSTMENT_IN)` to restore source stock and cost basis faithfully.

### 4.3 Inbound GRN Posting & Cost / Currency Rules (Requirement `c`)

1. `POST /procurement/receipts/{id}/post` computes effective net receipt cost from the PO line:
   - `effective_unit_cost = (po_line.line_total / po_line.quantity).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)` when `po_line.discount_pct > 0`, else `po_line.unit_cost`.
   - Zero PO-vs-GRN price variance exists in 3B; vendor invoice variances are handled in 3D AP Bills.
2. **Currency Rule:** `po.currency` may differ from `sales_products.currency` (sales default price only) and `organization_settings.default_currency`, **except** when receiving into a warehouse/product with `on_hand_qty > 0` and `wac_status == 'valid'` in a different `cost_currency`, which rejects with **`409 Conflict`**: `"Cannot blend {currency} stock cost into existing {effective_currency} valuation for SKU '{product_sku}' in warehouse '{warehouse_code}' without FX conversion."` (admin way out: match `{effective_currency}`, use another warehouse, or drain warehouse stock to `<= 0` first to reset `wac_status` to `'uninitialized'`).
   - **Receiving into `'incomplete'` or `'uninitialized'` balances:** If `old_on_hand <= 0` and `'uninitialized'`, `new_on_hand > 0` sets `wac_status = 'valid'`, `wac_unit_cost = unit_cost`, `cost_currency = currency`. If `old_on_hand > 0` and `'incomplete'` (or unbackfilled `'uninitialized'`), `inv_stock_ledger` records `unit_cost` and `currency`, while `inv_stock_balances` keeps `wac_status = 'incomplete'`, `wac_unit_cost = NULL`, and `cost_currency = NULL`.
   - **Zero-balance reset:** Returning or issuing stock down to `on_hand_qty == 0` resets `wac_status = 'uninitialized'`, `wac_unit_cost = NULL`, `cost_currency = NULL`, so the next costed receipt restarts WAC cleanly in that delivery's currency.
3. Calls `apply_stock_movement(..., movement_type=StockMovementType.RECEIPT, quantity_delta=+grn_line.quantity_received, unit_cost=effective_unit_cost, currency=po.currency, reference_type=StockReferenceType.GOODS_RECEIPT, reference_id=grn.id, reference_number=grn.grn_number)`, stores `grn_line.ledger_entry_id = ledger.id`, increments `po_line.received_qty`, transitions the PO to `received` (if all `good` lines have `received_qty >= quantity`) or `partially_received`, and **increments `po.version += 1`**. (Distinct PO lines sharing the same `product_id` lock the `(warehouse_id, product_id)` stock balance once in sorted order.)

### 4.4 GRN Reversal / Return-to-Supplier Valuation & Stock Rules (Requirement `e`)

`POST /procurement/receipts/{id}/reverse` (requiring `Idempotency-Key`, `expected_version` matching `grn.version`, `reason`, and `lines: [{grn_line_id, quantity_returned}]` up to `quantity_received - returned_qty`):

1. **Separate Commercial vs. Inventory Valuation (No Silent Fallback or Capping):**
   - `proc_goods_receipt_reversal_lines.commercial_unit_cost` + `currency` always preserve the **exact historical PO/GRN commercial unit cost** (`grn_line.unit_cost`, `grn_line.currency`) for supplier credit reconciliation and 3D AP debit memos.
   - `proc_goods_receipt_reversal_lines.valuation_unit_cost` + `valuation_currency` capture the **actual inventory valuation cost removed from `inv_stock_balances`** (`balance.wac_unit_cost` + `balance.cost_currency` if `balance.wac_status == 'valid'`, or `NULL` if `'incomplete'` / `'uninitialized'`).
   - `inv_stock_ledger` (`movement_type = 'return_to_supplier'`, `reference_type = 'grn_reversal'`, `reference_id = reversal.id`, `reference_number = reversal.reversal_number`) records `unit_cost = valuation_unit_cost` and `currency = valuation_currency`. Because inventory backs out at current WAC (and `rts_line` preserves `commercial_unit_cost` separately), WAC never drifts, never needs negative-residual fallbacks, and never requires cost capping. Commercial-vs-valuation return variance (`(commercial_unit_cost - valuation_unit_cost) * quantity_returned`) is computed **only** when `valuation_unit_cost IS NOT NULL` and `valuation_currency == currency` (never computed across different currencies without FX rules).
2. **Already Sold / Reserved Stock & `allow_negative_stock`:**
   - Executed via `apply_stock_movement(..., allow_negative_stock=allow_negative)`.
   - When `allow_negative_stock == False`: if `on_hand_qty - quantity_returned < reserved_qty`, fails with **`409 Conflict`** naming SKU, warehouse code, `available_qty`, and requested return quantity.
   - When `allow_negative_stock == True`: return succeeds, driving `on_hand_qty` negative (`wac_status -> 'uninitialized'`).
3. **PO Line & Status Update:** Increments `grn_line.returned_qty`, increments `grn.version += 1`, decrements `po_line.received_qty`, and **always increments `po.version += 1`**; if PO is not `closed`, recalculates PO status (`received` → `partially_received` / `sent` / `approved`); if PO is `closed`, PO remains `closed`.

---

## 5. Permissions, Segregation of Duties, Visibility & Backfill

### 5.1 `PROCUREMENT_3B_PERMISSIONS` (25 Permissions) & Role Mappings (Requirement `a`)

Added to [`backend/app/modules/rbac/catalog.py`](../../backend/app/modules/rbac/catalog.py):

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

*(Total: **25 permissions**. `Sales Rep` receives `procurement:requisitions:read`, `create`, `update`, and `submit` for their own requisitions only; `suggested_supplier_id` is omitted or gated behind `procurement:suppliers:read`. Granting `Organization Admin` and `Sales Manager` full 3B permissions enables immediate two-person SoD out of the box, while Admins can create specialized custom roles such as `Procurement Buyer` or `Warehouse Receiver` in `/settings/roles`.)*

**Default Role × Field Visibility Matrix:**

| Resource / Field Group | Org Admin | Sales Mgr | Sales Rep | Read-Only | Member |
| :--- | :---: | :---: | :---: | :---: | :---: |
| **Suppliers** (`code`, `name`, `legal_name`, `email`, `phone`, `website`, `contact_*`, `address`, `tax_id`, `tax_registration_type`, `notes`) | Full CRUD + CSV Export | Full CRUD + CSV Export | `403` Denied | Read Only (`403` Export/Mutate) | `403` Denied |
| **Requisitions** (`pr_number`, `requester_*`, `warehouse_*`, `justification`, costs, approval/rejection fields) | All Tenant PRs + Mutate | All Tenant PRs + Mutate | **Own PRs only** (`404` others; create/edit/submit own) | All Tenant PRs (Read Only) | `403` Denied |
| **Requisition Line Supplier** (`suggested_supplier_id`, `suggested_supplier_name`) | Visible | Visible | **Redacted (`null` / `403` on input)** | Visible | `403` Denied |
| **Purchase Orders** (`po_number`, supplier/warehouse labels, pricing, `notes`, `closed_reason`, `cancellation_reason`) | All Tenant POs + Mutate + CSV Export | All Tenant POs + Mutate + CSV Export | `403` Denied | All Tenant POs (Read Only; `403` Export) | `403` Denied |
| **Goods Receipts & RTS** (`grn_number`, `supplier_delivery_ref`, `unit_cost`, `commercial_unit_cost`, `valuation_unit_cost`, `reason`) | All PO-Visible GRNs/RTS + Post/Reverse + Export | All PO-Visible GRNs/RTS + Post/Reverse + Export | `403` Denied | All PO-Visible GRNs/RTS (Read Only; `403` Export) | `403` Denied |

### 5.2 Segregation of Duties (SoD) Rule & Single-Admin Org Flow (Requirement `a`)

- **PR Approval (`POST /procurement/requisitions/{id}/approve`):** Requires `procurement:requisitions:approve`. Checks `organization_settings.allow_self_approval_procurement` (`FOR SHARE`). If `False` (default) and `pr.requester_membership_id == principal.membership_id`, returns **`403 Forbidden`** (`code="segregation_of_duties_violation"`).
- **PO Approval (`POST /procurement/orders/{id}/approve`):** Requires `procurement:orders:approve`. Checks `organization_settings.allow_self_approval_procurement` (`FOR SHARE`). If `False` (default) and `po.creator_membership_id == principal.membership_id`, returns **`403 Forbidden`** (`code="segregation_of_duties_violation"`).
- **Single-Admin Organization Behavior & Remediation:** All new and backfilled organizations default to `allow_self_approval_procurement = false` (strictest SoD posture). In a single-user organization, an admin who creates a PR/PO receives `403 segregation_of_duties_violation` on `/approve` until an explicit policy toggle is saved via `PATCH /api/v1/organizations/current/settings` (`{"allow_self_approval_procurement": true}`), which requires `organizations:settings:update` (held by `Organization Admin`, denied `403` to `Sales Manager`/`Sales Rep`/`Read-Only`), emits audit action `organization.settings.updated` in `audit_logs`, and exposes `allow_self_approval_procurement` and `default_over_receipt_tolerance_pct` in Organization Settings.

### 5.3 Visibility, Ownership & Deletion Guards (Requirement `f`)

1. **Suppliers (`proc_suppliers`):** **Tenant-wide** directory (visible to any principal holding `procurement:suppliers:read`). Soft-delete (`DELETE /procurement/suppliers/{id}`) returns **`409 Conflict`** if referenced by open PRs (`draft`, `submitted`, `approved`), open POs (`draft`, `approved`, `sent`, `partially_received`), or `draft` GRNs.
2. **Purchase Requisitions & Purchase Orders:** `read_all` sees all non-deleted tenant rows; `:read` only sees `requester_membership_id == principal.membership_id` (PR) or `creator_membership_id == principal.membership_id` (PO). Hidden records return identical `404 Not Found`.
3. **Goods Receipts & Reversals:** Inherit parent `proc_purchase_orders` visibility; hidden parent PO → identical `404 Not Found`.
4. **Member Deactivation:** `requester_membership_id` and `creator_membership_id` remain immutable historical/SoD attributes on PRs/POs (never nulled on deactivation); managers/admins with `read_all` manage open records left by deactivated members.

### 5.4 Backfill (`backfill_procurement_3b.py`) & Readiness Check (Requirement `i`)

- **`--catalog-only`:** Upserts all 25 `PROCUREMENT_3B_PERMISSIONS` into `permissions` and feeds `procurement_permissions_present(session)` in `GET /api/v1/health/ready` (`503` if missing).
- **`--all-orgs` / `--tenant-id <UUID>`:** Discovers active non-deleted orgs via `discover_active_organizations`, acquires `set_tenant_context` + `organizations FOR UPDATE`, syncs `PROCUREMENT_3B_PERMISSIONS` onto canonical system roles (preserving custom roles), and runs idempotent WAC initialization (§4.1) on any `inv_stock_balances` still at `wac_status = 'uninitialized'`.
- **Existing Orgs Guarantee:** Backfill **never** seeds sample suppliers, **never** modifies `allow_negative_stock`, **never** alters stock quantities or existing Sales/CRM orders, and leaves `allow_self_approval_procurement = false` (`default_over_receipt_tolerance_pct = 0.00`).

---

## 6. Concurrency, Verified Global Lock Order, `expected_version` & `Idempotency-Key`

### 6.1 Verified Global Lock Order (Reconciled Against Actual 2E & 3A Code)

**Verified Existing Code Lock Orders (Inspected Directly):**
- `sales/orders_service.py` (`confirm_order`): `idempotency_keys` → `sales_orders (FOR UPDATE)` → `sales_products (FOR SHARE, ORDER BY id ASC)` → `organization_settings (FOR SHARE)` → `inv_warehouses (FOR SHARE)` → `inv_stock_balances (ORDER BY warehouse_id, product_id FOR UPDATE)`.
- `sales/orders_service.py` (`cancel_order`): `sales_orders (FOR UPDATE)` → `inv_stock_reservations (ORDER BY id ASC FOR UPDATE)` → `inv_stock_balances (ORDER BY warehouse_id, product_id FOR UPDATE)`.
- `inventory/stock_service.py` (`create_stock_adjustment`): `idempotency_keys` → `organization_settings (FOR SHARE)` → `inv_warehouses (FOR SHARE)` → `sales_products (FOR SHARE)` → `inv_stock_balances (FOR UPDATE)` → `inv_number_sequences`.
- `inventory/transfers_service.py` (`dispatch` / `receive` / `cancel`): `idempotency_keys` → `organization_settings (FOR SHARE)` → `inv_stock_transfers (FOR UPDATE)` → `inv_warehouses (FOR SHARE, ORDER BY id ASC)` → `sales_products (FOR SHARE, ORDER BY id ASC)` → `inv_stock_balances (ORDER BY warehouse_id, product_id FOR UPDATE)`.
- `inventory/reservations_service.py` (`manual_release_reservation`): `idempotency_keys` → `inv_stock_reservations (FOR UPDATE)` → `inv_warehouses (FOR SHARE)` → `sales_products (FOR SHARE)` → `inv_stock_balances (FOR UPDATE)`.
- `inventory/warehouses_service.py` (`delete_warehouse`): `inv_warehouses (FOR UPDATE)` → **plain MVCC `SELECT count()`** guards (zero row locks on `inv_stock_*` or `proc_*`).
- `sales/catalog_service.py` (`delete_product`): `sales_products (FOR UPDATE)` → **plain MVCC `SELECT count()`** guards (zero row locks on `sales_*` lines or `proc_*`).

**Acyclicity Proof for Extended 3B Lock Order:**
- `organization_settings (FOR SHARE)` vs. `sales_products (FOR SHARE)` in `confirm_order`: both are compatible `FOR SHARE` locks, and exclusive writers (`update_organization_settings`, `update_product`, `delete_product`) never acquire the other table.
- `delete_warehouse` (`inv_warehouses FOR UPDATE`) and `delete_product` (`sales_products FOR UPDATE`) acquire **zero locks after their target row** (their 3B dependency checks use plain MVCC `SELECT count()` queries, matching their existing 2E/3A guards), so 3B locking `proc_*` before `inv_warehouses (FOR SHARE)` / `sales_products (FOR SHARE)` creates **zero deadlock cycles**. Under PostgreSQL `READ COMMITTED`, concurrent `create_requisition` / `create_purchase_order` (`SELECT ... WHERE deleted_at IS NULL FOR SHARE`) vs `delete_warehouse` / `delete_product` (`FOR UPDATE` + MVCC `SELECT count()`) serializes cleanly on the parent row lock: either create commits first and delete observes the open document (`409 Conflict`), or delete commits first and create re-evaluates `WHERE deleted_at IS NULL` after lock release and returns `404 Not Found` — preventing orphaned active references without lock upgrades.

**Mandatory 3B Execution Order (Zero Lock Upgrades & Replay Safeguards):**
1. RBAC & visibility pre-checks (`SELECT` only — `403`/`404` before locks or `idempotency_keys`)
2. `begin_idempotency(...)` — on any **replay** (`replay is not None`), **reauthorize** RBAC/SoD/visibility for the current caller before returning the stored response (`403`/`404` if revoked/hidden)
3. `organization_settings (FOR SHARE)`
4. `proc_suppliers (FOR SHARE` or `FOR UPDATE)`
5. `proc_requisitions (FOR UPDATE)` *(+ `proc_requisition_lines`)*
6. `proc_purchase_orders (FOR UPDATE)` *(+ `proc_purchase_order_lines` `ORDER BY id ASC`)*
7. `proc_goods_receipts (FOR UPDATE)` *(+ `proc_goods_receipt_lines` `ORDER BY id ASC`)*
8. `inv_warehouses (FOR SHARE, ORDER BY id ASC)`
9. `sales_products (FOR SHARE, ORDER BY id ASC)`
10. **Recheck visibility, `deleted_at IS NULL`, SoD, `version == expected_version`, and lifecycle/tolerance guards under locks**
11. `inv_stock_balances (ORDER BY warehouse_id ASC, product_id ASC FOR UPDATE)` *(deduplicated & sorted across all lines, including duplicate-product PO lines)*
12. `inv_stock_ledger` / `proc_goods_receipt_reversals` (`INSERT`)
13. `proc_number_sequences` (`PR-`, `PO-`, `GRN-`, `RTS-YYYY-NNNNNN`) allocated **last**, immediately before `INSERT`.

### 6.2 `Idempotency-Key` Scope Strings (`<= 64` chars) & `expected_version` Matrix (Requirement `h`)

| Endpoint | `Idempotency-Key` | Exact Scope String (Max Len) | `expected_version` |
| :--- | :--- | :--- | :--- |
| `POST /procurement/suppliers` | **Required** (`400`) | `"proc.sup.create"` (`15`) | N/A |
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

### 6.3 Concurrent Double-Receive, Over-Receipt & Reversal Safety

- **Double-Post on Same GRN:** Concurrent `POST /receipts/{id}/post` calls lock `proc_purchase_orders FOR UPDATE` then `proc_goods_receipts FOR UPDATE`. The first posts (`status = 'posted'`, `version += 1`); the second sees `status != 'draft'` / `version != expected_version` and returns **`409 Conflict`** (same `Idempotency-Key` returns stored `200` replay).
- **Concurrent Multi-GRN Over-Receipt Race:** Two draft GRNs racing on the same PO line serialize on `proc_purchase_orders FOR UPDATE`; the second sees updated `received_qty` and rejects with **`409 Conflict`** if `max_receivable` would be exceeded.
- **Concurrent Reversal Race:** Two concurrent `POST /receipts/{id}/reverse` calls serialize on `proc_purchase_orders FOR UPDATE` + `proc_goods_receipts FOR UPDATE`; `grn.version` ensures the stale call fails with **`409 Conflict`**.
- **Idempotency Replay & Payload Mismatch (`422`):** Across every mutating action (`approve`, `send`, `post`/receive, `reverse`, `create`, `submit`, `reject`, `convert-to-po`, `cancel`, `close`), `begin_idempotency` returns the stored cached response when replayed with an identical key + request payload (after reauthorizing RBAC/SoD/visibility), and returns **`422 Unprocessable Entity`** (`code="idempotency_payload_mismatch"`) if the same `Idempotency-Key` is reused with a different request payload.

---

## 7. API Design, String-Length Unit Test, CSV Exports & Audit

All request schemas enforce `ConfigDict(extra="forbid")`, strip optional text, apply `_reject_explicit_null` on non-nullable PATCH fields, clear explicit `null`s via `model_fields_set`, paginate via `PaginatedResponse[T]` (`limit` 1..100, `offset >= 0`), and cap `q` at `200` chars with `escape_like_pattern`.

### 7.1 Endpoints (`/api/v1/procurement/...`)

| Method | Path (under `/api/v1`) | Permission Gate | Notes |
| :--- | :--- | :--- | :--- |
| `GET` | `/procurement/suppliers` | `procurement:suppliers:read` | Paginated (`is_active`, `currency`, `q`) |
| `GET` | `/procurement/suppliers/export` | `procurement:suppliers:export` | Formula-escaped CSV, 5,000-row cap, Redis `429`, audit |
| `POST` | `/procurement/suppliers` | `procurement:suppliers:manage` | **Requires `Idempotency-Key`** (`400`); unique lower `code` (`409`) |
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

Following [`test_inventory_3a_generated_strings_fit_column_lengths`](../../backend/tests/test_inventory_3a.py#L856), add `test_procurement_3b_generated_strings_fit_column_lengths` verifying via AST + SQLAlchemy metadata:
- All `begin_idempotency(..., scope=...)` strings in `app/modules/procurement/*.py` `<= 64` chars (`IdempotencyKey.scope`).
- All `record_audit_event(..., action=..., resource_type=...)` strings `<= 100` (`action`) and `<= 64` (`resource_type`).
- All `InvStockLedger` `movement_type` (`<= 32`), `reference_type` (`<= 32`), `reference_number` (`<= 32`), `reason` (`<= 255`), and `wac_status` (`<= 16`) strings fit DB columns.
- All `ProcNumberSequence` `doc_type` (`<= 24`), `prefix` (`<= 16`), and rendered document numbers (`PR-`, `PO-`, `GRN-`, `RTS-9999-999999999` `<= 32`) fit `VARCHAR(32)`.
- Every Pydantic `max_length` across Supplier, PR, PO, GRN, and Reversal schemas fits its DB column (`code <= 32`, `name <= 160`, `legal_name <= 200`, `email/contact_email <= 320`, `phone/contact_phone <= 40`, `website <= 255`, `contact_name <= 120`, `payment_terms_label <= 64`, `tax_id <= 64`, `tax_registration_type <= 32`, `country_code <= 2`, `state_code <= 16`, `supplier_delivery_ref <= 64`, `rejection_reason <= 500`, `closed_reason/cancellation_reason/reversal.reason <= 255`, `notes/justification <= 10000`, `sku_snapshot <= 64`, `name_snapshot <= 160`, `unit_of_measure <= 24`).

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
- **Settings Integration (`/settings/organizations`):** Admin-only `"Procurement Policy"` card exposing `allow_self_approval_procurement` (with explicit SoD warning banner) and `default_over_receipt_tolerance_pct`.
- **States & Gating:** Explicit `Skeleton` loading states, `EmptyState` guidance, `ErrorState` with `Retry`, `ConfirmDialog` for destructive/irreversible actions, `Toast` notifications, and `ProcurementRouteGuard` hiding unauthorized routes/actions.
- **Per-Currency Display & SoD UX:** Monetary values display `{currency} {amount}` in `tabular-nums` (never summed across currencies); PR/PO detail disables `"Approve"` with an inline SoD notice when `requester_membership_id === currentMembershipId` / `creator_membership_id === currentMembershipId` and `allow_self_approval_procurement === false`; every Idempotency-Key endpoint uses `useIdempotencyIntent` and handles `409` via reload recovery.
- **Every Display Name Included in Backend DTOs:** List and detail DTOs explicitly declare `supplier_code`, `supplier_name`, `warehouse_code`, `warehouse_name`, `requester_name`, `creator_name`, `approver_name`, `receiver_name`, `sku`, `product_name`, `product_type`, `po_number`, and `grn_number`.

### 8.2 API Contract & Real-Payload Tests (Requirement `g` & Review Item 9)

To guarantee frontend types and runtime payloads never drift from backend responses:

1. **Deterministic OpenAPI Snapshot (`backend/tests/test_openapi_contract.py`):**
   - Runs in the `backend` CI job (`create_app().openapi()` — zero DB/Redis required) and fails if `docs/api/openapi.json` is out of date.
2. **Real API Response Payload Tests (`backend/tests/test_procurement_3b_contracts.py`):**
   - Executes real FastAPI endpoints (`AsyncClient` against live service + SQLAlchemy) for every 3B resource (`Supplier`, `PurchaseRequisition`, `PurchaseOrder`, `GoodsReceipt`, `GoodsReceiptReversal`, `PaginatedResponse`, `409` / `422` errors, and `OrganizationSetting`), validates **every actual JSON response payload** against the OpenAPI response schema (nested `address` object, decimal strings, nullable timestamps, `lines[]`, `reversals[]`, display names), and exports/verifies golden fixture payloads consumed by the frontend test suite.
3. **TypeScript AST ↔ OpenAPI & Real-Payload Contract Test (`frontend/tests/procurement-contract.test.ts`):**
   - Runs inside `npm test` in the `frontend` CI job using `typescript`'s built-in compiler API (`ts.createProgram`, zero new npm dependencies):
     - Verifies every endpoint path + HTTP method in `services/procurement.ts` exists in `docs/api/openapi.json`.
     - Verifies every TypeScript request/response interface in `types/procurement.ts` (and `inventory.ts`/`sales.ts`) matches OpenAPI `components.schemas` (field names, optionality, `| null`, nested objects/arrays, display names).
     - Validates the backend-generated **real API response payloads** against the TypeScript interfaces at runtime so mocked Jest tests can never mask real serialization mismatches (such as `address` dict vs string or missing display fields).

---

## 9. Verification & Test Plan

| Layer | Mandatory Acceptance Coverage |
| :--- | :--- |
| **Backend Unit & API (SQLite/FastAPI)** | `NUMERIC(18, 4)` / `NUMERIC(18, 2)` bounds & `ROUND_HALF_UP` totals (`422`, never `500`); `ConfigDict(extra="forbid")`; `test_procurement_3b_generated_strings_fit_column_lengths` (all 25 permissions, all scopes `<= 64`, `Idempotency-Key` mandatory `400` on supplier create and all state transitions); SoD enforcement (`403` vs `allow_self_approval_procurement=true`); PR/PO/GRN lifecycles; service-type products on PR/PO (`422` on GRN, excluded from PO receipt completion, explicit `/close` on service-only PO); cumulative receipt & tolerance bounds, duplicate `po_line_id` `422`, receipt blocked `409` once PO reaches `received`; WAC initialization (`valid` vs `incomplete` vs `uninitialized`, never treating unknown as `0` or overwriting existing uncosted stock), dispatch-time transfer cost preservation across receipt/cancel, single WAC mutation authority (no double application), currency mismatch `409`; GRN reversal (`RTS-YYYY-NNNNNN`) preserving `commercial_unit_cost` separately from `valuation_unit_cost` without fallback/capping, `allow_negative_stock` interaction, and `returned_qty`/`version` concurrency lock while core posted GRN fields stay immutable; supplier delete guard (`409`); CSV formula escaping, 5,000-row cap, Redis `429`; `AUDIT-01` sanitization; `test_openapi_contract.py` + `test_procurement_3b_contracts.py` real payload validation |
| **Live PostgreSQL (`app_runtime`, `FORCE RLS`)** | Migration `0016` `upgrade → downgrade → upgrade` (`db_migrator`) on empty DB + atomic `downgrade()` abort test when `'receipt'`/`'return_to_supplier'` ledger rows exist (zero partial drops); fail-closed `FORCE RLS`; cross-tenant composite FKs (`ForeignKeyViolation`) including `uq_inv_stock_ledger_tenant_id_id`; `proc_goods_receipt_reversals` & lines `UPDATE`/`DELETE` blocked for `app_runtime`; hidden-record `404` matrix; concurrent double-post (`[200, 409]`), concurrent multi-GRN over-receipt race (`[200, 409]`), concurrent GRN reversal (`[200, 409]`), concurrent PR `convert-to-po` (`[201, 409]`), and concurrent `delete_product`/`delete_warehouse` vs PO/GRN (zero deadlocks); `backfill_procurement_3b.py --catalog-only` & `--all-orgs` idempotency + existing-org WAC initialization & non-interference |
| **Frontend (Jest / RTL, Contract & Chromium QA)** | `procurement-contract.test.ts` (OpenAPI AST parity + real API response payload validation); RBAC gating (Admin, Sales Manager, Sales Rep, Read-Only, custom Buyer/Receiver); SoD disabled Approve notice; `Idempotency-Key` headers & double-click guard; `409` reload recovery; org-switch cache clear; responsive Light & Dark Chromium QA (`1920`, `1440`, `1280`, `390 px`, `>= 44 px` targets, `0` console errors / `5xx`) |

---

## 10. Handoffs to 3C (GL) & 3D (AP Bills, 3-Way Match) and Existing-Code Changes

### 10.1 Clean Handoffs to 3C (GL) & 3D (AP Bills & 3-Way Match)

- **To 3C (Core Finance & GL):** `proc_suppliers` carries nullable tax placeholders (`tax_id`, `tax_registration_type`, `country_code`, `state_code`) ready for GST/VAT validation once the pre-3C GST & INR decision lands; `inv_stock_balances` (`wac_unit_cost`, `cost_currency`, `wac_status`) and `inv_stock_ledger` (`receipt`, `return_to_supplier`, `transfer_out`, `transfer_in`) provide exact valuation inputs and explicit `'incomplete'` flags for GL inventory/COGS journals.
- **To 3D (AP Bills & 3-Way Match):** 3B exposes `proc_purchase_orders` / `proc_purchase_order_lines`, `proc_goods_receipts` / `proc_goods_receipt_lines` (`quantity_received - returned_qty` = net billable received quantity), and `proc_goods_receipt_reversals` / `proc_goods_receipt_reversal_lines` (`commercial_unit_cost` vs. `valuation_unit_cost` variance) so 3D AP Bills (`BILL-YYYY-NNNNNN`) can execute PO ↔ GRN ↔ Bill 3-way matching, price/return variance posting, and GRNI clearing without altering 3B schemas.

### 10.2 Exact 3B Changes Required in Existing Code (Requirement `j`)

| Area | File(s) | Exact Change |
| :--- | :--- | :--- |
| **Migration & Models** | New `backend/migrations/versions/20261215_0016_procurement_core.py` | Creates `proc_*` tables + extends `organization_settings`, `inv_stock_balances` (`wac_unit_cost`, `cost_currency`, `wac_status`), `inv_stock_transfer_lines` (`unit_cost`, `currency`), and `inv_stock_ledger` (`uq_inv_stock_ledger_tenant_id_id` + `CHECK`s). Never touches `0001`–`0015`. |
| **Organizations** | `backend/app/modules/organizations/models.py`, `schemas.py`, `service.py` | Add `allow_self_approval_procurement` and `default_over_receipt_tolerance_pct` to `OrganizationSetting`, `OrganizationSettingRead`, `OrganizationSettingUpdate`, `update_organization_settings`, and `create_organization_for_user`. |
| **Inventory 3A** | `backend/app/modules/inventory/models.py`, `schemas.py`, `stock_service.py`, `transfers_service.py`, `warehouses_service.py` | Add `RECEIPT`/`RETURN_TO_SUPPLIER` and `GOODS_RECEIPT`/`GRN_REVERSAL` enums, `wac_unit_cost`/`cost_currency`/`wac_status` on `InvStockBalance` & `StockBalanceRead`, single-authority WAC logic in `apply_stock_movement`, dispatch-time `unit_cost`/`currency` snapshot on `InvStockTransferLine` across `dispatch`/`receive`/`cancel`, and plain-`SELECT` 3B open-doc guards in `delete_warehouse`. |
| **Sales 2E** | `backend/app/modules/sales/catalog_service.py` | Extend `delete_product` plain-`SELECT` guard (`409`) for open `proc_requisition_lines`, open `proc_purchase_order_lines`, and `draft` `proc_goods_receipt_lines`. |
| **RBAC & Readiness** | `backend/app/modules/rbac/catalog.py`, `service.py`; `backend/app/api/v1/health.py`, `router.py` | Register 25 `PROCUREMENT_3B_PERMISSIONS`, `backfill_organization_rbac_3b`, `procurement_permissions_present` in `/health/ready`, and `procurement_router` in `api_v1_router`. |
| **Frontend Shell & Settings** | `frontend/components/layout/app-shell.tsx`, `frontend/app/(dashboard)/settings/organizations/page.tsx`, organization types | Add permission-gated `"Procurement"` sidebar section and `"Procurement Policy"` card in Organization Settings. |
| **CI & Integration Tests** | `.github/workflows/ci.yml`, `backend/tests/integration/test_live_postgres_rls.py` | Add `alembic downgrade 20261214_0015` / `upgrade head` + `backfill_procurement_3b --catalog-only` in `live-infrastructure`; update expected Alembic head to `20261215_0016`. |

### 10.3 Deployment Order, Readiness & Safe Downgrade Procedure

To prevent another Phase 3A-style `/api/v1/health/ready` `503` during rollout:
1. **Pre-Upgrade Backup:** Take a consistent PostgreSQL backup prior to applying migration `0016`.
2. **Migrate (`db_migrator`):** Run `alembic upgrade head` (`20261215_0016_procurement_core`).
3. **Seed Global Permission Catalog Before App Startup:** Run `python -m app.scripts.backfill_procurement_3b --catalog-only` (`migration_database_url`) so all 25 `PROCUREMENT_3B_PERMISSIONS` exist before FastAPI starts.
4. **Deploy Application & Verify Readiness:** Start FastAPI (`app_runtime`) and Celery workers; verify `GET /api/v1/health/ready` returns `200 OK` with `"procurement_permissions": {"status": "ok"}`.
5. **Backfill Organizations & Initialize WAC:** Run `python -m app.scripts.backfill_procurement_3b --all-orgs` (idempotent; syncs canonical role grants and initializes `inv_stock_balances.wac_status` only for untouched `'uninitialized'` pre-3B rows).
6. **Safe Downgrade Restriction:** `alembic downgrade 20261214_0015` restores strict 3A `inv_stock_ledger` `CHECK` constraints first and atomically aborts with `CheckViolation` if any `'receipt'`, `'return_to_supplier'`, `'goods_receipt'`, or `'grn_reversal'` ledger rows exist. Once procurement receipts have been posted in an environment, roll back via point-in-time database backup restore rather than `alembic downgrade`.

---

## 11. Risks & Open Decisions

### 11.1 Key Technical Risks

1. **Pre-3B Uncosted Balances (`wac_status = 'incomplete'`):** Mixing uncosted 3A stock with new GRN receipts would distort valuation if guessed as `0` or overwritten. *Mitigation:* Explicit `wac_status = 'incomplete'` state preserved until stock drains to `<= 0` or 3C establishes opening cost layers.
2. **Cross-Module Lock Contention (`procurement` ↔ `inventory` ↔ `sales`):** GRN post/reverse locks `proc_purchase_orders` then `inv_stock_balances`, while Sales Order `/confirm` locks `sales_orders` then `inv_stock_balances`, and `delete_warehouse`/`delete_product` use plain MVCC `SELECT` dependency checks. *Mitigation:* Verified acyclic lock order (§6.1) + live PostgreSQL concurrency tests.
3. **Unsafe Migration Downgrade After Receipt Ledger Writes:** Dropping 3B tables while `inv_stock_ledger` holds `'receipt'` rows would fail strict 3A `CHECK` restoration. *Mitigation:* `downgrade()` restores strict 3A `CHECK` constraints first so PostgreSQL aborts transactionally before dropping any `proc_*` table.

### 11.2 Open Decisions (Approved in Principle)

| # | Decision | Resolution (Approved in Principle) | Status |
| :--- | :--- | :--- | :---: |
| **1** | **Segregation of Duties Default & Override** | `organization_settings.allow_self_approval_procurement = false` by default, toggleable by Org Admin. | **Approved** |
| **2** | **Over-Receipt Tolerance Policy** | `organization_settings.default_over_receipt_tolerance_pct = 0.00`, copied onto `proc_purchase_order_lines.over_receipt_tolerance_pct` (`0..100`). | **Approved** |
| **3** | **Currency Mismatch Rule for PO vs. Warehouse WAC** | Any ISO 4217 currency allowed on POs; `409` at GRN post only if blending into positive `'valid'` stock in another `cost_currency`. | **Approved** |
| **4** | **GRN Reversal Mechanism** | Atomic immutable `RTS-YYYY-NNNNNN` (`proc_goods_receipt_reversals`) + `return_to_supplier` ledger entries + separate `commercial_unit_cost` / `valuation_unit_cost`. | **Approved** |
| **5** | **Role Mappings vs. New System Role** | Map 25 permissions onto existing 5 canonical roles (`Admin` & `Sales Manager` full; `Sales Rep` PR requester only; `Read-Only` all reads; `Member` unchanged) + custom roles. | **Approved** |
| **6** | **Supplier Tax Placeholders Under Pending GST/INR Gate** | Nullable unvalidated placeholders (`tax_id`, `tax_registration_type`, `country_code`, `state_code`) on `proc_suppliers`; GST validation deferred to 3C. | **Approved** |
| **7** | **Service-Only PO Completion** | Explicit `POST /orders/{id}/close` (`approved`/`sent` → `closed`). | **Approved** |
| **8** | **PR-to-PO Conversion Cardinality** | 1:1 PR → single PO in 3B (`convert-to-po`). | **Approved** |
