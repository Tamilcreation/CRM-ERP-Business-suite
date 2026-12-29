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
.\scripts\demo-export-images.ps1 -OutDir demo-bundle-8bc1ff3 -ImageTag 8bc1ff3

# On target laptop: verify checksums & load images
.\scripts\demo-import-images.ps1 -BundleDir .\demo-bundle-8bc1ff3

# Start strictly offline (from repo root)
.\scripts\demo-start.ps1 -NoBuild -PullNever -ImageTag 8bc1ff3

# Or start directly from the extracted offline bundle directory
cd .\demo-bundle-8bc1ff3
.\scripts\demo-import-images.ps1 -BundleDir .
.\scripts\demo-start.ps1 -NoBuild -PullNever -ImageTag 8bc1ff3
```

### Docker Requirements (Target Machine)
- Docker Desktop (Windows/macOS) or Docker Engine + Compose v2 (Linux) with at least **4 GB RAM** allocated and **3 GB free disk**.
- No internet access required after extracting the bundle.

---

## 5. Latest Verification (`8bc1ff3` — Phases 0 through 3D-3b, Default Ports `13000`/`18000`)

- **Verified runtime commit & CI:** `8bc1ff3` (`build(docker): add backend and frontend .dockerignore exclusions`; builds on `27ec951` [CI `52574051347`](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/52574051347) and `e8d6c0e` [CI `52575837646`](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/52575837646)) — [CI run `52579858951`](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/52579858951) **3/3 GREEN** (Frontend `1m33s`, Backend `2m30s`, Live PostgreSQL `5m48s`).
- **Build-context fix verified:** Added `backend/.dockerignore` (`3.23 MB → 29.28 kB`) and `frontend/.dockerignore` (`1.03 GB → 16.41 kB`, clean build `8m10s → 2m26s`). Prevents host `node_modules/`, `.next/`, `.venv/`, caches, and `.env*` from entering Docker builds.
- **Bundle `demo-bundle-8bc1ff3`:** **`355.5 MB`**, `12` files, `FORBIDDEN_FILES=0`, `14/14` checked secret values absent from tar, `bs-demo-images.tar` = `372,767,744` bytes (SHA-256 `b63dafecb9433e28186aba64469414c97bd35c644b5cf286e16d98af400d6031`).
  - `bs-demo-backend:8bc1ff3`: `sha256:2d67e33616a531615d1a75f37311c502a71f4433fb3833918e5940a44d3b208c`
  - `bs-demo-frontend:8bc1ff3`: `sha256:b7cd7ed89fc51811e6aa65dc02423e51e71997b7c89863fd0cf8dec8a0ba00a8` (baked CSP `connect-src 'self' http://127.0.0.1:18000`, chunk URL `http://127.0.0.1:18000`)
- **Bootstrap & Backfills (all idempotent, fail-closed `business_suite_demo` only):**
  - Alembic `upgrade head` through `20261228_0022` (`0001 → 0022`), all 10 catalog backfills (`2D`–`3D-3b`), all 13 tenant backfills (`2A`–`3D-3b`) for **Apex Industrial Demo** (`INR`/GST) & **Northwind Services Demo** (`USD`/non-GST).
- **Real Chromium verification on EXACT default ports `13000`/`18000` (`20/20` empty-volume + `20/20` post-restart):**
  - Loaded exact `demo-bundle-8bc1ff3` with `--no-build --pull never` in isolated project `bs-demo-8bc-check` (override limited strictly to project name, temporary env file, and non-conflicting subnet `172.31.0.0/24` + `TRUSTED_PROXY_CIDRS`; **zero port or API URL overrides**).
  - All browser API requests targeted exact `http://127.0.0.1:18000`; **`0` CSP violations**, **`0` console/page/5xx errors**.
  - All 6 `.businesssuite.app` demo logins passed in Chromium (`admin`, `sales.manager`, `sales.rep`, `readonly`, `billing`, `accountant`).
  - Verified `/finance/receipts` (`DEMO-UTR-RC-10000`, `DEMO-UTR-RC-8000`), `/finance/supplier-payments` (`DEMO-UTR-SP-5000`, `DEMO-UTR-SP-6000`), and `/finance/reconciliation` UI (no stale 3D-3b banner).
  - Exact `0.00` variance tie-outs: `Inventory 1300 = 48000.00` (`1310 = 0.00`), `GRNI 2150 = 0.00`, `AR 1200 = 3275.00`, `Customer Advances 2410 = 2100.00`, `AP 2100 = 4440.00`, `Supplier Advances 1410 = 2000.00`, Trial Balance `316965.00 / 316965.00`.
  - Tenant isolation (`sales.rep` restricted to Apex only, Northwind `0/0` & cross-tenant `GET` `404`). SoD kept ON (`self_post=false`). Zero duplicate seed records after stop/restart.
- **Preserved fallback bundles & running stack:** Original `bs-demo` (`e8371ff`) volumes and `.env.demo` preserved and restarted cleanly; fallback bundles `demo-bundle` (`e8371ff`) and `demo-bundle-27ec951` remain intact.
- **Known limitations:**
  - `scripts/demo-start.ps1` hardcodes `-p bs-demo` and `.env.demo`, so isolated parallel testing used `docker compose -p bs-demo-8bc-check` directly with a subnet override (`172.31.0.0/24`).
  - Synthetic demo data only; statutory GST logic requires **qualified CA review**, and **Delivery/COGS** does not exist yet.

## 6. Previous Verification (`e8371ff`)

- **Verified commit & CI:** `e8371ff` ([CI run `51081984504`](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/51081984504) green). Existing `bs-demo` volumes and fallback bundle `demo-bundle` remain preserved pending separate approval.
