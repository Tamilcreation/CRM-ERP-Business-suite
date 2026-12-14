"""Race-safe per-tenant, per-UTC-year document sequence allocator for Inventory 3A."""

import uuid
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.inventory.models import InvNumberSequence, InvSequenceDocType

_DOC_PREFIXES: dict[InvSequenceDocType, str] = {
    InvSequenceDocType.TRANSFER: "TRF",
    InvSequenceDocType.ADJUSTMENT: "ADJ",
}


async def allocate_inventory_document_number(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    doc_type: InvSequenceDocType,
    now_utc: datetime | None = None,
) -> str:
    """Atomically allocate `TRF-YYYY-NNNNNN` or `ADJ-YYYY-NNNNNN` using UTC calendar year."""
    ts = now_utc or datetime.now(UTC)
    if ts.tzinfo is not None:
        ts = ts.astimezone(UTC)
    seq_year = ts.year
    prefix = _DOC_PREFIXES[doc_type]

    dialect_name = session.get_bind().dialect.name
    values = dict(
        id=uuid.uuid4(),
        tenant_id=tenant_id,
        doc_type=doc_type.value,
        prefix=prefix,
        seq_year=seq_year,
        last_number=1,
        updated_at=ts,
    )
    conflict_update = {
        "last_number": InvNumberSequence.last_number + 1,
        "updated_at": ts,
    }
    if dialect_name == "postgresql":
        stmt = (
            pg_insert(InvNumberSequence)
            .values(**values)
            .on_conflict_do_update(
                index_elements=["tenant_id", "doc_type", "seq_year"],
                set_=conflict_update,
            )
            .returning(InvNumberSequence.last_number)
        )
        next_number = int((await session.execute(stmt)).scalar_one())
    else:
        sqlite_stmt = (
            sqlite_insert(InvNumberSequence)
            .values(**values)
            .on_conflict_do_update(
                index_elements=["tenant_id", "doc_type", "seq_year"],
                set_=conflict_update,
            )
            .returning(InvNumberSequence.last_number)
        )
        next_number = int((await session.execute(sqlite_stmt)).scalar_one())
    return f"{prefix}-{seq_year:04d}-{next_number:06d}"
