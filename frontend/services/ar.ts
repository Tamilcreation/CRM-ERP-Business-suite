import { apiRequest } from "@/services/api-client";
import { buildQueryString, idempotencyHeaders } from "@/services/sales";
import type { PaginatedResponse } from "@/types/api";
import type {
  ArControlReconciliationRead,
  ArInvoiceCreatePayload,
  ArInvoiceDetailRead,
  ArInvoiceExportParams,
  ArInvoiceFromOrderPayload,
  ArInvoiceListParams,
  ArInvoiceRead,
  ArInvoiceUpdatePayload,
  ArIssuePayload,
  ArNoteCreatePayload,
  ArNoteDetailRead,
  ArNoteListParams,
  ArNoteRead,
  ArNoteUpdatePayload,
  ArVoidPayload,
  TaxRateCreatePayload,
  TaxRateListParams,
  TaxRateRead,
  TaxRateUpdatePayload,
} from "@/types/ar";

// --- Tax Rates ---

export function listTaxRates(
  params: TaxRateListParams = {},
  signal?: AbortSignal
): Promise<PaginatedResponse<TaxRateRead>> {
  const qs = buildQueryString(params);
  return apiRequest<PaginatedResponse<TaxRateRead>>(`/finance/tax-rates${qs}`, {
    signal,
  });
}

export function createTaxRate(
  payload: TaxRateCreatePayload,
  idempotencyKey?: string
): Promise<TaxRateRead> {
  return apiRequest<TaxRateRead>("/finance/tax-rates", {
    method: "POST",
    body: payload,
    headers: idempotencyHeaders(idempotencyKey),
  });
}

export function updateTaxRate(
  rateId: string,
  payload: TaxRateUpdatePayload
): Promise<TaxRateRead> {
  return apiRequest<TaxRateRead>(`/finance/tax-rates/${rateId}`, {
    method: "PATCH",
    body: payload,
  });
}

export function deleteTaxRate(
  rateId: string,
  expectedVersion: number
): Promise<void> {
  const qs = buildQueryString({ expected_version: expectedVersion });
  return apiRequest<void>(`/finance/tax-rates/${rateId}${qs}`, {
    method: "DELETE",
  });
}

// --- AR Invoices ---

export function listArInvoices(
  params: ArInvoiceListParams = {},
  signal?: AbortSignal
): Promise<PaginatedResponse<ArInvoiceRead>> {
  const qs = buildQueryString(params);
  return apiRequest<PaginatedResponse<ArInvoiceRead>>(`/finance/invoices${qs}`, {
    signal,
  });
}

export function exportArInvoicesCsv(
  params: ArInvoiceExportParams = {}
): Promise<string> {
  const qs = buildQueryString(params);
  return apiRequest<string>(`/finance/invoices/export${qs}`);
}

export function createArInvoice(
  payload: ArInvoiceCreatePayload,
  idempotencyKey?: string
): Promise<ArInvoiceDetailRead> {
  return apiRequest<ArInvoiceDetailRead>("/finance/invoices", {
    method: "POST",
    body: payload,
    headers: idempotencyHeaders(idempotencyKey),
  });
}

export function createArInvoiceFromOrder(
  orderId: string,
  payload: ArInvoiceFromOrderPayload,
  idempotencyKey?: string
): Promise<ArInvoiceDetailRead> {
  return apiRequest<ArInvoiceDetailRead>(
    `/finance/invoices/from-order/${orderId}`,
    {
      method: "POST",
      body: payload,
      headers: idempotencyHeaders(idempotencyKey),
    }
  );
}

export function getArInvoice(
  invoiceId: string,
  signal?: AbortSignal
): Promise<ArInvoiceDetailRead> {
  return apiRequest<ArInvoiceDetailRead>(`/finance/invoices/${invoiceId}`, {
    signal,
  });
}

