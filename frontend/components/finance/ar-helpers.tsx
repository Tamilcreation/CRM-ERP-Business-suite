"use client";

import { AlertTriangle, RefreshCw, ShieldAlert } from "lucide-react";

import { Badge, type BadgeProps } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { formatCents } from "@/components/finance/finance-helpers";
import { ApiClientError } from "@/services/api-client";
import { parseSalesApiError } from "@/services/sales";
import type {
  InvoicePriceMode,
  InvoiceRoundingMode,
  NoteReasonCode,
  SupplyType,
  TaxRegime,
  TaxRegistrationType,
} from "@/types/ar";

type BadgeVariant = NonNullable<BadgeProps["variant"]>;

export const AR_PERMS = {
  TAXES_READ: "finance:taxes:read",
  TAXES_MANAGE: "finance:taxes:manage",
  INVOICES_READ: "finance:invoices:read",
  INVOICES_CREATE: "finance:invoices:create",
  INVOICES_UPDATE: "finance:invoices:update",
  INVOICES_ISSUE: "finance:invoices:issue",
  INVOICES_VOID: "finance:invoices:void",
  INVOICES_EXPORT: "finance:invoices:export",
  NOTES_READ: "finance:notes:read",
  NOTES_CREATE: "finance:notes:create",
  NOTES_UPDATE: "finance:notes:update",
  NOTES_ISSUE: "finance:notes:issue",
  NOTES_VOID: "finance:notes:void",
  RECONCILIATION_READ: "finance:reconciliation:read",
} as const;

export const ALL_AR_PERMISSION_CODES: readonly string[] =
  Object.values(AR_PERMS);

// Official active Indian GST State/UT Master Codes (38 entries; excludes discontinued 25 & 28).
export const INDIAN_GST_STATES: ReadonlyArray<{ code: string; name: string }> = [
  { code: "01", name: "Jammu and Kashmir" },
  { code: "02", name: "Himachal Pradesh" },
  { code: "03", name: "Punjab" },
  { code: "04", name: "Chandigarh" },
  { code: "05", name: "Uttarakhand" },
  { code: "06", name: "Haryana" },
  { code: "07", name: "Delhi" },
  { code: "08", name: "Rajasthan" },
  { code: "09", name: "Uttar Pradesh" },
  { code: "10", name: "Bihar" },
  { code: "11", name: "Sikkim" },
  { code: "12", name: "Arunachal Pradesh" },
  { code: "13", name: "Nagaland" },
  { code: "14", name: "Manipur" },
  { code: "15", name: "Mizoram" },
  { code: "16", name: "Tripura" },
  { code: "17", name: "Meghalaya" },
  { code: "18", name: "Assam" },
  { code: "19", name: "West Bengal" },
  { code: "20", name: "Jharkhand" },
  { code: "21", name: "Odisha" },
  { code: "22", name: "Chhattisgarh" },
  { code: "23", name: "Madhya Pradesh" },
  { code: "24", name: "Gujarat" },
  { code: "26", name: "Dadra and Nagar Haveli and Daman and Diu" },
  { code: "27", name: "Maharashtra" },
  { code: "29", name: "Karnataka" },
  { code: "30", name: "Goa" },
  { code: "31", name: "Lakshadweep" },
  { code: "32", name: "Kerala" },
  { code: "33", name: "Tamil Nadu" },
  { code: "34", name: "Puducherry" },
  { code: "35", name: "Andaman and Nicobar Islands" },
  { code: "36", name: "Telangana" },
  { code: "37", name: "Andhra Pradesh" },
  { code: "38", name: "Ladakh" },
  { code: "97", name: "Other Territory" },
  { code: "99", name: "Centre Jurisdiction" },
];

const VALID_STATE_SET = new Set(INDIAN_GST_STATES.map((s) => s.code));
const GSTIN_RE = /^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$/;
const BASE36 = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ";

