"use client";

import { AlertTriangle, RefreshCw, ShieldAlert } from "lucide-react";

import { Badge, type BadgeProps } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { ApiClientError } from "@/services/api-client";
import { parseSalesApiError } from "@/services/sales";
import type {
  AccountType,
  FiscalPeriodStatus,
  FiscalYearStatus,
  JournalEntryStatus,
} from "@/types/finance";

type BadgeVariant = NonNullable<BadgeProps["variant"]>;

export const FINANCE_PERMS = {
  ACCOUNTS_READ: "finance:accounts:read",
  ACCOUNTS_MANAGE: "finance:accounts:manage",
  PERIODS_READ: "finance:periods:read",
  PERIODS_MANAGE: "finance:periods:manage",
  PERIODS_CLOSE: "finance:periods:close",
  PERIODS_REOPEN: "finance:periods:reopen",
  PERIODS_POST_CLOSED: "finance:periods:post_closed",
  JOURNALS_READ: "finance:journals:read",
  JOURNALS_CREATE: "finance:journals:create",
  JOURNALS_UPDATE: "finance:journals:update",
  JOURNALS_POST: "finance:journals:post",
  JOURNALS_REVERSE: "finance:journals:reverse",
  JOURNALS_EXPORT: "finance:journals:export",
  REPORTS_READ: "finance:reports:read",
  REPORTS_EXPORT: "finance:reports:export",
  SETTINGS_READ: "finance:settings:read",
} as const;

export const ALL_FINANCE_PERMISSION_CODES: readonly string[] =
  Object.values(FINANCE_PERMS);

// Exact BigInt minor-unit bounds aligned with backend NUMERIC(18, 2) checks.
export const MAX_LINE_AMOUNT_CENTS = BigInt("999999999999999"); // 9,999,999,999,999.99
export const MAX_JOURNAL_TOTAL_CENTS = BigInt("99999999999999999"); // 999,999,999,999,999.99

export const SUPPORTED_GL_CURRENCY_OPTIONS = [
  { value: "USD", label: "USD — US Dollar" },
  { value: "INR", label: "INR — Indian Rupee" },
  { value: "EUR", label: "EUR — Euro" },
  { value: "GBP", label: "GBP — British Pound" },
  { value: "CAD", label: "CAD — Canadian Dollar" },
  { value: "AUD", label: "AUD — Australian Dollar" },
  { value: "SGD", label: "SGD — Singapore Dollar" },
] as const;

export const FINANCE_MONTH_OPTIONS = [
  { value: "1", label: "January (Jan–Dec)" },
  { value: "2", label: "February (Feb–Jan)" },
  { value: "3", label: "March (Mar–Feb)" },
  { value: "4", label: "April (Apr–Mar)" },
  { value: "5", label: "May (May–Apr)" },
  { value: "6", label: "June (Jun–May)" },
  { value: "7", label: "July (Jul–Jun)" },
  { value: "8", label: "August (Aug–Jul)" },
  { value: "9", label: "September (Sep–Aug)" },
  { value: "10", label: "October (Oct–Sep)" },
  { value: "11", label: "November (Nov–Oct)" },
  { value: "12", label: "December (Dec–Nov)" },
] as const;

export const ACCOUNT_TYPE_OPTIONS: Array<{ value: AccountType; label: string }> = [
  { value: "asset", label: "Asset" },
  { value: "liability", label: "Liability" },
  { value: "equity", label: "Equity" },
  { value: "revenue", label: "Revenue" },
  { value: "expense", label: "Expense" },
];

/**
 * Parse a decimal money string into exact integer cents (BigInt) without floating-point math.
 * Accepts non-negative values with up to 2 fractional digits; returns null if invalid.
 */
export function parseMoneyToCents(raw: string | null | undefined): bigint | null {
  if (raw === null || raw === undefined) return null;
  const cleaned = raw.trim();
  if (!cleaned) return BigInt(0);
  const match = /^(\d+)(?:\.(\d{1,2}))?$/.exec(cleaned);
  if (!match) return null;
  const intPart = match[1] ?? "0";
  const fracPart = (match[2] ?? "").padEnd(2, "0");
  return BigInt(intPart) * BigInt(100) + BigInt(fracPart);
}

/**
 * Format exact integer cents (BigInt) back to a canonical 2-decimal string (e.g. "1250.50").
 */
export function formatCents(cents: bigint): string {
  const neg = cents < BigInt(0);
  const abs = neg ? -cents : cents;
  const padded = abs.toString().padStart(3, "0");
  return `${neg ? "-" : ""}${padded.slice(0, -2)}.${padded.slice(-2)}`;
}

export interface ExactJournalLineDraft {
  debit_amount: string;
  credit_amount: string;
}

export interface ExactJournalBalanceSummary {
  totalDebitCents: bigint;
  totalCreditCents: bigint;
  differenceCents: bigint;
  totalDebit: string;
  totalCredit: string;
  difference: string;
  isBalanced: boolean;
  hasInvalidAmount: boolean;
  hasLineOverflow: boolean;
  hasTotalOverflow: boolean;
  hasDualOrZeroLine: boolean;
}

/**
 * Compute exact debit/credit totals and validation flags using integer minor-unit arithmetic.
 */
