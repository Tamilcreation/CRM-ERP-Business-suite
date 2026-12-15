"use client";

import { ArrowLeft, CheckCircle2, Plus, Send, Trash2, XCircle } from "lucide-react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useState, type FormEvent } from "react";

import {
  INVENTORY_PERMS,
  InventoryFeedback,
  InventoryStatusBadge,
} from "@/components/inventory/inventory-helpers";
import { InventoryRouteGuard } from "@/components/inventory/inventory-route-guard";
import { PageHeader } from "@/components/layout/page-header";
import { useIdempotencyIntent } from "@/components/sales/sales-helpers";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { DataTable, type DataTableColumn } from "@/components/ui/data-table";
import { ErrorState } from "@/components/ui/error-state";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { ConfirmDialog } from "@/components/ui/modal";
import { Select } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { useAuth } from "@/hooks/use-auth";
import {
  useCancelStockTransfer,
  useDispatchStockTransfer,
  useReceiveStockTransfer,
  useStockTransfer,
  useUpdateStockTransfer,
} from "@/hooks/use-inventory";
import { useProducts } from "@/hooks/use-sales";
import { parseSalesApiError } from "@/services/sales";
import { toast } from "@/stores/toast-store";
import type {
  StockTransferDetail,
  StockTransferLine,
  StockTransferLineInput,
} from "@/types/inventory";

export default function InventoryTransferDetailPage() {
  return (
    <InventoryRouteGuard
      permission={INVENTORY_PERMS.TRANSFERS_READ}
      title="Inventory — Transfer Detail"
    >
      <TransferDetailContent />
    </InventoryRouteGuard>
  );
}

type ConfirmAction = "dispatch" | "receive" | "cancel" | null;

