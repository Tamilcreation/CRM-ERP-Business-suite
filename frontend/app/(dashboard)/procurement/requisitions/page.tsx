"use client";

import { ClipboardList, Plus, Trash2 } from "lucide-react";
import Link from "next/link";
import { useState, type FormEvent } from "react";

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
  useCreateRequisition,
  useDeleteRequisition,
  useRequisitions,
  useSuppliers,
} from "@/hooks/use-procurement";
import { useProducts } from "@/hooks/use-sales";
import { parseSalesFormError } from "@/services/sales";
import { toast } from "@/stores/toast-store";
import type {
  PurchaseRequisitionLineInput,
  PurchaseRequisitionRead,
} from "@/types/procurement";

const PAGE_LIMIT = 20;

export default function ProcurementRequisitionsPage() {
  return (
    <ProcurementRouteGuard
      permission={PROCUREMENT_PERMS.REQUISITIONS_READ}
      title="Procurement — Purchase Requisitions"
    >
      <RequisitionsContent />
    </ProcurementRouteGuard>
  );
}

function RequisitionsContent() {
  const { hasPermission } = useAuth();
  const canReadAll = hasPermission(PROCUREMENT_PERMS.REQUISITIONS_READ_ALL);
  const canCreate = hasPermission(PROCUREMENT_PERMS.REQUISITIONS_CREATE);
  const canUpdate = hasPermission(PROCUREMENT_PERMS.REQUISITIONS_UPDATE);
  const canReadSuppliers = hasPermission(PROCUREMENT_PERMS.SUPPLIERS_READ);
  const canReadWarehouses = hasPermission("inventory:warehouses:read");
  const canReadProducts = hasPermission("sales:products:read");

  const [search, setSearch] = useState("");
  const [statusFilter, setStatusFilter] = useState<string>("all");
  const [offset, setOffset] = useState(0);
  const [pageError, setPageError] = useState<unknown>(null);

  // Create modal state
  const [modalOpen, setModalOpen] = useState(false);
  const [warehouseId, setWarehouseId] = useState("");
  const [currency, setCurrency] = useState("USD");
  const [neededByDate, setNeededByDate] = useState("");
  const [justification, setJustification] = useState("");
  const [lines, setLines] = useState<PurchaseRequisitionLineInput[]>([
    { product_id: "", suggested_supplier_id: null, quantity: "1", estimated_unit_cost: "0.00", notes: "" },
  ]);
  const [modalError, setModalError] = useState<unknown>(null);
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});
  const createKey = useIdempotencyIntent();

  const [deleting, setDeleting] = useState<PurchaseRequisitionRead | null>(null);

  const requisitionsQuery = useRequisitions({
    q: search.trim() || undefined,
    status: statusFilter === "all" ? undefined : statusFilter,
    limit: PAGE_LIMIT,
    offset,
  });

  const productsQuery = useProducts(
    { is_active: true, limit: 100 },
    modalOpen && canReadProducts
  );
  const warehousesQuery = useWarehouses(
    { is_active: true, limit: 100 },
    modalOpen && canReadWarehouses
  );
  const suppliersQuery = useSuppliers(
    { is_active: true, limit: 100 },
    modalOpen && canReadSuppliers
  );

  const createMutation = useCreateRequisition();
  const deleteMutation = useDeleteRequisition();

  const items = requisitionsQuery.data?.items ?? [];
  const total = requisitionsQuery.data?.meta.total ?? 0;
  const products = productsQuery.data?.items ?? [];
  const warehouses = warehousesQuery.data?.items ?? [];
  const suppliers = suppliersQuery.data?.items ?? [];

  function openCreate() {
    setWarehouseId("");
    setCurrency("USD");
    setNeededByDate("");
    setJustification("");
    setLines([
      {
        product_id: "",
        suggested_supplier_id: null,
        quantity: "1",
        estimated_unit_cost: "0.00",
        notes: "",
      },
    ]);
    setModalError(null);
    setFieldErrors({});
    createKey.resetKey();
    setModalOpen(true);
  }

  function closeModal() {
    setModalOpen(false);
    setModalError(null);
    setFieldErrors({});
  }

  function updateLine(index: number, patch: Partial<PurchaseRequisitionLineInput>) {
    setLines((prev) =>
      prev.map((line, i) => (i === index ? { ...line, ...patch } : line))
    );
  }

  function addLine() {
    setLines((prev) => [
      ...prev,
      {
        product_id: "",
        suggested_supplier_id: null,
        quantity: "1",
        estimated_unit_cost: "0.00",
        notes: "",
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

    if (lines.some((line) => !line.product_id)) {
      setFieldErrors({ lines: "Select a product on every line." });
      return;
    }

    try {
      const created = await createKey.runOnce((key) =>
        createMutation.mutateAsync({
          payload: {
            warehouse_id: warehouseId || null,
            currency: currency.trim().toUpperCase() || null,
            needed_by_date: neededByDate || null,
            justification: justification.trim() || null,
            lines: lines.map((line) => ({
              product_id: line.product_id,
              suggested_supplier_id: canReadSuppliers
                ? line.suggested_supplier_id || null
                : undefined,
              quantity: line.quantity,
              estimated_unit_cost: line.estimated_unit_cost ?? "0",
              notes: typeof line.notes === "string" && line.notes.trim() ? line.notes.trim() : null,
            })),
          },
          idempotencyKey: key,
        })
      );
      if (!created) return;
      toast({ title: `Created requisition ${created.pr_number}.`, variant: "success" });
      closeModal();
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
      toast({ title: `Deleted requisition ${deleting.pr_number}.`, variant: "success" });
      setDeleting(null);
    } catch (err) {
      setDeleting(null);
      setPageError(err);
    }
  }

  const columns: DataTableColumn<PurchaseRequisitionRead>[] = [
    {
      key: "pr_number",
      header: "Requisition #",
      cell: (row) => (
        <Link
          href={`/procurement/requisitions/${row.id}`}
          className="font-mono text-xs font-medium text-primary hover:underline"
        >
          {row.pr_number}
        </Link>
      ),
    },
    {
      key: "requester",
      header: "Requester",
      cell: (row) => <span className="text-sm text-foreground">{row.requester_name}</span>,
    },
    {
      key: "warehouse",
      header: "Warehouse",
      cell: (row) => (
        <span className="text-xs text-muted-foreground">
          {row.warehouse_code ? `${row.warehouse_code} (${row.warehouse_name ?? ""})` : "Any"}
        </span>
      ),
    },
    {
      key: "status",
      header: "Status",
      cell: (row) => <ProcurementStatusBadge status={row.status} />,
    },
    {
      key: "estimated_total",
      header: "Estimated Total",
      align: "right",
      cell: (row) => (
        <span className="font-medium tabular-nums">
          {formatMoney(row.estimated_total, row.currency)}
        </span>
      ),
    },
    {
      key: "needed_by_date",
      header: "Needed By",
      cell: (row) => (
        <span className="text-xs text-muted-foreground">
          {row.needed_by_date ?? "—"}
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
              { label: "Purchase Requisitions" },
            ]}
          />
        }
        title="Purchase Requisitions"
        description="Internal purchase requests with single-step approval and purchase order conversion."
        actions={
          canCreate ? (
            <Button type="button" onClick={openCreate}>
              <Plus className="h-4 w-4" aria-hidden="true" />
              <span>New Requisition</span>
            </Button>
          ) : undefined
        }
      />

      {!canReadAll ? (
        <div
          role="note"
          className="rounded-lg border border-border bg-surface-subtle px-4 py-2.5 text-xs text-muted-foreground"
        >
          Showing only your own purchase requisitions. Suggested supplier links are hidden without supplier read access.
        </div>
      ) : null}

      <ProcurementFeedback error={pageError} onReload={() => void requisitionsQuery.refetch()} />

      <FilterToolbar label="Requisition filters">
        <div className="min-w-0 flex-1 basis-56">
          <Label htmlFor="pr-search" className="sr-only">
            Search requisitions
          </Label>
          <SearchField
            id="pr-search"
            value={search}
            onChange={(e) => {
              setSearch(e.target.value);
              setOffset(0);
            }}
            onClear={() => {
              setSearch("");
              setOffset(0);
            }}
            placeholder="Search PR number or requester..."
          />
        </div>
        <div className="w-full sm:w-48">
          <Label htmlFor="pr-status-filter" className="sr-only">
            Status
          </Label>
          <Select
            id="pr-status-filter"
            aria-label="Filter requisition status"
            value={statusFilter}
            onChange={(e) => {
              setStatusFilter(e.target.value);
              setOffset(0);
            }}
          >
            <option value="all">All statuses</option>
            <option value="draft">Draft</option>
            <option value="submitted">Submitted</option>
            <option value="approved">Approved</option>
            <option value="rejected">Rejected</option>
            <option value="converted">Converted</option>
          </Select>
        </div>
      </FilterToolbar>

      {requisitionsQuery.isError ? (
        <ErrorState
          title="Unable to load purchase requisitions"
          message={
            requisitionsQuery.error instanceof Error
              ? requisitionsQuery.error.message
              : "Failed to fetch purchase requisitions."
          }
          onRetry={() => void requisitionsQuery.refetch()}
        />
      ) : (
        <DataTable
          ariaLabel="Purchase Requisitions"
          columns={columns}
          rows={items}
          rowKey={(row) => row.id}
          loading={requisitionsQuery.isLoading}
          minWidthClassName="min-w-[700px]"
          emptyState={
            <EmptyState
              icon={<ClipboardList className="h-5 w-5" />}
              title="No purchase requisitions"
              description={
                canCreate
                  ? "Create a requisition to request stock or service purchases."
                  : "No requisitions match your current filters."
              }
              action={
                canCreate ? (
                  <Button type="button" onClick={openCreate}>
                    <Plus className="h-4 w-4" aria-hidden="true" />
                    <span>New Requisition</span>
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
                itemLabel="requisitions"
                onOffsetChange={setOffset}
              />
            ) : undefined
          }
        />
      )}

      <Modal
        open={modalOpen}
        onClose={closeModal}
        title="New Purchase Requisition"
        description="Draft a purchase request before submitting for approval."
        className="max-w-3xl"
      >
        <form onSubmit={(event) => void handleCreateSubmit(event)} className="space-y-4">
          <ProcurementFeedback error={modalError} />
          {fieldErrors.lines ? (
            <p className="text-xs text-destructive">{fieldErrors.lines}</p>
          ) : null}

          <div className="max-h-[65vh] space-y-4 overflow-y-auto pr-1">
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
              <div className="space-y-1.5">
                <Label htmlFor="pr-warehouse">Warehouse (optional)</Label>
                <Select
                  id="pr-warehouse"
                  value={warehouseId}
                  onChange={(e) => setWarehouseId(e.target.value)}
                >
                  <option value="">Any warehouse</option>
                  {warehouses.map((wh) => (
                    <option key={wh.id} value={wh.id}>
                      {wh.code} — {wh.name}
                    </option>
                  ))}
                </Select>
              </div>

              <div className="space-y-1.5">
                <Label htmlFor="pr-currency">Currency</Label>
                <Input
                  id="pr-currency"
                  value={currency}
                  onChange={(e) => setCurrency(e.target.value.toUpperCase())}
                  maxLength={3}
                  required
                />
              </div>

              <div className="space-y-1.5">
                <Label htmlFor="pr-needed-by">Needed By Date</Label>
                <Input
                  id="pr-needed-by"
                  type="date"
                  value={neededByDate}
                  onChange={(e) => setNeededByDate(e.target.value)}
                />
              </div>
            </div>

            <div className="space-y-1.5">
              <Label htmlFor="pr-justification">Justification</Label>
              <Input
                id="pr-justification"
                value={justification}
                onChange={(e) => setJustification(e.target.value)}
                maxLength={2000}
                placeholder="Restock for Q1 demand..."
              />
            </div>

            <div className="space-y-2">
              <div className="flex items-center justify-between gap-2">
                <Label>Line Items</Label>
                <Button type="button" variant="outline" size="sm" onClick={addLine}>
                  <Plus className="h-3.5 w-3.5" aria-hidden="true" />
                  <span>Add line</span>
                </Button>
              </div>

              {lines.map((line, index) => {
                const selectedProduct = products.find((p) => p.id === line.product_id);
                const estimatedLineTotal = computeDecimalLineTotal(
                  String(line.quantity),
                  String(line.estimated_unit_cost ?? "0")
                );
                return (
                  <div
                    key={index}
                    className="space-y-3 rounded-lg border border-border bg-surface-subtle p-3"
                  >
                    <div className="grid grid-cols-1 gap-3 sm:grid-cols-12">
                      <div className="space-y-1 sm:col-span-5">
                        <Label htmlFor={`pr-line-prod-${index}`}>Product *</Label>
                        <Select
                          id={`pr-line-prod-${index}`}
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
                          <Badge variant="secondary">Service — Not receivable into stock</Badge>
                        ) : null}
                      </div>

                      {canReadSuppliers ? (
                        <div className="space-y-1 sm:col-span-3">
                          <Label htmlFor={`pr-line-sup-${index}`}>Suggested Supplier</Label>
                          <Select
                            id={`pr-line-sup-${index}`}
                            value={line.suggested_supplier_id ?? ""}
                            onChange={(e) =>
                              updateLine(index, {
                                suggested_supplier_id: e.target.value || null,
                              })
                            }
                          >
                            <option value="">None</option>
                            {suppliers.map((sup) => (
                              <option key={sup.id} value={sup.id}>
                                {sup.code} — {sup.name}
                              </option>
                            ))}
                          </Select>
                        </div>
                      ) : null}

                      <div className="space-y-1 sm:col-span-2">
                        <Label htmlFor={`pr-line-qty-${index}`}>Qty *</Label>
                        <Input
                          id={`pr-line-qty-${index}`}
                          type="number"
                          step="0.0001"
                          min="0.0001"
                          value={line.quantity}
                          onChange={(e) => updateLine(index, { quantity: e.target.value })}
                          required
                        />
                      </div>

                      <div className="space-y-1 sm:col-span-2">
                        <Label htmlFor={`pr-line-cost-${index}`}>Est. Unit Cost</Label>
                        <Input
                          id={`pr-line-cost-${index}`}
                          type="number"
                          step="0.0001"
                          min="0"
                          value={line.estimated_unit_cost ?? "0.00"}
                          onChange={(e) =>
                            updateLine(index, { estimated_unit_cost: e.target.value })
                          }
                        />
                      </div>
                    </div>

                    <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-muted-foreground">
                      <span>
                        Line est.:{" "}
                        <strong className="text-foreground">
                          {formatMoney(estimatedLineTotal, currency || "USD")}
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
            <Button type="button" variant="outline" onClick={closeModal}>
              Cancel
            </Button>
            <Button type="submit" disabled={createMutation.isPending}>
              Create draft requisition
            </Button>
          </div>
        </form>
      </Modal>

      <ConfirmDialog
        open={Boolean(deleting)}
        onClose={() => setDeleting(null)}
        onConfirm={() => void handleDelete()}
        title="Delete draft requisition"
        description={
          deleting ? `Delete draft requisition ${deleting.pr_number}?` : ""
        }
        confirmLabel="Delete draft"
        variant="danger"
        loading={deleteMutation.isPending}
      />
    </div>
  );
}
