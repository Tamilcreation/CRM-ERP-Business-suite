"use client";

import { Badge, type BadgeProps } from "@/components/ui/badge";
import { ApiClientError } from "@/services/api-client";
import { formatMoney } from "@/components/sales/sales-helpers";
import type {
  AgingBucket,
  AgingPartySummaryRead,
  AgingTotalsRead,
} from "@/types/aging";

type BadgeVariant = NonNullable<BadgeProps["variant"]>;

export const AGING_PERMS = {
  AR_READ: "finance:ar_aging:read",
  AR_EXPORT: "finance:ar_aging:export",
  AP_READ: "finance:ap_aging:read",
  AP_EXPORT: "finance:ap_aging:export",
  INVOICES_READ: "finance:invoices:read",
  AP_BILLS_READ: "finance:ap_bills:read",
  CRM_ACCOUNTS_READ: "crm:accounts:read",
  SUPPLIERS_READ: "procurement:suppliers:read",
} as const;

export const AGING_POSITIVE_BUCKETS: readonly AgingBucket[] = [
  "current",
  "1_30",
  "31_60",
  "61_90",
  "91_plus",
] as const;

export const AGING_OVERDUE_BUCKETS: readonly AgingBucket[] = [
  "1_30",
  "31_60",
  "61_90",
  "91_plus",
] as const;

export const AGING_ALL_BUCKETS: readonly AgingBucket[] = [
  "current",
  "1_30",
  "31_60",
  "61_90",
  "91_plus",
  "unclassified",
  "negative_balance",
] as const;

export const AGING_BUCKET_META: Record<
  AgingBucket,
  {
    label: string;
    shortLabel: string;
    badgeVariant: BadgeVariant;
    barClass: string;
    description: string;
  }
> = {
  current: {
    label: "Current (Not Due)",
    shortLabel: "Current",
    badgeVariant: "success",
    barClass: "bg-success",
    description: "Due on or after the selected as-of date.",
  },
  "1_30": {
    label: "1–30 days overdue",
    shortLabel: "1–30d",
    badgeVariant: "teal",
    barClass: "bg-primary",
    description: "Past due by 1 to 30 calendar days.",
  },
  "31_60": {
    label: "31–60 days overdue",
    shortLabel: "31–60d",
    badgeVariant: "warning",
    barClass: "bg-warning",
    description: "Past due by 31 to 60 calendar days.",
  },
  "61_90": {
    label: "61–90 days overdue",
    shortLabel: "61–90d",
    badgeVariant: "warning",
    barClass: "bg-warning",
    description: "Past due by 61 to 90 calendar days.",
  },
  "91_plus": {
    label: "91+ days overdue",
    shortLabel: "91+d",
    badgeVariant: "danger",
    barClass: "bg-danger",
    description: "Past due by 91 or more calendar days.",
  },
  unclassified: {
    label: "Unclassified (Missing Due Date)",
    shortLabel: "Unclassified",
    badgeVariant: "secondary",
    barClass: "bg-muted-foreground",
    description: "Open documents missing a due date.",
  },
  negative_balance: {
    label: "Negative Balance",
    shortLabel: "Negative",
    badgeVariant: "danger",
    barClass: "bg-danger",
    description: "Documents with a net negative open balance (excluded from positive proportions).",
  },
};

/**
 * Parses a signed 2-decimal money string into exact integer cents (BigInt).
 * Never uses IEEE-754 floating-point arithmetic.
 */
export function parseSignedMoneyToCents(
  raw: string | null | undefined
): bigint | null {
  if (raw === null || raw === undefined) return null;
  const cleaned = raw.trim();
  if (!cleaned) return null;
  const match = /^(-?)(\d+)(?:\.(\d{1,2}))?$/.exec(cleaned);
  if (!match) return null;
  const sign = match[1] === "-" ? BigInt(-1) : BigInt(1);
  const intPart = match[2] ?? "0";
  const fracPart = (match[3] ?? "").padEnd(2, "0");
  return sign * (BigInt(intPart) * BigInt(100) + BigInt(fracPart));
}

export function formatSignedCents(cents: bigint): string {
  const neg = cents < BigInt(0);
  const abs = neg ? -cents : cents;
  const padded = abs.toString().padStart(3, "0");
  return `${neg ? "-" : ""}${padded.slice(0, -2)}.${padded.slice(-2)}`;
}

/**
 * Sums multiple exact decimal money strings using BigInt minor units.
 * Returns null if any input is missing or unparseable (never coerces errors to 0.00).
 */
export function addMoneyStringsExact(
  values: ReadonlyArray<string | null | undefined>
): string | null {
  let total = BigInt(0);
  for (const val of values) {
    const cents = parseSignedMoneyToCents(val);
    if (cents === null) return null;
    total += cents;
  }
  return formatSignedCents(total);
}

