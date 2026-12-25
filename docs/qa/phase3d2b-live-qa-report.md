# Phase 3D-2b Live Browser QA Report — Accounts Payable, Supplier Bills, 3-Way Matching & AP/GRNI Reconciliation

**Date:** 25 December 2026  
**Accepted baseline:** `3e7514f` ([CI 51768181195](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/51768181195) — 3/3 jobs green)  
**Defect-fix runtime commit:** `c9dcafb` ([CI 51787317817](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/51787317817))  
**Outcome:** **PASS — Phase 3D-2b DONE (qualified CA review and Delivery/COGS remain required before production adoption)**

## 1. Scope & Non-Goals

Real headless Google Chrome (`playwright-core`) exercised the production-built Next.js 15 frontend (`next build` + `next start`), live FastAPI backend (`run_server.py`), PostgreSQL 16 (`bs_3d2b_qa_live`), and isolated Redis DBs (`/15`, `/14`, `/13`).

- **In scope:** Phase `3D-2b` AP Bills, Three-Way Matching, Override/Invalidation, Posting/Voiding/SoD, AP Debit & Credit Notes (buyer perspective), RTS settlement before & after billing, Supplier Outstanding Balance, AP (`2100`) & GRNI (`2150`) reconciliation, CSV export parity, RBAC/tenant isolation, known limitations review, and Light/Dark responsive QA.
- **Explicitly deferred:** Phase `3D-3` (supplier payments, payment allocations, bank reconciliation), RCM posting, blocked ITC on inventory/capital goods, and Delivery/COGS. **Qualified Chartered Accountant (CA) review remains mandatory before real business adoption.**

## 2. Isolated Disposable QA Environment

| Component | Target |
| --- | --- |
| PostgreSQL database | Fresh disposable `bs_3d2b_qa_live` on `127.0.0.1:5432` (**never** touched `business_suite`, `business_suite_qa`, or `bs-demo`) |
| DB roles | Disposable `qa3d2b_migrator` (`db_migrator` member) and `qa3d2b_runtime` (`app_runtime` member), both `rolsuper=false`, `rolbypassrls=false`; read-only `qa3d2b_discovery` |
| Redis / Celery | Isolated DBs `redis://127.0.0.1:6379/15` (cache/rate limit), `/14` (broker), `/13` (result backend) |
| Guardrails | `APP_ENV=test`, `QA_MODE=1`, `DISABLE_DOTENV=1`, `REQUIRE_DB_TARGET_GUARD=1`, explicit URLs and expected target env vars |
| Alembic revision | Fresh upgrade from empty schema to **`20261222_0020`** (`20261222_0020_ap_bills_matching`) |
| Permission backfills | All `--catalog-only` backfills executed: 2D (`2`), 2E (`23`), 3A (`12`), 3B (`25`), 3C (`16`), 3D-1 (`14`), 3D-2a (`2`), **3D-2b (`14`)** |
| FastAPI backend | `http://127.0.0.1:38202` — 9/9 core readiness checks OK (`database`, `redis`, `crm_report_permissions`, `sales_permissions`, `inventory_permissions`, `procurement_permissions`, `finance_permissions`, `ar_permissions`, `ap_permissions`). *(Note: `tenant_discovery` readiness probe checks the global role name `tenant_discovery`, which was not created globally in order to avoid touching shared PostgreSQL roles; all functional endpoints operated normally.)* |
| Next.js frontend | `next build` (`53/53` pages) + `next start` at `http://127.0.0.1:33202` targeting `http://127.0.0.1:38202` |
| Browser | Installed Google Chrome headless via `playwright-core` (isolated in scratch directory; zero repo dependency added) |

## 3. Synthetic QA Tenants & Fixtures

- **Org A (`AP QA Active`, `a3df78d1-be66-4886-8117-4fa2f548dc85`):** INR, Apr FY start (`FY2026-27`), `gst_registered=true`, `gstin=27AABCU9603R1ZN` (Maharashtra `27`), `invoice_rounding_mode="rupee_nearest"`, Inventory GL **enabled only here** (`cutover_date=2026-12-25`, opening JE `JE-2026-000001`), `ap_allow_self_issue_bill=false`.
  - `Admin A` (`organization_admin`): creates drafts, submits RTS, checks match/reconciliation.
  - `Poster A` (`organization_admin`): approves POs/GRNs and posts/voids AP bills/notes (enforcing SoD).
  - `Viewer A` (`read_only`): zero AP permissions.
- **Org B (`AP QA Isolated`, `982471aa-afc2-4c52-937e-5271ff8dbe84`):** separate tenant with `Admin B` (`organization_admin`).
- **Pre-cutover GRNs (Org A):** `10 @ INR 100.00` marked `opening_seeded` (`2150 GRNI = 1000.00`); `5 @ INR 100.00` left `legacy_unposted`.
- **Post-cutover Procurement (Org A):**
  - `PO #1 + GRN #1`: `10 @ INR 100.00` (`GRNI +1000.00`).
  - `PO #2`: service line (`SUP-KA`, state `29`, inter-state IGST).
  - `PO #3`: **`22` posted GRNs** (`1 @ INR 10.00` each, `GRNI +220.00`) for Known Limitation #1.
