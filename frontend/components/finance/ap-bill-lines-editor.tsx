"use client";

import { Plus, Trash2 } from "lucide-react";

import { AP_ITC_OPTIONS } from "@/components/finance/ap-helpers";
import {
  computeArDocumentTotalsExact,
  computeArLineAmountsExact,
} from "@/components/finance/ar-helpers";
import { formatCents } from "@/components/finance/finance-helpers";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import type {
  ApBillKind,
  ApPriceMode,
  ApStandaloneClassification,
  ItcEligibility,
} from "@/types/ap";
import type { InvoiceRoundingMode, SupplyType, TaxRateRead } from "@/types/ar";
import type { AccountRead } from "@/types/finance";
import type {
  GoodsReceiptDetailRead,
  PurchaseOrderDetailRead,
} from "@/types/procurement";

export interface ApBillLineDraft {
  key: string;
  po_line_id: string;
  grn_line_id: string;
  debit_account_id: string;
  tax_rate_id: string;
  description: string;
  hsn_sac_code: string;
  quantity: string;
  unit_price: string;
  discount_pct: string;
  itc_eligibility: ItcEligibility;
}

export function createEmptyApBillLine(index: number): ApBillLineDraft {
  return {
    key: `line-${Date.now()}-${index}-${Math.random().toString(36).slice(2, 6)}`,
    po_line_id: "",
    grn_line_id: "",
    debit_account_id: "",
    tax_rate_id: "",
    description: "",
    hsn_sac_code: "",
    quantity: "1.0000",
    unit_price: "0.0000",
    discount_pct: "0.00",
    itc_eligibility: "not_applicable",
  };
}

interface Props {
  billKind: ApBillKind;
  standaloneClassification: ApStandaloneClassification | "";
  priceMode: ApPriceMode;
  supplyType: SupplyType;
  roundingMode: InvoiceRoundingMode;
  currency: string;
  lines: ApBillLineDraft[];
  onChange: (next: ApBillLineDraft[]) => void;
  accounts: AccountRead[];
  taxRates: TaxRateRead[];
  purchaseOrder?: PurchaseOrderDetailRead | null;
  grns?: GoodsReceiptDetailRead[];
  disabled?: boolean;
}

