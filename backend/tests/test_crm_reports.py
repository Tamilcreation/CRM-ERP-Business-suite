"""Report endpoint contract checks through the normal authentication flow."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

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
