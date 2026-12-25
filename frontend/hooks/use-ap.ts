"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { fetchAllPages } from "@/hooks/use-ar";
import { useActiveTenantId } from "@/hooks/use-crm";
import {
  approveApBillMatchOverride,
  createApBill,
  createApBillFromGrn,
  createApNote,
  deleteApBill,
  deleteApNote,
  getApBill,
  getApBillMatchDetails,
  getApControlReconciliation,
  getApNote,
  getGrniControlReconciliation,
  getSupplierOutstanding,
  listApBills,
  listApNotes,
  postApBill,
  postApNote,
  updateApBill,
  updateApNote,
  voidApBill,
  voidApNote,
} from "@/services/ap";
import { listTaxRates } from "@/services/ar";
import {
  listGoodsReceipts,
  listPurchaseOrders,
  listSuppliers,
} from "@/services/procurement";
import type {
  ApBillCreatePayload,
  ApBillFromGrnPayload,
  ApBillListParams,
  ApBillUpdatePayload,
  ApListResponse,
  ApMatchOverridePayload,
  ApNoteCreatePayload,
  ApNoteListParams,
  ApNoteUpdatePayload,
  ApPostPayload,
  ApVoidPayload,
} from "@/types/ap";
import type { TaxRateListParams, TaxRateRead } from "@/types/ar";
import type {
  GoodsReceiptListParams,
  GoodsReceiptRead,
  PurchaseOrderListParams,
  PurchaseOrderRead,
  SupplierListParams,
  SupplierRead,
} from "@/types/procurement";

export const apQueryKeys = {
  bills: (tenantId: string | null, params: ApBillListParams = {}) =>
    ["finance", tenantId ?? "none", "ap-bills", params] as const,
  billDetail: (tenantId: string | null, billId: string) =>
    ["finance", tenantId ?? "none", "ap-bills", billId] as const,
  billMatchDetails: (tenantId: string | null, billId: string) =>
    ["finance", tenantId ?? "none", "ap-bills", billId, "match-details"] as const,
  notes: (tenantId: string | null, params: ApNoteListParams = {}) =>
    ["finance", tenantId ?? "none", "ap-notes", params] as const,
  noteDetail: (tenantId: string | null, noteId: string) =>
    ["finance", tenantId ?? "none", "ap-notes", noteId] as const,
  apReconciliation: (tenantId: string | null, asOfDate: string) =>
    ["finance", tenantId ?? "none", "ap-reconciliation", asOfDate] as const,
  grniReconciliation: (tenantId: string | null, asOfDate: string) =>
    ["finance", tenantId ?? "none", "grni-reconciliation", asOfDate] as const,
  supplierOutstanding: (
    tenantId: string | null,
    supplierId: string,
    asOfDate: string
  ) =>
    [
      "finance",
      tenantId ?? "none",
      "ap-supplier-outstanding",
      supplierId,
      asOfDate,
    ] as const,
};

function invalidateApScopes(
  qc: ReturnType<typeof useQueryClient>,
  tenantId: string | null,
  scopes: Array<
    | "ap-bills"
    | "ap-notes"
    | "ap-reconciliation"
    | "grni-reconciliation"
    | "ap-supplier-outstanding"
    | "journals"
    | "reports"
  >
) {
  const root = tenantId ?? "none";
  for (const scope of scopes) {
    void qc.invalidateQueries({ queryKey: ["finance", root, scope] });
  }
}

function invalidateProcurementReceipts(
  qc: ReturnType<typeof useQueryClient>,
  tenantId: string | null
) {
  if (!tenantId) return;
  void qc.invalidateQueries({ queryKey: ["procurement", tenantId, "receipts"] });
}

// --- Supplier Bills ---

export function useApBills(params: ApBillListParams = {}, enabled = true) {
  const tenantId = useActiveTenantId();
  return useQuery({
    queryKey: apQueryKeys.bills(tenantId, params),
    queryFn: ({ signal }) => listApBills(params, signal),
    enabled: Boolean(tenantId && enabled),
  });
}

