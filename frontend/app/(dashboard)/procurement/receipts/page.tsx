"use client";

import { Download, PackageCheck, Plus, Trash2 } from "lucide-react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useState, type FormEvent } from "react";

import { downloadCsvFile } from "@/components/inventory/inventory-helpers";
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
import { DataTable, type DataTableColumn } from "@/components/ui/data-table";
import { EmptyState } from "@/components/ui/empty-state";
import { ErrorState } from "@/components/ui/error-state";
import { FilterToolbar } from "@/components/ui/filter-toolbar";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { ConfirmDialog, Modal } from "@/components/ui/modal";
import { Pagination } from "@/components/ui/pagination";
import { SearchField } from "@/components/ui/search-field";
import { Select } from "@/components/ui/select";
import { useAuth } from "@/hooks/use-auth";
import {
  useCreateGoodsReceipt,
  useDeleteGoodsReceipt,
  useGoodsReceipts,
  usePurchaseOrderDetail,
  usePurchaseOrders,
} from "@/hooks/use-procurement";
import { exportGoodsReceiptsCsv } from "@/services/procurement";
import { toast } from "@/stores/toast-store";
import type { GoodsReceiptRead } from "@/types/procurement";

const PAGE_LIMIT = 20;

export default function ProcurementReceiptsPage() {
  return (
    <ProcurementRouteGuard
      permission={PROCUREMENT_PERMS.RECEIPTS_READ}
      title="Procurement — Goods Receipts"
    >
      <Suspense fallback={<div className="p-6 text-sm text-muted-foreground">Loading...</div>}>
        <ReceiptsContent />
      </Suspense>
    </ProcurementRouteGuard>
  );
}

function todayIsoDate(): string {
  return new Date().toISOString().slice(0, 10);
}

function subtractQty4(ordered: string, received: string): string {
  const to4 = (raw: string): bigint => {
    const match = /^(\d+)(?:\.(\d+))?$/.exec(raw.trim());
    if (!match) return BigInt(0);
    const [, i = "0", f = ""] = match;
    return BigInt(i + (f + "0000").slice(0, 4));
  };
  const diff = to4(ordered) - to4(received);
  if (diff <= BigInt(0)) return "0.0000";
  const s = diff.toString().padStart(5, "0");
  return `${s.slice(0, -4)}.${s.slice(-4)}`;
}

