"use client";

import { AlertTriangle, RefreshCw, ShieldAlert } from "lucide-react";

import { Badge, type BadgeProps } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { ApiClientError } from "@/services/api-client";
import { parseSalesApiError } from "@/services/sales";
import type {
  ApBillKind,
  ApNoteReasonCode,
  ApNoteType,
  ApStandaloneClassification,
  ItcEligibility,
} from "@/types/ap";

type BadgeVariant = NonNullable<BadgeProps["variant"]>;

export const AP_PERMS = {
  BILLS_READ: "finance:ap_bills:read",
  BILLS_CREATE: "finance:ap_bills:create",
  BILLS_UPDATE: "finance:ap_bills:update",
  BILLS_POST: "finance:ap_bills:post",
  BILLS_VOID: "finance:ap_bills:void",
  BILLS_OVERRIDE_MATCH: "finance:ap_bills:override_match",
  BILLS_EXPORT: "finance:ap_bills:export",
  NOTES_READ: "finance:ap_notes:read",
  NOTES_CREATE: "finance:ap_notes:create",
  NOTES_UPDATE: "finance:ap_notes:update",
  NOTES_POST: "finance:ap_notes:post",
  NOTES_VOID: "finance:ap_notes:void",
  NOTES_EXPORT: "finance:ap_notes:export",
  RECONCILIATION_READ: "finance:ap_reconciliation:read",
} as const;

export const ALL_AP_PERMISSION_CODES: readonly string[] =
  Object.values(AP_PERMS);

export const AP_BILL_KIND_OPTIONS: Array<{ value: ApBillKind; label: string }> = [
  { value: "po_grn", label: "PO + Goods Receipt (clears GRNI 2150)" },
  { value: "po_service", label: "PO Service (no GRN)" },
  { value: "standalone", label: "Standalone Bill (no PO)" },
];

export const AP_STANDALONE_CLASSIFICATION_OPTIONS: Array<{
  value: ApStandaloneClassification;
  label: string;
}> = [
  { value: "expense", label: "Operating Expense" },
  { value: "service", label: "Service" },
  { value: "asset", label: "Fixed / Capital Asset" },
  {
    value: "legacy_pre_cutover_goods",
    label: "Legacy Pre-Cutover Goods (justification required)",
  },
];

export const AP_ITC_OPTIONS: Array<{ value: ItcEligibility; label: string }> = [
  { value: "not_applicable", label: "N/A (0% / Non-GST)" },
  { value: "eligible", label: "Eligible ITC (1451–1453)" },
  {
    value: "ineligible",
    label: "Blocked ITC Expense (5650 — expense/service lines only)",
  },
];

export const AP_NOTE_TYPE_OPTIONS: Array<{
  value: ApNoteType;
  label: string;
  effectLabel: string;
}> = [
  {
    value: "debit_note",
    label: "AP Debit Note (DNAP-)",
    effectLabel: "Reduces supplier liability (Dr 2100 AP)",
  },
  {
    value: "credit_note",
    label: "AP Credit Note (CNAP-)",
    effectLabel: "Increases supplier liability (Cr 2100 AP)",
  },
];

export const AP_NOTE_REASON_OPTIONS: Array<{
  value: ApNoteReasonCode;
  label: string;
}> = [
  { value: "purchase_return", label: "Purchase Return (RTS)" },
  { value: "price_correction", label: "Price Correction" },
  { value: "short_supply", label: "Short Supply" },
  { value: "tax_correction", label: "Tax Correction" },
  { value: "additional_charge", label: "Additional Charge" },
  { value: "other", label: "Other" },
];

export type ReturnAttributionOption =
  | "auto"
  | "unseeded"
  | "opening_seeded"
  | "already_billed";

