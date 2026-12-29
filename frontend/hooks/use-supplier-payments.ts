"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { useActiveTenantId } from "@/hooks/use-crm";
import {
  activateSupplierPayments,
  allocateSupplierPayment,
  cancelSupplierPayment,
  createSupplierPayment,
  getApOpenItems,
  getSupplierAdvancesReconciliation,
  getSupplierPayment,
  getSupplierPaymentsSettings,
  listSupplierPayments,
  postSupplierPayment,
  rejectSupplierPayment,
  reverseSupplierPayment,
  submitSupplierPayment,
  unapplySupplierPaymentAllocation,
  updateSupplierPayment,
} from "@/services/supplier-payments";
import type {
  SupplierPaymentAllocatePayload,
  SupplierPaymentCreatePayload,
  SupplierPaymentListParams,
  SupplierPaymentPostPayload,
  SupplierPaymentRejectPayload,
  SupplierPaymentReversePayload,
  SupplierPaymentsActivatePayload,
  SupplierPaymentUnapplyPayload,
  SupplierPaymentUpdatePayload,
  SupplierPaymentVersionActionPayload,
} from "@/types/supplier-payments";

export const supplierPaymentsQueryKeys = {
  settings: (tenantId: string | null) =>
    ["finance", tenantId ?? "none", "supplier-payments-settings"] as const,
  list: (tenantId: string | null, params: SupplierPaymentListParams = {}) =>
    ["finance", tenantId ?? "none", "supplier-payments", params] as const,
  detail: (tenantId: string | null, paymentId: string) =>
    ["finance", tenantId ?? "none", "supplier-payments", paymentId] as const,
  openItems: (
    tenantId: string | null,
    asOfDate: string,
    supplierId?: string,
    includeSettled = false
  ) =>
    [
      "finance",
      tenantId ?? "none",
      "ap-open-items",
      { asOfDate, supplierId, includeSettled },
    ] as const,
  advancesRecon: (tenantId: string | null, asOfDate: string) =>
    [
      "finance",
      tenantId ?? "none",
      "supplier-advances-reconciliation",
      asOfDate,
    ] as const,
};

function invalidateSupplierPaymentScopes(
  qc: ReturnType<typeof useQueryClient>,
  tenantId: string | null,
  includeApControl = false
) {
  const root = tenantId ?? "none";
  void qc.invalidateQueries({
    queryKey: ["finance", root, "supplier-payments"],
  });
  void qc.invalidateQueries({ queryKey: ["finance", root, "ap-open-items"] });
  void qc.invalidateQueries({
    queryKey: ["finance", root, "supplier-advances-reconciliation"],
  });
  if (includeApControl) {
    void qc.invalidateQueries({ queryKey: ["finance", root, "ap-bills"] });
    void qc.invalidateQueries({
      queryKey: ["finance", root, "ap-reconciliation"],
    });
    void qc.invalidateQueries({
      queryKey: ["finance", root, "ap-supplier-outstanding"],
    });
    void qc.invalidateQueries({ queryKey: ["finance", root, "journals"] });
    void qc.invalidateQueries({ queryKey: ["finance", root, "reports"] });
  }
}

export function useSupplierPaymentsSettings(enabled = true) {
  const tenantId = useActiveTenantId();
  return useQuery({
    queryKey: supplierPaymentsQueryKeys.settings(tenantId),
    queryFn: ({ signal }) => getSupplierPaymentsSettings(signal),
    enabled: Boolean(tenantId && enabled),
  });
}

export function useActivateSupplierPayments() {
  const tenantId = useActiveTenantId();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({
      payload,
      idempotencyKey,
    }: {
      payload: SupplierPaymentsActivatePayload;
      idempotencyKey?: string;
    }) => activateSupplierPayments(payload, idempotencyKey),
    onSuccess: () => {
      const root = tenantId ?? "none";
      void qc.invalidateQueries({
        queryKey: ["finance", root, "supplier-payments-settings"],
      });
      void qc.invalidateQueries({
        queryKey: ["finance", root, "receipts-settings"],
      });
      void qc.invalidateQueries({
        queryKey: ["finance", root, "payment-accounts"],
      });
    },
  });
}

export function useSupplierPayments(
  params: SupplierPaymentListParams = {},
  enabled = true
) {
  const tenantId = useActiveTenantId();
  return useQuery({
    queryKey: supplierPaymentsQueryKeys.list(tenantId, params),
    queryFn: ({ signal }) => listSupplierPayments(params, signal),
    enabled: Boolean(tenantId && enabled),
  });
}

export function useSupplierPayment(paymentId: string, enabled = true) {
  const tenantId = useActiveTenantId();
  return useQuery({
    queryKey: supplierPaymentsQueryKeys.detail(tenantId, paymentId),
    queryFn: ({ signal }) => getSupplierPayment(paymentId, signal),
    enabled: Boolean(tenantId && paymentId && enabled),
  });
}