function ReceiptsContent() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const preselectedPoId = searchParams.get("po") ?? "";
  const openFromQuery = searchParams.get("new") === "1" && Boolean(preselectedPoId);

  const { hasPermission } = useAuth();
  const canCreate = hasPermission(PROCUREMENT_PERMS.RECEIPTS_CREATE);
  const canExport = hasPermission(PROCUREMENT_PERMS.RECEIPTS_EXPORT);
  const canReadOrders = hasPermission(PROCUREMENT_PERMS.ORDERS_READ);

  const [search, setSearch] = useState("");
  const [statusFilter, setStatusFilter] = useState<string>("all");
  const [offset, setOffset] = useState(0);
  const [pageError, setPageError] = useState<unknown>(null);
  const [isExporting, setIsExporting] = useState(false);

  // Create GRN modal state
  const [modalOpen, setModalOpen] = useState(openFromQuery && canCreate);
  const [selectedPoId, setSelectedPoId] = useState(preselectedPoId);
  const [receivedDate, setReceivedDate] = useState(todayIsoDate);
  const [deliveryRef, setDeliveryRef] = useState("");
  const [notes, setNotes] = useState("");
  const [qtyByPoLine, setQtyByPoLine] = useState<Record<string, string>>({});
  const [modalError, setModalError] = useState<unknown>(null);
  const createKey = useIdempotencyIntent();

  const [deleting, setDeleting] = useState<GoodsReceiptRead | null>(null);

  const receiptsQuery = useGoodsReceipts({
    q: search.trim() || undefined,
    status: statusFilter === "all" ? undefined : statusFilter,
    limit: PAGE_LIMIT,
    offset,
  });

  const eligibleOrdersQuery = usePurchaseOrders(
    { limit: 100 },
    modalOpen && canReadOrders
  );
  const selectedPoDetailQuery = usePurchaseOrderDetail(
    selectedPoId,
    modalOpen && Boolean(selectedPoId) && canReadOrders
  );

  const createMutation = useCreateGoodsReceipt();
  const deleteMutation = useDeleteGoodsReceipt();

  const items = receiptsQuery.data?.items ?? [];
  const total = receiptsQuery.data?.meta.total ?? 0;
  const eligibleOrders = (eligibleOrdersQuery.data?.items ?? []).filter(
    (po) => po.status === "sent" || po.status === "partially_received"
  );
  const selectedPo = selectedPoDetailQuery.data;

  function openCreate() {
    setSelectedPoId(preselectedPoId || "");
    setReceivedDate(todayIsoDate());
    setDeliveryRef("");
    setNotes("");
    setQtyByPoLine({});
    setModalError(null);
    createKey.resetKey();
    setModalOpen(true);
  }

  function closeModal() {
    setModalOpen(false);
    setModalError(null);
  }

  function resolveQtyInput(poLineId: string, orderedQty: string, receivedQty: string): string {
    if (poLineId in qtyByPoLine) {
      return qtyByPoLine[poLineId] ?? "";
    }
    return subtractQty4(orderedQty, receivedQty);
  }

  async function handleCreateSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!selectedPo) return;
    setModalError(null);

    const payloadLines = selectedPo.lines
      .filter((line) => line.product_type !== "service")
      .map((line) => ({
        po_line_id: line.id,
        quantity_received: resolveQtyInput(
          line.id,
          line.quantity,
          line.received_qty
        ).trim(),
      }))
      .filter((line) => compareQty4(String(line.quantity_received), "0") > 0);

    try {
      const created = await createKey.runOnce((key) =>
        createMutation.mutateAsync({
          payload: {
            purchase_order_id: selectedPo.id,
            received_date: receivedDate,
            supplier_delivery_ref: deliveryRef.trim() || null,
            notes: notes.trim() || null,
            lines: payloadLines,
          },
          idempotencyKey: key,
        })
      );
      if (!created) return;
      toast({ title: `Created draft receipt ${created.grn_number}.`, variant: "success" });
      closeModal();
      router.push(`/procurement/receipts/${created.id}`);
    } catch (err) {
      setModalError(err);
    }
  }

  async function handleDelete() {
    if (!deleting) return;
    setPageError(null);
    try {
      await deleteMutation.mutateAsync(deleting.id);
      toast({ title: `Deleted ${deleting.grn_number}.`, variant: "success" });
      setDeleting(null);
    } catch (err) {
      setDeleting(null);
      setPageError(err);
    }
  }

  async function handleExportCsv() {
    setIsExporting(true);
    setPageError(null);
    try {
      const csv = await exportGoodsReceiptsCsv({
        q: search.trim() || undefined,
        status: statusFilter === "all" ? undefined : statusFilter,
      });
      downloadCsvFile(csv, "goods-receipts.csv");
      toast({ title: "Exported goods receipts CSV.", variant: "success" });
    } catch (err) {
      setPageError(err);
    } finally {
      setIsExporting(false);
    }
  }

  const columns: DataTableColumn<GoodsReceiptRead>[] = [
    {
      key: "grn_number",
      header: "GRN #",
      cell: (row) => (
        <Link
          href={`/procurement/receipts/${row.id}`}
          className="font-mono text-xs font-medium text-primary hover:underline"
        >
          {row.grn_number}
        </Link>
      ),
    },
    {
      key: "po_number",
      header: "Purchase Order",
      cell: (row) => (
        <Link
          href={`/procurement/orders/${row.purchase_order_id}`}
          className="font-mono text-xs text-foreground hover:underline"
        >
          {row.po_number}
        </Link>
      ),
    },
    {
      key: "supplier",
      header: "Supplier",
      cell: (row) => (
        <div className="min-w-0">
          <p className="font-medium text-foreground">{row.supplier_name}</p>
          <p className="font-mono text-xs text-muted-foreground">{row.supplier_code}</p>
        </div>
      ),
    },
    {
      key: "warehouse",
      header: "Warehouse",
      cell: (row) => (
        <span className="text-xs text-muted-foreground">
          {row.warehouse_code} ({row.warehouse_name})
        </span>
      ),
    },
    {
      key: "status",
      header: "Status",
      cell: (row) => <ProcurementStatusBadge status={row.status} />,
    },
    {
      key: "received_date",
      header: "Received Date",
      cell: (row) => (
        <span className="text-xs text-muted-foreground">{row.received_date}</span>
      ),
    },
  ];

  if (canCreate) {
    columns.push({
      key: "actions",
      header: "Actions",
      align: "right",
      cell: (row) =>
        row.status === "draft" ? (
          <Button
            type="button"
            variant="ghost"
            size="sm"
            onClick={() => setDeleting(row)}
          >
            <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
            <span>Delete</span>
          </Button>
        ) : (
          <span className="text-xs text-muted-foreground">—</span>
        ),
    });
  }

  return (
    <div className="min-w-0 space-y-6">
      <PageHeader
        breadcrumbs={
          <Breadcrumbs
            items={[
              { label: "Overview", href: "/dashboard" },
              { label: "Goods Receipts" },
            ]}
          />
        }
        title="Goods Receipts"
        description="Partial and full receiving against sent POs, weighted-average costing posts, and returns to supplier."
        actions={
          <div className="flex flex-wrap items-center gap-2">
            {canExport ? (
              <Button
                type="button"
                variant="outline"
                onClick={() => void handleExportCsv()}
                disabled={isExporting}
              >
                <Download className="h-4 w-4" aria-hidden="true" />
                <span>{isExporting ? "Exporting..." : "Export CSV"}</span>
              </Button>
            ) : null}
            {canCreate ? (
              <Button type="button" onClick={openCreate}>
                <Plus className="h-4 w-4" aria-hidden="true" />
                <span>New Goods Receipt</span>
              </Button>
            ) : null}
          </div>
        }
      />

      <ProcurementFeedback error={pageError} onReload={() => void receiptsQuery.refetch()} />

      <FilterToolbar label="Goods receipt filters">
        <div className="min-w-0 flex-1 basis-56">
          <Label htmlFor="grn-search" className="sr-only">
            Search receipts
          </Label>
          <SearchField
            id="grn-search"
            value={search}
            onChange={(e) => {
              setSearch(e.target.value);
              setOffset(0);
            }}
            onClear={() => {
              setSearch("");
              setOffset(0);
            }}
            placeholder="Search GRN #, PO #, or delivery ref..."
          />
        </div>
        <div className="w-full sm:w-44">
          <Label htmlFor="grn-status-filter" className="sr-only">
            Status
          </Label>
          <Select
            id="grn-status-filter"
            aria-label="Filter receipt status"
            value={statusFilter}
            onChange={(e) => {
              setStatusFilter(e.target.value);
              setOffset(0);
            }}
          >
            <option value="all">All statuses</option>
            <option value="draft">Draft</option>
            <option value="posted">Posted</option>
          </Select>
        </div>
      </FilterToolbar>

      {receiptsQuery.isError ? (
        <ErrorState
          title="Unable to load goods receipts"
          message={
            receiptsQuery.error instanceof Error
              ? receiptsQuery.error.message
              : "Failed to fetch goods receipts."
          }
          onRetry={() => void receiptsQuery.refetch()}
        />
      ) : (
        <DataTable
          ariaLabel="Goods Receipts"
          columns={columns}
          rows={items}
          rowKey={(row) => row.id}
          loading={receiptsQuery.isLoading}
          minWidthClassName="min-w-[720px]"
          emptyState={
            <EmptyState
              icon={<PackageCheck className="h-5 w-5" />}
              title="No goods receipts yet"
              description={
                canCreate
                  ? "Receive stock against any sent or partially received purchase order."
                  : "No goods receipts match your current filters."
              }
              action={
                canCreate ? (
                  <Button type="button" onClick={openCreate}>
                    <Plus className="h-4 w-4" aria-hidden="true" />
                    <span>New Goods Receipt</span>
                  </Button>
                ) : undefined
              }
            />
          }
          footer={
            total > 0 ? (
              <Pagination
                limit={PAGE_LIMIT}
                offset={offset}
                total={total}
                visibleCount={items.length}
                itemLabel="goods receipts"
                onOffsetChange={setOffset}
              />
            ) : undefined
          }
        />
      )}

      <Modal
        open={modalOpen}
        onClose={closeModal}
        title="New Goods Receipt"
        description="Draft a receipt against a sent or partially received PO."
        className="max-w-3xl"
      >
        <form onSubmit={(event) => void handleCreateSubmit(event)} className="space-y-4">
          <ProcurementFeedback error={modalError} />

          <div className="max-h-[65vh] space-y-4 overflow-y-auto pr-1">
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
              <div className="space-y-1.5 sm:col-span-2">
                <Label htmlFor="grn-po">Purchase Order *</Label>
                <Select
                  id="grn-po"
                  value={selectedPoId}
                  onChange={(e) => {
                    setSelectedPoId(e.target.value);
                    setQtyByPoLine({});
                  }}
                  required
                >
                  <option value="">Select eligible PO...</option>
                  {eligibleOrders.map((po) => (
                    <option key={po.id} value={po.id}>
                      {po.po_number} — {po.supplier_name} ({po.warehouse_code}) ·{" "}
                      {formatMoney(po.grand_total, po.currency)}
                    </option>
                  ))}
                </Select>
              </div>

              <div className="space-y-1.5">
                <Label htmlFor="grn-date">Received Date *</Label>
                <Input
                  id="grn-date"
                  type="date"
                  value={receivedDate}
                  onChange={(e) => setReceivedDate(e.target.value)}
                  required
                />
              </div>

              <div className="space-y-1.5">
                <Label htmlFor="grn-ref">Supplier Delivery Ref</Label>
                <Input
                  id="grn-ref"
                  value={deliveryRef}
                  onChange={(e) => setDeliveryRef(e.target.value)}
                  maxLength={100}
                  placeholder="DN-2026-441"
                />
              </div>

              <div className="space-y-1.5 sm:col-span-2">
                <Label htmlFor="grn-notes">Notes</Label>
                <Input
                  id="grn-notes"
                  value={notes}
                  onChange={(e) => setNotes(e.target.value)}
                  maxLength={2000}
                />
              </div>
            </div>

            {selectedPo ? (
              <div className="space-y-2">
                <Label>PO Lines to Receive</Label>
                {selectedPo.lines.map((line) => {
                  const isService = line.product_type === "service";
                  const maxRec = computeMaxReceivableQty(
                    line.quantity,
                    line.over_receipt_tolerance_pct
                  );
                  const remaining = subtractQty4(line.quantity, line.received_qty);
                  const qtyInput = resolveQtyInput(
                    line.id,
                    line.quantity,
                    line.received_qty
                  );
                  const serverLineError = matchLineErrorBySku(modalError, line.sku);
                  const exceedsClient =
                    !isService &&
                    qtyInput.trim() !== "" &&
                    compareQty4(qtyInput, subtractQty4(maxRec, line.received_qty)) > 0;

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
                        {!isService ? (
                          <p className="text-xs text-muted-foreground tabular-nums">
                            Ordered: {line.quantity} · Prev received: {line.received_qty} ·
                            Remaining: {remaining} · Max allowed ({line.over_receipt_tolerance_pct}% tol): {maxRec}
                          </p>
                        ) : null}
                        {serverLineError ? (
                          <p role="alert" className="text-xs font-medium text-destructive">
                            {serverLineError}
                          </p>
                        ) : exceedsClient ? (
                          <p className="text-xs font-medium text-destructive">
                            Quantity exceeds maximum receivable limit ({maxRec}).
                          </p>
                        ) : null}
                      </div>

                      {!isService ? (
                        <div className="w-full sm:w-36">
                          <Label htmlFor={`grn-qty-${line.id}`} className="sr-only">
                            Receive quantity for {line.sku}
                          </Label>
                          <Input
                            id={`grn-qty-${line.id}`}
                            type="number"
                            step="0.0001"
                            min="0"
                            value={qtyInput}
                            onChange={(e) =>
                              setQtyByPoLine((prev) => ({
                                ...prev,
                                [line.id]: e.target.value,
                              }))
                            }
                            aria-invalid={Boolean(serverLineError || exceedsClient)}
                          />
                        </div>
                      ) : null}
                    </div>
                  );
                })}
              </div>
            ) : null}
          </div>

          <div className="flex flex-wrap justify-end gap-2 border-t border-border pt-4">
            <Button type="button" variant="outline" onClick={closeModal}>
              Cancel
            </Button>
            <Button type="submit" disabled={!selectedPo || createMutation.isPending}>
              Create draft receipt
            </Button>
          </div>
        </form>
      </Modal>

      <ConfirmDialog
        open={Boolean(deleting)}
        onClose={() => setDeleting(null)}
        onConfirm={() => void handleDelete()}
        title="Delete draft receipt"
        description={
          deleting ? `Delete draft receipt ${deleting.grn_number}?` : ""
        }
        confirmLabel="Delete draft"
        variant="danger"
        loading={deleteMutation.isPending}
      />
    </div>
  );
}
