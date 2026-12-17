import { apiRequest } from "@/services/api-client";
import { buildQueryString, idempotencyHeaders } from "@/services/sales";
import type { PaginatedResponse } from "@/types/api";
import type {
  GoodsReceiptCreatePayload,
  GoodsReceiptDetailRead,
  GoodsReceiptListParams,
  GoodsReceiptRead,
  GoodsReceiptReversePayload,
  GoodsReceiptUpdatePayload,
  ProcurementVersionActionPayload,
  PurchaseOrderCreatePayload,
  PurchaseOrderDetailRead,
  PurchaseOrderListParams,
  PurchaseOrderRead,
  PurchaseOrderReasonActionPayload,
  PurchaseOrderUpdatePayload,
  PurchaseRequisitionConvertPayload,
  PurchaseRequisitionCreatePayload,
  PurchaseRequisitionDetailRead,
  PurchaseRequisitionListParams,
  PurchaseRequisitionRead,
  PurchaseRequisitionRejectPayload,
  PurchaseRequisitionUpdatePayload,
  SupplierCreatePayload,
  SupplierListParams,
  SupplierRead,
  SupplierUpdatePayload,
} from "@/types/procurement";

// --- Suppliers ---

export function listSuppliers(
  params: SupplierListParams = {},
  signal?: AbortSignal
): Promise<PaginatedResponse<SupplierRead>> {
  const qs = buildQueryString(params);
  return apiRequest<PaginatedResponse<SupplierRead>>(
    `/procurement/suppliers${qs}`,
    { signal }
  );
}

export function exportSuppliersCsv(
  params: Omit<SupplierListParams, "limit" | "offset"> = {}
): Promise<string> {
  const qs = buildQueryString(params);
  return apiRequest<string>(`/procurement/suppliers/export${qs}`);
}

export function createSupplier(
  payload: SupplierCreatePayload,
  idempotencyKey?: string
): Promise<SupplierRead> {
  return apiRequest<SupplierRead>("/procurement/suppliers", {
    method: "POST",
    body: payload,
    headers: idempotencyHeaders(idempotencyKey),
  });
}

export function getSupplier(
  supplierId: string,
  signal?: AbortSignal
): Promise<SupplierRead> {
  return apiRequest<SupplierRead>(`/procurement/suppliers/${supplierId}`, {
    signal,
  });
}

export function updateSupplier(
  supplierId: string,
  payload: SupplierUpdatePayload
): Promise<SupplierRead> {
  return apiRequest<SupplierRead>(`/procurement/suppliers/${supplierId}`, {
    method: "PATCH",
    body: payload,
  });
}

export function deleteSupplier(supplierId: string): Promise<void> {
  return apiRequest<void>(`/procurement/suppliers/${supplierId}`, {
    method: "DELETE",
  });
}

// --- Purchase Requisitions ---

export function listRequisitions(
  params: PurchaseRequisitionListParams = {},
  signal?: AbortSignal
): Promise<PaginatedResponse<PurchaseRequisitionRead>> {
  const qs = buildQueryString(params);
  return apiRequest<PaginatedResponse<PurchaseRequisitionRead>>(
    `/procurement/requisitions${qs}`,
    { signal }
  );
}

export function createRequisition(
  payload: PurchaseRequisitionCreatePayload,
  idempotencyKey?: string
): Promise<PurchaseRequisitionDetailRead> {
  return apiRequest<PurchaseRequisitionDetailRead>("/procurement/requisitions", {
    method: "POST",
    body: payload,
    headers: idempotencyHeaders(idempotencyKey),
  });
}

export function getRequisition(
  prId: string,
  signal?: AbortSignal
): Promise<PurchaseRequisitionDetailRead> {
  return apiRequest<PurchaseRequisitionDetailRead>(
    `/procurement/requisitions/${prId}`,
    { signal }
  );
}

export function updateRequisition(
  prId: string,
  payload: PurchaseRequisitionUpdatePayload
): Promise<PurchaseRequisitionDetailRead> {
  return apiRequest<PurchaseRequisitionDetailRead>(
    `/procurement/requisitions/${prId}`,
    {
      method: "PATCH",
      body: payload,
    }
  );
}

