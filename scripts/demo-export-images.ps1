<#
.SYNOPSIS
    Exports an offline Business Suite demo bundle (images, init/config files, scripts, SHA-256 sums).
.DESCRIPTION
    Excludes all secrets (.env, .env.demo), databases, and private data.
#>
[CmdletBinding()]
param(
    [string]$OutDir = "demo-bundle",
    [string]$ImageTag = "",
    [switch]$IncludeOptional
)

$ErrorActionPreference = "Stop"
$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
Set-Location $RepoRoot

$tag = if ($ImageTag) { $ImageTag } else { (git rev-parse --short HEAD).Trim() }
$bundlePath = Join-Path $RepoRoot $OutDir
if (Test-Path $bundlePath) {
    Remove-Item -Path $bundlePath -Recurse -Force
}
New-Item -ItemType Directory -Path $bundlePath | Out-Null

$images = @(
    "pgvector/pgvector:pg16",
    "redis:7-alpine",
    "bs-demo-backend:$tag",
    "bs-demo-frontend:$tag"
)
if ($IncludeOptional) {
    $images += @("nginx:1.27-alpine", "minio/minio:latest", "axllent/mailpit:latest")
}

$tarPath = Join-Path $bundlePath "bs-demo-images.tar"
Write-Host "Saving images to $tarPath ..."
& docker save -o $tarPath @images
if ($LASTEXITCODE -ne 0) {
    throw "docker save failed (exit $LASTEXITCODE)"
}

# Copy ONLY required non-secret config, init SQL/scripts, and docs
$filesToCopy = @(
    "docker-compose.demo.yml",
    "database/schemas/001_extensions_and_roles.sql",
    "database/schemas/001_init_roles.sh",
    "infrastructure/nginx/default.conf",
    "scripts/provision-tenant-discovery.sql",
    "scripts/demo-start.ps1",
    "scripts/demo-stop.ps1",
    "scripts/demo-import-images.ps1",
    "docs/demo/README.md"
)
foreach ($rel in $filesToCopy) {
    $src = Join-Path $RepoRoot $rel
    $dst = Join-Path $bundlePath $rel
    $parent = Split-Path -Parent $dst
    if (-not (Test-Path $parent)) {
        New-Item -ItemType Directory -Path $parent -Force | Out-Null
    }
    Copy-Item -Path $src -Destination $dst -Force
}

$manifest = @{
    source_commit = $tag
    image_tag     = $tag
    images        = $images
    created_at    = (Get-Date).ToUniversalTime().ToString("o")
} | ConvertTo-Json -Depth 4
Set-Content -Path (Join-Path $bundlePath "manifest.json") -Value $manifest -Encoding UTF8

# Generate SHA256SUMS.txt (relative paths)
$sumLines = @()
Get-ChildItem -Path $bundlePath -Recurse -File | Where-Object { $_.Name -ne "SHA256SUMS.txt" } | Sort-Object FullName | ForEach-Object {
    $hash = (Get-FileHash -Path $_.FullName -Algorithm SHA256).Hash.ToLower()
    $rel = $_.FullName.Substring($bundlePath.Length + 1).Replace('\', '/')
    $sumLines += "$hash  $rel"
}
Set-Content -Path (Join-Path $bundlePath "SHA256SUMS.txt") -Value $sumLines -Encoding UTF8

Write-Host "Offline bundle created cleanly at $bundlePath (zero .env or DB data included)."
