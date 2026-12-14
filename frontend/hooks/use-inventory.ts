"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { useActiveTenantId } from "@/hooks/use-crm";
import {
  cancelStockTransfer,
  createStockAdjustment,
  createStockTransfer,
  createWarehouse,
  deleteWarehouse,
  dispatchStockTransfer,
  getStockReservation,
  getStockTransfer,
  getWarehouse,
  listStockBalances,
  listStockLedger,
  listStockReservations,
  listStockTransfers,
  listWarehouses,
  receiveStockTransfer,
  releaseStockReservation,
  updateReorderPoint,
  updateStockTransfer,
  updateWarehouse,
} from "@/services/inventory";
import {
  getOrganizationSettings,
  updateOrganizationSettings,
} from "@/services/platform";
import type { OrganizationSettingUpdatePayload } from "@/types/api";
import type {
  StockAdjustmentCreatePayload,
  StockBalanceListParams,
  StockLedgerListParams,
  StockReorderPointUpdatePayload,
  StockReservationListParams,
  StockReservationReleasePayload,
  StockTransferActionPayload,
  StockTransferCreatePayload,
  StockTransferListParams,
  StockTransferUpdatePayload,
  WarehouseCreatePayload,
  WarehouseListParams,
  WarehouseUpdatePayload,
} from "@/types/inventory";

export const inventoryQueryKeys = {
  root: (tenantId: string | null) => ["inventory", tenantId ?? "none"] as const,
  warehouses: (tenantId: string | null, params: WarehouseListParams = {}) =>
    ["inventory", tenantId ?? "none", "warehouses", params] as const,
  warehouseDetail: (tenantId: string | null, warehouseId: string) =>
    ["inventory", tenantId ?? "none", "warehouses", warehouseId] as const,
  stock: (tenantId: string | null, params: StockBalanceListParams = {}) =>
    ["inventory", tenantId ?? "none", "stock", params] as const,
  ledger: (tenantId: string | null, params: StockLedgerListParams = {}) =>
    ["inventory", tenantId ?? "none", "ledger", params] as const,
  transfers: (tenantId: string | null, params: StockTransferListParams = {}) =>
    ["inventory", tenantId ?? "none", "transfers", params] as const,
  transferDetail: (tenantId: string | null, transferId: string) =>
    ["inventory", tenantId ?? "none", "transfers", transferId] as const,
  reservations: (
    tenantId: string | null,
    params: StockReservationListParams = {}
  ) => ["inventory", tenantId ?? "none", "reservations", params] as const,
  reservationDetail: (tenantId: string | null, reservationId: string) =>
    ["inventory", tenantId ?? "none", "reservations", reservationId] as const,
  orgSettings: (tenantId: string | null) =>
    ["organizations", tenantId ?? "none", "settings"] as const,
};

function invalidateStockAndLedger(
  queryClient: ReturnType<typeof useQueryClient>,
  tenantId: string | null
) {
  const rootKey = tenantId ?? "none";
  void queryClient.invalidateQueries({
    queryKey: ["inventory", rootKey, "stock"],
  });
  void queryClient.invalidateQueries({
    queryKey: ["inventory", rootKey, "ledger"],
  });
}

// --- Warehouses ---

export function useWarehouses(params: WarehouseListParams = {}, enabled = true) {
  const tenantId = useActiveTenantId();
  return useQuery({
    queryKey: inventoryQueryKeys.warehouses(tenantId, params),
    queryFn: ({ signal }) => listWarehouses(params, signal),
    enabled: Boolean(tenantId && enabled),
  });
}

export function useWarehouse(warehouseId: string, enabled = true) {
  const tenantId = useActiveTenantId();
  return useQuery({
    queryKey: inventoryQueryKeys.warehouseDetail(tenantId, warehouseId),
    queryFn: ({ signal }) => getWarehouse(warehouseId, signal),
    enabled: Boolean(tenantId && warehouseId && enabled),
  });
}

export function useCreateWarehouse() {
  const queryClient = useQueryClient();
  const tenantId = useActiveTenantId();
  return useMutation({
    mutationFn: ({
      payload,
      idempotencyKey,
    }: {
      payload: WarehouseCreatePayload;
      idempotencyKey?: string;
    }) => createWarehouse(payload, idempotencyKey),
    onSuccess: () => {
      void queryClient.invalidateQueries({
        queryKey: ["inventory", tenantId ?? "none", "warehouses"],
      });
    },
  });
}

