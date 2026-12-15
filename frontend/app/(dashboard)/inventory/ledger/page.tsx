"use client";

import { Download, ScrollText } from "lucide-react";
import { useState } from "react";

import {
  downloadCsvFile,
  INVENTORY_MOVEMENT_LABELS,
  INVENTORY_PERMS,
  InventoryFeedback,
} from "@/components/inventory/inventory-helpers";
import { InventoryRouteGuard } from "@/components/inventory/inventory-route-guard";
import { PageHeader } from "@/components/layout/page-header";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { Button } from "@/components/ui/button";
import { DataTable, type DataTableColumn } from "@/components/ui/data-table";
import { DateInput } from "@/components/ui/date-input";
import { EmptyState } from "@/components/ui/empty-state";
import { ErrorState } from "@/components/ui/error-state";
import { FilterToolbar } from "@/components/ui/filter-toolbar";
import { Label } from "@/components/ui/label";
import { Pagination } from "@/components/ui/pagination";
import { Select } from "@/components/ui/select";
import { useAuth } from "@/hooks/use-auth";
import { useStockLedger, useWarehouses } from "@/hooks/use-inventory";
import { exportStockLedgerCsv } from "@/services/inventory";
import { parseSalesApiError } from "@/services/sales";
import { toast } from "@/stores/toast-store";
import type { StockLedgerEntry } from "@/types/inventory";

const PAGE_LIMIT = 25;

export default function InventoryLedgerPage() {
  return (
    <InventoryRouteGuard
      permission={INVENTORY_PERMS.STOCK_READ}
      title="Inventory — Stock Ledger"
    >
      <StockLedgerContent />
    </InventoryRouteGuard>
  );
}

