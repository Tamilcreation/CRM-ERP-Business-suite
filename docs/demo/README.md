# Business Suite — Portable Interview Demo Runbook (`bs-demo`)

> [!WARNING]
> **Synthetic Demo Data & CA Review Gate:** Every financial journal, tax rate (`DEMO18`), invoice, credit note, and GSTIN created by `seed_demo.py` is **synthetic demonstration data only**. Statutory GST logic **requires qualified Chartered Accountant (CA) review before production use**.

---

## 1. Isolation Guarantees

- **Compose project:** `bs-demo` (`docker-compose.demo.yml`, `--env-file .env.demo`) — never reads `.env`.
- **Database:** `business_suite_demo` only (`seed_demo.py` fails closed with zero override for `business_suite` or `business_suite_qa`).
- **Network & Volumes:** `172.29.0.0/24`, `bs_demo_postgres_data`, `bs_demo_redis_data`, `bs_demo_minio_data`.
- **Ports (all bound to `127.0.0.1`):**
  - Frontend UI: `http://127.0.0.1:13000`
  - Backend API: `http://127.0.0.1:18000` (`/api/v1/health/ready`)
  - PostgreSQL: `127.0.0.1:15432`
  - Redis: `127.0.0.1:16379`
  - Optional profiles: `proxy` (`nginx` on `:18080`), `worker` (Celery `--concurrency=1`), `storage` (`minio` on `:19000`/`:19001`), `mail` (`mailpit` on `:11025`/`:18025`).

---

## 2. Startup & Shutdown Commands

```powershell
# Default slim profile (postgres, redis, one-shot bootstrap, backend, frontend)
.\scripts\demo-start.ps1

# Optional profiles
.\scripts\demo-start.ps1 -WithWorker -WithProxy -WithMinio -WithMailpit

# Stop (preserves demo volumes)
.\scripts\demo-stop.ps1

# Reset (requires interactive typing DELETE-DEMO-VOLUMES)
.\scripts\demo-stop.ps1 -Reset
```

### Demo Accounts (Password stored in `.env.demo` under `DEMO_USER_PASSWORD`)
- `admin@demo.businesssuite.app` (`Organization Admin` in **Apex Industrial Demo** [INR/GST] & **Northwind Services Demo** [USD/non-GST])
- `sales.manager@demo.businesssuite.app` (`Sales Manager`)
- `sales.rep@demo.businesssuite.app` (`Sales Rep`)
- `readonly@demo.businesssuite.app` (`Read-Only`)
- `billing@demo.businesssuite.app` (`Billing Clerk` — creates/edits drafts, cannot issue)
- `accountant@demo.businesssuite.app` (`Accountant` — posts/issues/voids, respects SoD)

---

## 3. Reverse-Proxy Build Note (`NEXT_PUBLIC_API_BASE_URL`)

`NEXT_PUBLIC_API_BASE_URL` is baked into Next.js at **build time** (including CSP `connect-src`).  
The default image targets `http://127.0.0.1:18000`. If serving behind the optional `nginx` proxy (`http://127.0.0.1:18080`), update `NEXT_PUBLIC_API_BASE_URL=http://127.0.0.1:18080` in `.env.demo` and rebuild `frontend` with `--build`.

---

## 4. Offline Interview Bundle (Export / Import)

```powershell
# Export pinned images + init/config + scripts + SHA256SUMS (zero secrets/DBs)
.\scripts\demo-export-images.ps1

# On target laptop: verify checksums & load images
.\scripts\demo-import-images.ps1 -BundleDir .\demo-bundle

# Start strictly offline (from repo root)
.\scripts\demo-start.ps1 -NoBuild -PullNever -ImageTag e8371ff

# Or start directly from the extracted offline bundle directory
cd .\demo-bundle
.\scripts\demo-import-images.ps1 -BundleDir .
.\scripts\demo-start.ps1 -NoBuild -PullNever -ImageTag e8371ff
```

---

## 5. Latest Verification (`e8371ff`)

- **Verified runtime commit & CI:** `e8371ff` (`fix(demo): bind Next.js standalone to 0.0.0.0 and honor -ImageTag override`) — [CI run `51081984504`](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/51081984504) green across all 3 jobs (Backend, Frontend, Live PostgreSQL RLS/Redis/Celery/Docker/Nginx).
- **Fixes verified:** `HOSTNAME=0.0.0.0` in `infrastructure/docker/frontend.Dockerfile` resolves the container healthcheck (`127.0.0.1:3000/api/health`); `scripts/demo-start.ps1` now applies `-ImageTag` over existing `.env.demo` for all demo services (`backend`, `bootstrap`, `frontend`, `worker`) and waits for both backend readiness and frontend container health.
- **Checks passed (existing preserved volumes + isolated fresh `bs-demo-fresh` offline bundle start with `--no-build --pull never`):**
  - All 6 `.businesssuite.app` demo logins (`admin`, `sales.manager`, `sales.rep`, `readonly`, `billing`, `accountant`)
  - Tenant isolation (`apex_accounts=2`, `northwind_accounts=0`, cross-tenant GET `404`, `sales.rep` switch to Northwind `403`)
  - Sales-to-Invoice (`SO-2026-000001` / `SO-2026-000003` confirmed → draft AR invoice total `1475.00`)
  - Repeated startup & persistence across `demo-stop.ps1` → `demo-start.ps1`
  - Offline bundle audit: 12 files, zero `.env` or DB data, all SHA-256 checksums verified, `manifest.json` pinned to `e8371ff`
- **Known limitations:**
  - Local `bs-demo-backend:e8371ff` was layered from the verified `78453fd` dependency base because local downloads from `files.pythonhosted.org` stalled (~8.9 kB/s) and timed out. `pyproject.toml` is unchanged since `78453fd`, and CI run `51081984504` built both `backend` and `frontend` cleanly from scratch.
  - Default `demo-start.ps1` readiness URLs assume default ports (`13000`/`18000`).
  - Existing `bs-demo` volumes (`bs-demo_bs_demo_postgres_data`, `bs-demo_bs_demo_redis_data`) remain preserved pending separate approval before deletion.
  - Synthetic demo data only; statutory GST logic requires qualified CA review before production use.
