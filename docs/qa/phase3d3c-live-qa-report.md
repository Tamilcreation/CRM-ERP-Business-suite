# Phase 3D-3c Live Chromium QA Report — Historical AR & AP Aging

**Date:** 30 December 2026
**Runtime commit verified:** `000285c` (baseline `8b3b128` → Step 0 `616bc37`–`565fcd4` → responsive fix `000285c`)
**Alembic head:** `20261228_0022` (zero new migrations for `3D-3c`)
**QA environment:** Disposable `qa3d3c-pg` (`pgvector/pgvector:pg16`, `--tmpfs`, `127.0.0.1:25437`), `qa3d3c-redis` (`redis:7-alpine`, `127.0.0.1:26379`), backend `127.0.0.1:28000` (`run_server.py`, `app_runtime` `NOBYPASSRLS`, `db_target_guard` fail-closed), frontend `127.0.0.1:23000`. All `qa3d3c-*` containers and network removed after QA; `business_suite`, `business_suite_qa`, `.env`, `.env.demo`, and `bs-demo-*` untouched.
**Browser:** Headless Google Chrome (`C:\Program Files\Google\Chrome\Application\chrome.exe`) driven over CDP (Node 26 built-in `WebSocket`). No passwords or tokens appear in this report or in any screenshot.

## 1. Overall Verdict

**PASS** — All live functional, RBAC, isolation, historical replay, CSV limit, error-state, and **48/48 responsive checks** passed with **0 console errors**, **0 page errors**, **0 unexpected network errors**, and **0 undersized mobile controls**. One real `390 px` mobile layout defect (`table.sr-only` expanding mobile layout viewport to `429–465 px` + `grid-cols-2` mobile card crowding) was reproduced, fixed in `000285c` with a regression test, and re-verified at pixel-exact `390 / 390` across all 6 states × 2 themes.

*Qualified CA review and Delivery/COGS remain mandatory adoption gates before real business use.*

## 2. Step 0 — Reliability, Fiscal Periods & Application-Wide CSV Audit

### 2.1 Date, TZ, SMTP & `aiosqlite` reliability (`616bc37`)
- Fixed `tests/test_inventory_gl_3d2a.py` (`datetime.now(UTC).date()`, explicit `received_date=today_org`, creating `FY{year+1}` when `today_org + 2d` crosses Dec 31).
- Fixed `tests/test_ap_3d2b.py:1144` Dec 31 `posting_date` rollover.
- Added controlled-clock test covering **Dec 31, Jan 1, and leap Feb 29** in both **UTC and `Asia/Kolkata`**.
- Isolated `test_inv03_smtp_backend_requires_host_in_production_and_sends` using `_env_file=None` (prevents local `.env` `DEBUG=true` bleed).
- Added `await engine.dispose()` cleanup in `tests/test_ap_3d2b_contracts.py` (note: remaining `aiosqlite` `Event loop is closed` warnings in CI originate from another test file and were not suppressed).

### 2.2 Missing fiscal period behavior (read-only audit + regression test)
- `find_period_for_date` (`backend/app/modules/finance/journals_service.py:66`) fails closed with **HTTP `409`**, `code="fiscal_period_missing"`, message `"No fiscal period covers posting date YYYY-MM-DD."`.
- Fiscal years/periods are **never auto-created**. An authorized admin (`finance:periods:manage`) must call `POST /api/v1/finance/fiscal-years`.
- Verified by `test_missing_fiscal_period_leaves_documents_journals_and_numbering_unchanged`: zero journals, zero journal lines, zero numbering changes.

### 2.3 All 20 registered CSV export routes (`d245f12`, `bb2ad39`, `10f98cd`, `a800719`, `565fcd4`)

All 20 routes use `GET`, `EXPORT_MAX_ROWS = 5000`, `render_csv_rows` formula escaping (`= + - @ \t \r`), and commit their audit event.

