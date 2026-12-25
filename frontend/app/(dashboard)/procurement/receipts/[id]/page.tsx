"use client";

import {
  ArrowLeft,
  CheckCircle2,
  FilePlus2,
  Pencil,
  RotateCcw,
  ShieldAlert,
  Trash2,
} from "lucide-react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";

import {
  AP_PERMS,
  ApBillStatusBadge,
  ApFeedback,
  RETURN_ATTRIBUTION_OPTIONS,
  type ReturnAttributionOption,
} from "@/components/finance/ap-helpers";
import { PageHeader } from "@/components/layout/page-header";
import {
  compareQty4,
  computeMaxReceivableQty,
  matchLineErrorBySku,
  PROCUREMENT_PERMS,
  ProcurementFeedback,
  ProcurementStatusBadge,
} from "@/components/procurement/procurement-helpers";
import { ProcurementRouteGuard } from "@/components/procurement/procurement-route-guard";
import {
  formatMoney,
  useIdempotencyIntent,
} from "@/components/sales/sales-helpers";
import { Badge } from "@/components/ui/badge";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { DataTable, type DataTableColumn } from "@/components/ui/data-table";
import { ErrorState } from "@/components/ui/error-state";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { ConfirmDialog, Modal } from "@/components/ui/modal";
import { Select } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { useApBills, useCreateApBillFromGrn } from "@/hooks/use-ap";
import { useAuth } from "@/hooks/use-auth";
import {
  useDeleteGoodsReceipt,
  useGoodsReceiptDetail,
  usePostGoodsReceipt,
  usePurchaseOrderDetail,
  useReverseGoodsReceipt,
  useUpdateGoodsReceipt,
} from "@/hooks/use-procurement";
import { toast } from "@/stores/toast-store";
import type { ApPriceMode } from "@/types/ap";
import type {
  GoodsReceiptDetailRead,
  GoodsReceiptLineRead,
} from "@/types/procurement";

function subtractQty4(a: string, b: string): string {
  const to4 = (raw: string): bigint => {
    const match = /^(\d+)(?:\.(\d+))?$/.exec(raw.trim());
    if (!match) return BigInt(0);
    const [, i = "0", f = ""] = match;
    return BigInt(i + (f + "0000").slice(0, 4));
  };
  const diff = to4(a) - to4(b);
  if (diff <= BigInt(0)) return "0.0000";
  const s = diff.toString().padStart(5, "0");
  return `${s.slice(0, -4)}.${s.slice(-4)}`;
}

export default function ProcurementReceiptDetailPage() {
  return (
    <ProcurementRouteGuard
      permission={PROCUREMENT_PERMS.RECEIPTS_READ}
      title="Procurement — Goods Receipt Detail"
    >
      <ReceiptDetailContent />
    </ProcurementRouteGuard>
  );
}

