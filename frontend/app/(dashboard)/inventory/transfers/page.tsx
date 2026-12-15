"use client";

import { ArrowLeftRight, Plus, Trash2 } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";

import {
  INVENTORY_PERMS,
  InventoryStatusBadge,
} from "@/components/inventory/inventory-helpers";
import { InventoryRouteGuard } from "@/components/inventory/inventory-route-guard";
import { PageHeader } from "@/components/layout/page-header";
import { useIdempotencyIntent } from "@/components/sales/sales-helpers";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { Button } from "@/components/ui/button";
import { DataTable, type DataTableColumn } from "@/components/ui/data-table";
import { EmptyState } from "@/components/ui/empty-state";
import { ErrorState } from "@/components/ui/error-state";
import { FilterToolbar } from "@/components/ui/filter-toolbar";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Modal } from "@/components/ui/modal";
import { Pagination } from "@/components/ui/pagination";
import { SearchField } from "@/components/ui/search-field";
import { Select } from "@/components/ui/select";
import { useAuth } from "@/hooks/use-auth";
import {
  useCreateStockTransfer,
  useStockTransfers,
  useWarehouses,
} from "@/hooks/use-inventory";
import { useProducts } from "@/hooks/use-sales";
import { parseSalesApiError, parseSalesFormError } from "@/services/sales";
import { toast } from "@/stores/toast-store";
import type { StockTransfer, StockTransferLineInput } from "@/types/inventory";

const PAGE_LIMIT = 20;

export default function InventoryTransfersPage() {
  return (
    <InventoryRouteGuard
      permission={INVENTORY_PERMS.TRANSFERS_READ}
      title="Inventory — Stock Transfers"
    >
      <StockTransfersContent />
    </InventoryRouteGuard>
  );
}

