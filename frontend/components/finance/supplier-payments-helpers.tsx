"use client";

import { AlertTriangle, RefreshCw, ShieldAlert } from "lucide-react";

import { formatCents, parseMoneyToCents } from "@/components/finance/finance-helpers";
import { Button } from "@/components/ui/button";
import { ApiClientError } from "@/services/api-client";
import { parseSalesApiError } from "@/services/sales";

export const SUPPLIER_PAYMENTS_PERMS = {
  READ: "finance:supplier_payments:read",
  CREATE: "finance:supplier_payments:create",
  UPDATE: "finance:supplier_payments:update",
  SUBMIT: "finance:supplier_payments:submit",
  POST: "finance:supplier_payments:post",
  ALLOCATE: "finance:supplier_payments:allocate",
  UNAPPLY: "finance:supplier_payments:unapply",
  REVERSE: "finance:supplier_payments:reverse",
  MANAGE_SETTINGS: "finance:supplier_payments:manage_settings",
  EXPORT: "finance:supplier_payments:export",
} as const;

export const ALL_SUPPLIER_PAYMENTS_PERMISSION_CODES: readonly string[] =
  Object.values(SUPPLIER_PAYMENTS_PERMS);

/**
 * Mandatory Amendment #1:
 * Trigger reload banner & stale-state reset ONLY for stale-version 409 conflicts,
 * NEVER for business-rule 409 conflicts (e.g. duplicate_bank_movement,
 * allocation_exceeds_open_balance, supplier_payments_not_enabled, etc.).
 */
export function isSupplierPaymentVersionConflictError(err: unknown): boolean {
  if (!(err instanceof ApiClientError)) return false;
  if (err.status !== 409) return false;
  const msg = err.message.toLowerCase();
  return (
    err.code === "conflict" &&
    (msg.includes("modified concurrently") ||
      msg.includes("settlement state changed") ||
      msg.includes("reload and retry") ||
      msg.includes("stale version"))
  );
}

export function computeSupplierAllocationSummary(
  grossStr: string,
  allocations: Array<{ amount: string; maxAmount?: string }>
): {
  grossCents: bigint | null;
  allocatedCents: bigint;
  advanceCents: bigint | null;
  hasInvalid: boolean;
  hasOverAllocation: boolean;
  hasLineOverBill: boolean;
  formattedAllocated: string;
  formattedAdvance: string | null;
} {
  const grossCents = parseMoneyToCents(grossStr);
  let allocatedCents = BigInt(0);
  let hasInvalid = grossCents === null || grossCents <= BigInt(0);
  let hasLineOverBill = false;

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
        hasLineOverBill = true;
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
    hasLineOverBill,
    formattedAllocated: formatCents(allocatedCents),
    formattedAdvance: advanceCents !== null ? formatCents(advanceCents) : null,
  };
}

export function SupplierPaymentsCaNotice() {
  return (
    <div
      role="note"
      className="flex items-start gap-2.5 rounded-lg border border-warning/40 bg-warning/10 px-3.5 py-2.5 text-xs text-foreground"
    >
      <AlertTriangle
        className="mt-0.5 h-4 w-4 shrink-0 text-warning"
        aria-hidden="true"
      />
      <p>
        Supplier Payments record disbursements already made; they do not initiate bank
        transfers. GRNI (2150) is cleared by supplier bills, not payments. Qualified CA
        review and Delivery/COGS remain required before real business adoption.
      </p>
    </div>
  );
}

/**
 * Displays the actual backend error message and code (no fabricated explanations).
 * Shows the Reload latest button ONLY for stale-version 409 conflicts.
 */
export function SupplierPaymentsFeedback({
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
  const isStaleConflict = isSupplierPaymentVersionConflictError(error);
  const isForbidden = error instanceof ApiClientError && error.status === 403;

  return (
    <div
      role="alert"
      data-error-code={code ?? undefined}
      className="flex flex-wrap items-start justify-between gap-3 rounded-lg border border-danger/40 bg-danger/10 px-3.5 py-2.5 text-sm text-danger"
    >
      <div className="flex items-start gap-2">
        {isForbidden ? (
          <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
        ) : (
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
        )}
        <div className="space-y-0.5">
          <p className="font-medium">{message}</p>
          {code ? (
            <p className="font-mono text-xs opacity-80">code: {code}</p>
          ) : null}
          {isStaleConflict ? (
            <p className="text-xs opacity-90">
              This record was modified elsewhere. Reload the latest version to continue.
            </p>
          ) : null}
        </div>
      </div>
      {isStaleConflict && onReload ? (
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
