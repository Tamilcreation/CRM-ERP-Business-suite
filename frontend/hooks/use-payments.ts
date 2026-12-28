"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { useActiveTenantId } from "@/hooks/use-crm";
import {
  activateReceipts,
  allocateReceipt,
  cancelReceipt,
  createPaymentAccount,
  createReceipt,
  getArOpenItems,
  getCustomerAdvancesReconciliation,
  getCustomerOutstanding,
  getReceipt,
  getReceiptsSettings,
  listPaymentAccounts,
  listReceipts,
  postReceipt,
  rejectReceipt,
  reverseReceipt,
  submitReceipt,
  unapplyReceiptAllocation,
  updatePaymentAccount,
  updateReceipt,
} from "@/services/payments";
import type {
  PaymentAccountCreatePayload,
  PaymentAccountUpdatePayload,
  ReceiptAllocatePayload,
  ReceiptCreatePayload,
  ReceiptListParams,
  ReceiptPostPayload,
  ReceiptRejectPayload,
  ReceiptReversePayload,
  ReceiptsActivatePayload,
  ReceiptUnapplyPayload,
  ReceiptUpdatePayload,
  ReceiptVersionActionPayload,
} from "@/types/payments";

export const paymentsQueryKeys = {
  settings: (tenantId: string | null) =>
    ["finance", tenantId ?? "none", "receipts-settings"] as const,
  accounts: (tenantId: string | null, isActive?: boolean) =>
    ["finance", tenantId ?? "none", "payment-accounts", { isActive }] as const,
  receipts: (tenantId: string | null, params: ReceiptListParams = {}) =>
    ["finance", tenantId ?? "none", "receipts", params] as const,
  receiptDetail: (tenantId: string | null, receiptId: string) =>
    ["finance", tenantId ?? "none", "receipts", receiptId] as const,
  openItems: (
    tenantId: string | null,
    asOfDate: string,
    crmAccountId?: string,
    includeSettled = false
  ) =>
    [
      "finance",
      tenantId ?? "none",
      "ar-open-items",
      { asOfDate, crmAccountId, includeSettled },
    ] as const,
  customerOutstanding: (
    tenantId: string | null,
    crmAccountId: string,
    asOfDate: string
  ) =>
    [
      "finance",
      tenantId ?? "none",
      "customer-outstanding",
      crmAccountId,
      asOfDate,
    ] as const,
  advancesRecon: (tenantId: string | null, asOfDate: string) =>
    ["finance", tenantId ?? "none", "advances-reconciliation", asOfDate] as const,
};

function invalidatePaymentScopes(
  qc: ReturnType<typeof useQueryClient>,
  tenantId: string | null,
  includeFinanceControl = false
) {
  const root = tenantId ?? "none";
  void qc.invalidateQueries({ queryKey: ["finance", root, "receipts"] });
  void qc.invalidateQueries({ queryKey: ["finance", root, "ar-open-items"] });
  void qc.invalidateQueries({
    queryKey: ["finance", root, "customer-outstanding"],
  });
  void qc.invalidateQueries({
    queryKey: ["finance", root, "advances-reconciliation"],
  });
  if (includeFinanceControl) {
    void qc.invalidateQueries({ queryKey: ["finance", root, "ar-invoices"] });
    void qc.invalidateQueries({
      queryKey: ["finance", root, "ar-reconciliation"],
    });
    void qc.invalidateQueries({ queryKey: ["finance", root, "journals"] });
    void qc.invalidateQueries({ queryKey: ["finance", root, "reports"] });
  }
}

export function useReceiptsSettings(enabled = true) {
  const tenantId = useActiveTenantId();
  return useQuery({
    queryKey: paymentsQueryKeys.settings(tenantId),
    queryFn: ({ signal }) => getReceiptsSettings(signal),
    enabled: Boolean(tenantId && enabled),
  });
}

export function useActivateReceipts() {
  const tenantId = useActiveTenantId();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({
      payload,
      idempotencyKey,
    }: {
      payload: ReceiptsActivatePayload;
      idempotencyKey?: string;
    }) => activateReceipts(payload, idempotencyKey),
    onSuccess: () => {
      const root = tenantId ?? "none";
      void qc.invalidateQueries({ queryKey: ["finance", root, "receipts-settings"] });
      void qc.invalidateQueries({ queryKey: ["finance", root, "payment-accounts"] });
    },
  });
}

export function usePaymentAccounts(isActive?: boolean, enabled = true) {
  const tenantId = useActiveTenantId();
  return useQuery({
    queryKey: paymentsQueryKeys.accounts(tenantId, isActive),
    queryFn: ({ signal }) => listPaymentAccounts({ is_active: isActive }, signal),
    enabled: Boolean(tenantId && enabled),
  });
}

export function useCreatePaymentAccount() {
  const tenantId = useActiveTenantId();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({
      payload,
      idempotencyKey,
    }: {
      payload: PaymentAccountCreatePayload;
      idempotencyKey?: string;
    }) => createPaymentAccount(payload, idempotencyKey),
    onSuccess: () => {
      void qc.invalidateQueries({
        queryKey: ["finance", tenantId ?? "none", "payment-accounts"],
      });
    },
  });
}

export function useUpdatePaymentAccount() {
  const tenantId = useActiveTenantId();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({
      accountId,
      payload,
    }: {
      accountId: string;
      payload: PaymentAccountUpdatePayload;
    }) => updatePaymentAccount(accountId, payload),
    onSuccess: () => {
      void qc.invalidateQueries({
        queryKey: ["finance", tenantId ?? "none", "payment-accounts"],
      });
    },
  });
}