export function deleteRequisition(prId: string): Promise<void> {
  return apiRequest<void>(`/procurement/requisitions/${prId}`, {
    method: "DELETE",
  });
}

export function submitRequisition(
  prId: string,
  payload: ProcurementVersionActionPayload,
  idempotencyKey?: string
): Promise<PurchaseRequisitionDetailRead> {
  return apiRequest<PurchaseRequisitionDetailRead>(
    `/procurement/requisitions/${prId}/submit`,
    {
      method: "POST",
      body: payload,
      headers: idempotencyHeaders(idempotencyKey),
    }
  );
}

export function approveRequisition(
  prId: string,
  payload: ProcurementVersionActionPayload,
  idempotencyKey?: string
): Promise<PurchaseRequisitionDetailRead> {
  return apiRequest<PurchaseRequisitionDetailRead>(
    `/procurement/requisitions/${prId}/approve`,
    {
      method: "POST",
      body: payload,
      headers: idempotencyHeaders(idempotencyKey),
    }
  );
}

export function rejectRequisition(
  prId: string,
  payload: PurchaseRequisitionRejectPayload,
  idempotencyKey?: string
): Promise<PurchaseRequisitionDetailRead> {
  return apiRequest<PurchaseRequisitionDetailRead>(
    `/procurement/requisitions/${prId}/reject`,
    {
      method: "POST",
      body: payload,
      headers: idempotencyHeaders(idempotencyKey),
    }
  );
}

export function convertRequisitionToPo(
  prId: string,
  payload: PurchaseRequisitionConvertPayload,
  idempotencyKey?: string
): Promise<PurchaseOrderDetailRead> {
  return apiRequest<PurchaseOrderDetailRead>(
    `/procurement/requisitions/${prId}/convert-to-po`,
    {
      method: "POST",
      body: payload,
      headers: idempotencyHeaders(idempotencyKey),
    }
  );
}

// --- Purchase Orders ---

export function listPurchaseOrders(
  params: PurchaseOrderListParams = {},
  signal?: AbortSignal
): Promise<PaginatedResponse<PurchaseOrderRead>> {
  const qs = buildQueryString(params);
  return apiRequest<PaginatedResponse<PurchaseOrderRead>>(
    `/procurement/orders${qs}`,
    { signal }
  );
}

export function exportPurchaseOrdersCsv(
  params: Omit<PurchaseOrderListParams, "limit" | "offset"> = {}
): Promise<string> {
  const qs = buildQueryString(params);
  return apiRequest<string>(`/procurement/orders/export${qs}`);
}

export function createPurchaseOrder(
  payload: PurchaseOrderCreatePayload,
  idempotencyKey?: string
): Promise<PurchaseOrderDetailRead> {
  return apiRequest<PurchaseOrderDetailRead>("/procurement/orders", {
    method: "POST",
    body: payload,
    headers: idempotencyHeaders(idempotencyKey),
  });
}

export function getPurchaseOrder(
  poId: string,
  signal?: AbortSignal
): Promise<PurchaseOrderDetailRead> {
  return apiRequest<PurchaseOrderDetailRead>(`/procurement/orders/${poId}`, {
    signal,
  });
}

export function updatePurchaseOrder(
  poId: string,
  payload: PurchaseOrderUpdatePayload
): Promise<PurchaseOrderDetailRead> {
  return apiRequest<PurchaseOrderDetailRead>(`/procurement/orders/${poId}`, {
    method: "PATCH",
    body: payload,
  });
}

export function deletePurchaseOrder(poId: string): Promise<void> {
  return apiRequest<void>(`/procurement/orders/${poId}`, {
    method: "DELETE",
  });
}

export function approvePurchaseOrder(
  poId: string,
  payload: ProcurementVersionActionPayload,
  idempotencyKey?: string
): Promise<PurchaseOrderDetailRead> {
  return apiRequest<PurchaseOrderDetailRead>(
    `/procurement/orders/${poId}/approve`,
    {
      method: "POST",
      body: payload,
      headers: idempotencyHeaders(idempotencyKey),
    }
  );
}

