# Phase 3 — Sub-Phase 3D-2 Implementation Plan: AP, Supplier Bills, 3-Way Matching & Procurement/Inventory-to-GL Integration

> **Status:** **`3D-2a` backend DONE** at `36f1e77` (with Amendments **A1–A9** & Additional Safeguards below, plus GRNI/RTS Option 1 correction `d2c0bae` / `110f9ae`). **Frontend and live QA DONE** at `d3fbd20` ([CI run 51120478930](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/51120478930), all three jobs passed; [Phase 3D-2a Live QA Report](../qa/phase3d2a-live-qa-report.md), committed at `8f9520f` / [CI run 51126708587](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/51126708587)). **`3D-2b` DONE (live Chromium QA PASS at `c9dcafb`)** — backend `9302f5a` [CI run 51760971077](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/51760971077), read-contract hardening `15ef126` [CI run 51765588812](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/51765588812) (**22 total AP endpoints**), frontend F1–F10 `c3ee912`–`3e7514f` [CI run 51768181195](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/51768181195), QA defect fixes `c9dcafb` [CI run 51787317817](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/51787317817), [Phase 3D-2b Live QA Report](../qa/phase3d2b-live-qa-report.md); migration `20261222_0020_ap_bills_matching`, **Decisions #4–#12**, **Mandatory Amendments B1–B10**, and **GRNI/RTS Option 1**. **Payments, bank reconciliation, Delivery/COGS, and `3D-3` are NOT started.** Requires qualified CA review and completion of Delivery/COGS before real business adoption.
>
> **Approved `3D-2b` Decisions & Mandatory Amendments B1–B10 (22 December 2026):**
> - **#4 / #9 / #11:** Dedicated `5650 blocked_itc_expense` (expense treatment for supported scenarios only; inventory/capitalization requires CA review). `2341`–`2343` reserved in COA template/backfill, **NO RCM posting in this release** — reject all RCM requests explicitly (`422 unsupported_rcm_scenario`).
> - **#5 / B2:** Separate supplier invoice identity FY (`supplier_invoice_fy_code`, `NOT NULL`, derived from `organization_settings.fiscal_year_start_month` + `supplier_invoice_date`) from GL posting `fiscal_year_id` (derived from `posting_date`). Normalize via `upper(collapse_ws(btrim(raw)))`. Unique partial index on `(tenant_id, supplier_id, normalized_supplier_invoice_number, supplier_invoice_fy_code) WHERE status <> 'void' AND deleted_at IS NULL` prevents `NULL != NULL` draft duplicates including concurrent drafts, updates, and cross-period posting. Equivalent rule on `ap_credit_debit_notes`.
> - **#6 / B7:** Price variance tolerance defaults to `0.00%`; permission-gated audited override (`finance:ap_bills:override_match`); overbilling cannot be overridden. Compare **effective tax-exclusive unit price after discounts** (not raw unit price); handle zero-cost PO lines without division by zero; invalidate mismatch approval on relevant draft changes.
> - **#10:** One optional PO per bill; multiple posted GRNs allowed from that PO.
> - **#12:** Manual `2100 AP` control journals allowed (mirroring AR `1200`), separated under `manual_or_other` in AP reconciliation. `1300`/`1310`/`2150` remain blocked per `3D-2a` `A7`.
> - **B1 (Buyer-Perspective AP Note Semantics):** Supplier Bill **increases** `2100 AP` (`Cr 2100`). **AP Debit Note (`debit_note`, `DNAP-`)** **decreases** `2100 AP` (`Dr 2100`). **AP Credit Note (`credit_note`, `CNAP-`)** **increases** `2100 AP` (`Cr 2100`). Historical subledger balance = `posted_bills + posted_credit_notes - posted_debit_notes`. Both directions and voids use exact stored amounts and agree across bill, note, GL journal, and reconciliation.
> - **B3 / B4 & Approved `3D-2a` GRNI/RTS Prerequisite Correction (Option 1):**
>   - Additive nullable columns in `20261222_0020_ap_bills_matching` (`proc_goods_receipt_lines.grni_credit_amount`, `proc_goods_receipt_reversal_lines.{grni_qty_reversed, legacy_qty_reversed, billed_qty_returned, grni_debit_amount, legacy_adj_debit_amount}`), populated on `INSERT` (never `UPDATE`, preserving append-only privileges). Inactive Inventory GL orgs remain unchanged.
>   - Deterministic fallback (`return_attribution='auto'`): allocate RTS to **unseeded (`legacy_unposted`) qty first** (`Dr 5600`), then **`opening_seeded` qty** (`Dr 2150` at frozen `seeded_amount`/`seeded_unit_cost`), then **`already_billed` qty** (`Dr 2150`, awaiting linked AP Debit Note settlement — never treated as unseeded stock). Explicit `return_attribution` (`auto | unseeded | opening_seeded | already_billed`) also supported.
>   - Cumulative rounded allocation across **both** partial billing and partial returns clears exact recorded `grni_credit_amount` / `seeded_amount` (e.g., `3.3333 + 3.3333 + 3.3334 = 10.0000`). Voids reverse exact **stored** amounts without recalculating.
>   - Historical GRNs/RTS lacking metadata reconcile reconstructed amounts against actual posted journals; unexplained residuals halt unsafe billing/settlement (`409 historical_grni_reconciliation_mismatch`) without rewriting append-only rows or auto-posting corrective journals.
> - **B5:** Distinguish returned billed quantities (`billed_qty_returned`) from pending supplier-credit settlement (`SUM(billed_qty_returned) - SUM(posted debit_note_line.quantity)`); prevent duplicate settlement of `grn_reversal_line_id` and over-crediting. Price-only notes never restore billable stock.
> - **B6:** Standalone bills covering pre-cutover/legacy goods require explicit classification (`standalone_classification` + audited justification); never debit controlled `1300`/`1310`/`2150` accounts.
> - **B8:** Extend `assert_journal_mutable_by_generic_endpoint()` to `JournalSourceModule.AP` (`ap_bill`, `ap_credit_note`, `ap_debit_note`). Exact RBAC, SoD (`ap_allow_self_issue_bill=false`), fiscal-period checks, immutability, RLS, and idempotency on all endpoints.
> - **B9:** Add `ap_permissions` check to `/api/v1/health/ready`. Deployment order: `alembic upgrade head` → `backfill_ap_3d2b --catalog-only` → `backfill_ap_3d2b --all-orgs` (or `--tenant-id <uuid>`). Report COA collisions without overwriting.
> - **B10:** Verify every DB and discovery connection target **before** opening a connection; never fall back to dev config.
> - **`3D-2b` Deployment Order:**
>   1. `alembic upgrade head` (applies `20261222_0020_ap_bills_matching` as `db_migrator`)
>   2. `python -m app.scripts.backfill_ap_3d2b --catalog-only` (upserts `AP_3D2B_PERMISSIONS`)
>   3. `python -m app.scripts.backfill_ap_3d2b --all-orgs` *(or `--tenant-id <uuid>`)* (grants Admin permissions, creates `5650` and reserved `2341`–`2343`, reports collisions)
>
> **Approved Decisions (22 December 2026):**
> - **Split `3D-2a` / `3D-2b`** (Decisions 4, 5, 6, 9, 10 deferred to `3D-2b`).
> - **GRNI (`2150`)** accounting; fail closed on incomplete/uninitialized WAC; separate **`1310 Inventory in Transit`** account; new **`TRANSFER_CANCEL_IN`** movement type (leaving historical `inv_stock_ledger` rows unchanged); **`5600 Inventory Adjustment Expense`** promoted to `is_system=true` via backfill.
>
> **Mandatory Amendments for `3D-2a` (Override Plan Body Where Different):**
> - **A1:** Activation posts the **difference** between target value and current GL balance of `1300`, `1310`, and `2150`, offset to `3300`. Preview shows `current`, `target`, and `delta`.
> - **A2:** Activation locks `organization_settings FOR UPDATE`. **Every** stock-changing path takes `FOR SHARE` on `organization_settings` before reading `inventory_gl_enabled`.
> - **A3:** `cutover_date` MUST equal today's date in `organization_settings.timezone` (default `UTC`, no past/future dates).
> - **A4:** Block activation on negative balances, `allow_negative_stock=true`, incomplete/uninitialized WAC with nonzero qty, non-functional-currency stock/transfers/open GRNs, or in-transit lines without valid cost. While `inventory_gl_enabled=true`, negative stock cannot be enabled or created.
> - **A5:** Inventory journal amount = `round2(qty_after * wac_after) - round2(qty_before * wac_before)` per `(warehouse, product)`. Store `value_delta`, `gl_posting_date`, `journal_entry_id`, and `is_post_cutover` on each post-cutover ledger row. Post residual rounding differences against GRNI/in-transit to `4950`/`5950` (RTS commercial vs valuation difference to `5150`). As-of reconciliation uses stored opening snapshots + stored ledger `value_delta`. Skip zero-amount journals.
> - **A6:** Pre-cutover GRNs are never assumed unpaid. Activation explicitly lists `opening_seeded` GRN lines with `(grn_line_id, quantity, unit_cost)`; all other posted pre-cutover GRN lines are frozen as `legacy_unposted` in `inv_gl_opening_grn_lines` for `3D-2b`.
> - **A7:** System journals from stock/GRN/RTS/cutover movements cannot be reversed, edited, or deleted through generic journal endpoints. Generic manual journal posting to controlled `1300`, `1310`, and `2150` accounts is blocked while `inventory_gl_enabled=true`.
> - **A8:** Migration `20261222_0019_inventory_gl_cutover` contains **only `3D-2a` items** (`1310`, `5150`, inventory/GRNI/PPV/opening settings, opening snapshots, ledger valuation fields, `transfer_cancel_in`). AP/ITC/RCM accounts and `ap_allow_self_issue_bill` move to `0020` (`3D-2b`).
> - **A9:** Activation is one-way in `2a`, atomic, and idempotent (`Idempotency-Key` replay returns the stored response even after `inventory_gl_enabled=true`). Preview is always recalculated under the activation lock; future-dated posted/reversed journals touching `1300`/`1310`/`2150` block activation (`409`).
> - **Adoption Gate:** `inventory_gl_enabled` remains opt-in (`false` default). Real business adoption remains blocked until **Delivery/COGS** and **qualified CA review** are completed.
>
> **Recorded Deviation & `3D-2b` Dependency (22 December 2026):**
> - **Manual Journal Block (Deviation from Original Plan):** While `inventory_gl_enabled=true`, generic `manual`, `opening_balance`, and reversal journal entries targeting controlled accounts (`1300 Inventory`, `1310 Inventory in Transit`, `2150 GRNI`) are blocked (`409 controlled_account_manual_posting_blocked`) to preserve subledger-to-GL tie-out. Inactive organizations (`inventory_gl_enabled=false`) remain completely unaffected.
> - **`opening_seeded` GRNI (`2150`) Clearing:** Because AP vendor bills are deferred to **`3D-2b`**, `opening_seeded` `2150 GRNI` balances frozen during `3D-2a` cutover **cannot be cleared via AP bills (nor manually) until `3D-2b` ships** (only post-cutover RTS against `opening_seeded` lines reduces `2150`).
> - **`3D-2a` Deployment Order:**
>   1. `alembic upgrade head` (applies `20261222_0019_inventory_gl_cutover` as `db_migrator`)
>   2. `python -m app.scripts.backfill_inventory_gl_3d2a --catalog-only` (upserts `finance:inventory_gl:read/manage`)
>   3. `python -m app.scripts.backfill_inventory_gl_3d2a --all-orgs` *(or `--tenant-id <uuid>`)* (grants Admin permissions, creates `1310`/`5150`, promotes `5600` to `is_system=true`)
>
> **Baseline (22 December 2026):** `8f9520f` on `main` (runtime `d3fbd20` green in [CI run 51120478930](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/51120478930); QA closure docs `8f9520f` green in [CI run 51126708587](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/51126708587)).
>
> **Real Alembic Head (`verified in code`):** **`20261222_0020`** (`backend/migrations/versions/20261222_0020_ap_bills_matching.py`).
>
> **Phase 3D-1 & 3D-2a QA Acceptance (`from docs`):** [Phase 3D-1 Live QA Report](../qa/phase3d1-live-qa-report.md) — **PASS**; [Phase 3D-2a Live QA Report](../qa/phase3d2a-live-qa-report.md) — **PASS** (zero unresolved engineering blockers; qualified CA review and Delivery/COGS gates remain required before real business adoption).
>
> **Statutory Warning:** All GST/ITC/RCM/TDS/rounding rules in this plan require **qualified Chartered Accountant (CA) review and sign-off before production use**. No GST rates are hard-coded or auto-seeded.
>
> **Non-Negotiable Constraints:** Never edit existing migrations (`0001`–`0019`) or existing RLS policies. Preserve `bs-demo` Docker images, volumes, and synthetic data. Never touch `business_suite`, `business_suite_qa`, or `.env` during planning.

