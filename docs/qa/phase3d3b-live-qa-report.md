# Phase 3D-3b Live Chromium QA Report — Supplier Payments

**Date:** 29 December 2026  
**Baseline commit:** `a6dbd16` on `main` ([CI run 52551588348](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/52551588348) — 3/3 green)  
**Alembic head:** `20261228_0022` (`20261228_0022_supplier_payments`)  
**Verdict:** **PASS — Phase 3D-3b DONE** *(zero functional product defects found; qualified CA review and Delivery/COGS remain mandatory before real business adoption)*

## 1. Environment & Safety

- **Disposable PostgreSQL 16:** `qa3d3b-postgres` (`pgvector/pgvector:pg16`, `--tmpfs /var/lib/postgresql/data`, `127.0.0.1:25432`, DB `business_suite_qa_3d3b`). Bootstrapped with `database/schemas/001_extensions_and_roles.sql` and `scripts/provision-tenant-discovery.sql`.
- **Disposable Redis:** `qa3d3b-redis` (`redis:7-alpine`, `127.0.0.1:26379`, DBs `/15`, `/14`, `/13`).
- **Safety guard:** `QA_MODE=1`, `DISABLE_DOTENV=1`, `REQUIRE_DB_TARGET_GUARD=1`, all 9 `EXPECTED_*` env vars matched. Runtime verified as `app_runtime` (`rolsuper=False, rolbypassrls=False`, `server_port=25432`).
- **QA servers:** FastAPI backend on `http://127.0.0.1:18100` (`ALLOWED_ORIGINS='["http://127.0.0.1:13100"]'`, `/api/v1/health/ready` **12/12 `ok`**); Next.js production server on `http://127.0.0.1:13100` (`59/59` routes).
- **Untouched:** `business_suite`, `business_suite_qa`, `.env`, all 4 `bs-demo-*` containers/images/volumes (`13000/18000/15432/16379`), existing migrations `0001`–`0022`, RLS policies, and untracked `scripts/create-qa-database.ps1` / `scripts/reset-qa-passwords.ps1`.
- **Credentials hygiene:** Ephemeral synthetic QA password passed via transient environment variable only; never committed, logged, or screenshotted.

## 2. B1 — Migrations, Backfills & Seed Data

- Fresh `alembic upgrade head` → `20261228_0022`.
- All 10 `--catalog-only` backfills succeeded (`2D` +2, `2E` +23, `3A` +12, `3B` +25, `3C` +16, `3D-1` +14, `3D-2a` +2, `3D-2b` +14, `3D-3a` +10, `3D-3b` +10). Second run of `backfill_supplier_payments_3d3b --catalog-only` returned `permissions_added: 0`.
- `backfill_supplier_payments_3d3b --all-orgs` (as `tenant_discovery`) ran **twice** idempotently: `{'organizations_processed': 2, 'permissions_added': 0, 'roles_created': 0, 'grants_added': 0, 'coa_accounts_added': 0, 'coa_collisions': 0}`.
- **Org A (`qa-alpha`, `32dfae4b-0f21-4cf6-98f0-37184d842b47`):** Admin, 6 custom-role users (`read-only`, `maker`, `poster`, `ops`, `export-only`, `none`), dual-org switcher, 2 suppliers (`Alpha Steel Ltd`, `Beta Components`), 1 customer (`Gamma Buyer Co`), `HDFC-QA` (bank) & `CSH-QA` (cash), 4 posted AP bills (`10000`, `5000`, `3000` Alpha; `4000` Beta), 1 issued AR invoice (`5000`).
- **Org B (`qa-beta`, `8851d1d6-e42d-402a-8993-a115b3d80933`):** Admin, switcher, supplier (`Omega Parts Pvt`), `ICICI-B` (bank), 1 posted AP bill (`2500`).

## 3. B2 — Activation Preflights & Independence