| # | Route (`GET`) | Permission | Limit | Boundary (`5001`) | Rate Limit | Status |
|---|---|---|---|---|---|---|
| 1 | `/api/v1/crm/leads/export` | `crm:leads:export` | 5000 | `.limit(5001)` → 400 | Yes | Pre-existing OK |
| 2 | `/api/v1/crm/deals/export` | `crm:deals:export` | 5000 | `.limit(5001)` → 400 | Yes | Pre-existing OK |
| 3 | `/api/v1/crm/reports/overview/export` | `crm:reports:export` + domain | 5000 | `>5000` → 400 | Redis 10/5m | Pre-existing OK |
| 4 | `/api/v1/crm/reports/lead-sources/export` | `crm:reports:export` + lead | 5000 | `.limit(5001)` → 400 | Redis 10/5m | Pre-existing OK |
| 5 | `/api/v1/crm/reports/pipeline-funnel/export` | `crm:reports:export` + deal | 5000 | `limit=5001` → 400 | Redis 10/5m | Pre-existing OK |
| 6 | `/api/v1/crm/reports/engagement/export` | `crm:reports:export` + task/act | 5000 | `>5000` → 400 | Redis 10/5m | Pre-existing OK |
| 7 | `/api/v1/inventory/stock/export` | `inventory:stock:export` | 5000 | `.limit(5001)` → 400 | Yes | Pre-existing OK |
| 8 | `/api/v1/inventory/ledger/export` | `inventory:stock:export` | 5000 | `.limit(5001)` → 400 | Yes | Pre-existing OK |
| 9 | `/api/v1/procurement/suppliers/export` | `procurement:suppliers:export` | 5000 | `.limit(5001)` → 400 | Yes | Pre-existing OK |
| 10 | `/api/v1/procurement/orders/export` | `procurement:orders:export` | 5000 | `.limit(5001)` → 400 | Yes | Pre-existing OK |
| 11 | `/api/v1/procurement/receipts/export` | `procurement:receipts:export` | 5000 | `.limit(5001)` → 400 | Yes | Pre-existing OK |
| 12 | `/api/v1/finance/reports/ar-aging/export` | `finance:ar_aging:export` | 5000 | `>5000` → 400 | Redis | Fixed `8e2db8c` |
| 13 | `/api/v1/finance/reports/ap-aging/export` | `finance:ap_aging:export` | 5000 | `>5000` → 400 | Redis | Fixed `8e2db8c` |
| 14 | `/api/v1/finance/bills/export` | `finance:ap_bills:export` | 5000 | `.limit(5001)` → 400 | Redis 10/5m (`5d3f8c1`) | Fixed `d245f12`, RL `5d3f8c1` |
| 15 | `/api/v1/finance/ap-notes/export` | `finance:ap_notes:export` | 5000 | `.limit(5001)` → 400 | Redis 10/5m (`5d3f8c1`) | Fixed `d245f12`, RL `5d3f8c1` |
| 16 | `/api/v1/finance/invoices/export` | `finance:invoices:export` | 5000 | `.limit(5001)` → 400 | Redis | Fixed `bb2ad39` |
| 17 | `/api/v1/finance/journals/export` | `finance:journals:export` | 5000 | `.limit(5001)` → 400 | Redis | Fixed `10f98cd` |
| 18 | `/api/v1/finance/reports/trial-balance/export` | `finance:reports:export` | 5000 | `>5000` → 400 | Redis | Fixed `10f98cd` |
| 19 | `/api/v1/finance/receipts/export` | `finance:receipts:export` | 5000 | `data.total > 5000` → 400 | Redis 10/5m | Fixed `a800719` |
| 20 | `/api/v1/finance/supplier-payments/export` | `finance:supplier_payments:export` | 5000 | `data.total > 5000` → 400 | Redis 10/5m | Fixed `a800719` |

`backend/tests/test_csv_export_limits.py` verified **4999 (200) / 5000 (200) / 5001 (400)**, formula escaping, and exact new-session audit row counts (`2` for 4999+5000, `0` for rejected 5001) across all 7 newly fixed routes.

