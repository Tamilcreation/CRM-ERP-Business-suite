# Phase 2 Live Browser QA Report (Sales 2E + CRM Smoke)

- **Date:** 14 December 2026
- **Baseline / Code Under Test:** `b004bfd` on `main` ([CI run 49167597471](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/49167597471))
- **Result:** **33 / 33 automated live browser QA assertions passed**, `0` failed, `0` uncaught exceptions, `0` HTTP `5xx` responses, `0` console error events.

---

## 1. Scratch QA Environment & Database Isolation

- **PostgreSQL 16 (`business_suite_qa`):** Isolated scratch database on `localhost:5432`. Production/dev database `business_suite`, `.env`, and roles (`db_migrator`, `app_runtime`, `tenant_discovery`) were untouched.
- **Scratch Roles:** `qa_migrator` (Alembic migrations + per-tenant backfills) and `qa_runtime` (FastAPI QA server), both verified `NOSUPERUSER`, `NOCREATEDB`, `NOCREATEROLE`, `NOBYPASSRLS` (`flags=(False, False, False, False)`).
- **Migrations & Backfills:** `alembic upgrade head` succeeded to `20261213_0014` without `pgvector`; `backfill_sales_2e --catalog-only` (`23` sales permissions), `backfill_crm_2d --catalog-only` (`2` report permissions), `backfill_sales_2e --all-orgs`, and `backfill_crm_2b --all-orgs` all completed cleanly (`3` organizations processed, `0` duplicates on re-run).
- **Redis & Mail:** Redis DB index `15` flushed cleanly (`dbsize=0` before final pass); loopback SMTP capture (`127.0.0.1:1025`) captured invite tokens in memory/scratch only and deleted them on cleanup.
- **Servers & Browser:** Real FastAPI QA server (`http://127.0.0.1:8010`, `ALLOWED_ORIGINS=["http://localhost:3010","http://127.0.0.1:3010"]`), isolated Next.js standalone production build (`http://localhost:3010`, `/dev/components` confirmed HTTP `404`, static chunks HTTP `200`), and headless Chromium `160.0.8195.19` via CDP (`BrowserContext` isolation per role).

---

## 2. Organizations & Roles Exercised

- **Org A (`Acme North QA`, default currency `USD`):**
  - **Organization Admin** (`qa-admin@acmeqa.com`)
  - **Sales Manager** (`qa-mgr@acmeqa.com`, 77 permissions)
  - **Sales Rep 1** (`qa-rep1@acmeqa.com`, 39 permissions)
  - **Sales Rep 2** (`qa-rep2@acmeqa.com`, 39 permissions)
  - **Read-Only** (`qa-ro@acmeqa.com`, 24 permissions)
  - **Custom `override_rep` Role** (`qa-ovr@acmeqa.com`, 16 permissions including `sales:quotations:override_price` without manager `accept`/`confirm`)
- **Org B (`Beta South QA`, default currency `EUR`):**
  - **Org B Admin** (`qa-adminb@betaqa.com`), plus **Admin A** invited as secondary org admin for live UI organization switching.

---

## 3. Defects Found & Fixed During Live QA

Two genuine frontend bugs were uncovered by live Chromium QA, reproduced first as failing Jest regression tests, fixed in isolated commits, verified locally (`eslint`, `tsc --noEmit`, `29` Jest suites / `141` tests, `next build`), pushed to `main`, and confirmed green across all 3 CI jobs:

1. **Stale unsaved edits persisted across 409 `Reload` & header save (`a18b049`, [CI run 49166686308](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/49166686308)):**
   - **Observed:** During the two-tab stale `expected_version` `409` test on `/sales/quotations/[id]`, clicking `Reload` in the `409 Conflict` banner re-fetched server `v2` (`"Tab 1 updated v2"`) while leaving stale local textarea/date state (`editNotes`, `editValidUntil`, `editTerms` in `quotations/[id]/page.tsx`; `editNotes` in `orders/[id]/page.tsx`) rendered in the form.
   - **Fix:** Reset local edit overrides (`setEditNotes(null)`, etc.) in `reload()`, `handleSaveHeader()`, and `handleReviseSubmit()`. Added Jest regression tests in `tests/sales-quotations.test.tsx` and `tests/sales-orders.test.tsx`.