| Check | Result | Detail |
| --- | --- | --- |
| Inactive `1410` GL account | **PASS** | `422 invalid_account_mapping` |
| No active payment account | **PASS** | `409 payment_account_required` |
| Legacy nonzero `ap_bills.amount_paid` (tested via draft bill because `prevent_ap_bill_mutation()` blocks updating posted bills even as `postgres`) | **PASS** | `409 legacy_nonzero_amount_paid` |
| Unexplained `1410` GL balance (`100.00`) in UI | **PASS** | UI displayed `code: existing_advance_gl_balance` ([`01-settings-disabled-preflight.png`](phase3d3b-live/01-settings-disabled-preflight.png)) |
| Org A activation via UI (`allow_self_post=false`) | **PASS** | `ACTIVE`, readable `1410 — Supplier Advances` (no raw UUID), self-post panel `read-only` ([`02-settings-active-org-a.png`](phase3d3b-live/02-settings-active-org-a.png)) |
| Duplicate activation | **PASS** | `409` |
| Independence (`receipts_enabled=false` while `supplier_payments_enabled=true`) | **PASS** | Receipt create rejected `409 receipts_not_enabled` |
| Org B activation (`allow_self_post=true`) + self-post | **PASS** | `200`, `status=posted` |
| Receipt Settings readable GL name fix (`5ac9c22`) | **PASS** | Displays `2410 — Customer Advances` (no raw UUID) |

*Note:* The reverse independence direction (`supplier_payments_enabled=false` while `receipts_enabled=true`) is proven by backend automated test `test_activation_independence_and_preflight_guards` rather than bypassing one-way activation in the QA DB.

## 4. B3 — Functional Lifecycle, Closed Periods, CSV & Accounting Evidence

- **Maker/Poster/Ops Chromium lifecycle (`PAY-FY2026-000001`):**
  - Maker created `10000.00` draft with `7000.00` initial allocation to `BILL-2026-000001` via UI ([`03-new-payment-draft.png`](phase3d3b-live/03-new-payment-draft.png)), edited to `v2`, and submitted.
  - Maker self-post blocked (`403`, SoD enforced when `allow_self_post=false`).
  - Poster rejected back to `draft`; Maker re-submitted; Poster posted (`gross=10000.00`, `applied=7000.00`, `advance=3000.00`; [`04-payment-detail-posted.png`](phase3d3b-live/04-payment-detail-posted.png)).
  - AP bill detail shows derived `Paid 7000.00`, `Outstanding 3000.00`, `"All Supplier Payments"` button, and supplier-wide disclaimer (`"not limited to this bill"`; [`05-bill-detail-paid.png`](phase3d3b-live/05-bill-detail-paid.png)).
  - Bill void blocked while active payment applied (`409 bill_has_payments`).
  - Remaining `3000.00` advance allocated to `BILL-2026-000003`, fully unapplied (`3000.00` returned to `1410`), reapplied, then entire payment reversed (`status=reversed`, `adv=0.00`, `alloc=0.00`).
- **Unallocated advance & multi-bill allocation:** `4000.00` advance posted (`QA-ADV-4000`), applied across `BILL-2026-000002` (`2500.00`) + `BILL-2026-000003` (`1500.00`). Draft cancel also verified cleanly.
- **Closed fiscal periods (with `Idempotency-Key`):**
  - `November 2026` soft-closed (`200`): post without override reason blocked (`422 unprocessable_entity`); post with `finance:periods:post_closed` + reason allowed (`200`).
  - `December 2026` temporarily soft-closed (`200`): `ops` reversal without `post_closed` permission blocked (`409 period_closed`); reopened (`200`).
  - `October 2026` hard-closed (`200`): post even with `finance:periods:post_closed` + reason blocked (`409 period_closed`).