export const TAX_REGIME_OPTIONS: Array<{ value: TaxRegime; label: string }> = [
  { value: "gst", label: "GST (CGST+SGST / IGST)" },
  { value: "exempt", label: "Exempt (0%)" },
  { value: "nil_rated", label: "Nil Rated (0%)" },
  { value: "non_gst", label: "Non-GST (0%)" },
  { value: "generic", label: "Generic (0% in 3D-1)" },
];

export const TAX_REGISTRATION_OPTIONS: Array<{
  value: TaxRegistrationType;
  label: string;
}> = [
  { value: "registered", label: "Registered (Regular GST / B2B)" },
  { value: "unregistered", label: "Unregistered (B2C)" },
  { value: "composition", label: "Composition (unsupported in 3D-1)" },
  { value: "sez", label: "SEZ (unsupported in 3D-1)" },
  { value: "overseas", label: "Overseas (unsupported in 3D-1)" },
];

export const NOTE_REASON_OPTIONS: Array<{ value: NoteReasonCode; label: string }> = [
  { value: "sales_return", label: "Sales Return" },
  { value: "post_sale_discount", label: "Post-Sale Discount" },
  { value: "deficient_service", label: "Deficient Service" },
  { value: "price_correction_down", label: "Price Correction (Down)" },
  { value: "price_correction_up", label: "Price Correction (Up)" },
  { value: "quantity_short", label: "Quantity Short" },
  { value: "tax_rate_correction", label: "Tax Rate Correction" },
  { value: "other", label: "Other" },
];

export function computeGstinCheckChar(first14: string): string | null {
  if (first14.length !== 14) return null;
  let total = 0;
  for (let i = 0; i < 14; i += 1) {
    const ch = first14[i] ?? "";
    const cp = BASE36.indexOf(ch);
    if (cp < 0) return null;
    const factor = i % 2 === 0 ? 1 : 2;
    const product = cp * factor;
    total += Math.floor(product / 36) + (product % 36);
  }
  const checkCode = (36 - (total % 36)) % 36;
  return BASE36[checkCode] ?? null;
}

export interface GstinCheckResult {
  valid: boolean;
  hint: string | null;
}

/** Client-side Indian GSTIN format, active state code, prefix match & mod-36 checksum hint. */
export function checkGstinHint(
  raw: string,
  expectedStateCode?: string | null
): GstinCheckResult {
  const cleaned = raw.trim().toUpperCase();
  if (!cleaned) return { valid: true, hint: null };
  if (!GSTIN_RE.test(cleaned)) {
    return {
      valid: false,
      hint: "GSTIN must be 15 characters matching Indian GST format (e.g. 27AAPFU0939F1ZV).",
    };
  }
  const prefix = cleaned.slice(0, 2);
  if (!VALID_STATE_SET.has(prefix)) {
    return {
      valid: false,
      hint: `State prefix '${prefix}' is not an active Indian GST state/UT code (25 and 28 are discontinued).`,
    };
  }
  const expectedChar = computeGstinCheckChar(cleaned.slice(0, 14));
  if (!expectedChar || cleaned[14] !== expectedChar) {
    return {
      valid: false,
      hint: `Invalid GSTIN checksum digit (expected '${expectedChar ?? "?"}').`,
    };
  }
  if (expectedStateCode && expectedStateCode.trim() && prefix !== expectedStateCode.trim()) {
    return {
      valid: false,
      hint: `GSTIN prefix '${prefix}' does not match selected state code '${expectedStateCode.trim()}'.`,
    };
  }
  return { valid: true, hint: "Valid GSTIN format & checksum." };
}

// --- Exact BigInt tax preview & CGST Sec 170 rounding (matches backend/app/modules/ar/money.py) ---

const ZERO_BI = BigInt(0);
const ONE_BI = BigInt(1);
const TWO_BI = BigInt(2);
const HUNDRED_BI = BigInt(100);
const SCALE_4 = BigInt(10000);
const SCALE_3 = BigInt(1000);
const SCALE_2 = BigInt(100);

