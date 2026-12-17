"use client";

import { Download, Plus, ShoppingBag, Trash2 } from "lucide-react";
import Link from "next/link";
import { useState, type FormEvent } from "react";

import { downloadCsvFile } from "@/components/inventory/inventory-helpers";
import { PageHeader } from "@/components/layout/page-header";
import {
  PROCUREMENT_PERMS,
  ProcurementFeedback,
  ProcurementStatusBadge,
} from "@/components/procurement/procurement-helpers";
import { ProcurementRouteGuard } from "@/components/procurement/procurement-route-guard";
import {
  computeDecimalLineTotal,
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
import { useWarehouses } from "@/hooks/use-inventory";
import {
  useCreatePurchaseOrder,
  useDeletePurchaseOrder,
  usePurchaseOrders,
  useSuppliers,
} from "@/hooks/use-procurement";
import { useProducts } from "@/hooks/use-sales";
import { exportPurchaseOrdersCsv } from "@/services/procurement";
import { parseSalesFormError } from "@/services/sales";
import { toast } from "@/stores/toast-store";
import type {
  PurchaseOrderLineInput,
  PurchaseOrderRead,
} from "@/types/procurement";

const PAGE_LIMIT = 20;

export default function ProcurementOrdersPage() {
  return (
    <ProcurementRouteGuard
      permission={PROCUREMENT_PERMS.ORDERS_READ}
      title="Procurement — Purchase Orders"
    >
      <OrdersContent />
    </ProcurementRouteGuard>
  );
}

function OrdersContent() {
  const { hasPermission } = useAuth();
  const canReadAll = hasPermission(PROCUREMENT_PERMS.ORDERS_READ_ALL);
  const canCreate = hasPermission(PROCUREMENT_PERMS.ORDERS_CREATE);
  const canUpdate = hasPermission(PROCUREMENT_PERMS.ORDERS_UPDATE);
  const canExport = hasPermission(PROCUREMENT_PERMS.ORDERS_EXPORT);
  const canReadSuppliers = hasPermission(PROCUREMENT_PERMS.SUPPLIERS_READ);
  const canReadWarehouses = hasPermission("inventory:warehouses:read");
  const canReadProducts = hasPermission("sales:products:read");

  const [search, setSearch] = useState("");
  const [statusFilter, setStatusFilter] = useState<string>("all");
  const [offset, setOffset] = useState(0);
  const [pageError, setPageError] = useState<unknown>(null);
  const [isExporting, setIsExporting] = useState(false);

  // Create modal state
  const [modalOpen, setModalOpen] = useState(false);
  const [supplierId, setSupplierId] = useState("");
  const [warehouseId, setWarehouseId] = useState("");
  const [currency, setCurrency] = useState("USD");
  const [paymentTermsDays, setPaymentTermsDays] = useState("30");
  const [expectedDeliveryDate, setExpectedDeliveryDate] = useState("");
  const [notes, setNotes] = useState("");
  const [lines, setLines] = useState<PurchaseOrderLineInput[]>([
    {
      product_id: "",
      quantity: "1",
      unit_cost: "0.00",
      discount_pct: "0.00",
      over_receipt_tolerance_pct: null,
    },
  ]);
  const [modalError, setModalError] = useState<unknown>(null);
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});
  const createKey = useIdempotencyIntent();

  const [deleting, setDeleting] = useState<PurchaseOrderRead | null>(null);

  const listParams = {
    q: search.trim() || undefined,
    status: statusFilter === "all" ? undefined : statusFilter,
    limit: PAGE_LIMIT,
    offset,
  };

  const ordersQuery = usePurchaseOrders(listParams);
  const suppliersQuery = useSuppliers(
    { is_active: true, limit: 100 },
    modalOpen && canReadSuppliers
  );
  const warehousesQuery = useWarehouses(
    { is_active: true, limit: 100 },
    modalOpen && canReadWarehouses
  );
  const productsQuery = useProducts(
    { is_active: true, limit: 100 },
    modalOpen && canReadProducts
  );

  const createMutation = useCreatePurchaseOrder();
  const deleteMutation = useDeletePurchaseOrder();

  const items = ordersQuery.data?.items ?? [];
  const total = ordersQuery.data?.meta.total ?? 0;
  const suppliers = suppliersQuery.data?.items ?? [];
  const warehouses = warehousesQuery.data?.items ?? [];
  const products = productsQuery.data?.items ?? [];

  function openCreate() {
    setSupplierId("");
    setWarehouseId("");
    setCurrency("USD");
    setPaymentTermsDays("30");
    setExpectedDeliveryDate("");
    setNotes("");
    setLines([
      {
        product_id: "",
        quantity: "1",
        unit_cost: "0.00",
        discount_pct: "0.00",
        over_receipt_tolerance_pct: null,
      },
    ]);
    setModalError(null);
    setFieldErrors({});
    createKey.resetKey();
    setModalOpen(true);
  }

  function handleSupplierChange(nextSupplierId: string) {
    setSupplierId(nextSupplierId);
    const matched = suppliers.find((s) => s.id === nextSupplierId);
    if (matched) {
      setCurrency(matched.currency);
      setPaymentTermsDays(String(matched.payment_terms_days));
    }
  }

  function updateLine(index: number, patch: Partial<PurchaseOrderLineInput>) {
    setLines((prev) =>
      prev.map((line, i) => (i === index ? { ...line, ...patch } : line))
    );
  }

  function addLine() {
    setLines((prev) => [
      ...prev,
      {
        product_id: "",
        quantity: "1",
        unit_cost: "0.00",
        discount_pct: "0.00",
        over_receipt_tolerance_pct: null,
      },
    ]);
  }

  function removeLine(index: number) {
    setLines((prev) => (prev.length > 1 ? prev.filter((_, i) => i !== index) : prev));
  }

  async function handleCreateSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setModalError(null);
    setFieldErrors({});

    if (!supplierId || !warehouseId) {
      setFieldErrors({ header: "Select both supplier and receiving warehouse." });
      return;
    }
    if (lines.some((l) => !l.product_id)) {
      setFieldErrors({ lines: "Select a product on every line." });
      return;
    }

    const parsedTerms = Number.parseInt(paymentTermsDays, 10);
    try {
      const created = await createKey.runOnce((key) =>
        createMutation.mutateAsync({
          payload: {
            supplier_id: supplierId,
            warehouse_id: warehouseId,
            currency: currency.trim().toUpperCase() || null,
            payment_terms_days: Number.isNaN(parsedTerms) ? null : parsedTerms,
            expected_delivery_date: expectedDeliveryDate || null,
            notes: notes.trim() || null,
            lines: lines.map((line) => ({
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
          },
          idempotencyKey: key,
        })
      );
      if (!created) return;
      toast({ title: `Created purchase order ${created.po_number}.`, variant: "success" });
      setModalOpen(false);
    } catch (err) {
      setModalError(err);
      setFieldErrors(parseSalesFormError(err).fieldErrors);
    }
  }

  async function handleDelete() {
    if (!deleting) return;
    setPageError(null);
    try {
      await deleteMutation.mutateAsync(deleting.id);
      toast({ title: `Deleted ${deleting.po_number}.`, variant: "success" });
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
      const csv = await exportPurchaseOrdersCsv({
        q: search.trim() || undefined,
        status: statusFilter === "all" ? undefined : statusFilter,
      });
      downloadCsvFile(csv, "purchase-orders.csv");
      toast({ title: "Exported purchase orders CSV.", variant: "success" });
    } catch (err) {
      setPageError(err);
    } finally {
      setIsExporting(false);
    }
  }

  const columns: DataTableColumn<PurchaseOrderRead>[] = [
    {
      key: "po_number",
      header: "PO #",
      cell: (row) => (
        <Link
          href={`/procurement/orders/${row.id}`}
          className="font-mono text-xs font-medium text-primary hover:underline"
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
      key: "grand_total",
      header: "Total",
      align: "right",
      cell: (row) => (
        <span className="font-medium tabular-nums">
          {formatMoney(row.grand_total, row.currency)}
        </span>
      ),
    },
    {
      key: "expected_delivery_date",
      header: "Expected Delivery",
      cell: (row) => (
        <span className="text-xs text-muted-foreground">
          {row.expected_delivery_date ?? "—"}
        </span>
      ),
    },
  ];

  if (canCreate || canUpdate) {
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
              { label: "Purchase Orders" },
            ]}
          />
        }
        title="Purchase Orders"
        description="Supplier purchase commitments with approval, send, partial receiving, cancel, and close lifecycles."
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
                <span>New Purchase Order</span>
              </Button>
            ) : null}
          </div>
        }
      />

      {!canReadAll ? (
        <div
          role="note"
          className="rounded-lg border border-border bg-surface-subtle px-4 py-2.5 text-xs text-muted-foreground"
        >
          Showing only purchase orders you created (own-record scope).
        </div>
      ) : null}

      <ProcurementFeedback error={pageError} onReload={() => void ordersQuery.refetch()} />

      <FilterToolbar label="Purchase order filters">
        <div className="min-w-0 flex-1 basis-56">
          <Label htmlFor="po-search" className="sr-only">
            Search purchase orders
          </Label>
          <SearchField
            id="po-search"
            value={search}
            onChange={(e) => {
              setSearch(e.target.value);
              setOffset(0);
            }}
            onClear={() => {
              setSearch("");
              setOffset(0);
            }}
            placeholder="Search PO number or supplier..."
          />
        </div>
        <div className="w-full sm:w-52">
          <Label htmlFor="po-status-filter" className="sr-only">
            Status
          </Label>
          <Select
            id="po-status-filter"
            aria-label="Filter PO status"
            value={statusFilter}
            onChange={(e) => {
              setStatusFilter(e.target.value);
              setOffset(0);
            }}
          >
            <option value="all">All statuses</option>
            <option value="draft">Draft</option>
            <option value="approved">Approved</option>
            <option value="sent">Sent</option>
            <option value="partially_received">Partially received</option>
            <option value="received">Received</option>
            <option value="cancelled">Cancelled</option>
            <option value="closed">Closed</option>
          </Select>
        </div>
      </FilterToolbar>

      {ordersQuery.isError ? (
        <ErrorState
          title="Unable to load purchase orders"
          message={
            ordersQuery.error instanceof Error
              ? ordersQuery.error.message
              : "Failed to fetch purchase orders."
          }
          onRetry={() => void ordersQuery.refetch()}
        />
      ) : (
        <DataTable
          ariaLabel="Purchase Orders"
          columns={columns}
          rows={items}
          rowKey={(row) => row.id}
          loading={ordersQuery.isLoading}
          minWidthClassName="min-w-[740px]"
          emptyState={
            <EmptyState
              icon={<ShoppingBag className="h-5 w-5" />}
              title="No purchase orders"
              description={
                canCreate
                  ? "Create a purchase order directly or convert an approved requisition."
                  : "No purchase orders match your current filters."
              }
              action={
                canCreate ? (
                  <Button type="button" onClick={openCreate}>
                    <Plus className="h-4 w-4" aria-hidden="true" />
                    <span>New Purchase Order</span>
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
                itemLabel="purchase orders"
                onOffsetChange={setOffset}
              />
            ) : undefined
          }
        />
      )}

      <Modal
        open={modalOpen}
        onClose={() => setModalOpen(false)}
        title="New Purchase Order"
        description="Draft a supplier order before approval and dispatch."
        className="max-w-3xl"
      >
        <form onSubmit={(event) => void handleCreateSubmit(event)} className="space-y-4">
          <ProcurementFeedback error={modalError} />
          {fieldErrors.header ? (
            <p className="text-xs text-destructive">{fieldErrors.header}</p>
          ) : null}
          {fieldErrors.lines ? (
            <p className="text-xs text-destructive">{fieldErrors.lines}</p>
          ) : null}

          <div className="max-h-[65vh] space-y-4 overflow-y-auto pr-1">
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
              <div className="space-y-1.5">
                <Label htmlFor="po-supplier">Supplier *</Label>
                <Select
                  id="po-supplier"
                  value={supplierId}
                  onChange={(e) => handleSupplierChange(e.target.value)}
                  required
                >
                  <option value="">Select supplier...</option>
                  {suppliers.map((sup) => (
                    <option key={sup.id} value={sup.id}>
                      {sup.code} — {sup.name} ({sup.currency})
                    </option>
                  ))}
                </Select>
              </div>

              <div className="space-y-1.5">
                <Label htmlFor="po-warehouse">Receiving Warehouse *</Label>
                <Select
                  id="po-warehouse"
                  value={warehouseId}
                  onChange={(e) => setWarehouseId(e.target.value)}
                  required
                >
                  <option value="">Select warehouse...</option>
                  {warehouses.map((wh) => (
                    <option key={wh.id} value={wh.id}>
                      {wh.code} — {wh.name}
                    </option>
                  ))}
                </Select>
              </div>

              <div className="space-y-1.5">
                <Label htmlFor="po-currency">Currency *</Label>
                <Input
                  id="po-currency"
                  value={currency}
                  onChange={(e) => setCurrency(e.target.value.toUpperCase())}
                  maxLength={3}
                  required
                />
              </div>

              <div className="space-y-1.5">
                <Label htmlFor="po-terms">Payment Terms (days)</Label>
                <Input
                  id="po-terms"
                  type="number"
                  min={0}
                  max={3650}
                  value={paymentTermsDays}
                  onChange={(e) => setPaymentTermsDays(e.target.value)}
                />
              </div>

              <div className="space-y-1.5">
                <Label htmlFor="po-delivery">Expected Delivery</Label>
                <Input
                  id="po-delivery"
                  type="date"
                  value={expectedDeliveryDate}
                  onChange={(e) => setExpectedDeliveryDate(e.target.value)}
                />
              </div>

              <div className="space-y-1.5">
                <Label htmlFor="po-notes">Notes</Label>
                <Input
                  id="po-notes"
                  value={notes}
                  onChange={(e) => setNotes(e.target.value)}
                  maxLength={2000}
                />
              </div>
            </div>

            <div className="space-y-2">
              <div className="flex items-center justify-between gap-2">
                <Label>Order Lines</Label>
                <Button type="button" variant="outline" size="sm" onClick={addLine}>
                  <Plus className="h-3.5 w-3.5" aria-hidden="true" />
                  <span>Add line</span>
                </Button>
              </div>

              {lines.map((line, index) => {
                const selectedProduct = products.find((p) => p.id === line.product_id);
                const lineTotal = computeDecimalLineTotal(
                  String(line.quantity),
                  String(line.unit_cost),
                  String(line.discount_pct ?? "0")
                );
                return (
                  <div
                    key={index}
                    className="space-y-3 rounded-lg border border-border bg-surface-subtle p-3"
                  >
                    <div className="grid grid-cols-1 gap-3 sm:grid-cols-12">
                      <div className="space-y-1 sm:col-span-4">
                        <Label htmlFor={`po-line-prod-${index}`}>Product *</Label>
                        <Select
                          id={`po-line-prod-${index}`}
                          value={line.product_id}
                          onChange={(e) => updateLine(index, { product_id: e.target.value })}
                          required
                        >
                          <option value="">Select product...</option>
                          {products.map((prod) => (
                            <option key={prod.id} value={prod.id}>
                              {prod.sku} — {prod.name} ({prod.product_type})
                            </option>
                          ))}
                        </Select>
                        {selectedProduct?.product_type === "service" ? (
                          <Badge variant="secondary">Service — Not receivable</Badge>
                        ) : null}
                      </div>

                      <div className="space-y-1 sm:col-span-2">
                        <Label htmlFor={`po-line-qty-${index}`}>Qty *</Label>
                        <Input
                          id={`po-line-qty-${index}`}
                          type="number"
                          step="0.0001"
                          min="0.0001"
                          value={line.quantity}
                          onChange={(e) => updateLine(index, { quantity: e.target.value })}
                          required
                        />
                      </div>

                      <div className="space-y-1 sm:col-span-2">
                        <Label htmlFor={`po-line-cost-${index}`}>Unit Cost *</Label>
                        <Input
                          id={`po-line-cost-${index}`}
                          type="number"
                          step="0.0001"
                          min="0"
                          value={line.unit_cost}
                          onChange={(e) => updateLine(index, { unit_cost: e.target.value })}
                          required
                        />
                      </div>

                      <div className="space-y-1 sm:col-span-2">
                        <Label htmlFor={`po-line-disc-${index}`}>Disc %</Label>
                        <Input
                          id={`po-line-disc-${index}`}
                          type="number"
                          step="0.01"
                          min="0"
                          max="100"
                          value={line.discount_pct ?? "0.00"}
                          onChange={(e) => updateLine(index, { discount_pct: e.target.value })}
                        />
                      </div>

                      <div className="space-y-1 sm:col-span-2">
                        <Label htmlFor={`po-line-tol-${index}`}>Over-Rec %</Label>
                        <Input
                          id={`po-line-tol-${index}`}
                          type="number"
                          step="0.01"
                          min="0"
                          max="100"
                          placeholder="Org def."
                          value={line.over_receipt_tolerance_pct ?? ""}
                          onChange={(e) =>
                            updateLine(index, {
                              over_receipt_tolerance_pct: e.target.value || null,
                            })
                          }
                        />
                      </div>
                    </div>

                    <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-muted-foreground">
                      <span>
                        Line total:{" "}
                        <strong className="text-foreground">
                          {formatMoney(lineTotal, currency || "USD")}
                        </strong>
                      </span>
                      {lines.length > 1 ? (
                        <Button
                          type="button"
                          variant="ghost"
                          size="sm"
                          onClick={() => removeLine(index)}
                        >
                          Remove line
                        </Button>
                      ) : null}
                    </div>
                  </div>
                );
              })}
            </div>
          </div>

          <div className="flex flex-wrap justify-end gap-2 border-t border-border pt-4">
            <Button type="button" variant="outline" onClick={() => setModalOpen(false)}>
              Cancel
            </Button>
            <Button type="submit" disabled={createMutation.isPending}>
              Create draft PO
            </Button>
          </div>
        </form>
      </Modal>

      <ConfirmDialog
        open={Boolean(deleting)}
        onClose={() => setDeleting(null)}
        onConfirm={() => void handleDelete()}
        title="Delete draft purchase order"
        description={
          deleting ? `Delete draft purchase order ${deleting.po_number}?` : ""
        }
        confirmLabel="Delete draft"
        variant="danger"
        loading={deleteMutation.isPending}
      />
    </div>
  );
}