- **CSV export:** Read-only role denied (`403`); export-only role allowed (`200`); formula escaping neutralizes `=SUM(A1:A2)` → `'=SUM(A1:A2)` and `=HYPERLINK("x")` → `'=HYPERLINK("x")` in exported columns (`cash_voucher_no`, `reference`); tenant isolation confirmed using unique UTRs (Org B contains `BETA-UTR-1` and excludes `QA-MAIN-UTR-10000` / `QA-ADV-4000`).
- **Regression smoke:** `/finance/receipts`, `/finance/bills`, `/finance/ap-notes`, `/inventory`, and `/finance/reports` all load cleanly with zero 5xx/page errors.

### Exact PostgreSQL Journal Lines (`PAY-FY2026-000001`)

*Why `JE-2026-000001` is not listed below:* Prior to posting `PAY-FY2026-000001`, Org A (`qa-alpha`) already posted 7 journal entries: `JE-2026-000001`–`000004` (the 4 seeded AP bills: `10000.00`, `5000.00`, `3000.00`, `4000.00`), `JE-2026-000005` (the seeded `5000.00` AR invoice), `JE-2026-000006` (B2 unexplained `1410` balance test `100.00`), and `JE-2026-000007` (its reversal). Accordingly, `PAY-FY2026-000001`'s `post` entry was numbered `JE-2026-000008`. *(By contrast, the earlier `JE-2026-000002`–`000007` example in `PROJECT_STATUS.md` came from the isolated unit test `test_b5_exact_accounting_lifecycle_and_reconciliation`, which posted only one bill `JE-2026-000001` before its payment.)*

```text
JE-2026-000008 | post    | 1410 Supplier Advances      | Dr 10000.00 | Cr     0.00
JE-2026-000008 | post    | 1120 Operating Bank Account | Dr     0.00 | Cr 10000.00
JE-2026-000009 | apply   | 2100 Accounts Payable       | Dr  7000.00 | Cr     0.00
JE-2026-000009 | apply   | 1410 Supplier Advances      | Dr     0.00 | Cr  7000.00
JE-2026-000010 | apply   | 2100 Accounts Payable       | Dr  3000.00 | Cr     0.00
JE-2026-000010 | apply   | 1410 Supplier Advances      | Dr     0.00 | Cr  3000.00
JE-2026-000011 | reverse | 2100 Accounts Payable       | Dr     0.00 | Cr  3000.00
JE-2026-000011 | reverse | 1410 Supplier Advances      | Dr  3000.00 | Cr     0.00
JE-2026-000012 | apply   | 2100 Accounts Payable       | Dr  3000.00 | Cr     0.00
JE-2026-000012 | apply   | 1410 Supplier Advances      | Dr     0.00 | Cr  3000.00
JE-2026-000013 | reverse | 2100 Accounts Payable       | Dr     0.00 | Cr  3000.00
JE-2026-000013 | reverse | 1410 Supplier Advances      | Dr  3000.00 | Cr     0.00
JE-2026-000014 | reverse | 2100 Accounts Payable       | Dr     0.00 | Cr  7000.00
JE-2026-000014 | reverse | 1410 Supplier Advances      | Dr  7000.00 | Cr     0.00
JE-2026-000015 | reverse | 1410 Supplier Advances      | Dr     0.00 | Cr 10000.00
JE-2026-000015 | reverse | 1120 Operating Bank Account | Dr 10000.00 | Cr     0.00
```

### Final Reconciliation & SQL Tie-Out (Org A, `2026-12-29`, INR)

| Account / Report | Subledger | GL Balance | Variance | Status |
| --- | --- | --- | --- | --- |
| AP Control (`2100`, `/finance/reconciliation/ap-control`) | `18000.00` (`22000.00` bills − `4000.00` paid) | `18000.00` (`22000.00` AP − `4000.00` payments, `manual_or_other=0.00`) | **`0.00`** | **PASS** |
| Supplier Advances (`1410`, `/finance/reconciliation/supplier-advances`) | `0.00` (`4000.00` gross − `4000.00` applied) | `0.00` (`manual_or_other=0.00`) | **`0.00`** | **PASS** |
| Direct SQL check (`fin_journal_lines`) | `2100 = 18000.00`, `1410 = 0.00` | Bank `1120 = -3750.00` (`-4000.00 + 250.00`) | **`0.00`** | **PASS** |
| GRNI (`2150`) | `0.00` | `0.00` (unchanged by settlement) | **`0.00`** | **PASS** |
| Trial Balance (`to_date=2026-12-29`) | Closing Dr `27000.00` | Closing Cr `27000.00` | **`0.00`** | **PASS** |

