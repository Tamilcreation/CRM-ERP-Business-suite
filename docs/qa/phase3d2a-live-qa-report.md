# Phase 3D-2a Live QA Report - Inventory/GRN-to-GL and Cutover

**Date:** 22 December 2026  
**Accepted frontend baseline:** `7bb589a` ([CI 51114775209](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/51114775209))  
**Final runtime:** `d3fbd20` ([CI 51120478930](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/51120478930))  
**Outcome:** **PASS - Phase 3D-2a DONE (qualified CA review and Delivery/COGS required before real business adoption)**

## 1. Scope and acceptance

Real Chromium QA exercised the production-built Next.js frontend, the actual FastAPI application, PostgreSQL 16 with pgvector, and isolated Redis. The scope covers Phase 3D-2a only. Qualified CA review and completion of Delivery/COGS remain prerequisites for real business adoption. Opening-seeded GRNI cannot be cleared through supplier bills until Phase 3D-2b.

## 2. Source baseline and CI

| Commit | CI run | Backend | Live integration | Frontend |
| --- | --- | --- | --- | --- |
| `7bb589a` frontend acceptance | [51114775209](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/51114775209) | 259 passed, 91 skipped | 89 passed, 1 skipped | 41 suites, 308 tests passed |
| `29727e0` scoped acceptance docs | [51116912511](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/51116912511) | 259 passed, 91 skipped | 89 passed, 1 skipped | 41 suites, 308 tests passed |
| `d3fbd20` inactive reconciliation fix | [51120478930](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/51120478930) | 259 passed, 91 skipped | 89 passed, 1 skipped | 41 suites, 309 tests passed |

Both pushes were ordinary fast-forward updates after checking the remote baseline. Only the two acceptance documents and the two defect files were committed in their respective pushes.

## 3. Isolated test environment

| Component | Actual QA target |
| --- | --- |
| PostgreSQL | New container `bs-3d2a-qa-pg-29727e0`, database `bs_3d2a_live_29727e0`, loopback port `55432`, separate disposable storage |
| Redis | New container `bs-3d2a-qa-redis-29727e0`, loopback port `56379`, cache/broker/result DBs `/15`, `/14`, `/13` |
| DB roles | `app_runtime` and `db_migrator`, both `rolsuper=false` and `rolbypassrls=false`; read-only `tenant_discovery` for discovery |
| Guard | `QA_MODE=1`, `DISABLE_DOTENV=1`, `REQUIRE_DB_TARGET_GUARD=1`, explicit target variables and verified live runtime/migration identities |
| FastAPI | `http://127.0.0.1:38102`, Windows-compatible `run_server.py`, all nine readiness checks OK |
| Frontend | Independent tracked-only copy, explicit API origin, `next build` and `next start` on `http://127.0.0.1:33102` |
| Browser | Actual installed Google Chrome Chromium `160.0.8195.45`, headless Playwright, separate browser contexts for roles |

Setup notes: the first standard Uvicorn startup returned unavailable for psycopg on Windows, so the repository's Windows runner was used. A subsequent readiness probe attempted discovery authentication on default port 5432 because the separate `POSTGRES_*` values had not yet been set. Authentication failed and no database session or SQL query was established there. Explicit discovery host, port and database settings were added before fixture creation. The isolated frontend build emitted a Windows standalone symlink-copy warning due to the dependency junction, but the production `next start` server built and served the actual application. No existing database was successfully connected to or mutated, no `.env` file was read, and no `bs-demo` image or volume was accessed or changed.

## 4. Migrations and readiness

A fresh schema upgraded from an empty database to Alembic head `20261222_0019`. The standard permission-catalog backfills added CRM reports 2, Sales 23, Inventory 12, Procurement 25, Finance 16, AR 14, and Inventory GL 2 permissions. All nine `/api/v1/health/ready` checks subsequently returned `ok`. No migration or RLS code changed.

## 5. Admin and unauthorized permissions