- **Initial Reconciliation:** AP `2100` = `0.00` (`variance = 0.00`), GRNI `2150` = **`2220.00`** (`1000 + 1000 + 220`, `variance = 0.00`, `unexplained_residuals = []`).

## 4. Functional Matrix & Accounting Tie-Outs

| Scenario | Actual Result | Pass |
| --- | --- | --- |
| `legacy_unposted` GRN bill blocked | Rejected (`400`/`409`/`422`); cannot debit `2150` | PASS |
| Controlled accounts `1300`/`1310`/`2150` on standalone bill | All three rejected | PASS |
| Reverse charge (RCM) bill | Rejected (`422 unsupported_rcm_scenario`) | PASS |
| Duplicate supplier invoice (normalized whitespace/case) | Rejected (`409 duplicate_supplier_invoice` for `"  mh/2026/001  "`) | PASS |
| Partial GRN bill #1 + SoD (`Admin A` create → `Admin A` post `403` → `Poster A` post `200`) | `BILL-2627-000001`: `4 × 100.00 + 18% GST (72.00) = INR 472.00` | PASS |
| Quantity overbilling (7 vs 6 remaining) | Override rejected & post rejected (`409`); draft deleted | PASS |
| Price discrepancy → override → draft edit invalidates override → re-approve → post | `BILL-2627-000002`: `110.00` flagged `mismatch_pending_override`, approved, edited to `112.00` (reverted to `mismatch_pending_override`), re-approved, posted = **`INR 224.00`** (`GRNI 200.00`, **`PPV 24.00`**) | PASS |
| Stale-version conflict & idempotency retry replay | Old `expected_version=1` → `409`; repeated `POST` with identical `Idempotency-Key` returned identical `BILL-2627-000002` | PASS |
| Posted-document immutability | `PATCH` and `DELETE` on posted `BILL-2627-000002` → `409` | PASS |
| Inter-state PO Service bill (`SUP-KA` `29` vs Org `27`) | `BILL-2627-000003`: `500.00 + IGST 90.00 = INR 590.00` | PASS |
| Standalone blocked ITC (`5650`) + Sec 170 rounding | `BILL-2627-000004`: `100.42 + tax 18.08 + round_off 0.50 = INR 119.00` | PASS |
| Same-period bill voiding | `BILL-2627-000005` (`75.00`) posted & voided cleanly; excluded from AP balance | PASS |
| RTS before billing (`auto`) & RTS after billing (`already_billed`) | Both created cleanly; billed return tracked `billed_qty_returned = 1.0000`, `pending_credit_qty = 1.0000` | PASS |
| AP Debit Note (`DNAP-`, reduces AP, settles RTS) & duplicate over-settlement block | `DNAP-2627-000001`: **`INR 118.00`** (`100.00 + 18.00 GST`); second attempt on same reversal line blocked (`409`) | PASS |
| AP Credit Note (`CNAP-`, increases AP, `restores_qty=false`) | `CNAP-2627-000001`: **`INR 20.00`** (`restores_qty=false`) | PASS |
| Supplier Outstanding Balance (`SUP-MH`) | `815.00 (bills) + 20.00 (CN) - 118.00 (DN) - 0.00 (paid) = INR 717.00` | PASS |
| CSV filter parity | `/finance/bills/export?status=posted&supplier_id=SUP-MH` → `3` rows; `/finance/ap-notes/export?note_type=debit_note&status=posted` → `1` row | PASS |

### Final Hand-Calculated Tie-Out (`2026-12-25`, `INR`)

- **AP Control (`2100`):** `SUP-MH (717.00) + SUP-KA (590.00)` = **`1307.00`** | GL = **`1307.00`** | Variance = **`0.00`** (`is_reconciled=true`)
- **GRNI Control (`2150`):** `2220.00 (initial) - 400.00 (BILL-1) - 200.00 (BILL-2) - 100.00 (unbilled RTS) - 100.00 (billed RTS) + 100.00 (DNAP-1 credit)` = **`1520.00`** | GL = **`1520.00`** | Variance = **`0.00`** (`unexplained_residuals=[]`, `is_reconciled=true`)

## 5. Security, RBAC & Tenant Isolation

- **API:** `Viewer A` (`read_only`) received HTTP **`403`** on `/finance/bills`, `/finance/ap-notes`, `/finance/reconciliation/ap-control`, and `/finance/reconciliation/grni-control`. `Admin B` (Org B) received HTTP **`404`** on Org A's bill and `match-details`.
- **Live Browser:** Switched into Org A, `Viewer A`'s sidebar hid `Supplier Bills` and `AP Debit & Credit Notes`, and direct navigation displayed `You do not have access to this Finance view`. In Org B, `Admin B` saw zero Org A bills and `Supplier bill not found` on direct bill URL navigation.

## 6. Known Limitations Review & Fixes Applied (`c9dcafb`)

