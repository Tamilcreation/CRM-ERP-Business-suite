# Phase 2 — CRM Implementation Plan (Finalized Decisions)

> **Status:** Planning Reference (2A/2B implemented; **2B design** in [docs/crm/phase2b-plan.md](./phase2b-plan.md); finalized **2C design** in [docs/crm/phase2c-plan.md](./phase2c-plan.md)).
> **Constraint:** Zero application code, migrations, or RLS policies are modified in this document. All new tenant-scoped tables must strictly conform to [docs/tenant-safe-schema-pattern.md](../tenant-safe-schema-pattern.md).

---

## 1. Sub-Phase Scope Split & Deferrals

Phase 2 is decomposed into four independently shippable, vertically tested sub-phases:

| Sub-Phase | Scope | Shippable Value |
| :--- | :--- | :--- |
| **2A — Lead & Directory Core** | `idempotency_keys`, `crm_lead_sources`, `crm_leads`, `crm_accounts`, `crm_contacts`, `crm_tags` (+ join tables), record-level visibility, duplicate detection, atomic lead-to-contact/account conversion | Marketing/sales intake, account & contact directory, and lead-to-contact/account conversion |
| **2B — Pipelines, Deals & Kanban** | `crm_pipelines`, `crm_pipeline_stages`, `crm_deals`, `crm_leads.converted_deal_id`, stage transition validation, win/loss reasons, drag-and-drop Kanban board, conversion-with-deal | Full opportunity lifecycle, revenue pipeline tracking, and Kanban management |
| **2C — Activities, Tasks & Notes** | `crm_activities` (call, email, meeting, demo logs), `crm_tasks` (due dates, priority, completion), `crm_notes` (entity timeline) | Sales execution, follow-up reminders, and unified entity timeline |
| **2D — CRM Dashboard & Reports** | Executive CRM KPIs (grouped by currency), pipeline funnel by stage, conversion rate, source attribution, CSV export | Management visibility and operational reporting |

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

### 2.2 Lead Conversion Scope (2A vs. 2B)
- **In Sub-Phase 2A:** Conversion creates/links a `crm_accounts` row and a `crm_contacts` row only (no `crm_deals` yet).
- **In Sub-Phase 2B:** Migration `0012` adds `crm_leads.converted_deal_id` and extends `POST /api/v1/crm/leads/{id}/convert` to optionally create a `crm_deals` record in the same transaction.
- **Post-Conversion Editability:** Once `status == 'converted'`, `PATCH /api/v1/crm/leads/{id}` and `DELETE /api/v1/crm/leads/{id}` return `409 Conflict` for core fields (`email`, `phone`, `company_name`, `status`, `owner_membership_id`). Only notes (`crm_notes`) and read views remain accessible on the converted lead.

### 2.3 Deal Pipeline Workflow (2B)
Default pipeline stages (`crm_pipeline_stages`): `new` (`10%`), `qualified` (`25%`), `proposal` (`50%`), `negotiation` (`75%`), `won` (`100%`, closed/won), `lost` (`0%`, closed/lost).
- Moving to `won` or `lost` goes strictly through `POST /crm/deals/{id}/close` (`crm:deals:close`, mandatory `win_loss_reason`, sets `closed_at = now()`).
- Re-opening goes strictly through `POST /crm/deals/{id}/reopen` (`crm:deals:reopen` — Admin/Sales Manager only, clears `closed_at` & `win_loss_reason`, emits `crm.deal.reopened`).
- Open-to-open stage moves (`/move-stage`) and open cross-pipeline transfers (`PATCH` requiring `pipeline_id`, `stage_id`, `expected_version`) never enter or leave closed stages; moves use optimistic `version` + row lock (`SELECT ... FOR UPDATE`) and fractional `kanban_rank NUMERIC(20,10)`. See [docs/crm/phase2b-plan.md](./phase2b-plan.md) for complete Kanban, non-disclosure, lock order, and guard specifications.

