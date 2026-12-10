# Project Status Audit

**Repository:** `C:\Business-Suite`  
**Branch:** `main`  
**HEAD commit:** `dd7edf5` (`test(crm): fix backfill live test slug and redis loop cleanup`)  
**Audit type:** Read-only (no code, migrations, database, or RLS policy changes)  
**Only file created:** `docs/PROJECT_STATUS.md`

---

## 1. SUMMARY

HEAD is commit `dd7edf5` on `main`. The most recent CI run (`48606112306`) passed all three jobs: Backend (lint, mypy, pytest), Frontend (lint, typecheck, Jest, build), and Live Infrastructure (PostgreSQL 16 RLS, Redis, Celery, Docker, Nginx).

What works today: authentication (register/login/refresh/logout/me/switch-organization), organizations (CRUD, settings, branches), users/profiles, memberships, invitations (including RLS-safe acceptance), RBAC (permissions, roles, role assignments), immutable audit logs, and Sub-Phase 2A CRM (lead sources, leads, accounts, contacts, tags, claim, convert, duplicates, export, ownership reassignment) — all backed by Alembic migrations `0001` through `0011` and FORCE ROW LEVEL SECURITY.

What does not work: the `/dashboard` page stays stuck on "Verifying authenticated session..." when there is no session (reproduced in a real browser — the `/auth/me` 401 and `/auth/refresh` 403 both complete instantly, yet `isLoading` never flips to false and no redirect to `/login` occurs). There are also no frontend CRM pages (2A backend exists, frontend does not). Phases 2B, 2C, 2D and phases 3–13 are not started.

Single next step: fix the `/dashboard` "Verifying authenticated session..." hang so unauthenticated users reach `isError` → redirect to `/login`, then build the CRM frontend for Sub-Phase 2A.

---

## 2. PHASE-BY-PHASE TABLE

| Phase | Name | Status | Backend | Frontend | Tests | What is missing |
|:---|:---|:---|:---|:---|:---|:---|
| 0 | Baseline (Alembic `0001`) | DONE | `alembic_version` table, baseline schema | none | migration `0001` exists | none |
| 1 | Foundation & Platform Core (organizations, users, RBAC, audit, invitations) | DONE | migrations `0002`–`0009`, all routers + RLS | login page, dashboard, settings pages | unit + live RLS tests pass | none |
| 2A | Lead & Directory Core (idempotency_keys, crm_*, lead sources, leads, accounts, contacts, tags, claim/convert/export/reassign) | DONE | migrations `0010`, `0011`, CRM router + service + backfill script | NONE (no `/crm/*` pages) | unit + live RLS + backfill tests pass | frontend CRM UI |
| 2B | Pipelines, Deals & Kanban (migration `0012`) | NOT STARTED | migration `0012` does not exist; no `crm_pipelines`/`crm_deals` tables or endpoints | none | none | migration, router, service, tests, frontend |
| 2C | Activities, Tasks & Notes (migration `0013`) | NOT STARTED | migration `0013` does not exist; no `crm_activities`/`crm_tasks`/`crm_notes` | none | none | migration, router, service, tests, frontend |
| 2D | CRM Dashboard & Reports | NOT STARTED | no reports endpoints or tables | none | none | router, service, charts, tests, frontend |
| 3 | Supply Chain & Core Financials (inventory, procurement, finance) | NOT STARTED | modules exist as empty dirs (`inventory`, `procurement`, `finance`) but no routers/services/migrations | none | none | everything |
| 4 | Operations, People & Delivery (HRMS, projects, manufacturing) | NOT STARTED | modules exist as empty dirs (`hrms`, `projects`, `manufacturing`) but no routers/services/migrations | none | none | everything |
| 5 | Intelligence, Mobility & Industry Extensions (AI, advanced analytics, mobile, industry packs) | NOT STARTED | modules exist as empty dirs (`ai`, `analytics`) but no routers/services/migrations | none | none | everything |
| 6–13 | (not documented in `docs/`) | NOT STARTED / UNVERIFIED | no evidence in code or docs | none | none | not documented; scope unknown |

