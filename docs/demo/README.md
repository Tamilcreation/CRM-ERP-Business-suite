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
.\scripts\demo-export-images.ps1 -OutDir demo-bundle-27ec951 -ImageTag 27ec951

# On target laptop: verify checksums & load images
.\scripts\demo-import-images.ps1 -BundleDir .\demo-bundle-27ec951

# Start strictly offline (from repo root)
.\scripts\demo-start.ps1 -NoBuild -PullNever -ImageTag 27ec951

# Or start directly from the extracted offline bundle directory
cd .\demo-bundle-27ec951
.\scripts\demo-import-images.ps1 -BundleDir .
.\scripts\demo-start.ps1 -NoBuild -PullNever -ImageTag 27ec951
```

### Docker Requirements (Target Machine)
- Docker Desktop (Windows/macOS) or Docker Engine + Compose v2 (Linux) with at least **4 GB RAM** allocated and **3 GB free disk**.
- No internet access required after extracting the bundle.

---

## 5. Latest Verification (`27ec951` — Phases 0 through 3D-3b)

- **Verified runtime commit & CI:** `27ec951` (`fix(demo): seed opening stock before SO confirm, set ITC, and commit Phase C`; builds on `d4ca259` and `817a921`) — [CI run `52574051347`](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/52574051347) **3/3 GREEN** (Backend `2m53s`, Frontend `1m38s`, Live PostgreSQL RLS/Redis/Celery/Docker/Nginx `6m31s`).
- **Bootstrap & Backfills (all idempotent, fail-closed `business_suite_demo` only):**
  - Alembic `upgrade head` through `20261228_0022` (`0001 → 0022`).
  - All 10 catalog backfills (`2D`, `2E`, `3A`, `3B`, `3C`, `3D-1`, `3D-2a`, `3D-2b`, `3D-3a`, `3D-3b`).
  - All 13 tenant backfills (`2A`–`3D-3b`) for **Apex Industrial Demo** (`INR`/GST) & **Northwind Services Demo** (`USD`/non-GST).
- **Synthetic Demo Dataset (`Apex Industrial Demo` only; SoD enforced `self_post=false`, `ap_allow_self_issue_bill=false`, `allow_negative_stock=false`):**
  - 2 customers (`Bharat Precision Works`, `Deccan Systems`), 2 suppliers (`Western Alloys & Fittings`, `Southern Precision Tools`), 2 products (`DEMO-VALVE-01`, `DEMO-AMC-01`), `MAIN` warehouse (`50 × 800.00` opening stock).
  - 1 confirmed Sales Order (`2` units reserved), balanced opening balance JE (`250000.00`), **Inventory GL (`3D-2a`) active**, **PO → GRN (`10 × 800.00`) → AP Bill 1 (`po_grn`, `9440.00` incl. 18% synthetic input GST)**, AP Bill 2 (`standalone` service `4000.00`).
  - 2 issued AR invoices + 1 issued credit note (`INV-1` net `13275.00`, `INV-2` `5900.00`), shared payment accounts (`DEMO-BANK`, `DEMO-CASH`).
  - **Customer Receipts (`3D-3a`):** partial `10000.00` vs `INV-1` (`3275.00` open) + `8000.00` (`5900.00` to `INV-2`, `2100.00` advance in `2410`).
  - **Supplier Payments (`3D-3b`):** partial `5000.00` vs Bill 1 (`4440.00` open) + `6000.00` (`4000.00` to Bill 2, `2000.00` advance in `1410`).
  - **Northwind Services Demo** stays unactivated (`USD`, non-GST) for tenant isolation & disabled-feature demos.
- **Checks passed (`21/21` on empty volumes + `21/21` after `down` / restart & repeat bootstrap in isolated `bs-demo-v2test`):**
  - Backend `/api/v1/health/ready` (`12/12` `ok`) & Frontend `/api/health` (`200`, container `healthy`).
  - All 6 `.businesssuite.app` demo logins (`admin`, `sales.manager`, `sales.rep`, `readonly`, `billing`, `accountant`).
  - Exact `0.00` variance tie-outs: `Inventory 1300 = 48000.00` (`1310 = 0.00`), `GRNI 2150 = 0.00`, `AR 1200 = 3275.00`, `Customer Advances 2410 = 2100.00`, `AP 2100 = 4440.00`, `Supplier Advances 1410 = 2000.00`.
  - Trial Balance balanced (`316965.00 / 316965.00`).
  - Tenant isolation (`sales.rep` switch to Northwind `403`, Northwind `0` receipts / `0` payments / unactivated, cross-tenant GET `404`).
- **Previous fallback bundle preserved:** `demo-bundle` (`e8371ff`, [CI `51081984504`](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/51081984504)) remains intact and unmodified.
- **Known limitations:**
  - `bs-demo-frontend:27ec951` was retagged from `bs-demo-frontend:d4ca259` (`git diff d4ca259 27ec951 -- frontend/` is empty; `d4ca259` built cleanly from scratch with `59/59` Next.js routes).
  - `bs-demo-v2test` tested `27ec951` on alternate ports (`13200`/`18200`) to avoid stopping the original running `bs-demo` stack on `13000`/`18000`; therefore the default-port (`13000`/`18000`) startup of `demo-bundle-27ec951` has **not** been executed on this machine yet pending approval to replace `bs-demo`.
  - `frontend/` has no `.dockerignore`, causing a ~1 GB Docker build context transfer during clean frontend builds.
  - Synthetic demo data only; statutory GST logic requires **qualified CA review**, and **Delivery/COGS** does not exist yet.

## 6. Previous Verification (`e8371ff`)

- **Verified commit & CI:** `e8371ff` ([CI run `51081984504`](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/51081984504) green). Existing `bs-demo` volumes and fallback bundle `demo-bundle` remain preserved pending separate approval.
