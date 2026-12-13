# Phase 2 — Sub-Phase 2D Implementation Plan: CRM Dashboard & Reports

> **Status:** Backend and frontend implemented. §8 & §11.2 record the optional funnel currency UI follow-up.
>
> **Baseline:** `f69ee83` on `main`, with [all three CI jobs green](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/49088233871).
>
> **Dependencies:** [Phase 2 plan](phase2-plan.md), [2B deal and pipeline plan](phase2b-plan.md), [2C activity and task plan](phase2c-plan.md), and [project status](../PROJECT_STATUS.md).

---

## 1. Scope & Alignment with Prior Plans

### 1.1 In scope

- CRM overview KPIs for visible leads and deals, with deal amounts grouped by stored currency.
- Pipeline funnel showing current stage distribution for one pipeline, including closed won and closed lost stages.
- Lead conversion rate and acquisition-source attribution for the selected lead cohort.
- Operational task and activity metrics using persisted statuses and timestamps.
- CSV downloads of the same filtered aggregate reports, with independent export authorization and audit events.

### 1.2 Deferred

Forecasting, weighted revenue, period snapshots, historical stage-transition funnels, custom or scheduled reports, quotas, FX conversion, and cross-organization reporting are deferred. The 2B plan suggested reconsidering forecasting and snapshots in 2D or a later analytics phase. This proposal keeps both outside 2D. No raw-record exports are added to the report API. Existing lead and deal CSV endpoints keep their contracts.

### 1.3 What the existing data supports