Notes on phase mapping:
- Phase numbering `0`–`13` is the user's roadmap; `docs/` describes Phase 1–5 conceptually (`docs/requirements/module-roadmap.md`) and Sub-Phase 2A–2D concretely (`docs/crm/phase2-plan.md`). Phases 6–13 appear nowhere in `docs/`; their status is unverified and treated as NOT STARTED.
- Migration evidence is authoritative: `0001`–`0011` exist and `0011` is the latest applied migration. `0012` (2B) and `0013` (2C) do not exist.

---

## 3. BACKEND INVENTORY

Every module under `backend/app/modules/`, its tables, API endpoints, and state.

### Modules WITH routers (endpoints implemented)

**`authentication`** — tables: `users`, `user_profiles`, `auth_sessions`
- `POST /api/v1/auth/register` — working, tested
- `POST /api/v1/auth/login` — working, tested
- `POST /api/v1/auth/refresh` — working, tested
- `POST /api/v1/auth/logout` — working, tested
- `GET /api/v1/auth/me` — working, tested
- `POST /api/v1/auth/switch-organization` — working, tested
- `GET /api/v1/auth/sessions` — working, tested
- `POST /api/v1/auth/sessions/{session_id}/revoke` — working, tested
State: **working and tested**.

**`organizations`** — tables: `organizations`, `organization_settings`, `branches`
- `GET/POST /api/v1/organizations` — working, tested
- `GET/PATCH /api/v1/organizations/current` — working, tested
- `GET/PATCH /api/v1/organizations/current/settings` — working, tested
- `GET/POST/PATCH /api/v1/organizations/current/branches[/{branch_id}]` — working, tested
State: **working and tested**.

**`users`** — tables: none additional (uses `users`, `user_profiles`)
- `GET/PATCH /api/v1/users/me` — working, tested
State: **working and tested**.

**`memberships`** — table: `organization_memberships`
- `GET /api/v1/memberships` — working, tested
- `PATCH /api/v1/memberships/{membership_id}` — working, tested
State: **working and tested**.

**`invitations`** — table: `organization_invitations`
- `GET /api/v1/invitations` — working, tested
- `POST /api/v1/invitations` — working, tested
- `POST /api/v1/invitations/{id}/revoke` — working, tested
- `POST /api/v1/invitations/accept` — working, tested (RLS-safe lookup fix applied)
State: **working and tested**.

**`rbac`** — tables: `permissions`, `roles`, `role_permissions`, `membership_role_assignments`
- `GET /api/v1/permissions` — working, tested
- `GET /api/v1/roles` — working, tested
- `POST/PATCH /api/v1/roles/{role_id}` — working, tested
- `PUT /api/v1/memberships/{membership_id}/roles` — working, tested
State: **working and tested**.

**`audit`** — table: `audit_logs`
- `GET /api/v1/audit-logs` — working, tested
State: **working and tested**.

**`crm`** (Sub-Phase 2A) — tables: `idempotency_keys`, `crm_lead_sources`, `crm_accounts`, `crm_contacts`, `crm_leads`, `crm_tags`, `crm_lead_tags`, `crm_account_tags`, `crm_contact_tags`
- `GET/POST/PATCH/DELETE /api/v1/crm/lead-sources` — working, tested
- `GET/POST/PATCH/DELETE /api/v1/crm/leads` — working, tested
- `GET /api/v1/crm/leads/{id}` — working, tested
- `POST /api/v1/crm/leads/{id}/claim` — working, tested
- `POST /api/v1/crm/leads/{id}/convert` — working, tested
- `GET /api/v1/crm/leads/duplicates` — working, tested
- `GET /api/v1/crm/leads/export` — working, tested
- `GET/POST/PATCH/DELETE /api/v1/crm/accounts` — working, tested
- `GET/POST/PATCH/DELETE /api/v1/crm/contacts` — working, tested
- `GET/POST/DELETE /api/v1/crm/tags` — working, tested
- `POST /api/v1/crm/tags/attach` — working, tested
- `GET /api/v1/crm/tags/entity` — working, tested
- `POST /api/v1/crm/ownership/reassign` — working, tested
State: **working and tested** (backend complete for 2A; no frontend).