/**
 * Computes Total Overdue strictly from backend buckets (1_30 + 31_60 + 61_90 + 91_plus).
 */
export function computeTotalOverdueExact(totals: AgingTotalsRead): string | null {
  return addMoneyStringsExact([
    totals.bucket_1_30_amount,
    totals.bucket_31_60_amount,
    totals.bucket_61_90_amount,
    totals.bucket_91_plus_amount,
  ]);
}

export function isZeroMoneyString(raw: string | null | undefined): boolean {
  const cents = parseSignedMoneyToCents(raw);
  return cents !== null && cents === BigInt(0);
}

export function isNonZeroMoneyString(raw: string | null | undefined): boolean {
  const cents = parseSignedMoneyToCents(raw);
  return cents !== null && cents !== BigInt(0);
}

export function formatAgingMoney(
  amount: string | null | undefined,
  currency: string | null | undefined
): string {
  return formatMoney(amount, currency);
}

export function getBucketAmountFromTotals(
  totals: AgingTotalsRead,
  bucket: AgingBucket
): string {
  switch (bucket) {
    case "current":
      return totals.current_amount;
    case "1_30":
      return totals.bucket_1_30_amount;
    case "31_60":
      return totals.bucket_31_60_amount;
    case "61_90":
      return totals.bucket_61_90_amount;
    case "91_plus":
      return totals.bucket_91_plus_amount;
    case "unclassified":
      return totals.unclassified_amount;
    case "negative_balance":
      return totals.negative_balance_amount;
  }
}

export function getBucketAmountFromParty(
  party: AgingPartySummaryRead,
  bucket: AgingBucket
): string {
  switch (bucket) {
    case "current":
      return party.current_amount;
    case "1_30":
      return party.bucket_1_30_amount;
    case "31_60":
      return party.bucket_31_60_amount;
    case "61_90":
      return party.bucket_61_90_amount;
    case "91_plus":
      return party.bucket_91_plus_amount;
    case "unclassified":
      return party.unclassified_amount;
    case "negative_balance":
      return party.negative_balance_amount;
  }
}

/**
 * Computes exact integer percentage (0..10000 basis points -> decimal pct string)
 * for positive bar width scaling using BigInt only. Returns 0 when denominator <= 0.
 */
export function computePositiveSharePercent(
  partRaw: string,
  totalPositiveCents: bigint
): number {
  const partCents = parseSignedMoneyToCents(partRaw);
  if (partCents === null || partCents <= BigInt(0) || totalPositiveCents <= BigInt(0)) {
    return 0;
  }
  const scaled = (partCents * BigInt(1000)) / totalPositiveCents;
  return Number(scaled) / 10;
}

export function AgingBucketBadge({ bucket }: { bucket: AgingBucket }) {
  const meta = AGING_BUCKET_META[bucket];
  return <Badge variant={meta.badgeVariant}>{meta.shortLabel}</Badge>;
}

export function isAgingGlNotInitializedError(error: unknown): boolean {
  return (
    error instanceof ApiClientError &&
    error.status === 409 &&
    error.code === "gl_not_initialized"
  );
}

export function isAgingPermissionDeniedError(error: unknown): boolean {
  return error instanceof ApiClientError && error.status === 403;
}

export function formatAgingErrorMessage(
  error: unknown,
  fallback: string
): { title: string; detail: string; kind: "permission" | "uninitialized" | "limit" | "rate_limit" | "validation" | "error" } {
  if (error instanceof ApiClientError) {
    if (error.status === 403) {
      return {
        title: "Access denied",
        detail: error.message || "You do not have permission to view or export this aging report.",
        kind: "permission",
      };
    }
    if (error.status === 409 && error.code === "gl_not_initialized") {
      return {
        title: "Finance GL not initialized",
        detail:
          error.message ||
          "Initialize Finance and Chart of Accounts before running historical aging reports.",
        kind: "uninitialized",
      };
    }
    if (error.status === 429) {
      return {
        title: "Rate limit exceeded",
        detail:
          error.message ||
          "Too many requests or exports right now. Please wait a moment and try again.",
        kind: "rate_limit",
      };
    }
    if (error.status === 400 && /5000|5,000|rows|export/i.test(error.message)) {
      return {
        title: "Export exceeds 5,000-row limit",
        detail:
          error.message ||
          "Too many rows match these filters. Narrow the date, party, bucket, or search filter and try again.",
        kind: "limit",
      };
    }
    if (error.status === 400 || error.status === 422) {
      return {
        title: "Invalid report filter",
        detail: error.message || fallback,
        kind: "validation",
      };
    }
    return {
      title: "Unable to load aging report",
      detail: error.message || fallback,
      kind: "error",
    };
  }
  if (error instanceof Error && error.message) {
    return {
      title: "Unable to load aging report",
      detail: error.message,
      kind: "error",
    };
  }
  return {
    title: "Unable to load aging report",
    detail: fallback,
    kind: "error",
  };
}