Deals have a current stage, amount, currency, and one `closed_at`. Reopening clears the close timestamp, and re-closing replaces it. Tasks likewise keep one completion timestamp that reopening clears. Leads store `source_id` and `converted_at`, including conversions that never created a deal. Activity rows store the user-entered `occurred_at`. These fields support current-state and bounded cohort reports. They cannot reconstruct earlier stage membership, every close or completion event, booked revenue, first-touch attribution, or activity effectiveness. Audit logs remain operational evidence and are outside the reporting query model. [CRM models](../../backend/app/modules/crm/models.py) · [Deal lifecycle](../../backend/app/modules/crm/deals_service.py#L1576) · [Task lifecycle](../../backend/app/modules/crm/task_service.py#L513)

## 2. Data Model & Indexes

Use the existing `crm_leads`, `crm_lead_sources`, `crm_deals`, `crm_pipelines`, `crm_pipeline_stages`, `crm_tasks`, and `crm_activities` tables. Parent visibility for tasks and activities also uses the existing accounts and contacts tables. No reporting table, materialized view, partition, schema migration, or RLS change is proposed for launch. Permission seeding is a data operation described in §10.

| Query family | Existing index support | Candidate only if measured plans miss the budget |
| --- | --- | --- |
| Lead creation cohort and sources | Tenant ID, tenant/status, tenant/owner, composite tenant/source identity for the source definition | Partial `crm_leads (tenant_id, created_at)` where `deleted_at IS NULL`. Compare an owner-aware variant against scoped queries before adding a second index. |
| Deal stage distribution and closed outcomes | Partial `ix_crm_deals_tenant_kanban`, `ix_crm_deals_tenant_owner`, and `ix_crm_deals_tenant_closed` | Partial `crm_deals (tenant_id, pipeline_id, created_at)` for a selected pipeline and creation range, if the existing stage index is insufficient. |
| Tasks | Tenant ID, partial tenant/status/due and tenant/assignee/status/due, plus parent indexes | Partial `crm_tasks (tenant_id, completed_at)` for current completed rows if date filtering scans too many tasks. Measure the creator-or-assignee predicate before tuning it separately. |
| Activities | Partial tenant/occurred and per-parent indexes | Measure the existing indexes before proposing additional ones. |

Verify the deployed index definitions under PostgreSQL rather than relying on ORM metadata alone. If a candidate is required, it needs a separate migration proposal with measured plans, lock impact, and a rollback strategy. [CRM models and index declarations](../../backend/app/modules/crm/models.py) · [2C migration indexes](../../backend/migrations/versions/20261211_0013_crm_activities_tasks_notes.py)

## 3. Permissions, Role Mapping & Existing-Org Backfill

`CRM_2D_PERMISSIONS` contains `crm:reports:read` and `crm:reports:export`. Both report read and export require the same resource-level reads and row predicates. Export additionally requires `crm:reports:export`. The report permissions leave the underlying domain reads, `read_all`, and raw-record export grants independent.

| Built-in role | Report read | Aggregate CSV | Scope |
| --- | --- | --- | --- |
| Organization Admin | Yes | Yes | Existing tenant-wide domain scope |
| Sales Manager | Yes | Yes | Existing tenant-wide domain scope |
| Read-Only | Yes | No | Existing tenant-wide read scope |
| Sales Rep | Opt-in through an explicit tenant role grant | No default grant | Existing self scope, including claimable leads where applicable |
| Member | No default grant | No default grant | Existing permissions |

Sales Reps retain their existing record scope when granted report access. A custom role may combine report permissions with selected domain reads. It gets only the sections its effective permissions allow. The rollout command follows the existing `--all-orgs` and `--tenant-id` pattern in §10. [Phase 2 role mapping](phase2-plan.md#4-permissions--role-mapping) · [RBAC catalog](../../backend/app/modules/rbac/catalog.py)

## 4. Record-Level Visibility & Non-Disclosure

Every report query runs as `app_runtime` with the authenticated active organization set transaction-locally. Build visible fact sets first, enforcing tenant and `deleted_at IS NULL` predicates. Reuse the existing central rules before filtering, grouping, counting, pagination, or export.

| Fact | Required domain access | Scope without `read_all` |
| --- | --- | --- |
| Lead | `crm:leads:read` or `crm:leads:read_all` | Own leads, plus unassigned leads only with `crm:leads:claim` |
| Deal | `crm:deals:read` or `crm:deals:read_all` | Own deals only, excluding unassigned |
| Task | `crm:tasks:read` or `crm:tasks:read_all` | Assigned to or created by the caller. A linked task also requires current parent visibility, even with task `read_all`. Standalone tasks use task scope alone. |
| Activity | `crm:activities:read` | Activities inherit current parent visibility, including its domain read requirement. Actor identity does not widen or reduce visible parent scope. |

Reuse `apply_crm_visibility_filter`, `task_visible_expr`, and `child_parent_visible_expr`. Current ownership and parent visibility govern historical date windows. Reports do not recover earlier visibility by date. A hidden parent suppresses its task or activity even when the caller originally created the child. Use same-tenant IDs throughout joins.

- A denied domain appears as a null section in composite reports, or produces `403` on a dedicated endpoint. Clients must never display a null section as zero. An authorized section with no matching facts returns zero counts or an empty collection. If every domain in a composite report is denied, return `403`.
- Add, remove, or change hidden facts and the visible output must stay identical apart from request metadata and clock fields. This includes rate denominators, currencies, stage amounts, source rows and group counts, empty states, CSV and cap errors. A visible lead's conversion can count without revealing any linked deal or other converted record.
- Report readers with `crm:deals:read` or `crm:deals:read_all` can read the pipeline and stage definitions needed by the funnel without a separate pipeline permission. Zero-filled configured stages reveal no hidden fact counts or currency buckets. A readable pipeline with only hidden matching deals is indistinguishable from an empty one. Source report rows are derived from visible leads only. Sources with no visible facts do not appear in that report.
- A well-formed filter ID for a missing, deleted, inaccessible, or foreign-tenant definition gets one generic `404` for that filter type. Valid readable definitions with zero visible facts return `200`. No query or error includes tenant-wide comparators, hidden labels, raw IDs, or totals as a fallback.

[Current visibility helpers](../../backend/app/modules/crm/visibility.py) · [Definition endpoint permissions](../../backend/app/modules/crm/router.py)

## 5. API Design, Validation & Audit

### 5.1 Endpoints

All paths below are under `/api/v1/crm/reports`. Each requires `crm:reports:read`.

| GET path | Domain requirement | Response |
| --- | --- | --- |
| `/overview` | At least one of leads or deals | `OverviewRead` with separate nullable leads and deals sections |
| `/pipeline-funnel` | Deals | `PipelineFunnelRead` with the selected pipeline and stages in position/ID order |
| `/lead-sources` | Leads | `LeadSourcesRead` with paginated acquisition-source buckets |
| `/engagement` | At least one of tasks or activities | `EngagementRead` with separate nullable tasks and activities sections |
| Each path above plus `/export` | Same requirements, plus `crm:reports:export` | Fixed-schema `text/csv` attachment using the same service query and data scope |

### 5.2 Query and response contracts

- Use a Pydantic query model per report with `ConfigDict(extra="forbid")`. Expose it as a FastAPI query model so unknown parameters are rejected. Reject repeated scalar keys at the query boundary to avoid last-value ambiguity. JSON and CSV use the same filter model and service constants. Only the paginated source read accepts pagination parameters.
- Require `start_date` and `end_date_exclusive` as exact `YYYY-MM-DD` strings parsed to dates. Interpret both as UTC midnights and use a half-open interval. Validate `start_date < end_date_exclusive`, maximum 366 days, and `end_date_exclusive <= tomorrow UTC`. Reject invalid calendar values, ISO date-times, partial pairs, reversed and oversized windows with `422`. The client defaults to 30 UTC calendar days including today, using an exclusive end of tomorrow.
- Funnel requires one `pipeline_id` UUID and optionally a `currency` validated and normalized using the existing CRM currency validator. A supported currency with no visible deals returns zero stage counts and empty amount buckets. Sources optionally takes one `source_id` UUID. A readable inactive source is valid. Unknown or unavailable IDs follow §4. Overview and engagement take the date window only. Unsupported filters, sorting parameters, malformed IDs, and unsupported currencies return `422`.
- Source reads use `limit` default 25, range 1–100, and `offset` default 0, range 0–`2**63 - 1`, matching existing CRM paging. Apply them to aggregate buckets. `meta.total` counts visible source buckets before pagination, including on an empty page. The CSV path rejects pagination keys and exports every matching aggregate row up to its cap.
- Each response returns the normalized dates and UTC `as_of` from that query. `OverviewRead` contains lead counts, a nullable conversion percentage, deal counts, and per-currency amount rows. `PipelineFunnelRead` includes pipeline identity, archived state, stage identity, label, position, outcome, count, and currency buckets. `LeadSourcesRead` includes `source_id` when readable, a bucket type, label, lead count, converted count, nullable conversion percentage, and page metadata. `EngagementRead` has task counts and activity counts by kind. Counts are non-negative integers and money is an exact decimal string paired with its currency. Percentages are decimal strings at two places with half-up rounding or null when the denominator is zero.

### 5.3 CSV and audit

Use deterministic UTF-8 output and the shared `render_csv_rows` helper, including formula-prefix escaping for labels beginning with `=`, `+`, `-`, `@`, tab, or carriage return. Keep numeric cells exact and preserve null as an empty cell. Proposed fixed columns follow the corresponding JSON facts.

| Report | Columns excluding the shared `start_date,end_date_exclusive,as_of` prefix |
| --- | --- |
| Overview | `section,metric,currency,count,amount,rate_pct` |
| Funnel | `pipeline_id,stage_id,stage_label,position,outcome,currency,deal_count,amount` |
| Sources | `source_id,bucket,source_label,lead_count,converted_count,conversion_rate_pct` |
| Engagement | `section,metric,activity_type,count` |

An empty CSV carries its header. Omit denied sections entirely. For funnel stages with zero visible deals, include one configuration row with a zero count and blank currency and amount. Fetch at most cap + 1 visible, flattened aggregate rows for export, counting CSV data rows rather than underlying fact records. With the existing 5,000-row cap, reject row 5,001 with a generic `400` asking to narrow filters. Never return a partial CSV. Reuse the existing Redis limiter pattern with one bucket per tenant and user across report exports, 10 requests per five minutes, and `429` when exceeded.

Production requires Redis and returns a generic `503` when the shared limiter is unavailable. Development and CI fall back to a per-worker limiter by default. Set `CRM_REPORT_EXPORT_REQUIRE_REDIS=true` to require Redis in other environments.

After successful serialization, record `crm.report.exported` through `record_audit_event` in the active tenant transaction. Use `resource_type="crm_report"` and allowlist report kind, normalized date bounds, and exported row count in metadata. Use the existing actor and request fields. Do not include raw filters, labels, amounts, IDs of fact records, CSV contents, or personal data in metadata. Commit the audit before sending the attachment. A failed, unauthorized, capped, or timed-out request does not emit a successful export event. [Existing export implementation](../../backend/app/modules/crm/deals_service.py#L981) · [CSV helper](../../backend/app/modules/crm/common.py#L26) · [Audit writer](../../backend/app/modules/audit/service.py#L94)

## 6. Aggregate SQL & Metric Definitions

### 6.1 Report grains

Let `S` be the inclusive UTC start and `E` the exclusive UTC end. Capture query-time UTC `as_of` once per response. Date-window metrics use timestamps in `[S, min(E, as_of))`. Current-state metrics apply current status, ownership, and deletion rules. Historical windows therefore do not reconstruct historical state.

| Metric | Population and calculation |
| --- | --- |
| Lead intake | Count visible leads with `created_at` in the window. Each lead counts once. |
| Lead cohort conversions and rate | Numerator is visible leads in that same cohort with current `status='converted'` and `converted_at >= created_at` and `converted_at < min(E, as_of)`. Denominator is lead intake. Rate is numerator divided by denominator times 100. Zero denominator yields null. A later conversion does not rewrite an earlier cutoff. Conversions with or without a deal count alike. |
| Deal intake | Count visible deals with `created_at` in the window. |
| Open deal count and pipeline value | Visible, currently open deals from the creation window with `closed_at IS NULL` and a nonclosed current stage. Count once per deal. Sum current deal amounts by currency. |
| Won and lost deals and amounts | Visible, currently closed deals with `closed_at` in the window, classified by the current closed stage's `is_won`. Count and sum the current deal amount separately for each outcome and currency. This is “Closed won deal value” or “Closed lost deal value,” not booked or recognized revenue. Win rate is won divided by won plus lost, or null with no closed outcomes. Previously reopened deals are absent until closed again. |
| Pipeline funnel | From visible deals currently in the selected pipeline with `created_at` in the window, count each once in its current stage. Sum by stage and currency, including closed stages. Preserve readable archived pipeline definitions and current stage order. A current pipeline transfer changes the result. This is a stage distribution, not stage-to-stage conversion or throughput. |
| Source attribution | Group the lead intake and cohort conversions by the lead's stored `source_id`, left-joining readable current source definitions on tenant and ID. Include inactive definitions. Use one explicit No source bucket for nulls and one Unavailable source bucket for inaccessible or missing definitions, with no raw unavailable IDs. Use current labels. There is no attribution of deal value or reconstruction of a source first assigned in the past. |
| Tasks completed | Count visible tasks currently completed with `completed_at` in the window. This is the current completed set in that window. Reopened and cancelled tasks are excluded. |
| Tasks open and overdue now | Count all current visible open and in-progress tasks regardless of the selected dates. Overdue is the subset with a non-null `due_at < as_of`. Label both counts as current in the UI and export metric codes. |
| Logged activities | Count visible, non-deleted activity rows with `occurred_at` in the window, overall and by existing `call`, `email`, `meeting`, `demo`, and `log` kinds. A future-dated activity appears only once its occurred time enters the effective window. These are logged activities, not sent mail or completed meetings. |

### 6.2 Query shape

- Use parameterized SQLAlchemy projections with named visible subqueries for each permitted fact type. Aggregate those subqueries using `COUNT(*)`, PostgreSQL conditional aggregates, and `SUM(NUMERIC)`. Join stage definitions using tenant, pipeline, and stage IDs. Keep lead, deal, task, and activity aggregation independent to avoid fan-out. Use `EXISTS` for inherited visibility.
- The funnel can follow the existing Kanban stage/currency grouping without loading card rows. Outer join readable stage definitions after aggregating deal facts. Sum stage counts across the visible currency buckets for an all-currency **count only**. Keep currency sums separate and sort currency codes deterministically.
- Source grouping precedes ordering and pagination. Order by visible lead count descending and a stable bucket key as a tiebreaker. Derive the page and its visible group count from the same grouped relation. For a source-ID filter, apply it only after confirming the definition is readable. Exports use the same rows and ordering, independent of JSON pagination.
- Return each report's related measures from a single primary statement and snapshot where practicable, including page metadata. A bounded definition lookup may precede it. Reapply tenant and deletion restrictions in the aggregate statement. Use one captured clock per response so overdue calculations and date cutoffs agree. Independent panels can refresh independently and display their own `as_of`.

## 7. Performance, Limits & Caching

- Bound input and output with the 366-day range, one funnel pipeline, source pagination at up to 100 groups, and the 5,000-row CSV cap and throttle in §5. Existing stage creation limits normal funnel size. Legacy larger stage sets remain ordered and visible. Show explicit errors when an execution budget is exceeded rather than estimating counts from a sample.
- Proposed launch targets on representative PostgreSQL fixtures are p95 under 500 ms for each JSON report and under three seconds for a successful CSV, measured from request receipt to response. Seed at least 100,000 leads, 100,000 deals, 100,000 tasks, and 100,000 activities in a large test tenant, with both broad and narrow grants and data across multiple currencies and date windows. Collect `EXPLAIN (ANALYZE, BUFFERS)` under `app_runtime` for the default and maximum windows. Targets are acceptance criteria to measure, not current performance claims.
- Run the large fixtures in a separate, non-blocking CI performance job and upload the PostgreSQL execution plans as an artifact.
- Use transaction-local query deadlines as a backstop, proposed two seconds for report SQL and five seconds for CSV SQL. Timeout rolls back and returns a generic retryable `503` with neither partial data nor a success audit. Check execution plans before proposing any schema or cache change.
- Launch with no shared aggregate cache, cacheable HTTP responses, or precomputed rollups. Use `Cache-Control: private, no-store` and tenant-keyed React Query state scoped to the active authenticated membership and normalized report filters. Prefer stale time zero with short inactive retention, and allow manual Refresh. Reuse existing auth/cache removal when switching organizations or logging out. Prevent a request or response from a previous tenant from displaying after a switch. No background polling or persistent client cache is required.

## 8. Frontend Follow-Up (R1 Design System & Components)

Add a CRM Reports sidebar entry and page at `/crm`, as proposed by Phase 2. Require report read plus at least one supported domain to show navigation. Guard direct navigation and render only the authorized panels. Gate Export CSV separately on report export and the current panel inputs. Use the existing permitted pipeline and lead-source definition lookups for filters and skip irrelevant lookups. Use tenant-aware keys for report data and definition options. Keep Platform Overview and existing CRM feature routes separate.

- Use `PageHeader`, `Breadcrumbs`, `FilterToolbar`, `DateInput`, `Select`, `Card`, `Badge`, `DataTable`, and `Pagination`. Allow an inclusive Through date in the form by sending the next UTC calendar date as the exclusive API bound. Give the user visible UTC cutoff wording, distinct labels for current versus dated metrics, and separate numeric amounts per currency. Keep totals and rates explicit and render N/A for a zero denominator.
- Use simple CSS bars or SVG for the stage distribution and source comparison. Provide a semantic table and keyboard-accessible labels for every chart. A bar of deal counts can combine currencies because it has no monetary unit. Monetary comparisons stay within one currency. Use design tokens for color and contrast and text for status. Add no chart dependency.
- Give each panel its own loading `Skeleton`, empty state, exact API error with Retry, and export error feedback. Preserve date and filter context on retry. Render authorized empty stages distinctly from denied report sections. Keep mobile controls at least 44 px, with wrapping filters, accessible focus and names, and table scrolling inside its container. [R1 design system](../design/design-system.md)
- Optional UI follow-up: add a currency filter control to the Pipeline funnel panel (the backend `/pipeline-funnel` endpoint already accepts `currency`, while the initial panel displays all currencies separately).

## 9. Verification & Test Plan

| Layer | Acceptance coverage |
| --- | --- |
| Unit and API | UTC boundaries and leap dates, maximum window and pagination bounds, duplicate/unknown keys, invalid IDs and currencies, exact decimal aggregation and zero-denominator handling, post-window lead conversions, source null/inactive/unavailable buckets, task completion and reopen, future activity handling, close/reopen and pipeline transfers, and permissions by endpoint/domain. |
| Live PostgreSQL as `app_runtime` | Two populated tenants with a non-owner runtime role, no-context fail-closed reads, and a protected read rejected with transaction-local `row_security=off`. Compare reports before and after adding distinct hidden facts. Verify identical unknown/foreign/deleted filter errors, scoped JSON and CSV matching, exactly 5,000 aggregate rows passing and 5,001 producing `400`, formula escaping, rate limiting, and sanitized success audits. Verify bounded query performance and timeout rollback. |
| Hidden-record matrix | Admin, Sales Manager, Read-Only, default Sales Rep, Rep A and Rep B with report grants, and custom roles with report-only, one domain, or scoped export access. Include own/foreign-owner deals, claimable leads, hidden and deleted parents, standalone tasks, a task assigned to one rep on the other rep's deal, and activity visible through its parent despite a different actor. Change ownership after initial reads and assert no stale data. |
| RBAC rollout | Fresh database with no tenant, existing active tenant, suspended and soft-deleted tenants, concurrent organization bootstrap ordering, custom roles, missing credentials and zero active organizations, and an idempotent second execution. Verify expected global codes and actual grants. |
| Frontend Jest and Chromium | Nav and route gating, panel capabilities, filters and UTC labels, loading/empty/error/Retry, tenant switch during in-flight reads, aggregate CSV controls, accessible data alternatives for charts, and unchanged 2A–2C workflows. Chromium checks Admin, Manager, Read-Only, default Rep denied, and opt-in Rep scoped. Verify multiple currencies, hidden-only versus genuine empty, no page overflow at 1920/1440/1280/390 px, and light/dark contrast at 1280/390 px. |

## 10. Migration, Rollout & Backfill Plan

1. Keep the current Alembic head and RLS policies. Add the two canonical codes and default mappings in implementation. `app_runtime` remains a consumer of the global catalog.
2. Propose `python -m app.scripts.backfill_crm_2d --catalog-only` as a separate privileged deployment step using the migration connection. Insert the canonical global codes with deterministic IDs and conflict-safe inserts, then verify both are present before rolling out application code that grants them to new organizations. This step also initializes a fresh database with zero organizations before new-org bootstrap or CI. PostgreSQL runtime bootstrap loads catalog entries and does not insert missing codes.
3. Run `python -m app.scripts.backfill_crm_2d --all-orgs` or `--tenant-id <UUID>`. Follow 2B/2C active-org discovery with a read-only privileged discovery connection that fails loudly if FORCE RLS prevents enumeration. Use the migration connection with transaction-local tenant context for grant writes, lock and revalidate each active organization, and preserve custom roles and memberships. Scope grant synchronization to the proposed 2D codes on canonical system roles. Restore a genuinely missing default role through the existing default-role provisioning rules. Abort that tenant's transaction if a custom role occupies a required system slug, and report the tenant for operator review.
4. Count actual inserts. Print `organizations_processed`, `permissions_added`, `roles_created`, and `grants_added` separately, all non-negative. A second run over the same active tenants must process the organizations and report zero new inserts. An empty `--all-orgs` scan remains an explicit error. Handle suspended tenants by backfilling after reactivation and before enabling their report access.
5. Apply catalog setup in CI before tests that bootstrap new organizations. Verify both fresh and existing-org grants before exposing the page. Roll back application exposure first if needed. Retain additive catalog rows and grants unless a separate rollback decision explicitly requires their removal.
6. The readiness probe checks the global `permissions` table using the runtime connection and returns `503` if either `crm:reports:read` or `crm:reports:export` is missing.

[2C backfill CLI](../../backend/app/scripts/backfill_crm_2c.py) · [Active-organization discovery](../../backend/app/scripts/backfill_crm_2b.py#L49) · [Runtime catalog and role bootstrap](../../backend/app/modules/rbac/service.py#L33)

## 11. Risks & Final Decisions

### 11.1 Risks

- **Historical misinterpretation.** Current state, reopen behavior, ownership changes, and mutable source labels can change an older report. Name measures by their captured grain, label the cutoff, and keep historical reconstruction out of scope.
- **Visibility inference.** Counts, percentages, CSV size, grouped labels, and response differences can disclose hidden facts if filtering happens after aggregation. Use shared visible fact sets and compare every reported dimension in the two-rep matrix.
- **Query cost.** Tenant workload and inherited visibility selectivity can differ substantially. Verify query plans and high-cardinality cases with runtime tenant context. Avoid widening grants or bypassing RLS to improve speed.
- **Permission deployment order.** An application process can otherwise bootstrap a tenant before the global permission rows exist. Gate rollout on catalog verification and test the registration/backfill handoff.

### 11.2 Final decisions

1. Sales Reps opt in through an explicit tenant role grant for report read. Existing caller-scoped visibility applies.
2. Use UTC dates, a 30-day client default including today, and a 366-day maximum. Track organization-timezone reporting as a follow-up covering daylight-saving and date-boundary rules.
3. The conversion denominator is visible leads created in the window. Count their conversions before the effective end. Return both counts and use the earlier of the exclusive end and `as_of` as the displayed cutoff.
4. The funnel shows current stage distribution for deals created in the window, including readable archived pipelines.
5. Source and outcome reporting use stored lead source and current close and completion facts only.
6. Organization Admin and Sales Manager receive aggregate CSV export by default. Exports require the independent permission, the same scoped facts, a 5,000-row cap, and a success audit.
7. The report-export limiter falls back per worker in development and CI. Production requires Redis through a setting and returns a generic `503` on limiter unavailability.
8. Launch with the existing indexes, direct bounded SQL, and catalog seeding through the deployment command. New indexes, shared caching, and schema migrations are deferred.
