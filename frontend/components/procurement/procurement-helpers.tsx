"use client";

import { AlertTriangle, RefreshCw, ShieldAlert } from "lucide-react";

import { Badge, type BadgeProps } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { ApiClientError } from "@/services/api-client";
import { parseSalesApiError } from "@/services/sales";

type BadgeVariant = NonNullable<BadgeProps["variant"]>;

export const PROCUREMENT_PERMS = {
  SUPPLIERS_READ: "procurement:suppliers:read",
  SUPPLIERS_MANAGE: "procurement:suppliers:manage",
  SUPPLIERS_EXPORT: "procurement:suppliers:export",
  REQUISITIONS_READ: "procurement:requisitions:read",
  REQUISITIONS_READ_ALL: "procurement:requisitions:read_all",
  REQUISITIONS_CREATE: "procurement:requisitions:create",
  REQUISITIONS_UPDATE: "procurement:requisitions:update",
  REQUISITIONS_SUBMIT: "procurement:requisitions:submit",
  REQUISITIONS_APPROVE: "procurement:requisitions:approve",
  REQUISITIONS_REJECT: "procurement:requisitions:reject",
  REQUISITIONS_CONVERT: "procurement:requisitions:convert",
  ORDERS_READ: "procurement:orders:read",
  ORDERS_READ_ALL: "procurement:orders:read_all",
  ORDERS_CREATE: "procurement:orders:create",
  ORDERS_UPDATE: "procurement:orders:update",
  ORDERS_APPROVE: "procurement:orders:approve",
  ORDERS_SEND: "procurement:orders:send",
  ORDERS_CANCEL: "procurement:orders:cancel",
  ORDERS_CLOSE: "procurement:orders:close",
  ORDERS_EXPORT: "procurement:orders:export",
  RECEIPTS_READ: "procurement:receipts:read",
  RECEIPTS_CREATE: "procurement:receipts:create",
  RECEIPTS_POST: "procurement:receipts:post",
  RECEIPTS_REVERSE: "procurement:receipts:reverse",
  RECEIPTS_EXPORT: "procurement:receipts:export",
} as const;

export const ALL_PROCUREMENT_PERMISSION_CODES: readonly string[] =
  Object.values(PROCUREMENT_PERMS);

export function isSegregationOfDutiesError(error: unknown): boolean {
  return (
    error instanceof ApiClientError &&
    error.status === 403 &&
    error.code === "segregation_of_duties_violation"
  );
}

/**
 * Computes exact PO line max receivable quantity using 4-decimal ROUND_HALF_UP matching backend.
 */
export function computeMaxReceivableQty(
  quantity: string,
  tolerancePct: string
): string {
  const parse4 = (raw: string): bigint | null => {
    const match = /^(\d+)(?:\.(\d+))?$/.exec(raw.trim());
    if (!match) return null;
    const [, intPart = "0", fracRaw = ""] = match;
    const frac4 = (fracRaw + "0000").slice(0, 4);
    return BigInt(intPart + frac4);
  };
  const parse2 = (raw: string): bigint | null => {
    const match = /^(\d+)(?:\.(\d+))?$/.exec(raw.trim());
    if (!match) return null;
    const [, intPart = "0", fracRaw = ""] = match;
    const frac2 = (fracRaw + "00").slice(0, 2);
    return BigInt(intPart + frac2);
  };
  const q4 = parse4(quantity);
  const t2 = parse2(tolerancePct);
  if (q4 === null || t2 === null) return quantity;

  const divisor = BigInt(10000);
  const factorBps = divisor + t2;
  const scaled = (q4 * factorBps + divisor / BigInt(2)) / divisor;
  const s = scaled.toString().padStart(5, "0");
  return `${s.slice(0, -4)}.${s.slice(-4)}`;
}

export function compareQty4(a: string, b: string): number {
  const toBigInt4 = (raw: string): bigint | null => {
    const cleaned = raw.trim();
    const match = /^(-?)(\d+)(?:\.(\d+))?$/.exec(cleaned);
    if (!match) return null;
    const [, sign = "", intPart = "0", fracRaw = ""] = match;
    const padded = (fracRaw + "00000").slice(0, 5);
    let val = BigInt(intPart + padded.slice(0, 4));
    if (Number(padded[4] ?? "0") >= 5) val += BigInt(1);
    return sign === "-" ? -val : val;
  };
  const ba = toBigInt4(a);
  const bb = toBigInt4(b);
  if (ba === null || bb === null) return 0;
  return ba < bb ? -1 : ba > bb ? 1 : 0;
}

export function formatProcurementErrorMessage(
  error: unknown,
  fallback: string
): string {
  if (isSegregationOfDutiesError(error)) {
    return "Segregation of Duties: You cannot approve a document you created or requested unless self-approval is enabled in Organization Settings.";
  }
  return parseSalesApiError(error, fallback);
}

/**
 * Extracts per-SKU error message strings returned from 409 over-receipt or 422 service errors
 * so GRN line editors can highlight the offending PO line directly.
 */
export function matchLineErrorBySku(
  error: unknown,
  sku: string
): string | null {
  if (!(error instanceof ApiClientError)) return null;
  if (error.status !== 409 && error.status !== 422) return null;
  if (error.message.includes(`'${sku}'`)) {
    return error.message;
  }
  return null;
}

export function ProcurementStatusBadge({ status }: { status: string }) {
  const normalized = status.toLowerCase();
  const variant: BadgeVariant =
    normalized === "approved" ||
    normalized === "received" ||
    normalized === "posted" ||
    normalized === "active" ||
    normalized === "converted"
      ? "success"
      : normalized === "submitted" ||
          normalized === "sent" ||
          normalized === "partially_received"
        ? "warning"
        : normalized === "rejected" ||
            normalized === "cancelled" ||
            normalized === "inactive"
          ? "danger"
          : "secondary";

  const label =
    normalized === "partially_received"
      ? "Partially received"
      : normalized.charAt(0).toUpperCase() + normalized.slice(1).replace(/_/g, " ");

  return <Badge variant={variant}>{label}</Badge>;
}

export function ProcurementFeedback({
  error,
  onReload,
}: {
  error: unknown;
  onReload?: () => void;
}) {
  if (!error) return null;
  const isSoD = isSegregationOfDutiesError(error);
  const isConflict = error instanceof ApiClientError && error.status === 409;
  const summary = formatProcurementErrorMessage(
    error,
    "Procurement request failed."
  );

  return (
    <div
      role="alert"
      className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-danger-border bg-danger-subtle px-4 py-3 text-sm text-danger-subtle-foreground"
    >
      <div className="flex min-w-0 items-start gap-2.5">
        {isSoD ? (
          <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
        ) : (
          <AlertTriangle
            className="mt-0.5 h-4 w-4 shrink-0"
            aria-hidden="true"
          />
        )}
        <div className="min-w-0">
          <p className="font-medium">{summary}</p>
          {isConflict && onReload ? (
            <p className="mt-0.5 text-xs">
              This document changed on the server. Reload to clear stale local edits and get the latest version.
            </p>
          ) : null}
        </div>
      </div>
      {isConflict && onReload ? (
        <Button
          type="button"
          size="sm"
          variant="outline"
          className="min-h-11"
          onClick={onReload}
        >
          <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
          <span>Reload</span>
        </Button>
      ) : null}
    </div>
  );
}
