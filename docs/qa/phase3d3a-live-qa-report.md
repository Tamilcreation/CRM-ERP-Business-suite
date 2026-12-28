# Phase 3D-3a Live Browser QA Report — Customer Receipts, Advances & AR Settlement

**Date:** 28 December 2026  
**Baseline:** `3b5efb8` on `main` ([CI 52337351999](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/52337351999) — 3/3 jobs green)  
**Step 8 defect-fix commits:** `b50d3de` (200 deterministic A2 lock races: `5 × 2 × 20`) & `20d547b` (customer-wide receipt link label & filter banner, left-aligned reconciliation card headers, 44 px modal buttons) — [CI 52345712707](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/52345712707) (**all 3 jobs green**: Backend `298 passed, 100 skipped`, Live PostgreSQL `98 passed, 1 skipped`, Frontend `45/45` suites / `397/397` tests, `56/56` Next.js routes)  
**Outcome:** **PASS — Phase 3D-3a DONE (qualified CA review and Delivery/COGS remain mandatory before real business adoption)**

---

## 1. Scope & Non-Goals

Real headless Google Chrome (`playwright-core`) exercised the production-built Next.js 15 frontend (`next build` + `next start` on `127.0.0.1:33302`), live FastAPI backend (`run_server.py` on `127.0.0.1:38302`), isolated disposable PostgreSQL 16 (`qa3d3a-postgres`, `127.0.0.1:25432`, volume `qa3d3a_pgdata`, DB `bs_3d3a_qa_live`), and isolated disposable Redis (`qa3d3a-redis`, `127.0.0.1:26379`, DBs `/15`, `/14`, `/13`).

- **In scope:** Step 0 closure review, Receipt Settings & Payment Accounts, RBAC & tenant isolation, draft/submit/reject/cancel/post lifecycle, cash & bank receipts, full/partial/multi-invoice allocations, overpayment advances & subsequent application, duplicate reference guards, unapplication/reallocation/reversal, stale-version/closed-period/void/note guards, accounting tie-outs (UI/API/SQL/Trial Balance/historical dates), CSV parity, org switching, and Light/Dark responsive QA.
- **Out of scope / deferred:** Phase `3D-3b` supplier payments (`supplier_payments_enabled=false`), `3D-3c` aging reports, `3D-3d` bank reconciliation, local database backfills, FX, refunds, bank feeds, payment initiation, RCM posting, and Delivery/COGS. **Qualified Chartered Accountant (CA) review remains mandatory before real business adoption.**

---

## 2. Step 0 — Review Closure Findings

| # | Check | Result |
| --- | --- | --- |
| 1 | HEAD, tree, CI, migration `0021` | `3b5efb8`, CI `52337351999` green, single head `20261225_0021_payments_receipts_core.py` (`9d76771` → `6d070d7` → `074c494`). Pre-existing untracked `scripts/create-qa-database.ps1` and `scripts/reset-qa-passwords.ps1` preserved. |
| 2 | A2 race execution count | **Defect found & fixed (`b50d3de`):** `test_payments_3d3a_closure_live.py` previously used `for i in range(20): flip = i % 2 == 1` (`5 × 20 = 100` executions, 10 per ordering). Updated to `for flip in (False, True): for i in range(20):` = **`200` deterministic races (`5 × 2 × 20`)**, verified live against disposable PostgreSQL (`1 passed in 133.60s`). |
| 3 | Earlier migration `0021` form | Git history shows `9d76771` (2026-12-25), `6d070d7` (2026-12-26), `074c494` (2026-12-28). Per repo/session records, `backfill_payments_3d3a` has never been run on persistent local databases (`business_suite` / `business_suite_qa` untouched). Disposable QA database upgraded fresh to `0021`. |
| 4 | Activation with unexplained `2410` balance | Verified in `accounts_service.py`: computes `credit - debit` across `POSTED`/`REVERSED` journal lines on `adv_acct.id` and fails closed with `409 existing_advance_gl_balance` if nonzero. |
| 5 | Unauthorized soft-period override | Verified both in unit tests and live API: passing `closed_period_override_reason` without `finance:periods:post_closed` fails closed with `409 period_closed`. |
| 6 | Lost-response-after-commit replay safety | Verified in `receipts_service.py` and `test_a3_live_durable_replay_and_revoked_auth_denies_replay`: durable `FinPaymentCommand` replays authorized `200`, rejects changed payload with `422`, and blocks revoked permission with `403`. |
| 7 | Customer-filtered receipt link on invoice detail | **UX clarity gap found & fixed (`20d547b`):** Renamed `"Customer Receipts"` → **`"All Customer Receipts"`** with tooltip `"Opens all receipts for this customer (not filtered to this invoice only)."` and added an explicit customer-wide filter banner on `/finance/receipts`. |

