# Phase 2 — Sub-Phase 2B Implementation Plan: Pipelines, Stages, Deals & Kanban

> **Status:** Planning Only (Plan baseline pushed at `5993861`, Alembic head `20261211_0011`).
> **Non-Negotiable Constraints:**
> - Zero application code, migrations, or RLS policies are modified in this planning step.
> - **Never edit existing migrations or existing RLS policies.** New tables get `ENABLE` + `FORCE ROW LEVEL SECURITY` in new migrations only (`20261211_0012+`), conforming strictly to [docs/tenant-safe-schema-pattern.md](../tenant-safe-schema-pattern.md).
> - Backfills are **idempotent scripts** executed with explicit transaction-local `set_tenant_context(session, tenant_id)` per organization (never inside migrations).
> - **CI must be green after every push**, not only after migration commits.

---

## 1. Data Model (Tenant-Safe Schema Standard)

All new Sub-Phase 2B tables enforce:
- `tenant_id UUID NOT NULL` referencing `organizations(id) ON DELETE CASCADE`
- Composite `UNIQUE (tenant_id, id)` targets on parent tables
- Tenant-bound composite foreign keys `FOREIGN KEY (tenant_id, <fk_col>) REFERENCES <parent>(tenant_id, id)`
- `ENABLE ROW LEVEL SECURITY` + `FORCE ROW LEVEL SECURITY` with fail-closed policy `USING (tenant_id = current_app_tenant_id()) WITH CHECK (tenant_id = current_app_tenant_id())`
- Explicit `GRANT SELECT, INSERT, UPDATE, DELETE ... TO app_runtime` in migration `0012` (never owned by `app_runtime`, migrated only as `db_migrator`)
- Soft deletion (`deleted_at TIMESTAMPTZ NULL`) with partial unique indexes `WHERE deleted_at IS NULL`
- Monetary values stored as `NUMERIC(18, 2)` paired with ISO 4217 `currency CHAR(3)` (`organization_settings.default_currency` fallback)

### 1.1 Table Specifications

#### A. `crm_pipelines` *(Migration `0012`)*
| Column | Type & Nullability | Default / Rule | Notes |
| :--- | :--- | :--- | :--- |
| `id` | `UUID NOT NULL PK` | UUIDv4 | `UUIDPrimaryKeyMixin` |
| `tenant_id` | `UUID NOT NULL` | FK `organizations(id) ON DELETE CASCADE` | Indexed |
| `name` | `VARCHAR(80) NOT NULL` | Trimmed non-empty | e.g. `Standard Sales Pipeline` |
| `description` | `VARCHAR(255) NULL` | `NULL` | Optional pipeline guidance |
| `is_default` | `BOOLEAN NOT NULL` | `false` | At most one active default per tenant |
| `is_active` | `BOOLEAN NOT NULL` | `true` | `false` archives pipeline for new deals |
| `created_at`, `updated_at` | `TIMESTAMPTZ NOT NULL` | `now()` | `TimestampMixin` |
| `created_by`, `updated_by` | `UUID NULL` | Actor user ID | `AuditUserMixin` |
| `deleted_at` | `TIMESTAMPTZ NULL` | `NULL` | `SoftDeleteMixin` |

Constraints & Indexes:
- `pk_crm_pipelines` (`id`)
- `uq_crm_pipelines_tenant_id_id`: `UNIQUE (tenant_id, id)`
- `uq_crm_pipelines_tenant_lower_name`: partial unique index `(tenant_id, lower(name)) WHERE deleted_at IS NULL`
- `uq_crm_pipelines_tenant_default`: partial unique index `(tenant_id) WHERE is_default = true AND deleted_at IS NULL`
- `ix_crm_pipelines_tenant_active`: index `(tenant_id, is_active) WHERE deleted_at IS NULL`

#### B. `crm_pipeline_stages` *(Migration `0012`)*
| Column | Type & Nullability | Default / Rule | Notes |
| :--- | :--- | :--- | :--- |
| `id` | `UUID NOT NULL PK` | UUIDv4 | `UUIDPrimaryKeyMixin` |
| `tenant_id` | `UUID NOT NULL` | FK `organizations(id) ON DELETE CASCADE` | Indexed |
| `pipeline_id` | `UUID NOT NULL` | Composite FK -> `crm_pipelines` | Owning pipeline |
| `name` | `VARCHAR(80) NOT NULL` | Trimmed non-empty | Display label |
| `slug` | `VARCHAR(40) NOT NULL` | `^[a-z0-9_]+$` | Stable stage identifier |
| `position` | `INTEGER NOT NULL` | `>= 0` | Display column order |
| `probability_pct` | `SMALLINT NOT NULL` | `0 <= probability_pct <= 100` | Stage win likelihood |
| `is_closed` | `BOOLEAN NOT NULL` | `false` | Marks terminal won/lost stage |
| `is_won` | `BOOLEAN NOT NULL` | `false` | `true` only when `is_closed = true` |
| `color` | `VARCHAR(24) NOT NULL` | `'slate'` | UI token key |
| `created_at`, `updated_at` | `TIMESTAMPTZ NOT NULL` | `now()` | `TimestampMixin` |
| `created_by`, `updated_by` | `UUID NULL` | Actor user ID | `AuditUserMixin` |
| `deleted_at` | `TIMESTAMPTZ NULL` | `NULL` | `SoftDeleteMixin` |

Constraints & Indexes:
- `pk_crm_pipeline_stages` (`id`)
- `uq_crm_pipeline_stages_tenant_id_id`: `UNIQUE (tenant_id, id)`
- `uq_crm_pipeline_stages_tenant_pipeline_id`: `UNIQUE (tenant_id, pipeline_id, id)` — allows `crm_deals` to bind `(tenant_id, pipeline_id, stage_id)` via a composite FK so a deal can **never** reference a stage from another pipeline even at the database level
- `fk_crm_pipeline_stages_tenant_pipeline`: `FOREIGN KEY (tenant_id, pipeline_id) REFERENCES crm_pipelines(tenant_id, id) ON DELETE CASCADE`
- `ck_crm_pipeline_stages_probability_range`: `CHECK (probability_pct BETWEEN 0 AND 100)`
- `ck_crm_pipeline_stages_won_implies_closed`: `CHECK (NOT is_won OR is_closed)`
- `ck_crm_pipeline_stages_position_non_negative`: `CHECK (position >= 0)`
- `uq_crm_pipeline_stages_tenant_pipeline_slug`: partial unique index `(tenant_id, pipeline_id, slug) WHERE deleted_at IS NULL`
- `uq_crm_pipeline_stages_tenant_pipeline_lower_name`: partial unique index `(tenant_id, pipeline_id, lower(name)) WHERE deleted_at IS NULL`
- `uq_crm_pipeline_stages_tenant_pipeline_position`: partial unique index `(tenant_id, pipeline_id, position) WHERE deleted_at IS NULL`
- `ix_crm_pipeline_stages_tenant_pipeline_closed`: index `(tenant_id, pipeline_id, is_closed) WHERE deleted_at IS NULL`