*Mid-flight check:* During an earlier run with `200.00` of unreversed advances posted, `/reconciliation/supplier-advances` also reconciled with `sub=200.00`, `gl=200.00`, `variance=0.00`.

*Bill outstanding restoration after reversing `PAY-FY2026-000001`:*
- `BILL-2026-000001` (`10000.00` gross): `JE-2026-000009` applied `7000.00` (paid `7000.00`, outstanding `3000.00`); `JE-2026-000014` reversed `7000.00` → **restored to paid `0.00`, outstanding `10000.00`**.
- `BILL-2026-000003` (`3000.00` gross): `JE-2026-000010` applied `3000.00` → `JE-2026-000011` unapplied `3000.00` → `JE-2026-000012` reapplied `3000.00` → `JE-2026-000013` reversed `3000.00` → **restored to paid `0.00`, outstanding `3000.00`** before `QA-ADV-4000` applied `1500.00` (final outstanding `1500.00`).
- Final AP Control tie-out confirms exact sum: `10000.00 (BILL-1) + 2500.00 (BILL-2 after QA-ADV-4000 2500.00) + 1500.00 (BILL-3 after QA-ADV-4000 1500.00) + 4000.00 (BILL-4 Beta) = 18000.00`.

### Test Coverage Matrix: Browser UI vs. API/Backend

| Scenario | Verified via |
| --- | --- |
| Preflight unexplained `1410` error, Org A UI activation, readable `1410` / `2410` GL names, read-only SoD | **Real Chromium UI** |
| Inactive `1410`, no active payment account, legacy nonzero `amount_paid`, duplicate activation, `receipts_enabled=false` independence, Org B self-post | **Live QA API** |
| Reverse independence (`supplier_payments_enabled=false` while `receipts_enabled=true`) | **Backend automated test** (`test_activation_independence_and_preflight_guards`) |
| Draft create (`10000` w/ `7000` alloc), edit (`v2`), submit, posted detail, bill detail `"All Supplier Payments"` disclaimer, double-click `Save Draft`/`Post`/`Allocate`/`Full Unapply`/`Reverse` | **Real Chromium UI** |
| Maker SoD block (`403`), reject/resubmit/post, bill void block (`409`), multi-bill `QA-ADV-4000`, draft cancel, lost-response `Idempotency-Key` replay | **Live QA API** |
| Closed periods (soft-closed w/o reason `422`, soft-closed w/ perm+reason `200`, reversal into soft-closed `409`, hard-closed `409`) | **Live QA API** |
| Two-tab stale-version `409` + `Reload latest` reset, business-rule `409` (`duplicate_bank_movement`) w/o reload banner, comma/3-decimal button disable, long memo, refresh, back/forward, `Escape` modal dismiss | **Real Chromium UI** |
| Over-allocation, huge/zero/negative/3-dec/comma amounts, partial unapply, cross-supplier `party_mismatch`, cross-direction duplicate UTR | **Live QA API** |
| Custom roles `(a)`–`(e)` button gating & `/settings` denial, `(f)` direct URL denial, single-session org switch cache isolation, `48/48` Light/Dark responsive & `390 px` `>= 44 px` audit | **Real Chromium UI** |
| CSV export perm gate (`403`/`200`), formula escaping (`'=SUM`, `'=HYPERLINK`), tenant isolation (unique UTRs), cross-tenant `404` | **Live QA API** |
| `360` deterministic `pg_locks` races (8 scenarios + CN-void), populated `0022` downgrade refusal | **Backend live PostgreSQL CI** |

