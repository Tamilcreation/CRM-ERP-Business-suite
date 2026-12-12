"""Live PostgreSQL RLS tests for the backfill_crm_2b script (app_runtime)."""

import ast
import asyncio
import os
import subprocess
import sys
import uuid

import pytest
from app.core.config import get_settings
from app.core.database import dispose_database_engine, get_session_factory, set_tenant_context
from app.core.redis import close_redis_client
from app.main import create_app
from app.modules.crm.models import CrmPipeline, CrmPipelineStage
from app.modules.organizations.models import Organization, OrganizationStatus
from app.modules.rbac.catalog import CRM_2B_PERMISSIONS, ORG_ADMIN_PERMISSION_CODES
from app.modules.rbac.models import Permission, Role, RolePermission
from app.scripts.backfill_crm_2b import run_backfill
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, func, select, text, update
from sqlalchemy.engine import make_url

pytestmark = [
    pytest.mark.asyncio,
    pytest.mark.skipif(
        os.getenv("RUN_LIVE_INFRA_TESTS") != "1",
        reason="RUN_LIVE_INFRA_TESTS != 1; skipping live 2B backfill tests.",
    ),
]

STRONG_PASSWORD = "Enterprise#Pass2026!"


def _csrf_headers(client: AsyncClient) -> dict[str, str]:
    return {"X-CSRF-Token": client.cookies.get("bs_csrf_token", "")}


async def _backfill_all_orgs_cli(
    *, env: dict[str, str] | None = None
) -> subprocess.CompletedProcess[str]:
    return await asyncio.to_thread(
        subprocess.run,
        [sys.executable, "-m", "app.scripts.backfill_crm_2b", "--all-orgs"],
        capture_output=True,
        text=True,
        timeout=90,
        env=env,
    )


def _read_totals(result: subprocess.CompletedProcess[str]) -> dict[str, int]:
    assert result.returncode == 0, result.stderr
    prefix = "Backfill 2B complete: "
    assert result.stdout.startswith(prefix), result.stdout
    totals = ast.literal_eval(result.stdout.removeprefix(prefix))
    assert all(isinstance(value, int) and value >= 0 for value in totals.values())
    return dict(totals)


