"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { useActiveTenantId } from "@/hooks/use-crm";
import { listAccounts as listCrmAccounts } from "@/services/crm";
import { listAccounts as listFinanceAccounts } from "@/services/finance";
import type { PaginatedResponse } from "@/types/api";
import type { AccountListParams as CrmAccountListParams, CrmAccount } from "@/types/crm";
import type {
  AccountListParams as FinanceAccountListParams,
  AccountRead as FinanceAccountRead,
} from "@/types/finance";
import {
  createArInvoice,
  createArInvoiceFromOrder,
  createArNote,
  createTaxRate,
  deleteArInvoice,
  deleteArNote,
  deleteTaxRate,
  getArControlReconciliation,
  getArInvoice,
  getArNote,
  issueArInvoice,
  issueArNote,
  listArInvoices,
  listArNotes,
  listTaxRates,
  updateArInvoice,
  updateArNote,
  updateTaxRate,
  voidArInvoice,
  voidArNote,
} from "@/services/ar";
import type {
  ArInvoiceCreatePayload,
  ArInvoiceFromOrderPayload,
  ArInvoiceListParams,
  ArInvoiceUpdatePayload,
  ArIssuePayload,
  ArNoteCreatePayload,
  ArNoteListParams,
  ArNoteUpdatePayload,
  ArVoidPayload,
  TaxRateCreatePayload,
  TaxRateListParams,
  TaxRateUpdatePayload,
} from "@/types/ar";

export const arQueryKeys = {
  root: (tenantId: string | null) => ["finance", tenantId ?? "none"] as const,
  taxRates: (tenantId: string | null, params: TaxRateListParams = {}) =>
    ["finance", tenantId ?? "none", "tax-rates", params] as const,
  invoices: (tenantId: string | null, params: ArInvoiceListParams = {}) =>
    ["finance", tenantId ?? "none", "invoices", params] as const,
  invoiceDetail: (tenantId: string | null, invoiceId: string) =>
    ["finance", tenantId ?? "none", "invoices", invoiceId] as const,
  notes: (tenantId: string | null, params: ArNoteListParams = {}) =>
    ["finance", tenantId ?? "none", "notes", params] as const,
  noteDetail: (tenantId: string | null, noteId: string) =>
    ["finance", tenantId ?? "none", "notes", noteId] as const,
  reconciliation: (tenantId: string | null, asOfDate: string) =>
    ["finance", tenantId ?? "none", "reconciliation", asOfDate] as const,
};

function invalidateArScopes(
  queryClient: ReturnType<typeof useQueryClient>,
  tenantId: string | null,
  scopes: Array<
    "tax-rates" | "invoices" | "notes" | "reconciliation" | "journals" | "reports"
  >
) {
  const root = tenantId ?? "none";
  for (const scope of scopes) {
    void queryClient.invalidateQueries({ queryKey: ["finance", root, scope] });
  }
}

function invalidateSalesOrders(
  queryClient: ReturnType<typeof useQueryClient>,
  tenantId: string | null
) {
  if (!tenantId) return;
  void queryClient.invalidateQueries({ queryKey: ["sales", tenantId, "orders"] });
}

// --- Tax Rates ---

export function useTaxRates(params: TaxRateListParams = {}, enabled = true) {
  const tenantId = useActiveTenantId();
  return useQuery({
    queryKey: arQueryKeys.taxRates(tenantId, params),
    queryFn: ({ signal }) => listTaxRates(params, signal),
    enabled: Boolean(tenantId && enabled),
  });
}

export function useCreateTaxRate() {
  const tenantId = useActiveTenantId();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({
      payload,
      idempotencyKey,
    }: {
      payload: TaxRateCreatePayload;
      idempotencyKey?: string;
    }) => createTaxRate(payload, idempotencyKey),
    onSuccess: () => invalidateArScopes(qc, tenantId, ["tax-rates"]),
  });
}

export function useUpdateTaxRate() {
  const tenantId = useActiveTenantId();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({
      rateId,
      payload,
    }: {
      rateId: string;
      payload: TaxRateUpdatePayload;
    }) => updateTaxRate(rateId, payload),
    onSuccess: () => invalidateArScopes(qc, tenantId, ["tax-rates"]),
  });
}

export function useDeleteTaxRate() {
  const tenantId = useActiveTenantId();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({
      rateId,
      expectedVersion,
    }: {
      rateId: string;
      expectedVersion: number;
    }) => deleteTaxRate(rateId, expectedVersion),
    onSuccess: () => invalidateArScopes(qc, tenantId, ["tax-rates"]),
  });
}

// --- AR Invoices ---

