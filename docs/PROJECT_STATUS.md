# Project status

**Phase 3D-3a DONE (live Chromium QA PASS); Phase 3D-3b Supplier Payments DONE (live Chromium QA PASS on disposable `qa3d3b-*`; targeted local dev DB upgraded to `20261228_0022` for `techy`); Portable Docker demo verified at `8bc1ff3` (`demo-bundle-8bc1ff3`); Phase 3D-3c Historical AR/AP Aging: `DONE` (live Chromium QA PASS on disposable `qa3d3c-*`, Step 0 reliability + 7 CSV 5,000-row fixes `616bc37`–`565fcd4`, `390 px` mobile fix `000285c`, Step 1 closure: AP CSV Redis rate limits `5d3f8c1` bringing exports to `20/20`, `aiosqlite` engine disposal + Jan 1 period/FY fixes `ea4d537` / `3ffa39c`, [Phase 3D-3c Live QA Report](qa/phase3d3c-live-qa-report.md); live re-run of same-tab org switch & AP `9440→4440→4000→9000` UI pending Docker Desktop startup); Phase 3D-3d Bank Reconciliation: `PLANNING COMPLETE, APPROVAL PENDING` ([Section 16 of Phase 3D-3 Plan](phase3/phase3d3-plan.md) — no code, migration `0023`, or frontend started).** [Accepted plan](phase3/phase3d3-plan.md) based on 3D-2b at `0c5e9b8`, planning acceptance at `4706c6d`, and 3D-3c design baseline `e7e6ee6` ([CI run 52582871507](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/52582871507)). **Qualified CA review** and **Delivery/COGS** remain mandatory before real business adoption; no production accounting compliance claim is made. **3D-3a:** DONE (`5feef87`, [CI run 52345712707](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/52345712707); [Phase 3D-3a Live QA Report](qa/phase3d3a-live-qa-report.md)). **3D-3b Backend:** Landed in `0e76366`–`69437d5` ([CI run 52363069505](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/52363069505)) + Step 0 evidence tests `3afd661` ([CI run 52547114956](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/52547114956)). **3D-3b Frontend:** Landed in `5ac9c22`–`daa7a27` ([CI run 52550433146](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/52550433146) — 3/3 green: backend `303 passed, 106 skipped`, live PostgreSQL `104 passed, 1 skipped` including **360** deterministic B8 lock races, frontend `47/47` suites / `427/427` tests, `59/59` Next.js static pages). **3D-3b Live Chromium QA:** PASS ([Phase 3D-3b Live QA Report](qa/phase3d3b-live-qa-report.md); `48/48` Light/Dark responsive checks, `0` undersized `390 px` mobile controls, `AP 2100 = 18000.00` / `1410 = 0.00` / `GRNI 2150 = 0.00` / `variance = 0.00`, Trial Balance balanced `27000.00/27000.00`, `13` screenshots, `0` console/page/5xx errors; zero functional product defects). Single functional currency, tenant isolation, **qualified CA review**, and **Delivery/COGS** adoption gates remain mandatory before real business adoption.