export function ApBillLinesEditor({
  billKind,
  standaloneClassification,
  priceMode,
  supplyType,
  roundingMode,
  currency,
  lines,
  onChange,
  accounts,
  taxRates,
  purchaseOrder,
  grns = [],
  disabled = false,
}: Props) {
  const debitAccounts = accounts.filter(
    (a) =>
      a.is_active &&
      !a.is_group &&
      (a.account_type === "expense" || a.account_type === "asset") &&
      !["1300", "1310", "2150"].includes(a.code)
  );
  const servicePoLines = (purchaseOrder?.lines ?? []).filter(
    (l) => l.product_type === "service"
  );
  const postedGrnLines = grns
    .filter((g) => g.status === "posted")
    .flatMap((g) =>
      g.lines.map((ln) => ({
        grnNumber: g.grn_number,
        line: ln,
      }))
    );

  const taxById = new Map(taxRates.map((t) => [t.id, t]));

  const calcs = lines.map((ln) => {
    const tr = ln.tax_rate_id ? taxById.get(ln.tax_rate_id) : undefined;
    return computeArLineAmountsExact({
      quantity: ln.quantity,
      unit_price: ln.unit_price,
      discount_pct: ln.discount_pct || "0",
      price_mode: priceMode,
      supply_type: supplyType,
      tax_regime: tr?.tax_regime ?? "non_gst",
      rate_pct: tr?.rate_pct ?? "0",
      cgst_rate_pct: tr?.cgst_rate_pct ?? "0",
      sgst_rate_pct: tr?.sgst_rate_pct ?? "0",
      igst_rate_pct: tr?.igst_rate_pct ?? "0",
    });
  });
  const totals = computeArDocumentTotalsExact(calcs, roundingMode);

  const showBlockedItcInvWarning =
    (billKind === "po_grn" ||
      standaloneClassification === "asset" ||
      standaloneClassification === "legacy_pre_cutover_goods") &&
    lines.some((ln) => ln.itc_eligibility === "ineligible");

  function updateLine(index: number, patch: Partial<ApBillLineDraft>) {
    onChange(lines.map((ln, idx) => (idx === index ? { ...ln, ...patch } : ln)));
  }

  function removeLine(index: number) {
    if (lines.length <= 1) return;
    onChange(lines.filter((_, idx) => idx !== index));
  }

  function handleSelectGrnLine(index: number, grnLineId: string) {
    const found = postedGrnLines.find((x) => x.line.id === grnLineId);
    if (!found) {
      updateLine(index, { grn_line_id: "", po_line_id: "" });
      return;
    }
    const ln = found.line;
    const defaultQty =
      ln.remaining_billable_qty && ln.remaining_billable_qty !== "0.0000"
        ? ln.remaining_billable_qty
        : ln.quantity_received;
    updateLine(index, {
      grn_line_id: ln.id,
      po_line_id: ln.po_line_id,
      description: `${ln.sku} - ${ln.product_name}`.slice(0, 240),
      quantity: defaultQty,
      unit_price: ln.unit_cost,
    });
  }

  function handleSelectPoServiceLine(index: number, poLineId: string) {
    const found = servicePoLines.find((x) => x.id === poLineId);
    if (!found) {
      updateLine(index, { po_line_id: "" });
      return;
    }
    updateLine(index, {
      po_line_id: found.id,
      description: `${found.sku} - ${found.product_name}`.slice(0, 240),
      quantity: found.quantity,
      unit_price: found.unit_cost,
      discount_pct: found.discount_pct,
    });
  }

  return (
    <div className="space-y-4">
      {showBlockedItcInvWarning ? (
        <div
          role="alert"
          className="rounded-lg border border-danger/30 bg-danger-subtle px-3 py-2 text-xs text-danger"
        >
          Blocked ITC (5650 expense treatment) is not supported on PO/GRN goods, fixed assets,
          or legacy pre-cutover goods lines. Change ITC eligibility or seek CA capitalization review.
        </div>
      ) : null}

      <div className="space-y-3">
        {lines.map((ln, idx) => {
          const calc = calcs[idx]!;
          const tr = ln.tax_rate_id ? taxById.get(ln.tax_rate_id) : undefined;
          return (
            <div
              key={ln.key}
              className="rounded-lg border border-border bg-surface p-3 shadow-card sm:p-4"
            >
              <div className="mb-3 flex items-center justify-between gap-2">
                <span className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
                  Line {idx + 1}
                </span>
                <Button
                  type="button"
                  variant="ghost"
                  size="sm"
                  disabled={disabled || lines.length <= 1}
                  className="min-h-[44px] sm:min-h-0"
                  aria-label={`Remove line ${idx + 1}`}
                  onClick={() => removeLine(idx)}
                >
                  <Trash2 className="h-4 w-4 text-danger" />
                </Button>
              </div>

              <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
                {billKind === "po_grn" ? (
                  <div className="space-y-1 sm:col-span-2">
                    <Label htmlFor={`grn-line-${ln.key}`}>Posted GRN Line *</Label>
                    <select
                      id={`grn-line-${ln.key}`}
                      disabled={disabled}
                      value={ln.grn_line_id}
                      onChange={(e) => handleSelectGrnLine(idx, e.target.value)}
                      className="h-11 w-full rounded-md border border-border-strong bg-surface px-2.5 text-sm text-foreground sm:h-9"
                    >
                      <option value="">Select posted GRN line...</option>
                      {postedGrnLines.map(({ grnNumber, line }) => (
                        <option key={line.id} value={line.id}>
                          {grnNumber} · {line.sku} ({line.product_name}) — rem:{" "}
                          {line.remaining_billable_qty ??
                            (line.ap_summary_status === "historical_mismatch"
                              ? "mismatch"
                              : line.grni_pool_kind === "legacy_unposted"
                                ? "legacy_unposted"
                                : "unavailable")}
                        </option>
                      ))}
                    </select>
                  </div>
                ) : null}

                {billKind === "po_service" ? (
                  <div className="space-y-1 sm:col-span-2">
                    <Label htmlFor={`po-svc-${ln.key}`}>PO Service Line *</Label>
                    <select
                      id={`po-svc-${ln.key}`}
                      disabled={disabled}
                      value={ln.po_line_id}
                      onChange={(e) => handleSelectPoServiceLine(idx, e.target.value)}
                      className="h-11 w-full rounded-md border border-border-strong bg-surface px-2.5 text-sm text-foreground sm:h-9"
                    >
                      <option value="">Select service line...</option>
                      {servicePoLines.map((pl) => (
                        <option key={pl.id} value={pl.id}>
                          {pl.sku} — {pl.product_name} (PO qty {pl.quantity})
                        </option>
                      ))}
                    </select>
                  </div>
                ) : null}

                {billKind !== "po_grn" ? (
                  <div className="space-y-1 sm:col-span-2">
                    <Label htmlFor={`acct-${ln.key}`}>Debit Account *</Label>
                    <select
                      id={`acct-${ln.key}`}
                      disabled={disabled}
                      value={ln.debit_account_id}
                      onChange={(e) => updateLine(idx, { debit_account_id: e.target.value })}
                      className="h-11 w-full rounded-md border border-border-strong bg-surface px-2.5 text-sm text-foreground sm:h-9"
                    >
                      <option value="">Select expense/asset account...</option>
                      {debitAccounts.map((a) => (
                        <option key={a.id} value={a.id}>
                          {a.code} — {a.name} ({a.account_type})
                        </option>
                      ))}
                    </select>
                  </div>
                ) : null}

                <div className="space-y-1 sm:col-span-2">
                  <Label htmlFor={`desc-${ln.key}`}>Description *</Label>
                  <Input
                    id={`desc-${ln.key}`}
                    disabled={disabled}
                    value={ln.description}
                    maxLength={240}
                    onChange={(e) => updateLine(idx, { description: e.target.value })}
                    className="min-h-[44px] sm:min-h-0"
                  />
                </div>

                <div className="space-y-1">
                  <Label htmlFor={`hsn-${ln.key}`}>HSN / SAC</Label>
                  <Input
                    id={`hsn-${ln.key}`}
                    disabled={disabled}
                    value={ln.hsn_sac_code}
                    maxLength={8}
                    placeholder="e.g. 8471"
                    onChange={(e) => updateLine(idx, { hsn_sac_code: e.target.value })}
                    className="min-h-[44px] sm:min-h-0"
                  />
                </div>

                <div className="space-y-1">
                  <Label htmlFor={`qty-${ln.key}`}>Quantity *</Label>
                  <Input
                    id={`qty-${ln.key}`}
                    disabled={disabled}
                    inputMode="decimal"
                    value={ln.quantity}
                    onChange={(e) => updateLine(idx, { quantity: e.target.value })}
                    className="min-h-[44px] font-mono tabular-nums sm:min-h-0"
                  />
                </div>

                <div className="space-y-1">
                  <Label htmlFor={`price-${ln.key}`}>Unit Price ({currency}) *</Label>
                  <Input
                    id={`price-${ln.key}`}
                    disabled={disabled}
                    inputMode="decimal"
                    value={ln.unit_price}
                    onChange={(e) => updateLine(idx, { unit_price: e.target.value })}
                    className="min-h-[44px] font-mono tabular-nums sm:min-h-0"
                  />
                </div>

                <div className="space-y-1">
                  <Label htmlFor={`disc-${ln.key}`}>Discount %</Label>
                  <Input
                    id={`disc-${ln.key}`}
                    disabled={disabled}
                    inputMode="decimal"
                    value={ln.discount_pct}
                    onChange={(e) => updateLine(idx, { discount_pct: e.target.value })}
                    className="min-h-[44px] font-mono tabular-nums sm:min-h-0"
                  />
                </div>

                <div className="space-y-1 sm:col-span-2">
                  <Label htmlFor={`tax-${ln.key}`}>Tax / GST Rate</Label>
                  <select
                    id={`tax-${ln.key}`}
                    disabled={disabled}
                    value={ln.tax_rate_id}
                    onChange={(e) => {
                      const nextId = e.target.value;
                      const nextTr = nextId ? taxById.get(nextId) : undefined;
                      const nextItc: ItcEligibility =
                        nextTr && Number(nextTr.rate_pct) > 0
                          ? ln.itc_eligibility === "not_applicable"
                            ? "eligible"
                            : ln.itc_eligibility
                          : "not_applicable";
                      updateLine(idx, { tax_rate_id: nextId, itc_eligibility: nextItc });
                    }}
                    className="h-11 w-full rounded-md border border-border-strong bg-surface px-2.5 text-sm text-foreground sm:h-9"
                  >
                    <option value="">No GST / Non-taxable</option>
                    {taxRates
                      .filter((t) => t.is_active)
                      .map((t) => (
                        <option key={t.id} value={t.id}>
                          {t.code} — {t.name} ({t.rate_pct}%)
                        </option>
                      ))}
                  </select>
                </div>

                <div className="space-y-1 sm:col-span-2">
                  <Label htmlFor={`itc-${ln.key}`}>ITC Eligibility</Label>
                  <select
                    id={`itc-${ln.key}`}
                    disabled={disabled || !tr || Number(tr.rate_pct) <= 0}
                    value={ln.itc_eligibility}
                    onChange={(e) =>
                      updateLine(idx, {
                        itc_eligibility: e.target.value as ItcEligibility,
                      })
                    }
                    className="h-11 w-full rounded-md border border-border-strong bg-surface px-2.5 text-sm text-foreground sm:h-9"
                  >
                    {AP_ITC_OPTIONS.map((opt) => (
                      <option key={opt.value} value={opt.value}>
                        {opt.label}
                      </option>
                    ))}
                  </select>
                </div>
              </div>

              <div className="mt-3 flex flex-wrap justify-end gap-x-6 gap-y-1 border-t border-border/60 pt-2 text-xs text-muted-foreground">
                <span>
                  Taxable:{" "}
                  <strong className="font-mono tabular-nums text-foreground">
                    {calc.valid ? formatCents(calc.taxableCents) : "—"}
                  </strong>
                </span>
                <span>
                  Tax:{" "}
                  <strong className="font-mono tabular-nums text-foreground">
                    {calc.valid ? formatCents(calc.taxCents) : "—"}
                  </strong>
                </span>
                <span>
                  Line Total:{" "}
                  <strong className="font-mono tabular-nums text-foreground">
                    {calc.valid ? `${currency} ${formatCents(calc.lineTotalCents)}` : "—"}
                  </strong>
                </span>
              </div>
            </div>
          );
        })}
      </div>

      <div className="flex flex-wrap items-center justify-between gap-3">
        <Button
          type="button"
          variant="outline"
          disabled={disabled}
          className="min-h-[44px] sm:min-h-0"
          onClick={() => onChange([...lines, createEmptyApBillLine(lines.length + 1)])}
        >
          <Plus className="mr-1.5 h-4 w-4" />
          Add Line
        </Button>

        <div className="rounded-lg border border-border bg-surface-subtle px-4 py-3 text-right text-sm">
          <div className="flex justify-between gap-8 text-xs text-muted-foreground">
            <span>Taxable subtotal (preview)</span>
            <span className="font-mono tabular-nums">
              {currency} {totals.taxableSubtotal}
            </span>
          </div>
          <div className="flex justify-between gap-8 text-xs text-muted-foreground">
            <span>Tax total (preview)</span>
            <span className="font-mono tabular-nums">
              {currency} {totals.taxTotal}
            </span>
          </div>
          {totals.roundOffCents !== BigInt(0) ? (
            <div className="flex justify-between gap-8 text-xs text-muted-foreground">
              <span>Round-off (Sec 170)</span>
              <span className="font-mono tabular-nums">
                {currency} {totals.roundOffAmount}
              </span>
            </div>
          ) : null}
          <div className="mt-1 flex justify-between gap-8 border-t border-border pt-1 font-semibold">
            <span>Grand total (preview)</span>
            <span className="font-mono tabular-nums">
              {currency} {totals.grandTotal}
            </span>
          </div>
          <p className="mt-1 text-[11px] text-muted-foreground">
            Exact BigInt preview only — server totals are authoritative.
          </p>
        </div>
      </div>
    </div>
  );
}
