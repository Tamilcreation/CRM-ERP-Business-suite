"use client";

import { BookmarkCheck, Unlock } from "lucide-react";
import Link from "next/link";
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
import { DataTable, type DataTableColumn } from "@/components/ui/data-table";
import { EmptyState } from "@/components/ui/empty-state";
import { ErrorState } from "@/components/ui/error-state";
import { FilterToolbar } from "@/components/ui/filter-toolbar";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Modal } from "@/components/ui/modal";
import { Pagination } from "@/components/ui/pagination";
import { Select } from "@/components/ui/select";
import { useAuth } from "@/hooks/use-auth";
import {
  useReleaseStockReservation,
  useStockReservations,
  useWarehouses,
} from "@/hooks/use-inventory";
import { parseSalesApiError } from "@/services/sales";
import { toast } from "@/stores/toast-store";
import type { StockReservation } from "@/types/inventory";

const PAGE_LIMIT = 20;

export default function InventoryReservationsPage() {
  return (
    <InventoryRouteGuard
      permission={INVENTORY_PERMS.RESERVATIONS_READ}
      title="Inventory — Stock Reservations"
    >
      <ReservationsContent />
    </InventoryRouteGuard>
  );
}

function ReservationsContent() {
  const { hasPermission } = useAuth();
  const canManage = hasPermission(INVENTORY_PERMS.RESERVATIONS_MANAGE);
  const canReadWarehouses = hasPermission(INVENTORY_PERMS.WAREHOUSES_READ);

  const [warehouseId, setWarehouseId] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [offset, setOffset] = useState(0);

  const [releasing, setReleasing] = useState<StockReservation | null>(null);
  const [releaseReason, setReleaseReason] = useState("");
  const [releaseError, setReleaseError] = useState<unknown>(null);
  const releaseKey = useIdempotencyIntent();

  const reservationsQuery = useStockReservations({
    warehouse_id: warehouseId || undefined,
    status: statusFilter || undefined,
    limit: PAGE_LIMIT,
    offset,
  });
  const warehousesQuery = useWarehouses({ limit: 100 }, canReadWarehouses);
  const releaseMutation = useReleaseStockReservation();

  const items = reservationsQuery.data?.items ?? [];
  const total = reservationsQuery.data?.meta.total ?? 0;
  const warehouses = warehousesQuery.data?.items ?? [];

  function openReleaseModal(reservation: StockReservation) {
    setReleasing(reservation);
    setReleaseReason("");
    setReleaseError(null);
    releaseKey.resetKey();
  }

  function closeReleaseModal() {
    setReleasing(null);
    setReleaseReason("");
    setReleaseError(null);
  }

  async function handleReloadAfterConflict() {
    closeReleaseModal();
    await reservationsQuery.refetch();
  }

  async function handleConfirmRelease(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!releasing) return;
    setReleaseError(null);
    try {
      const updated = await releaseKey.runOnce((key) =>
        releaseMutation.mutateAsync({
          reservationId: releasing.id,
          payload: {
            expected_version: releasing.version,
            reason: releaseReason.trim(),
          },
          idempotencyKey: key,
        })
      );
      if (!updated) return;
      toast({
        title: `Released reservation for ${updated.sku}.`,
        variant: "success",
      });
      closeReleaseModal();
    } catch (err) {
      setReleaseError(err);
    }
  }

  const columns: DataTableColumn<StockReservation>[] = [
    {
      key: "order",
      header: "Sales Order",
      cell: (row) => (
        <Link
          href={`/sales/orders/${row.order_id}`}
          className="font-mono text-xs font-semibold text-primary underline-offset-4 hover:underline"
        >
          {row.order_number ?? row.order_id}
        </Link>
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
      key: "reserved_qty",
      header: "Reserved Qty",
      align: "right",
      cell: (row) => <span className="font-medium tabular-nums">{row.reserved_qty}</span>,
    },
    {
      key: "status",
      header: "Status",
      cell: (row) => <InventoryStatusBadge status={row.status} />,
    },
    {
      key: "reason",
      header: "Release Reason",
      cell: (row) => (
        <span className="text-xs text-muted-foreground">
          {row.released_reason ?? "—"}
        </span>
      ),
    },
  ];

  if (canManage) {
    columns.push({
      key: "actions",
      header: "Actions",
      align: "right",
      cell: (row) =>
        row.status === "active" ? (
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={() => openReleaseModal(row)}
          >
            <Unlock className="h-3.5 w-3.5" aria-hidden="true" />
            <span>Release</span>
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
              { label: "Stock Balances", href: "/inventory" },
              { label: "Reservations" },
            ]}
          />
        }
        title="Stock Reservations"
        description="Active and historical inventory holds tied to Sales Orders visible to your role."
      />

      <FilterToolbar label="Reservation filters">
        {canReadWarehouses ? (
          <div className="w-full sm:w-52">
            <Label htmlFor="res-warehouse-filter" className="sr-only">
              Warehouse
            </Label>
            <Select
              id="res-warehouse-filter"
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

        <div className="w-full sm:w-44">
          <Label htmlFor="res-status-filter" className="sr-only">
            Status
          </Label>
          <Select
            id="res-status-filter"
            value={statusFilter}
            onChange={(e) => {
              setStatusFilter(e.target.value);
              setOffset(0);
            }}
          >
            <option value="">All statuses</option>
            <option value="active">Active</option>
            <option value="released">Released</option>
            <option value="fulfilled">Fulfilled</option>
            <option value="cancelled">Cancelled</option>
          </Select>
        </div>
      </FilterToolbar>

      {reservationsQuery.isError ? (
        <ErrorState
          title="Unable to load reservations"
          message={parseSalesApiError(
            reservationsQuery.error,
            "Failed to load reservations."
          )}
          onRetry={() => void reservationsQuery.refetch()}
        />
      ) : (
        <DataTable
          ariaLabel="Stock reservations"
          columns={columns}
          rows={items}
          rowKey={(row) => row.id}
          loading={reservationsQuery.isLoading}
          emptyState={
            <EmptyState
              title="No stock reservations found"
              description="Reservations are created automatically when sales orders are confirmed."
              icon={<BookmarkCheck className="h-5 w-5" />}
            />
          }
          footer={
            total > 0 ? (
              <Pagination
                total={total}
                offset={offset}
                limit={PAGE_LIMIT}
                visibleCount={items.length}
                itemLabel="reservations"
                onOffsetChange={setOffset}
              />
            ) : undefined
          }
        />
      )}

      <Modal
        open={Boolean(releasing)}
        onClose={closeReleaseModal}
        title={
          releasing
            ? `Release reservation — ${releasing.sku} (${releasing.warehouse_code})`
            : "Release reservation"
        }
        description="Releasing returns reserved units to available stock without cancelling the sales order."
      >
        <form onSubmit={(e) => void handleConfirmRelease(e)} className="space-y-4">
          <InventoryFeedback
            error={releaseError}
            onReload={() => void handleReloadAfterConflict()}
          />
          <div className="space-y-1.5">
            <Label htmlFor="release-reason">Reason</Label>
            <Input
              id="release-reason"
              value={releaseReason}
              onChange={(e) => setReleaseReason(e.target.value)}
              maxLength={255}
              required
              placeholder="Priority re-allocation requested by operations"
            />
          </div>
          <div className="flex flex-wrap justify-end gap-2">
            <Button type="button" variant="outline" onClick={closeReleaseModal}>
              Cancel
            </Button>
            <Button
              type="submit"
              variant="danger"
              disabled={releaseMutation.isPending}
            >
              {releaseMutation.isPending ? "Releasing..." : "Release reservation"}
            </Button>
          </div>
        </form>
      </Modal>
    </div>
  );
}
