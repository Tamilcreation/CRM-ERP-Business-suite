"use client";

import {
  BookmarkCheck,
  CheckCircle2,
  FileCheck2,
  Lock,
  Pencil,
  Plus,
  ReceiptText,
  Trash2,
  XCircle,
  ArrowLeft,
} from "lucide-react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";

import { SalesOrderArPanel } from "@/components/finance/sales-order-ar-panel";
import {
  INVENTORY_PERMS,
  InventoryFeedback,
  InventoryStatusBadge,
} from "@/components/inventory/inventory-helpers";
import { PageHeader } from "@/components/layout/page-header";
import { DocumentLineModal } from "@/components/sales/document-line-modal";
import {
  SALES_PERMS,
  SalesFeedback,
  SalesStatusBadge,
  formatMoney,
  useIdempotencyIntent,
} from "@/components/sales/sales-helpers";
import { SalesRouteGuard } from "@/components/sales/sales-route-guard";
import { Badge } from "@/components/ui/badge";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardFooter,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { DataTable, type DataTableColumn } from "@/components/ui/data-table";
import { EmptyState } from "@/components/ui/empty-state";
import { Label } from "@/components/ui/label";
import { ConfirmDialog, Modal } from "@/components/ui/modal";
import { Select } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { useAuth } from "@/hooks/use-auth";
import { useStockReservations, useWarehouses } from "@/hooks/use-inventory";
import {
  useAddSalesOrderLine,
  useCancelSalesOrder,
  useConfirmSalesOrder,
  useDeleteSalesOrder,
  useDeleteSalesOrderLine,
  useHandoffSalesOrderInvoice,
  useSalesOrder,
  useUpdateSalesOrder,
  useUpdateSalesOrderLine,
} from "@/hooks/use-sales";
import { parseInventoryShortages } from "@/services/inventory";
import { toast } from "@/stores/toast-store";
import type { StockReservation } from "@/types/inventory";
import {
  SALES_LIMITS,
  type SalesOrderInvoiceHandoff,
  type SalesOrderLine,
} from "@/types/sales";

