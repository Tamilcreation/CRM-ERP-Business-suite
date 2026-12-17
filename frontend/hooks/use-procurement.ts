"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { useActiveTenantId } from "@/hooks/use-crm";
import {
  approvePurchaseOrder,
  approveRequisition,
  cancelPurchaseOrder,
  closePurchaseOrder,
  convertRequisitionToPo,
  createGoodsReceipt,
  createPurchaseOrder,
  createRequisition,
  createSupplier,
  deleteGoodsReceipt,
  deletePurchaseOrder,
  deleteRequisition,
  deleteSupplier,
  getGoodsReceipt,
  getPurchaseOrder,
  getRequisition,
  getSupplier,
  listGoodsReceipts,
  listPurchaseOrders,
  listRequisitions,
  listSuppliers,
  postGoodsReceipt,
  rejectRequisition,
  reverseGoodsReceipt,
  sendPurchaseOrder,
  submitRequisition,
  updateGoodsReceipt,
  updatePurchaseOrder,
  updateRequisition,
  updateSupplier,
} from "@/services/procurement";
import type {
  GoodsReceiptCreatePayload,
  GoodsReceiptListParams,
  GoodsReceiptReversePayload,
  GoodsReceiptUpdatePayload,
  ProcurementVersionActionPayload,
  PurchaseOrderCreatePayload,
  PurchaseOrderListParams,
  PurchaseOrderReasonActionPayload,
  PurchaseOrderUpdatePayload,
  PurchaseRequisitionConvertPayload,
  PurchaseRequisitionCreatePayload,
  PurchaseRequisitionListParams,
  PurchaseRequisitionRejectPayload,
  PurchaseRequisitionUpdatePayload,
  SupplierCreatePayload,
  SupplierListParams,
  SupplierUpdatePayload,
} from "@/types/procurement";

export const procurementQueryKeys = {
  root: (tenantId: string | null) =>
    ["procurement", tenantId ?? "none"] as const,
  suppliers: (tenantId: string | null, params: SupplierListParams = {}) =>
    ["procurement", tenantId ?? "none", "suppliers", params] as const,
  supplierDetail: (tenantId: string | null, supplierId: string) =>
    ["procurement", tenantId ?? "none", "suppliers", supplierId] as const,
  requisitions: (
    tenantId: string | null,
    params: PurchaseRequisitionListParams = {}
  ) => ["procurement", tenantId ?? "none", "requisitions", params] as const,
  requisitionDetail: (tenantId: string | null, prId: string) =>
    ["procurement", tenantId ?? "none", "requisitions", prId] as const,
  orders: (tenantId: string | null, params: PurchaseOrderListParams = {}) =>
    ["procurement", tenantId ?? "none", "orders", params] as const,
  orderDetail: (tenantId: string | null, poId: string) =>
    ["procurement", tenantId ?? "none", "orders", poId] as const,
  receipts: (tenantId: string | null, params: GoodsReceiptListParams = {}) =>
    ["procurement", tenantId ?? "none", "receipts", params] as const,
  receiptDetail: (tenantId: string | null, grnId: string) =>
    ["procurement", tenantId ?? "none", "receipts", grnId] as const,
};

function invalidateProcurementPrefix(
  queryClient: ReturnType<typeof useQueryClient>,
  tenantId: string | null,
  scope: "suppliers" | "requisitions" | "orders" | "receipts"
) {
  void queryClient.invalidateQueries({
    queryKey: ["procurement", tenantId ?? "none", scope],
  });
}