function StockTransfersContent() {
  const router = useRouter();
  const { hasPermission } = useAuth();
  const canCreate = hasPermission(INVENTORY_PERMS.TRANSFERS_CREATE);
  const canReadWarehouses = hasPermission(INVENTORY_PERMS.WAREHOUSES_READ);
  const canReadProducts = hasPermission("sales:products:read");

  const [search, setSearch] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [offset, setOffset] = useState(0);

  // Create modal state
  const [createOpen, setCreateOpen] = useState(false);
  const [sourceId, setSourceId] = useState("");
  const [destinationId, setDestinationId] = useState("");
  const [notes, setNotes] = useState("");
  const [lines, setLines] = useState<StockTransferLineInput[]>([
    { product_id: "", quantity: "1.0000" },
  ]);
  const [formError, setFormError] = useState<string | null>(null);
  const createKey = useIdempotencyIntent();

  const transfersQuery = useStockTransfers({
    q: search.trim() || undefined,
    status: statusFilter || undefined,
    limit: PAGE_LIMIT,
    offset,
  });
  const warehousesQuery = useWarehouses(
    { is_active: true, limit: 100 },
    canReadWarehouses && (canCreate || createOpen)
  );
  const productsQuery = useProducts(
    { product_type: "good", is_active: true, limit: 100 },
    canCreate && canReadProducts && createOpen
  );
  const createMutation = useCreateStockTransfer();

  const items = transfersQuery.data?.items ?? [];
  const total = transfersQuery.data?.meta.total ?? 0;
  const warehouses = warehousesQuery.data?.items ?? [];
  const goodProducts = productsQuery.data?.items ?? [];

  function openCreateModal() {
    const activeWh = warehouses;
    setSourceId(activeWh[0]?.id ?? "");
    setDestinationId(activeWh[1]?.id ?? "");
    setNotes("");
    setLines([{ product_id: "", quantity: "1.0000" }]);
    setFormError(null);
    createKey.resetKey();
    setCreateOpen(true);
  }

  function addLineRow() {
    setLines((prev) => [...prev, { product_id: "", quantity: "1.0000" }]);
  }

  function removeLineRow(index: number) {
    setLines((prev) => (prev.length > 1 ? prev.filter((_, i) => i !== index) : prev));
  }

  function updateLineRow(
    index: number,
    patch: Partial<StockTransferLineInput>
  ) {
    setLines((prev) =>
      prev.map((row, idx) => (idx === index ? { ...row, ...patch } : row))
    );
  }

  async function handleCreateSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setFormError(null);
    const cleanedLines = lines
      .map((line) => ({
        product_id: line.product_id.trim(),
        quantity: line.quantity.trim(),
      }))
      .filter((line) => line.product_id && line.quantity);

    if (cleanedLines.length === 0) {
      setFormError("Add at least one product line with a valid quantity.");
      return;
    }

    try {
      const created = await createKey.runOnce((key) =>
        createMutation.mutateAsync({
          payload: {
            source_warehouse_id: sourceId,
            destination_warehouse_id: destinationId,
            notes: notes.trim() ? notes.trim() : null,
            lines: cleanedLines,
          },
          idempotencyKey: key,
        })
      );
      if (!created) return;
      setCreateOpen(false);
      toast({
        title: `Created draft transfer ${created.transfer_number}.`,
        variant: "success",
      });
      router.push(`/inventory/transfers/${created.id}`);
    } catch (err) {
      setFormError(parseSalesFormError(err, "Failed to create transfer.").summary);
    }
  }

  const columns: DataTableColumn<StockTransfer>[] = [
    {
      key: "transfer_number",
      header: "Transfer #",
      cell: (row) => (
        <Link
          href={`/inventory/transfers/${row.id}`}
          className="font-mono text-xs font-semibold text-primary underline-offset-4 hover:underline"
        >
          {row.transfer_number}
        </Link>
      ),
    },
    {
      key: "route",
      header: "Route",
      cell: (row) => (
        <div className="min-w-0 text-xs">
          <span className="font-mono font-medium text-foreground">
            {row.source_warehouse_code}
          </span>
          <span className="mx-1.5 text-muted-foreground">→</span>
          <span className="font-mono font-medium text-foreground">
            {row.destination_warehouse_code}
          </span>
          {row.source_warehouse_name && row.destination_warehouse_name ? (
            <p className="truncate text-muted-foreground">
              {row.source_warehouse_name} to {row.destination_warehouse_name}
            </p>
          ) : null}
        </div>
      ),
    },
    {
      key: "status",
      header: "Status",
      cell: (row) => <InventoryStatusBadge status={row.status} />,
    },
    {
      key: "updated_at",
      header: "Updated",
      cell: (row) => (
        <span className="whitespace-nowrap text-xs tabular-nums text-muted-foreground">
          {row.updated_at.slice(0, 10)}
        </span>
      ),
    },
    {
      key: "actions",
      header: "Actions",
      align: "right",
      cell: (row) => (
        <Button variant="outline" size="sm" asChild>
          <Link href={`/inventory/transfers/${row.id}`}>Open</Link>
        </Button>
      ),
    },
  ];

  return (
    <div className="min-w-0 space-y-6">
      <PageHeader
        breadcrumbs={
          <Breadcrumbs
            items={[
              { label: "Overview", href: "/dashboard" },
              { label: "Stock Balances", href: "/inventory" },
              { label: "Transfers" },
            ]}
          />
        }
        title="Stock Transfers"
        description="Two-step inter-warehouse movements (draft, in transit, received, or cancelled)."
        actions={
          canCreate ? (
            <Button type="button" onClick={openCreateModal}>
              <Plus className="h-4 w-4" aria-hidden="true" />
              <span>New Transfer</span>
            </Button>
          ) : undefined
        }
      />

      <FilterToolbar label="Stock transfer filters">
        <div className="min-w-0 flex-1 basis-56">
          <Label htmlFor="transfer-search" className="sr-only">
            Search transfers
          </Label>
          <SearchField
            id="transfer-search"
            value={search}
            onChange={(e) => {
              setSearch(e.target.value);
              setOffset(0);
            }}
            onClear={() => {
              setSearch("");
              setOffset(0);
            }}
            placeholder="Search transfer number or warehouse..."
          />
        </div>

        <div className="w-full sm:w-44">
          <Label htmlFor="transfer-status-filter" className="sr-only">
            Status
          </Label>
          <Select
            id="transfer-status-filter"
            value={statusFilter}
            onChange={(e) => {
              setStatusFilter(e.target.value);
              setOffset(0);
            }}
          >
            <option value="">All statuses</option>
            <option value="draft">Draft</option>
            <option value="in_transit">In transit</option>
            <option value="received">Received</option>
            <option value="cancelled">Cancelled</option>
          </Select>
        </div>
      </FilterToolbar>

      {transfersQuery.isError ? (
        <ErrorState
          title="Unable to load transfers"
          message={parseSalesApiError(transfersQuery.error, "Failed to load transfers.")}
          onRetry={() => void transfersQuery.refetch()}
        />
      ) : (
        <DataTable
          ariaLabel="Stock transfers"
          columns={columns}
          rows={items}
          rowKey={(row) => row.id}
          loading={transfersQuery.isLoading}
          emptyState={
            <EmptyState
              title="No stock transfers found"
              description="Create a draft stock transfer to move inventory between warehouses."
              icon={<ArrowLeftRight className="h-5 w-5" />}
            />
          }
          footer={
            total > 0 ? (
              <Pagination
                total={total}
                offset={offset}
                limit={PAGE_LIMIT}
                visibleCount={items.length}
                itemLabel="transfers"
                onOffsetChange={setOffset}
              />
            ) : undefined
          }
        />
      )}

      <Modal
        open={createOpen}
        onClose={() => setCreateOpen(false)}
        title="New stock transfer"
        description="Draft a transfer between two active warehouses before dispatching."
      >
        <form onSubmit={(e) => void handleCreateSubmit(e)} className="space-y-4">
          {formError ? (
            <div
              role="alert"
              className="rounded-md border border-danger-border bg-danger-subtle px-3 py-2 text-sm text-danger-subtle-foreground"
            >
              {formError}
            </div>
          ) : null}

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <div className="space-y-1.5">
              <Label htmlFor="tr-source">Source warehouse</Label>
              <Select
                id="tr-source"
                value={sourceId}
                onChange={(e) => setSourceId(e.target.value)}
                required
              >
                <option value="">Select source…</option>
                {warehouses.map((wh) => (
                  <option key={wh.id} value={wh.id}>
                    {wh.code} — {wh.name}
                  </option>
                ))}
              </Select>
            </div>

            <div className="space-y-1.5">
              <Label htmlFor="tr-destination">Destination warehouse</Label>
              <Select
                id="tr-destination"
                value={destinationId}
                onChange={(e) => setDestinationId(e.target.value)}
                required
              >
                <option value="">Select destination…</option>
                {warehouses.map((wh) => (
                  <option key={wh.id} value={wh.id}>
                    {wh.code} — {wh.name}
                  </option>
                ))}
              </Select>
            </div>

            <div className="space-y-1.5 sm:col-span-2">
              <Label htmlFor="tr-notes">Notes (optional)</Label>
              <Input
                id="tr-notes"
                value={notes}
                onChange={(e) => setNotes(e.target.value)}
                maxLength={500}
                placeholder="Replenishment request"
              />
            </div>
          </div>

          <div className="space-y-2 border-t border-border pt-3">
            <div className="flex items-center justify-between gap-2">
              <p className="text-sm font-medium text-foreground">Transfer lines</p>
              <Button type="button" variant="outline" size="sm" onClick={addLineRow}>
                <Plus className="h-3.5 w-3.5" aria-hidden="true" />
                <span>Add line</span>
              </Button>
            </div>

            {lines.map((line, index) => (
              <div
                key={index}
                className="grid grid-cols-1 gap-2 rounded-md border border-border bg-surface-subtle p-2.5 sm:grid-cols-[1fr_7.5rem_auto] sm:items-end"
              >
                <div className="space-y-1">
                  <Label htmlFor={`tr-line-product-${index}`} className="text-xs">
                    Product
                  </Label>
                  {canReadProducts && goodProducts.length > 0 ? (
                    <Select
                      id={`tr-line-product-${index}`}
                      value={line.product_id}
                      onChange={(e) =>
                        updateLineRow(index, { product_id: e.target.value })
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
                      id={`tr-line-product-${index}`}
                      value={line.product_id}
                      onChange={(e) =>
                        updateLineRow(index, { product_id: e.target.value })
                      }
                      placeholder="Product UUID"
                      required
                    />
                  )}
                </div>

                <div className="space-y-1">
                  <Label htmlFor={`tr-line-qty-${index}`} className="text-xs">
                    Qty
                  </Label>
                  <Input
                    id={`tr-line-qty-${index}`}
                    type="text"
                    inputMode="decimal"
                    value={line.quantity}
                    onChange={(e) =>
                      updateLineRow(index, { quantity: e.target.value })
                    }
                    required
                  />
                </div>

                <Button
                  type="button"
                  variant="ghost"
                  size="icon"
                  disabled={lines.length <= 1}
                  onClick={() => removeLineRow(index)}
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
              onClick={() => setCreateOpen(false)}
            >
              Cancel
            </Button>
            <Button type="submit" disabled={createMutation.isPending}>
              {createMutation.isPending ? "Creating..." : "Create draft"}
            </Button>
          </div>
        </form>
      </Modal>
    </div>
  );
}
