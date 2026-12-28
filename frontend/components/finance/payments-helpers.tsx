"use client";

import { AlertTriangle, RefreshCw, ShieldAlert } from "lucide-react";

import { formatCents, parseMoneyToCents } from "@/components/finance/finance-helpers";
import { Badge, type BadgeProps } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { ApiClientError } from "@/services/api-client";
import { parseSalesApiError } from "@/services/sales";
import type { PaymentMethod } from "@/types/payments";

type BadgeVariant = NonNullable<BadgeProps["variant"]>;

export const RECEIPTS_PERMS = {
  READ: "finance:receipts:read",
  CREATE: "finance:receipts:create",
  UPDATE: "finance:receipts:update",
  SUBMIT: "finance:receipts:submit",
  POST: "finance:receipts:post",
  ALLOCATE: "finance:receipts:allocate",
  UNAPPLY: "finance:receipts:unapply",
  REVERSE: "finance:receipts:reverse",
  MANAGE_SETTINGS: "finance:receipts:manage_settings",
  EXPORT: "finance:receipts:export",
} as const;

export const ALL_RECEIPTS_PERMISSION_CODES: readonly string[] =
  Object.values(RECEIPTS_PERMS);

export const PAYMENT_METHOD_OPTIONS: Array<{
  value: PaymentMethod;
  label: string;
  isBank: boolean;
}> = [
  { value: "bank_transfer", label: "Bank Transfer (NEFT/RTGS/IMPS/Wire)", isBank: true },
  { value: "upi", label: "UPI", isBank: true },
  { value: "card", label: "Card", isBank: true },
  { value: "cheque", label: "Cheque", isBank: true },
  { value: "cash", label: "Cash", isBank: false },
];

export const BANK_PAYMENT_METHODS: ReadonlySet<string> = new Set([
  "bank_transfer",
  "upi",
  "card",
  "cheque",
]);

export function paymentMethodLabel(method: string): string {
  return (
    PAYMENT_METHOD_OPTIONS.find((opt) => opt.value === method)?.label ?? method
  );
}

export function PaymentStatusBadge({ status }: { status: string }) {
  const variantMap: Record<string, BadgeVariant> = {
    draft: "secondary",
    submitted: "warning",
    posted: "success",
    reversed: "danger",
    cancelled: "secondary",
  };
  return (
    <Badge variant={variantMap[status] ?? "secondary"}>
      {status.toUpperCase()}
    </Badge>
  );
}

export function isPaymentVersionConflictError(err: unknown): boolean {
  if (!(err instanceof ApiClientError)) return false;
  if (err.status !== 409) return false;
  const msg = err.message.toLowerCase();
  return (
    err.code === "conflict" &&
    (msg.includes("modified concurrently") ||
      msg.includes("settlement state changed") ||
      msg.includes("reload and retry"))
  );
}

export function formatSignedCents(raw: string | null | undefined): bigint | null {
  if (raw === null || raw === undefined) return null;
  const trimmed = raw.trim();
  if (!trimmed) return null;
  const neg = trimmed.startsWith("-");
  const body = neg ? trimmed.slice(1) : trimmed;
  const cents = parseMoneyToCents(body);
  if (cents === null) return null;
  return neg ? -cents : cents;
}

export function computeAllocationSummary(
  grossStr: string,
  allocations: Array<{ amount: string; maxAmount?: string }>
): {
  grossCents: bigint | null;
  allocatedCents: bigint;
  advanceCents: bigint | null;
  hasInvalid: boolean;
  hasOverAllocation: boolean;
  hasLineOverInvoice: boolean;
  formattedAllocated: string;
  formattedAdvance: string | null;
} {
  const grossCents = parseMoneyToCents(grossStr);
  let allocatedCents = BigInt(0);
  let hasInvalid = grossCents === null || grossCents <= BigInt(0);
  let hasLineOverInvoice = false;

  for (const row of allocations) {
    const trimmed = row.amount.trim();
    if (!trimmed) continue;
    const cents = parseMoneyToCents(trimmed);
    if (cents === null || cents < BigInt(0)) {
      hasInvalid = true;
      continue;
    }
    allocatedCents += cents;
    if (row.maxAmount !== undefined) {
      const maxCents = parseMoneyToCents(row.maxAmount);
      if (maxCents !== null && cents > maxCents) {
        hasLineOverInvoice = true;
      }
    }
  }

  const hasOverAllocation = grossCents !== null && allocatedCents > grossCents;
  const advanceCents =
    grossCents !== null && allocatedCents <= grossCents
      ? grossCents - allocatedCents
      : null;

  return {
    grossCents,
    allocatedCents,
    advanceCents,
    hasInvalid,
    hasOverAllocation,
    hasLineOverInvoice,
    formattedAllocated: formatCents(allocatedCents),
    formattedAdvance: advanceCents !== null ? formatCents(advanceCents) : null,
  };
}

