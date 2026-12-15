# Phase 3A Live Browser QA Report (Inventory Core & Sales 2E Reservations)

- **Date:** 15 December 2026
- **Baseline / Code Under Test:** `bae72b5` -> **`f38ae66`** on `main` ([CI run 49569451834](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/49569451834))
- **Result:** **26 / 26 live Chromium CDP QA assertions passed** (including **32 / 32 Light/Dark x `1440`/`390 px` responsive & touch-target checks**), `0` failed, `0` uncaught exceptions, `0` `console.error` events, `0` HTTP `5xx` responses.

---

## 1. Scratch QA Environment & Database Isolation

- **PostgreSQL 16 (`business_suite_qa`):** Reused existing scratch database on `localhost:5432` while **preserving all prior Phase 2 QA organizations and data**. Production/dev database `business_suite`, `.env`, and dev roles (`db_migrator`, `app_runtime`, `tenant_discovery`) were untouched.
- **Scratch Roles:** `qa_migrator` and `qa_runtime` from Windows User environment (`QA_MIGRATION_DB_PASSWORD`, `QA_APP_DB_PASSWORD`), both verified `(rolsuper=False, rolcreatedb=False, rolcreaterole=False, rolbypassrls=False)`.
- **Migrations & Backfills on Reused `business_suite_qa`:**
  - `alembic upgrade head` -> `20261214_0015 (head)` (migrated `20261213_0014` -> `20261214_0015`).
  - `backfill_sales_2e --catalog-only`: `{'organizations_processed': 0, 'permissions_added': 0, 'roles_created': 0, 'grants_added': 0}`
  - `backfill_sales_2e --all-orgs`: `{'organizations_processed': 3, 'permissions_added': 0, 'roles_created': 0, 'grants_added': 0}`
  - `backfill_crm_2b --all-orgs`: `{'organizations_processed': 3, 'permissions_added': 0, 'roles_created': 0, 'grants_added': 0, 'pipelines_seeded': 0}`
  - `backfill_inventory_3a --catalog-only`: `{'organizations_processed': 0, 'permissions_added': 12, 'roles_created': 0, 'grants_added': 0, 'warehouses_seeded': 0, 'negative_stock_enabled': 0}`
  - `backfill_inventory_3a --all-orgs` (pass 1): `{'organizations_processed': 3, 'permissions_added': 0, 'roles_created': 0, 'grants_added': 93, 'warehouses_seeded': 3, 'negative_stock_enabled': 3}`
  - `backfill_inventory_3a --all-orgs` (pass 2 idempotency): `{'organizations_processed': 3, 'permissions_added': 0, 'roles_created': 0, 'grants_added': 0, 'warehouses_seeded': 0, 'negative_stock_enabled': 0}`
- **Servers & Browser:**
  - QA FastAPI backend on `http://localhost:8010` (`qa_runtime@localhost:5432/business_suite_qa`, Redis DB `15` flushed cleanly, loopback SMTP capture on `127.0.0.1:1025`). `/api/v1/health/ready` returned `status="ok"` (`database`, `redis`, `crm_report_permissions`, `sales_permissions`, `inventory_permissions` all `ok`).
  - Isolated Next.js standalone production build on `http://localhost:3010` (`NEXT_PUBLIC_API_BASE_URL=http://localhost:8010`; `/login` HTTP `200`, `/dev/components` HTTP `404`).
  - Headless Google Chrome (`1440x900` desktop & `390x844` mobile) driven over Chrome DevTools Protocol with isolated `BrowserContext` per role.

---

## 2. Fresh 3A Organizations & Roles Exercised (`tag 349623`)

- **Org A (`Inventory QA A (349623)`, USD):**
  - `qa3a.349623.admina@invqa-north.com` (**Organization Admin** — also invited to Org B for in-session org-switch testing)
  - `qa3a.349623.mgra@invqa-north.com` (**Sales Manager**)
  - `qa3a.349623.rep1a@invqa-north.com` (**Sales Rep 1**)
  - `qa3a.349623.rep2a@invqa-north.com` (**Sales Rep 2** — private account & confirmed order `SO` holding hidden reservation)
  - `qa3a.349623.roa@invqa-north.com` (**Read-Only**)
  - Pre-3A simulation: Order confirmed under `allow_negative_stock = true` with zero stock on `PRE3A-349623`, plus service-only confirmed order on `SVC-349623` (`No stock reservations` empty panel & clean cancellation).
- **Org B (`Inventory QA B (349623)`, EUR):**
  - `qa3a.349623.adminb@invqa-south.com` (**Org B Admin**) with isolated `MAIN` warehouse, `ORGB-349623` stock (`15.0000`), and confirmed EUR order + reservation.

---

## 3. Defects Found & Fixed During Live QA