### 2.4 Duplicate Detection & Visibility Rules
- **Exact email duplicate on `POST /api/v1/crm/leads`:** Returns `409 Conflict` by default, overridable with `allow_duplicate=true` in the request body. (Because `allow_duplicate=true` is permitted, `crm_leads` uses a non-unique index on `(tenant_id, lower(email))` rather than a hard unique index, while `crm_contacts` retains a partial unique index.)
- **Phone & company-name matches on lead create:** Create the lead and return a non-blocking `duplicate_warnings` array in the response.
- **Record-level visibility on duplicates:** Every duplicate check (`POST /leads` and `GET /crm/leads/duplicates`) applies the central visibility filter (Section A) so a Sales Rep never learns about matching leads, contacts, or accounts they are not authorized to read.

### 2.5 Account Soft-Delete Protection
- `DELETE /api/v1/crm/accounts/{id}` is **blocked with `409 Conflict`** while the account has any open `crm_deals` (`closed_at IS NULL AND deleted_at IS NULL`) or active `crm_contacts` (`deleted_at IS NULL`).
- The `409` error response explicitly names the blocking counts/resources (e.g., `"Cannot delete account while it has 2 active contact(s) and 1 open deal(s)."`).

### 2.6 Currency Rules
- `currency` (`CHAR(3)`) defaults to `organization_settings.default_currency` and is validated against ISO 4217 uppercase 3-letter currency codes.
- Sub-Phase 2D dashboards and reports **group monetary totals by `currency`** and perform zero FX conversion.

---

## 3. Data Model (Tenant-Safe Schema Standard)

Every table conforms to [docs/tenant-safe-schema-pattern.md](../tenant-safe-schema-pattern.md): `tenant_id`, `(tenant_id, id)` unique targets, composite FKs, `ENABLE` + `FORCE ROW LEVEL SECURITY`, `SoftDeleteMixin` (`deleted_at`) with partial unique indexes `WHERE deleted_at IS NULL`, and `NUMERIC(18, 2)` + `currency CHAR(3)` for money.

### 3.1 Entity Summary