export function useUpdateWarehouse(warehouseId: string) {
  const queryClient = useQueryClient();
  const tenantId = useActiveTenantId();
  return useMutation({
    mutationFn: (payload: WarehouseUpdatePayload) =>
      updateWarehouse(warehouseId, payload),
    onSuccess: () => {
      void queryClient.invalidateQueries({
        queryKey: ["inventory", tenantId ?? "none", "warehouses"],
      });
      void queryClient.invalidateQueries({
        queryKey: ["inventory", tenantId ?? "none", "stock"],
      });
    },
  });
}

export function useDeleteWarehouse() {
  const queryClient = useQueryClient();
  const tenantId = useActiveTenantId();
  return useMutation({
    mutationFn: (warehouseId: string) => deleteWarehouse(warehouseId),
    onSuccess: () => {
      void queryClient.invalidateQueries({
        queryKey: ["inventory", tenantId ?? "none", "warehouses"],
      });
    },
  });
}

// --- Stock Balances & Adjustments ---

export function useStockBalances(
  params: StockBalanceListParams = {},
  enabled = true
) {
  const tenantId = useActiveTenantId();
  return useQuery({
    queryKey: inventoryQueryKeys.stock(tenantId, params),
    queryFn: ({ signal }) => listStockBalances(params, signal),
    enabled: Boolean(tenantId && enabled),
  });
}

export function useUpdateReorderPoint(balanceId: string) {
  const queryClient = useQueryClient();
  const tenantId = useActiveTenantId();
  return useMutation({
    mutationFn: (payload: StockReorderPointUpdatePayload) =>
      updateReorderPoint(balanceId, payload),
    onSuccess: () => {
      void queryClient.invalidateQueries({
        queryKey: ["inventory", tenantId ?? "none", "stock"],
      });
    },
  });
}

export function useStockLedger(
  params: StockLedgerListParams = {},
  enabled = true
) {
  const tenantId = useActiveTenantId();
  return useQuery({
    queryKey: inventoryQueryKeys.ledger(tenantId, params),
    queryFn: ({ signal }) => listStockLedger(params, signal),
    enabled: Boolean(tenantId && enabled),
  });
}

export function useCreateStockAdjustment() {
  const queryClient = useQueryClient();
  const tenantId = useActiveTenantId();
  return useMutation({
    mutationFn: ({
      payload,
      idempotencyKey,
    }: {
      payload: StockAdjustmentCreatePayload;
      idempotencyKey: string;
    }) => createStockAdjustment(payload, idempotencyKey),
    onSuccess: () => {
      invalidateStockAndLedger(queryClient, tenantId);
    },
  });
}

// --- Stock Transfers ---

export function useStockTransfers(
  params: StockTransferListParams = {},
  enabled = true
) {
  const tenantId = useActiveTenantId();
  return useQuery({
    queryKey: inventoryQueryKeys.transfers(tenantId, params),
    queryFn: ({ signal }) => listStockTransfers(params, signal),
    enabled: Boolean(tenantId && enabled),
  });
}

export function useStockTransfer(transferId: string, enabled = true) {
  const tenantId = useActiveTenantId();
  return useQuery({
    queryKey: inventoryQueryKeys.transferDetail(tenantId, transferId),
    queryFn: ({ signal }) => getStockTransfer(transferId, signal),
    enabled: Boolean(tenantId && transferId && enabled),
  });
}

export function useCreateStockTransfer() {
  const queryClient = useQueryClient();
  const tenantId = useActiveTenantId();
  return useMutation({
    mutationFn: ({
      payload,
      idempotencyKey,
    }: {
      payload: StockTransferCreatePayload;
      idempotencyKey: string;
    }) => createStockTransfer(payload, idempotencyKey),
    onSuccess: () => {
      void queryClient.invalidateQueries({
        queryKey: ["inventory", tenantId ?? "none", "transfers"],
      });
    },
  });
}

