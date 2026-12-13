<#
.SYNOPSIS
    Idempotently provision the read-only `tenant_discovery` PostgreSQL role on an existing database.
.DESCRIPTION
    Reads bootstrap credentials (POSTGRES_HOST, POSTGRES_PORT, POSTGRES_DB, POSTGRES_USER,
    POSTGRES_PASSWORD) and TENANT_DISCOVERY_DB_PASSWORD from the environment or repository `.env`
    without printing passwords. Executes scripts/provision-tenant-discovery.sql and sets the
    role password using the bootstrap admin account (never db_migrator / Alembic).
#>

$ErrorActionPreference = "Stop"

$RepoRoot = Split-Path -Parent $PSScriptRoot
$EnvFile = Join-Path $RepoRoot ".env"
$SqlFile = Join-Path $PSScriptRoot "provision-tenant-discovery.sql"
$VenvPython = Join-Path $RepoRoot "backend\.venv\Scripts\python.exe"

if (-not (Test-Path $SqlFile)) {
    Write-Error "Missing SQL file at $SqlFile."
    exit 1
}

function Import-DotEnvIfUnset {
    param([string]$Path)
    if (-not (Test-Path $Path)) {
        return
    }
    foreach ($rawLine in Get-Content -Path $Path -Encoding UTF8) {
        $line = $rawLine.Trim()
        if (-not $line -or $line.StartsWith("#")) {
            continue
        }
        $idx = $line.IndexOf("=")
        if ($idx -lt 1) {
            continue
        }
        $key = $line.Substring(0, $idx).Trim()
        $val = $line.Substring($idx + 1).Trim()
        if (($val.StartsWith('"') -and $val.EndsWith('"')) -or ($val.StartsWith("'") -and $val.EndsWith("'"))) {
            if ($val.Length -ge 2) {
                $val = $val.Substring(1, $val.Length - 2)
            }
        }
        $existing = [Environment]::GetEnvironmentVariable($key, "Process")
        if ([string]::IsNullOrEmpty($existing)) {
            [Environment]::SetEnvironmentVariable($key, $val, "Process")
        }
    }
}

Import-DotEnvIfUnset -Path $EnvFile

$PgHost = if ($env:POSTGRES_HOST) { $env:POSTGRES_HOST } else { "localhost" }
$PgPort = if ($env:POSTGRES_PORT) { $env:POSTGRES_PORT } else { "5432" }
$PgDb = if ($env:POSTGRES_DB) { $env:POSTGRES_DB } else { "business_suite" }
$PgAdmin = if ($env:POSTGRES_USER) { $env:POSTGRES_USER } else { "postgres" }
$PgAdminPw = $env:POSTGRES_PASSWORD
$DiscoveryPw = $env:TENANT_DISCOVERY_DB_PASSWORD

if ([string]::IsNullOrWhiteSpace($PgAdminPw) -or $PgAdminPw.Contains("replace-with")) {
    Write-Error "POSTGRES_PASSWORD must be set to a valid bootstrap admin password in the environment or .env."
    exit 1
}

if ([string]::IsNullOrWhiteSpace($DiscoveryPw) -or $DiscoveryPw.Contains("replace-with")) {
    Write-Error "TENANT_DISCOVERY_DB_PASSWORD must be set to a strong password in the environment or .env."
    exit 1
}

$PsqlCmd = Get-Command psql -ErrorAction SilentlyContinue
if ($null -ne $PsqlCmd) {
    $PrevPgPassword = $env:PGPASSWORD
    $env:PGPASSWORD = $PgAdminPw
    try {
        & $PsqlCmd.Source -v ON_ERROR_STOP=1 --host $PgHost --port $PgPort --username $PgAdmin --dbname $PgDb -f $SqlFile
        if ($LASTEXITCODE -ne 0) {
            throw "psql exited with status $LASTEXITCODE while running $SqlFile."
        }
        $PwSql = "ALTER ROLE tenant_discovery WITH PASSWORD :'discovery_pw';"
        $PwSql | & $PsqlCmd.Source -v ON_ERROR_STOP=1 --host $PgHost --port $PgPort --username $PgAdmin --dbname $PgDb -v "discovery_pw=$DiscoveryPw"
        if ($LASTEXITCODE -ne 0) {
            throw "psql exited with status $LASTEXITCODE while assigning tenant_discovery password."
        }
    } finally {
        $env:PGPASSWORD = $PrevPgPassword
    }
} elseif (Test-Path $VenvPython) {
    $PyScript = @'
import os
from pathlib import Path
import psycopg
from psycopg import sql

sql_text = Path(os.environ["PROVISION_SQL_PATH"]).read_text(encoding="utf-8")
discovery_pw = os.environ["TENANT_DISCOVERY_DB_PASSWORD"]
with psycopg.connect(
    host=os.environ.get("POSTGRES_HOST", "localhost"),
    port=int(os.environ.get("POSTGRES_PORT", "5432")),
    dbname=os.environ.get("POSTGRES_DB", "business_suite"),
    user=os.environ.get("POSTGRES_USER", "postgres"),
    password=os.environ["POSTGRES_PASSWORD"],
    autocommit=True,
) as conn:
    with conn.cursor() as cur:
        cur.execute(sql_text)
        cur.execute(
            sql.SQL("ALTER ROLE tenant_discovery WITH PASSWORD {pw}").format(
                pw=sql.Literal(discovery_pw)
            )
        )
        cur.execute(
            "SELECT rolbypassrls, rolsuper, rolconfig "
            "FROM pg_roles WHERE rolname = 'tenant_discovery'"
        )
        row = cur.fetchone()
        print("tenant_discovery provisioned:", row)
'@
    $PrevSqlPath = $env:PROVISION_SQL_PATH
    $env:PROVISION_SQL_PATH = $SqlFile
    try {
        $PyScript | & $VenvPython -
        if ($LASTEXITCODE -ne 0) {
            throw "Python provisioning step exited with status $LASTEXITCODE."
        }
    } finally {
        $env:PROVISION_SQL_PATH = $PrevSqlPath
    }
} else {
    Write-Error "Neither psql nor $VenvPython was found to run PostgreSQL provisioning."
    exit 1
}

Write-Host "[OK] Provisioned least-privilege role 'tenant_discovery' on $PgDb (${PgHost}:${PgPort})." -ForegroundColor Green