| Table | Key Columns & Types | Constraints & Partial Unique Indexes |
| :--- | :--- | :--- |
| **`idempotency_keys`** *(0010)* | `id`, `tenant_id`, `actor_user_id UUID`, `scope VARCHAR(64)`, `key_hash CHAR(64)`, `request_hash CHAR(64)`, `status VARCHAR(16)`, `response_status SMALLINT NULL`, `response_body JSONB NULL`, `expires_at TIMESTAMPTZ`, `created_at` | `UNIQUE (tenant_id, scope, key_hash)`; `CHECK (status IN ('in_progress','completed'))`; `FORCE RLS`; index `(expires_at)` for Celery cleanup |
| **`crm_lead_sources`** *(0011)* | `id`, `tenant_id`, `name VARCHAR(80)`, `code VARCHAR(40)`, `is_active BOOLEAN`, `deleted_at` | `UNIQUE (tenant_id, id)`; partial unique `(tenant_id, code) WHERE deleted_at IS NULL` |
| **`crm_accounts`** *(0011)* | `id`, `tenant_id`, `owner_membership_id UUID NULL`, `branch_id UUID NULL`, `name VARCHAR(160)`, `industry VARCHAR(80) NULL`, `website VARCHAR(255) NULL`, `phone VARCHAR(40) NULL`, `billing_address JSONB`, `annual_revenue NUMERIC(18,2) NULL`, `currency CHAR(3)`, `status VARCHAR(24)`, `deleted_at` | `UNIQUE (tenant_id, id)`; composite FKs to `organization_memberships`, `branches`; partial unique `(tenant_id, lower(name)) WHERE deleted_at IS NULL` |
| **`crm_contacts`** *(0011)* | `id`, `tenant_id`, `account_id UUID NULL`, `owner_membership_id UUID NULL`, `first_name VARCHAR(80)`, `last_name VARCHAR(80)`, `email VARCHAR(320) NULL`, `phone VARCHAR(40) NULL`, `job_title VARCHAR(120) NULL`, `is_primary BOOLEAN`, `deleted_at` | `UNIQUE (tenant_id, id)`; composite FKs to `crm_accounts`, `organization_memberships`; partial unique `(tenant_id, lower(email)) WHERE deleted_at IS NULL AND email IS NOT NULL` |
| **`crm_leads`** *(0011 + 0012)* | `id`, `tenant_id`, `source_id UUID NULL`, `owner_membership_id UUID NULL`, `branch_id UUID NULL`, `first_name VARCHAR(80)`, `last_name VARCHAR(80)`, `email VARCHAR(320) NULL`, `phone VARCHAR(40) NULL`, `company_name VARCHAR(160) NULL`, `job_title VARCHAR(120) NULL`, `status VARCHAR(24)`, `estimated_value NUMERIC(18,2) NULL`, `currency CHAR(3)`, `disqualification_reason VARCHAR(255) NULL`, `converted_at TIMESTAMPTZ NULL`, `converted_by_membership_id UUID NULL`, `converted_account_id UUID NULL`, `converted_contact_id UUID NULL`, `converted_deal_id UUID NULL` *(added in 0012)*, `deleted_at` | `UNIQUE (tenant_id, id)`; composite FKs to `crm_lead_sources`, `organization_memberships`, `branches`, `crm_accounts`, `crm_contacts` (and `crm_deals` in 0012); `CHECK (status IN ('new','contacted','qualified','unqualified','converted'))`; non-unique index `(tenant_id, lower(email))` for duplicate check |
| **`crm_pipelines`** *(0012)* | `id`, `tenant_id`, `name VARCHAR(80)`, `description VARCHAR(255) NULL`, `is_default BOOLEAN`, `is_active BOOLEAN`, `deleted_at` | `UNIQUE (tenant_id, id)`; partial unique `(tenant_id, lower(name)) WHERE deleted_at IS NULL`; partial unique `(tenant_id) WHERE is_default = true AND deleted_at IS NULL` |
| **`crm_pipeline_stages`** *(0012)* | `id`, `tenant_id`, `pipeline_id UUID`, `name VARCHAR(80)`, `slug VARCHAR(40)`, `position INTEGER`, `probability_pct SMALLINT`, `is_closed BOOLEAN`, `is_won BOOLEAN`, `color VARCHAR(24)`, `deleted_at` | `UNIQUE (tenant_id, id)`; `UNIQUE (tenant_id, pipeline_id, id)`; composite FK to `crm_pipelines`; `CHECK (probability_pct BETWEEN 0 AND 100)`; `CHECK (NOT is_won OR is_closed)`; partial unique `(tenant_id, pipeline_id, slug/lower(name)/position) WHERE deleted_at IS NULL` |
| **`crm_deals`** *(0012)* | `id`, `tenant_id`, `pipeline_id UUID`, `stage_id UUID`, `account_id UUID NULL`, `primary_contact_id UUID NULL`, `owner_membership_id UUID NULL`, `branch_id UUID NULL`, `title VARCHAR(200)`, `amount NUMERIC(18,2)`, `currency CHAR(3)`, `expected_close_date DATE NULL`, `closed_at TIMESTAMPTZ NULL`, `win_loss_reason VARCHAR(255) NULL`, `kanban_rank NUMERIC(20,10)`, `version INTEGER NOT NULL DEFAULT 1`, `deleted_at` | `UNIQUE (tenant_id, id)`; composite FKs `(tenant_id, pipeline_id, stage_id)` + `crm_pipelines`, `crm_accounts`, `crm_contacts`, `organization_memberships`, `branches`; `CHECK (amount >= 0)` |
| **`crm_activities`** *(0013)* | `id`, `tenant_id`, `lead_id UUID NULL`, `account_id UUID NULL`, `contact_id UUID NULL`, `deal_id UUID NULL`, `actor_membership_id UUID NULL`, `activity_type VARCHAR(24)`, `subject VARCHAR(200)`, `summary TEXT NULL` (`<=10000` chars), `outcome VARCHAR(120) NULL`, `occurred_at TIMESTAMPTZ`, `duration_minutes INTEGER NULL`, `version INTEGER`, `deleted_at` | `UNIQUE (tenant_id, id)`; 4 composite parent FKs + `ck_crm_activities_single_parent` (`= 1` parent); `CHECK (activity_type IN ('call','email','meeting','demo','log'))`; composite FK to `organization_memberships`; partial parent indexes |
| **`crm_tasks`** *(0013)* | `id`, `tenant_id`, `lead_id UUID NULL`, `account_id UUID NULL`, `contact_id UUID NULL`, `deal_id UUID NULL`, `assigned_to_membership_id UUID NULL`, `created_by_membership_id UUID NULL`, `completed_by_membership_id UUID NULL`, `title VARCHAR(200)`, `description TEXT NULL` (`<=10000` chars), `status VARCHAR(24)`, `priority VARCHAR(16)`, `due_at TIMESTAMPTZ NULL`, `completed_at TIMESTAMPTZ NULL`, `version INTEGER`, `deleted_at` | `UNIQUE (tenant_id, id)`; 4 composite parent FKs + `ck_crm_tasks_max_one_parent` (`<= 1` parent, standalone allowed); composite FKs to `organization_memberships`; completion consistency CHECK |
| **`crm_notes`** *(0013)* | `id`, `tenant_id`, `lead_id UUID NULL`, `account_id UUID NULL`, `contact_id UUID NULL`, `deal_id UUID NULL`, `author_membership_id UUID NULL`, `body TEXT` (`1..10000` chars), `version INTEGER`, `deleted_at` | `UNIQUE (tenant_id, id)`; 4 composite parent FKs + `ck_crm_notes_single_parent` (`= 1` parent); composite FK to `organization_memberships`; partial parent indexes |
| **`crm_tags` & Join Tables** *(0011/0012)* | `crm_tags(id, tenant_id, name, color, deleted_at)`; `crm_lead_tags`, `crm_account_tags`, `crm_contact_tags`, `crm_deal_tags` | `crm_tags`: partial unique `(tenant_id, lower(name)) WHERE deleted_at IS NULL`; join tables: composite FKs to parent entity & `crm_tags`, `UNIQUE (tenant_id, <entity>_id, tag_id)` |

