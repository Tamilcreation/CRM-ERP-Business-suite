"use client";

import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useMemo, useState, type FormEvent } from "react";

import {
  AR_PERMS,
  ArFeedback,
  INDIAN_GST_STATES,
} from "@/components/finance/ar-helpers";
import {
  ArInvoiceLinesEditor,
  createEmptyInvoiceLine,
  type DraftInvoiceLine,
} from "@/components/finance/ar-invoice-lines-editor";
import { FINANCE_PERMS } from "@/components/finance/finance-helpers";
import { FinanceRouteGuard } from "@/components/finance/finance-route-guard";
import { PageHeader } from "@/components/layout/page-header";
import { useIdempotencyIntent } from "@/components/sales/sales-helpers";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select } from "@/components/ui/select";
import {
  useCreateArInvoice,
  useCreateArInvoiceFromOrder,
  useTaxRates,
} from "@/hooks/use-ar";
import { useAuth } from "@/hooks/use-auth";
import { useAccounts } from "@/hooks/use-crm";
import { useFinanceAccounts, useFinanceSettings } from "@/hooks/use-finance";
import { useSalesOrder } from "@/hooks/use-sales";
import { toast } from "@/stores/toast-store";
import type {
  InvoicePriceMode,
  InvoiceRoundingMode,
  SupplyType,
} from "@/types/ar";

function todayIso(): string {
  return new Date().toISOString().slice(0, 10);
}

