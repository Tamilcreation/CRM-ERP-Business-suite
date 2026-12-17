# Phase 3B Live QA Report — Procurement Core & Inventory WAC Integration

**Date:** 17 December 2026  
**Verified baseline commit:** [`7236b5d`](https://github.com/Tamilcreation/CRM-ERP-Business-suite/commit/7236b5d) ([CI run 50104227353](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/50104227353) — all 3 jobs green)  
**Outcome:** **PASS — Phase 3B marked DONE**

---

## 1. QA Environment & Isolation

| Component | Configuration |
| --- | --- |
| PostgreSQL database | Existing isolated `business_suite_qa` (preserved after QA; never dropped) |
| Database roles | `qa_migrator` (schema/Alembic only) & `qa_runtime` (`NOBYPASSRLS`, verified `rolsuper=false`, `rolbypassrls=false`) |
| Redis | `redis://localhost:6379/15` (isolated QA DB index) |
| FastAPI backend | `backend/run_server.py` (`SelectorEventLoop`, `DEBUG=false`) on `http://127.0.0.1:8010` |
| Next.js frontend | Production `next build` (`38` routes) + `next start` on `http://127.0.0.1:3010` (`/dev/components` verified HTTP `404`) |
| SMTP capture | Loopback SMTP capture daemon on `127.0.0.1:1025` for real invitation-token onboarding |
| Headless browser | Chromium (`Chrome/160.0.8195.19`) via CDP with separate incognito `BrowserContext` per role (`0` `console.error`, `0` `pageerror`, `0` `>= 500` app responses) |
| `/api/v1/health/ready` | `database`, `redis`, `crm_report_permissions`, `sales_permissions`, `inventory_permissions`, and `procurement_permissions` all `ok` (`tenant_discovery` intentionally `unavailable` on scratch DB) |

> **Operational Disclosure (Early Migration Target):** The initial migration invocation before QA data creation only set `DATABASE_URL`, whereas `Settings.migration_database_url` resolves `MIGRATION_DATABASE_URL` / `POSTGRES_DB` from `.env`. That run executed forward-only `alembic upgrade head` (`20261214_0015 -> 20261215_0016`), `backfill_procurement_3b --catalog-only`, and idempotent `--all-orgs` against the `.env` target before any QA records existed. The oversight was caught immediately prior to seeding QA data, all 7 environment overrides (`POSTGRES_DB`, `APP_DB_USER`, `APP_DB_PASSWORD`, `MIGRATION_DB_USER`, `MIGRATION_DB_PASSWORD`, `DATABASE_URL`, `MIGRATION_DATABASE_URL`) were pinned to `business_suite_qa` (`task-1306`), and `qa_runtime`/`business_suite_qa` isolation was verified before continuing.

---

## 2. Migration & Backfill Verification on `business_suite_qa`

| Step | Observed Result on `business_suite_qa` |
| --- | --- |
| `alembic upgrade head` | Upgraded `20261214_0015 -> 20261215_0016 (head)` cleanly |
| `backfill_procurement_3b --catalog-only` | `permissions_added=25`, `organizations_processed=0`, `roles_created=0`, `grants_added=0` |
| `backfill_procurement_3b --all-orgs` (Pass 1) | `organizations_processed=29`, `grants_added=1740`, `wac_valid_initialized=30`, `wac_incomplete_marked=20` |
| `backfill_procurement_3b --all-orgs` (Pass 2, Idempotency) | All 6 counters `0` (`organizations_processed=29`, `grants_added=0`, `wac_valid_initialized=0`, `wac_incomplete_marked=0`) |

---

## 3. Defects Found & Fixed During Live QA (TDD)

| Commit | Symptom Found in Live QA | Root Cause | Fix & Verification |
| --- | --- | --- | --- |
| [`7236b5d`](https://github.com/Tamilcreation/CRM-ERP-Business-suite/commit/7236b5d) | `POST /api/v1/inventory/adjustments` returned HTTP `500` (`sqlalchemy.exc.MissingGreenlet`) when rendering `_to_balance_read(balance)` | Sub-millisecond calls across `ensure_and_lock_stock_balances` and `apply_stock_movement` yielded equal `datetime.now(UTC)` values, so `balance.updated_at` appeared clean in ORM memory while SQLAlchemy's `onupdate=func.now()` emitted `updated_at = now()` and expired `balance.updated_at` | Wrote failing regression test first in `backend/tests/test_inventory_3b_wac.py` (`test_post_adjustment_same_timestamp_does_not_expire_updated_at`), added `await session.refresh(balance, attribute_names=["updated_at"])` in `stock_service.py`, CI [50104227353](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/50104227353) green across all 3 jobs |

---

## 4. End-to-End API, RBAC, WAC & Concurrency Verification (`9/9` Passed)

Tested across **Org A** (`0757c580-e204-47ae-bf1a-197ed2f54ec1`, `USD`) and **Org B** (`54f8fa94-9047-46c3-a4a3-2d8d838534fb`, `EUR`) on `business_suite_qa`:

| Group | Verified Behavior | Result |
| --- | --- | --- |
| `org_defaults` | Fresh Org A defaults to `allow_self_approval_procurement=False` and `default_over_receipt_tolerance_pct=0.00` | PASS |
| `multi_tenant_setup` | Isolated Org A (`USD`), Org B (`EUR`), warehouses (`MAIN`, `EAST`), and 5 Org A role accounts (`Admin`, `Sales Manager`, `Sales Rep 1`, `Sales Rep 2`, `Read-Only`, `Member`) onboarded via real SMTP invites | PASS |
| `rbac_and_cross_org` | `Member` -> `403` on all procurement endpoints; `Read-Only` -> `403` on mutations & CSV exports; `Sales Rep 1` receives `404` on `Sales Rep 2` requisition `PR-2026-000001`; Org B admin receives `404` on Org A records | PASS |
| `wac_zero_to_valid` | First costed GRN (`GRN-2026-000001`) into zero stock (`RAW-ZERO`, qty `10.0000` @ `USD 18.5000`) -> `on_hand=10.0000`, `wac_unit_cost=18.5000`, `wac_status='valid'` | PASS |
| `wac_incomplete_and_drain` | Receipt into `'incomplete'` balance (`RAW-INC`, `+5.0000 @ USD 12.0000`) preserves `wac_status='incomplete'`; draining stock to `0.0000` resets `wac_unit_cost=None`, `wac_status='uninitialized'` | PASS |
| `wac_cross_currency_409` | Posting `EUR` GRN (`GRN-2026-000003`) into `USD` balance (`RAW-FX`) rejected with `409` (`Cannot blend EUR stock cost into existing USD valuation for SKU 'RAW-FX' in warehouse 'MAIN' without FX conversion.`); GRN remains `draft` | PASS |
| `concurrency_replay_and_contracts` | `Idempotency-Key` same-payload replay returns `200`, altered-payload replay returns `422`; concurrent duplicate GRN post (`asyncio.gather`) resolves cleanly to `[200, 409]`; service SKU GRN returns `422`; over-receipt returns `409`; live FastAPI responses match `docs/api/openapi.json` nested schemas, decimals, and display names | PASS |
| `csv_exports_isolated` | Suppliers, Purchase Orders, and Goods Receipts CSV exports return `200 text/csv` scoped strictly to active org (zero cross-tenant rows) | PASS |
| `crm_sales_inventory_smoke` | CRM Deal + Sales Order (`SO-2026-000001` confirm/cancel reservation cycle) + Inter-Warehouse Transfer (`TRF-2026-000001` `RAW-ZERO` `2.0000` `MAIN -> EAST` keeping `18.5000 USD`) pass without regression | PASS |

---

## 5. Browser UI, 5-Role RBAC & Manual DB Arithmetic Verification (`18/18` Passed)

### 5.1 Browser End-to-End Workflows (`18/18` UI Checks)

1. **Sidebar & Role Isolation (`5` Chromium BrowserContexts):**
   - `Organization Admin` & `Sales Manager`: all 4 sidebar links (`Suppliers`, `Requisitions`, `Purchase Orders`, `Goods Receipts`), CSV export controls, and full tenant documents.
   - `Sales Rep 1`: sidebar omits `Suppliers`, `Purchase Orders`, and `Goods Receipts`; `/procurement/requisitions` shows `"Showing only your own purchase requisitions"` and hides `PR-2026-000001` (`Sales Rep 2`); direct navigation to `/procurement/suppliers` and `/procurement/orders` shows access-denied guard.
   - `Read-Only`: views `SUP-UI1` and POs cleanly with zero create/edit/delete/export buttons.
   - `Member`: sidebar omits `Procurement` section and all 4 child links; direct `/procurement/*` routes show access-denied guard.
2. **Idempotency Double-Click & `409` Conflict Reload:**
   - Rapid double-click on Create Supplier (`SUP-UI1`) dispatched strictly `1` `POST /api/v1/procurement/suppliers` carrying `Idempotency-Key`.
   - External `PATCH` to `v2` before clicking `Save draft` on PR detail triggered `409` `"This document changed on the server"`; clicking `Reload` discarded `"STALE LOCAL EDIT"` from form inputs and restored `"SERVER V2 JUSTIFICATION"`.
3. **SoD Enforcement & Policy Settings Toggle:**
   - Submitting and attempting self-approval rendered `403` `"Segregation of Duties: You cannot approve a document you created or requested..."` (`02-pr-sod-error-light-1440.png`).
   - Enabling `allow_self_approval_procurement` + `5.00%` over-receipt tolerance under `/settings/organizations` (`03-org-procurement-policy-light-1440.png`) recorded `organization.settings.updated` in `/settings/audit-logs`; PR & PO (`PO-2026-000005`) were approved cleanly, then `allow_self_approval_procurement` was restored to `false`.
4. **Receiving, Over-Receipt, Service Line, RTS & Org Switch:**
   - Receiving `PO-2026-000005` (`STEEL-100` qty `10.0000 @ USD 50.0000` + service `CONSULT-01` `"Service — Not receivable"` with no qty input): entering `12` rendered the `409` over-receipt error inline under the `STEEL-100` row (`05-grn-over-receipt-line-error-light-1440.png`).
   - Partial GRN (`4.0000`, `GRN-2026-000005`) transitioned PO to `Partially received`; final GRN (`6.0000`, `GRN-2026-000006`) transitioned PO to `Received`.
   - Inline Return-to-Supplier on `GRN-2026-000005` (`1.0000` `STEEL-100`, `"UI QA Surface Scratches"`) created `RTS-2026-000002` showing Commercial & Valuation `USD 50.0000` (`06-grn-detail-rts-light-1440.png`), while `/inventory` showed `9.0000`.
   - Switching `Org A -> Org B -> Org A` cleared `SUP-UI1` cache cleanly and rendered `SUP-EUR`.
   - `/crm/deals` (`Smoke Deal`) and `/sales/orders` (`SO-2026-*`) rendered live records cleanly.

### 5.2 Live PostgreSQL `qa_runtime` Arithmetic Verification (`STEEL-100`, `MAIN`)

| Record / Table | Movement / Field | Qty Delta | Running On-Hand | Cost / WAC |
| --- | --- | --- | --- | --- |
| `inv_stock_ledger` (`GRN-2026-000005`) | `receipt` | `+4.0000` | `4.0000` | `50.0000 USD` |
| `inv_stock_ledger` (`GRN-2026-000006`) | `receipt` | `+6.0000` | `10.0000` | `50.0000 USD` |
| `inv_stock_ledger` (`RTS-2026-000002`) | `return_to_supplier` | `-1.0000` | `9.0000` | `50.0000 USD` |
| **Ledger sum vs `inv_stock_balances`** | `STEEL-100` (`MAIN`) | **`9.0000`** | **`9.0000`** | **`50.0000 USD` (`valid`)** |
| `proc_goods_receipt_reversals` (`RTS-2026-000002`) | `quantity_returned=1.0000` | — | `returned_qty=1.0000` | Commercial `50.0000 USD` / Valuation `50.0000 USD` |

---

## 6. Light/Dark & Responsive Matrix (`40/40` Checks Passed)

Every combination of theme (`light`, `dark`) × viewport (`1920x1080`, `1440x900`, `1280x800`, `390x844`) across `/procurement/suppliers`, `/procurement/requisitions`, PO detail, GRN detail, and `/settings/organizations` passed with `scrollWidth <= innerWidth` (`0` overflow) and all interactive `390 px` controls `>= 44 px` tall.

| Screenshot | What It Verifies |
| --- | --- |
| [01-suppliers-light-1440.png](screenshots/phase3b/01-suppliers-light-1440.png) | Suppliers workspace after idempotent `SUP-UI1` creation |
| [02-pr-sod-error-light-1440.png](screenshots/phase3b/02-pr-sod-error-light-1440.png) | `403` Segregation of Duties alert on PR self-approval attempt |
| [03-org-procurement-policy-light-1440.png](screenshots/phase3b/03-org-procurement-policy-light-1440.png) | Organization Settings `Procurement Policy` (`5.00%` tolerance, self-approval panel) |
| [04-po-detail-sent-light-1440.png](screenshots/phase3b/04-po-detail-sent-light-1440.png) | Sent PO detail with `STEEL-100` + `Service — Not receivable` badge on `CONSULT-01` |
| [05-grn-over-receipt-line-error-light-1440.png](screenshots/phase3b/05-grn-over-receipt-line-error-light-1440.png) | Per-line `409` over-receipt validation alert inside GRN draft modal |
| [06-grn-detail-rts-light-1440.png](screenshots/phase3b/06-grn-detail-rts-light-1440.png) | Immutable posted `GRN-2026-000005` showing `RTS-2026-000002` Commercial & Valuation `USD 50.0000` |
| [07-grn-detail-dark-1440.png](screenshots/phase3b/07-grn-detail-dark-1440.png) | Dark theme `1440 px` contrast and table legibility on GRN detail |
| [08-grn-detail-dark-390.png](screenshots/phase3b/08-grn-detail-dark-390.png) | Dark theme `390 px` mobile stacking, `>= 44 px` action buttons, zero overflow |
| [09-po-detail-light-390.png](screenshots/phase3b/09-po-detail-light-390.png) | `390 px` mobile responsive PO detail cards & line table |
