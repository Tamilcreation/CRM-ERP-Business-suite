"use client";

import { Ban, CheckCircle2, FileMinus2, Lock, Save, Trash2 } from "lucide-react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useEffect, useState, type FormEvent } from "react";

import {
  AR_PERMS,
  ArFeedback,
  ArStatusBadge,
  INDIAN_GST_STATES,
  isArVersionConflictError,
  SupplyTypeBadge,
} from "@/components/finance/ar-helpers";
import {
  ArInvoiceLinesEditor,
  type DraftInvoiceLine,
} from "@/components/finance/ar-invoice-lines-editor";
import { FINANCE_PERMS, formatCents, parseMoneyToCents } from "@/components/finance/finance-helpers";
import { FinanceRouteGuard } from "@/components/finance/finance-route-guard";
import { RECEIPTS_PERMS } from "@/components/finance/payments-helpers";
import { PageHeader } from "@/components/layout/page-header";
import { useIdempotencyIntent } from "@/components/sales/sales-helpers";
import { Badge } from "@/components/ui/badge";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { ErrorState } from "@/components/ui/error-state";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { ConfirmDialog, Modal } from "@/components/ui/modal";
import { Select } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import {
  useAllFinanceAccounts,
  useArInvoice,
  useDeleteArInvoice,
  useIssueArInvoice,
  useTaxRates,
  useUpdateArInvoice,
  useVoidArInvoice,
} from "@/hooks/use-ar";
import { useAuth } from "@/hooks/use-auth";
import { toast } from "@/stores/toast-store";
import type { InvoicePriceMode, SupplyType } from "@/types/ar";

function todayIso(): string {
  return new Date().toISOString().slice(0, 10);
}