@pytest.mark.parametrize("all_orgs", [False, True], ids=["explicit", "all-orgs-cli"])
async def test_backfill_crm_2b_pipelines_and_permissions_live(all_orgs: bool) -> None:
    """Verify backfill seeds 1 pipeline + 6 stages per org idempotently under FORCE RLS."""
    await dispose_database_engine()
    await close_redis_client()
    get_settings.cache_clear()

    app = create_app()
    transport = ASGITransport(app=app)
    suffix = uuid.uuid4().hex[:8]
    email = f"backfill2b-{suffix}@example.com"

    permission_codes = {spec.code for spec in CRM_2B_PERMISSIONS}
    admin_codes = permission_codes.intersection(ORG_ADMIN_PERMISSION_CODES)

    try:
        async with AsyncClient(transport=transport, base_url="http://testserver") as client:
            await client.post(
                "/api/v1/auth/register",
                json={"email": email, "password": STRONG_PASSWORD, "full_name": "Backfill 2B"},
            )
            assert (
                await client.post(
                    "/api/v1/auth/login",
                    json={"email": email, "password": STRONG_PASSWORD},
                )
            ).status_code == 200

            org_ids: list[uuid.UUID] = []
            labels = ("alpha", "beta", "suspended") if all_orgs else ("alpha", "beta")
            for label in labels:
                resp = await client.post(
                    "/api/v1/organizations",
                    json={"name": f"BF2B {label} {suffix}", "slug": f"bf2b-{label}-{suffix}"},
                    headers=_csrf_headers(client),
                )
                assert resp.status_code == 201
                org_ids.append(uuid.UUID(resp.json()["id"]))

        suspended_org = org_ids.pop() if all_orgs else None
        session_factory = get_session_factory()
        removed_grants = 0
        for oid in org_ids:
            async with session_factory() as session:
                async with session.begin():
                    await set_tenant_context(session, oid)
                    assert await session.scalar(text("SELECT current_user")) == "app_runtime"
                    grant_ids = await session.scalars(
                        delete(RolePermission)
                        .where(
                            RolePermission.tenant_id == oid,
                            RolePermission.permission_id.in_(
                                select(Permission.id).where(Permission.code.in_(permission_codes))
                            ),
                        )
                        .returning(RolePermission.permission_id)
                    )
                    removed_grants += len(grant_ids.all())
                    await session.execute(
                        text(
                            "UPDATE crm_pipeline_stages SET deleted_at = now() "
                            "WHERE tenant_id = :tid AND deleted_at IS NULL"
                        ),
                        {"tid": str(oid)},
                    )
                    await session.execute(
                        text(
                            "UPDATE crm_pipelines SET deleted_at = now() "
                            "WHERE tenant_id = :tid AND deleted_at IS NULL"
                        ),
                        {"tid": str(oid)},
                    )

        if suspended_org is not None:
            async with session_factory.begin() as session:
                await set_tenant_context(session, suspended_org)
                await session.execute(
                    update(Organization)
                    .where(Organization.id == suspended_org)
                    .values(status=OrganizationStatus.SUSPENDED.value)
                )
                await session.execute(
                    update(CrmPipeline)
                    .where(CrmPipeline.tenant_id == suspended_org)
                    .values(deleted_at=func.now())
                )

        if all_orgs:
            migration_url = make_url(get_settings().migration_database_url)
            denied = await _backfill_all_orgs_cli(
                env={
                    **os.environ,
                    "POSTGRES_USER": migration_url.username or "",
                    "POSTGRES_PASSWORD": migration_url.password or "",
                }
            )
            assert denied.returncode == 1
            assert "Cannot enumerate organizations" in denied.stderr
            assert "Backfill 2B complete" not in denied.stdout
            first = _read_totals(await _backfill_all_orgs_cli())
            assert first["organizations_processed"] >= len(org_ids)
            assert first["pipelines_seeded"] >= len(org_ids)
            assert first["grants_added"] >= removed_grants
        else:
            first = await run_backfill(tenant_ids=org_ids)
            assert first["organizations_processed"] == len(org_ids)
            assert first["pipelines_seeded"] == len(org_ids)
            assert first["grants_added"] == removed_grants
        assert removed_grants > 0
        assert first["permissions_added"] == 0

        for oid in org_ids:
            async with session_factory() as session:
                async with session.begin():
                    await set_tenant_context(session, oid)
                    restored_codes = await session.scalars(
                        select(Permission.code)
                        .join(RolePermission, RolePermission.permission_id == Permission.id)
                        .join(Role, Role.id == RolePermission.role_id)
                        .where(
                            Role.tenant_id == oid,
                            Role.slug == "organization_admin",
                            Permission.code.in_(permission_codes),
                        )
                    )
                    assert set(restored_codes.all()) == admin_codes
                    p_cnt = int(
                        (
                            await session.execute(
                                select(func.count())
                                .select_from(CrmPipeline)
                                .where(
                                    CrmPipeline.tenant_id == oid,
                                    CrmPipeline.deleted_at.is_(None),
                                )
                            )
                        ).scalar_one()
                    )
                    s_cnt = int(
                        (
                            await session.execute(
                                select(func.count())
                                .select_from(CrmPipelineStage)
                                .where(
                                    CrmPipelineStage.tenant_id == oid,
                                    CrmPipelineStage.deleted_at.is_(None),
                                )
                            )
                        ).scalar_one()
                    )
                    assert p_cnt == 1
                    assert s_cnt == 6

        if suspended_org is not None:
            async with session_factory.begin() as session:
                await set_tenant_context(session, suspended_org)
                pipeline_id = await session.scalar(
                    select(CrmPipeline.id).where(
                        CrmPipeline.tenant_id == suspended_org,
                        CrmPipeline.deleted_at.is_(None),
                    )
                )
                assert pipeline_id is None

        second = (
            _read_totals(await _backfill_all_orgs_cli())
            if all_orgs
            else await run_backfill(tenant_ids=org_ids)
        )
        assert second == {
            "organizations_processed": first["organizations_processed"],
            "permissions_added": 0,
            "pipelines_seeded": 0,
            "roles_created": 0,
            "grants_added": 0,
        }
    finally:
        await close_redis_client()
        await dispose_database_engine()
