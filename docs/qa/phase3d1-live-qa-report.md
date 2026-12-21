# Phase 3D-1 Live QA Report — AR Invoicing, Tax/GST & Credit/Debit Notes

**Date:** 21 December 2026  
**Verified code commit:** [`91ebc61`](https://github.com/Tamilcreation/CRM-ERP-Business-suite/commit/91ebc61) ([CI run 50843464006](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/50843464006) — Backend, Frontend, and Live PostgreSQL all green)  
**Outcome:** **PASS — Phase 3D-1 marked DONE (REQUIRES QUALIFIED CA REVIEW BEFORE PRODUCTION USE)**

> [!WARNING]
> **Chartered Accountant (CA) Review Required Before Production Use:** Statutory GST rules, GSTIN/state-code validation, HSN/SAC requirements, Place of Supply determinations, Section 170 rounding, Section 34 credit-note timelines, and e-invoicing threshold attestations implemented in Phase 3D-1 have passed engineering and QA verification but **must be reviewed and signed off by a qualified Chartered Accountant before production deployment**. All tax rates used during QA (`TEST0`, `TEST5`, `TEST18`) were created manually as synthetic test data and are never auto-seeded.

---

## 1. QA Environment & Fail-Closed Target Isolation

| Component | Configuration |
| --- | --- |
| Guard mode | `QA_MODE=1`, `DISABLE_DOTENV=1`, `REQUIRE_DB_TARGET_GUARD=1` (zero `.env` fallback; `business_suite` never accessed) |
| PostgreSQL database | Reused scratch `business_suite_qa` on `127.0.0.1:5432` (Phase 2/3A/3B/3C QA data preserved; no database or role dropped) |
| Database roles | `qa_runtime` (`rolsuper=false`, `rolbypassrls=false`), `qa_migrator` (`rolsuper=false`, `rolbypassrls=false`) |
| Redis / Celery isolation | Cache `redis://127.0.0.1:6379/15`, Broker `/14`, Result backend `/13` |
| FastAPI backend | Loopback `http://127.0.0.1:8010` (`ALLOWED_ORIGINS=["http://127.0.0.1:3010"]`, `EMAIL_BACKEND=smtp`) |
| Next.js frontend | Production `next build` + `next start` on `http://127.0.0.1:3010` (`/dev/components` verified HTTP `404`) |
| SMTP capture | Loopback SMTP daemon on `127.0.0.1:1025` |
| Headless browser | Chromium (`Chrome`) via CDP with isolated `BrowserContext` per role (`0` `console.error`, `0` `pageerror`, `0` HTTP `5xx`) |
| `/api/v1/health/ready` | HTTP `200`, all 8 required checks `ok` (including `ar_permissions`) |

---

## 2. Migration & Backfill Verification on `business_suite_qa`

| Step | Observed Result on `business_suite_qa` |
| --- | --- |
| `db_target_guard` static + live check | Passed (`qa_runtime`, `qa_migrator`, `business_suite_qa`, Redis `/15`, `/14`, `/13`) |
| `alembic current` (before) | `20261216_0017` |
| `alembic upgrade head` | Upgraded `20261216_0017 -> 20261220_0018 (head)` |
| `backfill_sales_2e`, `backfill_inventory_3a`, `backfill_procurement_3b`, `backfill_finance_3c` `--catalog-only` | All `0` added (already seeded) |
| `backfill_ar_3d1 --catalog-only` (Pass 1 / Pass 2) | Pass 1: `permissions_added=14`; Pass 2: `permissions_added=0` (idempotent) |
| `backfill_crm_2b`..`backfill_finance_3c` `--tenant-id` (existing 3C Org A `36fc1907-1ac7-4723-a3d7-65367d357245` & Org B `be90f015-8545-4883-8d57-51dfead164a9`) | All `0` added |
| `backfill_ar_3d1 --tenant-id` (existing 3C Org A & Org B, Pass 1 / Pass 2) | Pass 1: `grants_added=14, coa_accounts_added=9, coa_collisions=0` each; Pass 2: all `0` (idempotent) |

> [!NOTE]
> `--all-orgs` requires the `tenant_discovery` / `POSTGRES_USER` connection, which is intentionally unconfigured on `business_suite_qa` under `qa_migrator` (`FORCE RLS` exposes 0 orgs without discovery credentials). Per-tenant `--tenant-id` was executed explicitly against both existing 3C orgs. `backfill_crm_2b` does not define a `--catalog-only` flag.

---

## 3. Defects Found & Fixed During Live QA (TDD)

All three real bugs caught during live QA were reproduced with failing regression tests first, fixed in isolated commits, and verified green on all 3 CI jobs (Backend, Frontend, Live PostgreSQL). No migrations or RLS policies were modified.

| Severity | Commit | Issue Found | Fix & Regression Coverage | CI Run |
| --- | --- | --- | --- | --- |
| **P0** | [`c2b5d0a`](https://github.com/Tamilcreation/CRM-ERP-Business-suite/commit/c2b5d0a) | `backend/app/modules/ar/router.py` never called `await session.commit()` (`get_db_session()` does not auto-commit), so all 17 mutating, export, and audited AR endpoints silently rolled back writes while returning `200`/`201`/`204`. | Added explicit `await session.commit()` on all 17 endpoints + regression suite `backend/tests/test_ar_3d1_router_commits.py`. | [50840386901](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/50840386901) (Success) |
| **P1** | [`306f195`](https://github.com/Tamilcreation/CRM-ERP-Business-suite/commit/306f195) + [`5216464`](https://github.com/Tamilcreation/CRM-ERP-Business-suite/commit/5216464) | `taxes/page.tsx`, `invoices/new/page.tsx`, and `invoices/[id]/page.tsx` passed `limit: 200` to `/finance/accounts` and `/crm/accounts`, which enforce `le=100`, causing HTTP `422` and empty dropdowns. | Clamped lookups to `limit: 100` + regression test in `frontend/tests/ar-3d1.test.tsx`. (`5216464` replaced `require()` with ESM imports to satisfy ESLint.) | [50841428060](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/50841428060) (lint fail) / [50841734229](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/50841734229) (Success) |
| **P1** | [`91ebc61`](https://github.com/Tamilcreation/CRM-ERP-Business-suite/commit/91ebc61) | `NoteReasonCode` / `NOTE_REASON_OPTIONS` in `frontend/types/ar.ts` and `frontend/components/finance/ar-helpers.tsx` drifted from backend OpenAPI enum (`sales_return`, `price_correction`, `deficient_service`, `tax_correction`, `additional_charge`, `other`). | Aligned enum values and UI labels + added enum parity test in `frontend/tests/ar-contract.test.ts` (`22/22`). | [50843464006](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/50843464006) (Success) |

---

## 4. Live API, Role Matrix, Negative/Concurrency & Accounting QA (B1–B4)

Tested on fresh organizations:
- **AR QA A** (`775801cb-c8f7-461c-b9a6-3945ba3aa929`): `INR`, FY Apr 2026–Mar 2027, GST registered, state `27`, valid test GSTIN `27AAPFU0939F1ZV`. Roles: Admin, Billing Clerk (custom: invoices create/update/read, notes create/read), Accountant (custom: issue, void, notes issue/void, reconciliation read, taxes read), Sales Manager, Sales Rep, Read-Only.
- **AR QA B** (`ab49b4b5-c5bf-4386-b771-2e76f04bc62b`): `USD`, non-GST. Role: Admin.
- Manual QA test tax rates (synthetic test data only): `TEST0` (`exempt 0%`), `TEST5` (`gst 5%`), `TEST18` (`gst 18%`).

### 4.1 Functional, Security & Negative Verification (`28/28` + `9/9` extra checks passed)

| Area | Verified Result |
| --- | --- |
| GSTIN & state-code validation | Bad checksum, state prefix mismatch, and retired/invalid state codes `25` and `28` all rejected with HTTP `422`. |
| E-invoicing attestation gate | B2B invoice issue blocked with `409 einvoice_applicability_unknown` while `unknown`, blocked with `409 einvoice_required_not_supported` when `applicable`, and allowed once set to `not_applicable`. |
| Billing Clerk & Accountant RBAC / SoD | Clerk created/edited/deleted drafts and received `403` on issue. Accountant self-issue blocked (`403 segregation_of_duties_violation`); cross-user issue succeeded. |
| Sales Order partial billing & races | Partial invoice -> `partially_invoiced` -> second partial -> `invoiced`; over-invoicing blocked (`409`); concurrent last-billable-qty race returned `[200, 409]`; void freed SO billed qty back to `partially_invoiced`. |
| Legacy / invalid order & currency guards | Cancelled SO blocked (`409 order_not_confirmed`); foreign-currency USD SO on INR GL blocked (`409 currency_mismatch_functional_gl`). |
| Period close & void restrictions | Soft-close issue rejected `422` without override reason and succeeded `200` with reason; hard-close blocked (`409`). Void blocked with active notes (`409 invoice_has_active_notes`) and outside original period (`409 void_outside_original_period`, message directs user to Credit Note). |
| Notes, caps & Sec 34 flag | Over-cap credit note blocked (`409`); debit note (`additional_charge`) issued; `CN-2728-000001` dated `2027-12-01` against FY 2026–27 `Inv 1` flagged `sec34_warning = true`. |
| Negative inputs & draft concurrency | Backdated invoice blocked (`409 invoice_date_before_last_issued`); zero total (`422`); `reverse_charge`/SEZ/overseas rejected (`409`/`422`); qty `0`/`-5`/huge returned `422` (never `500`); full-lines draft PATCH, stale `expected_version` `409`, and draft delete (`204`) verified. |
| Idempotency & gapless numbering | `Idempotency-Key` replay returned exact response; concurrent invoice issues allocated gapless serials `['INV-2627-000010', 'INV-2627-000011', 'INV-2627-000012']`. |
| CSV escaping & rate limiting | Formula payload escaped (`'=SUM(1+1) Evil Corp`); Redis CSV rate limit triggered HTTP `429` on request #10. |
| Role denial & tenant isolation | `Sales Manager`, `Sales Rep`, and `Read-Only` received `403` on every AR endpoint. `Org B` Admin received `404` on `Org A` IDs and empty lists/exports/reconciliation. |

### 4.2 Manual Arithmetic Tie-Out (`AR QA A`, `INR`)

| Document | Date | Calculation | API / GL Result |
| --- | --- | --- | --- |
| `Inv 1` (`INV-2627-000001`, intra 18% excl) | 2026-04-10 | `1000.00 + 90.00 CGST + 90.00 SGST` | `1180.00` |
| `Inv 2` (`INV-2627-000002`, inter 5% incl) | 2026-04-12 | `105.00 -> 100.00 taxable + 5.00 IGST` | `105.00` |
| `Inv 2b` (intra 18% incl, odd-paisa `3×33.33=99.99`) | 2026-04-12 | `84.74 taxable + 7.63 CGST + 7.62 SGST` | `99.99` (zero 1-paise drift) |
| `Inv 3a` (`rupee_nearest`, `.49`) | 2026-04-14 | `100.49 -> round_off -0.49` (`5950` Dr `0.49`) | `100.00` |
| `Inv 3b` (`INV-2627-000005`, `rupee_nearest`, `.50`) | 2026-04-14 | `100.42 -> 118.50 -> round_off +0.50 -> 119.00`; voided same-period 2026-04-18 | Retained serial; nets GL to `0.00` |
| `CN` (2 qty vs `Inv 1`) | 2026-04-15 | `4300` Dr `200.00` + tax reversal | `236.00` |
| `DN` (0.5 qty vs `Inv 1`, `additional_charge`) | 2026-04-16 | Revenue + tax uplift | `59.00` |

**As-of AR Control Reconciliation (`is_reconciled=true`, `variance=0.00` across all dates):**

| `as_of_date` | Subledger / GL AR (`1200`) | `manual_or_other` | Variance |
| --- | --- | --- | --- |
| `2026-04-14` | `1603.99` | `0.00` | `0.00` |
| `2026-04-15` | `1367.99` | `0.00` | `0.00` |
| `2026-04-16` | `1426.99` | `0.00` | `0.00` |
| `2026-04-18` | `1307.99` | `0.00` | `0.00` |
| `2026-12-21` (live UI screenshot) | `1706.99` (`1883.99 + 59.00 - 236.00`) | `0.00` | `0.00` |

**Trial Balance (`2026-04-30`, balanced):** `1200` Dr `1661.99`, `2310` Cr `111.13`, `2320` Cr `111.12`, `2330` Cr `5.00`, `4100` Cr `1335.23`, `4300` Dr `200.00`, `4950` Cr `0.00`, `5950` Dr `0.49`.  
**P&L Net Income:** `1134.74`. **Balance Sheet:** `is_balanced = true`.

---

## 5. Live Chromium Responsive, Accessibility & Role QA (B5)

- **Responsive matrix:** **`96/96`** Light/Dark × `1920x1080`, `1440x900`, `1280x800`, `390x844` checks passed with **zero horizontal overflow** (`scrollWidth <= innerWidth`) across all 12 routes (`/finance/taxes`, `/finance/invoices`, `/finance/invoices/new`, `/finance/invoices/[id]` issued & void, `/finance/notes`, `/finance/notes/[id]` Sec 34, `/finance/reconciliation`, `/settings/organizations`, `/sales/products`, `/crm/accounts/[id]`, `/sales/orders/[id]`).
- **Mobile touch targets (`390x844`):** **`{}` (zero failures)** — all `main` buttons, selects, and inputs measured `>= 44 px`.
- **Console / Runtime errors:** `console: []`, `page: []`, `http_5xx: []` across both `Admin` and `Org B` contexts.
- **Live DOM verification:**
  - Bug #2 fix confirmed: `/finance/invoices/new` populated `customer_options=7`, `revenue_options=6`.
  - Bug #3 fix confirmed: note reason options rendered `['sales_return', 'price_correction', 'deficient_service', 'tax_correction', 'additional_charge', 'other']`.
  - `admin_recon_ok=true`, `admin_sec34_visible=true`, `admin_immutable_banner=true`, `admin_ar_nav_present=true`, `back_nav_path="/finance/invoices"`.
  - `clerk_sees_draft_no_issue=true`, `accountant_no_new_btn=true`, `read_only_denied=true`, `sales_manager_denied=true`, `sales_rep_denied=true`, `org_b_isolated=true`.

### Screenshots

Stored under [docs/qa/screenshots/phase3d1/](screenshots/phase3d1/) (24 PNGs):
- `account-gst-light-1440.png`, `clerk-draft-no-issue-light-1440.png`, `org-b-invoices-empty-light-1440.png`, `products-hsn-light-1440.png`, `read-only-ar-denied-light-1440.png`, `so-ar-panel-light-1440.png`
- `invoices-light-1440.png`, `invoices-dark-1440.png`, `invoices-dark-390.png`, `invoice-new-light-1440.png`, `invoice-issued-light-1440.png`, `invoice-issued-dark-1440.png`, `invoice-issued-dark-390.png`, `invoice-void-light-1440.png`
- `notes-light-1440.png`, `note-sec34-light-1440.png`
- `recon-light-1440.png`, `recon-dark-1440.png`, `recon-dark-390.png`
- `settings-gst-light-1440.png`, `settings-gst-dark-1440.png`, `settings-gst-dark-390.png`
- `taxes-light-1440.png`, `taxes-dark-390.png`

---

## 6. Open Issues & Coverage Notes (by Severity)

| Severity | Item | Status / Impact |
| --- | --- | --- |
| **Low (Cosmetic)** | Draft invoices show default badge `Intra-State (CGST+SGST)` even for SEZ/overseas buyers until `/issue` rejects them. | Non-blocking; backend strictly blocks issuance (`409`/`422`). |
| **Info (Screenshot)** | `settings-gst-light-1440.png` captured the top of `/settings/organizations` above the scrolled `TaxGstPolicyCard`. | Layout and responsiveness passed across all viewports; visual crop only. |
| **Info (QA Script)** | `/sales/orders/{id}/handoff-to-invoicing` returned `404` during script probing (different endpoint path on Sales 2E). | `from-order` succeeded cleanly on confirmed orders and `SalesOrderArPanel` rendered `External invoice ref: INV-2627-000007` and `partially_invoiced`. |
| **Info (Unit-Only)** | Same-tab live organization switch and legacy externally-invoiced SO (`order_invoiced_externally`) were covered by Jest (`ar-3d1.test.tsx`) and backend lifecycle tests (`test_ar_3d1_lifecycle.py`) rather than re-seeded manually in the live browser script. | Cross-org isolation was additionally verified live in separate `Org A` and `Org B` browser contexts. |
| **Gate (Production)** | Statutory GST logic requires qualified CA sign-off before production deployment. | Open release gate — do not enable for production tax compliance without CA review. |

---

## 7. Recommendation & Teardown Status

- **Recommendation:** **PASS — Mark Phase 3D-1 DONE (Requires CA review before production use).** Do not start `3D-2` until approved.
- **Processes stopped:** FastAPI (`:8010`), Next.js (`:3010`), and SMTP capture (`:1025`) were stopped cleanly after QA.
- **Preserved items:** `business_suite_qa` (holding Phase 2/3A/3B/3C/3D-1 QA data), all database roles, `scripts/create-qa-database.ps1`, and `scripts/reset-qa-passwords.ps1`.
- **Safety confirmed:** `business_suite` dev DB and `.env` were never accessed or modified; zero secrets printed.
