# Project status

Baseline verified on 11 December 2026 at `02d3572` on `main`. [CI run 48836696038](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/48836696038) passed for this commit.

## Delivery status

| Phase | Status | Repository evidence |
| --- | --- | --- |
| 0 | DONE | Alembic baseline migration 0001. |
| 1 | DONE | Foundation migrations 0002 through 0009, authentication, organizations, memberships, RBAC, invitations and audit. |
| 2A backend | DONE | Migrations 0010 and 0011, leads, sources, accounts, contacts, tags, ownership, conversion and lead CSV export. |
| 2A frontend | DONE in code | Lead list, detail, new and edit routes under `/crm/leads`. Contacts use `/crm/contacts` and companies use `/crm/accounts`, each with list and detail pages. The `/crm/settings` page manages lead sources and tags. Frontend Jest tests cover these pages. Browser functional checks passed. Responsive layout findings remain open. |
| 2B backend | DONE | Migration 0012, pipelines and stages, deals, Kanban, close and reopen, deal CSV export, lead conversion with a deal, account and contact guards, deal reassignment and the tenant backfill script. |
| 2B frontend | DONE in code | Pipeline settings, deals list and Kanban, create and detail pages, lead conversion with deals, and tenant-scoped navigation and cache. Browser functional checks passed. Responsive layout findings remain open. |
| 2C | NOT STARTED | Activities, tasks and notes. |
| 2D | NOT STARTED | CRM dashboard and reports. |
| 3 through 13 | NOT STARTED | Later roadmap phases. |

## 2B backend history

| Commit | Change |
| --- | --- |
| `c5e7faa` | Finalized the 2B plan decisions. |
| `7623b2b` | Added permissions, default role mappings and the backfill hook. |
| `040958c` | Added migration 0012 and pipeline and deal models. |
| `a2f9bb0` | Updated the expected Alembic head in tests. |
| `b6e6a09` | Added pipeline, stage, deal, Kanban, close, reopen and export operations. |
| `5368db8` | Extended lead conversion, account and contact guards, and deal reassignment. |
| `02d3572` | Added live PostgreSQL RLS, concurrency and backfill tests. |

Existing tenants have a backfill entry point at `backend/app/scripts/backfill_crm_2b.py`.

## 2B frontend and follow-up commits

CI covered the permission changes, frontend updates, and test fixture fix. [Backend permission CI](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/48853024844) ? [Frontend and test fixture CI](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/48932505303)

| Commit | Change |
| --- | --- |
| `31f1f8e` | Deal owner clearing, no-op PATCH behavior, and strict request validation. |
| `2c46914` | Pipeline and stage settings. |
| `9c688c6` | Deal list, Kanban, deal forms, and tenant cache isolation. |
| `b0a54fb` | Lead conversion with an optional deal. |
| `4aedab4` | Tag attachment follows per-record update permissions. |
| `f4372fe` | Deal writers can read pipeline and stage definitions. |
| `aa46f16` | Deal read-all roles can list active tenant owners. |
| `23464ca` | CRM controls follow endpoint permissions, including create-only deal workflows. |
| `2b6f84d` | SQLite CRM fixtures use in-process authentication fallbacks to avoid leaking Redis pools across event loops. |

## 2B decisions

- Direct deal creation (`POST /crm/deals`, `crm:deals:create`) accepts an optional `Idempotency-Key`. The frontend sends one per submit intent. Lead conversion (`POST /crm/leads/{id}/convert`, `crm:leads:convert`) requires the header. Conversion with a deal also requires `crm:deals:create`.
- Deal CSV export requires `crm:deals:export`, granted to Organization Admin and Sales Manager only. Pipeline settings require `crm:pipelines:manage`.
- Cross-pipeline transfer uses `crm:deals:update` and applies only to open deals. It requires an open destination stage and the expected deal version.
- Sales Reps have `crm:deals:close` for their own deals. They cannot reopen them. Only Organization Admin and Sales Manager have `crm:deals:reopen`.
- When a linked contact has an account, that account must match the deal's `account_id`.

## Open verification risks

- Browser QA on 12 December 2026 passed steps 1 through 20. Step 21 failed for page overflow, sidebar wrapping, and clipped controls on the Deals board at all tested widths and on Pipelines, Leads, and Organizations at 390 px.
- Chromium rejected the native organization slug validation pattern. Valid organization creation passed. The alternate-port dev setup also hit the frontend CSP before testing continued on port 8000. [Browser QA report](qa/2a-2b-browser-test.md)
- Local verification depends on the local `.env`, Redis test state, and PostgreSQL extensions, including pgvector. The combined SQLite and live 2B test run passed with a separate local Redis database after isolating the SQLite fixtures.
- Deal-only custom roles need the corresponding account or contact read permission to use those optional directory lookups.

The CRM roadmap and 2B frontend contract are in [the Phase 2 plan](crm/phase2-plan.md) and [section 8 of the 2B plan](crm/phase2b-plan.md#8-api-design-audit-events-frontend-testing--migration-plan).
