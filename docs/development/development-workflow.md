# Development Workflow

## 1. Repository & Branching Model

- **Main Branch (`main`):** Always deployable, protected by pull request reviews and CI checks.
- **Feature Branches:** Use descriptive prefixes:
  - `feat/<module>-<short-description>`
  - `fix/<module>-<short-description>`
  - `docs/<topic>`
  - `chore/<task>`
- **Small, Scoped PRs:** Keep pull requests focused on a single module capability or architectural improvement.

## 2. API-First Development Lifecycle

1. **Design & Spec:** Update design wireframes (`design/`) and module documentation (`docs/modules/`, `docs/api/`) before coding complex workflows.
2. **Database & Migration:** Model SQLAlchemy 2.0 entities following `database-design-guidelines.md` and generate an Alembic migration.
3. **Backend Module Implementation:** Implement Pydantic v2 schemas, service layer, RBAC permissions, and FastAPI routers under `backend/app/modules/<module>/`.
4. **Tests First / Alongside:** Add unit tests, API integration tests, and tenant-isolation tests under `backend/tests/`.
5. **Frontend Integration:** Generate or synchronize TypeScript types (`frontend/types/`), API service clients (`frontend/services/`), TanStack Query hooks, and shared UI screens (`frontend/modules/`).

## 3. Coding & Quality Standards

- **Backend (Python):** Follow PEP 8, strict type annotations, Ruff/Black formatting, and mypy/pyright static checks.
- **Frontend (TypeScript):** Strict TypeScript mode (`strict: true`), ESLint, Prettier, and reusable `shadcn/ui` primitives.
- **Module Boundaries:** Never import private models or internals across `backend/app/modules/*`; use public module interfaces or domain events.
- **Environment Configuration:** Never hardcode secrets or environment-specific URLs. Use `.env.example` templates and documented configuration variables.

## 4. CI/CD Verification (GitHub Actions)

Every pull request triggers automated checks configured in `.github/workflows/ci.yml`:

- **Backend (`backend/`):** `ruff check app tests migrations`, `mypy app`, `alembic history`, and `pytest` (`test_health.py`, `test_database_connectivity.py`, `test_phase1_platform.py`, plus live `app_runtime` PostgreSQL RLS and Redis/Celery integration tests on CI).
- **Frontend (`frontend/`):** `npm run lint`, `npm run typecheck` (`tsc --noEmit`), `npm test` (Jest), and `npm run build` (Next.js production build).
- **Local Verification Commands:**
  - Backend: `cd backend && .venv/Scripts/python.exe -m pytest`, `python -m ruff check app tests migrations`, `python -m mypy app` (CI/Linux)
  - Frontend: `cd frontend && npm run lint && npm run typecheck && npm test && npm run build`
- **Container & Migration Hygiene:** Alembic revisions live strictly in `backend/migrations/` (run as `db_migrator` via `MIGRATION_DATABASE_URL`), runtime API/workers connect as `app_runtime`, and `.env` files are never committed.
