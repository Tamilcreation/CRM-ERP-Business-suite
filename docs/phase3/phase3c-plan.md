# Phase 3 — Sub-Phase 3C Implementation Plan: Finance & General Ledger

> **Status:** **Approved with Amendments A–H (Backend Implementation Authorized).** All 12 decisions locked in §12; mandatory corrections A–H integrated below. Frontend UI and Phase 3D (AR/AP & Invoicing) remain **out of scope** for this pass.
>
> **Baseline:** `e1c6b44` on `main`, with all three CI jobs green ([CI run 50618034044](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/50618034044)) and Alembic head `20261215_0016` ([`20261215_0016_procurement_core.py`](../../backend/migrations/versions/20261215_0016_procurement_core.py)).
>
> **Dependencies:** [Phase 3 Plan](phase3-plan.md), [Phase 3B Plan](phase3b-plan.md), [Phase 3B Live QA Report](../qa/phase3b-live-qa-report.md), [Module Roadmap](../requirements/module-roadmap.md), [Project Status](../PROJECT_STATUS.md), [Tenant-Safe Schema Pattern](../tenant-safe-schema-pattern.md).

---

## 1. Scope & Exclusions

Sub-Phase 3C delivers the **Core Finance & General Ledger (GL)** domain (`backend/app/modules/finance/`), establishing the immutable double-entry accounting engine that Phase 3D builds upon.

