import { apiRequest } from "@/services/api-client";
import { parseCrmApiError, type ParsedApiFormError } from "@/services/crm";
import type { PaginatedResponse } from "@/types/api";
import type {
  DealLineCreatePayload,
  DealLineMutationResult,
  DealLinesCollection,
  DealLineUpdatePayload,
  PriceBook,
  PriceBookCreatePayload,
  PriceBookDetail,
  PriceBookEntry,
  PriceBookEntryCreatePayload,
  PriceBookEntryUpdatePayload,
  PriceBookListParams,
  PriceBookUpdatePayload,
  PriceResolveParams,
  PriceResolveRead,
  ProductCreatePayload,
  ProductListParams,
  ProductUpdatePayload,
  Quotation,
  QuotationConvertToOrderPayload,
  QuotationCreatePayload,
  QuotationDetail,
  QuotationLineInput,
  QuotationLineUpdatePayload,
  QuotationListParams,
  QuotationRejectPayload,
  QuotationRevisePayload,
  QuotationUpdatePayload,
  QuotationVersionActionPayload,
  SalesOrder,
  SalesOrderActionPayload,
  SalesOrderConfirmPayload,
  SalesOrderCreatePayload,
  SalesOrderDetail,
  SalesOrderInvoiceHandoff,
  SalesOrderLineInput,
  SalesOrderLineUpdatePayload,
  SalesOrderListParams,
  SalesOrderUpdatePayload,
  SalesOwnershipReassignPayload,
  SalesOwnershipReassignResponse,
  SalesProduct,
} from "@/types/sales";

export function buildQueryString(params: object): string {
  const sp = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value === undefined || value === null || value === "") continue;
    sp.set(key, String(value));
  }
  const str = sp.toString();
  return str ? `?${str}` : "";
}

export type { ParsedApiFormError };

export function parseSalesFormError(
  err: unknown,
  fallback = "Sales request failed."
): ParsedApiFormError {
  return parseCrmApiError(err, fallback);
}

export function parseSalesApiError(
  err: unknown,
  fallback = "Sales request failed."
): string {
  return parseCrmApiError(err, fallback).summary;
}

export function createIdempotencyKey(): string {
  if (typeof globalThis.crypto !== "undefined" && typeof globalThis.crypto.randomUUID === "function") {
    return globalThis.crypto.randomUUID();
  }
  return `idem-${Date.now()}-${Math.random().toString(16).slice(2)}`;
}

export function idempotencyHeaders(idempotencyKey?: string): Record<string, string> {
  return {
    "Idempotency-Key": idempotencyKey?.trim() || createIdempotencyKey(),
  };
}

// --- Products ---

export function listProducts(
  params: ProductListParams = {},
  signal?: AbortSignal
): Promise<PaginatedResponse<SalesProduct>> {
  const qs = buildQueryString({
    q: params.q,
    is_active: params.is_active,
    product_type: params.product_type,
    currency: params.currency,
    limit: params.limit,
    offset: params.offset,
  });
  return apiRequest<PaginatedResponse<SalesProduct>>(`/sales/products${qs}`, { signal });
}

export function getProduct(productId: string, signal?: AbortSignal): Promise<SalesProduct> {
  return apiRequest<SalesProduct>(`/sales/products/${productId}`, { signal });
}

export function createProduct(
  payload: ProductCreatePayload,
  idempotencyKey?: string
): Promise<SalesProduct> {
  return apiRequest<SalesProduct>("/sales/products", {
    method: "POST",
    body: payload,
    headers: idempotencyKey ? { "Idempotency-Key": idempotencyKey } : undefined,
  });
}

export function updateProduct(
  productId: string,
  payload: ProductUpdatePayload
): Promise<SalesProduct> {
  return apiRequest<SalesProduct>(`/sales/products/${productId}`, {
    method: "PATCH",
    body: payload,
  });
}

export function deleteProduct(productId: string): Promise<void> {
  return apiRequest<void>(`/sales/products/${productId}`, {
    method: "DELETE",
  });
}

// --- Price Books & Entries ---

