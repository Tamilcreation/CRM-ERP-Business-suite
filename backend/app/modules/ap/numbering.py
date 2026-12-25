"""Race-safe, gapless FY-scoped AP document numbering (`BILL-`, `DNAP-`, `CNAP-`)."""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.ap.common import ap_conflict
from app.modules.ap.models import ApNumberSequence, ApSequenceDocType
from app.modules.ar.numbering_format import MAX_DOC_SEQUENCE, compute_fy_short_code
from app.modules.finance.models import FinFiscalYear

DEFAULT_AP_PREFIXES: dict[ApSequenceDocType, str] = {
    ApSequenceDocType.BILL: "BILL",
    ApSequenceDocType.DEBIT_NOTE: "DNAP",
    ApSequenceDocType.CREDIT_NOTE: "CNAP",
}


async def allocate_ap_document_number(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    doc_type: ApSequenceDocType,
    fiscal_year: FinFiscalYear,
    posting_date: date,
) -> str:
    """Atomically allocate the next sequential AP document number LAST inside the commit tx."""
    prefix = DEFAULT_AP_PREFIXES[doc_type]
    fy_short = compute_fy_short_code(fiscal_year.start_date, fiscal_year.end_date)
    now = datetime.now(UTC)

    stmt = select(ApNumberSequence).where(
        ApNumberSequence.tenant_id == tenant_id,
        ApNumberSequence.doc_type == doc_type.value,
        ApNumberSequence.series_prefix == prefix,
        ApNumberSequence.fiscal_year_id == fiscal_year.id,
    )
    if session.get_bind().dialect.name == "postgresql":
        stmt = stmt.with_for_update()
    seq_row = (await session.execute(stmt)).scalar_one_or_none()

    if seq_row is None:
        next_num = 1
        seq_row = ApNumberSequence(
            id=uuid.uuid4(),
            tenant_id=tenant_id,
            doc_type=doc_type.value,
            series_prefix=prefix,
            fiscal_year_id=fiscal_year.id,
            fy_short_code=fy_short,
            last_number=next_num,
            last_posted_date=posting_date,
            updated_at=now,
        )
        session.add(seq_row)
        await session.flush()
    else:
        next_num = int(seq_row.last_number) + 1
        if next_num > MAX_DOC_SEQUENCE:
            raise ap_conflict(
                f"AP sequence '{prefix}-{fy_short}' exceeded maximum {MAX_DOC_SEQUENCE}.",
                code="sequence_exhausted",
            )
        seq_row.last_number = next_num
        if seq_row.last_posted_date is None or posting_date > seq_row.last_posted_date:
            seq_row.last_posted_date = posting_date
        seq_row.updated_at = now
        await session.flush()

    return f"{prefix}-{fy_short}-{next_num:06d}"