---

## 3. Isolated Disposable QA Environment

| Component | Target |
| --- | --- |
| PostgreSQL container | `qa3d3a-postgres` (`pgvector/pgvector:pg16`, `127.0.0.1:25432`, internal port `25432`, volume `qa3d3a_pgdata`, DB `bs_3d3a_qa_live`) — **removed after QA** |
| Redis container | `qa3d3a-redis` (`redis:7-alpine`, `127.0.0.1:26379`, DBs `/15`, `/14`, `/13`) — **removed after QA** |
| Roles | `db_migrator` (`rolsuper=f, rolbypassrls=f`), `app_runtime` (`rolsuper=f, rolbypassrls=f`), `tenant_discovery` (`rolsuper=f, rolbypassrls=t`, restricted to `organizations` discovery) |
| Guardrails | `APP_ENV=test`, `QA_MODE=1`, `DISABLE_DOTENV=1`, `REQUIRE_DB_TARGET_GUARD=1`, explicit `DATABASE_URL`, `MIGRATION_DATABASE_URL`, `TENANT_DISCOVERY_DATABASE_URL`, and all `EXPECTED_*` env vars |
| Alembic revision | Fresh upgrade from empty schema to **`20261225_0021 (head)`** |
| Backfills executed | All 9 `--catalog-only` backfills (`2D`, `2E`, `3A`, `3B`, `3C`, `3D-1`, `3D-2a`, `3D-2b`, `3D-3a`: `10` permissions added) + `backfill_payments_3d3a --all-orgs` run twice idempotently (`organizations_processed=2`, `coa_collisions=0`) |
| Backend readiness | **`11 / 11` checks `OK`** (`database`, `redis`, all 8 permission catalogs including `receipts_permissions`, and `tenant_discovery`) |
| Frontend | `next build` (`56/56` routes targeting `http://127.0.0.1:38302`) + `next start` at `http://127.0.0.1:33302` |
| Untouched assets | `business_suite`, `business_suite_qa`, `.env`, and all 4 `bs-demo-*` containers/images/volumes (remained healthy throughout) |

---

## 4. Synthetic QA Tenants, Roles & Fixtures

- **Org A (`Receipts QA Active`, `receipts-qa-a`, `6ae53079-3c02-4817-a48c-01eb37ef16b9`):** `INR`, Jan FY start (`2026`), `gst_registered=false`, `receipts_enabled=false` initially, `receipts_allow_self_post=false`.
  - `Admin A` (`admin-a@qa3d3a.com`, `organization_admin`)
  - `Billing Clerk A` (`clerk-a@qa3d3a.com`, custom role: `crm:accounts:read`, `crm:accounts:read_all`, `finance:accounts:read`, `finance:invoices:read`, `finance:receipts:{read,create,update,submit,export}`)
  - `Accountant A` (`acct-a@qa3d3a.com`, custom role: `crm:accounts:read`, `crm:accounts:read_all`, `finance:receipts:{read,post,allocate,unapply,reverse,export}`, `finance:{accounts,periods,journals,reports,reconciliation,invoices,notes}:read`, **no** `finance:periods:post_closed`)
  - `Read Only A` (`viewer-a@qa3d3a.com`, `read_only`)
  - `Switch Admin` (`switch@qa3d3a.com`, `organization_admin` in both Org A and Org B)
  - Note: During QA, custom `billing_clerk`/`accountant` roles initially lacked `crm:accounts:read_all`, so `GET /crm/accounts` properly returned `[]` for unowned customers — expected RBAC scoping. Operators creating custom Finance/Billing roles must include `crm:accounts:read_all` to select tenant customers they do not own.
  - Extra GL accounts for validation: `1199` (inactive INR bank), `1198` (USD bank).
- **Org B (`Receipts QA Isolated`, `receipts-qa-b`, `02981b67-0935-4190-9315-5b0054fdca6c`):** `INR`, activated with `ORGB-BANK`, issued invoice `5000.00`, posted receipt `RCPT-FY2026-000001` (`1000.00`, `ORGB-UTR-0001`).

---

## 5. Functional QA Matrix (`20 / 20` Passed)

