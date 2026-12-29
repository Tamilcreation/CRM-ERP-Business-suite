import { apiRequest } from "@/services/api-client";
import { buildQueryString, idempotencyHeaders } from "@/services/sales";
import type {
  ApOpenItemListRead,
  SupplierAdvancesReconciliationRead,
  SupplierPaymentAllocatePayload,
  SupplierPaymentCreatePayload,
  SupplierPaymentDetailRead,
  SupplierPaymentExportParams,
  SupplierPaymentListParams,
  SupplierPaymentListRead,
  SupplierPaymentPostPayload,
  SupplierPaymentRejectPayload,
  SupplierPaymentReversePayload,
  SupplierPaymentsActivatePayload,
  SupplierPaymentsSettingsRead,
  SupplierPaymentUnapplyPayload,
  SupplierPaymentUpdatePayload,
  SupplierPaymentVersionActionPayload,
} from "@/types/supplier-payments";

// --- Settings & Activation (2 endpoints) ---

export function getSupplierPaymentsSettings(
  signal?: AbortSignal
): Promise<SupplierPaymentsSettingsRead> {
  return apiRequest<SupplierPaymentsSettingsRead>(
    "/finance/supplier-payments/settings",
    { signal }
  );
}

export function activateSupplierPayments(
  payload: SupplierPaymentsActivatePayload,
  idempotencyKey?: string
): Promise<SupplierPaymentsSettingsRead> {
  return apiRequest<SupplierPaymentsSettingsRead>(
    "/finance/supplier-payments/activate",
    {
      method: "POST",
      body: payload,
      headers: idempotencyHeaders(idempotencyKey),
    }
  );
}

// --- Supplier Payments Lifecycle (12 endpoints) ---

export function listSupplierPayments(
  params: SupplierPaymentListParams = {},
  signal?: AbortSignal
): Promise<SupplierPaymentListRead> {
  const qs = buildQueryString(params);
  return apiRequest<SupplierPaymentListRead>(
    `/finance/supplier-payments${qs}`,
    { signal }
  );
}

export function exportSupplierPaymentsCsv(
  params: SupplierPaymentExportParams = {}
): Promise<string> {
  const qs = buildQueryString(params);
  return apiRequest<string>(`/finance/supplier-payments/export${qs}`);
}

export function createSupplierPayment(
  payload: SupplierPaymentCreatePayload,
  idempotencyKey?: string
): Promise<SupplierPaymentDetailRead> {
  return apiRequest<SupplierPaymentDetailRead>("/finance/supplier-payments", {
    method: "POST",
    body: payload,
    headers: idempotencyHeaders(idempotencyKey),
  });
}

export function getSupplierPayment(
  payment_id: string,
  signal?: AbortSignal
): Promise<SupplierPaymentDetailRead> {
  return apiRequest<SupplierPaymentDetailRead>(
    `/finance/supplier-payments/${payment_id}`,
    { signal }
  );
}

export function updateSupplierPayment(
  payment_id: string,
  payload: SupplierPaymentUpdatePayload
): Promise<SupplierPaymentDetailRead> {
  return apiRequest<SupplierPaymentDetailRead>(
    `/finance/supplier-payments/${payment_id}`,
    {
      method: "PATCH",
      body: payload,
    }
  );
}

export function submitSupplierPayment(
  payment_id: string,
  payload: SupplierPaymentVersionActionPayload,
  idempotencyKey?: string
): Promise<SupplierPaymentDetailRead> {
  return apiRequest<SupplierPaymentDetailRead>(
    `/finance/supplier-payments/${payment_id}/submit`,
    {
      method: "POST",
      body: payload,
      headers: idempotencyHeaders(idempotencyKey),
    }
  );
}

export function rejectSupplierPayment(
  payment_id: string,
  payload: SupplierPaymentRejectPayload,
  idempotencyKey?: string
): Promise<SupplierPaymentDetailRead> {
  return apiRequest<SupplierPaymentDetailRead>(
    `/finance/supplier-payments/${payment_id}/reject`,
    {
      method: "POST",
      body: payload,
      headers: idempotencyHeaders(idempotencyKey),
    }
  );
}

export function cancelSupplierPayment(
  payment_id: string,
  payload: SupplierPaymentVersionActionPayload,
  idempotencyKey?: string
): Promise<SupplierPaymentDetailRead> {
  return apiRequest<SupplierPaymentDetailRead>(
    `/finance/supplier-payments/${payment_id}/cancel`,
    {
      method: "POST",
      body: payload,
      headers: idempotencyHeaders(idempotencyKey),
    }
  );
}

export function postSupplierPayment(
  payment_id: string,
  payload: SupplierPaymentPostPayload,
  idempotencyKey?: string
): Promise<SupplierPaymentDetailRead> {
  return apiRequest<SupplierPaymentDetailRead>(
    `/finance/supplier-payments/${payment_id}/post`,
    {
      method: "POST",
      body: payload,
      headers: idempotencyHeaders(idempotencyKey),
    }
  );
}

export function allocateSupplierPayment(
  payment_id: string,
  payload: SupplierPaymentAllocatePayload,
  idempotencyKey?: string
): Promise<SupplierPaymentDetailRead> {
  return apiRequest<SupplierPaymentDetailRead>(
    `/finance/supplier-payments/${payment_id}/allocations`,
    {
      method: "POST",
      body: payload,
      headers: idempotencyHeaders(idempotencyKey),
    }
  );
}

export function unapplySupplierPaymentAllocation(
  payment_id: string,
  allocation_id: string,
  payload: SupplierPaymentUnapplyPayload,
  idempotencyKey?: string
): Promise<SupplierPaymentDetailRead> {
  return apiRequest<SupplierPaymentDetailRead>(
    `/finance/supplier-payments/${payment_id}/allocations/${allocation_id}/unapply`,
    {
      method: "POST",
      body: payload,
      headers: idempotencyHeaders(idempotencyKey),
    }
  );
}

export function reverseSupplierPayment(
  payment_id: string,
  payload: SupplierPaymentReversePayload,
  idempotencyKey?: string
): Promise<SupplierPaymentDetailRead> {
  return apiRequest<SupplierPaymentDetailRead>(
    `/finance/supplier-payments/${payment_id}/reverse`,
    {
      method: "POST",
      body: payload,
      headers: idempotencyHeaders(idempotencyKey),
    }
  );
}

// --- Open Items & Advance Reconciliation (2 endpoints) ---

export function getApOpenItems(
  params: {
    as_of_date: string;
    supplier_id?: string;
    include_settled?: boolean;
  },
  signal?: AbortSignal
): Promise<ApOpenItemListRead> {
  const qs = buildQueryString(params);
  return apiRequest<ApOpenItemListRead>(`/finance/open-items/ap${qs}`, {
    signal,
  });
}

export function getSupplierAdvancesReconciliation(
  params: { as_of_date: string },
  signal?: AbortSignal
): Promise<SupplierAdvancesReconciliationRead> {
  const qs = buildQueryString(params);
  return apiRequest<SupplierAdvancesReconciliationRead>(
    `/finance/reconciliation/supplier-advances${qs}`,
    { signal }
  );
}