export function PaymentsCaNotice() {
  return (
    <div
      role="note"
      className="flex items-start gap-2.5 rounded-lg border border-warning/40 bg-warning/10 px-3.5 py-2.5 text-xs text-foreground"
    >
      <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-warning" aria-hidden="true" />
      <p>
        Customer Receipts record money already received; they do not initiate fund transfers.
        Supplier payment writes remain disabled until Phase 3D-3b. Qualified CA review and
        Delivery/COGS remain required before real business adoption.
      </p>
    </div>
  );
}

const FRIENDLY_ERROR_HINTS: Record<string, string> = {
  duplicate_bank_movement:
    "This physical bank transaction ID has already been claimed on this account (even if a prior entry was reversed).",
  duplicate_cash_voucher:
    "This cash voucher number has already been used for this cash account.",
  receipts_not_enabled:
    "Customer receipts are not activated for this organization. Configure and activate them under Receipt Settings.",
  allocation_exceeds_open_balance:
    "One or more allocations exceed the invoice's remaining open balance. Reload open items and retry.",
  allocation_exceeds_available_advance:
    "Total allocation exceeds the available customer advance on this receipt.",
  allocation_already_unapplied:
    "This allocation has already been unapplied and cannot be unapplied again.",
  period_closed:
    "The target fiscal period is closed. An authorized override reason is required for soft-closed periods; hard-closed periods never accept postings.",
  existing_advance_gl_balance:
    "Customer Advance account (2410) already carries an unexplained GL balance. Resolve it before activating receipts.",
  legacy_nonzero_amount_paid:
    "Legacy nonzero ar_invoices.amount_paid rows exist. Resolve them before activating receipts.",
  payment_account_required:
    "Map at least one active cash or bank payment account matching the organization's functional currency first.",
  currency_mismatch_functional_gl:
    "Currency must match the organization's GL functional currency.",
  invoice_has_payments:
    "Cannot void this invoice because customer receipts are applied. Unapply those receipts first.",
  void_before_settlement_event:
    "Cannot void this invoice before its latest payment settlement event date.",
};

export function PaymentsFeedback({
  error,
  fallback,
  onReload,
}: {
  error: unknown;
  fallback: string;
  onReload?: () => void;
}) {
  if (!error) return null;
  const message = parseSalesApiError(error, fallback);
  const code = error instanceof ApiClientError ? error.code : undefined;
  const hint = code ? FRIENDLY_ERROR_HINTS[code] : undefined;
  const isConflict = isPaymentVersionConflictError(error);
  const isForbidden = error instanceof ApiClientError && error.status === 403;

  return (
    <div
      role="alert"
      className="flex flex-wrap items-start justify-between gap-3 rounded-lg border border-danger/40 bg-danger/10 px-3.5 py-2.5 text-sm text-danger"
    >
      <div className="flex items-start gap-2">
        {isForbidden ? (
          <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
        ) : (
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
        )}
        <div className="space-y-0.5">
          <p className="font-medium">{hint ?? message}</p>
          {hint && message !== hint ? (
            <p className="text-xs opacity-90">{message}</p>
          ) : null}
          {isConflict ? (
            <p className="text-xs opacity-90">
              Your inputs have been preserved. Reload the latest version before retrying.
            </p>
          ) : null}
        </div>
      </div>
      {isConflict && onReload ? (
        <Button
          type="button"
          size="sm"
          variant="outline"
          className="min-h-[44px] sm:min-h-0"
          onClick={onReload}
        >
          <RefreshCw className="mr-1.5 h-3.5 w-3.5" aria-hidden="true" />
          Reload latest
        </Button>
      ) : null}
    </div>
  );
}