### 3.2 Entity-Relationship Diagram

```mermaid
erDiagram
    organizations ||--o{ idempotency_keys : scopes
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
    crm_leads }o--|| crm_deals : converts_to_in_2b

    crm_tags ||--o{ crm_lead_tags : tags
    crm_leads ||--o{ crm_lead_tags : has
    crm_tags ||--o{ crm_deal_tags : tags
    crm_deals ||--o{ crm_deal_tags : has
```

---

## 4. Permissions & Role Mapping

All CRM permissions use canonical colon notation `<module>:<resource>:<action>` matching [catalog.py](file:///C:/Business-Suite/backend/app/modules/rbac/catalog.py):
- **Leads:** `crm:leads:read`, `crm:leads:read_all`, `crm:leads:create`, `crm:leads:update`, `crm:leads:delete`, `crm:leads:claim`, `crm:leads:assign`, `crm:leads:convert`, `crm:leads:export`
- **Accounts:** `crm:accounts:read`, `crm:accounts:read_all`, `crm:accounts:create`, `crm:accounts:update`, `crm:accounts:delete`, `crm:accounts:assign`
- **Contacts:** `crm:contacts:read`, `crm:contacts:read_all`, `crm:contacts:create`, `crm:contacts:update`, `crm:contacts:delete`
- **Pipelines & Deals:** `crm:pipelines:manage`, `crm:deals:read`, `crm:deals:read_all`, `crm:deals:create`, `crm:deals:update`, `crm:deals:delete`, `crm:deals:move_stage`, `crm:deals:close`, `crm:deals:reopen`, `crm:deals:assign`, `crm:deals:export` *(2B)*
- **Activities, Tasks, Notes, Tags & Reports:** `crm:activities:{read,create,update,delete}`, `crm:tasks:{read,read_all,create,update,delete,assign}`, `crm:notes:{read,create,update,delete}`, `crm:tags:manage`, `crm:reports:read` *(see finalized 2C decision matrix in [phase2c-plan.md](./phase2c-plan.md#3-permissions-role-mapping--existing-org-backfill))*

| Role | Scope | Key Grants |
| :--- | :--- | :--- |
| **Organization Admin** | All tenant records | All `crm:*:*` permissions |
| **Sales Manager** | All tenant records (`read_all`) | All CRM CRUD, `assign`, `claim`, `convert`, `move_stage`, `close`, `reopen`, `export`, `pipelines:manage`, `tags:manage`, `tasks:read_all`, `tasks:assign`, `reports:read` |
| **Sales Rep** | Own records (+ unassigned leads via `claim`) | `read`, `create`, `update`, `claim`, `convert`, `move_stage`, `deals:close`, `activities:read/create/update`, `tasks:read/create/update`, `notes:read/create/update` (author-only note/activity edits; no `read_all`, `delete`, `assign`, `reopen`, `export`, `pipelines:manage`) |
| **Read-Only** | All tenant records (read-only) | `read` + `read_all` on leads/accounts/contacts/deals + `activities:read`, `tasks:read`, `tasks:read_all`, `notes:read`, `reports:read` |

---

## Section A — Record-Level Access & Central Visibility Filter

- **PostgreSQL RLS vs. Service Layer:** PostgreSQL `FORCE ROW LEVEL SECURITY` guarantees **tenant isolation** (`tenant_id = current_app_tenant_id()`). Record-level ownership (`own` vs `all`) is enforced in the **service layer** (gap: raw SQL under `app_runtime` without a membership GUC sees all rows of that single tenant).
- **Central Visibility Helper:** Every CRM query/service function must call one shared helper:
  - `apply_crm_visibility_filter(stmt, model, principal, *, read_all_permission: str, allow_unassigned: bool = False)`
  - If `read_all_permission in principal.permissions`: no ownership predicate added.
  - Otherwise: if `allow_unassigned` (for leads when `crm:leads:claim in principal.permissions`): `or_(model.owner_membership_id == principal.membership_id, model.owner_membership_id.is_(None))`. Else: `model.owner_membership_id == principal.membership_id`.
- **Mandatory Coverage:** Used by `get`, `list`, `search`, `tags` (entity tag lookups), `duplicate check` (`POST /leads` warnings & `GET /leads/duplicates`), `export` (`GET /leads/export`), and `2D reports` (`overview`, `pipeline-funnel`, `lead-sources`).

### Sales Rep Visibility Test Matrix (Must Pass in 2A–2D)

| Read Path | Rep B (owns 0 records) vs. Rep A's Record | Expected Result |
| :--- | :--- | :--- |
| `get` (`GET /crm/leads/{rep_a_lead_id}`) | Requests Rep A's lead | `404 Not Found` |
| `list` (`GET /crm/leads`) | Lists leads | Only Rep B's + unassigned leads returned |
| `search` (`GET /crm/leads?q=<rep_a_email>`) | Searches Rep A's lead email/name | Empty items (`total: 0`) |
| `tags` (`GET /crm/tags?entity_id=...` / tag counts) | Queries tags/counts scoped to entities | Rep A's records excluded from tag-entity views |
| `duplicate check` (`POST /crm/leads` / `GET /leads/duplicates`) | Submits matching phone/company of Rep A's lead | `duplicate_warnings: []` (Rep A's record never disclosed) |
| `export` (`GET /crm/leads/export`) | If granted export or tested with rep-scoped role | Exports only Rep B's visible rows |
| `2D reports` (`GET /crm/reports/*`) | Queries overview/funnel/sources | Aggregated only over Rep B's visible records |

---

## Section B — Idempotency Architecture (`idempotency_keys`)

- **Migration Placement:** Created in `20261211_0010_idempotency_keys` (the **first** Phase 2 migration, prior to 2A CRM tables) with `ENABLE` + `FORCE ROW LEVEL SECURITY` (`tenant_id = current_app_tenant_id()`).
- **Schema:** `(id, tenant_id, actor_user_id, scope, key_hash, request_hash, status, response_status, response_body, expires_at, created_at)` with `UNIQUE (tenant_id, scope, key_hash)`.
- **Execution & Replay Behavior:**
  1. Compute `key_hash = sha256(Idempotency-Key)` and `request_hash = sha256(canonical_json(payload))`.
  2. `INSERT INTO idempotency_keys (..., status='in_progress', expires_at=now() + interval '24 hours') ON CONFLICT DO NOTHING`.
  3. If conflict (row already exists): lock row with `SELECT ... FOR UPDATE`:
     - If `status == 'in_progress'` -> return `409 Conflict` (`"Request with this Idempotency-Key is currently in progress."`).
     - If `status == 'completed'` and `existing.request_hash != request_hash` -> return `422 Unprocessable Entity` (`"Idempotency-Key reused with different request payload."`).
     - If `status == 'completed'` and `existing.request_hash == request_hash` -> return stored `response_status` and `response_body` without re-executing business logic.
  4. On success, update the `idempotency_keys` row to `status='completed'`, `response_status`, `response_body` in the **same transaction** as the lead conversion / deal creation.
- **Celery Cleanup Task:** Periodic Celery beat task `crm.cleanup_expired_idempotency_keys` runs hourly, iterating active `organizations` (setting `set_tenant_context(db, org_id)` per tenant under `app_runtime`) and deleting `WHERE expires_at < now()`.

---

## Section C — Membership Lifecycle & Bulk Ownership Reassignment

- **Member Deactivation (`PATCH /api/v1/memberships/{id}` → `suspended` / `revoked`):**
  - Within the same tenant transaction, unassign all open/active CRM records owned by that membership (`owner_membership_id = NULL` on non-converted `crm_leads`, `crm_accounts`, `crm_contacts`, open `crm_deals`; `assigned_to_membership_id = NULL` on `open`/`in_progress` `crm_tasks`).
  - Emit `crm.ownership.unassigned_on_member_deactivation` audit event recording `target_membership_id` and per-entity unassigned counts.
- **Lead Claiming (`POST /api/v1/crm/leads/{id}/claim`):**
  - Requires `crm:leads:claim`. Executes one atomic conditional `UPDATE crm_leads SET owner_membership_id = :caller_mid, updated_by = :user_id WHERE tenant_id = :tid AND id = :id AND owner_membership_id IS NULL AND deleted_at IS NULL AND status != 'converted'`. Returns `409 Conflict` if `rowcount == 0` (already claimed/converted).
- **Bulk Reassignment (`POST /api/v1/crm/ownership/reassign`):**
  - Requires `crm:<resource>:assign` (Sales Manager / Admin). Validates target `owner_membership_id` is `active` in the tenant, locks target rows in ID order (`ORDER BY id FOR UPDATE`), updates ownership in one transaction, and emits `crm.ownership.bulk_reassigned` audit event.

---

## Section D — Lead Conversion Transaction & Lock Order

1. **Idempotency Row:** Insert/lock `idempotency_keys` (`scope='crm.lead.convert'`) if `Idempotency-Key` header is supplied.
2. **Lock Lead:** `SELECT ... FROM crm_leads WHERE tenant_id = :tid AND id = :lead_id AND deleted_at IS NULL FOR UPDATE` (enforce visibility filter; reject `409` if already `converted`, `400` if `unqualified`).
3. **Lock Existing Account (if `existing_account_id` provided):** `SELECT ... FROM crm_accounts WHERE tenant_id = :tid AND id = :aid AND deleted_at IS NULL FOR UPDATE` (or insert new `crm_accounts`).
4. **Lock Existing Contact (if `existing_contact_id` provided):** `SELECT ... FROM crm_contacts WHERE tenant_id = :tid AND id = :cid AND deleted_at IS NULL FOR UPDATE` (or insert new `crm_contacts`).
5. **Share-Lock Pipeline/Stage & Insert Deal (2B, if `create_deal=true`):** Lock target `crm_pipelines` & open `crm_pipeline_stages` (`FOR SHARE`), compute bottom `kanban_rank`, insert `crm_deals`.
6. **Finalize:** Update `crm_leads` (`status='converted'`, `converted_at`, `converted_by_membership_id`, `converted_account_id`, `converted_contact_id`, and `converted_deal_id` in 2B), write `crm.lead.converted` (and `crm.deal.created` if deal created) audit log, mark `idempotency_keys` `completed`, and commit.
- **Double-submit outcome:** With identical `Idempotency-Key` + payload, Request 2 returns the stored `200` conversion response (or `409 in_progress` if concurrent before commit). Without the same `Idempotency-Key`, Request 2 blocks on the `crm_leads` row lock until Request 1 commits, then sees `status == 'converted'` and returns `409 Conflict`.
- **Rollback guarantee:** Any validation, uniqueness, or DB failure rolls back the entire transaction—leaving `crm_leads`, `crm_accounts`, `crm_contacts`, `idempotency_keys`, and `audit_logs` completely untouched.

---

## 5. API Design & 6. Audit Events Summary

- **Endpoints (`/api/v1/crm/...`):** `lead-sources`, `leads` (incl. `/{id}/claim`, `/{id}/convert`, `/duplicates`, `/export`), `accounts`, `contacts`, `tags`, `ownership/reassign`, `pipelines`, `stages`, `deals` (incl. `/{id}/move-stage`), `activities`, `tasks`, `notes`, `reports/{overview,pipeline-funnel,lead-sources}`.
- **CSV Export (`GET /api/v1/crm/leads/export`):** Applies central visibility filter, escapes leading `=`, `+`, `-`, `@`, `\t`, `\r` with `'`, enforces Redis rate limiting + `5,000`-row cap (`400`/`422` if exceeded), and records `crm.lead.exported` audit event.
- **Audit Events (`AUDIT-01`):** `crm.lead.{created,updated,deleted,claimed,assigned,converted,exported}`, `crm.account.{created,updated,deleted}`, `crm.contact.{created,updated,deleted}`, `crm.deal.{created,updated,deleted,stage_moved,closed,reopened}`, `crm.activity.{created,updated,deleted}`, `crm.task.{created,updated,completed,reopened,assigned,deleted,auto_cancelled}`, `crm.note.{created,updated,deleted}`, `crm.ownership.{unassigned_on_member_deactivation,bulk_reassigned}` — all routed through `_bounded_metadata_dict` / `sanitize_metadata` (never logging note, summary, or description text).

---

## 7. Frontend Architecture & 8. Test Plan

- **Layout & Navigation:** Extends `AppShell` ([app-shell.tsx](file:///C:/Business-Suite/frontend/components/layout/app-shell.tsx)) and `PageHeader` ([page-header.tsx](file:///C:/Business-Suite/frontend/components/layout/page-header.tsx)) with permission-gated CRM links.
- **Routes:** `/crm` (2D Executive Overview reference), `/crm/leads` (2A CRM Leads reference), `/crm/leads/new`, `/crm/leads/[id]`, `/crm/accounts`, `/crm/accounts/[id]`, `/crm/contacts`, `/crm/contacts/[id]`, `/crm/deals` (2B Kanban + list), `/crm/deals/[id]`, `/crm/tasks` (2C).
- **TanStack Query:** Keys prefixed `['crm', activeOrganizationId, ...]`; cleared via `queryClient.clear()` on org switch. Explicit skeleton loading, permission-gated empty states, and `ApiClientError` banners.
- **Tests per sub-phase:** Unit, API, live PostgreSQL RLS (`app_runtime`), Sales Rep visibility matrix (Section A), concurrency (double conversion, concurrent `claim`, concurrent `move-stage`), CSV formula-injection tests, frontend Jest/RTL, and E2E.

---

## 9. Migration Plan

All migrations run as `db_migrator`, preserve existing RLS policies, include preflight checks, and pass `upgrade` → `downgrade` → `upgrade` in CI:
1. **`20261211_0010_idempotency_keys` (2A):** `idempotency_keys` with `FORCE RLS`.
2. **`20261211_0011_crm_core_leads_accounts_contacts` (2A):** `crm_lead_sources`, `crm_accounts`, `crm_contacts`, `crm_leads` (without `converted_deal_id`), `crm_tags`, `crm_{lead,account,contact}_tags`.
3. **`20261211_0012_crm_pipelines_and_deals` (2B):** `crm_pipelines`, `crm_pipeline_stages`, `crm_deals`, `crm_deal_tags`, plus `crm_leads.converted_deal_id` + composite FK.
4. **`20261211_0013_crm_activities_tasks_notes` (2C):** `crm_activities`, `crm_tasks`, `crm_notes`.

---

## 10. Remaining Undecided Items

1. **Default Lead Sources Seeding:** Should new organizations automatically receive default lead sources (e.g., `Website`, `Referral`, `Outbound`, `Event`) during `bootstrap_organization` (and backfilled for existing orgs), or start empty?
2. **Idempotency Key Requirement Scope:** Should `Idempotency-Key` be **required** on `POST /api/v1/crm/leads/{id}/convert` (400 if missing) or **optional** (used when supplied by the frontend/client, with `SELECT ... FOR UPDATE` still preventing double conversion)?
3. **CSV Export Permission for Sales Reps:** Should `crm:leads:export` be restricted strictly to Admin + Sales Manager (default in Section 4), or also granted to Sales Reps for their own visible leads?
