"""Report endpoint contract checks through the normal authentication flow."""

import csv
from datetime import UTC, datetime, timedelta
from io import StringIO
from types import SimpleNamespace
from uuid import uuid4

import pytest
from app.modules.authentication import rate_limit
from app.modules.crm.reports import exports

from test_crm_2a import _csrf, _register_and_login
from test_crm_2a import crm_client as crm_client

REPORTS = "/api/v1/crm/reports"


@pytest.fixture
def report_dates():
    today = datetime.now(UTC).date()
    return {
        "start_date": str(today - timedelta(days=1)),
        "end_date_exclusive": str(today + timedelta(days=1)),
    }


@pytest.mark.asyncio
async def test_overview_and_source_paging(crm_client, report_dates) -> None:
    client, _ = crm_client
    await _register_and_login(client, email="reports@example.com", full_name="Reports Admin")
    headers = _csrf(client)
    org = await client.post(
        "/api/v1/organizations", json={"name": "Reports", "slug": "reports"}, headers=headers
    )
    assert org.status_code == 201, org.text
    sources = await client.get("/api/v1/crm/lead-sources")
    source_id = sources.json()[0]["id"]
    for payload in ({"source_id": source_id}, {}, {"source_id": source_id}):
        lead = await client.post(
            "/api/v1/crm/leads",
            json={"first_name": "Example", "last_name": "Lead", **payload},
            headers=headers,
        )
        assert lead.status_code == 201, lead.text
    for currency, amount in (("USD", "0.10"), ("USD", "0.20"), ("EUR", "100.12")):
        deal = await client.post(
            "/api/v1/crm/deals",
            json={"title": "Visible deal", "amount": amount, "currency": currency},
            headers={**headers, "Idempotency-Key": str(uuid4())},
        )
        assert deal.status_code == 201, deal.text
    overview = await client.get(f"{REPORTS}/overview", params=report_dates)
    assert overview.status_code == 200, overview.text
    assert overview.headers["Cache-Control"] == "private, no-store"
    assert overview.json()["leads"]["lead_count"] == 3
    assert overview.json()["leads"]["conversion_rate_pct"] == "0.00"
    totals = overview.json()["deals"]
    assert totals["deal_count"] == totals["open_count"] == 3
    assert totals["win_rate_pct"] is None
    assert [(row["currency"], row["amount"]) for row in totals["amounts"]] == [
        ("EUR", "100.12"),
        ("USD", "0.30"),
    ]

    response = await client.get(f"{REPORTS}/lead-sources", params={**report_dates, "limit": 1})
    assert response.status_code == 200, response.text
    assert response.json()["items"][0]["source_id"] == source_id
    assert response.json()["meta"] == {"total": 2, "limit": 1, "offset": 0}
    empty = await client.get(
        f"{REPORTS}/lead-sources", params={**report_dates, "offset": 2**63 - 1}
    )
    assert empty.status_code == 200, empty.text
    assert empty.json()["items"] == []
    assert empty.json()["meta"]["total"] == 2

    for route, params in (
        ("overview", [*report_dates.items(), ("start_date", report_dates["start_date"])]),
        ("overview", {**report_dates, "limit": 1}),
        ("lead-sources", {**report_dates, "offset": 2**63}),
        ("lead-sources", {**report_dates, "source_id": "invalid"}),
    ):
        rejected = await client.get(f"{REPORTS}/{route}", params=params)
        assert rejected.status_code == 422, rejected.text


