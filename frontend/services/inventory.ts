import { ApiClientError, apiRequest } from "@/services/api-client";
import { buildQueryString, idempotencyHeaders } from "@/services/sales";
import type { PaginatedResponse } from "@/types/api";
import type {
  InventoryShortageItem,
  StockAdjustmentCreatePayload,
  StockAdjustmentResult,
  StockBalance,
  StockBalanceListParams,
  StockLedgerEntry,
  StockLedgerListParams,
  StockReorderPointUpdatePayload,
  StockReservation,
  StockReservationListParams,
  StockReservationReleasePayload,
  StockTransfer,
  StockTransferActionPayload,
  StockTransferCreatePayload,
  StockTransferDetail,
  StockTransferListParams,
  StockTransferUpdatePayload,
  Warehouse,
  WarehouseCreatePayload,
  WarehouseListParams,
  WarehouseUpdatePayload,
} from "@/types/inventory";

export function parseInventoryShortages(
  error: unknown
): InventoryShortageItem[] | null {
  if (!(error instanceof ApiClientError) || error.status !== 409) {
    return null;
  }
  const details = error.details;
  if (!details || typeof details !== "object") {
    return null;
  }
  const rawShortages = (details as { shortages?: unknown }).shortages;
  if (!Array.isArray(rawShortages) || rawShortages.length === 0) {
    return null;
  }
  const parsed: InventoryShortageItem[] = [];
  for (const item of rawShortages) {
    if (!item || typeof item !== "object") continue;
    const record = item as Record<string, unknown>;
    if (
      typeof record.sku === "string" &&
      typeof record.required_qty === "string" &&
      typeof record.available_qty === "string" &&
      typeof record.shortfall_qty === "string"
    ) {
      parsed.push({
        product_id:
          typeof record.product_id === "string" ? record.product_id : record.sku,
        sku: record.sku,
        warehouse_code:
          typeof record.warehouse_code === "string" ? record.warehouse_code : "",
        required_qty: record.required_qty,
        available_qty: record.available_qty,
        shortfall_qty: record.shortfall_qty,
      });
    }
  }
  return parsed.length > 0 ? parsed : null;
}

// --- Warehouses ---

export function listWarehouses(
  params: WarehouseListParams = {},
  signal?: AbortSignal
): Promise<PaginatedResponse<Warehouse>> {
  const qs = buildQueryString(params);
  return apiRequest<PaginatedResponse<Warehouse>>(`/inventory/warehouses${qs}`, {
    signal,
  });
}

export function createWarehouse(
  payload: WarehouseCreatePayload,
  idempotencyKey?: string
): Promise<Warehouse> {
  return apiRequest<Warehouse>("/inventory/warehouses", {
    method: "POST",
    body: payload,
    headers: idempotencyHeaders(idempotencyKey),
  });
}

export function getWarehouse(
  warehouseId: string,
  signal?: AbortSignal
): Promise<Warehouse> {
  return apiRequest<Warehouse>(`/inventory/warehouses/${warehouseId}`, {
    signal,
  });
}

export function updateWarehouse(
  warehouseId: string,
  payload: WarehouseUpdatePayload
): Promise<Warehouse> {
  return apiRequest<Warehouse>(`/inventory/warehouses/${warehouseId}`, {
    method: "PATCH",
    body: payload,
  });
}

export function deleteWarehouse(warehouseId: string): Promise<void> {
  return apiRequest<void>(`/inventory/warehouses/${warehouseId}`, {
    method: "DELETE",
  });
}

// --- Stock Balances & Exports ---

export function listStockBalances(
  params: StockBalanceListParams = {},
  signal?: AbortSignal
): Promise<PaginatedResponse<StockBalance>> {
  const qs = buildQueryString(params);
  return apiRequest<PaginatedResponse<StockBalance>>(`/inventory/stock${qs}`, {
    signal,
  });
}

export function exportStockBalancesCsv(
  params: Omit<StockBalanceListParams, "limit" | "offset"> = {}
): Promise<string> {
  const qs = buildQueryString(params);
  return apiRequest<string>(`/inventory/stock/export${qs}`, {
    responseType: "text",
  });
}

export function updateReorderPoint(
  balanceId: string,
  payload: StockReorderPointUpdatePayload
): Promise<StockBalance> {
  return apiRequest<StockBalance>(`/inventory/stock/${balanceId}/reorder-point`, {
    method: "PATCH",
    body: payload,
  });
}

