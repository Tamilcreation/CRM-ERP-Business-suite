# Phase 3 — Supply Chain & Core Financials Implementation Plan

> **Status:** Phase 3A Approved (Decisions 1–7 locked in §3; ready for 3A backend implementation).
>
> **Baseline:** `ef02a4a` on `main`, with [all CI jobs green](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/49305770046) and Alembic head `20261213_0014_sales_core`.
>
> **Dependencies:** [Project Status](../PROJECT_STATUS.md), [Module Roadmap](../requirements/module-roadmap.md), [Phase 2E Plan](../sales/phase2e-plan.md), [Phase 2 Plan](../crm/phase2-plan.md), [Phase 2B Plan](../crm/phase2b-plan.md), and [Tenant-Safe Schema Pattern](../tenant-safe-schema-pattern.md).

---

## 1. Phase 3 Sub-Phase Breakdown & Recommended Order

Phase 3 (*Supply Chain & Core Financials*) is decomposed into **four** vertically shippable sub-phases comparable in size to Phase 2 (2A–2E), each delivering database schema, backend API, RBAC/audit/backfill, frontend UI, and automated tests:

| Sub-Phase | Name | Backend Scope | Frontend Scope | Dependencies |
| :--- | :--- | :--- | :--- | :--- |
| **3A** | **Inventory Core** | Multi-warehouse masters, append-only `inv_stock_ledger`, atomic `inv_stock_balances`, Sales Order `good` line reservations (`inv_stock_reservations`), inter-warehouse transfers, stock adjustments, low-stock alerts, CSV export, backfill | `/inventory`, `/inventory/warehouses`, `/inventory/ledger`, `/inventory/transfers`, `/inventory/reservations`, plus reservation status panel on `/sales/orders/[id]` | Phase 1, Sales 2E (`sales_products`, `sales_orders`) |
| **3B** | **Procurement** | Suppliers (`proc_suppliers`), purchase requisitions (`proc_requisitions`), purchase orders (`proc_purchase_orders`, `PO-YYYY-NNNNNN`), goods receipt notes (`proc_goods_receipts`, `GRN-YYYY-NNNNNN`) posting inbound stock + unit cost to 3A `inv_stock_ledger`, CSV export, backfill | `/procurement/suppliers`, `/procurement/requisitions`, `/procurement/orders`, `/procurement/receipts` | Phase 1, 3A (`inv_warehouses`, `inv_stock_ledger`), Sales 2E (`sales_products`) |
| **3C** | **Core Finance & General Ledger** | Chart of Accounts (`fin_accounts`), fiscal periods (`fin_fiscal_periods`), tax rate catalog (`fin_tax_rates`), balanced double-entry journal entries (`fin_journal_entries`, `fin_journal_lines`, `JE-YYYY-NNNNNN`), reversal journals, Trial Balance / GL / P&L / Balance Sheet reports, COA backfill | `/finance/coa`, `/finance/periods`, `/finance/taxes`, `/finance/journals`, `/finance/reports` | Phase 1 |
| **3D** | **AR / AP & Invoicing** | AR Invoices (`INV-YYYY-NNNNNN`) consuming Sales 2E `handoff-invoice` & calling `record_order_invoiced`, AP Bills (`BILL-YYYY-NNNNNN`) with 3-way match against 3B PO + GRN, payments & allocations, credit/debit memos, automated GL journal postings to 3C, AR/AP aging reports, CSV export, backfill | `/finance/invoices`, `/finance/bills`, `/finance/payments`, `/finance/aging`, plus invoice link/status on `/sales/orders/[id]` | Sales 2E, 3B, 3C |

### 1.1 Recommended Execution Order & Sales 2E Handoff Justification

**Recommended Order:** **`3A (Inventory Core)` → `3B (Procurement)` → `3C (Core Finance & GL)` → `3D (AR/AP & Invoicing)`**

