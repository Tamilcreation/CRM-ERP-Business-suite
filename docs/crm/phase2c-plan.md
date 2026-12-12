# Phase 2 — Sub-Phase 2C Implementation Plan: Activities, Tasks & Notes

> **Status:** Finalized Decisions Locked (`main` at `1ce5029`, CI run [48992286692](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/48992286692) green, Alembic head `20261211_0012`).
> **Non-Negotiable Constraints:**
> - Zero application code, migrations, or RLS policies are modified in this planning step.
> - **Never edit existing migrations (`0001`–`0012`) or existing RLS policies.** New tables get `ENABLE` + `FORCE ROW LEVEL SECURITY` in a new migration (`20261211_0013_crm_activities_tasks_notes`) conforming strictly to [docs/tenant-safe-schema-pattern.md](../tenant-safe-schema-pattern.md).
> - Backfills are **idempotent scripts** using `--all-orgs` discovery (`POSTGRES_USER`/`POSTGRES_PASSWORD` read-only lookup) or `--tenant-id`, executing per-tenant writes strictly inside explicit transaction-local `set_tenant_context(session, tenant_id)` (never inside migrations).
> - **CI must be green after every push.**

---

## 1. Scope & Alignment with Prior Plans

Sub-Phase 2C delivers execution tracking and unified record history on top of Sub-Phases 2A (Leads, Accounts, Contacts) and 2B (Pipelines, Stages, Deals):

