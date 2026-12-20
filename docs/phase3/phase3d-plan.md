# Phase 3 — Sub-Phase 3D Implementation Plan: AR/AP, Invoicing, Tax/GST, Payments & Reconciliation

> **Status:** **PLANNING ONLY — Awaiting approval of blocking decisions (§6).** Zero application code, migrations, RLS policies, backfills, or database changes are authorized in this step.
>
> **Verified Baseline:** `986bf22` on `main`, [CI run 50639598170](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/50639598170) green across all 3 jobs, Alembic head `20261216_0017` ([`20261216_0017_finance_gl_core.py`](../../backend/migrations/versions/20261216_0017_finance_gl_core.py)).
>
> **Dependencies:** [Project Status](../PROJECT_STATUS.md), [Phase 3 Plan](phase3-plan.md), [Phase 2E Plan §9](../sales/phase2e-plan.md#9-phase-3-handoffs-inventory-reservation--finance-invoicing), [Phase 3B Plan](phase3b-plan.md), [Phase 3B Live QA Report](../qa/phase3b-live-qa-report.md), [Phase 3C Plan](phase3c-plan.md), [Phase 3C Live QA Report](../qa/phase3c-live-qa-report.md), [Phase 2B Plan](../crm/phase2b-plan.md), and [Tenant-Safe Schema Pattern](../tenant-safe-schema-pattern.md).
>
> **Non-Negotiable Constraints:**
> - Never edit existing migrations (`0001`–`0017`) or existing RLS policies. Each 3D sub-phase uses its own new Alembic migration (`20261221_0018+`), migrated strictly as `db_migrator`.
> - All new tenant-scoped tables follow [Tenant-Safe Schema Pattern](../tenant-safe-schema-pattern.md): `tenant_id UUID NOT NULL` FK `organizations(id) ON DELETE CASCADE`, `UNIQUE (tenant_id, id)`, composite tenant-bound FKs, `ENABLE` + `FORCE ROW LEVEL SECURITY`, `REVOKE TRUNCATE` from `app_runtime`, and fail-closed global `CHECK (false)` downgrade guards (Phase 3C Correction H — never RLS-filtered `SELECT count(*)`).
> - Backfills are idempotent CLI scripts using `db_target_guard.py` and explicit transaction-local `set_tenant_context(session, tenant_id)` per org — never inside migrations.
> - **CI must be green after every push.**

---

## 1. Phase 3D Sub-Phase Breakdown & Recommended Order

Phase 3D spans four substantial accounting domains (AR invoicing + tax/GST, AP bills + 3-way match, payments/allocations, and aging/bank reconciliation). Shipping all of them in one migration/PR would exceed Phase 2/3A/3B/3C complexity and multiply accounting-invariant risk. Split Phase 3D into **three** vertically shippable sub-phases:

| Sub-Phase | Name | Backend Scope | Frontend Scope | Dependencies |
| :--- | :--- | :--- | :--- | :--- |
| **3D-1** *(Planned in Full Below)* | **AR Invoicing, Tax/GST Foundation & Credit/Debit Notes** | `fin_tax_rates` catalog, GST policy fields on `organization_settings`/`branches`/`crm_accounts`/`sales_products`, AR invoices (`ar_invoices`, `ar_invoice_lines`, `INV-2627-000001`), AR Credit/Debit Notes (`ar_credit_debit_notes`, `CN-`/`DN-`), Sales 2E `handoff-invoice` / `record_order_invoiced` integration (partial/multi-invoice support pending Decision #1), immutable legal/tax snapshots, automated GL posting via 3C `post_system_journal_entry` (`source_module='ar'`), AR control reconciliation query, CSV exports, RBAC/audit/backfill | `/finance/taxes`, `/finance/invoices`, `/finance/invoices/[id]`, `/finance/notes`, `/finance/notes/[id]`, Organization Settings `"Tax & GST Policy"` card, Product HSN/tax fields, CRM Account GSTIN/state fields, and invoice status/create action on `/sales/orders/[id]` | Phase 3C (`fin_accounts`, `fin_fiscal_periods`, `post_system_journal_entry`), Sales 2E (`sales_orders`, `sales_order_lines`, `handoff-invoice`) |
| **3D-2** *(Future)* | **AP Bills, 3-Way Match & RCM / ITC Sub-Ledger** | AP vendor bills (`ap_bills`, `ap_bill_lines`, `BILL-2627-000001`), PO ↔ GRN ↔ Bill 3-way matching against 3B `proc_purchase_orders` & `proc_goods_receipts` (`quantity_received - returned_qty`), GRNI (`2150`) clearing & price-variance posting, Reverse Charge Mechanism (`Sec 9(3)/9(4)`), Input Tax Credit (`Sec 16/17`) eligibility flags & blocked-credit posting, vendor Debit/Credit Notes linked to 3B `RTS`, GL posting (`source_module='ap'`), AP control reconciliation | `/finance/bills`, `/finance/bills/[id]`, `/procurement/receipts/[id]` bill status & match summary, supplier GST verification display | **3D-1** (`fin_tax_rates`, GST engine, tax accounts), 3B (`proc_purchase_orders`, `proc_goods_receipts`, `proc_goods_receipt_reversals`), 3C GL |
| **3D-3** *(Future)* | **Payments, Allocations, Aging Reports & Bank Reconciliation** | Customer receipts & supplier payments (`fin_payments`), partial/multi-document allocations (`fin_payment_allocations`) + advance/unapplied balances (`2400` / prepaid), write-offs/rounding, bank statement import (CSV) & manual bank reconciliation (`fin_bank_statements`, `fin_bank_statement_lines`, matching rules), AR/AP Aging reports (`0–30`, `31–60`, `61–90`, `90+` days) with exact control-account tie-out, GL posting (`source_module='payments'`) | `/finance/payments`, `/finance/payments/[id]`, `/finance/aging`, `/finance/bank-reconciliation` | **3D-1** (AR invoices/notes), **3D-2** (AP bills/notes), 3C (`1120` Bank, `1200` AR, `2100` AP) |

### 1.1 Recommended Execution Order & Dependency Justification

**Recommended Order:** **`3D-1 (AR Invoicing + Tax/GST + Credit/Debit Notes)` → `3D-2 (AP Bills + 3-Way Match + RCM/ITC)` → `3D-3 (Payments, Allocations, Aging & Bank Reconciliation)`**

1. **Why 3D-1 First:**
   - **Completes the Sales 2E handoff:** `SalesOrder` already exposes `handoff-invoice` (`ready_for_invoicing -> handed_off`) and `record_order_invoiced()` (`handed_off -> invoiced`). Right now confirmed orders stop at `handed_off` with no AR document or revenue posting.
   - **Establishes the single shared Tax/GST engine (`fin_tax_rates`, place-of-supply resolver, HSN/SAC, `ROUND_HALF_UP`, Rule 46(b) FY numbering, Sec 170 round-off)** once so 3D-2 reuses it verbatim for AP bills without duplicating tax math.
   - **Reuses 3C's already-tested `post_system_journal_entry` contract** (`source_module='ar'`, `partner_type='crm_account'`, `1200 Accounts Receivable`, `4100/4200 Revenue`, `2300` tax sub-accounts).
2. **Why 3D-2 Second:**
   - AP bills consume the shared GST calculation engine and add **3-way matching** (`PO` vs `GRN` net received `quantity_received - returned_qty` vs `Bill`), GRNI (`2150`) clearing, purchase price variance (PPV), RCM (`Sec 9(3)/9(4)`), and ITC (`Sec 16/17`) classification — cleanly separating inbound complexity from outbound AR.
3. **Why 3D-3 Third:**
   - Payments and allocations require **both** posted AR open items (`3D-1`) and posted AP open items (`3D-2`) to settle, compute AR/AP aging, and tie bank statement lines to `1120 Operating Bank Account`.
4. **Separate Fulfillment / COGS Track (Not Coupled to Invoice Issuance — see §4):**
   - Physical inventory dispatch / Delivery Notes (`DN`) and automated COGS posting (`Dr 5100 COGS / Cr 1300 Inventory`) belong to an explicit fulfillment step (**recommended deferred to a small post-3D-1 `3D-1b` or Phase 4 WMS**, NOT triggered automatically by AR invoice creation).

---

## 2. Sub-Phase 3D-1 Detailed Plan: AR Invoicing, Tax/GST & Credit/Debit Notes

### 2.1 Scope & Explicit Exclusions

#### In Scope for 3D-1
1. **Tax Rate Catalog (`fin_tax_rates`):** Tenant-scoped GST/tax rate definitions (`0%`, `5%`, `12%`, `18%`, `28%`, exempt, nil-rated, non-GST; plus generic non-GST tax rates for USD/EUR orgs) with effective date ranges, tax category, component splits (`cgst_rate_pct`, `sgst_rate_pct`, `igst_rate_pct`), and linked GL output/input account IDs.
2. **Statutory Tax Metadata Extensions (Optional/Nullable for Non-GST Orgs):**
   - `organization_settings`: `gst_registered`, `gstin`, `gst_state_code`, `annual_turnover_over_5cr`, `tax_inclusive_pricing_default`, `allow_self_issue_invoice`, `invoice_rounding_mode` (`'none'` | `'rupee_nearest'`).
   - `branches`: optional branch-level `gstin`, `state_code`, `billing_address` (supporting multi-state Indian businesses registered under distinct GSTINs per state).
   - `crm_accounts`: nullable `tax_id` (GSTIN/VAT ID), `tax_registration_type` (`'registered'`, `'unregistered'`, `'composition'`, `'sez'`, `'overseas'`), `country_code`, `state_code`.
   - `sales_products`: nullable `hsn_sac_code`, `default_tax_rate_id` (composite FK -> `fin_tax_rates`).
3. **AR Invoices (`ar_invoices`, `ar_invoice_lines`):**
   - Standalone manual AR invoices (`crm_account_id`) **and** Sales Order–linked invoices (consuming `SalesOrder` `handed_off` / `ready_for_invoicing` lines, supporting **service-only orders** and **partial / multiple invoices per order** per Decision #1).
   - **Drafts** carry `status = 'draft'` and **NO final invoice number** (`invoice_number IS NULL`; displayed by internal short ref or `"DRAFT"`), editable & deletable.
   - **Issuance (`POST /finance/invoices/{id}/issue`):** Atomically allocates the **gapless, Rule 46(b)-compliant FY-scoped invoice number** (`INV-2627-000001`), freezes all legal/party/address/GSTIN/HSN/tax/monetary snapshots, checks fiscal period & SoD, updates linked `sales_order_lines` billed quantity & `sales_orders.invoicing_status`, posts the balanced GL journal via `post_system_journal_entry` (`source_module='ar'`), and audits — **all inside one ACID transaction**.
   - **Immutability:** Issued invoices can **never** be edited or deleted. Corrections use **Credit Notes**, **Debit Notes**, or **Void** (before payment allocation, reversing the exact GL journal — retaining the voided `invoice_number` permanently in sequence history).
4. **AR Credit Notes & Debit Notes (`ar_credit_debit_notes`, `ar_credit_debit_note_lines`):**
   - Linked to an issued original `ar_invoice_id` (recording original invoice number & issue date per CGST Rule 53(1A)).
   - Dedicated FY-scoped Rule 46(b)/Rule 53 serial series (`CN-2627-000001`, `DN-2627-000001`).
   - Draft -> Issued (or Void), posting balanced GL journals (`source_module='ar'`).
   - Tracks `sec_34_time_limit_exceeded` flag when a Credit Note is issued after 30th November following the original invoice's FY (statutory warning + audit; see §3).
5. **AR Subledger-to-GL Reconciliation Endpoint:** Live tie-out comparing net open/issued AR subledger balance (`ar_invoices` + `ar_debit_notes` - `ar_credit_notes`) against GL control account `1200 Accounts Receivable` (`fin_journal_lines` with `partner_type='crm_account'` and overall control account balance).
6. **CSV Exports & Backfill:** Formula-escaped CSV exports (5,000-row cap, Redis rate-limited, audited) and idempotent `backfill_ar_3d1.py` (`--catalog-only`, `--tenant-id`, `--all-orgs`).
7. **Frontend UI:** R1/R2 routes under `/finance/taxes`, `/finance/invoices`, `/finance/invoices/[id]`, `/finance/notes`, `/finance/notes/[id]`, settings card, product/account tax fields, and Sales Order invoicing panel.

#### Explicitly Out of Scope for 3D-1
- AP vendor bills, 3-way match, GRNI clearing, RCM self-billing, ITC eligibility ledger (→ **3D-2**).
- Customer/supplier payments, payment allocations, advance receipts, aging reports, bank statement import & reconciliation (→ **3D-3**).
- Delivery Notes / physical stock deduction / automated COGS GL posting (→ see **§4**).
- Live IRP e-invoicing API (`IRN` generation, signed QR), NIC e-way bill API, GSTR-1/2B/3B JSON filing/upload, TDS/TCS, GST Compensation Cess, Composition scheme invoices, Export/SEZ LUT zero-rated workflows (→ **§3.3 Deferred**; schema leaves nullable reserved columns).
- Multi-currency FX conversion / FX gain-loss revaluation (→ Decision #3; Phase 3C Decision #7 remains enforced).
- PDF generation / emailed invoice attachments (deferred or separate follow-up).

---

### 2.2 Data Model (New Migration `20261221_0018_ar_invoicing_gst`)

`down_revision = "20261216_0017"`. All tables have `id UUID PK`, `tenant_id UUID NOT NULL FK organizations(id) ON DELETE CASCADE`, `UNIQUE (tenant_id, id)`, composite tenant-bound FKs, `ENABLE` + `FORCE ROW LEVEL SECURITY`, `REVOKE TRUNCATE` from `app_runtime`, and fail-closed `CHECK (false)` downgrade guards (executed **first** in `downgrade()` before any `DROP`).

#### A. Existing-Table Additive Extensions (Nullable or Safe Defaults)
1. **`organization_settings`:**
   - `gst_registered BOOLEAN NOT NULL DEFAULT false`
   - `gstin VARCHAR(15) NULL` (`CHECK (gstin IS NULL OR length(gstin) = 15)`)
   - `gst_state_code VARCHAR(2) NULL` (`CHECK (gst_state_code IS NULL OR gst_state_code ~ '^[0-9]{2}$')`)
   - `annual_turnover_over_5cr BOOLEAN NOT NULL DEFAULT false` *(controls mandatory 4 vs 6 HSN digits & e-invoice readiness warning)*
   - `tax_inclusive_pricing_default BOOLEAN NOT NULL DEFAULT false`
   - `invoice_rounding_mode VARCHAR(24) NOT NULL DEFAULT 'none'` (`CHECK (invoice_rounding_mode IN ('none', 'rupee_nearest'))`)
   - `allow_self_issue_invoice BOOLEAN NOT NULL DEFAULT false` *(SoD default: creator != issuer)*
   - `default_invoice_series_prefix VARCHAR(4) NOT NULL DEFAULT 'INV'` (`CHECK (default_invoice_series_prefix ~ '^[A-Z0-9]{1,4}$')`) *(matches `ar_number_sequences.series_prefix` and guarantees Rule 46(b) `<= 16` chars: `4 + 1 + 4 + 1 + 6 = 16`)*
2. **`branches`:** `gstin VARCHAR(15) NULL`, `state_code VARCHAR(2) NULL`, `billing_address JSONB NULL` *(falls back to org `gstin`/`gst_state_code` when null).*
3. **`crm_accounts`:** `tax_id VARCHAR(64) NULL`, `tax_registration_type VARCHAR(24) NULL` (`CHECK (tax_registration_type IS NULL OR tax_registration_type IN ('registered', 'unregistered', 'composition', 'sez', 'overseas'))`), `country_code VARCHAR(2) NULL`, `state_code VARCHAR(16) NULL` *(matches `proc_suppliers` placeholder columns in 3B).*
4. **`sales_products`:** `hsn_sac_code VARCHAR(8) NULL` (`CHECK (hsn_sac_code IS NULL OR hsn_sac_code ~ '^[0-9]{4,8}$')`), `default_tax_rate_id UUID NULL` (composite FK -> `fin_tax_rates(tenant_id, id) ON DELETE RESTRICT`).
5. **`sales_orders` (conditional on Decision #1 — Partial Invoicing):**
   - If partial invoicing is approved (recommended): widen `ck_sales_orders_invoicing_status_valid` to include `'partially_invoiced'` and extend `invoicing_handoff_consistency` check to cover `'partially_invoiced'`. Preserve `external_invoice_ref` pointing to the first/latest invoice number (`String(64)` easily holds `INV-2627-000001` = 15 chars).
   - Add `invoiced_qty NUMERIC(18, 4) NOT NULL DEFAULT 0.0000`? **Safer:** derive billed qty from `ar_invoice_lines` (excluding `draft` & `void` invoices, subtracting `credit_note` quantity returns if restocked/credited per Decision #1) inside a row-locked `sales_order_lines FOR UPDATE` check — **zero redundant counter drift**!

#### B. `fin_tax_rates`
| Column | Type & Nullability | Default / Rule | Notes |
| :--- | :--- | :--- | :--- |
| `id` | `UUID NOT NULL PK` | UUIDv4 | |
| `tenant_id` | `UUID NOT NULL` | FK `organizations(id)` | Indexed |
| `code` | `VARCHAR(32) NOT NULL` | Trimmed uppercase | e.g. `GST18`, `GST5`, `EXEMPT`, `TAX0` |
| `name` | `VARCHAR(120) NOT NULL` | Trimmed non-empty | e.g. `GST 18%` |
| `tax_regime` | `VARCHAR(24) NOT NULL` | `'gst' \| 'generic' \| 'exempt' \| 'nil_rated' \| 'non_gst'` | `CHECK` constrained |
| `rate_pct` | `NUMERIC(6, 3) NOT NULL` | `CHECK (rate_pct >= 0 AND rate_pct <= 100)` | Total statutory rate (e.g. `18.000`) |
| `cgst_rate_pct` | `NUMERIC(6, 3) NOT NULL` | `0.000`, `>= 0` | e.g. `9.000` |
| `sgst_rate_pct` | `NUMERIC(6, 3) NOT NULL` | `0.000`, `>= 0` | e.g. `9.000` |
| `igst_rate_pct` | `NUMERIC(6, 3) NOT NULL` | `0.000`, `>= 0` | e.g. `18.000` |
| `output_cgst_account_id` | `UUID NULL` | Composite FK -> `fin_accounts` | e.g. `2310` |
| `output_sgst_account_id` | `UUID NULL` | Composite FK -> `fin_accounts` | e.g. `2320` |
| `output_igst_account_id` | `UUID NULL` | Composite FK -> `fin_accounts` | e.g. `2330` (or `2300` generic) |
| `input_cgst_account_id` | `UUID NULL` | Composite FK -> `fin_accounts` | Reserved for 3D-2 (`1451`) |
| `input_sgst_account_id` | `UUID NULL` | Composite FK -> `fin_accounts` | Reserved for 3D-2 (`1452`) |
| `input_igst_account_id` | `UUID NULL` | Composite FK -> `fin_accounts` | Reserved for 3D-2 (`1453`) |
| `effective_from` | `DATE NOT NULL` | | Statutory rate start |
| `effective_to` | `DATE NULL` | `CHECK (effective_to IS NULL OR effective_to >= effective_from)` | Rate end |
| `is_reverse_charge_eligible` | `BOOLEAN NOT NULL` | `false` | Reserved for 3D-2 RCM |
| `is_active` | `BOOLEAN NOT NULL` | `true` | |
| `version` | `INTEGER NOT NULL` | `1`, `CHECK (version >= 1)` | |
| `TimestampMixin`, `AuditUserMixin`, `SoftDeleteMixin` | | | |

Constraints:
- `UNIQUE (tenant_id, id)`
- Partial unique `(tenant_id, lower(code)) WHERE deleted_at IS NULL`
- `CHECK (tax_regime <> 'gst' OR (cgst_rate_pct + sgst_rate_pct = rate_pct AND igst_rate_pct = rate_pct))`
- Classification/rate fields immutable once referenced by any issued `ar_invoice_lines` / `ar_credit_debit_note_lines` (`409` — create a new rate row with new `effective_from` instead).

#### C. `ar_number_sequences` *(Gapless Per-Series Per-Financial-Year)*
| Column | Type & Nullability | Default / Rule | Notes |
| :--- | :--- | :--- | :--- |
| `id` | `UUID NOT NULL PK` | UUIDv4 | |
| `tenant_id` | `UUID NOT NULL` | FK `organizations(id)` | |
| `doc_type` | `VARCHAR(24) NOT NULL` | `CHECK (doc_type IN ('invoice', 'credit_note', 'debit_note'))` | |
| `series_prefix` | `VARCHAR(4) NOT NULL` | `CHECK (series_prefix ~ '^[A-Z0-9]{1,4}$')` | e.g. `INV`, `CN`, `DN`, `MUM` |
| `fiscal_year_id` | `UUID NOT NULL` | Composite FK -> `fin_fiscal_years(tenant_id, id) ON DELETE RESTRICT` | Strictly per FY |
| `fy_short_code` | `VARCHAR(4) NOT NULL` | `CHECK (fy_short_code ~ '^[0-9]{4}$')` | e.g. `2627` (for FY2026-27) or `2626` (for Jan–Dec FY2026 -> Decision #6) |
| `last_number` | `BIGINT NOT NULL` | `1`, `CHECK (last_number >= 1 AND last_number <= 999999)` | Rolled back automatically if tx fails! |
| `updated_at` | `TIMESTAMPTZ NOT NULL` | `now()` | |

Constraints:
- `UNIQUE (tenant_id, doc_type, series_prefix, fiscal_year_id)`
- **Rule 46(b) guaranteed format:** `{series_prefix}-{fy_short_code}-{seq:06d}` (e.g. `INV-2627-000001` = **15 chars**, `CN-2627-000001` = **14 chars**, `MUM-2627-000001` = **15 chars**). Max prefix `4` + `-` `1` + `4` + `-` `1` + `6` = **16 chars exact maximum**, supporting 999,999 docs/series/FY. Enforce `CHECK (length(invoice_number) <= 16)` directly on `ar_invoices` and `ar_credit_debit_notes`!

#### D. `ar_invoices`
| Column | Type & Nullability | Default / Rule | Notes |
| :--- | :--- | :--- | :--- |
| `id` | `UUID NOT NULL PK` | UUIDv4 | |
| `tenant_id` | `UUID NOT NULL` | FK `organizations(id)` | |
| `invoice_number` | `VARCHAR(16) NULL` | `NULL` while `draft`; allocated **only at `/issue`** | `CHECK (invoice_number IS NULL OR (invoice_number ~ '^[A-Z0-9/-]{1,16}$'))` |
| `series_prefix` | `VARCHAR(4) NOT NULL` | `'INV'` | Series discriminator |
| `fiscal_year_id` | `UUID NULL` | Composite FK -> `fin_fiscal_years` | Populated on `/issue` |
| `fiscal_period_id` | `UUID NULL` | Composite FK -> `fin_fiscal_periods` | Populated on `/issue` |
| `journal_entry_id` | `UUID NULL` | Composite FK -> `fin_journal_entries` | Linked GL JE on `/issue` |
| `reversal_journal_entry_id` | `UUID NULL` | Composite FK -> `fin_journal_entries` | Linked reversal JE on `/void` |
| `sales_order_id` | `UUID NULL` | Composite FK -> `sales_orders(tenant_id, id) ON DELETE RESTRICT` | Optional link to 2E SO |
| `branch_id` | `UUID NULL` | Composite FK -> `branches(tenant_id, id) ON DELETE RESTRICT` | Issuing branch |
| `crm_account_id` | `UUID NOT NULL` | Composite FK -> `crm_accounts(tenant_id, id) ON DELETE RESTRICT` | Customer |
| `contact_id` | `UUID NULL` | Composite FK -> `crm_contacts(tenant_id, id) ON DELETE RESTRICT` | Optional buyer contact |
| `status` | `VARCHAR(16) NOT NULL` | `'draft'`, `CHECK (status IN ('draft', 'issued', 'void'))` | |
| `invoice_date` | `DATE NOT NULL` | | Statutory issue/posting date |
| `due_date` | `DATE NOT NULL` | `CHECK (due_date >= invoice_date)` | For 3D-3 aging |
| `currency` | `CHAR(3) NOT NULL` | Must equal `gl_functional_currency` (Decision #3) | ISO 4217 uppercase |
| `supply_type` | `VARCHAR(24) NOT NULL` | `'intra_state' \| 'inter_state' \| 'non_gst' \| 'exempt'` | Computed or validated |
| `price_mode` | `VARCHAR(16) NOT NULL` | `'exclusive' \| 'inclusive'` | Per-invoice price basis |
| `is_b2b` | `BOOLEAN NOT NULL` | `true` if `customer_gstin_snapshot IS NOT NULL` | Controls Rule 46(g) HSN check |
| `reverse_charge` | `BOOLEAN NOT NULL` | `false` | Reserved/flagged; outward RCM `Sec 9(3)` notice only in 3D-1 |
| `place_of_supply_rule` | `VARCHAR(32) NULL` | e.g. `'igst_10_a'`, `'igst_10_b'`, `'igst_10_ca'`, `'igst_12_2'` | Auditability |
| `place_of_supply_state_code` | `VARCHAR(2) NULL` | e.g. `'27'`, `'29'` | Statutory PoS state code |
| **Immutable Party Snapshots** *(frozen at `/issue`, `NOT NULL` when `status <> 'draft'`)* | | | |
| `supplier_legal_name_snapshot` | `VARCHAR(160) NULL` | Org name snapshot | |
| `supplier_gstin_snapshot` | `VARCHAR(15) NULL` | Branch/Org GSTIN snapshot | |
| `supplier_state_code_snapshot` | `VARCHAR(2) NULL` | Branch/Org state code | |
| `supplier_address_snapshot` | `JSONB NULL` | Structured address snapshot | |
| `customer_name_snapshot` | `VARCHAR(160) NULL` | CRM Account name snapshot | |
| `customer_gstin_snapshot` | `VARCHAR(64) NULL` | Customer GSTIN/tax ID snapshot (`length = 15` validated for GST-registered Indian counterparties) | |
| `customer_tax_reg_type_snapshot` | `VARCHAR(24) NULL` | Registration type snapshot | |
| `customer_state_code_snapshot` | `VARCHAR(16) NULL` | Customer state code | |
| `billing_address_snapshot` | `JSONB NULL` | Customer billing address | |
| `shipping_address_snapshot` | `JSONB NULL` | Delivery address (Rule 46 / Sec 10(a)/(b)/(ca)) | |
| **Monetary Totals** (`NUMERIC(18, 2)`) | | | |
| `taxable_subtotal` | `NUMERIC(18, 2) NOT NULL` | `0.00`, `>= 0` | Sum of line taxable values |
| `discount_total` | `NUMERIC(18, 2) NOT NULL` | `0.00`, `>= 0` | Sum of line discounts |
| `cgst_total` | `NUMERIC(18, 2) NOT NULL` | `0.00`, `>= 0` | |
| `sgst_total` | `NUMERIC(18, 2) NOT NULL` | `0.00`, `>= 0` | |
| `igst_total` | `NUMERIC(18, 2) NOT NULL` | `0.00`, `>= 0` | |
| `tax_total` | `NUMERIC(18, 2) NOT NULL` | `cgst_total + sgst_total + igst_total` | `CHECK` enforced |
| `round_off_amount` | `NUMERIC(18, 2) NOT NULL` | `0.00`, `CHECK (round_off_amount BETWEEN -0.99 AND 0.99)` | CGST Sec 170 |
| `grand_total` | `NUMERIC(18, 2) NOT NULL` | `taxable_subtotal + tax_total + round_off_amount` | `CHECK` enforced |
| `amount_paid` | `NUMERIC(18, 2) NOT NULL` | `0.00` | Updated only in **3D-3** |
| **Reserved E-Invoicing / E-Way Bill Columns (Deferred — Nullable Only)** | | | |
| `einvoice_irn` | `VARCHAR(64) NULL` | `NULL` | 64-char SHA-256 IRN hash |
| `einvoice_ack_no` | `VARCHAR(32) NULL` | `NULL` | IRP acknowledgement # |
| `einvoice_ack_at` | `TIMESTAMPTZ NULL` | `NULL` | IRP ack timestamp |
| `einvoice_signed_qr` | `TEXT NULL` | `NULL` | Signed QR JWT payload |
| `einvoice_status` | `VARCHAR(24) NULL` | `NULL` (`'pending'\|'generated'\|'cancelled'\|'not_applicable'`) | |
| `eway_bill_number` | `VARCHAR(20) NULL` | `NULL` | 12-digit EWB reserved |
| `eway_bill_valid_until` | `TIMESTAMPTZ NULL` | `NULL` | |
| **Lifecycle & Concurrency** | | | |
| `creator_membership_id` | `UUID NOT NULL` | Composite FK -> `organization_memberships` | SoD check |
| `issued_at` / `issued_by_membership_id` | `TIMESTAMPTZ` / `UUID NULL` | Populated on `/issue` | |
| `voided_at` / `voided_by_membership_id` / `void_reason` | `TIMESTAMPTZ` / `UUID` / `VARCHAR(255) NULL` | Populated on `/void` | Retains `invoice_number` |
| `closed_period_override_reason` | `VARCHAR(255) NULL` | Populated on soft-close override | |
| `notes` | `TEXT NULL` | `CHECK (length(notes) <= 10000)` | |
| `version` | `INTEGER NOT NULL` | `1`, `CHECK (version >= 1)` | Optimistic concurrency |
| `TimestampMixin`, `AuditUserMixin`, `SoftDeleteMixin` | | | `deleted_at` allowed **only** on `draft` |

Key DB Constraints:
- `CHECK ((status = 'draft' AND invoice_number IS NULL) OR (status IN ('issued', 'void') AND invoice_number IS NOT NULL AND issued_at IS NOT NULL AND journal_entry_id IS NOT NULL))`
- Partial unique `(tenant_id, invoice_number) WHERE invoice_number IS NOT NULL` (retains void numbers forever — **never** filtered by `deleted_at` or `status <> 'void'`!).
- `CHECK (tax_total = cgst_total + sgst_total + igst_total)`
- `CHECK (grand_total = taxable_subtotal + tax_total + round_off_amount)`
- `CHECK (supply_type <> 'intra_state' OR igst_total = 0)`
- `CHECK (supply_type <> 'inter_state' OR (cgst_total = 0 AND sgst_total = 0))`
- **Immutability trigger (`prevent_ar_invoice_mutation`):** Mirrors 3C journal trigger — blocks `DELETE` when `OLD.status IN ('issued', 'void')`; when `OLD.status = 'issued'`, allows **only** `status -> 'void'` (setting `voided_*`, `reversal_journal_entry_id`, `version + 1`), future `einvoice_*`/`eway_bill_*`, or 3D-3 `amount_paid`; blocks all edits when `OLD.status = 'void'`.

#### E. `ar_invoice_lines`
- `id`, `tenant_id`, `invoice_id` (composite FK -> `ar_invoices` `ON DELETE CASCADE`), `line_number` (`1..200`), `sales_order_line_id UUID NULL` (composite FK -> `sales_order_lines(tenant_id, id) ON DELETE RESTRICT`), `product_id UUID NULL` (composite FK -> `sales_products`), `revenue_account_id UUID NOT NULL` (composite FK -> `fin_accounts`, must be `is_group=false` & `revenue`), `tax_rate_id UUID NULL` (composite FK -> `fin_tax_rates`), `sku_snapshot VARCHAR(64) NULL`, `description VARCHAR(255) NOT NULL`, `product_type_snapshot VARCHAR(24) NOT NULL` (`'good' \| 'service'`), `hsn_sac_code_snapshot VARCHAR(8) NULL`, `unit_of_measure VARCHAR(32) NOT NULL`, `quantity NUMERIC(18, 4) NOT NULL` (`> 0 AND <= 1000000`), `unit_price NUMERIC(18, 4) NOT NULL` (`>= 0 AND <= 9999999.9999`), `discount_pct NUMERIC(5, 2) NOT NULL DEFAULT 0`, `line_gross NUMERIC(18, 2)`, `discount_amount NUMERIC(18, 2)`, `taxable_amount NUMERIC(18, 2)`, `tax_rate_pct_snapshot NUMERIC(6, 3)`, `cgst_rate_pct_snapshot`, `sgst_rate_pct_snapshot`, `igst_rate_pct_snapshot`, `cgst_amount`, `sgst_amount`, `igst_amount`, `tax_amount`, `line_total NUMERIC(18, 2)`.
- Trigger `prevent_ar_invoice_line_mutation` locks parent `ar_invoices` `FOR UPDATE` (both `OLD` and `NEW` parents on update/reparent) and rejects mutations whenever parent `status IN ('issued', 'void')`.

#### F. `ar_credit_debit_notes` & `ar_credit_debit_note_lines`
- Mirror `ar_invoices` / `ar_invoice_lines` with:
  - `note_type VARCHAR(16) NOT NULL` (`CHECK (note_type IN ('credit_note', 'debit_note'))`)
  - `note_number VARCHAR(16) NULL` (`CN-2627-000001` / `DN-2627-000001`, allocated **only at `/issue`**)
  - `original_invoice_id UUID NOT NULL` (composite FK -> `ar_invoices(tenant_id, id) ON DELETE RESTRICT`)
  - `original_invoice_number_snapshot VARCHAR(16) NOT NULL` *(Rule 53(1A))*
  - `original_invoice_date_snapshot DATE NOT NULL` *(Rule 53(1A))*
  - `reason_code VARCHAR(32) NOT NULL` (`'sales_return' \| 'price_correction' \| 'deficient_service' \| 'tax_correction' \| 'additional_charge' \| 'other'`)
  - `reason_text VARCHAR(255) NOT NULL`
  - `sec_34_time_limit_exceeded BOOLEAN NOT NULL DEFAULT false` *(set automatically when a Credit Note's `note_date > Nov 30` following the original invoice's FY end — statutory audit flag)*
  - `affects_billed_qty BOOLEAN NOT NULL DEFAULT false` *(when `true` on a sales-return credit note linked to `sales_order_line_id`, releases billed quantity so replacement invoicing is allowed if needed)*

#### G. Entity Relationship Diagram (3D-1)

```mermaid
erDiagram
    organizations ||--o{ fin_tax_rates : defines
    fin_accounts ||--o{ fin_tax_rates : maps_output_input
    fin_fiscal_years ||--o{ ar_number_sequences : scopes_fy
    crm_accounts ||--o{ ar_invoices : billed_to
    sales_orders ||--o{ ar_invoices : invoiced_by
    fin_journal_entries ||--o| ar_invoices : posts_gl
    ar_invoices ||--|{ ar_invoice_lines : contains
    sales_order_lines ||--o{ ar_invoice_lines : bills_qty
    ar_invoices ||--o{ ar_credit_debit_notes : adjusted_by
    ar_credit_debit_notes ||--|{ ar_credit_debit_note_lines : contains
    fin_journal_entries ||--o| ar_credit_debit_notes : posts_gl
```

---

### 2.3 Money Rules, Tax Rounding, CGST Sec 170 & Functional Currency

- **Precision & Bounds:** Exact `Decimal` with `ROUND_HALF_UP` (aligned with 2E/3C): `quantity NUMERIC(18, 4)`, `unit_price NUMERIC(18, 4)`, amounts `NUMERIC(18, 2)`, `MAX_LINES = 200`, `MAX_LINE_AMOUNT = 9,999,999,999,999.99`, `MAX_DOC_TOTAL = 999,999,999,999,999.99` (returns controlled `422`, never `500`).
- **Tax-Exclusive Calculation (`price_mode = 'exclusive'`):**
  1. `line_gross = round2(quantity * unit_price)`
  2. `discount_amount = round2(line_gross * discount_pct / 100)`
  3. `taxable_amount = line_gross - discount_amount`
  4. **Intra-state:** `cgst_amount = round2(taxable_amount * cgst_rate_pct / 100)`, `sgst_amount = round2(taxable_amount * sgst_rate_pct / 100)`, `igst_amount = 0.00`
  5. **Inter-state:** `igst_amount = round2(taxable_amount * igst_rate_pct / 100)`, `cgst_amount = sgst_amount = 0.00`
  6. **Per-line rounding (recommended default, Decision #4):** header totals equal the exact sum of rounded lines (`tax_total = sum(line.tax_amount)`), guaranteeing zero drift between line display, HSN summary, and GL posting.
- **Tax-Inclusive Calculation (`price_mode = 'inclusive'`):**
  1. `gross_after_discount = line_gross - discount_amount`
  2. `taxable_amount = round2(gross_after_discount / (1 + rate_pct / 100))`
  3. `tax_total_line = gross_after_discount - taxable_amount` *(guarantees `taxable_amount + tax_total_line === gross_after_discount` with zero 1-paise drift!)*
  4. Intra-state split: `cgst_amount = round2(tax_total_line / 2)`, `sgst_amount = tax_total_line - cgst_amount` (so CGST + SGST == exact `tax_total_line`).
- **CGST Section 170 Whole-Rupee Round-Off (`invoice_rounding_mode = 'rupee_nearest'`):**
  - `unrounded_total = taxable_subtotal + tax_total`
  - `grand_total = unrounded_total.quantize(Decimal("1"), rounding=ROUND_HALF_UP)` (`.50` rounds up, `< .50` rounds down — exact statutory rule!).
  - `round_off_amount = grand_total - unrounded_total` (range `-0.49..+0.50`).
  - Posted explicitly to `5950 Round-Off Expense` (if negative) or `4950 Round-Off Income` (if positive), keeping the GL journal balanced to the exact paise!
- **Non-GL-Functional-Currency Handling (Decision #3):**
  - Phase 3C Decision #7 enforces **one `gl_functional_currency` per org**, zero FX tables, zero mixed-currency journals.
  - Therefore, **3D-1 rejects issuing any invoice whose `currency != organization_settings.gl_functional_currency`** with controlled `409 Conflict` (`code="currency_mismatch_functional_gl"`), including when converting a foreign-currency Sales Order (no silent FX conversion!).

---

### 2.4 Document Numbering, Rollback & Void Retention (CGST Rule 46(b))

1. **Drafts have NO final number** (`invoice_number IS NULL`, `note_number IS NULL`).
2. **Allocation happens ONLY inside `POST .../issue`** immediately before persisting `status='issued'` and posting the GL journal — in the **same PostgreSQL transaction**:
   - Resolve `fin_fiscal_years` for `invoice_date` (`409` if missing).
   - `INSERT ... ON CONFLICT (tenant_id, doc_type, series_prefix, fiscal_year_id) DO UPDATE SET last_number = last_number + 1 RETURNING last_number`.
   - Format: `{series_prefix}-{fy_short_code}-{seq:06d}` (e.g., `INV-2627-000001` = 15 chars, `CN-2627-000001` = 14 chars, `DN-2627-000001` = 14 chars — **strictly `<= 16` chars**, matching Rule 46(b)!).
3. **Rollback Behavior:** Because PostgreSQL transactional `INSERT ... ON CONFLICT ... DO UPDATE` participates in the ACID transaction, if period check, SoD, GL balance, or `record_order_invoiced` fails, the counter increment **rolls back completely** — **zero gaps** on failed issuances!
4. **Void & Cancellation Behavior:**
   - Deleting/abandoning a `draft` consumes **no** number.
   - Voiding an `issued` invoice transitions `status: 'issued' -> 'void'`, posts an exact reversing GL journal, and **retains `invoice_number` permanently** (never reused, never deleted — maintaining consecutive audit trail).

---

### 2.5 Partial Invoicing, Service-Only Orders & Duplicate Billing Prevention

- **Service-only orders:** Fully supported (zero stock interaction; Revenue posts to `4200 Service Revenue` or line `revenue_account_id`; SAC code validated).
- **Partial & multiple invoices per Sales Order (Decision #1 — Recommended):**
  - Each `ar_invoice_line` linked to a `sales_order_line_id` checks total billed quantity inside a `sales_order_lines FOR UPDATE` lock:
    `already_billed_qty = sum(line.quantity for issued ar_invoice_lines) - sum(cn.quantity for issued sales-return credit notes with affects_billed_qty=true)`
  - If `already_billed_qty + new_qty > sales_order_line.quantity` -> **`409 Conflict`** (`code="over_invoicing_blocked"`, naming the SKU/line, ordered qty, already billed qty, requested qty).
  - Order `invoicing_status` transitions cleanly:
    - `ready_for_invoicing` / `handed_off` -> `partially_invoiced` when `0 < total_billed < total_ordered`.
    - `partially_invoiced` / `handed_off` -> `invoiced` when every line has `billed_qty == ordered_qty`.
  - **Duplicate billing guard:** Concurrent requests attempting to invoice the remaining qty serialize on `sales_orders FOR UPDATE` -> `sales_order_lines FOR UPDATE`; strictly one succeeds (`200`), the loser fails cleanly (`409`).
- **Draft deletion:** Deleting an unissued draft invoice never blocks re-invoicing.

---

### 2.6 Status Lifecycle & GL Journal Posting Templates (`post_system_journal_entry`)

| Document | Transitions | Guards |
| :--- | :--- | :--- |
| **`ar_invoices`** | `draft` → `issued` → `void`; `draft` → soft-deleted | `issued` immutable; `void` blocked (`409`) if `amount_paid > 0` (3D-3) or non-void Credit/Debit Notes exist (`409`). |
| **`ar_credit_debit_notes`** | `draft` → `issued` → `void`; `draft` → soft-deleted | Original invoice must be `issued` (`409` if `draft`/`void`); Credit Note cumulative total cannot exceed original invoice remaining net/tax unless explicitly allowed. |

**Exact Balanced GL Postings (`source_module='ar'`, `partner_type='crm_account'`, `partner_id=crm_account_id`):**

1. **AR Invoice Issued (`source_type='ar_invoice'`, `source_event='issued'`):**
   - `Dr 1200 Accounts Receivable` = `grand_total` *(with `partner_type='crm_account'`, `partner_id`)*
   - `Cr 4100/4200 Revenue` (per line `revenue_account_id`) = `taxable_subtotal`
   - `Cr 2310 Output CGST` = `cgst_total` *(if > 0)*
   - `Cr 2320 Output SGST` = `sgst_total` *(if > 0)*
   - `Cr 2330 Output IGST` = `igst_total` *(if > 0)*
   - `Dr 5950 Round-Off Expense` *(if `round_off < 0`)* **OR** `Cr 4950 Round-Off Income` *(if `round_off > 0`)* = `abs(round_off_amount)`
   - *Check:* `grand_total == taxable_subtotal + cgst_total + sgst_total + igst_total + round_off_amount`. Exact zero balance!
2. **AR Invoice Voided (`source_type='ar_invoice'`, `source_event='voided'`):**
   - Uses 3C reversal semantics (swapped Dr/Cr lines referencing original `journal_entry_id`) on `void_date` (or `invoice_date` if same open period — Decision #8).
3. **Credit Note Issued (`source_type='ar_credit_note'`, `source_event='issued'`):**
   - `Dr 4300 Sales Discounts & Returns` (contra-revenue, or original revenue account per Decision #7) = `taxable_subtotal`
   - `Dr 2310/2320/2330 Output CGST/SGST/IGST` = tax components
   - `Cr 1200 Accounts Receivable` = `grand_total` *(with `partner_type='crm_account'`, `partner_id`)*
   - *(Round-off Dr/Cr balances exact total.)*
4. **Debit Note Issued (`source_type='ar_debit_note'`, `source_event='issued'`):**
   - Same direction as AR Invoice (`Dr 1200 AR`, `Cr Revenue`, `Cr Output Tax`, `± Round-Off`).

**Note on Fiscal Period Controls:** Reuses 3C `check_period_postable`: `open` posts freely; `soft_closed` requires `finance:periods:post_closed` + `closed_period_override_reason` (`422` if missing, `409` if unauthorized); `hard_closed` always returns `409`.

**Note on Segregation of Duties (SoD):** If `organization_settings.allow_self_issue_invoice == false` (default), `creator_membership_id == principal.membership_id` on `/issue` returns `403 segregation_of_duties_violation` (identical pattern to 3B/3C).

---

### 2.7 Subledger-to-GL Reconciliation Invariants

Exposed via `GET /api/v1/finance/reconciliation/ar-control?as_of_date=YYYY-MM-DD`:
- **Subledger Net Open AR (`subledger_balance`):**
  `SUM(issued/unpaid invoices grand_total) + SUM(issued debit notes grand_total) - SUM(issued credit notes grand_total) - SUM(3D-3 allocated payments)` for `date <= as_of_date`. *(Voided documents cancel out cleanly with their reversal JE and contribute `0.00`.)*
- **GL Control Balance (`gl_control_balance`):**
  Net debit balance of `1200 Accounts Receivable` (`fin_journal_lines` on `posted`/`reversed` JEs with `posting_date <= as_of_date`).
- **Breakdown:** Splits GL balance into `ar_module_posted` (`source_module='ar'`) vs `manual_or_other_adjustment` (any direct manual JE touching `1200`!), surfacing `variance = subledger_balance - gl_control_balance` and `is_reconciled = (variance == 0.00)`.
- **Same contract reserved for 3D-2 AP (`2100 Accounts Payable` & `2150 GRNI`).**

---

### 2.8 Extended Global Acyclic Lock Order (Reconciled with 2E, 3A, 3B, 3C)

1. RBAC & CRM visibility pre-checks (plain `SELECT`, `403`/`404` before locks or `idempotency_keys`).
2. `begin_idempotency(...)` (replay reauthorizes RBAC/SoD).
3. `organization_settings (FOR SHARE)` *(or `FOR UPDATE` on policy edits)*.
4. `branches (FOR SHARE)` → `crm_accounts (FOR SHARE)` → `crm_contacts (FOR SHARE)`.
5. `sales_orders (FOR UPDATE)` → `sales_order_lines (ORDER BY id ASC FOR UPDATE)` *(when invoice links to SO)*.
6. `sales_products (FOR SHARE, ORDER BY id ASC)` → `fin_tax_rates (FOR SHARE, ORDER BY id ASC)`.
7. `ar_invoices (FOR UPDATE)` → `ar_invoice_lines (ORDER BY id ASC FOR UPDATE)` → `ar_credit_debit_notes (FOR UPDATE)`.
8. `fin_fiscal_years (FOR SHARE)` → `fin_fiscal_periods (FOR SHARE)`.
9. `fin_accounts (ORDER BY id ASC FOR SHARE)`.
10. `fin_journal_entries (FOR UPDATE)` → `fin_journal_lines (ORDER BY id ASC FOR UPDATE)`.
11. Sequences **last**: `ar_number_sequences` → `fin_number_sequences` (inside the same commit tx).

*Acyclicity note:* `sales_orders` (Step 5) precedes `fin_fiscal_*` / `fin_accounts` / `fin_journal_*` (Steps 8–10); `ar_invoices` (Step 7) precedes all GL locks; zero lock upgrades (`FOR SHARE` → `FOR UPDATE`). Matches `2E` §5.5, `3A` §2.6, `3B` §6.1, and `3C` §6.

---

### 2.9 RBAC Permissions (`AR_3D1_PERMISSIONS`), `AUDIT-01` & Backfill

14 new `<module>:<resource>:<action>` codes added to `backend/app/modules/rbac/catalog.py`:

| Permission Code | Org Admin | Sales Manager | Sales Rep | Read-Only | Member |
| :--- | :---: | :---: | :---: | :---: | :---: |
| `finance:taxes:read` | Yes | —* | — | — | — |
| `finance:taxes:manage` | Yes | — | — | — | — |
| `finance:invoices:read` | Yes | — | — | — | — |
| `finance:invoices:create` | Yes | — | — | — | — |
| `finance:invoices:update` | Yes | — | — | — | — |
| `finance:invoices:issue` | Yes | — | — | — | — |
| `finance:invoices:void` | Yes | — | — | — | — |
| `finance:invoices:export` | Yes | — | — | — | — |
| `finance:notes:read` | Yes | — | — | — | — |
| `finance:notes:create` | Yes | — | — | — | — |
| `finance:notes:update` | Yes | — | — | — | — |
| `finance:notes:issue` | Yes | — | — | — | — |
| `finance:notes:void` | Yes | — | — | — | — |
| `finance:reconciliation:read` | Yes | — | — | — | — |

*\*Zero default Finance/AR grants for `Sales Manager`, `Sales Rep`, `Read-Only`, and `Member` per Phase 3C Decision #12 and Decision #9 recommended default. Alternative (if approved in Decision #9): grant `Sales Manager` `finance:taxes:read` only. Custom roles such as `Billing Clerk`, `Accountant`, `Controller`, and `Auditor` grant exact slices.*

**Sanitized `AUDIT-01` Events** (all `<= 100` chars; allowlisted metadata only — no free-text notes or raw addresses):
`finance.tax_rate.{created,updated,deactivated}`, `finance.invoice.{created,updated,deleted,issued,voided,exported}`, `finance.note.{created,updated,deleted,issued,voided}`, `finance.ar_reconciliation.viewed`.

**Backfill (`backfill_ar_3d1.py`):** Uses `db_target_guard.py`.
- `--catalog-only`: upserts `AR_3D1_PERMISSIONS`; checked in `/health/ready` (`ar_permissions`).
- `--tenant-id` / `--all-orgs`: syncs Admin grants + **idempotently** seeds the new GST COA leaf accounts (`1450` Group, `1451–1453` Input CGST/SGST/IGST, `2310–2330` Output CGST/SGST/IGST, `4950` Round-Off Income, `5950` Round-Off Expense) ONLY for already-GL-initialized orgs whose accounts don't collide. **Never auto-creates invoices, tax rates, or historical postings.**

---

### 2.10 API Endpoints & `Idempotency-Key` / `expected_version` Matrix

All request bodies use `ConfigDict(extra="forbid")`. All idempotency scopes fit `String(64)`.

| Method | Path (under `/api/v1`) | Permission | `Idempotency-Key` (Scope) | `expected_version` |
| :--- | :--- | :--- | :--- | :---: |
| `GET` | `/finance/tax-rates` | `finance:taxes:read` | — | — |
| `POST` | `/finance/tax-rates` | `finance:taxes:manage` | Required (`"fin.tax.create"`) | — |
| `PATCH` | `/finance/tax-rates/{rate_id}` | `finance:taxes:manage` | — | Required |
| `DELETE` | `/finance/tax-rates/{rate_id}` | `finance:taxes:manage` | — | Query |
| `GET` | `/finance/invoices` | `finance:invoices:read` | — | — |
| `GET` | `/finance/invoices/export` | `finance:invoices:export` | — | — |
| `POST` | `/finance/invoices` | `finance:invoices:create` | Required (`"ar.inv.create"`) | — |
| `POST` | `/finance/invoices/from-order/{order_id}` | `finance:invoices:create` (+ SO visibility) | Required (`f"ar.inv.so:{order_id}"`) | — |
| `GET` | `/finance/invoices/{invoice_id}` | `finance:invoices:read` | — | — |
| `PATCH` | `/finance/invoices/{invoice_id}` | `finance:invoices:update` | — | Required |
| `DELETE` | `/finance/invoices/{invoice_id}` | `finance:invoices:update` | — | Query |
| `POST` | `/finance/invoices/{invoice_id}/issue` | `finance:invoices:issue` | Required (`f"ar.inv.issue:{invoice_id}"`) | Required |
| `POST` | `/finance/invoices/{invoice_id}/void` | `finance:invoices:void` | Required (`f"ar.inv.void:{invoice_id}"`) | Required |
| `GET` | `/finance/notes` | `finance:notes:read` | — | — |
| `POST` | `/finance/notes` | `finance:notes:create` | Required (`"ar.note.create"`) | — |
| `GET` | `/finance/notes/{note_id}` | `finance:notes:read` | — | — |
| `PATCH` | `/finance/notes/{note_id}` | `finance:notes:update` | — | Required |
| `DELETE` | `/finance/notes/{note_id}` | `finance:notes:update` | — | Query |
| `POST` | `/finance/notes/{note_id}/issue` | `finance:notes:issue` | Required (`f"ar.note.issue:{note_id}"`) | Required |
| `POST` | `/finance/notes/{note_id}/void` | `finance:notes:void` | Required (`f"ar.note.void:{note_id}"`) | Required |
| `GET` | `/finance/reconciliation/ar-control` | `finance:reconciliation:read` | — | — |

### 2.11 Frontend Routes (R1/R2 Design System)
- **Sidebar `"Finance"` additions** (gated on `AR_3D1_PERMISSIONS`): `Tax Rates` (`/finance/taxes`), `Invoices` (`/finance/invoices`, `/finance/invoices/[id]`), `Credit & Debit Notes` (`/finance/notes`, `/finance/notes/[id]`), `AR Control` tab on `/finance/reports` (or `/finance/reconciliation`).
- **Existing page integrations:**
  - `/settings/organizations`: `"Tax & GST Policy"` card (GSTIN, State Code, `> ₹5 Cr` turnover flag, rounding mode, `allow_self_issue_invoice`, default series prefix).
  - `/sales/products`: optional HSN/SAC & default tax rate selector.
  - `/crm/accounts/[id]`: optional GSTIN / Tax Registration Type / State Code fields.
  - `/sales/orders/[id]`: linked invoices table + `"Create Invoice Draft"` action (showing billed vs remaining qty per line).
- **Client arithmetic:** Reuse exact `BigInt` minor-unit math (`finance-helpers.tsx`), never floats; server totals remain authoritative on issue.

---

## 3. Indian GST Design (CBIC Statutory Rules vs. Internal Decisions)

### 3.1 Official CBIC / Statutory Sources Cited

1. **CGST Rules, 2017 — Rule 46(b) & 46(g)** *(CBIC: `cbic.gov.in`)*: Invoice serial number must be **consecutive**, **unique for a financial year**, contain only alphabets/numerals/`-`/`/`, and **not exceed 16 characters**; must display **HSN/SAC code**.
2. **CBIC Notification No. 78/2020–Central Tax (15 Oct 2020)** *(HSN digits mandate)*: Preceding FY AATO `<= ₹5 Cr` → **4 digits mandatory for B2B** (optional B2C); `> ₹5 Cr` → **6 digits mandatory for B2B & B2C**.
3. **IGST Act, 2017 — Section 10 & Section 12** *(CBIC: `cbic-gst.gov.in`)*: Place of Supply (`PoS`) rules for goods (`10(a)` movement termination, `10(b)` bill-to-ship-to, `10(c)` no movement, `10(ca)` unregistered recipient address on invoice, `10(d)` installation, `10(e)` on board) and services (`12(2)` general B2B=recipient location / B2C=address on record else supplier, `12(3)–(14)` specific overrides). Same State/UT → **Intra-State (`CGST + SGST`)**; different State/UT → **Inter-State (`IGST`)**.
4. **CGST Act, 2017 — Section 34 & CGST Rules — Rule 53(1A)** *(Credit & Debit Notes)*: Consecutive `<= 16`-char FY-unique serial number, referencing original tax invoice serial number & date; Credit Note output-tax adjustment time limit is **30th November** following the end of the FY (or annual return filing date, whichever is earlier).
5. **CGST Act, 2017 — Section 170** *(Rounding off)*: Tax and sums payable/refundable rounded to the **nearest rupee** (`>= 50 paise` rounds up, `< 50 paise` ignored).
6. **CGST Act, 2017 — Section 9(3)/9(4) & Sections 16–17** *(RCM & ITC)*: Under RCM recipient pays tax via electronic cash ledger (cannot utilize ITC) and may avail eligible ITC thereafter; `Sec 16(2)` 2nd proviso requires supplier payment within **180 days** (not applicable to RCM); `Sec 17(5)` defines blocked credits.
7. **CBIC Notification No. 10/2023–Central Tax (10 May 2023, eff. 1 Aug 2023)**: Mandatory e-invoicing (IRN + signed QR via IRP) when AATO `> ₹5 Cr` in any FY since 2017–18.
8. **CGST Rules, 2017 — Rule 138**: E-way bill required before goods movement when consignment value `> ₹50,000` (inter-state uniform; state-specific thresholds possible for intra-state).

### 3.2 Statutory Requirement vs. Internal Design Decision

| Area | Statutory Requirement (CBIC/GST) | Internal Design Decision in 3D-1 |
| :--- | :--- | :--- |
| Invoice numbering | Rule 46(b): `<= 16` chars, `[A-Z0-9-/]`, consecutive, unique per FY | `{prefix:<=4}-{fy_short:4}-{seq:06d}` (e.g. `INV-2627-000001` = 15 chars), allocated **only at `/issue`** inside same ACID tx; void numbers retained |
| HSN / SAC | Rule 46(g) + Notif 78/2020: 4 digits (`<= ₹5 Cr` B2B), 6 digits (`> ₹5 Cr` B2B & B2C) | Validate `hsn_sac_code` length at `/issue` when `gst_registered=true` using `annual_turnover_over_5cr` and `is_b2b` |
| PoS & Intra/Inter-State | IGST Sec 10 (goods) & Sec 12 (services); Supplier state vs PoS state | Auto-derive default `place_of_supply_state_code` from shipping address (`good`) or billing/account state (`service`), allow explicit authorized override with `place_of_supply_rule` code recorded |
| Rounding | Sec 170: nearest whole rupee (`>= 0.50` up) | Configurable per org (`'none'` default for USD/EUR; `'rupee_nearest'` recommended for INR GST orgs) posted explicitly to `4950`/`5950` |
| Per-line vs per-invoice tax | Statute requires tax totals & rate-wise breakup; does not mandate one rounding granularity | Per-line `ROUND_HALF_UP` to `0.01` (header = exact sum of lines) for zero line↔header↔GL drift |
| Credit / Debit Notes | Sec 34 + Rule 53(1A): `<= 16` chars, orig inv # & date, Nov 30 limit | Separate `CN-`/`DN-` series; snapshot orig inv # & date; set `sec_34_time_limit_exceeded` flag & audit warning (Decision #7) |
| Tax-inclusive pricing | Allowed commercially provided taxable value & tax shown separately | Supported via `price_mode='inclusive'` (back-calculating taxable value with zero 1-paise drift) |
| Reverse Charge (`RCM`) | Sec 9(3)/9(4): recipient pays tax via cash ledger | Flag `reverse_charge` stored on invoice header (no output tax added to AR); full AP RCM self-billing & cash-ledger ITC deferred to **3D-2** |
| Input Tax Credit (`ITC`) | Sec 16/17 (incl. 180-day rule & Sec 17(5) blocked credits) | Asset accounts `1451–1453` seeded in 3D-1 template; full AP ITC eligibility/reversal tracking deferred to **3D-2** |

### 3.3 Explicitly Deferred GST Features (& Schema Room Left)
- **E-Invoicing (IRP `IRN`, Ack No, Ack Date, Signed QR JWT):** Deferred. Nullable columns `einvoice_irn`, `einvoice_ack_no`, `einvoice_ack_at`, `einvoice_signed_qr`, `einvoice_status` already reserved on `ar_invoices`.
- **E-Way Bill (`Rule 138`):** Deferred. Nullable `eway_bill_number`, `eway_bill_valid_until` already reserved.
- **GSTR-1 / GSTR-2B / GSTR-3B Return Filing & JSON Export:** Deferred (3D-1 snapshots all fields needed later: GSTIN, PoS, HSN/SAC, taxable value, CGST/SGST/IGST, B2B flag, RCM flag, CN/DN original invoice refs).
- **TDS / TCS Withholding Taxes:** Deferred beyond Phase 3D-1.
- **GST Compensation Cess, UTGST label (Union Territory), Composition Scheme (`Bill of Supply`), Exports / SEZ zero-rated with LUT & IGST refund:** Deferred beyond 3D-1.

---

## 4. COGS & Revenue Recognition Analysis (Verified Against Codebase)

**Inspected Codebase State:**
- `SalesOrder.fulfillment_status` currently allows ONLY `('pending', 'ready_for_reservation', 'cancelled')` ([`sales/models.py`](../../backend/app/modules/sales/models.py#L712)).
- `confirm_order()` only **reserves** stock (`inv_stock_balances.reserved_qty += qty`; `on_hand_qty` is **unchanged**!).
- `StockMovementType.RESERVATION_FULFILL` and `ReservationStatus.FULFILLED` exist in `inv_stock_ledger` / `inv_stock_reservations` `CHECK` constraints, **but no delivery/dispatch service writes them yet**.

**Statutory & Accounting Principle:**
Under accrual accounting, **issuing an AR invoice alone must NOT automatically deduct physical inventory or imply physical delivery** (customers are frequently billed in advance, in milestones, or after dispatch).

**Decision Recommendation (Decision #2 — Blocking):**
- **Do NOT trigger COGS or stock deduction from `ar_invoices/issue` in 3D-1.**
- Instead, introduce automated COGS (`Dr 5100 Cost of Goods Sold / Cr 1300 Inventory`, using 3B's `wac_unit_cost`) inside a dedicated **Physical Fulfillment / Delivery Note (`DN`)** flow (either a compact **`3D-1b`** or right after **3D-3 / Phase 4 WMS**) that:
  1. Consumes active `inv_stock_reservations`, writes `inv_stock_ledger` (`movement_type='reservation_fulfill'`, `quantity_delta < 0`, `unit_cost = wac_unit_cost`), decrements `on_hand_qty` & `reserved_qty`, and marks reservation `status='fulfilled'`.
  2. Calls `require_valid_inventory_cost(wac_status, wac_unit_cost, cost_currency)` (Phase 3C Decision #8 — **fail-closed `409 incomplete_inventory_valuation`**, never posting `0.00`!).
  3. Posts `Dr 5100 COGS / Cr 1300 Inventory` via `post_system_journal_entry(source_module='inventory', source_type='delivery_note', source_id=..., source_event='dispatched')`.
- **How Stock-Ledger Value Ties to GL `1300 Inventory`:**
  - `stock_subledger_value = SUM(on_hand_qty * wac_unit_cost)` across all `wac_status='valid'` balances in `gl_functional_currency` (plus explicit warning count for any `'incomplete'` rows).
  - Once `3D-2` (GRN → `1300 Inventory` / `2150 GRNI`) and Fulfillment/COGS (`1300` → `5100 COGS`) are live, `1300 Inventory` reconciles against `stock_subledger_value` (with any difference explained solely by manual GL entries or unvalued historical stock).

---

## 5. Verification & Test Matrix (3D-1)

| Layer | Mandatory Acceptance Coverage |
| :--- | :--- |
| **Backend Unit & Math** | Tax-exclusive & tax-inclusive `ROUND_HALF_UP` math (awkward decimals, zero 1-paise drift on CGST+SGST split); intra-state vs inter-state PoS (`Sec 10` goods & `Sec 12` services); CGST `Sec 170` round-off (`.49 -> 0`, `.50 -> +1.00`, balanced Dr/Cr); HSN 4 vs 6 digit enforcement (`Notif 78/2020`); `Sec 34` Nov 30 Credit Note warning flag; overflow bounds (`422`); currency mismatch vs `gl_functional_currency` (`409`); **column-length fit unit test** checking every generated `invoice_number`/`note_number` (`<= 16` chars, `[A-Z0-9/-]`), `audit.action` (`<= 100`), `idempotency.scope` (`<= 64`), `source_type`/`source_event` (`<= 48`) |
| **API Contract Tests** | **Real FastAPI payload ↔ TypeScript AST contract tests** (preventing 3A-style Jest mock drift!): verify every 3D-1 endpoint in `docs/api/openapi.json` matches `frontend/types/finance.ts` & `frontend/services/finance.ts` including nested lines, snapshots, decimals-as-strings, and reconciliation aggregates |
| **Live PostgreSQL (`app_runtime`, `FORCE RLS`)** | Migration `0018` `upgrade -> downgrade -> upgrade` (`db_migrator`, empty DB) + fail-closed `CHECK (false)` downgrade abort on populated DB; `FORCE RLS` fail-closed (no-context `0` rows); cross-tenant composite FKs (`ForeignKeyViolation`); `ar_invoices`/`ar_invoice_lines`/`ar_credit_debit_notes` immutability triggers (`UPDATE`/`DELETE` blocked on `issued`/`void`); **concurrent invoice-from-order races** (2 requests billing full SO -> `[200, 409]`, zero over-invoicing); **concurrent FY numbering** (no duplicate/skipped numbers under parallel `/issue`; rollback leaves **zero gaps**); double-post GL `duplicate_source_posting` protection; `backfill_ar_3d1.py --catalog-only` & `--all-orgs` idempotency |
| **Accounting Arithmetic (Manual Tie-Out)** | Full multi-invoice scenario checked against hand calculations: intra-state `18%` exclusive + inter-state `12%` inclusive + `Sec 170` round-off + partial invoicing + Credit Note + Void -> verify Trial Balance balanced, P&L revenue/contra-revenue, BS `1200 AR` == `ar-control` subledger (`variance = 0.00`), and voided invoice retains number while netting GL to `0.00` |
| **Frontend Jest & Chromium QA** | `AR_3D1_PERMISSIONS` gating (default non-Admin roles denied; custom `Billing Clerk` / `Viewer` subsets), draft vs issued immutability, `BigInt` tax preview parity, SoD `403`, `409` reload reset, `Idempotency-Key` double-click guard, org-switch cache clear, `AppShell` scroll check, Light/Dark `1920/1440/1280/390 px` zero overflow |

---

## 6. Numbered Decisions Required (Blocking Items Marked), Risks & Deferrals

### 6.1 Decisions Needed Before `3D-1` Implementation

| # | Decision | Recommended Default | Blocks `3D-1`? |
| :---: | :--- | :--- | :---: |
| **1** | **Partial invoicing & multiple invoices per Sales Order** | **Yes** — support partial/multi-invoice via `ar_invoice_lines.sales_order_line_id` + `invoicing_status = 'partially_invoiced'` (`CHECK` extension in `0018`) with row-locked over-invoicing guard. | **YES (Blocking)** |
| **2** | **COGS & physical inventory deduction timing** | **Decouple from invoice creation** — do NOT deduct stock or post COGS on `ar_invoices/issue`; defer automated COGS to a dedicated Delivery Note / Fulfillment flow (`3D-1b` or Phase 4 WMS) using 3B WAC + fail-closed `'incomplete'` check. | **YES (Blocking)** |
| **3** | **Non-GL-functional-currency invoices** | **Reject (`409 currency_mismatch_functional_gl`)** — zero silent FX conversion; matches 3C Decision #7. Multi-currency FX deferred beyond Phase 3. | **YES (Blocking)** |
| **4** | **Per-line vs per-invoice tax rounding + Sec 170 round-off** | **Per-line `ROUND_HALF_UP` to `0.01`** (header = exact sum of lines) + optional org-level `invoice_rounding_mode = 'rupee_nearest'` (default `'rupee_nearest'` recommended for INR GST orgs, `'none'` for USD/EUR) posted to `4950`/`5950`. | **YES (Blocking)** |
| **5** | **Tax-inclusive vs tax-exclusive pricing** | Support **both** per-invoice (`price_mode = 'exclusive'` default, `'inclusive'` supported with back-calculated taxable amount & zero 1-paise drift). | **YES (Blocking)** |
| **6** | **Document numbering format (CGST Rule 46(b))** | `{prefix:<=4}-{fy_short:4}-{seq:06d}` (e.g. `INV-2627-000001` = 15 chars, `CN-2627-000001` = 14 chars; Jan–Dec FY uses `2626` or `2026` — strictly `<= 16` chars, allocated **only at `/issue`**, void numbers retained). | **YES (Blocking)** |
| **7** | **Credit Note GL account & Sec 34 Nov 30 limit** | Post taxable credit note reversal to **`4300 Sales Discounts & Returns`** (contra-revenue); allow issuing after Nov 30 with **`sec_34_time_limit_exceeded=true`** warning + audit flag (do not silently block commercial refunds). | **YES (Blocking)** |
| **8** | **Void invoice posting date** | Void posts reversing JE on **`void_date`** (must be open/soft-closed period) so historical closed-period reports stay immutable (matches 3C Correction A). | **YES (Blocking)** |
| **9** | **Default AR role grants (`AR_3D1_PERMISSIONS`)** | **Zero default grants** for `Sales Manager`, `Sales Rep`, `Read-Only`, and `Member` (Admin only; custom roles for Billing/Accounting), consistent with 3C Decision #12. *(Alternative: grant `Sales Manager` `finance:taxes:read` only.)* | **YES (Blocking)** |
| **10** | **SoD default for invoice issuance** | `allow_self_issue_invoice = false` (creator != issuer unless Org Admin explicitly enables and audits toggle), consistent with 3B/3C. | Recommended (confirm) |
| **11** | **Branch-level GSTIN & multi-state registration** | Include nullable `gstin`/`state_code` on `branches` so multi-state Indian businesses can issue from distinct state GSTINs immediately without a later migration. | Recommended (confirm) |
| **12** | **Outward invoice PDF / email delivery** | Defer branded PDF rendering and automated invoice emailing to a follow-up after 3D-1 core accounting QA. | Non-blocking |

### 6.2 Key Technical Risks
1. **Cross-module deadlocks (`sales` ↔ `ar` ↔ `finance`):** Mitigated by the strict acyclic lock order in §2.8 (`sales_orders` → `ar_invoices` → `fin_fiscal_*` → `fin_accounts` → `fin_journal_*` → sequences last) plus live PostgreSQL race tests.
2. **Gapless numbering contention under high concurrency:** Mitigated by allocating `ar_number_sequences` **last** right before commit, minimizing lock hold time to sub-millisecond inside `/issue`.
3. **Subledger ↔ GL drift from manual JEs on `1200`:** Mitigated by `GET /finance/reconciliation/ar-control` explicitly separating `source_module='ar'` from manual JEs, surfacing exact variance immediately.
4. **Statutory GST compliance evolution:** Rates, HSN thresholds, and e-invoicing limits change by CBIC notification. *Mitigation:* Rate catalog is data-driven with `effective_from`/`effective_to`, and compliance features (`IRN`, `EWB`, `GSTR`, `TDS/TCS`) are explicitly deferred and flagged rather than claimed compliant.
5. **Migration rollback safety:** Never downgrade populated environments; `downgrade()` uses global `CHECK (false)` guards (Correction H) so any populated tenant aborts safely before dropping objects.

### 6.3 Explicitly Deferred Items (Summary)
- **3D-2:** AP Bills, 3-way match, GRNI (`2150`) clearing, PPV, RCM self-billing, ITC (`Sec 16/17`) eligibility & 180-day tracking, supplier Debit/Credit Notes.
- **3D-3:** Customer/supplier payments, multi-doc allocations, advances, AR/AP aging reports, CSV bank statement import & bank reconciliation.
- **Separate Track:** Physical Delivery Notes / Fulfillment dispatch & automated WAC COGS GL posting (`Dr 5100 / Cr 1300`).
- **Compliance / Beyond 3D:** E-invoicing (`IRN`/QR), E-Way Bill (`Rule 138`), GSTR-1/2B/3B filing, TDS/TCS, Compensation Cess, Composition/Export/SEZ LUT, multi-currency FX conversion & revaluation, and automated PDF/email dispatch.
