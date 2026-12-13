"""Report filter contracts shared by read and export requests."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from app.modules.crm.reports.schemas import FunnelFilters, ReportWindow, SourcePageFilters
from pydantic import ValidationError


@pytest.mark.parametrize("start", ["2025-02-29", "2024-2-29", "2024-02-29T00:00:00Z", "20240229"])
def test_dates_require_calendar_dates_in_exact_format(start: str) -> None:
    with pytest.raises(ValidationError):
        ReportWindow.model_validate({"start_date": start, "end_date_exclusive": "2024-03-01"})


def test_utc_window_bounds() -> None:
    tomorrow = datetime.now(UTC).date() + timedelta(days=1)
    for days, end in [(0, tomorrow), (-1, tomorrow), (367, tomorrow), (5, tomorrow + timedelta(1))]:
        with pytest.raises(ValidationError):
            ReportWindow.model_validate(
                {"start_date": end - timedelta(days=days), "end_date_exclusive": end}
            )
    valid = ReportWindow.model_validate(
        {"start_date": tomorrow - timedelta(days=366), "end_date_exclusive": tomorrow}
    )
    assert valid.end_date_exclusive == tomorrow


def test_currency_and_pagination_contracts() -> None:
    dates = {"start_date": "2024-02-29", "end_date_exclusive": "2024-03-01"}
    filters = FunnelFilters.model_validate({**dates, "pipeline_id": uuid4(), "currency": " usd "})
    assert filters.currency == "USD"
    for invalid in [{"limit": 0}, {"limit": 101}, {"offset": -1}, {"offset": 2**63}]:
        with pytest.raises(ValidationError):
            SourcePageFilters.model_validate({**dates, **invalid})
    page = SourcePageFilters.model_validate(dates)
    assert (page.limit, page.offset) == (25, 0)