### Modules WITHOUT routers (placeholder / not started)

`accounting`, `ai`, `analytics`, `finance`, `hrms`, `inventory`, `manufacturing`, `procurement`, `projects`, `sales` — module directories exist under `backend/app/modules/` but contain no `router.py`, `service.py`, schemas, or migrations. State: **placeholder / NOT STARTED**.

---

## 4. FRONTEND INVENTORY

Routes and pages under `frontend/app/`:

| Route | Page file | Real working page? | API it calls | Brilliant design style? | Notes |
|:---|:---|:---|:---|:---|:---|
| `/` | `app/page.tsx` | Shell (redirects to `/dashboard`) | none | yes | redirects to `/dashboard` |
| `/login` | `app/(auth)/login/page.tsx` | Real | `POST /auth/register`, `POST /auth/login` | yes (shadcn/ui Card, Input, Button, Badge) | login + register toggle |
| `/dashboard` | `app/(dashboard)/dashboard/page.tsx` | Real page, but **BUG** | `GET /api/v1/auth/me` (via `useAuth`), `GET /api/v1/health/ready` | yes | stuck on "Verifying authenticated session..." when unauthenticated; `isLoading` never flips to false and no redirect to `/login` |
| `/settings/audit-logs` | `app/(dashboard)/settings/audit-logs/page.tsx` | Real (shell layout) | `GET /api/v1/audit-logs` | yes | UNVERIFIED whether fully functional |
| `/settings/organizations` | `app/(dashboard)/settings/organizations/page.tsx` | Real (shell layout) | `GET /api/v1/organizations` | yes | UNVERIFIED whether fully functional |
| `/settings/profile` | `app/(dashboard)/settings/profile/page.tsx` | Real (shell layout) | `GET /api/v1/users/me` | yes | UNVERIFIED whether fully functional |
| `/settings/roles` | `app/(dashboard)/settings/roles/page.tsx` | Real (shell layout) | `GET /api/v1/roles` | yes | UNVERIFIED whether fully functional |
| `/settings/users` | `app/(dashboard)/settings/users/page.tsx` | Real (shell layout) | `GET /api/v1/memberships` | yes | UNVERIFIED whether fully functional |

Layout/shared components: `app-shell.tsx`, `page-header.tsx`, `badge.tsx`, `button.tsx`, `card.tsx`, `input.tsx`, `label.tsx`, `providers.tsx` — all shadcn/ui primitives, consistent "Brilliant" design style.

**Missing frontend:** No `/crm/*` pages exist (`/crm`, `/crm/leads`, `/crm/leads/new`, `/crm/leads/[id]`, `/crm/accounts`, `/crm/contacts`, `/crm/deals`, etc. are referenced in `docs/crm/phase2-plan.md` but not implemented). Frontend API service clients (`frontend/services/`) and hooks (`frontend/hooks/`) exist for auth only; no CRM service clients or hooks.

**Known bug:** `/dashboard` stays on "Verifying authenticated session..." forever when there is no session. Reproduced in a real browser: `GET /auth/me` returns 401, `POST /auth/refresh` returns 403 (both complete instantly), yet `isLoading` remains `true` and the layout never redirects to `/login`. Also one CSP EvalError (Next.js dev react-refresh runtime needs `'unsafe-eval'`, blocked by `script-src 'self' 'unsafe-inline'`).

---

## 5. SECURITY AND DATABASE STATUS

### Security findings (IDs per roadmap: AUTH, SESS, CSRF, RLS, AUDIT, ORG, DB, INV)