1. **Why 3A First (Direct Sales 2E Fulfillment Handoff):** Per [Phase 2E Plan §9](../sales/phase2e-plan.md#9-phase-3-handoffs-inventory-reservation--finance-invoicing), Sales 2E already transitions confirmed orders to `fulfillment_status = 'ready_for_reservation'`, emits `sales.order.confirmed` / `sales.order.cancelled` (`(tenant_id, order_id, order_number, was_confirmed)`), and exposes `get_confirmed_order_fulfillment_lines(session, tenant_id, order_id)`. Without 3A, confirmed sales orders cannot reserve physical stock or prevent overselling. Shipping 3A first immediately activates both Sales 2E fulfillment hooks.
2. **Why 3B Second (Inbound Stock Supply for 3A):** Procurement GRNs (`proc_goods_receipts`) must receive physical goods into 3A `inv_warehouses` and append `receipt` entries with `unit_cost` into 3A `inv_stock_ledger`. Low-stock alerts surfaced by 3A also feed 3B purchase requisitions.
3. **Why 3C Third (GL Foundation Before Sub-Ledgers):** AR invoices, AP bills, and payments (3D) must post balanced debit/credit lines to valid `fin_accounts` inside open `fin_fiscal_periods` using configured `fin_tax_rates`. Building the immutable double-entry GL engine in 3C first prevents ad-hoc sub-ledger accounting. *(Pre-3C prerequisite: 3C tax design requires a finalized decision on GST (`CGST`/`SGST`/`IGST`) and default currency rules before 3C implementation begins.)*
4. **Why 3D Fourth (Converges Sales 2E + 3B + 3C):** AR invoicing consumes Sales 2E's `POST /sales/orders/{id}/handoff-invoice` (`invoicing_status = 'handed_off'`) and calls `record_order_invoiced(session, tenant_id, order_id, external_invoice_ref)` inside one ACID transaction. AP billing performs 3-way matching against 3B's POs and GRNs, and both AR/AP post directly to 3C's General Ledger.

---

## 2. Sub-Phase 3A Detailed Plan: Inventory Core

> **Non-Negotiable Constraints:**
> - Never edit existing migrations (`0001`–`0014`) or existing RLS policies. All 3A schema changes ship in **one new Alembic migration** (`20261214_0015_inventory_core`, `down_revision = "20261213_0014_sales_core"`), executed strictly as `db_migrator`.
> - Every tenant-scoped table conforms strictly to [Tenant-Safe Schema Pattern](../tenant-safe-schema-pattern.md): `tenant_id UUID NOT NULL`, `UNIQUE (tenant_id, id)` targets, tenant-bound composite FKs, `ENABLE` + `FORCE ROW LEVEL SECURITY` (`tenant_id = current_app_tenant_id()`), and explicit `app_runtime` grants.
> - Backfills run as idempotent CLI scripts with explicit `set_tenant_context(session, tenant_id)` per org—never inside migrations.

### 2.1 Scope & Deferrals for 3A

#### In Scope
1. **Warehouses (`inv_warehouses`):** Multi-warehouse locations per tenant (`code`, `name`, optional `branch_id` link, `address` JSONB, `is_default`, `is_active`).
2. **Current Stock Balances (`inv_stock_balances`):** Materialized `(tenant_id, warehouse_id, product_id)` quantities (`on_hand_qty`, `reserved_qty`, `reorder_point`), locked `FOR UPDATE` on every stock mutation.
3. **Append-Only Stock Ledger (`inv_stock_ledger`):** Immutable audit trail of every stock movement (`opening_balance`, `adjustment_in`, `adjustment_out`, `transfer_out`, `transfer_in`, `reservation_fulfill`) with `quantity_delta`, `balance_after`, optional `unit_cost` + `currency`, and source reference.
4. **Sales Order Stock Reservations (`inv_stock_reservations`):** Automatic reservation of `product_type == 'good'` lines when a Sales 2E order is confirmed (`sales.order.confirmed`), and automatic release when a confirmed order is cancelled (`sales.order.cancelled`), plus manual release/reallocation for managers.
5. **Inter-Warehouse Stock Transfers (`inv_stock_transfers`, `inv_stock_transfer_lines`):** Two-step `draft` → `in_transit` (`dispatch`) → `received` (`receive`) or `cancelled` workflow with sequential numbering (`TRF-YYYY-NNNNNN`).
6. **Stock Adjustments & Low-Stock Alerts:** Manual inbound/outbound adjustments (`ADJ-YYYY-NNNNNN`) with mandatory reason; low-stock query (`on_hand_qty - reserved_qty <= reorder_point`).
7. **Negative Stock Setting (`organization_settings.allow_negative_stock`):** Tenant-level boolean (default `false`) controlling whether stock operations may drive `on_hand_qty < 0` or `available_qty < 0`.

#### Explicitly Deferred Beyond 3A
- Lot/batch numbers, serial numbers, and expiry dates.
- Warehouse bins, aisles, and zones.
- Pick/pack/ship fulfillment waves, packing slips, and carrier integrations (3A reserves stock on confirm; physical dispatch deduction is deferred or handled via manual adjustment until 3D/Phase 4).
- Costing layers (FIFO/LIFO/WAC valuation runs) and automated GL COGS postings (deferred to 3C/3D; 3A captures optional `unit_cost` on inbound movements only).
- S3 document/photo attachments.

---

### 2.2 Data Model (Migration `20261214_0015_inventory_core`)

#### A. `organization_settings` Extension
- `ALTER TABLE organization_settings ADD COLUMN allow_negative_stock BOOLEAN NOT NULL DEFAULT false;` (dropped cleanly in `downgrade`).
- Exposed via `GET /api/v1/organizations/current/settings` and `PATCH /api/v1/organizations/current/settings` (`organizations:settings:update`) so an Organization Admin can toggle `allow_negative_stock = false` once opening stock balances are loaded.

#### B. `inv_number_sequences`
| Column | Type & Nullability | Default / Rule | Notes |
| :--- | :--- | :--- | :--- |
| `id` | `UUID NOT NULL PK` | UUIDv4 | `UUIDPrimaryKeyMixin` |
| `tenant_id` | `UUID NOT NULL` | FK `organizations(id) ON DELETE CASCADE` | Indexed |
| `doc_type` | `VARCHAR(24) NOT NULL` | `CHECK (doc_type IN ('transfer', 'adjustment'))` | Sequence discriminator |
| `prefix` | `VARCHAR(16) NOT NULL` | `'TRF'` or `'ADJ'` | Document prefix |
| `seq_year` | `INTEGER NOT NULL` | `CHECK (seq_year BETWEEN 2020 AND 9999)` | UTC calendar year |
| `last_number` | `BIGINT NOT NULL` | `1`, `CHECK (last_number >= 1)` | Atomic `ON CONFLICT DO UPDATE` |
| `updated_at` | `TIMESTAMPTZ NOT NULL` | `now()` | |

Constraints: `UNIQUE (tenant_id, doc_type, seq_year)`.

#### C. `inv_warehouses`
| Column | Type & Nullability | Default / Rule | Notes |
| :--- | :--- | :--- | :--- |
| `id` | `UUID NOT NULL PK` | UUIDv4 | `UUIDPrimaryKeyMixin` |
| `tenant_id` | `UUID NOT NULL` | FK `organizations(id) ON DELETE CASCADE` | Indexed |
| `branch_id` | `UUID NULL` | Composite FK `(tenant_id, branch_id) -> branches(tenant_id, id) ON DELETE RESTRICT` | Optional branch link |
| `code` | `VARCHAR(32) NOT NULL` | Trimmed uppercase/alphanumeric | e.g. `MAIN`, `WH-WEST` |
| `name` | `VARCHAR(120) NOT NULL` | Trimmed non-empty | Display name |
| `address` | `JSONB NULL` | `NULL` | Structured address |
| `is_default` | `BOOLEAN NOT NULL` | `false` | At most one active default per tenant |
| `is_active` | `BOOLEAN NOT NULL` | `true` | `false` blocks new transfers/reservations |
| `version` | `INTEGER NOT NULL` | `1`, `CHECK (version >= 1)` | Optimistic concurrency |
| `TimestampMixin`, `AuditUserMixin`, `SoftDeleteMixin` | | | `deleted_at` |

Constraints & Indexes:
- `UNIQUE (tenant_id, id)`
- Partial unique index `(tenant_id, lower(code)) WHERE deleted_at IS NULL`
- Partial unique index `(tenant_id) WHERE is_default = true AND deleted_at IS NULL`
- Index `(tenant_id, is_active) WHERE deleted_at IS NULL`

#### D. `inv_stock_balances`
| Column | Type & Nullability | Default / Rule | Notes |
| :--- | :--- | :--- | :--- |
| `id` | `UUID NOT NULL PK` | UUIDv4 | `UUIDPrimaryKeyMixin` |
| `tenant_id` | `UUID NOT NULL` | FK `organizations(id) ON DELETE CASCADE` | Indexed |
| `warehouse_id` | `UUID NOT NULL` | Composite FK -> `inv_warehouses(tenant_id, id) ON DELETE RESTRICT` | |
| `product_id` | `UUID NOT NULL` | Composite FK -> `sales_products(tenant_id, id) ON DELETE RESTRICT` | Must be `product_type = 'good'` in service |
| `on_hand_qty` | `NUMERIC(18, 4) NOT NULL` | `0.0000` | Physical stock |
| `reserved_qty` | `NUMERIC(18, 4) NOT NULL` | `0.0000`, `CHECK (reserved_qty >= 0)` | Held by active `inv_stock_reservations` |
| `reorder_point` | `NUMERIC(18, 4) NULL` | `NULL`, `CHECK (reorder_point IS NULL OR reorder_point >= 0)` | Low-stock threshold |
| `last_movement_at` | `TIMESTAMPTZ NULL` | `NULL` | Updated on ledger append |
| `version` | `INTEGER NOT NULL` | `1`, `CHECK (version >= 1)` | Optimistic concurrency |
| `TimestampMixin` | | | No `SoftDeleteMixin` |

Constraints & Indexes:
- `UNIQUE (tenant_id, id)`
- `UNIQUE (tenant_id, warehouse_id, product_id)`
- Index `(tenant_id, product_id, warehouse_id)`
- Low-stock partial index: `(tenant_id, warehouse_id) WHERE reorder_point IS NOT NULL`

#### E. `inv_stock_ledger` *(Append-Only Immutable)*
| Column | Type & Nullability | Default / Rule | Notes |
| :--- | :--- | :--- | :--- |
| `id` | `UUID NOT NULL PK` | UUIDv4 | `UUIDPrimaryKeyMixin` |
| `tenant_id` | `UUID NOT NULL` | FK `organizations(id) ON DELETE CASCADE` | Indexed |
| `warehouse_id` | `UUID NOT NULL` | Composite FK -> `inv_warehouses(tenant_id, id) ON DELETE RESTRICT` | |
| `product_id` | `UUID NOT NULL` | Composite FK -> `sales_products(tenant_id, id) ON DELETE RESTRICT` | |
| `movement_type` | `VARCHAR(32) NOT NULL` | `CHECK (movement_type IN ('opening_balance', 'adjustment_in', 'adjustment_out', 'transfer_out', 'transfer_in', 'reservation_fulfill'))` | |
| `quantity_delta` | `NUMERIC(18, 4) NOT NULL` | `CHECK (quantity_delta <> 0)` | Positive for inbound, negative for outbound |
| `balance_after` | `NUMERIC(18, 4) NOT NULL` | Resulting `on_hand_qty` | Snapshot after mutation |
| `unit_cost` | `NUMERIC(18, 4) NULL` | `CHECK (unit_cost IS NULL OR (unit_cost >= 0 AND unit_cost <= 9999999.9999))` | Optional cost per unit |
| `currency` | `CHAR(3) NULL` | `CHECK (currency IS NULL OR (char_length(currency) = 3 AND currency = upper(currency)))` | Required when `unit_cost IS NOT NULL` |
| `reference_type` | `VARCHAR(32) NOT NULL` | `'adjustment' \| 'transfer' \| 'sales_order' \| 'opening'` | |
| `reference_id` | `UUID NULL` | Source document UUID | |
| `reference_number` | `VARCHAR(32) NULL` | e.g. `ADJ-2026-000001`, `TRF-2026-000001` | |
| `reason` | `VARCHAR(255) NULL` | Trimmed reason | Mandatory on manual adjustments |
| `actor_membership_id` | `UUID NULL` | Composite FK -> `organization_memberships(tenant_id, id) ON DELETE RESTRICT` | |
| `occurred_at` | `TIMESTAMPTZ NOT NULL` | `now()` | |
| `created_at` | `TIMESTAMPTZ NOT NULL` | `now()` | |
| `created_by` | `UUID NULL` | Actor user ID | |

Constraints & Immutability:
- `CHECK (unit_cost IS NULL OR currency IS NOT NULL)`
- Index `(tenant_id, warehouse_id, product_id, occurred_at DESC, id DESC)`
- Index `(tenant_id, reference_type, reference_id)`
- **DB-enforced append-only:** `GRANT SELECT, INSERT ON inv_stock_ledger TO app_runtime` (**no `UPDATE` or `DELETE`**) + PostgreSQL `BEFORE UPDATE OR DELETE` trigger raising `insufficient_privilege` / `raise_exception` (`prevent_inv_stock_ledger_mutation()`).

#### F. `inv_stock_reservations`
| Column | Type & Nullability | Default / Rule | Notes |
| :--- | :--- | :--- | :--- |
| `id` | `UUID NOT NULL PK` | UUIDv4 | `UUIDPrimaryKeyMixin` |
| `tenant_id` | `UUID NOT NULL` | FK `organizations(id) ON DELETE CASCADE` | Indexed |
| `order_id` | `UUID NOT NULL` | Composite FK -> `sales_orders(tenant_id, id) ON DELETE RESTRICT` | |
| `order_line_id` | `UUID NOT NULL` | Composite FK -> `sales_order_lines(tenant_id, id) ON DELETE RESTRICT` | |
| `warehouse_id` | `UUID NOT NULL` | Composite FK -> `inv_warehouses(tenant_id, id) ON DELETE RESTRICT` | |
| `product_id` | `UUID NOT NULL` | Composite FK -> `sales_products(tenant_id, id) ON DELETE RESTRICT` | |
| `reserved_qty` | `NUMERIC(18, 4) NOT NULL` | `CHECK (reserved_qty > 0 AND reserved_qty <= 1000000)` | |
| `status` | `VARCHAR(24) NOT NULL` | `'active'`, `CHECK (status IN ('active', 'released', 'fulfilled'))` | |
| `released_reason` | `VARCHAR(255) NULL` | `NULL` | Populated on `'released'` |
| `released_at` | `TIMESTAMPTZ NULL` | `NULL` | |
| `version` | `INTEGER NOT NULL` | `1`, `CHECK (version >= 1)` | Optimistic concurrency |
| `TimestampMixin`, `AuditUserMixin`, `SoftDeleteMixin` | | | `deleted_at` |

Constraints & Indexes:
- `UNIQUE (tenant_id, id)`
- Partial unique index `(tenant_id, order_line_id, warehouse_id) WHERE status = 'active' AND deleted_at IS NULL`
- Index `(tenant_id, order_id, status) WHERE deleted_at IS NULL`
- Index `(tenant_id, warehouse_id, product_id, status) WHERE deleted_at IS NULL`

#### G. `inv_stock_transfers` & `inv_stock_transfer_lines`
- **`inv_stock_transfers`:** `id`, `tenant_id`, `transfer_number VARCHAR(32) NOT NULL`, `source_warehouse_id UUID NOT NULL` (composite FK -> `inv_warehouses`), `destination_warehouse_id UUID NOT NULL` (composite FK -> `inv_warehouses`), `status VARCHAR(24) NOT NULL DEFAULT 'draft'` (`CHECK (status IN ('draft', 'in_transit', 'received', 'cancelled'))`), `notes TEXT NULL` (`<= 10000`), `dispatched_at TIMESTAMPTZ NULL`, `received_at TIMESTAMPTZ NULL`, `cancelled_at TIMESTAMPTZ NULL`, `version INTEGER NOT NULL DEFAULT 1`, `TimestampMixin`, `AuditUserMixin`, `SoftDeleteMixin`.
  - `CHECK (source_warehouse_id <> destination_warehouse_id)`
  - Partial unique `(tenant_id, transfer_number) WHERE deleted_at IS NULL`
- **`inv_stock_transfer_lines`:** `id`, `tenant_id`, `transfer_id UUID NOT NULL` (composite FK -> `inv_stock_transfers` `ON DELETE CASCADE`), `product_id UUID NOT NULL` (composite FK -> `sales_products` `ON DELETE RESTRICT`), `line_number INTEGER NOT NULL` (`CHECK (line_number >= 1 AND line_number <= 200)`), `quantity NUMERIC(18, 4) NOT NULL` (`CHECK (quantity > 0 AND quantity <= 1000000)`).
  - `UNIQUE (tenant_id, id)`, `UNIQUE (tenant_id, transfer_id, line_number)`, `UNIQUE (tenant_id, transfer_id, product_id)`.

#### H. Entity Relationship Diagram (3A)

```mermaid
erDiagram
    organizations ||--o{ inv_number_sequences : scopes
    organizations ||--o{ inv_warehouses : owns
    branches ||--o{ inv_warehouses : optional_branch
    inv_warehouses ||--o{ inv_stock_balances : tracks
    sales_products ||--o{ inv_stock_balances : stocked_as
    inv_warehouses ||--o{ inv_stock_ledger : logs
    sales_products ||--o{ inv_stock_ledger : moves
    sales_orders ||--o{ inv_stock_reservations : reserves_for
    sales_order_lines ||--o{ inv_stock_reservations : holds_line
    inv_warehouses ||--o{ inv_stock_reservations : reserves_from
    sales_products ||--o{ inv_stock_reservations : reserved_sku
    inv_warehouses ||--o{ inv_stock_transfers : source_or_dest
    inv_stock_transfers ||--o{ inv_stock_transfer_lines : contains
    sales_products ||--o{ inv_stock_transfer_lines : transfers
```

---

### 2.3 Money & Quantity Rules (`NUMERIC`, Currency, Rounding)

Aligned with [Phase 2E Plan §2.1](../sales/phase2e-plan.md#21-numeric-bounds-line-caps--exact-money-arithmetic-aligned-across-pydantic-service--postgresql):
- **Quantities (`NUMERIC(18, 4)`):** All inputs (`quantity`, `reorder_point`, `reserved_qty`, `abs(quantity_delta)`) validated identically in Pydantic, service layer, and PostgreSQL `CHECK` constraints (`> 0` and `<= 1000000` for movement/transfer/reservation quantities; `>= 0` for `reorder_point` and `reserved_qty`), rounded with `ROUND_HALF_UP` to 4 decimal places.
- **Unit Cost (`NUMERIC(18, 4)`):** Optional on inbound adjustments / opening balances (`>= 0` and `<= 9999999.9999`). Whenever `unit_cost` is supplied, `currency` (`CHAR(3)`, uppercase ISO 4217 via `validate_iso_currency`) is mandatory (defaulting to `organization_settings.default_currency`).
- **Valuation / Totals (`NUMERIC(18, 2)`):** Any computed value (`(quantity * unit_cost).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)`) is grouped strictly by `currency` with zero FX conversion.
- **`available_qty`:** Always computed as `on_hand_qty - reserved_qty` in queries/DTOs rather than stored redundantly.

---

### 2.4 Stock-Ledger Integrity & Negative Stock Policy

1. **Single Atomic Mutation Helper:** All stock changes (`opening_balance`, `adjustment_in`, `adjustment_out`, `transfer_out`, `transfer_in`) execute through one shared service function that:
   - Verifies `product.product_type == 'good'` (`422 Unprocessable Entity` for `'service'` products) and `warehouse.is_active == True` (`409 Conflict` if archived).
   - Ensures the `(tenant_id, warehouse_id, product_id)` row exists in `inv_stock_balances` (`INSERT ... ON CONFLICT DO NOTHING`), then locks it with `SELECT ... FOR UPDATE`.
   - Computes `new_on_hand = balance.on_hand_qty + quantity_delta`.
   - **Negative Stock Guard:** Reads `organization_settings.allow_negative_stock` (locked `FOR SHARE`). If `allow_negative_stock == False`:
     - Outbound mutations (`quantity_delta < 0`) require `new_on_hand >= balance.reserved_qty` (i.e. `available_qty >= 0`). Otherwise return `409 Conflict` naming the SKU, warehouse code, available quantity, and requested quantity.
   - Updates `inv_stock_balances` (`on_hand_qty = new_on_hand`, `last_movement_at = now()`, `version += 1`) and `INSERT`s one `inv_stock_ledger` row with `balance_after = new_on_hand`.
2. **Append-Only Guarantee:** `inv_stock_ledger` has no `PATCH` or `DELETE` endpoints, `app_runtime` lacks `UPDATE`/`DELETE` privileges on the table, and a PostgreSQL trigger rejects any `UPDATE`/`DELETE` attempt.

---

### 2.5 Reservations from Confirmed Sales Orders (Sales 2E Integration)

1. **Order Confirmation (`POST /api/v1/sales/orders/{id}/confirm`):**
   - Accepts optional `warehouse_id: UUID | None` (defaults to the tenant's active `is_default = true` warehouse; returns `409 Conflict` if no active default warehouse exists).
   - Calls `get_confirmed_order_fulfillment_lines(session, tenant_id, order_id)` inside the same transaction.
   - Filters to `product_type == 'good'` lines (skipping `'service'` lines).
   - Aggregates required quantities per `(warehouse_id, product_id)`, locks `inv_stock_balances` in ascending `(warehouse_id, product_id)` order (`FOR UPDATE`), and checks `(on_hand_qty - reserved_qty) >= required_qty` unless `allow_negative_stock == True`.
   - **Non-Disclosing Shortfall `409 Conflict`:** When `allow_negative_stock == False` and stock is insufficient, rolls back order confirmation cleanly and returns `409 Conflict` listing **only** the short products and quantities (`product_id`, `sku`, `warehouse_code`, `required_qty`, `available_qty`, `shortfall_qty`) — **never** exposing other users' reservations, sales order numbers, customer accounts, or owners.
   - Increments `inv_stock_balances.reserved_qty` (`version += 1`) and inserts `inv_stock_reservations` (`status = 'active'`).
2. **Order Cancellation (`POST /api/v1/sales/orders/{id}/cancel`):**
   - When `was_confirmed == True`, locks active `inv_stock_reservations` for `order_id` (`ORDER BY id ASC FOR UPDATE`), locks matching `inv_stock_balances` in `(warehouse_id, product_id)` order (`FOR UPDATE`), decrements `reserved_qty`, and sets reservation `status = 'released'`, `released_reason = 'sales_order_cancelled'`, `released_at = now()`.
3. **Manual Release (`POST /api/v1/inventory/reservations/{id}/release`):**
   - Restricted to `inventory:reservations:manage` (Admin / Sales Manager) for administrative unblocking, requiring `expected_version` and `reason`.

---

### 2.6 Concurrency, Global Lock Order & Idempotency

#### Unified Lock Order (Extending Sales 2E §5.5)
1. **RBAC & Visibility Pre-checks:** Plain `SELECT` (`403`/`404` before acquiring locks or writing `idempotency_keys`).
2. **Idempotency Row:** `begin_idempotency(...)` when `Idempotency-Key` is provided/required.
3. **Parent & Document Locks (Strict Ascending Order, Zero Lock Upgrades):**
   - `organization_settings (FOR SHARE)`
   - `sales_orders (FOR UPDATE)` (when confirming/cancelling)
   - `inv_warehouses (FOR SHARE, ORDER BY id ASC)`
   - `sales_products (FOR SHARE, ORDER BY id ASC)`
   - `inv_stock_transfers (FOR UPDATE)`
   - `inv_stock_reservations (ORDER BY id ASC FOR UPDATE)`
   - `inv_stock_balances (ORDER BY warehouse_id ASC, product_id ASC FOR UPDATE)`
   - `inv_stock_ledger (INSERT)`
4. **Sequence Allocation Last:** `inv_number_sequences` (`ADJ-YYYY-NNNNNN` / `TRF-YYYY-NNNNNN`) allocated immediately before `INSERT`.

#### `Idempotency-Key` & `expected_version` Matrix
| Endpoint | `Idempotency-Key` | `expected_version` |
| :--- | :--- | :--- |
| `POST /inventory/warehouses` | Optional | N/A |
| `PATCH /inventory/warehouses/{id}` | N/A | **Required** (`409` on mismatch) |
| `POST /inventory/adjustments` | **Required** (`400` if omitted) | N/A |
| `POST /inventory/transfers` | **Required** (`400` if omitted) | N/A |
| `PATCH /inventory/transfers/{id}` | N/A | **Required** |
| `POST /inventory/transfers/{id}/dispatch` | **Required** (`400` if omitted) | **Required** |
| `POST /inventory/transfers/{id}/receive` | **Required** (`400` if omitted) | **Required** |
| `POST /inventory/transfers/{id}/cancel` | N/A | **Required** |
| `POST /inventory/reservations/{id}/release` | **Required** (`400` if omitted) | **Required** |
| `PATCH /inventory/stock/{balance_id}/reorder-point` | N/A | **Required** |

---

### 2.7 RBAC Permissions (`INVENTORY_3A_PERMISSIONS`) & Role Mappings

12 canonical `<module>:<resource>:<action>` permissions added to `backend/app/modules/rbac/catalog.py`:

| Permission Code | Org Admin | Sales Manager | Sales Rep | Read-Only | Member |
| :--- | :---: | :---: | :---: | :---: | :---: |
| `inventory:warehouses:read` | Yes | Yes | Yes | Yes | — |
| `inventory:warehouses:manage` | Yes | Yes | — | — | — |
| `inventory:stock:read` | Yes | Yes | Yes | Yes | — |
| `inventory:stock:adjust` | Yes | Yes | — | — | — |
| `inventory:stock:export` | Yes | Yes | — | — | — |
| `inventory:transfers:read` | Yes | Yes | — | Yes | — |
| `inventory:transfers:create` | Yes | Yes | — | — | — |
| `inventory:transfers:dispatch` | Yes | Yes | — | — | — |
| `inventory:transfers:receive` | Yes | Yes | — | — | — |
| `inventory:transfers:cancel` | Yes | Yes | — | — | — |
| `inventory:reservations:read` | Yes | Yes | Yes | Yes | — |
| `inventory:reservations:manage` | Yes | Yes | — | — | — |

*(Sales Reps receive `:read` on warehouses, stock, and reservations so they can check availability when quoting/ordering, without write, transfer, adjust, or export privileges.)*

---

### 2.8 Audit Events (`AUDIT-01` Sanitized)

All writes emit allowlisted metadata (`id`, `warehouse_code`, `transfer_number`, `reference_number`, `sku`, `quantity_delta`, `balance_after`, `status`, `changed_fields` — never free-text `notes` or raw `address` PII):
- `inventory.warehouse.{created,updated,deleted}`
- `inventory.stock.{adjusted,reorder_point_updated,exported}`
- `inventory.ledger.exported`
- `inventory.transfer.{created,updated,dispatched,received,cancelled}`
- `inventory.reservation.{created,released}`

---

### 2.9 API Endpoints (`/api/v1/inventory/...`) & CSV Export

All request models enforce `ConfigDict(extra="forbid")`, `PaginatedResponse[T]` (`limit` 1..100, `offset >= 0`), `q` capped at `200` chars with `escape_like_pattern`:

| Method | Path (under `/api/v1`) | Permission Gate | Key Behavior |
| :--- | :--- | :--- | :--- |
| `GET` | `/inventory/warehouses` | `inventory:warehouses:read` | Paginated list (`is_active`, `branch_id`, `q`) |
| `POST` | `/inventory/warehouses` | `inventory:warehouses:manage` | Create warehouse; atomic `is_default` swap |
| `GET` | `/inventory/warehouses/{id}` | `inventory:warehouses:read` | Single warehouse (`404` if missing/deleted) |
| `PATCH` | `/inventory/warehouses/{id}` | `inventory:warehouses:manage` | Requires `expected_version`; blocks deactivating `is_default` (`409`) |
| `DELETE` | `/inventory/warehouses/{id}` | `inventory:warehouses:manage` | Soft-delete (`409` if `is_default`, non-zero stock/reservations, or active transfers) |
| `GET` | `/inventory/stock` | `inventory:stock:read` | Paginated balances (`warehouse_id`, `product_id`, `low_stock_only`, `q`); returns `on_hand_qty`, `reserved_qty`, `available_qty`, `reorder_point` |
| `GET` | `/inventory/stock/export` | `inventory:stock:export` | Formula-escaped CSV (`=`, `+`, `-`, `@`, `\t`, `\r`), 5,000-row cap, Redis rate limit (`429`), `inventory.stock.exported` audit |
| `PATCH` | `/inventory/stock/{balance_id}/reorder-point` | `inventory:stock:adjust` | Requires `expected_version`; sets/clears `reorder_point` |
| `GET` | `/inventory/ledger` | `inventory:stock:read` | Paginated immutable ledger (`warehouse_id`, `product_id`, `movement_type`, `from_dt`, `to_dt`) |
| `GET` | `/inventory/ledger/export` | `inventory:stock:export` | Formula-escaped CSV, 5,000-row cap, Redis rate limit (`429`), `inventory.ledger.exported` audit |
| `POST` | `/inventory/adjustments` | `inventory:stock:adjust` | **Requires `Idempotency-Key`**; atomic balance update + `ADJ-YYYY-NNNNNN` ledger insert |
| `GET` | `/inventory/transfers` | `inventory:transfers:read` | Paginated transfers (`status`, `source_warehouse_id`, `destination_warehouse_id`, `q`) |
| `POST` | `/inventory/transfers` | `inventory:transfers:create` | **Requires `Idempotency-Key`**; creates `draft` transfer (`TRF-YYYY-NNNNNN`, max 200 lines) |
| `GET` | `/inventory/transfers/{id}` | `inventory:transfers:read` | Transfer header + lines |
| `PATCH` | `/inventory/transfers/{id}` | `inventory:transfers:create` | `draft` only; requires `expected_version` |
| `POST` | `/inventory/transfers/{id}/dispatch` | `inventory:transfers:dispatch` | **Requires `Idempotency-Key`** + `expected_version`; deducts source & writes `transfer_out` ledger rows (`draft` → `in_transit`) |
| `POST` | `/inventory/transfers/{id}/receive` | `inventory:transfers:receive` | **Requires `Idempotency-Key`** + `expected_version`; credits destination & writes `transfer_in` ledger rows (`in_transit` → `received`) |
| `POST` | `/inventory/transfers/{id}/cancel` | `inventory:transfers:cancel` | Requires `expected_version`; if `in_transit`, restores source stock via compensating `adjustment_in` ledger rows (`409` if `received`) |
| `GET` | `/inventory/reservations` | `inventory:reservations:read` | Paginated reservations (`order_id`, `warehouse_id`, `product_id`, `status`) |
| `POST` | `/inventory/reservations/{id}/release` | `inventory:reservations:manage` | **Requires `Idempotency-Key`** + `expected_version` + `reason`; releases active hold |

---

### 2.10 Frontend Plan (R1/R2 Design System)

Reuses `AppShell`, `PageHeader`, `Breadcrumbs`, `FilterToolbar`, `DataTable`, `Pagination`, `Card`, `Badge`, `Modal`, `ConfirmDialog`, `Toast`, `Skeleton`, `EmptyState`, `ErrorState`, and tenant-prefixed TanStack Query keys `['inventory', organizationId, membershipId, sessionId, ...]`:
- **Sidebar `"Inventory"` Section (Permission-Gated):**
  - `"Stock & Alerts"` (`/inventory`, `inventory:stock:read`) — Balances table with `Available`, `Reserved`, `On Hand`, low-stock filter badge, `"Adjust Stock"` modal (`inventory:stock:adjust`), and `"Export CSV"` (`inventory:stock:export`).
  - `"Warehouses"` (`/inventory/warehouses`, `inventory:warehouses:read`) — Warehouse list, create/edit modal (`inventory:warehouses:manage`), default badge.
  - `"Stock Ledger"` (`/inventory/ledger`, `inventory:stock:read`) — Read-only immutable movement history + CSV export.
  - `"Transfers"` (`/inventory/transfers`, `/inventory/transfers/[id]`, `inventory:transfers:read`) — Draft/In-Transit/Received/Cancelled workflow with `Idempotency-Key` + `409` reload prompts.
  - `"Reservations"` (`/inventory/reservations`, `inventory:reservations:read`) — Active/released holds linked to `/sales/orders/[id]`, plus manual release `ConfirmDialog` (`inventory:reservations:manage`).
- **Sales Order Detail Integration (`/sales/orders/[id]`):** Displays per-line reservation status (`warehouse_code`, `reserved_qty`, `status`) when user holds `inventory:reservations:read`, and surfaces shortfall `409` messages cleanly on Confirm.

---

### 2.11 Backfill for Existing Organizations (`backfill_inventory_3a.py`)

Mirroring `backend/app/scripts/backfill_sales_2e.py`:
1. **`python -m app.scripts.backfill_inventory_3a --catalog-only`:** Upserts `INVENTORY_3A_PERMISSIONS` into global `permissions` via `migration_database_url` and feeds `inventory_permissions_present(session)` in `/health/ready`.
2. **`python -m app.scripts.backfill_inventory_3a --all-orgs` / `--tenant-id <UUID>`:** Discovers active non-deleted orgs via `discover_active_organizations`, enters one transaction per org with `set_tenant_context(session, tid)`, locks the org row `FOR UPDATE`, syncs `INVENTORY_3A_PERMISSIONS` onto canonical system roles (preserving custom roles), and for pre-3A organizations (those with no `inv_warehouses` rows yet):
   - Sets `organization_settings.allow_negative_stock = true` so existing Sales Order confirmations continue working with zero stock until opening stock is loaded (idempotent: subsequent backfill runs leave `allow_negative_stock` untouched once `inv_warehouses` exists, so admin opt-out via `PATCH /api/v1/organizations/current/settings` is never overwritten).
   - Runs idempotent `seed_default_warehouse(session, tenant_id=tid)` (`code="MAIN"`, `name="Main Warehouse"`, `is_default=True`).
3. **New Organizations:** `create_organization_for_user` sets `allow_negative_stock=False` (default) and calls `seed_default_warehouse(...)` on org creation.
4. **Admin Cutover After Loading Opening Stock:** Once an existing organization loads its opening balances (`POST /api/v1/inventory/adjustments` with `movement_type="opening_balance"`), an admin disables negative stock via `PATCH /api/v1/organizations/current/settings` with `{"allow_negative_stock": false}`.

---

### 2.12 Test Matrix (3A)

| Layer | Mandatory Acceptance Coverage |
| :--- | :--- |
| **Backend Unit & API (SQLite/FastAPI)** | `NUMERIC(18, 4)` quantity & `unit_cost` bounds returning `422` (never `500`); service-product rejection (`422`) on stock/transfer/adjust; `allow_negative_stock=false` blocking outbound/reservation shortfall (`409` listing short SKUs/quantities with zero other-user reservation disclosure) vs `true` permitting negative `on_hand_qty` (including confirming an order in a backfilled org with zero stock); admin disabling `allow_negative_stock` via `PATCH /organizations/current/settings`; transfer lifecycle (`draft` → `in_transit` → `received`, `in_transit` → `cancelled` compensating ledger entry, `409` on `received` cancel); `ADJ`/`TRF` UTC numbering `000001`; `Idempotency-Key` `400`/replay/`422`/`409`; `expected_version` `409`; Sales 2E order confirm reserving `good` lines (skipping `service` lines) & order cancel releasing reservations; CSV formula-injection escaping (`=`, `+`, `-`, `@`, `\t`, `\r`), 5,000-row cap, Redis `429`; `INVENTORY_3A_PERMISSIONS` RBAC matrix; `AUDIT-01` metadata sanitization |
| **Live PostgreSQL (`app_runtime`, `FORCE RLS`)** | Migration `0015` `upgrade -> downgrade -> upgrade` (`db_migrator`); fail-closed `FORCE RLS` (no-context `0` rows); cross-tenant composite FKs (`ForeignKeyViolation`) on warehouses, balances, ledger, reservations, transfers; `inv_stock_ledger` `UPDATE`/`DELETE` blocked for `app_runtime` (privilege + trigger); concurrent `POST /sales/orders/{id}/confirm` across two orders competing for last unit of stock (exactly 1 succeeds `200`, 1 fails `409`, zero negative `available_qty`); confirming an order in a backfilled org with zero stock (`allow_negative_stock=true`) succeeds; concurrent transfer `dispatch` vs `adjustment_out` deadlock-free `(warehouse_id, product_id)` lock ordering; `backfill_inventory_3a.py --catalog-only` & `--all-orgs` idempotency (preserving subsequent admin `allow_negative_stock=false` change) |
| **Frontend (Jest / RTL & Chromium QA)** | Permission-gated `/inventory/*` routes and buttons (Admin, Manager, Sales Rep read-only stock/reservations, Read-Only without export); `Idempotency-Key` headers on adjust/transfer/dispatch/receive/release; `409` version conflict reload prompt; org-switch cache clear; responsive Light & Dark Chromium QA (`1920`, `1440`, `1280`, `390 px`) |

---

## 3. Approved Decisions & Pre-3C Requirements

All Phase 3A blocking decisions (1–5) and costing/COA directions (6–7) are **DECIDED**:

1. **Sales Order Reservation Timing & Warehouse Selection — DECIDED (Approved):** Confirming a Sales Order (`POST /sales/orders/{id}/confirm`) reserves stock **synchronously inside the confirm transaction** using an optional `warehouse_id` (else the org's active `is_default = true` warehouse), returning `409 Conflict` on shortfall when `allow_negative_stock = false`. The `409` response lists the short products and quantities only—never anything about other users' reservations.
2. **Default `allow_negative_stock` Policy — DECIDED (Approved with Amendment):** New organizations default to `allow_negative_stock = false`. **Existing** organizations are backfilled by `backfill_inventory_3a.py` to `allow_negative_stock = true` (when pre-3A) so existing Sales Order confirmations continue working at zero stock; admins toggle it off via `PATCH /api/v1/organizations/current/settings` once opening stock is loaded.
3. **Service-Type Products (`product_type = 'service'`) — DECIDED (Approved):** Excluded everywhere in inventory (`422` on direct inventory operations; skipped during Sales Order reservation).
4. **Default Warehouse Backfill (`MAIN`) — DECIDED (Approved):** Auto-seed `MAIN` (`"Main Warehouse"`, `is_default = true`) idempotently in `backfill_inventory_3a.py` and new-org bootstrap (`create_organization_for_user`).
5. **Stock Transfer Lifecycle — DECIDED (Approved):** Two-step `draft` → `in_transit` (`dispatch`) → `received` (`receive`); cancelling while `in_transit` restores source stock via compensating `adjustment_in` ledger rows.
6. **Inventory Costing Method for 3B–3D — DECIDED (Approved):** Weighted Average Cost (`WAC`) per `(warehouse_id, product_id)`.
7. **Default Chart of Accounts Template & Tax Design in 3C — DECIDED (Approved for Now / Pre-3C Gate):** Default COA template approved for 3C; **before 3C implementation starts, a tax design decision is required on GST (`CGST` / `SGST` / `IGST`) and default currency handling.**

---

## 4. Risks & Explicitly Deferred Items

### 4.1 Key Technical Risks
1. **Cross-Module Lock Contention (`sales` ↔ `inventory`):** Confirming or cancelling sales orders locks `sales_orders` and `inv_stock_balances`. *Mitigation:* Enforce the strict global lock order in §2.6 (`sales_orders` before `inv_stock_balances` sorted by `(warehouse_id ASC, product_id ASC)`) and test concurrent confirm/adjust/transfer races in live PostgreSQL.
2. **Enabling `allow_negative_stock` Toggle Mid-Flight:** Toggling `allow_negative_stock` from `true` to `false` while balances are negative leaves existing negative rows. *Mitigation:* Only block new outbound/reservation mutations that worsen or violate `available_qty >= 0`; require inbound adjustment/receipt to restore positive balances.
3. **`in_transit` Transfer Limbo:** Dispatched transfers that are never received keep stock out of both warehouses. *Mitigation:* Surface `in_transit` transfers prominently in `/inventory/transfers` and support explicit `/cancel` (which appends a compensating `adjustment_in` ledger entry).
4. **Ledger Table Growth:** High-volume movements grow `inv_stock_ledger` over time. *Mitigation:* Composite `(tenant_id, warehouse_id, product_id, occurred_at DESC, id DESC)` index and bounded pagination (`limit <= 100`, CSV 5,000-row cap).

### 4.2 Explicitly Deferred Items (Do Not Build in Phase 3A)
- **Lot/Serial/Expiry Tracking & Warehouse Bin Locations:** Deferred beyond 3A (or Phase 4 Manufacturing/WMS).
- **Pick/Pack/Ship Dispatch Waves & Shipping Carrier Labels:** Deferred beyond 3A.
- **FIFO/LIFO Cost Layers & Automated COGS GL Postings:** Deferred to 3C/3D.
- **Multi-Currency FX Rate Tables & Revaluation:** Deferred beyond Phase 3.
- **Bank Feeds / Automated Reconciliation & S3 File Attachments:** Deferred beyond Phase 3.