Baseline verified on 25 December 2026 at `c9dcafb` on `main` ([CI run 51787317817](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/51787317817) — all 3 jobs green; backend `9302f5a` [CI run 51760971077](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/51760971077), read-contract hardening `15ef126` [CI run 51765588812](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/51765588812), frontend F1–F10 `c3ee912`–`3e7514f` [CI run 51768181195](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/51768181195)). **Phase 3C Core Finance & GL is DONE**. **Phase 3D-1 (AR Invoicing, Tax/GST & Credit/Debit Notes) is DONE — requires qualified CA review before production use** ([Phase 3D Plan](phase3/phase3d-plan.md), [Phase 3D-1 Live QA Report](qa/phase3d1-live-qa-report.md)). **Portable `bs-demo` offline bundle updated through Phase 3D-3b at `27ec951` (`demo-bundle-27ec951`, [CI run 52574051347](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/52574051347) 3/3 green; `21/21` empty-volume & restart checks; fallback `demo-bundle` at `e8371ff` preserved; [Demo Runbook](demo/README.md)).** **Phase `3D-2a` (Inventory/GRN-to-GL & cutover) backend DONE at `36f1e77` (with GRNI/RTS Option 1 correction `d2c0bae` / `110f9ae`); frontend and live QA DONE at `d3fbd20` with Amendments A1–A9 ([Phase 3D-2 Plan](phase3/phase3d2-plan.md), [Phase 3D-2a Live QA Report](qa/phase3d2a-live-qa-report.md)). **Phase `3D-2b` (AP, Supplier Bills, 3-Way Matching & AP/GRNI Reconciliation) is DONE — live Chromium QA passed at `c9dcafb` ([Phase 3D-2b Live QA Report](qa/phase3d2b-live-qa-report.md); migration `20261222_0020_ap_bills_matching`, 22 AP endpoints, 14 `AP_3D2B_PERMISSIONS`, Decisions #4–#12, Amendments B1–B10). CA review and Delivery/COGS adoption gates remain required before production use. Phase `3D-3` planning accepted. Implementation pending. RCM posting and Delivery/COGS remain deferred.**

## Delivery status

| Phase | Status | Repository evidence |
| --- | --- | --- |
| 0 | DONE | Alembic baseline migration 0001. |
| 1 | DONE | Foundation migrations 0002 through 0009, authentication, organizations, memberships, RBAC, invitations and audit. |
| 2A backend | DONE | Migrations 0010 and 0011, leads, sources, accounts, contacts, tags, ownership, conversion and lead CSV export. |
| 2A frontend | DONE | Lead list, detail, new and edit routes under `/crm/leads`. Contacts use `/crm/contacts` and companies use `/crm/accounts`, each with list and detail pages. The `/crm/settings` page manages lead sources and tags. Frontend Jest tests cover these pages. Browser functional and responsive layout checks passed across 1920, 1440, 1280, and 390 px. |
| 2B backend | DONE | Migration 0012, pipelines and stages, deals, Kanban, close and reopen, deal CSV export, lead conversion with a deal, account and contact guards, deal reassignment and the tenant backfill script. |
| 2B frontend | DONE | Pipeline settings, deals list and Kanban, create and detail pages, lead conversion with deals, and tenant-scoped navigation and cache. Browser functional and responsive layout checks passed across 1920, 1440, 1280, and 390 px. |
| Frontend R1–R2d | DONE | Centralized design tokens (`tokens.css`), light/dark/system themes, `AppShell`, shared primitives, Deals, Leads/Contacts/Companies, Pipelines/Sources/Tags, `/dev/components` production `404`, and `v`-mode pattern fixes. |
| Frontend R3a | DONE | Pattern audit (`#sourceCode`, `#roleSlug`) and restyled Login/Register, Dashboard, Organizations & Branches, and Profile & Sessions across 18 suites / 81 Jest tests and Light/Dark Chromium QA. |
| Frontend R3b | DONE | Restyled Users & Invites, Roles & RBAC (module-grouped collapsible permissions), and Audit Logs (FilterToolbar, DataTable, Pagination, detail Modal) across 19 suites / 86 Jest tests and Light/Dark Chromium QA. |
| 2C backend | DONE | Migration 0013, activities, notes, task lifecycle, timeline, RBAC, backfill, and live PostgreSQL acceptance tests. |
| 2C frontend | DONE | Tasks workspace and timelines on lead, contact, company, and deal details. See [frontend verification](qa/2c-frontend-verification.md). |
| 2D backend | DONE | Scoped overview, pipeline funnel, lead-source and engagement reports, aggregate CSV, catalog readiness, and the tenant backfill. See [2D backend verification](#2d-backend-verification). |
| 2D frontend | DONE | Permission-gated Reports at `/crm`, UTC date filters, tenant-scoped overview, funnel, lead-source and engagement panels, and aggregate CSV controls. See [2D frontend verification](qa/2d-frontend-verification.md). |
| 2E backend | DONE | Migration `20261213_0014_sales_core`, catalog products, price books & customer pricing (`override_price` rules), deal line items (`crm_deals.amount` sync & 2B lock), versioned quotations (`QT-YYYY-NNNNNN` + `tenant_discovery` Celery UTC expiry), sequential sales orders (`SO-YYYY-NNNNNN`), Phase 3 inventory/invoicing handoffs, ownership deactivation/reassignment, idempotency cleanup fan-out, and `backfill_sales_2e.py`. See [Phase 2E plan](sales/phase2e-plan.md) and [2E backend verification](#2e-backend-verification). |
| 2E frontend | DONE | Tenant-scoped `/sales/*` UI (Products, Price Books & quantity tiers, Quotations with revisions & convert-to-order, Sales Orders with confirm & AR invoicing handoff, bulk reassign) and `DealLinesPanel` inside `/crm/deals/[id]` with live pricing preview & deal amount lock. Verified across `eslint`, `next build`, `tsc --noEmit`, `29` Jest suites / `141` tests, `/dev/components` production `404`, and `33/33` live Chromium QA checks across `business_suite_qa` (`1920/1440/1280/390 px`, Light & Dark). See [Phase 2 Live QA Report](qa/phase2-live-qa-report.md) and [2E frontend verification](#2e-frontend-verification). |
| 3A (Inventory Core) | DONE | Migration `20261214_0015_inventory_core` (revision `20261214_0015`), append-only stock ledger, warehouses (`MAIN` auto-seeded), balances & reservations, inter-warehouse two-step transfers, Sales Order `/confirm` & `/cancel` reservation wiring, `backfill_inventory_3a.py`, `/inventory/*` UI, and `26/26` live Chromium QA checks on `business_suite_qa`. See [Phase 3 Plan](phase3/phase3-plan.md) and [Phase 3A Live QA Report](qa/phase3a-live-qa-report.md). |
| 3B (Procurement) | DONE | Migration `20261215_0016_procurement_core` (`20261215_0016`), 25 `PROCUREMENT_3B_PERMISSIONS`, single-authority WAC + historical replay + transfer cost snapshots, Suppliers, Requisitions, Purchase Orders, GRNs, immutable RTS reversals (`RTS-YYYY-NNNNNN`), SoD approval enforcement, 33 FastAPI endpoints, `OpenAPI` ↔ TypeScript AST contracts (`32/32`), `/procurement/*` R1/R2 UI, `35` Jest suites (`196/196` tests), TDD fix `7236b5d`, and live `business_suite_qa` API (`9/9`) + Chromium (`18/18`, `40/40` responsive Light/Dark) QA passed. See [Phase 3B Plan](phase3/phase3b-plan.md) and [Phase 3B Live QA Report](qa/phase3b-live-qa-report.md). |
| 3C (Finance & GL) | DONE | Migration `20261216_0017_finance_gl_core` (`20261216_0017`), fail-closed QA target safety guard (`db_target_guard.py`) across Alembic and all 8 `backfill_*.py` scripts, 16 `FINANCE_3C_PERMISSIONS` (Admin only; zero default grants for Sales Manager/Sales Rep/Read-Only/Member), `/health/ready` check, `backfill_finance_3c.py`, SMB COA template & opt-in `/finance/initialize`, 12-period fiscal years (Jan/Apr), balanced double-entry journals (`JE-YYYY-NNNNNN`) with SoD/period-close/reversals, Trial Balance/GL/P&L/Balance Sheet reports & CSVs, `/finance/*` R1/R2 frontend with `BigInt` minor-unit math, generalized `Finance` access-denied wording, `AppShell` independent scrolling & `popstate` restoration, OpenAPI/TS contract tests (`29/29`), `38` Jest suites (`254` tests), `11/11` live API QA groups, and `8/8` Chromium QA groups (`48/48` responsive Light/Dark checks) on `business_suite_qa`. See [Phase 3C Plan](phase3/phase3c-plan.md) and [Phase 3C Live QA Report](qa/phase3c-live-qa-report.md). |
| 3D (AR/AP, Invoicing, Tax/GST, Payments & Recon) | 3D-1, 3D-2a, 3D-2b, 3D-3a & 3D-3b DONE (CA review & Delivery/COGS gates) | **3D-1:** Backend (`20261220_0018_ar_invoicing_gst`, 14 `AR_3D1_PERMISSIONS`, 21 `/api/v1/finance/*` endpoints), F1–F9 frontend, and live QA on `business_suite_qa` passed (`96/96` Light/Dark responsive checks, `variance=0.00`; [Phase 3D-1 Live QA Report](qa/phase3d1-live-qa-report.md)). **3D-2a:** Backend (`36f1e77`), GRNI/RTS Option 1 correction (`d2c0bae` / `110f9ae`), frontend (`7bb589a`), and real Chromium QA (`d3fbd20`, [CI run 51120478930](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/51120478930), QA docs `8f9520f` / [CI run 51126708587](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/51126708587); [Phase 3D-2a Live QA Report](qa/phase3d2a-live-qa-report.md)) DONE. **3D-2b:** Backend (`9302f5a`), read-contract hardening (`15ef126`), frontend F1–F10 (`c3ee912`–`9963cf9`), QA defect fixes (`c9dcafb`, [CI run 51787317817](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/51787317817)), and **real Chromium live QA PASS** (`88/88` Light/Dark responsive checks, `AP 2100 = 1307.00` / `GRNI 2150 = 1520.00` / `variance = 0.00` / `unexplained_residuals = []`, `22/22` GRNs accessible on PO #3, Sec 170 rounding preview `119.00`; [Phase 3D-2b Live QA Report](qa/phase3d2b-live-qa-report.md)). **3D-3a (Customer Receipts & Advances):** DONE (`5feef87`, [CI run 52345712707](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/52345712707); `20/20` live QA checks, `48/48` responsive checks, `AR 1200 = 9900.00` / `Adv 2410 = 2000.00` / `variance = 0.00`; [Phase 3D-3a Live QA Report](qa/phase3d3a-live-qa-report.md)). **3D-3b (Supplier Payments):** **DONE** — backend `0e76366`–`69437d5` ([CI run 52363069505](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/52363069505)), Step 0 evidence tests `3afd661` ([CI run 52547114956](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/52547114956)), frontend `5ac9c22`–`daa7a27` ([CI run 52550433146](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/52550433146)), and **live Chromium QA PASS** (`48/48` responsive checks, `0` undersized `390 px` controls, `AP 2100 = 18000.00`, `1410 = 0.00`, `GRNI 2150 = 0.00`, `variance = 0.00`, Trial Balance balanced `27000.00/27000.00`; [Phase 3D-3b Live QA Report](qa/phase3d3b-live-qa-report.md)). **Deployment Order (`3D-3b`):** `alembic upgrade head` (`20261228_0022`) → `python -m app.scripts.backfill_supplier_payments_3d3b --catalog-only` → `python -m app.scripts.backfill_supplier_payments_3d3b --all-orgs` *(or `--tenant-id <uuid>`)*. **Local DB backfills, 3D-3c aging, 3D-3d bank reconciliation, RCM posting and Delivery/COGS remain NOT STARTED/deferred. Qualified CA review and Delivery/COGS remain required before real business adoption.** |
| 4 through 5 | NOT STARTED | Phases 4–5 defined in [the module roadmap](requirements/module-roadmap.md) (see roadmap table below). |
| 6 through 13 | NOT STARTED | Scope not yet defined in repository plans. |

## Roadmap (Phases 2–13)

| Phase | Name | Scope (from `docs/`) | Dependencies | Status |
| --- | --- | --- | --- | --- |
| 2C | CRM Activities, Tasks & Notes | `crm_activities` (call, email, meeting, demo logs), `crm_tasks` (due dates, priority, completion), `crm_notes` (entity timeline) ([Phase 2 plan](crm/phase2-plan.md)). | Phase 2A, Phase 2B | Backend and frontend DONE |
| 2D | CRM Dashboard & Reports | Overview by currency, pipeline stage distribution, lead acquisition and conversion, task and activity metrics, and aggregate CSV ([2D plan](crm/phase2d-plan.md)). | Phase 2A, Phase 2B, Phase 2C | Backend and frontend DONE |
| 2E | Sales (Catalog, Pricing, Quotes & Orders) | Product catalog, price books and customer pricing (`override_price` rules), deal line items (`crm_deals.amount` sync), versioned quotations (`QT-YYYY-NNNNNN`, Celery UTC expiry), sequential sales orders (`SO-YYYY-NNNNNN`), and Phase 3 inventory/invoicing handoffs ([Phase 2E plan](sales/phase2e-plan.md), [Module roadmap](requirements/module-roadmap.md)). | Phase 2A, Phase 2B | Backend and frontend DONE |
| 3 | Supply Chain & Core Financials | **3A Inventory Core DONE** ([Phase 3A Live QA Report](qa/phase3a-live-qa-report.md)); **3B Procurement DONE** ([Phase 3B Plan](phase3/phase3b-plan.md), [Phase 3B Live QA Report](qa/phase3b-live-qa-report.md)); **3C Finance & GL DONE** ([Phase 3C Plan](phase3/phase3c-plan.md), [Phase 3C Live QA Report](qa/phase3c-live-qa-report.md)); **3D-1 AR Invoicing & GST DONE** ([Phase 3D Plan](phase3/phase3d-plan.md), [Phase 3D-1 Live QA Report](qa/phase3d1-live-qa-report.md); requires qualified CA review before production use); `3D-2a` DONE (qualified CA review & Delivery/COGS adoption gate; [Phase 3D-2a Live QA Report](qa/phase3d2a-live-qa-report.md)); `3D-2b` DONE. [3D-3 planning](phase3/phase3d3-plan.md) accepted, implementation pending ([Phase 3 Plan](phase3/phase3-plan.md), [Module roadmap](requirements/module-roadmap.md)). | Phase 1, Phase 2 | 3A-3C, 3D-1, 3D-2a & 3D-2b DONE (CA review/adoption gates) |
| 4 | Operations, People & Delivery | HRMS (employees, departments, leave, attendance, payroll foundations), Projects (workspaces, tasks, timesheets, billable utilization), Manufacturing (multi-level BOMs, work orders, production scheduling, shop-floor consumption) ([Module roadmap](requirements/module-roadmap.md)). | Phase 1, Phase 3 | NOT STARTED |
| 5 | Intelligence, Mobility & Industry Extensions | AI Assistant (document extraction, NL BI queries, agent workflows), Advanced Analytics (forecasting, cohort/margin analysis, custom reports), Flutter/Dart Mobile App, Industry Extension Packs ([Module roadmap](requirements/module-roadmap.md)). | Phase 2, Phase 3, Phase 4 | NOT STARTED |
| 6 | Phase 6 | scope not yet defined | Prior phases | NOT STARTED |
| 7 | Phase 7 | scope not yet defined | Prior phases | NOT STARTED |
| 8 | Phase 8 | scope not yet defined | Prior phases | NOT STARTED |
| 9 | Phase 9 | scope not yet defined | Prior phases | NOT STARTED |
| 10 | Phase 10 | scope not yet defined | Prior phases | NOT STARTED |
| 11 | Phase 11 | scope not yet defined | Prior phases | NOT STARTED |
| 12 | Phase 12 | scope not yet defined | Prior phases | NOT STARTED |
| 13 | Phase 13 | scope not yet defined | Prior phases | NOT STARTED |

## Pending work

- **Frontend restyle & Phase 2 delivery (R1–R3b, 2A–2E):** Complete and verified in live Chromium against scratch `business_suite_qa` ([Phase 2 Live QA Report](qa/phase2-live-qa-report.md)).
- **CRM reporting follow-up:** Organization-timezone reporting beyond the UTC contract, and an optional UI currency filter selector on the Pipeline funnel panel (the backend accepts `currency` filtering while the panel currently renders all currencies separately).
- **Deferred beyond Phase 2:** S3 file attachments & virus scanning, dynamic custom fields, external calendar OAuth sync, two-way email sync, and weighted revenue forecasting / period snapshots.
- **Roadmap Phases 3–13:** Phase 3 (Inventory, Procurement, Finance & Accounting), Phase 4 (HRMS, Projects, Manufacturing), Phase 5 (AI Assistant, Advanced Analytics, Mobile App, Industry Extension Packs), and Phases 6–13 (`scope not yet defined`).
- **Remaining platform hardening items noted during Phase 1:** `AUTH-04` registration enumeration/verification controls, `DB-02` atomic idempotency outside CRM conversion/deals, and `CSRF-02` HSTS in production TLS Nginx deployments.

## 2B backend history

| Commit | Change |
| --- | --- |
| `c5e7faa` | Finalized the 2B plan decisions. |
| `7623b2b` | Added permissions, default role mappings and the backfill hook. |
| `040958c` | Added migration 0012 and pipeline and deal models. |
| `a2f9bb0` | Updated the expected Alembic head in tests. |
| `b6e6a09` | Added pipeline, stage, deal, Kanban, close, reopen and export operations. |
| `5368db8` | Extended lead conversion, account and contact guards, and deal reassignment. |
| `02d3572` | Added live PostgreSQL RLS, concurrency and backfill tests. |

Existing tenants have a backfill entry point at `backend/app/scripts/backfill_crm_2b.py`.

## 2B frontend and follow-up commits

CI covered the permission changes, frontend updates, and test fixture fix. [Backend permission CI](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/48853024844) · [Frontend and test fixture CI](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/48932505303)

| Commit | Change | CI run |
| --- | --- | --- |
| `31f1f8e` | Deal owner clearing, no-op PATCH behavior, and strict request validation. | Pre-merge 2B baseline |
| `2c46914` | Pipeline and stage settings. | Pre-merge 2B baseline |
| `9c688c6` | Deal list, Kanban, deal forms, and tenant cache isolation. | Pre-merge 2B baseline |
| `b0a54fb` | Lead conversion with an optional deal. | Pre-merge 2B baseline |
| `4aedab4` | Tag attachment follows per-record update permissions. | Pre-merge 2B baseline |
| `f4372fe` | Deal writers can read pipeline and stage definitions. | [48849027070](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/48849027070) |
| `aa46f16` | Deal read-all roles can list active tenant owners. | [48853024844](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/48853024844) |
| `23464ca` | CRM controls follow endpoint permissions, including create-only deal workflows. | Recorded in 2B QA |
| `2b6f84d` | SQLite CRM fixtures use in-process authentication fallbacks to avoid leaking Redis pools across event loops. | [48932505303](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/48932505303) |
| `da6d83d` | Record 2B frontend and permission verification in project status. | [48932753250](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/48932753250) |
| `a759c54` | Discover all organizations safely during 2B backfill (`backfill_crm_2b.py`) and test under live RLS. | [48938611457](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/48938611457) |
| `8edf600` | Record 2A and 2B Chromium browser verification and responsive layout findings. | [48943141262](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/48943141262) |

## 2B decisions

- Direct deal creation (`POST /crm/deals`, `crm:deals:create`) accepts an optional `Idempotency-Key`. The frontend sends one per submit intent. Lead conversion (`POST /crm/leads/{id}/convert`, `crm:leads:convert`) requires the header. Conversion with a deal also requires `crm:deals:create`.
- Deal CSV export requires `crm:deals:export`, granted to Organization Admin and Sales Manager only. Pipeline settings require `crm:pipelines:manage`.
- Cross-pipeline transfer uses `crm:deals:update` and applies only to open deals. It requires an open destination stage and the expected deal version.
- Sales Reps have `crm:deals:close` for their own deals. They cannot reopen them. Only Organization Admin and Sales Manager have `crm:deals:reopen`.
- When a linked contact has an account, that account must match the deal's `account_id`.

## 2A/2B frontend layout fix commits

Chromium browser QA at `1920`, `1440`, `1280`, and `390 px` verified zero page-level horizontal overflow (`scrollWidth === innerWidth`), visible `Sign Out`, mobile `<dialog>` drawer behavior, Chromium organization slug validation, `/favicon.ico` HTTP 200, dynamic `connect-src` CSP on alternate port `8002`, and unchanged Sales Rep permission gating. Evidence is stored in [the layout fix QA folder](qa/layout-fix/README.md).

| Commit | Change | CI run |
| --- | --- | --- |
| `bbe58ad` | Constrain app shell, keep sidebar fixed (`256 px`), add mobile drawer, and prevent header `<select>` overflow at `390 px`. | [48947213095](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/48947213095) |
| `4a1d4ee` | Contain Deals Kanban in `overflow-x-auto` with `288 px` columns, wrap filters, and distinguish Board/List toggle from New deal and Export CSV. | [48947529476](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/48947529476) |
| `25a73f0` | Reflow Leads and Organizations on mobile and keep Leads table scrolling inside `overflow-x-auto`. | [48947799039](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/48947799039) |
| `02fe6ea` | Constrain pipeline/stage forms (`max-w-4xl`), apply stage grid layout, and replace free-text color input with preset select. | [48948025878](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/48948025878) |
| `181d4f5` | Fix Chromium organization slug pattern regex (`[a-z0-9][a-z0-9\\-]*`) and explicit validation error alert. | [48948310800](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/48948310800) |
| `c23cd1b` | Add `frontend/app/favicon.ico`. | [48948585206](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/48948585206) |
| `14a1c15` | Build CSP `connect-src` from the configured `NEXT_PUBLIC_API_BASE_URL` origin without wildcards. | [48948842268](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/48948842268) |
| `b6aa4bd` | Record layout fix verification and update project status. | [48949177620](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/48949177620) |

## Frontend restyle R1 (tokens, typography, shell, shared components)

R1 established the centralized design system (`tokens.css`, typography scale, navy/graphite `AppShell`, and shared `ui/*` primitives) without altering backend behavior or RBAC gating. See [the design system specification](design/design-system.md) and [R1 Chromium verification](qa/restyle-r1/README.md).

| Commit | Change | CI run |
| --- | --- | --- |
| `bac3570` | Add centralized CSS tokens (`tokens.css`) and Tailwind theme mappings (`teal`, `sidebar`, semantic colors, shadows, layout widths). | [48950550250](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/48950550250) |
| `df77bfc` | Define typography scale classes and apply them to `PageHeader` and `Label`. | [48951000293](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/48951000293) |
| `286ccfd` | Restyle `Button`, `Input`, `Badge` on tokens (`44 px` mobile targets) and add `SegmentedControl`, `SearchField`, `Select`, and `DateInput`. | [48951476837](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/48951476837) |
| `ffa1d05` | Update `Card` and add `DataTable`, `Pagination`, `FilterToolbar`, `Breadcrumbs`, `EmptyState`, `Skeleton`, and `ErrorState`. | [48951919135](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/48951919135) |
| `086d9a9` | Add `Modal`, `ConfirmDialog`, `DropdownMenu`, `Toast` store, and `<Toaster />` overlays with subtle glass surfaces. | [48952470001](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/48952470001) |
| `a7eb90d` | Restyle `AppShell` with navy/graphite sidebar, grouped sections, account menu dropdown, and `max-w-content` workspace container. | [48953203514](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/48953203514) |
| `d598c32` | Add R1 shared component Jest tests (57 total passing) and development-only component preview page. | [48953750730](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/48953750730) |
| `bc4fc30` | Add R1 design system specification and Chromium QA evidence. | [48955330668](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/48955330668) |

## Frontend restyle R2a (sidebar, header, light/dark/system theme, dark tokens)

R2a implemented the `light` / `dark` / `system` theme system with pre-paint no-flash initialization, WCAG AA `.dark` contrast tokens, frosted glass strictly on shell chrome (`.chrome-header`, `.chrome-sidebar`) and overlays while keeping content tables/cards/forms opaque, `Theme` dropdown in `AppShell`, and `localStorage` sidebar collapse persistence (without adding placeholder global search or notifications or loosening CSP). Full 21-step Light QA across `1920`, `1440`, `1280`, and `390 px` plus Dark theme `1280`/`390 px` contrast and layout checks passed in Chromium ([R2a verification](qa/restyle-r2a/README.md)).

| Commit | Change | CI run |
| --- | --- | --- |
| `b7248df` | Calibrate WCAG AA `.dark` semantic/brand tokens and add chrome glass variables (`tokens.css`, `globals.css`, `crm-tokens.css`). | [48957163504](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/48957163504) |
| `319e500` | Add `lib/theme.ts`, synchronous `THEME_INIT_SCRIPT`, `ThemeProvider`, and `try/catch` sidebar persistence in `workspace-store.ts`. | [48957727839](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/48957727839) |
| `6f7ea20` | Add `Theme` selector (`Light`, `Dark`, `System`) and `.chrome-header`/`.chrome-sidebar` frosted surfaces to `AppShell`. | [48958277392](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/48958277392) |
| `4779e04` | Add R2a theme, no-flash init, and persistent sidebar Jest coverage (61 total passing). | [48958805966](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/48958805966) |
| `913e9ff` | Record R2a theme, chrome, and dark contrast verification docs and screenshots. | [48960999986](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/48960999986) |

## Frontend restyle R2b (Deals list, Board, analytics strip, detail, new, close Modal)

R2b migrated `DealClose` onto the shared frosted-glass `Modal` (eliminating the pending-lookup DOM detachment race), migrated `DealFeedback` onto `ErrorState` and `Delete deal` onto `ConfirmDialog`, added the Board-only per-currency `DealAnalyticsStrip` labelled `"visible to you"` without weighted estimates, and restyled the Deals Board, Deals List (`DataTable` + `Pagination`), New Deal, Deal Detail, and `DealFields` onto opaque R1/R2a tokens while preserving all drag, keyboard move, Load more, conflict reload, and Close/Reopen RBAC behavior. Full 21-step Light QA and Dark `1280`/`390 px` contrast checks passed in Chromium ([R2b verification](qa/restyle-r2b/README.md)).

| Commit | Change | CI run |
| --- | --- | --- |
| `2cc8975` | Move `DealClose` onto shared `Modal`, `DealFeedback` onto `ErrorState`, and add pending-account Modal test. | [48962985088](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/48962985088) |
| `5504870` | Add `DealAnalyticsStrip` (per-currency visible-to-you, Board-only) and restyle Deals Board & List pages. | [48963637829](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/48963637829) |
| `9f166d7` | Restyle `DealFields`, `NewDealPage`, and `DealPage` onto opaque Cards, Breadcrumbs, Inputs, and `ConfirmDialog`. | [48964157942](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/48964157942) |
| `6b7c36f` | Add Jest tests for multi-currency analytics strip, List view strip hiding, and deal deletion confirm modal (64 total passing). | [48964670615](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/48964670615) |
| `ba138e1` | Record R2b Deals restyle and Light/Dark Chromium QA documentation and screenshots. | [48967624866](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/48967624866) |

## Frontend restyle R2c

The Leads (list, create, edit, detail, Convert `Modal`), Contacts (list, create/edit, detail), Companies (list, create/edit, detail), and `DateInput` Chromium fix completed across 5 implementation/test commits:

| Commit | Change | CI run |
| --- | --- | --- |
| `5c79de3` | Remove duplicate calendar icon SVG from `DateInput` and sync `color-scheme` light/dark in `tokens.css`. | [48969126821](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/48969126821) |
| `ae194ff` | Restyle Leads list, create/edit forms, detail page, and Convert `Modal` with `ErrorState`, `ConfirmDialog`, and `Toast`. | [48970591913](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/48970591913) |
| `3db605b` | Restyle Contacts list and detail pages onto shared table, form sections, `ConfirmDialog`, and `Toast`. | [48971178722](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/48971178722) |
| `a94b792` | Restyle Companies list and detail pages with `ConfirmDialog` soft-delete 409 guard and `Toast`. | [48971751767](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/48971751767) |
| `f4863b8` | Add R2c loading, empty, error, pending Convert `Modal`, `ConfirmDialog`, and Sales Rep gating Jest tests (17 suites / 70 tests passing). | [48972646859](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/48972646859) |
| `d60d028` | Record R2c Leads, Contacts, Companies restyle and Chromium QA documentation and screenshots. | [48974375209](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/48974375209) |

## Frontend restyle R2d (Pipelines settings, Sources & Tags, `/dev/components` 404, Dashboard overview)

R2d completed the remaining CRM configuration surfaces (`crm/settings/pipelines` and `crm/settings`), excluded `/dev/components` from production builds (`HTTP 404` under `next start`, `HTTP 200` under `next dev`), updated `/dashboard` to neutral overview wording, added `docs.zip` to `.gitignore`, and expanded Jest coverage to 75 passing tests:

| Commit | Change | CI run |
| --- | --- | --- |
| `cd9596a` | Add `docs.zip` to `.gitignore`. | [48976316358](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/48976316358) |
| `910420b` | Exclude `/dev/components` (`page.dev.tsx` + `pageExtensions`) from production builds (`404` in `next start`, `200` in `next dev`). | [48977054420](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/48977054420) |
| `3109e23` | Restyle Pipelines & Stages (`/crm/settings/pipelines`) with swatches, `Open`/`Won`/`Lost` Badges, `ConfirmDialog`, `Toast`, `Skeleton`, `EmptyState`, and `ErrorState`. | [48977493608](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/48977493608) |
| `d0ae907` | Restyle CRM Sources & Tags (`/crm/settings`) with tag color swatches, `Active`/`Inactive` Badges, `ConfirmDialog`, `Toast`, and section states. | [48977801152](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/48977801152) |
| `4fe7952` | Replace stale Phase 1 description on `/dashboard` with neutral workspace overview wording. | [48978321385](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/48978321385) |
| `97a2eb1` | Add R2d Jest tests for Pipelines and Sources/Tags loading, empty, error `Retry`, `ConfirmDialog`, and Sales Rep access denial (17 suites / 75 tests passing). | [48978636241](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/48978636241) |
| `dddba8a` | Record R2d CRM settings, `/dev/components` `404`, and Chromium QA docs/screenshots. | [48979321173](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/48979321173) |

## Frontend restyle R3a (Pattern audit, Login/Register, Dashboard, Organizations & Branches, Profile & Sessions)

R3a completed the `docs/PROJECT_STATUS.md` refresh and restyled the authentication, overview, workspace/branch, and profile/session screens using the shared design system (`Breadcrumbs`, `PageHeader`, `Card`, `Badge`, `Skeleton`, `EmptyState`, `ErrorState`, `ConfirmDialog`, and `Toast`):

| Commit | Change | CI run |
| --- | --- | --- |
| `e92a63a` | Audit and escape hyphens in `#sourceCode` and `#roleSlug` Chromium `v`-mode validation patterns (17 suites / 77 tests passing). | [48981365406](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/48981365406) |
| `e15508a` | Update `PROJECT_STATUS.md` baseline, missing commits, Phases 2C–13 roadmap table, and pending work. | [48981704701](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/48981704701) |
| `651e626` | Restyle Login and Register pages with grouped fields, inline validation hints, and `ErrorState` banner. | [48982040838](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/48982040838) |
| `2ce5ca6` | Restyle `/dashboard` into four real-data summary cards with `Skeleton` and `ErrorState` `Retry`. | [48982347362](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/48982347362) |
| `1e899d7` | Restyle `/settings/organizations` with `EmptyState`, `Skeleton`, `ErrorState` `Retry`, `Badge`, and `Toast`. | [48982615042](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/48982615042) |
| `955136b` | Restyle `/settings/profile` with `Current Session` `Badge`, `Skeleton`, `EmptyState`, `ErrorState`, `Toast`, and `ConfirmDialog` revoke. | [48983013926](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/48983013926) |
| `000b504` | Add R3a login error/mode-reset, Dashboard, Organizations, and session revoke `ConfirmDialog` Jest tests (18 suites / 81 tests passing). | [48983474137](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/48983474137) |
| `ae43655` | Record R3a platform pages restyle and Light/Dark Chromium QA documentation and screenshots. | [48984271790](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/48984271790) |

## Frontend restyle R3b (Users & Invites, Roles & RBAC, Audit Logs)

R3b completed the remaining platform administration views onto the shared design system (`Breadcrumbs`, `PageHeader`, `FilterToolbar`, `DataTable`, `Pagination`, `Badge`, `Skeleton`, `EmptyState`, `ErrorState`, `ConfirmDialog`, `Modal`, and `Toast`):

| Commit | Change | CI run |
| --- | --- | --- |
| `139fe70` | Restyle `/settings/users` with `ConfirmDialog` guards (role replacement/removal, member suspend, invitation revoke), `Toast`, `Skeleton`, and `EmptyState`. | [48985118601](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/48985118601) |
| `8448c6b` | Restyle `/settings/roles` with module-grouped collapsible permissions, `SearchField` checklist filtering, and `System` `Badge`s. | [48985542305](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/48985542305) |
| `d10f96e` | Restyle `/settings/audit-logs` with `FilterToolbar`, `DataTable`, `Pagination`, and API-only event detail `Modal`. | [48986052890](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/48986052890) |
| `88cc6f9` | Add R3b Jest tests covering Users & Invites states/`ConfirmDialog`, Roles grouping/filter/validation, Audit Logs states/detail `Modal`, and Sales Rep access denial (19 suites / 86 tests passing). | [48986863589](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/48986863589) |
| `971df13` | Align Audit Logs action placeholder with the `invitation.created` backend event name. | [48988843870](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/48988843870) |

## 2C backend verification

The live infrastructure job verified composite tenant foreign keys, CHECK constraints, populated RLS, same-version task races, Rep A and Rep B visibility, lifecycle and lead rules, CLI backfill, and migration reversibility. [Live CI run 49003312655](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/49003312655)

Local Ruff and strict mypy passed. Local pytest reported 81 passed and 45 skipped with `DEBUG=false` and the in-process Redis fallback. The initial run reproduced the SMTP failure with `DEBUG=true` and an invitation rate-limit failure with Redis connected. The 11 targeted live PostgreSQL tests passed. The local database was already at `20261211_0013`. `alembic upgrade head` succeeded, and both local `--all-orgs` passes processed 145 active organizations with zero additions. The live regression restored grants for a test organization without 2C grants and verified that its second run added nothing.

| Commit | Change | CI run |
| --- | --- | --- |
| `37aad13` | Finalized 2C plan decisions. | [48993178212](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/48993178212) |
| `adde89c` | Added the permission catalog, role grants, and backfill. | [48994735803](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/48994735803) |
| `81c163f` | Added migration 0013, models, and the migration head assertion. | [48995612905](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/48995612905) |
| `14cef2f` | Added note and activity endpoints. | [48996765849](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/48996765849) |
| `93f59e5` | Added task endpoints and lifecycle. | [48997748892](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/48997748892) |
| `4be0c7e` | Added the combined timeline. | [48998207294](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/48998207294) |
| `4ab35e4` | Added lifecycle hooks and task bulk reassignment. | [48998786161](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/48998786161) |
| `122613e` | Enforced atomic bulk reassignment visibility for all five entity types. | [49001239919](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/49001239919) |
| `db5f861` | Rechecked parent visibility on note and activity replay, with task replay regression coverage. | [49001592442](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/49001592442) |
| `1801087` | Standardized parent-first task locking and verified PATCH against concurrent deal deletion. | [49002009392](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/49002009392) |
| `8e802f8` | Distinguished omitted task assignees from explicit null. | [49002297560](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/49002297560) |
| `9521dd5` | Documented version preconditions, bulk visibility, and replay. | [49002951167](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/49002951167) |
| `643612c` | Added live acceptance tests and the 0013 to 0012 to 0013 migration cycle. | [49003312655](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/49003312655) |
| `e9f975e` | Preserved correct replays for task keys stored before the fingerprint change. | [49003682560](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/49003682560) |

## 2C frontend verification

| Commit | Change | CI run |
| --- | --- | --- |
| `13f59e7` | Added tenant-scoped activity, note, task, and timeline clients, mutation contracts, and organization-switch cache tests. | [49006102147](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/49006102147) |
| `0448521` | Added the Tasks workspace, permission-gated navigation, filters, lifecycle actions, and shared editors. | [49006919770](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/49006919770) |
| `b0d02ab` | Embedded permission-aware timelines on all four CRM detail pages. | [49007224353](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/49007224353) |

Local Jest reported 101 passing tests, including the original 86. The production preview route returned HTTP 404. Chromium results, responsive measurements, and dark-theme screenshots are recorded in the [frontend verification report](qa/2c-frontend-verification.md).

## 2D backend verification

The report API reuses the existing CRM row scopes. Live PostgreSQL acceptance with `app_runtime` covered two populated tenants, opted-in Sales Reps, hidden-fact invariance, null sections, generic filter errors, the 5,000-row CSV cap, shared Redis limiting, sanitized audit events, backfill idempotency, and query timeout rollback. All eight GET request schemas were checked against the plan, including which routes support pagination.

The local database reported Alembic head `20261211_0013`. Catalog seeding added two permissions. The first active-organization backfill processed 179 organizations and added 895 grants. The second processed 179 and added zero permissions, roles, or grants. Deployment runs the catalog-only step before application startup and applies the grant backfill to active tenants.

Local Ruff, strict mypy, and all six targeted live 2D tests passed. The latest full local pytest run reported 87 passed, 52 skipped, and four Phase 1 failures. The invitation rate-limit and SMTP configuration failures reproduced with the existing Redis state and `DEBUG=true`. The organization-isolation and RBAC/invitation tests passed on a targeted rerun. The regular CI backend and live infrastructure jobs passed.

| Commit | Change | CI run |
| --- | --- | --- |
| `5509edd` | Finalized the backend plan decisions. | [49089114758](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/49089114758) |
| `0128be0` | Added role grants, catalog readiness, deployment seeding, and backfill. | [49089557031](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/49089557031) |
| `e4472e5` | Added shared query validation, UTC windows, and visible fact projections. | [49089920510](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/49089920510) |
| `f1d7e6d` | Added overview and paginated lead-source reporting. | [49090256417](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/49090256417) |
| `eadf353` | Added the pipeline funnel and engagement reports. | [49090601705](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/49090601705) |
| `e79abf3` | Added CSV exports, Redis outage handling, and export audits. | [49090994597](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/49090994597) |
| `e8ead78` | Verified report contracts under PostgreSQL RLS. | [49091315262](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/49091315262) |
| `f88d30b` | Added the separate non-blocking report performance workflow. | [49091635994](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/49091635994) |
| `5a1fbbf` | Disabled PostgreSQL JIT within engagement transactions after measuring compilation overhead. | [49092084813](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/49092084813) |

The performance workflow seeds 100,000 leads, deals, tasks, and activities each. It measures both JSON and CSV with broad and narrow grants over 30- and 366-day windows. The first run measured engagement JSON p95 between 569.9 and 626.9 ms against the 500 ms budget. The plans attributed about 500 ms per engagement query to JIT compilation. [Initial execution plans](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/49091635439/artifacts/16666792384)

After the engagement change, all 32 scenarios met their budgets. The highest JSON p95 was 257.3 ms and the highest CSV p95 was 427.9 ms, both for broad 366-day engagement. The artifact contains all latency measurements, deployed indexes, and 32 `EXPLAIN (ANALYZE, BUFFERS)` plans collected under `app_runtime`. [Passing benchmark](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/49092084782) · [Execution-plan artifact](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/49092084782/artifacts/16667116929)

## 2D frontend verification

Reports reuse the established tenant query prefix and organization-switch cancellation and cache clearing. The route and the sidebar require report read plus a supported domain read. Chromium verified reports access for Organization Admin, Sales Manager, Read-Only, default Sales Rep, and an opt-in Sales Rep. The 21-step CRM regression passed, including three focused reruns. [Browser evidence](qa/2d-frontend-verification.md)

| Commit | Change | CI run |
| --- | --- | --- |
| `6c11b7d` | Added abortable report reads, typed CSV clients, and tenant-scoped query options. | [49096046335](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/49096046335) |
| `c31ffd6` | Added the guarded Reports workspace, UTC dates, panels, charts, and exports. | [49096644440](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/49096644440) |
| `081257d` | Added Jest tests covering report access, filters, N/A rates, export gating/errors, source pagination, and org-switch cancellation (23 suites / 114 tests passing). | [49097129689](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/49097129689) |

## Open verification risks

- Earlier browser QA findings on 12 December 2026 ([Browser QA report](qa/2a-2b-browser-test.md)) — page overflow, sidebar shrinking, clipped `Sign Out`, Chromium slug regex error, `/favicon.ico` 404, and alternate-port CSP — are resolved and verified in Chromium ([layout fix verification](qa/layout-fix/README.md) and [R1 verification](qa/restyle-r1/README.md)).
- Local verification depends on the local `.env`, Redis test state, and PostgreSQL extensions, including pgvector. The combined SQLite and live 2B test run passed with a separate local Redis database after isolating the SQLite fixtures.
- Deal-only custom roles need the corresponding account or contact read permission to use those optional directory lookups.

- The CRM roadmap and 2B frontend contract are in [the Phase 2 plan](crm/phase2-plan.md) and [section 8 of the 2B plan](crm/phase2b-plan.md#8-api-design-audit-events-frontend-testing--migration-plan).

## 2E backend verification

### Deployment Order

1. **Provision `tenant_discovery` role (bootstrap admin):** Fresh databases run `database/schemas/001_init_roles.sh`; existing databases run `scripts/provision-tenant-discovery.ps1` / `scripts/provision-tenant-discovery.sql` once using bootstrap admin credentials.
2. **Migrate (`db_migrator`):** Run `alembic upgrade head` (applies `20261213_0014_sales_core`). On brand-new databases where `public.organizations` did not exist during step 1, re-run `scripts/provision-tenant-discovery.sql` after migrating so `SELECT (id, status, deleted_at) ON public.organizations` is granted cleanly.
3. **Seed permission catalog:** Run `python -m app.scripts.backfill_sales_2e --catalog-only`.
4. **Deploy:** Start FastAPI (`app_runtime`) and Celery Beat/workers.
5. **Backfill active tenants:** Run `python -m app.scripts.backfill_sales_2e --all-orgs`.

### Schema & Behavioral Implementation Notes

- **Renamed sequence table:** Implemented as `sales_number_sequences` in migration `20261213_0014_sales_core` (replacing the earlier `sales_document_sequences` draft name) with per-tenant UTC calendar-year numbering (`QT-YYYY-NNNNNN`, `SO-YYYY-NNNNNN`).
- **Deal-line `DELETE` response (`200 OK`):** `DELETE /api/v1/crm/deals/{deal_id}/lines/{line_id}` requires query parameter `deal_expected_version` and returns `200 OK` (`DealLinesCollectionRead`) rather than `204 No Content`, so callers immediately receive updated `deal_version`, `deal_amount`, and compacted line numbers.
- **Celery fan-out & idempotency cleanup fix:** Replaced zero-tenant sweeps with `tenant_discovery` read-only organization discovery (`crm.dispatch_cleanup_expired_idempotency_keys`, `sales.dispatch_expire_overdue_quotations`) enqueueing isolated per-tenant `app_runtime` tasks (`crm.cleanup_expired_idempotency_keys_for_tenant`, `sales.expire_overdue_quotations_for_tenant`). Both fail loudly without secrets when credentials/connectivity are absent, isolate failures per tenant, and record system-actor (`actor_user_id=None`) audit logs (`system.idempotency_keys.cleaned_up`, `sales.quotation.expired`).
- **Validation error serialization:** Fixed `app/core/exceptions.py` (`_sanitize_validation_errors`) so `Decimal` bounds in Pydantic validation errors return HTTP `422` cleanly instead of `500`.

### 2E Backend & Hardening Commits

| Commit | Change | CI run |
| --- | --- | --- |
| `cd01bde` | Finalized 2E amendments A–I in `phase2e-plan.md`. | [49110658303](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/49110658303) |
| `e2308ed` | Added 23 `SALES_2E_PERMISSIONS`, readiness check, and `backfill_sales_2e.py`. | [49111405931](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/49111405931) |
| `4aa9ea1` / `0fc1a00` | Added migration `20261213_0014_sales_core`, SQLAlchemy models, perf CI seed, and live schema/RLS tests. | [49112643305](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/49112643305) |
| `b43c412` | Added `ROUND_HALF_UP` money math, price resolution fall-through, and UTC numbering. | Pre-release piece |
| `b812206` | Added Products, Price Books, Entries, and `/pricing/resolve` endpoints. | Pre-release piece |
| `637e800` | Added CRM deal line items and active-line `amount`/`currency` lock. | Pre-release piece |
| `90af7d0` | Added versioned quotations, `copy_deal_lines`, and daily UTC expiry logic. | Pre-release piece |
| `2d5d993` | Added Sales Orders, quote conversion, AR invoicing handoff, and Phase 3 hooks. | Pre-release piece |
| `241505b` | Added member deactivation unassignment and `/sales/ownership/reassign`. | Pre-release piece |
| `ba964ef` / `5ba4548` | Added live PostgreSQL concurrency & non-disclosure matrix tests and handoff scope fix. | [49117468080](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/49117468080) |
| `8b4d21f` / `8f492eb` | Provisioned `tenant_discovery` role, per-tenant Celery fan-out, `/health/ready` check, and live multi-tenant tests. | [49136525218](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/49136525218) |
| `4e7a65c` | Synced `phase2e-plan.md` §§3, 6, 7.1 route-permission tables and added catalog coverage test. | [49137154194](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/49137154194) |
| `35a249f` | Added live PostgreSQL test for price book quantity tiers and book currency inheritance. | [49137522293](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/49137522293) |
| `5dc73d4` | Added 2E coverage-matrix gap tests and JSON-safe `Decimal` `422` error serialization. | [49138245419](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/49138245419) |

## 2E frontend verification

Sales 2E frontend reuses R1/R2 shared tokens, components, `Idempotency-Key` intent handling, `expected_version` `409` reload recovery, strict permission/route gating across all 23 Sales permissions, and non-summing per-currency money formatting.

| Commit | Change | CI run |
| --- | --- | --- |
| `d55d664` | Added Sales 2E TypeScript DTOs, typed API service client (all 44 endpoints), tenant-scoped React Query hooks, and org-switch/Idempotency-Key unit tests. | [49144653080](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/49144653080) |
| `fdbd205` | Added permission-gated Sales sidebar navigation, `SalesRouteGuard`, decimal money formatters, status badges, and Jest navigation tests. | [49145765813](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/49145765813) |
| `7177b71` | Added Products, Price Books, and Price Book Detail (quantity tiers) pages plus catalog tests. | [49146852745](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/49146852745) |
| `424e12e` | Added `DealLinesPanel` inside `/crm/deals/[id]` with resolved pricing, `override_price` gating, active-line `Amount`/`Currency` lock, and tests. | [49147622866](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/49147622866) |
| `da37346` | Added shared line/reassign modals and Quotations list, new, detail, revision history, accept/reject/cancel, and convert-to-order pages plus tests. | [49148717781](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/49148717781) |
| `4c5d704` | Added Sales Orders list, new, detail (confirm, cancel, AR invoicing handoff snapshot), immutable lock state, and tests. | [49149592780](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/49149592780) |
| `58aa936` / `8642d39` | Documented 2E frontend completion and pending live Chromium QA status in `PROJECT_STATUS.md` and `design-system.md`. | [49154140525](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/49154140525) / [49155882019](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/49155882019) |
| `d084237` | Aligned frontend line-total preview with backend two-step `ROUND_HALF_UP` rounding and awkward-decimal Jest parity tests. | [49156221246](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/49156221246) |
| `a18b049` | Cleared stale local draft edits on quotation/order `409 Reload` and header save with regression tests. | [49166686308](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/49166686308) |
| `b004bfd` | Added synchronous `runOnce` lock inside `useIdempotencyIntent` to prevent duplicate same-tick idempotent submits while preserving retry keys. | [49167597471](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/49167597471) |

Live Chromium QA against scratch `business_suite_qa` (`33/33` assertions passed across Admin, Sales Manager, Sales Rep 1/2, Read-Only, Custom `override_rep`, Org B Admin, and Org A <-> Org B switching) alongside `eslint`, `tsc --noEmit`, `29` Jest suites / `141` passing tests, and `/dev/components` production `404` completed Phase 2E frontend verification ([Phase 2 Live QA Report](qa/phase2-live-qa-report.md)).

## 3A verification (Inventory Core & Sales 2E Reservations)

Phase 3A implements migration `20261214_0015_inventory_core` (revision `20261214_0015`), `backfill_inventory_3a.py`, `MAIN` warehouse auto-bootstrap, append-only stock ledger, weighted-average cost tracking, Sales Order confirmation/cancellation stock reservations, inter-warehouse two-step transfers, permission-gated `/inventory/*` screens, Sales Order warehouse/shortage/reservation panels, and Organization Admin `allow_negative_stock` policy toggle. See [Phase 3 Plan](phase3/phase3-plan.md) and [Phase 3A Live QA Report](qa/phase3a-live-qa-report.md).

| Commit | Change | CI run |
| --- | --- | --- |
| `ee23188` | Enforced Sales Order visibility scoping on reservation list/detail/release endpoints. | [49369580205](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/49369580205) |
| `5369763` | Added Phase 3A frontend TypeScript DTOs, API clients, tenant-scoped React Query hooks, route guard, and `ShortageTable` / `InventoryFeedback` helpers. | [49370968156](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/49370968156) |
| `9ddb0b8` | Added permission-gated Inventory sidebar navigation and all `/inventory/*` routes. | [49556207876](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/49556207876) |
| `0fa602f` | Integrated Sales Order confirm warehouse selector, `409` shortage table, reservation panel, and admin-only `allow_negative_stock` toggle. | [49557649324](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/49557649324) |
| `bae72b5` | Added Phase 3A Jest suites for RBAC gating, double-click idempotency, `409` reload, shortages, negative-stock toggle, and org-switch cache isolation (`31` suites / `151` tests). | [49559602390](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/49559602390) |
| `f38ae66` | Serialized warehouse `address` JSONB dict payloads cleanly, formatted object addresses safely in JSX, guarded optional transfer warehouse names, and added Jest regression (`31` suites / `152` tests). | [49569451834](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/49569451834) |
| `f1f31eb` | Recorded Phase 3A live Chromium QA report (`26/26` assertions, `32/32` Light/Dark responsive checks) and updated project status. | [49582158712](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/49582158712) |

Live Chromium QA against reused scratch `business_suite_qa` (preserving Phase 2 QA data while running `alembic upgrade head`, idempotent backfills, and fresh Inventory QA A/B tenants) passed `26/26` assertions across Admin, Sales Manager, Sales Rep 1/2, Read-Only, Org B Admin, org switching, concurrency last-unit race, three manual math verifications, and `32/32` Light/Dark `1440`/`390 px` responsive checks (`0` console errors, `0` HTTP `5xx`, `/dev/components` HTTP `404`).

## 3B backend verification (Procurement Core & Inventory WAC Integration)

Phase 3B backend implements migration `20261215_0016_procurement_core` (revision `20261215_0016`), 25 `PROCUREMENT_3B_PERMISSIONS`, `/health/ready` procurement permission check, `backfill_procurement_3b.py` (`--catalog-only`, `--tenant-id`, `--all-orgs`), single-authority WAC transitions (`valid`/`incomplete`/`uninitialized`) and dispatch-time transfer cost preservation, `delete_warehouse`/`delete_product` 3B open-document guards, Suppliers (`SUP`), Purchase Requisitions (`PR-YYYY-NNNNNN`), Purchase Orders (`PO-YYYY-NNNNNN`), Goods Receipts (`GRN-YYYY-NNNNNN`), append-only Return-to-Supplier reversals (`RTS-YYYY-NNNNNN`) separating `commercial_unit_cost` from `valuation_unit_cost`, Segregation of Duties (`allow_self_approval_procurement`), `Idempotency-Key` replay reauthorization, `docs/api/openapi.json` snapshot, real-payload HTTP contract tests, and live PostgreSQL RLS/concurrency integration suites. Deployment requires pre-upgrade backup, `alembic upgrade head`, `backfill_procurement_3b --catalog-only` prior to app startup, `/api/v1/health/ready` verification, and `--all-orgs` backfill (see `docs/phase3/phase3b-plan.md` §10.3).

| Piece / Commit | Change | CI run |
| --- | --- | --- |
| Docs approval (`0b1a592`) | Recorded final Phase 3B backend approval, WAC/lock safeguards, and deployment order in `phase3b-plan.md`. | [49602459812](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/49602459812) |
| Piece 1 (`4b51e8f`) | Added 25 `PROCUREMENT_3B_PERMISSIONS`, canonical role mappings, `/health/ready` check, and `backfill_procurement_3b.py`. | [49603603358](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/49603603358) |
| Piece 2 (`b318ff6`) | Added migration `20261215_0016_procurement_core`, 10 `proc_*` models, `FORCE RLS`, `uq_inv_stock_ledger_tenant_id_id`, org procurement settings, and live schema/RLS tests. | [49606730931](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/49606730931) |
| Piece 3 (`463b00d`) | Implemented single-authority WAC (`compute_next_wac_state`), safe historical replay, unbackfilled conservative guard, and dispatch-time transfer cost preservation. | [49607875286](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/49607875286) |
| Piece 4 (`a658e33` / `aded608`) | Added procurement math/locking helpers, UTC numbering, Suppliers & Requisitions services, 3A/2E open-doc delete guards, and unit tests. | [49613644292](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/49613644292) |
| Piece 5 (`8b2f211`) | Added Purchase Order lifecycle (`draft`→`approved`→`sent`→`closed`/`cancelled`), `convert-to-po`, SoD guards, and CSV export. | [49615053116](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/49615053116) |
| Piece 6 (`aa895a6`) | Added GRN receiving, over-receipt tolerance, duplicate-SKU line locking, immutable RTS reversals (`RTS-YYYY-NNNNNN`), and unit suite. | [49616114826](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/49616114826) |
| Piece 7 (`a130617`) | Added 33 FastAPI endpoints under `/api/v1/procurement`, `extra="forbid"` request enforcement, `docs/api/openapi.json` snapshot, AST length checks, and live HTTP contract tests. | [49617505822](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/49617505822) |
| Piece 8 (`cb615ae` / `9b8e912`) | Added `test_procurement_3b_live_rls.py` (live PG concurrency double-post/over-receipt/RTS/convert races, hidden-record `404` matrix, SoD, delete lock safety, backfill/WAC idempotency) and updated `PROJECT_STATUS.md`. | [50071326145](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/50071326145) |
| Status docs (`7d66e5a`) | Recorded verified Piece 8 commits and CI run `50071326145` in `PROJECT_STATUS.md`. | [50072795825](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/50072795825) |

## 3B hardening & frontend verification

Step 1 backend hardening added WAC edge-case coverage (`'incomplete'`/`'uninitialized'` receipts, cross-currency `409` & drain-to-zero way out, live PostgreSQL realistic pre-3B backfill parity & idempotency), concurrent delete-guard race tests (`create_po`/`create_pr` vs `delete_product`/`delete_warehouse`), documented single-admin SoD & audited settings toggle, role × field visibility HTTP assertions across all five default roles, and `approve`/`send`/`post`/`reverse` `422` payload mismatch replay tests. Step 2 frontend implemented `/procurement/suppliers`, `/procurement/requisitions`, `/procurement/orders`, `/procurement/receipts` (with inline `RTS` reversals), Organization Settings `"Procurement Policy"`, `useIdempotencyIntent/runOnce` + `expected_version` `409` reload state reset, `OpenAPI` ↔ TypeScript AST contract suite (`32/32`), and `35` Jest suites (`196/196` tests) + `next build` (`38` routes). Live Chromium QA is deferred to the next step.

| Piece / Commit | Change | CI run |
| --- | --- | --- |
| Hardening docs & unit/HTTP (`411e3c6`) | Documented WAC rules, SoD single-admin flow, role visibility table, and delete-guard `READ COMMITTED` proof in `phase3b-plan.md`; added WAC, SoD, role-matrix, and `422` replay tests. | [50082404578](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/50082404578) |
| Live PG hardening (`da13da6`) | Added live PG realistic pre-3B opening/adjustment/transfer WAC backfill parity & idempotency test and all four concurrent product/warehouse delete-guard race tests. | [50083761268](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/50083761268) |
| Frontend F1 (`ac8ea1d`) | Added 3B TypeScript DTOs, `OrganizationSetting` procurement policy fields, all 33 typed HTTP clients, tenant-scoped React Query hooks, helpers/guards, and TypeScript AST ↔ `openapi.json` contract suite. | [50085064473](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/50085064473) |
| Frontend F2 (`155d99b` / `c9d8442`) | Added permission-gated `"Procurement"` sidebar section, Organization Settings `"Procurement Policy"` card (`tolerance` + `allow_self_approval_procurement`), Suppliers list/detail pages, and scoped 3A org-settings switch query. | [50087970764](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/50087970764) |
| Frontend F3 (`c169c72`) | Added Purchase Requisitions list & detail pages (own-record notice, `suggested_supplier_id` gating, draft edits with `409` reload reset, Submit/Approve/Reject/Convert-to-PO dialogs). | [50089373522](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/50089373522) |
| Frontend F4 (`56e1cfe`) | Added Purchase Orders list & detail pages (service non-receivable badges, per-line tolerance & max receivable display, draft edits, Approve/Send/Cancel/Close lifecycle dialogs, CSV export). | [50090510709](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/50090510709) |
| Frontend F5 (`b297fb6`) | Added Goods Receipts list & detail pages (partial receiving, per-line SKU over-receipt errors, immutable posted banner, inline Return-to-Supplier modal & `RTS` commercial vs valuation cost table, CSV export). | [50091960586](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/50091960586) |
| Frontend F6 (`ecdfa56`) | Added Jest suites for 5-role RBAC gating, `44 px` touch targets, double-click idempotency, `409` reload edit reset, SoD `403` message, over-receipt per-line errors, CSV gating, and org-switch cache isolation (`35` suites / `196` tests). | [50093298245](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/50093298245) |
| QA prep & docs (`96f2c90`) | Recorded 3B hardening & frontend commit/CI table and updated `PROJECT_STATUS.md`. | [50095431657](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/50095431657) |
| Live QA bug fix (`7236b5d`) | Refreshed `InvStockBalance.updated_at` in `apply_stock_movement` after `flush` to prevent same-timestamp `onupdate` `MissingGreenlet` `500`, with TDD regression test. | [50104227353](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/50104227353) |

Live QA against isolated `business_suite_qa` (`9/9` API/WAC/concurrency groups + `18/18` Chromium QA checks across `Admin`, `Sales Manager`, `Sales Rep 1/2`, `Read-Only`, `Member`, and `Org A`/`Org B`, `40/40` Light/Dark `1920/1440/1280/390 px` responsive checks with zero overflow and `>= 44 px` mobile controls, `/dev/components` HTTP `404`, zero console/page/`5xx` errors) verified **Phase 3B Procurement DONE** ([Phase 3B Live QA Report](qa/phase3b-live-qa-report.md)).

## 3C backend verification (Core Finance & General Ledger)

Phase 3C backend implements the fail-closed QA target safety guard (`app/core/db_target_guard.py`), approved Decisions #1–#12 & Amendments A–H ([Phase 3C Plan](phase3/phase3c-plan.md)), 16 `FINANCE_3C_PERMISSIONS` (Admin-only default), `/health/ready` `finance_permissions` probe, `backfill_finance_3c.py`, migration `20261216_0017_finance_gl_core` (head `20261216_0017`) with `FORCE RLS`, parent-locking immutability triggers, deferred balance/reciprocal-reversal constraint triggers, and global `CHECK (false)` fail-closed downgrade guards.

| Piece / Commit | Change | CI run |
| --- | --- | --- |
| Plan draft (`e1c6b44`) | Initial Phase 3C GL plan, safety review & checklist, and open decisions. | [50618034044](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/50618034044) (green) |
| Decisions (`512fa7f`) | Locked Decisions #1–#12 and Mandatory Corrections A–H in `phase3c-plan.md`. | [50619093608](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/50619093608) (green) |
| Safety guard (`5fbe02d`) | Added `db_target_guard.py`, `DISABLE_DOTENV`/`QA_MODE`, Alembic/discovery hooks, and 21 unit tests. | [50619296534](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/50619296534) (green) |
| Piece 1 (`d663b40`) | Added 16 `FINANCE_3C_PERMISSIONS`, `/health/ready` probe, `backfill_finance_3c.py`, CI catalog step, and tests. | [50619564933](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/50619564933) (green) |
| Piece 2 (`94fc8f6`) | Added migration `20261216_0017_finance_gl_core`, 6 `fin_*` models, `organization_settings` fields, triggers, and head assertion. | [50619860394](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/50619860394) (`I001` fixed in `74d938b`) |
| Piece 3 (`74d938b`) | Added `common.py`, SMB COA template, numbering, schemas, `coa_service.py`, `periods_service.py` (fixed `I001`). | [50620102411](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/50620102411) (superseded) |
| Piece 4 (`5dd4632`) | Added draft journal CRUD, exact money bounds, anti-forgery, and `JE-YYYY-NNNNNN` numbering. | [50620203451](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/50620203451) (superseded) |
| Piece 5 (`d74dc5a`) | Added posting, SoD, soft/hard period controls, and trigger-safe reciprocal reversals. | [50620309855](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/50620309855) (superseded) |
| Piece 6 (`6e20e6d`) | Added Trial Balance, GL, P&L, Balance Sheet (multi-year retained earnings), and CSV exports. | [50620433790](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/50620433790) (superseded) |
| Piece 7 (`ade6ca3`) | Added `post_system_journal_entry` contract, 27-route `finance/router.py`, and regenerated `docs/api/openapi.json`. | [50620619733](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/50620619733) (backend & live PG green; TS contract lag fixed in `604b71f`) |
| Piece 8 (`a69a86b`) | Added unit & live PostgreSQL acceptance suites and `updated_at` post-flush refresh fixes. | [50621105204](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/50621105204) (backend green; RLS test fixture & TS lag fixed in `604b71f`) |
| Fix (`604b71f`) | Synced `OrganizationSetting` TS contract fields and pre-set `tenant_id` context in live RLS fixture. | [50621552992](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/50621552992) (all 3 jobs green) |

**Deferred / Not Run:** Live Chromium QA across Light/Dark and `1920/1440/1280/390 px` viewports for Phase 3C frontend and Phase 3D AR/AP are intentionally deferred. Local `business_suite_qa` migration/backfill execution was not performed in this session (verified in CI's clean ephemeral PostgreSQL 16 + `pgvector` container as `db_migrator` and `app_runtime`); dev DB and `.env` were never accessed.

## 3C frontend & live QA verification (DONE)

Phase 3C frontend adds the permission-gated `"Finance"` sidebar group (`16` `FINANCE_3C_PERMISSIONS`; zero default access for Sales Manager, Sales Rep, Read-Only, and Member), explicit Finance GL initialization wizard (`/finance`), Chart of Accounts hierarchy (`/finance/coa`), 12-period Fiscal Years & Periods (`/finance/periods`), manual/opening-balance Journal Entries with exact BigInt minor-unit arithmetic and immutable lifecycle controls (`/finance/journals`, `/finance/journals/[id]`), Trial Balance / General Ledger / Profit & Loss / Balance Sheet reports with permission-gated CSV exports (`/finance/reports`), Organization Settings `"Finance Policy"` card (`/settings/organizations`), `AppShell` independent sidebar/main scrolling with capture-phase `popstate` restoration, OpenAPI/TS AST + real FastAPI payload contract tests (`29/29`), and Jest suites (`38` suites / `254` tests).

| Piece / Commit | Change | CI run |
| --- | --- | --- |
| Backend docs (`612538b`) | Recorded Phase 3C backend completion and CI verification. | [50622293019](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/50622293019) (green) |
| Frontend F1 (`4c6e90b`) | Added TS types, 27-endpoint API client, tenant-scoped hooks (`["finance", tenantId, ...]`), BigInt minor-unit helpers, route guard, real FastAPI fixtures, and OpenAPI/TS AST contract suite (`29/29`). | [50629870551](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/50629870551) (green) |
| Frontend F2 (`03c33d5`) | Added permission-gated `"Finance"` sidebar section, `/finance` overview & explicit opt-in initialization wizard, and Organization Settings `"Finance Policy"` card. | [50630053171](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/50630053171) (green) |
| Frontend F3 (`fc66bea`) | Added `/finance/coa` hierarchical Chart of Accounts page. | Batch [50630344185](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/50630344185) (green) |
| Frontend F4 (`3d2793e`) | Added `/finance/periods` Fiscal Years & 12 monthly periods page. | Batch [50630344185](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/50630344185) (green) |
| Frontend F5 (`1ae6a29`) | Added shared `JournalLinesEditor`, `/finance/journals`, and `/finance/journals/[id]`. | Batch [50630344185](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/50630344185) (green) |
| Frontend F6 (`9ee92f5`) | Added `/finance/reports` (TB, paginated GL, P&L, Balance Sheet, CSV export). | [50630344185](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/50630344185) (green) |
| Frontend F7 (`49c4491`) | Added `tests/finance-3c.test.tsx` (`21/21`). | [50631018502](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/50631018502) (green) |
| Frontend docs (`87bff5c`) | Recorded Phase 3C frontend implementation status. | [50631076012](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/50631076012) (green) |
| Shell fix (`5cc8129`) | Isolated desktop sidebar and main vertical scroll containers with route scroll reset and `app-shell-scroll.test.tsx`. | [50634834662](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/50634834662) (green) |
| Safety guard (`a6f5ddc`) | Enforced `db_target_guard` across all legacy `backfill_*.py` scripts with parametrized fail-closed test. | Batch [50637006684](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/50637006684) (green) |
| UI copy fix (`9e3c7ee`) | Generalized `CrmAccessDenied` with `moduleLabel="Finance"` for Finance routes. | [50636772602](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/50636772602) (green) |
| Migration guard fix (`3f75602`) | Closed autobegun read-only guard probe transaction in `migrations/env.py` before Alembic DDL transaction (TDD). | [50637006684](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/50637006684) (green) |
| Scroll clobber fix (`970eab7`) | Saved outgoing scroll offset in `handleNavClick` and suppressed DOM-shrink `scroll=0` saves during transitions (TDD). | [50638545172](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/50638545172) (green) |
| Popstate fix (`d9fa68d`) | Restored saved scroll offset on capture-phase `popstate` after Next.js 15 route updates (`8/8` scroll tests; TDD). | [50639101135](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/50639101135) (green) |

Live QA against isolated `business_suite_qa` (`QA_MODE=1`, `DISABLE_DOTENV=1`, Redis `/15`/`/14`/`/13`, `11/11` API/accounting/concurrency/RBAC/smoke groups + `8/8` Chromium groups + `48/48` Light/Dark `1920/1440/1280/390 px` overflow checks, `0` console/page/`5xx` errors, `/dev/components` HTTP `404`) verified **Phase 3C Finance & General Ledger DONE** ([Phase 3C Live QA Report](qa/phase3c-live-qa-report.md)).

## 3D-1 backend verification (AR Invoicing, Tax/GST & Credit/Debit Notes)

Phase 3D-1 backend implements Decisions #1–#9 (approved), #10–#11 (confirmed), #12 (deferred), and Amendments **A1–A23** ([Phase 3D Plan](phase3/phase3d-plan.md); **requires CA review before production use**). Backend-only scope: zero AR frontend pages/components (`frontend/types/api.ts` synced for `OrganizationSetting` contract parity only, matching Phase 3C `604b71f`).

Highlights: 14 `AR_3D1_PERMISSIONS` (Admin-only default; zero default grants for non-Admin), `/health/ready` `ar_permissions` check, migration `20261220_0018_ar_invoicing_gst` (`FORCE RLS`, `REVOKE TRUNCATE`, parent-locking immutability triggers, fail-closed `CHECK (false)` downgrade guards including `ck_so_no_partially_invoiced_downgrade`), GSTIN mod-36 checksum & authoritative 38-state-code validation (excluding `25`/`28`), HSN 4/6-digit checks, `Sec 10/12` PoS resolution, `Sec 34` Nov 30 flag, `Sec 170` `-0.49..+0.50` rounding, GL-first/serial-last gapless FY numbering with `last_issued_date` monotonicity, single-period void, credit/debit notes linked to `original_invoice_line_id` with row-locked cumulative caps (no SO billed-qty mutation), historical as-of AR-control reconciliation (`manual_or_other` classification), formula-safe Redis-limited CSV export, `backfill_ar_3d1.py` (never auto-seeds GST rates; reports COA code collisions), 21 FastAPI endpoints under `/api/v1/finance/*`, regenerated `docs/api/openapi.json`, live `app.openapi()` contract test (**A9**), and live PostgreSQL RLS/trigger/race/rollback/tie-out tests.

| Piece / Commit | Change | CI run |
| --- | --- | --- |
| Plan draft (`bbd9bf0`) | Initial `docs/phase3/phase3d-plan.md` + `PROJECT_STATUS.md`. | [50643695584](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/50643695584) (green) |
| Amendments docs (`e80a592`) | Locked Decisions #1–#12 and Amendments A1–A23 with CBIC/GST Council citations (2026-12-20). | [50645915168](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/50645915168) (green) |
| Piece 1 (`24e7f59`) | 14 `AR_3D1_PERMISSIONS`, `/health/ready` `ar_permissions`, initial `backfill_ar_3d1.py`, CI catalog step, RBAC tests. | [50646750484](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/50646750484) (green) |
| Piece 2 (`37cb35c`) | Pure helpers: GSTIN/state/HSN/PoS, money math & Sec 170 round-off, FY codes & Rule 46(b) fit tests. | [50647264281](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/50647264281) (green) |
| Piece 3 (`1572281`) | Migration `20261220_0018_ar_invoicing_gst`, AR models, COA template updates, expected Alembic head, CI downgrade/upgrade step. | [50647921728](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/50647921728) (failed; fixed in `ce57051`) |
| Piece 3 fix (`ce57051`) | Unprefixed constraint names on `sales_orders`, raw SQL `ck_*` downgrade guard drops, OpenAPI `partially_invoiced` enum. | [50648447529](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/50648447529) (green) |
| Piece 4 (`a53a64d`) | Tax rates & org/branch/account/product tax fields, `frontend/types/api.ts` contract sync, OpenAPI snapshot. | [50649338087](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/50649338087) (green) |
| Pieces 5–6 (`4b7d408`) | AR invoice drafts, full-lines PATCH, `from-order`, `recompute_sales_order_invoicing_status`, issue (GL-first/serial-last) & same-period void. | [50650102638](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/50650102638) (green) |
| Piece 7 (`64827ab`) | Credit/debit notes linked to `original_invoice_line_id`, row-locked cumulative caps, Nov 30 flag, serial-last & same-period void. | [50650823237](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/50650823237) (green) |
| Piece 8 (`b56f618`) | Historical as-of AR-control reconciliation, Redis-limited formula-safe CSV export, idempotent `backfill_ar_3d1.py` with collision report. | [50651533605](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/50651533605) (green) |
| Piece 9 (`97d87e4`) | Mounted 21-route `ar_router`, regenerated `docs/api/openapi.json`, added live `app.openapi()` contract test. | [50669112281](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/50669112281) (green) |
| Piece 10 (`c0a5770`) | Added `test_ar_3d1_lifecycle.py` and `test_ar_3d1_live_rls.py` (RLS, triggers, races, rollback, tie-out). | [50669936411](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/50669936411) (race assertion fix in `53ecfe4`) |
| Piece 10 fix (`53ecfe4`) | Asserted `order_not_ready_for_invoicing` (full-order race) and `over_invoicing_blocked` (partial-order race), serials `000004..000007`. | [50670483082](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/50670483082) (green — 215 backend, 77 live PG, 254 frontend) |

**Not yet run / deferred:** Local `business_suite_qa` migration/backfill execution was not run in this session (verified in CI ephemeral PostgreSQL as `db_migrator` and `app_runtime`); `business_suite` dev DB and `.env` were never accessed. Phase `3D-1` live browser QA, `3D-2` (AP bills/3-way match/GRN-to-GL), `3D-3` (payments/allocations/bank recon), Delivery Note/automated COGS, e-invoicing IRN/QR, e-way bill, GSTR filing, and TDS/TCS are deferred. **Requires CA review before production use.**

## 3D-1 backend follow-ups, frontend & live QA verification (DONE — CA review required)

| Piece / Commit | Change | CI run |
| --- | --- | --- |
| P1a docs (`4d6bdc1`) | Listed Amendments A15–A23 verbatim with one-line reasons and backend e-invoicing/void/backdate rule matrices in `phase3d-plan.md`. | [50817330442](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/50817330442) (green) |
| P1b tests (`27be4f4`) | Added 12-case parametrized e-invoicing decision matrix (`gst_registered` × `B2B/B2C` × `unknown/applicable/not_applicable`). | [50818594318](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/50818594318) (green) |
| F1 (`f4fa668`) | Added `types/ar.ts`, 21-endpoint `services/ar.ts`, tenant-scoped `hooks/use-ar.ts` (`["finance", tenantId, ...]`), `ar-helpers.tsx` (BigInt tax/Sec 170, GSTIN checksum, Rule #2 error distinction), optional tax fields on `sales.ts`/`crm.ts`, and live `app.openapi()` contract test (`20/20`). | [50819686358](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/50819686358) (green) |
| F1b fix (`1be3dd8`) | Fixed list contract mismatch (`ArListResponse<T>` `{ items, total, limit, offset }` vs `PaginatedResponse<T>` `{ items, meta }`) and added all 3 list schemas to `ar-contract.test.ts`. | [50820813233](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/50820813233) (green) |
| F2 (`45f235a`) | Gated AR sidebar entries on `AR_3D1_PERMISSIONS` (zero default grants for non-Admin) and added `/finance/taxes` with CA-verification warning. | [50821829187](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/50821829187) (green) |
| F3 (`2b58bf4`) | Added `TaxGstPolicyCard` on `/settings/organizations`, Product HSN/SAC & gated default tax rate on `/sales/products`, and CRM Account tax registration/state/country/GSTIN with live mod-36 hints. | [50822846434](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/50822846434) (green) |
| F4 (`c893754`) | Added `/finance/invoices`, `/finance/invoices/new` (manual & from-order, PoS override with required reason), and `ArInvoiceLinesEditor` with exact BigInt tax preview. | [50824161350](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/50824161350) (green) |
| F5 (`6835414`) | Added `/finance/invoices/[id]` (draft edit, `runOnce` issue/void, immutable banner, stale-version 409 reload vs business-rule 409 preserving edits, clear SoD/e-invoice/period/void-CN errors). | [50825412082](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/50825412082) (green) |
| F6 (`9ad7dec`) | Added `/finance/notes`, `/finance/notes/new`, `/finance/notes/[id]` tied to `original_invoice_line_id` with remaining-cap info and Sec 34 Nov 30 warnings. | [50826917045](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/50826917045) (green) |
| F7 (`8cf87b6`) | Added `/finance/reconciliation` (`as_of_date`, subledger vs GL, `manual_or_other`, variance) and permission-gated CSV export. | [50828109772](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/50828109772) (green) |
| F8 (`9c4eac3`) | Added `SalesOrderArPanel` on `/sales/orders/[id]` (linked invoices, billing status, `"Create invoice draft"`, legacy externally invoiced block message). | [50829228835](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/50829228835) (green) |
| F9 (`2ba3c57`) | Added `tests/ar-3d1.test.tsx` (`12/12`: BigInt parity, Sec 170 `.49`/`.50`, inclusive odd-paisa, GSTIN 25/28, 14-perm denial, cache isolation, `runOnce` double-click, `44px` targets, 409 distinction). | [50830933666](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/50830933666) (green) |
| Status docs (`e880848`) | Marked Phase 3D-1 frontend `IMPLEMENTED — LIVE QA PENDING`. | [50832294845](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/50832294845) (green) |
| QA Bug #1 (`c2b5d0a`) | **P0:** Committed DB session on all 17 mutating, export, and audited AR router endpoints + `test_ar_3d1_router_commits.py` (TDD). | [50840386901](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/50840386901) (green) |
| QA Bug #2 (`306f195` / `5216464`) | **P1:** Respect backend max `limit=100` on finance/CRM account dropdown lookups + regression test (ESM imports in `5216464`). | [50841428060](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/50841428060) (lint fail) / [50841734229](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/50841734229) (green) |
| QA Bug #3 (`91ebc61`) | **P1:** Aligned `NoteReasonCode` & `NOTE_REASON_OPTIONS` with backend OpenAPI + enum parity test in `ar-contract.test.ts` (`22/22`). | [50843464006](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/50843464006) (green) |
| B6 QA docs (`e4884cf`) | Recorded initial Phase 3D-1 live QA report, 24 screenshots, and doc fixes. | [50845381187](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/50845381187) (green) |
| Closure Bug #4 (`626f4a5`) | **P1:** Paginated AR account lookups (`fetchAllPages` / `useAllFinanceAccounts` / `useAllCrmAccounts`) + server-side `account_type: "liability"` filter in `/finance/taxes` for `>100` eligible accounts. | Pending push |
| Closure Bug #5 (`19e748b`) | **P1:** Kept auto-resolved PoS empty in draft override selector unless `place_of_supply_override_reason` is set (unblocks saving GST drafts & stale-version `409` flow). | Pending push |

*Historical vs. current note:* Earlier `3D-1` backend/frontend planning and implementation entries record historical milestones (e.g., `bbd9bf0` approval, `e880848` pre-QA). Current status is **`3D-1` DONE — targeted QA closure complete (reconciled April 30 Trial Balance `2844.48` period / `1862.48` closing Dr/Cr including omitted doc row `4200` Service Revenue `300.00`, independent DB persistence checks, forced rollback zero-gap numbering `13 -> 13 -> INV-2627-000014`, legacy external SO `409 order_invoiced_externally`, same-session org switch, `>100` eligible accounts in `AR QA Overflow`, duplicate-click single POST, and two-tab stale-version `409` reload)**. **Requires qualified CA review before production use.** See [Phase 3D-1 Live QA Report](qa/phase3d1-live-qa-report.md).

## 3D-2b backend verification (AP Bills, 3-Way Match, Notes & GRNI Option 1 — DONE)

Backend-only scope completed at `9302f5a` ([CI run 51760971077](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/51760971077) — `282` backend passed / `94` skipped, `92` live PG passed / `1` skipped `test_large_report_requests`, `41` Jest suites / `309` tests passed). **No AP frontend pages, no live browser QA, no RCM posting, no payments/bank recon (`3D-3`), and no Delivery/COGS were built.** Qualified CA review and Delivery/COGS remain required before real business adoption.

| Commit | Change | CI run |
| --- | --- | --- |
| `e725062` | Finalized `3D-2b` planning docs against actual `3D-2a` implementation. | [51128253664](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/51128253664) (green) |
| `2ae6cd5` | Recorded approved Decisions #4–#12, Amendments B1–B10, and GRNI/RTS Option 1. | [51133121913](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/51133121913) (green) |
| `21967be` | Added 14 `AP_3D2B_PERMISSIONS`, `/health/ready` `ap_permissions` check, COA `5650` + reserved `2341`–`2343`, and `backfill_ap_3d2b.py`. | [51134800463](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/51134800463) (green) |
| `ac4d599` | Added migration `20261222_0020_ap_bills_matching` (`FORCE RLS`, composite tenant FKs, immutability triggers, fail-closed downgrades) and AP/GRNI allocation models. | [51136064266](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/51136064266) (green) |
| `d2c0bae` | Prerequisite `3D-2a` GRNI/RTS Option 1 correction (`grni_allocation.py`, `receipts_service.py`, `return_attribution`). | [51137706498](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/51137706498) (OpenAPI drift fixed in `110f9ae`) |
| `110f9ae` | Synced `docs/api/openapi.json` and `frontend/types/procurement.ts` for `return_attribution`. | [51755043305](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/51755043305) (green) |
| `6537933` | Added AP services (`common`, `numbering`, `schemas`, `bills_service`, `notes_service`, `reconciliation_service`, `router`), B8 `assert_journal_mutable_by_generic_endpoint` extension, and `docs/api/openapi.json`. | [51756713344](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/51756713344) (green) |
| `d26ec0c` | Added `test_ap_3d2b.py` (14 tests), `test_ap_3d2b_live_rls.py` (3 live PG tests), `backfill_inventory_gl_3d2a` + `backfill_ap_3d2b` target-guard entries, and `0020` downgrade/upgrade CI step. | [51757585751](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/51757585751) (live PG caught stale identity-map bug; fixed in `2aa1484`) |
| `2aa1484` | Fixed `post_bill`, `void_bill`, and `post_ap_note` to pass `populate_existing=True` on `FOR UPDATE` reloads after pre-reads. | [51758254733](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/51758254733) (cancelled after test lock-order fix needed) |
| `41eec95` | Fixed `_hold_grn_and_bill` in `test_ap_3d2b_live_rls.py` to lock `proc_purchase_orders` root row first (matching global lock order) with `try/finally` + timeout. | [51760287025](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/51760287025) (live PG caught append-only `FOR UPDATE` privilege; fixed in `9302f5a`) |
| `9302f5a` | Replaced `FOR UPDATE` on append-only `proc_goods_receipt_reversal_lines` with sorted transaction-scoped `pg_advisory_xact_lock(hashtextextended(...))` in `notes_service.py`. | [51760971077](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/51760971077) (green) |

**Deployment Order (`3D-2b`):** `alembic upgrade head` (`20261222_0020`) → `python -m app.scripts.backfill_ap_3d2b --catalog-only` → `python -m app.scripts.backfill_ap_3d2b --all-orgs` *(or `--tenant-id <uuid>`)*.

**Key verified journal outputs (`pytest tests/test_ap_3d2b.py -v -s`):**
- Full `po_grn` bill (`10 @ 100.00` + 18% intra GST excl, eligible ITC): `Dr 2150 1000.00 | Dr 1451 90.00 | Dr 1452 90.00 | Cr 2100 1180.00`.
- Fractional cumulative GRNI (`3.3333 + 3.3333 + 3.3334 = 10.0000 @ 10.3333`): `34.44 + 34.45 + 34.44 = 103.33` (`0.00` residual).
- Unfavorable PPV + 18% IGST (`6 @ 110.00` vs `100.00`): `Dr 2150 600.00 | Dr 5150 60.00 | Dr 1453 118.80 | Cr 2100 778.80`.
- Favorable PPV + 18% IGST (`4 @ 95.00` vs `100.00`): `Dr 2150 400.00 | Cr 5150 20.00 | Dr 1453 68.40 | Cr 2100 448.40`.
- Inclusive blocked ITC + Sec 170 round-off (`118.50` incl 18% intra): `Dr 5200 100.42 | Dr 5650 18.08 | Dr 5950 0.50 | Cr 2100 119.00`.
- B1 AP Debit Note (`DNAP-`): `Dr 2100 236.00 | Cr 5200 200.00 | Cr 1451 18.00 | Cr 1452 18.00`.
- B1 AP Credit Note (`CNAP-`): `Dr 5200 100.00 | Dr 1451 9.00 | Dr 1452 9.00 | Cr 2100 118.00`.
- B5 RTS-after-billing settlement (`DNAP-`, `2 @ 98.00`): `Dr 2100 196.00 | Cr 2150 196.00` (`grni_balance = 0.00`, `is_reconciled = True`).
- Bill void exact reciprocal reversal (`4 @ 75.00`): `Cr 2150 300.00 | Dr 2100 300.00`.

## 3D-3b backend verification (Step 0 evidence)

**Exact journal lines — pay `10000.00`, apply `7000.00`, unapply, reapply, reverse (`Dr 48000.00 / Cr 48000.00`, every JE balanced, final status `reversed`, `ADV=0.00`, `ALLOC=0.00`):**
```text
JE-2026-000002 | supplier_payment_post    | 1410 Supplier Advances      | Dr  10000.00 | Cr      0.00
JE-2026-000002 | supplier_payment_post    | 1120 Operating Bank Account | Dr      0.00 | Cr  10000.00
JE-2026-000003 | supplier_payment_apply   | 2100 Accounts Payable       | Dr   7000.00 | Cr      0.00
JE-2026-000003 | supplier_payment_apply   | 1410 Supplier Advances      | Dr      0.00 | Cr   7000.00
JE-2026-000004 | supplier_payment_unapply | 2100 Accounts Payable       | Dr      0.00 | Cr   7000.00
JE-2026-000004 | supplier_payment_unapply | 1410 Supplier Advances      | Dr   7000.00 | Cr      0.00
JE-2026-000005 | supplier_payment_apply   | 2100 Accounts Payable       | Dr   7000.00 | Cr      0.00
JE-2026-000005 | supplier_payment_apply   | 1410 Supplier Advances      | Dr      0.00 | Cr   7000.00
JE-2026-000006 | supplier_payment_unapply | 2100 Accounts Payable       | Dr      0.00 | Cr   7000.00
JE-2026-000006 | supplier_payment_unapply | 1410 Supplier Advances      | Dr   7000.00 | Cr      0.00
JE-2026-000007 | supplier_payment_reverse | 1410 Supplier Advances      | Dr      0.00 | Cr  10000.00
JE-2026-000007 | supplier_payment_reverse | 1120 Operating Bank Account | Dr  10000.00 | Cr      0.00
```

**Period-close enforcement:** `post_supplier_payment`, `allocate_supplier_payment`, `unapply_supplier_payment_allocation`, and `reverse_supplier_payment` all invoke `check_period_postable(period, has_post_closed_permission="finance:periods:post_closed" in principal.permissions, override_reason=payload.closed_period_override_reason)`. Soft-closed periods block without `finance:periods:post_closed` + reason (`period_closed`), succeed when authorized (audited with `closed_period_override_reason`), and hard-closed periods block even with permission (`period_closed`). Covered by `test_ap_note_settlement_guards_and_period_controls`.

**B1–B10 direct test matrix:**
- **B1** (`SUPPLIER_PAYMENTS_3D3B_PERMISSIONS`, `1410`, backfill, collision, independence): `test_rbac_3d3b.py::test_supplier_payments_3d3b_permission_catalog_admin_only`, `test_3d3b_backfill_idempotent_and_reports_1410_collision`, `test_supplier_payments_3d3b.py::test_activation_independence_and_preflight_guards`, `test_supplier_payments_3d3b_live.py::test_shared_payment_account_rbac_and_direction_isolation`.
- **B2** (migration `0022`, FORCE RLS, trigger, populated downgrade): `test_supplier_payments_3d3b_live.py::test_b2_populated_0022_downgrade_refuses_without_data_loss`, `test_b2_rls_cross_tenant_direction_trigger_and_backfill_collision`.
- **B3–B6** (lifecycle, allocations, advances, B5 journals, full unapply, reversal): `test_supplier_payments_3d3b.py::test_b5_exact_accounting_lifecycle_and_reconciliation`, `test_ap_note_settlement_guards_and_period_controls`.
- **B7** (AP bill void / note guards, parent-first lock): `test_supplier_payments_3d3b.py::test_ap_note_settlement_guards_and_period_controls`, `test_supplier_payments_3d3b_live.py::test_b8_deterministic_races_all_8_scenarios_both_orderings_20x` (S6/S7), `test_b8_ap_credit_note_void_vs_payment_alloc_both_orderings_20x`.
- **B8** (durable replay, revoked 403, 360 deterministic `pg_locks` races): `test_supplier_payments_3d3b_live.py::test_b8_deterministic_races_all_8_scenarios_both_orderings_20x` (320 races), `test_b8_ap_credit_note_void_vs_payment_alloc_both_orderings_20x` (40 races), `test_b8_b10_api_durable_replay_disabled_orgs_audit_and_csv`.
- **B9** (AP control, `1410` advances, supplier outstanding, open items, GRNI untouched): `test_supplier_payments_3d3b.py::test_b5_exact_accounting_lifecycle_and_reconciliation`, `test_supplier_payments_3d3b_live.py::test_b8_deterministic_races_all_8_scenarios_both_orderings_20x`.
- **B10** (OpenAPI, TS contract, CSV escaping/perms, audit persistence): `docs/api/openapi.json` (`220` paths), `frontend/tests/ap-contract.test.ts`, `frontend/tests/payments-contract.test.ts`, `test_supplier_payments_3d3b_live.py::test_b8_b10_api_durable_replay_disabled_orgs_audit_and_csv`.

**Honest CI per commit (3D-3b backend):**
- `0e76366` — NOT pushed/tested on its own (first pushed with `86a2142` and `7631198`).
- `86a2142` — NOT pushed/tested on its own (first pushed with `7631198`).
- `7631198` — CI [52361789333](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/52361789333) **FAILED** (`test_health.py` unmocked check + leaked Redis socket into `test_tenant_discovery_live_rls.py`); `CRM report performance` [52361789507](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/52361789507) green.
- `69437d5` — CI [52363069505](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/52363069505) **3/3 GREEN**.
- `61d081b` — CI [52544584236](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/52544584236) **3/3 GREEN**.
- `3afd661` — Step 0 evidence + CN-void race (`40` races) + shared `/payment-accounts` RBAC + soft-period override success; CI [52547114956](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/52547114956) **3/3 GREEN**.

**Honest CI per commit (3D-3b frontend & live QA — `3D-3b DONE`):**
- `5ac9c22` — Receipt Settings readable GL name fix; NOT pushed/tested on its own (pushed with `daa7a27`).
- `28e80eb` — Types, client (16 endpoints), hooks, helpers, strict OpenAPI ↔ TS AST contract test; NOT pushed/tested on its own (pushed with `daa7a27`).
- `37d1029` — Nav + `/finance/supplier-payments/{,new,[id],settings}`; NOT pushed/tested on its own (pushed with `daa7a27`).
- `0570ae7` — AP bill detail & Reconciliation views; NOT pushed/tested on its own (pushed with `daa7a27`).
- `1dc6cec` — `resetKey()` and `default` toast variant fix on payment detail; NOT pushed/tested on its own (pushed with `daa7a27`).
- `daa7a27` — `supplier-payments.test.tsx`; CI [52550433146](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/52550433146) **3/3 GREEN** (backend `303 passed, 106 skipped`, live PG `104 passed, 1 skipped`, frontend `47/47` suites / `427/427` tests, `59/59` Next.js static pages).
- `a6dbd16` — Docs marking frontend complete, live QA pending; CI [52551588348](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/52551588348) **3/3 GREEN**.
- Live Chromium QA (`docs/qa/phase3d3b-live-qa-report.md` + 13 screenshots under `docs/qa/phase3d3b-live/`): **PASS** (`48/48` Light/Dark responsive checks, `0` undersized `390 px` mobile controls, `AP 2100 = 18000.00`, `1410 = 0.00`, `GRNI 2150 = 0.00`, `variance = 0.00`, Trial Balance `27000.00/27000.00`, `0` console/page/5xx errors; minor non-blocking stale 3D-3a banner copy noted on Reconciliation `2410` card).

## 3D-3c Historical AR/AP Aging (Step 0 closure & Frontend complete)

**Status:** `Phase 3D-3c BACKEND COMPLETE` · `Phase 3D-3c FRONTEND COMPLETE` · `Phase 3D-3c LIVE BROWSER QA PENDING` (3D-3d bank reconciliation NOT started; **qualified CA review** and **Delivery/COGS** adoption gates retained).

**Step 0 backend evidence & closure:**
- **Local failures root-caused:** `test_inv03_smtp_backend_requires_host_in_production_and_sends` fails locally only because `backend/.env` sets `DEBUG=true` (passes with `DEBUG=false` and in CI). `test_mixed_awkward_decimal_operations_tie_out_exact_zero_variance` mixes local `date.today()` (IST `2026-12-30`) at `test_inventory_gl_3d2a.py:202` with `org_today(settings)` (UTC `2026-12-29`) at line `524`; actual `variance_on_hand=0.00`, `variance_in_transit=0.00`, `is_reconciled=True` (passes in CI UTC). Controlled-clock `Asia/Kolkata` test (`2026-12-29T20:00Z -> 2026-12-30`) passed.
- **CSV 5,000-row limit defect fixed (`8e2db8c`):** On 5,001 rows, export previously returned HTTP `200` silently truncated to 5,000 rows. `aging/service.py` now raises `BadRequestError` (HTTP `400`, code `bad_request`) **before** `record_audit_event`, verified at `4,999` (OK), `5,000` (OK), and `5,001` (HTTP `400`, no audit row for rejected attempt).
- **RBAC custom-role matrix:** Verified `ar_read_only`, `ap_read_only`, `export_only`, and `none` across all 6 endpoints. Control (`1200`/`2100`) and advance (`2410`/`1410`) rollup bridge fields are returned on unfiltered summaries under `finance:{ar,ap}_aging:read` without exposing journal lines or other GL accounts.
- **Disposable PostgreSQL 16 benchmark (`pg3d3c-bench`, removed after run):** 100 customers, 100 suppliers, 1,000 AR invoices, 1,000 AP bills, 100 AR notes, 100 AP notes, 100 AR allocations, 100 AP allocations (400 JE lines), strictly as `app_runtime`. Results: `ar_summary` warm median `41.9 ms` (`EXPLAIN` execution `11.968 ms`, planning `4.085 ms`, `shared hit=45`, `4` queries); `ap_summary` warm median `45.2 ms` (`EXPLAIN` execution `10.898 ms`, `4` queries); `ar_details_p10` warm median `27.83 ms` (`EXPLAIN` execution `5.187 ms`, `4` queries); `ap_details_p10` warm median `27.59 ms` (`EXPLAIN` execution `5.304 ms`, `4` queries). Initial cold spikes (`8.9–9.0 s` on the first two executions right after bulk insert in `--tmpfs` Docker Desktop PG, vs `245 ms` / `1012 ms` previously) were isolated to the first CTE statement before stats/page-cache warm-up, not N+1 queries or missing indexes.

**Frontend implementation (`/finance/aging`, `ed593ea`–`2c5b755`):**
- Sidebar `Aging Reports` gated on `finance:ar_aging:read` or `finance:ap_aging:read` (also added to `Overview & Setup`).
- Typed client (`frontend/services/aging.ts`) for all 6 endpoints, tenant-scoped React Query hooks (`frontend/hooks/use-aging.ts`), exact signed `BigInt` minor-unit helpers (`frontend/components/finance/aging-helpers.tsx`), OpenAPI ↔ TS AST + service endpoint contract test (`frontend/tests/aging-contract.test.ts`).
- Modular UI: `aging-summary-cards.tsx` (dynamic ISO currency, `Total Overdue` from exact BigInt buckets, separate advances, `Unavailable` on error), `aging-distribution-chart.tsx` (5 positive buckets + separate `unclassified`/`negative_balance` exception chips, keyboard filter toggles, `sr-only` table), `aging-summary-table.tsx` (server-paginated, sticky header, `Advance only` badge, null AR `party_code`, filtered totals footer, mobile `<sm` cards with `44 px` targets), `aging-drilldown-drawer.tsx` (accessible modal preserving filters, `>100` doc pagination, permission-gated links to `/finance/invoices/[id]` & `/finance/bills/[id]` with current-document disclaimer), and `aging-reconciliation-panel.tsx` (independent control/advance/manual/anomaly checks; exact `"Clear filters to view full reconciliation."` when filtered).
- Omits `as_of_date` on initial request so backend `org_today(settings_row)` drives the org-local date; shareable URL params; double-click-safe CSV export handling HTTP `400` (`>5,000` rows) & `429`; tenant-switch state/URL reset.
- Next.js production build: `60/60` static pages (`/finance/aging` `15.6 kB` / `156 kB` First Load JS).

**Honest CI per push (3D-3c closure & frontend):**
- `8e2db8c` — Step 0 CSV 5,000-row limit fix + RBAC/timezone tests; CI [52598824885](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/52598824885) **3/3 GREEN** (backend `320 passed, 109 skipped`, live PG `107 passed, 1 skipped`, frontend `48/48` / `439/439`).
- `ed593ea` — API client, hooks, BigInt helpers, contract test; NOT pushed/tested on its own (bundled with `2c5b755`).
- `4dffd58` — `/finance/aging` page, components, sidebar nav; NOT pushed/tested on its own (bundled with `2c5b755`).
- `2c5b755` — `aging-page.test.tsx`; CI [52601269622](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/52601269622) **3/3 GREEN** (backend `320 passed, 109 skipped`, live PG `107 passed, 1 skipped`, frontend `49/49` suites / `456/456` tests).
- `8b3b128` — Docs update; CI [52762337951](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/52762337951) failed backend on year-end rollover in `test_inventory_gl_3d2a.py` (fixed in `616bc37`).
- `616bc37`–`565fcd4` — Step 0 reliability (`test_inventory_gl_3d2a.py`, `test_ap_3d2b.py`, `test_phase1_platform.py`, `test_ap_3d2b_contracts.py`) + 4 per-module CSV 5,000-row fixes (`d245f12` `ap`, `bb2ad39` `ar`, `10f98cd` `finance`, `a800719` `payments`) + `test_csv_export_limits.py` (`565fcd4`); CI [52766891211](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/52766891211) **3/3 GREEN** (backend `326 passed, 109 skipped`, live PG `107 passed, 1 skipped`, frontend `49/49` / `456/456`).
- `000285c` — `390 px` mobile responsive fix (`table.sr-only` contained with `relative overflow-hidden`; mobile card rows stacked single-column); CI [52772642571](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/52772642571) **3/3 GREEN** (backend `326 passed, 109 skipped, 33 warnings`, live PG `107 passed, 1 skipped, 6 warnings`, frontend `49/49` suites / `456/456` tests).
- **Live Chromium QA (`qa3d3c-*`, removed after run):** **PASS** ([Phase 3D-3c Live QA Report](qa/phase3d3c-live-qa-report.md); 10 screenshots under `docs/qa/phase3d3c-live/`; **48/48** Light/Dark responsive checks exact `sw===iw` incl. `390/390`, `0` undersized mobile controls, `0` console/page/unexpected network errors; A7 `EXPLAIN` dropped `262.018 ms → 11.393 ms` after `ANALYZE`). **Phase 3D-3c status: `DONE`.** *Qualified CA review and Delivery/COGS adoption gates remain mandatory before real business adoption.*