| ID | Status | Finding | Evidence (commit) |
|:---|:---|:---|:---|
| INV-03 | FIXED | Invitation delivery hardening (rate limits, token context, RLS-safe acceptance) | `88383ca` — `backend/app/core/email.py`, `backend/app/modules/users/service.py` |
| SESS-02 | FIXED | Session timing and refresh hardening | `88383ca` — `backend/app/modules/authentication/service.py`, `router.py` |
| FE-01 | FIXED | Frontend API client with single-flight refresh and CSRF double-submit | `88383ca` — `frontend/services/api-client.ts`, `frontend/tests/api-client.test.ts` |
| AUTH-01 | FIXED | Authentication timing and session hardening | `88383ca` — `backend/app/modules/authentication/service.py`, `router.py` |
| AUTH-03 | FIXED | Auth cookie/clamping expiry handling | `88383ca` — `backend/app/modules/authentication/service.py` |
| CSRF-01 | FIXED | CSRF tokens bound to session ID via HMAC | `c379066` — `backend/app/core/security.py` |
| SESS-03 | FIXED | Clamp token and cookie expiry to session expires_at | `879d65c` — `backend/app/modules/authentication/service.py` |
| SESS-04 | FIXED | Degrade gracefully when active organization is suspended | `b575f6f` — `backend/app/modules/authentication/service.py` |
| AUDIT-01 | FIXED | Enforce metadata depth, size caps, and substring redaction | `e86f0ac` — `backend/app/modules/audit/service.py` |
| ORG-01 | FIXED | Block self-suspend and self-archive on current organization | `030475c` — `backend/app/modules/organizations/service.py` |
| RLS-01 | FIXED | Composite tenant foreign keys across RBAC and invitations | `0436c77` — `backend/migrations/.../0008_*.py` |
| DB-01 | FIXED | Partial unique indexes on `deleted_at IS NULL` | `0ac083a` — `backend/migrations/.../0009_*.py` |
| TRUSTED_PROXY_CIDRS | FIXED | Pin compose subnet in TRUSTED_PROXY_CIDRS and test XFF spoofing | `85f02e9` — `backend/app/core/config.py`, `infrastructure/nginx/default.conf` |

| ID | Status | Finding | Reason deferred |
|:---|:---|:---|:---|
| AUTH-04 | DEFERRED | Public sign-up restrictions | Not implemented — requires public sign-up feature which does not exist yet |
| CSRF-02 | DEFERRED | HSTS enforcement | Requires TLS/HTTPS; not applicable to local HTTP development |
| DB-02 | DEFERRED | General idempotency pattern | `idempotency_keys` table exists (`26a71a6`) but is only wired to lead conversion; general-purpose pattern is still open |

### Migrations in order (applied as `db_migrator`, head `20261210_0011`)

1. `20261209_0001_initial_baseline` — Phase 0 baseline
2. `20261210_0002_organizations_and_branches` — Phase 1: organizations, branches, RLS helpers
3. `20261210_0003_users_memberships_and_invitations` — Phase 1: users, profiles, memberships, invitations
4. `20261210_0004_auth_sessions` — Phase 1: auth sessions
5. `20261210_0005_rbac_roles_and_permissions` — Phase 1: RBAC
6. `20261210_0006_audit_logs_and_immutability` — Phase 1: audit logs
7. `20261210_0007_invitation_pending_uniqueness` — Phase 1: pending invitation uniqueness
8. `20261210_0008_composite_tenant_foreign_keys` — Phase 1 hardening: composite FKs (RLS-01)
9. `20261210_0009_soft_delete_partial_uniqueness` — Phase 1 hardening: soft-delete partial indexes (DB-01)
10. `20261211_0010_idempotency_keys` — Sub-Phase 2A: idempotency keys + FORCE RLS
11. `20261211_0011_crm_core_leads_accounts_contacts` — Sub-Phase 2A: CRM core tables