// --- Stock Ledger & Adjustments ---

export function listStockLedger(
  params: StockLedgerListParams = {},
  signal?: AbortSignal
): Promise<PaginatedResponse<StockLedgerEntry>> {
  const qs = buildQueryString(params);
  return apiRequest<PaginatedResponse<StockLedgerEntry>>(`/inventory/ledger${qs}`, {
    signal,
  });
}

export function exportStockLedgerCsv(
  params: Omit<StockLedgerListParams, "limit" | "offset"> = {}
): Promise<string> {
  const qs = buildQueryString(params);
  return apiRequest<string>(`/inventory/ledger/export${qs}`, {
    responseType: "text",
  });
}

export function createStockAdjustment(
  payload: StockAdjustmentCreatePayload,
  idempotencyKey: string
): Promise<StockAdjustmentResult> {
  return apiRequest<StockAdjustmentResult>("/inventory/adjustments", {
    method: "POST",
    body: payload,
    headers: idempotencyHeaders(idempotencyKey),
  });
}

// --- Stock Transfers ---

export function listStockTransfers(
  params: StockTransferListParams = {},
  signal?: AbortSignal
): Promise<PaginatedResponse<StockTransfer>> {
  const qs = buildQueryString(params);
  return apiRequest<PaginatedResponse<StockTransfer>>(
    `/inventory/transfers${qs}`,
    { signal }
  );
}

export function createStockTransfer(
  payload: StockTransferCreatePayload,
  idempotencyKey: string
): Promise<StockTransferDetail> {
  return apiRequest<StockTransferDetail>("/inventory/transfers", {
    method: "POST",
    body: payload,
    headers: idempotencyHeaders(idempotencyKey),
  });
}

export function getStockTransfer(
  transferId: string,
  signal?: AbortSignal
): Promise<StockTransferDetail> {
  return apiRequest<StockTransferDetail>(`/inventory/transfers/${transferId}`, {
    signal,
  });
}

export function updateStockTransfer(
  transferId: string,
  payload: StockTransferUpdatePayload
): Promise<StockTransferDetail> {
  return apiRequest<StockTransferDetail>(`/inventory/transfers/${transferId}`, {
    method: "PATCH",
    body: payload,
  });
}

export function dispatchStockTransfer(
  transferId: string,
  payload: StockTransferActionPayload,
  idempotencyKey: string
): Promise<StockTransferDetail> {
  return apiRequest<StockTransferDetail>(
    `/inventory/transfers/${transferId}/dispatch`,
    {
      method: "POST",
      body: payload,
      headers: idempotencyHeaders(idempotencyKey),
    }
  );
}

export function receiveStockTransfer(
  transferId: string,
  payload: StockTransferActionPayload,
  idempotencyKey: string
): Promise<StockTransferDetail> {
  return apiRequest<StockTransferDetail>(
    `/inventory/transfers/${transferId}/receive`,
    {
      method: "POST",
      body: payload,
      headers: idempotencyHeaders(idempotencyKey),
    }
  );
}

export function cancelStockTransfer(
  transferId: string,
  payload: StockTransferActionPayload
): Promise<StockTransferDetail> {
  return apiRequest<StockTransferDetail>(
    `/inventory/transfers/${transferId}/cancel`,
    {
      method: "POST",
      body: payload,
    }
  );
}

// --- Stock Reservations ---

export function listStockReservations(
  params: StockReservationListParams = {},
  signal?: AbortSignal
): Promise<PaginatedResponse<StockReservation>> {
  const qs = buildQueryString(params);
  return apiRequest<PaginatedResponse<StockReservation>>(
    `/inventory/reservations${qs}`,
    { signal }
  );
}

export function getStockReservation(
  reservationId: string,
  signal?: AbortSignal
): Promise<StockReservation> {
  return apiRequest<StockReservation>(
    `/inventory/reservations/${reservationId}`,
    { signal }
  );
}

export function releaseStockReservation(
  reservationId: string,
  payload: StockReservationReleasePayload,
  idempotencyKey: string
): Promise<StockReservation> {
  return apiRequest<StockReservation>(
    `/inventory/reservations/${reservationId}/release`,
    {
      method: "POST",
      body: payload,
      headers: idempotencyHeaders(idempotencyKey),
    }
  );
}