### 1.1 In Scope for 3C Backend
1. **Chart of Accounts (`fin_accounts`):** Hierarchical tenant-scoped accounts (`asset`, `liability`, `equity`, `revenue`, `expense`) with `code`, `normal_balance`, `is_contra` (Decision #11), `is_group`, `parent_account_id` (same `account_type`, `is_group = true`, cycle-free), `account_subtype`, `is_system`, `currency` (optional lock to org functional currency), `is_active`, and post-posting classification immutability (Correction E).
2. **Fiscal Years & Accounting Periods (`fin_fiscal_years`, `fin_fiscal_periods`):** Configurable `fiscal_year_start_month` (`1..12`, default `1` January, `4` April supported) with **exactly 12 monthly periods** (Decision #4; no period 13), lifecycle `open` → `soft_closed` → `hard_closed`, `soft_closed` override with `finance:periods:post_closed` + reason, `hard_closed` blocked if unposted drafts exist, and audited admin-only reopening (`finance:periods:reopen` + reason).
3. **Balanced Double-Entry Journal Entries (`fin_journal_entries`, `fin_journal_lines`, `JE-YYYY-NNNNNN`):** Manual and explicit opening-balance entries (`draft` → `posted` → `reversed`), unbalanced drafts allowed (Decision #10), strict posting validation, exact `NUMERIC(18, 2)` arithmetic with aligned overflow guards (Correction D), single functional GL currency (Decision #7), SoD posting guard, immutable posted/reversed entries & lines (Correction C), and reciprocal reversal entries.
4. **Per-Tenant Document Numbering (`fin_number_sequences`):** Race-safe per-tenant, per-UTC-calendar-year numbering derived from the entry's initial `posting_date.year` (`JE-YYYY-000001`, Correction F).
5. **Organization Finance Policy (`organization_settings` extensions):**
   - `gl_functional_currency CHAR(3) NULL` (set once on explicit initialization; immutable once posted journals exist — Decision #7).
   - `gl_initialized_at TIMESTAMPTZ NULL`.
   - `gl_posting_enabled BOOLEAN NOT NULL DEFAULT false` (set `true` on explicit `/finance/initialize` — Decision #3).
   - `allow_self_posting_journal BOOLEAN NOT NULL DEFAULT false` (SoD default).
   - `fiscal_year_start_month SMALLINT NOT NULL DEFAULT 1` (`1..12`; locked once any fiscal year exists — Correction F).
   - `accounting_basis VARCHAR(16) NOT NULL DEFAULT 'accrual'` (strictly `'accrual'` only — Decision #5).
6. **Core Financial Reports & CSV Exports (Strictly Functional Currency):** Trial Balance, General Ledger detail, Profit & Loss (Income Statement), Balance Sheet (with multi-year unclosed retained earnings separation — Correction B), and formula-escaped CSV exports (5,000-row cap, Redis rate limit, audited).
7. **Internal System Posting Contract (`post_system_journal_entry`):** Tested internal service hook requiring full durable `(source_module, source_type, source_id, source_event)` identity for future Phase 3D integration (Decision #6, Correction G). **No automatic posting hooks wired in 3C.**

### 1.2 Explicitly Out of Scope for 3C
- Frontend UI (deferred until after backend sign-off).
- Tax rate catalog (`fin_tax_rates`), GST (`CGST`/`SGST`/`IGST`), VAT, TDS/TCS, HSN/SAC, place-of-supply, e-invoicing (Decision #2 → Phase 3D).
- AR invoices (`INV-YYYY-NNNNNN` + `record_order_invoiced`), AP bills (`BILL-YYYY-NNNNNN`), 3-way match, payments/allocations, credit/debit memos, aging reports, bank reconciliation (→ Phase 3D).
- Multi-currency FX tables, mixed-currency journals, consolidated cross-currency reporting (Decision #7).
- Cash-basis accounting (Decision #5).
- Automatic GL postings from Sales 2E / Inventory 3A / Procurement 3B and retrospective posting of historical transactions (Decisions #6, #9).

---

## 2. Accounting Invariants & Mandatory Corrections (A–H)

### 2.1 Supported Currency Precision Rules (Decision #1)
- Platform default remains `USD` (`organization_settings.default_currency = 'USD'`).
- Supported 2-decimal ISO 4217 currencies in 3C: `SUPPORTED_GL_CURRENCIES` allows `USD`, `INR`, `EUR`, and standard 2-decimal ISO codes; **explicitly rejects** known 0-decimal (`JPY`, `KRW`, `VND`, `IDR`, `CLP`) and 3-decimal (`BHD`, `KWD`, `OMR`, `JOD`, `TND`) currencies with `422 Unprocessable Entity` until variable-exponent minor-unit support exists.
- All GL amounts use `NUMERIC(18, 2)` rounded `ROUND_HALF_UP` to 2 decimals.

### 2.2 Exact Bounds & Overflow Prevention (Correction D)
Enforced identically across Pydantic v2, service layer (`422`, never `500`), and PostgreSQL `CHECK` constraints:
- `MAX_LINES_PER_JOURNAL = 200` (`CHECK (line_number >= 1 AND line_number <= 200)`).
- `MAX_LINE_AMOUNT = Decimal("9999999999999.99")` (`13` integer digits + `2` decimals).
- `MAX_JOURNAL_TOTAL = Decimal("999999999999999.99")` (`200 * MAX_LINE_AMOUNT` is `1.999e15`, so capping header totals at `999,999,999,999,999.99` guarantees zero `NUMERIC(18, 2)` overflow; service raises `422` when `sum(debit)` or `sum(credit)` exceeds `MAX_JOURNAL_TOTAL`).
- Each line: `(debit_amount > 0 AND credit_amount = 0) OR (credit_amount > 0 AND debit_amount = 0)`.
- Draft save allows unbalanced entries (`is_balanced = (line_count >= 2 and total_debit == total_credit and total_debit > 0)`); `post` strictly rejects unbalanced or `< 2` line entries (`422`).

### 2.3 Immutable Posted Journals, Deferred Validation & Reversals (Correction C)
- **Header Trigger (`prevent_fin_journal_entry_mutation`):**
  - Blocks `DELETE` whenever `OLD.status IN ('posted', 'reversed')` (`ERRCODE = '42501'`).
  - When `OLD.status = 'posted'`: permits **only** `status: 'posted' -> 'reversed'` with `reversed_by_entry_id IS NOT NULL` (pointing to another posted entry whose `reverses_entry_id = OLD.id`), `version = OLD.version + 1`, `updated_at`, `updated_by`; blocks every other column change (`ERRCODE = '42501'`).
  - When `OLD.status = 'reversed'`: blocks **all** updates (`ERRCODE = '42501'`).
- **Line Trigger (`prevent_fin_journal_line_mutation`, `BEFORE INSERT OR UPDATE OR DELETE ON fin_journal_lines`):**
  - Always locks/checks **both** `OLD.journal_entry_id` (on `UPDATE`/`DELETE`) **and** `NEW.journal_entry_id` (on `INSERT`/`UPDATE`) in ascending UUID order using `SELECT status FROM fin_journal_entries WHERE tenant_id = ... AND id = ... FOR UPDATE`.
  - This serializes concurrent draft line edits against `post` **and** forbids inserting into, updating, deleting from, or reparenting lines out of/into any `posted` or `reversed` entry (`ERRCODE = '42501'`).
- **Deferred Balance & Reversal Integrity Trigger (`CONSTRAINT TRIGGER ... DEFERRABLE INITIALLY DEFERRED`):**
  - Attached to **both** `fin_journal_entries` (`AFTER INSERT OR UPDATE`) **and** `fin_journal_lines` (`AFTER INSERT OR UPDATE OR DELETE`).
  - Evaluates the **final committed state** of every affected `journal_entry_id` (both `OLD` and `NEW` parents on line changes):
    - If `status IN ('posted', 'reversed')`:
      1. `line_count >= 2`, `sum(debit_amount) == sum(credit_amount) == total_debit == total_credit > 0`, `total_debit <= 999999999999999.99`.
      2. Every line's `currency == header.currency`.
      3. Every line's `account_id` belongs to a non-deleted `is_group = false` account matching `currency` (if account currency is restricted).
      4. If `status = 'reversed'`: `reversed_by_entry_id` exists, is `status = 'posted'`, and `rev.reverses_entry_id == entry.id` (reciprocal link).
      5. If `reverses_entry_id IS NOT NULL`: target original entry exists, has `status = 'reversed'`, `orig.reversed_by_entry_id == entry.id`, and the **swapped line multiset matches exactly** (`(account_id, branch_id, currency, debit_amount, credit_amount, partner_type, partner_id)` of reversal equals `(account_id, branch_id, currency, credit_amount, debit_amount, partner_type, partner_id)` of original).

### 2.4 Reporting Semantics by Posting Date (Correction A)
- All reports filter `fin_journal_entries` where `status IN ('posted', 'reversed')` and `currency = gl_functional_currency`.
- Both the **original** (`status = 'reversed'`) entry and its **reversal** (`reverses_entry_id IS NOT NULL, status = 'posted'`) are included strictly by their respective `posting_date`:
  - Example: Original posted `2026-01-15` (Dr Cash 100 / Cr Revenue 100), reversed `2026-02-10` (Dr Revenue 100 / Cr Cash 100).
  - January report (`<= 2026-01-31`): shows Cash `100.00`, Revenue `100.00`.
  - February-only activity (`2026-02-01..2026-02-28`): shows Cash `-100.00`, Revenue `-100.00`.
  - Cumulative as-of `2026-02-28`: nets to `0.00` across both accounts.

### 2.5 Multi-Year Retained Earnings & Cumulative P&L (Correction B)
- On `Balance Sheet` as of `as_of_date`:
  - `assets`, `liabilities`, and `posted_equity` aggregate **all** `posted`/`reversed` entries with `posting_date <= as_of_date`.
  - Let `current_fy_start` be the `start_date` of the fiscal year containing `as_of_date` (or `as_of_date` fallback if unconfigured; calendar start using `fiscal_year_start_month`).
  - `prior_years_unclosed_earnings` = cumulative `(revenue - expense)` for `posting_date < current_fy_start`.
  - `current_year_net_income` = cumulative `(revenue - expense)` for `current_fy_start <= posting_date <= as_of_date`.
  - `total_equity = posted_equity + prior_years_unclosed_earnings + current_year_net_income`.
- **No double-counting proof:** When an admin explicitly closes a prior year (e.g., Dr Revenue / Cr Expense / Cr Retained Earnings), `posted_equity` increases by `X` and `prior_years_unclosed_earnings` decreases by `X`, leaving `total_equity` unchanged and guaranteeing `total_assets == total_liabilities + total_equity` at all times.

### 2.6 COA Hierarchy, Contra Accounts & Historical Classification Locks (Correction E, Decision #11)
- **Normal-balance rule:**
  - `is_contra = false`: `asset` / `expense` → `debit`; `liability` / `equity` / `revenue` → `credit`.
  - `is_contra = true`: `asset` / `expense` → `credit`; `liability` / `equity` / `revenue` → `debit`.
- **Hierarchy invariants:**
  - `parent_account_id` must belong to the same tenant, `deleted_at IS NULL`, `is_group = true`, and same `account_type`.
  - Self-parenting forbidden (`parent_account_id <> id`).
  - Concurrent reparenting & cycle prevention: all COA create/update/reparent/delete mutations serialize on a transaction-local PostgreSQL advisory lock (`pg_advisory_xact_lock(hashtextextended(tenant_id::text || ':fin_coa', 0))`) before walking the ancestor chain and validating zero cycles.
- **Historical classification protection:** Once an account (or any descendant of a group account) has any `posted` or `reversed` journal line, `account_type`, `normal_balance`, `is_contra`, `is_group`, `currency`, and `DELETE` are blocked with `409 Conflict` (`code="account_has_postings"`). Display `name`, `description`, and `is_active` remain editable (except deactivating/deleting `is_system` accounts or deleting groups with children).

### 2.7 Lifecycle Transitions & Settings Mutability (Correction F)

| Entity | Allowed Transitions | Guards |
| :--- | :--- | :--- |
| **`fin_accounts`** | `active` ↔ `inactive` / `deleted` | Soft-delete blocked (`409`) if `is_system`, has non-deleted children, or referenced by any non-deleted `fin_journal_lines`. Classification fields locked once posted lines exist. |
| **`fin_fiscal_periods`** | `open` → `soft_closed` → `hard_closed`; `soft_closed` \| `hard_closed` → `open` (`reopen`) | `hard_closed` blocked (`409`) if any non-deleted `draft` JE falls in period. `reopen` requires `finance:periods:reopen` + non-empty `reason` (admin only). |
| **`fin_fiscal_years`** | `open` → `closed`; `closed` → `open` (auto-reopened if a period in FY is reopened) | `closed` requires all 12 periods `hard_closed`. Cannot be deleted. |
| **`fin_journal_entries`** | `draft` → `posted` → `reversed`; `draft` → soft-deleted | `draft` editable/deletable (unbalanced drafts allowed). `posted` immutable except single transition to `reversed` via `/reverse`. `reversed` permanently immutable. |

**Numbering year rule:** `JE-YYYY-NNNNNN` is allocated on draft creation using `posting_date.year`. Updating a draft's `posting_date` to a different calendar year is allowed **without** renumbering? **No — cleaner:** keep `entry_number` immutable after creation and document `YYYY` as the initial `posting_date.year` (never silently renumbering draft references held by users/approvers).

**Settings mutability matrix (`organization_settings`):**
- `accounting_basis`: strictly `'accrual'` (`422` if caller sends `'cash'`).
- `fiscal_year_start_month`: editable until any `fin_fiscal_years` row exists for the tenant (`409` afterwards).
- `gl_functional_currency`: set once via `/finance/initialize`; blocked (`409`) after any `posted`/`reversed` journal exists (changing before any postings requires updating via `/settings/organizations` or re-running init? Lock once `gl_initialized_at IS NOT NULL` and any posted journal exists; also block `default_currency` drift after posted journals exist? Allow `default_currency` independently for CRM/Sales while GL strictly uses `gl_functional_currency`).
- `allow_self_posting_journal`: toggleable by Org Admin (`organizations:settings:update`), audited (`organization.settings.updated`).

---

## 3. Tenant-Safe Data Model (Migration `20261216_0017_finance_gl_core`)

All tables follow [Tenant-Safe Schema Pattern](../tenant-safe-schema-pattern.md) (`tenant_id UUID NOT NULL` FK `organizations(id) ON DELETE CASCADE`, `UNIQUE (tenant_id, id)`, composite FKs, `ENABLE` + `FORCE ROW LEVEL SECURITY`, `REVOKE TRUNCATE` from `app_runtime`, never editing `0001`–`0016`).

Tables:
- `fin_number_sequences` (`doc_type = 'journal_entry'`, `prefix = 'JE'`, `seq_year 2020..9999`, `last_number >= 1`)
- `fin_accounts` (with `is_contra`, `account_subtype`, normal-balance `CHECK`, partial unique `(tenant_id, lower(code)) WHERE deleted_at IS NULL`)
- `fin_fiscal_years` (`UNIQUE (tenant_id, lower(code))`, `end_date >= start_date`)
- `fin_fiscal_periods` (`period_number BETWEEN 1 AND 12`, `UNIQUE (tenant_id, fiscal_year_id, period_number)`, `UNIQUE (tenant_id, lower(code))`, `status IN ('open', 'soft_closed', 'hard_closed')`)
- `fin_journal_entries` (with `total_debit/credit <= 999999999999999.99`, durable system source `CHECK`: `source_module IN ('manual','opening_balance') AND source_id IS NULL` OR `source_module IN ('sales','inventory','procurement','ar','ap','payments') AND source_type IS NOT NULL AND source_id IS NOT NULL AND source_event IS NOT NULL`, partial unique duplicate-posting index `(tenant_id, source_module, source_type, source_id, source_event) WHERE source_id IS NOT NULL AND status <> 'draft' AND reverses_entry_id IS NULL AND deleted_at IS NULL`, partial unique single-reversal index `(tenant_id, reverses_entry_id) WHERE reverses_entry_id IS NOT NULL`)
- `fin_journal_lines` (`line_number 1..200`, `debit_amount/credit_amount <= 9999999999999.99`, XOR positive side `CHECK`, `partner_type`/`partner_id` paired `CHECK`, `UNIQUE (tenant_id, journal_entry_id, line_number)`)

### 3.1 Fail-Closed Downgrade Guard (Correction H — No RLS-Filtered Counts!)
Because `db_migrator` is `NOBYPASSRLS`, `SELECT count(*)` under `FORCE RLS` would silently return `0` and risk destroying tenant data. Instead, `downgrade()` executes DDL `CHECK (false)` constraints **FIRST** on all populated-risk tables:
```sql
ALTER TABLE fin_journal_entries ADD CONSTRAINT ck_fin_je_downgrade_empty CHECK (false);
ALTER TABLE fin_journal_lines ADD CONSTRAINT ck_fin_jl_downgrade_empty CHECK (false);
ALTER TABLE fin_fiscal_periods ADD CONSTRAINT ck_fin_fp_downgrade_empty CHECK (false);
ALTER TABLE fin_fiscal_years ADD CONSTRAINT ck_fin_fy_downgrade_empty CHECK (false);
ALTER TABLE fin_accounts ADD CONSTRAINT ck_fin_acct_downgrade_empty CHECK (false);
```
PostgreSQL's native DDL validator scans the physical heap across **all tenants globally** (bypassing RLS) without weakening any RLS policy or granting `BYPASSRLS` to any role. If **any** row exists in any tenant, `downgrade()` aborts atomically with `CheckViolation` before dropping a single table, column, policy, or trigger. On an empty database (such as CI's `upgrade -> downgrade -> upgrade`), all checks pass and teardown completes cleanly.

---

## 4. Integration Contracts (Decisions #6, #8, #9 & Correction G)

- **Zero automatic GL postings** in 3C from Sales 2E, Inventory 3A, or Procurement 3B.
- **Zero retrospective posting** of historical transactions.
- **Internal System Posting Contract (`app/modules/finance/posting_service.py`):**
  - `post_system_journal_entry(session, *, tenant_id, source_module, source_type, source_id, source_event, posting_date, description, lines, actor_user_id, actor_membership_id, closed_period_override_reason=None)`
  - Requires `source_module` in `('sales', 'inventory', 'procurement', 'ar', 'ap', 'payments')` and non-empty `source_type`, `source_id: UUID`, `source_event` (enforced by DB `CHECK` + partial unique index).
  - Never exposed as a public HTTP endpoint; manual HTTP clients **cannot** send `source_module`, `source_type`, `source_id`, or `source_event` (`ConfigDict(extra="forbid")` → `422`).
- **WAC unknown-cost guard:** Exposed helper `require_valid_inventory_cost(wac_status, wac_unit_cost, cost_currency)` raises `409 Conflict` (`code="incomplete_inventory_valuation"`) whenever `wac_status != 'valid'` or cost/currency is `None`.

---

## 5. RBAC (`FINANCE_3C_PERMISSIONS`, 16 Codes — Decision #12)

Exact 16 permissions added to `backend/app/modules/rbac/catalog.py`:
- `finance:accounts:read`, `finance:accounts:manage`
- `finance:periods:read`, `finance:periods:manage`, `finance:periods:close`, `finance:periods:reopen`, `finance:periods:post_closed`
- `finance:journals:read`, `finance:journals:create`, `finance:journals:update`, `finance:journals:post`, `finance:journals:reverse`, `finance:journals:export`
- `finance:reports:read`, `finance:reports:export`
- `finance:settings:read`

**Default role mappings:**
- `Organization Admin`: all 16.
- `Sales Manager`, `Sales Rep`, `Read-Only`, `Member`: **0 default Finance grants** (Decision #12). Custom roles (`Accountant`, `Controller`, `Auditor`, etc.) grant explicit access.

**SoD:** `POST /finance/journals/{id}/post` checks `organization_settings.allow_self_posting_journal` (`FOR SHARE`); if `false` (default) and `entry.creator_membership_id == principal.membership_id`, returns `403` (`code="segregation_of_duties_violation"`).

**Readiness & Backfill:** `backfill_finance_3c.py` (`--catalog-only`, `--tenant-id`, `--all-orgs`), `finance_permissions_present(session)` in `/api/v1/health/ready`, zero auto-seeded COA/FY/journals in backfill (opt-in via `/finance/initialize`).

---

## 6. API Contract Table (Reconciled — Correction G)

All request bodies use `ConfigDict(extra="forbid")`. All `Idempotency-Key` scopes fit `String(64)`.

| Method | Path (under `/api/v1`) | Permission Gate | `Idempotency-Key` (Scope) | `expected_version` |
| :--- | :--- | :--- | :--- | :---: |
| `GET` | `/finance/settings` | `finance:settings:read` | — | — |
| `POST` | `/finance/initialize` | `finance:accounts:manage` & `finance:periods:manage` | Required (`"fin.org.init"`) | — |
| `GET` | `/finance/accounts` | `finance:accounts:read` | — | — |
| `POST` | `/finance/accounts` | `finance:accounts:manage` | Required (`"fin.acct.create"`) | — |
| `GET` | `/finance/accounts/{account_id}` | `finance:accounts:read` | — | — |
| `PATCH` | `/finance/accounts/{account_id}` | `finance:accounts:manage` | — | Required |
| `DELETE` | `/finance/accounts/{account_id}` | `finance:accounts:manage` | — | Query `expected_version` |
| `GET` | `/finance/fiscal-years` | `finance:periods:read` | — | — |
| `POST` | `/finance/fiscal-years` | `finance:periods:manage` | Required (`"fin.fy.create"`) | — |
| `POST` | `/finance/fiscal-years/{fy_id}/close` | `finance:periods:close` | Required (`f"fin.fy.close:{fy_id}"`) | Required |
| `GET` | `/finance/periods` | `finance:periods:read` | — | — |
| `POST` | `/finance/periods/{period_id}/soft-close` | `finance:periods:close` | Required (`f"fin.per.sclose:{period_id}"`) | Required |
| `POST` | `/finance/periods/{period_id}/hard-close` | `finance:periods:close` | Required (`f"fin.per.hclose:{period_id}"`) | Required |
| `POST` | `/finance/periods/{period_id}/reopen` | `finance:periods:reopen` | Required (`f"fin.per.reopen:{period_id}"`) | Required |
| `GET` | `/finance/journals` | `finance:journals:read` | — | — |
| `GET` | `/finance/journals/export` | `finance:journals:export` | — | — |
| `POST` | `/finance/journals` | `finance:journals:create` | Required (`"fin.je.create"`) | — |
| `GET` | `/finance/journals/{entry_id}` | `finance:journals:read` | — | — |
| `PATCH` | `/finance/journals/{entry_id}` | `finance:journals:update` | — | Required |
| `DELETE` | `/finance/journals/{entry_id}` | `finance:journals:update` | — | Query `expected_version` |
| `POST` | `/finance/journals/{entry_id}/post` | `finance:journals:post` | Required (`f"fin.je.post:{entry_id}"`) | Required |
| `POST` | `/finance/journals/{entry_id}/reverse` | `finance:journals:reverse` | Required (`f"fin.je.rev:{entry_id}"`) | Required |
| `GET` | `/finance/reports/trial-balance` | `finance:reports:read` | — | — |
| `GET` | `/finance/reports/trial-balance/export` | `finance:reports:export` | — | — |
| `GET` | `/finance/reports/general-ledger` | `finance:reports:read` | — | — |
| `GET` | `/finance/reports/profit-and-loss` | `finance:reports:read` | — | — |
| `GET` | `/finance/reports/balance-sheet` | `finance:reports:read` | — | — |

### Global Acyclic Lock Order
1. RBAC pre-checks (`SELECT` only).
2. `begin_idempotency(...)` (replay reauthorizes RBAC/SoD).
3. `organization_settings (FOR SHARE)` *(or `FOR UPDATE` in `/finance/initialize` / `update_organization_settings`)*.
4. *(Reserved for 3D sub-ledger docs.)*
5. `fin_fiscal_years` (`FOR SHARE` / `FOR UPDATE`).
6. `fin_fiscal_periods` (`FOR SHARE` on post/reverse; `FOR UPDATE` on soft-close/hard-close/reopen).
7. `pg_advisory_xact_lock` on `(tenant_id, 'fin_coa')` (for COA tree edits) → `fin_accounts` (`ORDER BY id ASC FOR SHARE` on post/reverse; `FOR UPDATE` on account edit/delete).
8. `fin_journal_entries` (`FOR UPDATE`) → `fin_journal_lines` (`ORDER BY id ASC FOR UPDATE`).
9. `fin_number_sequences` allocated **last**.

---

## 7. QA Target Safety Guard (Mandatory Before Any Migration/Backfill)

Implemented as `backend/app/core/db_target_guard.py` and wired into `migrations/env.py`, backfill scripts (`backfill_finance_3c.py` and shared `discover_active_organizations`), and QA runners:
- When `REQUIRE_DB_TARGET_GUARD=1` (mandatory for QA mode) **or** any `EXPECTED_*` var is provided:
  - Disables implicit `.env` fallback when `DISABLE_DOTENV=1` (via explicit env check).
  - Verifies parsed `DATABASE_URL` and `MIGRATION_DATABASE_URL` (host, port, database name, role names, `migration_user != runtime_user`).
  - Verifies `REDIS_URL`, `CELERY_BROKER_URL`, and `CELERY_RESULT_BACKEND` against `EXPECTED_REDIS_DB` / non-dev indices when in QA mode.
  - Opens a live read-only probe on **actual** runtime, migration, and (when used) discovery connections executing `SELECT current_database(), current_user, session_user, inet_server_addr()::text, inet_server_port()` + `pg_roles` privilege assertions (`rolsuper = false`, `rolbypassrls = false`, `rolcreaterole = false`, `rolcreatedb = false` for runtime role) and **aborts before any DDL/DML** on mismatch.
  - Redacts all secrets/DSNs in every error message.

---

## 8. Approved Decisions Table (Finalized)

| # | Decision | Resolution | Status |
| :---: | :--- | :--- | :---: |
| **1** | Default Currency & INR | Keep `USD` platform default; selectable `INR`/`EUR` with explicit 2-decimal precision enforcement (`422` for 0/3-decimal currencies). | **Approved** |
| **2** | GST & Tax Scope | Defer tax catalog, GST calculation (`CGST`/`SGST`/`IGST`), and compliance to **Phase 3D**. | **Approved** |
| **3** | COA Template | Single generic SMB template (~30 accounts); explicit opt-in `/finance/initialize` for existing and new orgs. | **Approved** |
| **4** | Fiscal Year & Close Rules | Configurable start month (`1..12`, default Jan `1`, Apr `4` supported); **exact 12 monthly periods**; soft-close override with permission+reason; hard-close draft blocker; audited admin-only reopen. | **Approved** |
| **5** | Cash vs. Accrual | Accrual only; reject `'cash'` setting with `422`. | **Approved** |
| **6** | Manual vs. Automatic Journals | Manual only in 3C; tested internal `post_system_journal_entry` contract for 3D; no automatic hooks. | **Approved** |
| **7** | Functional Currency & FX | One `gl_functional_currency` per org selected on init; no FX, mixed-currency journals, or cross-currency reports; locked after posted journals exist. | **Approved** |
| **8** | Unknown Inventory Costs | Fail closed (`409` `incomplete_inventory_valuation`); never convert unknown/incomplete WAC to `0`. | **Approved** |
| **9** | Opening Balances & History | Zero retrospective posting; explicit audited opening-balance journal with cutover date. | **Approved** |
| **10** | Draft Balance Validation | Allow unbalanced drafts (`is_balanced` indicator); reject invalid/unbalanced posting (`422` + deferred trigger). | **Approved** |
| **11** | Contra Accounts | Approve `is_contra BOOLEAN NOT NULL DEFAULT false` with consistent normal-balance rules. | **Approved** |
| **12** | Default Role Grants | Zero default Finance grants for `Sales Manager`, `Sales Rep`, `Read-Only`, and `Member` (Admin only; custom grants for others). | **Approved** |

---

*Backend implementation sequence (one logical piece per commit, CI green after every push): (0) Safety guard + tests → (1) RBAC/backfill/readiness → (2) Migration `0017` + models + RLS + triggers + head assertion → (3) Init, COA, FY/periods → (4) Draft journals, math & numbering → (5) Posting, SoD, period controls & reversal → (6) Reports & CSVs → (7) System posting contract & OpenAPI snapshot → (8) Live PG acceptance, concurrency, RLS, direct SQL guard tests & report arithmetic.*