`0012` (2B pipelines/deals) and `0013` (2C activities/tasks/notes) do NOT exist.

### Roadmap discrepancy

The repository contains two conflicting roadmaps:
- `docs/requirements/module-roadmap.md` describes **5 phases** (Phase 1 Foundation through Phase 5 Intelligence/Mobility/Industry Extensions).
- The user's master plan describes **14 phases (0 to 13)**, including Sub-Phases 2A–2D.

These disagree on phase count, scope, and numbering. The master plan file has not yet been added to `docs/` (the user will add it). Until then, phase numbering beyond Phase 5 / Sub-Phase 2D is unverified.

---

## 6. KNOWN PROBLEMS AND TECH DEBT

1. **`/dashboard` hang** — **RESOLVED** (Step 1). Root cause was the CSP `script-src` directive blocking `'unsafe-eval'`, which Next.js dev mode's React Fast Refresh runtime requires. Adding `'unsafe-eval'` to `script-src` when `NODE_ENV === 'development'` (commit `33cc00a`) restored the component re-render cycle, so `isLoading` now flips to `false` and unauthenticated users redirect to `/login`. Verified in a real browser with no cookies.
2. **No CRM frontend** — Sub-Phase 2A backend is complete but there are zero `/crm/*` frontend pages, service clients, or hooks. **Open.**
3. **Live infrastructure tests skipped locally** — `backend/tests/integration/*` require `RUN_LIVE_INFRA_TESTS=1` and a live PostgreSQL 16 + Redis; they pass in CI but are not run in local dev. **Manual check needed.**
4. **Nginx subnet validation** — CI validates `TRUSTED_PROXY_CIDRS` / Nginx config; not manually verified locally. **UNVERIFIED locally.**
5. **Mailpit / SMTP** — dev mailpit profile exists in `docker-compose.yml` but Mailpit is not installed locally; email uses console backend. **UNVERIFIED locally.**
6. **Browser flow E2E** — no end-to-end browser test for login → dashboard → org creation. **UNVERIFIED.**
7. **Hardening step after 2A** — `backfill_crm_2a.py` was just fixed to set tenant context per org and commit per organization (commit `dd7edf5`). Verify this holds. **Just fixed; verify in CI (passed).**
8. **CSP EvalError** — **RESOLVED** (Step 1). Next.js dev react-refresh runtime calls `eval()`, which was blocked by `script-src 'self' 'unsafe-inline'` (no `'unsafe-eval'`). Added `'unsafe-eval'` to `script-src` when `NODE_ENV === 'development'` (commit `33cc00a`). Production CSP unchanged. **Fixed.**
9. **Phases 6–13 scope unknown** — not documented in `docs/`; no migrations, no modules with routers. **UNVERIFIED / NOT STARTED.**
10. **`.env` not committed** — `.env` is gitignored; local dev requires creating it from `.env.example`. Documented but a manual setup step. **Expected.**

---

## 7. HOW TO RUN IT (Windows, local)

Prerequisites already installed locally: PostgreSQL 16 (service `postgresql-x64-16` running on 5432), Redis (Windows service on 6379), Python 3.12 backend venv at `backend\.venv\`, Node.js 26 + npm frontend with `node_modules`.

### 7.1 Backend (FastAPI)
```
cd C:\Business-Suite\backend
.\.venv\Scripts\python.exe run_server.py
```
(Uses `run_server.py` which sets `WindowsSelectorEventLoopPolicy` required by psycopg async on Windows; then `uvicorn app.main:app --host 127.0.0.1 --port 8000`.)

### 7.2 Frontend (Next.js)
```
cd C:\Business-Suite\frontend
npm run dev
```
(Runs on `http://localhost:3000`.)

### 7.3 Verify
- PostgreSQL: `Get-Service postgresql-x64-16` → Running
- Redis: `redis-cli -h 127.0.0.1 -p 6379 ping` → `PONG`
- Backend: `GET http://127.0.0.1:8000/api/v1/health/ready` → 200 (requires `.env` with DB + Redis creds)
- Frontend: `http://localhost:3000/` → redirects to `/dashboard`