2. **Synchronous double-click dispatched duplicate requests before React disabled buttons (`b004bfd`, [CI run 49167597471](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/49167597471)):**
   - **Observed:** Rapid double-clicks in the same tick on `Accept` and `Convert to Sales Order` fired 2 HTTP `POST` requests with the same `Idempotency-Key` before React committed `disabled={anyMutating}`.
   - **Fix:** Added a synchronous `inFlightRef` (`runOnce`) lock inside `useIdempotencyIntent()` (`components/sales/sales-helpers.tsx`) and wired it through `quotations/[id]/page.tsx`, `orders/[id]/page.tsx`, `quotations/new/page.tsx`, and `orders/new/page.tsx`, preserving the `Idempotency-Key` across explicit error retries. Verified `1` HTTP request on rapid double-click in Jest and live Chromium.

*(Prior to STEP B live QA, `d084237` / CI `49156221246` also aligned `computeDecimalLineTotal` in `sales-helpers.tsx` to two-step `ROUND_HALF_UP` server rounding with awkward-decimal Jest tests.)*

---

## 4. `docs/sales/phase2e-plan.md` §7.1 Coverage Matrix

| §7.1 Row | Screen / Control | Status | Verification Scope & Notes |
| --- | --- | --- | --- |
| 1 | Sidebar `"Products"` & `/sales/products` | **Verified** | Admin, Read-Only, Org B Admin UI navigation & list rendering; Org A <-> Org B switch clearing. |
| 2 | New / Edit / Delete Product buttons | **Verified** | Admin created USD (`SKU-QA-333` `19.9950`), EUR (`SKU-QA-EUR` `120.0000`), Inactive (`SKU-QA-INACT`), and throwaway product; edited & soft-deleted throwaway via `ConfirmDialog`; Read-Only hidden + API `403`. |
| 3 | Sidebar `"Price Books"` & `/sales/price-books` | **Verified** | Admin, Read-Only, Org-switch UI list & detail routing. |
| 4 | New / Edit / Delete Price Book & Entry buttons | **Verified (Create + Add Tiers + Gating)** | Admin created `PB-QA-USD` (default) & `PB-QA-EUR`, added quantity tiers (`1.0000` -> `19.9950` / `15.00%`, `10.0000` -> `16.5000` / `20.00%`, cross-currency `EUR 18.0000`); Read-Only hidden. Price book/tier Edit & Delete clicks were covered in Jest (`sales-catalog.test.tsx`), not clicked in Chromium. |
| 5 | Live price resolution preview (`GET /sales/pricing/resolve`) | **Verified** | Live UI line preview in `DealLineModal` (`USD 58.32`) plus direct `/sales/pricing/resolve` checks (`19.9950`, `16.5000`, `EUR 18.0000`). |
| 6 | Deal Detail `"Line items"` section (`/crm/deals/[id]`) | **Verified** | Manager opened open & closed deals, verifying rendered totals and `409` active-line amount lock (`58.32`). |
| 7 | Deal Detail Add / Edit / Remove Line (+ override fields) | **Verified (Add + Closed Lock + Override Gating)** | Manager added `3.3333 x 19.9950 @ 12.50%` = `USD 58.32`; closed deal hid `Add line`; Rep 1 direct `unit_price` override returned `403`; Rep 1 UI hid `#doc-line-override-price`; Custom `override_rep` role overrode price & exceeded `15%` tier max (`100.0000 @ 25%` = `USD 75.00`). Deal line Edit/Remove buttons covered in Jest (`sales-deal-lines.test.tsx`). |
| 8 | Deal Detail `"Create Quotation"` (`copy_deal_lines=true`) | **Verified** | Manager clicked `"Create quotation"` from deal detail; draft created copying `USD 58.32` with `"Valid until not set"`. |
| 9 | Sidebar `"Quotations"` & `/sales/quotations`, `/sales/quotations/[id]` | **Verified** | Admin, Manager, Rep 1, Override Rep, Read-Only, Org B Admin; Rep 2 private quote & Org A quote returned `404` non-disclosure to unauthorized callers. |
| 10 | `"New Quotation"` button & form | **Verified** | Rep 1 & Override Rep created quotes with staged initial lines; `#doc-line-override-price` gated by `override_price`. |
| 11 | Edit Draft / Lines / `"Create revision"` (`v2`) | **Verified** | Manager rejected sent quote -> clicked `Create revision` -> `v2` draft; two-tab `Save details` `409` + `Reload` verified; accepted lock & Read-Only lock verified. |
| 12 | `"Send Quotation"` button | **Verified** | Manager & Rep 1 sent quotations; Override Rep & Read-Only saw button hidden. |
| 13 | `"Accept Quotation"` button (`Idempotency-Key`) | **Verified** | Manager accepted `v2`; rapid double-click sent `1` `POST` with `Idempotency-Key`; Rep 1 & Override Rep hidden + API `403`; expired quote blocked (`409`). |
| 14 | `"Reject Quotation"` & `"Cancel Quotation"` buttons | **Verified** | Manager rejected with `>= 3` chars reason & verified reason card; Manager cancelled spare quote; Rep 1 & Read-Only hidden. |
| 15 | `"Delete Quotation"` button | **Verified** | Manager soft-deleted spare draft quote via `ConfirmDialog` & redirected to list. |
| 16 | `"Convert to Sales Order"` button (`Idempotency-Key`) | **Verified** | Manager converted accepted quote to `SO-YYYY-NNNNNN`; rapid double-click sent `1` `POST` with `Idempotency-Key`; Read-Only hidden. |
| 17 | Sidebar `"Orders"` & `/sales/orders`, `/sales/orders/[id]` | **Verified** | Admin, Manager, Rep 1, Read-Only, Org B Admin; Rep 2 & cross-org detail URLs returned `404`. |
| 18 | `"New Order"` button & form | **Verified** | Manager created direct `EUR` sales order with catalog line via `/sales/orders/new`; Read-Only `/sales/orders/new` hit permission guard. |
| 19 | Edit Draft / Order Lines controls | **Verified** | Manager updated draft `#ord-detail-notes` via `"Save details"`; confirmed order disabled notes & hid line controls. |
| 20 | `"Confirm Order"` button (`Idempotency-Key`) | **Verified** | Manager confirmed order via `ConfirmDialog` with `Idempotency-Key`; Rep 1 direct API `403`; Read-Only hidden. |
| 21 | `"Cancel Order"` button | **Verified** | Manager cancelled spare order via `ConfirmDialog`; handed-off order hid Cancel; Read-Only hidden. |
| 22 | `"Handoff for invoicing"` button (`Idempotency-Key`) | **Verified** | Manager transitioned confirmed order to `Handed off` with `Idempotency-Key`; Read-Only hidden. |
| 23 | `"Delete Order"` button | **Verified** | Manager soft-deleted spare draft order via `ConfirmDialog` & returned to list. |
| 24 | Bulk Reassign Ownership control | **Verified** | Manager selected quotation checkbox on `/sales/quotations`, opened `SalesBulkReassignModal`, and reassigned to Sales Rep 1. |

