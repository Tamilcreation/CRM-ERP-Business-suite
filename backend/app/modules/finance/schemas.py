"""Pydantic v2 request/response schemas for Sub-Phase 3C Core Finance & GL."""

from datetime import date, datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import ConfigDict, Field, field_validator, model_validator

from app.common.schemas import BaseSchema
from app.modules.finance.common import MAX_JOURNAL_TOTAL, MAX_LINE_AMOUNT, MAX_LINES_PER_JOURNAL
from app.modules.finance.models import (
    AccountType,
    FiscalPeriodStatus,
    FiscalYearStatus,
    JournalEntryStatus,
    NormalBalance,
    PartnerType,
)


def _strip_required(value: str) -> str:
    stripped = value.strip()
    if not stripped:
        raise ValueError("Value must not be blank.")
    return stripped


def _strip_optional(value: str | None) -> str | None:
    if value is None:
        return None
    stripped = value.strip()
    return stripped or None


class StrictFinanceRequest(BaseSchema):
    """Base request model rejecting unknown fields (anti-forgery for source_*)."""

    model_config = ConfigDict(extra="forbid", from_attributes=True, str_strip_whitespace=False)


# --- Finance Settings & Initialization ---


class FinanceSettingsRead(BaseSchema):
    """Tenant finance policy snapshot."""

    gl_functional_currency: str | None
    gl_initialized_at: datetime | None
    gl_posting_enabled: bool
    allow_self_posting_journal: bool
    fiscal_year_start_month: int
    accounting_basis: str
    has_fiscal_years: bool
    has_posted_journals: bool


class FinanceInitializeRequest(StrictFinanceRequest):
    """Explicit opt-in initialization of COA template, functional currency, and initial FY."""

    functional_currency: str = Field(min_length=3, max_length=3)
    fiscal_year_start_month: int = Field(default=1, ge=1, le=12)
    initial_fiscal_year_start_year: int = Field(ge=2020, le=9999)
    seed_coa_template: bool = True

    @field_validator("functional_currency")
    @classmethod
    def _upper_curr(cls, v: str) -> str:
        return _strip_required(v).upper()


class FinanceInitializeResponse(BaseSchema):
    """Summary returned after explicit organization GL initialization."""

    settings: FinanceSettingsRead
    accounts_created: int
    fiscal_year_id: UUID
    fiscal_year_code: str
    periods_created: int


# --- Chart of Accounts ---