export function updateArInvoice(
  invoiceId: string,
  payload: ArInvoiceUpdatePayload
): Promise<ArInvoiceDetailRead> {
  return apiRequest<ArInvoiceDetailRead>(`/finance/invoices/${invoiceId}`, {
    method: "PATCH",
    body: payload,
  });
}

export function deleteArInvoice(
  invoiceId: string,
  expectedVersion: number
): Promise<void> {
  const qs = buildQueryString({ expected_version: expectedVersion });
  return apiRequest<void>(`/finance/invoices/${invoiceId}${qs}`, {
    method: "DELETE",
  });
}

export function issueArInvoice(
  invoiceId: string,
  payload: ArIssuePayload,
  idempotencyKey?: string
): Promise<ArInvoiceDetailRead> {
  return apiRequest<ArInvoiceDetailRead>(
    `/finance/invoices/${invoiceId}/issue`,
    {
      method: "POST",
      body: payload,
      headers: idempotencyHeaders(idempotencyKey),
    }
  );
}

export function voidArInvoice(
  invoiceId: string,
  payload: ArVoidPayload,
  idempotencyKey?: string
): Promise<ArInvoiceDetailRead> {
  return apiRequest<ArInvoiceDetailRead>(
    `/finance/invoices/${invoiceId}/void`,
    {
      method: "POST",
      body: payload,
      headers: idempotencyHeaders(idempotencyKey),
    }
  );
}

// --- AR Credit / Debit Notes ---

export function listArNotes(
  params: ArNoteListParams = {},
  signal?: AbortSignal
): Promise<PaginatedResponse<ArNoteRead>> {
  const qs = buildQueryString(params);
  return apiRequest<PaginatedResponse<ArNoteRead>>(`/finance/notes${qs}`, {
    signal,
  });
}

export function createArNote(
  payload: ArNoteCreatePayload,
  idempotencyKey?: string
): Promise<ArNoteDetailRead> {
  return apiRequest<ArNoteDetailRead>("/finance/notes", {
    method: "POST",
    body: payload,
    headers: idempotencyHeaders(idempotencyKey),
  });
}

export function getArNote(
  noteId: string,
  signal?: AbortSignal
): Promise<ArNoteDetailRead> {
  return apiRequest<ArNoteDetailRead>(`/finance/notes/${noteId}`, { signal });
}

export function updateArNote(
  noteId: string,
  payload: ArNoteUpdatePayload
): Promise<ArNoteDetailRead> {
  return apiRequest<ArNoteDetailRead>(`/finance/notes/${noteId}`, {
    method: "PATCH",
    body: payload,
  });
}

export function deleteArNote(
  noteId: string,
  expectedVersion: number
): Promise<void> {
  const qs = buildQueryString({ expected_version: expectedVersion });
  return apiRequest<void>(`/finance/notes/${noteId}${qs}`, {
    method: "DELETE",
  });
}

export function issueArNote(
  noteId: string,
  payload: ArIssuePayload,
  idempotencyKey?: string
): Promise<ArNoteDetailRead> {
  return apiRequest<ArNoteDetailRead>(`/finance/notes/${noteId}/issue`, {
    method: "POST",
    body: payload,
    headers: idempotencyHeaders(idempotencyKey),
  });
}

export function voidArNote(
  noteId: string,
  payload: ArVoidPayload,
  idempotencyKey?: string
): Promise<ArNoteDetailRead> {
  return apiRequest<ArNoteDetailRead>(`/finance/notes/${noteId}/void`, {
    method: "POST",
    body: payload,
    headers: idempotencyHeaders(idempotencyKey),
  });
}

// --- AR Control Reconciliation ---

export function getArControlReconciliation(
  asOfDate: string,
  signal?: AbortSignal
): Promise<ArControlReconciliationRead> {
  const qs = buildQueryString({ as_of_date: asOfDate });
  return apiRequest<ArControlReconciliationRead>(
    `/finance/reconciliation/ar-control${qs}`,
    { signal }
  );
}
