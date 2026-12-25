"use client";

import { useQueries } from "@tanstack/react-query";
import { ArrowLeft, Save } from "lucide-react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState, type FormEvent } from "react";

import {
  ApBillLinesEditor,
  createEmptyApBillLine,
  type ApBillLineDraft,
} from "@/components/finance/ap-bill-lines-editor";
import {
  AP_BILL_KIND_OPTIONS,
  AP_PERMS,
  AP_STANDALONE_CLASSIFICATION_OPTIONS,
  ApCaReviewNotice,
  ApFeedback,
} from "@/components/finance/ap-helpers";
import { INDIAN_GST_STATES } from "@/components/finance/ar-helpers";
import { FINANCE_PERMS } from "@/components/finance/finance-helpers";
import { FinanceRouteGuard } from "@/components/finance/finance-route-guard";
import { PageHeader } from "@/components/layout/page-header";
import { useIdempotencyIntent } from "@/components/sales/sales-helpers";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import {
  useAllGoodsReceipts,
  useAllPurchaseOrders,
  useAllSuppliers,
  useAllTaxRates,
  useCreateApBill,
} from "@/hooks/use-ap";
import { useAllFinanceAccounts } from "@/hooks/use-ar";
import { useAuth } from "@/hooks/use-auth";
import { useActiveTenantId } from "@/hooks/use-crm";
import { useFinanceSettings } from "@/hooks/use-finance";
import { useOrganizationSettings } from "@/hooks/use-inventory";
import { useGoodsReceiptDetail, usePurchaseOrderDetail } from "@/hooks/use-procurement";
import { getGoodsReceipt } from "@/services/procurement";
import { toast } from "@/stores/toast-store";
import type {
  ApBillKind,
  ApPriceMode,
  ApStandaloneClassification,
} from "@/types/ap";
import type { InvoiceRoundingMode, SupplyType } from "@/types/ar";
import type { GoodsReceiptDetailRead } from "@/types/procurement";

function todayIso(): string {
  return new Date().toISOString().slice(0, 10);
}

export default function NewApBillPage() {
  return (
    <FinanceRouteGuard permission={AP_PERMS.BILLS_CREATE} title="New Supplier Bill">
      <Suspense fallback={<Skeleton className="h-96 w-full" />}>
        <NewApBillContent />
      </Suspense>
    </FinanceRouteGuard>
  );
}