export const RETURN_ATTRIBUTION_OPTIONS: Array<{
  value: ReturnAttributionOption;
  label: string;
  hint: string;
}> = [
  {
    value: "auto",
    label: "Auto (default — Option 1)",
    hint: "Drains unseeded qty first (5600), then opening_seeded (2150), then already_billed (2150 awaiting AP Debit Note).",
  },
  {
    value: "unseeded",
    label: "Unseeded (legacy pre-cutover)",
    hint: "Debits Inventory Adjustment Expense (5600); does not debit GRNI (2150).",
  },
  {
    value: "opening_seeded",
    label: "Opening Seeded GRNI",
    hint: "Debits GRNI (2150) at frozen cutover seeded unit cost.",
  },
  {
    value: "already_billed",
    label: "Already Billed (awaiting AP Debit Note)",
    hint: "Debits GRNI (2150) and tracks pending supplier-credit settlement via linked DNAP-.",
  },
];

const AP_BUSINESS_RULE_409_CODES = new Set([
  "duplicate_supplier_invoice",
  "duplicate_supplier_note",
  "over_billing_blocked",
  "over_credit_blocked",
  "rts_over_settlement_blocked",
  "rts_not_already_billed",
  "rts_settlement_mismatch",
  "match_tolerance_exceeded",
  "bill_already_posted",
  "bill_void",
  "bill_has_active_notes",
  "bill_has_billed_returns",
  "bill_has_payments",
  "void_before_settlement_event",
  "void_outside_original_period",
  "legacy_unposted_grn_blocked",
  "inventory_gl_not_enabled_for_grn_bill",
  "controlled_account_manual_posting_blocked",
  "historical_grni_reconciliation_mismatch",
  "currency_mismatch_functional_gl",
  "grn_not_posted",
  "grn_nothing_to_bill",
  "grn_po_supplier_mismatch",
  "grn_po_line_mismatch",
  "grn_product_mismatch",
  "po_supplier_mismatch",
  "po_cancelled",
  "po_not_billable",
  "po_line_not_service",
  "tax_rate_inactive",
  "gl_not_initialized",
  "invalid_account_mapping",
  "system_journal_immutable",
  "sequence_exhausted",
]);

export function isApVersionConflictError(error: unknown): boolean {
  if (!(error instanceof ApiClientError) || error.status !== 409) return false;
  if (error.code && AP_BUSINESS_RULE_409_CODES.has(error.code)) return false;
  return /concurrent|modified|reload|version/i.test(error.message);
}

export function isApSoDError(error: unknown): boolean {
  return (
    error instanceof ApiClientError &&
    error.status === 403 &&
    /segregation of duties/i.test(error.message)
  );
}

export function formatApErrorMessage(error: unknown, fallback: string): string {
  if (error instanceof ApiClientError) {
    switch (error.code) {
      case "duplicate_supplier_invoice":
        return `Duplicate supplier invoice detected (normalized number + supplier-invoice FY). ${error.message}`;
      case "duplicate_supplier_note":
        return `Duplicate supplier note detected (normalized number + note FY). ${error.message}`;
      case "over_billing_blocked":
        return `Quantity overbilling cannot be overridden. ${error.message}`;
      case "match_tolerance_exceeded":
        return "Price variance exceeds the organization tolerance. Request a permission-gated match override (with justification) before posting.";
      case "unsupported_rcm_scenario":
        return "Reverse charge (RCM) posting is deferred in Phase 3D-2b pending qualified CA review.";
      case "blocked_itc_capitalization_review_required":
        return "Blocked ITC on inventory or capital-good lines requires CA capitalization review and cannot be posted as an expense in Phase 3D-2b.";
      case "unsupported_gst_scenario":
        return `Unsupported purchase GST scenario. ${error.message}`;
      case "historical_grni_reconciliation_mismatch":
        return `Historical GRNI reconciliation mismatch — manual review required. ${error.message}`;
      case "bill_has_billed_returns":
        return "Cannot void this bill because goods received against it have already-billed returns (RTS). Settle via a linked AP Debit Note instead.";
      case "bill_has_payments":
        return "Cannot void this bill because supplier payments are applied to it. Full-unapply those allocations first.";
      case "void_before_settlement_event":
        return "Cannot void this bill before its latest supplier payment settlement event date.";
      case "bill_has_active_notes":
        return "Cannot void this bill while non-void AP debit or credit notes reference it.";
      case "void_outside_original_period":
        return "Cannot void outside the original fiscal period. Create an AP Debit or Credit Note instead.";
      case "legacy_unposted_grn_blocked":
        return "This GRN line is legacy_unposted and cannot debit 2150 GRNI. Record it as a standalone bill with classification 'legacy_pre_cutover_goods' and justification.";
      case "inventory_gl_not_enabled_for_grn_bill":
        return "Inventory GL posting is disabled for this organization. GRN-linked bills are blocked until cutover is activated.";
      case "controlled_account_manual_posting_blocked":
        return "Standalone bills and non-settlement notes cannot target controlled accounts 1300 (Inventory), 1310 (In Transit), or 2150 (GRNI).";
      case "rts_over_settlement_blocked":
      case "rts_not_already_billed":
      case "rts_settlement_mismatch":
      case "over_credit_blocked":
        return error.message;
      default:
        break;
    }
    if (isApSoDError(error)) {
      return `${error.message} Enable ap_allow_self_issue_bill in settings or have another authorized member post this document.`;
    }
  }
  return parseSalesApiError(error, fallback);
}

