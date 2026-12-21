"use client";

import { Plus, Trash2 } from "lucide-react";
import { useMemo } from "react";

import {
  computeArDocumentTotalsExact,
  computeArLineAmountsExact,
} from "@/components/finance/ar-helpers";
import { formatCents } from "@/components/finance/finance-helpers";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select } from "@/components/ui/select";
import type {
  InvoicePriceMode,
  InvoiceRoundingMode,
  SupplyType,
  TaxRateRead,
} from "@/types/ar";
import type { AccountRead } from "@/types/finance";

export interface DraftInvoiceLine {
  sales_order_line_id?: string | null;
  product_id?: string | null;
  revenue_account_id: string;
  tax_rate_id: string;
  description: string;
  product_type: "good" | "service";
  hsn_sac_code: string;
  unit_of_measure: string;
  quantity: string;
  unit_price: string;
  discount_pct: string;
}

export function createEmptyInvoiceLine(
  defaultRevenueAccountId = "",
  defaultTaxRateId = ""
): DraftInvoiceLine {
  return {
    sales_order_line_id: null,
    product_id: null,
    revenue_account_id: defaultRevenueAccountId,
    tax_rate_id: defaultTaxRateId,
    description: "",
    product_type: "service",
    hsn_sac_code: "",
    unit_of_measure: "unit",
    quantity: "1",
    unit_price: "0.00",
    discount_pct: "0.00",
  };
}

export interface ArInvoiceLinesEditorProps {
  lines: DraftInvoiceLine[];
  onChange: (next: DraftInvoiceLine[]) => void;
  taxRates: TaxRateRead[];
  revenueAccounts: AccountRead[];
  priceMode: InvoicePriceMode;
  supplyType: SupplyType;
  roundingMode: InvoiceRoundingMode;
  currency: string;
  readOnly?: boolean;
}

