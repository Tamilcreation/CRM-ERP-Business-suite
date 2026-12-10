# Phase 2 — CRM Implementation Plan

> **Status:** Planning Only (Baseline commit `c81a205`, Alembic head `20261210_0009`).
> **Constraint:** Zero application code, migrations, or RLS policies are modified in this document. All new tenant-scoped tables must strictly conform to [docs/tenant-safe-schema-pattern.md](../tenant-safe-schema-pattern.md).

---

## 1. Sub-Phase Scope Split & Deferrals

Phase 2 is decomposed into four independently shippable, vertically tested sub-phases:

| Sub-Phase | Scope | Shippable Value |
| :--- | :--- | :--- |
| **2A — Lead & Directory Core** | `crm_lead_sources`, `crm_leads`, `crm_accounts`, `crm_contacts`, `crm_tags` (+ join tables), duplicate detection, atomic lead conversion | Marketing/sales intake, account & contact directory, and lead-to-contact/account conversion |
| **2B — Pipelines, Deals & Kanban** | `crm_pipelines`, `crm_pipeline_stages`, `crm_deals`, stage transition validation, win/loss reasons, drag-and-drop Kanban board, conversion-with-deal | Full opportunity lifecycle, revenue pipeline tracking, and Kanban management |
| **2C — Activities, Tasks & Notes** | `crm_activities` (call, email, meeting, demo logs), `crm_tasks` (due dates, priority, completion), `crm_notes` (polymorphic/explicit entity links) | Sales execution, follow-up reminders, and unified entity timeline |
| **2D — CRM Dashboard & Reports** | Executive CRM KPIs, pipeline funnel by stage, conversion rate, source attribution, rep leaderboard, CSV export | Management visibility and operational reporting |

### Explicitly Deferred Beyond Phase 2
1. **File Attachments / S3 Presigned Uploads:** Requires virus scanning, MIME/size policy, orphan cleanup workers, and S3 bucket CORS/IAM hardening; defer until a shared `documents` service is built in Phase 3/4.
2. **Custom Fields (EAV / Dynamic JSONB Schemas):** Adds significant query/indexing, validation, and UI form-builder complexity; Phase 2 ships typed relational columns with optional `tags` for flexible categorization.
3. **Calendar Integration (Google / Microsoft OAuth):** Requires external OAuth token vault, webhook renewal, and bi-directional conflict resolution; defer until core CRM tasks/activities stabilize.
4. **Two-Way Email Sync (IMAP / Gmail / Graph):** High operational, privacy, and threading complexity; Phase 2 logs outbound/inbound email *activities* manually (`crm_activities`).

---

## 2. Business Workflows & Rules

### 2.1 Lead Lifecycle (`crm_leads.status`)
Allowed states: `new`, `contacted`, `qualified`, `unqualified`, `converted`.

| From | Allowed Next States | Rule |
| :--- | :--- | :--- |
| `new` | `contacted`, `qualified`, `unqualified`, `converted` | Direct qualification/conversion allowed for high-intent inbound leads |
| `contacted` | `qualified`, `unqualified`, `converted` | Standard progression |
| `qualified` | `unqualified`, `converted` | Ready for conversion |
| `unqualified` | `contacted`, `qualified` | Re-opened lead; `disqualification_reason` cleared |
| `converted` | *(Terminal — none)* | Immutable lifecycle state |

### 2.2 Lead Conversion Workflow (Atomic Transaction)
Triggered by `POST /api/v1/crm/leads/{lead_id}/convert`:
1. Lock the `crm_leads` row with `SELECT ... FOR UPDATE` inside the tenant-scoped transaction (`set_tenant_context`).
2. Reject with `409 Conflict` if `status == 'converted'` or `deleted_at IS NOT NULL` (`404`). Reject with `400 Bad Request` if `status == 'unqualified'`.
3. **Account resolution:** Either link to an existing `account_id` (validated in same tenant) or create a new `crm_accounts` row from `company_name` / payload.
4. **Contact resolution:** Either link to an existing `contact_id` (validated in same tenant) or create a new `crm_contacts` row linked to `account_id`.
5. **Optional Deal creation:** If `create_deal=true`, create a `crm_deals` row in the specified (or default) `crm_pipeline` at its first active stage, linked to `account_id` and `contact_id`.
6. **Finalize Lead:** Set `status = 'converted'`, `converted_at = now()`, `converted_by_membership_id`, `converted_account_id`, `converted_contact_id`, `converted_deal_id`.
7. Emit `crm.lead.converted` audit event and commit atomically.