function invalidateInventoryStockAndLedger(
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

// --- Suppliers ---

export function useSuppliers(params: SupplierListParams = {}, enabled = true) {
  const tenantId = useActiveTenantId();
  return useQuery({
    queryKey: procurementQueryKeys.suppliers(tenantId, params),
    queryFn: ({ signal }) => listSuppliers(params, signal),
    enabled: Boolean(tenantId && enabled),
  });
}

export function useSupplierDetail(supplierId: string, enabled = true) {
  const tenantId = useActiveTenantId();
  return useQuery({
    queryKey: procurementQueryKeys.supplierDetail(tenantId, supplierId),
    queryFn: ({ signal }) => getSupplier(supplierId, signal),
    enabled: Boolean(tenantId && supplierId && enabled),
  });
}

export function useCreateSupplier() {
  const queryClient = useQueryClient();
  const tenantId = useActiveTenantId();
  return useMutation({
    mutationFn: ({
      payload,
      idempotencyKey,
    }: {
      payload: SupplierCreatePayload;
      idempotencyKey: string;
    }) => createSupplier(payload, idempotencyKey),
    onSuccess: () =>
      invalidateProcurementPrefix(queryClient, tenantId, "suppliers"),
  });
}

export function useUpdateSupplier(supplierId: string) {
  const queryClient = useQueryClient();
  const tenantId = useActiveTenantId();
  return useMutation({
    mutationFn: (payload: SupplierUpdatePayload) =>
      updateSupplier(supplierId, payload),
    onSuccess: () =>
      invalidateProcurementPrefix(queryClient, tenantId, "suppliers"),
  });
}

export function useDeleteSupplier() {
  const queryClient = useQueryClient();
  const tenantId = useActiveTenantId();
  return useMutation({
    mutationFn: (supplierId: string) => deleteSupplier(supplierId),
    onSuccess: () =>
      invalidateProcurementPrefix(queryClient, tenantId, "suppliers"),
  });
}

// --- Purchase Requisitions ---

export function useRequisitions(
  params: PurchaseRequisitionListParams = {},
  enabled = true
) {
  const tenantId = useActiveTenantId();
  return useQuery({
    queryKey: procurementQueryKeys.requisitions(tenantId, params),
    queryFn: ({ signal }) => listRequisitions(params, signal),
    enabled: Boolean(tenantId && enabled),
  });
}

export function useRequisitionDetail(prId: string, enabled = true) {
  const tenantId = useActiveTenantId();
  return useQuery({
    queryKey: procurementQueryKeys.requisitionDetail(tenantId, prId),
    queryFn: ({ signal }) => getRequisition(prId, signal),
    enabled: Boolean(tenantId && prId && enabled),
  });
}

export function useCreateRequisition() {
  const queryClient = useQueryClient();
  const tenantId = useActiveTenantId();
  return useMutation({
    mutationFn: ({
      payload,
      idempotencyKey,
    }: {
      payload: PurchaseRequisitionCreatePayload;
      idempotencyKey: string;
    }) => createRequisition(payload, idempotencyKey),
    onSuccess: () =>
      invalidateProcurementPrefix(queryClient, tenantId, "requisitions"),
  });
}

export function useUpdateRequisition(prId: string) {
  const queryClient = useQueryClient();
  const tenantId = useActiveTenantId();
  return useMutation({
    mutationFn: (payload: PurchaseRequisitionUpdatePayload) =>
      updateRequisition(prId, payload),
    onSuccess: () =>
      invalidateProcurementPrefix(queryClient, tenantId, "requisitions"),
  });
}

export function useDeleteRequisition() {
  const queryClient = useQueryClient();
  const tenantId = useActiveTenantId();
  return useMutation({
    mutationFn: (prId: string) => deleteRequisition(prId),
    onSuccess: () =>
      invalidateProcurementPrefix(queryClient, tenantId, "requisitions"),
  });
}

export function useSubmitRequisition(prId: string) {
  const queryClient = useQueryClient();
  const tenantId = useActiveTenantId();
  return useMutation({
    mutationFn: ({
      payload,
      idempotencyKey,
    }: {
      payload: ProcurementVersionActionPayload;
      idempotencyKey: string;
    }) => submitRequisition(prId, payload, idempotencyKey),
    onSuccess: () =>
      invalidateProcurementPrefix(queryClient, tenantId, "requisitions"),
  });
}

export function useApproveRequisition(prId: string) {
  const queryClient = useQueryClient();
  const tenantId = useActiveTenantId();
  return useMutation({
    mutationFn: ({
      payload,
      idempotencyKey,
    }: {
      payload: ProcurementVersionActionPayload;
      idempotencyKey: string;
    }) => approveRequisition(prId, payload, idempotencyKey),
    onSuccess: () =>
      invalidateProcurementPrefix(queryClient, tenantId, "requisitions"),
  });
}

export function useRejectRequisition(prId: string) {
  const queryClient = useQueryClient();
  const tenantId = useActiveTenantId();
  return useMutation({
    mutationFn: ({
      payload,
      idempotencyKey,
    }: {
      payload: PurchaseRequisitionRejectPayload;
      idempotencyKey: string;
    }) => rejectRequisition(prId, payload, idempotencyKey),
    onSuccess: () =>
      invalidateProcurementPrefix(queryClient, tenantId, "requisitions"),
  });
}

export function useConvertRequisitionToPo(prId: string) {
  const queryClient = useQueryClient();
  const tenantId = useActiveTenantId();
  return useMutation({
    mutationFn: ({
      payload,
      idempotencyKey,
    }: {
      payload: PurchaseRequisitionConvertPayload;
      idempotencyKey: string;
    }) => convertRequisitionToPo(prId, payload, idempotencyKey),
    onSuccess: () => {
      invalidateProcurementPrefix(queryClient, tenantId, "requisitions");
      invalidateProcurementPrefix(queryClient, tenantId, "orders");
    },
  });
}

// --- Purchase Orders ---

export function usePurchaseOrders(
  params: PurchaseOrderListParams = {},
  enabled = true
) {
  const tenantId = useActiveTenantId();
  return useQuery({
    queryKey: procurementQueryKeys.orders(tenantId, params),
    queryFn: ({ signal }) => listPurchaseOrders(params, signal),
    enabled: Boolean(tenantId && enabled),
  });
}

export function usePurchaseOrderDetail(poId: string, enabled = true) {
  const tenantId = useActiveTenantId();
  return useQuery({
    queryKey: procurementQueryKeys.orderDetail(tenantId, poId),
    queryFn: ({ signal }) => getPurchaseOrder(poId, signal),
    enabled: Boolean(tenantId && poId && enabled),
  });
}

export function useCreatePurchaseOrder() {
  const queryClient = useQueryClient();
  const tenantId = useActiveTenantId();
  return useMutation({
    mutationFn: ({
      payload,
      idempotencyKey,
    }: {
      payload: PurchaseOrderCreatePayload;
      idempotencyKey: string;
    }) => createPurchaseOrder(payload, idempotencyKey),
    onSuccess: () =>
      invalidateProcurementPrefix(queryClient, tenantId, "orders"),
  });
}

export function useUpdatePurchaseOrder(poId: string) {
  const queryClient = useQueryClient();
  const tenantId = useActiveTenantId();
  return useMutation({
    mutationFn: (payload: PurchaseOrderUpdatePayload) =>
      updatePurchaseOrder(poId, payload),
    onSuccess: () =>
      invalidateProcurementPrefix(queryClient, tenantId, "orders"),
  });
}

export function useDeletePurchaseOrder() {
  const queryClient = useQueryClient();
  const tenantId = useActiveTenantId();
  return useMutation({
    mutationFn: (poId: string) => deletePurchaseOrder(poId),
    onSuccess: () =>
      invalidateProcurementPrefix(queryClient, tenantId, "orders"),
  });
}

export function useApprovePurchaseOrder(poId: string) {
  const queryClient = useQueryClient();
  const tenantId = useActiveTenantId();
  return useMutation({
    mutationFn: ({
      payload,
      idempotencyKey,
    }: {
      payload: ProcurementVersionActionPayload;
      idempotencyKey: string;
    }) => approvePurchaseOrder(poId, payload, idempotencyKey),
    onSuccess: () =>
      invalidateProcurementPrefix(queryClient, tenantId, "orders"),
  });
}

export function useSendPurchaseOrder(poId: string) {
  const queryClient = useQueryClient();
  const tenantId = useActiveTenantId();
  return useMutation({
    mutationFn: ({
      payload,
      idempotencyKey,
    }: {
      payload: ProcurementVersionActionPayload;
      idempotencyKey: string;
    }) => sendPurchaseOrder(poId, payload, idempotencyKey),
    onSuccess: () =>
      invalidateProcurementPrefix(queryClient, tenantId, "orders"),
  });
}

export function useCancelPurchaseOrder(poId: string) {
  const queryClient = useQueryClient();
  const tenantId = useActiveTenantId();
  return useMutation({
    mutationFn: ({
      payload,
      idempotencyKey,
    }: {
      payload: PurchaseOrderReasonActionPayload;
      idempotencyKey: string;
    }) => cancelPurchaseOrder(poId, payload, idempotencyKey),
    onSuccess: () =>
      invalidateProcurementPrefix(queryClient, tenantId, "orders"),
  });
}

export function useClosePurchaseOrder(poId: string) {
  const queryClient = useQueryClient();
  const tenantId = useActiveTenantId();
  return useMutation({
    mutationFn: ({
      payload,
      idempotencyKey,
    }: {
      payload: PurchaseOrderReasonActionPayload;
      idempotencyKey: string;
    }) => closePurchaseOrder(poId, payload, idempotencyKey),
    onSuccess: () =>
      invalidateProcurementPrefix(queryClient, tenantId, "orders"),
  });
}

// --- Goods Receipts & Reversals ---

export function useGoodsReceipts(
  params: GoodsReceiptListParams = {},
  enabled = true
) {
  const tenantId = useActiveTenantId();
  return useQuery({
    queryKey: procurementQueryKeys.receipts(tenantId, params),
    queryFn: ({ signal }) => listGoodsReceipts(params, signal),
    enabled: Boolean(tenantId && enabled),
  });
}

export function useGoodsReceiptDetail(grnId: string, enabled = true) {
  const tenantId = useActiveTenantId();
  return useQuery({
    queryKey: procurementQueryKeys.receiptDetail(tenantId, grnId),
    queryFn: ({ signal }) => getGoodsReceipt(grnId, signal),
    enabled: Boolean(tenantId && grnId && enabled),
  });
}

export function useCreateGoodsReceipt() {
  const queryClient = useQueryClient();
  const tenantId = useActiveTenantId();
  return useMutation({
    mutationFn: ({
      payload,
      idempotencyKey,
    }: {
      payload: GoodsReceiptCreatePayload;
      idempotencyKey: string;
    }) => createGoodsReceipt(payload, idempotencyKey),
    onSuccess: () => {
      invalidateProcurementPrefix(queryClient, tenantId, "receipts");
      invalidateProcurementPrefix(queryClient, tenantId, "orders");
    },
  });
}

export function useUpdateGoodsReceipt(grnId: string) {
  const queryClient = useQueryClient();
  const tenantId = useActiveTenantId();
  return useMutation({
    mutationFn: (payload: GoodsReceiptUpdatePayload) =>
      updateGoodsReceipt(grnId, payload),
    onSuccess: () => {
      invalidateProcurementPrefix(queryClient, tenantId, "receipts");
      invalidateProcurementPrefix(queryClient, tenantId, "orders");
    },
  });
}

export function useDeleteGoodsReceipt() {
  const queryClient = useQueryClient();
  const tenantId = useActiveTenantId();
  return useMutation({
    mutationFn: (grnId: string) => deleteGoodsReceipt(grnId),
    onSuccess: () => {
      invalidateProcurementPrefix(queryClient, tenantId, "receipts");
      invalidateProcurementPrefix(queryClient, tenantId, "orders");
    },
  });
}

export function usePostGoodsReceipt(grnId: string) {
  const queryClient = useQueryClient();
  const tenantId = useActiveTenantId();
  return useMutation({
    mutationFn: ({
      payload,
      idempotencyKey,
    }: {
      payload: ProcurementVersionActionPayload;
      idempotencyKey: string;
    }) => postGoodsReceipt(grnId, payload, idempotencyKey),
    onSuccess: () => {
      invalidateProcurementPrefix(queryClient, tenantId, "receipts");
      invalidateProcurementPrefix(queryClient, tenantId, "orders");
      invalidateInventoryStockAndLedger(queryClient, tenantId);
    },
  });
}

export function useReverseGoodsReceipt(grnId: string) {
  const queryClient = useQueryClient();
  const tenantId = useActiveTenantId();
  return useMutation({
    mutationFn: ({
      payload,
      idempotencyKey,
    }: {
      payload: GoodsReceiptReversePayload;
      idempotencyKey: string;
    }) => reverseGoodsReceipt(grnId, payload, idempotencyKey),
    onSuccess: () => {
      invalidateProcurementPrefix(queryClient, tenantId, "receipts");
      invalidateProcurementPrefix(queryClient, tenantId, "orders");
      invalidateInventoryStockAndLedger(queryClient, tenantId);
    },
  });
}