class AccountCreate(StrictFinanceRequest):
    """Payload to create one GL account."""

    code: str = Field(min_length=1, max_length=32, pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
    name: str = Field(min_length=1, max_length=160)
    account_type: AccountType
    parent_account_id: UUID | None = None
    account_subtype: str | None = Field(default=None, max_length=40)
    is_contra: bool = False
    is_group: bool = False
    currency: str | None = Field(default=None, min_length=3, max_length=3)
    description: str | None = Field(default=None, max_length=500)
    is_active: bool = True

    @field_validator("code", "name")
    @classmethod
    def _clean_req(cls, v: str) -> str:
        return _strip_required(v)

    @field_validator("account_subtype", "description")
    @classmethod
    def _clean_opt(cls, v: str | None) -> str | None:
        return _strip_optional(v)

    @field_validator("currency")
    @classmethod
    def _clean_curr(cls, v: str | None) -> str | None:
        cleaned = _strip_optional(v)
        return cleaned.upper() if cleaned else None


class AccountUpdate(StrictFinanceRequest):
    """Payload to update an existing GL account (classification locked post-posting)."""

    expected_version: int = Field(ge=1)
    name: str | None = Field(default=None, min_length=1, max_length=160)
    parent_account_id: UUID | None = None
    account_type: AccountType | None = None
    account_subtype: str | None = Field(default=None, max_length=40)
    is_contra: bool | None = None
    is_group: bool | None = None
    currency: str | None = Field(default=None, min_length=3, max_length=3)
    description: str | None = Field(default=None, max_length=500)
    is_active: bool | None = None

    @field_validator("name")
    @classmethod
    def _clean_name(cls, v: str | None) -> str | None:
        if v is None:
            return None
        return _strip_required(v)

    @field_validator("account_subtype", "description")
    @classmethod
    def _clean_opt(cls, v: str | None) -> str | None:
        return _strip_optional(v)

    @field_validator("currency")
    @classmethod
    def _clean_curr(cls, v: str | None) -> str | None:
        cleaned = _strip_optional(v)
        return cleaned.upper() if cleaned else None


class AccountRead(BaseSchema):
    """Serialized Chart of Accounts record."""

    id: UUID
    code: str
    name: str
    account_type: AccountType
    account_subtype: str | None
    normal_balance: NormalBalance
    is_contra: bool
    is_group: bool
    is_system: bool
    parent_account_id: UUID | None
    parent_account_code: str | None = None
    parent_account_name: str | None = None
    currency: str | None
    description: str | None
    is_active: bool
    has_postings: bool = False
    version: int
    created_at: datetime
    updated_at: datetime


# --- Fiscal Years & Periods ---


class FiscalYearCreate(StrictFinanceRequest):
    """Create a fiscal year and auto-generate exactly 12 monthly periods."""

    start_year: int = Field(ge=2020, le=9999)
    code: str | None = Field(default=None, min_length=1, max_length=32)
    name: str | None = Field(default=None, min_length=1, max_length=80)

    @field_validator("code", "name")
    @classmethod
    def _clean_opt(cls, v: str | None) -> str | None:
        return _strip_optional(v)


class FiscalPeriodRead(BaseSchema):
    """Serialized monthly accounting period."""

    id: UUID
    fiscal_year_id: UUID
    fiscal_year_code: str | None = None
    period_number: int
    code: str
    name: str
    start_date: date
    end_date: date
    status: FiscalPeriodStatus
    closed_at: datetime | None
    closed_by_membership_id: UUID | None
    reopened_at: datetime | None
    reopen_reason: str | None
    version: int
    updated_at: datetime


class FiscalYearRead(BaseSchema):
    """Serialized fiscal year with optional embedded periods."""

    id: UUID
    code: str
    name: str
    start_date: date
    end_date: date
    status: FiscalYearStatus
    version: int
    periods: list[FiscalPeriodRead] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime


class VersionActionRequest(StrictFinanceRequest):
    """Optimistic concurrency precondition payload for lifecycle transitions."""

    expected_version: int = Field(ge=1)


class PeriodReopenRequest(StrictFinanceRequest):
    """Admin-only period reopen payload requiring an explicit audit reason."""

    expected_version: int = Field(ge=1)
    reason: str = Field(min_length=3, max_length=255)

    @field_validator("reason")
    @classmethod
    def _clean_reason(cls, v: str) -> str:
        return _strip_required(v)


# --- Journal Entries & Lines ---


class JournalLineInput(StrictFinanceRequest):
    """One debit or credit line supplied on journal create/update."""

    account_id: UUID
    debit_amount: Decimal = Field(
        default=Decimal("0.00"), ge=Decimal("0.00"), le=MAX_LINE_AMOUNT, decimal_places=2
    )
    credit_amount: Decimal = Field(
        default=Decimal("0.00"), ge=Decimal("0.00"), le=MAX_LINE_AMOUNT, decimal_places=2
    )
    branch_id: UUID | None = None
    memo: str | None = Field(default=None, max_length=255)
    partner_type: PartnerType | None = None
    partner_id: UUID | None = None

    @field_validator("memo")
    @classmethod
    def _clean_memo(cls, v: str | None) -> str | None:
        return _strip_optional(v)

    @model_validator(mode="after")
    def _validate_line(self) -> "JournalLineInput":
        has_debit = self.debit_amount > Decimal("0.00")
        has_credit = self.credit_amount > Decimal("0.00")
        if has_debit == has_credit:
            raise ValueError("Each journal line must have exactly one positive debit or credit.")
        if (self.partner_type is None) != (self.partner_id is None):
            raise ValueError("partner_type and partner_id must both be set or both be null.")
        return self


class JournalEntryCreate(StrictFinanceRequest):
    """Public manual/opening-balance draft journal payload (cannot forge source_*)."""

    posting_date: date
    description: str = Field(min_length=1, max_length=500)
    entry_kind: Literal["manual", "opening_balance"] = "manual"
    reference: str | None = Field(default=None, max_length=100)
    notes: str | None = Field(default=None, max_length=10000)
    lines: list[JournalLineInput] = Field(min_length=1, max_length=MAX_LINES_PER_JOURNAL)

    @field_validator("description")
    @classmethod
    def _clean_desc(cls, v: str) -> str:
        return _strip_required(v)

    @field_validator("reference", "notes")
    @classmethod
    def _clean_opt(cls, v: str | None) -> str | None:
        return _strip_optional(v)

    @model_validator(mode="after")
    def _validate_totals_bound(self) -> "JournalEntryCreate":
        td = sum((ln.debit_amount for ln in self.lines), Decimal("0.00"))
        tc = sum((ln.credit_amount for ln in self.lines), Decimal("0.00"))
        if td > MAX_JOURNAL_TOTAL or tc > MAX_JOURNAL_TOTAL:
            raise ValueError(f"Journal total exceeds maximum allowed amount {MAX_JOURNAL_TOTAL}.")
        return self


class JournalEntryUpdate(StrictFinanceRequest):
    """Update a draft journal entry header and/or full line set."""

    expected_version: int = Field(ge=1)
    posting_date: date | None = None
    description: str | None = Field(default=None, min_length=1, max_length=500)
    reference: str | None = Field(default=None, max_length=100)
    notes: str | None = Field(default=None, max_length=10000)
    lines: list[JournalLineInput] | None = Field(
        default=None, min_length=1, max_length=MAX_LINES_PER_JOURNAL
    )

    @field_validator("description")
    @classmethod
    def _clean_desc(cls, v: str | None) -> str | None:
        if v is None:
            return None
        return _strip_required(v)

    @field_validator("reference", "notes")
    @classmethod
    def _clean_opt(cls, v: str | None) -> str | None:
        return _strip_optional(v)

    @model_validator(mode="after")
    def _validate_totals_bound(self) -> "JournalEntryUpdate":
        if self.lines is not None:
            td = sum((ln.debit_amount for ln in self.lines), Decimal("0.00"))
            tc = sum((ln.credit_amount for ln in self.lines), Decimal("0.00"))
            if td > MAX_JOURNAL_TOTAL or tc > MAX_JOURNAL_TOTAL:
                raise ValueError(
                    f"Journal total exceeds maximum allowed amount {MAX_JOURNAL_TOTAL}."
                )
        return self


class JournalPostRequest(StrictFinanceRequest):
    """Post a balanced draft journal entry (optional reason for soft-closed override)."""

    expected_version: int = Field(ge=1)
    closed_period_override_reason: str | None = Field(default=None, min_length=3, max_length=255)

    @field_validator("closed_period_override_reason")
    @classmethod
    def _clean_reason(cls, v: str | None) -> str | None:
        return _strip_optional(v)


class JournalReverseRequest(StrictFinanceRequest):
    """Reverse a posted journal entry with a reciprocal balanced journal entry."""

    expected_version: int = Field(ge=1)
    reversal_date: date
    reason: str = Field(min_length=3, max_length=255)
    closed_period_override_reason: str | None = Field(default=None, min_length=3, max_length=255)

    @field_validator("reason")
    @classmethod
    def _clean_req_reason(cls, v: str) -> str:
        return _strip_required(v)

    @field_validator("closed_period_override_reason")
    @classmethod
    def _clean_opt_reason(cls, v: str | None) -> str | None:
        return _strip_optional(v)


class JournalLineRead(BaseSchema):
    """Serialized journal entry line including account display labels."""

    id: UUID
    line_number: int
    account_id: UUID
    account_code: str
    account_name: str
    account_type: AccountType
    branch_id: UUID | None
    currency: str
    debit_amount: Decimal
    credit_amount: Decimal
    memo: str | None
    partner_type: PartnerType | None
    partner_id: UUID | None


class JournalEntryRead(BaseSchema):
    """Serialized journal entry header."""

    id: UUID
    entry_number: str
    fiscal_period_id: UUID
    fiscal_period_code: str | None = None
    posting_date: date
    status: JournalEntryStatus
    currency: str
    total_debit: Decimal
    total_credit: Decimal
    is_balanced: bool
    line_count: int = 0
    description: str
    reference: str | None
    source_module: str
    source_type: str | None
    source_id: UUID | None
    source_event: str | None
    creator_membership_id: UUID
    posted_at: datetime | None
    posted_by_membership_id: UUID | None
    reverses_entry_id: UUID | None
    reversed_by_entry_id: UUID | None
    closed_period_override_reason: str | None
    notes: str | None
    version: int
    created_at: datetime
    updated_at: datetime


class JournalEntryDetailRead(JournalEntryRead):
    """Serialized journal entry header with full ordered lines."""

    lines: list[JournalLineRead] = Field(default_factory=list)


# --- Financial Reports ---


class TrialBalanceRow(BaseSchema):
    """One account row in the Trial Balance report."""

    account_id: UUID
    account_code: str
    account_name: str
    account_type: AccountType
    normal_balance: NormalBalance
    is_contra: bool
    opening_debit: Decimal
    opening_credit: Decimal
    period_debit: Decimal
    period_credit: Decimal
    closing_debit: Decimal
    closing_credit: Decimal


class TrialBalanceReport(BaseSchema):
    """Per-currency Trial Balance proving sum(debit) == sum(credit)."""

    currency: str
    from_date: date | None
    to_date: date
    rows: list[TrialBalanceRow]
    total_opening_debit: Decimal
    total_opening_credit: Decimal
    total_period_debit: Decimal
    total_period_credit: Decimal
    total_closing_debit: Decimal
    total_closing_credit: Decimal
    is_balanced: bool


class GeneralLedgerLineRow(BaseSchema):
    """One chronological journal line in an account's General Ledger detail."""

    entry_id: UUID
    entry_number: str
    posting_date: date
    status: JournalEntryStatus
    source_module: str
    description: str
    reference: str | None
    memo: str | None
    debit_amount: Decimal
    credit_amount: Decimal
    running_balance: Decimal


class GeneralLedgerReport(BaseSchema):
    """Paginated account activity with opening and closing normal-side balances."""

    account_id: UUID
    account_code: str
    account_name: str
    account_type: AccountType
    normal_balance: NormalBalance
    currency: str
    from_date: date
    to_date: date
    opening_balance: Decimal
    closing_balance: Decimal
    period_debit: Decimal
    period_credit: Decimal
    rows: list[GeneralLedgerLineRow]
    total_rows: int
    limit: int
    offset: int


class FinancialStatementRow(BaseSchema):
    """One account line inside P&L or Balance Sheet."""

    account_id: UUID
    account_code: str
    account_name: str
    account_type: AccountType
    account_subtype: str | None
    is_contra: bool
    amount: Decimal


class ProfitAndLossReport(BaseSchema):
    """Accrual Profit & Loss statement in organization functional currency."""

    currency: str
    from_date: date
    to_date: date
    revenue_rows: list[FinancialStatementRow]
    expense_rows: list[FinancialStatementRow]
    total_revenue: Decimal
    total_expenses: Decimal
    net_income: Decimal


class BalanceSheetReport(BaseSchema):
    """Balance Sheet separating posted equity, prior unclosed earnings, and current net income."""

    currency: str
    as_of_date: date
    current_fiscal_year_start: date | None
    asset_rows: list[FinancialStatementRow]
    liability_rows: list[FinancialStatementRow]
    equity_rows: list[FinancialStatementRow]
    total_assets: Decimal
    total_liabilities: Decimal
    posted_equity: Decimal
    prior_years_unclosed_earnings: Decimal
    current_year_net_income: Decimal
    total_equity: Decimal
    total_liabilities_and_equity: Decimal
    is_balanced: bool