/** Parse a non-negative decimal string scaled by 10^scale (truncating nothing; rejects excess precision). */
export function parseScaledDecimal(raw: string | null | undefined, scale: number): bigint | null {
  if (raw === null || raw === undefined) return null;
  const cleaned = raw.trim();
  if (!cleaned) return ZERO_BI;
  const re = new RegExp(`^(\\d+)(?:\\.(\\d{1,${scale}}))?$`);
  const match = re.exec(cleaned);
  if (!match) return null;
  const intPart = match[1] ?? "0";
  const fracPart = (match[2] ?? "").padEnd(scale, "0");
  return BigInt(intPart) * BigInt(10) ** BigInt(scale) + BigInt(fracPart);
}

/** Integer ROUND_HALF_UP for non-negative numerator / denominator. */
export function divRoundHalfUp(numerator: bigint, denominator: bigint): bigint {
  if (denominator <= ZERO_BI) return ZERO_BI;
  const q = numerator / denominator;
  const r = numerator % denominator;
  return r * TWO_BI >= denominator ? q + ONE_BI : q;
}

export interface ArLineCalcInput {
  quantity: string;
  unit_price: string;
  discount_pct: string;
  price_mode: InvoicePriceMode;
  supply_type: SupplyType;
  tax_regime: string;
  rate_pct: string;
  cgst_rate_pct: string;
  sgst_rate_pct: string;
  igst_rate_pct: string;
}

export interface ArLineCalcResult {
  valid: boolean;
  lineGrossCents: bigint;
  discountCents: bigint;
  taxableCents: bigint;
  cgstCents: bigint;
  sgstCents: bigint;
  igstCents: bigint;
  taxCents: bigint;
  lineTotalCents: bigint;
}

export function computeArLineAmountsExact(input: ArLineCalcInput): ArLineCalcResult {
  const qty = parseScaledDecimal(input.quantity, 4);
  const price = parseScaledDecimal(input.unit_price, 4);
  const discPct = parseScaledDecimal(input.discount_pct || "0", 2);
  const ratePct = parseScaledDecimal(input.rate_pct || "0", 3);
  const cgstPct = parseScaledDecimal(input.cgst_rate_pct || "0", 3);
  const sgstPct = parseScaledDecimal(input.sgst_rate_pct || "0", 3);
  const igstPct = parseScaledDecimal(input.igst_rate_pct || "0", 3);

  const empty: ArLineCalcResult = {
    valid: false,
    lineGrossCents: ZERO_BI,
    discountCents: ZERO_BI,
    taxableCents: ZERO_BI,
    cgstCents: ZERO_BI,
    sgstCents: ZERO_BI,
    igstCents: ZERO_BI,
    taxCents: ZERO_BI,
    lineTotalCents: ZERO_BI,
  };

  if (
    qty === null ||
    qty <= ZERO_BI ||
    price === null ||
    price < ZERO_BI ||
    discPct === null ||
    discPct > BigInt(10000) ||
    ratePct === null ||
    cgstPct === null ||
    sgstPct === null ||
    igstPct === null
  ) {
    return empty;
  }

  // line_gross = round2((qty/10^4) * (price/10^4)) -> cents = round_half_up(qty * price / 10^6)
  const lineGrossCents = divRoundHalfUp(qty * price, BigInt(1_000_000));
  // discount = round2((line_gross_cents/100) * (discPct/10000)) -> cents = round_half_up(lineGrossCents * discPct / 10^4)
  const discountCents = divRoundHalfUp(lineGrossCents * discPct, SCALE_4);
  const netCents = lineGrossCents - discountCents;

  const isTaxableGst =
    input.tax_regime === "gst" &&
    (input.supply_type === "intra_state" || input.supply_type === "inter_state");
  const effRate = isTaxableGst ? ratePct : ZERO_BI;

  let taxableCents = ZERO_BI;
  let cgstCents = ZERO_BI;
  let sgstCents = ZERO_BI;
  let igstCents = ZERO_BI;

  if (input.price_mode === "inclusive" && effRate > ZERO_BI) {
    // divisor = 1 + effRate/100 = (100000 + effRate) / 100000
    const denom = HUNDRED_BI * SCALE_3 + effRate;
    taxableCents = divRoundHalfUp(netCents * HUNDRED_BI * SCALE_3, denom);
    const lineTaxTotal = netCents - taxableCents;
    if (input.supply_type === "intra_state") {
      cgstCents = divRoundHalfUp(lineTaxTotal, TWO_BI);
      sgstCents = lineTaxTotal - cgstCents;
    } else {
      igstCents = lineTaxTotal;
    }
  } else {
    taxableCents = netCents;
    if (isTaxableGst && effRate > ZERO_BI) {
      if (input.supply_type === "intra_state") {
        cgstCents = divRoundHalfUp(taxableCents * cgstPct, HUNDRED_BI * SCALE_3);
        sgstCents = divRoundHalfUp(taxableCents * sgstPct, HUNDRED_BI * SCALE_3);
      } else {
        igstCents = divRoundHalfUp(taxableCents * igstPct, HUNDRED_BI * SCALE_3);
      }
    }
  }

  const taxCents = cgstCents + sgstCents + igstCents;
  const lineTotalCents = taxableCents + taxCents;

  return {
    valid: true,
    lineGrossCents,
    discountCents,
    taxableCents,
    cgstCents,
    sgstCents,
    igstCents,
    taxCents,
    lineTotalCents,
  };
}

