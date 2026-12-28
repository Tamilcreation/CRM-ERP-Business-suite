"""Cash/bank account mapping management and one-way Customer Receipts activation."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID

from fastapi import Request
from sqlalchemy import and_, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AppError, ConflictError, NotFoundError
from app.core.idempotency import begin_idempotency, complete_idempotency
from app.modules.ap.models import ApBill
from app.modules.ar.common import (
    ASSET_TYPES,
    LIABILITY_TYPES,
    require_idempotency_key,
    resolve_system_account,
)
from app.modules.ar.models import ArInvoice
from app.modules.ar.money import ZERO, round2
from app.modules.audit.service import record_audit_event
from app.modules.authentication.dependencies import TenantPrincipalContext
from app.modules.finance.models import (
    FinAccount,
    FinJournalEntry,
    FinJournalLine,
    JournalEntryStatus,
)
from app.modules.organizations.models import OrganizationSetting
from app.modules.payments.common import BANK_METHODS, lock_org_settings_for_share
from app.modules.payments.models import (
    FinPaymentAccount,
    PaymentAccountKind,
    PaymentMethod,
)
from app.modules.payments.schemas import (
    PaymentAccountCreateRequest,
    PaymentAccountListRead,
    PaymentAccountRead,
    PaymentAccountUpdateRequest,
    ReceiptsActivateRequest,
    ReceiptsSettingsRead,
    SupplierPaymentsActivateRequest,
    SupplierPaymentsSettingsRead,
)


def _require_any_perm(principal: TenantPrincipalContext, codes: tuple[str, ...]) -> None:
    if not any(code in principal.permissions for code in codes):
        raise AppError(
            f"Missing required permission (one of): {', '.join(codes)}",
            code="forbidden",
            status_code=403,
        )


def _require_perm(principal: TenantPrincipalContext, code: str) -> None:
    if code not in principal.permissions:
        raise AppError(
            f"Missing required permission: {code}",
            code="forbidden",
            status_code=403,
        )


async def get_receipts_settings(
    session: AsyncSession, *, principal: TenantPrincipalContext
) -> ReceiptsSettingsRead:
    tenant_id = principal.active_organization_id
    row = await lock_org_settings_for_share(session, tenant_id=tenant_id)
    return ReceiptsSettingsRead(
        receipts_enabled=row.receipts_enabled,
        receipts_activated_at=row.receipts_activated_at,
        receipts_default_advance_account_id=row.receipts_default_advance_account_id,
        receipts_allow_self_post=row.receipts_allow_self_post,
        functional_currency=row.gl_functional_currency,
        supplier_payments_enabled=row.supplier_payments_enabled,
    )


async def list_payment_accounts(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    is_active: bool | None = None,
) -> PaymentAccountListRead:
    tenant_id = principal.active_organization_id
    stmt = select(FinPaymentAccount).where(FinPaymentAccount.tenant_id == tenant_id)
    if is_active is not None:
        stmt = stmt.where(FinPaymentAccount.is_active == is_active)
    stmt = stmt.order_by(FinPaymentAccount.code.asc())
    rows = list((await session.execute(stmt)).scalars().all())
    return PaymentAccountListRead(
        items=[PaymentAccountRead.model_validate(r) for r in rows],
        total=len(rows),
    )


async def create_payment_account(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    payload: PaymentAccountCreateRequest,
    idempotency_key: str | None,
    request: Request | None = None,
) -> PaymentAccountRead:
    """Map an active postable cash/bank GL leaf account to a settlement account root."""
    tenant_id = principal.active_organization_id
    raw_key = require_idempotency_key(idempotency_key)
    idem_id, replay = await begin_idempotency(
        session,
        tenant_id=tenant_id,
        actor_user_id=principal.user_id,
        scope="payments.account.create",
        raw_key=raw_key,
        payload=payload.model_dump(mode="json"),
    )
    if replay is not None:
        _require_any_perm(
            principal,
            ("finance:receipts:manage_settings", "finance:supplier_payments:manage_settings"),
        )
        return PaymentAccountRead.model_validate(replay.body)

    settings_row = await lock_org_settings_for_share(session, tenant_id=tenant_id)
    if settings_row.gl_initialized_at is None or not settings_row.gl_functional_currency:
        raise ConflictError("Finance GL must be initialized before mapping payment accounts.")

    if payload.effective_to is not None and payload.effective_to < payload.effective_from:
        raise AppError(
            "effective_to must be >= effective_from.",
            code="validation_error",
            status_code=422,
        )

    methods = sorted(set(payload.method_allowlist))
    if payload.account_kind == PaymentAccountKind.CASH.value:
        if any(m in BANK_METHODS for m in methods):
            raise AppError(
                "Cash payment accounts may only allow the 'cash' method.",
                code="invalid_method_allowlist",
                status_code=422,
            )
    elif PaymentMethod.CASH.value in methods:
        raise AppError(
            "Bank payment accounts may not allow the 'cash' method.",
            code="invalid_method_allowlist",
            status_code=422,
        )

    acct_stmt = select(FinAccount).where(
        FinAccount.tenant_id == tenant_id,
        FinAccount.id == payload.gl_account_id,
        FinAccount.deleted_at.is_(None),
    )
    if session.get_bind().dialect.name == "postgresql":
        acct_stmt = acct_stmt.with_for_update(read=True)
    gl_acct = (await session.execute(acct_stmt)).scalar_one_or_none()
    if gl_acct is None or not gl_acct.is_active or gl_acct.is_group:
        raise AppError(
            "GL account must be an active, postable leaf account.",
            code="invalid_account_mapping",
            status_code=422,
        )
    if gl_acct.account_type != "asset":
        raise AppError(
            "Cash/bank payment accounts must map to an asset GL account.",
            code="invalid_account_mapping",
            status_code=422,
        )
    if gl_acct.account_subtype in (
        "accounts_receivable",
        "inventory",
        "inventory_in_transit",
        "input_cgst",
        "input_sgst",
        "input_igst",
    ):
        raise AppError(
            f"GL account subtype '{gl_acct.account_subtype}' cannot be mapped as cash/bank.",
            code="invalid_account_mapping",
            status_code=422,
        )
    if gl_acct.currency and gl_acct.currency != settings_row.gl_functional_currency:
        raise AppError(
            "Payment account GL currency must match organization functional currency.",
            code="currency_mismatch_functional_gl",
            status_code=422,
        )

    row = FinPaymentAccount(
        tenant_id=tenant_id,
        gl_account_id=gl_acct.id,
        account_kind=payload.account_kind,
        code=payload.code.strip().upper(),
        name=payload.name.strip(),
        masked_label=payload.masked_label.strip() if payload.masked_label else None,
        currency=settings_row.gl_functional_currency,
        method_allowlist=methods,
        effective_from=payload.effective_from,
        effective_to=payload.effective_to,
        is_active=True,
        version=1,
        created_by_membership_id=principal.membership_id,
    )
    session.add(row)
    try:
        await session.flush()
    except IntegrityError as exc:
        raise ConflictError("This GL account is already mapped to a payment account.") from exc

    result = PaymentAccountRead.model_validate(row)
    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="finance.payment_account.created",
        resource_type="fin_payment_account",
        resource_id=row.id,
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        metadata={
            "code": row.code,
            "account_kind": row.account_kind,
            "gl_account_id": str(gl_acct.id),
        },
        request=request,
    )
    await complete_idempotency(
        session,
        idempotency_id=idem_id,
        response_status=201,
        response_body=result.model_dump(mode="json"),
    )
    await session.commit()
    return result


async def update_payment_account(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    account_id: UUID,
    payload: PaymentAccountUpdateRequest,
    request: Request | None = None,
) -> PaymentAccountRead:
    tenant_id = principal.active_organization_id
    stmt = select(FinPaymentAccount).where(
        FinPaymentAccount.tenant_id == tenant_id,
        FinPaymentAccount.id == account_id,
    )
    if session.get_bind().dialect.name == "postgresql":
        stmt = stmt.with_for_update()
    row = (await session.execute(stmt)).scalar_one_or_none()
    if row is None:
        raise NotFoundError("Payment account not found.")
    if row.version != payload.expected_version:
        raise ConflictError("Payment account was modified concurrently. Reload and retry.")

    if payload.name is not None:
        row.name = payload.name.strip()
    if payload.masked_label is not None:
        row.masked_label = payload.masked_label.strip() or None
    if payload.method_allowlist is not None:
        methods = sorted(set(payload.method_allowlist))
        if not methods:
            raise AppError(
                "method_allowlist cannot be empty.", code="validation_error", status_code=422
            )
        if row.account_kind == PaymentAccountKind.CASH.value and any(
            m in BANK_METHODS for m in methods
        ):
            raise AppError(
                "Cash payment accounts may only allow the 'cash' method.",
                code="invalid_method_allowlist",
                status_code=422,
            )
        if (
            row.account_kind == PaymentAccountKind.BANK.value
            and PaymentMethod.CASH.value in methods
        ):
            raise AppError(
                "Bank payment accounts may not allow the 'cash' method.",
                code="invalid_method_allowlist",
                status_code=422,
            )
        row.method_allowlist = list(methods)
    if payload.effective_to is not None:
        if payload.effective_to < row.effective_from:
            raise AppError(
                "effective_to must be >= effective_from.",
                code="validation_error",
                status_code=422,
            )
        row.effective_to = payload.effective_to
    if payload.is_active is not None:
        if payload.is_active and not row.is_active:
            gl_acct = await session.scalar(
                select(FinAccount).where(
                    FinAccount.tenant_id == tenant_id,
                    FinAccount.id == row.gl_account_id,
                    FinAccount.deleted_at.is_(None),
                )
            )
            if gl_acct is None or not gl_acct.is_active or gl_acct.is_group:
                raise AppError(
                    "Underlying GL account is missing, inactive, or a group account.",
                    code="invalid_account_mapping",
                    status_code=422,
                )
            if gl_acct.currency and gl_acct.currency != row.currency:
                raise AppError(
                    "Underlying GL account currency no longer matches payment account currency.",
                    code="currency_mismatch_functional_gl",
                    status_code=422,
                )
        row.is_active = payload.is_active
    row.version += 1
    await session.flush()
    await session.refresh(row, attribute_names=["created_at", "updated_at"])

    result = PaymentAccountRead.model_validate(row)
    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="finance.payment_account.updated",
        resource_type="fin_payment_account",
        resource_id=row.id,
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        metadata={"code": row.code, "is_active": row.is_active, "version": row.version},
        request=request,
    )
    await session.commit()
    return result


async def activate_receipts(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    payload: ReceiptsActivateRequest,
    idempotency_key: str | None,
    request: Request | None = None,
) -> ReceiptsSettingsRead:
    """One-way opt-in activation of Customer Receipts (3D-3a) with strict preflight guards."""
    tenant_id = principal.active_organization_id
    raw_key = require_idempotency_key(idempotency_key)
    idem_id, replay = await begin_idempotency(
        session,
        tenant_id=tenant_id,
        actor_user_id=principal.user_id,
        scope="payments.receipts.activate",
        raw_key=raw_key,
        payload=payload.model_dump(mode="json"),
    )
    if replay is not None:
        _require_perm(principal, "finance:receipts:manage_settings")
        return ReceiptsSettingsRead.model_validate(replay.body)

    settings_stmt = select(OrganizationSetting).where(OrganizationSetting.tenant_id == tenant_id)
    if session.get_bind().dialect.name == "postgresql":
        settings_stmt = settings_stmt.with_for_update()
    settings_row = (await session.execute(settings_stmt)).scalar_one()

    if settings_row.receipts_enabled:
        raise ConflictError("Customer receipts are already enabled for this organization.")
    if settings_row.gl_initialized_at is None or not settings_row.gl_functional_currency:
        raise ConflictError("Finance GL must be initialized before activating customer receipts.")

    # Resolve & validate dedicated liability advance leaf (`2410 customer_advances`)
    if payload.default_advance_account_id is not None:
        adv_acct = await session.scalar(
            select(FinAccount).where(
                FinAccount.tenant_id == tenant_id,
                FinAccount.id == payload.default_advance_account_id,
                FinAccount.deleted_at.is_(None),
            )
        )
        if (
            adv_acct is None
            or not adv_acct.is_active
            or adv_acct.is_group
            or adv_acct.is_contra
            or adv_acct.account_type != "liability"
            or adv_acct.account_subtype in ("accounts_payable", "grni", "deferred_revenue")
        ):
            raise AppError(
                "Advance account must be an active liability leaf dedicated to customer advances.",
                code="invalid_account_mapping",
                status_code=422,
            )
    else:
        adv_acct = await resolve_system_account(
            session,
            tenant_id=tenant_id,
            settings_row=settings_row,
            subtype="customer_advances",
            expected_types=LIABILITY_TYPES,
            require_contra=False,
        )

    if adv_acct.currency and adv_acct.currency != settings_row.gl_functional_currency:
        raise AppError(
            "Customer advance account currency must match organization functional currency.",
            code="currency_mismatch_functional_gl",
            status_code=422,
        )

    # Require at least one active mapped cash/bank payment account in functional currency
    active_pay_accts = int(
        (
            await session.scalar(
                select(func.count(FinPaymentAccount.id)).where(
                    FinPaymentAccount.tenant_id == tenant_id,
                    FinPaymentAccount.is_active.is_(True),
                    FinPaymentAccount.currency == settings_row.gl_functional_currency,
                )
            )
        )
        or 0
    )
    if active_pay_accts == 0:
        raise AppError(
            "Map at least one active cash or bank payment account before activating receipts.",
            code="payment_account_required",
            status_code=409,
        )

    # Preflight: block activation if legacy nonzero `ar_invoices.amount_paid` exists
    legacy_paid_cnt = int(
        (
            await session.scalar(
                select(func.count(ArInvoice.id)).where(
                    ArInvoice.tenant_id == tenant_id,
                    ArInvoice.deleted_at.is_(None),
                    ArInvoice.amount_paid > ZERO,
                )
            )
        )
        or 0
    )
    if legacy_paid_cnt > 0:
        raise AppError(
            "Cannot activate customer receipts while legacy nonzero ar_invoices.amount_paid "
            "rows exist.",
            code="legacy_nonzero_amount_paid",
            status_code=409,
        )

    # Preflight: block activation if unexplained existing GL balance sits on `2410`
    adv_gl_row = (
        await session.execute(
            select(
                func.coalesce(func.sum(FinJournalLine.credit_amount), ZERO),
                func.coalesce(func.sum(FinJournalLine.debit_amount), ZERO),
            )
            .join(
                FinJournalEntry,
                and_(
                    FinJournalEntry.tenant_id == FinJournalLine.tenant_id,
                    FinJournalEntry.id == FinJournalLine.journal_entry_id,
                ),
            )
            .where(
                FinJournalLine.tenant_id == tenant_id,
                FinJournalLine.account_id == adv_acct.id,
                FinJournalEntry.deleted_at.is_(None),
                FinJournalEntry.status.in_(
                    [JournalEntryStatus.POSTED.value, JournalEntryStatus.REVERSED.value]
                ),
            )
        )
    ).one()
    existing_adv_bal = round2(Decimal(adv_gl_row[0] or ZERO) - Decimal(adv_gl_row[1] or ZERO))
    if existing_adv_bal != ZERO:
        raise AppError(
            f"Customer advance account '{adv_acct.code}' already carries a GL balance of "
            f"{existing_adv_bal}. Investigate before activating receipts.",
            code="existing_advance_gl_balance",
            status_code=409,
        )

    settings_row.receipts_enabled = True
    settings_row.receipts_activated_at = datetime.now(UTC)
    settings_row.receipts_default_advance_account_id = adv_acct.id
    if payload.allow_self_post is not None:
        settings_row.receipts_allow_self_post = payload.allow_self_post
    await session.flush()

    result = ReceiptsSettingsRead(
        receipts_enabled=settings_row.receipts_enabled,
        receipts_activated_at=settings_row.receipts_activated_at,
        receipts_default_advance_account_id=settings_row.receipts_default_advance_account_id,
        receipts_allow_self_post=settings_row.receipts_allow_self_post,
        functional_currency=settings_row.gl_functional_currency,
        supplier_payments_enabled=settings_row.supplier_payments_enabled,
    )
    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="finance.receipts.activated",
        resource_type="organization_settings",
        resource_id=tenant_id,
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        metadata={
            "advance_account_id": str(adv_acct.id),
            "advance_account_code": adv_acct.code,
            "allow_self_post": settings_row.receipts_allow_self_post,
        },
        request=request,
    )
    await complete_idempotency(
        session,
        idempotency_id=idem_id,
        response_status=200,
        response_body=result.model_dump(mode="json"),
    )
    await session.commit()
    return result


async def get_supplier_payments_settings(
    session: AsyncSession, *, principal: TenantPrincipalContext
) -> SupplierPaymentsSettingsRead:
    tenant_id = principal.active_organization_id
    row = await lock_org_settings_for_share(session, tenant_id=tenant_id)
    return SupplierPaymentsSettingsRead(
        supplier_payments_enabled=row.supplier_payments_enabled,
        supplier_payments_activated_at=row.supplier_payments_activated_at,
        supplier_payments_default_advance_account_id=(
            row.supplier_payments_default_advance_account_id
        ),
        supplier_payments_allow_self_post=row.supplier_payments_allow_self_post,
        functional_currency=row.gl_functional_currency,
        receipts_enabled=row.receipts_enabled,
    )


async def activate_supplier_payments(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    payload: SupplierPaymentsActivateRequest,
    idempotency_key: str | None,
    request: Request | None = None,
) -> SupplierPaymentsSettingsRead:
    """One-way opt-in activation of Supplier Payments (3D-3b) with strict preflight guards."""
    tenant_id = principal.active_organization_id
    raw_key = require_idempotency_key(idempotency_key)
    idem_id, replay = await begin_idempotency(
        session,
        tenant_id=tenant_id,
        actor_user_id=principal.user_id,
        scope="payments.supplier_payments.activate",
        raw_key=raw_key,
        payload=payload.model_dump(mode="json"),
    )
    if replay is not None:
        _require_perm(principal, "finance:supplier_payments:manage_settings")
        return SupplierPaymentsSettingsRead.model_validate(replay.body)

    settings_stmt = select(OrganizationSetting).where(OrganizationSetting.tenant_id == tenant_id)
    if session.get_bind().dialect.name == "postgresql":
        settings_stmt = settings_stmt.with_for_update()
    settings_row = (await session.execute(settings_stmt)).scalar_one()

    if settings_row.supplier_payments_enabled:
        raise ConflictError("Supplier payments are already enabled for this organization.")
    if settings_row.gl_initialized_at is None or not settings_row.gl_functional_currency:
        raise ConflictError("Finance GL must be initialized before activating supplier payments.")

    # Resolve & validate dedicated asset advance leaf (`1410 supplier_advances`)
    if payload.default_advance_account_id is not None:
        adv_acct = await session.scalar(
            select(FinAccount).where(
                FinAccount.tenant_id == tenant_id,
                FinAccount.id == payload.default_advance_account_id,
                FinAccount.deleted_at.is_(None),
            )
        )
        if (
            adv_acct is None
            or not adv_acct.is_active
            or adv_acct.is_group
            or adv_acct.is_contra
            or adv_acct.account_type != "asset"
            or adv_acct.account_subtype
            in (
                "accounts_receivable",
                "inventory",
                "inventory_in_transit",
                "input_cgst",
                "input_sgst",
                "input_igst",
                "cash",
                "bank",
            )
        ):
            raise AppError(
                "Advance account must be an active asset leaf dedicated to supplier advances.",
                code="invalid_account_mapping",
                status_code=422,
            )
    else:
        adv_acct = await resolve_system_account(
            session,
            tenant_id=tenant_id,
            settings_row=settings_row,
            subtype="supplier_advances",
            expected_types=ASSET_TYPES,
            require_contra=False,
        )

    if adv_acct.currency and adv_acct.currency != settings_row.gl_functional_currency:
        raise AppError(
            "Supplier advance account currency must match organization functional currency.",
            code="currency_mismatch_functional_gl",
            status_code=422,
        )

    # Require at least one active mapped cash/bank payment account in functional currency
    active_pay_accts = int(
        (
            await session.scalar(
                select(func.count(FinPaymentAccount.id)).where(
                    FinPaymentAccount.tenant_id == tenant_id,
                    FinPaymentAccount.is_active.is_(True),
                    FinPaymentAccount.currency == settings_row.gl_functional_currency,
                )
            )
        )
        or 0
    )
    if active_pay_accts == 0:
        raise AppError(
            "Map at least one active cash or bank payment account before activating "
            "supplier payments.",
            code="payment_account_required",
            status_code=409,
        )

    # Preflight: block activation if legacy nonzero `ap_bills.amount_paid` exists
    legacy_paid_cnt = int(
        (
            await session.scalar(
                select(func.count(ApBill.id)).where(
                    ApBill.tenant_id == tenant_id,
                    ApBill.deleted_at.is_(None),
                    ApBill.amount_paid > ZERO,
                )
            )
        )
        or 0
    )
    if legacy_paid_cnt > 0:
        raise AppError(
            "Cannot activate supplier payments while legacy nonzero ap_bills.amount_paid "
            "rows exist.",
            code="legacy_nonzero_amount_paid",
            status_code=409,
        )

    # Preflight: block activation if unexplained existing GL balance sits on `1410` (Dr - Cr)
    adv_gl_row = (
        await session.execute(
            select(
                func.coalesce(func.sum(FinJournalLine.debit_amount), ZERO),
                func.coalesce(func.sum(FinJournalLine.credit_amount), ZERO),
            )
            .join(
                FinJournalEntry,
                and_(
                    FinJournalEntry.tenant_id == FinJournalLine.tenant_id,
                    FinJournalEntry.id == FinJournalLine.journal_entry_id,
                ),
            )
            .where(
                FinJournalLine.tenant_id == tenant_id,
                FinJournalLine.account_id == adv_acct.id,
                FinJournalEntry.deleted_at.is_(None),
                FinJournalEntry.status.in_(
                    [JournalEntryStatus.POSTED.value, JournalEntryStatus.REVERSED.value]
                ),
            )
        )
    ).one()
    existing_adv_bal = round2(Decimal(adv_gl_row[0] or ZERO) - Decimal(adv_gl_row[1] or ZERO))
    if existing_adv_bal != ZERO:
        raise AppError(
            f"Supplier advance account '{adv_acct.code}' already carries a GL balance of "
            f"{existing_adv_bal}. Investigate before activating supplier payments.",
            code="existing_advance_gl_balance",
            status_code=409,
        )

    settings_row.supplier_payments_enabled = True
    settings_row.supplier_payments_activated_at = datetime.now(UTC)
    settings_row.supplier_payments_default_advance_account_id = adv_acct.id
    if payload.allow_self_post is not None:
        settings_row.supplier_payments_allow_self_post = payload.allow_self_post
    await session.flush()

    result = SupplierPaymentsSettingsRead(
        supplier_payments_enabled=settings_row.supplier_payments_enabled,
        supplier_payments_activated_at=settings_row.supplier_payments_activated_at,
        supplier_payments_default_advance_account_id=(
            settings_row.supplier_payments_default_advance_account_id
        ),
        supplier_payments_allow_self_post=settings_row.supplier_payments_allow_self_post,
        functional_currency=settings_row.gl_functional_currency,
        receipts_enabled=settings_row.receipts_enabled,
    )
    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="finance.supplier_payments.activated",
        resource_type="organization_settings",
        resource_id=tenant_id,
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        metadata={
            "advance_account_id": str(adv_acct.id),
            "advance_account_code": adv_acct.code,
            "allow_self_post": settings_row.supplier_payments_allow_self_post,
        },
        request=request,
    )
    await complete_idempotency(
        session,
        idempotency_id=idem_id,
        response_status=200,
        response_body=result.model_dump(mode="json"),
    )
    await session.commit()
    return result
