<#
.SYNOPSIS
    Verifies checksums and imports an offline Business Suite demo bundle.
#>
[CmdletBinding()]
param(
    [string]$BundleDir = "demo-bundle"
)

$ErrorActionPreference = "Stop"
$bundlePath = (Resolve-Path $BundleDir).Path
$sumsFile = Join-Path $bundlePath "SHA256SUMS.txt"
if (-not (Test-Path $sumsFile)) {
    throw "Missing SHA256SUMS.txt in $bundlePath"
}

Write-Host "Verifying SHA-256 checksums..."
foreach ($line in Get-Content $sumsFile) {
    if (-not $line.Trim()) { continue }
    $parts = $line -split "  ", 2
    $expected = $parts[0].Trim().ToLower()
    $rel = $parts[1].Trim()
    $target = Join-Path $bundlePath $rel
    if (-not (Test-Path $target)) {
        throw "Bundle file missing: $rel"
    }
    $actual = (Get-FileHash -Path $target -Algorithm SHA256).Hash.ToLower()
    if ($actual -ne $expected) {
        throw "Checksum mismatch for $rel (expected $expected, got $actual)"
    }
}
Write-Host "All checksums verified."

$tarPath = Join-Path $bundlePath "bs-demo-images.tar"
Write-Host "Loading Docker images from $tarPath ..."
& docker load -i $tarPath
if ($LASTEXITCODE -ne 0) {
    throw "docker load failed (exit $LASTEXITCODE)"
}

$manifest = Get-Content (Join-Path $bundlePath "manifest.json") | ConvertFrom-Json
Write-Host "Loaded images for commit tag: $($manifest.image_tag)"
Write-Host "Start offline with:"
Write-Host "  .\scripts\demo-start.ps1 -NoBuild -PullNever -ImageTag $($manifest.image_tag)"