export interface ArDocumentTotalsExact {
  taxableSubtotal: string;
  discountTotal: string;
  cgstTotal: string;
  sgstTotal: string;
  igstTotal: string;
  taxTotal: string;
  roundOffAmount: string;
  grandTotal: string;
  taxableCents: bigint;
  roundOffCents: bigint;
  grandTotalCents: bigint;
}

export function computeArDocumentTotalsExact(
  lines: ArLineCalcResult[],
  roundingMode: InvoiceRoundingMode = "none"
): ArDocumentTotalsExact {
  let taxableCents = ZERO_BI;
  let discountCents = ZERO_BI;
  let cgstCents = ZERO_BI;
  let sgstCents = ZERO_BI;
  let igstCents = ZERO_BI;

  for (const ln of lines) {
    taxableCents += ln.taxableCents;
    discountCents += ln.discountCents;
    cgstCents += ln.cgstCents;
    sgstCents += ln.sgstCents;
    igstCents += ln.igstCents;
  }

  const taxCents = cgstCents + sgstCents + igstCents;
  const unroundedCents = taxableCents + taxCents;

  let roundOffCents = ZERO_BI;
  let grandTotalCents = unroundedCents;
  if (roundingMode === "rupee_nearest") {
    const wholeUnits = divRoundHalfUp(unroundedCents, SCALE_2);
    grandTotalCents = wholeUnits * SCALE_2;
    roundOffCents = grandTotalCents - unroundedCents;
  }

  return {
    taxableSubtotal: formatCents(taxableCents),
    discountTotal: formatCents(discountCents),
    cgstTotal: formatCents(cgstCents),
    sgstTotal: formatCents(sgstCents),
    igstTotal: formatCents(igstCents),
    taxTotal: formatCents(taxCents),
    roundOffAmount: formatCents(roundOffCents),
    grandTotal: formatCents(grandTotalCents),
    taxableCents,
    roundOffCents,
    grandTotalCents,
  };
}

// --- Explicit distinction: stale-version 409 vs business-rule 409 (Rule #2) ---

const AR_BUSINESS_RULE_409_CODES = new Set([
  "einvoice_required_not_supported",
  "einvoice_applicability_unknown",
  "void_outside_original_period",
  "invoice_has_payments",
  "invoice_has_active_notes",
  "invoice_not_issued",
  "note_not_issued",
  "over_invoicing_blocked",
  "order_invoiced_externally",
  "order_not_ready_for_invoicing",
  "invoice_date_before_last_issued",
  "period_closed",
  "currency_mismatch_functional_gl",
  "unsupported_supply_type",
  "supplier_gst_config_incomplete",
  "gl_not_initialized",
  "invalid_account_mapping",
  "credit_cap_exceeded",
  "duplicate_source_posting",
  "sequence_exhausted",
]);

