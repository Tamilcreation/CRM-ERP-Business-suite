"use client";

import { useCallback, useRef } from "react";

import { Badge, type BadgeProps } from "@/components/ui/badge";

type BadgeVariant = NonNullable<BadgeProps["variant"]>;
import { ErrorState } from "@/components/ui/error-state";
import { ApiClientError } from "@/services/api-client";
import { createIdempotencyKey, parseSalesApiError } from "@/services/sales";

export const SALES_PERMS = {
  PRODUCTS_READ: "sales:products:read",
  PRODUCTS_MANAGE: "sales:products:manage",
  PRICE_BOOKS_READ: "sales:price_books:read",
  PRICE_BOOKS_MANAGE: "sales:price_books:manage",
  QUOTATIONS_READ: "sales:quotations:read",
  QUOTATIONS_READ_ALL: "sales:quotations:read_all",
  QUOTATIONS_CREATE: "sales:quotations:create",
  QUOTATIONS_UPDATE: "sales:quotations:update",
  QUOTATIONS_SEND: "sales:quotations:send",
  QUOTATIONS_ACCEPT: "sales:quotations:accept",
  QUOTATIONS_REJECT: "sales:quotations:reject",
  QUOTATIONS_ASSIGN: "sales:quotations:assign",
  QUOTATIONS_OVERRIDE_PRICE: "sales:quotations:override_price",
  QUOTATIONS_DELETE: "sales:quotations:delete",
  ORDERS_READ: "sales:orders:read",
  ORDERS_READ_ALL: "sales:orders:read_all",
  ORDERS_CREATE: "sales:orders:create",
  ORDERS_UPDATE: "sales:orders:update",
  ORDERS_CONFIRM: "sales:orders:confirm",
  ORDERS_CANCEL: "sales:orders:cancel",
  ORDERS_ASSIGN: "sales:orders:assign",
  ORDERS_HANDOFF_INVOICE: "sales:orders:handoff_invoice",
  ORDERS_DELETE: "sales:orders:delete",
} as const;

export const ALL_SALES_PERMISSION_CODES = Object.values(SALES_PERMS);

/**
 * Keeps a stable Idempotency-Key across conflict retries for one explicit submit intent,
 * and exposes `runOnce` to drop duplicate synchronous clicks before React re-renders.
 */
export function useIdempotencyIntent() {
  const ref = useRef<string | null>(null);
  const inFlightRef = useRef(false);

  const getKey = useCallback((): string => {
    if (!ref.current) {
      ref.current = createIdempotencyKey();
    }
    return ref.current;
  }, []);

  const resetKey = useCallback(() => {
    ref.current = null;
  }, []);

  const runOnce = useCallback(
    async <T,>(fn: (key: string) => Promise<T>): Promise<T | undefined> => {
      if (inFlightRef.current) {
        return undefined;
      }
      inFlightRef.current = true;
      try {
        const result = await fn(getKey());
        resetKey();
        return result;
      } finally {
        inFlightRef.current = false;
      }
    },
    [getKey, resetKey]
  );

  return { getKey, resetKey, runOnce };
}

/**
 * Formats an exact decimal string paired with its currency without IEEE-754 float coercion.
 */
export function formatMoney(
  amount: string | null | undefined,
  currency: string | null | undefined
): string {
  const cur = (currency ?? "").trim().toUpperCase();
  if (amount === null || amount === undefined || amount === "") {
    return cur ? `${cur} —` : "—";
  }
  const raw = amount.trim();
  const match = /^(-?)(\d+)(?:\.(\d+))?$/.exec(raw);
  if (!match) {
    return cur ? `${cur} ${raw}` : raw;
  }
  const [, sign = "", intPart = "0", fracPart] = match;
  const groupedInt = intPart.replace(/\B(?=(\d{3})+(?!\d))/g, ",");
  const formatted = fracPart !== undefined ? `${sign}${groupedInt}.${fracPart}` : `${sign}${groupedInt}`;
  return cur ? `${cur} ${formatted}` : formatted;
}

/**
 * Parses a decimal string into fixed integer scale (default 4 decimal places) using BigInt.
 */
function parseScaledDecimal(raw: string | null | undefined, scale = 4): bigint | null {
  if (!raw) return null;
  const cleaned = raw.trim();
  const match = /^(-?)(\d+)(?:\.(\d+))?$/.exec(cleaned);
  if (!match) return null;
  const [, sign = "", intPart = "0", fracRaw = ""] = match;
  const padded = (fracRaw + "0".repeat(scale + 1)).slice(0, scale + 1);
  const baseDigits = intPart + padded.slice(0, scale);
  let scaled = BigInt(baseDigits);
  const roundDigit = Number(padded[scale] ?? "0");
  if (roundDigit >= 5) {
    scaled += BigInt(1);
  }
  return sign === "-" ? -scaled : scaled;
}

