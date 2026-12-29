"use client";

import { useQueries } from "@tanstack/react-query";
import {
  ArrowLeft,
  Ban,
  CheckCircle2,
  ExternalLink,
  FileMinus2,
  Lock,
  Save,
  Trash2,
} from "lucide-react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useEffect, useState, type FormEvent } from "react";

import {
  ApBillLinesEditor,
  type ApBillLineDraft,
} from "@/components/finance/ap-bill-lines-editor";
import {
  AP_PERMS,
  AP_STANDALONE_CLASSIFICATION_OPTIONS,
  ApBillStatusBadge,
  ApCaReviewNotice,
  ApFeedback,
  ApMatchStatusBadge,
  isApVersionConflictError,
} from "@/components/finance/ap-helpers";
import { ApMatchDetailsPanel } from "@/components/finance/ap-match-details-panel";
import { INDIAN_GST_STATES } from "@/components/finance/ar-helpers";
import { FINANCE_PERMS } from "@/components/finance/finance-helpers";
import { FinanceRouteGuard } from "@/components/finance/finance-route-guard";
import { SUPPLIER_PAYMENTS_PERMS } from "@/components/finance/supplier-payments-helpers";
import { useApOpenItems } from "@/hooks/use-supplier-payments";
import { PageHeader } from "@/components/layout/page-header";
import { useIdempotencyIntent } from "@/components/sales/sales-helpers";
import { Badge } from "@/components/ui/badge";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { ErrorState } from "@/components/ui/error-state";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { ConfirmDialog, Modal } from "@/components/ui/modal";
import { Select } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import {
  useAllGoodsReceipts,
  useAllTaxRates,
  useApBill,
  useDeleteApBill,
  usePostApBill,
  useVoidApBill,
  useUpdateApBill,
} from "@/hooks/use-ap";
import { useAllFinanceAccounts } from "@/hooks/use-ar";
import { useAuth } from "@/hooks/use-auth";
import { useActiveTenantId } from "@/hooks/use-crm";
import { useOrganizationSettings } from "@/hooks/use-inventory";
import { usePurchaseOrderDetail } from "@/hooks/use-procurement";
import { getGoodsReceipt } from "@/services/procurement";
import { toast } from "@/stores/toast-store";
import type {
  ApBillDetailRead,
  ApPriceMode,
  ApStandaloneClassification,
  ItcEligibility,
} from "@/types/ap";
import type { InvoiceRoundingMode, SupplyType } from "@/types/ar";
import type { GoodsReceiptDetailRead } from "@/types/procurement";

function todayIso(): string {
  return new Date().toISOString().slice(0, 10);
}

export default function ApBillDetailPage() {
  return (
    <FinanceRouteGuard permission={AP_PERMS.BILLS_READ} title="Supplier Bill Detail">
      <ApBillDetailContent />
    </FinanceRouteGuard>
  );
}