### 1.1 In Scope for 2C
1. **Activities (`crm_activities`):** Manually logged customer interactions (`call`, `email`, `meeting`, `demo`, `log`) linked to exactly one visible CRM record (`lead`, `account`, `contact`, or `deal`), tracking subject, summary, occurred timestamp, optional duration (`duration_minutes`), outcome, and logging member (`actor_membership_id`).
2. **Tasks (`crm_tasks`):** Actionable follow-ups with title, description, status (`open`, `in_progress`, `completed`, `cancelled`), priority (`low`, `medium`, `high`, `urgent`), optional due timestamp (`due_at`), completion timestamp (`completed_at`), assignee (`assigned_to_membership_id`), creator (`created_by_membership_id`), optimistic concurrency `version`, and optional link to at most one CRM record (`lead`, `account`, `contact`, or `deal`).
3. **Notes (`crm_notes`):** Free-form internal collaboration notes linked to exactly one visible CRM record (`lead`, `account`, `contact`, or `deal`), with author attribution (`author_membership_id`), optimistic `version`, and soft delete.
4. **Unified Record Timeline (`GET /api/v1/crm/timeline`):** Chronological stream merging activities, notes, and tasks for a single visible CRM record, with `kind` filtering and deterministic SQL pagination.
5. **Lifecycle & UI Integration:** Membership deactivation task unassignment (completing Section C of [phase2-plan.md](./phase2-plan.md#section-c--membership-lifecycle--bulk-ownership-reassignment)), dedicated `/crm/tasks` workspace route, and embedded `<RecordTimelinePanel />` on Lead, Contact, Company, and Deal detail pages using R1/R2 design tokens and shared components.

### 1.2 Explicitly Out of Scope for 2C
- **Two-way Email Sync (IMAP / Gmail / Microsoft Graph) or Automated Outbound Email Sending:** Manual email logging only in `crm_activities`.
- **External Calendar Sync (Google / Microsoft OAuth, `.ics` feeds, free/busy sync):** Deferred until core tasks stabilize.
- **File Attachments / S3 Presigned Uploads & Virus Scanning:** Deferred to Phase 3/4 shared documents service.
- **Dynamic Custom Fields / EAV Schemas:** Relational typed columns only.
- **Background Reminder Emails / Push Notifications / Recurring Tasks:** Overdue state is computed dynamically on read without external notification workers.
- **Executive CRM Dashboards & Analytics Funnels:** Reserved for Sub-Phase 2D.

### 1.3 Intentional Refinements / Departures from `phase2-plan.md`
1. **Typed Nullable Parent FKs Instead of Untyped Polymorphic `(entity_type, entity_id)`:** [phase2-plan.md](./phase2-plan.md#31-entity-summary) sketched generic `(entity_type, entity_id)` columns, which cannot carry real SQL foreign keys in PostgreSQL. To satisfy [docs/tenant-safe-schema-pattern.md](../tenant-safe-schema-pattern.md), 2C uses four explicit nullable parent columns (`lead_id`, `account_id`, `contact_id`, `deal_id`) backed by composite `(tenant_id, <col>)` foreign keys plus a `CHECK` constraint enforcing exact parent cardinality (`= 1` for activities/notes; `<= 1` for tasks). API request/response schemas preserve ergonomic `entity_type` + `entity_id` fields mapped cleanly to/from those columns.
2. **Expanded `activity_type` (`log` added):** Adds `log` alongside `call`, `email`, `meeting`, and `demo` from `phase2-plan.md`.
3. **Expanded Granular Permissions & Optimistic Versioning:** Adds `crm:activities:update`, `crm:activities:delete`, `crm:notes:update`, `crm:tasks:read_all`, and `crm:tasks:assign` alongside the initial catalog in `phase2-plan.md` Section 4, and adds `version INTEGER NOT NULL DEFAULT 1` to `crm_activities`, `crm_tasks`, and `crm_notes` matching 2B's `crm_deals` `expected_version` pattern.

---

## 2. Data Model (Tenant-Safe Schema Standard)

All Sub-Phase 2C tables enforce:
- `tenant_id UUID NOT NULL` referencing `organizations(id) ON DELETE CASCADE`
- Composite `UNIQUE (tenant_id, id)` target constraint
- Tenant-bound composite foreign keys `FOREIGN KEY (tenant_id, <fk_col>) REFERENCES <parent>(tenant_id, id) ON DELETE RESTRICT`
- `ENABLE ROW LEVEL SECURITY` + `FORCE ROW LEVEL SECURITY` with fail-closed policy `USING (tenant_id = current_app_tenant_id()) WITH CHECK (tenant_id = current_app_tenant_id())`
- Explicit `GRANT SELECT, INSERT, UPDATE, DELETE ... TO app_runtime` in migration `20261211_0013` only (table owner remains `db_migrator`)
- `TimestampMixin`, `AuditUserMixin`, and `SoftDeleteMixin` (`deleted_at TIMESTAMPTZ NULL`)

### 2.1 Table Specifications *(New Migration `20261211_0013_crm_activities_tasks_notes`)*

#### A. `crm_activities`
| Column | Type & Nullability | Default / Rule | Notes |
| :--- | :--- | :--- | :--- |
| `id` | `UUID NOT NULL PK` | UUIDv4 | `UUIDPrimaryKeyMixin` |
| `tenant_id` | `UUID NOT NULL` | FK `organizations(id) ON DELETE CASCADE` | Indexed |
| `lead_id` | `UUID NULL` | Composite FK -> `crm_leads` | Parent option 1 |
| `account_id` | `UUID NULL` | Composite FK -> `crm_accounts` | Parent option 2 |
| `contact_id` | `UUID NULL` | Composite FK -> `crm_contacts` | Parent option 3 |
| `deal_id` | `UUID NULL` | Composite FK -> `crm_deals` | Parent option 4 |
| `actor_membership_id` | `UUID NULL` | Composite FK -> `organization_memberships` | Logging member |
| `activity_type` | `VARCHAR(24) NOT NULL` | `IN ('call','email','meeting','demo','log')` | Activity channel/category |
| `subject` | `VARCHAR(200) NOT NULL` | Trimmed non-empty | Concise activity title |
| `summary` | `TEXT NULL` | Max `10,000` chars | Detailed interaction notes |
| `outcome` | `VARCHAR(120) NULL` | `NULL` | e.g. `Connected`, `Voicemail`, `No Answer` |
| `occurred_at` | `TIMESTAMPTZ NOT NULL` | `now()` | Event time (used for timeline sorting) |
| `duration_minutes` | `INTEGER NULL` | `>= 0 AND <= 1440` | Optional duration in minutes |
| `version` | `INTEGER NOT NULL` | `1`, `version >= 1` | Optimistic concurrency token |
| `created_at`, `updated_at` | `TIMESTAMPTZ NOT NULL` | `now()` | `TimestampMixin` |
| `created_by`, `updated_by` | `UUID NULL` | Actor user ID | `AuditUserMixin` |
| `deleted_at` | `TIMESTAMPTZ NULL` | `NULL` | `SoftDeleteMixin` |

Constraints & Indexes:
- `pk_crm_activities` (`id`)
- `uq_crm_activities_tenant_id_id`: `UNIQUE (tenant_id, id)`
- Composite Foreign Keys (`tenant_id` bound, `ON DELETE RESTRICT`):
  - `fk_crm_activities_tenant_lead`: `(tenant_id, lead_id) -> crm_leads(tenant_id, id)`
  - `fk_crm_activities_tenant_account`: `(tenant_id, account_id) -> crm_accounts(tenant_id, id)`
  - `fk_crm_activities_tenant_contact`: `(tenant_id, contact_id) -> crm_contacts(tenant_id, id)`
  - `fk_crm_activities_tenant_deal`: `(tenant_id, deal_id) -> crm_deals(tenant_id, id)`
  - `fk_crm_activities_tenant_actor_membership`: `(tenant_id, actor_membership_id) -> organization_memberships(tenant_id, id)`
- Check Constraints:
  - `ck_crm_activities_single_parent`: `(CASE WHEN lead_id IS NOT NULL THEN 1 ELSE 0 END + CASE WHEN account_id IS NOT NULL THEN 1 ELSE 0 END + CASE WHEN contact_id IS NOT NULL THEN 1 ELSE 0 END + CASE WHEN deal_id IS NOT NULL THEN 1 ELSE 0 END) = 1`
  - `ck_crm_activities_type`: `activity_type IN ('call', 'email', 'meeting', 'demo', 'log')`
  - `ck_crm_activities_duration_range`: `duration_minutes IS NULL OR (duration_minutes >= 0 AND duration_minutes <= 1440)`
  - `ck_crm_activities_summary_len`: `summary IS NULL OR char_length(summary) <= 10000`
  - `ck_crm_activities_version_positive`: `version >= 1`
- Indexes (`tenant_id` first, partial `WHERE deleted_at IS NULL`):
  - `ix_crm_activities_tenant_id` on `(tenant_id)`
  - `ix_crm_activities_tenant_occurred` on `(tenant_id, occurred_at, created_at, id) WHERE deleted_at IS NULL`
  - `ix_crm_activities_tenant_lead` on `(tenant_id, lead_id, occurred_at) WHERE deleted_at IS NULL AND lead_id IS NOT NULL`
  - `ix_crm_activities_tenant_account` on `(tenant_id, account_id, occurred_at) WHERE deleted_at IS NULL AND account_id IS NOT NULL`
  - `ix_crm_activities_tenant_contact` on `(tenant_id, contact_id, occurred_at) WHERE deleted_at IS NULL AND contact_id IS NOT NULL`
  - `ix_crm_activities_tenant_deal` on `(tenant_id, deal_id, occurred_at) WHERE deleted_at IS NULL AND deal_id IS NOT NULL`
  - `ix_crm_activities_tenant_actor` on `(tenant_id, actor_membership_id) WHERE deleted_at IS NULL`

#### B. `crm_tasks`
| Column | Type & Nullability | Default / Rule | Notes |
| :--- | :--- | :--- | :--- |
| `id` | `UUID NOT NULL PK` | UUIDv4 | `UUIDPrimaryKeyMixin` |
| `tenant_id` | `UUID NOT NULL` | FK `organizations(id) ON DELETE CASCADE` | Indexed |
| `lead_id` | `UUID NULL` | Composite FK -> `crm_leads` | Optional parent 1 |
| `account_id` | `UUID NULL` | Composite FK -> `crm_accounts` | Optional parent 2 |
| `contact_id` | `UUID NULL` | Composite FK -> `crm_contacts` | Optional parent 3 |
| `deal_id` | `UUID NULL` | Composite FK -> `crm_deals` | Optional parent 4 |
| `assigned_to_membership_id` | `UUID NULL` | Composite FK -> `organization_memberships` | Task assignee (`NULL` when unassigned/deactivated) |
| `created_by_membership_id` | `UUID NULL` | Composite FK -> `organization_memberships` | Task creator membership |
| `completed_by_membership_id` | `UUID NULL` | Composite FK -> `organization_memberships` | Set on completion, cleared on reopen |
| `title` | `VARCHAR(200) NOT NULL` | Trimmed non-empty | Task headline |
| `description` | `TEXT NULL` | Max `10,000` chars | Execution details |
| `status` | `VARCHAR(24) NOT NULL` | `'open'` | `open`, `in_progress`, `completed`, `cancelled` |
| `priority` | `VARCHAR(16) NOT NULL` | `'medium'` | `low`, `medium`, `high`, `urgent` |
| `due_at` | `TIMESTAMPTZ NULL` | `NULL` | Used for dynamic overdue calculation |
| `completed_at` | `TIMESTAMPTZ NULL` | `NULL` | Non-null iff `status = 'completed'` |
| `version` | `INTEGER NOT NULL` | `1`, `version >= 1` | Optimistic concurrency token |
| `created_at`, `updated_at` | `TIMESTAMPTZ NOT NULL` | `now()` | `TimestampMixin` |
| `created_by`, `updated_by` | `UUID NULL` | Actor user ID | `AuditUserMixin` |
| `deleted_at` | `TIMESTAMPTZ NULL` | `NULL` | `SoftDeleteMixin` |

Constraints & Indexes:
- `pk_crm_tasks` (`id`)
- `uq_crm_tasks_tenant_id_id`: `UNIQUE (tenant_id, id)`
- Composite Foreign Keys (`tenant_id` bound, `ON DELETE RESTRICT`):
  - `fk_crm_tasks_tenant_lead`: `(tenant_id, lead_id) -> crm_leads(tenant_id, id)`
  - `fk_crm_tasks_tenant_account`: `(tenant_id, account_id) -> crm_accounts(tenant_id, id)`
  - `fk_crm_tasks_tenant_contact`: `(tenant_id, contact_id) -> crm_contacts(tenant_id, id)`
  - `fk_crm_tasks_tenant_deal`: `(tenant_id, deal_id) -> crm_deals(tenant_id, id)`
  - `fk_crm_tasks_tenant_assignee`: `(tenant_id, assigned_to_membership_id) -> organization_memberships(tenant_id, id)`
  - `fk_crm_tasks_tenant_creator`: `(tenant_id, created_by_membership_id) -> organization_memberships(tenant_id, id)`
  - `fk_crm_tasks_tenant_completer`: `(tenant_id, completed_by_membership_id) -> organization_memberships(tenant_id, id)`
- Check Constraints:
  - `ck_crm_tasks_max_one_parent`: `(CASE WHEN lead_id IS NOT NULL THEN 1 ELSE 0 END + CASE WHEN account_id IS NOT NULL THEN 1 ELSE 0 END + CASE WHEN contact_id IS NOT NULL THEN 1 ELSE 0 END + CASE WHEN deal_id IS NOT NULL THEN 1 ELSE 0 END) <= 1`
  - `ck_crm_tasks_status`: `status IN ('open', 'in_progress', 'completed', 'cancelled')`
  - `ck_crm_tasks_priority`: `priority IN ('low', 'medium', 'high', 'urgent')`
  - `ck_crm_tasks_completed_consistency`: `(status = 'completed' AND completed_at IS NOT NULL) OR (status <> 'completed' AND completed_at IS NULL)`
  - `ck_crm_tasks_description_len`: `description IS NULL OR char_length(description) <= 10000`
  - `ck_crm_tasks_version_positive`: `version >= 1`
- Indexes (`tenant_id` first, partial `WHERE deleted_at IS NULL`):
  - `ix_crm_tasks_tenant_id` on `(tenant_id)`
  - `ix_crm_tasks_tenant_assignee_status_due` on `(tenant_id, assigned_to_membership_id, status, due_at) WHERE deleted_at IS NULL`
  - `ix_crm_tasks_tenant_status_due` on `(tenant_id, status, due_at) WHERE deleted_at IS NULL`
  - `ix_crm_tasks_tenant_lead` on `(tenant_id, lead_id, created_at) WHERE deleted_at IS NULL AND lead_id IS NOT NULL`
  - `ix_crm_tasks_tenant_account` on `(tenant_id, account_id, created_at) WHERE deleted_at IS NULL AND account_id IS NOT NULL`
  - `ix_crm_tasks_tenant_contact` on `(tenant_id, contact_id, created_at) WHERE deleted_at IS NULL AND contact_id IS NOT NULL`
  - `ix_crm_tasks_tenant_deal` on `(tenant_id, deal_id, created_at) WHERE deleted_at IS NULL AND deal_id IS NOT NULL`

#### C. `crm_notes`
| Column | Type & Nullability | Default / Rule | Notes |
| :--- | :--- | :--- | :--- |
| `id` | `UUID NOT NULL PK` | UUIDv4 | `UUIDPrimaryKeyMixin` |
| `tenant_id` | `UUID NOT NULL` | FK `organizations(id) ON DELETE CASCADE` | Indexed |
| `lead_id` | `UUID NULL` | Composite FK -> `crm_leads` | Parent option 1 |
| `account_id` | `UUID NULL` | Composite FK -> `crm_accounts` | Parent option 2 |
| `contact_id` | `UUID NULL` | Composite FK -> `crm_contacts` | Parent option 3 |
| `deal_id` | `UUID NULL` | Composite FK -> `crm_deals` | Parent option 4 |
| `author_membership_id` | `UUID NULL` | Composite FK -> `organization_memberships` | Author member |
| `body` | `TEXT NOT NULL` | Trimmed, length `1..10000` | Plain text note content |
| `version` | `INTEGER NOT NULL` | `1`, `version >= 1` | Optimistic concurrency token |
| `created_at`, `updated_at` | `TIMESTAMPTZ NOT NULL` | `now()` | `TimestampMixin` |
| `created_by`, `updated_by` | `UUID NULL` | Actor user ID | `AuditUserMixin` |
| `deleted_at` | `TIMESTAMPTZ NULL` | `NULL` | `SoftDeleteMixin` |

Constraints & Indexes:
- `pk_crm_notes` (`id`)
- `uq_crm_notes_tenant_id_id`: `UNIQUE (tenant_id, id)`
- Composite Foreign Keys (`tenant_id` bound, `ON DELETE RESTRICT`):
  - `fk_crm_notes_tenant_lead`: `(tenant_id, lead_id) -> crm_leads(tenant_id, id)`
  - `fk_crm_notes_tenant_account`: `(tenant_id, account_id) -> crm_accounts(tenant_id, id)`
  - `fk_crm_notes_tenant_contact`: `(tenant_id, contact_id) -> crm_contacts(tenant_id, id)`
  - `fk_crm_notes_tenant_deal`: `(tenant_id, deal_id) -> crm_deals(tenant_id, id)`
  - `fk_crm_notes_tenant_author`: `(tenant_id, author_membership_id) -> organization_memberships(tenant_id, id)`
- Check Constraints:
  - `ck_crm_notes_single_parent`: `(CASE WHEN lead_id IS NOT NULL THEN 1 ELSE 0 END + CASE WHEN account_id IS NOT NULL THEN 1 ELSE 0 END + CASE WHEN contact_id IS NOT NULL THEN 1 ELSE 0 END + CASE WHEN deal_id IS NOT NULL THEN 1 ELSE 0 END) = 1`
  - `ck_crm_notes_body_len`: `char_length(body) >= 1 AND char_length(body) <= 10000`
  - `ck_crm_notes_version_positive`: `version >= 1`
- Indexes (`tenant_id` first, partial `WHERE deleted_at IS NULL`):
  - `ix_crm_notes_tenant_id` on `(tenant_id)`
  - `ix_crm_notes_tenant_lead` on `(tenant_id, lead_id, created_at) WHERE deleted_at IS NULL AND lead_id IS NOT NULL`
  - `ix_crm_notes_tenant_account` on `(tenant_id, account_id, created_at) WHERE deleted_at IS NULL AND account_id IS NOT NULL`
  - `ix_crm_notes_tenant_contact` on `(tenant_id, contact_id, created_at) WHERE deleted_at IS NULL AND contact_id IS NOT NULL`
  - `ix_crm_notes_tenant_deal` on `(tenant_id, deal_id, created_at) WHERE deleted_at IS NULL AND deal_id IS NOT NULL`
  - `ix_crm_notes_tenant_author` on `(tenant_id, author_membership_id) WHERE deleted_at IS NULL`

### 2.2 Mermaid ER Diagram (Sub-Phase 2C Scope)

```mermaid
erDiagram
    organizations ||--o{ crm_activities : owns
    organizations ||--o{ crm_tasks : owns
    organizations ||--o{ crm_notes : owns
    organization_memberships ||--o{ crm_activities : logs_via_actor
    organization_memberships ||--o{ crm_tasks : assigned_to
    organization_memberships ||--o{ crm_tasks : created_or_completed_by
    organization_memberships ||--o{ crm_notes : authored_by

    crm_leads ||--o{ crm_activities : logs_activity
    crm_accounts ||--o{ crm_activities : logs_activity
    crm_contacts ||--o{ crm_activities : logs_activity
    crm_deals ||--o{ crm_activities : logs_activity

    crm_leads ||--o{ crm_tasks : links_task
    crm_accounts ||--o{ crm_tasks : links_task
    crm_contacts ||--o{ crm_tasks : links_task
    crm_deals ||--o{ crm_tasks : links_task

    crm_leads ||--o{ crm_notes : attaches_note
    crm_accounts ||--o{ crm_notes : attaches_note
    crm_contacts ||--o{ crm_notes : attaches_note
    crm_deals ||--o{ crm_notes : attaches_note
```

---

## 3. Permissions, Role Mapping & Existing-Org Backfill

### 3.1 Sub-Phase 2C Permission Catalog (`CRM_2C_PERMISSIONS`)
Added to [rbac/catalog.py](file:///C:/Business-Suite/backend/app/modules/rbac/catalog.py) using canonical `<module>:<resource>:<action>` colon notation:
- `crm:activities:read` — View CRM activity logs on visible records.
- `crm:activities:create` — Log new CRM activities on visible records.
- `crm:activities:update` — Update own (or visible for managers) CRM activity entries.
- `crm:activities:delete` — Soft-delete own (or visible for managers) CRM activity entries.
- `crm:tasks:read` — View assigned/created CRM tasks whose parent record (if linked) is visible.
- `crm:tasks:read_all` — View all tenant CRM tasks across assignees (still constrained by parent visibility if caller lacks parent `read_all`).
- `crm:tasks:create` — Create CRM tasks.
- `crm:tasks:update` — Update, start, complete, and reopen accessible CRM tasks.
- `crm:tasks:delete` — Soft-delete accessible CRM tasks.
- `crm:tasks:assign` — Assign or reassign CRM tasks to another active tenant member.
- `crm:notes:read` — View CRM notes on visible records.
- `crm:notes:create` — Add CRM notes on visible records.
- `crm:notes:update` — Edit own (or visible for managers) CRM notes.
- `crm:notes:delete` — Soft-delete own (or visible for managers) CRM notes.

### 3.2 Default Role Mapping
| Permission | Org Admin | Sales Manager | Sales Rep | Read-Only |
| :--- | :---: | :---: | :---: | :---: |
| `crm:activities:read` | Yes | Yes | Yes | Yes |
| `crm:activities:create` | Yes | Yes | Yes | — |
| `crm:activities:update` | Yes | Yes | Yes | — |
| `crm:activities:delete` | Yes | Yes | — | — |
| `crm:tasks:read` | Yes | Yes | Yes | Yes |
| `crm:tasks:read_all` | Yes | Yes | — | Yes |
| `crm:tasks:create` | Yes | Yes | Yes | — |
| `crm:tasks:update` | Yes | Yes | Yes | — |
| `crm:tasks:delete` | Yes | Yes | — | — |
| `crm:tasks:assign` | Yes | Yes | — | — |
| `crm:notes:read` | Yes | Yes | Yes | Yes |
| `crm:notes:create` | Yes | Yes | Yes | — |
| `crm:notes:update` | Yes | Yes | Yes | — |
| `crm:notes:delete` | Yes | Yes | — | — |

### 3.3 New-Org Seeding & Existing-Org Backfill
- **New Organizations:** `ALL_PERMISSIONS`, `ORG_ADMIN_PERMISSION_CODES`, `SALES_MANAGER_PERMISSION_CODES`, `SALES_REP_PERMISSION_CODES`, and `READ_ONLY_PERMISSION_CODES` in [rbac/catalog.py](file:///C:/Business-Suite/backend/app/modules/rbac/catalog.py) include `CRM_2C_PERMISSIONS` so every newly provisioned organization receives 2C role grants automatically via `bootstrap_organization`.
- **Existing Organizations (`backend/app/scripts/backfill_crm_2c.py`):** Mirrors [backfill_crm_2b.py](file:///C:/Business-Suite/backend/app/scripts/backfill_crm_2b.py):
  - CLI supports `--tenant-id <ORG_UUID>` or `--all-orgs`.
  - `--all-orgs` uses `DiscoverySettings` (`POSTGRES_USER` + `POSTGRES_PASSWORD`) with `SET TRANSACTION READ ONLY` and `SET LOCAL row_security = off` to list active non-deleted `organizations.id`.
  - Step 1: Upsert global `ALL_PERMISSIONS` into `permissions` (`ON CONFLICT (code) DO NOTHING`).
  - Step 2: For each organization in its own transaction, call `await set_tenant_context(session, tid)` and execute `backfill_organization_rbac_2c(session, tenant_id=tid)` (delegating to `_sync_default_crm_roles` cleanly, safe to re-run repeatedly).

---

## 4. Record-Level Visibility & Hidden-Parent Non-Disclosure

> **Core Security Invariant:** A user who cannot read a parent CRM record (`crm_leads`, `crm_accounts`, `crm_contacts`, or `crm_deals`) must **never** read, search, count, create, modify, or delete any note, task, or activity attached to that record—and must receive zero indication that the parent or any child item exists.

### 4.1 Parent Visibility Inheritance Rule
Every 2C query and mutation resolves parent visibility strictly via [visibility.py](file:///C:/Business-Suite/backend/app/modules/crm/visibility.py) (`apply_crm_visibility_filter`). When a 2C record links to a parent CRM record, the caller must hold the parent record's read permission (`crm:<entity>:read` or `crm:<entity>:read_all`), the parent must not be soft-deleted (`deleted_at IS NULL`), and the parent row must pass the SQL ownership predicate:
- **Lead parent (`lead_id IS NOT NULL`):** `apply_crm_visibility_filter(..., CrmLead, principal, read_all_permission="crm:leads:read_all", allow_unassigned=True)` (`crm:leads:read` or `crm:leads:read_all` required). Note: for **writes** (`POST` notes/activities/tasks) on an unassigned lead, callers without `crm:leads:read_all` must claim the lead first (`409 Conflict`).
- **Account parent (`account_id IS NOT NULL`):** `apply_crm_visibility_filter(..., CrmAccount, principal, read_all_permission="crm:accounts:read_all")` (`crm:accounts:read` or `crm:accounts:read_all` required).
- **Contact parent (`contact_id IS NOT NULL`):** `apply_crm_visibility_filter(..., CrmContact, principal, read_all_permission="crm:contacts:read_all")` (`crm:contacts:read` or `crm:contacts:read_all` required).
- **Deal parent (`deal_id IS NOT NULL`):** `apply_crm_visibility_filter(..., CrmDeal, principal, read_all_permission="crm:deals:read_all")` (`crm:deals:read` or `crm:deals:read_all` required).
- **Ghost Tasks After Parent Reassignment (Accepted Trade-Off):** If a parent lead, account, contact, or deal changes owner after a linked task was assigned to another Sales Rep, that rep immediately loses visibility to the linked parent and therefore to the task (despite `assigned_to_membership_id` remaining set), preserving strict hidden-parent non-disclosure until a manager/admin reassigns or detaches the task.

### 4.2 Exact SQL Visibility Rules for Each 2C Table
Define a dedicated SQLAlchemy visibility predicate helper in `visibility.py` (or `crm/activity_service.py` calling `apply_crm_visibility_filter`) applied to **all** get, list, search, timeline, update, state-change, and delete queries:

1. **Activities (`crm_activities`) & Notes (`crm_notes`):**
   - Must match an active, non-deleted parent that passes parent ownership visibility:
     - Either `lead_id IS NOT NULL` and `EXISTS (SELECT 1 FROM crm_leads WHERE tenant_id = child.tenant_id AND id = child.lead_id AND deleted_at IS NULL AND <lead_visibility_predicate>)` (only when `crm:leads:read` or `crm:leads:read_all` is in `principal.permissions`; false otherwise),
     - OR `account_id IS NOT NULL` and visible in `crm_accounts` (`crm:accounts:read` / `crm:accounts:read_all`),
     - OR `contact_id IS NOT NULL` and visible in `crm_contacts` (`crm:contacts:read` / `crm:contacts:read_all`),
     - OR `deal_id IS NOT NULL` and visible in `crm_deals` (`crm:deals:read` / `crm:deals:read_all`).
   - Result: If Rep B lacks visibility to Rep A's Deal (or lacks `crm:deals:read`), Rep B sees **0** activities/notes for that deal in every list/timeline endpoint and gets **`404 Not Found`** on direct `/crm/activities/{id}`, `/crm/notes/{id}`, or parent-filtered queries.

2. **Tasks (`crm_tasks`):**
   - **Rule Part A (Parent Gate):** If ANY of `(lead_id, account_id, contact_id, deal_id)` is non-null, that parent MUST exist, be non-deleted (`deleted_at IS NULL`), AND pass the caller's parent visibility predicate above. If the caller cannot see the parent, the task is completely invisible—**even if `assigned_to_membership_id == principal.membership_id`** or `crm:tasks:read_all` is held!
   - **Rule Part B (Task-Level Scope when `crm:tasks:read_all` is absent):**
     - Caller must additionally satisfy: `assigned_to_membership_id == principal.membership_id OR created_by_membership_id == principal.membership_id`.
   - **Standalone Tasks (`lead_id`, `account_id`, `contact_id`, `deal_id` all `NULL`):** Visible to everyone holding `crm:tasks:read_all`; otherwise visible only to `assigned_to_membership_id == principal.membership_id OR created_by_membership_id == principal.membership_id`.

3. **Non-Disclosure Contract Across Endpoints:**
   - Creating (`POST`) / reading (`GET`) / updating (`PATCH`) / deleting (`DELETE`) any activity, note, or task targeting a non-existent, soft-deleted, cross-tenant, or Rep-A-owned hidden parent MUST return **`404 Not Found`** with the identical error string (e.g., `"Target CRM record not found."` or `"{Resource} not found."`), **never `403 Forbidden`** and never revealing parent title, owner, or child count.
   - `GET /crm/activities`, `GET /crm/notes`, `GET /crm/tasks`, and `GET /crm/timeline`:
     - When `entity_type` + `entity_id` query parameters are supplied, resolve parent visibility first (`404` if missing/hidden).
     - When querying tenant-wide (`GET /crm/tasks` without `entity_id`, or `GET /crm/activities` / `GET /crm/notes`), evaluate the SQL visibility `WHERE` clause directly in both the `COUNT(*)` query and row fetch query so `meta.total` never reflects hidden-parent records.

---

## 5. API Design, Validation, Optimistic Versioning & Audit Events

### 5.1 Request & Response Schemas & Conventions
- All POST, PATCH, and action request models subclass `Crm2CRequest(BaseSchema)` declaring `model_config = ConfigDict(extra="forbid")` (matching `Crm2BRequest` in [schemas.py](file:///C:/Business-Suite/backend/app/modules/crm/schemas.py#L244-L246)).
- Parent linking on creation uses `(entity_type: Literal["lead", "account", "contact", "deal"], entity_id: UUID)` (both required on `ActivityCreate` and `NoteCreate`; both optional-together on `TaskCreate` via `@model_validator` rejecting half-populated parent pairs with `422`).
- **Parent Immutability After Creation:** Once created, the parent association (`lead_id`/`account_id`/`contact_id`/`deal_id`) is immutable (`PATCH` schemas omit parent fields and `extra="forbid"` rejects them).
- **Embedded Parent Summary on Read DTOs:** `ActivityRead`, `TaskRead`, and `NoteRead` embed `parent: CrmParentSummaryRead | None` (`{ "type": "lead"|"account"|"contact"|"deal", "id": UUID, "label": str }`, `None` for standalone tasks). Labels are populated strictly from the caller-visible parent record (`first_name + last_name` for leads/contacts, `name` for accounts, `title` for deals).
- **Datetime & Search Query Hygiene:**
  - All incoming datetimes (`occurred_at`, `due_at`) must be timezone-aware (`tzinfo is not None` and `utcoffset() is not None`; naive timestamps are rejected with `422`). `occurred_at` must not be more than `5` minutes in the future (`occurred_at <= now(UTC) + timedelta(minutes=5)`).
  - Query string `q` is bounded (`max_length=200`) and SQL `LIKE` wildcards (`\`, `%`, `_`) are escaped before `ILIKE ... ESCAPE '\\'`.
  - Invalid `kinds` (e.g. `?kinds=unknown`), `sort_by`, or `entity_type` query parameters fail strictly with `422 Unprocessable Entity`.
- Every `PATCH` schema (`ActivityUpdate`, `TaskUpdate`, `NoteUpdate`):
  - Uses `payload.model_fields_set` via `apply_patch_fields` (`common.py`) so explicitly sent `null` clears nullable fields (`summary`, `outcome`, `duration_minutes`, `description`, `due_at`, `assigned_to_membership_id`), while omitted fields remain unchanged.
  - Uses `_reject_explicit_null` validator on non-nullable fields (`subject`, `activity_type`, `occurred_at`, `body`, `title`, `priority`, `status`, `expected_version`).
  - **Requires `expected_version: int = Field(ge=1)`** on `PATCH`, `/complete`, and `/reopen`. A mismatched version returns `409 Conflict`. `DELETE` and bulk reassignment have no version precondition by design.
- Pagination bounds aligned with [crm/router.py](file:///C:/Business-Suite/backend/app/modules/crm/router.py) & CRM services:
  - `limit: int = Query(default=50, ge=1, le=100)` (`default=25, ge=1, le=100` for `/crm/timeline`)
  - `offset: int = Query(default=0, ge=0, le=2**63 - 1)`
  - Returns standard `PaginatedResponse[T]` (`items`, `meta: PaginatedMeta`).
- `Idempotency-Key` header:
  - **Optional** on `POST /crm/activities`, `POST /crm/tasks`, and `POST /crm/notes` (matching `POST /crm/deals` in 2B). UI forms always send `Idempotency-Key: crypto.randomUUID()` per submit action.
  - Scopes: `crm.activity.create`, `crm.task.create`, `crm.note.create` backed by `idempotency_keys` (`FORCE RLS`, `24h` TTL, hourly Celery cleanup). Same key and same payload replays `201`. A different payload returns `422`, and an in-flight request returns `409`. Before returning a stored response, check current parent visibility. An inaccessible parent returns the standard `404` without cached content. A standalone task has no parent to check. Omitting a task assignee and sending explicit null are different payloads.

### 5.2 Endpoint Catalog (`/api/v1/crm/...`)

| Method & Path | Permission | Purpose / Key Behavior |
| :--- | :--- | :--- |
| `GET /activities` | `crm:activities:read` | List visible activities (`entity_type`, `entity_id`, `activity_type`, `actor_membership_id`, `q`, `date_from`, `date_to`, `limit`, `offset`); `404` if `entity_id` hidden |
| `POST /activities` | `crm:activities:create` | Create activity (`Idempotency-Key` optional); verifies visible non-deleted parent (`404` if hidden); sets `actor_membership_id = principal.membership_id`, `version = 1` |
| `GET /activities/{activity_id}` | `crm:activities:read` | Fetch single activity (`404` if hidden parent or deleted) |
| `PATCH /activities/{activity_id}` | `crm:activities:update` | Update `activity_type`/`subject`/`summary`/`outcome`/`occurred_at`/`duration_minutes` (`expected_version` required -> `409` on mismatch; author-only unless caller has parent `read_all`) |
| `DELETE /activities/{activity_id}` | `crm:activities:delete` | Soft-delete (`deleted_at = now()`; author or manager with parent visibility) |
| `GET /tasks` | `crm:tasks:read` (+ `read_all`) | List visible tasks (`entity_type`, `entity_id`, `status`, `priority`, `assigned_to_membership_id`, `unassigned`, `overdue`, `due_before`, `q`, `sort_by=due_at\|created_at\|priority`, `sort_dir`, `limit`, `offset`); `404` if `entity_id` hidden |
| `POST /tasks` | `crm:tasks:create` (+ `crm:tasks:assign` if assigning to non-self) | Create task (`Idempotency-Key` optional); validates visible parent (if supplied), active assignee (`_validate_active_membership`), and assignee parent visibility (`400` generic if unable to view parent); computes `is_overdue` |
| `GET /tasks/{task_id}` | `crm:tasks:read` | Fetch single task (`404` if parent hidden or outside task visibility) |
| `PATCH /tasks/{task_id}` | `crm:tasks:update` (+ `crm:tasks:assign` if changing `assigned_to_membership_id`) | Update title/description/priority/due_at/assignee or `status` (`open`, `in_progress`, `cancelled` ONLY; cannot set `status='completed'` or modify a `completed`/`cancelled` task via `PATCH` -> `400`/`409`), `expected_version` required |
| `POST /tasks/{task_id}/complete` | `crm:tasks:update` | Requires `expected_version`; sets `status='completed'`, `completed_at=now()`, `completed_by_membership_id=principal.membership_id`, `version += 1` (`409` if already `completed`/`cancelled` or stale version) |
| `POST /tasks/{task_id}/reopen` | `crm:tasks:update` | Requires `expected_version`; transitions `completed` or `cancelled` back to `open`, clears `completed_at = NULL`, `completed_by_membership_id = NULL`, `version += 1` (`409` if already `open`/`in_progress`) |
| `DELETE /tasks/{task_id}` | `crm:tasks:delete` | Soft-delete task (`deleted_at = now()`) |
| `GET /notes` | `crm:notes:read` | List visible notes (`entity_type`, `entity_id`, `author_membership_id`, `q`, `limit`, `offset`); `404` if `entity_id` hidden |
| `POST /notes` | `crm:notes:create` | Create note on visible parent (`Idempotency-Key` optional); converted leads still allow notes; sets `author_membership_id = principal.membership_id`, `version = 1` |
| `GET /notes/{note_id}` | `crm:notes:read` | Fetch single note (`404` if hidden parent or deleted) |
| `PATCH /notes/{note_id}` | `crm:notes:update` | Edit `body` (`expected_version` required; author-only unless manager/admin with parent `read_all`) |
| `DELETE /notes/{note_id}` | `crm:notes:delete` | Soft-delete note (`deleted_at = now()`; author-only unless manager/admin with parent `read_all`) |
| `GET /timeline` | `crm:activities:read` or `crm:notes:read` or `crm:tasks:read` | Combined chronological timeline for visible `entity_type` + `entity_id` (`kinds` validated -> `422` if invalid, intersected with caller read permissions, `limit=25, le=100`, `offset`) |
| `GET /owners` | Existing + `crm:tasks:read_all`, `crm:tasks:assign` | Active tenant members `{ id, display_name }` for task assignee filters and selectors |
| `POST /ownership/reassign` | `crm:tasks:assign` (when `entity_type == "task"`) | Extended Section C bulk reassignment for open/in-progress `crm_tasks` (`assigned_to_membership_id` update + `version += 1`) |

### 5.3 Audit Events (`AUDIT-01` Sanitized)
All audit writes pass through `_bounded_metadata_dict` / `sanitize_metadata` in [audit/service.py](file:///C:/Business-Suite/backend/app/modules/audit/service.py):
- `crm.activity.created`, `crm.activity.updated`, `crm.activity.deleted` (`metadata`: `entity_type`, `entity_id`, `activity_type`, `changed_fields`; **never** raw long summary text)
- `crm.task.created`, `crm.task.updated`, `crm.task.completed`, `crm.task.reopened`, `crm.task.assigned`, `crm.task.deleted`, `crm.task.auto_cancelled` (`metadata`: `entity_type`, `entity_id`, `status`, `priority`, `assigned_to_membership_id`, `changed_fields`; **never** raw `description` text)
- `crm.note.created`, `crm.note.updated`, `crm.note.deleted` (`metadata`: `entity_type`, `entity_id`, `body_length`; **never** raw note `body` text)
- Updated existing event: `crm.ownership.unassigned_on_member_deactivation` adds `"tasks": <count>` alongside `"leads"`, `"accounts"`, `"contacts"`, `"deals"`, and `crm.ownership.bulk_reassigned` supports `entity_type="task"`.

---

## 6. Combined Activity Timeline (`GET /api/v1/crm/timeline`)

1. **Parent Validation First:**
   - Caller must supply `entity_type` (`lead|account|contact|deal`) and `entity_id` (`UUID`).
   - Caller must hold permission to read that parent type (`crm:<entity>:read` or `:read_all`) AND the parent record must pass `apply_crm_visibility_filter` (`deleted_at IS NULL`). Otherwise, immediately raise **`404 Not Found`**.
2. **Permission-Filtered Kind Merging:**
   - Requested `kinds` (comma-separated subset of `activity,note,task`, defaulting to all three) is intersected with the caller's actual read permissions (`crm:activities:read`, `crm:notes:read`, `crm:tasks:read`). If caller holds parent permission and any requested kind is permitted, execute query; if caller holds zero read permissions for 2C kinds, dependency fails `403 Forbidden`.
   - For the `task` branch inside `/timeline`, still apply task-level visibility (`crm:tasks:read_all` vs `assigned_to_membership_id == caller OR created_by_membership_id == caller`).
3. **Deterministic SQL `UNION ALL` Ordering & Pagination:**
   - Compute canonical `event_at` per row:
     - `crm_activities`: `occurred_at`
     - `crm_notes`: `created_at`
     - `crm_tasks`: `COALESCE(completed_at, created_at)`
   - Build a unified SQL subquery via `UNION ALL` projecting strictly `(kind, item_id, event_at, created_at)`:
     - Ordered deterministically by `ORDER BY event_at DESC, created_at DESC, item_id DESC`.
     - Execute `SELECT COUNT(*)` over the `UNION ALL` subquery for `PaginatedMeta.total`.
     - Apply `LIMIT :limit OFFSET :offset` (`default=25`, `1 <= limit <= 100`, `offset >= 0`).
   - Hydrate page rows (at most `100` items) using up to 3 batched `SELECT ... WHERE tenant_id = :tid AND id IN (...)` queries keyed by `(kind, id)`, preserving the exact SQL order, returning `TimelineEntryRead(kind=..., event_at=..., activity=..., note=..., task=...)`.

---

## 7. Task Lifecycle Rules

### 7.1 Overdue Calculation
- **Dynamic Computation (Zero Stale Flags):** `is_overdue: bool` is computed cleanly on `TaskRead` and SQL filter `?overdue=true`:
  - `is_overdue == True` **iff** `task.status in ("open", "in_progress")` AND `task.due_at is not None` AND `task.due_at < now_utc()`.
  - `completed` and `cancelled` tasks always evaluate `is_overdue = False`, regardless of `due_at`.

### 7.2 Status Transitions & Optimistic Concurrency
- **Open / In Progress (`open` <-> `in_progress`):** Via `PATCH /crm/tasks/{id}` with `expected_version`.
- **Completion (`POST /crm/tasks/{id}/complete`):** Allowed only from `open` or `in_progress`. Requires `expected_version`, locks task `FOR UPDATE`, sets `status = 'completed'`, `completed_at = now()`, `completed_by_membership_id = principal.membership_id`, increments `version += 1`, emits `crm.task.completed`. Calling `/complete` on an already `completed` or `cancelled` task returns `409 Conflict`.
- **Reopen (`POST /crm/tasks/{id}/reopen`):** Allowed from `completed` or `cancelled`. Requires `expected_version`, sets `status = 'open'`, `completed_at = NULL`, `completed_by_membership_id = NULL`, increments `version += 1`, emits `crm.task.reopened`.
- **Cancellation:** Via `PATCH /crm/tasks/{id}` setting `status = 'cancelled'` with `expected_version` (`completed_at` stays `NULL` per `ck_crm_tasks_completed_consistency`).

### 7.3 Task Reassignment & Member Deactivation
- **Single-Task Reassignment:** Setting `assigned_to_membership_id` to a different member (on create or `PATCH`) requires `crm:tasks:assign`, validates active tenant membership via `_validate_active_membership`, verifies parent visibility for assignee (see Open Decision 3), increments `version`, and emits `crm.task.assigned`.
- **Clearing Assignee:** Sending `assigned_to_membership_id: null` in `PATCH` clears assignee via `model_fields_set` (requires `crm:tasks:assign` or creator/manager scope).
- **Bulk Reassignment:** `POST /api/v1/crm/ownership/reassign` supports `entity_type="task"`, requires `crm:tasks:assign`, validates target active member, locks rows `ORDER BY id ASC FOR UPDATE`, sets `assigned_to_membership_id`, increments `version += 1`, emits `crm.ownership.bulk_reassigned`. Every requested ID must exist in the caller's tenant and pass record visibility, including parent and task-level scope for tasks. A hidden, unknown, foreign-tenant or soft-deleted ID returns the same `404` before any row changes. Visible completed and cancelled tasks are skipped, as are visible converted leads.
- **Assignee Deactivation (Completes Section C):** Extending `unassign_crm_records_for_membership` in [crm/service.py](file:///C:/Business-Suite/backend/app/modules/crm/service.py#L1795-L1870) inside the same transaction as `PATCH /memberships/{id}`:
  ```sql
  UPDATE crm_tasks
     SET assigned_to_membership_id = NULL,
         updated_by = :actor_user_id,
         version = version + 1
   WHERE tenant_id = :tid
     AND assigned_to_membership_id = :target_membership_id
     AND deleted_at IS NULL
     AND status IN ('open', 'in_progress');
  ```
  Completed and cancelled tasks retain historical `assigned_to_membership_id`; open/in-progress tasks become unassigned for Sales Manager triage, and `"tasks": count` is recorded in `crm.ownership.unassigned_on_member_deactivation`.

---

## 8. Frontend Plan (R1 Design System & Components)

Uses existing tokens ([tokens.css](file:///C:/Business-Suite/frontend/styles/tokens.css), [design-system.md](../design/design-system.md)), `AppShell`, `PageHeader`, `Breadcrumbs`, `FilterToolbar`, `DataTable`, `Pagination`, `Badge`, `Card`, `Modal`, `ConfirmDialog`, `Toast`, `EmptyState`, `Skeleton`, `ErrorState`, `Input`, `Select`, `DateInput`, `SearchField`, and `hasPermission`. Zero new UI dependencies.

### 8.1 Navigation & Query Architecture
- **Sidebar (`AppShell` CRM section):** Add `"Tasks"` -> `/crm/tasks` gated by `crm:tasks:read`.
- **Services (`frontend/services/crm.ts`) & Hooks (`frontend/hooks/use-crm.ts`):**
  - Typed DTOs & API functions for `/crm/activities`, `/crm/tasks` (incl. `/complete`, `/reopen`), `/crm/notes`, `/crm/timeline`.
  - Tenant-prefixed TanStack Query keys: `["crm", orgId, "tasks", params]`, `["crm", orgId, "timeline", entityType, entityId, params]`, cleared automatically on org switch (`queryClient.clear()`).
  - Send `Idempotency-Key: crypto.randomUUID()` on `createActivity`, `createTask`, `createNote` mutations (generating one key per submit intent).

### 8.2 Screens & Shared Components
1. **Tasks Workspace (`/crm/tasks`):**
   - `CrmRouteGuard` (`crm:tasks:read`), `Breadcrumbs` (`Overview -> Tasks`), `PageHeader` (`+ New Task` primary button gated by `crm:tasks:create`).
   - `FilterToolbar`: search `q`, status (`open`, `in_progress`, `completed`, `cancelled`), priority (`low`, `medium`, `high`, `urgent`), overdue toggle (`overdue=true`), assignee selector (`GET /crm/owners`), unassigned filter (`crm:tasks:read_all`), `Clear`.
   - `DataTable` (`Pagination` footer): `Task` (title + parent badge/link to Lead/Account/Contact/Deal), `Priority` `Badge` (`low`/`medium`/`high`/`urgent`), `Status` `Badge` + `Overdue` danger `Badge` when `is_overdue`, `Due` timestamp (`tabular-nums`), `Assignee`, quick actions (`Complete` / `Reopen` via `expected_version`, `Edit` `Modal`, `Delete` via `ConfirmDialog` gated by `crm:tasks:update` / `crm:tasks:delete`).
   - States: `Skeleton` rows on initial load, `EmptyState` (differentiating filtered empty vs zero tasks), `ErrorState` with `Retry`, and `409 Conflict` reload banner/prompt when `expected_version` is stale.
2. **Embedded `<RecordTimelinePanel entityType entityId />` on CRM Detail Pages:**
   - Mounted cleanly on `/crm/leads/[id]`, `/crm/contacts/[id]`, `/crm/accounts/[id]`, and `/crm/deals/[id]`.
   - Filter `SegmentedControl` (`All | Activities | Notes | Tasks`) + action buttons (`+ Log Activity`, `+ Add Note`, `+ New Task`, each strictly hidden unless the user holds the corresponding `:create` permission).
   - Quick-create `Modal` / inline composer per type (using `DateInput` / datetime input, `Select` for `activity_type` & `priority`, textarea for `summary`/`body`).
   - Timeline cards showing kind icon + `Badge`, subject/body/status, author/actor attribution, relative + formatted timestamp, edit/complete/reopen controls (`version`-checked), and `ConfirmDialog` delete confirmation + `Toast` notifications.
   - Converted lead state: core lead form stays read-only, while `<RecordTimelinePanel />` supports reading timeline and adding notes (`crm:notes:create`).

---

## 9. Verification & Test Plan

| Layer | Mandatory Test Coverage |
| :--- | :--- |
| **Backend Unit & API (SQLite/FastAPI)** | `Crm2CRequest` `extra="forbid"` rejection; `PATCH` `model_fields_set` explicit `null` clearing & `_reject_explicit_null` on required fields; single/max-one parent checks; `Idempotency-Key` replay (`201`), mismatch (`422`), in-flight (`409`); `expected_version` `409` on activity/note/task edits, `/complete`, `/reopen`; dynamic `is_overdue` + `?overdue=true` filtering; `POST /tasks/{id}/complete` & `/reopen` timestamp & state invariants; timeline `UNION ALL` ordering (`event_at DESC, created_at DESC, item_id DESC`), kind permission filtering, pagination; Sales Rep visibility matrix (`404` on hidden parent timeline/list/get/create/update/delete; Rep B's `GET /tasks` excludes tasks assigned to Rep A or linked to Rep A's hidden deals); `unassign_crm_records_for_membership` clearing `open`/`in_progress` tasks; `crm:activities:*`, `crm:tasks:*`, `crm:notes:*` RBAC matrix; `AUDIT-01` redaction |
| **Live PostgreSQL (`app_runtime`, `FORCE RLS`)** | Cross-tenant composite FK rejection for every parent FK (`lead_id`, `account_id`, `contact_id`, `deal_id`) and membership FK across `crm_activities`, `crm_tasks`, `crm_notes`; RLS fail-closed behavior (`0` rows without tenant context, `InsufficientPrivilege` on `SET LOCAL row_security = off`); concurrent double task update / complete race with same `expected_version` (exactly 1 succeeds, 1 returns `409`); live Rep A vs Rep B hidden-parent non-disclosure matrix; `backfill_crm_2c.py` idempotency (`--tenant-id` & `--all-orgs`); migration `20261211_0013` `upgrade -> downgrade -> upgrade` reversibility |
| **Frontend (Jest / RTL)** | `/crm/tasks` permission gating, loading `Skeleton`, empty state, `ErrorState` `Retry`, overdue `Badge`, filter toolbar, complete/reopen, `409` conflict reload banner, `ConfirmDialog` delete, `Idempotency-Key` header; `<RecordTimelinePanel />` rendering timeline tabs, quick-add Activity/Note/Task permissions, Read-Only & Sales Rep button gating, tenant-switch cache clearing |
| **Chromium QA (Light + Dark)** | Light (`1920`, `1440`, `1280`, `390` px) + Dark (`1280`, `390` px) contrast (`>= 4.5:1`), opaque cards & glass chrome, `0 px` horizontal overflow, `Sign Out` visible; live Admin + Sales Rep + Read-Only 2C workflows + full 21-step 2A/2B CRM regression |

---

## 10. Migration, Rollout & Backfill Plan (`20261211_0013_crm_activities_tasks_notes`)

1. **Migration Identifier:** `20261211_0013_crm_activities_tasks_notes` (`down_revision = "20261211_0012"`), executed strictly as **`db_migrator`**.
2. **Preflight Checks (`upgrade`):**
   - Assert composite `(tenant_id, id)` uniqueness holds across parent tables (`crm_leads`, `crm_accounts`, `crm_contacts`, `crm_deals`, `organization_memberships`).
   - Assert `crm_activities`, `crm_tasks`, `crm_notes` do not already exist unexpectedly.
3. **Global Seed & Table Creation (`upgrade`):**
   - Insert `CRM_2C_PERMISSIONS` into global `permissions` (`ON CONFLICT (code) DO NOTHING`). Zero tenant rows inserted in migration.
   - Create `crm_activities`, `crm_tasks`, `crm_notes` with composite FKs, CHECK constraints, and partial indexes.
   - For each table: `ENABLE ROW LEVEL SECURITY`, `FORCE ROW LEVEL SECURITY`, `<table_name>_tenant_isolation` policy, and `GRANT SELECT, INSERT, UPDATE, DELETE TO app_runtime`.
4. **Post-Migration Backfill & Rollout Sequence:**
   - Run `alembic upgrade head` as `db_migrator`.
   - Run `python -m app.scripts.backfill_crm_2c --all-orgs` (sets `set_tenant_context` per active org discovered read-only with `POSTGRES_USER`/`POSTGRES_PASSWORD`, or `--tenant-id <UUID>` per org) to grant `CRM_2C_PERMISSIONS` to existing tenant roles (`organization_admin`, `sales_manager`, `sales_rep`, `read_only`).
   - Verify `alembic upgrade 20261211_0013` -> `alembic downgrade 20261211_0012` -> `alembic upgrade 20261211_0013` cleanly in CI before shipping frontend 2C.

---

## 11. Risks & Finalized Decisions

### 11.1 Key Technical Risks
1. **Complex SQL Visibility Joins on Unfiltered `/crm/tasks` Lists:** A single `/crm/tasks` list can include tasks pointing to leads, accounts, contacts, deals, or standalone tasks (`NULL` parents). Naive joins risk either leaking hidden-parent tasks or scanning poorly. **Mitigation:** Use explicit partial indexes `(tenant_id, <parent>_id)` combined with `EXISTS` subqueries scoped by `(tenant_id, id)` and `apply_crm_visibility_filter`, tested explicitly against Rep A / Rep B datasets in live PostgreSQL.
2. **Timeline Query Latency on Active Records:** A long-lived account/deal could accumulate hundreds of activities, notes, and tasks. **Mitigation:** Union only minimal key tuples `(kind, id, event_at, created_at)` over indexed `(tenant_id, <parent>_id, ...)` slices, apply `LIMIT/OFFSET` inside SQL, and batch-hydrate at most 100 rows.
3. **Overdue Timezone Consistency:** Client browsers display local time while database timestamps are UTC `TIMESTAMPTZ`. **Mitigation:** Validate all input datetimes as timezone-aware (reject naive datetimes and `occurred_at` > 5 minutes in the future), compare all `due_at` and `overdue` predicates strictly in UTC (`now()` on PostgreSQL), and format in user locale in UI only.
4. **Ghost Tasks After Parent Owner Reassignment (Accepted Trade-Off):** If a parent record's owner is reassigned after a task was assigned to a different Sales Rep, strict parent visibility hides that task from the previous assignee until a manager/admin reassigns or cancels it.

### 11.2 Finalized Sub-Phase 2C Decisions *(Locked In)*

1. **Standalone Tasks (`NULL` Parent) Allowed:** `crm_tasks` permits `0` or `1` linked parent via `ck_crm_tasks_max_one_parent`; standalone tasks obey task visibility (`assigned_to_membership_id == caller OR created_by_membership_id == caller` for reps; `crm:tasks:read_all` for Managers/Admins/Read-Only).
2. **Claim Before Writing on Unassigned Leads:** Callers without `crm:leads:read_all` must claim an unassigned lead before adding notes, activities, or tasks (`409 Conflict`). Timeline and 2C reads on claimable unassigned leads remain permitted.
3. **Assignee Parent Visibility Requirement:** On `POST`/`PATCH /crm/tasks`, if linked to a parent record, `assigned_to_membership_id` must own that parent (or hold that parent's `read_all` permission). Violations fail with a generic, non-disclosing `400 Bad Request` (`"Target assignee cannot access the linked record."`).
4. **Parent Soft-Delete Auto-Cancels Open Tasks:** Inside `delete_lead`, `delete_account`, `delete_contact`, and `delete_deal`, soft-deleting the parent automatically cancels all linked `open` / `in_progress` `crm_tasks` (`status='cancelled'`, `version += 1`) and emits `crm.task.auto_cancelled` audit events.
5. **Converted Leads Accept Notes Only:** Converted leads remain readable on `/crm/timeline` and accept new `crm_notes` (`crm:notes:create`), while new `crm_activities` and `crm_tasks` targeting a `converted` lead are rejected with `409 Conflict`.
6. **`Idempotency-Key` Optional on 2C Create Endpoints:** Optional header honored via `idempotency_keys` on `POST /crm/activities`, `POST /crm/tasks`, and `POST /crm/notes` (UI forms always send `crypto.randomUUID()`).
7. **Author-Only Edit/Delete for Sales Reps:** Sales Reps with update/delete permissions may edit or soft-delete only their own notes and activities (`actor_membership_id` / `author_membership_id == principal.membership_id`); Sales Managers and Organization Admins (holding parent `read_all`) may moderate any visible note or activity.
8. **Task Timeline Sort Timestamp:** `/crm/timeline` orders tasks using `COALESCE(completed_at, created_at)` alongside `occurred_at` for activities and `created_at` for notes (`ORDER BY event_at DESC, created_at DESC, item_id DESC`).
9. **Read-Only Retains `crm:tasks:read_all`:** Default `Read-Only` role includes `crm:tasks:read_all` alongside `crm:activities:read`, `crm:tasks:read`, and `crm:notes:read`.
10. **Additional Locked Contracts:** Parent association is immutable after creation; `PATCH /tasks/{id}` cannot set `status='completed'` or edit/reopen from `completed`/`cancelled` (only `/complete` and `/reopen` may); `GET /crm/owners` grants include `crm:tasks:read_all` and `crm:tasks:assign`; `TaskRead`/`ActivityRead`/`NoteRead` embed `parent: { type, id, label } | null`; DB `CHECK` enforces `char_length <= 10000` on `summary`, `description`, and `body`; datetimes must be timezone-aware (`occurred_at <= now + 5m`); invalid `kinds`/`sort_by`/`entity_type` return `422` and `q` enforces `max_length` with escaped `LIKE` wildcards.
