"""Pydantic v2 response schemas for Phase 3D-3c Historical AR & AP Aging reports."""

from __future__ import annotations

from datetime import date
from typing import Literal
from uuid import UUID

from pydantic import BaseModel

AgingDomainLiteral = Literal["ar", "ap"]
AgingBucketLiteral = Literal[
    "current",
    "1_30",
    "31_60",
    "61_90",
    "91_plus",
    "unclassified",
    "negative_balance",
]


class AgingTotalsRead(BaseModel):
    """Exact decimal totals over the full filtered dataset (independent of pagination)."""

    currency: str
    current_amount: str
    bucket_1_30_amount: str
    bucket_31_60_amount: str
    bucket_61_90_amount: str
    bucket_91_plus_amount: str
    unclassified_amount: str
    negative_balance_amount: str
    total_outstanding: str
    unapplied_advance: str
    document_count: int
    unclassified_count: int
    negative_balance_count: int
    has_anomalies: bool


class AgingReconciliationBridgeRead(BaseModel):
    """Control-account reconciliation bridge (populated only on unfiltered summaries)."""

    control_account_id: UUID
    control_account_code: str
    control_account_name: str
    aging_subledger_total: str
    full_subledger_total: str
    orphan_notes_adjustment: str
    gl_module_posted: str
    gl_payments_module_posted: str
    gl_manual_or_other: str
    gl_control_balance: str
    variance: str
    is_reconciled: bool
    advance_account_id: UUID | None
    advance_account_code: str | None
    advance_account_name: str | None
    advance_subledger_total: str
    advance_gl_payments_module_posted: str
    advance_gl_manual_or_other: str
    advance_gl_balance: str
    advance_variance: str
    advance_is_reconciled: bool
    has_manual_gl_activity: bool


class AgingPartySummaryRead(BaseModel):
    """Party-level aging rollup (customer for AR, supplier for AP)."""

    party_id: UUID
    party_code: str | None
    party_name: str
    currency: str
    current_amount: str
    bucket_1_30_amount: str
    bucket_31_60_amount: str
    bucket_61_90_amount: str
    bucket_91_plus_amount: str
    unclassified_amount: str
    negative_balance_amount: str
    total_outstanding: str
    unapplied_advance: str
    document_count: int
    unclassified_count: int
    negative_balance_count: int
    oldest_due_date: date | None


class AgingSummaryReportRead(BaseModel):
    """Paginated party-level historical aging summary with dataset totals & optional GL bridge."""

    domain: AgingDomainLiteral
    as_of_date: date
    org_timezone: str
    currency: str
    is_filtered: bool
    items: list[AgingPartySummaryRead]
    totals: AgingTotalsRead
    reconciliation: AgingReconciliationBridgeRead | None
    total_parties: int
    limit: int
    offset: int


class AgingDocumentDetailRead(BaseModel):
    """Document-level historical aging detail row (invoice for AR, bill for AP)."""

    document_id: UUID
    document_number: str | None
    external_reference: str | None
    party_id: UUID
    party_code: str | None
    party_name: str
    accounting_date: date
    due_date: date | None
    currency: str
    original_amount: str
    increasing_notes_amount: str
    decreasing_notes_amount: str
    net_note_adjustments: str
    net_applied_amount: str
    outstanding_amount: str
    days_overdue: int | None
    bucket: AgingBucketLiteral
    as_of_date: date


class AgingDetailReportRead(BaseModel):
    """Paginated document-level historical aging report with full filtered dataset totals."""

    domain: AgingDomainLiteral
    as_of_date: date
    org_timezone: str
    currency: str
    items: list[AgingDocumentDetailRead]
    totals: AgingTotalsRead
    total_documents: int
    limit: int
    offset: int
