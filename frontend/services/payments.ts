import { apiRequest } from "@/services/api-client";
import { buildQueryString, idempotencyHeaders } from "@/services/sales";
import type {
  ArOpenItemListRead,
  CustomerAdvancesReconciliationRead,
  CustomerOutstandingRead,
  PaymentAccountCreatePayload,
  PaymentAccountListRead,
  PaymentAccountRead,
  PaymentAccountUpdatePayload,
  ReceiptAllocatePayload,
  ReceiptCreatePayload,
  ReceiptDetailRead,
  ReceiptExportParams,
  ReceiptListParams,
  ReceiptListRead,
  ReceiptPostPayload,
  ReceiptRejectPayload,
  ReceiptReversePayload,
  ReceiptsActivatePayload,
  ReceiptsSettingsRead,
  ReceiptUnapplyPayload,
  ReceiptUpdatePayload,
  ReceiptVersionActionPayload,
} from "@/types/payments";

// --- Settings, Activation & Payment Accounts (5 endpoints) ---

export function getReceiptsSettings(
  signal?: AbortSignal
): Promise<ReceiptsSettingsRead> {
  return apiRequest<ReceiptsSettingsRead>("/finance/receipts/settings", {
    signal,
  });
}

export function activateReceipts(
  payload: ReceiptsActivatePayload,
  idempotencyKey?: string
): Promise<ReceiptsSettingsRead> {
  return apiRequest<ReceiptsSettingsRead>("/finance/receipts/activate", {
    method: "POST",
    body: payload,
    headers: idempotencyHeaders(idempotencyKey),
  });
}

export function listPaymentAccounts(
  params: { is_active?: boolean } = {},
  signal?: AbortSignal
): Promise<PaymentAccountListRead> {
  const qs = buildQueryString(params);
  return apiRequest<PaymentAccountListRead>(`/finance/payment-accounts${qs}`, {
    signal,
  });
}

export function createPaymentAccount(
  payload: PaymentAccountCreatePayload,
  idempotencyKey?: string
): Promise<PaymentAccountRead> {
  return apiRequest<PaymentAccountRead>("/finance/payment-accounts", {
    method: "POST",
    body: payload,
    headers: idempotencyHeaders(idempotencyKey),
  });
}

export function updatePaymentAccount(
  account_id: string,
  payload: PaymentAccountUpdatePayload
): Promise<PaymentAccountRead> {
  return apiRequest<PaymentAccountRead>(
    `/finance/payment-accounts/${account_id}`,
    {
      method: "PATCH",
      body: payload,
    }
  );
}

// --- Customer Receipts Lifecycle (12 endpoints) ---

export function listReceipts(
  params: ReceiptListParams = {},
  signal?: AbortSignal
): Promise<ReceiptListRead> {
  const qs = buildQueryString(params);
  return apiRequest<ReceiptListRead>(`/finance/receipts${qs}`, { signal });
}

export function exportReceiptsCsv(
  params: ReceiptExportParams = {}
): Promise<string> {
  const qs = buildQueryString(params);
  return apiRequest<string>(`/finance/receipts/export${qs}`);
}

export function createReceipt(
  payload: ReceiptCreatePayload,
  idempotencyKey?: string
): Promise<ReceiptDetailRead> {
  return apiRequest<ReceiptDetailRead>("/finance/receipts", {
    method: "POST",
    body: payload,
    headers: idempotencyHeaders(idempotencyKey),
  });
}

export function getReceipt(
  receipt_id: string,
  signal?: AbortSignal
): Promise<ReceiptDetailRead> {
  return apiRequest<ReceiptDetailRead>(`/finance/receipts/${receipt_id}`, {
    signal,
  });
}

export function updateReceipt(
  receipt_id: string,
  payload: ReceiptUpdatePayload
): Promise<ReceiptDetailRead> {
  return apiRequest<ReceiptDetailRead>(`/finance/receipts/${receipt_id}`, {
    method: "PATCH",
    body: payload,
  });
}