## 3. Backfill Idempotency & Database Integrity (A2, A5)
- `alembic upgrade head` → `20261228_0022`.
- All 11 `--catalog-only` backfills succeeded; second `backfill_aging_3d3c --catalog-only` returned `permissions_added: 0`.
- `backfill_aging_3d3c --all-orgs` run twice across 6 active QA orgs returned `organizations_processed: 6, roles_created: 0, grants_added: 0` on both runs.
- `information_schema.columns` confirmed `ap_bills.due_date`, `ap_credit_debit_notes.original_bill_id`, `ar_credit_debit_notes.original_invoice_id`, and `ar_invoices.due_date` are all `NOT NULL`.
- **A2 unreachable anomalies** (covered in **unit/component tests only**, never manufactured by bypassing constraints/RLS/triggers): `unclassified` (missing due date), `orphan_notes_adjustment != 0`, and non-manual `advance_variance != 0`.

## 4. Verification Matrix (Browser / API / SQL / Unit)

| Check | Evidence Method | Result |
|---|---|---|
| Org A clean AR (`INR`, `Asia/Kolkata`, `2026-12-30`, `13275.01`, overdue `2275.00`, adv `2100.00`, `var=0.00`, `adv_var=0.00`) | Browser + API + SQL | PASS |
| Org A clean AP (`4440.00`, adv `2000.00`, `var=0.00`, `adv_var=0.00`) | Browser + API + SQL | PASS |
| Independent SQL Trial Balance (`qa-org-a`, `qa-org-b`, `qa-org-bench`, `qa-org-bulk`, `qa-org-manual`) | Independent SQL | PASS (`0.00` diff on all 5) |
| A6 Historical AR replay (`2026-12-10` → `10000.00`, `2026-12-15` → `3000.00`, `2026-12-20` → `10000.00`) | Browser + API + SQL | PASS |
| A6 Historical AP timeline (`9440 → 4440 → 4000 → 9000`) & Demo-equivalent (`AR 3275 / Adv 2100 / AP 4440 / Sup Adv 2000`) | Automated unit/integration tests (`test_aging_3d3c.py`) | PASS (automated tests only) |
| 1-cent invoice (`0.01`) & long party name wrap | Browser (`05-ar-drilldown-light-1440.png`) | PASS |
| Bucket click filter (`?bucket=1_30`) & `"Clear filters to view full reconciliation."` | Browser (`04-filtered-clear-msg-light-1440.png`) + API | PASS |
| Double-click Export CSV sends exactly 1 request (`200`) | Browser network log | PASS (`calls: 1`) |
| Cross-year `as_of_date=2025-12-31` returns `0.00`; bad date returns `422` | Direct API | PASS |
| Org M manual GL mismatch (`has_manual=True`, `500.00`, `var=-500.00`, `"Attention required"`, never `"All checks reconciled"`) | Browser (`07-manual-gl-mismatch-light-1440.png`) + API | PASS |
| Org B (`USD`, `UTC`, payments disabled): `USD 7,777.00` AR / `USD 5,555.00` AP, zero `INR`/`₹`, cross-tenant search `0` | Browser (`08-org-b-usd-light-1440.png`) + API | PASS |
| Org C uninitialized GL: `409 gl_not_initialized`, 4× `"Unavailable"`, never `"0.00"` | Browser (`09-org-c-uninitialized-light-1440.png`) + API | PASS |
| Org Bulk `5,001` AR invoices CSV export: `400 bad_request`, no truncation | Browser (`10-bulk-5001-export-error-1440.png`) + API | PASS |
| Export Redis rate limit (`429` after 10 calls) | Direct API (`9×200` + `3×429` after initial RBAC call) | PASS |
| Custom roles (`ar-only`, `ap-only`, `export-only`, `read-no-exp`, `none`) + `0` 403 party-lookup calls + plain-text drilldown without invoice read | Browser + Direct API | PASS |
| Regression smoke (`/finance/receipts`, `/finance/supplier-payments`, `/finance/bills`, `/finance/reconciliation`) | Browser (0 console/5xx errors) | PASS |