**Post-Conversion Editability Rule:**
- Once `status == 'converted'`, `PATCH /api/v1/crm/leads/{id}` and `DELETE /api/v1/crm/leads/{id}` return `409 Conflict` for core fields (`email`, `phone`, `company_name`, `status`, `owner_membership_id`). Only notes (`crm_notes`) and historical read views remain accessible on the converted lead; ongoing edits happen on the resulting Contact, Account, and Deal.

### 2.3 Deal Pipeline Workflow (2B)
Default pipeline stages (`crm_pipeline_stages`):
1. `new` (probability `10%`, `is_closed=false`)
2. `qualified` (probability `25%`, `is_closed=false`)
3. `proposal` (probability `50%`, `is_closed=false`)
4. `negotiation` (probability `75%`, `is_closed=false`)
5. `won` (probability `100%`, `is_closed=true`, `is_won=true`)
6. `lost` (probability `0%`, `is_closed=true`, `is_won=false`)

**Rules:**
- Moving a deal to a closed stage (`won` or `lost`) **requires** a non-empty `win_loss_reason` and sets `closed_at = now()`.
- Re-opening a closed deal (`won`/`lost` → open stage) clears `closed_at` and appends an audit event (`crm.deal.reopened`).
- Stage moves use optimistic concurrency (`expected_version` or `SELECT ... FOR UPDATE`) to prevent stale Kanban drags from overwriting concurrent updates.

### 2.4 Follow-Ups, Activities & Tasks (2C)
- **Activities (`crm_activities`):** Immutable-ish historical interaction log (`call`, `email`, `meeting`, `demo`, `note_event`) with `occurred_at`, `outcome`, and `duration_minutes`.
- **Tasks (`crm_tasks`):** Actionable follow-ups with `status` (`open`, `in_progress`, `completed`, `cancelled`), `priority` (`low`, `medium`, `high`, `urgent`), `due_at`, and `assigned_to_membership_id`. Completing a task sets `completed_at = now()`.

### 2.5 Duplicate Detection Rules
- **Leads (`crm_leads`):**
  - Hard uniqueness (per tenant, `WHERE deleted_at IS NULL AND status != 'converted'`): normalized lowercase `email` (when non-null).
  - Soft duplicate warning endpoint (`GET /api/v1/crm/leads/duplicates` or `409` unless `allow_duplicate=true` on phone/company): normalized E.164/digits `phone` and trimmed lowercase `company_name`.
- **Contacts (`crm_contacts`):** Partial unique index on `(tenant_id, lower(email)) WHERE deleted_at IS NULL AND email IS NOT NULL`.
- **Accounts (`crm_accounts`):** Partial unique index on `(tenant_id, lower(name)) WHERE deleted_at IS NULL`.

### 2.6 Ownership & Reassignment
- Every primary CRM record (`crm_leads`, `crm_accounts`, `crm_contacts`, `crm_deals`, `crm_tasks`) stores `owner_membership_id` (or `assigned_to_membership_id`) with a composite FK `(tenant_id, owner_membership_id) -> organization_memberships(tenant_id, id)`.
- Reassignment requires `crm:<resource>:assign` (e.g., Sales Manager / Admin) and validates that the target `owner_membership_id` belongs to the same tenant and has `status = 'active'`.

---

## 3. Data Model (Tenant-Safe Schema Standard)

