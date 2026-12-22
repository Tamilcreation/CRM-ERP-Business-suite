<#
.SYNOPSIS
    Starts the isolated Business Suite interview demo stack (project: bs-demo).
.DESCRIPTION
    Always passes -p bs-demo -f docker-compose.demo.yml --env-file .env.demo.
    Never reads or modifies .env, business_suite, or business_suite_qa.
    Never prints database passwords, JWT secrets, or DEMO_USER_PASSWORD.
#>
[CmdletBinding()]
param(
    [switch]$NoBuild,
    [switch]$PullNever,
    [switch]$WithWorker,
    [switch]$WithProxy,
    [switch]$WithMinio,
    [switch]$WithMailpit,
    [string]$ImageTag = ""
)

$ErrorActionPreference = "Stop"
$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
Set-Location $RepoRoot

$ComposeFile = Join-Path $RepoRoot "docker-compose.demo.yml"
$EnvFile = Join-Path $RepoRoot ".env.demo"

if (-not (Test-Path $ComposeFile)) {
    throw "Missing docker-compose.demo.yml at $ComposeFile"
}

function New-RandomSecret {
    param([int]$ByteCount = 32)
    $bytes = New-Object byte[] $ByteCount
    $rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
    try {
        $rng.GetBytes($bytes)
    } finally {
        $rng.Dispose()
    }
    return ([Convert]::ToBase64String($bytes) -replace '\+', '-' -replace '/', '_' -replace '=', '')
}

if (-not (Test-Path $EnvFile)) {
    Write-Host "Generating isolated .env.demo with independent random credentials..."
    $tag = if ($ImageTag) { $ImageTag } else { (git rev-parse --short HEAD).Trim() }
    $content = @(
        "# Isolated Business Suite interview demo environment (gitignored)"
        "DEMO_IMAGE_TAG=$tag"
        "POSTGRES_DB=business_suite_demo"
        "POSTGRES_USER=postgres"
        "POSTGRES_PASSWORD=$(New-RandomSecret 24)"
        "MIGRATION_DB_USER=db_migrator"
        "MIGRATION_DB_PASSWORD=$(New-RandomSecret 24)"
        "APP_DB_USER=app_runtime"
        "APP_DB_PASSWORD=$(New-RandomSecret 24)"
        "TENANT_DISCOVERY_DB_USER=tenant_discovery"
        "TENANT_DISCOVERY_DB_PASSWORD=$(New-RandomSecret 24)"
        "JWT_SECRET_KEY=$(New-RandomSecret 48)"
        "DEMO_USER_PASSWORD=Demo-$(New-RandomSecret 12)!"
        "DEMO_FRONTEND_PORT=13000"
        "DEMO_BACKEND_PORT=18000"
        "DEMO_POSTGRES_PORT=15432"
        "DEMO_REDIS_PORT=16379"
        "DEMO_PROXY_PORT=18080"
        "DEMO_MINIO_PORT=19000"
        "DEMO_MINIO_CONSOLE_PORT=19001"
        "DEMO_SMTP_PORT=11025"
        "DEMO_MAILPIT_PORT=18025"
        "NEXT_PUBLIC_APP_NAME=Business Suite (Demo)"
        "NEXT_PUBLIC_API_BASE_URL=http://127.0.0.1:18000"
        "FRONTEND_BASE_URL=http://127.0.0.1:13000"
        'ALLOWED_ORIGINS=["http://127.0.0.1:13000","http://localhost:13000","http://127.0.0.1:18080"]'
        "DEMO_EMAIL_BACKEND=console"
        "S3_ACCESS_KEY_ID=bsdemo_$(New-RandomSecret 8)"
        "S3_SECRET_ACCESS_KEY=$(New-RandomSecret 24)"
    )
    Set-Content -Path $EnvFile -Value $content -Encoding UTF8
    Write-Host "Created .env.demo (credentials are NOT printed to console)."
}

if ($ImageTag) {
    $env:DEMO_IMAGE_TAG = $ImageTag
}

$composeArgs = @("-p", "bs-demo", "-f", $ComposeFile, "--env-file", $EnvFile)
if ($WithWorker)  { $composeArgs += @("--profile", "worker") }
if ($WithProxy)   { $composeArgs += @("--profile", "proxy") }
if ($WithMinio)   { $composeArgs += @("--profile", "storage") }
if ($WithMailpit) { $composeArgs += @("--profile", "mail") }

$upArgs = @("up", "-d")
if ($NoBuild) {
    $upArgs += "--no-build"
} else {
    $upArgs += "--build"
}
if ($PullNever) {
    $upArgs += "--pull", "never"
}

Write-Host "Starting bs-demo stack (always isolated from .env / dev / QA)..."
& docker compose @composeArgs @upArgs
if ($LASTEXITCODE -ne 0) {
    throw "docker compose up failed (exit $LASTEXITCODE)"
}

Write-Host "Waiting for backend readiness (http://127.0.0.1:18000/api/v1/health/ready)..."
$ready = $false
for ($i = 0; $i -lt 45; $i++) {
    try {
        $resp = Invoke-WebRequest -Uri "http://127.0.0.1:18000/api/v1/health/ready" -UseBasicParsing -TimeoutSec 3
        if ($resp.StatusCode -eq 200) {
            $ready = $true
            break
        }
    } catch {
        Start-Sleep -Seconds 2
    }
}
if (-not $ready) {
    throw "Backend readiness did not return HTTP 200 within 90s. Check: docker compose -p bs-demo -f docker-compose.demo.yml --env-file .env.demo logs bootstrap backend"
}

Write-Host "Waiting for frontend readiness (http://127.0.0.1:13000/api/health and container healthcheck)..."
$feReady = $false
for ($i = 0; $i -lt 30; $i++) {
    try {
        $resp = Invoke-WebRequest -Uri "http://127.0.0.1:13000/api/health" -UseBasicParsing -TimeoutSec 3
        $feId = (& docker compose @composeArgs ps -q frontend 2>$null | Select-Object -First 1)
        $feHealth = if ($feId) { (& docker inspect --format '{{.State.Health.Status}}' $feId 2>$null | Select-Object -First 1).Trim() } else { "" }
        if ($resp.StatusCode -eq 200 -and $feHealth -eq "healthy") {
            $feReady = $true
            break
        }
    } catch {
        # keep waiting
    }
    Start-Sleep -Seconds 2
}
if (-not $feReady) {
    throw "Frontend did not become healthy with HTTP 200 on /api/health within 60s. Check: docker compose -p bs-demo -f docker-compose.demo.yml --env-file .env.demo logs frontend"
}

Write-Host ""
Write-Host "Business Suite DEMO is ready (synthetic demo data; CA review required before production use)."
Write-Host "  Frontend UI : http://127.0.0.1:13000"
Write-Host "  Backend API : http://127.0.0.1:18000/api/v1/health/ready"
Write-Host "  Demo logins : admin@demo.businesssuite.app, sales.manager@demo.businesssuite.app,"
Write-Host "                sales.rep@demo.businesssuite.app, readonly@demo.businesssuite.app,"
Write-Host "                billing@demo.businesssuite.app, accountant@demo.businesssuite.app"
Write-Host "  Password    : stored under DEMO_USER_PASSWORD in .env.demo (not printed)."