## 5. A7 Performance Diagnostic (Measured Evidence)
Dataset on `qa-org-bench`: 100 customers, 100 suppliers, 1,000 AR invoices, 1,000 AP bills, 100 AR notes, 100 AP notes, 100 AR allocations, 100 AP allocations (plus 5,001 AR rows in `qa-org-bulk`).

- **Pre-`ANALYZE` (`pg_stat_user_tables`):** `ar_invoices` `n_live_tup=6009` (`last_autoanalyze=2026-12-30T14:21:04Z`), `ar_credit_debit_notes`, `ap_bills`, and `fin_payment_allocations` all had `last_analyze=None`, `last_autoanalyze=None`.
  - `ar_summary`: cold `661.43 ms`, warm median `259.57 ms`, **warm P95 `406.10 ms`**, `3` queries, `EXPLAIN` Execution `262.018 ms` (Planning `4.894 ms`, `shared hit=17`).
  - `ar_details_p10`: cold `183.92 ms`, warm median `170.86 ms`, **warm P95 `178.05 ms`**, `3` queries, `EXPLAIN` Execution `176.439 ms`.
  - `ap_summary`: cold `333.13 ms`, warm median `279.03 ms`, **warm P95 `440.07 ms`**, `3` queries, `EXPLAIN` Execution `296.810 ms`.
  - `ap_details_p10`: cold `195.83 ms`, warm median `180.60 ms`, **warm P95 `248.89 ms`**, `3` queries, `EXPLAIN` Execution `180.495 ms`.
- **Post-`ANALYZE` (same DB & org, 25 warm calls):**
  - `ar_summary`: min `44.47 ms`, **median `63.86 ms`**, **P95 `115.56 ms`**, `EXPLAIN` Execution **`11.393 ms`** (**23× faster SQL execution**, Planning `4.238 ms`, `shared hit=31`).
- **Confirmed root cause:** Stale/missing planner statistics immediately after bulk inserts caused suboptimal CTE execution plans; running `ANALYZE` resolved the spike with zero schema or caching changes.

## 6. Responsive Matrix (48/48 Checks — Post-Fix `000285c`)

6 UI states (`ar_summary`, `filtered_clear`, `drilldown_drawer`, `ap_summary`, `manual_mismatch`, `uninitialized_gl`) × 2 themes (`light`, `dark`) × 4 viewports (`1920×1080`, `1440×900`, `1280×800`, `390×844`):
- **Horizontal overflow:** `0 / 48` (`scrollWidth === innerWidth` exact across every viewport including **`390 / 390`**).
- **Undersized `390 px` mobile controls (`< 44 px`):** `0`.
- **Accessible `sr-only` table:** present on all 5 data states (`true`).
- **Console errors / page errors / unexpected network errors:** `0 / 0 / 0`.

## 7. Defect Found & Fixed
- **Defect:** On `390 px` mobile viewports, `table.sr-only` inside `aging-distribution-chart.tsx` `<CardContent>` lacked `relative overflow-hidden`, causing Chromium mobile layout to expand to `429–465 px`; mobile card bucket rows in `aging-summary-table.tsx` used `grid-cols-2` which cramped monospace money values.
- **Fix (`000285c`):** Added `relative overflow-hidden` to `<CardContent>` in `aging-distribution-chart.tsx`, stacked mobile card `<dl>` rows single-column (`space-y-1.5`) in `aging-summary-table.tsx`, and added regression assertions in `aging-page.test.tsx`. Re-verified pixel-exact `390 / 390` in live Chromium and `49/49` Jest suites (`456/456` tests).

