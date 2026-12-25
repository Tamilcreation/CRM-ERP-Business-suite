import { apiRequest } from "@/services/api-client";
import { buildQueryString, idempotencyHeaders } from "@/services/sales";
import type {
  ApBillCreatePayload,
  ApBillDetailRead,
  ApBillExportParams,
  ApBillFromGrnPayload,
  ApBillListParams,
  ApBillListRead,
  ApBillMatchDetailsRead,
  ApBillUpdatePayload,
  ApControlReconciliationRead,
  ApMatchOverridePayload,
  ApNoteCreatePayload,
  ApNoteDetailRead,
  ApNoteExportParams,
  ApNoteListParams,
  ApNoteListRead,
  ApNoteUpdatePayload,
  ApPostPayload,
  ApVoidPayload,
  GrniControlReconciliationRead,
  SupplierOutstandingRead,
} from "@/types/ap";

// --- Supplier Bills (11 endpoints) ---

export function listApBills(
  params: ApBillListParams = {},
  signal?: AbortSignal
): Promise<ApBillListRead> {
  const qs = buildQueryString(params);
  return apiRequest<ApBillListRead>(`/finance/bills${qs}`, { signal });
}

export function exportApBillsCsv(
  params: ApBillExportParams = {}
): Promise<string> {
  const qs = buildQueryString(params);
  return apiRequest<string>(`/finance/bills/export${qs}`);
}

export function createApBill(
  payload: ApBillCreatePayload,
  idempotencyKey?: string
): Promise<ApBillDetailRead> {
  return apiRequest<ApBillDetailRead>("/finance/bills", {
    method: "POST",
    body: payload,
    headers: idempotencyHeaders(idempotencyKey),
  });
}

export function createApBillFromGrn(
  grnId: string,
  payload: ApBillFromGrnPayload,
  idempotencyKey?: string
): Promise<ApBillDetailRead> {
  return apiRequest<ApBillDetailRead>(`/finance/bills/from-grn/${grnId}`, {
    method: "POST",
    body: payload,
    headers: idempotencyHeaders(idempotencyKey),
  });
}

export function getApBill(
  billId: string,
  signal?: AbortSignal
): Promise<ApBillDetailRead> {
  return apiRequest<ApBillDetailRead>(`/finance/bills/${billId}`, { signal });
}

export function getApBillMatchDetails(
  billId: string,
  signal?: AbortSignal
): Promise<ApBillMatchDetailsRead> {
  return apiRequest<ApBillMatchDetailsRead>(
    `/finance/bills/${billId}/match-details`,
    { signal }
  );
}

export function updateApBill(
  billId: string,
  payload: ApBillUpdatePayload
): Promise<ApBillDetailRead> {
  return apiRequest<ApBillDetailRead>(`/finance/bills/${billId}`, {
    method: "PATCH",
    body: payload,
  });
}

export function deleteApBill(
  billId: string,
  expectedVersion: number
): Promise<Record<string, boolean>> {
  const qs = buildQueryString({ expected_version: expectedVersion });
  return apiRequest<Record<string, boolean>>(`/finance/bills/${billId}${qs}`, {
    method: "DELETE",
  });
}

export function approveApBillMatchOverride(
  billId: string,
  payload: ApMatchOverridePayload,
  idempotencyKey?: string
): Promise<ApBillDetailRead> {
  return apiRequest<ApBillDetailRead>(
    `/finance/bills/${billId}/approve-override`,
    {
      method: "POST",
      body: payload,
      headers: idempotencyHeaders(idempotencyKey),
    }
  );
}

export function postApBill(
  billId: string,
  payload: ApPostPayload,
  idempotencyKey?: string
): Promise<ApBillDetailRead> {
  return apiRequest<ApBillDetailRead>(`/finance/bills/${billId}/post`, {
    method: "POST",
    body: payload,
    headers: idempotencyHeaders(idempotencyKey),
  });
}