---

## 0. Evidence Summary & Claim Labels (Requirement F)

Every factual claim in this plan carries one of three labels: **`verified in code`**, **`from docs`**, or **`assumption`**.

### 0.1 Verified System GL Accounts (`backend/app/modules/finance/coa_template.py`, `verified in code`)

| Code | Name | Type | `account_subtype` (Stable Identity) | `is_system` | Status for 3D-2 |
| :--- | :--- | :--- | :--- | :---: | :--- |
| `1300` | Inventory | `asset` | `inventory` | `true` | **Exists** |
| `1450` | Input GST Credit (group) | `asset` | `input_gst_group` | `true` | **Exists** (`is_group=true`) |
| `1451` | Input CGST | `asset` | `input_cgst` | `true` | **Exists** |
| `1452` | Input SGST | `asset` | `input_sgst` | `true` | **Exists** |
| `1453` | Input IGST | `asset` | `input_igst` | `true` | **Exists** |
| `2100` | Accounts Payable | `liability` | `accounts_payable` | `true` | **Exists** |
| `2150` | Goods Received Not Invoiced (GRNI) | `liability` | `grni` | `true` | **Exists** |
| `3300` | Opening Balance Equity | `equity` | `opening_balance_equity` | `true` | **Exists** |
| `4950` | Round-Off Income | `revenue` | `round_off_income` | `true` | **Exists** |
| `5100` | Cost of Goods Sold | `expense` | `cogs` | `true` | **Exists** |
| `5600` | Inventory Adjustment Expense | `expense` | `inventory_adjustment` | `true` | **Shipped in `3D-2a`** (promoted to `is_system=true` via `backfill_inventory_gl_3d2a.py`) |
| `5950` | Round-Off Expense | `expense` | `round_off_expense` | `true` | **Exists** |
| `1310` | Inventory in Transit | `asset` | `inventory_in_transit` | `true` | **Shipped in `3D-2a`** (`coa_template.py`, `backfill_inventory_gl_3d2a.py`) |
| `5150` | Purchase Price Variance (PPV) | `expense` | `purchase_price_variance` | `true` | **Shipped in `3D-2a`** (`coa_template.py`, `backfill_inventory_gl_3d2a.py`) |
| *New `5650`* | Ineligible / Blocked ITC Expense | `expense` | `blocked_itc_expense` | `true` | **Missing — add in `3D-2b`** (`backfill_ap_3d2b.py`, `Sec 17(5)` blocked ITC) |
| *New `2341/2342/2343`* | RCM Output CGST/SGST/IGST Payable | `liability` | `rcm_output_cgst`/`sgst`/`igst` | `true` | **Missing — add in `3D-2b`** (Decision #4; `2340` currently unused) |

### 0.2 Verified Existing Code Hooks & Post-`3D-2a` Reality

- **`FinTaxRate` input GST fields (`backend/app/modules/ar/models.py:150-248`, `verified in code`):** `input_cgst_account_id`, `input_sgst_account_id`, `input_igst_account_id`, and `is_reverse_charge_eligible` already exist and are wired in `ar/schemas.py` and `ar/tax_rates_service.py`.
- **`post_system_journal_entry` (`backend/app/modules/finance/posting_service.py:529-720`, `verified in code`):** Already permits `JournalSourceModule.INVENTORY`, `PROCUREMENT`, and `AP`, enforces duplicate protection via partial unique index `uq_fin_journal_entries_source_posting` (`tenant_id, source_module, source_type, source_id, source_event`), and supports `PartnerType.SUPPLIER` on `fin_journal_lines` (`finance/models.py:99-103`).
- **`3D-2a` Inventory-to-GL implementation (`backend/app/modules/inventory_gl/`, `verified in code`):**
  - `20261222_0019_inventory_gl_cutover` added `inv_gl_opening_snapshots`, `inv_gl_in_transit_snapshots`, and **`inv_gl_opening_grn_lines`** (frozen `status IN ('opening_seeded','legacy_unposted')`, `seeded_qty`, `seeded_unit_cost`, `seeded_amount`, `currency`, `journal_entry_id`), plus `value_delta`/`gl_posting_date`/`journal_entry_id`/`is_post_cutover` on `inv_stock_ledger`, `journal_entry_id` on `proc_goods_receipts`/`proc_goods_receipt_reversals`, `pre_cutover_gl_status` on `proc_goods_receipts`, 3 JE FK columns on `inv_stock_transfers` (`dispatch_journal_entry_id`, `receive_journal_entry_id`, `cancel_journal_entry_id`), and `transfer_cancel_in` movement type.
  - `organization_settings` now enforces `(inventory_gl_enabled = false) OR (allow_negative_stock = false)` and `(inventory_gl_enabled = false) OR (inventory_gl_cutover_date IS NOT NULL AND inventory_gl_cutover_at IS NOT NULL)`.
  - **`A7` controlled-account guard (`inventory_gl/posting.py:194-237`):** Blocks `manual`, `opening_balance`, and generic reversal JEs touching `1300`/`1310`/`2150` while `inventory_gl_enabled=true`; does **not** block `JournalSourceModule.AP` system postings. `assert_journal_mutable_by_generic_endpoint()` currently guards `INVENTORY`/`PROCUREMENT` only — **`3D-2b` must extend it to guard `JournalSourceModule.AP` (`ap_bill`, `ap_credit_note`, `ap_debit_note`).**
- **Generic mutating & audit-writing route commit test (`backend/tests/test_router_commits_generic.py`, `verified in code`):** Now exists and recursively traverses FastAPI `_IncludedRouter` wrappers across all **259** `/api/v1/*` routes (`_NON_COMMITTING_ALLOWLIST = {}`), including all 14 `GET` export routes and `GET /api/v1/finance/reconciliation/ar-control`. New `3D-2b` routes will be verified automatically by it.
- **`ProcSupplier` tax/state columns (`backend/app/modules/procurement/models.py:169-173`, `verified in code`):** `currency`, `tax_id` (`String(64)`), `tax_registration_type`, and `state_code` (`String(16)`) already exist on `proc_suppliers`. `3D-2b` validates `tax_id` via `ar/gst.py:validate_gstin()` and `state_code` via `validate_indian_state_code()` when posting B2B GST bills.

---

## E. Recommended Phasing: Split into `3D-2a` and `3D-2b`

Splitting Phase 3D-2 into two independently shippable sub-phases mirrors the Phase 3C / 3D-1 pattern and eliminates coupling risk between live stock-ledger accounting and vendor billing/GST:

| Sub-Phase | Migration | Scope | Dependencies |
| :--- | :--- | :--- | :--- |
| **`3D-2a` (First)** | `20261222_0019_inventory_gl_cutover` | Per-org Inventory-to-GL activation (`inventory_gl_enabled`, `inventory_gl_cutover_date`, `inventory_gl_cutover_at`), missing COA accounts (`1310`, `5150`, `5650` + optional RCM subtypes), org settings system-account overrides, GL posting on ALL stock/GRN/RTS paths (§A & §B), opening-stock valuation cutover workflow (§C), stock-to-`1300` as-of tie-out endpoint (incl. in-transit) | 3A, 3B, 3C (`verified in code`) |
| **`3D-2b` (Second)** | `20261222_0020_ap_bills_matching` | `ap_number_sequences`, `ap_bills`, `ap_bill_lines`, `ap_credit_debit_notes`, `ap_credit_debit_note_lines`, PO/GRN/Bill 3-way matching (§3), standalone bills, partial billing, purchase GST/ITC/RCM (§6), AP debit/credit notes linked to RTS, AP control reconciliation (`2100`) & GRNI reconciliation (`2150`), RBAC/CSV/backfill/UI | **`3D-2a`**, 3D-1 (`fin_tax_rates`, `ar/gst.py`), 3B, 3C |

**Recommendation:** **Approve split `3D-2a` → `3D-2b`.** `3D-2a` is strictly smaller, establishes clean `1300`/`1310`/`2150` balances with zero double-posting, unblocks delivery/COGS planning afterward, and guarantees `3D-2b` builds on reconciled GRNI balances. *(Phase `3D-3` Payments/Allocations/Bank Reconciliation remains separate and unstarted.)*

---

## 1. Scope & Roadmap Boundaries

- **In Scope (`3D-2a`):** Inventory-to-GL posting for receipts, RTS, adjustments, opening balances, and two-step transfers (incl. in-transit & cancel-in-transit); per-org cutover & opening valuation tool; stock-to-`1300` (+ `1310`) as-of reconciliation.
- **In Scope (`3D-2b`):** Supplier bills (`BILL-2627-000001`), PO/GRN-linked billing, standalone bills (expense/service/asset), partial billing across multiple bills/GRNs, 3-way match (`PO` ↔ `GRN` ↔ `Bill`), supplier credit/debit adjustments (`DNAP-`/`CNAP-`) linked to bills and 3B `RTS`, purchase GST/ITC/RCM snapshots, AP control (`2100`) & GRNI (`2150`) as-of reconciliations, formula-safe CSV exports, RBAC/audit/backfill, and R1/R2 UI.
- **Explicitly Deferred to `3D-3`:** Supplier payments, payment allocations, vendor advances/prepayments, AP aging reports (`0–30/31–60/61–90/90+`), and bank reconciliation (`from docs`).
- **Explicitly Deferred Beyond `3D-2`:** Physical Delivery Notes & automated COGS posting (`Dr 5100 / Cr 1300`), multi-currency FX/revaluation, GSTR-2B auto-import/reconciliation, TDS/TCS deductions, GST Cess, import-of-goods (ICEGATE/BoE), composition-dealer RCM, and e-way bill/IRP APIs (`from docs`).

---

## A. Complete Inventory-to-GL Coverage (`verified in code`)

Exhaustive audit via `git grep -n "apply_stock_movement\|\.on_hand_qty" backend/app/` found **6 production call sites** (plus `seed_demo.py:528` synthetic seed):

| Code Path & File | `movement_type` / `reference_type` | Post-Cutover GL Journal (`source_module='inventory'` or `'procurement'`) | Pre-Cutover Org Behavior |
| :--- | :--- | :--- | :--- |
| `stock_service.py:537` (`create_stock_adjustment`) | `opening_balance` / `opening` | `Dr 1300 Inventory / Cr 3300 Opening Balance Equity` (costed qty × unit_cost; **blocked `409` if uncosted after cutover**) | Unchanged (no GL) |
| `stock_service.py:537` (`create_stock_adjustment`) | `adjustment_in` / `adjustment` | `Dr 1300 Inventory / Cr 5600 Inventory Adjustment` (uses provided `unit_cost`, or current valid `wac_unit_cost`; **blocked `409` if uncosted/incomplete**) | Unchanged |
| `stock_service.py:537` (`create_stock_adjustment`) | `adjustment_out` / `adjustment` | `Dr 5600 Inventory Adjustment / Cr 1300 Inventory` (at current valid `wac_unit_cost`; **blocked `409` if `wac_status='incomplete'`**) | Unchanged |
| `transfers_service.py:496` (`dispatch_transfer`) | `transfer_out` / `transfer` | `Dr 1310 Inventory in Transit / Cr 1300 Inventory` (at `ln.unit_cost` snapshot; **blocked `409` if `wac_status='incomplete'`**) | Unchanged |
| `transfers_service.py:614` (`receive_transfer`) | `transfer_in` / `transfer` | `Dr 1300 Inventory / Cr 1310 Inventory in Transit` (at exact `ln.unit_cost` snapshot) | Unchanged |
| `transfers_service.py:715` (`cancel_transfer`, `was_in_transit`) | **`adjustment_in` / `transfer`** *(existing quirk!)* | Match on `reference_type == 'transfer'`: `Dr 1300 Inventory / Cr 1310 Inventory in Transit` (reverses dispatch, **NOT** `5600`!). *Recommended follow-up: add `TRANSFER_CANCEL_IN` enum value in `3D-2a`.* | Unchanged |
| `receipts_service.py:991` (`post_goods_receipt`) | `receipt` / `goods_receipt` | `Dr 1300 Inventory / Cr 2150 GRNI` (at PO effective cost; `partner_type='supplier'`, `partner_id`) | Unchanged |
| `receipts_service.py:1206` (`reverse_goods_receipt`) | `return_to_supplier` / `grn_reversal` | `Dr 2150 GRNI` (commercial cost) `± 5150 PPV` / `Cr 1300 Inventory` (WAC valuation); see §D Examples 4–6 | Unchanged |
| `reservations_service.py` | *(none)* | **None needed** — modifies `reserved_qty` only, never `on_hand_qty` or WAC (`verified in code`) | Unchanged |
| Sales dispatch / manual issue | `RESERVATION_FULFILL` | **Not implemented anywhere** (`verified in code`: enum exists at `inventory/models.py:54`, zero callers). Delivery/COGS scheduled after `3D-2a`. | N/A |

### As-Of Stock-to-GL Tie-Out (`GET /api/v1/finance/reconciliation/inventory-control?as_of_date=YYYY-MM-DD`)

- **On-hand valued stock (`stock_value_on_hand`):** `SUM(ledger.quantity_delta × valuation_unit_cost)` grouped per `(warehouse_id, product_id)` up to `as_of_date` (or from `inv_stock_balances` when `as_of_date == today`, matching `inv_stock_ledger` replay — **`1300`**).
  - *Constraint:* If any positive balance has `wac_status = 'incomplete'` on or after cutover, the endpoint MUST return `valuation_complete = false` and list incomplete `(warehouse_id, product_id)` pairs (**never** treat incomplete WAC as `0.00`).
- **In-transit stock (`in_transit_value`):** `SUM(ln.quantity × ln.unit_cost)` for transfers with `dispatched_at::date <= as_of_date` and (`received_at IS NULL` or `received_at::date > as_of_date`) and (`cancelled_at IS NULL` or `cancelled_at::date > as_of_date`) — ties to **`1310 Inventory in Transit`**.
- **Combined tie-out:** `variance_on_hand = stock_value_on_hand - gl_1300_balance` and `variance_in_transit = in_transit_value - gl_1310_balance`; split GL into `inventory_procurement_posted` vs `manual_or_other`.

---

## B. Changes to Existing Receiving (`receipts_service.py`, `verified in code`)

Current `post_goods_receipt()` and `reverse_goods_receipt()` perform **zero GL writes**. Under `3D-2a`, behavior is strictly gated per organization:

- **Per-org activation fields on `organization_settings`:**
  - `inventory_gl_enabled BOOLEAN NOT NULL DEFAULT false`
  - `inventory_gl_cutover_date DATE NULL` (first accounting date eligible for automatic stock/GRN/RTS GL posting)
  - `inventory_gl_cutover_at TIMESTAMPTZ NULL` (audit timestamp when activated)
  - `ap_allow_self_issue_bill BOOLEAN NOT NULL DEFAULT false` *(3D-2b SoD default)*
  - Optional stable system-account ID overrides (matching A19 pattern in `ar/common.py`): `inventory_account_id`, `inventory_in_transit_account_id`, `inventory_adjustment_account_id`, `ap_control_account_id`, `grni_account_id`, `ppv_account_id`, `blocked_itc_account_id`, `rcm_output_cgst_account_id`, `rcm_output_sgst_account_id`, `rcm_output_igst_account_id`.
- **Organizations with `inventory_gl_enabled = false`:** **100% unchanged** — receiving, RTS, adjustments, and transfers continue working without requiring GL initialization or fiscal periods.
- **Organizations with `inventory_gl_enabled = true` (atomic single transaction — stock + JE commit or roll back together):**
  1. **Missing/invalid/inactive/group GL account (`1300`, `1310`, `2150`, `5150`, `5600`):** Reject **`409 invalid_account_mapping`**; stock is NOT modified.
  2. **Closed or missing fiscal period for `received_date` / `occurred_at::date`:** Reuse `check_period_postable`: `hard_closed` → **`409 period_closed`**; `soft_closed` → requires `finance:periods:post_closed` + `closed_period_override_reason` (`422`/`409`); missing period → **`409 fiscal_period_not_found`**.
  3. **Incomplete WAC (`wac_status = 'incomplete'`):**
     - **Inbound GRN:** Existing `compute_next_wac_state()` preserves `incomplete` without inventing cost (`stock_service.py:199`). After cutover, reject **`409 incomplete_wac_blocked`** until the balance is valued/cleared via cutover opening balance (never blend cost into an unknown balance).
     - **Outbound RTS / adjustment_out / transfer_out:** Reject **`409 incomplete_wac_blocked`** (cannot credit `1300` without valid valuation).
  4. **PO currency ≠ `gl_functional_currency`:** Reject GRN posting **`409 currency_mismatch_functional_gl`** (no silent FX conversion, matching 3C Decision #7 & 3D-1 Decision #3).
  5. **Posting date before cutover (`received_date < inventory_gl_cutover_date`):** Reject **`409 date_before_inventory_cutover`** (prevent backdating unposted pre-cutover movements into live GL periods).
  6. **Transactional atomicity:** `apply_stock_movement()` + `post_system_journal_entry()` run in the **same PostgreSQL transaction**. Any error rolls back `inv_stock_balances`, `inv_stock_ledger`, `proc_goods_receipts`, `proc_purchase_order_lines`, `fin_journal_entries`, and `fin_number_sequences` together.

---

## C. Existing Data & Cutover Strategy (Pre-Cutover POs, GRNs & RTS)

Existing organizations may hold posted GRNs, unbilled GRNs, in-transit transfers, and `wac_status='incomplete'` balances created **without GL postings**.

1. **Pre-Cutover Readiness Report (`GET /api/v1/finance/inventory-gl/cutover-preview`):** Lists all positive stock balances with `wac_status='incomplete'` (must be `0` before activation unless explicitly written off/valued), all `in_transit` transfers, all open pre-cutover unbilled GRNs (qty received − returned − billed), and any foreign-currency open POs.
2. **One-Time Opening Balance Cutover (`POST /api/v1/finance/inventory-gl/activate`):**
   - Requires `gl_initialized_at IS NOT NULL`, `inventory_gl_enabled = false`, zero `incomplete` balances (fail-closed `409 incomplete_wac_exists`), and an explicit `cutover_date` inside an open fiscal period.
   - Posts **one** balanced cutover opening JE (or validates an already-posted manual opening JE referencing `3300 Opening Balance Equity`):
     - `Dr 1300 Inventory` = `total_valued_on_hand`
     - `Dr 1310 Inventory in Transit` = `total_in_transit_value`
     - `Cr 2150 GRNI` = `total_pre_cutover_unbilled_grn_value` *(if any pre-cutover GRNs remain unbilled and flagged `grni_opened=true`)*
     - `Cr 3300 Opening Balance Equity` = residual (`1300 + 1310 - 2150`)
   - Sets `inventory_gl_cutover_date = cutover_date`, `inventory_gl_enabled = true`, and stamps **`is_pre_cutover = true`** / **`gl_opening_seeded`** metadata on existing `proc_goods_receipts` & `inv_stock_transfers` (`migration` adds nullable `journal_entry_id UUID NULL` and `pre_cutover_gl_status VARCHAR(24) NULL` — `'none' | 'opening_seeded' | 'legacy_unposted'`).
3. **Billing Pre-Cutover GRNs After Cutover (`3D-2b`):**
   - If the pre-cutover GRN was included in the opening `2150 GRNI` balance (`pre_cutover_gl_status = 'opening_seeded'`), billing clears `Dr 2150 GRNI` normally (no double-counting!).
   - If the pre-cutover GRN was **excluded** from opening `2150` (`legacy_unposted` — e.g., already expensed/paid externally prior to cutover), billing MUST block with **`409 pre_cutover_grn_requires_standalone_bill`** unless the user explicitly marks it externally cleared (audited admin action), preventing debiting an empty `2150` balance!
4. **Reversing (RTS) Pre-Cutover GRNs After Cutover:**
   - If `pre_cutover_gl_status = 'opening_seeded'`: RTS posts `Dr 2150 / Cr 1300` (± `5150 PPV`) normally because both `1300` and `2150` carry the opening balance.
   - If `pre_cutover_gl_status = 'legacy_unposted'`: RTS deducts stock and posts `Dr 5600 Inventory Adjustment (or 3300) / Cr 1300` (with explicit audited reason) — **never** debits `2150 GRNI` without an opening balance!
5. **Delivery & COGS Dependency:** Future Delivery Notes (`DN`) and automated COGS (`Dr 5100 COGS / Cr 1300 Inventory`) depend strictly on `inventory_gl_enabled = true` and `wac_status = 'valid'` established here. No COGS posting is built in `3D-2`.

---

## 2. Data Model (Two New Migrations Only)

All new tenant-scoped tables follow [Tenant-Safe Schema Pattern](../tenant-safe-schema-pattern.md): `tenant_id UUID NOT NULL FK organizations(id) ON DELETE CASCADE`, `UNIQUE (tenant_id, id)`, composite tenant-bound FKs, `ENABLE` + `FORCE ROW LEVEL SECURITY`, `REVOKE TRUNCATE` from `app_runtime`, and fail-closed `CHECK (false)` downgrade guards.

### 2.1 Migration `20261222_0019_inventory_gl_cutover` (`3D-2a` — **Shipped & Verified**)
- Added on `organization_settings`: `inventory_gl_enabled`, `inventory_gl_cutover_date`, `inventory_gl_cutover_at`, `inventory_account_id`, `inventory_in_transit_account_id`, `inventory_adjustment_account_id`, `grni_account_id`, `ppv_account_id`, `opening_balance_equity_account_id` (A8: strictly `3D-2a` items only).
- Added GL linkage columns on `proc_goods_receipts` (`journal_entry_id`, `pre_cutover_gl_status`), `proc_goods_receipt_reversals` (`journal_entry_id`), `inv_stock_ledger` (`value_delta`, `gl_posting_date`, `journal_entry_id`, `is_post_cutover`, plus `transfer_cancel_in` movement type), and `inv_stock_transfers` (`dispatch_journal_entry_id`, `receive_journal_entry_id`, `cancel_journal_entry_id`).
- Created immutable append-only snapshot tables (with `FORCE RLS`, composite tenant FKs, and mutation-blocking triggers): `inv_gl_opening_snapshots`, `inv_gl_in_transit_snapshots`, and `inv_gl_opening_grn_lines`.

### 2.2 Migration `20261222_0020_ap_bills_matching` (`3D-2b` — **Implemented**)
0. **Additive columns on `organization_settings` (deferred from `0019` per A8):**
   - `ap_allow_self_issue_bill BOOLEAN NOT NULL DEFAULT false` *(SoD default; audited toggle matching 3B/3C/3D-1)*
   - `ap_price_variance_tolerance_pct NUMERIC(5,2) NOT NULL DEFAULT 0.00` (`CHECK >= 0 AND <= 100`)
   - `ap_control_account_id UUID NULL`, `blocked_itc_account_id UUID NULL`, `rcm_output_cgst_account_id UUID NULL`, `rcm_output_sgst_account_id UUID NULL`, `rcm_output_igst_account_id UUID NULL` (all composite tenant FKs -> `fin_accounts(tenant_id, id) ON DELETE RESTRICT`).
1. **`ap_number_sequences`:** `(tenant_id, doc_type, series_prefix, fiscal_year_id)` unique; `doc_type IN ('bill', 'credit_note', 'debit_note')`; `fy_short_code` (`4` chars); `last_number` (`1..999999`); `last_posted_date`. Formats `BILL-2627-000001`, `CNAP-2627-000001`, `DNAP-2627-000001`.
2. **`ap_bills`:**
   - Internal `bill_number VARCHAR(20) NULL` (`NULL` while `draft`, allocated **LAST at `/post`** inside the same tx; unique partial index `(tenant_id, bill_number) WHERE bill_number IS NOT NULL`).
   - `supplier_invoice_number VARCHAR(64) NOT NULL` (trimmed, non-empty `CHECK (btrim(supplier_invoice_number) <> '')`) + `supplier_invoice_date DATE NOT NULL` + `posting_date DATE NOT NULL` + `due_date DATE NOT NULL` (`>= supplier_invoice_date`).
   - **Duplicate supplier invoice detection (B2 — separate identity FY from GL posting FY, zero `NULL != NULL` gap):**
     - `normalized_supplier_invoice_number VARCHAR(64) NOT NULL` = `upper(collapse_ws(btrim(supplier_invoice_number)))` (`CHECK` enforced).
     - `supplier_invoice_fy_code VARCHAR(16) NOT NULL` derived deterministically from `organization_settings.fiscal_year_start_month` + `supplier_invoice_date` (e.g., `FY2026-27` or `FY2026`), independent of GL posting `fiscal_year_id` (and independent of whether a `fin_fiscal_years` row is open yet!). `supplier_invoice_fy_id UUID NULL` FK stored alongside when a matching `fin_fiscal_years` row exists.
     - Single partial unique index `uq_ap_bills_dup_supplier_inv_fy`: `(tenant_id, supplier_id, normalized_supplier_invoice_number, supplier_invoice_fy_code) WHERE status <> 'void' AND deleted_at IS NULL` (catches concurrent drafts, draft updates, and cross-period posting atomically; `IntegrityError` → `409 duplicate_supplier_invoice`).
     - Equivalent `normalized_supplier_note_number` + `supplier_note_fy_code` + partial unique index `uq_ap_cd_notes_dup_supplier_note_fy` on `ap_credit_debit_notes`.
   - Links: `supplier_id`, `purchase_order_id NULL`, `branch_id NULL`, `fiscal_year_id NULL`, `fiscal_period_id NULL`, `journal_entry_id NULL`, `reversal_journal_entry_id NULL`.
   - Status: `'draft' | 'pending_approval' | 'posted' | 'void'` (`CHECK` constrained; immutable trigger `prevent_ap_bill_mutation` mirrors 3D-1 `prevent_ar_invoice_mutation`).
   - Tax/GST: `currency CHAR(3)`, `supply_type` (`'intra_state' | 'inter_state' | 'non_gst'`), `price_mode` (`'exclusive' | 'inclusive'`), `reverse_charge BOOLEAN`, `place_of_supply_state_code`, `place_of_supply_rule`, `place_of_supply_override_reason`, `supplier_name_snapshot`, `supplier_gstin_snapshot`, `supplier_state_code_snapshot`, `supplier_tax_reg_type_snapshot`.
   - Totals (`NUMERIC(18, 2)`): `taxable_subtotal`, `discount_total`, `cgst_total`, `sgst_total`, `igst_total`, `tax_total`, `eligible_itc_total`, `ineligible_itc_total`, `rcm_tax_total`, `ppv_total`, `round_off_amount` (`-0.49..+0.50`), `grand_total` (`> 0` to post), `amount_paid` (always `0.00` in `3D-2b`; updated only in `3D-3`, `CHECK (amount_paid >= 0 AND amount_paid <= grand_total)`).
   - Matching state: `match_status` (`'not_applicable' | 'matched' | 'mismatch_pending_override' | 'override_approved'`), `match_override_reason`, `match_override_by_membership_id`, `match_override_at`.
   - Lifecycle: `creator_membership_id`, `posted_at`, `posted_by_membership_id`, `void_date`, `voided_at`, `voided_by_membership_id`, `void_reason`, `closed_period_override_reason`, `version`.
3. **`ap_bill_lines`:** `bill_id`, `line_number` (`1..200`), `po_line_id NULL`, `grn_line_id NULL`, `product_id NULL`, `debit_account_id` (composite FK -> `fin_accounts`: `2150 GRNI` for GRN-linked goods, non-controlled expense/asset account for standalone/service lines — **reject `1300`/`1310` always and reject `2150` on standalone lines!**), `tax_rate_id NULL`, `hsn_sac_code_snapshot`, `quantity NUMERIC(18,4)`, `unit_price NUMERIC(18,4)`, `discount_pct NUMERIC(5,2)`, `line_gross`, `discount_amount`, `taxable_amount`, `grni_amount` (PO effective cost × qty, or `seeded_unit_cost × qty` for `opening_seeded` pre-cutover lines), `ppv_amount` (`taxable_amount - grni_amount`), `itc_eligibility` (`'eligible' | 'ineligible' | 'not_applicable'`), `cgst_rate_pct_snapshot`, `sgst_rate_pct_snapshot`, `igst_rate_pct_snapshot`, `cgst_amount`, `sgst_amount`, `igst_amount`, `tax_amount`, `line_total`. Parent-lock immutability trigger (`prevent_ap_bill_line_mutation`).
4. **`ap_credit_debit_notes` & `ap_credit_debit_note_lines`:** Mirror 3D-1 `ar_credit_debit_notes` with `note_type IN ('credit_note', 'debit_note')`, `original_bill_id` (composite FK -> `ap_bills`), `original_bill_line_id` (composite FK -> `ap_bill_lines`), optional `grn_reversal_line_id NULL` (composite FK -> `proc_goods_receipt_reversal_lines`), `supplier_note_number` (duplicate-guarded with the same two partial unique indexes for non-NULL & NULL `fiscal_year_id`!), `reason_code` (`'purchase_return' | 'price_correction' | 'short_supply' | 'tax_correction' | 'additional_charge' | 'other'`), cumulative credit cap checks under row locks, and `prevent_ap_cd_note_mutation` / `prevent_ap_cd_note_line_mutation` triggers.

```mermaid
erDiagram
    proc_suppliers ||--o{ ap_bills : bills
    proc_purchase_orders ||--o{ ap_bills : optional_po
    proc_goods_receipt_lines ||--o{ ap_bill_lines : matches_qty
    fin_journal_entries ||--o| proc_goods_receipts : posts_grni
    fin_journal_entries ||--o| ap_bills : posts_ap
    ap_bills ||--|{ ap_bill_lines : contains
    ap_bills ||--o{ ap_credit_debit_notes : adjusted_by
    proc_goods_receipt_reversal_lines ||--o{ ap_credit_debit_note_lines : settles_rts
```

---

## 3. Three-Way Matching Rules (`3D-2b`)

- **Quantity basis (`PO` ↔ `GRN` net received ↔ `Bill`):**
  - `net_received_qty(grn_line) = grn_line.quantity_received - grn_line.returned_qty` (computed under `proc_goods_receipt_lines FOR UPDATE`).
  - `already_billed_qty(grn_line) = SUM(ap_bill_lines.quantity)` across `posted` (non-void) bills.
  - **Overbilling guard (hard block, NO override):** `already_billed_qty + bill_line.quantity > net_received_qty` → **`409 over_billing_blocked`**.
- **Over-receipt tolerance:** Already enforced at GRN posting (`proc_purchase_order_lines.over_receipt_tolerance_pct`, `verified in code` at `receipts_service.py:372`). Billing matches against actual posted net GRN quantity (within PO tolerance), never above it.
- **Price matching (`PO effective unit_cost` vs `Bill unit_price`):**
  - `price_variance_pct = abs(bill_unit_price - po_effective_cost) / po_effective_cost * 100`.
  - Org-configurable tolerance (`ap_price_variance_tolerance_pct`, schema default **`0.00%`** — exact match). Within tolerance: auto `matched`, variance posts to `5150 PPV`. Exceeding tolerance: `mismatch_pending_override`, blocks `/post` unless an authorized user with `finance:ap_bills:override_match` explicitly approves with mandatory `match_override_reason` (audited).
- **Edge cases & `3D-2a` Cutover Integration (`verified in code`):**
  - **Partial receipts / partial bills / multiple GRNs per bill:** Supported — one bill can match lines across multiple posted GRNs of the same supplier and same optional PO (Decision #10).
  - **`opening_seeded` pre-cutover GRN lines (`inv_gl_opening_grn_lines`):**
    - `3D-2a` allows partial-quantity seeding (`seeded_qty <= net_received_qty`, `inventory_gl/service.py:580`).
    - Maximum GRNI-clearing billable qty = `max(0, min(net_received_qty, seeded_qty) - already_billed_qty)` where `net_received_qty` deducts any post-cutover RTS (`returned_qty`).
    - GRNI-clearing amount = `round2(qty_billed * seeded_unit_cost)` (uses **frozen `seeded_unit_cost`**, not mutable PO cost or GRN cost); `(bill_taxable - grni_cleared)` posts to `5150 PPV`.
    - Any unseeded remainder (`net_received_qty - seeded_qty`) is treated as `legacy_unposted` and blocked from debiting `2150 GRNI`.
  - **`legacy_unposted` pre-cutover GRN lines:** Blocked from GRNI-clearing bills (`409 legacy_unposted_grn_blocked`) so `2150 GRNI` is never debited without an opening balance. Must be recorded as a standalone expense/service bill (debiting a non-controlled expense/asset account, never `1300`/`1310`/`2150`).
  - **Inactive Inventory GL organizations (`inventory_gl_enabled = false`):**
    - Because GRN posting did **not** credit `2150 GRNI`, **GRN-linked bills debiting `2150 GRNI` are blocked (`409 inventory_gl_not_enabled_for_grn_bill`)**.
    - **Standalone bills** (expense, service, fixed asset debiting non-controlled accounts) and **2-way PO service-line bills** work normally once `gl_initialized_at IS NOT NULL`.
  - **Service lines (`product_type = 'service'`):** 2-way match (`PO` ↔ `Bill`, no GRN required; `already_billed_qty <= po_line.quantity`; debits expense account directly, never `2150 GRNI`).
  - **Cancelled POs:** Blocked from new PO-linked bills (`409 po_cancelled`).
  - **Reversed GRNs (RTS):** Subtracted from `net_received_qty`. Concurrent RTS vs billing serializes on `proc_goods_receipt_lines FOR UPDATE` (strictly one wins if qty collides).
  - **Note on `opening_seeded` RTS cost variance:** `receipts_service.py:1380-1384` debits `2150` at `qty_ret * grn_line.unit_cost` on RTS; `grni-control` reconciliation explicitly surfaces any residual when `seeded_unit_cost != grn_line.unit_cost` (rare manual cutover override).

---

## 4. Procurement-to-GL Posting & Hand-Calculated Balanced Journals (Requirement D)

**Core Rule:** Posting a supplier bill **NEVER** modifies `inv_stock_balances.on_hand_qty` or `wac_unit_cost` — inventory quantities and WAC change **only** on physical stock movements (GRN, RTS, adjustments, transfers).

**Comparison — GRNI vs Bill-Only Inventory Recognition:**

| Dimension | GRNI (`2150`) — **Recommended** | Bill-Only Inventory Recognition |
| :--- | :--- | :--- |
| Cut-off accuracy (month-end) | Accrues liability as soon as goods arrive | Understates inventory & liabilities if bill arrives next month |
| Matches existing 3B/3C design | `2150 GRNI` (`account_subtype="grni"`) already seeded (`verified in code`) | Leaves `2150` unused; breaks stock-to-`1300` tie-out between GRN and bill |
| Price variance handling | Cleanly isolated in `5150 PPV` without rewriting WAC | Forces retroactive WAC edits if goods were already sold |

**Hand-Calculated Balanced Journal Examples (INR, `ROUND_HALF_UP`, zero variance — verified via Python `Decimal`):**

*Approved accounting assumptions:* (a) Perpetual GRNI (`2150`) is credited at GRN posting and cleared at supplier billing; (b) inventory quantities and WAC change only on physical movements, never on bill posting; (c) bill vs GRNI differences post to `5150 PPV`; (d) domestic eligible ITC debits `1451/1452/1453`, ineligible ITC debits `5650` pending CA capitalization review; (e) functional currency only (`gl_functional_currency`); (f) all GST/ITC/RCM/rounding treatments require qualified CA sign-off before production use.

1. **Full Billing — GRN Posted (`10` units @ `100.00` PO effective cost) + Full Bill (`10` @ `100.00`, 18% intra-state GST excl, eligible ITC):**
   - *1a (GRN — `3D-2a`):* `Dr 1300 Inventory` `1,000.00` | `Cr 2150 GRNI` `1,000.00` *(balanced: `1,000.00`)*
   - *1b (Bill — `3D-2b`):* `Dr 2150 GRNI` `1,000.00`, `Dr 1451 Input CGST` `90.00`, `Dr 1452 Input SGST` `90.00` | `Cr 2100 AP` `1,180.00` *(balanced: `1,180.00`; GRNI = `0.00`)*
2. **Partial Bill (`6` of `10` @ `100.00`, intra-state GST 18% excl, eligible ITC):**
   - `Dr 2150 GRNI` `600.00`, `Dr 1451 Input CGST` `54.00`, `Dr 1452 Input SGST` `54.00` | `Cr 2100 AP` `708.00` *(balanced: `708.00`; remaining GRNI = `400.00`)*
3. **Price Variance After Partial Consumption (Unfavorable PPV):** `10` received @ `100.00` (`GRNI=1,000.00`); `6` already consumed @ `100.00` (`4` left in `1300`). Bill arrives for all `10` @ **`110.00`** (+18% intra GST = `198.00`):
   - `Dr 2150 GRNI` `1,000.00`, `Dr 5150 PPV` `100.00`, `Dr 1451 Input CGST` `99.00`, `Dr 1452 Input SGST` `99.00` | `Cr 2100 AP` `1,298.00` *(balanced: `1,298.00`; WAC/COGS untouched)*
   - *3b (Favorable PPV + Inter-state IGST):* Remaining `4` of `10` @ `100.00` billed at **`95.00`** (`380.00` + 18% IGST `68.40`): `Dr 2150 GRNI` `400.00`, `Dr 1453 Input IGST` `68.40` | `Cr 2100 AP` `448.40`, `Cr 5150 PPV` `20.00` *(balanced: `468.40`)*
4. **Purchase GST — Tax-Inclusive Pricing (`1,180.00` gross incl. 18% intra GST):**
   - `taxable = round2(1180 / 1.18) = 1,000.00`, `tax = 180.00` (`CGST 90.00`, `SGST 90.00`):
   - `Dr 2150 GRNI` `1,000.00`, `Dr 1451 Input CGST` `90.00`, `Dr 1452 Input SGST` `90.00` | `Cr 2100 AP` `1,180.00` *(balanced: `1,180.00`; zero 1-paise drift)*
5. **RTS Before Billing (`2` units, commercial = WAC = `100.00`):**
   - `Dr 2150 GRNI` `200.00` | `Cr 1300 Inventory` `200.00` *(balanced: `200.00`; billable qty drops `10 -> 8`)*
6. **RTS After Billing (`2` units @ `100.00` + 18% intra GST):**
   - *6a (RTS stock exit — `3D-2a`):* `Dr 2150 GRNI` `200.00` | `Cr 1300 Inventory` `200.00` *(balanced: `200.00`)*
   - *6b (Linked AP Debit Note — `3D-2b`):* `Dr 2100 AP` `236.00` | `Cr 2150 GRNI` `200.00`, `Cr 1451 Input CGST` `18.00`, `Cr 1452 Input SGST` `18.00` *(balanced: `236.00`; nets `2150 GRNI` back to `0.00`)*
7. **RTS Where Commercial Cost ≠ WAC Valuation:** Batch 1 `10 @ 100.00` + Batch 2 `10 @ 120.00` → `20 @ WAC 110.00` (`1300 = 2,200.00`). Return `2` from Batch 1 (commercial `100.00`, WAC `110.00`):
   - `Dr 2150 GRNI` `200.00`, `Dr 5150 PPV` `20.00` | `Cr 1300 Inventory` `220.00` *(balanced: `220.00`; remaining `1300 = 1,980.00 = 18 × 110.00` exact!)*
   - *(Inverse when WAC `90.00` < commercial `100.00`: `Dr 2150 200.00` | `Cr 1300 180.00`, `Cr 5150 20.00`; balanced `200.00`.)*
8. **Ineligible / Blocked ITC (`Sec 17(5)`, `1,000.00` expense + 18% intra GST):**
   - `Dr 5300 Expense` `1,000.00`, `Dr 5650 Ineligible/Blocked ITC` `180.00` | `Cr 2100 AP` `1,180.00` *(balanced: `1,180.00`; nothing posted to `1451`/`1452`)*
9. **Supported Domestic RCM (`Sec 9(3)`) — DEFERRED (`#4`/`#11`):** *Example retained for CA review reference only — **all RCM posting is rejected (`422 unsupported_rcm_scenario`) in `3D-2b` v1.*** (`2341`–`2343` are reserved in COA only.)
   - *(Future, post-CA sign-off):* `Dr 5900 Expense` `1,000.00`, `Dr 1451 Input CGST` `90.00`, `Dr 1452 Input SGST` `90.00` | `Cr 2100 AP` `1,000.00`, `Cr 2341 RCM Output CGST` `90.00`, `Cr 2342 RCM Output SGST` `90.00` *(balanced: `1,180.00`)*
10. **Rounding (`rupee_nearest`, `.50` up):** Taxable `100.42`, CGST `9.04`, SGST `9.04`, unrounded `118.50` → `119.00`:
    - `Dr 2150 GRNI` `100.42`, `Dr 1451` `9.04`, `Dr 1452` `9.04`, `Dr 5950 Round-Off Expense` `0.50` | `Cr 2100 AP` `119.00` *(balanced: `119.00`)*
11. **`opening_seeded` Pre-Cutover GRN with Seeded Cost ≠ Bill Price:** Pre-cutover GRN `10 @ 100.00`, `6` seeded at `98.00` (`seeded_amount = 588.00`), bill `6 @ 100.00` + 18% intra GST:
    - `Dr 2150 GRNI` `588.00`, `Dr 5150 PPV` `12.00`, `Dr 1451` `54.00`, `Dr 1452` `54.00` | `Cr 2100 AP` `708.00` *(balanced: `708.00`; clears `2150` by exact seeded amount)*
12. **`legacy_unposted` Pre-Cutover GRN RTS (`2 @ 100.00`, WAC `100.00` — `3D-2a`):**
    - `Dr 5600 Inventory Adjustment` `200.00` | `Cr 1300 Inventory` `200.00` *(balanced: `200.00`; never debits `2150`)*

---

## 5. Purchase GST, ITC & RCM Rules (`3D-2b`)

- Reuse `backend/app/modules/ar/gst.py` (`validate_gstin`, `validate_indian_state_code`, `validate_hsn_sac_code`, `resolve_place_of_supply`) and `backend/app/modules/ar/money.py` (`ROUND_HALF_UP`, `exclusive`/`inclusive`, Sec 170 `round_off_amount`).
- **Direction:** Supplier is the *supplying* party (`supplier_state_code_snapshot`), our org/branch is the *recipient* (Place of Supply determines `intra_state` CGST+SGST vs `inter_state` IGST).
- **ITC Eligibility (`itc_eligibility` per line):**
  - `'eligible'` → debits `1451/1452/1453` (`input_cgst_account_id` / `sgst` / `igst` on `fin_tax_rates`, fallback to `account_subtype`).
  - `'ineligible'` (e.g., `Sec 17(5)`) → debits `5650 blocked_itc_expense` (CA review gate for whether inventory/capital-good blocked ITC must capitalize instead).
  - `'not_applicable'` → zero-rated/exempt/non-GST lines (`rate_pct = 0`).
- **Reverse Charge (`reverse_charge = true`) — ALL RCM DEFERRED (`#4`/`#11`):**
  - **ALL `reverse_charge = true` bill/note creation and posting requests are rejected explicitly (`422 unsupported_rcm_scenario`)** until qualified CA review and an approved self-invoice/settlement/ITC lifecycle exist. COA accounts `2341`–`2343` are reserved (inactive for posting) only.
  - Specifically excluded / rejected (`409`/`422`):
    - Domestic `Sec 9(3)` registered-supplier RCM, `Sec 9(4)` unregistered-supplier RCM, and `Sec 31(3)(f)` self-invoice numbering.
    - **Import of services** under RCM (foreign currency / PoS outside India).
    - **Import of goods** (BoE/ICEGATE customs IGST) & **SEZ purchase LUT**.
    - **Composition supplier** charging tax or RCM (`tax_registration_type = 'composition'`).
    - **RCM combined with `ineligible` (`Sec 17(5)`) ITC**.
    - **TDS/TCS deductions, GST Cess, GSTR-2B matching, and positive-rate `non_gst`/`generic` tax.**

---

## 6. Financial Integrity & Historical Reconciliation

- **Bill lifecycle:** `draft` → (optional `pending_approval` on mismatch) → `posted` → `void`; `draft` soft-deletable. Posted bills immutable (`prevent_ap_bill_mutation` trigger).
- **Void:** Allowed **only** in original fiscal period (`void_date >= posting_date`), zero `amount_paid`, zero active AP notes; otherwise require AP Debit/Credit Note. Internal reversal is **not** statutory GST cancellation.
- **SoD:** `ap_allow_self_issue_bill = false` default (creator != poster → `403 segregation_of_duties_violation`); single-admin toggle audited like 3B/3C/3D-1.
- **Functional currency:** Bill `currency` must equal `gl_functional_currency` (`409 currency_mismatch_functional_gl`).
- **System accounts:** Always resolved via `organization_settings` UUID override first, then unique `account_subtype` — never editable `code` (`verified in code` pattern in `ar/common.py:118` and `inventory_gl/posting.py:124`).
- **System JE immutability:** Extend `assert_journal_mutable_by_generic_endpoint()` (`inventory_gl/posting.py:224`) to also block edit/delete/reversal of `JournalSourceModule.AP` system journals (`ap_bill`, `ap_credit_note`, `ap_debit_note`) through generic `/finance/journals/*` endpoints; corrections happen only via AP void or debit/credit notes.
- **Supplier Outstanding Balances (`GET /api/v1/finance/suppliers/{supplier_id}/outstanding` & list summary):** Derived as of `as_of_date` (**B1 buyer perspective:** `posted bills + posted credit_notes - posted debit_notes`, effective-date rule matching AR); `amount_paid` stays `0.00` until **`3D-3`** (payments, allocations, advances, aging, and bank reconciliation are explicitly deferred to `3D-3`).
- **Historical AP Control Reconciliation (`GET /api/v1/finance/reconciliation/ap-control?as_of_date=YYYY-MM-DD`):** Mirrors `ar/reconciliation_service.py`: effective-date rule (`posting_date <= as_of_date AND (voided_at IS NULL OR void_date > as_of_date)`), **`subledger_balance = bills + credit_notes - debit_notes`** (credit-normal `2100`: `debit_note` decreases AP, `credit_note` increases AP), splits GL `2100` into `ap_module_posted` vs `manual_or_other`, returns `variance` and `is_reconciled`.
- **GRNI Reconciliation (`GET /api/v1/finance/reconciliation/grni-control?as_of_date=YYYY-MM-DD`):** Compares unbilled remaining GRNI on `opening_seeded` lines (at `seeded_qty`/`seeded_unit_cost`) + post-cutover GRNs (at `grn_line.unit_cost`) minus post-cutover RTS and posted GRN-linked bills against GL `2150` balance, separating `procurement_ap_posted` vs `manual_or_other` (and flagging any `opening_seeded` RTS cost delta explicitly).

---

## 7. Security, RBAC, Backfills & Global Lock Order

- **Proposed Permissions (`AP_3D2_PERMISSIONS`, Organization Admin default only — matching 3C/3D-1 least privilege):**
  - `3D-2a`: `finance:inventory_gl:read`, `finance:inventory_gl:manage` (cutover preview/activation, inventory recon).
  - `3D-2b`: `finance:ap_bills:read`, `finance:ap_bills:create`, `finance:ap_bills:update`, `finance:ap_bills:post`, `finance:ap_bills:void`, `finance:ap_bills:override_match`, `finance:ap_bills:export`, `finance:ap_notes:read`, `finance:ap_notes:create`, `finance:ap_notes:update`, `finance:ap_notes:post`, `finance:ap_notes:void`, `finance:ap_reconciliation:read`.
- **Backfills:** `backfill_inventory_gl_3d2a.py` (shipped in `3D-2a`) and `backfill_ap_3d2b.py` (`--catalog-only`, `--tenant-id`, `--all-orgs`), enforcing `db_target_guard.py`, `set_tenant_context` per org, seeding `5650` + CA-approved `2341`–`2343`, and reporting COA code collisions cleanly. Never run inside migrations.
  - **`3D-2b` Deployment Order:** (1) `alembic upgrade head` (`20261222_0020_ap_bills_matching` as `db_migrator`), (2) `python -m app.scripts.backfill_ap_3d2b --catalog-only`, (3) `python -m app.scripts.backfill_ap_3d2b --all-orgs` *(or `--tenant-id <uuid>`)*.
- **Extended Global Acyclic Lock Order (extending 3A/3B/3C/3D-1):**
  1. RBAC & PO/supplier visibility pre-checks (plain `SELECT`).
  2. `begin_idempotency(...)` (replay reauthorizes RBAC/SoD).
  3. `organization_settings (FOR SHARE)`.
  4. `branches (FOR SHARE)` → `proc_suppliers (FOR SHARE)`.
  5. `proc_purchase_orders (FOR UPDATE)` → `proc_purchase_order_lines (ORDER BY id ASC FOR UPDATE)`.
  6. `proc_goods_receipts (FOR UPDATE)` → `proc_goods_receipt_lines (ORDER BY id ASC FOR UPDATE)` → `proc_goods_receipt_reversals (FOR UPDATE)`.
  7. `inv_warehouses (FOR SHARE)` → `sales_products (FOR SHARE)` → `inv_stock_balances (ORDER BY wh, prod FOR UPDATE)`.
  8. `fin_tax_rates (FOR SHARE, ORDER BY id ASC)`.
  9. `ap_bills (FOR UPDATE)` → `ap_bill_lines (ORDER BY id ASC FOR UPDATE)` → `ap_credit_debit_notes (FOR UPDATE)`.
  10. `fin_fiscal_years (FOR SHARE)` → `fin_fiscal_periods (FOR SHARE)`.
  11. `fin_accounts (ORDER BY id ASC FOR SHARE)`.
  12. `fin_journal_entries (FOR UPDATE)` → `fin_journal_lines (ORDER BY id ASC FOR UPDATE)`.
  13. Sequences **last**: `inv_number_sequences` / `proc_number_sequences` → `fin_number_sequences` → `ap_number_sequences`.
- Require `Idempotency-Key` on all POST/action mutations and `expected_version` on PATCH/post/void/override/cancel.

---

## 8. API & Frontend Plan

- **`3D-2a` Endpoints (`/api/v1/finance/...`):**
  - `GET /inventory-gl/cutover-preview`, `POST /inventory-gl/activate`
  - `GET /reconciliation/inventory-control?as_of_date=YYYY-MM-DD`
- **`3D-2b` Endpoints (`/api/v1/finance/...`):**
  - `GET/POST /bills`, `GET/PATCH/DELETE /bills/{id}`, `POST /bills/from-grn/{grn_id}`, `POST /bills/{id}/approve-override`, `POST /bills/{id}/post`, `POST /bills/{id}/void`, `GET /bills/export`
  - `GET/POST /ap-notes`, `GET/PATCH/DELETE /ap-notes/{id}`, `POST /ap-notes/{id}/post`, `POST /ap-notes/{id}/void`, `GET /ap-notes/export`
  - `GET /reconciliation/ap-control?as_of_date=YYYY-MM-DD`, `GET /reconciliation/grni-control?as_of_date=YYYY-MM-DD`, `GET /suppliers/{supplier_id}/outstanding?as_of_date=YYYY-MM-DD` *(read-only; `amount_paid` stays `0.00` until `3D-3`)*
- **Key Error Codes:** `incomplete_wac_blocked`, `incomplete_wac_exists`, `date_before_inventory_cutover`, `inventory_gl_not_enabled_for_grn_bill`, `legacy_unposted_grn_blocked`, `pre_cutover_grn_requires_standalone_bill`, `over_billing_blocked`, `match_tolerance_exceeded`, `duplicate_supplier_invoice`, `unsupported_rcm_scenario`, `currency_mismatch_functional_gl`, `segregation_of_duties_violation`, `period_closed`, `invalid_account_mapping`, `controlled_account_manual_posting_blocked`, `system_journal_immutable`, `bill_has_active_notes`, `void_outside_original_period`, `po_cancelled`.
- **Frontend (R1/R2 design system, `fetchAllPages` pagination for >100 accounts/suppliers, `BigInt` minor-unit math, tenant-scoped caches, OpenAPI/TS contract tests):**
  - `3D-2a`: Inventory-to-GL cutover card in `/settings/organizations` & `/finance/reconciliation` (Inventory `1300` + In-Transit `1310` tab).
  - `3D-2b`: `/finance/bills`, `/finance/bills/new`, `/finance/bills/[id]` (3-way match table, discrepancy badge, override modal, SoD post/void), `/finance/ap-notes`, `/finance/ap-notes/[id]`, AP & GRNI tabs on `/finance/reconciliation`, and `"Create bill draft"` / billed qty indicator on `/procurement/receipts/[id]` and `/procurement/suppliers/[id]`.

---

## 9. Test Plan

1. **Generic mutating & audit-writing route commit test (`backend/tests/test_router_commits_generic.py`, `verified in code`):** Already shipped in `3D-2a` (walks all `_IncludedRouter` wrappers, 259 routes, empty allow-list). Every new `3D-2b` mutating/export/reconciliation route MUST pass it (no silent rollback defects).
2. **Unit tests:** Every journal template in §4, PPV after partial consumption, RTS with commercial ≠ WAC, blocked ITC, RCM, Sec 170 rounding, GSTIN/HSN/PoS reuse, 3-way match tolerance, `ap_number_sequences` monotonicity & rollback.
3. **Live PostgreSQL (`app_runtime`, `NOBYPASSRLS`) & concurrency:** Cross-tenant isolation (`404`/empty), duplicate supplier invoice (`409`), concurrent GRN billing vs RTS race (`[200, 409]`), concurrent duplicate post (`[200, 409]`), forced rollback with zero gapless-number loss, migration `upgrade -> downgrade -> upgrade` (including fail-closed downgrade guards), and backfill 2-pass idempotency.
4. **Actual FastAPI response contracts & OpenAPI/TS parity:** Match `docs/api/openapi.json` enums, decimal strings, nested DTOs.
5. **Manual accounting tie-outs:** Partial receipt, partial bill, price variance after partial consumption, GST intra/inter + exclusive/inclusive, ineligible ITC, RCM, RTS before & after billing, RTS commercial ≠ WAC, stock-to-`1300`/`1310`, `2150 GRNI`, `2100 AP`, Trial Balance, P&L, Balance Sheet.
6. **Live Chromium QA (separate post-build pass):** Light/Dark × `1920/1440/1280/390 px`, `>=44 px` mobile controls, SoD flow, `>100` lookup pagination, duplicate-click idempotency, stale-version `409` reload, same-session org switch.

---

## 10. Open Decisions & Blockers (Recommended Defaults)

| # | Blocker? | Topic | Options | Recommended Default |
| :--- | :---: | :--- | :--- | :--- |
| **1** | **Yes** | Phasing split | Single `3D-2` vs **`3D-2a` + `3D-2b`** | **`3D-2a` (Inventory/GRN/Cutover to GL) → `3D-2b` (AP Bills/Matching/GST)** |
| **2** | **Yes** | GRNI vs Bill-only inventory | GRNI (`2150`) vs bill-only | **GRNI (`2150`)** — matches existing 3B/3C COA |
| **3** | **Yes** | Opening-stock & pre-cutover GRN cutover | Require zero `incomplete` WAC & opening `2150` JE vs allow unknown cost as zero | **Fail-closed (`409` if `incomplete` WAC exists); never treat unknown cost as `0.00`** |
| **4** | **Approved** | Purchase GST / ITC / RCM accounts | Dedicated `5650` & reserved `2341`–`2343`; **NO RCM posting in `3D-2b`** | **Approved** (`5650` active; `2341`–`2343` reserved only) |
| **5** | **Approved (B2)** | Supplier invoice uniqueness scope | Per `(tenant, supplier, normalized_number, supplier_invoice_fy_code)` | **Approved** (separate identity FY from GL posting FY; non-null before draft persistence) |
| **6** | **Approved** | Price variance & matching tolerances | `0.00%` default + permission-gated override; overbilling hard-blocked | **Approved** |
| **7** | Resolved (`3D-2a`) | In-transit transfer GL account | Separate **`1310 Inventory in Transit`** + `TRANSFER_CANCEL_IN` | **Done in `3D-2a` (`20261222_0019`)** |
| **8** | Resolved (`3D-2a`) | `5600 Inventory Adjustment` `is_system` flag | Mark `is_system=true` via backfill | **Done in `3D-2a` (`backfill_inventory_gl_3d2a.py`)** |
| **9** | **Approved** | Blocked ITC on inventory/capital goods | `5650` expense for supported scenarios only; inventory/cap requires CA review | **Approved** |
| **10** | **Approved** | Bill-to-PO cardinality | Single optional PO per bill (multiple GRNs allowed from that PO) | **Approved** |
| **11** | **Approved** | RCM posting in `3D-2b` v1 | Defer **ALL** RCM posting until CA review & settlement/ITC lifecycle | **Approved** (`422 unsupported_rcm_scenario`) |
| **12** | **Approved** | Manual JE posting to `2100 AP` control | Mirror AR `1200` (allow & surface in `manual_or_other`); keep `1300`/`1310`/`2150` blocked | **Approved** |