export function useArInvoices(params: ArInvoiceListParams = {}, enabled = true) {
  const tenantId = useActiveTenantId();
  return useQuery({
    queryKey: arQueryKeys.invoices(tenantId, params),
    queryFn: ({ signal }) => listArInvoices(params, signal),
    enabled: Boolean(tenantId && enabled),
  });
}

export function useArInvoice(invoiceId: string, enabled = true) {
  const tenantId = useActiveTenantId();
  return useQuery({
    queryKey: arQueryKeys.invoiceDetail(tenantId, invoiceId),
    queryFn: ({ signal }) => getArInvoice(invoiceId, signal),
    enabled: Boolean(tenantId && invoiceId && enabled),
  });
}

export function useCreateArInvoice() {
  const tenantId = useActiveTenantId();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({
      payload,
      idempotencyKey,
    }: {
      payload: ArInvoiceCreatePayload;
      idempotencyKey?: string;
    }) => createArInvoice(payload, idempotencyKey),
    onSuccess: () => invalidateArScopes(qc, tenantId, ["invoices"]),
  });
}

export function useCreateArInvoiceFromOrder() {
  const tenantId = useActiveTenantId();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({
      orderId,
      payload,
      idempotencyKey,
    }: {
      orderId: string;
      payload: ArInvoiceFromOrderPayload;
      idempotencyKey?: string;
    }) => createArInvoiceFromOrder(orderId, payload, idempotencyKey),
    onSuccess: () => {
      invalidateArScopes(qc, tenantId, ["invoices"]);
      invalidateSalesOrders(qc, tenantId);
    },
  });
}

export function useUpdateArInvoice() {
  const tenantId = useActiveTenantId();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({
      invoiceId,
      payload,
    }: {
      invoiceId: string;
      payload: ArInvoiceUpdatePayload;
    }) => updateArInvoice(invoiceId, payload),
    onSuccess: (data) => {
      qc.setQueryData(arQueryKeys.invoiceDetail(tenantId, data.id), data);
      invalidateArScopes(qc, tenantId, ["invoices"]);
    },
  });
}

export function useDeleteArInvoice() {
  const tenantId = useActiveTenantId();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({
      invoiceId,
      expectedVersion,
    }: {
      invoiceId: string;
      expectedVersion: number;
    }) => deleteArInvoice(invoiceId, expectedVersion),
    onSuccess: () => invalidateArScopes(qc, tenantId, ["invoices"]),
  });
}

export function useIssueArInvoice() {
  const tenantId = useActiveTenantId();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({
      invoiceId,
      payload,
      idempotencyKey,
    }: {
      invoiceId: string;
      payload: ArIssuePayload;
      idempotencyKey?: string;
    }) => issueArInvoice(invoiceId, payload, idempotencyKey),
    onSuccess: (data) => {
      qc.setQueryData(arQueryKeys.invoiceDetail(tenantId, data.id), data);
      invalidateArScopes(qc, tenantId, [
        "invoices",
        "reconciliation",
        "journals",
        "reports",
      ]);
      invalidateSalesOrders(qc, tenantId);
    },
  });
}

export function useVoidArInvoice() {
  const tenantId = useActiveTenantId();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({
      invoiceId,
      payload,
      idempotencyKey,
    }: {
      invoiceId: string;
      payload: ArVoidPayload;
      idempotencyKey?: string;
    }) => voidArInvoice(invoiceId, payload, idempotencyKey),
    onSuccess: (data) => {
      qc.setQueryData(arQueryKeys.invoiceDetail(tenantId, data.id), data);
      invalidateArScopes(qc, tenantId, [
        "invoices",
        "reconciliation",
        "journals",
        "reports",
      ]);
      invalidateSalesOrders(qc, tenantId);
    },
  });
}

// --- AR Credit / Debit Notes ---

export function useArNotes(params: ArNoteListParams = {}, enabled = true) {
  const tenantId = useActiveTenantId();
  return useQuery({
    queryKey: arQueryKeys.notes(tenantId, params),
    queryFn: ({ signal }) => listArNotes(params, signal),
    enabled: Boolean(tenantId && enabled),
  });
}

export function useArNote(noteId: string, enabled = true) {
  const tenantId = useActiveTenantId();
  return useQuery({
    queryKey: arQueryKeys.noteDetail(tenantId, noteId),
    queryFn: ({ signal }) => getArNote(noteId, signal),
    enabled: Boolean(tenantId && noteId && enabled),
  });
}

export function useCreateArNote() {
  const tenantId = useActiveTenantId();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({
      payload,
      idempotencyKey,
    }: {
      payload: ArNoteCreatePayload;
      idempotencyKey?: string;
    }) => createArNote(payload, idempotencyKey),
    onSuccess: () => invalidateArScopes(qc, tenantId, ["notes"]),
  });
}