The Admin could navigate to Organizations, Finance Reconciliation, and Inventory Ledger. A separate Read-Only member had no cutover card or Reconciliation navigation and a direct reconciliation URL displayed the Finance access restriction. The real API returned HTTP `403` for this member on cutover preview, activation and inventory-control reconciliation. The unauthorized browser completed with zero console errors and zero HTTP 5xx responses. [Unauthorized view](phase3d2a-live/08-unauthorized-route.png).

## 6. Cutover preview and opening GRNI

The active QA tenant received 101 distinct posted GRN lines at quantity 1 and cost INR 25 each, using the real procurement API. Four units were dispatched to a second warehouse before activation. The browser displayed all 101 eligible lines and allowed selection of the first and 101st lines. The review showed the following selection-specific values.

| Account | Current | Target | Delta |
| --- | ---: | ---: | ---: |
| 1300 Inventory | 0.00 | 2425.00 | 2425.00 |
| 1310 Inventory in Transit | 0.00 | 100.00 | 100.00 |
| 2150 GRNI | 0.00 | 50.00 | 50.00 |

Independent arithmetic: `97 x 25 = 2425`, `4 x 25 = 100`, `2 x 25 = 50`. [Reviewed preview](phase3d2a-live/01-preview-light-desktop.png).

After restoring the second tenant's valuation fixture and disabling its negative-stock setting, the mobile browser displayed a nonzero current inventory balance of INR 10.00, target INR 36.00 (`3 x 12`) and delta INR 26.00. The tenant remained inactive. [Nonzero-current mobile preview](phase3d2a-live/12-nonzero-current-mobile.png).

## 7. Activation blockers and incomplete valuation

A second, inventory-GL-inactive organization had a three-unit legacy balance deliberately marked incomplete in the disposable database. The actual preview returned `incomplete_wac_exists`; activation returned HTTP 409. The browser displayed the blocker, all six target/delta cells as `Unavailable`, retained the current GL balance of INR 10.00, and withheld activation controls. Enabling negative stock through the API produced the separate `negative_stock_enabled` blocker, also visible on a 390 px dark mobile viewport.

A temporary incomplete WAC fixture in the activated tenant produced `Valuation incomplete` in inventory reconciliation and eight `Unavailable` valuation cells. Restoring the test fixture returned the report to `Reconciled`. [Blocked preview](phase3d2a-live/04-blocked-incomplete-valuation.png), [mobile blockers](phase3d2a-live/09-blocked-mobile-dark.png), [incomplete reconciliation](phase3d2a-live/10-incomplete-reconciliation-mobile-dark.png).

## 8. Typed confirmation, keyboard and idempotency

The activation control remained disabled with no confirmation and with lowercase `activate`. Exact `ACTIVATE` enabled it. Tabbing from the labeled input placed focus on the activation button. A deliberately aborted real network request simulated transport loss, without substituting a mocked backend response. After re-review and typed confirmation, the second attempt reused the same idempotency key. Two synchronous clicks generated just one successful network POST (two attempts total including the deliberately aborted request). The deliberately forced failure emitted the expected Chromium `net::ERR_FAILED` message.

## 9. Successful activation, persistence and one-way state

The successful activation displayed `Inventory GL is active since 2026-12-22`, two opening-seeded and 99 legacy-unposted lines, and journal `JE-2026-000001`. Reload preserved the active state and removed the activation controls. An independent runtime-role SQL query confirmed one stock snapshot of INR 2425, one in-transit snapshot of INR 100, two seeded GRNI rows totaling INR 50, and 99 legacy rows totaling zero. A new API activation request returned HTTP 409 `inventory_gl_already_enabled`. [Activation result](phase3d2a-live/02-activation.png).

## 10. Independent inventory reconciliation