export function useApBill(billId: string, enabled = true) {
  const tenantId = useActiveTenantId();
  return useQuery({
    queryKey: apQueryKeys.billDetail(tenantId, billId),
    queryFn: ({ signal }) => getApBill(billId, signal),
    enabled: Boolean(tenantId && billId && enabled),
  });
}

export function useApBillMatchDetails(billId: string, enabled = true) {
  const tenantId = useActiveTenantId();
  return useQuery({
    queryKey: apQueryKeys.billMatchDetails(tenantId, billId),
    queryFn: ({ signal }) => getApBillMatchDetails(billId, signal),
    enabled: Boolean(tenantId && billId && enabled),
  });
}

export function useCreateApBill() {
  const tenantId = useActiveTenantId();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({
      payload,
      idempotencyKey,
    }: {
      payload: ApBillCreatePayload;
      idempotencyKey?: string;
    }) => createApBill(payload, idempotencyKey),
    onSuccess: () => invalidateApScopes(qc, tenantId, ["ap-bills"]),
  });
}

export function useCreateApBillFromGrn() {
  const tenantId = useActiveTenantId();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({
      grnId,
      payload,
      idempotencyKey,
    }: {
      grnId: string;
      payload: ApBillFromGrnPayload;
      idempotencyKey?: string;
    }) => createApBillFromGrn(grnId, payload, idempotencyKey),
    onSuccess: () => {
      invalidateApScopes(qc, tenantId, ["ap-bills"]);
      invalidateProcurementReceipts(qc, tenantId);
    },
  });
}

export function useUpdateApBill() {
  const tenantId = useActiveTenantId();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({
      billId,
      payload,
    }: {
      billId: string;
      payload: ApBillUpdatePayload;
    }) => updateApBill(billId, payload),
    onSuccess: (data) => {
      qc.setQueryData(apQueryKeys.billDetail(tenantId, data.id), data);
      invalidateApScopes(qc, tenantId, ["ap-bills"]);
    },
  });
}

export function useDeleteApBill() {
  const tenantId = useActiveTenantId();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({
      billId,
      expectedVersion,
    }: {
      billId: string;
      expectedVersion: number;
    }) => deleteApBill(billId, expectedVersion),
    onSuccess: () => invalidateApScopes(qc, tenantId, ["ap-bills"]),
  });
}

export function useApproveApBillMatchOverride() {
  const tenantId = useActiveTenantId();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({
      billId,
      payload,
      idempotencyKey,
    }: {
      billId: string;
      payload: ApMatchOverridePayload;
      idempotencyKey?: string;
    }) => approveApBillMatchOverride(billId, payload, idempotencyKey),
    onSuccess: (data) => {
      qc.setQueryData(apQueryKeys.billDetail(tenantId, data.id), data);
      invalidateApScopes(qc, tenantId, ["ap-bills"]);
    },
  });
}

export function usePostApBill() {
  const tenantId = useActiveTenantId();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({
      billId,
      payload,
      idempotencyKey,
    }: {
      billId: string;
      payload: ApPostPayload;
      idempotencyKey?: string;
    }) => postApBill(billId, payload, idempotencyKey),
    onSuccess: (data) => {
      qc.setQueryData(apQueryKeys.billDetail(tenantId, data.id), data);
      invalidateApScopes(qc, tenantId, [
        "ap-bills",
        "ap-reconciliation",
        "grni-reconciliation",
        "ap-supplier-outstanding",
        "journals",
        "reports",
      ]);
      invalidateProcurementReceipts(qc, tenantId);
    },
  });
}

export function useVoidApBill() {
  const tenantId = useActiveTenantId();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({
      billId,
      payload,
      idempotencyKey,
    }: {
      billId: string;
      payload: ApVoidPayload;
      idempotencyKey?: string;
    }) => voidApBill(billId, payload, idempotencyKey),
    onSuccess: (data) => {
      qc.setQueryData(apQueryKeys.billDetail(tenantId, data.id), data);
      invalidateApScopes(qc, tenantId, [
        "ap-bills",
        "ap-reconciliation",
        "grni-reconciliation",
        "ap-supplier-outstanding",
        "journals",
        "reports",
      ]);
      invalidateProcurementReceipts(qc, tenantId);
    },
  });
}

