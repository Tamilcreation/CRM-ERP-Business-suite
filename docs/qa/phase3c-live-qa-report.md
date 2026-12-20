# Phase 3C Live QA Report — Finance & General Ledger Core

**Date:** 20 December 2026  
**Verified code commit:** [`d9fa68d`](https://github.com/Tamilcreation/CRM-ERP-Business-suite/commit/d9fa68d)  
**Outcome:** **PASS — Phase 3C marked DONE**

---

## 1. QA Environment & Fail-Closed Target Isolation

| Component | Configuration |
| --- | --- |
| Guard mode | `QA_MODE=1`, `DISABLE_DOTENV=1` (zero `.env` fallback; `business_suite` never accessed) |
| PostgreSQL database | Isolated `business_suite_qa` on `127.0.0.1:5432` (preserved after QA; no database/role dropped) |
| Database roles | `qa_runtime` (`rolsuper=false`, `rolbypassrls=false`), `qa_migrator` (`rolsuper=false`, `rolbypassrls=false`) |
| Redis / Celery isolation | Cache `redis://127.0.0.1:6379/15`, Broker `/14`, Result backend `/13` |
| FastAPI backend | `backend/run_server.py` (`SelectorEventLoop`) on `http://127.0.0.1:8010` (`DEBUG=true` on loopback scratch server because `tenant_discovery` is intentionally unconfigured on `business_suite_qa`) |
| Next.js frontend | Production `next build` (`43` static pages / `54` route entries) + `next start` on `http://127.0.0.1:3010` (`/dev/components` verified HTTP `404`) |
| SMTP capture | Loopback SMTP daemon on `127.0.0.1:1025` (quoted-printable unwrapped for real invite acceptance tokens) |
| Headless browser | Chromium (`Chrome`) via CDP with isolated `BrowserContext` per role (`0` `console.error`, `0` `pageerror`, `0` HTTP `5xx`) |
| `/api/v1/health/ready` | HTTP `200`, `database`, `redis`, `crm_report_permissions`, `sales_permissions`, `inventory_permissions`, `procurement_permissions`, and `finance_permissions` all `ok` |

---

## 2. Migration & Backfill Verification on `business_suite_qa`

| Step | Observed Result on `business_suite_qa` |
| --- | --- |
| `python -m app.core.db_target_guard` | Static + live role/DB/Redis/Celery verification passed cleanly (`qa_runtime`, `qa_migrator`, `business_suite_qa`, `/15`/`/14`/`/13`) |
| `alembic current` (before) | `20261215_0016` |
| `alembic upgrade head` (after `3f75602` fix) | Upgraded `20261215_0016 -> 20261216_0017 (head)` persistently |
| `backfill_finance_3c --catalog-only` (Pass 1) | `permissions_added=16`, `organizations_processed=0`, `roles_created=0`, `grants_added=0` |
| `backfill_finance_3c --catalog-only` (Pass 2, idempotency) | `permissions_added=0`, `organizations_processed=0`, `roles_created=0`, `grants_added=0` |
| `backfill_finance_3c --tenant-id <org_a_id>` (idempotency) | `organizations_processed=1`, `permissions_added=0`, `roles_created=0`, `grants_added=0` |

---

## 3. Defects Found & Fixed During Hardening and Live QA (TDD)

| Commit | Issue Found | Fix & Regression Coverage |
| --- | --- | --- |
| `a6f5ddc` | Legacy backfill scripts (`2a/2b/2c/2d/2e/3a/3b`) did not enforce `db_target_guard` on their migration engines | Wired `validate_single_url_for_role` + `verify_async_connection_target` across all 8 `backfill_*.py` scripts; added parametrized fail-closed test in `tests/test_db_target_guard.py` (CI [50637006684](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/50637006684)) |
| `9e3c7ee` | `FinanceRouteGuard` reused `CrmAccessDenied` showing `"You do not have access to this CRM view"` | Added `moduleLabel` prop defaulting to `"CRM"`, passed `moduleLabel="Finance"` from `FinanceRouteGuard`, updated `finance-3c.test.tsx` (CI [50636772602](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/50636772602)) |
| `3f75602` | Under `QA_MODE=1`, `verify_sync_connection_target()` inside `migrations/env.py` autobegan a SQLAlchemy 2.x transaction so Alembic's `context.begin_transaction()` did not commit the DDL, silently rolling back `alembic upgrade head` | Added failing regression test first in `tests/test_db_target_guard.py`, then closed the read-only probe transaction via `connection.rollback()` before `context.configure` (CI [50637006684](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/50637006684)) |
| `970eab7` | During real Chromium route transitions from a tall page (`/finance/coa`) to a short page (`/finance`), DOM shrink could clamp `main.scrollTop` to `0` and overwrite the saved offset before `routeKey` updated | Added failing regression test in `app-shell-scroll.test.tsx`, saved outgoing offset in `handleNavClick` and suppressed scroll saves during route transitions (CI [50638545172](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/50638545172)) |
| `d9fa68d` | In Next.js 15 App Router + Chromium, `history.back()` updated `pathname` before `popstate` listeners fired, causing `useEffect([routeKey])` to reset `main.scrollTop` to `0` and wipe saved position | Added failing regression test (`8/8` in `app-shell-scroll.test.tsx`), switched `popstate` listener to capture phase with `popKey`-based rAF restoration, and stopped `useEffect` from wiping saved route offsets |

---

## 4. Live API, Accounting, Concurrency, RBAC & Smoke Verification (`11/11` Passed)

Tested on **Org A** (`INR`, April start `FY2026-27`, ID `36fc1907-1ac7-4723-a3d7-65367d357245`) and **Org B** (`USD`, January start `FY2026`, ID `be90f015-8545-4883-8d57-51dfead164a9`), with 7 role users onboarded via real SMTP capture:

| Group | Verified Result |
| --- | --- |
| `health_ready` | HTTP `200`, all 7 required checks `ok` |
| `dev_components_404` | HTTP `404` on production Next.js server |
| `multi_tenant_onboarding` | Org A (`INR`), Org B (`USD`), `Admin A2`, `Sales Manager`, `Sales Rep`, `Read-Only`, `Member`, `Finance Viewer` (custom), `Finance Clerk` (custom) onboarded via SMTP |
| `initialization_and_guards` | 34 SMB COA accounts, 12 monthly periods (`FY2026-27`); cash accounting `422` rejected; post-init FY start month change blocked (`409`/`422`) |
| `coa_hierarchy_and_contra` | Contra rules verified (`1590` credit, `4300` debit); custom leaf `5810` created; duplicate code `409`; cross-type reparent rejected |
| `rbac_default_and_custom_roles` | `Sales Manager`, `Sales Rep`, `Read-Only`, and `Member` -> `403` on all Finance endpoints; custom `Finance Viewer` reads reports (`200`) and gets `403` on export/create |
| `lifecycle_sod_idempotency_concurrency` | Overflow `422`, forged `source_module` `422`, unbalanced draft saves (`201`) & blocks post (`422`), `Idempotency-Key` replay `200`/`422`, SoD self-post `403`, concurrent post race `[200, 409]`, posted edit/delete `409` |
| `accounting_reports_reversal_multiyr` | Exact arithmetic matched manual calculations (see table below) |
| `period_close_reopen_controls` | Soft-close post missing override reason `422`, hard-close with draft `409`, clean hard-close & audited reopen with reason `200` |
| `cross_org_and_csv_exports` | Org B receives `404` on Org A account/journal IDs; Trial Balance & Journal CSV exports return `200 text/csv` |
| `cross_module_smoke` | CRM Lead `201`, Sales Product (`product_type="good"`) `201`, Inventory Warehouses `200`, Procurement Supplier `201` |

### 4.1 Exact Accounting Verification vs. Manual Calculations (`Org A`, `INR`)

| Report / Period | Manual Calculation | Live API Result | Balanced |
| --- | --- | --- | --- |
| April 2026 P&L **before** May reversal | Rev `1500.00 - 100.00 = 1400.00`, Exp `400.00`, NI `1000.00` | Rev `1400.00`, Exp `400.00`, NI `1000.00` | Yes |
| April 2026 P&L **after** `2026-05-01` reversal | Unchanged: Rev `1400.00`, Exp `400.00`, NI `1000.00` | Rev `1400.00`, Exp `400.00`, NI `1000.00` | Yes |
| Apr–May 2026 P&L | Rev `1500.00 - 1500.00 - 100.00 = -100.00`, Exp `400.00`, NI `-500.00` | Rev `-100.00`, Exp `400.00`, NI `-500.00` | Yes |
| Apr–May 2026 Trial Balance | Period Dr/Cr `13500.00`, Closing Dr/Cr `10000.00` | Period Dr/Cr `13500.00`, Closing Dr/Cr `10000.00` | Yes |
| Balance Sheet as of `2027-03-31` (after year-end close JE) | Assets `9500.00`, Posted Equity `9500.00`, Prior Unclosed `0.00`, CY NI `0.00` | Assets `9500.00`, Posted Equity `9500.00`, Prior Unclosed `0.00`, CY NI `0.00` | Yes |
| Balance Sheet as of `2027-04-15` (after `0.10 + 0.20 + 250.00` sale) | Assets `9750.30`, Posted Equity `9500.00`, Prior Unclosed `0.00`, CY NI `250.30` | Assets `9750.30`, Posted Equity `9500.00`, Prior Unclosed `0.00`, CY NI `250.30` | Yes |
| Cash `1110` GL closing balance (Apr–May) | `10000 + 1500 - 400 - 100 - 1500 = 9500.00` | `9500.00` (`5` rows, paginated `limit=2`) | Yes |

---

## 5. Browser UI, AppShell Scroll & Responsive Matrix (`8/8` Groups, `48/48` Overflow Checks)

- **`AppShell` Desktop Scroll & `popstate` (`1280x720`):**
  - Independent sidebar scroll: `navScrollHeight=1531`, `navClientHeight=664`, `navScrolled=867`, `mainAfterNavScroll=0`, `winScroll=0`, `headerTopBefore=0`.
  - Independent main scroll on `/finance/coa`: `mainScrolled=600`, `headerTopAfterMainScroll=0`, `navScrollBeforeNav=867`.
  - Clicking `Finance -> Overview & Setup`: `mainScrollTop=0`, `navScrollTop=867`, `activeVisible=true`.
  - Browser `history.back()`: restored `main.scrollTop=600` (`back_scroll=600`).
- **Mobile Drawer (`390x844`):** opening `<dialog id="mobile-navigation">` and clicking `Journal Entries` closed the drawer and reset `main.scrollTop=0`.
- **Role & Tenant Isolation in Chromium:**
  - `Member` saw zero Finance sidebar links and exact `"You do not have access to this Finance view"` (zero `"CRM view"` text).
  - Custom `Finance Viewer` saw `Financial Reports` and `Journal Entries`, did not see `Fiscal Periods`, and did not see `Export CSV`.
  - `Org B` rendered `USD` cleanly with zero `INR` leakage.
- **Light/Dark × `1920x1080`, `1440x900`, `1280x800`, `390x844`:** `48/48` checks passed with **`0` horizontal overflow** (`scrollWidth <= innerWidth`), `0` `console.error`, `0` `pageerror`, and `0` HTTP `5xx`.
  - *Minor non-blocking observation:* At `390x844`, `<Breadcrumbs>` links (`min-h-[28px]`, shared across all modules) and inline detail text links measure `< 40 px` tall (`1` on list/report pages, `3` on reversed journal detail); all Finance buttons, selects, and inputs use `min-h-[44px] sm:min-h-0`.

---

## 6. Screenshots

Stored under [docs/qa/screenshots/phase3c/](screenshots/phase3c/):
- `01-finance-overview-{light,dark}-{1440,390}.png`
- `02-finance-coa-{light,dark}-{1440,390}.png`
- `03-finance-periods-light-1440.png`
- `04-finance-journals-light-1440.png`
- `05-finance-journal-reversed-{light,dark}-{1440,390}.png`
- `06-finance-reports-{light,dark}-{1440,390}.png`
- `07-finance-balance-sheet-light-1440.png`
- `08-finance-access-denied-member-1440.png`

---

## 7. Teardown & Preserved Items

- Stopped all 3 QA processes (FastAPI `:8010`, Next.js `:3010`, SMTP capture `:1025`).
- Preserved `business_suite_qa`, all database roles, `scripts/create-qa-database.ps1`, and `scripts/reset-qa-passwords.ps1`.
- Never accessed `business_suite`, never read/modified `.env`, and never started Phase 3D.
