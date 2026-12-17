"use client";

import {
  ArrowLeft,
  CheckCircle2,
  Pencil,
  RotateCcw,
  ShieldAlert,
  Trash2,
} from "lucide-react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";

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
import { Skeleton } from "@/components/ui/skeleton";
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

  const grnQuery = useGoodsReceiptDetail(grnId, Boolean(grnId));
  const grn = grnQuery.data;

  const isDraft = grn?.status === "draft";
  const isPosted = grn?.status === "posted";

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
    for (const line of grn.lines) {
      init[line.id] = "0.0000";
    }
    setRtsQtyByGrnLine(init);
    setRtsReason("");
    setActionError(null);
    reverseKey.resetKey();
    setRtsOpen(true);
  }

  async function handleRtsSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!grn) return;
    setActionError(null);

    const rtsLines = grn.lines
      .map((line) => ({
        grn_line_id: line.id,
        quantity_returned: (rtsQtyByGrnLine[line.id] ?? "0").trim(),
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
                        <th className="py-1.5 text-right">Valuation Cost</th>
                      </tr>
                    </thead>
                    <tbody>
                      {rev.lines.map((rl) => (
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
                          <td className="py-2 text-right tabular-nums">
                            {rl.valuation_unit_cost && rl.valuation_currency
                              ? formatMoney(rl.valuation_unit_cost, rl.valuation_currency)
                              : "—"}
                          </td>
                        </tr>
                      ))}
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
                  <div className="w-full sm:w-36">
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
                    />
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
    </div>
  );
}