function NewApBillContent() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const prefillGrnId = searchParams.get("grn_id") ?? "";
  const prefillPoId = searchParams.get("po_id") ?? "";
  const prefillSupplierId = searchParams.get("supplier_id") ?? "";

  const tenantId = useActiveTenantId();
  const { hasPermission } = useAuth();
  const canReadSuppliers = hasPermission("procurement:suppliers:read");
  const canReadPos = hasPermission("procurement:orders:read");
  const canReadGrns = hasPermission("procurement:receipts:read");
  const canReadAccounts = hasPermission(FINANCE_PERMS.ACCOUNTS_READ);
  const canReadTaxes = hasPermission("finance:taxes:read");
  const canReadSettings = hasPermission(FINANCE_PERMS.SETTINGS_READ);
  const canReadOrgSettings = hasPermission("organizations:settings:read");

  const settingsQuery = useFinanceSettings(canReadSettings);
  const orgSettingsQuery = useOrganizationSettings(canReadOrgSettings);
  const suppliersQuery = useAllSuppliers({ is_active: true }, canReadSuppliers);
  const posQuery = useAllPurchaseOrders({}, canReadPos);
  const grnsQuery = useAllGoodsReceipts({ status: "posted" }, canReadGrns);
  const accountsQuery = useAllFinanceAccounts({ is_group: false, is_active: true }, canReadAccounts);
  const taxRatesQuery = useAllTaxRates({ is_active: true }, canReadTaxes);

  const createMutation = useCreateApBill();
  const createKey = useIdempotencyIntent();

  const [billKind, setBillKind] = useState<ApBillKind>(prefillGrnId ? "po_grn" : "standalone");
  const [standaloneClassification, setStandaloneClassification] = useState<
    ApStandaloneClassification | ""
  >("expense");
  const [standaloneJustification, setStandaloneJustification] = useState("");
  const [supplierId, setSupplierId] = useState(prefillSupplierId);
  const [purchaseOrderId, setPurchaseOrderId] = useState(prefillPoId);
  const [supplierInvoiceNumber, setSupplierInvoiceNumber] = useState("");
  const [supplierInvoiceDate, setSupplierInvoiceDate] = useState(todayIso());
  const [postingDate, setPostingDate] = useState(todayIso());
  const [dueDate, setDueDate] = useState(todayIso());
  const [priceMode, setPriceMode] = useState<ApPriceMode>("exclusive");
  const [reverseCharge, setReverseCharge] = useState(false);
  const [posStateCode, setPosStateCode] = useState("");
  const [posOverrideReason, setPosOverrideReason] = useState("");
  const [notes, setNotes] = useState("");
  const [lines, setLines] = useState<ApBillLineDraft[]>([createEmptyApBillLine(1)]);
  const [actionError, setActionError] = useState<unknown>(null);
  const [prefilledFromGrn, setPrefilledFromGrn] = useState(false);

  const prefillGrnQuery = useGoodsReceiptDetail(prefillGrnId, Boolean(prefillGrnId && canReadGrns));
  const poDetailQuery = usePurchaseOrderDetail(
    purchaseOrderId,
    Boolean(purchaseOrderId && canReadPos)
  );

  // Apply GRN query prefill once loaded
  useEffect(() => {
    const grn = prefillGrnQuery.data;
    if (!grn || prefilledFromGrn) return;
    setBillKind("po_grn");
    setSupplierId(grn.supplier_id);
    setPurchaseOrderId(grn.purchase_order_id);
    if (grn.lines.length > 0) {
      setLines(
        grn.lines.map((ln, idx) => ({
          key: `prefill-${ln.id}-${idx}`,
          po_line_id: ln.po_line_id,
          grn_line_id: ln.id,
          debit_account_id: "",
          tax_rate_id: "",
          description: `${ln.sku} - ${ln.product_name}`.slice(0, 240),
          hsn_sac_code: "",
          quantity:
            ln.remaining_billable_qty && ln.remaining_billable_qty !== "0.0000"
              ? ln.remaining_billable_qty
              : ln.quantity_received,
          unit_price: ln.unit_cost,
          discount_pct: "0.00",
          itc_eligibility: "not_applicable",
        }))
      );
    }
    setPrefilledFromGrn(true);
  }, [prefillGrnQuery.data, prefilledFromGrn]);

  const matchingPoGrns = (grnsQuery.data?.items ?? []).filter(
    (g) => g.status === "posted" && g.purchase_order_id === purchaseOrderId
  );

  const grnDetailQueries = useQueries({
    queries: matchingPoGrns.map((g) => ({
      queryKey: ["procurement", tenantId ?? "none", "receipts", g.id] as const,
      queryFn: ({ signal }: { signal: AbortSignal }) => getGoodsReceipt(g.id, signal),
      enabled: Boolean(tenantId && purchaseOrderId && billKind === "po_grn" && canReadGrns),
    })),
  });

  const loadedGrns: GoodsReceiptDetailRead[] = grnDetailQueries
    .map((q) => q.data)
    .filter((d): d is GoodsReceiptDetailRead => Boolean(d));

  const functionalCurrency = settingsQuery.data?.gl_functional_currency ?? "INR";
  const roundingMode: InvoiceRoundingMode =
    orgSettingsQuery.data?.invoice_rounding_mode === "rupee_nearest"
      ? "rupee_nearest"
      : "none";
  const orgStateCode = orgSettingsQuery.data?.gst_state_code ?? "";
  const selectedSupplier = (suppliersQuery.data?.items ?? []).find((s) => s.id === supplierId);
  const effectivePosState = posStateCode || selectedSupplier?.state_code || "";
  const supplyType: SupplyType =
    !orgStateCode || !effectivePosState
      ? selectedSupplier?.state_code && posStateCode && posStateCode !== selectedSupplier.state_code
        ? "inter_state"
        : !posStateCode && !selectedSupplier?.state_code
          ? "non_gst"
          : "intra_state"
      : orgStateCode === effectivePosState
        ? "intra_state"
        : "inter_state";

  const filteredPos = (posQuery.data?.items ?? []).filter(
    (po) =>
      (!supplierId || po.supplier_id === supplierId) &&
      !["draft", "cancelled"].includes(po.status)
  );

  async function handleSubmit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    setActionError(null);

    if (!supplierId) {
      setActionError(new Error("Select a supplier."));
      return;
    }
    if (billKind !== "standalone" && !purchaseOrderId) {
      setActionError(new Error("Select a purchase order for PO-linked bills."));
      return;
    }
    if (
      billKind === "standalone" &&
      standaloneClassification === "legacy_pre_cutover_goods" &&
      !standaloneJustification.trim()
    ) {
      setActionError(
        new Error("Audit justification is required for legacy_pre_cutover_goods.")
      );
      return;
    }
    if (posStateCode && !posOverrideReason.trim()) {
      setActionError(new Error("Place-of-supply override reason is required."));
      return;
    }

    try {
      const created = await createKey.runOnce((key) =>
        createMutation.mutateAsync({
          payload: {
            bill_kind: billKind,
            standalone_classification:
              billKind === "standalone" ? standaloneClassification || "expense" : null,
            standalone_justification:
              billKind === "standalone" && standaloneJustification.trim()
                ? standaloneJustification.trim()
                : null,
            supplier_id: supplierId,
            purchase_order_id: billKind === "standalone" ? null : purchaseOrderId,
            supplier_invoice_number: supplierInvoiceNumber.trim(),
            supplier_invoice_date: supplierInvoiceDate,
            posting_date: postingDate,
            due_date: dueDate,
            price_mode: priceMode,
            reverse_charge: reverseCharge,
            place_of_supply_state_code: posStateCode || null,
            place_of_supply_override_reason: posStateCode ? posOverrideReason.trim() : null,
            notes: notes.trim() || null,
            lines: lines.map((ln) => ({
              po_line_id: ln.po_line_id || null,
              grn_line_id: billKind === "po_grn" ? ln.grn_line_id || null : null,
              debit_account_id: billKind !== "po_grn" ? ln.debit_account_id || null : null,
              tax_rate_id: ln.tax_rate_id || null,
              description: ln.description.trim(),
              hsn_sac_code: ln.hsn_sac_code.trim() || null,
              quantity: ln.quantity.trim(),
              unit_price: ln.unit_price.trim(),
              discount_pct: ln.discount_pct.trim() || "0.00",
              itc_eligibility: ln.itc_eligibility,
            })),
          },
          idempotencyKey: key,
        })
      );
      if (created) {
        toast({ title: "Draft supplier bill created.", variant: "success" });
        router.push(`/finance/bills/${created.id}`);
      }
    } catch (err) {
      // Preserve form state on business-rule errors.
      setActionError(err);
    }
  }

  return (
    <div className="min-w-0 space-y-6">
      <Breadcrumbs
        items={[
          { label: "Finance", href: "/finance" },
          { label: "Supplier Bills", href: "/finance/bills" },
          { label: "New Draft Bill" },
        ]}
      />

      <PageHeader
        title="New Supplier Bill (Draft)"
        description="Create a PO/GRN, PO service, or standalone draft bill. Duplicate supplier invoice identity is checked by normalized number and supplier-invoice FY."
        actions={
          <Button type="button" variant="outline" asChild className="min-h-[44px] sm:min-h-0">
            <Link href="/finance/bills">
              <ArrowLeft className="mr-1.5 h-4 w-4" aria-hidden="true" />
              Back to bills
            </Link>
          </Button>
        }
      />

      <ApCaReviewNotice />
      <ApFeedback error={actionError} fallback="Could not create supplier bill draft." />

      <form onSubmit={(e) => void handleSubmit(e)} className="space-y-6">
        <Card>
          <CardHeader>
            <CardTitle>Header & Classification</CardTitle>
            <CardDescription>
              Functional currency: {functionalCurrency}. Non-functional-currency POs are rejected on
              save/post in Phase 3D-2b.
            </CardDescription>
          </CardHeader>
          <CardContent className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
            <div className="space-y-1.5">
              <Label htmlFor="bill-kind">Bill Kind *</Label>
              <Select
                id="bill-kind"
                value={billKind}
                onChange={(e) => {
                  const next = e.target.value as ApBillKind;
                  setBillKind(next);
                  if (next === "standalone") {
                    setPurchaseOrderId("");
                  }
                }}
                className="min-h-[44px] sm:min-h-0"
              >
                {AP_BILL_KIND_OPTIONS.map((opt) => (
                  <option key={opt.value} value={opt.value}>
                    {opt.label}
                  </option>
                ))}
              </Select>
            </div>

            {billKind === "standalone" ? (
              <div className="space-y-1.5">
                <Label htmlFor="standalone-class">Standalone Classification *</Label>
                <Select
                  id="standalone-class"
                  value={standaloneClassification}
                  onChange={(e) =>
                    setStandaloneClassification(e.target.value as ApStandaloneClassification)
                  }
                  className="min-h-[44px] sm:min-h-0"
                >
                  {AP_STANDALONE_CLASSIFICATION_OPTIONS.map((opt) => (
                    <option key={opt.value} value={opt.value}>
                      {opt.label}
                    </option>
                  ))}
                </Select>
              </div>
            ) : null}

            <div className="space-y-1.5">
              <Label htmlFor="bill-supplier">Supplier *</Label>
              <Select
                id="bill-supplier"
                required
                value={supplierId}
                onChange={(e) => {
                  setSupplierId(e.target.value);
                  setPurchaseOrderId("");
                }}
                className="min-h-[44px] sm:min-h-0"
              >
                <option value="">Select supplier...</option>
                {(suppliersQuery.data?.items ?? []).map((sup) => (
                  <option key={sup.id} value={sup.id}>
                    {sup.code} — {sup.name}
                  </option>
                ))}
              </Select>
            </div>

            {billKind !== "standalone" ? (
              <div className="space-y-1.5 sm:col-span-2 lg:col-span-1">
                <Label htmlFor="bill-po">Purchase Order *</Label>
                <Select
                  id="bill-po"
                  required
                  value={purchaseOrderId}
                  onChange={(e) => setPurchaseOrderId(e.target.value)}
                  className="min-h-[44px] sm:min-h-0"
                >
                  <option value="">Select PO...</option>
                  {filteredPos.map((po) => (
                    <option key={po.id} value={po.id}>
                      {po.po_number} · {po.currency} {po.grand_total} ({po.status})
                    </option>
                  ))}
                </Select>
              </div>
            ) : null}

            <div className="space-y-1.5">
              <Label htmlFor="sup-inv-no">Supplier Invoice # *</Label>
              <Input
                id="sup-inv-no"
                required
                maxLength={100}
                value={supplierInvoiceNumber}
                onChange={(e) => setSupplierInvoiceNumber(e.target.value)}
                placeholder="e.g. SUP/2026/001"
                className="min-h-[44px] font-mono sm:min-h-0"
              />
            </div>

            <div className="space-y-1.5">
              <Label htmlFor="sup-inv-date">Supplier Invoice Date *</Label>
              <Input
                id="sup-inv-date"
                type="date"
                required
                value={supplierInvoiceDate}
                onChange={(e) => setSupplierInvoiceDate(e.target.value)}
                className="min-h-[44px] sm:min-h-0"
              />
            </div>

            <div className="space-y-1.5">
              <Label htmlFor="posting-date">GL Posting Date *</Label>
              <Input
                id="posting-date"
                type="date"
                required
                value={postingDate}
                onChange={(e) => setPostingDate(e.target.value)}
                className="min-h-[44px] sm:min-h-0"
              />
            </div>

            <div className="space-y-1.5">
              <Label htmlFor="due-date">Due Date *</Label>
              <Input
                id="due-date"
                type="date"
                required
                value={dueDate}
                onChange={(e) => setDueDate(e.target.value)}
                className="min-h-[44px] sm:min-h-0"
              />
            </div>

            <div className="space-y-1.5">
              <Label htmlFor="price-mode">Price Mode</Label>
              <Select
                id="price-mode"
                value={priceMode}
                onChange={(e) => setPriceMode(e.target.value as ApPriceMode)}
                className="min-h-[44px] sm:min-h-0"
              >
                <option value="exclusive">Tax Exclusive</option>
                <option value="inclusive">Tax Inclusive</option>
              </Select>
            </div>

            <div className="space-y-1.5">
              <Label htmlFor="pos-state">Place of Supply Override</Label>
              <Select
                id="pos-state"
                value={posStateCode}
                onChange={(e) => setPosStateCode(e.target.value)}
                className="min-h-[44px] sm:min-h-0"
              >
                <option value="">Auto (supplier/org state)</option>
                {INDIAN_GST_STATES.map((s) => (
                  <option key={s.code} value={s.code}>
                    {s.code} — {s.name}
                  </option>
                ))}
              </Select>
            </div>

            {posStateCode ? (
              <div className="space-y-1.5 sm:col-span-2">
                <Label htmlFor="pos-reason">Place-of-Supply Override Reason *</Label>
                <Input
                  id="pos-reason"
                  required
                  maxLength={255}
                  value={posOverrideReason}
                  onChange={(e) => setPosOverrideReason(e.target.value)}
                  placeholder="Audit justification for overriding place of supply..."
                  className="min-h-[44px] sm:min-h-0"
                />
              </div>
            ) : null}

            {billKind === "standalone" &&
            standaloneClassification === "legacy_pre_cutover_goods" ? (
              <div className="space-y-1.5 sm:col-span-2 lg:col-span-3">
                <Label htmlFor="legacy-just">
                  Legacy Pre-Cutover Goods Justification (required for audit) *
                </Label>
                <Input
                  id="legacy-just"
                  required
                  maxLength={500}
                  value={standaloneJustification}
                  onChange={(e) => setStandaloneJustification(e.target.value)}
                  placeholder="Confirm these pre-cutover goods were not already recorded or paid externally..."
                  className="min-h-[44px] sm:min-h-0"
                />
              </div>
            ) : null}

            <div className="flex items-center gap-2 sm:col-span-2 lg:col-span-3">
              <input
                id="reverse-charge"
                type="checkbox"
                checked={reverseCharge}
                onChange={(e) => setReverseCharge(e.target.checked)}
                className="h-4 w-4 accent-primary"
              />
              <Label htmlFor="reverse-charge" className="cursor-pointer font-normal">
                Reverse charge (RCM) — note: backend rejects RCM posting in Phase 3D-2b pending CA
                review
              </Label>
            </div>

            <div className="space-y-1.5 sm:col-span-2 lg:col-span-3">
              <Label htmlFor="bill-notes">Notes</Label>
              <Input
                id="bill-notes"
                maxLength={2000}
                value={notes}
                onChange={(e) => setNotes(e.target.value)}
                placeholder="Optional internal remarks..."
                className="min-h-[44px] sm:min-h-0"
              />
            </div>
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Bill Lines</CardTitle>
            <CardDescription>
              Controlled accounts 1300 (Inventory), 1310 (In Transit), and 2150 (GRNI) are excluded
              from standalone/service account selection.
            </CardDescription>
          </CardHeader>
          <CardContent>
            <ApBillLinesEditor
              billKind={billKind}
              standaloneClassification={standaloneClassification}
              priceMode={priceMode}
              supplyType={supplyType}
              roundingMode={roundingMode}
              currency={functionalCurrency}
              lines={lines}
              onChange={setLines}
              accounts={accountsQuery.data?.items ?? []}
              taxRates={taxRatesQuery.data?.items ?? []}
              purchaseOrder={poDetailQuery.data ?? null}
              grns={loadedGrns}
            />
          </CardContent>
        </Card>

        <div className="flex flex-wrap justify-end gap-2">
          <Button type="button" variant="outline" asChild className="min-h-[44px] sm:min-h-0">
            <Link href="/finance/bills">Cancel</Link>
          </Button>
          <Button
            type="submit"
            disabled={createMutation.isPending}
            className="min-h-[44px] sm:min-h-0"
          >
            <Save className="mr-1.5 h-4 w-4" aria-hidden="true" />
            {createMutation.isPending ? "Saving..." : "Save Draft Bill"}
          </Button>
        </div>
      </form>
    </div>
  );
}
