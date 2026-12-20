# Phase 3 — Sub-Phase 3C Implementation Plan: Finance & General Ledger

> **Status:** Draft — **Planning Only (STOP & Await Approval).** Zero application code, Alembic migrations, or RLS policies are authored in this step.
>
> **Baseline:** `4c127fc` on `main`, with all three CI jobs green ([CI run 50122751963](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/50122751963)) and Alembic head `20261215_0016` ([`20261215_0016_procurement_core.py`](../../backend/migrations/versions/20261215_0016_procurement_core.py)).
>
> **Dependencies:** [Phase 3 Plan](phase3-plan.md), [Phase 3B Plan](phase3b-plan.md), [Phase 3B Live QA Report](../qa/phase3b-live-qa-report.md), [Module Roadmap](../requirements/module-roadmap.md), [Project Status](../PROJECT_STATUS.md), [Tenant-Safe Schema Pattern](../tenant-safe-schema-pattern.md), [Design System](../design/design-system.md).
>
> **Pre-3C Gate ([Phase 3 Plan §3 #7](phase3-plan.md#3-approved-decisions--pre-3c-requirements)):** Implementation must **not** begin until blocking Open Decisions in **§12** (especially default currency/INR, GST/tax scope, accounting basis, COA template, fiscal year/close policy, and historical transaction treatment) are formally approved.

---

## 1. Scope & Exclusions

Sub-Phase 3C delivers the **Core Finance & General Ledger (GL)** domain (`backend/app/modules/finance/` and `frontend/app/(dashboard)/finance/`), establishing the immutable double-entry accounting engine that Phase 3D (AR/AP & Invoicing) and later modules build upon.

### 1.1 In Scope for 3C

1. **Chart of Accounts (`fin_accounts`):** Hierarchical tenant-scoped accounts (`asset`, `liability`, `equity`, `revenue`, `expense`) with unique `code`, `normal_balance` (`debit` / `credit`), `is_group` (header/summary vs. postable leaf), optional `parent_account_id`, `is_system` (protected control/template accounts), `is_active`, optional `currency` restriction (see Decision #1 / #7), and deletion/archival guards.
2. **Fiscal Years & Accounting Periods (`fin_fiscal_years`, `fin_fiscal_periods`):** Tenant-scoped fiscal years (12 monthly periods by default, configurable start month via Decision #4) with explicit lifecycle (`open` → `soft_closed` → `hard_closed`), controlled period reopen (with reason & audit), and backdated posting controls.
3. **Balanced Double-Entry Journal Entries (`fin_journal_entries`, `fin_journal_lines`, `JE-YYYY-NNNNNN`):** Manual journal entry drafts (`draft` → `posted` → `reversed`), strict balanced debit/credit invariant, exact `NUMERIC(18, 2)` decimal arithmetic, optional `source_module` / `source_type` / `source_id` / `source_event` idempotent posting reference (for future 3D and approved integrations — **no unapproved auto-postings** in 3C), Segregation of Duties (SoD) approval/posting guard, immutable posted entries and lines, and immutable reversal entries (`REV` / `JE-YYYY-NNNNNN` linked via `reverses_entry_id` / `reversed_by_entry_id`).
4. **Per-Tenant Document Numbering (`fin_number_sequences`):** Race-safe per-tenant, per-UTC-calendar-year (or fiscal-year — see Decision #4) numbering starting at `1` (`JE-YYYY-000001`).
5. **Organization Finance Policy (`organization_settings` extensions):** `allow_self_posting_journal` (boolean, default `false` — enforces SoD), `fiscal_year_start_month` (`1..12`, default `1`, pending Decision #4), `accounting_basis` (`accrual` default, pending Decision #5), and `gl_posting_enabled` (boolean, default `false` for existing orgs until initialized). *(No FX revaluation or tax calculation flags enabled until Decisions #2 and #7 are approved.)*
6. **Core Financial Reports (Strictly Per-Currency & Read-Only):**
   - **Trial Balance** (as-of date or fiscal period range, opening/period/closing debits & credits, proving `sum(debit) == sum(credit)`).
   - **General Ledger Detail / Account Activity** (per account, chronological running balance with `normal_balance` sign convention).
   - **Profit & Loss (Income Statement)** (revenue minus expenses for a date/period range — grouped strictly per currency).
   - **Balance Sheet** (assets = liabilities + equity + current-period net income as of date — grouped strictly per currency).
   - **Journal Register / CSV Exports** (formula-escaped CSV, 5,000-row cap, Redis rate-limited, audited).
7. **Tax Rate Catalog Placeholder (Contingent on Decision #2):** Per [Phase 3 Plan §1](phase3-plan.md#1-phase-3-sub-phase-breakdown--recommended-order), `fin_tax_rates` (`/finance/taxes`) is listed under 3C *only* as a decision-gated item. No GST (`CGST`/`SGST`/`IGST`), VAT, TDS, HSN/SAC, place-of-supply, or e-invoicing compliance rules are designed as active requirements until Decision #2 is resolved.

### 1.2 Explicitly Out of Scope for 3C (Deferred to 3D or Later)

Per [Phase 3 Plan §1](phase3-plan.md#1-phase-3-sub-phase-breakdown--recommended-order), the following are **explicitly deferred to Sub-Phase 3D** (unless re-scoped by approval):
- **AR Invoices (`INV-YYYY-NNNNNN`)** consuming Sales 2E `POST /sales/orders/{id}/handoff-invoice` and invoking `record_order_invoiced(...)` (`orders_service.py#L1496`).
- **AP Bills / Vendor Invoices (`BILL-YYYY-NNNNNN`)** and **3-Way Match** (3B PO ↔ GRN ↔ Bill), including price/quantity variance clearing and GRNI accrual sub-ledger workflows.
- **Customer/Supplier Payments, Payment Allocations, Credit/Debit Memos & AR/AP Aging Reports.**
- **Bank Feeds, Automated Bank Reconciliation & Payment Gateway Integrations.**
- **Automated Background GL Postings from Sales 2E / Inventory 3A / Procurement 3B** (zero unapproved automatic postings; zero retrospective posting of historical transactions — see §4).
- **GST Compliance Engine (`CGST`/`SGST`/`IGST`, place-of-supply, reverse charge, TDS/TCS, HSN/SAC, GSTR returns, e-invoicing / IRN, e-way bills)** unless explicitly moved into scope via Decision #2.
- **Multi-Currency FX Rate Tables, Realized/Unrealized FX Revaluation & Translation Consolidation.**
- **Budgeting, Cost Centers / Dimensions Beyond Optional `branch_id`, Fixed Assets & Depreciation, Recurring Journals, Period-End Closing Wizard (beyond basic period locking), Multi-Step Approval Chains, and S3 Document Attachments.**

---

## 2. Accounting Invariants

Every invariant below must be enforced at **three layers** where feasible: Pydantic v2 validation, backend service transaction logic, and PostgreSQL constraints/triggers.

### 2.1 Balanced Double-Entry Invariant
- Every journal entry **must** contain `>= 2` lines (`MAX_LINES_PER_JOURNAL = 200`, matching 2E/3A/3B document caps).
- Each line **must** populate **exactly one** positive side:
  - `(debit_amount > 0 AND credit_amount = 0)` OR `(credit_amount > 0 AND debit_amount = 0)`.
  - Negative amounts and zero/zero lines are rejected (`422` + DB `CHECK`).
- On `post` (and on reversal generation):
  $$\sum_{i} \text{debit\_amount}_i = \sum_{i} \text{credit\_amount}_i > 0$$
  - Enforced inside the posting transaction under `fin_journal_entries FOR UPDATE` and verified via a **PostgreSQL `CONSTRAINT TRIGGER ... DEFERRABLE INITIALLY DEFERRED`** on `fin_journal_lines` / `fin_journal_entries` so even direct SQL inside a transaction cannot commit an unbalanced `posted` or `reversed` journal entry.
- Draft entries may optionally be saved unbalanced *only* if Decision #6 permits WIP drafts; **recommendation:** allow saving unbalanced `draft` entries with an explicit `is_balanced` indicator, and strictly block `post` (`422`) when unbalanced or `< 2` lines.

### 2.2 Exact Decimal Arithmetic
- All monetary columns use `NUMERIC(18, 2)` (range `0.00` to `9999999999999999.99`, `ROUND_HALF_UP`). Never use IEEE-754 floats in Python, SQL, or TypeScript calculations.
- JSON API responses serialize all `NUMERIC` values as fixed-scale decimal strings (e.g., `"1250.50"`), matching Sales 2E / Inventory 3A / Procurement 3B conventions.
- Quantity/unit-cost references coming from Inventory/Procurement (`NUMERIC(18, 4)`) are converted to GL monetary amounts **only** at the posting boundary using `(qty * unit_cost).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)`, with explicit rounding residual check so debit total always equals credit total.

### 2.3 Currency Rules (Single Currency per Journal Entry in 3C)
- Every journal entry carries one uppercase ISO 4217 `currency CHAR(3)` validated via `validate_iso_currency` (defaulting to `organization_settings.default_currency`).
- All lines on a journal entry share the header `currency` (composite/trigger check or `currency` column matching header; **no** mixed-currency lines inside one journal entry in 3C).
- All GL accounts restricted to a specific `currency` (`fin_accounts.currency IS NOT NULL`) reject posting in any other currency (`422`).
- Financial reports (Trial Balance, P&L, Balance Sheet) group strictly by `currency` — **never** sum amounts across currencies without an approved FX module (Decision #7).

### 2.4 Immutability of Posted Journals & Reversal Semantics
- States: `draft`, `posted`, `reversed` (soft-delete allowed **only** on `draft` entries).
- Once a journal entry transitions to `posted`:
  - **All header accounting fields** (`entry_number`, `posting_date`, `fiscal_period_id`, `currency`, `total_debit`, `total_credit`, `source_module`, `source_type`, `source_id`, `source_event`, `posted_at`, `posted_by_membership_id`, `reverses_entry_id`) are **permanently immutable**.
  - **All `fin_journal_lines`** belonging to a `posted` or `reversed` entry are **permanently immutable** (`INSERT`, `UPDATE`, and `DELETE` blocked by PostgreSQL trigger + `app_runtime` privileges scoped so lines cannot be altered once parent is posted).
  - **Corrections are exclusively via Reversal Entries:** `POST /finance/journals/{id}/reverse` creates and immediately posts a **new** balanced journal entry swapping `debit_amount` ↔ `credit_amount` for every line, sets `new_je.reverses_entry_id = orig.id`, transitions `orig.status = 'reversed'`, sets `orig.reversed_by_entry_id = new_je.id`, and increments `orig.version += 1`.
  - A reversal entry cannot itself be reversed twice; each `posted` entry may have **at most one** reversal (`UNIQUE (tenant_id, reverses_entry_id) WHERE reverses_entry_id IS NOT NULL`).
  - **Account & Hierarchy Integrity:** Only active leaf accounts (`is_active = true AND is_group = false`) may receive journal lines. Group accounts cannot be posted to directly. Accounts with posted journal lines cannot be deleted or converted from leaf to group (`409`).

### 2.5 Fiscal Period Closing & Backdated Posting Controls
- Every journal entry's `posting_date DATE` **must** fall within an existing `fin_fiscal_periods` range (`start_date <= posting_date <= end_date`) belonging to the same tenant.
- Overlapping fiscal periods per tenant are forbidden (PostgreSQL `EXCLUDE USING gist` with `daterange(start_date, end_date, '[]')` + `btree_gist` extension if enabled, or transaction-serialized service guard + DB uniqueness on `(tenant_id, fiscal_year_id, period_number)` — verify `btree_gist` availability before authoring migration `0017`).
- Period states:
  - `open`: Normal posting allowed.
  - `soft_closed`: Regular users blocked (`409 Conflict`, `code="period_closed"`). Users holding `finance:periods:post_closed` (default: Org Admin only — optional per Decision #4) may post adjusting/closing entries with mandatory `override_reason`.
  - `hard_closed`: **No** postings or reversals allowed for anyone (`409 Conflict`). Reopening a `hard_closed` period requires explicit `finance:periods:reopen` + reason + audit event (or prohibited permanently if Decision #4 locks hard close).
- **Reversal Date Rule:** By default, reversing a posted entry posts on the caller-supplied `reversal_date` (defaulting to today UTC, or `orig.posting_date` if its period is still `open`). If the original period is `soft_closed` / `hard_closed`, the caller **must** pick an `open` period date so closed-period balances are never silently mutated.
- **Backdated Posting Control:** Posting into a prior `open` period is permitted when the period is `open` and `posting_date >= period.start_date`; optional org setting `backdate_limit_days` can restrict backdating for non-privileged roles (Decision #4).

---

## 3. Tenant-Safe Data Model (Planned Migration `20261216_0017_finance_gl_core`)

> **Non-Negotiable Constraints (Do Not Create Migration Yet):**
> - Never edit existing migrations (`0001`–`0016`) or existing RLS policies.
> - Ship all 3C schema changes in **one new Alembic migration** (`20261216_0017_finance_gl_core`, `down_revision = "20261215_0016"`), executed strictly as `db_migrator` against an explicitly verified target DB (§11).
> - Every tenant-scoped table conforms strictly to [Tenant-Safe Schema Pattern](../tenant-safe-schema-pattern.md): `tenant_id UUID NOT NULL` FK → `organizations(id) ON DELETE CASCADE`, `UNIQUE (tenant_id, id)` target constraints, tenant-bound composite FKs, `ENABLE` + `FORCE ROW LEVEL SECURITY` (`tenant_id = current_app_tenant_id()`), explicit `app_runtime` grants, and `preflight` checks.
> - Backfills run as idempotent CLI scripts with explicit `set_tenant_context(session, tenant_id)` per org — never inside migrations.

### 3.1 Planned Extension to `organization_settings`
- `allow_self_posting_journal BOOLEAN NOT NULL DEFAULT false`
- `fiscal_year_start_month SMALLINT NOT NULL DEFAULT 1` (`CHECK (fiscal_year_start_month BETWEEN 1 AND 12)`)
- `accounting_basis VARCHAR(16) NOT NULL DEFAULT 'accrual'` (`CHECK (accounting_basis IN ('accrual', 'cash'))`, contingent on Decision #5)
- `gl_posting_enabled BOOLEAN NOT NULL DEFAULT false` (default `false` for existing orgs until explicitly initialized; new orgs follow Decision #9)

### 3.2 New General Ledger Tables (`fin_*`)

#### A. `fin_number_sequences`
- Columns: `id UUID PK`, `tenant_id UUID NOT NULL FK organizations(id) ON DELETE CASCADE`, `doc_type VARCHAR(24) NOT NULL` (`CHECK (doc_type IN ('journal_entry'))`), `prefix VARCHAR(16) NOT NULL` (`'JE'`), `seq_year INTEGER NOT NULL` (`CHECK (seq_year BETWEEN 2020 AND 9999)`), `last_number BIGINT NOT NULL DEFAULT 1` (`>= 1`), `updated_at TIMESTAMPTZ NOT NULL`.
- Constraints: `UNIQUE (tenant_id, doc_type, seq_year)`.
- Pattern matches `sales_number_sequences`, `inv_number_sequences`, and `proc_number_sequences`.

#### B. `fin_accounts` (Chart of Accounts)
- Columns: `id UUID PK`, `tenant_id UUID NOT NULL`, `parent_account_id UUID NULL` (composite FK → `fin_accounts(tenant_id, id) ON DELETE RESTRICT`), `code VARCHAR(32) NOT NULL`, `name VARCHAR(160) NOT NULL`, `account_type VARCHAR(24) NOT NULL` (`CHECK (account_type IN ('asset', 'liability', 'equity', 'revenue', 'expense'))`), `account_subtype VARCHAR(40) NULL` (e.g., `cash`, `bank`, `accounts_receivable`, `inventory`, `grni`, `accounts_payable`, `tax_payable`, `retained_earnings`, `cogs`, `sales_revenue`), `normal_balance VARCHAR(8) NOT NULL` (`CHECK (normal_balance IN ('debit', 'credit'))`), `is_group BOOLEAN NOT NULL DEFAULT false`, `is_system BOOLEAN NOT NULL DEFAULT false`, `currency CHAR(3) NULL` (`CHECK (currency IS NULL OR (char_length(currency) = 3 AND currency = upper(currency)))`), `description VARCHAR(500) NULL`, `is_active BOOLEAN NOT NULL DEFAULT true`, `version INTEGER NOT NULL DEFAULT 1` (`>= 1`), `TimestampMixin`, `AuditUserMixin`, `SoftDeleteMixin`.
- Checks:
  - Normal-balance consistency: `(account_type IN ('asset', 'expense') AND normal_balance = 'debit') OR (account_type IN ('liability', 'equity', 'revenue') AND normal_balance = 'credit')` *(contra-accounts explicitly permitted if Decision #3 wants e.g. Accumulated Depreciation or Sales Discounts — adjust CHECK to allow explicit override flag `is_contra BOOLEAN NOT NULL DEFAULT false` if needed)*.
  - `parent_account_id IS NULL OR parent_account_id <> id`.
- Constraints & Indexes:
  - `UNIQUE (tenant_id, id)`
  - Partial unique index `(tenant_id, lower(code)) WHERE deleted_at IS NULL`
  - Index `(tenant_id, account_type, is_active, code) WHERE deleted_at IS NULL`
  - Index `(tenant_id, parent_account_id) WHERE deleted_at IS NULL`

#### C. `fin_fiscal_years` & `fin_fiscal_periods`
- **`fin_fiscal_years`:** `id UUID PK`, `tenant_id UUID NOT NULL`, `code VARCHAR(32) NOT NULL` (e.g., `FY2026` or `FY2026-27`), `name VARCHAR(80) NOT NULL`, `start_date DATE NOT NULL`, `end_date DATE NOT NULL`, `status VARCHAR(16) NOT NULL DEFAULT 'open'` (`CHECK (status IN ('open', 'closed'))`), `version INTEGER NOT NULL DEFAULT 1`, `TimestampMixin`, `AuditUserMixin`.
  - Checks: `CHECK (end_date >= start_date)`.
  - Unique: `UNIQUE (tenant_id, id)`, `UNIQUE (tenant_id, lower(code))`.
- **`fin_fiscal_periods`:** `id UUID PK`, `tenant_id UUID NOT NULL`, `fiscal_year_id UUID NOT NULL` (composite FK → `fin_fiscal_years(tenant_id, id) ON DELETE RESTRICT`), `period_number SMALLINT NOT NULL` (`CHECK (period_number BETWEEN 1 AND 13)` — slot 13 optional adjustment period per Decision #4), `code VARCHAR(32) NOT NULL` (e.g., `2026-01`), `name VARCHAR(80) NOT NULL`, `start_date DATE NOT NULL`, `end_date DATE NOT NULL`, `status VARCHAR(16) NOT NULL DEFAULT 'open'` (`CHECK (status IN ('open', 'soft_closed', 'hard_closed'))`), `closed_at TIMESTAMPTZ NULL`, `closed_by_membership_id UUID NULL` (composite FK → `organization_memberships(tenant_id, id) ON DELETE RESTRICT`), `reopened_at TIMESTAMPTZ NULL`, `reopen_reason VARCHAR(255) NULL`, `version INTEGER NOT NULL DEFAULT 1`, `TimestampMixin`, `AuditUserMixin`.
  - Checks: `CHECK (end_date >= start_date)`, `(status IN ('soft_closed', 'hard_closed') AND closed_at IS NOT NULL) OR status = 'open'`.
  - Unique: `UNIQUE (tenant_id, id)`, `UNIQUE (tenant_id, fiscal_year_id, period_number)`, `UNIQUE (tenant_id, lower(code))`.
  - Lookup index: `(tenant_id, start_date, end_date, status)`.
  - Non-overlap guarantee: PostgreSQL exclusion constraint (if `btree_gist` confirmed available) or serialized `fin_fiscal_years` advisory/parent lock + overlap check inside `create_fiscal_year`.

#### D. `fin_journal_entries` & `fin_journal_lines`
- **`fin_journal_entries`:**
  - `id UUID PK`, `tenant_id UUID NOT NULL`, `entry_number VARCHAR(32) NOT NULL` (`JE-YYYY-NNNNNN`)
  - `fiscal_period_id UUID NOT NULL` (composite FK → `fin_fiscal_periods(tenant_id, id) ON DELETE RESTRICT`)
  - `posting_date DATE NOT NULL`
  - `status VARCHAR(16) NOT NULL DEFAULT 'draft'` (`CHECK (status IN ('draft', 'posted', 'reversed'))`)
  - `currency CHAR(3) NOT NULL` (`CHECK (char_length(currency) = 3 AND currency = upper(currency))`)
  - `total_debit NUMERIC(18, 2) NOT NULL DEFAULT 0.00` (`>= 0`)
  - `total_credit NUMERIC(18, 2) NOT NULL DEFAULT 0.00` (`>= 0`)
  - `description VARCHAR(500) NOT NULL`
  - `reference VARCHAR(100) NULL` (external memo / voucher ref)
  - `source_module VARCHAR(32) NOT NULL DEFAULT 'manual'` (`CHECK (source_module IN ('manual', 'opening_balance', 'sales', 'inventory', 'procurement', 'ar', 'ap', 'payments'))`)
  - `source_type VARCHAR(48) NULL` (e.g., `goods_receipt`, `sales_invoice`, `opening_import`)
  - `source_id UUID NULL`
  - `source_event VARCHAR(48) NULL` (e.g., `posted`, `reversed`, `cogs_recognized`)
  - `creator_membership_id UUID NOT NULL` (composite FK → `organization_memberships(tenant_id, id) ON DELETE RESTRICT`)
  - `posted_at TIMESTAMPTZ NULL`
  - `posted_by_membership_id UUID NULL` (composite FK → `organization_memberships(tenant_id, id) ON DELETE RESTRICT`)
  - `reverses_entry_id UUID NULL` (composite FK → `fin_journal_entries(tenant_id, id) ON DELETE RESTRICT`)
  - `reversed_by_entry_id UUID NULL` (composite FK → `fin_journal_entries(tenant_id, id) ON DELETE RESTRICT`)
  - `closed_period_override_reason VARCHAR(255) NULL`
  - `notes TEXT NULL` (`CHECK (notes IS NULL OR char_length(notes) <= 10000)`)
  - `version INTEGER NOT NULL DEFAULT 1` (`>= 1`)
  - `TimestampMixin`, `AuditUserMixin`, `SoftDeleteMixin` (`deleted_at` permitted **only** when `status = 'draft'`).
  - **Key Checks & Unique Indexes:**
    - `CHECK (status NOT IN ('posted', 'reversed') OR (total_debit = total_credit AND total_debit > 0 AND posted_at IS NOT NULL AND posted_by_membership_id IS NOT NULL AND deleted_at IS NULL))`
    - `CHECK (status <> 'reversed' OR reversed_by_entry_id IS NOT NULL)`
    - `CHECK (reverses_entry_id IS NULL OR reverses_entry_id <> id)`
    - `CHECK (source_module = 'manual' OR (source_type IS NOT NULL AND source_event IS NOT NULL))`
    - `UNIQUE (tenant_id, id)`
    - Partial unique index `(tenant_id, entry_number) WHERE deleted_at IS NULL`
    - **Duplicate-posting guard (idempotent ledger key):** Partial unique index
      `(tenant_id, source_module, source_type, source_id, source_event) WHERE source_id IS NOT NULL AND status <> 'draft' AND reverses_entry_id IS NULL AND deleted_at IS NULL`
    - **Single reversal guard:** Partial unique index `(tenant_id, reverses_entry_id) WHERE reverses_entry_id IS NOT NULL`
    - Reporting indexes:
      - `(tenant_id, status, currency, posting_date)`
      - `(tenant_id, fiscal_period_id, status)`
      - `(tenant_id, source_module, source_type, source_id) WHERE source_id IS NOT NULL`
- **`fin_journal_lines`:**
  - `id UUID PK`, `tenant_id UUID NOT NULL`
  - `journal_entry_id UUID NOT NULL` (composite FK → `fin_journal_entries(tenant_id, id) ON DELETE CASCADE`)
  - `line_number INTEGER NOT NULL` (`CHECK (line_number BETWEEN 1 AND 200)`)
  - `account_id UUID NOT NULL` (composite FK → `fin_accounts(tenant_id, id) ON DELETE RESTRICT`)
  - `branch_id UUID NULL` (composite FK → `branches(tenant_id, id) ON DELETE RESTRICT`)
  - `currency CHAR(3) NOT NULL`
  - `debit_amount NUMERIC(18, 2) NOT NULL DEFAULT 0.00` (`>= 0`)
  - `credit_amount NUMERIC(18, 2) NOT NULL DEFAULT 0.00` (`>= 0`)
  - `memo VARCHAR(255) NULL`
  - `partner_type VARCHAR(24) NULL` (`CHECK (partner_type IS NULL OR partner_type IN ('crm_account', 'supplier'))`) — nullable sub-ledger linkage placeholder for 3D AR/AP without coupling 3C to 3D tables
  - `partner_id UUID NULL`
  - `CHECK ((debit_amount > 0 AND credit_amount = 0) OR (credit_amount > 0 AND debit_amount = 0))`
  - `CHECK ((partner_type IS NULL AND partner_id IS NULL) OR (partner_type IS NOT NULL AND partner_id IS NOT NULL))`
  - `UNIQUE (tenant_id, id)`, `UNIQUE (tenant_id, journal_entry_id, line_number)`.
  - Indexes:
    - `(tenant_id, account_id, journal_entry_id)` (Trial Balance & GL detail)
    - `(tenant_id, partner_type, partner_id) WHERE partner_id IS NOT NULL` (future 3D reconciliation)

#### E. `fin_tax_rates` *(Optional — Gated by Decision #2)*
- If Decision #2 places basic tax-code master data in 3C: `id`, `tenant_id`, `code`, `name`, `rate_pct NUMERIC(5,2)` (`0..100`), `tax_type` (unrestricted / country-agnostic until localized), `sales_tax_account_id`, `purchase_tax_account_id`, `is_active`, `version`, `TimestampMixin`, `AuditUserMixin`, `SoftDeleteMixin`. **Do not add GST-specific columns (`cgst`/`sgst`/`igst`/HSN) until Decision #2 approves them.**

#### F. Database-Enforced Immutability & Deferred Balance Trigger
- `prevent_fin_journal_entry_mutation()` (`BEFORE UPDATE OR DELETE ON fin_journal_entries`):
  - Rejects `DELETE` whenever `OLD.status IN ('posted', 'reversed')` (`ERRCODE = '42501'`).
  - On `UPDATE` when `OLD.status = 'posted'`: permits **only** transitioning `status -> 'reversed'` with `reversed_by_entry_id IS NOT NULL`, `version = OLD.version + 1`, and `updated_at`/`updated_by`; rejects edits to every other column (`ERRCODE = '42501'`).
  - On `UPDATE` when `OLD.status = 'reversed'`: rejects **all** updates (`ERRCODE = '42501'`).
- `prevent_fin_journal_line_mutation()` (`BEFORE INSERT OR UPDATE OR DELETE ON fin_journal_lines`):
  - Looks up parent `fin_journal_entries.status`; rejects any `INSERT`/`UPDATE`/`DELETE` when parent status is `'posted'` or `'reversed'` (`ERRCODE = '42501'`).
- `verify_fin_journal_entry_balanced()` (`CONSTRAINT TRIGGER ... AFTER INSERT OR UPDATE ON fin_journal_entries DEFERRABLE INITIALLY DEFERRED`):
  - When `NEW.status IN ('posted', 'reversed')`: asserts `line_count >= 2`, `sum(debit_amount) == sum(credit_amount) == NEW.total_debit == NEW.total_credit > 0`, and every line's `currency == NEW.currency`.
- `app_runtime` gets `SELECT, INSERT, UPDATE, DELETE` on mutable master tables (`fin_accounts`, `fin_fiscal_years`, `fin_fiscal_periods`, `fin_number_sequences`) and `SELECT, INSERT, UPDATE, DELETE` on `fin_journal_entries` / `fin_journal_lines` **strictly bounded by the triggers above** (so drafts remain editable/deletable while posted/reversed journals are DB-immutable — note: `REVOKE TRUNCATE` on all `fin_*` tables).

#### G. Entity Relationship Diagram (3C)

```mermaid
erDiagram
    organizations ||--o{ fin_number_sequences : scopes
    organizations ||--o{ fin_accounts : owns
    fin_accounts ||--o{ fin_accounts : parent_of
    organizations ||--o{ fin_fiscal_years : defines
    fin_fiscal_years ||--o{ fin_fiscal_periods : splits_into
    fin_fiscal_periods ||--o{ fin_journal_entries : governs
    fin_journal_entries ||--o{ fin_journal_lines : contains
    fin_accounts ||--o{ fin_journal_lines : posts_to
    branches ||--o{ fin_journal_lines : optional_branch
    fin_journal_entries ||--o| fin_journal_entries : reverses
```

#### H. Migration Reversibility & Safe Downgrade Strategy
- `downgrade()` checks for existing rows via DDL/count guard (**note:** `db_migrator` is `NOBYPASSRLS`, so rather than Python `SELECT` counts, run a `DO $$` guard or drop strictly after restoring `organization_settings` columns only when safe — **better:** mirror `0016` and abort atomically if `fin_journal_entries` is non-empty, or use a `postgres`/backup-restore policy once posted journals exist in any environment). In CI's empty-DB `upgrade -> downgrade -> upgrade` test, all tables drop cleanly in reverse FK order (`fin_journal_lines` → `fin_journal_entries` → `fin_fiscal_periods` → `fin_fiscal_years` → `fin_accounts` → `fin_number_sequences` → `organization_settings` columns → trigger functions).

---

## 4. Integration Contracts (Sales 2E, Inventory 3A, Procurement 3B)

> **Strict Rule:** Phase 3C does **not** activate automatic GL postings from Sales, Inventory, or Procurement and does **not** retrospectively post historical transactions. All sub-ledger posting automation requires explicit approval in **Decision #6** and **Decision #9** (and primarily executes in **Phase 3D**).

### 4.1 Verified Current State in Existing Modules
- **Sales 2E ([`orders_service.py`](../../backend/app/modules/sales/orders_service.py), [`events.py`](../../backend/app/modules/sales/events.py)):**
  - `sales.order.confirmed` & `sales.order.cancelled` exist as synchronous in-process hooks consumed by 3A Inventory reservations.
  - `handoff_order_invoice` transitions confirmed orders to `invoicing_status = 'handed_off'`.
  - `record_order_invoiced(session, tenant_id, order_id, external_invoice_ref)` (`orders_service.py#L1496`) transitions `handed_off` → `invoiced` inside the caller's ACID transaction.
- **Inventory 3A ([`inventory/models.py`](../../backend/app/modules/inventory/models.py), [`stock_service.py`](../../backend/app/modules/inventory/stock_service.py)):**
  - `inv_stock_balances` carries `wac_unit_cost NUMERIC(18,4) NULL`, `cost_currency VARCHAR(3) NULL`, `wac_status` (`uninitialized | valid | incomplete`).
  - `inv_stock_ledger` is append-only with `movement_type` (`opening_balance`, `adjustment_in`, `adjustment_out`, `transfer_out`, `transfer_in`, `reservation_fulfill`, `receipt`, `return_to_supplier`), `unit_cost`, `currency`, and `uq_inv_stock_ledger_tenant_id_id`.
- **Procurement 3B ([`procurement/models.py`](../../backend/app/modules/procurement/models.py), [`receipts_service.py`](../../backend/app/modules/procurement/receipts_service.py)):**
  - `proc_suppliers` already carries nullable tax placeholders (`tax_id`, `tax_registration_type`, `country_code`, `state_code`).
  - `proc_goods_receipts` (`GRN-YYYY-NNNNNN`) posts `receipt` ledger rows at effective PO net `unit_cost`.
  - `proc_goods_receipt_reversals` (`RTS-YYYY-NNNNNN`) stores **both** `commercial_unit_cost` (`currency`) and `valuation_unit_cost` (`valuation_currency`, nullable when `wac_status != 'valid'`).

### 4.2 Planned Posting Timing Matrix (Design Contract Only — Not Enabled in 3C)

| Domain Event | Post GL in 3C? | Target Phase | Future Balanced Entry Pattern (When Approved) |
| :--- | :---: | :---: | :--- |
| Sales Order `confirm` / `cancel` | **No** | Never (commitment only) | No revenue or AR on order confirmation. |
| AR Invoice `post` (from `handoff-invoice`) | **No** | **3D** | Dr `Accounts Receivable` / Cr `Sales Revenue` (+ Cr `Tax Payable` if applicable). |
| Physical Delivery / COGS (`reservation_fulfill`) | **No** | **3D** | Dr `COGS` / Cr `Inventory` at `wac_unit_cost` (only when `wac_status == 'valid'`). |
| Stock Adjustment (`adjustment_in` / `adjustment_out`) | **No** | **3D** (opt-in) | Dr `Inventory` / Cr `Inventory Adjustment Gain` (or inverse) when costed. |
| Inter-Warehouse Transfer (`transfer_out` / `transfer_in`) | **No** | Optional (same entity) | Net zero across entity if single Inventory control account; optional In-Transit account. |
| GRN `post` (`GRN-YYYY-NNNNNN`) | **No** | **3D** (if perpetual GRNI) | Dr `Inventory` / Cr `GRNI (Goods Received Not Invoiced)` at PO net `unit_cost`. |
| RTS `reverse` (`RTS-YYYY-NNNNNN`) | **No** | **3D** (if perpetual GRNI) | Dr `GRNI` / Cr `Inventory` (+ variance account if `commercial_unit_cost != valuation_unit_cost` in same currency). |
| AP Bill `post` (`BILL-YYYY-NNNNNN`) | **No** | **3D** | Dr `GRNI` (or `Expense` for services) (+ Dr `Input Tax` / `PPV`) / Cr `Accounts Payable`. |
| Customer/Supplier Payment `post` | **No** | **3D** | AR: Dr `Cash/Bank` / Cr `AR`. AP: Dr `AP` / Cr `Cash/Bank`. |
| Manual Journal / Opening Balance Entry | **Yes** | **3C** | User-authored balanced Dr/Cr lines in an `open` fiscal period. |

### 4.3 WAC Valuation & Incomplete/Unknown Cost Handling
- Whenever future 3D or approved 3C inventory-valuation postings read `inv_stock_balances`:
  - **Only** balances with `wac_status == 'valid'` (non-null `wac_unit_cost` and `cost_currency`) may generate automated monetary journal amounts.
  - Balances with `wac_status == 'incomplete'` or `'uninitialized'` must **never** be treated as `0.0000` cost. Instead, the posting contract **blocks with `409 Conflict`** (`code="incomplete_inventory_valuation"`) or flags the source event into an explicit manual-review queue until an authorized user posts an opening cost adjustment / manual journal entry.
  - Currency mismatch between inventory `cost_currency` and organization functional GL currency must **block with `409 Conflict`** (no silent FX conversion).

### 4.4 Preventing Duplicate Ledger Postings
1. **Partial Unique Index (Database Level):** `UNIQUE (tenant_id, source_module, source_type, source_id, source_event) WHERE source_id IS NOT NULL AND status <> 'draft' AND reverses_entry_id IS NULL AND deleted_at IS NULL`.
2. **HTTP Idempotency Key:** All state-mutating 3C endpoints require `Idempotency-Key` stored in `idempotency_keys` (`scope <= 64` chars, payload hash checked, RBAC/SoD reauthorized on replay).
3. **Single Public Posting Helper for 3D:** `finance/posting_service.py` exposes `post_system_journal_entry(session, *, tenant_id, source_module, source_type, source_id, source_event, ...)` executing inside the **caller's** ACID transaction so sub-ledger document transitions and GL journal creation commit or roll back together.

---

## 5. Permissions, Default Roles, SoD, Visibility, Audit & Backfill

### 5.1 Proposed `FINANCE_3C_PERMISSIONS` (16 Permissions)

Added to [`backend/app/modules/rbac/catalog.py`](../../backend/app/modules/rbac/catalog.py):

| Permission Code | Purpose | Org Admin | Sales Mgr | Sales Rep | Read-Only | Member |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: |
| `finance:accounts:read` | View Chart of Accounts | Yes | — | — | Yes | — |
| `finance:accounts:manage` | Create, update, deactivate/delete unused accounts | Yes | — | — | — | — |
| `finance:periods:read` | View fiscal years and accounting periods | Yes | — | — | Yes | — |
| `finance:periods:manage` | Create fiscal years/periods | Yes | — | — | — | — |
| `finance:periods:close` | Soft-close or hard-close periods | Yes | — | — | — | — |
| `finance:periods:reopen` | Reopen closed periods (with reason & audit) | Yes | — | — | — | — |
| `finance:periods:post_closed` | Post adjusting entry into `soft_closed` period | Yes | — | — | — | — |
| `finance:journals:read` | View journal entries and lines | Yes | — | — | Yes | — |
| `finance:journals:create` | Create draft journal entries | Yes | — | — | — | — |
| `finance:journals:update` | Edit/delete draft journal entries | Yes | — | — | — | — |
| `finance:journals:post` | Post balanced journal entries (SoD enforced) | Yes | — | — | — | — |
| `finance:journals:reverse` | Reverse posted journal entries | Yes | — | — | — | — |
| `finance:journals:export` | Export journal register CSV | Yes | — | — | — | — |
| `finance:reports:read` | View Trial Balance, GL, P&L, Balance Sheet | Yes | — | — | Yes | — |
| `finance:reports:export` | Export financial report CSVs | Yes | — | — | — | — |
| `finance:settings:read` | View finance policy (writes use `organizations:settings:update`) | Yes | — | — | Yes | — |

*(If Decision #2 places `fin_tax_rates` in 3C, add `finance:taxes:read` and `finance:taxes:manage` → 18 total. Unlike 3A/3B, `Sales Manager` intentionally receives **no** Finance GL permissions by default to enforce strict departmental separation between commercial operations and accounting. Admins can create custom roles such as `Accountant`, `Bookkeeper`, `Controller`, or `Auditor` in `/settings/roles`.)*

### 5.2 Segregation of Duties (SoD) & Single-Admin Org Flow
- **Posting Self-Created Journals:** `POST /finance/journals/{id}/post` checks `organization_settings.allow_self_posting_journal` (`FOR SHARE`). If `false` (default) and `entry.creator_membership_id == principal.membership_id`, returns **`403 Forbidden`** (`code="segregation_of_duties_violation"`).
- **Single-Admin Flow (Mirroring 3B):** In a single-user organization, Org Admin creates drafts and either assigns a second `Accountant`/`Controller` or explicitly enables `allow_self_posting_journal = true` via `PATCH /api/v1/organizations/current/settings` (`organizations:settings:update`), emitting `organization.settings.updated`.

### 5.3 Visibility & Deletion Guards
- Finance GL records are **tenant-wide** (gated by `finance:*:read` — there is no Sales-Rep own-record split because accounting journals represent legal entity books).
- `DELETE /finance/accounts/{id}` returns `409 Conflict` if child accounts exist or any non-deleted `fin_journal_lines` reference the account.
- `DELETE /finance/journals/{id}` returns `409 Conflict` if `status != 'draft'`.
- `is_system = true` accounts cannot be deleted or have `account_type`/`normal_balance` altered (`409`).

### 5.4 Audit Events (`AUDIT-01` Allowlisted Metadata Only)
Metadata allowlist: `id`, `entry_number`, `account_code`, `period_code`, `currency`, `total_debit`, `status`, `source_module`, `reverses_entry_id`, `changed_fields`, `exported_count` — **never** free-text `notes`, `memo`, `reopen_reason`, or `closed_period_override_reason`:
- `finance.account.{created,updated,deleted}`
- `finance.fiscal_year.{created,closed}`
- `finance.fiscal_period.{soft_closed,hard_closed,reopened}`
- `finance.journal.{created,updated,deleted,posted,reversed,exported}`
- `finance.report.{exported}` (for Trial Balance, GL, P&L, Balance Sheet CSV exports)

### 5.5 Backfill & Readiness Check (`backfill_finance_3c.py`)
- **`--catalog-only`:** Upserts `FINANCE_3C_PERMISSIONS` into global `permissions` via `migration_database_url` and feeds `finance_permissions_present(session)` in `GET /api/v1/health/ready` (`503` if missing).
- **`--all-orgs` / `--tenant-id <UUID>`:** Discovers active non-deleted orgs, sets `set_tenant_context`, locks `organizations FOR UPDATE`, syncs `FINANCE_3C_PERMISSIONS` onto canonical system roles (preserving custom roles).
- **Safe Existing-Org Handling:** Backfill **never** posts historical Sales/Inventory/Procurement transactions, **never** creates opening balance journals, **never** flips `gl_posting_enabled = true`, and **only** seeds a default Chart of Accounts / current fiscal year if approved by **Decision #3** and **Decision #9** (and even then strictly via explicit idempotent init flag `--init-coa` or per-org admin setup action, never silently overwriting an org's existing COA).

---

## 6. API Contracts, Concurrency, Verified Lock Order & Idempotency

All request schemas enforce `ConfigDict(extra="forbid")`, strip optional strings, reject explicit `null` on non-nullable PATCH fields, paginate via `PaginatedResponse[T]` (`limit` 1..100, `offset >= 0`), and cap `q` at `200` chars with `escape_like_pattern`.

### 6.1 Endpoints (`/api/v1/finance/...`)

| Method | Path (under `/api/v1`) | Permission Gate | `Idempotency-Key` / `expected_version` |
| :--- | :--- | :--- | :--- |
| `GET` | `/finance/accounts` | `finance:accounts:read` | Filters: `account_type`, `is_active`, `is_group`, `currency`, `q` |
| `POST` | `/finance/accounts` | `finance:accounts:manage` | `Idempotency-Key` required (`"fin.acct.create"`) |
| `GET` | `/finance/accounts/{id}` | `finance:accounts:read` | Single account with parent label |
| `PATCH` | `/finance/accounts/{id}` | `finance:accounts:manage` | `expected_version` required |
| `DELETE` | `/finance/accounts/{id}` | `finance:accounts:manage` | Soft-delete unused non-system account (`409` if referenced) |
| `POST` | `/finance/initialize` | `finance:accounts:manage` & `finance:periods:manage` | `Idempotency-Key` required (`"fin.org.init"`); explicit template COA + FY seed |
| `GET` | `/finance/fiscal-years` | `finance:periods:read` | List fiscal years with period summaries |
| `POST` | `/finance/fiscal-years` | `finance:periods:manage` | `Idempotency-Key` required (`"fin.fy.create"`); auto-generates 12 periods |
| `GET` | `/finance/periods` | `finance:periods:read` | Filters: `fiscal_year_id`, `status` |
| `POST` | `/finance/periods/{id}/soft-close` | `finance:periods:close` | `Idempotency-Key` + `expected_version` |
| `POST` | `/finance/periods/{id}/hard-close` | `finance:periods:close` | `Idempotency-Key` + `expected_version` (`409` if draft JEs exist in period? See Decision #4) |
| `POST` | `/finance/periods/{id}/reopen` | `finance:periods:reopen` | `Idempotency-Key` + `expected_version` + `reason` |
| `GET` | `/finance/journals` | `finance:journals:read` | Filters: `status`, `fiscal_period_id`, `source_module`, `currency`, `from_date`, `to_date`, `q` |
| `GET` | `/finance/journals/export` | `finance:journals:export` | Formula-escaped CSV, 5,000-row cap, Redis `429`, audit |
| `POST` | `/finance/journals` | `finance:journals:create` | `Idempotency-Key` required (`"fin.je.create"`); creates `draft` `JE-YYYY-NNNNNN` |
| `GET` | `/finance/journals/{id}` | `finance:journals:read` | Header + lines + account labels + reversal link |
| `PATCH` | `/finance/journals/{id}` | `finance:journals:update` | `draft` only; `expected_version` required |
| `DELETE` | `/finance/journals/{id}` | `finance:journals:update` | `draft` only (`409` if `posted` / `reversed`) |
| `POST` | `/finance/journals/{id}/post` | `finance:journals:post` | `Idempotency-Key` + `expected_version` + SoD + balance + period checks |
| `POST` | `/finance/journals/{id}/reverse` | `finance:journals:reverse` | `Idempotency-Key` + `expected_version` + `reversal_date` + `reason` |
| `GET` | `/finance/reports/trial-balance` | `finance:reports:read` | Required `as_of_date` (or `from_date`+`to_date`), optional `currency` |
| `GET` | `/finance/reports/trial-balance/export` | `finance:reports:export` | Formula-escaped CSV, 5,000-row cap, Redis `429`, audit |
| `GET` | `/finance/reports/general-ledger` | `finance:reports:read` | Required `account_id`, `from_date`, `to_date`, paginated |
| `GET` | `/finance/reports/profit-and-loss` | `finance:reports:read` | Required `from_date`, `to_date`, grouped by `currency` |
| `GET` | `/finance/reports/balance-sheet` | `finance:reports:read` | Required `as_of_date`, grouped by `currency` |

*(If Decision #2 includes `fin_tax_rates` in 3C, add `/finance/taxes` CRUD endpoints.)*

### 6.2 Verified Global Lock Order (Reconciled Against Actual 2E, 3A & 3B Code)

Verified directly in repository source files:
- [`sales/orders_service.py`](../../backend/app/modules/sales/orders_service.py):
  - `confirm_order`: `idempotency_keys` → `sales_orders (FOR UPDATE)` → `reserve_stock_for_confirmed_order` (`organization_settings FOR SHARE` → `inv_warehouses FOR SHARE` → `sales_products FOR SHARE` → `inv_stock_balances FOR UPDATE`).
  - `cancel_order`: `sales_orders (FOR UPDATE)` → `inv_stock_reservations` → `inv_stock_balances`.
  - `handoff_order_invoice`: `idempotency_keys` → `sales_orders (FOR UPDATE)`.
  - `record_order_invoiced`: `sales_orders (FOR UPDATE)`.
- [`inventory/stock_service.py`](../../backend/app/modules/inventory/stock_service.py): `create_stock_adjustment`: `idempotency_keys` → `organization_settings (FOR SHARE)` → `inv_warehouses (FOR SHARE)` → `sales_products (FOR SHARE)` → `inv_stock_balances (FOR UPDATE)` → `inv_number_sequences`.
- [`inventory/transfers_service.py`](../../backend/app/modules/inventory/transfers_service.py): `dispatch_transfer` / `receive_transfer`: `idempotency_keys` → `organization_settings (FOR SHARE)` → `inv_stock_transfers (FOR UPDATE)` → `inv_warehouses (FOR SHARE, sorted)` → `sales_products (FOR SHARE, sorted)` → `inv_stock_balances (FOR UPDATE, sorted)`.
- [`procurement/receipts_service.py`](../../backend/app/modules/procurement/receipts_service.py): `post_receipt` / `reverse_receipt`: `idempotency_keys` → `organization_settings (FOR SHARE)` → `proc_purchase_orders (FOR UPDATE)` → `proc_purchase_order_lines (FOR UPDATE, sorted)` → `proc_goods_receipts (FOR UPDATE)` → `proc_goods_receipt_lines (FOR UPDATE, sorted)` → `inv_warehouses (FOR SHARE)` → `sales_products (FOR SHARE)` → `inv_stock_balances (FOR UPDATE, sorted)`.

**Mandatory 3C Lock Order (Acyclic & Future-Safe for 3D):**
1. RBAC pre-checks (`SELECT` only — `403`/`404` before acquiring locks or `idempotency_keys`).
2. `begin_idempotency(...)` — on any replay, reauthorize RBAC/SoD before returning stored response (`403`/`404` if revoked).
3. `organization_settings (FOR SHARE)`.
4. *(Reserved for 3D sub-ledger documents: `sales_orders` / `proc_purchase_orders` / `ar_invoices` / `ap_bills` `FOR UPDATE` before GL locks.)*
5. `fin_fiscal_years` (`FOR SHARE` / `FOR UPDATE` when closing/creating).
6. `fin_fiscal_periods` (`FOR SHARE` on journal `post`/`reverse`; `FOR UPDATE` on `soft-close`/`hard-close`/`reopen`).
7. `fin_accounts` (`ORDER BY id ASC FOR SHARE` on journal `post`/`reverse`; `FOR UPDATE` on account edit/delete).
8. `fin_journal_entries` (`FOR UPDATE`) + `fin_journal_lines` (`ORDER BY id ASC FOR UPDATE`).
9. **Recheck SoD, `deleted_at IS NULL`, `version == expected_version`, balanced totals, active leaf accounts, and period status under locks.**
10. `fin_number_sequences` (`JE-YYYY-NNNNNN`) allocated **last**, immediately before `INSERT`.

**Why this serializes period close vs. concurrent journal posting safely:** `post_journal` holds `fin_fiscal_periods FOR SHARE` while `soft-close`/`hard-close` acquires `fin_fiscal_periods FOR UPDATE`. Under `READ COMMITTED`, either the posting commits before close sees the period (so close includes it), or close commits first and the posting re-reads `status != 'open'` and aborts with `409 Conflict` (`period_closed`).

### 6.3 `Idempotency-Key` Scope Strings (`<= 64` chars)
[`IdempotencyKey.scope`](../../backend/app/core/idempotency.py#L55) is `String(64)`. All 3C scopes stay strictly within `64` chars:
- `"fin.acct.create"` (`15`), `"fin.org.init"` (`12`), `"fin.fy.create"` (`13`), `"fin.je.create"` (`13`)
- `f"fin.per.sclose:{id}"` (`51`), `f"fin.per.hclose:{id}"` (`51`), `f"fin.per.reopen:{id}"` (`51`)
- `f"fin.je.post:{id}"` (`48`), `f"fin.je.rev:{id}"` (`47`)

### 6.4 Standard Error Codes
- `400 Bad Request`: missing `Idempotency-Key`.
- `403 Forbidden`: missing permission or `code="segregation_of_duties_violation"`.
- `404 Not Found`: unknown or cross-tenant record ID.
- `409 Conflict`: `expected_version` mismatch, `code="period_closed"`, `code="journal_not_draft"`, `code="already_reversed"`, `code="duplicate_source_posting"`, `code="account_in_use"`, `code="incomplete_inventory_valuation"`.
- `422 Unprocessable Entity`: `extra="forbid"`, unbalanced journal on `post`, `< 2` lines, both/neither debit & credit populated, currency mismatch, non-leaf/inactive account, `code="idempotency_payload_mismatch"`, out-of-range decimal.
- `429 Too Many Requests`: Redis-backed CSV export rate limit.

---

## 7. Frontend Plan & OpenAPI Contract Tests

Reuses existing R1/R2 primitives (`AppShell`, `PageHeader`, `Breadcrumbs`, `FilterToolbar`, `SearchField`, `Select`, `DateInput`, `DataTable`, `Pagination`, `Card`, `Badge`, `Modal`, `ConfirmDialog`, `Toast`, `Skeleton`, `EmptyState`, `ErrorState` in `frontend/components/ui/`), Light/Dark theme tokens, `>= 44 px` mobile touch targets, `tabular-nums`, and tenant-prefixed TanStack Query keys `['finance', organizationId, membershipId, sessionId, ...]`.

- **Sidebar `"Finance"` Section (Permission-Gated in [`app-shell.tsx`](../../frontend/components/layout/app-shell.tsx)):**
  - `"Chart of Accounts"` (`/finance/coa`, `finance:accounts:read`) — tree/indented table view with Group/Leaf & System badges, currency restriction, create/edit/deactivate modals.
  - `"Fiscal Periods"` (`/finance/periods`, `finance:periods:read`) — FY creation, period status badges (`Open`, `Soft Closed`, `Hard Closed`), Close/Reopen `ConfirmDialog` with mandatory reason.
  - `"Journal Entries"` (`/finance/journals`, `/finance/journals/[id]`, `finance:journals:read`) — live debit/credit balance indicator, inline balanced/unbalanced guard, SoD disabled `"Post"` notice, `"Reverse"` modal with `reversal_date` + `reason`, immutable posted banner, CSV export.
  - `"Financial Reports"` (`/finance/reports`, `finance:reports:read`) — tabs via `SegmentedControl` for Trial Balance, General Ledger, P&L, and Balance Sheet, strictly separated per currency (`formatMoney` decimal-safe strings — **no** float math or cross-currency sums), CSV export.
  - *(Conditional on Decision #2: `"Tax Rates"` at `/finance/taxes`.)*
- **Organization Settings (`/settings/organizations`):** Admin-only `"Finance Policy"` card exposing `allow_self_posting_journal` (with SoD warning), `fiscal_year_start_month`, and `gl_posting_enabled` status.
- **Decimal-Safe Display:** Reuse/share `formatMoney` from the Sales helper (zero `parseFloat` arithmetic on ledger balances; use integer minor-unit / string decimal helpers for live journal draft balance previews).
- **Contract Tests (Matching 3B):**
  - `backend/tests/test_openapi_contract.py` verifies `docs/api/openapi.json` stays current.
  - `backend/tests/test_finance_3c_contracts.py` validates live FastAPI response payloads against OpenAPI schemas.
  - `frontend/tests/finance-contract.test.ts` checks TypeScript AST ↔ `docs/api/openapi.json` parity for every path, method, and DTO.

---

## 8. Verification & Test Plan

| Layer | Mandatory Acceptance Coverage |
| :--- | :--- |
| **Backend Unit & API (SQLite/FastAPI)** | Exact `NUMERIC(18, 2)` arithmetic & `ROUND_HALF_UP` bounds (`422`, never `500`); `ConfigDict(extra="forbid")`; balanced journal invariants (`< 2` lines, both sides > 0, zero line, unbalanced `post` `422`, currency mismatch `422`, group/inactive account `422`); immutability of posted/reversed entries & lines (`409` on edit/delete); reversal swaps Dr/Cr, links `reverses_entry_id`/`reversed_by_entry_id`, rejects double-reversal (`409`); SoD (`403` vs `allow_self_posting_journal=true`); fiscal period lifecycle (`open` → `soft_closed` → `hard_closed` → `reopen`), `post_closed` override; backdated posting controls; `Idempotency-Key` `400`/replay/`422` payload mismatch/replay reauthorization; CSV formula-injection escaping, 5,000-row cap, Redis `429`; `AUDIT-01` allowlisted metadata; AST string-length test (`test_finance_3c_generated_strings_fit_column_lengths` checking all scopes `<= 64`, audit actions `<= 100`, doc numbers `<= 32`); report math accuracy (Trial Balance Dr == Cr, P&L net income ties into Balance Sheet equity); `test_openapi_contract.py` + `test_finance_3c_contracts.py` |
| **Live PostgreSQL (`app_runtime`, `FORCE RLS`)** | Migration `0017` `upgrade → downgrade → upgrade` (`db_migrator`) on empty DB + safe abort when posted entries exist; fail-closed `FORCE RLS` (no-context `0` rows); cross-tenant composite FKs (`ForeignKeyViolation`) on accounts, periods, entries, lines; DB trigger blocking `UPDATE`/`DELETE` on posted/reversed entries & lines and rejecting unbalanced `posted` insert even via raw SQL (deferred constraint trigger); partial unique index blocking duplicate `(tenant_id, source_module, source_type, source_id, source_event)`; concurrent `post` on same draft (`[200, 409]`); concurrent `reverse` on same posted JE (`[200, 409]`); concurrent `post` vs `soft-close`/`hard-close` period race (strictly serialized, zero postings land in a closed period); cross-tenant isolation across two populated orgs with different currencies (`USD` vs `INR`/`EUR`); `backfill_finance_3c.py --catalog-only` & `--all-orgs` idempotency |
| **Frontend (Jest / RTL, Contract & Chromium QA)** | `finance-contract.test.ts` AST parity; RBAC gating (`Admin`, `Sales Manager` denied `403`, `Sales Rep` denied `403`, `Read-Only` read-only without export, `Member` denied `403`, custom `Accountant`/`Controller` roles); live journal balance indicator using decimal-safe math; SoD disabled Post notice; `Idempotency-Key` double-click guard & `409` reload recovery; org-switch cache clear; responsive Light & Dark Chromium QA (`1920`, `1440`, `1280`, `390 px`, `>= 44 px` touch targets, `0` console errors / `5xx`, `/dev/components` `404`) against **verified** isolated `business_suite_qa` (§11) |

---

## 9. Deployment Strategy, Readiness & Existing-Org Safety

1. **Pre-Upgrade Backup:** Consistent PostgreSQL backup prior to running migration `0017`.
2. **Fail-Closed Target Verification (§11):** Explicitly verify runtime/migration URLs, database name, roles, and Redis DB index before running any migration or backfill.
3. **Migrate (`db_migrator`):** Run `alembic upgrade head` (`20261216_0017_finance_gl_core`).
4. **Seed Permission Catalog Before App Startup:** Run `python -m app.scripts.backfill_finance_3c --catalog-only` (`migration_database_url`) so all `FINANCE_3C_PERMISSIONS` exist before FastAPI starts.
5. **Deploy & Verify Readiness:** Start FastAPI (`app_runtime`) and Celery workers; verify `GET /api/v1/health/ready` returns `200 OK` with `"finance_permissions": {"status": "ok"}`.
6. **Backfill Organizations:** Run `python -m app.scripts.backfill_finance_3c --all-orgs` (idempotent; syncs canonical role permissions only).
7. **Per-Organization Initialization (Explicit Opt-In):**
   - **Existing organizations:** Keep `gl_posting_enabled = false`, zero auto-seeded journal entries, zero retroactive postings of historical Sales/Inventory/Procurement records. An Org Admin opens `/finance` and runs the explicit initialization wizard (`POST /finance/initialize` — selects COA template, fiscal year start month, confirms functional currency) and later posts an audited **Opening Balance Journal** as of a chosen cutover date (Decision #9).
   - **New organizations:** Follow Decision #3 and #9 (either initialize COA + current FY on org creation with `gl_posting_enabled = false` until admin confirms settings, or use the same explicit wizard).
8. **Safe Rollback:** Once posted journals exist in any environment, recover via point-in-time backup restore — never run `alembic downgrade` against populated immutable accounting books.

---

## 10. Handoffs to Phase 3D (AR/AP, Invoicing, Bills, Payments & Reconciliation)

Phase 3C exposes clean, stable primitives for Sub-Phase 3D without requiring destructive schema changes:
- **Public GL Posting Contract:** `post_system_journal_entry(session, ...)` executing inside the caller's ACID transaction with `source_module`/`source_type`/`source_id`/`source_event` duplicate-prevention index and `partner_type`/`partner_id` sub-ledger tags.
- **Control Accounts (via `account_subtype`):** `accounts_receivable`, `accounts_payable`, `inventory`, `grni`, `sales_revenue`, `cogs`, `cash`, `bank`, `tax_payable`, `tax_receivable`, `retained_earnings`.
- **Sales 2E AR Handoff:** 3D consumes `POST /sales/orders/{id}/handoff-invoice` (`invoicing_status = 'handed_off'`), creates `INV-YYYY-NNNNNN`, calls `record_order_invoiced(...)` (`orders_service.py#L1496`), and calls `post_system_journal_entry(...)` atomically in one transaction.
- **Procurement 3B AP & 3-Way Match Handoff:** 3D reads `proc_purchase_orders` / `proc_purchase_order_lines`, `proc_goods_receipts` / `proc_goods_receipt_lines` (`quantity_received - returned_qty`), and `proc_goods_receipt_reversals` (`commercial_unit_cost` vs `valuation_unit_cost`) to build `BILL-YYYY-NNNNNN`, 3-way matching, debit memos, GRNI clearing, and variance postings.
- **Payments & Reconciliation:** 3D allocates customer receipts / supplier payments against open AR/AP invoices/bills using `fin_journal_entries` + `partner_type`/`partner_id` tags so AR/AP aging reports reconcile exactly to GL control account balances.

---

## 11. Operational Safety Review & Fail-Closed QA Database Checklist

### 11.1 Review of Phase 3B QA Target Disclosure
> **Source Location Note:** The request referenced "section 12" of the Phase 3B QA report. In the committed file [`docs/qa/phase3b-live-qa-report.md`](../qa/phase3b-live-qa-report.md), there is **no Section 12**; the operational disclosure appears as a blockquote under **Section 1** ([line 22](../qa/phase3b-live-qa-report.md#L22)).

**Confirmed Facts (from repository code & report only — `.env` was NOT read and NO database connection was opened):**
1. **Why it happened ([`config.py#L134-L142`](../../backend/app/core/config.py#L134-L142), [`env.py#L32-L34`](../../backend/migrations/env.py#L32-L34)):** Setting only `DATABASE_URL` does **not** override migrations or backfills. `Settings.migration_database_url` resolves `MIGRATION_DATABASE_URL` first, then falls back to `MIGRATION_DB_USER` / `MIGRATION_DB_PASSWORD` / `POSTGRES_HOST` / `POSTGRES_PORT` / `POSTGRES_DB` (default `business_suite`, reading `.env`). All seven backfill scripts (`backfill_crm_2a..2d`, `backfill_sales_2e`, `backfill_inventory_3a`, `backfill_procurement_3b.py#L147`) use `get_settings().migration_database_url`, and `discover_active_organizations` ([`backfill_crm_2b.py#L49-L54`](../../backend/app/scripts/backfill_crm_2b.py#L49-L54)) additionally loads `POSTGRES_USER` / `POSTGRES_PASSWORD` via `DiscoverySettings` inheriting `Settings.model_config` (which reads `.env`).
2. **Confirmed Changes Executed (per [`phase3b-live-qa-report.md#L22`](../qa/phase3b-live-qa-report.md#L22)):**
   - Forward-only `alembic upgrade head` (`20261214_0015 -> 20261215_0016`)
   - `backfill_procurement_3b --catalog-only`
   - Idempotent `backfill_procurement_3b --all-orgs`
3. **Subsequent Remediation During 3B QA:** Caught immediately before QA data seeding; all 7 env vars (`POSTGRES_DB`, `APP_DB_USER`, `APP_DB_PASSWORD`, `MIGRATION_DB_USER`, `MIGRATION_DB_PASSWORD`, `DATABASE_URL`, `MIGRATION_DATABASE_URL`) were pinned to `business_suite_qa` (`task-1306`), and `qa_runtime`/`business_suite_qa` isolation was verified before continuing.
4. **Evidence Gaps (Not Recorded in Repository):**
   - The **exact database name** resolved from `.env` during that initial run is not written in the committed QA report (only described as "the `.env` target").
   - Exact backfill counters (`permissions_added`, `organizations_processed`, `grants_added`, `wac_valid_initialized`, `wac_incomplete_marked`) for that initial `.env`-target execution are not recorded.
   - Redis DB isolation (`REDIS_URL`) during that initial pre-override run is not documented.
   - Untracked local QA helper scripts preserved untouched in working tree: `scripts/create-qa-database.ps1` and `scripts/reset-qa-passwords.ps1`.
5. **Recommended Out-of-Band Follow-Up (User Approval Required):** If you want confirmation of the default dev DB state, explicitly approve a read-only `SELECT` inspection of `alembic_version`, `permissions`, and `inv_stock_balances.wac_status` counts — do **not** run automatic rollbacks.

### 11.2 Fail-Closed Database-Target Verification Checklist (Mandatory for Future QA & Migrations)

Before running **any** migration, backfill, seed, or QA server against PostgreSQL or Redis:

| # | Check | Required Assertion (Abort Immediately on Any Failure) |
| :---: | :--- | :--- |
| **1** | **Explicit Shell Env Override** | Set **all** DB variables in the process environment: `POSTGRES_HOST`, `POSTGRES_PORT`, `POSTGRES_DB`, `APP_DB_USER`, `APP_DB_PASSWORD`, `MIGRATION_DB_USER`, `MIGRATION_DB_PASSWORD`, `DATABASE_URL`, `MIGRATION_DATABASE_URL`, plus `REDIS_URL`, `CELERY_BROKER_URL`, `CELERY_RESULT_BACKEND` (and unset `POSTGRES_USER`/`POSTGRES_PASSWORD` unless intentionally pointing `--all-orgs` discovery at the QA DB). |
| **2** | **Disable Implicit `.env` Fallback in QA** | Run QA/migration guard check verifying `env` overrides match each other (future enhancement: add an explicit `--expected-db` / `EXPECTED_DATABASE_NAME` check to Alembic `env.py` and backfill CLI scripts — deferred to implementation step). |
| **3** | **Runtime URL ≠ Default Dev DB** | Parse `Settings.sqlalchemy_database_url` (printing redacted `user@host:port/db` only, never password); assert `db == "business_suite_qa"` (or approved target) and `host` / `port` match. |
| **4** | **Migration URL Matches Runtime DB** | Parse `Settings.migration_database_url` (redacted); assert `migration_db == runtime_db == "business_suite_qa"` and `migration_user != runtime_user` (`qa_migrator` vs `qa_runtime`). |
| **5** | **Live Connection Identity Probe** | Execute `SELECT current_database(), current_user, session_user, inet_server_addr(), inet_server_port();` on **both** runtime and migration connections; assert exact expected DB name and role before issuing any DDL/DML. |
| **6** | **Least-Privilege Runtime Role Verification** | On runtime connection (`qa_runtime` / `app_runtime`), assert `rolsuper = false`, `rolbypassrls = false`, `rolcreaterole = false`, `rolcreatedb = false` from `pg_roles` for `current_user`. |
| **7** | **Migration Role Verification** | On migration connection (`qa_migrator` / `db_migrator`), assert expected migrator role and `current_database() == expected_db` (abort if `postgres` superuser is used accidentally unless explicitly doing bootstrap). |
| **8** | **Redis Isolation Verification** | Parse `REDIS_URL` (redacted); assert QA uses dedicated DB index (e.g., `/15`, broker `/14`, backend `/13` — never `/0`, `/1`, `/2` default dev indices) and verify `PING` returns `PONG` without running `FLUSHALL`. |
| **9** | **No Secrets in Output or Logs** | Redact passwords, DSNs, JWT secrets, and SMTP tokens in every command log and QA report. |
| **10** | **Post-Run Target Confirmation** | Record redacted `current_database()`, `current_user`, `alembic_version`, Redis DB index, and exact backfill counters in the QA report. |

---

## 12. Open Decisions (Blocking & Non-Blocking)

> **Implementation STOP Gate:** Do **not** begin Phase 3C migrations, backend code, or frontend code until **all Blocking decisions (#1–#9 marked Blocking)** are answered and approved.

| # | Topic | Blocking? | Options & Trade-Offs | Recommended Answer |
| :---: | :--- | :---: | :--- | :--- |
| **1** | **Default Currency & INR Support** | **Blocking** | (a) Keep global default `USD` (`organization_settings.default_currency`, current codebase default at [`models.py#L92`](../../backend/app/modules/organizations/models.py#L92)), explicitly supporting `INR` as a selectable ISO 4217 currency per org/account/journal; (b) Switch platform default to `INR` for new orgs. | **(a) Keep `USD` platform default while ensuring full first-class `INR` selection, formatting (`₹` / `INR`), and `NUMERIC(18,2)` parity** across org creation, COA, journals, and reports (avoids breaking existing tests/tenants assuming `USD`). Confirm if Indian-locale (`en-IN` lakh/crore grouping) display is required. |
| **2** | **GST (`CGST`/`SGST`/`IGST`) & Tax Implementation Scope** | **Blocking** | (a) Build **country-agnostic GL only** in 3C and defer all GST/tax engine (`CGST`/`SGST`/`IGST`, place-of-supply, HSN/SAC, reverse charge, TDS, GSTR, e-invoicing) to **3D** (or a separate localization pack); (b) Add minimal country-agnostic `fin_tax_rates` master CRUD in 3C (no GST calc); (c) Full India GST compliance in 3C. | **(b) or (a) — recommend (a) defer tax calculation & GST compliance to 3D (where AR invoices & AP bills exist)**, optionally including only a minimal country-agnostic `fin_tax_rates` catalog table in 3C if needed by your roadmap. **Do not assume local tax compliance in 3C** without an explicit tax-law specification. |
| **3** | **Chart of Accounts Templates** | **Blocking** | (a) Ship one clean generic IFRS/global SMB template (`Asset`, `Liability`, `Equity`, `Revenue`, `Expense` with control accounts ready for 3D); (b) Ship selectable templates (`Generic SMB`, `India Schedule III / GST-ready`, `Services`); (c) Empty COA (manual build only). | **(a) Single generic SMB template** (~25–35 well-structured leaf/group accounts with `account_subtype` markers for 3D control accounts), opt-in via explicit `/finance/initialize` (never forced on existing orgs), with optional extra templates later. |
| **4** | **Fiscal Year & Period Closing Rules** | **Blocking** | Calendar year (Jan–Dec, `start_month = 1`) vs. configurable start month (e.g., India Apr–Mar, `start_month = 4`). Also: allow `soft_closed` override (`post_closed` permission) and `reopen` with reason? Allow optional 13th adjustment period? Block `hard_close` if draft JEs remain? | **Configurable `fiscal_year_start_month` (`1..12`, default `1`, supporting `4` for Apr–Mar)**, 12 monthly periods (optional period 13 deferred unless requested), `open` → `soft_closed` (override via `finance:periods:post_closed` + reason) → `hard_closed` (strictly locked; `reopen` only by Org Admin with `finance:periods:reopen` + mandatory reason + audit), and **block `hard_close` when unposted `draft` JEs exist in that period**. |
| **5** | **Cash vs. Accrual Accounting Scope** | **Blocking** | (a) **Accrual only** (standard double-entry GL for ERP); (b) Both accrual and cash-basis reporting; (c) Cash only. | **(a) Accrual basis only** in Phase 3C/3D (matches AR/AP invoicing & GRNI roadmap). Keep `accounting_basis` column defaulted to `'accrual'` and defer cash-basis reporting transformations until requested. |
| **6** | **Manual vs. Automatic Journal Posting** | **Blocking** | (a) **Manual balanced journals only in 3C**; automatic sub-ledger postings (AR invoices, AP bills, GRN/GRNI, COGS, payments) built inside **3D** using `post_system_journal_entry`; (b) Wire automatic postings from 3A/3B directly in 3C. | **(a) Manual journals only in 3C**, with `post_system_journal_entry(...)` contract tested and ready for 3D. Prevents half-baked accounting before AR/AP/GRNI documents exist. |
| **7** | **Foreign Currency & FX Handling** | **Blocking** | (a) **Single currency per journal entry**, no FX conversion or revaluation in 3C, reports strictly grouped per currency; (b) Add FX rate table and functional-currency base amounts in 3C. | **(a) Single currency per journal entry, zero FX conversion in 3C** (consistent with Sales 2E, Inventory 3A, and Procurement 3B). Defer FX rate tables and realized/unrealized revaluation to post-3D / Phase 4. |
| **8** | **Inventory Valuation & Unknown Historical Costs** | **Blocking** | How should future 3D GL postings handle 3B `inv_stock_balances.wac_status = 'incomplete'` rows? (a) Block auto-posting with `409` / manual review queue (never treat unknown as `0`); (b) Assume `0.00` cost. | **(a) Strict fail-closed (`409` / manual review)** — never treat unknown historical cost as `0.0000`. Document that Org Admins clear `'incomplete'` balances by draining to `0` or posting an approved opening valuation adjustment before turning on perpetual inventory GL postings in 3D. |
| **9** | **Opening Balances & Historical Transaction Treatment** | **Blocking** | (a) **Zero retrospective GL posting** of pre-3C Sales/Inventory/Procurement records; Org Admins opt into GL via `/finance/initialize` + manual **Opening Balance Journal** (`source_module = 'opening_balance'`) as of a cutover date; (b) Auto-generate historical journals from past 2E/3A/3B rows. | **(a) Zero retrospective posting** — safest for audit integrity, avoids inventing missing tax/cost/payment data from historical records, and respects existing tenants' cutover dates. |
| **10** | **Draft Journal Entry Balance Validation** | Non-Blocking | Allow saving unbalanced `draft` journals (requiring balance only on `post`) vs. require balance on every save? | **Allow unbalanced `draft` saves** (better UX for large multi-line entries), strictly enforcing balance + `>= 2` lines on `post` (`422` + DB deferred constraint trigger). |
| **11** | **Unbalanced/Extra `contra` Account Support** | Non-Blocking | Strict `asset`/`expense` = `debit` & `liability`/`equity`/`revenue` = `credit`, vs. adding `is_contra BOOLEAN` to permit contra-accounts (e.g., Accumulated Depreciation, Sales Discounts). | **Add `is_contra BOOLEAN NOT NULL DEFAULT false`** in `fin_accounts` so future depreciation/allowance accounts require no migration change. |
| **12** | **Default Role Grants for `Sales Manager`** | Non-Blocking | Grant zero Finance permissions to `Sales Manager` (strict SoD) vs. read-only `finance:reports:read`. | **Zero Finance GL permissions for `Sales Manager`** by default; Org Admins can grant custom `Accountant` / `Controller` / `Auditor` roles as needed. |

---

*End of Phase 3C plan. Waiting for explicit approval of Blocking Decisions #1–#9 (and non-blocking preferences #10–#12) before writing any code, migrations, or RLS policies.*