function ReceiptDetailContent() {
  const params = useParams<{ id: string }>();
  const router = useRouter();
  const grnId = typeof params?.id === "string" ? params.id : "";
  const { hasPermission } = useAuth();

  const canCreate = hasPermission(PROCUREMENT_PERMS.RECEIPTS_CREATE);
  const canPost = hasPermission(PROCUREMENT_PERMS.RECEIPTS_POST);
  const canReverse = hasPermission(PROCUREMENT_PERMS.RECEIPTS_REVERSE);
  const canReadOrders = hasPermission(PROCUREMENT_PERMS.ORDERS_READ);
  const canCreateBill = hasPermission(AP_PERMS.BILLS_CREATE);
  const canReadBills = hasPermission(AP_PERMS.BILLS_READ);
  const canCreateApNote = hasPermission(AP_PERMS.NOTES_CREATE);

  const grnQuery = useGoodsReceiptDetail(grnId, Boolean(grnId));
  const grn = grnQuery.data;

  const isDraft = grn?.status === "draft";
  const isPosted = grn?.status === "posted";

  const linkedBillsQuery = useApBills(
    { goods_receipt_id: grnId, limit: 50 },
    Boolean(grnId && isPosted && canReadBills)
  );
  const createBillFromGrnMutation = useCreateApBillFromGrn();
  const billDraftKey = useIdempotencyIntent();

  const poQuery = usePurchaseOrderDetail(
    grn?.purchase_order_id ?? "",
    Boolean(grn?.purchase_order_id && canReadOrders && isDraft)
  );
  const po = poQuery.data;

  const updateMutation = useUpdateGoodsReceipt(grnId);
  const deleteMutation = useDeleteGoodsReceipt();
  const postMutation = usePostGoodsReceipt(grnId);
  const reverseMutation = useReverseGoodsReceipt(grnId);

  const postKey = useIdempotencyIntent();
  const reverseKey = useIdempotencyIntent();

  const [actionError, setActionError] = useState<unknown>(null);

  // Draft edit state
  const [isEditingDraft, setIsEditingDraft] = useState(false);
  const [draftDate, setDraftDate] = useState("");
  const [draftRef, setDraftRef] = useState("");
  const [draftNotes, setDraftNotes] = useState("");
  const [draftQtyByPoLine, setDraftQtyByPoLine] = useState<Record<string, string>>({});

  // Confirmations
  const [confirmAction, setConfirmAction] = useState<"post" | "delete" | null>(null);

  // Return-to-Supplier modal
  const [rtsOpen, setRtsOpen] = useState(false);
  const [rtsReason, setRtsReason] = useState("");
  const [rtsQtyByGrnLine, setRtsQtyByGrnLine] = useState<Record<string, string>>({});
  const [rtsAttrByGrnLine, setRtsAttrByGrnLine] = useState<
    Record<string, ReturnAttributionOption>
  >({});

  // Create Supplier Bill Draft modal
  const [billModalOpen, setBillModalOpen] = useState(false);
  const [billError, setBillError] = useState<unknown>(null);
  const [billInvNo, setBillInvNo] = useState("");
  const [billInvDate, setBillInvDate] = useState(() => new Date().toISOString().slice(0, 10));
  const [billPostingDate, setBillPostingDate] = useState(() =>
    new Date().toISOString().slice(0, 10)
  );
  const [billDueDate, setBillDueDate] = useState(() => new Date().toISOString().slice(0, 10));
  const [billPriceMode, setBillPriceMode] = useState<ApPriceMode>("exclusive");
  const [billNotes, setBillNotes] = useState("");

  function resetDraftState(latest?: GoodsReceiptDetailRead) {
    setIsEditingDraft(false);
    setDraftDate(latest?.received_date ?? "");
    setDraftRef(latest?.supplier_delivery_ref ?? "");
    setDraftNotes(latest?.notes ?? "");
    const nextMap: Record<string, string> = {};
    for (const line of latest?.lines ?? []) {
      nextMap[line.po_line_id] = line.quantity_received;
    }
    setDraftQtyByPoLine(nextMap);
  }

  function startEditingDraft() {
    if (!grn) return;
    resetDraftState(grn);
    setActionError(null);
    setIsEditingDraft(true);
  }

  async function handleReloadAfterConflict() {
    setActionError(null);
    const refreshed = await grnQuery.refetch();
    resetDraftState(refreshed.data);
  }

  async function handleSaveDraft(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!grn) return;
    setActionError(null);

    const payloadLines = Object.entries(draftQtyByPoLine)
      .filter(([, qty]) => compareQty4(qty, "0") > 0)
      .map(([poLineId, qty]) => ({
        po_line_id: poLineId,
        quantity_received: qty.trim(),
      }));

    try {
      const updated = await updateMutation.mutateAsync({
        expected_version: grn.version,
        received_date: draftDate || grn.received_date,
        supplier_delivery_ref: draftRef.trim() || null,
        notes: draftNotes.trim() || null,
        lines: payloadLines,
      });
      resetDraftState(updated);
      toast({ title: `Updated ${updated.grn_number}.`, variant: "success" });
    } catch (err) {
      setActionError(err);
    }
  }

  async function handleConfirmedAction() {
    if (!grn || !confirmAction) return;
    setActionError(null);
    try {
      if (confirmAction === "post") {
        const posted = await postKey.runOnce((key) =>
          postMutation.mutateAsync({
            payload: { expected_version: grn.version },
            idempotencyKey: key,
          })
        );
        if (posted) {
          toast({
            title: `Posted ${posted.grn_number} into stock and updated WAC.`,
            variant: "success",
          });
        }
      } else {
        await deleteMutation.mutateAsync(grn.id);
        toast({ title: `Deleted draft ${grn.grn_number}.`, variant: "success" });
        router.push("/procurement/receipts");
      }
      setConfirmAction(null);
    } catch (err) {
      setConfirmAction(null);
      setActionError(err);
    }
  }

  function openRtsModal() {
    if (!grn) return;
    const init: Record<string, string> = {};
    const initAttr: Record<string, ReturnAttributionOption> = {};
    for (const line of grn.lines) {
      init[line.id] = "0.0000";
      initAttr[line.id] = "auto";
    }
    setRtsQtyByGrnLine(init);
    setRtsAttrByGrnLine(initAttr);
    setRtsReason("");
    setActionError(null);
    reverseKey.resetKey();
    setRtsOpen(true);
  }

  async function handleCreateBillFromGrn(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!grn) return;
    setBillError(null);
    try {
      const created = await billDraftKey.runOnce((key) =>
        createBillFromGrnMutation.mutateAsync({
          grnId: grn.id,
          payload: {
            supplier_invoice_number: billInvNo.trim(),
            supplier_invoice_date: billInvDate,
            posting_date: billPostingDate,
            due_date: billDueDate,
            price_mode: billPriceMode,
            notes: billNotes.trim() || null,
          },
          idempotencyKey: key,
        })
      );
      if (created) {
        setBillModalOpen(false);
        toast({ title: "Created draft supplier bill from GRN.", variant: "success" });
        router.push(`/finance/bills/${created.id}`);
      }
    } catch (err) {
      setBillError(err);
    }
  }

  async function handleRtsSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!grn) return;
    setActionError(null);

    const rtsLines = grn.lines
      .map((line) => ({
        grn_line_id: line.id,
        quantity_returned: (rtsQtyByGrnLine[line.id] ?? "0").trim(),
        return_attribution: rtsAttrByGrnLine[line.id] ?? "auto",
      }))
      .filter((line) => compareQty4(String(line.quantity_returned), "0") > 0);

    try {
      const reversed = await reverseKey.runOnce((key) =>
        reverseMutation.mutateAsync({
          payload: {
            expected_version: grn.version,
            reason: rtsReason.trim(),
            lines: rtsLines,
          },
          idempotencyKey: key,
        })
      );
      if (reversed) {
        const latestRev = reversed.reversals[reversed.reversals.length - 1];
        toast({
          title: latestRev
            ? `Recorded ${latestRev.reversal_number} against ${grn.grn_number}.`
            : `Recorded return to supplier against ${grn.grn_number}.`,
          variant: "success",
        });
        setRtsOpen(false);
      }
    } catch (err) {
      setActionError(err);
    }
  }

  if (grnQuery.isLoading) {
    return (
      <div className="space-y-4">
        <Skeleton className="h-10 w-64" />
        <Skeleton className="h-48 w-full" />
      </div>
    );
  }

  if (grnQuery.isError || !grn) {
    return (
      <ErrorState
        title="Goods receipt not found"
        message={
          grnQuery.error instanceof Error
            ? grnQuery.error.message
            : "This goods receipt could not be loaded."
        }
        onRetry={() => void grnQuery.refetch()}
      />
    );
  }

  const returnableAvailable = grn.lines.some(
    (line) => compareQty4(subtractQty4(line.quantity_received, line.returned_qty), "0") > 0
  );

  const lineColumns: DataTableColumn<GoodsReceiptLineRead>[] = [
    {
      key: "line_number",
      header: "#",
      cell: (row) => <span className="tabular-nums">{row.line_number}</span>,
    },
    {
      key: "product",
      header: "Product",
      cell: (row) => (
        <div className="min-w-0">
          <p className="font-mono text-xs font-medium text-foreground">{row.sku}</p>
          <p className="text-xs text-muted-foreground">
            {row.product_name} ({row.unit_of_measure})
          </p>
        </div>
      ),
    },
    {
      key: "quantity_received",
      header: "Received Qty",
      align: "right",
      cell: (row) => (
        <span className="font-medium tabular-nums">{row.quantity_received}</span>
      ),
    },
    {
      key: "returned_qty",
      header: "Returned Qty",
      align: "right",
      cell: (row) => <span className="tabular-nums">{row.returned_qty}</span>,
    },
    {
      key: "remaining_returnable",
      header: "Returnable",
      align: "right",
      cell: (row) => (
        <span className="text-xs text-muted-foreground tabular-nums">
          {subtractQty4(row.quantity_received, row.returned_qty)}
        </span>
      ),
    },
    {
      key: "unit_cost",
      header: "Unit Cost",
      align: "right",
      cell: (row) => (
        <span className="tabular-nums">{formatMoney(row.unit_cost, row.currency)}</span>
      ),
    },
    ...(canReadBills && isPosted
      ? ([
          {
            key: "ap_grni",
            header: "GRNI / Billing",
            align: "right",
            cell: (row: GoodsReceiptLineRead) => {
              if (row.ap_summary_status !== "available") {
                const label =
                  row.ap_summary_status === "restricted"
                    ? "Restricted"
                    : row.ap_summary_status === "historical_mismatch"
                      ? "Historical mismatch"
                      : row.ap_summary_status === "not_posted"
                        ? "Not posted"
                        : "Unavailable";
                return (
                  <div className="text-right text-[11px] text-muted-foreground">
                    <Badge
                      variant={
                        row.ap_summary_status === "historical_mismatch"
                          ? "danger"
                          : "secondary"
                      }
                    >
                      {label}
                    </Badge>
                    {row.ap_summary_message ? (
                      <p className="mt-0.5 max-w-[180px] text-wrap">
                        {row.ap_summary_message}
                      </p>
                    ) : null}
                  </div>
                );
              }
              return (
                <div className="space-y-0.5 text-right font-mono text-[11px] tabular-nums">
                  <div>
                    <Badge variant="outline">{row.grni_pool_kind ?? "—"}</Badge>
                  </div>
                  <div className="text-muted-foreground">
                    GRNI: {row.grni_credit_amount ?? "—"}
                  </div>
                  <div>Billed: {row.billed_qty ?? "—"}</div>
                  <div className="font-semibold text-foreground">
                    Rem: {row.remaining_billable_qty ?? "—"}
                  </div>
                  {row.pending_credit_qty &&
                  compareQty4(row.pending_credit_qty, "0") > 0 ? (
                    <div className="text-warning">
                      Pend. Credit: {row.pending_credit_qty}
                    </div>
                  ) : null}
                </div>
              );
            },
          },
        ] as DataTableColumn<GoodsReceiptLineRead>[])
      : []),
  ];

  const transitionBusy =
    postMutation.isPending || deleteMutation.isPending || reverseMutation.isPending;

  return (
    <div className="min-w-0 space-y-6">
      <PageHeader
        breadcrumbs={
          <Breadcrumbs
            items={[
              { label: "Overview", href: "/dashboard" },
              { label: "Goods Receipts", href: "/procurement/receipts" },
              { label: grn.grn_number },
            ]}
          />
        }
        title={grn.grn_number}
        description={`PO ${grn.po_number} · ${grn.supplier_code} (${grn.supplier_name}) → ${grn.warehouse_code} (${grn.warehouse_name}) · v${grn.version}`}
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <Button type="button" variant="outline" asChild>
              <Link href="/procurement/receipts">
                <ArrowLeft className="h-4 w-4" aria-hidden="true" />
                <span>Back</span>
              </Link>
            </Button>

            {isDraft && canCreate && !isEditingDraft ? (
              <Button type="button" variant="outline" onClick={startEditingDraft}>
                <Pencil className="h-4 w-4" aria-hidden="true" />
                <span>Edit draft</span>
              </Button>
            ) : null}

            {isDraft && canPost && !isEditingDraft ? (
              <Button
                type="button"
                disabled={transitionBusy}
                onClick={() => {
                  postKey.resetKey();
                  setConfirmAction("post");
                }}
              >
                <CheckCircle2 className="h-4 w-4" aria-hidden="true" />
                <span>Post Receipt</span>
              </Button>
            ) : null}

            {isDraft && canCreate && !isEditingDraft ? (
              <Button
                type="button"
                variant="danger"
                disabled={transitionBusy}
                onClick={() => setConfirmAction("delete")}
              >
                <Trash2 className="h-4 w-4" aria-hidden="true" />
                <span>Delete</span>
              </Button>
            ) : null}

            {isPosted && canCreateBill ? (
              <Button
                type="button"
                disabled={transitionBusy}
                className="min-h-[44px] sm:min-h-0"
                onClick={() => {
                  billDraftKey.resetKey();
                  setBillError(null);
                  setBillInvNo("");
                  setBillModalOpen(true);
                }}
              >
                <FilePlus2 className="h-4 w-4" aria-hidden="true" />
                <span>Create Bill Draft</span>
              </Button>
            ) : null}

            {isPosted && canReverse && returnableAvailable ? (
              <Button
                type="button"
                variant="outline"
                disabled={transitionBusy}
                onClick={openRtsModal}
              >
                <RotateCcw className="h-4 w-4" aria-hidden="true" />
                <span>Return to Supplier</span>
              </Button>
            ) : null}
          </div>
        }
      />

      {isPosted ? (
        <div
          role="note"
          className="flex items-start gap-2.5 rounded-lg border border-border bg-surface-subtle px-4 py-2.5 text-xs text-muted-foreground"
        >
          <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
          <p>
            <strong>Immutable posted receipt:</strong> Posted GRNs cannot be edited or deleted. Use{" "}
            <strong>Return to Supplier</strong> to record outbound RTS adjustments.
          </p>
        </div>
      ) : null}

      <ProcurementFeedback
        error={actionError}
        onReload={() => void handleReloadAfterConflict()}
      />

      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <Card>
          <CardHeader className="pb-2">
            <CardDescription>Status</CardDescription>
            <CardTitle>
              <ProcurementStatusBadge status={grn.status} />
            </CardTitle>
          </CardHeader>
        </Card>
        <Card>
          <CardHeader className="pb-2">
            <CardDescription>Purchase Order</CardDescription>
            <CardTitle className="text-base">
              <Link
                href={`/procurement/orders/${grn.purchase_order_id}`}
                className="font-mono text-primary hover:underline"
              >
                {grn.po_number}
              </Link>
            </CardTitle>
          </CardHeader>
        </Card>
        <Card>
          <CardHeader className="pb-2">
            <CardDescription>Received Date / Ref</CardDescription>
            <CardTitle className="text-sm font-medium">
              {grn.received_date}
              {grn.supplier_delivery_ref ? ` · ${grn.supplier_delivery_ref}` : ""}
            </CardTitle>
          </CardHeader>
        </Card>
        <Card>
          <CardHeader className="pb-2">
            <CardDescription>Receiver / Posted By</CardDescription>
            <CardTitle className="text-sm font-medium">
              {grn.receiver_name}
              {grn.poster_name ? ` · Posted: ${grn.poster_name}` : ""}
            </CardTitle>
          </CardHeader>
        </Card>
      </div>

      {grn.notes ? (
        <Card>
          <CardContent className="pt-5 text-sm">
            <p className="text-xs text-muted-foreground">Notes</p>
            <p className="text-foreground">{grn.notes}</p>
          </CardContent>
        </Card>
      ) : null}

      {isEditingDraft ? (
        <Card>
          <CardHeader>
            <CardTitle>Edit Draft Goods Receipt</CardTitle>
            <CardDescription>
              Saves with expected_version={grn.version}. Service PO lines are non-receivable.
            </CardDescription>
          </CardHeader>
          <CardContent>
            <form onSubmit={(event) => void handleSaveDraft(event)} className="space-y-4">
              <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
                <div className="space-y-1.5">
                  <Label htmlFor="edit-grn-date">Received Date *</Label>
                  <Input
                    id="edit-grn-date"
                    type="date"
                    value={draftDate}
                    onChange={(e) => setDraftDate(e.target.value)}
                    required
                  />
                </div>
                <div className="space-y-1.5">
                  <Label htmlFor="edit-grn-ref">Delivery Ref</Label>
                  <Input
                    id="edit-grn-ref"
                    value={draftRef}
                    onChange={(e) => setDraftRef(e.target.value)}
                    maxLength={100}
                  />
                </div>
                <div className="space-y-1.5">
                  <Label htmlFor="edit-grn-notes">Notes</Label>
                  <Input
                    id="edit-grn-notes"
                    value={draftNotes}
                    onChange={(e) => setDraftNotes(e.target.value)}
                    maxLength={2000}
                  />
                </div>
              </div>

              <div className="space-y-2">
                <Label>Line Quantities</Label>
                {(po ? po.lines : grn.lines.map((gl) => ({
                  id: gl.po_line_id,
                  sku: gl.sku,
                  product_name: gl.product_name,
                  product_type: "good",
                  quantity: gl.quantity_received,
                  received_qty: "0.0000",
                  over_receipt_tolerance_pct: "0.00",
                }))).map((line) => {
                  const isService = line.product_type === "service";
                  const maxRec = computeMaxReceivableQty(
                    line.quantity,
                    line.over_receipt_tolerance_pct
                  );
                  const qtyInput = draftQtyByPoLine[line.id] ?? "0.0000";
                  const serverLineError = matchLineErrorBySku(actionError, line.sku);
                  return (
                    <div
                      key={line.id}
                      className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-border bg-surface-subtle p-3"
                    >
                      <div className="min-w-0 flex-1 space-y-1">
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="font-mono text-xs font-medium text-foreground">
                            {line.sku}
                          </span>
                          <span className="text-sm font-medium text-foreground">
                            {line.product_name}
                          </span>
                          {isService ? (
                            <Badge variant="secondary">Service — Not receivable</Badge>
                          ) : null}
                        </div>
                        {!isService && po ? (
                          <p className="text-xs text-muted-foreground tabular-nums">
                            Ordered: {line.quantity} · Already received: {line.received_qty} ·
                            Max allowed: {maxRec}
                          </p>
                        ) : null}
                        {serverLineError ? (
                          <p role="alert" className="text-xs font-medium text-destructive">
                            {serverLineError}
                          </p>
                        ) : null}
                      </div>

                      {!isService ? (
                        <div className="w-full sm:w-36">
                          <Label htmlFor={`edit-grn-qty-${line.id}`} className="sr-only">
                            Quantity received for {line.sku}
                          </Label>
                          <Input
                            id={`edit-grn-qty-${line.id}`}
                            type="number"
                            step="0.0001"
                            min="0"
                            value={qtyInput}
                            onChange={(e) =>
                              setDraftQtyByPoLine((prev) => ({
                                ...prev,
                                [line.id]: e.target.value,
                              }))
                            }
                            aria-invalid={Boolean(serverLineError)}
                          />
                        </div>
                      ) : null}
                    </div>
                  );
                })}
              </div>

              <div className="flex flex-wrap justify-end gap-2">
                <Button
                  type="button"
                  variant="outline"
                  onClick={() => resetDraftState(grn)}
                >
                  Cancel edit
                </Button>
                <Button type="submit" disabled={updateMutation.isPending}>
                  Save draft
                </Button>
              </div>
            </form>
          </CardContent>
        </Card>
      ) : (
        <DataTable
          ariaLabel="Goods receipt lines"
          columns={lineColumns}
          rows={grn.lines}
          rowKey={(row) => row.id}
          minWidthClassName="min-w-[680px]"
        />
      )}

      {isPosted && canReadBills ? (
        <Card>
          <CardHeader>
            <CardTitle>Linked Supplier Bills</CardTitle>
            <CardDescription>
              Draft, posted, and void AP bills linked to {grn.grn_number}.
            </CardDescription>
          </CardHeader>
          <CardContent>
            {linkedBillsQuery.isLoading ? (
              <Skeleton className="h-16 w-full" />
            ) : linkedBillsQuery.isError ? (
              <p className="text-xs text-danger">Could not load linked supplier bills.</p>
            ) : (linkedBillsQuery.data?.items ?? []).length === 0 ? (
              <p className="text-xs text-muted-foreground">
                No supplier bills linked to this goods receipt yet.
              </p>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead>
                    <tr className="border-b border-border text-muted-foreground">
                      <th className="py-1.5 pr-3">Bill #</th>
                      <th className="py-1.5 pr-3">Supplier Invoice #</th>
                      <th className="py-1.5 pr-3">Status</th>
                      <th className="py-1.5 pr-3">Posting Date</th>
                      <th className="py-1.5 text-right">Total</th>
                    </tr>
                  </thead>
                  <tbody>
                    {(linkedBillsQuery.data?.items ?? []).map((b) => (
                      <tr key={b.id} className="border-b border-border/50 last:border-0">
                        <td className="py-2 pr-3 font-mono">
                          <Link
                            href={`/finance/bills/${b.id}`}
                            className="font-medium text-primary hover:underline"
                          >
                            {b.bill_number ?? "DRAFT"}
                          </Link>
                        </td>
                        <td className="py-2 pr-3 font-mono">{b.supplier_invoice_number}</td>
                        <td className="py-2 pr-3">
                          <ApBillStatusBadge status={b.status} />
                        </td>
                        <td className="py-2 pr-3 font-mono tabular-nums">{b.posting_date}</td>
                        <td className="py-2 text-right font-mono tabular-nums">
                          {b.currency} {b.grand_total}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </CardContent>
        </Card>
      ) : null}

      {grn.reversals.length > 0 ? (
        <Card>
          <CardHeader>
            <CardTitle>Returns to Supplier ({grn.reversals.length})</CardTitle>
            <CardDescription>
              Immutable outbound reversal documents preserving commercial cost vs inventory valuation cost.
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-4">
            {grn.reversals.map((rev) => (
              <div
                key={rev.id}
                className="space-y-3 rounded-lg border border-border bg-surface-subtle p-4"
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <p className="font-mono text-sm font-semibold text-foreground">
                      {rev.reversal_number}
                    </p>
                    <p className="text-xs text-muted-foreground">
                      By {rev.actor_name} · {rev.posted_at} · Reason: {rev.reason}
                    </p>
                  </div>
                </div>

                <div className="overflow-x-auto">
                  <table className="w-full text-left text-xs">
                    <thead>
                      <tr className="border-b border-border text-muted-foreground">
                        <th className="py-1.5 pr-3">SKU</th>
                        <th className="py-1.5 pr-3">Product</th>
                        <th className="py-1.5 pr-3 text-right">Returned Qty</th>
                        <th className="py-1.5 pr-3 text-right">Commercial Cost</th>
                        <th className="py-1.5 pr-3 text-right">Valuation Cost</th>
                        <th className="py-1.5 text-right">GRNI / Settlement</th>
                      </tr>
                    </thead>
                    <tbody>
                      {rev.lines.map((rl) => {
                        const firstPostedBill = (linkedBillsQuery.data?.items ?? []).find(
                          (b) => b.status === "posted"
                        );
                        const hasPendingCredit =
                          rl.ap_summary_status === "available" &&
                          rl.pending_credit_qty !== null &&
                          compareQty4(rl.pending_credit_qty, "0") > 0;
                        return (
                          <tr key={rl.id} className="border-b border-border/50 last:border-0">
                            <td className="py-2 pr-3 font-mono font-medium text-foreground">
                              {rl.sku}
                            </td>
                            <td className="py-2 pr-3 text-foreground">{rl.product_name}</td>
                            <td className="py-2 pr-3 text-right font-medium tabular-nums">
                              {rl.quantity_returned}
                            </td>
                            <td className="py-2 pr-3 text-right tabular-nums">
                              {formatMoney(rl.commercial_unit_cost, rl.currency)}
                            </td>
                            <td className="py-2 pr-3 text-right tabular-nums">
                              {rl.valuation_unit_cost && rl.valuation_currency
                                ? formatMoney(rl.valuation_unit_cost, rl.valuation_currency)
                                : "—"}
                            </td>
                            <td className="py-2 text-right font-mono text-[11px] tabular-nums">
                              {rl.ap_summary_status !== "available" ? (
                                <Badge
                                  variant={
                                    rl.ap_summary_status === "historical_missing_metadata"
                                      ? "warning"
                                      : "secondary"
                                  }
                                >
                                  {rl.ap_summary_status === "restricted"
                                    ? "Restricted"
                                    : "Missing metadata"}
                                </Badge>
                              ) : (
                                <div className="space-y-0.5">
                                  <div>
                                    Attr: <span className="font-semibold">{rl.return_attribution ?? "—"}</span>
                                  </div>
                                  <div className="text-muted-foreground">
                                    GRNI: {rl.grni_qty_reversed ?? "—"} · Legacy:{" "}
                                    {rl.legacy_qty_reversed ?? "—"}
                                  </div>
                                  <div className="text-muted-foreground">
                                    Billed ret: {rl.billed_qty_returned ?? "—"} · Settled:{" "}
                                    {rl.settled_credit_qty ?? "—"}
                                  </div>
                                  {hasPendingCredit ? (
                                    <div className="space-y-1">
                                      <span className="font-semibold text-warning">
                                        Pending credit: {rl.pending_credit_qty}
                                      </span>
                                      {canCreateApNote && firstPostedBill ? (
                                        <div>
                                          <Link
                                            href={`/finance/ap-notes/new?bill_id=${firstPostedBill.id}&grn_id=${grn.id}&grn_reversal_line_id=${rl.id}`}
                                            className="text-primary hover:underline"
                                          >
                                            Settle via AP Debit Note
                                          </Link>
                                        </div>
                                      ) : null}
                                    </div>
                                  ) : null}
                                </div>
                              )}
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              </div>
            ))}
          </CardContent>
        </Card>
      ) : null}

      <ConfirmDialog
        open={Boolean(confirmAction)}
        onClose={() => setConfirmAction(null)}
        onConfirm={() => void handleConfirmedAction()}
        title={
          confirmAction === "post"
            ? "Post goods receipt?"
            : "Delete draft goods receipt?"
        }
        description={
          confirmAction === "post"
            ? `Posting ${grn.grn_number} writes inbound stock ledger movements, updates weighted-average costs, and locks this receipt permanently.`
            : `Delete draft receipt ${grn.grn_number}?`
        }
        confirmLabel={confirmAction === "post" ? "Post Receipt" : "Delete draft"}
        variant={confirmAction === "delete" ? "danger" : "primary"}
        loading={transitionBusy}
      />

      <Modal
        open={rtsOpen}
        onClose={() => setRtsOpen(false)}
        title={`Return to Supplier — ${grn.grn_number}`}
        description="Creates an immutable RTS document and writes outbound inventory reversals."
        className="max-w-2xl"
      >
        <form onSubmit={(event) => void handleRtsSubmit(event)} className="space-y-4">
          <ProcurementFeedback error={actionError} />

          <div className="space-y-1.5">
            <Label htmlFor="rts-reason">Return Reason *</Label>
            <Input
              id="rts-reason"
              value={rtsReason}
              onChange={(e) => setRtsReason(e.target.value)}
              maxLength={1000}
              required
              placeholder="Damaged packaging on arrival..."
            />
          </div>

          <div className="max-h-[50vh] space-y-2 overflow-y-auto pr-1">
            {grn.lines.map((line) => {
              const returnable = subtractQty4(line.quantity_received, line.returned_qty);
              if (compareQty4(returnable, "0") <= 0) return null;
              const serverLineError = matchLineErrorBySku(actionError, line.sku);
              return (
                <div
                  key={line.id}
                  className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-border bg-surface-subtle p-3"
                >
                  <div className="min-w-0 flex-1 space-y-1">
                    <p className="font-mono text-xs font-medium text-foreground">
                      {line.sku} — {line.product_name}
                    </p>
                    <p className="text-xs text-muted-foreground tabular-nums">
                      Received: {line.quantity_received} · Already returned: {line.returned_qty} ·
                      Max returnable: {returnable}
                    </p>
                    {serverLineError ? (
                      <p role="alert" className="text-xs font-medium text-destructive">
                        {serverLineError}
                      </p>
                    ) : null}
                  </div>
                  <div className="w-full space-y-2 sm:w-56">
                    <div>
                      <Label htmlFor={`rts-qty-${line.id}`} className="sr-only">
                        Return quantity for {line.sku}
                      </Label>
                      <Input
                        id={`rts-qty-${line.id}`}
                        type="number"
                        step="0.0001"
                        min="0"
                        value={rtsQtyByGrnLine[line.id] ?? "0.0000"}
                        onChange={(e) =>
                          setRtsQtyByGrnLine((prev) => ({
                            ...prev,
                            [line.id]: e.target.value,
                          }))
                        }
                        aria-invalid={Boolean(serverLineError)}
                        className="min-h-[44px] sm:min-h-0"
                      />
                    </div>
                    <div>
                      <Label htmlFor={`rts-attr-${line.id}`} className="text-[11px]">
                        Return Attribution
                      </Label>
                      <Select
                        id={`rts-attr-${line.id}`}
                        value={rtsAttrByGrnLine[line.id] ?? "auto"}
                        onChange={(e) =>
                          setRtsAttrByGrnLine((prev) => ({
                            ...prev,
                            [line.id]: e.target.value as ReturnAttributionOption,
                          }))
                        }
                        className="min-h-[44px] text-xs sm:min-h-0"
                      >
                        {RETURN_ATTRIBUTION_OPTIONS.map((opt) => (
                          <option key={opt.value} value={opt.value}>
                            {opt.label}
                          </option>
                        ))}
                      </Select>
                      <p className="mt-0.5 text-[10px] text-muted-foreground">
                        {
                          RETURN_ATTRIBUTION_OPTIONS.find(
                            (o) => o.value === (rtsAttrByGrnLine[line.id] ?? "auto")
                          )?.hint
                        }
                      </p>
                    </div>
                  </div>
                </div>
              );
            })}
          </div>

          <div className="flex flex-wrap justify-end gap-2 border-t border-border pt-4">
            <Button type="button" variant="outline" onClick={() => setRtsOpen(false)}>
              Cancel
            </Button>
            <Button type="submit" variant="danger" disabled={reverseMutation.isPending}>
              Confirm Return to Supplier
            </Button>
          </div>
        </form>
      </Modal>

      <Modal
        open={billModalOpen}
        onClose={() => setBillModalOpen(false)}
        title={`Create Supplier Bill Draft — ${grn.grn_number}`}
        description="Creates a draft PO/GRN supplier bill from the remaining billable quantities on this posted goods receipt."
      >
        <form onSubmit={(event) => void handleCreateBillFromGrn(event)} className="space-y-4">
          <ApFeedback error={billError} fallback="Could not create supplier bill draft." />
          <div className="grid gap-3 sm:grid-cols-2">
            <div className="space-y-1.5 sm:col-span-2">
              <Label htmlFor="grn-bill-inv-no">Supplier Invoice # *</Label>
              <Input
                id="grn-bill-inv-no"
                required
                maxLength={100}
                value={billInvNo}
                onChange={(e) => setBillInvNo(e.target.value)}
                placeholder="e.g. SUP/2026/042"
                className="min-h-[44px] font-mono sm:min-h-0"
              />
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="grn-bill-inv-date">Supplier Invoice Date *</Label>
              <Input
                id="grn-bill-inv-date"
                type="date"
                required
                value={billInvDate}
                onChange={(e) => setBillInvDate(e.target.value)}
                className="min-h-[44px] sm:min-h-0"
              />
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="grn-bill-post-date">GL Posting Date *</Label>
              <Input
                id="grn-bill-post-date"
                type="date"
                required
                value={billPostingDate}
                onChange={(e) => setBillPostingDate(e.target.value)}
                className="min-h-[44px] sm:min-h-0"
              />
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="grn-bill-due-date">Due Date *</Label>
              <Input
                id="grn-bill-due-date"
                type="date"
                required
                value={billDueDate}
                onChange={(e) => setBillDueDate(e.target.value)}
                className="min-h-[44px] sm:min-h-0"
              />
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="grn-bill-price-mode">Price Mode</Label>
              <Select
                id="grn-bill-price-mode"
                value={billPriceMode}
                onChange={(e) => setBillPriceMode(e.target.value as ApPriceMode)}
                className="min-h-[44px] sm:min-h-0"
              >
                <option value="exclusive">Tax Exclusive</option>
                <option value="inclusive">Tax Inclusive</option>
              </Select>
            </div>
            <div className="space-y-1.5 sm:col-span-2">
              <Label htmlFor="grn-bill-notes">Notes</Label>
              <Input
                id="grn-bill-notes"
                maxLength={2000}
                value={billNotes}
                onChange={(e) => setBillNotes(e.target.value)}
                className="min-h-[44px] sm:min-h-0"
              />
            </div>
          </div>
          <div className="flex justify-end gap-2 border-t border-border pt-4">
            <Button type="button" variant="outline" onClick={() => setBillModalOpen(false)}>
              Cancel
            </Button>
            <Button
              type="submit"
              disabled={createBillFromGrnMutation.isPending}
              className="min-h-[44px] sm:min-h-0"
            >
              Create Draft Bill
            </Button>
          </div>
        </form>
      </Modal>
    </div>
  );
}
