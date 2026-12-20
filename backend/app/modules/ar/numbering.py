"""Race-safe, gapless Rule 46(b) FY-scoped AR numbering with date monotonicity (A18)."""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.ar.common import conflict
from app.modules.ar.models import ArNumberSequence, ArSequenceDocType
from app.modules.ar.numbering_format import (
    MAX_DOC_SEQUENCE,
    compute_fy_short_code,
    format_ar_document_number,
    validate_series_prefix,
)
from app.modules.finance.models import FinFiscalYear


async def check_ar_date_not_before_last_issued(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    doc_type: ArSequenceDocType,
    series_prefix: str,
    fiscal_year: FinFiscalYear,
    doc_date: date,
) -> None:
    """Fast pre-check before GL posting so decreasing dates fail without touching GL state (A18)."""
    norm_prefix = validate_series_prefix(series_prefix)
    fy_short = compute_fy_short_code(fiscal_year.start_date, fiscal_year.end_date)
    last_date = await session.scalar(
        select(ArNumberSequence.last_issued_date).where(
            ArNumberSequence.tenant_id == tenant_id,
            ArNumberSequence.doc_type == doc_type.value,
            ArNumberSequence.series_prefix == norm_prefix,
            ArNumberSequence.fiscal_year_id == fiscal_year.id,
        )
    )
    if last_date is not None and doc_date < last_date:
        raise conflict(
            f"Document date {doc_date.isoformat()} precedes last issued date "
            f"{last_date.isoformat()} in series '{norm_prefix}-{fy_short}'.",
            code="invoice_date_before_last_issued",
        )


async def allocate_ar_document_number(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    doc_type: ArSequenceDocType,
    series_prefix: str,
    fiscal_year: FinFiscalYear,
    doc_date: date,
) -> str:
    """Atomically allocate the next Rule 46(b) serial number LAST inside the commit tx (A18).

    Enforces strictly non-decreasing `doc_date >= last_issued_date` within each
    `(tenant_id, doc_type, series_prefix, fiscal_year_id)` series (`409`).
    """
    norm_prefix = validate_series_prefix(series_prefix)
    fy_short = compute_fy_short_code(fiscal_year.start_date, fiscal_year.end_date)
    now = datetime.now(UTC)

    stmt = select(ArNumberSequence).where(
        ArNumberSequence.tenant_id == tenant_id,
        ArNumberSequence.doc_type == doc_type.value,
        ArNumberSequence.series_prefix == norm_prefix,
        ArNumberSequence.fiscal_year_id == fiscal_year.id,
    )
    if session.get_bind().dialect.name == "postgresql":
        stmt = stmt.with_for_update()
    seq_row = (await session.execute(stmt)).scalar_one_or_none()

    if seq_row is None:
        # First issuance in this series/FY (safe under UNIQUE constraint).
        next_num = 1
        seq_row = ArNumberSequence(
            id=uuid.uuid4(),
            tenant_id=tenant_id,
            doc_type=doc_type.value,
            series_prefix=norm_prefix,
            fiscal_year_id=fiscal_year.id,
            fy_short_code=fy_short,
            last_number=next_num,
            last_issued_date=doc_date,
            updated_at=now,
        )
        session.add(seq_row)
        await session.flush()
    else:
        if doc_date < seq_row.last_issued_date:
            raise conflict(
                f"Document date {doc_date.isoformat()} precedes last issued date "
                f"{seq_row.last_issued_date.isoformat()} in series '{norm_prefix}-{fy_short}'.",
                code="invoice_date_before_last_issued",
            )
        next_num = int(seq_row.last_number) + 1
        if next_num > MAX_DOC_SEQUENCE:
            raise conflict(
                f"Sequence '{norm_prefix}-{fy_short}' exceeded maximum {MAX_DOC_SEQUENCE}.",
                code="sequence_exhausted",
            )
        seq_row.last_number = next_num
        seq_row.last_issued_date = doc_date
        seq_row.updated_at = now
        await session.flush()

    return format_ar_document_number(norm_prefix, fy_short, next_num)