export function voidApBill(
  billId: string,
  payload: ApVoidPayload,
  idempotencyKey?: string
): Promise<ApBillDetailRead> {
  return apiRequest<ApBillDetailRead>(`/finance/bills/${billId}/void`, {
    method: "POST",
    body: payload,
    headers: idempotencyHeaders(idempotencyKey),
  });
}

// --- AP Debit & Credit Notes (8 endpoints) ---

export function listApNotes(
  params: ApNoteListParams = {},
  signal?: AbortSignal
): Promise<ApNoteListRead> {
  const qs = buildQueryString(params);
  return apiRequest<ApNoteListRead>(`/finance/ap-notes${qs}`, { signal });
}

export function exportApNotesCsv(
  params: ApNoteExportParams = {}
): Promise<string> {
  const qs = buildQueryString(params);
  return apiRequest<string>(`/finance/ap-notes/export${qs}`);
}

export function createApNote(
  payload: ApNoteCreatePayload,
  idempotencyKey?: string
): Promise<ApNoteDetailRead> {
  return apiRequest<ApNoteDetailRead>("/finance/ap-notes", {
    method: "POST",
    body: payload,
    headers: idempotencyHeaders(idempotencyKey),
  });
}

export function getApNote(
  noteId: string,
  signal?: AbortSignal
): Promise<ApNoteDetailRead> {
  return apiRequest<ApNoteDetailRead>(`/finance/ap-notes/${noteId}`, { signal });
}

export function updateApNote(
  noteId: string,
  payload: ApNoteUpdatePayload
): Promise<ApNoteDetailRead> {
  return apiRequest<ApNoteDetailRead>(`/finance/ap-notes/${noteId}`, {
    method: "PATCH",
    body: payload,
  });
}

export function deleteApNote(
  noteId: string,
  expectedVersion: number
): Promise<Record<string, boolean>> {
  const qs = buildQueryString({ expected_version: expectedVersion });
  return apiRequest<Record<string, boolean>>(
    `/finance/ap-notes/${noteId}${qs}`,
    { method: "DELETE" }
  );
}

export function postApNote(
  noteId: string,
  payload: ApPostPayload,
  idempotencyKey?: string
): Promise<ApNoteDetailRead> {
  return apiRequest<ApNoteDetailRead>(`/finance/ap-notes/${noteId}/post`, {
    method: "POST",
    body: payload,
    headers: idempotencyHeaders(idempotencyKey),
  });
}

export function voidApNote(
  noteId: string,
  payload: ApVoidPayload,
  idempotencyKey?: string
): Promise<ApNoteDetailRead> {
  return apiRequest<ApNoteDetailRead>(`/finance/ap-notes/${noteId}/void`, {
    method: "POST",
    body: payload,
    headers: idempotencyHeaders(idempotencyKey),
  });
}

// --- Reconciliations & Supplier Outstanding (3 endpoints) ---

export function getApControlReconciliation(
  asOfDate: string,
  signal?: AbortSignal
): Promise<ApControlReconciliationRead> {
  const qs = buildQueryString({ as_of_date: asOfDate });
  return apiRequest<ApControlReconciliationRead>(
    `/finance/reconciliation/ap-control${qs}`,
    { signal }
  );
}

export function getGrniControlReconciliation(
  asOfDate: string,
  signal?: AbortSignal
): Promise<GrniControlReconciliationRead> {
  const qs = buildQueryString({ as_of_date: asOfDate });
  return apiRequest<GrniControlReconciliationRead>(
    `/finance/reconciliation/grni-control${qs}`,
    { signal }
  );
}

export function getSupplierOutstanding(
  supplierId: string,
  asOfDate: string,
  signal?: AbortSignal
): Promise<SupplierOutstandingRead> {
  const qs = buildQueryString({ as_of_date: asOfDate });
  return apiRequest<SupplierOutstandingRead>(
    `/finance/suppliers/${supplierId}/outstanding${qs}`,
    { signal }
  );
}