1. **POs with `> 20` GRNs — CONFIRMED DEFECT, FIXED:**
   - **Finding:** On `/finance/bills/new` with PO #3 (`22` posted GRNs), the `Posted GRN Line *` dropdown loaded only **`20`** receipts due to `.slice(0, MAX_PO_GRN_DETAILS)` / `.slice(0, 20)` in `bills/new/page.tsx`, `bills/[id]/page.tsx`, and `ap-notes/new/page.tsx` — making **`2` eligible GRNs inaccessible**.
   - **Fix & live proof:** Removed the 20-GRN cap across all three pages with regression tests in `frontend/tests/ap-3d2b.test.tsx`. Re-verified live in Chromium: **dropdown loaded `22 / 22` GRNs (`inaccessibleGrns: 0`)**.
2. **Tax & Rounding Preview Consistency — CONFIRMED GAP, FIXED:**
   - **Finding:** `bills/new/page.tsx` and `bills/[id]/page.tsx` hardcoded `roundingMode = "none"`, showing `118.50` for `100.42 @ 18% GST` while the `rupee_nearest` backend authoritatively posted **`119.00`** (`+0.50` Sec 170 round-off).
   - **Fix & live proof:** Wired `useOrganizationSettings(canReadOrgSettings)` for `invoice_rounding_mode` and `gst_state_code` (gracefully falling back to `"none"` if the user lacks `organizations:settings:read`). Re-verified live in Chromium: preview displayed line total `118.50` **and** rounded grand total **`119.00`** (`+0.50` round-off), matching the backend.
3. **Minor Visual Polish (found inspecting screenshots) — FIXED:**
   - Removed duplicate `"FY "` prefix (`FY FY2026-27` → `FY2026-27`) across `bills/page.tsx`, `bills/[id]/page.tsx`, `ap-notes/page.tsx`, and `ap-notes/[id]/page.tsx`.
   - Fixed misleading subtitle on `ap-notes/[id]/page.tsx`: RTS quantity-settlement Debit Notes have `note.restores_qty=false` on the header (stock was already reversed during GRN RTS), so the card now checks `note.lines.some((ln) => ln.is_quantity_settlement)` and accurately displays `"RTS quantity settlement (clears billed RTS; stock already reversed on GRN return)"`.
4. **Draft AP Note Line Editing — EVALUATION & RECOMMENDATION:**
   - **Current state:** `/finance/ap-notes/[id]` supports editing draft **header** fields (`supplier_note_number`, dates, `reason_code`, `reason_text`, `notes`). Modifying lines on an unposted draft requires deleting the draft and creating a new draft.
   - **Recommendation:** **Non-blocking for Phase `3D-2b` acceptance.** Posted notes are immutable anyway, draft deletion is zero-GL-impact and instantaneous, and full line-level editing can be added cleanly as a usability enhancement alongside Phase `3D-3` or a small follow-up PR without delaying AP sign-off.

## 7. Responsive, Accessibility & Diagnostics

- **Matrix:** **88 / 88** checks (`11` pages × `Light` / `Dark` × `1920`, `1440`, `1280`, `390 px`).
- **Pages checked:** `/finance/bills`, `/finance/bills/new`, `/finance/bills/[id]` (partial & PPV), `/finance/ap-notes`, `/finance/ap-notes/new`, `/finance/ap-notes/[id]` (DN & CN), `/finance/reconciliation`, `/procurement/receipts/[id]`, `/procurement/suppliers/[id]`.
- **Horizontal overflow (`scrollWidth <= innerWidth + 1`):** **`0` failures**.
- **Mobile 44 px targets (`390 px`):** **`0` undersized buttons**.
- **Modal accessibility:** `Create Bill Draft` modal exposes `role="dialog"` and closes on `Escape`.
- **Browser errors:** `0` uncaught `pageerror`, `0` unexpected `5xx`. *(The only 2 `503` responses were `/api/v1/health/ready` reporting `qa3d2b_discovery` ≠ global `tenant_discovery` role name; the only `404` was the intentional cross-tenant Org B navigation to Org A's bill.)*

## 8. Evidence Screenshots (`docs/qa/phase3d2b-live/`)

- [Supplier Bills — Light 1440 px](phase3d2b-live/bills-list-light-1440.png)
- [Supplier Bills — Dark 390 px](phase3d2b-live/bills-list-dark-390.png)
- [New Supplier Bill — Light 1440 px](phase3d2b-live/bills-new-light-1440.png)
- [PPV Bill Detail (Override Approved) — Light 1440 px](phase3d2b-live/bill-ppv-light-1440.png)
- [AP Debit Note (`DNAP-`) — Light 1440 px](phase3d2b-live/ap-note-dn-light-1440.png)
- [Reconciliation — Light 1440 px](phase3d2b-live/reconciliation-light-1440.png)
- [Reconciliation — Dark 390 px](phase3d2b-live/reconciliation-dark-390.png)
- [GRN Detail (Linked Bills & RTS) — Light 1440 px](phase3d2b-live/grn-detail-light-1440.png)
- [Supplier Detail (Outstanding INR 717.00) — Light 1440 px](phase3d2b-live/supplier-detail-light-1440.png)
- [Unauthorized Viewer Denied — Light 1440 px](phase3d2b-live/viewer-denied-light-1440.png)