export function useUpdateStockTransfer(transferId: string) {
  const queryClient = useQueryClient();
  const tenantId = useActiveTenantId();
  return useMutation({
    mutationFn: (payload: StockTransferUpdatePayload) =>
      updateStockTransfer(transferId, payload),
    onSuccess: () => {
      void queryClient.invalidateQueries({
        queryKey: ["inventory", tenantId ?? "none", "transfers"],
      });
    },
  });
}

export function useDispatchStockTransfer(transferId: string) {
  const queryClient = useQueryClient();
  const tenantId = useActiveTenantId();
  return useMutation({
    mutationFn: ({
      payload,
      idempotencyKey,
    }: {
      payload: StockTransferActionPayload;
      idempotencyKey: string;
    }) => dispatchStockTransfer(transferId, payload, idempotencyKey),
    onSuccess: () => {
      void queryClient.invalidateQueries({
        queryKey: ["inventory", tenantId ?? "none", "transfers"],
      });
      invalidateStockAndLedger(queryClient, tenantId);
    },
  });
}

export function useReceiveStockTransfer(transferId: string) {
  const queryClient = useQueryClient();
  const tenantId = useActiveTenantId();
  return useMutation({
    mutationFn: ({
      payload,
      idempotencyKey,
    }: {
      payload: StockTransferActionPayload;
      idempotencyKey: string;
    }) => receiveStockTransfer(transferId, payload, idempotencyKey),
    onSuccess: () => {
      void queryClient.invalidateQueries({
        queryKey: ["inventory", tenantId ?? "none", "transfers"],
      });
      invalidateStockAndLedger(queryClient, tenantId);
    },
  });
}

export function useCancelStockTransfer(transferId: string) {
  const queryClient = useQueryClient();
  const tenantId = useActiveTenantId();
  return useMutation({
    mutationFn: (payload: StockTransferActionPayload) =>
      cancelStockTransfer(transferId, payload),
    onSuccess: () => {
      void queryClient.invalidateQueries({
        queryKey: ["inventory", tenantId ?? "none", "transfers"],
      });
      invalidateStockAndLedger(queryClient, tenantId);
    },
  });
}

// --- Stock Reservations ---

export function useStockReservations(
  params: StockReservationListParams = {},
  enabled = true
) {
  const tenantId = useActiveTenantId();
  return useQuery({
    queryKey: inventoryQueryKeys.reservations(tenantId, params),
    queryFn: ({ signal }) => listStockReservations(params, signal),
    enabled: Boolean(tenantId && enabled),
  });
}

export function useStockReservation(reservationId: string, enabled = true) {
  const tenantId = useActiveTenantId();
  return useQuery({
    queryKey: inventoryQueryKeys.reservationDetail(tenantId, reservationId),
    queryFn: ({ signal }) => getStockReservation(reservationId, signal),
    enabled: Boolean(tenantId && reservationId && enabled),
  });
}

export function useReleaseStockReservation() {
  const queryClient = useQueryClient();
  const tenantId = useActiveTenantId();
  return useMutation({
    mutationFn: ({
      reservationId,
      payload,
      idempotencyKey,
    }: {
      reservationId: string;
      payload: StockReservationReleasePayload;
      idempotencyKey: string;
    }) => releaseStockReservation(reservationId, payload, idempotencyKey),
    onSuccess: (updated) => {
      void queryClient.invalidateQueries({
        queryKey: ["inventory", tenantId ?? "none", "reservations"],
      });
      invalidateStockAndLedger(queryClient, tenantId);
      if (updated.order_id) {
        void queryClient.invalidateQueries({
          queryKey: ["sales", tenantId ?? "none", "orders", updated.order_id],
        });
      }
    },
  });
}

// --- Organization Settings ---

export function useOrganizationSettings(enabled = true) {
  const tenantId = useActiveTenantId();
  return useQuery({
    queryKey: inventoryQueryKeys.orgSettings(tenantId),
    queryFn: () => getOrganizationSettings(),
    enabled: Boolean(tenantId && enabled),
  });
}

export function useUpdateOrganizationSettings() {
  const queryClient = useQueryClient();
  const tenantId = useActiveTenantId();
  return useMutation({
    mutationFn: (payload: OrganizationSettingUpdatePayload) =>
      updateOrganizationSettings(payload),
    onSuccess: () => {
      void queryClient.invalidateQueries({
        queryKey: inventoryQueryKeys.orgSettings(tenantId),
      });
    },
  });
}