## 5. B4 — Failure Modes, Concurrency, RBAC & Tenant Isolation

- **Lost-response replay:** Replaying `POST /post` with the same `Idempotency-Key` returned identical `PAY-FY2026-000001`.
- **UI double-click prevention:** Rapid double-click on `Save Draft` created exactly `1` draft payment; double-click on `Post`, `Allocate`, `Full Unapply`, and `Reverse` created strictly `apply=1,post=1,reverse=1,unapply=1` rows in `fin_payment_events`.
- **Two-tab stale-version `409`:** Tab 1 saved `v2`; Tab 2 saw the conflict banner + `Reload latest` ([`12-stale-version-conflict.png`](phase3d3b-live/12-stale-version-conflict.png)); clicking `Reload latest` reset Tab 2's edit state to `"Tab 1 won save"`.
- **Business-rule `409`:** Posting duplicate bank UTR (`QA-SHARED-UTR-99`) rendered `[data-error-code="duplicate_bank_movement"]` with **no** `Reload latest` stale-version banner.
- **Validation & negative cases:**
  - Over-allocation (`422`), huge amount (`99999999999999999.99` → `422`), zero (`422`), negative (`422`), 3 decimals (`422`), comma (`422`), partial unapply (`422`).
  - Cross-supplier `initial_allocations`: stored on draft create (`201`, matches `3D-3a` customer-receipt draft pattern), rejected on `post` (`422 party_mismatch`). Direct `POST /allocations` to another supplier's bill rejected (`422 party_mismatch`).
  - Cross-direction duplicate bank UTR (`QA-SHARED-UTR-99`, shared with customer receipt) rejected (`409 duplicate_bank_movement`).
  - UI proactively disables `Save Draft` on pasted comma (`1,234.56`) and 3-decimal (`12.345`) amounts; accepts long memo (`458` chars).
  - Refresh mid-flow preserves saved draft state; browser back/forward works cleanly; keyboard `Escape` dismisses modals.
- **Custom roles `(a)`–`(f)` & direct URL guards:**
  - `read-only`: `New Payment=false`, `Export CSV=false`, `/settings` denied (`true`).
  - `maker`: `New Payment=true`, `Export CSV=false`, `/settings` denied (`true`).
  - `poster`: `New Payment=false`, `Export CSV=false`, `/settings` denied (`true`).
  - `ops`: `New Payment=false`, `Export CSV=false`, `/settings` denied (`true`).
  - `export-only`: `New Payment=false`, `Export CSV=true`, `/settings` denied (`true`).
  - `none`: API `403`, direct URL renders access-denied guard ([`11-rbac-denied.png`](phase3d3b-live/11-rbac-denied.png)).
- **Tenant isolation & org switching:** Org B `GET` of Org A payment returned `404`; single-session org switch (`qa.switcher@local.qa`, Org A → Org B) cleared Org A data (`QA-MAIN-UTR-10000`) and displayed Org B (`BETA-UTR-1`) only.

## 6. B5 — Responsive Matrix, Touch Targets & Diagnostics

- **6 routes × 4 viewports (`1920`, `1440`, `1280`, `390` px) × 2 themes (`light`, `dark`) = `48/48` PASS** (zero page-level horizontal overflow on every route/viewport/theme combination).
- **Mobile `390 px` interactive control heights (`>= 44 px`):** **PASS (`0` undersized controls across all 6 routes)**.
- **Diagnostics on final suite:** `consoleErrors=0`, `pageErrors=0`, `unexpected5xx=0`.

## 7. Screenshots Captured (`docs/qa/phase3d3b-live/`)