// --- AP Debit & Credit Notes ---

export function useApNotes(params: ApNoteListParams = {}, enabled = true) {
  const tenantId = useActiveTenantId();
  return useQuery({
    queryKey: apQueryKeys.notes(tenantId, params),
    queryFn: ({ signal }) => listApNotes(params, signal),
    enabled: Boolean(tenantId && enabled),
  });
}

export function useApNote(noteId: string, enabled = true) {
  const tenantId = useActiveTenantId();
  return useQuery({
    queryKey: apQueryKeys.noteDetail(tenantId, noteId),
    queryFn: ({ signal }) => getApNote(noteId, signal),
    enabled: Boolean(tenantId && noteId && enabled),
  });
}

export function useCreateApNote() {
  const tenantId = useActiveTenantId();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({
      payload,
      idempotencyKey,
    }: {
      payload: ApNoteCreatePayload;
      idempotencyKey?: string;
    }) => createApNote(payload, idempotencyKey),
    onSuccess: () => invalidateApScopes(qc, tenantId, ["ap-notes"]),
  });
}

export function useUpdateApNote() {
  const tenantId = useActiveTenantId();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({
      noteId,
      payload,
    }: {
      noteId: string;
      payload: ApNoteUpdatePayload;
    }) => updateApNote(noteId, payload),
    onSuccess: (data) => {
      qc.setQueryData(apQueryKeys.noteDetail(tenantId, data.id), data);
      invalidateApScopes(qc, tenantId, ["ap-notes"]);
    },
  });
}

export function useDeleteApNote() {
  const tenantId = useActiveTenantId();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({
      noteId,
      expectedVersion,
    }: {
      noteId: string;
      expectedVersion: number;
    }) => deleteApNote(noteId, expectedVersion),
    onSuccess: () => invalidateApScopes(qc, tenantId, ["ap-notes"]),
  });
}

export function usePostApNote() {
  const tenantId = useActiveTenantId();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({
      noteId,
      payload,
      idempotencyKey,
    }: {
      noteId: string;
      payload: ApPostPayload;
      idempotencyKey?: string;
    }) => postApNote(noteId, payload, idempotencyKey),
    onSuccess: (data) => {
      qc.setQueryData(apQueryKeys.noteDetail(tenantId, data.id), data);
      invalidateApScopes(qc, tenantId, [
        "ap-notes",
        "ap-bills",
        "ap-reconciliation",
        "grni-reconciliation",
        "ap-supplier-outstanding",
        "journals",
        "reports",
      ]);
      invalidateProcurementReceipts(qc, tenantId);
    },
  });
}

export function useVoidApNote() {
  const tenantId = useActiveTenantId();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({
      noteId,
      payload,
      idempotencyKey,
    }: {
      noteId: string;
      payload: ApVoidPayload;
      idempotencyKey?: string;
    }) => voidApNote(noteId, payload, idempotencyKey),
    onSuccess: (data) => {
      qc.setQueryData(apQueryKeys.noteDetail(tenantId, data.id), data);
      invalidateApScopes(qc, tenantId, [
        "ap-notes",
        "ap-bills",
        "ap-reconciliation",
        "grni-reconciliation",
        "ap-supplier-outstanding",
        "journals",
        "reports",
      ]);
      invalidateProcurementReceipts(qc, tenantId);
    },
  });
}

// --- Reconciliations & Supplier Outstanding ---

export function useApControlReconciliation(asOfDate: string, enabled = true) {
  const tenantId = useActiveTenantId();
  return useQuery({
    queryKey: apQueryKeys.apReconciliation(tenantId, asOfDate),
    queryFn: ({ signal }) => getApControlReconciliation(asOfDate, signal),
    enabled: Boolean(tenantId && asOfDate && enabled),
  });
}

