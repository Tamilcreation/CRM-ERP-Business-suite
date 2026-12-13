# Windows Local Development Troubleshooting

Common issues when running Business Suite locally on Windows 11 / PowerShell with PostgreSQL 16 and Redis.

## 1. `ProactorEventLoop` / `psycopg.InterfaceError`

**Symptom:**
`alembic upgrade head`, `GET /api/v1/health/ready`, or auth requests fail with:
`Psycopg cannot use the 'ProactorEventLoop' to run in async mode.`

**Cause:**
On Windows with Python 3.12+, `asyncio` defaults to `ProactorEventLoop` (and `uvicorn` 0.56+ also picks `ProactorEventLoop` when started directly without a custom `loop_factory`), which `psycopg` async does not support.

**Fix:**
Always start the backend using `python run_server.py` (which uses `app.core.windows_loop.selector_event_loop_factory`) instead of calling `uvicorn app.main:app` directly. For migrations and scripts, run from `backend\.venv\Scripts\python.exe -m alembic upgrade head` (already guarded in `migrations/env.py`).

## 2. `database: unavailable` on `/api/v1/health/ready`

**Checks:**
1. Verify PostgreSQL 16 is listening on port `5432`:
   ```powershell
   Test-NetConnection 127.0.0.1 -Port 5432
   ```
2. Confirm `.env` exists at the repository root (copied from `.env.example`) and `DATABASE_URL` / `APP_DB_PASSWORD` / `MIGRATION_DB_PASSWORD` match the `app_runtime` and `db_migrator` roles in PostgreSQL.
3. Confirm migrations are at head:
   ```powershell
   cd backend
   .\.venv\Scripts\python.exe -m alembic current
   .\.venv\Scripts\python.exe -m alembic upgrade head
   ```

## 3. Port `8000` Already in Use

**Symptom:**
`[Errno 10048] error while attempting to bind on address ('127.0.0.1', 8000)`

**Fix:**
Find and stop the existing process on port `8000`, or override `BACKEND_PORT` in `.env` / PowerShell:

```powershell
# Inspect process holding port 8000
Get-NetTCPConnection -LocalPort 8000 -State Listen | Select-Object OwningProcess

# Or run on an alternate port
$env:BACKEND_PORT = "8001"
python run_server.py
```

## 4. `'redis-cli' is not recognized`

**Cause:**
Windows Redis builds (or WSL/Memurai/service installs) may not add `redis-cli` to the global `PATH`.

**Fix:**
Verify Redis connectivity directly from PowerShell or Python without `redis-cli`:

```powershell
Test-NetConnection 127.0.0.1 -Port 6379
```

Or use the backend virtual environment:

```powershell
cd backend
.\.venv\Scripts\python.exe -c "import redis; print(redis.Redis.from_url('redis://localhost:6379/0').ping())"
```

## 5. Provisioning `tenant_discovery` & Deployment Order

Celery Beat dispatches per-tenant quotation expiry (`sales.expire_overdue_quotations_for_tenant`) and idempotency cleanup (`crm.cleanup_expired_idempotency_keys_for_tenant`) by discovering active organizations via the dedicated read-only `tenant_discovery` PostgreSQL role (`NOSUPERUSER`, `BYPASSRLS`, `default_transaction_read_only = on`, granted `SELECT (id, status, deleted_at)` on `public.organizations` only).

### Local / Existing Database Provisioning (Run Once)

Ensure `.env` defines strong passwords for `POSTGRES_PASSWORD` (bootstrap admin) and `TENANT_DISCOVERY_DB_PASSWORD`, then run from the repository root:

```powershell
powershell -ExecutionPolicy Bypass -File scripts/provision-tenant-discovery.ps1
```

This runs [provision-tenant-discovery.sql](../../scripts/provision-tenant-discovery.sql) using your bootstrap admin credentials without modifying Alembic migrations (`0001`–`0014`) or `app_runtime` privileges, and never prints passwords.

### Production / Staging Deployment Order

1. **Provision role (bootstrap admin):** Initialize roles on fresh databases (`database/schemas/001_init_roles.sh`) or run `scripts/provision-tenant-discovery.ps1` / `scripts/provision-tenant-discovery.sql` on existing databases.
2. **Migrate (`db_migrator`):** Run `alembic upgrade head`. *(On brand-new databases where `organizations` did not exist before step 2, re-run `scripts/provision-tenant-discovery.sql` immediately after migrating so `SELECT (id, status, deleted_at) ON public.organizations` is granted.)*
3. **Seed permission catalog:** `python -m app.scripts.backfill_sales_2e --catalog-only`
4. **Deploy:** Start FastAPI and Celery Beat/workers.
5. **Backfill active tenants:** `python -m app.scripts.backfill_sales_2e --all-orgs`