| Defect | Root Cause | Fix & Verification | Commit & CI |
| :--- | :--- | :--- | :--- |
| Warehouse creation failed with HTTP `422` and object `address` crashed React table cell | Backend `WarehouseCreate`/`Update`/`Read` expect JSONB `address: dict[str, object] \| null`, whereas frontend sent and rendered a raw string; additionally `StockTransferRead` omits `source_warehouse_name` / `destination_warehouse_name` so transfer views printed `undefined`. | Added failing Jest regression test first in [inventory-3a.test.tsx](file:///c:/Business-Suite/frontend/tests/inventory-3a.test.tsx), updated `Warehouse` & `StockTransfer` types in [inventory.ts](file:///c:/Business-Suite/frontend/types/inventory.ts), added `formatWarehouseAddress` / `parseWarehouseAddressInput` in [inventory-helpers.tsx](file:///c:/Business-Suite/frontend/components/inventory/inventory-helpers.tsx), and guarded optional transfer warehouse names in [warehouses/page.tsx](file:///c:/Business-Suite/frontend/app/(dashboard)/inventory/warehouses/page.tsx), [transfers/page.tsx](file:///c:/Business-Suite/frontend/app/(dashboard)/inventory/transfers/page.tsx), and [transfers/\[id\]/page.tsx](file:///c:/Business-Suite/frontend/app/(dashboard)/inventory/transfers/%5Bid%5D/page.tsx). All `31` Jest suites (`152` tests), `eslint`, `tsc --noEmit`, and `next build` passed. | `f38ae66` ([CI 49569451834](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/49569451834) — all 3 jobs green) |

*(No migrations or RLS changes were needed.)*

---

## 4. Executed Coverage Summary (Passed / Failed)

- **Passed (26 / 26 live QA assertions, `0` failed):**
  - **Admin A (`B2`):** All 5 Inventory sidebar links; create `EAST` warehouse (`address: { line1 }`), edit `EAST`, create & delete throwaway `TMPDEL`; default `MAIN` delete button hidden & API `DELETE` rejected (`409`); opening stock, inbound adjustment (`unit_cost` + `currency`), outbound adjustment; reorder point (`20.0000`) & `Low stock` badge; ledger filters (`warehouse_id`, `movement_type`); stock & ledger CSV exports (`200 text/csv`, no order leak on stock CSV); `/settings/organizations` `allow_negative_stock` warning, toggle, zero-stock confirmation effect, and strict restore (`false`).
  - **Sales Manager (`B2`):** Two-step transfer #1 (`MAIN -> EAST`, draft edit `5 -> 6`, dispatch `20 -> 14`, receive `EAST = 6`); transfer #2 (`MAIN -> EAST`, qty `4`, dispatch `14 -> 10`, cancel while `in_transit` restoring `MAIN = 14`); order confirm with preselected `MAIN` warehouse & reservation panel; order cancel releasing reserved qty; zero-stock pre-3A-simulated order cancel (`reserved_qty = 0.0000`) & service-only order cancel (`No stock reservations`); `allow_negative_stock = false` shortfall `409` rendering **strictly the 4-column table** (`PRODUCT | REQUIRED | AVAILABLE | SHORTFALL`) with no warehouse/order leak; manual reservation release with required reason.
  - **Sales Rep 1 (`B2`):** Sidebar shows Stock Balances, Warehouses, Stock Ledger, Reservations and hides Transfers; `/inventory` & `/inventory/ledger` show aggregate balances only with no Adjust/Reorder/Export buttons; `/settings/organizations` hides negative-stock toggle; `/inventory/reservations` lists Rep 1's own reservation while hiding Rep 2's; direct Rep 2 reservation API (`404`) & Rep 2 order URL (`404`); direct `/inventory/transfers` route denied; direct `POST /inventory/adjustments`, `/transfers/{id}/dispatch`, and `GET /inventory/stock/export` all return `403`.
  - **Read-Only (`B2`):** All 6 `/inventory*` routes load cleanly with zero mutation or export buttons.
  - **Org B Admin & Org Switch (`B2`):** Org B lists and exports contain zero Org A records; cross-tenant warehouse/transfer/reservation detail APIs return `404`; switching `Inventory QA A` <-> `Inventory QA B` inside a single session immediately clears stale inventory cache.
  - **Failure Modes, Concurrency, Math, Responsive & Regression (`B3`):**
    - Rapid double-click on Adjust Stock, Dispatch, Receive, Confirm Order, and Release Reservation each transmitted strictly `1` `POST` with `Idempotency-Key`.
    - Two-tab stale `expected_version` `409` on warehouse edit displayed Reload banner and reset stale edit state to server `v2`.
    - Deleting `EAST` while holding stock/transfers failed cleanly (`409`).
    - `qty = 0`, `qty = -5`, huge qty, `>255` char reason, service-product adjustment, and over-stock outbound returned `422` or `409` (zero `500` responses); double receive returned `409`.
    - Concurrent confirm of two orders against exact last `1.0000` unit (`LAST1`) yielded strictly `[200, 409]` with `on_hand = 1.0000`, `reserved = 1.0000`, `available = 0.0000`, `active reservations = 1`.
    - Browser `Back` / `Forward` / `Refresh` mid-flow and `Escape` modal dismissal succeeded.
    - Full CRM & Sales regression smoke (`Deal -> Deal Line USD 200.00 -> Quotation -> Send -> Accept -> Convert to Sales Order`) passed cleanly.
    - Light & Dark themes at `1440x900` and `390x844` mobile across all 8 audited routes (`/inventory`, `/inventory/warehouses`, `/inventory/ledger`, `/inventory/transfers`, `/inventory/transfers/[id]`, `/inventory/reservations`, `/sales/orders/[id]`, `/settings/organizations`): `0 / 32` horizontal overflows (`scrollWidth <= innerWidth`), `0` interactive mobile targets `< 44 px`, `0` console errors / uncaught exceptions / `5xx` responses.

---

## 5. Manual Arithmetic Verification (3 Scenarios in PostgreSQL `business_suite_qa`)

| Scenario | Operations | Observed Balance (`on_hand / reserved / available`) | Ledger Sum & Unit Cost Check |
| :--- | :--- | :--- | :--- |
| **1. WAC & Adjustments (`VLV-349623`, `MAIN`)** | `+10.0000 @ 20.0000 USD` + `+10.0000 @ 30.0000 USD` - `4.0000` -> `reorder_point=20.0000` | `16.0000 / 0.0000 / 16.0000` (`Low stock` active: `16 <= 20`) | Ledger sum `+10 + 10 - 4 = 16.0000`; manual WAC `(200 + 300) / 20 = 25.0000 USD` (`opening_balance` & `adjustment_in` rows carry `20.0000` and `30.0000`, `adjustment_out` carries `NULL`) |
| **2. Two-Step Transfers & In-Transit Cancel (`SNS-349623`)** | Start `MAIN=20` -> Transfer 1 (`6` `MAIN->EAST`) Dispatch+Receive -> Transfer 2 (`4` `MAIN->EAST`) Dispatch+Cancel (`in_transit`) -> Rep 1 (`1`) + Rep 2 (`1`) active reservations | `MAIN`: `14.0000 / 2.0000 / 12.0000`; `EAST`: `6.0000 / 0.0000 / 6.0000` | Total on-hand `14 + 6 = 20.0000`; `MAIN` ledger sum `14.0000`; `EAST` ledger sum `6.0000` |
| **3. Concurrent Last-Unit Confirm Race (`LAST1-349623`, `MAIN`)** | `opening_balance 1.0000 @ 15.0000 USD` -> 2 simultaneous `/confirm` calls (`1.0000` each) | `1.0000 / 1.0000 / 0.0000` | `[200, 409]`; active reservation count `1` (`1.0000`), ledger sum `1.0000` |

---

## 6. Open Issues by Severity & Recommendation

- **Low (`tenant_discovery` ready check on scratch DB):** `/api/v1/health/ready` logs `tenant_discovery: unavailable` on scratch `business_suite_qa` where dev-only role `tenant_discovery` was intentionally not created (`create-qa-database.ps1` isolation). Health status stays `ok` for all active runtime dependencies.
- **Low (UI WAC column deferred to Finance 3C):** Balance rows display physical/reserved/available quantities while individual inbound unit costs appear on `/inventory/ledger`; aggregated balance valuation UI will land with 3B/3C cost & accounting layers per the Phase 3 plan.
- **Recommendation:** **Pass / Approved for Phase 3A.** Ready to begin **Phase 3B (Procurement)** planning whenever requested.

---

## 7. Cleanup Commands (Run Manually When Done Inspecting `business_suite_qa`)

`business_suite_qa` and its existing Phase 2 + Phase 3A data were intentionally preserved. When ready to tear down scratch QA state without affecting `business_suite` or `.env`:

```powershell
# Drop scratch QA database and QA-only PostgreSQL roles (requires postgres admin credentials in process env)
psql -h localhost -p 5432 -U postgres -d postgres -c "DROP DATABASE IF EXISTS business_suite_qa;"
psql -h localhost -p 5432 -U postgres -d postgres -c "DROP ROLE IF EXISTS qa_runtime; DROP ROLE IF EXISTS qa_migrator;"

# Optionally remove saved QA passwords from Windows User environment
[Environment]::SetEnvironmentVariable("QA_MIGRATION_DB_PASSWORD", $null, "User")
[Environment]::SetEnvironmentVariable("QA_APP_DB_PASSWORD", $null, "User")
```