function NewArInvoiceInner() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const orderId = searchParams.get("orderId") ?? "";
  const isFromOrder = Boolean(orderId);

  const { hasPermission } = useAuth();
  const canReadCrm = hasPermission("crm:accounts:read");
  const canReadTaxes = hasPermission(AR_PERMS.TAXES_READ);
  const canReadAccts = hasPermission(FINANCE_PERMS.ACCOUNTS_READ);
  const canReadSettings = hasPermission(FINANCE_PERMS.SETTINGS_READ);
  const canReadOrders = hasPermission("sales:orders:read");

  const finSettingsQuery = useFinanceSettings(canReadSettings);
  const crmAccountsQuery = useAccounts({ limit: 200 }, canReadCrm && !isFromOrder);
  const taxRatesQuery = useTaxRates({ is_active: true, limit: 200 }, canReadTaxes);
  const glAccountsQuery = useFinanceAccounts(
    { account_type: "revenue", is_group: false, is_active: true, limit: 200 },
    canReadAccts
  );
  const salesOrderQuery = useSalesOrder(orderId, isFromOrder && canReadOrders);

  const createMutation = useCreateArInvoice();
  const fromOrderMutation = useCreateArInvoiceFromOrder();
  const intent = useIdempotencyIntent();

  const [crmAccountId, setCrmAccountId] = useState("");
  const [invoiceDate, setInvoiceDate] = useState(todayIso());
  const [dueDate, setDueDate] = useState(todayIso());
  const [priceMode, setPriceMode] = useState<InvoicePriceMode>("exclusive");
  const [seriesPrefix, setSeriesPrefix] = useState("INV");
  const [posStateOverride, setPosStateOverride] = useState("");
  const [posOverrideReason, setPosOverrideReason] = useState("");
  const [notes, setNotes] = useState("");
  const [lines, setLines] = useState<DraftInvoiceLine[]>([
    createEmptyInvoiceLine(),
  ]);
  const [orderLineQty, setOrderLineQty] = useState<Record<string, string>>({});
  const [orderLineTax, setOrderLineTax] = useState<Record<string, string>>({});
  const [actionError, setActionError] = useState<unknown>(null);

  const currency =
    salesOrderQuery.data?.currency ??
    finSettingsQuery.data?.gl_functional_currency ??
    "INR";
  const roundingMode: InvoiceRoundingMode = "none";

  const selectedAccount = useMemo(
    () => (crmAccountsQuery.data?.items ?? []).find((a) => a.id === crmAccountId),
    [crmAccountsQuery.data, crmAccountId]
  );

  const supplyType: SupplyType = useMemo(() => {
    const custState = posStateOverride || selectedAccount?.state_code || "";
    if (!custState) return "non_gst";
    // Preview defaults to intra_state when no org state mismatch info available; server authoritative.
    return selectedAccount?.state_code &&
      posStateOverride &&
      posStateOverride !== selectedAccount.state_code
      ? "inter_state"
      : "intra_state";
  }, [posStateOverride, selectedAccount]);

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    setActionError(null);
    if (posStateOverride && !posOverrideReason.trim()) {
      setActionError(
        new Error("Place-of-supply override reason is required (A7).")
      );
      return;
    }

    try {
      const created = await intent.runOnce(async (key) => {
        if (isFromOrder) {
          const order = salesOrderQuery.data;
          const selectedLines = (order?.lines ?? [])
            .map((ln) => ({
              sales_order_line_id: ln.id,
              quantity: (orderLineQty[ln.id] ?? ln.quantity).trim(),
              tax_rate_id: orderLineTax[ln.id] || null,
            }))
            .filter((ln) => Number(ln.quantity) > 0);
          return fromOrderMutation.mutateAsync({
            orderId,
            payload: {
              invoice_date: invoiceDate,
              due_date: dueDate,
              price_mode: priceMode,
              series_prefix: seriesPrefix.trim().toUpperCase() || null,
              place_of_supply_state_code: posStateOverride || null,
              place_of_supply_rule: posStateOverride ? "manual_override" : null,
              place_of_supply_override_reason: posStateOverride
                ? posOverrideReason.trim()
                : null,
              notes: notes.trim() || null,
              lines: selectedLines.length > 0 ? selectedLines : null,
            },
            idempotencyKey: key,
          });
        }
        return createMutation.mutateAsync({
          payload: {
            crm_account_id: crmAccountId,
            invoice_date: invoiceDate,
            due_date: dueDate,
            currency,
            price_mode: priceMode,
            series_prefix: seriesPrefix.trim().toUpperCase() || null,
            place_of_supply_state_code: posStateOverride || null,
            place_of_supply_rule: posStateOverride ? "manual_override" : null,
            place_of_supply_override_reason: posStateOverride
              ? posOverrideReason.trim()
              : null,
            notes: notes.trim() || null,
            lines: lines.map((ln) => ({
              description: ln.description.trim(),
              product_type: ln.product_type,
              hsn_sac_code: ln.hsn_sac_code.trim() || null,
              unit_of_measure: ln.unit_of_measure.trim() || "unit",
              revenue_account_id: ln.revenue_account_id || null,
              tax_rate_id: ln.tax_rate_id || null,
              quantity: ln.quantity.trim(),
              unit_price: ln.unit_price.trim(),
              discount_pct: ln.discount_pct.trim() || "0.00",
            })),
          },
          idempotencyKey: key,
        });
      });
      if (created) {
        toast({ title: "AR invoice draft created.", variant: "success" });
        router.push(`/finance/invoices/${created.id}`);
      }
    } catch (err) {
      setActionError(err);
    }
  }

  return (
    <FinanceRouteGuard
      permission={AR_PERMS.INVOICES_CREATE}
      title="New AR Invoice"
    >
      <div className="space-y-6">
        <Breadcrumbs
          items={[
            { label: "Finance", href: "/finance" },
            { label: "AR Invoices", href: "/finance/invoices" },
            { label: isFromOrder ? "From Sales Order" : "New Draft" },
          ]}
        />

        <PageHeader
          title={
            isFromOrder
              ? `Create Invoice Draft from ${salesOrderQuery.data?.order_number ?? "Sales Order"}`
              : "New AR Invoice Draft"
          }
          description="Invoice numbers are allocated atomically at /issue after GL posting. Drafts preserve editable lines and pricing."
        />

        <ArFeedback error={actionError} fallback="Failed to create AR invoice draft." />

        <form onSubmit={(e) => void handleSubmit(e)} className="space-y-6">
          <Card>
            <CardHeader>
              <CardTitle>Header &amp; Place of Supply</CardTitle>
            </CardHeader>
            <CardContent className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
              {!isFromOrder ? (
                <div className="space-y-1.5">
                  <Label htmlFor="invCustomer">Customer *</Label>
                  {canReadCrm ? (
                    <Select
                      id="invCustomer"
                      required
                      value={crmAccountId}
                      onChange={(e) => setCrmAccountId(e.target.value)}
                    >
                      <option value="">Select customer...</option>
                      {(crmAccountsQuery.data?.items ?? []).map((acct) => (
                        <option key={acct.id} value={acct.id}>
                          {acct.name}
                          {acct.state_code ? ` (State ${acct.state_code})` : ""}
                        </option>
                      ))}
                    </Select>
                  ) : (
                    <Input
                      id="invCustomer"
                      required
                      placeholder="Customer UUID"
                      value={crmAccountId}
                      onChange={(e) => setCrmAccountId(e.target.value)}
                    />
                  )}
                </div>
              ) : null}

              <div className="space-y-1.5">
                <Label htmlFor="invDate">Invoice Date *</Label>
                <Input
                  id="invDate"
                  type="date"
                  required
                  value={invoiceDate}
                  onChange={(e) => setInvoiceDate(e.target.value)}
                />
              </div>

              <div className="space-y-1.5">
                <Label htmlFor="invDueDate">Due Date *</Label>
                <Input
                  id="invDueDate"
                  type="date"
                  required
                  value={dueDate}
                  onChange={(e) => setDueDate(e.target.value)}
                />
              </div>

              <div className="space-y-1.5">
                <Label htmlFor="invPriceMode">Price Mode</Label>
                <Select
                  id="invPriceMode"
                  value={priceMode}
                  onChange={(e) =>
                    setPriceMode(e.target.value as InvoicePriceMode)
                  }
                >
                  <option value="exclusive">Tax-exclusive (default)</option>
                  <option value="inclusive">Tax-inclusive</option>
                </Select>
              </div>

              <div className="space-y-1.5">
                <Label htmlFor="invPrefix">Series Prefix</Label>
                <Input
                  id="invPrefix"
                  maxLength={4}
                  value={seriesPrefix}
                  onChange={(e) =>
                    setSeriesPrefix(
                      e.target.value.toUpperCase().replace(/[^A-Z0-9]/g, "")
                    )
                  }
                />
              </div>

              <div className="space-y-1.5">
                <Label htmlFor="invPosOverride">
                  Place of Supply Override (optional)
                </Label>
                <Select
                  id="invPosOverride"
                  value={posStateOverride}
                  onChange={(e) => setPosStateOverride(e.target.value)}
                >
                  <option value="">Auto-resolve (Sec 10/12)</option>
                  {INDIAN_GST_STATES.map((s) => (
                    <option key={s.code} value={s.code}>
                      {s.code} — {s.name}
                    </option>
                  ))}
                </Select>
              </div>

              {posStateOverride ? (
                <div className="space-y-1.5 sm:col-span-2 lg:col-span-3">
                  <Label htmlFor="invPosReason">
                    Override Reason (required &amp; audited — A7) *
                  </Label>
                  <Input
                    id="invPosReason"
                    required
                    maxLength={255}
                    value={posOverrideReason}
                    onChange={(e) => setPosOverrideReason(e.target.value)}
                    placeholder="Reason for overriding statutory Place of Supply"
                  />
                </div>
              ) : null}

              <div className="space-y-1.5 sm:col-span-2 lg:col-span-3">
                <Label htmlFor="invNotes">Notes</Label>
                <Input
                  id="invNotes"
                  value={notes}
                  onChange={(e) => setNotes(e.target.value)}
                  placeholder="Optional invoice notes"
                />
              </div>
            </CardContent>
          </Card>

          <Card>
            <CardContent className="p-4 sm:p-6">
              {isFromOrder ? (
                <div className="space-y-3">
                  <h3 className="text-sm font-semibold">Sales Order Lines</h3>
                  <p className="text-xs text-muted-foreground">
                    Set quantity to bill (0 skips line). Server enforces remaining
                    unbilled quantity under row locks.
                  </p>
                  <div className="overflow-x-auto">
                    <table className="w-full min-w-[640px] text-left text-sm">
                      <thead>
                        <tr className="border-b border-border text-xs uppercase tracking-wide text-muted-foreground">
                          <th className="py-2 pr-3">SKU</th>
                          <th className="py-2 pr-3">Item</th>
                          <th className="py-2 pr-3 text-right">Ordered</th>
                          <th className="py-2 pr-3">Bill Qty</th>
                          <th className="py-2">Tax Rate</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-border">
                        {(salesOrderQuery.data?.lines ?? []).map((ln) => (
                          <tr key={ln.id}>
                            <td className="py-2 pr-3 font-mono text-xs">
                              {ln.sku_snapshot}
                            </td>
                            <td className="py-2 pr-3">{ln.name_snapshot}</td>
                            <td className="py-2 pr-3 text-right font-mono tabular-nums">
                              {ln.quantity}
                            </td>
                            <td className="py-2 pr-3">
                              <Input
                                aria-label={`Bill quantity for ${ln.sku_snapshot}`}
                                className="w-28"
                                inputMode="decimal"
                                value={orderLineQty[ln.id] ?? ln.quantity}
                                onChange={(e) =>
                                  setOrderLineQty((prev) => ({
                                    ...prev,
                                    [ln.id]: e.target.value,
                                  }))
                                }
                              />
                            </td>
                            <td className="py-2">
                              <Select
                                aria-label={`Tax rate for ${ln.sku_snapshot}`}
                                value={orderLineTax[ln.id] ?? ""}
                                onChange={(e) =>
                                  setOrderLineTax((prev) => ({
                                    ...prev,
                                    [ln.id]: e.target.value,
                                  }))
                                }
                              >
                                <option value="">Product default</option>
                                {(taxRatesQuery.data?.items ?? []).map((tr) => (
                                  <option key={tr.id} value={tr.id}>
                                    {tr.code} ({tr.rate_pct}%)
                                  </option>
                                ))}
                              </Select>
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>
              ) : (
                <ArInvoiceLinesEditor
                  lines={lines}
                  onChange={setLines}
                  taxRates={taxRatesQuery.data?.items ?? []}
                  revenueAccounts={glAccountsQuery.data?.items ?? []}
                  priceMode={priceMode}
                  supplyType={supplyType}
                  roundingMode={roundingMode}
                  currency={currency}
                />
              )}
            </CardContent>
          </Card>

          <div className="flex flex-wrap justify-end gap-3">
            <Button
              type="button"
              variant="outline"
              className="min-h-[44px] sm:min-h-0"
              onClick={() => router.push("/finance/invoices")}
            >
              Cancel
            </Button>
            <Button
              type="submit"
              className="min-h-[44px] sm:min-h-0"
              disabled={createMutation.isPending || fromOrderMutation.isPending}
            >
              {createMutation.isPending || fromOrderMutation.isPending
                ? "Creating..."
                : "Create Draft"}
            </Button>
          </div>
        </form>
      </div>
    </FinanceRouteGuard>
  );
}

export default function NewArInvoicePage() {
  return (
    <Suspense fallback={null}>
      <NewArInvoiceInner />
    </Suspense>
  );
}