## 8. Screenshot Evidence (`docs/qa/phase3d3c-live/`)
1. `01-ar-summary-light-1440.png`
2. `02-ar-summary-dark-1440.png`
3. `03-ar-summary-light-390.png`
4. `04-filtered-clear-msg-light-1440.png`
5. `05-ar-drilldown-light-1440.png`
6. `06-ap-summary-light-1440.png`
7. `07-manual-gl-mismatch-light-1440.png`
8. `08-org-b-usd-light-1440.png`
9. `09-org-c-uninitialized-light-1440.png`
10. `10-bulk-5001-export-error-1440.png`
11. `11-org-switch-usd-clean-1440.png` *(Step 0.2 live same-tab org switch Org A INR → Org B USD)*
12. `12-ap-historical-timeline-1440.png` *(Step 0.2 AP historical replay `2026-12-10` → `INR 4,440.00` after `2026-12-20` reversal)*

## 9. Retained Notes, Step 1 / Step 0.2 Closure Addendum & Gates
- **Step 1.1 (`5d3f8c1`):** Added Redis window rate limiting (`10 / 300s`) to `ap/bills_service.py:export_bills_csv` (`ratelimit:ap_bills_export:{tenant}:{user}`) and `ap/notes_service.py:export_ap_notes_csv` (`ratelimit:ap_notes_export:{tenant}:{user}`), verified by `tests/test_ap_3d2b_csv_rate_limit.py` (403 before RL, tenant/user isolation, HTTP `429`, zero audit rows on rejected 403/429). **All 20/20 registered CSV export routes now enforce Redis window rate limiting.**
- **Step 1.3 (`ea4d537`, `3ffa39c`):** Added `autouse` `engine.dispose()` cleanup fixtures in `tests/test_ap_3d2b.py` and `tests/test_inventory_gl_3d2a.py` — **eliminating all `aiosqlite` `Event loop is closed` `PytestUnhandledThreadExceptionWarning` warnings** (verified with `-W error::pytest.PytestUnhandledThreadExceptionWarning`; CI Backend warnings dropped from `33` to `32` Starlette-only deprecation warnings). Running on **`2027-01-01`** also caught and fixed three real January-1 date-rollover test bugs (`test_ap_3d2b.py`, `test_supplier_payments_3d3b.py`, `test_aging_3d3c_live.py`) plus missing `close_redis_client()` teardown in `test_ap_3d2b_live_rls.py` after adding Redis rate limiting to AP exports.
- **Step 0.2 (Live Chromium follow-up executed on disposable `qa3d3c2-*` PG 16 + Redis, `app_runtime` `FORCE RLS`):**
  - **AP historical timeline (`9440 → 4440 → 4000 → 9000`):** Verified in both **independent SQL** (`gl_ap_2100 = 9440.00 / 4440.00 / 4000.00 / 9000.00`, `gl_sup_adv_1410 = 0.00`, `0` unbalanced JEs) and **live Chromium** (`2026-12-09` → `INR 9,440.00`, `2026-12-10` → `INR 4,440.00`, `2026-12-15` → `INR 4,000.00`, `2026-12-20` → `INR 9,000.00`, then re-queried `2026-12-10` & `2026-12-09` after reversal with `All checks reconciled`). `0` console, page, or API errors.
  - **Same-tab organization switch (Org A `INR` → Org B `USD`):** `drawerClosed=true`, `noStaleAcme=true`, `noStaleInr=true`, Org B `UTC, USD` rendered cleanly with zero cross-tenant data or cache leakage. **Minor UX defect discovered:** URL query parameters `?tab=ar&bucket=1_30&q=Acme` were **not** cleared from the address bar on switch because `AppShell` (`frontend/components/layout/app-shell.tsx:883`) sets `key={context?.active_organization?.id}`, remounting `AgingReportsContent` so its `prevTenantRef` initializes directly to the new tenant ID instead of firing `router.replace("/finance/aging")`. Logged for the next frontend PR (no frontend edits permitted in backend-only `3D-3d`).
- **Earlier note preserved:** AP/AR CSV `5000`-row boundary was verified in pytest (`test_csv_export_limits.py`), while live Chromium tested `5001` rejection.
- **Mandatory adoption gates retained:** **Qualified CA review** and **Delivery/COGS** remain required before real business adoption.