function TransferDetailContent() {
  const params = useParams<{ id: string }>();
  const transferId = typeof params?.id === "string" ? params.id : "";
  const { hasPermission } = useAuth();

  const canEditDraft = hasPermission(INVENTORY_PERMS.TRANSFERS_CREATE);
  const canDispatch = hasPermission(INVENTORY_PERMS.TRANSFERS_DISPATCH);
  const canReceive = hasPermission(INVENTORY_PERMS.TRANSFERS_RECEIVE);
  const canCancel = hasPermission(INVENTORY_PERMS.TRANSFERS_CANCEL);
  const canReadProducts = hasPermission("sales:products:read");

  const transferQuery = useStockTransfer(transferId, Boolean(transferId));
  const transfer = transferQuery.data;

  const productsQuery = useProducts(
    { product_type: "good", is_active: true, limit: 100 },
    canEditDraft && canReadProducts && transfer?.status === "draft"
  );

  const updateMutation = useUpdateStockTransfer(transferId);
  const dispatchMutation = useDispatchStockTransfer(transferId);
  const receiveMutation = useReceiveStockTransfer(transferId);
  const cancelMutation = useCancelStockTransfer(transferId);

  const dispatchKey = useIdempotencyIntent();
  const receiveKey = useIdempotencyIntent();

  const [actionError, setActionError] = useState<unknown>(null);
  const [confirmAction, setConfirmAction] = useState<ConfirmAction>(null);
  const [isEditingDraft, setIsEditingDraft] = useState(false);
  const [draftNotes, setDraftNotes] = useState("");
  const [draftLines, setDraftLines] = useState<StockTransferLineInput[]>([]);

  function resetDraftState(latest?: StockTransferDetail) {
    setIsEditingDraft(false);
    setDraftNotes(latest?.notes ?? "");
    setDraftLines(
      latest?.lines.map((line) => ({
        product_id: line.product_id,
        quantity: line.quantity,
      })) ?? []
    );
  }

  function startEditingDraft() {
    if (!transfer) return;
    setActionError(null);
    setDraftNotes(transfer.notes ?? "");
    setDraftLines(
      transfer.lines.map((line) => ({
        product_id: line.product_id,
        quantity: line.quantity,
      }))
    );
    setIsEditingDraft(true);
  }

  async function handleReload() {
    setActionError(null);
    setConfirmAction(null);
    const result = await transferQuery.refetch();
    resetDraftState(result.data);
  }

  async function handleSaveDraft(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!transfer) return;
    setActionError(null);
    const cleaned = draftLines
      .map((line) => ({
        product_id: line.product_id.trim(),
        quantity: line.quantity.trim(),
      }))
      .filter((line) => line.product_id && line.quantity);
    try {
      const updated = await updateMutation.mutateAsync({
        expected_version: transfer.version,
        notes: draftNotes.trim() ? draftNotes.trim() : null,
        lines: cleaned,
      });
      resetDraftState(updated);
      toast({ title: `Saved draft ${updated.transfer_number}.`, variant: "success" });
    } catch (err) {
      setActionError(err);
    }
  }

  async function handleConfirmedTransition() {
    if (!transfer || !confirmAction) return;
    setActionError(null);
    try {
      if (confirmAction === "dispatch") {
        const res = await dispatchKey.runOnce((key) =>
          dispatchMutation.mutateAsync({
            payload: { expected_version: transfer.version },
            idempotencyKey: key,
          })
        );
        if (!res) return;
        toast({ title: `Dispatched ${res.transfer_number}.`, variant: "success" });
      } else if (confirmAction === "receive") {
        const res = await receiveKey.runOnce((key) =>
          receiveMutation.mutateAsync({
            payload: { expected_version: transfer.version },
            idempotencyKey: key,
          })
        );
        if (!res) return;
        toast({ title: `Received ${res.transfer_number}.`, variant: "success" });
      } else if (confirmAction === "cancel") {
        const res = await cancelMutation.mutateAsync({
          expected_version: transfer.version,
        });
        toast({ title: `Cancelled ${res.transfer_number}.`, variant: "success" });
      }
      setConfirmAction(null);
    } catch (err) {
      setConfirmAction(null);
      setActionError(err);
    }
  }

  if (transferQuery.isLoading) {
    return (
      <div className="space-y-4">
        <Skeleton className="h-10 w-64" />
        <Skeleton className="h-44 w-full" />
      </div>
    );
  }

  if (transferQuery.isError || !transfer) {
    return (
      <ErrorState
        title="Unable to load stock transfer"
        message={parseSalesApiError(transferQuery.error, "Transfer not found.")}
        onRetry={() => void transferQuery.refetch()}
      />
    );
  }

  const goodProducts = productsQuery.data?.items ?? [];
  const isDraft = transfer.status === "draft";
  const isInTransit = transfer.status === "in_transit";
  const canCancelStatus = isDraft || isInTransit;

  const lineColumns: DataTableColumn<StockTransferLine>[] = [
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
          <p className="truncate text-xs text-muted-foreground">
            {row.product_name} ({row.unit_of_measure})
          </p>
        </div>
      ),
    },
    {
      key: "quantity",
      header: "Quantity",
      align: "right",
      cell: (row) => (
        <span className="font-medium tabular-nums">{row.quantity}</span>
      ),
    },
  ];

  const transitionPending =
    dispatchMutation.isPending ||
    receiveMutation.isPending ||
    cancelMutation.isPending;

  return (
    <div className="min-w-0 space-y-6">
      <PageHeader
        breadcrumbs={
          <Breadcrumbs
            items={[
              { label: "Overview", href: "/dashboard" },
              { label: "Stock Balances", href: "/inventory" },
              { label: "Transfers", href: "/inventory/transfers" },
              { label: transfer.transfer_number },
            ]}
          />
        }
        title={transfer.transfer_number}
        description={
          transfer.source_warehouse_name && transfer.destination_warehouse_name
            ? `${transfer.source_warehouse_code} (${transfer.source_warehouse_name}) → ${transfer.destination_warehouse_code} (${transfer.destination_warehouse_name})`
            : `${transfer.source_warehouse_code} → ${transfer.destination_warehouse_code}`
        }
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <Button variant="outline" asChild>
              <Link href="/inventory/transfers">
                <ArrowLeft className="h-4 w-4" aria-hidden="true" />
                <span>Back</span>
              </Link>
            </Button>
            {isDraft && canEditDraft && !isEditingDraft ? (
              <Button type="button" variant="outline" onClick={startEditingDraft}>
                Edit draft
              </Button>
            ) : null}
            {isDraft && canDispatch ? (
              <Button
                type="button"
                onClick={() => {
                  dispatchKey.resetKey();
                  setConfirmAction("dispatch");
                }}
              >
                <Send className="h-4 w-4" aria-hidden="true" />
                <span>Dispatch</span>
              </Button>
            ) : null}
            {isInTransit && canReceive ? (
              <Button
                type="button"
                onClick={() => {
                  receiveKey.resetKey();
                  setConfirmAction("receive");
                }}
              >
                <CheckCircle2 className="h-4 w-4" aria-hidden="true" />
                <span>Receive</span>
              </Button>
            ) : null}
            {canCancelStatus && canCancel ? (
              <Button
                type="button"
                variant="danger"
                onClick={() => setConfirmAction("cancel")}
              >
                <XCircle className="h-4 w-4" aria-hidden="true" />
                <span>Cancel</span>
              </Button>
            ) : null}
          </div>
        }
      />

      <InventoryFeedback error={actionError} onReload={() => void handleReload()} />

      <Card>
        <CardHeader>
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <CardTitle>Transfer summary</CardTitle>
              <CardDescription>
                Version {transfer.version}
                {transfer.dispatched_at
                  ? ` · Dispatched ${transfer.dispatched_at.slice(0, 19).replace("T", " ")}`
                  : ""}
                {transfer.received_at
                  ? ` · Received ${transfer.received_at.slice(0, 19).replace("T", " ")}`
                  : ""}
              </CardDescription>
            </div>
            <InventoryStatusBadge status={transfer.status} />
          </div>
        </CardHeader>
        <CardContent className="grid grid-cols-1 gap-4 sm:grid-cols-3">
          <div>
            <p className="text-xs font-medium text-muted-foreground">Source</p>
            <p className="font-mono text-sm font-semibold text-foreground">
              {transfer.source_warehouse_code}
            </p>
            {transfer.source_warehouse_name ? (
              <p className="text-xs text-muted-foreground">
                {transfer.source_warehouse_name}
              </p>
            ) : null}
          </div>
          <div>
            <p className="text-xs font-medium text-muted-foreground">Destination</p>
            <p className="font-mono text-sm font-semibold text-foreground">
              {transfer.destination_warehouse_code}
            </p>
            {transfer.destination_warehouse_name ? (
              <p className="text-xs text-muted-foreground">
                {transfer.destination_warehouse_name}
              </p>
            ) : null}
          </div>
          <div>
            <p className="text-xs font-medium text-muted-foreground">Notes</p>
            <p className="text-sm text-foreground">{transfer.notes ?? "—"}</p>
          </div>
        </CardContent>
      </Card>

      {isDraft && isEditingDraft ? (
        <Card>
          <CardHeader>
            <CardTitle>Edit draft transfer</CardTitle>
            <CardDescription>
              Update notes and lines before dispatch. Saves with version {transfer.version}.
            </CardDescription>
          </CardHeader>
          <CardContent>
            <form onSubmit={(e) => void handleSaveDraft(e)} className="space-y-4">
              <div className="space-y-1.5">
                <Label htmlFor="draft-transfer-notes">Notes</Label>
                <Input
                  id="draft-transfer-notes"
                  value={draftNotes}
                  onChange={(e) => setDraftNotes(e.target.value)}
                  maxLength={500}
                />
              </div>

              <div className="space-y-2">
                <div className="flex items-center justify-between gap-2">
                  <p className="text-sm font-medium text-foreground">Lines</p>
                  <Button
                    type="button"
                    variant="outline"
                    size="sm"
                    onClick={() =>
                      setDraftLines((prev) => [
                        ...prev,
                        { product_id: "", quantity: "1.0000" },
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
                    className="grid grid-cols-1 gap-2 rounded-md border border-border bg-surface-subtle p-2.5 sm:grid-cols-[1fr_7.5rem_auto] sm:items-end"
                  >
                    <div className="space-y-1">
                      <Label htmlFor={`edit-line-product-${index}`} className="text-xs">
                        Product
                      </Label>
                      {canReadProducts && goodProducts.length > 0 ? (
                        <Select
                          id={`edit-line-product-${index}`}
                          value={line.product_id}
                          onChange={(e) =>
                            setDraftLines((prev) =>
                              prev.map((row, idx) =>
                                idx === index
                                  ? { ...row, product_id: e.target.value }
                                  : row
                              )
                            )
                          }
                          required
                        >
                          <option value="">Select product…</option>
                          {goodProducts.map((prod) => (
                            <option key={prod.id} value={prod.id}>
                              {prod.sku} — {prod.name}
                            </option>
                          ))}
                        </Select>
                      ) : (
                        <Input
                          id={`edit-line-product-${index}`}
                          value={line.product_id}
                          onChange={(e) =>
                            setDraftLines((prev) =>
                              prev.map((row, idx) =>
                                idx === index
                                  ? { ...row, product_id: e.target.value }
                                  : row
                              )
                            )
                          }
                          required
                        />
                      )}
                    </div>

                    <div className="space-y-1">
                      <Label htmlFor={`edit-line-qty-${index}`} className="text-xs">
                        Quantity
                      </Label>
                      <Input
                        id={`edit-line-qty-${index}`}
                        type="text"
                        inputMode="decimal"
                        value={line.quantity}
                        onChange={(e) =>
                          setDraftLines((prev) =>
                            prev.map((row, idx) =>
                              idx === index ? { ...row, quantity: e.target.value } : row
                            )
                          )
                        }
                        required
                      />
                    </div>

                    <Button
                      type="button"
                      variant="ghost"
                      size="icon"
                      disabled={draftLines.length <= 1}
                      onClick={() =>
                        setDraftLines((prev) =>
                          prev.length > 1 ? prev.filter((_, i) => i !== index) : prev
                        )
                      }
                      aria-label={`Remove line ${index + 1}`}
                    >
                      <Trash2 className="h-4 w-4" aria-hidden="true" />
                    </Button>
                  </div>
                ))}
              </div>

              <div className="flex flex-wrap justify-end gap-2">
                <Button
                  type="button"
                  variant="outline"
                  onClick={() => resetDraftState(transfer)}
                >
                  Cancel
                </Button>
                <Button type="submit" disabled={updateMutation.isPending}>
                  {updateMutation.isPending ? "Saving..." : "Save changes"}
                </Button>
              </div>
            </form>
          </CardContent>
        </Card>
      ) : (
        <DataTable
          ariaLabel="Transfer lines"
          columns={lineColumns}
          rows={transfer.lines}
          rowKey={(row) => row.id}
        />
      )}

      <ConfirmDialog
        open={confirmAction !== null}
        onClose={() => setConfirmAction(null)}
        onConfirm={() => void handleConfirmedTransition()}
        title={
          confirmAction === "dispatch"
            ? "Dispatch stock transfer"
            : confirmAction === "receive"
              ? "Receive stock transfer"
              : "Cancel stock transfer"
        }
        description={
          confirmAction === "dispatch"
            ? `Dispatch ${transfer.transfer_number}? This deducts stock from ${transfer.source_warehouse_code} and moves the transfer into transit.`
            : confirmAction === "receive"
              ? `Receive ${transfer.transfer_number} at ${transfer.destination_warehouse_code}? This adds stock into destination balance and ledger.`
              : isInTransit
                ? `Cancel in-transit transfer ${transfer.transfer_number}? This restores stock to ${transfer.source_warehouse_code}.`
                : `Cancel draft transfer ${transfer.transfer_number}?`
        }
        confirmLabel={
          confirmAction === "dispatch"
            ? "Dispatch transfer"
            : confirmAction === "receive"
              ? "Confirm receipt"
              : "Cancel transfer"
        }
        variant={confirmAction === "cancel" ? "danger" : "primary"}
        loading={transitionPending}
      />
    </div>
  );
}