export function ApFeedback({
  error,
  fallback,
  onReload,
}: {
  error: unknown;
  fallback: string;
  onReload?: () => void;
}) {
  if (!error) return null;
  const isSod = isApSoDError(error);
  const isConflict = isApVersionConflictError(error);
  const message = formatApErrorMessage(error, fallback);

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

export function ApBillStatusBadge({ status }: { status: string }) {
  const map: Record<string, { variant: BadgeVariant; label: string }> = {
    draft: { variant: "secondary", label: "Draft" },
    pending_approval: { variant: "warning", label: "Pending Override" },
    posted: { variant: "success", label: "Posted" },
    void: { variant: "danger", label: "Void" },
  };
  const cfg = map[status] ?? { variant: "secondary" as BadgeVariant, label: status };
  return <Badge variant={cfg.variant}>{cfg.label}</Badge>;
}

export function ApMatchStatusBadge({ status }: { status: string }) {
  const map: Record<string, { variant: BadgeVariant; label: string }> = {
    not_applicable: { variant: "secondary", label: "N/A" },
    matched: { variant: "success", label: "Matched" },
    mismatch_pending_override: { variant: "danger", label: "Mismatch" },
    override_approved: { variant: "warning", label: "Override Approved" },
  };
  const cfg = map[status] ?? { variant: "secondary" as BadgeVariant, label: status };
  return <Badge variant={cfg.variant}>{cfg.label}</Badge>;
}

export function ApNoteDirectionBadge({ noteType }: { noteType: string }) {
  if (noteType === "debit_note") {
    return <Badge variant="teal">Debit Note (↓ AP)</Badge>;
  }
  return <Badge variant="warning">Credit Note (↑ AP)</Badge>;
}

export function ApCaReviewNotice() {
  return (
    <div
      role="note"
      className="flex items-start gap-2.5 rounded-lg border border-warning/30 bg-warning-subtle px-4 py-3 text-xs text-foreground"
    >
      <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-warning" />
      <p>
        <strong>CA review required:</strong> Purchase GST, ITC eligibility (Sec 17(5) blocked ITC
        expense), and rounding rules require qualified Chartered Accountant sign-off before
        production use. Reverse charge (RCM) posting is deferred and rejected. Supplier payments
        and bank reconciliation are deferred to Phase 3D-3.
      </p>
    </div>
  );
}

export function formatApValueOrUnavailable(
  val: string | null | undefined,
  fallback = "Unavailable"
): string {
  if (val === null || val === undefined || val === "") return fallback;
  return val;
}
