"use client";

import { AlertTriangle, Download, Plus, Sliders } from "lucide-react";
import Link from "next/link";
import { useState, type FormEvent } from "react";

import {
  downloadCsvFile,
  INVENTORY_PERMS,
  InventoryFeedback,
} from "@/components/inventory/inventory-helpers";
import { InventoryRouteGuard } from "@/components/inventory/inventory-route-guard";
import { PageHeader } from "@/components/layout/page-header";
import { useIdempotencyIntent } from "@/components/sales/sales-helpers";
import { Badge } from "@/components/ui/badge";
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
  useCreateStockAdjustment,
  useStockBalances,
  useUpdateReorderPoint,
  useWarehouses,
} from "@/hooks/use-inventory";
import { useProducts } from "@/hooks/use-sales";
import { exportStockBalancesCsv } from "@/services/inventory";
import { parseSalesFormError } from "@/services/sales";
import { toast } from "@/stores/toast-store";
import type {
  StockAdjustmentMovementType,
  StockBalance,
} from "@/types/inventory";

const PAGE_LIMIT = 20;

export default function InventoryStockPage() {
  return (
    <InventoryRouteGuard
      permission={INVENTORY_PERMS.STOCK_READ}
      title="Inventory — Stock Balances"
    >
      <InventoryStockContent />
    </InventoryRouteGuard>
  );
}