export function sendPurchaseOrder(
  poId: string,
  payload: ProcurementVersionActionPayload,
  idempotencyKey?: string
): Promise<PurchaseOrderDetailRead> {
  return apiRequest<PurchaseOrderDetailRead>(
    `/procurement/orders/${poId}/send`,
    {
      method: "POST",
      body: payload,
      headers: idempotencyHeaders(idempotencyKey),
    }
  );
}

export function cancelPurchaseOrder(
  poId: string,
  payload: PurchaseOrderReasonActionPayload,
  idempotencyKey?: string
): Promise<PurchaseOrderDetailRead> {
  return apiRequest<PurchaseOrderDetailRead>(
    `/procurement/orders/${poId}/cancel`,
    {
      method: "POST",
      body: payload,
      headers: idempotencyHeaders(idempotencyKey),
    }
  );
}

export function closePurchaseOrder(
  poId: string,
  payload: PurchaseOrderReasonActionPayload,
  idempotencyKey?: string
): Promise<PurchaseOrderDetailRead> {
  return apiRequest<PurchaseOrderDetailRead>(
    `/procurement/orders/${poId}/close`,
    {
      method: "POST",
      body: payload,
      headers: idempotencyHeaders(idempotencyKey),
    }
  );
}

// --- Goods Receipts & Reversals ---

export function listGoodsReceipts(
  params: GoodsReceiptListParams = {},
  signal?: AbortSignal
): Promise<PaginatedResponse<GoodsReceiptRead>> {
  const qs = buildQueryString(params);
  return apiRequest<PaginatedResponse<GoodsReceiptRead>>(
    `/procurement/receipts${qs}`,
    { signal }
  );
}

export function exportGoodsReceiptsCsv(
  params: Omit<GoodsReceiptListParams, "limit" | "offset"> = {}
): Promise<string> {
  const qs = buildQueryString(params);
  return apiRequest<string>(`/procurement/receipts/export${qs}`);
}

export function createGoodsReceipt(
  payload: GoodsReceiptCreatePayload,
  idempotencyKey?: string
): Promise<GoodsReceiptDetailRead> {
  return apiRequest<GoodsReceiptDetailRead>("/procurement/receipts", {
    method: "POST",
    body: payload,
    headers: idempotencyHeaders(idempotencyKey),
  });
}

export function getGoodsReceipt(
  grnId: string,
  signal?: AbortSignal
): Promise<GoodsReceiptDetailRead> {
  return apiRequest<GoodsReceiptDetailRead>(`/procurement/receipts/${grnId}`, {
    signal,
  });
}

export function updateGoodsReceipt(
  grnId: string,
  payload: GoodsReceiptUpdatePayload
): Promise<GoodsReceiptDetailRead> {
  return apiRequest<GoodsReceiptDetailRead>(`/procurement/receipts/${grnId}`, {
    method: "PATCH",
    body: payload,
  });
}

export function deleteGoodsReceipt(grnId: string): Promise<void> {
  return apiRequest<void>(`/procurement/receipts/${grnId}`, {
    method: "DELETE",
  });
}

export function postGoodsReceipt(
  grnId: string,
  payload: ProcurementVersionActionPayload,
  idempotencyKey?: string
): Promise<GoodsReceiptDetailRead> {
  return apiRequest<GoodsReceiptDetailRead>(
    `/procurement/receipts/${grnId}/post`,
    {
      method: "POST",
      body: payload,
      headers: idempotencyHeaders(idempotencyKey),
    }
  );
}

export function reverseGoodsReceipt(
  grnId: string,
  payload: GoodsReceiptReversePayload,
  idempotencyKey?: string
): Promise<GoodsReceiptDetailRead> {
  return apiRequest<GoodsReceiptDetailRead>(
    `/procurement/receipts/${grnId}/reverse`,
    {
      method: "POST",
      body: payload,
      headers: idempotencyHeaders(idempotencyKey),
    }
  );
}