export function useUpdateArNote() {
  const tenantId = useActiveTenantId();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({
      noteId,
      payload,
    }: {
      noteId: string;
      payload: ArNoteUpdatePayload;
    }) => updateArNote(noteId, payload),
    onSuccess: (data) => {
      qc.setQueryData(arQueryKeys.noteDetail(tenantId, data.id), data);
      invalidateArScopes(qc, tenantId, ["notes"]);
    },
  });
}

export function useDeleteArNote() {
  const tenantId = useActiveTenantId();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({
      noteId,
      expectedVersion,
    }: {
      noteId: string;
      expectedVersion: number;
    }) => deleteArNote(noteId, expectedVersion),
    onSuccess: () => invalidateArScopes(qc, tenantId, ["notes"]),
  });
}

export function useIssueArNote() {
  const tenantId = useActiveTenantId();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({
      noteId,
      payload,
      idempotencyKey,
    }: {
      noteId: string;
      payload: ArIssuePayload;
      idempotencyKey?: string;
    }) => issueArNote(noteId, payload, idempotencyKey),
    onSuccess: (data) => {
      qc.setQueryData(arQueryKeys.noteDetail(tenantId, data.id), data);
      invalidateArScopes(qc, tenantId, [
        "notes",
        "reconciliation",
        "journals",
        "reports",
      ]);
    },
  });
}

export function useVoidArNote() {
  const tenantId = useActiveTenantId();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({
      noteId,
      payload,
      idempotencyKey,
    }: {
      noteId: string;
      payload: ArVoidPayload;
      idempotencyKey?: string;
    }) => voidArNote(noteId, payload, idempotencyKey),
    onSuccess: (data) => {
      qc.setQueryData(arQueryKeys.noteDetail(tenantId, data.id), data);
      invalidateArScopes(qc, tenantId, [
        "notes",
        "reconciliation",
        "journals",
        "reports",
      ]);
    },
  });
}

// --- AR Control Reconciliation ---

export function useArControlReconciliation(asOfDate: string, enabled = true) {
  const tenantId = useActiveTenantId();
  return useQuery({
    queryKey: arQueryKeys.reconciliation(tenantId, asOfDate),
    queryFn: ({ signal }) => getArControlReconciliation(asOfDate, signal),
    enabled: Boolean(tenantId && asOfDate && enabled),
  });
}

// --- Paginated Account Lookups (> 100 eligible accounts) ---

const LOOKUP_PAGE_SIZE = 100;
const LOOKUP_MAX_PAGES = 50;

export async function fetchAllPages<T>(
  fetchPage: (limit: number, offset: number, signal?: AbortSignal) => Promise<PaginatedResponse<T>>,
  signal?: AbortSignal
): Promise<PaginatedResponse<T>> {
  const items: T[] = [];
  let offset = 0;
  let total = 0;

  for (let page = 0; page < LOOKUP_MAX_PAGES; page += 1) {
    if (signal?.aborted) {
      throw new DOMException("Aborted", "AbortError");
    }
    const res = await fetchPage(LOOKUP_PAGE_SIZE, offset, signal);
    items.push(...res.items);
    total = res.meta.total;
    offset += res.items.length;
    if (res.items.length < LOOKUP_PAGE_SIZE || offset >= total) {
      break;
    }
  }

  return {
    items,
    meta: { total, limit: LOOKUP_PAGE_SIZE, offset: 0 },
  };
}

export function useAllFinanceAccounts(
  params: Omit<FinanceAccountListParams, "limit" | "offset"> = {},
  enabled = true
) {
  const tenantId = useActiveTenantId();
  return useQuery({
    queryKey: ["finance", tenantId ?? "none", "accounts-all", params] as const,
    queryFn: ({ signal }) =>
      fetchAllPages<FinanceAccountRead>(
        (limit, offset, sig) => listFinanceAccounts({ ...params, limit, offset }, sig),
        signal
      ),
    enabled: Boolean(tenantId && enabled),
  });
}

export function useAllCrmAccounts(
  params: Omit<CrmAccountListParams, "limit" | "offset"> = {},
  enabled = true
) {
  const tenantId = useActiveTenantId();
  return useQuery({
    queryKey: ["crm", tenantId ?? "none", "accounts-all", params] as const,
    queryFn: ({ signal }) =>
      fetchAllPages<CrmAccount>(
        (limit, offset) => listCrmAccounts({ ...params, limit, offset }),
        signal
      ),
    enabled: Boolean(tenantId && enabled),
  });
}