export function listPriceBooks(
  params: PriceBookListParams = {},
  signal?: AbortSignal
): Promise<PaginatedResponse<PriceBook>> {
  const qs = buildQueryString({
    q: params.q,
    is_active: params.is_active,
    is_default: params.is_default,
    currency: params.currency,
    account_id: params.account_id,
    limit: params.limit,
    offset: params.offset,
  });
  return apiRequest<PaginatedResponse<PriceBook>>(`/sales/price-books${qs}`, { signal });
}

export function getPriceBook(
  priceBookId: string,
  signal?: AbortSignal
): Promise<PriceBookDetail> {
  return apiRequest<PriceBookDetail>(`/sales/price-books/${priceBookId}`, { signal });
}

export function createPriceBook(
  payload: PriceBookCreatePayload,
  idempotencyKey?: string
): Promise<PriceBook> {
  return apiRequest<PriceBook>("/sales/price-books", {
    method: "POST",
    body: payload,
    headers: idempotencyKey ? { "Idempotency-Key": idempotencyKey } : undefined,
  });
}

export function updatePriceBook(
  priceBookId: string,
  payload: PriceBookUpdatePayload
): Promise<PriceBook> {
  return apiRequest<PriceBook>(`/sales/price-books/${priceBookId}`, {
    method: "PATCH",
    body: payload,
  });
}

export function deletePriceBook(priceBookId: string): Promise<void> {
  return apiRequest<void>(`/sales/price-books/${priceBookId}`, {
    method: "DELETE",
  });
}

export function createPriceBookEntry(
  priceBookId: string,
  payload: PriceBookEntryCreatePayload
): Promise<PriceBookEntry> {
  return apiRequest<PriceBookEntry>(`/sales/price-books/${priceBookId}/entries`, {
    method: "POST",
    body: payload,
  });
}

export function updatePriceBookEntry(
  priceBookId: string,
  entryId: string,
  payload: PriceBookEntryUpdatePayload
): Promise<PriceBookEntry> {
  return apiRequest<PriceBookEntry>(`/sales/price-books/${priceBookId}/entries/${entryId}`, {
    method: "PATCH",
    body: payload,
  });
}

export function deletePriceBookEntry(priceBookId: string, entryId: string): Promise<void> {
  return apiRequest<void>(`/sales/price-books/${priceBookId}/entries/${entryId}`, {
    method: "DELETE",
  });
}

// --- Pricing Resolution ---

export function resolveProductPrice(
  params: PriceResolveParams,
  signal?: AbortSignal
): Promise<PriceResolveRead> {
  const qs = buildQueryString({
    product_id: params.product_id,
    currency: params.currency,
    quantity: params.quantity,
    account_id: params.account_id ?? undefined,
    price_book_id: params.price_book_id ?? undefined,
  });
  return apiRequest<PriceResolveRead>(`/sales/pricing/resolve${qs}`, { signal });
}

// --- Deal Line Items ---

export function listDealLines(
  dealId: string,
  signal?: AbortSignal
): Promise<DealLinesCollection> {
  return apiRequest<DealLinesCollection>(`/crm/deals/${dealId}/lines`, { signal });
}

export function addDealLine(
  dealId: string,
  payload: DealLineCreatePayload
): Promise<DealLineMutationResult> {
  return apiRequest<DealLineMutationResult>(`/crm/deals/${dealId}/lines`, {
    method: "POST",
    body: payload,
  });
}

export function updateDealLine(
  dealId: string,
  lineId: string,
  payload: DealLineUpdatePayload
): Promise<DealLineMutationResult> {
  return apiRequest<DealLineMutationResult>(`/crm/deals/${dealId}/lines/${lineId}`, {
    method: "PATCH",
    body: payload,
  });
}

export function deleteDealLine(
  dealId: string,
  lineId: string,
  dealExpectedVersion: number
): Promise<DealLinesCollection> {
  const qs = buildQueryString({ deal_expected_version: dealExpectedVersion });
  return apiRequest<DealLinesCollection>(`/crm/deals/${dealId}/lines/${lineId}${qs}`, {
    method: "DELETE",
  });
}

// --- Quotations ---