Every table below follows [docs/tenant-safe-schema-pattern.md](../tenant-safe-schema-pattern.md):
- `id UUID PRIMARY KEY`, `tenant_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE`
- `UNIQUE (tenant_id, id)` on every parent table referenced by child tenant tables
- Composite foreign keys `FOREIGN KEY (tenant_id, col) REFERENCES parent(tenant_id, id)`
- `ENABLE ROW LEVEL SECURITY` + `FORCE ROW LEVEL SECURITY` with `tenant_id = current_app_tenant_id()`
- `SoftDeleteMixin` (`deleted_at TIMESTAMPTZ NULL`) with partial unique indexes `WHERE deleted_at IS NULL`
- Monetary fields stored as `NUMERIC(18, 2)` paired with `currency CHAR(3) NOT NULL`

### 3.1 Entity Summary

| Table | Key Columns & Types | Constraints & Partial Unique Indexes |
| :--- | :--- | :--- |
| **`crm_lead_sources`** | `id`, `tenant_id`, `name VARCHAR(80)`, `code VARCHAR(40)`, `is_active BOOLEAN`, `deleted_at` | `UNIQUE (tenant_id, id)`; partial unique `(tenant_id, code) WHERE deleted_at IS NULL` |
| **`crm_leads`** | `id`, `tenant_id`, `source_id UUID NULL`, `owner_membership_id UUID NULL`, `branch_id UUID NULL`, `first_name VARCHAR(80)`, `last_name VARCHAR(80)`, `email VARCHAR(320) NULL`, `phone VARCHAR(40) NULL`, `company_name VARCHAR(160) NULL`, `job_title VARCHAR(120) NULL`, `status VARCHAR(24)`, `estimated_value NUMERIC(18,2) NULL`, `currency CHAR(3) NOT NULL DEFAULT 'USD'`, `disqualification_reason VARCHAR(255) NULL`, `converted_at TIMESTAMPTZ NULL`, `converted_account_id UUID NULL`, `converted_contact_id UUID NULL`, `converted_deal_id UUID NULL`, `deleted_at` | `UNIQUE (tenant_id, id)`; composite FKs to `crm_lead_sources`, `organization_memberships`, `branches`, `crm_accounts`, `crm_contacts`, `crm_deals`; `CHECK (status IN ('new','contacted','qualified','unqualified','converted'))`; partial unique `(tenant_id, lower(email)) WHERE deleted_at IS NULL AND email IS NOT NULL` |
| **`crm_accounts`** | `id`, `tenant_id`, `owner_membership_id UUID NULL`, `branch_id UUID NULL`, `name VARCHAR(160)`, `industry VARCHAR(80) NULL`, `website VARCHAR(255) NULL`, `phone VARCHAR(40) NULL`, `billing_address JSONB`, `annual_revenue NUMERIC(18,2) NULL`, `currency CHAR(3) NOT NULL DEFAULT 'USD'`, `status VARCHAR(24)`, `deleted_at` | `UNIQUE (tenant_id, id)`; composite FKs to `organization_memberships`, `branches`; partial unique `(tenant_id, lower(name)) WHERE deleted_at IS NULL` |
| **`crm_contacts`** | `id`, `tenant_id`, `account_id UUID NULL`, `owner_membership_id UUID NULL`, `first_name VARCHAR(80)`, `last_name VARCHAR(80)`, `email VARCHAR(320) NULL`, `phone VARCHAR(40) NULL`, `job_title VARCHAR(120) NULL`, `is_primary BOOLEAN`, `deleted_at` | `UNIQUE (tenant_id, id)`; composite FKs to `crm_accounts`, `organization_memberships`; partial unique `(tenant_id, lower(email)) WHERE deleted_at IS NULL AND email IS NOT NULL` |
| **`crm_pipelines`** | `id`, `tenant_id`, `name VARCHAR(80)`, `is_default BOOLEAN`, `is_active BOOLEAN`, `deleted_at` | `UNIQUE (tenant_id, id)`; partial unique `(tenant_id, lower(name)) WHERE deleted_at IS NULL`; partial unique `(tenant_id) WHERE is_default = true AND deleted_at IS NULL` |
| **`crm_pipeline_stages`** | `id`, `tenant_id`, `pipeline_id UUID`, `name VARCHAR(80)`, `slug VARCHAR(40)`, `position INTEGER`, `probability_pct SMALLINT`, `is_closed BOOLEAN`, `is_won BOOLEAN`, `deleted_at` | `UNIQUE (tenant_id, id)`; composite FK `(tenant_id, pipeline_id) -> crm_pipelines(tenant_id, id)`; `CHECK (probability_pct BETWEEN 0 AND 100)`; partial unique `(tenant_id, pipeline_id, slug) WHERE deleted_at IS NULL` |
| **`crm_deals`** | `id`, `tenant_id`, `pipeline_id UUID`, `stage_id UUID`, `account_id UUID NULL`, `primary_contact_id UUID NULL`, `owner_membership_id UUID NULL`, `title VARCHAR(200)`, `amount NUMERIC(18,2) NOT NULL DEFAULT 0`, `currency CHAR(3) NOT NULL DEFAULT 'USD'`, `expected_close_date DATE NULL`, `closed_at TIMESTAMPTZ NULL`, `win_loss_reason VARCHAR(255) NULL`, `version INTEGER NOT NULL DEFAULT 1`, `deleted_at` | `UNIQUE (tenant_id, id)`; composite FKs to `crm_pipelines`, `crm_pipeline_stages`, `crm_accounts`, `crm_contacts`, `organization_memberships`; `CHECK (amount >= 0)` |
| **`crm_activities`** | `id`, `tenant_id`, `entity_type VARCHAR(24)`, `entity_id UUID`, `actor_membership_id UUID NULL`, `activity_type VARCHAR(24)`, `subject VARCHAR(200)`, `summary TEXT NULL`, `occurred_at TIMESTAMPTZ`, `duration_minutes INTEGER NULL`, `deleted_at` | `UNIQUE (tenant_id, id)`; composite FK to `organization_memberships`; `CHECK (entity_type IN ('lead','account','contact','deal'))`; `CHECK (activity_type IN ('call','email','meeting','demo','other'))`; index `(tenant_id, entity_type, entity_id, occurred_at)` |
| **`crm_tasks`** | `id`, `tenant_id`, `entity_type VARCHAR(24) NULL`, `entity_id UUID NULL`, `assigned_to_membership_id UUID NULL`, `created_by_membership_id UUID NULL`, `title VARCHAR(200)`, `description TEXT NULL`, `status VARCHAR(24)`, `priority VARCHAR(16)`, `due_at TIMESTAMPTZ NULL`, `completed_at TIMESTAMPTZ NULL`, `deleted_at` | `UNIQUE (tenant_id, id)`; composite FKs to `organization_memberships`; `CHECK (status IN ('open','in_progress','completed','cancelled'))`; `CHECK (priority IN ('low','medium','high','urgent'))` |
| **`crm_notes`** | `id`, `tenant_id`, `entity_type VARCHAR(24)`, `entity_id UUID`, `author_membership_id UUID NULL`, `body TEXT`, `deleted_at` | `UNIQUE (tenant_id, id)`; composite FK to `organization_memberships`; `CHECK (entity_type IN ('lead','account','contact','deal'))`; index `(tenant_id, entity_type, entity_id, created_at)` |
| **`crm_tags`** | `id`, `tenant_id`, `name VARCHAR(48)`, `color VARCHAR(24)`, `deleted_at` | `UNIQUE (tenant_id, id)`; partial unique `(tenant_id, lower(name)) WHERE deleted_at IS NULL` |
| **Tag Join Tables** | `crm_lead_tags`, `crm_account_tags`, `crm_contact_tags`, `crm_deal_tags`: `(id, tenant_id, <entity>_id, tag_id, created_at)` | Composite FKs to both `<entity>(tenant_id, id)` and `crm_tags(tenant_id, id)`; `UNIQUE (tenant_id, <entity>_id, tag_id)` |