| Account | Opening | Post-cutover delta | Final subledger | Final GL | Variance |
| --- | ---: | ---: | ---: | ---: | ---: |
| 1300 | 2425.00 | +100.00 | 2525.00 | 2525.00 | 0.00 |
| 1310 | 100.00 | -100.00 | 0.00 | 0.00 | 0.00 |

Before transfer cancellation the browser report showed INR 2425 on hand and INR 100 in transit, both zero variance. After cancellation the browser and API showed INR 2525 on hand and zero in transit. Independent SQL summed the materialized on-hand quantity times WAC and the posted journal lines, confirming the balances, including the INR 50 credit to GRNI. No `manual_or_other` amount existed in either active controlled account. [Initial reconciliation](phase3d2a-live/03-reconciliation-light.png).

## 11. Controlled accounts, cancellation and tenant isolation

Manual journal creation touching each of 1300, 1310 and 2150 in the active tenant returned HTTP 409 `controlled_account_manual_posting_blocked`. The inactive tenant successfully posted a manual INR 10 journal to 1300. Its independent SQL result showed finance activation false, no opening stock, transit or GRNI snapshots, and only the INR 10 control balance. After restoration, its independent stock valuation was INR 36.00. The active tenant's transfer cancellation generated the `Transfer Cancellation In` stock ledger row and reversed the in-transit value exactly. [Cancellation ledger](phase3d2a-live/05-transfer-cancellation-ledger.png).

A same-session switch between the two tenants showed the correct cutover status and eligible lines, and reconciliation returned the original active balance only after switching back. Inactive reconciliation displayed a clear activation-required message without sending a conflicting report request after the fix. [Inactive reconciliation](phase3d2a-live/11-inactive-reconciliation-fixed.png).

## 12. Light/dark, accessibility and browser diagnostics

The cutover and reconciliation pages passed 16 responsive checks (2 pages x 2 themes x 4 widths: 1920, 1440, 1280, 390 px). Every check verified `document.documentElement.scrollWidth === innerWidth`. The actual dark class and light theme were verified. The activation confirmation was keyboard-focusable, and the blocked preview and incomplete reconciliation were also checked at mobile width. The final browser regression run produced zero console errors, zero page errors and zero HTTP 5xx responses. Expected negative API calls were made separately and the deliberately aborted activation request was recorded in section 8.

Examples: [desktop light reconciliation](phase3d2a-live/06-reconciliation-light-1920.png), [mobile dark reconciliation](phase3d2a-live/06-reconciliation-dark-390.png), [desktop dark cutover](phase3d2a-live/07-cutover-dark-1440.png), [mobile light cutover](phase3d2a-live/07-cutover-light-390.png). All 16 responsive screenshots and the functional screenshots are in [the evidence directory](phase3d2a-live/).

## 13. Defect and test-first correction

| Severity | Reproduction | Correction | Verification |
| --- | --- | --- | --- |
| P1 | Switching reconciliation from the active tenant to the inactive tenant produced repeated real HTTP 409 `inventory_gl_not_enabled` responses and two browser console errors. | `d3fbd20`: use the tenant-scoped cutover readiness query to gate inventory reconciliation and display the inactive status. | Added failing Jest regression (1 failed, 8 passed before fix), then 9/9 passed, ESLint and TypeScript passed. Rebuilt Chromium retest on active -> inactive -> active produced two HTTP 200 report requests total, zero report requests for the inactive tenant and zero console errors. [Fix CI](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/51120478930). |

The correction contains only the frontend panel and its regression test. No migration, RLS, existing database, or demo asset changes were made.

## 14. Closure and production adoption

All acceptance checks passed and all three final CI jobs are green. The QA-only FastAPI and Next.js processes were stopped. Both disposable containers and their two anonymous volumes were removed, and their absence was verified. The isolated frontend copy, tooling and temporary fixtures were removed. The 26 actual PNG screenshots are retained in the evidence directory. Phase 3D-2b and Phase 3D-3 are unstarted. The qualified CA review and Delivery/COGS production adoption restrictions continue to apply.