export function useReceipts(params: ReceiptListParams = {}, enabled = true) {
  const tenantId = useActiveTenantId();
  return useQuery({
    queryKey: paymentsQueryKeys.receipts(tenantId, params),
    queryFn: ({ signal }) => listReceipts(params, signal),
    enabled: Boolean(tenantId && enabled),
  });
}

export function useReceipt(receiptId: string, enabled = true) {
  const tenantId = useActiveTenantId();
  return useQuery({
    queryKey: paymentsQueryKeys.receiptDetail(tenantId, receiptId),
    queryFn: ({ signal }) => getReceipt(receiptId, signal),
    enabled: Boolean(tenantId && receiptId && enabled),
  });
}

export function useCreateReceipt() {
  const tenantId = useActiveTenantId();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({
      payload,
      idempotencyKey,
    }: {
      payload: ReceiptCreatePayload;
      idempotencyKey?: string;
    }) => createReceipt(payload, idempotencyKey),
    onSuccess: () => invalidatePaymentScopes(qc, tenantId),
  });
}

export function useUpdateReceipt() {
  const tenantId = useActiveTenantId();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({
      receiptId,
      payload,
    }: {
      receiptId: string;
      payload: ReceiptUpdatePayload;
    }) => updateReceipt(receiptId, payload),
    onSuccess: () => invalidatePaymentScopes(qc, tenantId),
  });
}

export function useSubmitReceipt() {
  const tenantId = useActiveTenantId();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({
      receiptId,
      payload,
      idempotencyKey,
    }: {
      receiptId: string;
      payload: ReceiptVersionActionPayload;
      idempotencyKey?: string;
    }) => submitReceipt(receiptId, payload, idempotencyKey),
    onSuccess: () => invalidatePaymentScopes(qc, tenantId),
  });
}

export function useRejectReceipt() {
  const tenantId = useActiveTenantId();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({
      receiptId,
      payload,
      idempotencyKey,
    }: {
      receiptId: string;
      payload: ReceiptRejectPayload;
      idempotencyKey?: string;
    }) => rejectReceipt(receiptId, payload, idempotencyKey),
    onSuccess: () => invalidatePaymentScopes(qc, tenantId),
  });
}

export function useCancelReceipt() {
  const tenantId = useActiveTenantId();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({
      receiptId,
      payload,
      idempotencyKey,
    }: {
      receiptId: string;
      payload: ReceiptVersionActionPayload;
      idempotencyKey?: string;
    }) => cancelReceipt(receiptId, payload, idempotencyKey),
    onSuccess: () => invalidatePaymentScopes(qc, tenantId),
  });
}

export function usePostReceipt() {
  const tenantId = useActiveTenantId();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({
      receiptId,
      payload,
      idempotencyKey,
    }: {
      receiptId: string;
      payload: ReceiptPostPayload;
      idempotencyKey?: string;
    }) => postReceipt(receiptId, payload, idempotencyKey),
    onSuccess: () => invalidatePaymentScopes(qc, tenantId, true),
  });
}

export function useAllocateReceipt() {
  const tenantId = useActiveTenantId();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({
      receiptId,
      payload,
      idempotencyKey,
    }: {
      receiptId: string;
      payload: ReceiptAllocatePayload;
      idempotencyKey?: string;
    }) => allocateReceipt(receiptId, payload, idempotencyKey),
    onSuccess: () => invalidatePaymentScopes(qc, tenantId, true),
  });
}

export function useUnapplyReceiptAllocation() {
  const tenantId = useActiveTenantId();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({
      receiptId,
      allocationId,
      payload,
      idempotencyKey,
    }: {
      receiptId: string;
      allocationId: string;
      payload: ReceiptUnapplyPayload;
      idempotencyKey?: string;
    }) => unapplyReceiptAllocation(receiptId, allocationId, payload, idempotencyKey),
    onSuccess: () => invalidatePaymentScopes(qc, tenantId, true),
  });
}

export function useReverseReceipt() {
  const tenantId = useActiveTenantId();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({
      receiptId,
      payload,
      idempotencyKey,
    }: {
      receiptId: string;
      payload: ReceiptReversePayload;
      idempotencyKey?: string;
    }) => reverseReceipt(receiptId, payload, idempotencyKey),
    onSuccess: () => invalidatePaymentScopes(qc, tenantId, true),
  });
}

export function useArOpenItems(
  asOfDate: string,
  crmAccountId?: string,
  includeSettled = false,
  enabled = true
) {
  const tenantId = useActiveTenantId();
  return useQuery({
    queryKey: paymentsQueryKeys.openItems(
      tenantId,
      asOfDate,
      crmAccountId,
      includeSettled
    ),
    queryFn: ({ signal }) =>
      getArOpenItems(
        {
          as_of_date: asOfDate,
          crm_account_id: crmAccountId || undefined,
          include_settled: includeSettled,
        },
        signal
      ),
    enabled: Boolean(tenantId && asOfDate && enabled),
  });
}

export function useCustomerOutstanding(
  crmAccountId: string,
  asOfDate: string,
  enabled = true
) {
  const tenantId = useActiveTenantId();
  return useQuery({
    queryKey: paymentsQueryKeys.customerOutstanding(
      tenantId,
      crmAccountId,
      asOfDate
    ),
    queryFn: ({ signal }) =>
      getCustomerOutstanding(crmAccountId, asOfDate, signal),
    enabled: Boolean(tenantId && crmAccountId && asOfDate && enabled),
  });
}

export function useCustomerAdvancesReconciliation(
  asOfDate: string,
  enabled = true
) {
  const tenantId = useActiveTenantId();
  return useQuery({
    queryKey: paymentsQueryKeys.advancesRecon(tenantId, asOfDate),
    queryFn: ({ signal }) => getCustomerAdvancesReconciliation(asOfDate, signal),
    enabled: Boolean(tenantId && asOfDate && enabled),
  });
}
