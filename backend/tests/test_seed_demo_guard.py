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