function ApBillDetailContent() {
  const params = useParams<{ id: string }>();
  const router = useRouter();
  const billId = typeof params?.id === "string" ? params.id : "";
  const tenantId = useActiveTenantId();

  const { hasPermission } = useAuth();
  const canUpdate = hasPermission(AP_PERMS.BILLS_UPDATE);
  const canPost = hasPermission(AP_PERMS.BILLS_POST);
  const canVoid = hasPermission(AP_PERMS.BILLS_VOID);
  const canOverrideMatch = hasPermission(AP_PERMS.BILLS_OVERRIDE_MATCH);
  const canCreateNote = hasPermission(AP_PERMS.NOTES_CREATE);
  const canReadJournals = hasPermission(FINANCE_PERMS.JOURNALS_READ);
  const canReadAccounts = hasPermission(FINANCE_PERMS.ACCOUNTS_READ);
  const canReadTaxes = hasPermission("finance:taxes:read");
  const canReadPos = hasPermission("procurement:orders:read");
  const canReadGrns = hasPermission("procurement:receipts:read");
  const canReadOrgSettings = hasPermission("organizations:settings:read");
  const canReadSupplierPayments = hasPermission(SUPPLIER_PAYMENTS_PERMS.READ);
  const canCreateSupplierPayment = hasPermission(SUPPLIER_PAYMENTS_PERMS.CREATE);

  const billQuery = useApBill(billId);
  const orgSettingsQuery = useOrganizationSettings(canReadOrgSettings);
  const bill = billQuery.data;
  const openItemsForBillQuery = useApOpenItems(
    todayIso(),
    bill?.supplier_id ?? "",
    true,
    Boolean(canReadSupplierPayments && bill?.supplier_id && bill?.status === "posted")
  );
  const serverOpenRow = (openItemsForBillQuery.data?.items ?? []).find(
    (item) => item.bill_id === bill?.id
  );
  const isDraft = bill?.status === "draft" || bill?.status === "pending_approval";
  const isPosted = bill?.status === "posted";
  const isVoid = bill?.status === "void";

  const accountsQuery = useAllFinanceAccounts(
    { is_group: false, is_active: true },
    canReadAccounts && isDraft
  );
  const taxRatesQuery = useAllTaxRates({ is_active: true }, canReadTaxes && isDraft);
  const poDetailQuery = usePurchaseOrderDetail(
    bill?.purchase_order_id ?? "",
    Boolean(bill?.purchase_order_id && canReadPos && isDraft)
  );
  const grnsQuery = useAllGoodsReceipts(
    { purchase_order_id: bill?.purchase_order_id ?? undefined, status: "posted" },
    Boolean(bill?.purchase_order_id && canReadGrns && isDraft && bill?.bill_kind === "po_grn")
  );
  const grnDetailQueries = useQueries({
    queries: (grnsQuery.data?.items ?? []).map((g) => ({
      queryKey: ["procurement", tenantId ?? "none", "receipts", g.id] as const,
      queryFn: ({ signal }: { signal: AbortSignal }) => getGoodsReceipt(g.id, signal),
      enabled: Boolean(
        tenantId && bill?.purchase_order_id && bill?.bill_kind === "po_grn" && isDraft && canReadGrns
      ),
    })),
  });
  const loadedGrns: GoodsReceiptDetailRead[] = grnDetailQueries
    .map((q) => q.data)
    .filter((d): d is GoodsReceiptDetailRead => Boolean(d));

  const updateMutation = useUpdateApBill();
  const deleteMutation = useDeleteApBill();
  const postMutation = usePostApBill();
  const voidMutation = useVoidApBill();
  const postKey = useIdempotencyIntent();
  const voidKey = useIdempotencyIntent();

  const [loadedVersion, setLoadedVersion] = useState<number | null>(null);
  const [editInvNo, setEditInvNo] = useState("");
  const [editInvDate, setEditInvDate] = useState("");
  const [editPostingDate, setEditPostingDate] = useState("");
  const [editDueDate, setEditDueDate] = useState("");
  const [editPriceMode, setEditPriceMode] = useState<ApPriceMode>("exclusive");
  const [editReverseCharge, setEditReverseCharge] = useState(false);
  const [editStandaloneClass, setEditStandaloneClass] = useState<
    ApStandaloneClassification | ""
  >("");
  const [editStandaloneJust, setEditStandaloneJust] = useState("");
  const [editPosState, setEditPosState] = useState("");
  const [editPosReason, setEditPosReason] = useState("");
  const [editNotes, setEditNotes] = useState("");
  const [editLines, setEditLines] = useState<ApBillLineDraft[]>([]);

  const [actionError, setActionError] = useState<unknown>(null);
  const [postOpen, setPostOpen] = useState(false);
  const [postConfirmText, setPostConfirmText] = useState("");
  const [postOverrideReason, setPostOverrideReason] = useState("");
  const [voidOpen, setVoidOpen] = useState(false);
  const [voidConfirmText, setVoidConfirmText] = useState("");
  const [voidDate, setVoidDate] = useState(todayIso());
  const [voidReason, setVoidReason] = useState("");
  const [voidOverrideReason, setVoidOverrideReason] = useState("");
  const [deleteOpen, setDeleteOpen] = useState(false);

  function hydrate(b: ApBillDetailRead) {
    setEditInvNo(b.supplier_invoice_number);
    setEditInvDate(b.supplier_invoice_date);
    setEditPostingDate(b.posting_date);
    setEditDueDate(b.due_date);
    setEditPriceMode((b.price_mode as ApPriceMode) || "exclusive");
    setEditReverseCharge(b.reverse_charge);
    setEditStandaloneClass((b.standalone_classification as ApStandaloneClassification) || "");
    setEditStandaloneJust(b.standalone_justification ?? "");
    setEditPosState(b.place_of_supply_state_code ?? "");
    setEditPosReason("");
    setEditNotes(b.notes ?? "");
    setEditLines(
      b.lines.map((ln) => ({
        key: ln.id,
        po_line_id: ln.po_line_id ?? "",
        grn_line_id: ln.grn_line_id ?? "",
        debit_account_id: ln.debit_account_id,
        tax_rate_id: ln.tax_rate_id ?? "",
        description: ln.description,
        hsn_sac_code: ln.hsn_sac_code_snapshot ?? "",
        quantity: ln.quantity,
        unit_price: ln.unit_price,
        discount_pct: ln.discount_pct,
        itc_eligibility: (ln.itc_eligibility as ItcEligibility) || "not_applicable",
      }))
    );
    setLoadedVersion(b.version);
  }

  useEffect(() => {
    if (bill && loadedVersion === null) {
      hydrate(bill);
    }
  }, [bill, loadedVersion]);

  async function handleReloadLatest() {
    setActionError(null);
    const refreshed = await billQuery.refetch();
    if (refreshed.data) {
      hydrate(refreshed.data);
      toast({ title: "Reloaded latest bill state.", variant: "success" });
    }
  }

  async function handleSaveDraft(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (!bill) return;
    setActionError(null);
    try {
      const updated = await updateMutation.mutateAsync({
        billId: bill.id,
        payload: {
          expected_version: bill.version,
          supplier_invoice_number: editInvNo.trim(),
          supplier_invoice_date: editInvDate,
          posting_date: editPostingDate,
          due_date: editDueDate,
          price_mode: editPriceMode,
          reverse_charge: editReverseCharge,
          standalone_classification:
            bill.bill_kind === "standalone" ? editStandaloneClass || "expense" : null,
          standalone_justification:
            bill.bill_kind === "standalone" ? editStandaloneJust.trim() || null : null,
          place_of_supply_state_code: editPosState || null,
          place_of_supply_override_reason: editPosReason.trim() || null,
          notes: editNotes.trim() || null,
          lines: editLines.map((ln) => ({
            po_line_id: ln.po_line_id || null,
            grn_line_id: bill.bill_kind === "po_grn" ? ln.grn_line_id || null : null,
            debit_account_id: bill.bill_kind !== "po_grn" ? ln.debit_account_id || null : null,
            tax_rate_id: ln.tax_rate_id || null,
            description: ln.description.trim(),
            hsn_sac_code: ln.hsn_sac_code.trim() || null,
            quantity: ln.quantity.trim(),
            unit_price: ln.unit_price.trim(),
            discount_pct: ln.discount_pct.trim() || "0.00",
            itc_eligibility: ln.itc_eligibility,
          })),
        },
      });
      hydrate(updated);
      toast({ title: "Draft bill updated.", variant: "success" });
    } catch (err) {
      // Preserve unsaved edits on business-rule errors.
      setActionError(err);
    }
  }

  async function handleDelete() {
    if (!bill) return;
    setActionError(null);
    try {
      await deleteMutation.mutateAsync({ billId: bill.id, expectedVersion: bill.version });
      toast({ title: "Draft bill deleted.", variant: "success" });
      router.push("/finance/bills");
    } catch (err) {
      setDeleteOpen(false);
      setActionError(err);
    }
  }

  async function handlePost(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (!bill || postConfirmText.trim().toUpperCase() !== "POST") return;
    setActionError(null);
    try {
      const posted = await postKey.runOnce((key) =>
        postMutation.mutateAsync({
          billId: bill.id,
          payload: {
            expected_version: bill.version,
            closed_period_override_reason: postOverrideReason.trim() || null,
          },
          idempotencyKey: key,
        })
      );
      if (posted) {
        hydrate(posted);
        setPostOpen(false);
        setPostConfirmText("");
        setPostOverrideReason("");
        toast({ title: `Posted ${posted.bill_number ?? "bill"}.`, variant: "success" });
      }
    } catch (err) {
      setActionError(err);
      if (!isApVersionConflictError(err)) {
        setPostOpen(false);
      }
    }
  }

  async function handleVoid(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (!bill || voidConfirmText.trim().toUpperCase() !== "VOID") return;
    setActionError(null);
    try {
      const voided = await voidKey.runOnce((key) =>
        voidMutation.mutateAsync({
          billId: bill.id,
          payload: {
            expected_version: bill.version,
            void_date: voidDate,
            reason: voidReason.trim(),
            closed_period_override_reason: voidOverrideReason.trim() || null,
          },
          idempotencyKey: key,
        })
      );
      if (voided) {
        hydrate(voided);
        setVoidOpen(false);
        setVoidConfirmText("");
        setVoidReason("");
        setVoidOverrideReason("");
        toast({ title: `Voided ${voided.bill_number ?? "bill"}.`, variant: "success" });
      }
    } catch (err) {
      setActionError(err);
      if (!isApVersionConflictError(err)) {
        setVoidOpen(false);
      }
    }
  }

  if (billQuery.isLoading) {
    return <Skeleton className="h-96 w-full" />;
  }
  if (billQuery.isError || !bill) {
    return (
      <ErrorState
        title="Supplier bill not found"
        message="This supplier bill could not be loaded."
        onRetry={() => void billQuery.refetch()}
      />
    );
  }

  const roundingMode: InvoiceRoundingMode =
    orgSettingsQuery.data?.invoice_rounding_mode === "rupee_nearest"
      ? "rupee_nearest"
      : "none";
  const supplyType = (bill.supply_type as SupplyType) || "non_gst";
  const busy =
    updateMutation.isPending ||
    deleteMutation.isPending ||
    postMutation.isPending ||
    voidMutation.isPending;

  return (
    <div className="min-w-0 space-y-6">
      <Breadcrumbs
        items={[
          { label: "Finance", href: "/finance" },
          { label: "Supplier Bills", href: "/finance/bills" },
          { label: bill.bill_number ?? bill.supplier_invoice_number },
        ]}
      />

      <PageHeader
        title={bill.bill_number ?? `Draft — ${bill.supplier_invoice_number}`}
        description={`${bill.supplier_name_snapshot} · Invoice ${bill.supplier_invoice_number} (${bill.supplier_invoice_fy_code}) · v${bill.version}`}
        actions={
          <div className="flex flex-wrap gap-2">
            <Button type="button" variant="outline" asChild className="min-h-[44px] sm:min-h-0">
              <Link href="/finance/bills">
                <ArrowLeft className="mr-1.5 h-4 w-4" aria-hidden="true" />
                Back
              </Link>
            </Button>

            {isDraft && canPost ? (
              <Button
                type="button"
                disabled={busy}
                className="min-h-[44px] sm:min-h-0"
                onClick={() => {
                  postKey.resetKey();
                  setPostConfirmText("");
                  setActionError(null);
                  setPostOpen(true);
                }}
              >
                <CheckCircle2 className="mr-1.5 h-4 w-4" aria-hidden="true" />
                Post Bill
              </Button>
            ) : null}

            {isDraft && canUpdate ? (
              <Button
                type="button"
                variant="danger"
                disabled={busy}
                className="min-h-[44px] sm:min-h-0"
                onClick={() => setDeleteOpen(true)}
              >
                <Trash2 className="mr-1.5 h-4 w-4" aria-hidden="true" />
                Delete Draft
              </Button>
            ) : null}

            {isPosted && canCreateNote ? (
              <Button type="button" variant="outline" asChild className="min-h-[44px] sm:min-h-0">
                <Link href={`/finance/ap-notes/new?bill_id=${bill.id}`}>
                  <FileMinus2 className="mr-1.5 h-4 w-4" aria-hidden="true" />
                  Create AP Note
                </Link>
              </Button>
            ) : null}

            {isPosted && canVoid ? (
              <Button
                type="button"
                variant="danger"
                disabled={busy}
                className="min-h-[44px] sm:min-h-0"
                onClick={() => {
                  voidKey.resetKey();
                  setVoidConfirmText("");
                  setVoidDate(todayIso());
                  setActionError(null);
                  setVoidOpen(true);
                }}
              >
                <Ban className="mr-1.5 h-4 w-4" aria-hidden="true" />
                Void Bill
              </Button>
            ) : null}
          </div>
        }
      />

      <ApCaReviewNotice />
      <ApFeedback
        error={actionError}
        fallback="Action failed."
        onReload={() => void handleReloadLatest()}
      />

      {isPosted || isVoid ? (
        <div
          role="note"
          className="flex items-start gap-2.5 rounded-lg border border-border bg-surface-subtle px-4 py-3 text-xs text-muted-foreground"
        >
          <Lock className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
          <p>
            <strong>Immutable {bill.status} document:</strong> Posted and void bills cannot be
            edited or deleted. Adjustments must use linked AP Debit or Credit Notes.
            {isVoid && bill.void_reason ? ` Void reason: ${bill.void_reason}` : ""}
          </p>
        </div>
      ) : null}

      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <Card>
          <CardHeader className="pb-2">
            <CardDescription>Status / Match</CardDescription>
            <CardTitle className="flex flex-wrap gap-1.5">
              <ApBillStatusBadge status={bill.status} />
              <ApMatchStatusBadge status={bill.match_status} />
            </CardTitle>
          </CardHeader>
        </Card>
        <Card>
          <CardHeader className="pb-2">
            <CardDescription>Grand Total</CardDescription>
            <CardTitle className="font-mono text-lg tabular-nums">
              {bill.currency} {bill.grand_total}
            </CardTitle>
          </CardHeader>
          <CardContent className="text-[11px] text-muted-foreground space-y-0.5">
            <p className="font-mono tabular-nums">
              Paid: {bill.currency} {bill.amount_paid}
            </p>
            <p className="font-mono tabular-nums">
              Outstanding:{" "}
              {serverOpenRow
                ? `${bill.currency} ${serverOpenRow.outstanding_amount}`
                : isPosted
                  ? "See AP Open Items"
                  : "—"}
            </p>
          </CardContent>
        </Card>
        <Card>
          <CardHeader className="pb-2">
            <CardDescription>Posting / Due Dates</CardDescription>
            <CardTitle className="font-mono text-sm tabular-nums">
              {bill.posting_date} → {bill.due_date}
            </CardTitle>
          </CardHeader>
          <CardContent className="text-[11px] text-muted-foreground">
            Supply type: <Badge variant="outline">{bill.supply_type}</Badge>
          </CardContent>
        </Card>
        <Card>
          <CardHeader className="pb-2">
            <CardDescription>Linked GL Journals</CardDescription>
            <CardTitle className="space-y-1 text-xs">
              {bill.journal_entry_id ? (
                canReadJournals ? (
                  <Link
                    href={`/finance/journals/${bill.journal_entry_id}`}
                    className="inline-flex items-center gap-1 font-mono text-primary hover:underline"
                  >
                    Posting JE <ExternalLink className="h-3 w-3" />
                  </Link>
                ) : (
                  <span className="font-mono">{bill.journal_entry_id.slice(0, 8)}</span>
                )
              ) : (
                <span className="text-muted-foreground">Not posted yet</span>
              )}
              {bill.reversal_journal_entry_id ? (
                canReadJournals ? (
                  <Link
                    href={`/finance/journals/${bill.reversal_journal_entry_id}`}
                    className="block font-mono text-danger hover:underline"
                  >
                    Reversal JE
                  </Link>
                ) : (
                  <span className="block font-mono">
                    Rev: {bill.reversal_journal_entry_id.slice(0, 8)}
                  </span>
                )
              ) : null}
            </CardTitle>
          </CardHeader>
        </Card>
      </div>

      {isPosted && (canReadSupplierPayments || canCreateSupplierPayment) ? (
        <Card>
          <CardHeader className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <CardTitle className="text-base">Supplier Payments</CardTitle>
              <CardDescription>
                Derived paid: <span className="font-mono">{bill.currency} {bill.amount_paid}</span>
                {serverOpenRow ? (
                  <>
                    {" · "}Outstanding:{" "}
                    <span className="font-mono">{bill.currency} {serverOpenRow.outstanding_amount}</span>
                  </>
                ) : null}
                . The link below filters by supplier only and is not limited to this bill.
              </CardDescription>
            </div>
            <div className="flex flex-wrap gap-2">
              {canReadSupplierPayments ? (
                <Link href={`/finance/supplier-payments?supplier_id=${bill.supplier_id}`}>
                  <Button
                    type="button"
                    size="sm"
                    variant="outline"
                    className="min-h-[44px] sm:min-h-0"
                  >
                    All Supplier Payments
                  </Button>
                </Link>
              ) : null}
              {canCreateSupplierPayment ? (
                <Link
                  href={`/finance/supplier-payments/new?supplier_id=${bill.supplier_id}&bill_id=${bill.id}`}
                >
                  <Button
                    type="button"
                    size="sm"
                    className="min-h-[44px] sm:min-h-0"
                  >
                    Record Payment
                  </Button>
                </Link>
              ) : null}
            </div>
          </CardHeader>
        </Card>
      ) : null}

      {bill.bill_kind !== "standalone" ? (
        <ApMatchDetailsPanel
          billId={bill.id}
          billVersion={bill.version}
          canOverrideMatch={canOverrideMatch}
          isDraft={isDraft}
          onOverrideApproved={() => void handleReloadLatest()}
        />
      ) : null}

      {isDraft && canUpdate ? (
        <form onSubmit={(e) => void handleSaveDraft(e)} className="space-y-6">
          <Card>
            <CardHeader>
              <CardTitle>Edit Draft Bill</CardTitle>
              <CardDescription>
                Uses expected_version={bill.version}. Editing lines, pricing, or place of supply
                invalidates any existing match override approval.
              </CardDescription>
            </CardHeader>
            <CardContent className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
              <div className="space-y-1.5">
                <Label htmlFor="edit-inv-no">Supplier Invoice #</Label>
                <Input
                  id="edit-inv-no"
                  required
                  value={editInvNo}
                  onChange={(e) => setEditInvNo(e.target.value)}
                  className="min-h-[44px] font-mono sm:min-h-0"
                />
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="edit-inv-date">Supplier Invoice Date</Label>
                <Input
                  id="edit-inv-date"
                  type="date"
                  required
                  value={editInvDate}
                  onChange={(e) => setEditInvDate(e.target.value)}
                  className="min-h-[44px] sm:min-h-0"
                />
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="edit-post-date">GL Posting Date</Label>
                <Input
                  id="edit-post-date"
                  type="date"
                  required
                  value={editPostingDate}
                  onChange={(e) => setEditPostingDate(e.target.value)}
                  className="min-h-[44px] sm:min-h-0"
                />
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="edit-due-date">Due Date</Label>
                <Input
                  id="edit-due-date"
                  type="date"
                  required
                  value={editDueDate}
                  onChange={(e) => setEditDueDate(e.target.value)}
                  className="min-h-[44px] sm:min-h-0"
                />
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="edit-price-mode">Price Mode</Label>
                <Select
                  id="edit-price-mode"
                  value={editPriceMode}
                  onChange={(e) => setEditPriceMode(e.target.value as ApPriceMode)}
                  className="min-h-[44px] sm:min-h-0"
                >
                  <option value="exclusive">Tax Exclusive</option>
                  <option value="inclusive">Tax Inclusive</option>
                </Select>
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="edit-pos">Place of Supply State</Label>
                <Select
                  id="edit-pos"
                  value={editPosState}
                  onChange={(e) => setEditPosState(e.target.value)}
                  className="min-h-[44px] sm:min-h-0"
                >
                  <option value="">Auto</option>
                  {INDIAN_GST_STATES.map((s) => (
                    <option key={s.code} value={s.code}>
                      {s.code} — {s.name}
                    </option>
                  ))}
                </Select>
              </div>
              {bill.bill_kind === "standalone" ? (
                <>
                  <div className="space-y-1.5">
                    <Label htmlFor="edit-class">Classification</Label>
                    <Select
                      id="edit-class"
                      value={editStandaloneClass}
                      onChange={(e) =>
                        setEditStandaloneClass(e.target.value as ApStandaloneClassification)
                      }
                      className="min-h-[44px] sm:min-h-0"
                    >
                      {AP_STANDALONE_CLASSIFICATION_OPTIONS.map((o) => (
                        <option key={o.value} value={o.value}>
                          {o.label}
                        </option>
                      ))}
                    </Select>
                  </div>
                  <div className="space-y-1.5 sm:col-span-2">
                    <Label htmlFor="edit-just">Standalone Justification</Label>
                    <Input
                      id="edit-just"
                      value={editStandaloneJust}
                      onChange={(e) => setEditStandaloneJust(e.target.value)}
                      className="min-h-[44px] sm:min-h-0"
                    />
                  </div>
                </>
              ) : null}
              <div className="space-y-1.5 sm:col-span-2">
                <Label htmlFor="edit-pos-reason">Place-of-Supply Override Reason</Label>
                <Input
                  id="edit-pos-reason"
                  value={editPosReason}
                  onChange={(e) => setEditPosReason(e.target.value)}
                  placeholder="Required if changing place of supply..."
                  className="min-h-[44px] sm:min-h-0"
                />
              </div>
              <div className="space-y-1.5 sm:col-span-3">
                <Label htmlFor="edit-notes">Notes</Label>
                <Input
                  id="edit-notes"
                  value={editNotes}
                  onChange={(e) => setEditNotes(e.target.value)}
                  className="min-h-[44px] sm:min-h-0"
                />
              </div>
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle>Draft Lines</CardTitle>
            </CardHeader>
            <CardContent>
              <ApBillLinesEditor
                billKind={bill.bill_kind}
                standaloneClassification={editStandaloneClass}
                priceMode={editPriceMode}
                supplyType={supplyType}
                roundingMode={roundingMode}
                currency={bill.currency}
                lines={editLines}
                onChange={setEditLines}
                accounts={accountsQuery.data?.items ?? []}
                taxRates={taxRatesQuery.data?.items ?? []}
                purchaseOrder={poDetailQuery.data ?? null}
                grns={loadedGrns}
              />
            </CardContent>
          </Card>

          <div className="flex justify-end gap-2">
            <Button type="button" variant="outline" onClick={() => hydrate(bill)}>
              Reset edits
            </Button>
            <Button type="submit" disabled={busy} className="min-h-[44px] sm:min-h-0">
              <Save className="mr-1.5 h-4 w-4" aria-hidden="true" />
              Save Draft Changes
            </Button>
          </div>
        </form>
      ) : (
        <Card>
          <CardHeader>
            <CardTitle>Stored Bill Lines (Authoritative Snapshot)</CardTitle>
          </CardHeader>
          <CardContent className="space-y-4">
            <div className="overflow-x-auto">
              <table className="w-full min-w-[820px] text-left text-xs">
                <thead>
                  <tr className="border-b border-border text-muted-foreground">
                    <th className="py-2 pr-3">#</th>
                    <th className="py-2 pr-3">Description / HSN</th>
                    <th className="py-2 pr-3 text-right">Qty</th>
                    <th className="py-2 pr-3 text-right">Unit Price</th>
                    <th className="py-2 pr-3 text-right">Taxable</th>
                    <th className="py-2 pr-3 text-right">GST / ITC</th>
                    <th className="py-2 pr-3 text-right">GRNI / PPV</th>
                    <th className="py-2 text-right">Line Total</th>
                  </tr>
                </thead>
                <tbody>
                  {bill.lines.map((ln) => (
                    <tr key={ln.id} className="border-b border-border/50 last:border-0">
                      <td className="py-2.5 pr-3 font-mono">{ln.line_number}</td>
                      <td className="py-2.5 pr-3">
                        <p className="font-medium text-foreground">{ln.description}</p>
                        {ln.hsn_sac_code_snapshot ? (
                          <span className="font-mono text-[11px] text-muted-foreground">
                            HSN/SAC {ln.hsn_sac_code_snapshot}
                          </span>
                        ) : null}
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
                        <div>{ln.tax_amount}</div>
                        <div className="text-[11px] text-muted-foreground">
                          {ln.itc_eligibility}
                        </div>
                      </td>
                      <td className="py-2.5 pr-3 text-right font-mono tabular-nums">
                        <div>GRNI: {ln.grni_amount}</div>
                        <div className="text-muted-foreground">PPV: {ln.ppv_amount}</div>
                      </td>
                      <td className="py-2.5 text-right font-mono font-medium tabular-nums">
                        {ln.line_total}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </CardContent>
        </Card>
      )}

      <div className="grid gap-4 md:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle>Server Totals</CardTitle>
          </CardHeader>
          <CardContent className="space-y-1.5 text-xs">
            <div className="flex justify-between">
              <span className="text-muted-foreground">Taxable Subtotal</span>
              <span className="font-mono tabular-nums">{bill.currency} {bill.taxable_subtotal}</span>
            </div>
            <div className="flex justify-between">
              <span className="text-muted-foreground">Discount Total</span>
              <span className="font-mono tabular-nums">{bill.currency} {bill.discount_total}</span>
            </div>
            <div className="flex justify-between">
              <span className="text-muted-foreground">CGST / SGST / IGST</span>
              <span className="font-mono tabular-nums">
                {bill.cgst_total} / {bill.sgst_total} / {bill.igst_total}
              </span>
            </div>
            <div className="flex justify-between">
              <span className="text-muted-foreground">Eligible ITC / Blocked ITC</span>
              <span className="font-mono tabular-nums">
                {bill.eligible_itc_total} / {bill.ineligible_itc_total}
              </span>
            </div>
            <div className="flex justify-between">
              <span className="text-muted-foreground">PPV Total / Round-off</span>
              <span className="font-mono tabular-nums">
                {bill.ppv_total} / {bill.round_off_amount}
              </span>
            </div>
            <div className="flex justify-between border-t border-border pt-2 text-sm font-semibold">
              <span>Grand Total</span>
              <span className="font-mono tabular-nums">{bill.currency} {bill.grand_total}</span>
            </div>
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Audit Metadata</CardTitle>
          </CardHeader>
          <CardContent className="space-y-1.5 text-xs text-muted-foreground">
            <p>
              Creator membership: <span className="font-mono">{bill.creator_membership_id}</span>
            </p>
            {bill.posted_at ? (
              <p>
                Posted: <span className="font-mono">{bill.posted_at}</span> by{" "}
                <span className="font-mono">{bill.posted_by_membership_id}</span>
              </p>
            ) : null}
            {bill.match_override_at ? (
              <p>
                Override: <span className="font-mono">{bill.match_override_at}</span> by{" "}
                <span className="font-mono">{bill.match_override_by_membership_id}</span>
              </p>
            ) : null}
            {bill.voided_at ? (
              <p>
                Voided: <span className="font-mono">{bill.voided_at}</span> by{" "}
                <span className="font-mono">{bill.voided_by_membership_id}</span>
              </p>
            ) : null}
            {bill.notes ? <p className="text-foreground">Notes: {bill.notes}</p> : null}
          </CardContent>
        </Card>
      </div>

      <ConfirmDialog
        open={deleteOpen}
        onClose={() => setDeleteOpen(false)}
        onConfirm={() => void handleDelete()}
        title="Delete draft supplier bill?"
        description="Draft bills have no GL impact and can be safely deleted."
        confirmLabel="Delete draft"
        variant="danger"
        loading={deleteMutation.isPending}
      />

      <Modal
        open={postOpen}
        onClose={() => setPostOpen(false)}
        title="Post Supplier Bill"
        description="Posting assigns an immutable bill number, posts the GL journal atomically (Dr GRNI/Expense/ITC/PPV, Cr 2100 AP), and locks the document permanently. Segregation of duties may require a different member than the creator."
      >
        <form onSubmit={(e) => void handlePost(e)} className="space-y-4">
          <div className="space-y-1.5">
            <Label htmlFor="post-confirm">Type POST to confirm *</Label>
            <Input
              id="post-confirm"
              required
              value={postConfirmText}
              onChange={(e) => setPostConfirmText(e.target.value)}
              placeholder="POST"
              className="min-h-[44px] font-mono sm:min-h-0"
            />
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="post-override">Closed-period override reason (optional)</Label>
            <Input
              id="post-override"
              value={postOverrideReason}
              onChange={(e) => setPostOverrideReason(e.target.value)}
              placeholder="Only if soft-closed period override is permitted..."
              className="min-h-[44px] sm:min-h-0"
            />
          </div>
          <div className="flex justify-end gap-2 border-t border-border pt-4">
            <Button type="button" variant="outline" onClick={() => setPostOpen(false)}>
              Cancel
            </Button>
            <Button
              type="submit"
              disabled={postMutation.isPending || postConfirmText.trim().toUpperCase() !== "POST"}
              className="min-h-[44px] sm:min-h-0"
            >
              Confirm & Post
            </Button>
          </div>
        </form>
      </Modal>

      <Modal
        open={voidOpen}
        onClose={() => setVoidOpen(false)}
        title="Void Posted Supplier Bill"
        description="Voiding posts a reversal journal in the original fiscal period. Bills with active AP notes or already-billed RTS returns cannot be voided."
      >
        <form onSubmit={(e) => void handleVoid(e)} className="space-y-4">
          <div className="space-y-1.5">
            <Label htmlFor="void-date">Void Date *</Label>
            <Input
              id="void-date"
              type="date"
              required
              value={voidDate}
              onChange={(e) => setVoidDate(e.target.value)}
              className="min-h-[44px] sm:min-h-0"
            />
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="void-reason">Void Reason *</Label>
            <Input
              id="void-reason"
              required
              minLength={3}
              maxLength={500}
              value={voidReason}
              onChange={(e) => setVoidReason(e.target.value)}
              className="min-h-[44px] sm:min-h-0"
            />
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="void-override">Closed-period override reason (optional)</Label>
            <Input
              id="void-override"
              value={voidOverrideReason}
              onChange={(e) => setVoidOverrideReason(e.target.value)}
              className="min-h-[44px] sm:min-h-0"
            />
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="void-confirm">Type VOID to confirm *</Label>
            <Input
              id="void-confirm"
              required
              value={voidConfirmText}
              onChange={(e) => setVoidConfirmText(e.target.value)}
              placeholder="VOID"
              className="min-h-[44px] font-mono sm:min-h-0"
            />
          </div>
          <div className="flex justify-end gap-2 border-t border-border pt-4">
            <Button type="button" variant="outline" onClick={() => setVoidOpen(false)}>
              Cancel
            </Button>
            <Button
              type="submit"
              variant="danger"
              disabled={voidMutation.isPending || voidConfirmText.trim().toUpperCase() !== "VOID"}
              className="min-h-[44px] sm:min-h-0"
            >
              Confirm Void
            </Button>
          </div>
        </form>
      </Modal>
    </div>
  );
}
