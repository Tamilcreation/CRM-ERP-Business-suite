<#
.SYNOPSIS
    Create a clean zip archive of Business Suite for sharing without secrets or build artifacts.
.DESCRIPTION
    Excludes .env, .env.*, .venv, node_modules, .next, .git, and Python/test/lint caches.
    Preserves .env.example so recipients can create their own local configuration.
#>

param(
    [string]$OutputPath = ""
)

$ErrorActionPreference = "Stop"

$RepoRoot = Split-Path -Parent $PSScriptRoot
if ([string]::IsNullOrWhiteSpace($OutputPath)) {
    $Timestamp = Get-Date -Format "yyyyMMdd-HHmmss"
    $OutputPath = Join-Path (Split-Path -Parent $RepoRoot) "Business-Suite-$Timestamp.zip"
}

$ExcludedDirs = @(
    ".git",
    ".venv",
    "venv",
    "node_modules",
    ".next",
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    "coverage",
    "dist",
    "build"
)

$StagingDir = Join-Path ([System.IO.Path]::GetTempPath()) ("bs-package-" + [System.Guid]::NewGuid().ToString("N"))
New-Item -ItemType Directory -Path $StagingDir | Out-Null

try {
    $RootPrefixLength = $RepoRoot.TrimEnd('\', '/').Length + 1
    $Files = Get-ChildItem -Path $RepoRoot -Recurse -File -Force | Where-Object {
        $rel = $_.FullName.Substring($RootPrefixLength)
        $segments = $rel -split '[\\/]'

        # Exclude any directory in the exclusion list
        foreach ($seg in $segments[0..([Math]::Max(0, $segments.Length - 2))]) {
            if ($ExcludedDirs -contains $seg) { return $false }
        }

        $name = $_.Name
        # Exclude .env and .env.* except .env.example
        if ($name -eq ".env" -or ($name -like ".env.*" -and $name -ne ".env.example")) {
            return $false
        }
        # Exclude compiled Python artifacts or transient logs
        if ($name -like "*.pyc" -or $name -like "*.pyo" -or $name -like "*.log") {
            return $false
        }
        return $true
    }

    foreach ($file in $Files) {
        $rel = $file.FullName.Substring($RootPrefixLength)
        $dest = Join-Path $StagingDir $rel
        $destDir = Split-Path -Parent $dest
        if (-not (Test-Path $destDir)) {
            New-Item -ItemType Directory -Path $destDir -Force | Out-Null
        }
        Copy-Item -Path $file.FullName -Destination $dest -Force
    }

    if (Test-Path $OutputPath) {
        Remove-Item $OutputPath -Force
    }

    Add-Type -AssemblyName System.IO.Compression.FileSystem
    [System.IO.Compression.ZipFile]::CreateFromDirectory(
        $StagingDir,
        $OutputPath,
        [System.IO.Compression.CompressionLevel]::Optimal,
        $false
    )
    Write-Host "[OK] Created clean archive: $OutputPath ($($Files.Count) files)" -ForegroundColor Green
} finally {
    if (Test-Path $StagingDir) {
        Remove-Item -Path $StagingDir -Recurse -Force -ErrorAction SilentlyContinue
    }
}