export function ArInvoiceLinesEditor({
  lines,
  onChange,
  taxRates,
  revenueAccounts,
  priceMode,
  supplyType,
  roundingMode,
  currency,
  readOnly = false,
}: ArInvoiceLinesEditorProps) {
  const taxRateMap = useMemo(
    () => new Map(taxRates.map((r) => [r.id, r])),
    [taxRates]
  );

  const lineResults = useMemo(
    () =>
      lines.map((ln) => {
        const rate = ln.tax_rate_id ? taxRateMap.get(ln.tax_rate_id) : undefined;
        return computeArLineAmountsExact({
          quantity: ln.quantity,
          unit_price: ln.unit_price,
          discount_pct: ln.discount_pct || "0",
          price_mode: priceMode,
          supply_type: supplyType,
          tax_regime: rate?.tax_regime ?? "non_gst",
          rate_pct: rate?.rate_pct ?? "0",
          cgst_rate_pct: rate?.cgst_rate_pct ?? "0",
          sgst_rate_pct: rate?.sgst_rate_pct ?? "0",
          igst_rate_pct: rate?.igst_rate_pct ?? "0",
        });
      }),
    [lines, taxRateMap, priceMode, supplyType]
  );

  const totals = useMemo(
    () => computeArDocumentTotalsExact(lineResults, roundingMode),
    [lineResults, roundingMode]
  );

  function updateLine(index: number, patch: Partial<DraftInvoiceLine>) {
    onChange(lines.map((ln, idx) => (idx === index ? { ...ln, ...patch } : ln)));
  }

  function removeLine(index: number) {
    if (lines.length <= 1) return;
    onChange(lines.filter((_, idx) => idx !== index));
  }

  function addLine() {
    onChange([...lines, createEmptyInvoiceLine(revenueAccounts[0]?.id ?? "")]);
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h3 className="text-sm font-semibold text-foreground">Invoice Lines</h3>
          <p className="text-xs text-muted-foreground">
            Exact BigInt client preview ({priceMode}, {supplyType.replace(/_/g, " ")}, rounding: {roundingMode}). Server totals are authoritative.
          </p>
        </div>
        {!readOnly ? (
          <Button
            type="button"
            size="sm"
            variant="outline"
            className="min-h-[44px] sm:min-h-0"
            onClick={addLine}
          >
            <Plus className="mr-1.5 h-3.5 w-3.5" />
            Add line
          </Button>
        ) : null}
      </div>

      <div className="space-y-3">
        {lines.map((ln, idx) => {
          const calc = lineResults[idx];
          return (
            <div
              key={idx}
              className="rounded-lg border border-border bg-surface p-3 sm:p-4"
            >
              <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-6">
                <div className="space-y-1 sm:col-span-2">
                  <Label htmlFor={`inv-line-desc-${idx}`}>Description *</Label>
                  <Input
                    id={`inv-line-desc-${idx}`}
                    required
                    disabled={readOnly}
                    value={ln.description}
                    onChange={(e) => updateLine(idx, { description: e.target.value })}
                    placeholder="Service or item description"
                  />
                </div>
                <div className="space-y-1">
                  <Label htmlFor={`inv-line-type-${idx}`}>Type</Label>
                  <Select
                    id={`inv-line-type-${idx}`}
                    disabled={readOnly}
                    value={ln.product_type}
                    onChange={(e) =>
                      updateLine(idx, {
                        product_type: e.target.value as "good" | "service",
                      })
                    }
                  >
                    <option value="service">Service</option>
                    <option value="good">Good</option>
                  </Select>
                </div>
                <div className="space-y-1">
                  <Label htmlFor={`inv-line-hsn-${idx}`}>HSN / SAC</Label>
                  <Input
                    id={`inv-line-hsn-${idx}`}
                    disabled={readOnly}
                    maxLength={8}
                    value={ln.hsn_sac_code}
                    onChange={(e) =>
                      updateLine(idx, {
                        hsn_sac_code: e.target.value.replace(/[^0-9]/g, ""),
                      })
                    }
                    placeholder={ln.product_type === "service" ? "9983" : "8471"}
                  />
                </div>
                <div className="space-y-1">
                  <Label htmlFor={`inv-line-rev-${idx}`}>Revenue Account</Label>
                  <Select
                    id={`inv-line-rev-${idx}`}
                    disabled={readOnly}
                    value={ln.revenue_account_id}
                    onChange={(e) =>
                      updateLine(idx, { revenue_account_id: e.target.value })
                    }
                  >
                    <option value="">Default mapped</option>
                    {revenueAccounts.map((acct) => (
                      <option key={acct.id} value={acct.id}>
                        {acct.code} — {acct.name}
                      </option>
                    ))}
                  </Select>
                </div>
                <div className="space-y-1">
                  <Label htmlFor={`inv-line-tax-${idx}`}>Tax Rate</Label>
                  <Select
                    id={`inv-line-tax-${idx}`}
                    disabled={readOnly}
                    value={ln.tax_rate_id}
                    onChange={(e) => updateLine(idx, { tax_rate_id: e.target.value })}
                  >
                    <option value="">None / 0%</option>
                    {taxRates.map((tr) => (
                      <option key={tr.id} value={tr.id}>
                        {tr.code} ({tr.rate_pct}%)
                      </option>
                    ))}
                  </Select>
                </div>
              </div>

              <div className="mt-3 grid gap-3 sm:grid-cols-2 lg:grid-cols-6">
                <div className="space-y-1">
                  <Label htmlFor={`inv-line-qty-${idx}`}>Qty *</Label>
                  <Input
                    id={`inv-line-qty-${idx}`}
                    required
                    inputMode="decimal"
                    disabled={readOnly}
                    value={ln.quantity}
                    onChange={(e) => updateLine(idx, { quantity: e.target.value })}
                  />
                </div>
                <div className="space-y-1">
                  <Label htmlFor={`inv-line-price-${idx}`}>Unit Price *</Label>
                  <Input
                    id={`inv-line-price-${idx}`}
                    required
                    inputMode="decimal"
                    disabled={readOnly}
                    value={ln.unit_price}
                    onChange={(e) => updateLine(idx, { unit_price: e.target.value })}
                  />
                </div>
                <div className="space-y-1">
                  <Label htmlFor={`inv-line-disc-${idx}`}>Discount %</Label>
                  <Input
                    id={`inv-line-disc-${idx}`}
                    inputMode="decimal"
                    disabled={readOnly}
                    value={ln.discount_pct}
                    onChange={(e) =>
                      updateLine(idx, { discount_pct: e.target.value })
                    }
                  />
                </div>
                <div className="space-y-1">
                  <Label htmlFor={`inv-line-uom-${idx}`}>UoM</Label>
                  <Input
                    id={`inv-line-uom-${idx}`}
                    disabled={readOnly}
                    value={ln.unit_of_measure}
                    onChange={(e) =>
                      updateLine(idx, { unit_of_measure: e.target.value })
                    }
                  />
                </div>
                <div className="flex flex-col justify-end text-xs">
                  <span className="text-muted-foreground">Taxable / Tax</span>
                  <span className="font-mono tabular-nums text-foreground">
                    {calc?.valid
                      ? `${formatCents(calc.taxableCents)} / ${formatCents(calc.taxCents)}`
                      : "Invalid"}
                  </span>
                </div>
                <div className="flex items-end justify-between gap-2">
                  <div className="text-xs">
                    <span className="block text-muted-foreground">Line total</span>
                    <span className="font-mono font-semibold tabular-nums text-foreground">
                      {calc?.valid ? formatCents(calc.lineTotalCents) : "—"}
                    </span>
                  </div>
                  {!readOnly && lines.length > 1 ? (
                    <Button
                      type="button"
                      size="icon"
                      variant="ghost"
                      aria-label={`Remove line ${idx + 1}`}
                      className="min-h-[44px] min-w-[44px] text-danger sm:min-h-0 sm:min-w-0"
                      onClick={() => removeLine(idx)}
                    >
                      <Trash2 className="h-4 w-4" />
                    </Button>
                  ) : null}
                </div>
              </div>
            </div>
          );
        })}
      </div>

      <div className="ml-auto w-full max-w-sm space-y-1.5 rounded-lg border border-border bg-surface-subtle p-4 text-sm">
        <div className="flex justify-between">
          <span className="text-muted-foreground">Taxable subtotal</span>
          <span className="font-mono tabular-nums">
            {currency} {totals.taxableSubtotal}
          </span>
        </div>
        {supplyType === "intra_state" ? (
          <>
            <div className="flex justify-between">
              <span className="text-muted-foreground">CGST</span>
              <span className="font-mono tabular-nums">
                {currency} {totals.cgstTotal}
              </span>
            </div>
            <div className="flex justify-between">
              <span className="text-muted-foreground">SGST</span>
              <span className="font-mono tabular-nums">
                {currency} {totals.sgstTotal}
              </span>
            </div>
          </>
        ) : supplyType === "inter_state" ? (
          <div className="flex justify-between">
            <span className="text-muted-foreground">IGST</span>
            <span className="font-mono tabular-nums">
              {currency} {totals.igstTotal}
            </span>
          </div>
        ) : null}
        {roundingMode === "rupee_nearest" ? (
          <div className="flex justify-between">
            <span className="text-muted-foreground">Round-off (Sec 170)</span>
            <span className="font-mono tabular-nums">
              {currency} {totals.roundOffAmount}
            </span>
          </div>
        ) : null}
        <div className="flex justify-between border-t border-border pt-2 font-semibold">
          <span>Grand total (preview)</span>
          <span className="font-mono tabular-nums">
            {currency} {totals.grandTotal}
          </span>
        </div>
      </div>
    </div>
  );
}
