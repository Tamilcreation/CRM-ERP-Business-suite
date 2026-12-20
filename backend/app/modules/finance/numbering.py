"""Race-safe per-tenant document numbering for Finance GL journals."""

import uuid
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.finance.models import FinNumberSequence, FinSequenceDocType

_DOC_PREFIX: dict[FinSequenceDocType, str] = {
    FinSequenceDocType.JOURNAL_ENTRY: "JE",
}


async def allocate_finance_document_number(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    doc_type: FinSequenceDocType,
    seq_year: int,
) -> str:
    """Atomically allocate `JE-YYYY-NNNNNN` using the caller's posting_date year."""
    prefix = _DOC_PREFIX[doc_type]
    now = datetime.now(UTC)
    dialect = session.get_bind().dialect.name

    values = {
        "id": uuid.uuid4(),
        "tenant_id": tenant_id,
        "doc_type": doc_type.value,
        "prefix": prefix,
        "seq_year": seq_year,
        "last_number": 1,
        "updated_at": now,
    }
    if dialect == "postgresql":
        stmt = (
            pg_insert(FinNumberSequence)
            .values(values)
            .on_conflict_do_update(
                constraint="uq_fin_number_sequences_tenant_type_year",
                set_={
                    "last_number": FinNumberSequence.last_number + 1,
                    "updated_at": now,
                },
            )
            .returning(FinNumberSequence.last_number)
        )
    else:
        stmt = (
            sqlite_insert(FinNumberSequence)
            .values(values)
            .on_conflict_do_update(
                index_elements=["tenant_id", "doc_type", "seq_year"],
                set_={
                    "last_number": FinNumberSequence.last_number + 1,
                    "updated_at": now,
                },
            )
            .returning(FinNumberSequence.last_number)
        )

    next_number = int((await session.execute(stmt)).scalar_one())
    return f"{prefix}-{seq_year}-{next_number:06d}"
