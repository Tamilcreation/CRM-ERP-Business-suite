<#
.SYNOPSIS
    Verify PostgreSQL and Redis connectivity, run Alembic migrations, and start the Business Suite backend on Windows.
.DESCRIPTION
    Checks local PostgreSQL (default 5432) and Redis (default 6379) TCP reachability without printing secrets,
    runs `alembic upgrade head` using the backend virtual environment, and launches `python run_server.py`.
#>

$ErrorActionPreference = "Stop"

$RepoRoot = Split-Path -Parent $PSScriptRoot
$BackendDir = Join-Path $RepoRoot "backend"
$VenvPython = Join-Path $BackendDir ".venv\Scripts\python.exe"
$EnvFile = Join-Path $RepoRoot ".env"

if (-not (Test-Path $EnvFile)) {
    Write-Error "Missing .env at $EnvFile. Run 'Copy-Item .env.example .env' and configure credentials first."
    exit 1
}

if (-not (Test-Path $VenvPython)) {
    Write-Error "Missing backend virtual environment at $VenvPython. Create it with 'python -m venv backend\.venv' and install dependencies."
    exit 1
}

function Test-TcpPort {
    param(
        [string]$TargetHost,
        [int]$Port,
        [string]$ServiceName
    )
    $client = New-Object System.Net.Sockets.TcpClient
    try {
        $async = $client.BeginConnect($TargetHost, $Port, $null, $null)
        if (-not $async.AsyncWaitHandle.WaitOne(2000, $false)) {
            throw "Timed out connecting to $ServiceName on ${TargetHost}:${Port}"
        }
        $client.EndConnect($async)
        Write-Host "[OK] $ServiceName is reachable at ${TargetHost}:${Port}" -ForegroundColor Green
    } catch {
        Write-Error "$ServiceName is not reachable at ${TargetHost}:${Port}. Start the service before continuing."
        exit 1
    } finally {
        $client.Dispose()
    }
}

$PgHost = if ($env:POSTGRES_HOST) { $env:POSTGRES_HOST } else { "127.0.0.1" }
$PgPort = if ($env:POSTGRES_PORT) { [int]$env:POSTGRES_PORT } else { 5432 }
$RedisHost = "127.0.0.1"
$RedisPort = 6379

Test-TcpPort -TargetHost $PgHost -Port $PgPort -ServiceName "PostgreSQL"
Test-TcpPort -TargetHost $RedisHost -Port $RedisPort -ServiceName "Redis"

Push-Location $BackendDir
try {
    Write-Host "Running Alembic migrations (alembic upgrade head)..." -ForegroundColor Cyan
    & $VenvPython -m alembic upgrade head
    if ($LASTEXITCODE -ne 0) {
        Write-Error "Alembic migration failed with exit code $LASTEXITCODE."
        exit $LASTEXITCODE
    }

    $DiscoveryCheckCode = @'
import asyncio
from app.core.windows_loop import configure_windows_event_loop
configure_windows_event_loop()
from app.core.database import check_tenant_discovery_connectivity
ok, configured, reachable, detail = asyncio.run(check_tenant_discovery_connectivity())
if ok:
    print("OK:" + detail)
else:
    print("WARN:" + detail)
'@
    $DiscoveryStatus = ($DiscoveryCheckCode | & $VenvPython - 2>$null | Select-Object -Last 1)
    if ($DiscoveryStatus -like "OK:*") {
        Write-Host "[OK] tenant_discovery role is provisioned and reachable." -ForegroundColor Green
    } else {
        Write-Warning "tenant_discovery role is not yet provisioned/reachable ($DiscoveryStatus). Run once as bootstrap admin: powershell -ExecutionPolicy Bypass -File scripts/provision-tenant-discovery.ps1"
    }

    $BackendHost = if ($env:BACKEND_HOST) { $env:BACKEND_HOST } else { "127.0.0.1" }
    $BackendPort = if ($env:BACKEND_PORT) { $env:BACKEND_PORT } else { "8000" }

    Write-Host ""
    Write-Host "Starting Business Suite Backend..." -ForegroundColor Cyan
    Write-Host "  Backend API:  http://${BackendHost}:${BackendPort}"
    Write-Host "  Health Ready: http://${BackendHost}:${BackendPort}/api/v1/health/ready"
    Write-Host "  OpenAPI Docs: http://${BackendHost}:${BackendPort}/docs"
    Write-Host "  Frontend UI:  http://localhost:3000  (run 'npm run dev' in frontend/)"
    Write-Host ""

    & $VenvPython run_server.py
} finally {
    Pop-Location
}