export function submitReceipt(
  receipt_id: string,
  payload: ReceiptVersionActionPayload,
  idempotencyKey?: string
): Promise<ReceiptDetailRead> {
  return apiRequest<ReceiptDetailRead>(
    `/finance/receipts/${receipt_id}/submit`,
    {
      method: "POST",
      body: payload,
      headers: idempotencyHeaders(idempotencyKey),
    }
  );
}

export function rejectReceipt(
  receipt_id: string,
  payload: ReceiptRejectPayload,
  idempotencyKey?: string
): Promise<ReceiptDetailRead> {
  return apiRequest<ReceiptDetailRead>(
    `/finance/receipts/${receipt_id}/reject`,
    {
      method: "POST",
      body: payload,
      headers: idempotencyHeaders(idempotencyKey),
    }
  );
}

export function cancelReceipt(
  receipt_id: string,
  payload: ReceiptVersionActionPayload,
  idempotencyKey?: string
): Promise<ReceiptDetailRead> {
  return apiRequest<ReceiptDetailRead>(
    `/finance/receipts/${receipt_id}/cancel`,
    {
      method: "POST",
      body: payload,
      headers: idempotencyHeaders(idempotencyKey),
    }
  );
}

export function postReceipt(
  receipt_id: string,
  payload: ReceiptPostPayload,
  idempotencyKey?: string
): Promise<ReceiptDetailRead> {
  return apiRequest<ReceiptDetailRead>(`/finance/receipts/${receipt_id}/post`, {
    method: "POST",
    body: payload,
    headers: idempotencyHeaders(idempotencyKey),
  });
}

export function allocateReceipt(
  receipt_id: string,
  payload: ReceiptAllocatePayload,
  idempotencyKey?: string
): Promise<ReceiptDetailRead> {
  return apiRequest<ReceiptDetailRead>(
    `/finance/receipts/${receipt_id}/allocations`,
    {
      method: "POST",
      body: payload,
      headers: idempotencyHeaders(idempotencyKey),
    }
  );
}

export function unapplyReceiptAllocation(
  receipt_id: string,
  allocation_id: string,
  payload: ReceiptUnapplyPayload,
  idempotencyKey?: string
): Promise<ReceiptDetailRead> {
  return apiRequest<ReceiptDetailRead>(
    `/finance/receipts/${receipt_id}/allocations/${allocation_id}/unapply`,
    {
      method: "POST",
      body: payload,
      headers: idempotencyHeaders(idempotencyKey),
    }
  );
}

export function reverseReceipt(
  receipt_id: string,
  payload: ReceiptReversePayload,
  idempotencyKey?: string
): Promise<ReceiptDetailRead> {
  return apiRequest<ReceiptDetailRead>(
    `/finance/receipts/${receipt_id}/reverse`,
    {
      method: "POST",
      body: payload,
      headers: idempotencyHeaders(idempotencyKey),
    }
  );
}

// --- Open Items, Customer Outstanding & Advance Reconciliation (3 endpoints) ---

export function getArOpenItems(
  params: {
    as_of_date: string;
    crm_account_id?: string;
    include_settled?: boolean;
  },
  signal?: AbortSignal
): Promise<ArOpenItemListRead> {
  const qs = buildQueryString(params);
  return apiRequest<ArOpenItemListRead>(`/finance/open-items/ar${qs}`, {
    signal,
  });
}

export function getCustomerOutstanding(
  crm_account_id: string,
  as_of_date: string,
  signal?: AbortSignal
): Promise<CustomerOutstandingRead> {
  const qs = buildQueryString({ as_of_date });
  return apiRequest<CustomerOutstandingRead>(
    `/finance/customers/${crm_account_id}/outstanding${qs}`,
    { signal }
  );
}

export function getCustomerAdvancesReconciliation(
  as_of_date: string,
  signal?: AbortSignal
): Promise<CustomerAdvancesReconciliationRead> {
  const qs = buildQueryString({ as_of_date });
  return apiRequest<CustomerAdvancesReconciliationRead>(
    `/finance/reconciliation/customer-advances${qs}`,
    { signal }
  );
}