function formatScaledCents(cents: bigint): string {
  const negative = cents < BigInt(0);
  const abs = negative ? -cents : cents;
  const str = abs.toString().padStart(3, "0");
  const intPart = str.slice(0, -2);
  const fracPart = str.slice(-2);
  return `${negative ? "-" : ""}${intPart}.${fracPart}`;
}

function divRoundHalfUp(numerator: bigint, divisor: bigint): bigint {
  const half = divisor / BigInt(2);
  return (numerator + half) / divisor;
}

/**
 * Exact client-side line total preview matching backend `compute_line_amounts`:
 * gross = round(qty * price, 2); line_discount = round(gross * disc / 100, 2);
 * line_total = gross - line_discount (all ROUND_HALF_UP).
 */
export function computeDecimalLineTotal(
  quantity: string,
  unitPrice: string,
  discountPct = "0"
): string | null {
  const q = parseScaledDecimal(quantity, 4);
  const p = parseScaledDecimal(unitPrice, 4);
  const d = parseScaledDecimal(discountPct, 2);
  if (q === null || p === null || d === null) return null;
  if (
    q <= BigInt(0) ||
    q > BigInt("10000000000") ||
    p < BigInt(0) ||
    p > BigInt("99999999999") ||
    d < BigInt(0) ||
    d > BigInt(10000)
  ) {
    return null;
  }
  const grossCents = divRoundHalfUp(q * p, BigInt(1_000_000));
  const discountCents = divRoundHalfUp(grossCents * d, BigInt(10_000));
  return formatScaledCents(grossCents - discountCents);
}

/**
 * Groups monetary values strictly by ISO currency (never summing across currencies).
 */
export function groupTotalsByCurrency(
  rows: ReadonlyArray<{ currency: string | null | undefined; amount: string | null | undefined }>
): Array<{ currency: string; totalAmount: string; count: number }> {
  const buckets = new Map<string, { cents: bigint; count: number }>();
  for (const row of rows) {
    const cur = (row.currency ?? "").trim().toUpperCase();
    const cents = parseScaledDecimal(row.amount, 2);
    if (!cur || cents === null) continue;
    const prev = buckets.get(cur) ?? { cents: BigInt(0), count: 0 };
    buckets.set(cur, { cents: prev.cents + cents, count: prev.count + 1 });
  }
  return Array.from(buckets.entries())
    .sort(([a], [b]) => a.localeCompare(b))
    .map(([currency, bucket]) => ({
      currency,
      totalAmount: formatScaledCents(bucket.cents),
      count: bucket.count,
    }));
}

const QUOTATION_BADGE_MAP: Record<string, { variant: BadgeVariant; label: string }> = {
  draft: { variant: "secondary", label: "Draft" },
  sent: { variant: "default", label: "Sent" },
  accepted: { variant: "success", label: "Accepted" },
  rejected: { variant: "danger", label: "Rejected" },
  expired: { variant: "warning", label: "Expired" },
  cancelled: { variant: "outline", label: "Cancelled" },
  issued: { variant: "default", label: "Issued" },
  superseded: { variant: "outline", label: "Superseded" },
};

const ORDER_BADGE_MAP: Record<string, { variant: BadgeVariant; label: string }> = {
  draft: { variant: "secondary", label: "Draft" },
  confirmed: { variant: "success", label: "Confirmed" },
  cancelled: { variant: "danger", label: "Cancelled" },
  not_ready: { variant: "secondary", label: "Not ready" },
  ready_for_invoicing: { variant: "warning", label: "Ready for invoicing" },
  handed_off: { variant: "teal", label: "Handed off" },
  invoiced: { variant: "success", label: "Invoiced" },
  pending: { variant: "secondary", label: "Pending" },
  ready_for_reservation: { variant: "teal", label: "Ready for reservation" },
};

export function SalesStatusBadge({
  status,
  kind = "quotation",
}: {
  status: string;
  kind?: "quotation" | "order" | "active";
}) {
  const normalized = status.toLowerCase();
  if (kind === "active") {
    const active = normalized === "active" || normalized === "true";
    return (
      <Badge variant={active ? "success" : "secondary"}>
        {active ? "Active" : "Inactive"}
      </Badge>
    );
  }
  const map = kind === "order" ? ORDER_BADGE_MAP : QUOTATION_BADGE_MAP;
  const entry = map[normalized] ?? { variant: "outline" as BadgeVariant, label: status };
  return <Badge variant={entry.variant}>{entry.label}</Badge>;
}

export function SalesFeedback({
  error,
  onReload,
  reloadLabel = "Reload",
}: {
  error: unknown;
  onReload?: () => void;
  reloadLabel?: string;
}) {
  if (!error) return null;
  const status = error instanceof ApiClientError ? error.status : undefined;
  const message = parseSalesApiError(error);
  return (
    <ErrorState
      title=""
      message={message}
      onRetry={status === 409 && onReload ? onReload : onReload}
      retryLabel={status === 409 ? reloadLabel : "Retry"}
    />
  );
}