export default function ArInvoiceDetailPage() {
  const params = useParams<{ id: string }>();
  const router = useRouter();
  const invoiceId = params?.id ?? "";

  const { hasPermission } = useAuth();
  const canUpdate = hasPermission(AR_PERMS.INVOICES_UPDATE);
  const canIssue = hasPermission(AR_PERMS.INVOICES_ISSUE);
  const canVoid = hasPermission(AR_PERMS.INVOICES_VOID);
  const canCreateNote = hasPermission(AR_PERMS.NOTES_CREATE);
  const canCreateReceipt = hasPermission(RECEIPTS_PERMS.CREATE);
  const canReadReceipts = hasPermission(RECEIPTS_PERMS.READ);
  const canReadTaxes = hasPermission(AR_PERMS.TAXES_READ);
  const canReadAccts = hasPermission(FINANCE_PERMS.ACCOUNTS_READ);

  const invoiceQuery = useArInvoice(invoiceId);
  const taxRatesQuery = useTaxRates({ is_active: true, limit: 200 }, canReadTaxes);
  const glAccountsQuery = useAllFinanceAccounts(
    { account_type: "revenue", is_group: false, is_active: true },
    canReadAccts
  );

  const updateMutation = useUpdateArInvoice();
  const deleteMutation = useDeleteArInvoice();
  const issueMutation = useIssueArInvoice();
  const voidMutation = useVoidArInvoice();
  const issueIntent = useIdempotencyIntent();
  const voidIntent = useIdempotencyIntent();

  const invoice = invoiceQuery.data;
  const isDraft = invoice?.status === "draft";
  const isIssued = invoice?.status === "issued";
  const isVoid = invoice?.status === "void";

  const [editInvoiceDate, setEditInvoiceDate] = useState("");
  const [editDueDate, setEditDueDate] = useState("");
  const [editPriceMode, setEditPriceMode] = useState<InvoicePriceMode>("exclusive");
  const [editPosState, setEditPosState] = useState("");
  const [editPosReason, setEditPosReason] = useState("");
  const [editNotes, setEditNotes] = useState("");
  const [editLines, setEditLines] = useState<DraftInvoiceLine[]>([]);
  const [dirtyLoadedVersion, setDirtyLoadedVersion] = useState<number | null>(null);

  const [issueOpen, setIssueOpen] = useState(false);
  const [issueOverrideReason, setIssueOverrideReason] = useState("");
  const [voidOpen, setVoidOpen] = useState(false);
  const [voidDate, setVoidDate] = useState(todayIso());
  const [voidReason, setVoidReason] = useState("");
  const [voidOverrideReason, setVoidOverrideReason] = useState("");
  const [deleteOpen, setDeleteOpen] = useState(false);
  const [actionError, setActionError] = useState<unknown>(null);

  function syncDraftFromServer() {
    if (!invoice) return;
    setEditInvoiceDate(invoice.invoice_date);
    setEditDueDate(invoice.due_date);
    setEditPriceMode((invoice.price_mode as InvoicePriceMode) || "exclusive");
    setEditPosState(
      invoice.place_of_supply_override_reason
        ? (invoice.place_of_supply_state_code ?? "")
        : ""
    );
    setEditPosReason(invoice.place_of_supply_override_reason ?? "");
    setEditNotes(invoice.notes ?? "");
    setEditLines(
      invoice.lines.map((ln) => ({
        sales_order_line_id: ln.sales_order_line_id,
        product_id: ln.product_id,
        revenue_account_id: ln.revenue_account_id,
        tax_rate_id: ln.tax_rate_id ?? "",
        description: ln.description,
        product_type: (ln.product_type_snapshot === "service" ? "service" : "good"),
        hsn_sac_code: ln.hsn_sac_code_snapshot ?? "",
        unit_of_measure: ln.unit_of_measure,
        quantity: ln.quantity,
        unit_price: ln.unit_price,
        discount_pct: ln.discount_pct,
      }))
    );
    setDirtyLoadedVersion(invoice.version);
  }

  useEffect(() => {
    if (!invoice) return;
    if (dirtyLoadedVersion === null) {
      syncDraftFromServer();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [invoice?.id, invoice?.version]);

  async function handleReloadLatest() {
    setActionError(null);
    const refreshed = await invoiceQuery.refetch();
    if (refreshed.data) {
      setDirtyLoadedVersion(null);
      setEditInvoiceDate(refreshed.data.invoice_date);
      setEditDueDate(refreshed.data.due_date);
      setEditPriceMode((refreshed.data.price_mode as InvoicePriceMode) || "exclusive");
      setEditPosState(
        refreshed.data.place_of_supply_override_reason
          ? (refreshed.data.place_of_supply_state_code ?? "")
          : ""
      );
      setEditPosReason(refreshed.data.place_of_supply_override_reason ?? "");
      setEditNotes(refreshed.data.notes ?? "");
      setEditLines(
        refreshed.data.lines.map((ln) => ({
          sales_order_line_id: ln.sales_order_line_id,
          product_id: ln.product_id,
          revenue_account_id: ln.revenue_account_id,
          tax_rate_id: ln.tax_rate_id ?? "",
          description: ln.description,
          product_type:
            ln.product_type_snapshot === "service" ? "service" : "good",
          hsn_sac_code: ln.hsn_sac_code_snapshot ?? "",
          unit_of_measure: ln.unit_of_measure,
          quantity: ln.quantity,
          unit_price: ln.unit_price,
          discount_pct: ln.discount_pct,
        }))
      );
      setDirtyLoadedVersion(refreshed.data.version);
      toast({ title: "Reloaded latest invoice state.", variant: "success" });
    }
  }

  async function handleSaveDraft(e: FormEvent) {
    e.preventDefault();
    if (!invoice) return;
    setActionError(null);
    if (editPosState && !editPosReason.trim()) {
      setActionError(new Error("Place-of-supply override reason is required (A7)."));
      return;
    }
    try {
      const updated = await updateMutation.mutateAsync({
        invoiceId: invoice.id,
        payload: {
          expected_version: invoice.version,
          invoice_date: editInvoiceDate,
          due_date: editDueDate,
          price_mode: editPriceMode,
          place_of_supply_state_code: editPosState || null,
          place_of_supply_rule: editPosState ? "manual_override" : null,
          place_of_supply_override_reason: editPosState
            ? editPosReason.trim()
            : null,
          notes: editNotes.trim() || null,
          lines: editLines.map((ln) => ({
            sales_order_line_id: ln.sales_order_line_id || null,
            product_id: ln.product_id || null,
            revenue_account_id: ln.revenue_account_id || null,
            tax_rate_id: ln.tax_rate_id || null,
            description: ln.description.trim(),
            product_type: ln.product_type,
            hsn_sac_code: ln.hsn_sac_code.trim() || null,
            unit_of_measure: ln.unit_of_measure.trim() || "unit",
            quantity: ln.quantity.trim(),
            unit_price: ln.unit_price.trim(),
            discount_pct: ln.discount_pct.trim() || "0.00",
          })),
        },
      });
      setDirtyLoadedVersion(updated.version);
      toast({ title: "Draft invoice updated.", variant: "success" });
    } catch (err) {
      // Rule #2: preserve unsaved edits on business-rule errors; user explicitly reloads on stale-version 409.
      setActionError(err);
    }
  }

  async function handleIssue() {
    if (!invoice) return;
    setActionError(null);
    try {
      const issued = await issueIntent.runOnce(async (key) =>
        issueMutation.mutateAsync({
          invoiceId: invoice.id,
          payload: {
            expected_version: invoice.version,
            closed_period_override_reason: issueOverrideReason.trim() || null,
          },
          idempotencyKey: key,
        })
      );
      setIssueOpen(false);
      setIssueOverrideReason("");
      if (issued) {
        setDirtyLoadedVersion(issued.version);
        toast({
          title: `Issued ${issued.invoice_number ?? "AR invoice"}.`,
          variant: "success",
        });
      }
    } catch (err) {
      setActionError(err);
      if (!isArVersionConflictError(err)) {
        // Keep dialog closed or open so user sees exact actionable error (SoD, e-invoice, period closed).
        setIssueOpen(false);
      }
    }
  }

  async function handleVoid(e: FormEvent) {
    e.preventDefault();
    if (!invoice) return;
    setActionError(null);
    try {
      const voided = await voidIntent.runOnce(async (key) =>
        voidMutation.mutateAsync({
          invoiceId: invoice.id,
          payload: {
            expected_version: invoice.version,
            void_date: voidDate,
            reason: voidReason.trim(),
            closed_period_override_reason: voidOverrideReason.trim() || null,
          },
          idempotencyKey: key,
        })
      );
      setVoidOpen(false);
      if (voided) {
        setDirtyLoadedVersion(voided.version);
        toast({
          title: `Voided ${voided.invoice_number ?? "AR invoice"}.`,
          variant: "success",
        });
      }
    } catch (err) {
      setActionError(err);
      setVoidOpen(false);
    }
  }

  async function handleDeleteDraft() {
    if (!invoice) return;
    setActionError(null);
    try {
      await deleteMutation.mutateAsync({
        invoiceId: invoice.id,
        expectedVersion: invoice.version,
      });
      toast({ title: "Draft invoice deleted.", variant: "success" });
      router.push("/finance/invoices");
    } catch (err) {
      setActionError(err);
      setDeleteOpen(false);
    }
  }

  return (
    <FinanceRouteGuard
      permission={AR_PERMS.INVOICES_READ}
      title="AR Invoice Detail"
    >
      <div className="space-y-6">
        <Breadcrumbs
          items={[
            { label: "Finance", href: "/finance" },
            { label: "AR Invoices", href: "/finance/invoices" },
            { label: invoice?.invoice_number ?? "Draft" },
          ]}
        />

        {invoiceQuery.isLoading ? (
          <div className="space-y-3">
            <Skeleton className="h-12 w-72" />
            <Skeleton className="h-64 w-full" />
          </div>
        ) : invoiceQuery.isError || !invoice ? (
          <ErrorState
            message="Could not load AR invoice."
            onRetry={() => void invoiceQuery.refetch()}
          />
        ) : (
          <>
            <PageHeader
              title={invoice.invoice_number ?? "Draft AR Invoice"}
              description={`Customer: ${invoice.customer_name_snapshot ?? invoice.crm_account_id} · Date: ${invoice.invoice_date} · v${invoice.version}`}
              actions={
                <div className="flex flex-wrap gap-2">
                  <ArStatusBadge status={invoice.status} />
                  <SupplyTypeBadge supplyType={invoice.supply_type} />
                  {isDraft && canIssue ? (
                    <Button
                      type="button"
                      className="min-h-[44px] sm:min-h-0"
                      onClick={() => setIssueOpen(true)}
                    >
                      <CheckCircle2 className="mr-1.5 h-4 w-4" />
                      Issue Invoice
                    </Button>
                  ) : null}
                  {isDraft && canUpdate ? (
                    <Button
                      type="button"
                      variant="danger"
                      className="min-h-[44px] sm:min-h-0"
                      onClick={() => setDeleteOpen(true)}
                    >
                      <Trash2 className="mr-1.5 h-4 w-4" />
                      Delete Draft
                    </Button>
                  ) : null}
                  {isIssued && canCreateReceipt ? (
                    <Button
                      asChild
                      variant="outline"
                      className="min-h-[44px] sm:min-h-0"
                    >
                      <Link
                        href={`/finance/receipts/new?crm_account_id=${invoice.crm_account_id}&invoice_id=${invoice.id}`}
                      >
                        Record Receipt
                      </Link>
                    </Button>
                  ) : null}
                  {isIssued && canReadReceipts ? (
                    <Button
                      asChild
                      variant="outline"
                      className="min-h-[44px] sm:min-h-0"
                    >
                      <Link
                        href={`/finance/receipts?crm_account_id=${invoice.crm_account_id}`}
                        title="Opens all receipts for this customer (not filtered to this invoice only)."
                      >
                        All Customer Receipts
                      </Link>
                    </Button>
                  ) : null}
                  {isIssued && canCreateNote ? (
                    <Button
                      asChild
                      variant="outline"
                      className="min-h-[44px] sm:min-h-0"
                    >
                      <Link href={`/finance/notes/new?invoiceId=${invoice.id}`}>
                        <FileMinus2 className="mr-1.5 h-4 w-4" />
                        Credit / Debit Note
                      </Link>
                    </Button>
                  ) : null}
                  {isIssued && canVoid ? (
                    <Button
                      type="button"
                      variant="danger"
                      className="min-h-[44px] sm:min-h-0"
                      onClick={() => {
                        setVoidDate(invoice.invoice_date);
                        setVoidOpen(true);
                      }}
                    >
                      <Ban className="mr-1.5 h-4 w-4" />
                      Void
                    </Button>
                  ) : null}
                </div>
              }
            />

            {!isDraft ? (
              <div
                role="status"
                className="flex items-start gap-2.5 rounded-lg border border-border bg-surface-subtle px-4 py-3 text-sm text-foreground"
              >
                <Lock className="mt-0.5 h-4 w-4 shrink-0 text-muted-foreground" />
                <div>
                  <strong>Immutable {isVoid ? "voided" : "issued"} record:</strong>{" "}
                  This invoice and its tax/party snapshots are permanently frozen.
                  {isVoid
                    ? ` Voided on ${invoice.void_date ?? "—"} (reason: ${invoice.void_reason ?? "—"}). The document number ${invoice.invoice_number} is retained permanently.`
                    : " Void is permitted only inside the original fiscal period; otherwise issue a Credit Note."}
                  {isIssued && (parseMoneyToCents(invoice.amount_paid) ?? BigInt(0)) > BigInt(0) ? (
                    <span className="mt-1 block text-xs font-medium text-warning">
                      Derived paid: {invoice.currency} {invoice.amount_paid} · Outstanding:{" "}
                      {invoice.currency}{" "}
                      {formatCents(
                        (parseMoneyToCents(invoice.grand_total) ?? BigInt(0)) -
                          (parseMoneyToCents(invoice.amount_paid) ?? BigInt(0))
                      )}{" "}
                      — Voiding is blocked until applied customer receipts are unapplied.
                    </span>
                  ) : null}
                </div>
              </div>
            ) : null}

            <ArFeedback
              error={actionError}
              fallback="AR invoice operation failed."
              onReload={() => void handleReloadLatest()}
            />

            {isDraft && canUpdate ? (
              <form onSubmit={(e) => void handleSaveDraft(e)} className="space-y-6">
                <Card>
                  <CardHeader>
                    <CardTitle>Edit Draft Header</CardTitle>
                  </CardHeader>
                  <CardContent className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
                    <div className="space-y-1.5">
                      <Label htmlFor="draftInvDate">Invoice Date</Label>
                      <Input
                        id="draftInvDate"
                        type="date"
                        required
                        value={editInvoiceDate}
                        onChange={(e) => setEditInvoiceDate(e.target.value)}
                      />
                    </div>
                    <div className="space-y-1.5">
                      <Label htmlFor="draftDueDate">Due Date</Label>
                      <Input
                        id="draftDueDate"
                        type="date"
                        required
                        value={editDueDate}
                        onChange={(e) => setEditDueDate(e.target.value)}
                      />
                    </div>
                    <div className="space-y-1.5">
                      <Label htmlFor="draftPriceMode">Price Mode</Label>
                      <Select
                        id="draftPriceMode"
                        value={editPriceMode}
                        onChange={(e) =>
                          setEditPriceMode(e.target.value as InvoicePriceMode)
                        }
                      >
                        <option value="exclusive">Exclusive</option>
                        <option value="inclusive">Inclusive</option>
                      </Select>
                    </div>
                    <div className="space-y-1.5">
                      <Label htmlFor="draftPosOverride">PoS Override</Label>
                      <Select
                        id="draftPosOverride"
                        value={editPosState}
                        onChange={(e) => setEditPosState(e.target.value)}
                      >
                        <option value="">Auto-resolve</option>
                        {INDIAN_GST_STATES.map((s) => (
                          <option key={s.code} value={s.code}>
                            {s.code} — {s.name}
                          </option>
                        ))}
                      </Select>
                    </div>
                    {editPosState ? (
                      <div className="space-y-1.5 sm:col-span-2 lg:col-span-4">
                        <Label htmlFor="draftPosReason">Override Reason *</Label>
                        <Input
                          id="draftPosReason"
                          required
                          value={editPosReason}
                          onChange={(e) => setEditPosReason(e.target.value)}
                        />
                      </div>
                    ) : null}
                    <div className="space-y-1.5 sm:col-span-2 lg:col-span-4">
                      <Label htmlFor="draftNotes">Notes</Label>
                      <Input
                        id="draftNotes"
                        value={editNotes}
                        onChange={(e) => setEditNotes(e.target.value)}
                      />
                    </div>
                  </CardContent>
                </Card>

                <Card>
                  <CardContent className="p-4 sm:p-6">
                    <ArInvoiceLinesEditor
                      lines={editLines}
                      onChange={setEditLines}
                      taxRates={taxRatesQuery.data?.items ?? []}
                      revenueAccounts={glAccountsQuery.data?.items ?? []}
                      priceMode={editPriceMode}
                      supplyType={invoice.supply_type as SupplyType}
                      roundingMode="none"
                      currency={invoice.currency}
                    />
                  </CardContent>
                </Card>

                <div className="flex justify-end">
                  <Button
                    type="submit"
                    className="min-h-[44px] sm:min-h-0"
                    disabled={updateMutation.isPending}
                  >
                    <Save className="mr-1.5 h-4 w-4" />
                    {updateMutation.isPending ? "Saving..." : "Save Draft"}
                  </Button>
                </div>
              </form>
            ) : (
              <div className="space-y-6">
                <div className="grid gap-4 lg:grid-cols-2">
                  <Card>
                    <CardHeader>
                      <CardTitle>Supplier &amp; Customer Snapshots</CardTitle>
                    </CardHeader>
                    <CardContent className="grid gap-3 text-sm sm:grid-cols-2">
                      <div>
                        <span className="text-xs text-muted-foreground">Supplier GSTIN</span>
                        <p className="font-mono font-medium">
                          {invoice.supplier_gstin_snapshot ?? "—"}
                        </p>
                      </div>
                      <div>
                        <span className="text-xs text-muted-foreground">Supplier State</span>
                        <p className="font-medium">{invoice.supplier_state_code_snapshot ?? "—"}</p>
                      </div>
                      <div>
                        <span className="text-xs text-muted-foreground">Customer GSTIN</span>
                        <p className="font-mono font-medium">
                          {invoice.customer_gstin_snapshot ?? "—"}
                        </p>
                      </div>
                      <div>
                        <span className="text-xs text-muted-foreground">Place of Supply</span>
                        <p className="font-medium">
                          {invoice.place_of_supply_state_code ?? "—"}{" "}
                          {invoice.place_of_supply_rule
                            ? `(${invoice.place_of_supply_rule})`
                            : ""}
                        </p>
                      </div>
                      {invoice.place_of_supply_override_reason ? (
                        <div className="sm:col-span-2">
                          <span className="text-xs text-muted-foreground">PoS Override Reason</span>
                          <p>{invoice.place_of_supply_override_reason}</p>
                        </div>
                      ) : null}
                      {invoice.journal_entry_id ? (
                        <div className="sm:col-span-2">
                          <Link
                            className="text-sm font-medium text-primary underline"
                            href={`/finance/journals/${invoice.journal_entry_id}`}
                          >
                            View GL Journal Entry
                          </Link>
                        </div>
                      ) : null}
                    </CardContent>
                  </Card>

                  <Card>
                    <CardHeader>
                      <CardTitle>Authoritative Totals</CardTitle>
                    </CardHeader>
                    <CardContent className="space-y-1.5 text-sm">
                      <div className="flex justify-between">
                        <span className="text-muted-foreground">Taxable subtotal</span>
                        <span className="font-mono tabular-nums">
                          {invoice.currency} {invoice.taxable_subtotal}
                        </span>
                      </div>
                      <div className="flex justify-between">
                        <span className="text-muted-foreground">CGST</span>
                        <span className="font-mono tabular-nums">
                          {invoice.currency} {invoice.cgst_total}
                        </span>
                      </div>
                      <div className="flex justify-between">
                        <span className="text-muted-foreground">SGST</span>
                        <span className="font-mono tabular-nums">
                          {invoice.currency} {invoice.sgst_total}
                        </span>
                      </div>
                      <div className="flex justify-between">
                        <span className="text-muted-foreground">IGST</span>
                        <span className="font-mono tabular-nums">
                          {invoice.currency} {invoice.igst_total}
                        </span>
                      </div>
                      <div className="flex justify-between">
                        <span className="text-muted-foreground">Round-off (Sec 170)</span>
                        <span className="font-mono tabular-nums">
                          {invoice.currency} {invoice.round_off_amount}
                        </span>
                      </div>
                      <div className="flex justify-between border-t border-border pt-2 font-semibold">
                        <span>Grand Total</span>
                        <span className="font-mono tabular-nums">
                          {invoice.currency} {invoice.grand_total}
                        </span>
                      </div>
                    </CardContent>
                  </Card>
                </div>

                <Card>
                  <CardHeader>
                    <CardTitle>Frozen Line Items</CardTitle>
                  </CardHeader>
                  <CardContent className="overflow-x-auto">
                    <table className="w-full min-w-[780px] text-left text-sm">
                      <thead>
                        <tr className="border-b border-border text-xs uppercase tracking-wide text-muted-foreground">
                          <th className="py-2 pr-3">#</th>
                          <th className="py-2 pr-3">Description</th>
                          <th className="py-2 pr-3">HSN/SAC</th>
                          <th className="py-2 pr-3 text-right">Qty</th>
                          <th className="py-2 pr-3 text-right">Price</th>
                          <th className="py-2 pr-3 text-right">Taxable</th>
                          <th className="py-2 pr-3 text-right">Tax</th>
                          <th className="py-2 text-right">Total</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-border">
                        {invoice.lines.map((ln) => (
                          <tr key={ln.id}>
                            <td className="py-2.5 pr-3 font-mono text-xs">{ln.line_number}</td>
                            <td className="py-2.5 pr-3">
                              {ln.description}
                              <Badge variant="secondary" className="ml-2">
                                {ln.tax_rate_pct_snapshot}%
                              </Badge>
                            </td>
                            <td className="py-2.5 pr-3 font-mono text-xs">
                              {ln.hsn_sac_code_snapshot ?? "—"}
                            </td>
                            <td className="py-2.5 pr-3 text-right font-mono tabular-nums">
                              {ln.quantity}
                            </td>
                            <td className="py-2.5 pr-3 text-right font-mono tabular-nums">
                              {ln.unit_price}
                            </td>
                            <td className="py-2.5 pr-3 text-right font-mono tabular-nums">
                              {ln.taxable_amount}
                            </td>
                            <td className="py-2.5 pr-3 text-right font-mono tabular-nums">
                              {ln.tax_amount}
                            </td>
                            <td className="py-2.5 text-right font-mono font-medium tabular-nums">
                              {ln.line_total}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </CardContent>
                </Card>
              </div>
            )}

            <Modal
              open={issueOpen}
              onClose={() => setIssueOpen(false)}
              title="Issue AR Invoice"
              description="Allocates a permanent Rule 46(b) FY invoice number after GL posting. Issued invoices are immutable."
            >
              <div className="space-y-4">
                <div className="space-y-1.5">
                  <Label htmlFor="issueOverride">
                    Closed-period override reason (only if soft-closed)
                  </Label>
                  <Input
                    id="issueOverride"
                    value={issueOverrideReason}
                    onChange={(e) => setIssueOverrideReason(e.target.value)}
                    placeholder="Optional override reason"
                  />
                </div>
                <div className="flex justify-end gap-2">
                  <Button
                    type="button"
                    variant="outline"
                    className="min-h-[44px] sm:min-h-0"
                    onClick={() => setIssueOpen(false)}
                  >
                    Cancel
                  </Button>
                  <Button
                    type="button"
                    className="min-h-[44px] sm:min-h-0"
                    disabled={issueMutation.isPending}
                    onClick={() => void handleIssue()}
                  >
                    {issueMutation.isPending ? "Issuing..." : "Confirm & Issue"}
                  </Button>
                </div>
              </div>
            </Modal>

            <Modal
              open={voidOpen}
              onClose={() => setVoidOpen(false)}
              title={`Void ${invoice.invoice_number ?? "Invoice"}`}
              description="Allowed ONLY within the original fiscal period with zero active notes or payments. Otherwise issue a Credit Note."
            >
              <form onSubmit={(e) => void handleVoid(e)} className="space-y-4">
                <div className="space-y-1.5">
                  <Label htmlFor="voidDate">Void Date *</Label>
                  <Input
                    id="voidDate"
                    type="date"
                    required
                    value={voidDate}
                    onChange={(e) => setVoidDate(e.target.value)}
                  />
                </div>
                <div className="space-y-1.5">
                  <Label htmlFor="voidReason">Reason *</Label>
                  <Input
                    id="voidReason"
                    required
                    maxLength={255}
                    value={voidReason}
                    onChange={(e) => setVoidReason(e.target.value)}
                    placeholder="Reason for voiding"
                  />
                </div>
                <div className="space-y-1.5">
                  <Label htmlFor="voidOverride">
                    Closed-period override reason (optional)
                  </Label>
                  <Input
                    id="voidOverride"
                    maxLength={255}
                    value={voidOverrideReason}
                    onChange={(e) => setVoidOverrideReason(e.target.value)}
                  />
                </div>
                <div className="flex justify-end gap-2">
                  <Button
                    type="button"
                    variant="outline"
                    className="min-h-[44px] sm:min-h-0"
                    onClick={() => setVoidOpen(false)}
                  >
                    Cancel
                  </Button>
                  <Button
                    type="submit"
                    variant="danger"
                    className="min-h-[44px] sm:min-h-0"
                    disabled={voidMutation.isPending}
                  >
                    {voidMutation.isPending ? "Voiding..." : "Void Invoice"}
                  </Button>
                </div>
              </form>
            </Modal>

            <ConfirmDialog
              open={deleteOpen}
              onClose={() => setDeleteOpen(false)}
              onConfirm={() => void handleDeleteDraft()}
              title="Delete draft invoice?"
              description="Draft invoices have no assigned invoice number and can be safely deleted."
              confirmLabel="Delete Draft"
              variant="danger"
              loading={deleteMutation.isPending}
            />
          </>
        )}
      </div>
    </FinanceRouteGuard>
  );
}
