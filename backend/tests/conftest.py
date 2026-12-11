"""Shared pytest fixtures for Business Suite backend tests."""

import asyncio
import os
from collections.abc import AsyncIterator
from uuid import UUID

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text, update

os.environ.setdefault("APP_ENV", "test")
os.environ.setdefault("LOG_FORMAT", "console")

from app.core.config import get_settings  # noqa: E402
from app.core.database import set_tenant_context  # noqa: E402
from app.main import create_app  # noqa: E402
from app.modules.crm.models import CrmPipelineStage  # noqa: E402


@pytest_asyncio.fixture
async def async_client() -> AsyncIterator[AsyncClient]:
    """Yield an AsyncClient bound to a fresh FastAPI application instance."""
    get_settings.cache_clear()
    app = create_app()
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        yield client


@pytest.fixture
def check_stage_reorder():
    """Exercise the same persisted layouts with SQLite and tenant-scoped PostgreSQL."""

    async def check(client, factory, tenant_id, *, live):
        headers = {"X-CSRF-Token": client.cookies.get("bs_csrf_token", "")}
        for highest in (1, 1000, 10001, 2**31 - 1):
            legacy = highest > 1000
            pipeline = await client.post(
                "/api/v1/crm/pipelines",
                json={
                    "name": f"Positions {highest}",
                    "stages": [
                        {"name": "Open", "slug": "open", "position": 0 if legacy else highest - 1},
                        {
                            "name": "Won",
                            "slug": "won",
                            "position": 1 if legacy else highest,
                            "is_closed": True,
                            "is_won": True,
                            "probability_pct": 100,
                        },
                    ],
                },
                headers=headers,
            )
            assert pipeline.status_code == 201, pipeline.text
            data = pipeline.json()
            stages_url = f"/api/v1/crm/pipelines/{data['id']}/stages"
            open_id, won_id = [stage["id"] for stage in data["stages"]]
            if legacy:
                async with factory.begin() as session:
                    if live:
                        await set_tenant_context(session, tenant_id)
                        assert await session.scalar(text("SELECT current_user")) == "app_runtime"
                    # Reverse PK order so the old 10000+idx implementation always collides.
                    for idx, sid in enumerate(sorted((open_id, won_id))):
                        await session.execute(
                            update(CrmPipelineStage)
                            .where(CrmPipelineStage.id == UUID(sid))
                            .values(position=highest - idx)
                        )
            invalid = await client.patch(
                f"{stages_url}/{open_id}", json={"position": 1001}, headers=headers
            )
            assert invalid.status_code == 422
            invalid = await client.post(
                stages_url, json={"name": "Late", "slug": "late", "position": 1001}, headers=headers
            )
            assert invalid.status_code == 422

            order = {"stage_ids": [won_id, open_id]}
            moved = await client.post(f"{stages_url}/reorder", json=order, headers=headers)
            assert moved.status_code == 200, moved.text
            persisted = (await client.get(f"/api/v1/crm/pipelines/{data['id']}")).json()["stages"]
            assert moved.json() == persisted
            assert [(s["id"], s["position"], s["is_closed"], s["is_won"]) for s in persisted] == [
                (won_id, 0, True, True),
                (open_id, 1, False, False),
            ]

        # Make position zero available. Whichever operation wins consumes it.
        freed = await client.patch(f"{stages_url}/{won_id}", json={"position": 2}, headers=headers)
        assert freed.status_code == 200
        new_stage = {"name": "Next", "slug": "next", "position": 0}
        create = client.post(stages_url, json=new_stage, headers=headers)
        reorder = client.post(f"{stages_url}/reorder", json=order, headers=headers)
        if live:
            created, moved = await asyncio.gather(create, reorder)
        else:
            created, moved = await create, await reorder
        assert (created.status_code, moved.status_code) in {(201, 409), (409, 200)}
        final = (await client.get(f"/api/v1/crm/pipelines/{data['id']}")).json()["stages"]
        positions = [s["position"] for s in final]
        assert positions == ([0, 1, 2] if created.status_code == 201 else [0, 1])

    return check