function StockLedgerContent() {
  const { hasPermission } = useAuth();
  const canExport = hasPermission(INVENTORY_PERMS.STOCK_EXPORT);
  const canReadWarehouses = hasPermission(INVENTORY_PERMS.WAREHOUSES_READ);

  const [warehouseId, setWarehouseId] = useState("");
  const [movementType, setMovementType] = useState("");
  const [fromDate, setFromDate] = useState("");
  const [toDate, setToDate] = useState("");
  const [offset, setOffset] = useState(0);
  const [exporting, setExporting] = useState(false);
  const [pageError, setPageError] = useState<unknown>(null);

  const filterParams = {
    warehouse_id: warehouseId || undefined,
    movement_type: movementType || undefined,
    from_dt: fromDate ? `${fromDate}T00:00:00Z` : undefined,
    to_dt: toDate ? `${toDate}T23:59:59Z` : undefined,
  };

  const ledgerQuery = useStockLedger({
    ...filterParams,
    limit: PAGE_LIMIT,
    offset,
  });
  const warehousesQuery = useWarehouses({ limit: 100 }, canReadWarehouses);

  const items = ledgerQuery.data?.items ?? [];
  const total = ledgerQuery.data?.meta.total ?? 0;
  const warehouses = warehousesQuery.data?.items ?? [];

  async function handleExportCsv() {
    setPageError(null);
    setExporting(true);
    try {
      const csv = await exportStockLedgerCsv(filterParams);
      downloadCsvFile(csv, "inventory-ledger.csv");
      toast({ title: "Exported stock ledger CSV.", variant: "success" });
    } catch (err) {
      setPageError(err);
    } finally {
      setExporting(false);
    }
  }

  const columns: DataTableColumn<StockLedgerEntry>[] = [
    {
      key: "occurred_at",
      header: "Occurred",
      cell: (row) => (
        <span className="whitespace-nowrap text-xs tabular-nums text-muted-foreground">
          {row.occurred_at.slice(0, 19).replace("T", " ")}
        </span>
      ),
    },
    {
      key: "product",
      header: "Product",
      cell: (row) => (
        <div className="min-w-0">
          <p className="font-mono text-xs font-medium text-foreground">{row.sku}</p>
          <p className="truncate text-xs text-muted-foreground">{row.product_name}</p>
        </div>
      ),
    },
    {
      key: "warehouse",
      header: "Warehouse",
      cell: (row) => (
        <span className="font-mono text-xs font-medium text-foreground">
          {row.warehouse_code}
        </span>
      ),
    },
    {
      key: "movement",
      header: "Movement",
      cell: (row) => (
        <span className="text-xs font-medium text-foreground">
          {INVENTORY_MOVEMENT_LABELS[row.movement_type] ?? row.movement_type}
        </span>
      ),
    },
    {
      key: "quantity_delta",
      header: "Delta",
      align: "right",
      cell: (row) => {
        const isNegative = row.quantity_delta.startsWith("-");
        return (
          <span
            className={
              isNegative
                ? "font-medium tabular-nums text-danger-subtle-foreground"
                : "font-medium tabular-nums text-success"
            }
          >
            {isNegative ? row.quantity_delta : `+${row.quantity_delta}`}
          </span>
        );
      },
    },
    {
      key: "balance_after",
      header: "Balance After",
      align: "right",
      cell: (row) => <span className="tabular-nums">{row.balance_after}</span>,
    },
    {
      key: "unit_cost",
      header: "Unit Cost",
      align: "right",
      cell: (row) => (
        <span className="tabular-nums text-muted-foreground">
          {row.unit_cost
            ? `${row.unit_cost}${row.currency ? ` ${row.currency}` : ""}`
            : "—"}
        </span>
      ),
    },
    {
      key: "reference",
      header: "Reference / Reason",
      cell: (row) => (
        <div className="max-w-xs min-w-0">
          <p className="font-mono text-xs text-foreground">
            {row.reference_number ?? row.reference_type ?? "—"}
          </p>
          {row.reason ? (
            <p className="truncate text-xs text-muted-foreground">{row.reason}</p>
          ) : null}
        </div>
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
              { label: "Stock Ledger" },
            ]}
          />
        }
        title="Stock Ledger"
        description="Immutable, append-only inventory movement audit trail."
        actions={
          canExport ? (
            <Button
              type="button"
              variant="outline"
              onClick={() => void handleExportCsv()}
              disabled={exporting}
            >
              <Download className="h-4 w-4" aria-hidden="true" />
              <span>{exporting ? "Exporting..." : "Export CSV"}</span>
            </Button>
          ) : undefined
        }
      />

      <InventoryFeedback error={pageError} />

      <FilterToolbar label="Stock ledger filters">
        {canReadWarehouses ? (
          <div className="w-full sm:w-48">
            <Label htmlFor="ledger-warehouse-filter" className="text-xs text-muted-foreground">
              Warehouse
            </Label>
            <Select
              id="ledger-warehouse-filter"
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

        <div className="w-full sm:w-48">
          <Label htmlFor="ledger-movement-filter" className="text-xs text-muted-foreground">
            Movement type
          </Label>
          <Select
            id="ledger-movement-filter"
            value={movementType}
            onChange={(e) => {
              setMovementType(e.target.value);
              setOffset(0);
            }}
          >
            <option value="">All movements</option>
            {Object.entries(INVENTORY_MOVEMENT_LABELS).map(([key, label]) => (
              <option key={key} value={key}>
                {label}
              </option>
            ))}
          </Select>
        </div>

        <div className="w-full sm:w-40">
          <Label htmlFor="ledger-from-date" className="text-xs text-muted-foreground">
            From date
          </Label>
          <DateInput
            id="ledger-from-date"
            value={fromDate}
            onChange={(e) => {
              setFromDate(e.target.value);
              setOffset(0);
            }}
          />
        </div>

        <div className="w-full sm:w-40">
          <Label htmlFor="ledger-to-date" className="text-xs text-muted-foreground">
            To date
          </Label>
          <DateInput
            id="ledger-to-date"
            value={toDate}
            onChange={(e) => {
              setToDate(e.target.value);
              setOffset(0);
            }}
          />
        </div>
      </FilterToolbar>

      {ledgerQuery.isError ? (
        <ErrorState
          title="Unable to load stock ledger"
          message={parseSalesApiError(ledgerQuery.error, "Failed to load ledger.")}
          onRetry={() => void ledgerQuery.refetch()}
        />
      ) : (
        <DataTable
          ariaLabel="Stock ledger entries"
          columns={columns}
          rows={items}
          rowKey={(row) => row.id}
          loading={ledgerQuery.isLoading}
          emptyState={
            <EmptyState
              title="No stock movements recorded"
              description="Inventory adjustments, transfers, and reservations appear here."
              icon={<ScrollText className="h-5 w-5" />}
            />
          }
          footer={
            total > 0 ? (
              <Pagination
                total={total}
                offset={offset}
                limit={PAGE_LIMIT}
                visibleCount={items.length}
                itemLabel="ledger entries"
                onOffsetChange={setOffset}
              />
            ) : undefined
          }
        />
      )}
    </div>
  );
}