export function isArVersionConflictError(error: unknown): boolean {
  if (!(error instanceof ApiClientError) || error.status !== 409) return false;
  if (error.code && AR_BUSINESS_RULE_409_CODES.has(error.code)) return false;
  return /concurrent|modified|reload|version/i.test(error.message);
}

export function isArSoDError(error: unknown): boolean {
  return (
    error instanceof ApiClientError &&
    error.status === 403 &&
    error.code === "segregation_of_duties_violation"
  );
}

export function formatArErrorMessage(error: unknown, fallback: string): string {
  if (error instanceof ApiClientError) {
    if (error.code === "segregation_of_duties_violation") {
      return "Segregation of Duties: You cannot issue a document you created unless allow_self_issue_invoice is enabled in Settings.";
    }
    if (error.code === "einvoice_required_not_supported") {
      return "E-invoicing (IRP IRN/QR) is required for B2B GST invoices above threshold and is not supported in Phase 3D-1. Drafts remain allowed.";
    }
    if (error.code === "einvoice_applicability_unknown") {
      return "E-invoicing applicability is 'unknown'. Confirm applicability under Settings > Tax & GST Policy before issuing B2B GST invoices.";
    }
    if (error.code === "void_outside_original_period") {
      return "Void not allowed outside the original fiscal period. Issue a Credit Note instead.";
    }
    if (error.code === "invoice_has_active_notes") {
      return "Cannot void this invoice while non-void credit or debit notes exist. Void the linked notes first or issue a Credit Note.";
    }
    if (error.code === "invoice_has_payments") {
      return "Cannot void an invoice that has recorded payments.";
    }
    if (error.code === "order_invoiced_externally") {
      return "This Sales Order was marked invoiced externally with no AR invoice record. Invoicing from this order is blocked.";
    }
    if (error.code === "invoice_date_before_last_issued") {
      return `${error.message} No Admin override is permitted for chronological Rule 46(b) numbering.`;
    }
    if (error.code === "over_invoicing_blocked") {
      return error.message;
    }
    if (error.code === "period_closed") {
      return `${error.message} Provide a closed-period override reason if permitted, or post in an open period.`;
    }
  }
  return parseSalesApiError(error, fallback);
}

export function ArFeedback({
  error,
  fallback,
  onReload,
}: {
  error: unknown;
  fallback: string;
  onReload?: () => void;
}) {
  if (!error) return null;
  const isSod = isArSoDError(error);
  const isConflict = isArVersionConflictError(error);
  const message = formatArErrorMessage(error, fallback);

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

export function ArStatusBadge({ status }: { status: string }) {
  const map: Record<string, { variant: BadgeVariant; label: string }> = {
    draft: { variant: "secondary", label: "Draft" },
    issued: { variant: "success", label: "Issued" },
    void: { variant: "danger", label: "Void" },
  };
  const cfg = map[status] ?? { variant: "secondary" as BadgeVariant, label: status };
  return <Badge variant={cfg.variant}>{cfg.label}</Badge>;
}

export function SupplyTypeBadge({ supplyType }: { supplyType: string }) {
  const map: Record<string, { variant: BadgeVariant; label: string }> = {
    intra_state: { variant: "teal", label: "Intra-State (CGST+SGST)" },
    inter_state: { variant: "warning", label: "Inter-State (IGST)" },
    non_gst: { variant: "secondary", label: "Non-GST" },
  };
  const cfg = map[supplyType] ?? {
    variant: "secondary" as BadgeVariant,
    label: supplyType,
  };
  return <Badge variant={cfg.variant}>{cfg.label}</Badge>;
}
