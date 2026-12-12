# Backend Application

Python + FastAPI modular monolith for **Business Suite**.

## Windows Local Setup (PowerShell)

On Windows with Python 3.12+, `psycopg` async cannot run on the default `ProactorEventLoop`, so use `python run_server.py` (which configures `WindowsSelectorEventLoopPolicy`) instead of calling `uvicorn` directly.

```powershell
# From repository root (once):
Copy-Item .env.example .env

# In backend/:
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
alembic upgrade head
python run_server.py
```

In a second PowerShell window, start the Next.js frontend:

```powershell
cd frontend
npm install
npm run dev
```

## Configuration

`run_server.py` reads `BACKEND_HOST` (default `127.0.0.1`), `BACKEND_PORT` (default `8000`), and `BACKEND_RELOAD` (default `false`) from `.env` or environment variables via `app.core.config.get_settings()`.

## CRM 2B backfill

Run this from `backend/` after applying the migrations.

```powershell
python -m app.scripts.backfill_crm_2b --all-orgs
# For an explicitly selected organization:
python -m app.scripts.backfill_crm_2b --tenant-id <ORG_UUID>
```

For `--all-orgs`, configure `POSTGRES_USER` and `POSTGRES_PASSWORD` for a
database bootstrap role that can read across tenants under FORCE RLS. The
command uses those credentials in a read-only transaction on the database
targeted by the migration connection. It selects active, non-deleted
organization IDs and fails if PostgreSQL cannot return the complete list or if
the list is empty.

The migration connection seeds the global catalog and commits each organization
with its own transaction-local tenant context. The output reports how many
organizations were processed and how many permissions, roles, grants, and
pipelines were added. Subsequent runs still count processed organizations and
show zero additions when the data is current.

## Quality Checks

```powershell
python -m ruff check app tests migrations
python -m mypy app
python -m pytest -v
python -m alembic history
```