| File | What it shows |
| --- | --- |
| `01-settings-disabled-preflight.png` | Disabled settings page showing `existing_advance_gl_balance` API error |
| `02-settings-active-org-a.png` | Active Org A settings with readable `1410 — Supplier Advances` & read-only SoD |
| `03-new-payment-draft.png` | New supplier payment form (`10000.00` gross, `7000.00` applied to `BILL-2026-000001`) |
| `04-payment-detail-posted.png` | Posted payment detail (`Immutable Payment Snapshot`, `Full Unapply`, event history) |
| `05-bill-detail-paid.png` | AP bill detail showing derived `Paid 7000.00`, `Outstanding 3000.00`, `"All Supplier Payments"` disclaimer |
| `06-reconciliation-ap-1410.png` | Light reconciliation page with AP Control & Supplier Advances (`1410`) |
| `07-supplier-payments-list.png` | Light supplier payments list |
| `08-list-dark-1440.png` | Dark supplier payments list (`1440 px`) |
| `09-detail-mobile-390.png` | Mobile reversed payment detail (`390 px`, zero overflow) |
| `10-reconciliation-dark-1440.png` | Dark reconciliation page (`1440 px`) |
| `11-rbac-denied.png` | Direct URL access-denied guard for no-permission custom role |
| `12-stale-version-conflict.png` | Two-tab stale-version `409` banner with `Reload latest` |
| `13-allocation-active.png` | Active `50.00` allocation prior to full unapply and reversal |

## 8. Non-Blocking Observations & Limitations

1. **Stale 3D-3a banner copy on Reconciliation page:** Visible in `10-reconciliation-dark-1440.png`, the amber disclaimer inside the **Customer Advances Reconciliation (2410)** card still reads *"Supplier payment writes remain disabled until Phase 3D-3b."* (left over from Phase 3D-3a). Cosmetic only; track for cleanup in a future docs/copy pass.
2. **Draft `initial_allocations` party check timing:** `POST /finance/supplier-payments` stores `pending_initial_allocations` on draft create (`201`) and enforces `422 party_mismatch` at `post` (matching the accepted `3D-3a` customer-receipt draft pattern). The UI prevents cross-supplier selection automatically.
3. **CSV columns:** `export_supplier_payments_csv` exports `payment_number`, `fy_code`, `status`, `effective_date`, `method`, `currency`, `gross_amount`, `allocated_amount`, `available_advance`, `reference`, and `cash_voucher_no` (not `memo`). Formula escaping (`'`) verified on `cash_voucher_no` and `reference`.
4. **Deferred scope:** Local DB upgrade/backfill, `3D-3c` aging, `3D-3d` bank reconciliation, RCM posting, and bank payment initiation remain deferred.

## 9. Adoption Gates

- **Qualified CA review** and **Delivery/COGS** remain **mandatory before real business adoption**.

## 10. Honest Per-Commit CI Summary (3D-3b)

| Commit | Scope | CI Result |
| --- | --- | --- |
| `0e76366`, `86a2142` | Supplier payments foundation & services | Not pushed/tested on their own (first pushed with `7631198`) |
| `7631198` | Live PG 320-race suite & OpenAPI snapshot | [52361789333](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/52361789333) **FAILED** (unmocked readiness check + leaked Redis socket) |
| `69437d5` | Readiness mock + Redis close fix | [52363069505](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/52363069505) **3/3 GREEN** |
| `61d081b` | Backend completion docs | [52544584236](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/52544584236) **3/3 GREEN** |
| `3afd661` | Step 0 evidence + 3 new direct tests (`40` CN-void races) | [52547114956](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/52547114956) **3/3 GREEN** |
| `5ac9c22`–`1dc6cec` | Receipt Settings readable GL fix + 3D-3b frontend | Not pushed/tested on their own (pushed together with `daa7a27`) |
| `daa7a27` | `supplier-payments.test.tsx` (`47/47` suites, `427/427` tests) | [52550433146](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/52550433146) **3/3 GREEN** |
| `a6dbd16` | Docs marking frontend complete, live QA pending | [52551588348](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/52551588348) **3/3 GREEN** |
| This QA closure commit | `docs/qa/phase3d3b-live-qa-report.md`, 13 screenshots, `PROJECT_STATUS.md` | Pending push |