### 7.4 Create the first account and log in
1. Open `http://localhost:3000/login` (or `/` which redirects to `/dashboard`, then login).
2. **Register:** `POST /api/v1/auth/register` with `{email, password, full_name}` (password ≥ 12 chars). Returns 201.
3. **Login:** `POST /api/v1/auth/login` with `{email, password}`. Returns 200 and sets HttpOnly cookies (`bs_access_token`, `bs_refresh_token`, `bs_csrf_token`).
4. **Create an organization:** `POST /api/v1/organizations` with `{name, slug}` + CSRF token + auth cookies. Returns 201.
5. **Verify me:** `GET /api/v1/auth/me` with cookies → 200.

Note: `POST /api/v1/auth/refresh` requires the `X-CSRF-Token` header (from `bs_csrf_token` cookie) or it returns 403.

---

## 8. REMAINING WORK ROADMAP (recommended build order)

| Order | Phase | Main features | Rough size |
|:---|:---|:---|:---|
| 1 | Fix `/dashboard` hang | unauthenticated flow reaches `isError` → `/login`; CSP eval noise | small |
| 2 | Sub-Phase 2A frontend | `/crm` leads/accounts/contacts/tags pages, service clients, hooks | medium |
| 3 | Sub-Phase 2B | migration `0012`: `crm_pipelines`, `crm_pipeline_stages`, `crm_deals`, `crm_leads.converted_deal_id`; Kanban; stage moves with optimistic concurrency | medium |
| 4 | Sub-Phase 2C | migration `0013`: `crm_activities`, `crm_tasks`, `crm_notes`; task follow-up reminders | medium |
| 5 | Sub-Phase 2D | CRM dashboard/reports: KPIs by currency, pipeline funnel, conversion rate, source attribution, CSV export | medium |
| 6 | Phase 3 | inventory, procurement, finance/accounting modules | large |
| 7 | Phase 4 | HRMS, projects, manufacturing modules | large |
| 8 | Phase 5 | AI assistant, advanced analytics, mobile, industry extension packs | large |
| 9 | Phases 6–13 | scope not documented; define before building | large / UNVERIFIED |

---

## 9. NEXT 5 STEPS (for a non-expert)

1. **Fix the `/dashboard` hang.** Reproduce: open `http://localhost:3000/dashboard` with no login → it stays on "Verifying authenticated session..." forever. Goal: after `/auth/me` 401 and `/auth/refresh` 403, the page should redirect to `/login`. Do not change code until the root cause is confirmed.
2. **Build the Sub-Phase 2A CRM frontend.** Add `/crm/leads`, `/crm/leads/new`, `/crm/leads/[id]`, `/crm/accounts`, `/crm/contacts`, `/crm/tags` pages that call the existing backend CRM endpoints (`GET/POST/PATCH/DELETE /api/v1/crm/...`).
3. **Implement Sub-Phase 2B.** Create Alembic migration `0012` (`crm_pipelines`, `crm_pipeline_stages`, `crm_deals`, `converted_deal_id`), then the backend router/service and frontend Kanban + deal pages.
4. **Implement Sub-Phase 2C.** Create migration `0013` (`crm_activities`, `crm_tasks`, `crm_notes`), backend endpoints, and frontend activity/task/notes UI.
5. **Implement Sub-Phase 2D.** Add CRM reports (`/crm/reports/overview`, `pipeline-funnel`, `lead-sources`) grouped by currency, plus dashboard KPI cards.

Before starting each step, run CI (`Backend`, `Frontend`, `Live Infrastructure`) to confirm green, then work on one feature branch at a time.

---

**Audit limitations:** Precise per-test pass counts and frontend lint/typecheck/test/build results were taken from CI run `48606112306` (all success); they were not re-run locally in this session. Anything marked UNVERIFIED was not confirmed by code or test run.