export function useGrniControlReconciliation(asOfDate: string, enabled = true) {
  const tenantId = useActiveTenantId();
  return useQuery({
    queryKey: apQueryKeys.grniReconciliation(tenantId, asOfDate),
    queryFn: ({ signal }) => getGrniControlReconciliation(asOfDate, signal),
    enabled: Boolean(tenantId && asOfDate && enabled),
  });
}

export function useSupplierOutstanding(
  supplierId: string,
  asOfDate: string,
  enabled = true
) {
  const tenantId = useActiveTenantId();
  return useQuery({
    queryKey: apQueryKeys.supplierOutstanding(tenantId, supplierId, asOfDate),
    queryFn: ({ signal }) => getSupplierOutstanding(supplierId, asOfDate, signal),
    enabled: Boolean(tenantId && supplierId && asOfDate && enabled),
  });
}

// --- Paginated Lookups (> 100 suppliers, POs, GRNs, tax rates) ---

const AP_LOOKUP_PAGE_SIZE = 100;
const AP_LOOKUP_MAX_PAGES = 50;

export async function fetchAllApPages<T>(
  fetchPage: (
    limit: number,
    offset: number,
    signal?: AbortSignal
  ) => Promise<ApListResponse<T>>,
  signal?: AbortSignal
): Promise<ApListResponse<T>> {
  const items: T[] = [];
  let offset = 0;
  let total = 0;

  for (let page = 0; page < AP_LOOKUP_MAX_PAGES; page += 1) {
    if (signal?.aborted) {
      throw new DOMException("Aborted", "AbortError");
    }
    const res = await fetchPage(AP_LOOKUP_PAGE_SIZE, offset, signal);
    items.push(...res.items);
    total = res.total;
    offset += res.items.length;
    if (res.items.length < AP_LOOKUP_PAGE_SIZE || offset >= total) {
      break;
    }
  }

  return { items, total, limit: AP_LOOKUP_PAGE_SIZE, offset: 0 };
}

export function useAllSuppliers(
  params: Omit<SupplierListParams, "limit" | "offset"> = {},
  enabled = true
) {
  const tenantId = useActiveTenantId();
  return useQuery({
    queryKey: ["procurement", tenantId ?? "none", "suppliers-all", params] as const,
    queryFn: ({ signal }) =>
      fetchAllPages<SupplierRead>(
        (limit, offset) => listSuppliers({ ...params, limit, offset }),
        signal
      ),
    enabled: Boolean(tenantId && enabled),
  });
}

export function useAllPurchaseOrders(
  params: Omit<PurchaseOrderListParams, "limit" | "offset"> = {},
  enabled = true
) {
  const tenantId = useActiveTenantId();
  return useQuery({
    queryKey: ["procurement", tenantId ?? "none", "orders-all", params] as const,
    queryFn: ({ signal }) =>
      fetchAllPages<PurchaseOrderRead>(
        (limit, offset) => listPurchaseOrders({ ...params, limit, offset }),
        signal
      ),
    enabled: Boolean(tenantId && enabled),
  });
}

export function useAllGoodsReceipts(
  params: Omit<GoodsReceiptListParams, "limit" | "offset"> = {},
  enabled = true
) {
  const tenantId = useActiveTenantId();
  return useQuery({
    queryKey: ["procurement", tenantId ?? "none", "receipts-all", params] as const,
    queryFn: ({ signal }) =>
      fetchAllPages<GoodsReceiptRead>(
        (limit, offset) => listGoodsReceipts({ ...params, limit, offset }),
        signal
      ),
    enabled: Boolean(tenantId && enabled),
  });
}

export function useAllTaxRates(
  params: Omit<TaxRateListParams, "limit" | "offset"> = {},
  enabled = true
) {
  const tenantId = useActiveTenantId();
  return useQuery({
    queryKey: ["finance", tenantId ?? "none", "tax-rates-all", params] as const,
    queryFn: ({ signal }) =>
      fetchAllApPages<TaxRateRead>(
        (limit, offset, sig) => listTaxRates({ ...params, limit, offset }, sig),
        signal
      ),
    enabled: Boolean(tenantId && enabled),
  });
}