#### C. `crm_deals` *(Migration `0012`)*
| Column | Type & Nullability | Default / Rule | Notes |
| :--- | :--- | :--- | :--- |
| `id` | `UUID NOT NULL PK` | UUIDv4 | `UUIDPrimaryKeyMixin` |
| `tenant_id` | `UUID NOT NULL` | FK `organizations(id) ON DELETE CASCADE` | Indexed |
| `pipeline_id` | `UUID NOT NULL` | Composite FK -> `crm_pipelines` | Owning pipeline |
| `stage_id` | `UUID NOT NULL` | Composite FK -> `crm_pipeline_stages` | Current Kanban stage |
| `account_id` | `UUID NULL` | Composite FK -> `crm_accounts` | Linked company |
| `primary_contact_id` | `UUID NULL` | Composite FK -> `crm_contacts` | Primary buyer/contact |
| `owner_membership_id` | `UUID NULL` | Composite FK -> `organization_memberships` | Deal owner (`NULL` only after member deactivation until reassigned) |
| `branch_id` | `UUID NULL` | Composite FK -> `branches` | Optional branch scope |
| `title` | `VARCHAR(200) NOT NULL` | Trimmed non-empty | Opportunity name |
| `amount` | `NUMERIC(18, 2) NOT NULL` | `0.00`, `amount >= 0` | Deal value |
| `currency` | `CHAR(3) NOT NULL` | Org `default_currency`, ISO 4217 uppercase | Stored per deal |
| `expected_close_date` | `DATE NULL` | `NULL` | Target close date |
| `closed_at` | `TIMESTAMPTZ NULL` | `NULL` | Set when moved to `is_closed = true`; `NULL` if open/reopened |
| `win_loss_reason` | `VARCHAR(255) NULL` | `NULL` | Mandatory non-empty when stage `is_closed = true` |
| `kanban_rank` | `NUMERIC(20, 10) NOT NULL` | Stage max + `1000.0` | Fractional midpoint ordering inside `(pipeline_id, stage_id)` |
| `version` | `INTEGER NOT NULL` | `1`, `version >= 1` | Optimistic concurrency token incremented on update/move |
| `created_at`, `updated_at` | `TIMESTAMPTZ NOT NULL` | `now()` | `TimestampMixin` |
| `created_by`, `updated_by` | `UUID NULL` | Actor user ID | `AuditUserMixin` |
| `deleted_at` | `TIMESTAMPTZ NULL` | `NULL` | `SoftDeleteMixin` |

Constraints & Indexes:
- `pk_crm_deals` (`id`)
- `uq_crm_deals_tenant_id_id`: `UNIQUE (tenant_id, id)`
- Composite Foreign Keys (`tenant_id` bound):
  - `fk_crm_deals_tenant_pipeline`: `(tenant_id, pipeline_id) -> crm_pipelines(tenant_id, id) ON DELETE RESTRICT`
  - `fk_crm_deals_tenant_pipeline_stage`: `(tenant_id, pipeline_id, stage_id) -> crm_pipeline_stages(tenant_id, pipeline_id, id) ON DELETE RESTRICT`
  - `fk_crm_deals_tenant_account`: `(tenant_id, account_id) -> crm_accounts(tenant_id, id) ON DELETE RESTRICT`
  - `fk_crm_deals_tenant_primary_contact`: `(tenant_id, primary_contact_id) -> crm_contacts(tenant_id, id) ON DELETE RESTRICT`
  - `fk_crm_deals_tenant_owner_membership`: `(tenant_id, owner_membership_id) -> organization_memberships(tenant_id, id) ON DELETE RESTRICT`
  - `fk_crm_deals_tenant_branch`: `(tenant_id, branch_id) -> branches(tenant_id, id) ON DELETE RESTRICT`
- Check Constraints:
  - `ck_crm_deals_amount_non_negative`: `CHECK (amount >= 0)`
  - `ck_crm_deals_currency_iso`: `CHECK (char_length(currency) = 3 AND currency = upper(currency))`
  - `ck_crm_deals_version_positive`: `CHECK (version >= 1)`
  - `ck_crm_deals_kanban_rank_positive`: `CHECK (kanban_rank > 0)`
- Indexes (`tenant_id` first):
  - `ix_crm_deals_tenant_kanban`: `(tenant_id, pipeline_id, stage_id, kanban_rank, id) WHERE deleted_at IS NULL`
  - `ix_crm_deals_tenant_owner`: `(tenant_id, owner_membership_id) WHERE deleted_at IS NULL`
  - `ix_crm_deals_tenant_account`: `(tenant_id, account_id) WHERE deleted_at IS NULL`
  - `ix_crm_deals_tenant_contact`: `(tenant_id, primary_contact_id) WHERE deleted_at IS NULL`
  - `ix_crm_deals_tenant_closed`: `(tenant_id, closed_at) WHERE deleted_at IS NULL`
  - `ix_crm_deals_tenant_expected_close`: `(tenant_id, expected_close_date) WHERE deleted_at IS NULL`

#### D. `crm_leads.converted_deal_id` *(Added in Migration `0012`)*
- Column: `converted_deal_id UUID NULL` on `crm_leads`
- Composite FK: `fk_crm_leads_tenant_converted_deal`: `FOREIGN KEY (tenant_id, converted_deal_id) REFERENCES crm_deals(tenant_id, id) ON DELETE RESTRICT`
- Index: `ix_crm_leads_tenant_converted_deal` on `(tenant_id, converted_deal_id) WHERE converted_deal_id IS NOT NULL`

#### E. `crm_deal_tags` *(Migration `0012` — parity with `crm_{lead,account,contact}_tags`)*
- Columns: `id UUID PK`, `tenant_id UUID NOT NULL FK -> organizations(id) ON DELETE CASCADE`, `deal_id UUID NOT NULL`, `tag_id UUID NOT NULL`
- `uq_crm_deal_tags_tenant_deal_id_tag`: `UNIQUE (tenant_id, deal_id, tag_id)`
- Composite FKs:
  - `fk_crm_deal_tags_tenant_deal_id`: `(tenant_id, deal_id) -> crm_deals(tenant_id, id) ON DELETE CASCADE`
  - `fk_crm_deal_tags_tenant_tag`: `(tenant_id, tag_id) -> crm_tags(tenant_id, id) ON DELETE CASCADE`
- Index: `ix_crm_deal_tags_tenant_id` on `(tenant_id)` + `ix_crm_deal_tags_tenant_tag` on `(tenant_id, tag_id)`

### 1.2 Mermaid ER Diagram (Sub-Phase 2B Scope)

```mermaid
erDiagram
    organizations ||--o{ crm_pipelines : owns
    organizations ||--o{ crm_pipeline_stages : owns
    organizations ||--o{ crm_deals : owns
    organizations ||--o{ idempotency_keys : scopes
    organization_memberships ||--o{ crm_deals : owns_via_membership
    branches ||--o{ crm_deals : scopes_branch

    crm_pipelines ||--o{ crm_pipeline_stages : defines
    crm_pipelines ||--o{ crm_deals : groups
    crm_pipeline_stages ||--o{ crm_deals : holds

    crm_accounts ||--o{ crm_contacts : employs
    crm_accounts ||--o{ crm_deals : linked_account
    crm_contacts ||--o{ crm_deals : primary_contact

    crm_leads }o--|| crm_accounts : converted_account_id
    crm_leads }o--|| crm_contacts : converted_contact_id
    crm_leads }o--|| crm_deals : converted_deal_id

    crm_deals ||--o{ crm_deal_tags : tagged_by
    crm_tags ||--o{ crm_deal_tags : applies_to
```

---

## 2. Pipeline & Stage Rules, Defaults, and Lifecycle Safeguards

### 2.1 Stage Semantics & Allowed Transitions
- Every stage defines `probability_pct` (`0..100`), `is_closed`, and `is_won`:
  - **Open stage:** `is_closed = false, is_won = false`
  - **Won stage:** `is_closed = true, is_won = true` (default `100%`)
  - **Lost stage:** `is_closed = true, is_won = false` (default `0%`)
