<#
.SYNOPSIS
    Stops the isolated Business Suite interview demo stack (project: bs-demo).
.DESCRIPTION
    Always passes -p bs-demo -f docker-compose.demo.yml --env-file .env.demo.
    Never removes demo volumes unless -Reset is supplied AND confirmed interactively.
#>
[CmdletBinding()]
param(
    [switch]$Reset
)

$ErrorActionPreference = "Stop"
$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
Set-Location $RepoRoot

$ComposeFile = Join-Path $RepoRoot "docker-compose.demo.yml"
$EnvFile = Join-Path $RepoRoot ".env.demo"

if (-not (Test-Path $EnvFile)) {
    throw "Missing .env.demo. Refusing to fall back to .env."
}

$composeArgs = @("-p", "bs-demo", "-f", $ComposeFile, "--env-file", $EnvFile)

if ($Reset) {
    $confirm = Read-Host "Type DELETE-DEMO-VOLUMES to permanently delete ONLY bs-demo volumes"
    if ($confirm -ne "DELETE-DEMO-VOLUMES") {
        throw "Aborted: confirmation did not match DELETE-DEMO-VOLUMES."
    }
    & docker compose @composeArgs --profile worker --profile proxy --profile storage --profile mail down -v
} else {
    & docker compose @composeArgs --profile worker --profile proxy --profile storage --profile mail down
}

if ($LASTEXITCODE -ne 0) {
    throw "docker compose down failed (exit $LASTEXITCODE)"
}
Write-Host "Stopped bs-demo stack cleanly."