---

## 5. Edge Cases, CRM Smoke & Responsive Light/Dark Results

- **Negative & Validation Bounds:** UI dropdown hid `SKU-QA-INACT` (and direct line add returned `409`); `qty = 0`, `qty = -5`, `unit_price = 99999999.9999`, `> 10000` char notes, and EUR price book on USD deal returned HTTP `422` (`0` HTTP `500` responses).
- **Expired Quotation Lifecycle:** Quote with `valid_until = yesterday` failed `Accept` with `409`; running `expire_overdue_quotations_for_tenant` (`qa_runtime`) transitioned it to `Expired` badge with `Create revision` action.
- **Multi-Currency Grouping:** Quotation list summary rendered `EUR 960.00 (4)` and `USD 579.93 (21)` separately without cross-currency summing.
- **Navigation & Keyboard:** Browser Back/Forward (`history.back()` / `history.forward()`) and full reload preserved state; `Escape` closed open product modal.
- **CRM Smoke Regression:** Exact email duplicate `409` + `"Create anyway"` override, Lead conversion with Account + Contact + Deal, Rep 1 `"Claim Lead"`, `/crm/settings/pipelines`, and `/crm/deals` Kanban keyboard stage selector (`hasSelect=true`) all passed.
- **Viewports & Themes (`1920`, `1440`, `1280`, `390 px` across Light & Dark — 48 page checks):**
  - Horizontal overflow (`scrollWidth > innerWidth`): `0 / 48`
  - Mobile primary/header interactive buttons `< 44 px` height at `390 px`: `0`
  - Dark mode `html.dark` active, opaque surface `backdropFilter = "none"`, minimum `h1` contrast: `17.49:1` (Dark), `16.83:1` (Light).
- **Screenshots:** Saved outside repository under `<appDataDir>/brain/d07cc19e-03c6-4562-8383-f38aa92953ce/scratch/phase2-qa-screenshots/` (`01-admin-products.png` through `17-light-mobile-390-products.png`).