| Check | Result | Detail |
| --- | --- | --- |
| `rbac_api_viewer_denied` | PASS | All 4 receipt endpoints returned `403` for `Read Only A` |
| `rbac_ui_viewer_denied` | PASS | Sidebar hides `Customer Receipts` & `Receipt Settings`; direct URL shows access-denied |
| `settings_invalid_accounts_blocked` | PASS | Inactive (`1199`), USD (`1198`), and AR control (`1200`) rejected with `422` |
| `settings_accounts_and_activation_ui` | PASS | Mapped `HDFC-MAIN` + `PETTY-01` (`effective_from=2026-01-01`), Escape closes modal, typed `ACTIVATE` succeeded (`self_post=false`), repeated activation returned `409` |
| `settings_account_edit_deactivate_reactivate` | PASS | Edited, deactivated, and reactivated `PETTY-01` cleanly |
| `workflow_self_post_blocked` | PASS | Admin self-posting blocked (`403`) with `receipts_allow_self_post=false` |
| `workflow_draft_lifecycle` | PASS | Create → Edit → Submit → Reject → Cancel passed |
| `workflow_scenario_a_ui_and_immutable` | PASS | `RCPT-FY2026-000001` via Chromium: gross `7000.00`, applied `7000.00`, advance `0.00`, double-click post safe (`Confirm Post` disabled + detached), `PATCH` posted returned `409` |
| `invoice_detail_derived_paid_ui` | PASS | `INV-SCEN-A` displays derived paid `7000.00`, outstanding `3000.00`, void-blocked notice |
| `workflow_scenario_b_and_replay` | PASS | `RCPT-FY2026-000002`: gross `15000.00`, applied `10000.00`, advance `5000.00`, idempotent replay identical |
| `workflow_apply_advance` | PASS | Applied `3000.00` from Scenario B advance to `INV-ADV-APPLY`; remaining advance `2000.00` |
| `workflow_cash_multi_invoice` | PASS | `RCPT-FY2026-000003`: cash `4000.00` split `2500.00` + `1500.00` |
| `workflow_duplicates_blocked` | PASS | Duplicate `UTR-SCENA-001` (`409 duplicate_bank_movement`) & `CASH-VOUCH-001` (`409`) rejected |
| `workflow_scenario_c_unapply_realloc_reverse` | PASS | `RCPT-FY2026-000004`: partial unapply `422`, full unapply, dup unapply `409`, reallocate, reverse, dup reverse `409` |
| `corrections_guards_and_notes` | PASS | Stale `409`, over-alloc blocked, void-with-receipt `409`, DN `+200.00` / CN `-500.00` → open `1700.00` |
| `corrections_soft_period_unauthorized_override` | PASS | Override reason without `finance:periods:post_closed` rejected with `409 period_closed` |
| `accounting_historical_and_final_tie_out` | PASS | `2026-12-24`/`26`/`28` AR `1200` & Adv `2410` `variance=0.00`, Trial Balance `36400.00 / 36400.00` |
| `csv_export_tenant_parity` | PASS | CSV export contains Org A rows only and respects permissions |
| `tenant_isolation_and_switch` | PASS | Cross-tenant API `404`, Org B CSV isolated, live org switch cleared Org A cache and displayed Org B |
| `responsive_matrix_48` | PASS | `48/48` checks, `overflowFails=0`, `undersizedMobileFails=0` |

**Diagnostics:** `pageErrors=0`, `unexpected5xx=0`, `unexpected4xx=0`.

---

## 6. Independent Accounting Verification (API, UI, Trial Balance & Raw SQL)

### Historical As-of Reconciliation (Org A, `INR`)

| Date | AR `1200` Subledger | AR `1200` GL | AR Variance | Adv `2410` Subledger | Adv `2410` GL | Adv Variance |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `2026-12-24` | `12900.00` | `12900.00` | `0.00` | `5000.00` | `5000.00` | `0.00` |
| `2026-12-26` | `9900.00` | `9900.00` | `0.00` | `7000.00` | `7000.00` | `0.00` |
| `2026-12-28` | `9900.00` | `9900.00` | `0.00` | `2000.00` | `2000.00` | `0.00` |

### Raw PostgreSQL GL Balances & Trial Balance (`2026-12-28`, `INR`)

| Account | Name | Total Dr | Total Cr | Net Dr / (Cr) |
| --- | --- | ---: | ---: | ---: |
| `1110` | Cash on Hand | `4000.00` | `0.00` | `4000.00` |
| `1120` | Operating Bank Account | `27000.00` | `5000.00` | `22000.00` |
| `1200` | Accounts Receivable | `42400.00` | `32500.00` | `9900.00` |
| `2410` | Customer Advances | `37000.00` | `39000.00` | `(2000.00)` |
| `4200` | Service Revenue | `0.00` | `34400.00` | `(34400.00)` |
| `4300` | Sales Discounts & Returns | `500.00` | `0.00` | `500.00` |