export function listQuotations(
  params: QuotationListParams = {},
  signal?: AbortSignal
): Promise<PaginatedResponse<Quotation>> {
  const qs = buildQueryString({
    status: params.status,
    account_id: params.account_id,
    deal_id: params.deal_id,
    owner_membership_id: params.owner_membership_id,
    unassigned: params.unassigned,
    q: params.q,
    limit: params.limit,
    offset: params.offset,
  });
  return apiRequest<PaginatedResponse<Quotation>>(`/sales/quotations${qs}`, { signal });
}

export function getQuotation(
  quotationId: string,
  signal?: AbortSignal
): Promise<QuotationDetail> {
  return apiRequest<QuotationDetail>(`/sales/quotations/${quotationId}`, { signal });
}

export function createQuotation(
  payload: QuotationCreatePayload,
  idempotencyKey?: string
): Promise<QuotationDetail> {
  return apiRequest<QuotationDetail>("/sales/quotations", {
    method: "POST",
    body: payload,
    headers: idempotencyHeaders(idempotencyKey),
  });
}

export function updateQuotation(
  quotationId: string,
  payload: QuotationUpdatePayload
): Promise<QuotationDetail> {
  return apiRequest<QuotationDetail>(`/sales/quotations/${quotationId}`, {
    method: "PATCH",
    body: payload,
  });
}

export function addQuotationLine(
  quotationId: string,
  expectedVersion: number,
  payload: QuotationLineInput
): Promise<QuotationDetail> {
  const qs = buildQueryString({ expected_version: expectedVersion });
  return apiRequest<QuotationDetail>(`/sales/quotations/${quotationId}/lines${qs}`, {
    method: "POST",
    body: payload,
  });
}

export function updateQuotationLine(
  quotationId: string,
  lineId: string,
  payload: QuotationLineUpdatePayload
): Promise<QuotationDetail> {
  return apiRequest<QuotationDetail>(`/sales/quotations/${quotationId}/lines/${lineId}`, {
    method: "PATCH",
    body: payload,
  });
}

export function deleteQuotationLine(
  quotationId: string,
  lineId: string,
  expectedVersion: number
): Promise<QuotationDetail> {
  const qs = buildQueryString({ expected_version: expectedVersion });
  return apiRequest<QuotationDetail>(`/sales/quotations/${quotationId}/lines/${lineId}${qs}`, {
    method: "DELETE",
  });
}

export function sendQuotation(
  quotationId: string,
  payload: QuotationVersionActionPayload
): Promise<QuotationDetail> {
  return apiRequest<QuotationDetail>(`/sales/quotations/${quotationId}/send`, {
    method: "POST",
    body: payload,
  });
}

export function acceptQuotation(
  quotationId: string,
  payload: QuotationVersionActionPayload,
  idempotencyKey?: string
): Promise<QuotationDetail> {
  return apiRequest<QuotationDetail>(`/sales/quotations/${quotationId}/accept`, {
    method: "POST",
    body: payload,
    headers: idempotencyHeaders(idempotencyKey),
  });
}

export function rejectQuotation(
  quotationId: string,
  payload: QuotationRejectPayload
): Promise<QuotationDetail> {
  return apiRequest<QuotationDetail>(`/sales/quotations/${quotationId}/reject`, {
    method: "POST",
    body: payload,
  });
}

export function reviseQuotation(
  quotationId: string,
  payload: QuotationRevisePayload
): Promise<QuotationDetail> {
  return apiRequest<QuotationDetail>(`/sales/quotations/${quotationId}/revise`, {
    method: "POST",
    body: payload,
  });
}

export function cancelQuotation(
  quotationId: string,
  payload: QuotationVersionActionPayload
): Promise<QuotationDetail> {
  return apiRequest<QuotationDetail>(`/sales/quotations/${quotationId}/cancel`, {
    method: "POST",
    body: payload,
  });
}

export function deleteQuotation(quotationId: string): Promise<void> {
  return apiRequest<void>(`/sales/quotations/${quotationId}`, {
    method: "DELETE",
  });
}

export function convertQuotationToOrder(
  quotationId: string,
  payload: QuotationConvertToOrderPayload,
  idempotencyKey?: string
): Promise<SalesOrderDetail> {
  return apiRequest<SalesOrderDetail>(`/sales/quotations/${quotationId}/convert-to-order`, {
    method: "POST",
    body: payload,
    headers: idempotencyHeaders(idempotencyKey),
  });
}

// --- Sales Orders ---

