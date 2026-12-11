# Project status

Baseline verified on 11 December 2026 at `02d3572` on `main`. [CI run 48836696038](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/48836696038) passed for this commit.

## Delivery status

| Phase | Status | Repository evidence |
| --- | --- | --- |
| 0 | DONE | Alembic baseline migration 0001. |
| 1 | DONE | Foundation migrations 0002 through 0009, authentication, organizations, memberships, RBAC, invitations and audit. |
| 2A backend | DONE | Migrations 0010 and 0011, leads, sources, accounts, contacts, tags, ownership, conversion and lead CSV export. |
| 2A frontend | IMPLEMENTED | Lead list, detail, new and edit routes under `/crm/leads`. Contacts use `/crm/contacts` and companies use `/crm/accounts`, each with list and detail pages. The `/crm/settings` page manages lead sources and tags. Frontend Jest tests cover these pages. Browser verification remains open. |
| 2B backend | DONE | Migration 0012, pipelines and stages, deals, Kanban, close and reopen, deal CSV export, lead conversion with a deal, account and contact guards, deal reassignment and the tenant backfill script. |
| 2B frontend | NOT STARTED | Pipeline settings and deal routes are the next deliverables at this baseline. |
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

## 2B decisions

- Direct deal creation (`POST /crm/deals`, `crm:deals:create`) accepts an optional `Idempotency-Key`. The frontend sends one per submit intent. Lead conversion (`POST /crm/leads/{id}/convert`, `crm:leads:convert`) requires the header. Conversion with a deal also requires `crm:deals:create`.
- Deal CSV export requires `crm:deals:export`, granted to Organization Admin and Sales Manager only. Pipeline settings require `crm:pipelines:manage`.
- Cross-pipeline transfer uses `crm:deals:update` and applies only to open deals. It requires an open destination stage and the expected deal version.
- Sales Reps have `crm:deals:close` for their own deals. They cannot reopen them. Only Organization Admin and Sales Manager have `crm:deals:reopen`.
- When a linked contact has an account, that account must match the deal's `account_id`.

## Open verification risks

Local test failures have been attributed to Redis state, local `.env` configuration and a missing PostgreSQL pgvector extension. The green CI result above applies to the CI environment. The 2A browser test has yet to be confirmed.

The CRM roadmap and 2B frontend contract are in [the Phase 2 plan](crm/phase2-plan.md) and [section 8 of the 2B plan](crm/phase2b-plan.md#8-api-design-audit-events-frontend-testing--migration-plan).