function InventoryStockContent() {
  const { hasPermission } = useAuth();
  const canAdjust = hasPermission(INVENTORY_PERMS.STOCK_ADJUST);
  const canExport = hasPermission(INVENTORY_PERMS.STOCK_EXPORT);
  const canReadWarehouses = hasPermission(INVENTORY_PERMS.WAREHOUSES_READ);
  const canReadProducts = hasPermission("sales:products:read");
  const canReadLedger = hasPermission(INVENTORY_PERMS.STOCK_READ);

  const [search, setSearch] = useState("");
  const [warehouseId, setWarehouseId] = useState("");
  const [lowStockOnly, setLowStockOnly] = useState(false);
  const [offset, setOffset] = useState(0);
  const [exporting, setExporting] = useState(false);
  const [pageError, setPageError] = useState<unknown>(null);

  // Reorder point edit modal state
  const [editingBalance, setEditingBalance] = useState<StockBalance | null>(null);
  const [reorderInput, setReorderInput] = useState("");
  const [reorderError, setReorderError] = useState<unknown>(null);

  // Adjustment modal state
  const [adjustOpen, setAdjustOpen] = useState(false);
  const [adjWarehouseId, setAdjWarehouseId] = useState("");
  const [adjProductId, setAdjProductId] = useState("");
  const [adjMovementType, setAdjMovementType] =
    useState<StockAdjustmentMovementType>("adjustment_in");
  const [adjQuantity, setAdjQuantity] = useState("");
  const [adjUnitCost, setAdjUnitCost] = useState("");
  const [adjCurrency, setAdjCurrency] = useState("USD");
  const [adjReason, setAdjReason] = useState("");
  const [adjFormError, setAdjFormError] = useState<string | null>(null);
  const [adjFieldErrors, setAdjFieldErrors] = useState<Record<string, string>>({});
  const adjustKey = useIdempotencyIntent();

  const queryParams = {
    q: search.trim() || undefined,
    warehouse_id: warehouseId || undefined,
    low_stock_only: lowStockOnly || undefined,
    limit: PAGE_LIMIT,
    offset,
  };

  const stockQuery = useStockBalances(queryParams);
  const warehousesQuery = useWarehouses({ limit: 100 }, canReadWarehouses);
  const productsQuery = useProducts(
    { product_type: "good", is_active: true, limit: 100 },
    canAdjust && canReadProducts && adjustOpen
  );

  const updateReorderMutation = useUpdateReorderPoint(editingBalance?.id ?? "");
  const createAdjustmentMutation = useCreateStockAdjustment();

  const items = stockQuery.data?.items ?? [];
  const total = stockQuery.data?.meta.total ?? 0;
  const warehouses = warehousesQuery.data?.items ?? [];
  const goodProducts = productsQuery.data?.items ?? [];

  function resetReorderEdit() {
    setEditingBalance(null);
    setReorderInput("");
    setReorderError(null);
  }

  async function handleReloadBalances() {
    setPageError(null);
    resetReorderEdit();
    await stockQuery.refetch();
  }

  function openReorderModal(row: StockBalance) {
    setEditingBalance(row);
    setReorderInput(row.reorder_point ?? "");
    setReorderError(null);
  }

  async function handleSaveReorder(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!editingBalance) return;
    setReorderError(null);
    try {
      await updateReorderMutation.mutateAsync({
        expected_version: editingBalance.version,
        reorder_point: reorderInput.trim() ? reorderInput.trim() : null,
      });
      toast({
        title: `Updated reorder point for ${editingBalance.sku}.`,
        variant: "success",
      });
      resetReorderEdit();
    } catch (err) {
      setReorderError(err);
    }
  }

  function openAdjustModal(prefill?: StockBalance) {
    const defaultWh =
      prefill?.warehouse_id ??
      warehouseId ??
      warehouses.find((w) => w.is_default)?.id ??
      warehouses[0]?.id ??
      "";
    setAdjWarehouseId(defaultWh);
    setAdjProductId(prefill?.product_id ?? "");
    setAdjMovementType("adjustment_in");
    setAdjQuantity("");
    setAdjUnitCost("");
    setAdjCurrency("USD");
    setAdjReason("");
    setAdjFormError(null);
    setAdjFieldErrors({});
    adjustKey.resetKey();
    setAdjustOpen(true);
  }

  const showCostFields =
    adjMovementType === "opening_balance" || adjMovementType === "adjustment_in";

  async function handleSubmitAdjustment(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setAdjFormError(null);
    setAdjFieldErrors({});
    try {
      const result = await adjustKey.runOnce((key) =>
        createAdjustmentMutation.mutateAsync({
          payload: {
            warehouse_id: adjWarehouseId,
            product_id: adjProductId.trim(),
            movement_type: adjMovementType,
            quantity: adjQuantity.trim(),
            unit_cost: showCostFields && adjUnitCost.trim() ? adjUnitCost.trim() : null,
            currency: showCostFields && adjCurrency.trim() ? adjCurrency.trim().toUpperCase() : null,
            reason: adjReason.trim(),
          },
          idempotencyKey: key,
        })
      );
      if (!result) return;
      setAdjustOpen(false);
      toast({
        title: `Posted ${result.balance.sku} adjustment (${result.ledger_entry.quantity_delta}).`,
        variant: "success",
      });
    } catch (err) {
      const parsed = parseSalesFormError(err, "Failed to post stock adjustment.");
      setAdjFormError(parsed.summary);
      setAdjFieldErrors(parsed.fieldErrors);
    }
  }

  async function handleExportCsv() {
    setPageError(null);
    setExporting(true);
    try {
      const csv = await exportStockBalancesCsv({
        q: search.trim() || undefined,
        warehouse_id: warehouseId || undefined,
        low_stock_only: lowStockOnly || undefined,
      });
      downloadCsvFile(csv, "inventory-stock.csv");
      toast({ title: "Exported stock balances CSV.", variant: "success" });
    } catch (err) {
      setPageError(err);
    } finally {
      setExporting(false);
    }
  }

  const columns: DataTableColumn<StockBalance>[] = [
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
      key: "warehouse",
      header: "Warehouse",
      cell: (row) => (
        <div>
          <span className="font-mono text-xs font-medium text-foreground">
            {row.warehouse_code}
          </span>
          <p className="text-xs text-muted-foreground">{row.warehouse_name}</p>
        </div>
      ),
    },
    {
      key: "on_hand_qty",
      header: "On Hand",
      align: "right",
      cell: (row) => <span className="tabular-nums">{row.on_hand_qty}</span>,
    },
    {
      key: "reserved_qty",
      header: "Reserved",
      align: "right",
      cell: (row) => (
        <span className="tabular-nums text-muted-foreground">{row.reserved_qty}</span>
      ),
    },
    {
      key: "available_qty",
      header: "Available",
      align: "right",
      cell: (row) => (
        <span className="font-semibold tabular-nums text-foreground">
          {row.available_qty}
        </span>
      ),
    },
    {
      key: "reorder_point",
      header: "Reorder Point",
      align: "right",
      cell: (row) => (
        <div className="inline-flex flex-wrap items-center justify-end gap-2">
          <span className="tabular-nums">{row.reorder_point ?? "—"}</span>
          {row.is_low_stock ? (
            <Badge variant="warning">Low stock</Badge>
          ) : null}
        </div>
      ),
    },
  ];

  if (canAdjust) {
    columns.push({
      key: "actions",
      header: "Actions",
      align: "right",
      cell: (row) => (
        <div className="inline-flex flex-wrap items-center justify-end gap-1.5">
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={() => openReorderModal(row)}
          >
            <Sliders className="h-3.5 w-3.5" aria-hidden="true" />
            <span>Reorder</span>
          </Button>
          <Button
            type="button"
            variant="secondary"
            size="sm"
            onClick={() => openAdjustModal(row)}
          >
            Adjust
          </Button>
        </div>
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
              { label: "Stock Balances" },
            ]}
          />
        }
        title="Stock Balances"
        description="Warehouse stock levels showing aggregate on-hand, reserved, and available quantities."
        actions={
          <div className="flex flex-wrap items-center gap-2">
            {canReadLedger ? (
              <Button variant="outline" asChild>
                <Link href="/inventory/ledger">View Ledger</Link>
              </Button>
            ) : null}
            {canExport ? (
              <Button
                type="button"
                variant="outline"
                onClick={() => void handleExportCsv()}
                disabled={exporting}
              >
                <Download className="h-4 w-4" aria-hidden="true" />
                <span>{exporting ? "Exporting..." : "Export CSV"}</span>
              </Button>
            ) : null}
            {canAdjust ? (
              <Button type="button" onClick={() => openAdjustModal()}>
                <Plus className="h-4 w-4" aria-hidden="true" />
                <span>Adjust Stock</span>
              </Button>
            ) : null}
          </div>
        }
      />

      <InventoryFeedback error={pageError} onReload={() => void handleReloadBalances()} />

      <FilterToolbar label="Stock balance filters">
        <div className="min-w-0 flex-1 basis-56">
          <Label htmlFor="stock-search" className="sr-only">
            Search SKU or product
          </Label>
          <SearchField
            id="stock-search"
            value={search}
            onChange={(e) => {
              setSearch(e.target.value);
              setOffset(0);
            }}
            onClear={() => {
              setSearch("");
              setOffset(0);
            }}
            placeholder="Search SKU or product name..."
          />
        </div>

        {canReadWarehouses ? (
          <div className="w-full sm:w-52">
            <Label htmlFor="stock-warehouse-filter" className="sr-only">
              Warehouse
            </Label>
            <Select
              id="stock-warehouse-filter"
              value={warehouseId}
              onChange={(e) => {
                setWarehouseId(e.target.value);
                setOffset(0);
              }}
            >
              <option value="">All warehouses</option>
              {warehouses.map((wh) => (
                <option key={wh.id} value={wh.id}>
                  {wh.code} — {wh.name}
                </option>
              ))}
            </Select>
          </div>
        ) : null}

        <label className="inline-flex min-h-[44px] cursor-pointer items-center gap-2 rounded-md border border-border-strong bg-surface px-3 py-1.5 text-sm text-foreground sm:h-9 sm:min-h-0">
          <input
            type="checkbox"
            checked={lowStockOnly}
            onChange={(e) => {
              setLowStockOnly(e.target.checked);
              setOffset(0);
            }}
            className="h-4 w-4 accent-primary"
          />
          <span>Low stock only</span>
        </label>
      </FilterToolbar>

      {stockQuery.isError ? (
        <ErrorState
          title="Unable to load stock balances"
          message={parseSalesFormError(stockQuery.error, "Failed to load stock.").summary}
          onRetry={() => void stockQuery.refetch()}
        />
      ) : (
        <DataTable
          ariaLabel="Stock balances"
          columns={columns}
          rows={items}
          rowKey={(row) => row.id}
          loading={stockQuery.isLoading}
          emptyState={
            <EmptyState
              title="No stock balances found"
              description={
                canAdjust
                  ? "Post an opening balance or adjustment to record warehouse stock."
                  : "No matching stock records were found."
              }
              icon={<AlertTriangle className="h-5 w-5" />}
            />
          }
          footer={
            total > 0 ? (
              <Pagination
                total={total}
                offset={offset}
                limit={PAGE_LIMIT}
                visibleCount={items.length}
                itemLabel="stock records"
                onOffsetChange={setOffset}
              />
            ) : undefined
          }
        />
      )}

      <Modal
        open={Boolean(editingBalance)}
        onClose={resetReorderEdit}
        title={
          editingBalance
            ? `Reorder point — ${editingBalance.sku} (${editingBalance.warehouse_code})`
            : "Reorder point"
        }
        description="Set the minimum threshold that flags this product as low stock. Leave blank to clear."
      >
        <form onSubmit={(e) => void handleSaveReorder(e)} className="space-y-4">
          <InventoryFeedback
            error={reorderError}
            onReload={() => void handleReloadBalances()}
          />
          <div className="space-y-1.5">
            <Label htmlFor="reorder-point-input">Reorder point</Label>
            <Input
              id="reorder-point-input"
              type="text"
              inputMode="decimal"
              value={reorderInput}
              onChange={(e) => setReorderInput(e.target.value)}
              placeholder="e.g. 10.0000"
            />
          </div>
          <div className="flex flex-wrap justify-end gap-2">
            <Button type="button" variant="outline" onClick={resetReorderEdit}>
              Cancel
            </Button>
            <Button type="submit" disabled={updateReorderMutation.isPending}>
              Save reorder point
            </Button>
          </div>
        </form>
      </Modal>

      <Modal
        open={adjustOpen}
        onClose={() => setAdjustOpen(false)}
        title="Post stock adjustment"
        description="Record an opening balance or inventory correction in the append-only stock ledger."
      >
        <form onSubmit={(e) => void handleSubmitAdjustment(e)} className="space-y-4">
          {adjFormError ? (
            <div
              role="alert"
              className="rounded-md border border-danger-border bg-danger-subtle px-3 py-2 text-sm text-danger-subtle-foreground"
            >
              {adjFormError}
            </div>
          ) : null}

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <div className="space-y-1.5">
              <Label htmlFor="adj-warehouse">Warehouse</Label>
              <Select
                id="adj-warehouse"
                value={adjWarehouseId}
                onChange={(e) => setAdjWarehouseId(e.target.value)}
                required
                aria-invalid={Boolean(adjFieldErrors.warehouse_id)}
              >
                <option value="">Select warehouse…</option>
                {warehouses
                  .filter((w) => w.is_active)
                  .map((wh) => (
                    <option key={wh.id} value={wh.id}>
                      {wh.code} — {wh.name}
                    </option>
                  ))}
              </Select>
              {adjFieldErrors.warehouse_id ? (
                <p className="text-xs text-destructive">{adjFieldErrors.warehouse_id}</p>
              ) : null}
            </div>

            <div className="space-y-1.5">
              <Label htmlFor="adj-type">Movement type</Label>
              <Select
                id="adj-type"
                value={adjMovementType}
                onChange={(e) =>
                  setAdjMovementType(e.target.value as StockAdjustmentMovementType)
                }
              >
                <option value="opening_balance">Opening Balance</option>
                <option value="adjustment_in">Adjustment In</option>
                <option value="adjustment_out">Adjustment Out</option>
              </Select>
            </div>

            <div className="space-y-1.5 sm:col-span-2">
              <Label htmlFor="adj-product">Product (goods only)</Label>
              {canReadProducts && goodProducts.length > 0 ? (
                <Select
                  id="adj-product"
                  value={adjProductId}
                  onChange={(e) => setAdjProductId(e.target.value)}
                  required
                  aria-invalid={Boolean(adjFieldErrors.product_id)}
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
                  id="adj-product"
                  value={adjProductId}
                  onChange={(e) => setAdjProductId(e.target.value)}
                  placeholder="Product UUID"
                  required
                  aria-invalid={Boolean(adjFieldErrors.product_id)}
                />
              )}
              {adjFieldErrors.product_id ? (
                <p className="text-xs text-destructive">{adjFieldErrors.product_id}</p>
              ) : null}
            </div>

            <div className="space-y-1.5">
              <Label htmlFor="adj-qty">Quantity</Label>
              <Input
                id="adj-qty"
                type="text"
                inputMode="decimal"
                value={adjQuantity}
                onChange={(e) => setAdjQuantity(e.target.value)}
                placeholder="10.0000"
                required
                aria-invalid={Boolean(adjFieldErrors.quantity)}
              />
              {adjFieldErrors.quantity ? (
                <p className="text-xs text-destructive">{adjFieldErrors.quantity}</p>
              ) : null}
            </div>

            {showCostFields ? (
              <>
                <div className="space-y-1.5">
                  <Label htmlFor="adj-unit-cost">Unit cost</Label>
                  <Input
                    id="adj-unit-cost"
                    type="text"
                    inputMode="decimal"
                    value={adjUnitCost}
                    onChange={(e) => setAdjUnitCost(e.target.value)}
                    placeholder="25.0000"
                    aria-invalid={Boolean(adjFieldErrors.unit_cost)}
                  />
                  {adjFieldErrors.unit_cost ? (
                    <p className="text-xs text-destructive">{adjFieldErrors.unit_cost}</p>
                  ) : null}
                </div>

                <div className="space-y-1.5">
                  <Label htmlFor="adj-currency">Currency (ISO 4217)</Label>
                  <Input
                    id="adj-currency"
                    value={adjCurrency}
                    onChange={(e) => setAdjCurrency(e.target.value.toUpperCase())}
                    maxLength={3}
                    placeholder="USD"
                    aria-invalid={Boolean(adjFieldErrors.currency)}
                  />
                  {adjFieldErrors.currency ? (
                    <p className="text-xs text-destructive">{adjFieldErrors.currency}</p>
                  ) : null}
                </div>
              </>
            ) : null}

            <div className="space-y-1.5 sm:col-span-2">
              <Label htmlFor="adj-reason">Reason</Label>
              <Input
                id="adj-reason"
                value={adjReason}
                onChange={(e) => setAdjReason(e.target.value)}
                maxLength={255}
                placeholder="Cycle count adjustment or initial opening stock"
                required
                aria-invalid={Boolean(adjFieldErrors.reason)}
              />
              {adjFieldErrors.reason ? (
                <p className="text-xs text-destructive">{adjFieldErrors.reason}</p>
              ) : null}
            </div>
          </div>

          <div className="flex flex-wrap justify-end gap-2">
            <Button
              type="button"
              variant="outline"
              onClick={() => setAdjustOpen(false)}
            >
              Cancel
            </Button>
            <Button type="submit" disabled={createAdjustmentMutation.isPending}>
              {createAdjustmentMutation.isPending ? "Posting..." : "Post adjustment"}
            </Button>
          </div>
        </form>
      </Modal>
    </div>
  );
}