function SalesOrderDetailContent() {
  const params = useParams<{ id: string }>();
  const router = useRouter();
  const orderId = typeof params?.id === "string" ? params.id : "";
  const { hasPermission } = useAuth();

  const canUpdate = hasPermission(SALES_PERMS.ORDERS_UPDATE);
  const canConfirm = hasPermission(SALES_PERMS.ORDERS_CONFIRM);
  const canCancel = hasPermission(SALES_PERMS.ORDERS_CANCEL);
  const canHandoffInvoice = hasPermission(SALES_PERMS.ORDERS_HANDOFF_INVOICE);
  const canDelete = hasPermission(SALES_PERMS.ORDERS_DELETE);
  const canReadWarehouses = hasPermission(INVENTORY_PERMS.WAREHOUSES_READ);
  const canReadReservations = hasPermission(INVENTORY_PERMS.RESERVATIONS_READ);

  const orderQuery = useSalesOrder(orderId, Boolean(orderId));
  const order = orderQuery.data;
  const warehousesQuery = useWarehouses(
    { is_active: true, limit: 100 },
    canReadWarehouses && canConfirm && order?.status === "draft"
  );
  const reservationsQuery = useStockReservations(
    { order_id: orderId, limit: 100 },
    canReadReservations && Boolean(orderId)
  );

  const updateOrder = useUpdateSalesOrder(orderId);
  const addLine = useAddSalesOrderLine(orderId);
  const updateLine = useUpdateSalesOrderLine(orderId);
  const deleteLine = useDeleteSalesOrderLine(orderId);
  const confirmMutation = useConfirmSalesOrder(orderId);
  const cancelMutation = useCancelSalesOrder(orderId);
  const handoffMutation = useHandoffSalesOrderInvoice(orderId);
  const deleteMutation = useDeleteSalesOrder();

  const confirmKey = useIdempotencyIntent();
  const handoffKey = useIdempotencyIntent();

  const [actionError, setActionError] = useState<unknown>(null);
  const [lineModalOpen, setLineModalOpen] = useState(false);
  const [editingLine, setEditingLine] = useState<SalesOrderLine | null>(null);
  const [removeLineTarget, setRemoveLineTarget] = useState<SalesOrderLine | null>(null);
  const [confirmOpen, setConfirmOpen] = useState(false);
  const [confirmWarehouseId, setConfirmWarehouseId] = useState<string | null>(null);
  const [cancelOpen, setCancelOpen] = useState(false);
  const [deleteOpen, setDeleteOpen] = useState(false);
  const [editNotes, setEditNotes] = useState<string | null>(null);
  const [handoffSnapshot, setHandoffSnapshot] =
    useState<SalesOrderInvoiceHandoff | null>(null);

  const warehouses = warehousesQuery.data?.items ?? [];
  const defaultWarehouse =
    warehouses.find((wh) => wh.is_default) ?? warehouses[0] ?? null;
  const selectedWarehouseId =
    confirmWarehouseId !== null ? confirmWarehouseId : (defaultWarehouse?.id ?? "");
  const reservations = reservationsQuery.data?.items ?? [];

  const isDraft = order?.status === "draft";
  const isConfirmed = order?.status === "confirmed";
  const isCancelled = order?.status === "cancelled";
  const canEditDraft = Boolean(isDraft && canUpdate);
  const alreadyHandedOff =
    order?.invoicing_status === "handed_off" ||
    order?.invoicing_status === "partially_invoiced" ||
    order?.invoicing_status === "invoiced";

  function reload() {
    setActionError(null);
    setEditNotes(null);
    setConfirmWarehouseId(null);
    setConfirmOpen(false);
    setCancelOpen(false);
    void orderQuery.refetch();
    if (canReadReservations && orderId) {
      void reservationsQuery.refetch();
    }
  }

  async function handleSaveHeader(event: FormEvent) {
    event.preventDefault();
    if (!order) return;
    setActionError(null);
    const nextNotes = editNotes !== null ? editNotes : (order.notes ?? "");

    try {
      await updateOrder.mutateAsync({
        expected_version: order.version,
        notes: nextNotes.trim() === "" ? null : nextNotes.trim(),
      });
      setEditNotes(null);
      toast({ title: "Updated draft sales order.", variant: "success" });
    } catch (err) {
      setActionError(err);
    }
  }

  async function handleConfirmOrder() {
    if (!order) return;
    setActionError(null);
    try {
      const confirmed = await confirmKey.runOnce((key) =>
        confirmMutation.mutateAsync({
          payload: {
            expected_version: order.version,
            ...(selectedWarehouseId ? { warehouse_id: selectedWarehouseId } : {}),
          },
          idempotencyKey: key,
        })
      );
      if (!confirmed) return;
      setConfirmOpen(false);
      toast({ title: `Confirmed ${order.order_number}.`, variant: "success" });
    } catch (err) {
      setConfirmOpen(false);
      setActionError(err);
    }
  }

  async function handleCancelOrder() {
    if (!order) return;
    setActionError(null);
    try {
      await cancelMutation.mutateAsync({ expected_version: order.version });
      setCancelOpen(false);
      toast({ title: `Cancelled ${order.order_number}.`, variant: "success" });
    } catch (err) {
      setCancelOpen(false);
      setActionError(err);
    }
  }

  async function handleHandoffInvoice() {
    if (!order) return;
    setActionError(null);
    try {
      const result = await handoffKey.runOnce((key) =>
        handoffMutation.mutateAsync({
          payload: { expected_version: order.version },
          idempotencyKey: key,
        })
      );
      if (!result) return;
      setHandoffSnapshot(result);
      toast({
        title: `Marked ${result.order_number} as handed off for invoicing.`,
        variant: "success",
      });
    } catch (err) {
      setActionError(err);
    }
  }

  async function handleDeleteOrder() {
    if (!order) return;
    setActionError(null);
    try {
      await deleteMutation.mutateAsync(order.id);
      setDeleteOpen(false);
      toast({ title: `Deleted ${order.order_number}.`, variant: "success" });
      router.push("/sales/orders");
    } catch (err) {
      setDeleteOpen(false);
      setActionError(err);
    }
  }

  async function handleRemoveLine() {
    if (!order || !removeLineTarget) return;
    setActionError(null);
    try {
      await deleteLine.mutateAsync({
        lineId: removeLineTarget.id,
        expectedVersion: order.version,
      });
      setRemoveLineTarget(null);
      toast({ title: "Removed order line.", variant: "success" });
    } catch (err) {
      setActionError(err);
    }
  }

  const lineColumns: DataTableColumn<SalesOrderLine>[] = [
    {
      key: "line_number",
      header: "#",
      cell: (row) => <span className="tabular-nums text-muted-foreground">{row.line_number}</span>,
    },
    {
      key: "item",
      header: "Item snapshot",
      cell: (row) => (
        <div className="min-w-0">
          <div className="font-medium text-foreground">{row.name_snapshot}</div>
          <div className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
            {row.sku_snapshot ? <span className="font-mono">{row.sku_snapshot}</span> : null}
            <span>{row.unit_of_measure}</span>
            {row.description_snapshot ? (
              <span className="truncate">{row.description_snapshot}</span>
            ) : null}
          </div>
        </div>
      ),
    },
    {
      key: "quantity",
      header: "Qty",
      align: "right",
      cell: (row) => <span className="tabular-nums">{row.quantity}</span>,
    },
    {
      key: "unit_price",
      header: "Unit price",
      align: "right",
      cell: (row) => (
        <span className="tabular-nums">{formatMoney(row.unit_price, row.currency)}</span>
      ),
    },
    {
      key: "discount_pct",
      header: "Discount",
      align: "right",
      cell: (row) => <span className="tabular-nums">{row.discount_pct}%</span>,
    },
    {
      key: "line_total",
      header: "Line total",
      align: "right",
      cell: (row) => (
        <span className="font-semibold tabular-nums">
          {formatMoney(row.line_total, row.currency)}
        </span>
      ),
    },
    ...(canEditDraft
      ? [
          {
            key: "actions",
            header: "Actions",
            align: "right" as const,
            cell: (row: SalesOrderLine) => (
              <div className="inline-flex items-center justify-end gap-1">
                <Button
                  type="button"
                  variant="ghost"
                  size="sm"
                  onClick={() => {
                    setEditingLine(row);
                    setLineModalOpen(true);
                  }}
                  aria-label={`Edit line ${row.line_number}`}
                >
                  <Pencil className="h-3.5 w-3.5" aria-hidden="true" />
                </Button>
                <Button
                  type="button"
                  variant="ghost"
                  size="sm"
                  onClick={() => {
                    setActionError(null);
                    setRemoveLineTarget(row);
                  }}
                  aria-label={`Remove line ${row.line_number}`}
                >
                  <Trash2 className="h-3.5 w-3.5 text-destructive" aria-hidden="true" />
                </Button>
              </div>
            ),
          },
        ]
      : []),
  ];

  const anyMutating =
    updateOrder.isPending ||
    confirmMutation.isPending ||
    cancelMutation.isPending ||
    handoffMutation.isPending ||
    deleteMutation.isPending;

  return (
    <div className="space-y-6">
      <PageHeader
        breadcrumbs={
          <Breadcrumbs
            items={[
              { label: "Sales" },
              { label: "Sales Orders", href: "/sales/orders" },
              { label: order?.order_number ?? "Sales Order" },
            ]}
          />
        }
        title={order?.order_number ?? "Sales Order"}
        description={
          order
            ? `Lock v${order.version} · ${order.currency} · Created ${order.created_at.slice(0, 10)}`
            : undefined
        }
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <Button asChild variant="outline">
              <Link href="/sales/orders">
                <ArrowLeft className="h-4 w-4" aria-hidden="true" />
                <span>All orders</span>
              </Link>
            </Button>

            {order ? (
              <>
                <SalesStatusBadge status={order.status} kind="order" />

                {isDraft && canConfirm ? (
                  <Button
                    type="button"
                    disabled={anyMutating}
                    onClick={() => setConfirmOpen(true)}
                  >
                    <CheckCircle2 className="h-4 w-4" aria-hidden="true" />
                    <span>Confirm order</span>
                  </Button>
                ) : null}

                {isConfirmed && !alreadyHandedOff && canHandoffInvoice ? (
                  <Button
                    type="button"
                    disabled={anyMutating}
                    onClick={() => void handleHandoffInvoice()}
                  >
                    <ReceiptText className="h-4 w-4" aria-hidden="true" />
                    <span>Handoff for invoicing</span>
                  </Button>
                ) : null}

                {!isCancelled && !alreadyHandedOff && canCancel ? (
                  <Button
                    type="button"
                    variant="outline"
                    disabled={anyMutating}
                    onClick={() => setCancelOpen(true)}
                  >
                    <XCircle className="h-4 w-4 text-destructive" aria-hidden="true" />
                    <span>Cancel order</span>
                  </Button>
                ) : null}

                {isDraft && canDelete ? (
                  <Button
                    type="button"
                    variant="ghost"
                    disabled={anyMutating}
                    onClick={() => setDeleteOpen(true)}
                    aria-label="Delete sales order"
                  >
                    <Trash2 className="h-4 w-4 text-destructive" aria-hidden="true" />
                  </Button>
                ) : null}
              </>
            ) : null}
          </div>
        }
      />

      {parseInventoryShortages(actionError) ? (
        <InventoryFeedback error={actionError} onReload={reload} />
      ) : (
        <SalesFeedback error={actionError ?? orderQuery.error} onReload={reload} />
      )}

      {orderQuery.isLoading ? (
        <div className="space-y-4">
          <Skeleton className="h-32 w-full" />
          <Skeleton className="h-48 w-full" />
        </div>
      ) : null}

      {order ? (
        <>
          {!isDraft ? (
            <div
              role="status"
              className="flex items-center gap-2 rounded-lg border border-border bg-surface-subtle px-4 py-3 text-sm text-foreground"
            >
              <Lock className="h-4 w-4 shrink-0 text-muted-foreground" aria-hidden="true" />
              <span>
                {isConfirmed
                  ? `Order ${order.order_number} is confirmed and immutable; header and line items cannot be altered.`
                  : `Order ${order.order_number} is ${order.status}; header and line edits are locked.`}
              </span>
            </div>
          ) : null}

          {handoffSnapshot || order.invoicing_handoff_at ? (
            <Card>
              <CardHeader>
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <FileCheck2 className="h-4 w-4 text-primary" aria-hidden="true" />
                    <CardTitle>Finance invoicing handoff snapshot</CardTitle>
                  </div>
                  <Badge variant="teal">Handed off</Badge>
                </div>
                <CardDescription>
                  Immutable AR handoff payload marked at{" "}
                  {(handoffSnapshot?.invoicing_handoff_at ?? order.invoicing_handoff_at ?? "").slice(0, 19).replace("T", " ")}
                </CardDescription>
              </CardHeader>
              <CardContent className="grid grid-cols-1 gap-3 text-sm sm:grid-cols-3">
                <div>
                  <div className="text-xs text-muted-foreground">Invoicing state</div>
                  <div className="mt-1">
                    <SalesStatusBadge
                      status={handoffSnapshot?.invoicing_status ?? order.invoicing_status}
                      kind="order"
                    />
                  </div>
                </div>
                <div>
                  <div className="text-xs text-muted-foreground">Snapshot total</div>
                  <div className="mt-1 font-semibold tabular-nums">
                    {formatMoney(
                      handoffSnapshot?.grand_total ?? order.grand_total,
                      handoffSnapshot?.currency ?? order.currency
                    )}
                  </div>
                </div>
                <div>
                  <div className="text-xs text-muted-foreground">External invoice ref</div>
                  <div className="mt-1 font-mono text-xs">
                    {order.external_invoice_ref ?? "Pending Finance AR"}
                  </div>
                </div>
              </CardContent>
            </Card>
          ) : null}

          <SalesOrderArPanel order={order} />

          <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
            <Card className="lg:col-span-4">
              <CardHeader>
                <CardTitle>Order summary ({order.currency})</CardTitle>
                <CardDescription>Commercial totals and downstream statuses</CardDescription>
              </CardHeader>
              <CardContent className="space-y-3 text-sm">
                <div className="flex justify-between">
                  <span className="text-muted-foreground">Subtotal</span>
                  <span className="tabular-nums">
                    {formatMoney(order.subtotal_amount, order.currency)}
                  </span>
                </div>
                <div className="flex justify-between">
                  <span className="text-muted-foreground">Discount total</span>
                  <span className="tabular-nums">
                    {formatMoney(order.discount_total, order.currency)}
                  </span>
                </div>
                <div className="flex justify-between border-t border-border pt-2 font-semibold">
                  <span>Grand total</span>
                  <span className="tabular-nums">
                    {formatMoney(order.grand_total, order.currency)}
                  </span>
                </div>

                <div className="space-y-2 border-t border-border pt-3">
                  <div className="flex items-center justify-between">
                    <span className="text-xs text-muted-foreground">Invoicing status</span>
                    <SalesStatusBadge status={order.invoicing_status} kind="order" />
                  </div>
                  <div className="flex items-center justify-between">
                    <span className="text-xs text-muted-foreground">Fulfillment status</span>
                    <SalesStatusBadge status={order.fulfillment_status} kind="order" />
                  </div>
                </div>

                {(order.quotation_id || order.deal_id) ? (
                  <div className="flex flex-wrap gap-3 border-t border-border pt-3 text-xs">
                    {order.quotation_id ? (
                      <Link
                        href={`/sales/quotations/${order.quotation_id}`}
                        className="font-medium text-primary hover:underline"
                      >
                        Source quotation
                      </Link>
                    ) : null}
                    {order.deal_id ? (
                      <Link
                        href={`/crm/deals/${order.deal_id}`}
                        className="font-medium text-primary hover:underline"
                      >
                        Source deal
                      </Link>
                    ) : null}
                  </div>
                ) : null}
              </CardContent>
            </Card>

            <Card className="lg:col-span-8">
              <form onSubmit={handleSaveHeader}>
                <CardHeader>
                  <CardTitle>Order details</CardTitle>
                  <CardDescription>
                    {order.confirmed_at
                      ? `Confirmed at ${order.confirmed_at.slice(0, 19).replace("T", " ")}`
                      : "Draft header notes are editable before order confirmation."}
                  </CardDescription>
                </CardHeader>
                <CardContent className="space-y-4">
                  <div className="space-y-1.5">
                    <Label htmlFor="ord-detail-notes">Notes</Label>
                    <textarea
                      id="ord-detail-notes"
                      rows={3}
                      disabled={!canEditDraft}
                      maxLength={SALES_LIMITS.MAX_TEXT_LENGTH}
                      value={editNotes ?? order.notes ?? ""}
                      onChange={(e) => setEditNotes(e.target.value)}
                      className="w-full rounded-md border border-border-strong bg-surface px-3 py-2 text-sm text-foreground disabled:bg-surface-subtle disabled:opacity-75"
                    />
                  </div>
                </CardContent>
                {canEditDraft ? (
                  <CardFooter className="justify-end">
                    <Button type="submit" disabled={updateOrder.isPending}>
                      {updateOrder.isPending ? "Saving..." : "Save details"}
                    </Button>
                  </CardFooter>
                ) : null}
              </form>
            </Card>
          </div>

          <Card>
            <CardHeader className="flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
              <div>
                <CardTitle>Order lines ({order.lines.length})</CardTitle>
                <CardDescription>
                  Immutable snapshot lines captured on the sales order.
                </CardDescription>
              </div>
              {canEditDraft ? (
                <Button
                  type="button"
                  size="sm"
                  disabled={order.lines.length >= SALES_LIMITS.MAX_LINES_PER_DOCUMENT}
                  onClick={() => {
                    setEditingLine(null);
                    setLineModalOpen(true);
                  }}
                >
                  <Plus className="h-4 w-4" aria-hidden="true" />
                  <span>Add line</span>
                </Button>
              ) : null}
            </CardHeader>
            <CardContent>
              <DataTable
                ariaLabel="Sales order lines"
                columns={lineColumns}
                rows={order.lines}
                rowKey={(row) => row.id}
                emptyState={
                  <EmptyState
                    title="No order lines"
                    description={
                      canEditDraft
                        ? "Add catalog items before confirming this sales order."
                        : "This sales order has no line items."
                    }
                  />
                }
              />
            </CardContent>
          </Card>

          {canReadReservations ? (
            <Card>
              <CardHeader>
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <BookmarkCheck
                      className="h-4 w-4 text-primary"
                      aria-hidden="true"
                    />
                    <CardTitle>Inventory reservations</CardTitle>
                  </div>
                  <Badge variant="outline">{reservations.length}</Badge>
                </div>
                <CardDescription>
                  Stock reserved for stockable goods upon order confirmation.
                </CardDescription>
              </CardHeader>
              <CardContent>
                <DataTable
                  ariaLabel="Order stock reservations"
                  columns={
                    [
                      {
                        key: "warehouse_code",
                        header: "Warehouse",
                        cell: (row) => (
                          <span className="font-mono text-xs font-medium text-foreground">
                            {row.warehouse_code}
                          </span>
                        ),
                      },
                      {
                        key: "sku",
                        header: "Product",
                        cell: (row) => (
                          <div className="min-w-0">
                            <p className="font-mono text-xs font-medium text-foreground">
                              {row.sku}
                            </p>
                            <p className="truncate text-xs text-muted-foreground">
                              {row.product_name}
                            </p>
                          </div>
                        ),
                      },
                      {
                        key: "reserved_qty",
                        header: "Reserved Qty",
                        align: "right",
                        cell: (row) => (
                          <span className="font-medium tabular-nums">
                            {row.reserved_qty}
                          </span>
                        ),
                      },
                      {
                        key: "status",
                        header: "Status",
                        cell: (row) => (
                          <InventoryStatusBadge status={row.status} />
                        ),
                      },
                      {
                        key: "released_reason",
                        header: "Release Reason",
                        cell: (row) => (
                          <span className="text-xs text-muted-foreground">
                            {row.released_reason ?? "—"}
                          </span>
                        ),
                      },
                    ] as DataTableColumn<StockReservation>[]
                  }
                  rows={reservations}
                  rowKey={(row) => row.id}
                  loading={reservationsQuery.isLoading}
                  emptyState={
                    <EmptyState
                      title="No stock reservations"
                      description={
                        isConfirmed
                          ? "Orders confirmed before inventory tracking or service-only orders carry no reservations."
                          : "Confirming this order reserves available stock for good items."
                      }
                    />
                  }
                />
              </CardContent>
            </Card>
          ) : null}

          {lineModalOpen ? (
            <DocumentLineModal
              key={editingLine?.id ?? "new-order-line"}
              open={lineModalOpen}
              onClose={() => {
                setLineModalOpen(false);
                setEditingLine(null);
              }}
              title={editingLine ? "Edit order line" : "Add order line"}
              currency={order.currency}
              accountId={order.account_id}
              initial={
                editingLine
                  ? {
                      product_id: editingLine.product_id ?? "",
                      description: editingLine.description_snapshot,
                      quantity: editingLine.quantity,
                      unit_price: editingLine.unit_price,
                      discount_pct: editingLine.discount_pct,
                      product_label: editingLine.name_snapshot,
                    }
                  : null
              }
              pending={addLine.isPending || updateLine.isPending}
              onReloadConflict={reload}
              onSubmitLine={async (line) => {
                if (editingLine) {
                  await updateLine.mutateAsync({
                    lineId: editingLine.id,
                    payload: {
                      expected_version: order.version,
                      product_id: line.product_id,
                      description: line.description,
                      quantity: line.quantity,
                      unit_price: line.unit_price,
                      discount_pct: line.discount_pct,
                      price_book_id: line.price_book_id,
                    },
                  });
                  toast({ title: "Updated order line.", variant: "success" });
                } else {
                  await addLine.mutateAsync({
                    expectedVersion: order.version,
                    payload: {
                      product_id: line.product_id,
                      description: line.description,
                      quantity: line.quantity,
                      unit_price: line.unit_price,
                      discount_pct: line.discount_pct,
                      price_book_id: line.price_book_id,
                    },
                  });
                  toast({ title: "Added order line.", variant: "success" });
                }
              }}
            />
          ) : null}

          <ConfirmDialog
            open={Boolean(removeLineTarget)}
            onClose={() => setRemoveLineTarget(null)}
            onConfirm={() => void handleRemoveLine()}
            title="Remove order line"
            description={
              removeLineTarget
                ? `Remove line #${removeLineTarget.line_number} (${removeLineTarget.name_snapshot})?`
                : ""
            }
            confirmLabel="Remove line"
            variant="danger"
            loading={deleteLine.isPending}
          />

          <Modal
            open={confirmOpen}
            onClose={() => setConfirmOpen(false)}
            title="Confirm sales order"
            description={`Confirm ${order.order_number}? Confirmed sales orders lock commercial lines and reserve available goods stock.`}
            className="max-w-md"
            footer={
              <>
                <Button
                  type="button"
                  variant="outline"
                  onClick={() => setConfirmOpen(false)}
                  disabled={confirmMutation.isPending}
                >
                  Cancel
                </Button>
                <Button
                  type="button"
                  variant="primary"
                  onClick={() => void handleConfirmOrder()}
                  disabled={confirmMutation.isPending}
                >
                  Confirm order
                </Button>
              </>
            }
          >
            {canReadWarehouses && warehouses.length > 0 ? (
              <div className="space-y-1.5">
                <Label htmlFor="confirm-warehouse-select">
                  Reservation warehouse
                </Label>
                <Select
                  id="confirm-warehouse-select"
                  value={selectedWarehouseId}
                  onChange={(e) => setConfirmWarehouseId(e.target.value)}
                >
                  {warehouses.map((wh) => (
                    <option key={wh.id} value={wh.id}>
                      {wh.code} — {wh.name}
                      {wh.is_default ? " (Default)" : ""}
                    </option>
                  ))}
                </Select>
                <p className="text-xs text-muted-foreground">
                  The organization default warehouse is preselected when available.
                </p>
              </div>
            ) : (
              <p className="type-body text-muted-foreground">
                The organization&apos;s default warehouse will be used for any stockable items.
              </p>
            )}
          </Modal>

          <ConfirmDialog
            open={cancelOpen}
            onClose={() => setCancelOpen(false)}
            onConfirm={() => void handleCancelOrder()}
            title="Cancel sales order"
            description={`Cancel ${order.order_number}?`}
            confirmLabel="Cancel order"
            variant="danger"
            loading={cancelMutation.isPending}
          />

          <ConfirmDialog
            open={deleteOpen}
            onClose={() => setDeleteOpen(false)}
            onConfirm={() => void handleDeleteOrder()}
            title="Delete sales order"
            description={`Soft-delete draft order ${order.order_number}?`}
            confirmLabel="Delete order"
            variant="danger"
            loading={deleteMutation.isPending}
          />
        </>
      ) : null}
    </div>
  );
}

export default function SalesOrderDetailPage() {
  return (
    <SalesRouteGuard
      permissions={[SALES_PERMS.ORDERS_READ, SALES_PERMS.ORDERS_READ_ALL]}
      title="Sales Order Detail"
    >
      <SalesOrderDetailContent />
    </SalesRouteGuard>
  );
}
