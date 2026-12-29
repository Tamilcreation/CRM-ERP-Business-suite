"""Unit tests for fail-closed target guards in `app.scripts.seed_demo`."""

from pathlib import Path

import pytest
from app.scripts.seed_demo import (
    DEMO_DATABASE_NAME,
    DemoGuardError,
    assert_demo_db_name,
    assert_verified_demo_connection_db,
    require_demo_password,
)

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_allows_only_exact_demo_database_name() -> None:
    assert_demo_db_name(DEMO_DATABASE_NAME)
    assert_verified_demo_connection_db("business_suite_demo")


@pytest.mark.parametrize(
    "bad_db",
    [
        "",
        None,
        "business_suite",
        "business_suite_qa",
        "postgres",
        "business_suite_demo2",
        "BUSINESS_SUITE_DEMO",
    ],
)
def test_refuses_non_demo_databases_without_override(bad_db: str | None) -> None:
    with pytest.raises(DemoGuardError):
        assert_demo_db_name(bad_db)
    with pytest.raises(DemoGuardError):
        assert_verified_demo_connection_db(bad_db)


@pytest.mark.parametrize("bad_pw", ["", None, "short", "12345678901"])
def test_rejects_missing_or_short_demo_password(bad_pw: str | None) -> None:
    with pytest.raises(DemoGuardError):
        require_demo_password(bad_pw)


def test_accepts_strong_demo_password() -> None:
    assert require_demo_password("Demo-Passphrase-2026!") == "Demo-Passphrase-2026!"


def test_frontend_dockerfile_binds_standalone_server_to_all_interfaces() -> None:
    dockerfile = (REPO_ROOT / "infrastructure" / "docker" / "frontend.Dockerfile").read_text(
        encoding="utf-8"
    )
    runtime_stage = dockerfile.rsplit("FROM ", maxsplit=1)[-1]
    assert "HOSTNAME=0.0.0.0" in runtime_stage


def test_demo_start_overrides_image_tag_and_waits_for_frontend_health() -> None:
    script = (REPO_ROOT / "scripts" / "demo-start.ps1").read_text(encoding="utf-8")
    assert "$env:DEMO_IMAGE_TAG = $ImageTag" in script
    assert "/api/v1/health/ready" in script
    assert "/api/health" in script
    assert ".State.Health.Status" in script


def test_demo_bootstrap_runs_all_required_3d3b_backfills_in_order() -> None:
    from app.scripts.seed_demo import _CATALOG_BACKFILL_MODULES, _TENANT_BACKFILL_MODULES

    required_suffix = (
        "app.scripts.backfill_ar_3d1",
        "app.scripts.backfill_inventory_gl_3d2a",
        "app.scripts.backfill_ap_3d2b",
        "app.scripts.backfill_payments_3d3a",
        "app.scripts.backfill_supplier_payments_3d3b",
    )
    assert _CATALOG_BACKFILL_MODULES[-len(required_suffix) :] == required_suffix
    assert _TENANT_BACKFILL_MODULES[-len(required_suffix) :] == required_suffix


def test_demo_seed_enforces_sod_and_idempotent_keys() -> None:
    src = (REPO_ROOT / "backend" / "app" / "scripts" / "seed_demo.py").read_text(
        encoding="utf-8"
    )
    assert "allow_self_issue_invoice=False" in src
    assert "ap_allow_self_issue_bill=False" in src
    assert "allow_negative_stock=False" in src
    assert "allow_self_post=False" in src
    assert "DEMO-UTR-RC-10000" in src
    assert "DEMO-UTR-SP-5000" in src
    assert "DEMO-SINV-001" in src


def test_demo_export_excludes_secrets_and_generates_checksums() -> None:
    src = (REPO_ROOT / "scripts" / "demo-export-images.ps1").read_text(encoding="utf-8")
    assert ".env.demo" not in src.split("$filesToCopy", maxsplit=1)[-1]
    assert "SHA256SUMS.txt" in src
    assert "manifest.json" in src


def test_dockerignore_excludes_host_artifacts_and_secrets() -> None:
    be = (REPO_ROOT / "backend" / ".dockerignore").read_text(encoding="utf-8").splitlines()
    fe = (REPO_ROOT / "frontend" / ".dockerignore").read_text(encoding="utf-8").splitlines()
    for required in (".env", ".env.*", ".venv", "__pycache__", "tests", "*.dump"):
        assert required in be
    for required in (".env", ".env.*", "node_modules", ".next", "tsconfig.tsbuildinfo", "tests"):
        assert required in fe
    # Preserve required build inputs
    assert "package.json" not in fe
    assert "package-lock.json" not in fe
    assert "pyproject.toml" not in be
    assert "migrations" not in be
    assert "app" not in be