export function computeJournalTotalsExact(
  lines: ExactJournalLineDraft[]
): ExactJournalBalanceSummary {
  let totalDebitCents = BigInt(0);
  let totalCreditCents = BigInt(0);
  let hasInvalidAmount = false;
  let hasLineOverflow = false;
  let hasDualOrZeroLine = false;

  for (const ln of lines) {
    const d = parseMoneyToCents(ln.debit_amount);
    const c = parseMoneyToCents(ln.credit_amount);
    if (d === null || c === null) {
      hasInvalidAmount = true;
      continue;
    }
    if (d > MAX_LINE_AMOUNT_CENTS || c > MAX_LINE_AMOUNT_CENTS) {
      hasLineOverflow = true;
    }
    const hasD = d > BigInt(0);
    const hasC = c > BigInt(0);
    if (hasD === hasC) {
      hasDualOrZeroLine = true;
    }
    totalDebitCents += d;
    totalCreditCents += c;
  }

  const hasTotalOverflow =
    totalDebitCents > MAX_JOURNAL_TOTAL_CENTS ||
    totalCreditCents > MAX_JOURNAL_TOTAL_CENTS;
  const differenceCents = totalDebitCents - totalCreditCents;
  const isBalanced =
    !hasInvalidAmount &&
    !hasLineOverflow &&
    !hasTotalOverflow &&
    !hasDualOrZeroLine &&
    lines.length >= 2 &&
    totalDebitCents > BigInt(0) &&
    differenceCents === BigInt(0);

  return {
    totalDebitCents,
    totalCreditCents,
    differenceCents,
    totalDebit: formatCents(totalDebitCents),
    totalCredit: formatCents(totalCreditCents),
    difference: formatCents(differenceCents),
    isBalanced,
    hasInvalidAmount,
    hasLineOverflow,
    hasTotalOverflow,
    hasDualOrZeroLine,
  };
}

export function isFinanceSoDError(error: unknown): boolean {
  return (
    error instanceof ApiClientError &&
    error.status === 403 &&
    error.code === "segregation_of_duties_violation"
  );
}

export function isPeriodClosedError(error: unknown): boolean {
  return (
    error instanceof ApiClientError &&
    error.status === 409 &&
    error.code === "period_closed"
  );
}

export function isVersionConflictError(error: unknown): boolean {
  if (!(error instanceof ApiClientError) || error.status !== 409) return false;
  return /concurrent|modified|reload|version/i.test(error.message);
}

export function formatFinanceErrorMessage(
  error: unknown,
  fallback: string
): string {
  if (error instanceof ApiClientError && error.code === "controlled_account_manual_posting_blocked") {
    return "Inventory GL controls accounts 1300, 1310 and 2150. Manual posting and reversal are blocked; use the originating inventory or procurement workflow.";
  }
  if (error instanceof ApiClientError && error.code === "system_journal_immutable") {
    return "This system journal is immutable. Use the originating inventory or procurement workflow.";
  }
  if (isFinanceSoDError(error)) {
    return "Segregation of Duties: You cannot post a journal entry you created unless allow_self_posting_journal is enabled in Organization Settings.";
  }
  return parseSalesApiError(error, fallback);
}

export function FinanceFeedback({
  error,
  fallback,
  onReload,
}: {
  error: unknown;
  fallback: string;
  onReload?: () => void;
}) {
  if (!error) return null;
  const isSod = isFinanceSoDError(error);
  const isConflict = isVersionConflictError(error);
  const message = formatFinanceErrorMessage(error, fallback);

  return (
    <div
      role="alert"
      className="flex flex-wrap items-start justify-between gap-3 rounded-lg border border-danger/30 bg-danger-subtle px-4 py-3 text-sm text-danger"
    >
      <div className="flex items-start gap-2.5">
        {isSod ? (
          <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0" />
        ) : (
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
        )}
        <span>{message}</span>
      </div>
      {isConflict && onReload ? (
        <Button
          type="button"
          size="sm"
          variant="secondary"
          className="min-h-[44px] sm:min-h-0"
          onClick={onReload}
        >
          <RefreshCw className="mr-1.5 h-3.5 w-3.5" />
          Reload latest
        </Button>
      ) : null}
    </div>
  );
}

export function PeriodStatusBadge({ status }: { status: FiscalPeriodStatus }) {
  const map: Record<FiscalPeriodStatus, { label: string; variant: BadgeVariant }> = {
    open: { label: "Open", variant: "success" },
    soft_closed: { label: "Soft Closed", variant: "warning" },
    hard_closed: { label: "Hard Closed", variant: "secondary" },
  };
  const cfg = map[status];
  return <Badge variant={cfg.variant}>{cfg.label}</Badge>;
}

export function FiscalYearStatusBadge({ status }: { status: FiscalYearStatus }) {
  return (
    <Badge variant={status === "open" ? "success" : "secondary"}>
      {status === "open" ? "Open" : "Closed"}
    </Badge>
  );
}

export function JournalStatusBadge({ status }: { status: JournalEntryStatus }) {
  const map: Record<JournalEntryStatus, { label: string; variant: BadgeVariant }> = {
    draft: { label: "Draft", variant: "secondary" },
    posted: { label: "Posted", variant: "success" },
    reversed: { label: "Reversed", variant: "warning" },
  };
  const cfg = map[status];
  return <Badge variant={cfg.variant}>{cfg.label}</Badge>;
}

export function downloadCsvContent(filename: string, csvText: string) {
  const blob = new Blob([csvText], { type: "text/csv;charset=utf-8;" });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.setAttribute("download", filename);
  document.body.appendChild(link);
  link.click();
  document.body.removeChild(link);
  URL.revokeObjectURL(url);
}