@pytest.mark.asyncio
async def test_funnel_and_engagement(crm_client, report_dates) -> None:
    client, _ = crm_client
    await _register_and_login(client, email="engage@example.com", full_name="Engagement Admin")
    headers = _csrf(client)
    org = await client.post(
        "/api/v1/organizations", json={"name": "Engagement", "slug": "engagement"}, headers=headers
    )
    assert org.status_code == 201, org.text
    pipelines = await client.get("/api/v1/crm/pipelines")
    pipeline = pipelines.json()[0]
    deal = await client.post(
        "/api/v1/crm/deals",
        json={"title": "Visible deal", "amount": "42.12", "currency": "USD"},
        headers={**headers, "Idempotency-Key": str(uuid4())},
    )
    assert deal.status_code == 201, deal.text
    funnel_url = f"{REPORTS}/pipeline-funnel"
    filters = {**report_dates, "pipeline_id": pipeline["id"]}
    funnel = await client.get(funnel_url, params=filters)
    assert funnel.status_code == 200, funnel.text
    stages = funnel.json()["stages"]
    assert [stage["stage_id"] for stage in stages] == [stage["id"] for stage in pipeline["stages"]]
    assert stages[0]["amounts"] == [{"currency": "USD", "deal_count": 1, "amount": "42.12"}]
    assert {stage["outcome"] for stage in stages} == {"open", "won", "lost"}
    empty = await client.get(funnel_url, params={**filters, "currency": "EUR"})
    assert empty.status_code == 200, empty.text
    assert all(row["deal_count"] == 0 and row["amounts"] == [] for row in empty.json()["stages"])
    assert (await client.get(funnel_url, params={**filters, "currency": "XYZ"})).status_code == 422
    assert (await client.get(funnel_url, params=report_dates)).status_code == 422

    yesterday = datetime.now(UTC) - timedelta(days=1)
    task = await client.post(
        "/api/v1/crm/tasks",
        json={"title": "Overdue", "due_at": yesterday.isoformat()},
        headers=headers,
    )
    assert task.status_code == 201, task.text
    for when in (datetime.now(UTC), datetime.now(UTC) + timedelta(minutes=2)):
        activity = await client.post(
            "/api/v1/crm/activities",
            json={
                "entity_type": "deal",
                "entity_id": deal.json()["id"],
                "activity_type": "call",
                "subject": "Call",
                "occurred_at": when.isoformat(),
            },
            headers=headers,
        )
        assert activity.status_code == 201, activity.text
    result = await client.get(f"{REPORTS}/engagement", params=report_dates)
    assert result.status_code == 200, result.text
    assert result.json()["tasks"] == {
        "completed_count": 0,
        "open_now_count": 1,
        "overdue_now_count": 1,
    }
    assert result.json()["activities"]["activity_count"] == 1
    assert result.json()["activities"]["by_type"][0] == {"activity_type": "call", "count": 1}


@pytest.mark.asyncio
async def test_csv_routes_and_redis_outage(crm_client, report_dates, monkeypatch) -> None:
    client, _ = crm_client
    await _register_and_login(client, email="export@example.com", full_name="Export Admin")
    headers = _csrf(client)
    org = await client.post(
        "/api/v1/organizations", json={"name": "Export", "slug": "export"}, headers=headers
    )
    assert org.status_code == 201, org.text
    pipeline = (await client.get("/api/v1/crm/pipelines")).json()[0]

    def redis_unavailable():
        raise RuntimeError("Simulated outage")

    monkeypatch.setattr(rate_limit, "get_redis_client", redis_unavailable)
    for report_kind in ("overview", "lead-sources", "pipeline-funnel", "engagement"):
        params = report_dates.copy()
        if report_kind == "pipeline-funnel":
            params["pipeline_id"] = pipeline["id"]
        url = f"{REPORTS}/{report_kind}/export"
        response = await client.get(url, params=params)
        assert response.status_code == 200, response.text
        assert response.headers["Content-Type"] == "text/csv; charset=utf-8"
        assert response.headers["Cache-Control"] == "private, no-store"
        reader = csv.DictReader(StringIO(response.text))
        data = list(reader)
        assert reader.fieldnames == [
            "start_date",
            "end_date_exclusive",
            "as_of",
            *exports.EXPORT_COLUMNS[report_kind],
        ]
        if report_kind == "lead-sources":
            assert data == []
        if report_kind == "pipeline-funnel":
            assert all(row["deal_count"] == "0" and row["currency"] == "" for row in data)
        invalid = await client.get(url, params={**params, "limit": 1})
        assert invalid.status_code == 422, invalid.text
        invalid = await client.get(
            url, params=[*params.items(), ("start_date", params["start_date"])]
        )
        assert invalid.status_code == 422, invalid.text

    monkeypatch.setattr(
        exports,
        "get_settings",
        lambda: SimpleNamespace(APP_ENV="production", CRM_REPORT_EXPORT_REQUIRE_REDIS=False),
    )
    result = await client.get(f"{REPORTS}/overview/export", params=report_dates)
    assert result.status_code == 503
    assert result.json()["error"]["details"] is None
