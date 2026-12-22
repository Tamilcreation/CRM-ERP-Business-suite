"use client";

import { AlertTriangle, RefreshCw } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { DataTable, type DataTableColumn } from "@/components/ui/data-table";
import { ApiClientError } from "@/services/api-client";
import { parseInventoryShortages } from "@/services/inventory";
import { parseSalesApiError } from "@/services/sales";
import type { InventoryShortageItem } from "@/types/inventory";

export const INVENTORY_PERMS = {
  WAREHOUSES_READ: "inventory:warehouses:read",
  WAREHOUSES_MANAGE: "inventory:warehouses:manage",
  STOCK_READ: "inventory:stock:read",
  STOCK_ADJUST: "inventory:stock:adjust",
  STOCK_EXPORT: "inventory:stock:export",
  TRANSFERS_READ: "inventory:transfers:read",
  TRANSFERS_CREATE: "inventory:transfers:create",
  TRANSFERS_DISPATCH: "inventory:transfers:dispatch",
  TRANSFERS_RECEIVE: "inventory:transfers:receive",
  TRANSFERS_CANCEL: "inventory:transfers:cancel",
  RESERVATIONS_READ: "inventory:reservations:read",
  RESERVATIONS_MANAGE: "inventory:reservations:manage",
} as const;

export const ALL_INVENTORY_PERMISSION_CODES: readonly string[] = Object.values(
  INVENTORY_PERMS
);

export const INVENTORY_MOVEMENT_LABELS: Record<string, string> = {
  opening_balance: "Opening Balance",
  adjustment_in: "Adjustment In",
  adjustment_out: "Adjustment Out",
  transfer_out: "Transfer Out",
  transfer_cancel_in: "Transfer Cancellation In",
  transfer_in: "Transfer In",
  reservation_hold: "Reservation Hold",
  reservation_release: "Reservation Release",
  fulfillment_out: "Fulfillment Out",
};

export function InventoryStatusBadge({ status }: { status: string }) {
  const normalized = status.toLowerCase();
  const variant =
    normalized === "received" ||
    normalized === "active" ||
    normalized === "fulfilled"
      ? "success"
      : normalized === "in_transit"
        ? "warning"
        : normalized === "cancelled" || normalized === "released"
          ? "danger"
          : "secondary";

  const label =
    normalized === "in_transit"
      ? "In transit"
      : normalized.charAt(0).toUpperCase() + normalized.slice(1).replace(/_/g, " ");

  return <Badge variant={variant}>{label}</Badge>;
}

const SHORTAGE_COLUMNS: readonly DataTableColumn<InventoryShortageItem>[] = [
  {
    key: "sku",
    header: "Product",
    cell: (row) => (
      <span className="font-mono text-xs font-medium text-foreground">
        {row.sku}
      </span>
    ),
  },
  {
    key: "required_qty",
    header: "Required",
    align: "right",
    cell: (row) => <span className="tabular-nums">{row.required_qty}</span>,
  },
  {
    key: "available_qty",
    header: "Available",
    align: "right",
    cell: (row) => <span className="tabular-nums">{row.available_qty}</span>,
  },
  {
    key: "shortfall_qty",
    header: "Shortfall",
    align: "right",
    cell: (row) => (
      <span className="font-medium tabular-nums text-danger-subtle-foreground">
        {row.shortfall_qty}
      </span>
    ),
  },
];

export function ShortageTable({
  shortages,
}: {
  shortages: readonly InventoryShortageItem[];
}) {
  return (
    <DataTable
      ariaLabel="Insufficient stock shortage details"
      columns={SHORTAGE_COLUMNS}
      rows={shortages}
      rowKey={(row) => row.product_id}
      minWidthClassName="min-w-[20rem]"
    />
  );
}

export function InventoryFeedback({
  error,
  onReload,
}: {
  error: unknown;
  onReload?: () => void;
}) {
  if (!error) return null;
  const shortages = parseInventoryShortages(error);
  const summary = parseSalesApiError(error, "Inventory request failed.");
  const isConflict = error instanceof ApiClientError && error.status === 409;

  if (shortages && shortages.length > 0) {
    return (
      <div
        role="alert"
        className="space-y-3 rounded-lg border border-danger-border bg-danger-subtle p-4 text-sm text-danger-subtle-foreground"
      >
        <div className="flex items-start gap-2.5">
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
          <div className="min-w-0">
            <p className="font-semibold">Insufficient stock to confirm order</p>
            <p className="mt-0.5 text-xs">
              Review the product quantities below before retrying confirmation.
            </p>
          </div>
        </div>
        <div className="rounded-md bg-card text-foreground">
          <ShortageTable shortages={shortages} />
        </div>
      </div>
    );
  }

  return (
    <div
      role="alert"
      className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-danger-border bg-danger-subtle px-4 py-3 text-sm text-danger-subtle-foreground"
    >
      <div className="flex min-w-0 items-start gap-2.5">
        <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
        <div className="min-w-0">
          <p className="font-medium">{summary}</p>
          {isConflict && onReload ? (
            <p className="mt-0.5 text-xs">
              This record changed on the server. Reload to clear stale edits and get the latest version.
            </p>
          ) : null}
        </div>
      </div>
      {isConflict && onReload ? (
        <Button type="button" size="sm" variant="outline" onClick={onReload}>
          <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
          <span>Reload</span>
        </Button>
      ) : null}
    </div>
  );
}

export function downloadCsvFile(csvText: string, filename: string): void {
  const blob = new Blob([`\uFEFF${csvText}`], {
    type: "text/csv;charset=utf-8;",
  });
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  document.body.appendChild(anchor);
  anchor.click();
  document.body.removeChild(anchor);
  URL.revokeObjectURL(url);
}

const ADDRESS_FIELD_ORDER = [
  "line1",
  "street",
  "line2",
  "city",
  "state",
  "postal_code",
  "country",
] as const;

export function formatWarehouseAddress(
  address: Record<string, unknown> | null | undefined
): string {
  if (!address || typeof address !== "object") {
    return "";
  }
  const seen = new Set<string>();
  const parts: string[] = [];
  for (const key of ADDRESS_FIELD_ORDER) {
    seen.add(key);
    const val = address[key];
    if (typeof val === "string" && val.trim()) {
      parts.push(val.trim());
    }
  }
  for (const [key, val] of Object.entries(address)) {
    if (seen.has(key)) continue;
    if (typeof val === "string" && val.trim()) {
      parts.push(val.trim());
    }
  }
  return parts.join(", ");
}

export function parseWarehouseAddressInput(
  raw: string
): Record<string, unknown> | null {
  const trimmed = raw.trim();
  return trimmed ? { line1: trimmed } : null;
}
