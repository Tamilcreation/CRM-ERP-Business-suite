"""Query contracts shared by JSON reports and CSV exports."""

import re
from datetime import UTC, date, datetime, timedelta
from typing import Annotated, Self
from uuid import UUID

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, model_validator

from app.modules.crm.schemas import validate_iso_currency


def parse_report_date(value: object) -> date:
    if type(value) is date:
        return value
    if not isinstance(value, str) or re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value) is None:
        raise ValueError("Enter a date in YYYY-MM-DD format.")
    return date.fromisoformat(value)


ReportDate = Annotated[date, BeforeValidator(parse_report_date)]


class ReportWindow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    start_date: ReportDate
    end_date_exclusive: ReportDate

    @model_validator(mode="after")
    def validate_window(self) -> Self:
        days = (self.end_date_exclusive - self.start_date).days
        if not 1 <= days <= 366:
            raise ValueError("The report date window must be between 1 and 366 days.")
        if self.end_date_exclusive > datetime.now(UTC).date() + timedelta(days=1):
            raise ValueError("The exclusive end cannot be after tomorrow (UTC).")
        return self


class FunnelFilters(ReportWindow):
    pipeline_id: UUID
    currency: Annotated[str | None, BeforeValidator(validate_iso_currency)] = None


class SourceFilters(ReportWindow):
    source_id: UUID | None = None


class SourcePageFilters(SourceFilters):
    limit: int = Field(default=25, ge=1, le=100)
    offset: int = Field(default=0, ge=0, le=2**63 - 1)


class ReportRead(BaseModel):
    start_date: date
    end_date_exclusive: date
    as_of: datetime