### 3.2 Entity-Relationship Diagram

```mermaid
erDiagram
    organizations ||--o{ crm_lead_sources : owns
    organizations ||--o{ crm_leads : owns
    organizations ||--o{ crm_accounts : owns
    organizations ||--o{ crm_contacts : owns
    organizations ||--o{ crm_pipelines : owns
    organizations ||--o{ crm_deals : owns
    organizations ||--o{ crm_tags : owns

    crm_lead_sources ||--o{ crm_leads : classifies
    crm_accounts ||--o{ crm_contacts : employs
    crm_accounts ||--o{ crm_deals : has
    crm_contacts ||--o{ crm_deals : primary_for
    crm_pipelines ||--o{ crm_pipeline_stages : defines
    crm_pipeline_stages ||--o{ crm_deals : holds

    crm_leads }o--|| crm_accounts : converts_to
    crm_leads }o--|| crm_contacts : converts_to
    crm_leads }o--|| crm_deals : converts_to

    crm_tags ||--o{ crm_lead_tags : tags
    crm_leads ||--o{ crm_lead_tags : has
    crm_tags ||--o{ crm_deal_tags : tags
    crm_deals ||--o{ crm_deal_tags : has
```

---

## 4. Permissions & Record-Level Access

> **Naming Note:** Existing Phase 1 permissions in [catalog.py](file:///C:/Business-Suite/backend/app/modules/rbac/catalog.py) use colon notation `<module>:<resource>:<action>` (e.g., `organizations:branches:read`). Phase 2 CRM permissions follow the same canonical colon format (`crm:leads:read`, `crm:leads:convert`, etc.).

### 4.1 CRM Permission Catalog
- **Leads:** `crm:leads:read`, `crm:leads:read_all`, `crm:leads:create`, `crm:leads:update`, `crm:leads:delete`, `crm:leads:assign`, `crm:leads:convert`, `crm:leads:export`
- **Accounts:** `crm:accounts:read`, `crm:accounts:read_all`, `crm:accounts:create`, `crm:accounts:update`, `crm:accounts:delete`, `crm:accounts:assign`
- **Contacts:** `crm:contacts:read`, `crm:contacts:read_all`, `crm:contacts:create`, `crm:contacts:update`, `crm:contacts:delete`
- **Pipelines & Deals:** `crm:pipelines:manage`, `crm:deals:read`, `crm:deals:read_all`, `crm:deals:create`, `crm:deals:update`, `crm:deals:delete`, `crm:deals:move_stage`, `crm:deals:assign`, `crm:deals:export`
- **Activities, Tasks & Notes:** `crm:activities:read`, `crm:activities:create`, `crm:tasks:read`, `crm:tasks:create`, `crm:tasks:update`, `crm:tasks:delete`, `crm:notes:read`, `crm:notes:create`, `crm:notes:delete`
- **Reports & Tags:** `crm:tags:manage`, `crm:reports:read`

### 4.2 Default Role Mapping

| Role | Scope | Permissions |
| :--- | :--- | :--- |
| **Organization Admin** | All tenant records | All `crm:*:*` permissions |
| **Sales Manager** | All tenant records (`read_all`) | All CRM CRUD, `assign`, `convert`, `move_stage`, `export`, `pipelines:manage`, `tags:manage`, `reports:read` |
| **Sales Rep** | Own records (`owner_membership_id == caller.membership_id`) | `read`, `create`, `update`, `convert`, `move_stage`, `activities:*`, `tasks:read/create/update`, `notes:read/create` (no `read_all`, `delete`, `assign`, `export`, `pipelines:manage`) |
| **Read-Only** | All tenant records (read-only) | `crm:leads:read`, `crm:leads:read_all`, `crm:accounts:read`, `crm:accounts:read_all`, `crm:contacts:read`, `crm:contacts:read_all`, `crm:deals:read`, `crm:deals:read_all`, `crm:activities:read`, `crm:tasks:read`, `crm:notes:read`, `crm:reports:read` |

### 4.3 Service Layer vs. PostgreSQL RLS Enforcement & Gap
- **PostgreSQL RLS Layer:** Enforces **strict tenant boundary** (`tenant_id = current_app_tenant_id()` with `FORCE ROW LEVEL SECURITY` as `app_runtime`). Cross-tenant reads/writes fail closed at the database level.
- **Service Layer:** Enforces **record-level ownership** (`own` vs `all`): if a caller lacks `crm:<resource>:read_all`, every `SELECT`/`UPDATE`/`CONVERT` query appends `.where(Entity.owner_membership_id == principal.membership_id)`.
- **Explicit Gap:** RLS alone cannot distinguish `own` vs `all` within the same tenant because `app_runtime` only sets `app.current_tenant_id`. Any future raw SQL or reporting query running as `app_runtime` will be tenant-isolated by RLS, but record-level ownership (`own` vs `all`) depends on the service layer unless a membership GUC (`app.current_membership_id`) is added later.

---

## 5. API Design (`/api/v1/crm/...`)

All endpoints use `PaginatedResponse[T]` (`limit`, `offset`), `require_permission(...)`, `require_csrf_protection` on writes, and the standard `{"error": {"code", "message", "details", "request_id"}}` envelope.

| Sub-Phase | Endpoints | Filtering / Sorting / Search |
| :--- | :--- | :--- |
| **2A** | `GET/POST /api/v1/crm/lead-sources`, `PATCH /api/v1/crm/lead-sources/{id}`<br>`GET/POST /api/v1/crm/leads`, `GET/PATCH/DELETE /api/v1/crm/leads/{id}`, `POST /api/v1/crm/leads/{id}/convert`, `GET /api/v1/crm/leads/duplicates`<br>`GET/POST /api/v1/crm/accounts`, `GET/PATCH/DELETE /api/v1/crm/accounts/{id}`<br>`GET/POST /api/v1/crm/contacts`, `GET/PATCH/DELETE /api/v1/crm/contacts/{id}`<br>`GET/POST /api/v1/crm/tags` | `q` (ILIKE search on name/email/company), `status`, `source_id`, `owner_membership_id`, `tag_id`, `sort_by` (`created_at`, `updated_at`, `estimated_value`), `sort_dir` (`asc`/`desc`) |
| **2B** | `GET/POST /api/v1/crm/pipelines`, `PATCH /api/v1/crm/pipelines/{id}`<br>`POST /api/v1/crm/pipelines/{id}/stages`, `PATCH /api/v1/crm/stages/{id}`<br>`GET/POST /api/v1/crm/deals`, `GET/PATCH/DELETE /api/v1/crm/deals/{id}`, `POST /api/v1/crm/deals/{id}/move-stage` | `pipeline_id`, `stage_id`, `owner_membership_id`, `account_id`, `expected_close_from/to`, `q` |
| **2C** | `GET/POST /api/v1/crm/activities`, `DELETE /api/v1/crm/activities/{id}`<br>`GET/POST /api/v1/crm/tasks`, `PATCH/DELETE /api/v1/crm/tasks/{id}`<br>`GET/POST /api/v1/crm/notes`, `DELETE /api/v1/crm/notes/{id}` | `entity_type`, `entity_id`, `assigned_to_membership_id`, `status`, `due_before` |
| **2D** | `GET /api/v1/crm/reports/overview`, `GET /api/v1/crm/reports/pipeline-funnel`, `GET /api/v1/crm/reports/lead-sources`, `GET /api/v1/crm/leads/export` | `date_from`, `date_to`, `pipeline_id`, `owner_membership_id` |

### Idempotency (`DB-02`) Recommendation
- **Recommended approach:** Implement a tenant-scoped PostgreSQL `idempotency_keys` table (`(tenant_id, scope, key_hash)` unique index, `request_hash CHAR(64)`, `response_status SMALLINT`, `response_body JSONB`, `expires_at TIMESTAMPTZ`) rather than Redis-only caching.
- **Why:** Lead conversion (`POST /crm/leads/{id}/convert`) and deal creation (`POST /crm/deals`) mutate multiple PostgreSQL tables; storing the idempotency record in the **same PostgreSQL transaction** guarantees atomicity (even if Redis restarts), enforces payload-hash matching (`409 Conflict` if the same `Idempotency-Key` is reused with a different request body), and pairs with `SELECT ... FOR UPDATE` on `crm_leads` to eliminate double-conversion races.

---

## 6. Audit Events (`AUDIT-01` Sanitizer)

Every mutating CRM service calls `record_audit_event(...)` which routes metadata through `_bounded_metadata_dict` / `sanitize_metadata` (depth cap 6, 50-item cap, 512-char string cap, 16 KB byte cap, substring redaction):

| Action | Resource Type | Sanitized Metadata Fields |
| :--- | :--- | :--- |
| `crm.lead.created` / `updated` / `deleted` | `crm_lead` | `status`, `source_id`, `changed_fields` (no raw PII beyond what is needed; `email`/`phone` omitted or masked in audit metadata) |
| `crm.lead.assigned` | `crm_lead` | `previous_owner_membership_id`, `new_owner_membership_id` |
| `crm.lead.converted` | `crm_lead` | `converted_account_id`, `converted_contact_id`, `converted_deal_id`, `created_new_account`, `created_new_contact` |
| `crm.account.created` / `updated` / `deleted` | `crm_account` | `changed_fields`, `status` |
| `crm.contact.created` / `updated` / `deleted` | `crm_contact` | `account_id`, `changed_fields` |
| `crm.deal.created` / `updated` / `deleted` | `crm_deal` | `pipeline_id`, `stage_id`, `amount`, `currency` |
| `crm.deal.stage_moved` / `closed` / `reopened` | `crm_deal` | `from_stage_id`, `to_stage_id`, `win_loss_reason` |
| `crm.task.completed` / `crm.lead.exported` | `crm_task` / `crm_lead` | `record_count`, `filters` (for export) |

---

## 7. Frontend Architecture

- **Shell & Layout:** Reuse `AppShell` ([app-shell.tsx](file:///C:/Business-Suite/frontend/components/layout/app-shell.tsx)) and `PageHeader` ([page-header.tsx](file:///C:/Business-Suite/frontend/components/layout/page-header.tsx)), extending `AppShell` navigation items gated by `principal.permissions` (`crm:leads:read`, `crm:accounts:read`, `crm:contacts:read`, `crm:deals:read`, `crm:tasks:read`, `crm:reports:read`).
- **Route Map (`frontend/app/(dashboard)/crm/...`):**
  - `/crm` — CRM Overview & KPI Dashboard (2D, aligned with **Executive Overview** visual layout: KPI summary cards, pipeline funnel chart, recent activity feed)
  - `/crm/leads` — Leads List (2A, aligned with **CRM Leads** visual layout: search/filter bar, status badges, bulk/quick actions, pagination)
  - `/crm/leads/new` — Create Lead Form (2A)
  - `/crm/leads/[id]` — Lead Detail, Duplicate Warning Banner, Convert Modal, Notes & Activities Timeline (2A/2C)
  - `/crm/accounts` & `/crm/accounts/[id]` — Accounts Directory & Detail (2A)
  - `/crm/contacts` & `/crm/contacts/[id]` — Contacts Directory & Detail (2A)
  - `/crm/deals` — Pipeline Kanban Board + List Toggle (2B)
  - `/crm/deals/[id]` — Deal Detail, Stage Stepper, Win/Loss Modal, Tasks & Notes (2B/2C)
  - `/crm/tasks` — My Tasks & Follow-ups View (2C)
- **TanStack Query Keys:** Prefix every query with `['crm', activeOrganizationId, ...]` (e.g., `['crm', orgId, 'leads', filters]`, `['crm', orgId, 'deals', pipelineId]`) and continue calling `queryClient.clear()` on organization switch so tenant caches never leak across org switches.
- **UI States:** Every list, detail, form, and Kanban view implements explicit skeleton loading states, actionable empty states (with permission-checked primary CTA), and structured `ApiClientError` banners (`403` permission denied vs `409` duplicate/concurrency conflict).

---

## 8. Test Plan Per Sub-Phase

| Sub-Phase | Required Test Coverage |
| :--- | :--- |
| **2A** | Unit: lead transition rules, duplicate normalization; API: CRUD + pagination/filtering/search; Live PG RLS (`app_runtime`): Tenant A cannot read/insert/update Tenant B leads/accounts/contacts, composite FK rejection on cross-tenant `source_id`/`owner_membership_id`, partial unique reuse after soft-delete; RBAC: Rep sees only own records vs Manager `read_all`; Concurrency: two concurrent `POST /leads/{id}/convert` requests → exactly 1 succeeds (`200`), second returns `409`, only 1 contact/account/deal created; Frontend Jest + E2E lead create → convert flow |
| **2B** | Unit: stage probability & win/loss reason validation; API: pipeline/stage/deal CRUD; Live PG RLS (`app_runtime`): cross-tenant stage/deal FK rejection; Concurrency: concurrent `move-stage` with stale `version` returns `409`; Frontend Jest: Kanban column rendering & stage move |
| **2C** | API + Live PG RLS: cross-tenant isolation on `crm_activities`, `crm_tasks`, `crm_notes`; RBAC: Rep cannot delete others' tasks; Frontend Jest: timeline & task completion |
| **2D** | API + Live PG RLS: KPI/funnel queries respect `FORCE RLS` and `own` vs `all` RBAC scoping; CSV export formula-injection neutralization (`=`, `+`, `-`, `@` prefix escaping) |

---

## 9. Migration Plan

Migrations run strictly as `db_migrator`, never modify existing Phase 0/1 RLS policies, include preflight checks, and must pass `upgrade` → `downgrade` → `upgrade` in CI:

1. **`20261211_0010_crm_core_leads_accounts_contacts` (2A):** `crm_lead_sources`, `crm_accounts`, `crm_contacts`, `crm_pipelines`? (keep pipelines in 2B; wait: `crm_leads.converted_deal_id` can either be added in 2B via `ALTER TABLE crm_leads ADD COLUMN converted_deal_id ...` so 2A has zero dependency on 2B!), `crm_tags`, `crm_lead_tags`, `crm_account_tags`, `crm_contact_tags`. Preflight: none (new tables). Reversible: drops tables in reverse FK order.
2. **`20261211_0011_idempotency_keys` (2A / DB-02):** `idempotency_keys` table with `FORCE RLS`. Reversible: drops table.
3. **`20261211_0012_crm_pipelines_and_deals` (2B):** `crm_pipelines`, `crm_pipeline_stages`, `crm_deals`, `crm_deal_tags`, plus adds `converted_deal_id` + composite FK on `crm_leads`. Preflight: verify no orphaned `converted_deal_id`. Reversible: drops column/FK and 2B tables.
4. **`20261211_0013_crm_activities_tasks_notes` (2C):** `crm_activities`, `crm_tasks`, `crm_notes`. Reversible: drops tables.

---

## 10. Risks & Open Questions (Decisions Needed Before 2A Begins)

1. **Permission Format:** Confirm keeping the existing `<module>:<resource>:<action>` colon convention (`crm:leads:read`) from [catalog.py](file:///C:/Business-Suite/backend/app/modules/rbac/catalog.py) rather than dot notation (`crm.leads.read`).
2. **Duplicate Lead Policy:** Should duplicate `phone` or `company_name` on `POST /api/v1/crm/leads` block with `409 Conflict` (overridable via `allow_duplicate=true`), or create the lead with a non-blocking `duplicate_warnings` array in the response?
3. **Unassigned Leads Visibility:** If a lead is created via intake/import with `owner_membership_id = NULL`, should Sales Reps (who lack `crm:leads:read_all`) be able to see and claim unassigned leads, or only Sales Managers/Admins?
4. **Account Deletion Cascade vs. Restrict:** When soft-deleting a `crm_account` that has linked `crm_contacts` or open `crm_deals`, should the API block deletion (`409 Conflict`) or allow soft-deleting the account while keeping contacts/deals visible?
5. **Default Currency & Multi-Currency Reporting:** Confirm whether `crm_accounts` / `crm_deals` default currency comes from `organization_settings.default_currency`, and whether 2D dashboard totals should group by currency or assume single-currency totals per org in Phase 2.
6. **CSV Export Security (`crm:leads:export`):** Confirm neutralizing spreadsheet formula prefixes (`=`, `+`, `-`, `@`) and capping synchronous export size (e.g., 5,000 rows, moving larger exports to Celery in 2D).
7. **2A `converted_deal_id` Migration Split:** Confirm deferring `crm_leads.converted_deal_id` to migration `0012` (Sub-Phase 2B) so Sub-Phase 2A ships cleanly without creating `crm_deals` prematurely.