- **Transition rules (Strict Close / Reopen Isolation):**
  - **No `PATCH /crm/deals/{id}` or `POST /crm/deals/{id}/move-stage` call may enter or leave a closed stage (`is_closed = true`).** Closing and reopening MUST go exclusively through `/close` and `/reopen`.
  - **Open → Open (`POST /api/v1/crm/deals/{id}/move-stage`):** Requires `crm:deals:move_stage`, active pipeline, both source and target stages `is_closed = false`, and matching `expected_version`.
  - **Cross-Pipeline Transfer (`PATCH /api/v1/crm/deals/{id}`):** Open deals only (`closed_at IS NULL`); changing `pipeline_id` requires **all three** of `pipeline_id`, `stage_id` (an open stage in target active pipeline), and `expected_version`. Resets `kanban_rank` to the end of the target stage and emits `crm.deal.updated` (including `previous_pipeline_id`, `pipeline_id`). Rejects with `409 Conflict` if deal is closed or `400 Bad Request` if target stage is closed.
  - **Open → Closed (`POST /api/v1/crm/deals/{id}/close`):** Requires `crm:deals:close`, target closed `stage_id` (`is_closed = true`) in the deal's pipeline, `expected_version`, and non-empty `win_loss_reason` (trimmed, length `3..255`). Sets `closed_at = now()`, places at bottom of closed stage, increments `version`, and emits `crm.deal.closed`.
  - **Closed → Open (`POST /api/v1/crm/deals/{id}/reopen`):** Requires **`crm:deals:reopen`** (**Organization Admin and Sales Manager only** — Sales Reps cannot reopen), target open `stage_id` (`is_closed = false`) in the deal's pipeline (which must remain active), and `expected_version`. Clears `closed_at = NULL` and `win_loss_reason = NULL` (preserving previous close state in `crm.deal.reopened` audit metadata), places at bottom of target open stage, increments `version`, and emits `crm.deal.reopened`.
  - **Closed → Different Closed stage (e.g., `lost` → `won`):** Rejected on `/move-stage` and `PATCH`; must go through `POST /reopen` (Manager/Admin) then `POST /close` cleanly.

### 2.2 Stage Deletion & Pipeline Archiving Rules
- **Deleting a stage (`DELETE /crm/pipelines/{pid}/stages/{sid}`):**
  - Lock the pipeline & stage row (`FOR UPDATE`).
  - Count active/non-deleted deals in `crm_deals WHERE tenant_id = :tid AND stage_id = :sid AND deleted_at IS NULL`.
  - If `count > 0`, **block with `409 Conflict`**: `"Cannot delete stage while {count} deal(s) are assigned to it. Move those deals to another stage first."` (Ensures `fk_crm_deals_tenant_pipeline_stage` is never violated and historical/open deals are never orphaned.)
  - Also block with `409 Conflict` if deleting the last remaining open stage of an active default pipeline.
  - Otherwise soft-delete the stage (`deleted_at = now()`) — note soft-deleted rows fall out of the partial unique indexes `(tenant_id, pipeline_id, slug/name/position) WHERE deleted_at IS NULL`.
- **Archiving a pipeline (`PATCH /crm/pipelines/{pid}` with `is_active = false`):**
  - If `pipeline.is_default == true`, **block with `409 Conflict`**: `"Cannot archive the default pipeline. Assign another default pipeline first."`
  - When `is_active = false`: new `POST /crm/deals` and lead conversions targeting this pipeline are rejected (`409 Conflict`). Existing deals remain readable and searchable in `GET /crm/deals`.
- **Deleting a pipeline (`DELETE /crm/pipelines/{pid}`):**
  - **Block with `409 Conflict`** if `pipeline.is_default == true` OR if any non-deleted `crm_deals` exist (`deleted_at IS NULL`) referencing `pipeline_id`, naming the blocking deal count.
  - Otherwise soft-delete the pipeline and its empty stages atomically.

### 2.3 Default Pipeline Seeding & Existing-Org Backfill
- **Default Pipeline Name:** `Standard Sales Pipeline` (`is_default = true`, `is_active = true`)
- **Default Stages:**
  1. `new` — `"New"`, `position = 0`, `probability_pct = 10`, `is_closed = false`, `is_won = false`, `color = "slate"`
  2. `qualified` — `"Qualified"`, `position = 1`, `probability_pct = 25`, `is_closed = false`, `is_won = false`, `color = "sky"`
  3. `proposal` — `"Proposal"`, `position = 2`, `probability_pct = 50`, `is_closed = false`, `is_won = false`, `color = "indigo"`
  4. `negotiation` — `"Negotiation"`, `position = 3`, `probability_pct = 75`, `is_closed = false`, `is_won = false`, `color = "amber"`
  5. `won` — `"Closed Won"`, `position = 4`, `probability_pct = 100`, `is_closed = true`, `is_won = true`, `color = "emerald"`
  6. `lost` — `"Closed Lost"`, `position = 5`, `probability_pct = 0`, `is_closed = true`, `is_won = false`, `color = "rose"`