export function listSalesOrders(
  params: SalesOrderListParams = {},
  signal?: AbortSignal
): Promise<PaginatedResponse<SalesOrder>> {
  const qs = buildQueryString({
    status: params.status,
    invoicing_status: params.invoicing_status,
    fulfillment_status: params.fulfillment_status,
    account_id: params.account_id,
    deal_id: params.deal_id,
    quotation_id: params.quotation_id,
    owner_membership_id: params.owner_membership_id,
    unassigned: params.unassigned,
    q: params.q,
    limit: params.limit,
    offset: params.offset,
  });
  return apiRequest<PaginatedResponse<SalesOrder>>(`/sales/orders${qs}`, { signal });
}

export function getSalesOrder(
  orderId: string,
  signal?: AbortSignal
): Promise<SalesOrderDetail> {
  return apiRequest<SalesOrderDetail>(`/sales/orders/${orderId}`, { signal });
}

export function createSalesOrder(
  payload: SalesOrderCreatePayload,
  idempotencyKey?: string
): Promise<SalesOrderDetail> {
  return apiRequest<SalesOrderDetail>("/sales/orders", {
    method: "POST",
    body: payload,
    headers: idempotencyHeaders(idempotencyKey),
  });
}

export function updateSalesOrder(
  orderId: string,
  payload: SalesOrderUpdatePayload
): Promise<SalesOrderDetail> {
  return apiRequest<SalesOrderDetail>(`/sales/orders/${orderId}`, {
    method: "PATCH",
    body: payload,
  });
}

export function addSalesOrderLine(
  orderId: string,
  expectedVersion: number,
  payload: SalesOrderLineInput
): Promise<SalesOrderDetail> {
  const qs = buildQueryString({ expected_version: expectedVersion });
  return apiRequest<SalesOrderDetail>(`/sales/orders/${orderId}/lines${qs}`, {
    method: "POST",
    body: payload,
  });
}

export function updateSalesOrderLine(
  orderId: string,
  lineId: string,
  payload: SalesOrderLineUpdatePayload
): Promise<SalesOrderDetail> {
  return apiRequest<SalesOrderDetail>(`/sales/orders/${orderId}/lines/${lineId}`, {
    method: "PATCH",
    body: payload,
  });
}

export function deleteSalesOrderLine(
  orderId: string,
  lineId: string,
  expectedVersion: number
): Promise<SalesOrderDetail> {
  const qs = buildQueryString({ expected_version: expectedVersion });
  return apiRequest<SalesOrderDetail>(`/sales/orders/${orderId}/lines/${lineId}${qs}`, {
    method: "DELETE",
  });
}

export function confirmSalesOrder(
  orderId: string,
  payload: SalesOrderConfirmPayload,
  idempotencyKey?: string
): Promise<SalesOrderDetail> {
  return apiRequest<SalesOrderDetail>(`/sales/orders/${orderId}/confirm`, {
    method: "POST",
    body: payload,
    headers: idempotencyHeaders(idempotencyKey),
  });
}

export function cancelSalesOrder(
  orderId: string,
  payload: SalesOrderActionPayload
): Promise<SalesOrderDetail> {
  return apiRequest<SalesOrderDetail>(`/sales/orders/${orderId}/cancel`, {
    method: "POST",
    body: payload,
  });
}

export function handoffSalesOrderInvoice(
  orderId: string,
  payload: SalesOrderActionPayload,
  idempotencyKey?: string
): Promise<SalesOrderInvoiceHandoff> {
  return apiRequest<SalesOrderInvoiceHandoff>(`/sales/orders/${orderId}/handoff-invoice`, {
    method: "POST",
    body: payload,
    headers: idempotencyHeaders(idempotencyKey),
  });
}

export function deleteSalesOrder(orderId: string): Promise<void> {
  return apiRequest<void>(`/sales/orders/${orderId}`, {
    method: "DELETE",
  });
}

// --- Bulk Ownership Reassignment ---

export function bulkReassignSalesOwnership(
  payload: SalesOwnershipReassignPayload
): Promise<SalesOwnershipReassignResponse> {
  return apiRequest<SalesOwnershipReassignResponse>("/sales/ownership/reassign", {
    method: "POST",
    body: payload,
  });
}
