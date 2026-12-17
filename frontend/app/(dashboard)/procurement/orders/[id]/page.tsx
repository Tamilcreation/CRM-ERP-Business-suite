"use client";

import {
  ArrowLeft,
  CheckCircle2,
  Lock,
  PackageCheck,
  Pencil,
  Plus,
  Send,
  Trash2,
  XCircle,
} from "lucide-react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";

import { PageHeader } from "@/components/layout/page-header";
import {
  computeMaxReceivableQty,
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
import { useAuth } from "@/hooks/use-auth";
import { useWarehouses } from "@/hooks/use-inventory";
import {
  useApprovePurchaseOrder,
  useCancelPurchaseOrder,
  useClosePurchaseOrder,
  useDeletePurchaseOrder,
  usePurchaseOrderDetail,
  useSendPurchaseOrder,
  useSuppliers,
  useUpdatePurchaseOrder,
} from "@/hooks/use-procurement";
import { useProducts } from "@/hooks/use-sales";
import { toast } from "@/stores/toast-store";
import type {
  PurchaseOrderDetailRead,
  PurchaseOrderLineInput,
  PurchaseOrderLineRead,
} from "@/types/procurement";

export default function ProcurementOrderDetailPage() {
  return (
    <ProcurementRouteGuard
      permission={PROCUREMENT_PERMS.ORDERS_READ}
      title="Procurement — Purchase Order Detail"
    >
      <OrderDetailContent />
    </ProcurementRouteGuard>
  );
}

function OrderDetailContent() {
  const params = useParams<{ id: string }>();
  const router = useRouter();
  const poId = typeof params?.id === "string" ? params.id : "";
  const { context, hasPermission } = useAuth();

  const canUpdate = hasPermission(PROCUREMENT_PERMS.ORDERS_UPDATE);
  const canApprove = hasPermission(PROCUREMENT_PERMS.ORDERS_APPROVE);
  const canSend = hasPermission(PROCUREMENT_PERMS.ORDERS_SEND);
  const canCancel = hasPermission(PROCUREMENT_PERMS.ORDERS_CANCEL);
  const canClose = hasPermission(PROCUREMENT_PERMS.ORDERS_CLOSE);
  const canCreateReceipt = hasPermission(PROCUREMENT_PERMS.RECEIPTS_CREATE);
  const canReadSuppliers = hasPermission(PROCUREMENT_PERMS.SUPPLIERS_READ);
  const canReadWarehouses = hasPermission("inventory:warehouses:read");
  const canReadProducts = hasPermission("sales:products:read");

  const poQuery = usePurchaseOrderDetail(poId, Boolean(poId));
  const po = poQuery.data;

  const isDraft = po?.status === "draft";
  const isApproved = po?.status === "approved";
  const isSent = po?.status === "sent";
  const isPartiallyReceived = po?.status === "partially_received";
  const isReceived = po?.status === "received";

  const suppliersQuery = useSuppliers(
    { is_active: true, limit: 100 },
    canUpdate && canReadSuppliers && isDraft
  );
  const warehousesQuery = useWarehouses(
    { is_active: true, limit: 100 },
    canUpdate && canReadWarehouses && isDraft
  );
  const productsQuery = useProducts(
    { is_active: true, limit: 100 },
    canUpdate && canReadProducts && isDraft
  );

  const updateMutation = useUpdatePurchaseOrder(poId);
  const deleteMutation = useDeletePurchaseOrder();
  const approveMutation = useApprovePurchaseOrder(poId);
  const sendMutation = useSendPurchaseOrder(poId);
  const cancelMutation = useCancelPurchaseOrder(poId);
  const closeMutation = useClosePurchaseOrder(poId);

  const approveKey = useIdempotencyIntent();
  const sendKey = useIdempotencyIntent();
  const cancelKey = useIdempotencyIntent();
  const closeKey = useIdempotencyIntent();

  const [actionError, setActionError] = useState<unknown>(null);

  // Draft editing state
  const [isEditingDraft, setIsEditingDraft] = useState(false);
  const [draftSupplierId, setDraftSupplierId] = useState("");
  const [draftWarehouseId, setDraftWarehouseId] = useState("");
  const [draftCurrency, setDraftCurrency] = useState("USD");
  const [draftTermsDays, setDraftTermsDays] = useState("30");
  const [draftDeliveryDate, setDraftDeliveryDate] = useState("");
  const [draftNotes, setDraftNotes] = useState("");
  const [draftLines, setDraftLines] = useState<PurchaseOrderLineInput[]>([]);

  // Confirmation & reason dialogs
  const [confirmAction, setConfirmAction] = useState<
    "approve" | "send" | "delete" | null
  >(null);
  const [reasonAction, setReasonAction] = useState<"cancel" | "close" | null>(
    null
  );
  const [reasonText, setReasonText] = useState("");

  function resetDraftState(latest?: PurchaseOrderDetailRead) {
    setIsEditingDraft(false);
    setDraftSupplierId(latest?.supplier_id ?? "");
    setDraftWarehouseId(latest?.warehouse_id ?? "");
    setDraftCurrency(latest?.currency ?? "USD");
    setDraftTermsDays(String(latest?.payment_terms_days ?? 30));
    setDraftDeliveryDate(latest?.expected_delivery_date ?? "");
    setDraftNotes(latest?.notes ?? "");
    setDraftLines(
      latest?.lines.map((line) => ({
        product_id: line.product_id,
        quantity: line.quantity,
        unit_cost: line.unit_cost,
        discount_pct: line.discount_pct,
        over_receipt_tolerance_pct: line.over_receipt_tolerance_pct,
      })) ?? []
    );
  }

  function startEditingDraft() {
    if (!po) return;
    resetDraftState(po);
    setActionError(null);
    setIsEditingDraft(true);
  }

  async function handleReloadAfterConflict() {
    setActionError(null);
    const refreshed = await poQuery.refetch();
    resetDraftState(refreshed.data);
  }

  async function handleSaveDraft(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!po) return;
    setActionError(null);
    const parsedTerms = Number.parseInt(draftTermsDays, 10);
    try {
      const updated = await updateMutation.mutateAsync({
        expected_version: po.version,
        supplier_id: draftSupplierId || po.supplier_id,
        warehouse_id: draftWarehouseId || po.warehouse_id,
        currency: draftCurrency.trim().toUpperCase() || po.currency,
        payment_terms_days: Number.isNaN(parsedTerms)
          ? po.payment_terms_days
          : parsedTerms,
        expected_delivery_date: draftDeliveryDate || null,
        notes: draftNotes.trim() || null,
        lines: draftLines.map((line) => ({
          product_id: line.product_id,
          quantity: line.quantity,
          unit_cost: line.unit_cost,
          discount_pct: line.discount_pct ?? "0",
          over_receipt_tolerance_pct:
            line.over_receipt_tolerance_pct !== null &&
            line.over_receipt_tolerance_pct !== undefined &&
            String(line.over_receipt_tolerance_pct).trim() !== ""
              ? line.over_receipt_tolerance_pct
              : null,
        })),
      });
      resetDraftState(updated);
      toast({ title: `Updated ${updated.po_number}.`, variant: "success" });
    } catch (err) {
      setActionError(err);
    }
  }

  async function handleConfirmedAction() {
    if (!po || !confirmAction) return;
    setActionError(null);
    try {
      if (confirmAction === "approve") {
        const updated = await approveKey.runOnce((key) =>
          approveMutation.mutateAsync({
            payload: { expected_version: po.version },
            idempotencyKey: key,
          })
        );
        if (updated) {
          toast({ title: `Approved ${updated.po_number}.`, variant: "success" });
        }
      } else if (confirmAction === "send") {
        const updated = await sendKey.runOnce((key) =>
          sendMutation.mutateAsync({
            payload: { expected_version: po.version },
            idempotencyKey: key,
          })
        );
        if (updated) {
          toast({ title: `Sent ${updated.po_number} to supplier.`, variant: "success" });
        }
      } else if (confirmAction === "delete") {
        await deleteMutation.mutateAsync(po.id);
        toast({ title: `Deleted ${po.po_number}.`, variant: "success" });
        router.push("/procurement/orders");
      }
      setConfirmAction(null);
    } catch (err) {
      setConfirmAction(null);
      setActionError(err);
    }
  }

  async function handleReasonSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!po || !reasonAction) return;
    setActionError(null);
    try {
      if (reasonAction === "cancel") {
        const updated = await cancelKey.runOnce((key) =>
          cancelMutation.mutateAsync({
            payload: { expected_version: po.version, reason: reasonText.trim() },
            idempotencyKey: key,
          })
        );
        if (updated) {
          toast({ title: `Cancelled ${updated.po_number}.`, variant: "warning" });
        }
      } else {
        const updated = await closeKey.runOnce((key) =>
          closeMutation.mutateAsync({
            payload: { expected_version: po.version, reason: reasonText.trim() },
            idempotencyKey: key,
          })
        );
        if (updated) {
          toast({ title: `Closed ${updated.po_number}.`, variant: "success" });
        }
      }
      setReasonAction(null);
      setReasonText("");
    } catch (err) {
      setReasonAction(null);
      setActionError(err);
    }
  }

  if (poQuery.isLoading) {
    return (
      <div className="space-y-4">
        <Skeleton className="h-10 w-64" />
        <Skeleton className="h-48 w-full" />
      </div>
    );
  }

  if (poQuery.isError || !po) {
    return (
      <ErrorState
        title="Purchase order not found"
        message={
          poQuery.error instanceof Error
            ? poQuery.error.message
            : "This purchase order could not be loaded."
        }
        onRetry={() => void poQuery.refetch()}
      />
    );
  }

  const suppliers = suppliersQuery.data?.items ?? [];
  const warehouses = warehousesQuery.data?.items ?? [];
  const products = productsQuery.data?.items ?? [];
  const isOwnDoc =
    Boolean(context?.active_organization?.membership_id) &&
    context?.active_organization?.membership_id === po.creator_membership_id;
  const canReceive = isSent || isPartiallyReceived;
  const canShowCancel = isApproved || isSent || isPartiallyReceived;
  const canShowClose = isPartiallyReceived || isReceived;

  const lineColumns: DataTableColumn<PurchaseOrderLineRead>[] = [
    {
      key: "line_number",
      header: "#",
      cell: (row) => <span className="tabular-nums">{row.line_number}</span>,
    },
    {
      key: "product",
      header: "Product",
      cell: (row) => (
        <div className="min-w-0 space-y-0.5">
          <div className="flex flex-wrap items-center gap-1.5">
            <span className="font-mono text-xs font-medium text-foreground">{row.sku}</span>
            {row.product_type === "service" ? (
              <Badge variant="secondary">Service — Not receivable</Badge>
            ) : null}
          </div>
          <p className="text-xs text-muted-foreground">
            {row.product_name} ({row.unit_of_measure})
          </p>
        </div>
      ),
    },
    {
      key: "quantity",
      header: "Ordered / Received",
      align: "right",
      cell: (row) => (
        <div className="text-right tabular-nums">
          <p className="font-medium text-foreground">{row.quantity}</p>
          {row.product_type === "service" ? (
            <p className="text-xs text-muted-foreground">Not receivable</p>
          ) : (
            <p className="text-xs text-muted-foreground">
              Rec: {row.received_qty} · Max:{" "}
              {computeMaxReceivableQty(row.quantity, row.over_receipt_tolerance_pct)}
            </p>
          )}
        </div>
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
    {
      key: "tolerance",
      header: "Disc / Tol %",
      align: "right",
      cell: (row) => (
        <span className="text-xs text-muted-foreground tabular-nums">
          {row.discount_pct}% / {row.over_receipt_tolerance_pct}%
        </span>
      ),
    },
    {
      key: "line_total",
      header: "Line Total",
      align: "right",
      cell: (row) => (
        <span className="font-medium tabular-nums">
          {formatMoney(row.line_total, row.currency)}
        </span>
      ),
    },
  ];

  const transitionBusy =
    approveMutation.isPending ||
    sendMutation.isPending ||
    cancelMutation.isPending ||
    closeMutation.isPending ||
    deleteMutation.isPending;

  return (
    <div className="min-w-0 space-y-6">
      <PageHeader
        breadcrumbs={
          <Breadcrumbs
            items={[
              { label: "Overview", href: "/dashboard" },
              { label: "Purchase Orders", href: "/procurement/orders" },
              { label: po.po_number },
            ]}
          />
        }
        title={po.po_number}
        description={`${po.supplier_code} (${po.supplier_name}) → ${po.warehouse_code} (${po.warehouse_name}) · Net ${po.payment_terms_days}d · v${po.version}`}
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <Button type="button" variant="outline" asChild>
              <Link href="/procurement/orders">
                <ArrowLeft className="h-4 w-4" aria-hidden="true" />
                <span>Back</span>
              </Link>
            </Button>

            {isDraft && canUpdate && !isEditingDraft ? (
              <Button type="button" variant="outline" onClick={startEditingDraft}>
                <Pencil className="h-4 w-4" aria-hidden="true" />
                <span>Edit draft</span>
              </Button>
            ) : null}

            {isDraft && canApprove && !isEditingDraft ? (
              <Button
                type="button"
                disabled={transitionBusy}
                onClick={() => {
                  approveKey.resetKey();
                  setConfirmAction("approve");
                }}
              >
                <CheckCircle2 className="h-4 w-4" aria-hidden="true" />
                <span>Approve</span>
              </Button>
            ) : null}

            {isDraft && canUpdate && !isEditingDraft ? (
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

            {isApproved && canSend ? (
              <Button
                type="button"
                disabled={transitionBusy}
                onClick={() => {
                  sendKey.resetKey();
                  setConfirmAction("send");
                }}
              >
                <Send className="h-4 w-4" aria-hidden="true" />
                <span>Send to Supplier</span>
              </Button>
            ) : null}

            {canReceive && canCreateReceipt ? (
              <Button type="button" asChild>
                <Link href={`/procurement/receipts?po=${po.id}&new=1`}>
                  <PackageCheck className="h-4 w-4" aria-hidden="true" />
                  <span>Receive Goods</span>
                </Link>
              </Button>
            ) : null}

            {canShowCancel && canCancel ? (
              <Button
                type="button"
                variant="danger"
                disabled={transitionBusy}
                onClick={() => {
                  cancelKey.resetKey();
                  setReasonText("");
                  setReasonAction("cancel");
                }}
              >
                <XCircle className="h-4 w-4" aria-hidden="true" />
                <span>Cancel PO</span>
              </Button>
            ) : null}

            {canShowClose && canClose ? (
              <Button
                type="button"
                variant="outline"
                disabled={transitionBusy}
                onClick={() => {
                  closeKey.resetKey();
                  setReasonText("");
                  setReasonAction("close");
                }}
              >
                <Lock className="h-4 w-4" aria-hidden="true" />
                <span>Close PO</span>
              </Button>
            ) : null}
          </div>
        }
      />

      {isDraft && canApprove && isOwnDoc ? (
        <div
          role="note"
          className="rounded-lg border border-warning-border bg-warning-subtle px-4 py-2.5 text-xs text-warning-subtle-foreground"
        >
          You created {po.po_number}. Segregation of duties blocks approving your own PO unless self-approval is enabled in Organization Settings.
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
              <ProcurementStatusBadge status={po.status} />
            </CardTitle>
          </CardHeader>
        </Card>
        <Card>
          <CardHeader className="pb-2">
            <CardDescription>Grand Total</CardDescription>
            <CardTitle className="tabular-nums">
              {formatMoney(po.grand_total, po.currency)}
            </CardTitle>
          </CardHeader>
          <CardContent className="pt-0 text-xs text-muted-foreground tabular-nums">
            Sub: {formatMoney(po.subtotal_amount, po.currency)} · Disc:{" "}
            {formatMoney(po.discount_total, po.currency)}
          </CardContent>
        </Card>
        <Card>
          <CardHeader className="pb-2">
            <CardDescription>Created / Approved</CardDescription>
            <CardTitle className="text-sm font-medium">
              {po.creator_name}
              {po.approver_name ? ` · Approved by ${po.approver_name}` : ""}
            </CardTitle>
          </CardHeader>
        </Card>
        <Card>
          <CardHeader className="pb-2">
            <CardDescription>Expected Delivery</CardDescription>
            <CardTitle className="text-base">
              {po.expected_delivery_date ?? "Unspecified"}
            </CardTitle>
          </CardHeader>
        </Card>
      </div>

      {po.notes || po.cancellation_reason || po.closed_reason ? (
        <Card>
          <CardContent className="space-y-2 pt-5 text-sm">
            {po.notes ? (
              <div>
                <p className="text-xs text-muted-foreground">Notes</p>
                <p className="text-foreground">{po.notes}</p>
              </div>
            ) : null}
            {po.cancellation_reason ? (
              <div>
                <p className="text-xs text-destructive">Cancellation Reason</p>
                <p className="text-destructive">{po.cancellation_reason}</p>
              </div>
            ) : null}
            {po.closed_reason ? (
              <div>
                <p className="text-xs text-muted-foreground">Close Reason</p>
                <p className="text-foreground">{po.closed_reason}</p>
              </div>
            ) : null}
          </CardContent>
        </Card>
      ) : null}

      {isEditingDraft ? (
        <Card>
          <CardHeader>
            <CardTitle>Edit Draft Purchase Order</CardTitle>
            <CardDescription>
              Saves with expected_version={po.version}.
            </CardDescription>
          </CardHeader>
          <CardContent>
            <form onSubmit={(event) => void handleSaveDraft(event)} className="space-y-4">
              <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
                {canReadSuppliers ? (
                  <div className="space-y-1.5">
                    <Label htmlFor="edit-po-supplier">Supplier</Label>
                    <Select
                      id="edit-po-supplier"
                      value={draftSupplierId}
                      onChange={(e) => setDraftSupplierId(e.target.value)}
                    >
                      {suppliers.map((sup) => (
                        <option key={sup.id} value={sup.id}>
                          {sup.code} — {sup.name} ({sup.currency})
                        </option>
                      ))}
                    </Select>
                  </div>
                ) : null}
                {canReadWarehouses ? (
                  <div className="space-y-1.5">
                    <Label htmlFor="edit-po-warehouse">Warehouse</Label>
                    <Select
                      id="edit-po-warehouse"
                      value={draftWarehouseId}
                      onChange={(e) => setDraftWarehouseId(e.target.value)}
                    >
                      {warehouses.map((wh) => (
                        <option key={wh.id} value={wh.id}>
                          {wh.code} — {wh.name}
                        </option>
                      ))}
                    </Select>
                  </div>
                ) : null}
                <div className="space-y-1.5">
                  <Label htmlFor="edit-po-currency">Currency</Label>
                  <Input
                    id="edit-po-currency"
                    value={draftCurrency}
                    onChange={(e) => setDraftCurrency(e.target.value.toUpperCase())}
                    maxLength={3}
                    required
                  />
                </div>
                <div className="space-y-1.5">
                  <Label htmlFor="edit-po-terms">Terms (days)</Label>
                  <Input
                    id="edit-po-terms"
                    type="number"
                    min={0}
                    max={3650}
                    value={draftTermsDays}
                    onChange={(e) => setDraftTermsDays(e.target.value)}
                  />
                </div>
                <div className="space-y-1.5">
                  <Label htmlFor="edit-po-delivery">Expected Delivery</Label>
                  <Input
                    id="edit-po-delivery"
                    type="date"
                    value={draftDeliveryDate}
                    onChange={(e) => setDraftDeliveryDate(e.target.value)}
                  />
                </div>
                <div className="space-y-1.5">
                  <Label htmlFor="edit-po-notes">Notes</Label>
                  <Input
                    id="edit-po-notes"
                    value={draftNotes}
                    onChange={(e) => setDraftNotes(e.target.value)}
                    maxLength={2000}
                  />
                </div>
              </div>

              <div className="space-y-2">
                <div className="flex items-center justify-between gap-2">
                  <Label>Lines</Label>
                  <Button
                    type="button"
                    variant="outline"
                    size="sm"
                    onClick={() =>
                      setDraftLines((prev) => [
                        ...prev,
                        {
                          product_id: "",
                          quantity: "1",
                          unit_cost: "0.00",
                          discount_pct: "0.00",
                          over_receipt_tolerance_pct: null,
                        },
                      ])
                    }
                  >
                    <Plus className="h-3.5 w-3.5" aria-hidden="true" />
                    <span>Add line</span>
                  </Button>
                </div>

                {draftLines.map((line, index) => (
                  <div
                    key={index}
                    className="grid grid-cols-1 gap-3 rounded-lg border border-border bg-surface-subtle p-3 sm:grid-cols-12"
                  >
                    <div className="space-y-1 sm:col-span-4">
                      <Label htmlFor={`edit-po-prod-${index}`}>Product *</Label>
                      <Select
                        id={`edit-po-prod-${index}`}
                        value={line.product_id}
                        onChange={(e) =>
                          setDraftLines((prev) =>
                            prev.map((item, i) =>
                              i === index ? { ...item, product_id: e.target.value } : item
                            )
                          )
                        }
                        required
                      >
                        <option value="">Select product...</option>
                        {products.map((prod) => (
                          <option key={prod.id} value={prod.id}>
                            {prod.sku} — {prod.name} ({prod.product_type})
                          </option>
                        ))}
                      </Select>
                    </div>
                    <div className="space-y-1 sm:col-span-2">
                      <Label htmlFor={`edit-po-qty-${index}`}>Qty *</Label>
                      <Input
                        id={`edit-po-qty-${index}`}
                        type="number"
                        step="0.0001"
                        min="0.0001"
                        value={line.quantity}
                        onChange={(e) =>
                          setDraftLines((prev) =>
                            prev.map((item, i) =>
                              i === index ? { ...item, quantity: e.target.value } : item
                            )
                          )
                        }
                        required
                      />
                    </div>
                    <div className="space-y-1 sm:col-span-2">
                      <Label htmlFor={`edit-po-cost-${index}`}>Unit Cost *</Label>
                      <Input
                        id={`edit-po-cost-${index}`}
                        type="number"
                        step="0.0001"
                        min="0"
                        value={line.unit_cost}
                        onChange={(e) =>
                          setDraftLines((prev) =>
                            prev.map((item, i) =>
                              i === index ? { ...item, unit_cost: e.target.value } : item
                            )
                          )
                        }
                        required
                      />
                    </div>
                    <div className="space-y-1 sm:col-span-2">
                      <Label htmlFor={`edit-po-disc-${index}`}>Disc %</Label>
                      <Input
                        id={`edit-po-disc-${index}`}
                        type="number"
                        step="0.01"
                        min="0"
                        max="100"
                        value={line.discount_pct ?? "0.00"}
                        onChange={(e) =>
                          setDraftLines((prev) =>
                            prev.map((item, i) =>
                              i === index ? { ...item, discount_pct: e.target.value } : item
                            )
                          )
                        }
                      />
                    </div>
                    <div className="space-y-1 sm:col-span-2">
                      <Label htmlFor={`edit-po-tol-${index}`}>Over-Rec %</Label>
                      <Input
                        id={`edit-po-tol-${index}`}
                        type="number"
                        step="0.01"
                        min="0"
                        max="100"
                        value={line.over_receipt_tolerance_pct ?? ""}
                        onChange={(e) =>
                          setDraftLines((prev) =>
                            prev.map((item, i) =>
                              i === index
                                ? { ...item, over_receipt_tolerance_pct: e.target.value || null }
                                : item
                            )
                          )
                        }
                      />
                    </div>
                  </div>
                ))}
              </div>

              <div className="flex flex-wrap justify-end gap-2">
                <Button
                  type="button"
                  variant="outline"
                  onClick={() => resetDraftState(po)}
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
          ariaLabel="Purchase order lines"
          columns={lineColumns}
          rows={po.lines}
          rowKey={(row) => row.id}
          minWidthClassName="min-w-[740px]"
        />
      )}

      <ConfirmDialog
        open={Boolean(confirmAction)}
        onClose={() => setConfirmAction(null)}
        onConfirm={() => void handleConfirmedAction()}
        title={
          confirmAction === "approve"
            ? "Approve purchase order?"
            : confirmAction === "send"
              ? "Send purchase order to supplier?"
              : "Delete draft purchase order?"
        }
        description={
          confirmAction === "approve"
            ? `Approve ${po.po_number} for ${formatMoney(po.grand_total, po.currency)}?`
            : confirmAction === "send"
              ? `Mark ${po.po_number} as sent to ${po.supplier_name}? Goods receipt receiving will become available.`
              : `Delete draft purchase order ${po.po_number}?`
        }
        confirmLabel={
          confirmAction === "approve"
            ? "Approve PO"
            : confirmAction === "send"
              ? "Send to Supplier"
              : "Delete draft"
        }
        variant={confirmAction === "delete" ? "danger" : "primary"}
        loading={transitionBusy}
      />

      <Modal
        open={Boolean(reasonAction)}
        onClose={() => setReasonAction(null)}
        title={
          reasonAction === "cancel"
            ? `Cancel ${po.po_number}`
            : `Close ${po.po_number}`
        }
        description={
          reasonAction === "cancel"
            ? isPartiallyReceived
              ? "Cancelling stops future receipts. Previously posted GRNs and received stock remain intact."
              : "Cancel this purchase order before receiving."
            : "Close the remaining undelivered balance on this purchase order."
        }
      >
        <form onSubmit={(event) => void handleReasonSubmit(event)} className="space-y-4">
          <div className="space-y-1.5">
            <Label htmlFor="po-action-reason">Reason *</Label>
            <Input
              id="po-action-reason"
              value={reasonText}
              onChange={(e) => setReasonText(e.target.value)}
              maxLength={1000}
              required
              placeholder="Supplier discontinued remainder..."
            />
          </div>
          <div className="flex flex-wrap justify-end gap-2">
            <Button type="button" variant="outline" onClick={() => setReasonAction(null)}>
              Back
            </Button>
            <Button
              type="submit"
              variant={reasonAction === "cancel" ? "danger" : "primary"}
              disabled={cancelMutation.isPending || closeMutation.isPending}
            >
              {reasonAction === "cancel" ? "Confirm cancel" : "Confirm close"}
            </Button>
          </div>
        </form>
      </Modal>
    </div>
  );
}