export function useCreateSupplierPayment() {
  const tenantId = useActiveTenantId();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({
      payload,
      idempotencyKey,
    }: {
      payload: SupplierPaymentCreatePayload;
      idempotencyKey?: string;
    }) => createSupplierPayment(payload, idempotencyKey),
    onSuccess: () => invalidateSupplierPaymentScopes(qc, tenantId, false),
  });
}

export function useUpdateSupplierPayment() {
  const tenantId = useActiveTenantId();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({
      paymentId,
      payload,
    }: {
      paymentId: string;
      payload: SupplierPaymentUpdatePayload;
    }) => updateSupplierPayment(paymentId, payload),
    onSuccess: () => invalidateSupplierPaymentScopes(qc, tenantId, false),
  });
}

export function useSubmitSupplierPayment() {
  const tenantId = useActiveTenantId();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({
      paymentId,
      payload,
      idempotencyKey,
    }: {
      paymentId: string;
      payload: SupplierPaymentVersionActionPayload;
      idempotencyKey?: string;
    }) => submitSupplierPayment(paymentId, payload, idempotencyKey),
    onSuccess: () => invalidateSupplierPaymentScopes(qc, tenantId, false),
  });
}

export function useRejectSupplierPayment() {
  const tenantId = useActiveTenantId();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({
      paymentId,
      payload,
      idempotencyKey,
    }: {
      paymentId: string;
      payload: SupplierPaymentRejectPayload;
      idempotencyKey?: string;
    }) => rejectSupplierPayment(paymentId, payload, idempotencyKey),
    onSuccess: () => invalidateSupplierPaymentScopes(qc, tenantId, false),
  });
}

export function useCancelSupplierPayment() {
  const tenantId = useActiveTenantId();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({
      paymentId,
      payload,
      idempotencyKey,
    }: {
      paymentId: string;
      payload: SupplierPaymentVersionActionPayload;
      idempotencyKey?: string;
    }) => cancelSupplierPayment(paymentId, payload, idempotencyKey),
    onSuccess: () => invalidateSupplierPaymentScopes(qc, tenantId, false),
  });
}

export function usePostSupplierPayment() {
  const tenantId = useActiveTenantId();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({
      paymentId,
      payload,
      idempotencyKey,
    }: {
      paymentId: string;
      payload: SupplierPaymentPostPayload;
      idempotencyKey?: string;
    }) => postSupplierPayment(paymentId, payload, idempotencyKey),
    onSuccess: () => invalidateSupplierPaymentScopes(qc, tenantId, true),
  });
}

export function useAllocateSupplierPayment() {
  const tenantId = useActiveTenantId();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({
      paymentId,
      payload,
      idempotencyKey,
    }: {
      paymentId: string;
      payload: SupplierPaymentAllocatePayload;
      idempotencyKey?: string;
    }) => allocateSupplierPayment(paymentId, payload, idempotencyKey),
    onSuccess: () => invalidateSupplierPaymentScopes(qc, tenantId, true),
  });
}

export function useUnapplySupplierPaymentAllocation() {
  const tenantId = useActiveTenantId();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({
      paymentId,
      allocationId,
      payload,
      idempotencyKey,
    }: {
      paymentId: string;
      allocationId: string;
      payload: SupplierPaymentUnapplyPayload;
      idempotencyKey?: string;
    }) =>
      unapplySupplierPaymentAllocation(
        paymentId,
        allocationId,
        payload,
        idempotencyKey
      ),
    onSuccess: () => invalidateSupplierPaymentScopes(qc, tenantId, true),
  });
}

export function useReverseSupplierPayment() {
  const tenantId = useActiveTenantId();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({
      paymentId,
      payload,
      idempotencyKey,
    }: {
      paymentId: string;
      payload: SupplierPaymentReversePayload;
      idempotencyKey?: string;
    }) => reverseSupplierPayment(paymentId, payload, idempotencyKey),
    onSuccess: () => invalidateSupplierPaymentScopes(qc, tenantId, true),
  });
}

export function useApOpenItems(
  asOfDate: string,
  supplierId?: string,
  includeSettled = false,
  enabled = true
) {
  const tenantId = useActiveTenantId();
  return useQuery({
    queryKey: supplierPaymentsQueryKeys.openItems(
      tenantId,
      asOfDate,
      supplierId,
      includeSettled
    ),
    queryFn: ({ signal }) =>
      getApOpenItems(
        {
          as_of_date: asOfDate,
          supplier_id: supplierId || undefined,
          include_settled: includeSettled,
        },
        signal
      ),
    enabled: Boolean(tenantId && asOfDate && enabled),
  });
}

export function useSupplierAdvancesReconciliation(
  asOfDate: string,
  enabled = true
) {
  const tenantId = useActiveTenantId();
  return useQuery({
    queryKey: supplierPaymentsQueryKeys.advancesRecon(tenantId, asOfDate),
    queryFn: ({ signal }) =>
      getSupplierAdvancesReconciliation({ as_of_date: asOfDate }, signal),
    enabled: Boolean(tenantId && asOfDate && enabled),
  });
}