- **New Organizations:** `create_organization_for_user` in [organizations/service.py](file:///C:/Business-Suite/backend/app/modules/organizations/service.py) calls `seed_default_pipeline(session, tenant_id=new_org_id, actor_user_id=user_id)` immediately alongside `seed_default_lead_sources(...)`. `seed_default_pipeline` is idempotent (checks if an active/default `crm_pipelines` row already exists for `tenant_id` before creating).
- **Existing Organizations (Backfill Script — NOT inside Migration `0012`):**
  - Mirroring [backfill_crm_2a.py](file:///C:/Business-Suite/backend/app/scripts/backfill_crm_2a.py), add `backend/app/scripts/backfill_crm_2b.py` (`python -m app.scripts.backfill_crm_2b --tenant-id <UUID>` or `--all-orgs`).
  - Step 1: Upsert global `CRM_2B_PERMISSIONS` into `permissions` (`db_migrator` / `migration_database_url`).
  - Step 2: For each organization in its own transaction, call `await set_tenant_context(session, tid)` **before** any tenant write, run `backfill_organization_rbac_2b(session, tenant_id=tid)` (granting new 2B permissions to existing `organization_admin`, `sales_manager`, `sales_rep`, `read_only` roles), and run `seed_default_pipeline(session, tenant_id=tid)`.

---

## 3. Kanban Ordering, Concurrency Control & Fast Board Loading

### 3.1 Storage: Fractional Midpoint Rank (`kanban_rank NUMERIC(20, 10)`)
- Every deal has `kanban_rank NUMERIC(20, 10) NOT NULL`.
- Initial step spacing is **`1000.0000000000`**.
- **Moving a card to a slot in target stage:**
  - Append to end (or new deal / lead convert): `max_rank + Decimal("1000.0")`.
  - Prepend before first card (`next_rank`): `next_rank / Decimal("2.0")`.
  - Insert between `prev_rank` and `next_rank`: `(prev_rank + next_rank) / Decimal("2.0")` quantized to 10 decimal places (`ROUND_HALF_UP`).
- **Normal moves touch only 1 row.** No multi-row renumbering occurs on ordinary drag-and-drop.
- **Stage-Wide Rank Calculation & Automatic Rebalancing:** Even when executed by a Sales Rep who sees only their own subset of deals, **all `kanban_rank` calculations and automatic rebalancing use ALL non-deleted deals** in `(tenant_id, pipeline_id, stage_id)` (`ORDER BY kanban_rank ASC, id ASC FOR UPDATE`) so visible and hidden deals never collide or scramble relative ordering. Rebalancing triggers whenever `(next_rank - prev_rank) < Decimal("0.0001")` or `prepend < Decimal("0.0001")`, re-spacing every non-deleted deal in the stage cleanly to `1000.0, 2000.0, 3000.0, ...` inside the same transaction.

### 3.2 Concurrent Moves, Optimistic Versioning & Hidden-Deal Non-Disclosure
- `POST /api/v1/crm/deals/{id}/move-stage` requires `expected_version: int` (current card `version` known to the client) and optional visible neighbor placement (`after_deal_id: UUID | None`, `before_deal_id: UUID | None`).
- **Strict Hidden-Deal Non-Disclosure Rule:**
  - Any `after_deal_id` or `before_deal_id` supplied by the caller MUST pass `apply_crm_visibility_filter(..., CrmDeal, principal, read_all_permission="crm:deals:read_all")`. If either neighbor does not exist OR belongs to another user hidden from the caller, reject identically with `404 Not Found` (never confirming existence of hidden deals).
  - The move request and response **must never expose hidden deals** — neither IDs, names/titles, amounts/values, owners, nor stage counts. `POST /crm/deals/{id}/move-stage` returns only the moved `DealRead` object.
  - **`kanban_rank` placement with hidden deals present:** Rank calculation scans **ALL non-deleted deals** in the target stage (not filtered by ownership) so inserting between visible `after_deal` and visible `before_deal` accounts for any interleaved hidden deal ranks without revealing them; rebalancing also covers all non-deleted stage deals.
  - **`move-stage` is open-only:** Both the deal's current stage and `target_stage_id` MUST have `is_closed = false`. Any attempt to enter or leave a closed stage via `/move-stage` is rejected with `400 Bad Request` / `409 Conflict` (`"Use /close or /reopen to transition closed deals."`).
- **Locking & Conflict Detection:**
  1. Lock target deal row (`SELECT ... FROM crm_deals WHERE tenant_id = :tid AND id = :deal_id AND deleted_at IS NULL FOR UPDATE`, filtered by `apply_crm_visibility_filter`).
  2. If `deal.version != payload.expected_version`, raise **`409 Conflict`** (`"Deal was updated by another user; refresh the board and try again."`).
  3. Lock target stage (`FOR SHARE`, must belong to `deal.pipeline_id`, pipeline active, and `is_closed == false`) and optional visible neighbor deals (`after_deal_id`, `before_deal_id`, validated via `apply_crm_visibility_filter` first — `404` if missing/hidden — sorted by ID `FOR UPDATE`). If a visible neighbor moved out of target stage or `after_deal` sits past `before_deal`, return `409 Conflict`.
  4. Update `stage_id`, `kanban_rank`, increment `version = deal.version + 1`, flush, emit `crm.deal.stage_moved`, and return only the updated `DealRead`.
- `PATCH /api/v1/crm/deals/{id}` requires `expected_version` whenever changing `pipeline_id` (cross-pipeline transfer) and rejects any `PATCH` on a closed deal or attempting to target a closed stage (`is_closed = true`). Always increments `version = version + 1`.

### 3.3 Fast Kanban Board API (`GET /api/v1/crm/pipelines/{pipeline_id}/kanban`)
- Designed so the board renders in **one round trip** without transferring unbounded cards:
  - Query params: `per_stage_limit` (default `20`, max `50`), `q`, `owner_membership_id`, `unassigned`, `tag_id`, `status` (`open|all`).
  - Applies `apply_crm_visibility_filter(..., CrmDeal, principal, read_all_permission="crm:deals:read_all")` to **both** card queries and aggregate totals!
  - Uses SQL window function (`ROW_NUMBER() OVER (PARTITION BY stage_id ORDER BY kanban_rank ASC, id ASC)`) to fetch at most `per_stage_limit` visible cards per stage in a single query, plus a grouped aggregate query `(stage_id, currency) -> (count, SUM(amount))` across all visible matching deals.
  - Response structure per stage column:
    - `stage`: stage metadata (`id`, `name`, `slug`, `position`, `probability_pct`, `is_closed`, `is_won`, `color`)
    - `deals`: first `per_stage_limit` `DealRead` items ordered by `kanban_rank ASC, id ASC`
    - `total_count`: total visible deals matching filters in that stage
    - `has_more`: `total_count > len(deals)`
    - `totals_by_currency`: `[{ "currency": "USD", "total_amount": "45000.00", "deal_count": 3 }, ...]`
  - **Column "Load more":** Clicking "Load more" in column $S$ calls `GET /api/v1/crm/deals?pipeline_id={pid}&stage_id={sid}&sort_by=kanban_rank&sort_dir=asc&offset={loaded_count}&limit=20` (+ active filters) and appends cards cleanly into that stage column.

---

## 4. Updated Section D — Lead Conversion with Optional Deal Creation

`POST /api/v1/crm/leads/{id}/convert` preserves **100% of Sub-Phase 2A behavior** when `create_deal = false` (default) and adds single-transaction deal creation when `create_deal = true`.

### 4.1 Request & Response Extensions
- **`LeadConvertRequest` additions:**
  - `create_deal: bool = False`
  - `deal: LeadConvertDealInput | None = None`:
    - `title: str | None` (defaults to `"{account.name} — {lead.first_name} {lead.last_name}"` or `"{company_name} Opportunity"`)
    - `pipeline_id: UUID | None` (defaults to tenant's active default pipeline `is_default = true`)
    - `stage_id: UUID | None` (defaults to first open stage `is_closed = false` by `position ASC`)
    - `amount: Decimal | None` (defaults to `lead.estimated_value or Decimal("0.00")`)
    - `currency: str | None` (defaults to `lead.currency` -> `organization_settings.default_currency`, validated uppercase ISO 4217)
    - `expected_close_date: date | None = None`
- **Permission gate:** `crm:leads:convert` is always required; if `create_deal = True`, caller must **also** hold `crm:deals:create` (checked before acquiring locks / inserting idempotency completion, returning `403 Forbidden` if absent). If caller specifies a closed target `stage_id`, reject `400 Bad Request` during conversion (deals created from lead conversion must start in an open stage; closing happens on the deal workflow).
- **`LeadConvertResponse` additions:**
  - `deal: DealRead | None = None`
  - `created_deal: bool = False`
  - `lead.converted_deal_id: UUID | None`

### 4.2 Strict Transaction & Lock Order (Updated Section D)
1. **Idempotency Row (`idempotency_keys`, `scope='crm.lead.convert'`):**
   - `Idempotency-Key` header remains **required** (`400 Bad Request` if missing).
   - Call `begin_idempotency(...)` with `{ "lead_id": str(lead_id), **payload.model_dump(mode="json") }`.
   - If completed + matching payload hash -> replay stored response immediately; mismatch -> `422`; concurrent active -> `409`.
2. **Permission & Input Pre-checks:** Verify `crm:deals:create` if `create_deal=True` and validate ISO currency / non-negative amount.
3. **Lock Lead (`crm_leads`):** `SELECT ... WHERE tenant_id = :tid AND id = :lead_id AND deleted_at IS NULL FOR UPDATE` (with `apply_crm_visibility_filter(..., allow_unassigned=True)`). Reject `409` if `status == 'converted'`, `400` if `status == 'unqualified'`.
4. **Lock or Create Account (`crm_accounts`):** Lock `existing_account_id` (`FOR UPDATE` + visibility) or insert new active `CrmAccount`.
5. **Lock or Create Contact (`crm_contacts`):** Lock `existing_contact_id` (`FOR UPDATE` + visibility) or insert new `CrmContact`.
6. *(New in 2B, only when `create_deal = True`)* **Resolve & Share-Lock Pipeline / Stage + Insert Deal (`crm_pipelines`, `crm_pipeline_stages`, `crm_deals`):**
   - Lock target `crm_pipelines` (`FOR SHARE`, must be active & non-deleted) and `crm_pipeline_stages` (`FOR SHARE`, must belong to `pipeline_id`, not deleted, and `is_closed == False`).
   - Compute bottom `kanban_rank = COALESCE(MAX(kanban_rank), 0) + 1000` in `(tenant_id, pipeline_id, stage_id)`.
   - `INSERT INTO crm_deals` linking `pipeline_id`, `stage_id`, `account_id = account.id`, `primary_contact_id = contact.id`, `owner_membership_id = lead.owner_membership_id or principal.membership_id`, `branch_id = lead.branch_id`, `version = 1`.
7. **Finalize Lead, Audit & Idempotency:**
   - Update `crm_leads`: `status='converted'`, `converted_at=now()`, `converted_by_membership_id`, `converted_account_id=account.id`, `converted_contact_id=contact.id`, `converted_deal_id = deal.id if created_deal else None`.
   - Emit `crm.lead.converted` (adding `converted_deal_id`, `created_deal`) and, if `created_deal`, emit `crm.deal.created` (`metadata={"source_lead_id": str(lead.id)}`).
   - Call `complete_idempotency(session, idempotency_id=..., response_status=200, response_body=result.model_dump(mode="json"))` in the **same transaction** and commit.
- **When `create_deal = False`:** Step 6 is skipped, `converted_deal_id` remains `NULL`, `deal` is `None`, `created_deal` is `False` — exact 2A behavior.
- **Rollback Guarantee:** Any failure at steps 3–7 rolls back the entire transaction; no lead conversion, account, contact, deal, audit entry, or completed idempotency record persists.

---

## 5. Deal Creation Idempotency (DB-02)

Reuse `idempotency_keys` and `begin_idempotency` / `complete_idempotency` ([core/idempotency.py](file:///C:/Business-Suite/backend/app/core/idempotency.py)):

| Operation | Scope | `Idempotency-Key` Header | First Call Result | Replay (Same Key + Same Payload) | Replay (Same Key + Different Payload) | Concurrent In-Flight Call |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `POST /api/v1/crm/leads/{id}/convert` | `crm.lead.convert` | **Required** (`400` if absent) | Executes conversion (+ optional deal), persists `response_status=200` & `response_body`, returns `200` | Returns stored `200` conversion payload without creating new records | `422 Unprocessable Entity` (`idempotency_payload_mismatch`) | `409 Conflict` (`in_progress`) |
| `POST /api/v1/crm/deals` | `crm.deal.create` | **Optional** (UI always sends `crypto.randomUUID()`; executed without idempotency row if omitted) | Validates pipeline/stage/account/contact/owner, inserts deal, emits `crm.deal.created`, persists `response_status=201` when keyed, returns `201` | Returns stored `201 Created` `DealRead` JSON cleanly without inserting a duplicate deal | `422 Unprocessable Entity` (`idempotency_payload_mismatch`) | `409 Conflict` (`in_progress`) |

- Because `begin_idempotency` runs inside the tenant session (`FORCE RLS` active) and inserts with `status='in_progress'`, `expires_at=now() + 24h`, any mid-flight exception rolls back the transaction (including the nested idempotency insert) so a failed request never poisons retries with a stale `in_progress` lock.
- Expired `crm.deal.create` and `crm.lead.convert` keys are automatically purged by the existing hourly Celery beat task `crm.cleanup_expired_idempotency_keys`.

---

## 6. Permissions, Role Mapping & Central Visibility Filter

### 6.1 Sub-Phase 2B Permission Catalog (`CRM_2B_PERMISSIONS`)
Added to [rbac/catalog.py](file:///C:/Business-Suite/backend/app/modules/rbac/catalog.py) using canonical `<module>:<resource>:<action>` colon notation:
- `crm:pipelines:manage` — Create, update, reorder, archive, and soft-delete CRM pipelines and stages.
- `crm:deals:read` — View owned CRM deals.
- `crm:deals:read_all` — View all tenant CRM deals across owners.
- `crm:deals:create` — Create CRM deals.
- `crm:deals:update` — Update accessible CRM deal fields and manage deal tags.
- `crm:deals:delete` — Soft-delete accessible CRM deals.
- `crm:deals:assign` — Reassign CRM deal ownership (on create, edit, and bulk reassign).
- `crm:deals:move_stage` — Move open CRM deals between open stages (`POST /deals/{id}/move-stage`).
- `crm:deals:close` — Close open CRM deals as won or lost with mandatory `win_loss_reason` (`POST /deals/{id}/close`).
- `crm:deals:reopen` — Reopen closed CRM deals back to an open stage (`POST /deals/{id}/reopen`, **Organization Admin and Sales Manager only**).
- `crm:deals:export` — Export visible CRM deals to CSV (`GET /deals/export`, `5,000`-row cap, Redis rate-limit, formula neutralization, **Organization Admin and Sales Manager only**).

### 6.2 Default Role Mapping
| Permission | Org Admin | Sales Manager | Sales Rep | Read-Only |
| :--- | :---: | :---: | :---: | :---: |
| `crm:pipelines:manage` | Yes | Yes | — | — |
| `crm:deals:read` | Yes | Yes | Yes | Yes |
| `crm:deals:read_all` | Yes | Yes | — | Yes |
| `crm:deals:create` | Yes | Yes | Yes | — |
| `crm:deals:update` | Yes | Yes | Yes | — |
| `crm:deals:delete` | Yes | Yes | — | — |
| `crm:deals:assign` | Yes | Yes | — | — |
| `crm:deals:move_stage` | Yes | Yes | Yes | — |
| `crm:deals:close` | Yes | Yes | Yes | — |
| `crm:deals:reopen` | Yes | Yes | — | — |
| `crm:deals:export` | Yes | Yes | — | — |

### 6.3 Record-Level Visibility & Central Filter Coverage
- **Pipeline read endpoints (`GET /crm/pipelines`, `GET /crm/pipelines/{id}`):** Allowed via `require_any_permission("crm:deals:read", "crm:leads:convert", "crm:pipelines:manage")`. Pipelines and stages are tenant configuration objects (not record-owned).
- **Kanban & all deal read paths:** Route through `apply_crm_visibility_filter(stmt, CrmDeal, principal, read_all_permission="crm:deals:read_all", allow_unassigned=False)` in [visibility.py](file:///C:/Business-Suite/backend/app/modules/crm/visibility.py):
  - Users with `crm:deals:read_all`: see all tenant deals (`owner_membership_id` owned or unassigned).
  - Users without `crm:deals:read_all` (e.g., Sales Rep): see **strictly** `CrmDeal.owner_membership_id == principal.membership_id`. Unassigned deals (e.g. left unassigned after member deactivation) are visible only to Managers/Admins (`read_all`) until reassigned via `POST /crm/ownership/reassign`.
- **Mandatory Read Paths Enforcing `apply_crm_visibility_filter` on `CrmDeal`:**
  1. `GET /api/v1/crm/deals/{deal_id}` (`404` if owned by another rep)
  2. `GET /api/v1/crm/deals` (list, filters, and search `q`)
  3. `GET /api/v1/crm/pipelines/{pipeline_id}/kanban` (cards, `total_count`, `has_more`, `totals_by_currency` — Rep B never sees Rep A's deal count or monetary totals!)
  4. `GET /api/v1/crm/deals/export` (Organization Admin / Sales Manager only, formula-escaped, visibility filtered)
  5. `GET /api/v1/crm/tags/entity?entity_type=deal&entity_id=...` & `POST`/`DELETE /crm/tags/attach` for `"deal"`
  6. `PATCH` / `DELETE` / `POST /move-stage` / `POST /close` / `POST /reopen` on `crm_deals/{deal_id}`
  7. Linked `account_id` / `primary_contact_id` enforcement on `POST` / `PATCH /crm/deals`: caller must have visibility to any linked account and/or primary contact (`404` if hidden from the caller), AND whenever `primary_contact.account_id` is non-null, it MUST match `deal.account_id` (`400 Bad Request` `"Primary contact belongs to a different account than the deal."`). Similarly, when `PATCH /crm/contacts/{id}` changes `account_id`, any non-deleted deal with `primary_contact_id == contact.id` and `account_id != new_account_id` blocks the change with a non-disclosing `409 Conflict`.
  8. Future Sub-Phase 2D `GET /api/v1/crm/reports/*` deal funnel & revenue rollups.
- **`GET /api/v1/crm/owners`:** Broaden permission check from `("crm:leads:assign", "crm:leads:read")` to `("crm:leads:assign", "crm:leads:read", "crm:deals:assign", "crm:deals:read")` while continuing to return strictly `{ id, display_name }` of active members.
- **Contact Company Reassignment Guard (`PATCH /crm/contacts/{id}`):** If changing or clearing a contact's `account_id` is blocked because existing deals link both `primary_contact_id == contact.id` and `account_id == current_account_id`, return `409 Conflict` with a generic, non-disclosing error message (`"Cannot change contact company while linked deals remain active on the current company."`) — **never expose blocking deal IDs, titles, values, owners, or counts** so hidden deals owned by other reps are never revealed.

---

## 7. Account Soft-Delete & Section C Updates

### 7.1 Account Soft-Delete `409` Guard (`delete_account`)
Update `delete_account` in [crm/service.py](file:///C:/Business-Suite/backend/app/modules/crm/service.py#L507-L545):
- Query **both**:
  1. `active_contacts` = `COUNT(*)` from `crm_contacts WHERE tenant_id = :tid AND account_id = :aid AND deleted_at IS NULL`
  2. `open_deals` = `COUNT(*)` from `crm_deals WHERE tenant_id = :tid AND account_id = :aid AND deleted_at IS NULL AND closed_at IS NULL`
- If `active_contacts > 0` or `open_deals > 0`, build a deterministic conflict message naming every blocking resource class:
  - Both: `"Cannot delete account while it has {active_contacts} active contact(s) and {open_deals} open deal(s)."`
  - Contacts only: `"Cannot delete account while it has {active_contacts} active contact(s)."`
  - Open deals only: `"Cannot delete account while it has {open_deals} open deal(s)."`
- Closed deals (`closed_at IS NOT NULL`) do **not** block account soft-delete, matching Section 2.5 of `phase2-plan.md` (`open deals` only). Wait: `fk_crm_deals_tenant_account` uses `ON DELETE RESTRICT`, which works seamlessly with **soft-delete** (`deleted_at = now()`) while still blocking hard `DELETE` at the DB layer.
- Add dedicated unit/API + live PostgreSQL tests verifying: (a) open deal blocks delete with `409` naming deal count, (b) contacts + open deals names both, (c) closing the deal (`won`/`lost`) allows soft-deleting the account once contacts are removed.

### 7.2 Section C — Membership Deactivation & Bulk Reassignment
- **`unassign_crm_records_for_membership`:** Extend to execute an additional `UPDATE` inside the same tenant transaction:
  ```sql
  UPDATE crm_deals
     SET owner_membership_id = NULL, updated_by = :actor_user_id, version = version + 1
   WHERE tenant_id = :tid
     AND owner_membership_id = :target_membership_id
     AND deleted_at IS NULL
     AND closed_at IS NULL;
  ```
  - Open deals become unassigned for manager triage; closed deals retain historical owner attribution.
  - Record `"deals": <count>` inside `crm.ownership.unassigned_on_member_deactivation` audit metadata.
- **`bulk_reassign_ownership` (`POST /api/v1/crm/ownership/reassign`):**
  - Extend `entity_type` to `Literal["lead", "account", "contact", "deal"]`.
  - When `entity_type == "deal"`, require `"crm:deals:assign"`, lock matching non-deleted `crm_deals` in ascending ID order (`ORDER BY id ASC FOR UPDATE`), update `owner_membership_id` and `version = version + 1`, and emit `crm.ownership.bulk_reassigned`.

---

## 8. API Design, Audit Events, Frontend, Testing & Migration Plan

### 8.1 API Endpoints (`/api/v1/crm/...`)

| Method & Path | Permission | Purpose / Key Behavior |
| :--- | :--- | :--- |
| `GET /pipelines` | `deals:read` or `leads:convert` or `pipelines:manage` | List tenant pipelines (optional `active_only=true`) with stage count / ordered stages |
| `POST /pipelines` | `crm:pipelines:manage` | Create custom pipeline (optionally with initial stages, atomic default swap if `is_default=true`) |
| `GET /pipelines/{pipeline_id}` | `deals:read` or `leads:convert` or `pipelines:manage` | Get pipeline details + ordered stages (`position ASC`) |
| `PATCH /pipelines/{pipeline_id}` | `crm:pipelines:manage` | Update name/description/`is_active`/`is_default` (`409` if deactivating current default) |
| `DELETE /pipelines/{pipeline_id}` | `crm:pipelines:manage` | Soft-delete (`409` if default or any non-deleted deal exists) |
| `POST /pipelines/{pipeline_id}/stages` | `crm:pipelines:manage` | Add stage (`probability_pct`, `is_closed`, `is_won`, `position`) |
| `PATCH /pipelines/{pipeline_id}/stages/{stage_id}` | `crm:pipelines:manage` | Update stage name/probability/color/flags (`409` if changing closed/open flags while deals exist? See note below) |
| `POST /pipelines/{pipeline_id}/stages/reorder` | `crm:pipelines:manage` | Atomically reorder all active stage positions in one locked transaction |
| `DELETE /pipelines/{pipeline_id}/stages/{stage_id}` | `crm:pipelines:manage` | Soft-delete stage (`409` if any non-deleted deal references it or last open stage) |
| `GET /pipelines/{pipeline_id}/kanban` | `crm:deals:read` | Bounded cards per stage (`per_stage_limit`), totals by currency, strict visibility filter |
| `GET /deals` | `crm:deals:read` | Paginated deal list, search `q`, filters (`pipeline_id`, `stage_id`, `owner_membership_id`, `unassigned`, `account_id`, `status=open\|won\|lost`, `tag_id`), sort |
| `GET /deals/export` | `crm:deals:export` | Formula-escaped CSV export (`=`, `+`, `-`, `@`, `\t`, `\r`), `5,000`-row cap, Redis rate-limit (`429`), central visibility filter, `crm.deal.exported` audit (Admin / Sales Manager only) |
| `POST /deals` | `crm:deals:create` | Create deal (`idempotency_keys` optional header replay-safe, `amount >= 0`, ISO currency defaulted, visible contact/account checks + matching `account_id`, `crm:deals:assign` required for non-self owner) |
| `GET /deals/{deal_id}` | `crm:deals:read` | Fetch single deal (404 if hidden by visibility filter) |
| `PATCH /deals/{deal_id}` | `crm:deals:update` | Partial update via `model_fields_set` (`null` clears optional fields); supports open->open cross-pipeline transfer (`pipeline_id` + `stage_id` + `expected_version` required); **never enters/leaves closed stages** (`409` if deal is closed; `400` if target stage is closed or `stage_id` sent without `pipeline_id` change) |
| `DELETE /deals/{deal_id}` | `crm:deals:delete` | Soft-delete deal (`deleted_at = now()`) |
| `POST /deals/{deal_id}/move-stage` | `crm:deals:move_stage` | Open-to-open stage move + `kanban_rank` update with `expected_version` lock and hidden-deal non-disclosure (`400`/`409` if closed deal or closed target stage) |
| `POST /deals/{deal_id}/close` | `crm:deals:close` | Close an open deal to a `won` or `lost` stage with mandatory `win_loss_reason` (`3..255` chars) and `expected_version` |
| `POST /deals/{deal_id}/reopen` | `crm:deals:reopen` | Reopen a closed deal back to an open stage with `expected_version`, clearing `closed_at` & `win_loss_reason` (Admin / Sales Manager only) |
| `POST`/`DELETE /tags/attach`, `GET /tags/entity` | `crm:deals:update` / `crm:deals:read` | Extended to accept `entity_type = "deal"` with central deal visibility enforcement |
| `POST /leads/{lead_id}/convert` | `crm:leads:convert` (+ `crm:deals:create` if `create_deal=true`) | Extended Section D transaction creating optional deal + setting `converted_deal_id` |
| `GET /owners`, `POST /ownership/reassign` | `crm:deals:read` / `crm:deals:assign` | Deal owner lookups + bulk deal ownership reassignment |

*Note on `PATCH /stages/{stage_id}`:* Changing `is_closed` or `is_won` on a stage that already holds deals is rejected with `409 Conflict` so `deal.closed_at` / `win_loss_reason` invariants never silently drift out of sync with stage metadata.

### 8.2 Audit Events (`AUDIT-01` Sanitized)
All audit writes pass through `_bounded_metadata_dict` / `sanitize_metadata`:
- `crm.pipeline.created`, `crm.pipeline.updated`, `crm.pipeline.archived`, `crm.pipeline.deleted`
- `crm.pipeline_stage.created`, `crm.pipeline_stage.updated`, `crm.pipeline_stage.reordered`, `crm.pipeline_stage.deleted`
- `crm.deal.created`, `crm.deal.updated`, `crm.deal.deleted`, `crm.deal.stage_moved`, `crm.deal.pipeline_transferred`, `crm.deal.closed`, `crm.deal.reopened`, `crm.deal.exported`
- Existing updated events: `crm.lead.converted` (includes `converted_deal_id`, `created_deal`), `crm.tag.attached` / `crm.tag.detached` (`entity_type='deal'`), `crm.ownership.unassigned_on_member_deactivation` (includes `deals` count), `crm.ownership.bulk_reassigned`.

### 8.3 Frontend Architecture & Routes
Reuses [AppShell](file:///C:/Business-Suite/frontend/components/layout/app-shell.tsx), [PageHeader](file:///C:/Business-Suite/frontend/components/layout/page-header.tsx), [CrmRouteGuard](file:///C:/Business-Suite/frontend/components/crm/crm-route-guard.tsx), [crm-tokens.css](file:///C:/Business-Suite/frontend/styles/crm-tokens.css), and tenant-prefixed TanStack Query keys `["crm", orgId, "pipelines", ...]`, `["crm", orgId, "deals", ...]`, `["crm", orgId, "kanban", ...]`:

- **Navigation (`AppShell` CRM section):**
  - Add `"Deals"` -> `/crm/deals` (visible when `crm:deals:read`)
  - Show `"Pipelines"` option on `/crm/settings` (or `/crm/settings` tab/sub-page when `crm:pipelines:manage`)
- **Routes:**
  1. `/crm/deals` — **Kanban Board + Toggleable List View:**
     - Header actions: Pipeline selector, `Board | List` view toggle, `+ New Deal` (`crm:deals:create`), `Export CSV` (`crm:deals:export` if enabled).
     - Filters bar: search `q`, owner (`useCrmOwners`), unassigned toggle (`crm:deals:read_all`), tag filter, open/won/lost status.
     - **Kanban columns:** Each stage column renders its header (`name`, `probability_pct%`, card count, grouped `totals_by_currency`), bounded cards (`title`, account name, formatted `currency + amount`, expected close date, owner label, tag chips), and `"Load more ({remaining})"` button calling paginated `GET /crm/deals`.
     - **Pointer + Keyboard Accessibility (Mandatory):**
       - Drag-and-drop between columns or within a column updates optimistically with `expected_version` and rolls back + prompts refresh on `409`.
       - **Keyboard-first card menu/controls** on every card (gated by `crm:deals:move_stage`): `"Move Up"`, `"Move Down"`, `"Move to Stage..."` select/action menu so full Kanban reordering and cross-stage moves work without a pointer!
       - Live screen-reader region (`aria-live="polite"`) announces moved card name, destination stage, and rank change.
       - Moving into a closed (`won`/`lost`) stage opens an accessible modal requiring `win_loss_reason` (gated/disabled cleanly if user lacks `crm:deals:close`).
  2. `/crm/deals/new` — Deal creation form with pipeline + open stage cascade, account & contact selectors, ISO currency defaulted from org settings, owner selector (`crm:deals:assign`), and single `Idempotency-Key` (`crypto.randomUUID()`) per user submit intent.
  3. `/crm/deals/[id]` — Deal detail & edit page: full attributes, explicit `null` clearing for optional fields (`account_id`, `primary_contact_id`, `expected_close_date`, `owner_membership_id`), optimistic `expected_version` conflict banner with one-click reload, quick stage bar / Close Won / Close Lost / Reopen controls, tag attach/detach, linked Company & Contact links, and soft-delete (`crm:deals:delete`).
  4. `/crm/leads/[id]` **Lead Conversion Extension:** Add `"Also create an opportunity deal"` checkbox + optional deal fields (`title`, `pipeline_id`, `stage_id`, `amount`, `currency`, `expected_close_date`) shown when caller holds `crm:deals:create`, still reusing one `Idempotency-Key` per user intent, and rendering a `"View Converted Deal"` link once converted!
  5. `/crm/settings` — Add `"Pipelines & Stages"` section (`crm:pipelines:manage`) alongside Lead Sources and Tags to create pipelines, mark default, archive/activate, and create/edit/reorder/delete stages (surfacing `409` deal-count messages clearly).

### 8.4 Verification & Test Plan (Per Layer)

| Layer | Mandatory Test Coverage |
| :--- | :--- |
| **Backend Unit & API (SQLite/FastAPI)** | Pipeline/stage CRUD + slug/position/probability validation; closed-stage `win_loss_reason` required + reopen clears `closed_at`; stage/pipeline `409` delete guards; `POST /crm/deals` idempotency replay (`201`), payload mismatch (`422`), in-flight (`409`); `PATCH /crm/deals/{id}` `model_fields_set` null clearing & required-field rejection; `move-stage` version conflict (`409`), rebalancing trigger, Sales Rep card move when hidden deals sit between visible cards + `404` on hidden neighbor IDs + zero hidden metadata in responses; `PATCH /crm/contacts/{id}` `account_id` change blocked by hidden deals returns generic `409` with zero deal details/counts leaked; `convert_lead` with & without `create_deal` + `crm:deals:create` RBAC gate; `delete_account` blocked by open deals & contacts; `unassign_crm_records_for_membership` & `bulk_reassign_ownership` for deals; Sales Rep visibility across `get`, `list`, `search`, `kanban`, `tags`, `export`; `crm:deals:*` & `crm:pipelines:manage` RBAC matrix |
| **Live PostgreSQL (`app_runtime`, `FORCE RLS`)** | Cross-tenant composite FK rejection on `crm_pipelines`, `crm_pipeline_stages` (including wrong-pipeline stage attempt!), `crm_deals`, `crm_deal_tags`, and `crm_leads.converted_deal_id`; live concurrent double `move-stage` with same `expected_version` (exactly 1 succeeds, 1 returns `409`, final rank/version consistent); live Sales Rep Kanban card move with interleaved hidden deals under `app_runtime` + non-disclosing contact company `409`; live concurrent double `convert_lead` with `create_deal=true`; live Sales Rep Kanban & deal isolation (rep never sees peer's deal count/totals); live `delete_account` open-deal `409`; `backfill_crm_2b.py` idempotency under tenant context; migration `0012` `upgrade -> downgrade -> upgrade` reversibility |
| **Frontend (Jest / RTL)** | Permission-gated CRM sidebar/routes (`/crm/deals`, pipeline settings); Kanban board render + `"Load more"` pagination + keyboard-accessible stage move + Win/Loss reason dialog + `409` version-conflict banner; `/crm/deals/new` `Idempotency-Key` header + `/crm/deals/[id]` null-clearing `PATCH` + tag detach; `/crm/leads/[id]` conversion `"Create deal"` toggle & `"View Converted Deal"` link; tenant-switch query cache isolation |

### 8.5 Migration Order, Preflight & Reversibility (`20261211_0012_crm_pipelines_and_deals`)

1. **Migration Identifier:** `20261211_0012_crm_pipelines_and_deals` (`down_revision = "20261211_0011"`), executed strictly as **`db_migrator`**.
2. **Global Catalog Seed (Non-Tenant Data Only):** Insert `CRM_2B_PERMISSIONS` into `permissions` (`ON CONFLICT (code) DO NOTHING`). Zero tenant rows (`crm_pipelines`, `roles`, etc.) inserted in the migration!
3. **Preflight Checks (`upgrade`):**
   - Assert every existing composite FK target table (`organizations`, `organization_memberships`, `branches`, `crm_accounts`, `crm_contacts`, `crm_leads`, `crm_tags`) has its `(tenant_id, id)` uniqueness intact (0 duplicates).
   - Assert `crm_leads.converted_deal_id` does not already exist unexpectedly.
4. **Schema & RLS Creation (`upgrade`):**
   - Create `crm_pipelines`, `crm_pipeline_stages`, `crm_deals`, `crm_deal_tags` with all `UNIQUE (tenant_id, id)` targets, `uq_crm_pipeline_stages_tenant_pipeline_id`, composite FKs, check constraints, and partial unique indexes `WHERE deleted_at IS NULL`.
   - `ALTER TABLE crm_leads ADD COLUMN converted_deal_id UUID NULL` + `fk_crm_leads_tenant_converted_deal` + `ix_crm_leads_tenant_converted_deal`.
   - For every new table (`crm_pipelines`, `crm_pipeline_stages`, `crm_deals`, `crm_deal_tags`): `ENABLE ROW LEVEL SECURITY`, `FORCE ROW LEVEL SECURITY`, `CREATE POLICY <table>_tenant_isolation`, `GRANT SELECT, INSERT, UPDATE, DELETE ON <table> TO app_runtime`.
5. **Reversibility (`downgrade`):**
   - Drop `ix_crm_leads_tenant_converted_deal`, `fk_crm_leads_tenant_converted_deal`, and `crm_leads.converted_deal_id`.
   - Drop RLS policies and tables in strict reverse dependency order: `crm_deal_tags` -> `crm_deals` -> `crm_pipeline_stages` -> `crm_pipelines`.
   - Verify full `alembic upgrade 20261211_0012` -> `alembic downgrade 20261211_0011` -> `alembic upgrade 20261211_0012` round-trip in CI.

---

## 9. Risks, Recommended Deferrals & Decisions Needed Before 2B Coding

### 9.1 Key Technical Risks
1. **Deadlock Risk Across Multi-Table Locks:** Lead conversion (`create_deal=true`) and Kanban stage reordering lock multiple rows. Mitigation: lock in one invariant global order (`idempotency_keys` -> `crm_leads` -> `crm_accounts` -> `crm_contacts` -> `crm_pipelines` -> `crm_pipeline_stages` -> `crm_deals ORDER BY id ASC`) across every service entrypoint.
2. **Kanban Precision Exhaustion & Large Columns:** Repeatedly dropping cards into the exact same first slot halves `kanban_rank` until `0.0001`. Mitigation: automatic transactional rebalancing inside the stage (`FOR UPDATE`) and bounded per-stage Kanban slices (`per_stage_limit`) so huge closed columns (`Won`/`Lost`) stay fast.
3. **Optimistic Conflict UX on Kanban Drag:** Rapid consecutive drags in one session or multi-tab edits could trigger stale-version `409`s if local React state hasn't refetched. Mitigation: return updated `version` immediately in `move-stage` response, update query cache optimistically, and show a clear retry/refresh prompt on `409`.
4. **Unassigned Deals After Member Deactivation:** Under `allow_unassigned=False`, deals owned by a deactivated rep become invisible to peers until a manager (`crm:deals:read_all` + `crm:deals:assign`) reassigns them. Mitigation: highlight unassigned deals filter in manager view and include deals count in deactivation audit logs.

### 9.2 Recommended Deferrals (Do NOT Build in 2B)
1. **Weighted Revenue Forecasting & Period Snapshots:** Defer to **Sub-Phase 2D** (and/or Phase 3 analytics), because quota targets and historical stage-snapshot tables add separate data models not needed for opportunity tracking.
2. **Multi-Currency FX Conversion in Reports:** Store native `amount NUMERIC(18, 2)` + `currency CHAR(3)` per deal now, and group totals strictly by `currency` (no FX rate table or conversions in 2B or 2D).
3. **Deal Products, Line Items & Price Books:** Defer to **Phase 3 (Products/Inventory/Quotes)** so 2B deals stay lean without dragging inventory SKUs, taxes, and discount schedules into CRM core.

### 9.3 Finalized Sub-Phase 2B Decisions

All five architecture decisions are now **locked in** for implementation:
1. **`Idempotency-Key` on `POST /api/v1/crm/deals`:** Optional for direct API callers (honored and replayed via `idempotency_keys` when provided; UI always sends it); remains **required** (`400` if omitted) on `POST /api/v1/crm/leads/{id}/convert`.
2. **Deal CSV Export (`GET /api/v1/crm/deals/export`):** Ships in Sub-Phase 2B with `crm:deals:export` (**Organization Admin and Sales Manager only**), identical formula escaping (`=`, `+`, `-`, `@`, `\t`, `\r`), central visibility filter, Redis `429` rate limiting, `5,000`-row cap, and `crm.deal.exported` audit event.
3. **Cross-Pipeline Transfer & Strict Close/Reopen Separation:** Allowed only on **open** deals via `PATCH /crm/deals/{id}` requiring `pipeline_id`, open `stage_id`, and `expected_version`. No `PATCH` or `/move-stage` may enter or leave a closed stage; closing and reopening go exclusively through `POST /crm/deals/{id}/close` and `POST /crm/deals/{id}/reopen`.
4. **Close vs. Reopen Permissions:** **Sales Reps** receive `crm:deals:close` (to close their own deals Won/Lost), but **cannot** reopen deals. Reopening requires `crm:deals:reopen` (**Organization Admin and Sales Manager only**).
5. **Contact ↔ Account ↔ Deal Consistency & Visibility:** A contact linked to an account (`contact.account_id IS NOT NULL`) must match `deal.account_id` on deal create/update (`400`) and blocks `PATCH /crm/contacts/{id}` `account_id` changes (`409` with zero hidden-deal disclosure). Callers cannot link accounts or contacts they cannot see (`404`).
6. **Kanban Totals vs. Stage Ranking:** Kanban totals and counts reflect **only visible deals**, while `kanban_rank` calculations and automatic rebalancing use **all non-deleted deals** in that stage.