- **Trial Balance:** Period `110900.00 == 110900.00` | Closing **`36400.00 == 36400.00`** (`is_balanced=true`).

### Balanced `payments` Journal Entries (Raw SQL — `14/14` balanced)

| Entry # | Posting Date | Source Type | Debit | Credit |
| --- | --- | --- | ---: | ---: |
| `JE-2026-000009` | `2026-12-24` | `receipt_post` | `7000.00` | `7000.00` |
| `JE-2026-000010` | `2026-12-24` | `receipt_apply` | `7000.00` | `7000.00` |
| `JE-2026-000011` | `2026-12-24` | `receipt_post` | `15000.00` | `15000.00` |
| `JE-2026-000012` | `2026-12-24` | `receipt_apply` | `10000.00` | `10000.00` |
| `JE-2026-000014` | `2026-12-24` | `receipt_post` | `4000.00` | `4000.00` |
| `JE-2026-000015` | `2026-12-24` | `receipt_apply` | `2500.00` | `2500.00` |
| `JE-2026-000016` | `2026-12-24` | `receipt_apply` | `1500.00` | `1500.00` |
| `JE-2026-000013` | `2026-12-25` | `receipt_apply` | `3000.00` | `3000.00` |
| `JE-2026-000017` | `2026-12-25` | `receipt_post` | `5000.00` | `5000.00` |
| `JE-2026-000018` | `2026-12-25` | `receipt_apply` | `4000.00` | `4000.00` |
| `JE-2026-000019` | `2026-12-26` | `receipt_unapply` | `4000.00` | `4000.00` |
| `JE-2026-000020` | `2026-12-27` | `receipt_apply` | `4000.00` | `4000.00` |
| `JE-2026-000021` | `2026-12-28` | `receipt_unapply` | `4000.00` | `4000.00` |
| `JE-2026-000022` | `2026-12-28` | `receipt_reverse` | `5000.00` | `5000.00` |

---

## 7. Responsive Matrix & Screenshot Evidence (`docs/qa/phase3d3a-live/`)

- **Matrix:** **`48 / 48`** checks (`6` routes × `Light` / `Dark` × `1920`, `1440`, `1280`, `390 px`), `overflowFails=0`, `undersizedMobileFails=0`.
- **Minor visual polish fixed in `20d547b`:** Left-aligned `CardHeader` on `CustomerAdvancesPanel` / `CustomerOutstandingPanel` (previously centered on desktop) and added `min-h-[44px] sm:min-h-0` to `Reject` / `Cancel` modal buttons.
- **Screenshots:**
  - [Settings Enabled — Light 1440 px](phase3d3a-live/settings-enabled-light-1440.png)
  - [New Receipt Scenario A — Light 1440 px](phase3d3a-live/receipt-new-scena-light-1440.png)
  - [Posted Receipt Scenario A — Light 1440 px](phase3d3a-live/receipt-posted-scena-light-1440.png)
  - [Invoice Detail Derived Paid — Light 1440 px](phase3d3a-live/invoice-detail-paid-light-1440.png)
  - [Customer Receipts List — Light 1440 px](phase3d3a-live/receipts-list-light-1440.png)
  - [Customer Receipts List — Dark 1440 px](phase3d3a-live/receipts-list-dark-1440.png)
  - [Customer Receipts List — Dark 390 px](phase3d3a-live/receipts-list-dark-390.png)
  - [Receipt Detail — Dark 390 px](phase3d3a-live/receipt-detail-dark-390.png)
  - [Reconciliation — Light 1440 px](phase3d3a-live/reconciliation-light-1440.png)
  - [Reconciliation — Dark 390 px](phase3d3a-live/reconciliation-dark-390.png)
  - [Viewer Denied — Light 1440 px](phase3d3a-live/viewer-denied-light-1440.png)

---

## 8. Limitations, Adoption Gates & Remaining Work

- **Not run / deferred:** Local database backfills (`business_suite` / `business_suite_qa`), Phase `3D-3b` supplier payments (`supplier_payments_enabled=false`), `3D-3c` aging reports, `3D-3d` bank reconciliation, FX, refunds, bank feeds, payment initiation, and RCM posting.
- **Minor non-blocking polish:** `Receipt Settings` displays the raw UUID for `Customer Advance GL` (`2410`) when enabled.
- **Mandatory production adoption gates:** **Qualified Chartered Accountant (CA) review** and **Delivery / COGS** remain required before real business adoption.
