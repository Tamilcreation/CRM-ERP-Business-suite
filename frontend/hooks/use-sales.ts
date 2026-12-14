"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { crmQueryKeys, useActiveTenantId } from "@/hooks/use-crm";
import {
  acceptQuotation,
  addDealLine,
  addQuotationLine,
  addSalesOrderLine,
  bulkReassignSalesOwnership,
  cancelQuotation,
  cancelSalesOrder,
  confirmSalesOrder,
  convertQuotationToOrder,
  createPriceBook,
  createPriceBookEntry,
  createProduct,
  createQuotation,
  createSalesOrder,
  deleteDealLine,
  deletePriceBook,
  deletePriceBookEntry,
  deleteProduct,
  deleteQuotation,
  deleteQuotationLine,
  deleteSalesOrder,
  deleteSalesOrderLine,
  getPriceBook,
  getProduct,
  getQuotation,
  getSalesOrder,
  handoffSalesOrderInvoice,
  listDealLines,
  listPriceBooks,
  listProducts,
  listQuotations,
  listSalesOrders,
  rejectQuotation,
  resolveProductPrice,
  reviseQuotation,
  sendQuotation,
  updateDealLine,
  updatePriceBook,
  updatePriceBookEntry,
  updateProduct,
  updateQuotation,
  updateQuotationLine,
  updateSalesOrder,
  updateSalesOrderLine,
} from "@/services/sales";
import type {
  DealLineCreatePayload,
  DealLineUpdatePayload,
  PriceBookCreatePayload,
  PriceBookEntryCreatePayload,
  PriceBookEntryUpdatePayload,
  PriceBookListParams,
  PriceBookUpdatePayload,
  PriceResolveParams,
  ProductCreatePayload,
  ProductListParams,
  ProductUpdatePayload,
  QuotationConvertToOrderPayload,
  QuotationCreatePayload,
  QuotationLineInput,
  QuotationLineUpdatePayload,
  QuotationListParams,
  QuotationRejectPayload,
  QuotationRevisePayload,
  QuotationUpdatePayload,
  QuotationVersionActionPayload,
  SalesOrderActionPayload,
  SalesOrderConfirmPayload,
  SalesOrderCreatePayload,
  SalesOrderLineInput,
  SalesOrderLineUpdatePayload,
  SalesOrderListParams,
  SalesOrderUpdatePayload,
  SalesOwnershipReassignPayload,
} from "@/types/sales";

export const salesQueryKeys = {
  tenantRoot: (tenantId: string | null | undefined) =>
    ["sales", tenantId ?? "none"] as const,
  products: (tenantId: string | null | undefined, params: ProductListParams) =>
    ["sales", tenantId ?? "none", "products", params] as const,
  productDetail: (tenantId: string | null | undefined, productId: string) =>
    ["sales", tenantId ?? "none", "products", "detail", productId] as const,
  priceBooks: (tenantId: string | null | undefined, params: PriceBookListParams) =>
    ["sales", tenantId ?? "none", "price-books", params] as const,
  priceBookDetail: (tenantId: string | null | undefined, priceBookId: string) =>
    ["sales", tenantId ?? "none", "price-books", "detail", priceBookId] as const,
  priceResolve: (
    tenantId: string | null | undefined,
    params: PriceResolveParams | null
  ) => ["sales", tenantId ?? "none", "pricing-resolve", params] as const,
  dealLines: (tenantId: string | null | undefined, dealId: string) =>
    ["sales", tenantId ?? "none", "deal-lines", dealId] as const,
  quotations: (tenantId: string | null | undefined, params: QuotationListParams) =>
    ["sales", tenantId ?? "none", "quotations", params] as const,
  quotationDetail: (tenantId: string | null | undefined, quotationId: string) =>
    ["sales", tenantId ?? "none", "quotations", "detail", quotationId] as const,
  orders: (tenantId: string | null | undefined, params: SalesOrderListParams) =>
    ["sales", tenantId ?? "none", "orders", params] as const,
  orderDetail: (tenantId: string | null | undefined, orderId: string) =>
    ["sales", tenantId ?? "none", "orders", "detail", orderId] as const,
};

// --- Products Hooks ---

export function useProducts(params: ProductListParams = {}, enabled = true) {
  const tenantId = useActiveTenantId();
  return useQuery({
    queryKey: salesQueryKeys.products(tenantId, params),
    queryFn: ({ signal }) => listProducts(params, signal),
    enabled: Boolean(tenantId && enabled),
  });
}

export function useProduct(productId: string, enabled = true) {
  const tenantId = useActiveTenantId();
  return useQuery({
    queryKey: salesQueryKeys.productDetail(tenantId, productId),
    queryFn: ({ signal }) => getProduct(productId, signal),
    enabled: Boolean(tenantId && productId && enabled),
  });
}

export function useCreateProduct() {
  const queryClient = useQueryClient();
  const tenantId = useActiveTenantId();
  return useMutation({
    mutationFn: ({
      payload,
      idempotencyKey,
    }: {
      payload: ProductCreatePayload;
      idempotencyKey?: string;
    }) => createProduct(payload, idempotencyKey),
    onSuccess: () => {
      void queryClient.invalidateQueries({
        queryKey: ["sales", tenantId ?? "none", "products"],
      });
    },
  });
}

export function useUpdateProduct(productId: string) {
  const queryClient = useQueryClient();
  const tenantId = useActiveTenantId();
  return useMutation({
    mutationFn: (payload: ProductUpdatePayload) => updateProduct(productId, payload),
    onSuccess: () => {
      void queryClient.invalidateQueries({
        queryKey: ["sales", tenantId ?? "none", "products"],
      });
      void queryClient.invalidateQueries({
        queryKey: ["sales", tenantId ?? "none", "price-books"],
      });
    },
  });
}

export function useDeleteProduct() {
  const queryClient = useQueryClient();
  const tenantId = useActiveTenantId();
  return useMutation({
    mutationFn: (productId: string) => deleteProduct(productId),
    onSuccess: () => {
      void queryClient.invalidateQueries({
        queryKey: ["sales", tenantId ?? "none", "products"],
      });
      void queryClient.invalidateQueries({
        queryKey: ["sales", tenantId ?? "none", "price-books"],
      });
    },
  });
}

// --- Price Books & Entries Hooks ---

export function usePriceBooks(params: PriceBookListParams = {}, enabled = true) {
  const tenantId = useActiveTenantId();
  return useQuery({
    queryKey: salesQueryKeys.priceBooks(tenantId, params),
    queryFn: ({ signal }) => listPriceBooks(params, signal),
    enabled: Boolean(tenantId && enabled),
  });
}

export function usePriceBook(priceBookId: string, enabled = true) {
  const tenantId = useActiveTenantId();
  return useQuery({
    queryKey: salesQueryKeys.priceBookDetail(tenantId, priceBookId),
    queryFn: ({ signal }) => getPriceBook(priceBookId, signal),
    enabled: Boolean(tenantId && priceBookId && enabled),
  });
}

export function useCreatePriceBook() {
  const queryClient = useQueryClient();
  const tenantId = useActiveTenantId();
  return useMutation({
    mutationFn: ({
      payload,
      idempotencyKey,
    }: {
      payload: PriceBookCreatePayload;
      idempotencyKey?: string;
    }) => createPriceBook(payload, idempotencyKey),
    onSuccess: () => {
      void queryClient.invalidateQueries({
        queryKey: ["sales", tenantId ?? "none", "price-books"],
      });
    },
  });
}

export function useUpdatePriceBook(priceBookId: string) {
  const queryClient = useQueryClient();
  const tenantId = useActiveTenantId();
  return useMutation({
    mutationFn: (payload: PriceBookUpdatePayload) =>
      updatePriceBook(priceBookId, payload),
    onSuccess: () => {
      void queryClient.invalidateQueries({
        queryKey: ["sales", tenantId ?? "none", "price-books"],
      });
    },
  });
}

export function useDeletePriceBook() {
  const queryClient = useQueryClient();
  const tenantId = useActiveTenantId();
  return useMutation({
    mutationFn: (priceBookId: string) => deletePriceBook(priceBookId),
    onSuccess: () => {
      void queryClient.invalidateQueries({
        queryKey: ["sales", tenantId ?? "none", "price-books"],
      });
    },
  });
}

export function useCreatePriceBookEntry(priceBookId: string) {
  const queryClient = useQueryClient();
  const tenantId = useActiveTenantId();
  return useMutation({
    mutationFn: (payload: PriceBookEntryCreatePayload) =>
      createPriceBookEntry(priceBookId, payload),
    onSuccess: () => {
      void queryClient.invalidateQueries({
        queryKey: salesQueryKeys.priceBookDetail(tenantId, priceBookId),
      });
      void queryClient.invalidateQueries({
        queryKey: ["sales", tenantId ?? "none", "pricing-resolve"],
      });
    },
  });
}

export function useUpdatePriceBookEntry(priceBookId: string) {
  const queryClient = useQueryClient();
  const tenantId = useActiveTenantId();
  return useMutation({
    mutationFn: ({
      entryId,
      payload,
    }: {
      entryId: string;
      payload: PriceBookEntryUpdatePayload;
    }) => updatePriceBookEntry(priceBookId, entryId, payload),
    onSuccess: () => {
      void queryClient.invalidateQueries({
        queryKey: salesQueryKeys.priceBookDetail(tenantId, priceBookId),
      });
      void queryClient.invalidateQueries({
        queryKey: ["sales", tenantId ?? "none", "pricing-resolve"],
      });
    },
  });
}

export function useDeletePriceBookEntry(priceBookId: string) {
  const queryClient = useQueryClient();
  const tenantId = useActiveTenantId();
  return useMutation({
    mutationFn: (entryId: string) => deletePriceBookEntry(priceBookId, entryId),
    onSuccess: () => {
      void queryClient.invalidateQueries({
        queryKey: salesQueryKeys.priceBookDetail(tenantId, priceBookId),
      });
      void queryClient.invalidateQueries({
        queryKey: ["sales", tenantId ?? "none", "pricing-resolve"],
      });
    },
  });
}

// --- Pricing Resolution Hook ---

export function useResolvePrice(
  params: PriceResolveParams | null,
  enabled = true
) {
  const tenantId = useActiveTenantId();
  const ready = Boolean(
    tenantId &&
      enabled &&
      params &&
      params.product_id &&
      params.currency.trim().length === 3 &&
      Number(params.quantity ?? "1") > 0
  );
  return useQuery({
    queryKey: salesQueryKeys.priceResolve(tenantId, params),
    queryFn: ({ signal }) => {
      if (!params) {
        throw new Error("Price resolution parameters are missing.");
      }
      return resolveProductPrice(params, signal);
    },
    enabled: ready,
  });
}

// --- Deal Line Items Hooks ---

export function useDealLines(dealId: string, enabled = true) {
  const tenantId = useActiveTenantId();
  return useQuery({
    queryKey: salesQueryKeys.dealLines(tenantId, dealId),
    queryFn: ({ signal }) => listDealLines(dealId, signal),
    enabled: Boolean(tenantId && dealId && enabled),
  });
}

export function useAddDealLine(dealId: string) {
  const queryClient = useQueryClient();
  const tenantId = useActiveTenantId();
  return useMutation({
    mutationFn: (payload: DealLineCreatePayload) => addDealLine(dealId, payload),
    onSuccess: () => {
      void queryClient.invalidateQueries({
        queryKey: salesQueryKeys.dealLines(tenantId, dealId),
      });
      void queryClient.invalidateQueries({
        queryKey: crmQueryKeys.tenantRoot(tenantId),
      });
    },
  });
}

export function useUpdateDealLine(dealId: string) {
  const queryClient = useQueryClient();
  const tenantId = useActiveTenantId();
  return useMutation({
    mutationFn: ({
      lineId,
      payload,
    }: {
      lineId: string;
      payload: DealLineUpdatePayload;
    }) => updateDealLine(dealId, lineId, payload),
    onSuccess: () => {
      void queryClient.invalidateQueries({
        queryKey: salesQueryKeys.dealLines(tenantId, dealId),
      });
      void queryClient.invalidateQueries({
        queryKey: crmQueryKeys.tenantRoot(tenantId),
      });
    },
  });
}

export function useDeleteDealLine(dealId: string) {
  const queryClient = useQueryClient();
  const tenantId = useActiveTenantId();
  return useMutation({
    mutationFn: ({
      lineId,
      dealExpectedVersion,
    }: {
      lineId: string;
      dealExpectedVersion: number;
    }) => deleteDealLine(dealId, lineId, dealExpectedVersion),
    onSuccess: () => {
      void queryClient.invalidateQueries({
        queryKey: salesQueryKeys.dealLines(tenantId, dealId),
      });
      void queryClient.invalidateQueries({
        queryKey: crmQueryKeys.tenantRoot(tenantId),
      });
    },
  });
}

// --- Quotations Hooks ---

export function useQuotations(params: QuotationListParams = {}, enabled = true) {
  const tenantId = useActiveTenantId();
  return useQuery({
    queryKey: salesQueryKeys.quotations(tenantId, params),
    queryFn: ({ signal }) => listQuotations(params, signal),
    enabled: Boolean(tenantId && enabled),
  });
}

export function useQuotation(quotationId: string, enabled = true) {
  const tenantId = useActiveTenantId();
  return useQuery({
    queryKey: salesQueryKeys.quotationDetail(tenantId, quotationId),
    queryFn: ({ signal }) => getQuotation(quotationId, signal),
    enabled: Boolean(tenantId && quotationId && enabled),
  });
}

export function useCreateQuotation() {
  const queryClient = useQueryClient();
  const tenantId = useActiveTenantId();
  return useMutation({
    mutationFn: ({
      payload,
      idempotencyKey,
    }: {
      payload: QuotationCreatePayload;
      idempotencyKey?: string;
    }) => createQuotation(payload, idempotencyKey),
    onSuccess: () => {
      void queryClient.invalidateQueries({
        queryKey: ["sales", tenantId ?? "none", "quotations"],
      });
    },
  });
}

export function useUpdateQuotation(quotationId: string) {
  const queryClient = useQueryClient();
  const tenantId = useActiveTenantId();
  return useMutation({
    mutationFn: (payload: QuotationUpdatePayload) =>
      updateQuotation(quotationId, payload),
    onSuccess: () => {
      void queryClient.invalidateQueries({
        queryKey: ["sales", tenantId ?? "none", "quotations"],
      });
    },
  });
}

export function useAddQuotationLine(quotationId: string) {
  const queryClient = useQueryClient();
  const tenantId = useActiveTenantId();
  return useMutation({
    mutationFn: ({
      expectedVersion,
      payload,
    }: {
      expectedVersion: number;
      payload: QuotationLineInput;
    }) => addQuotationLine(quotationId, expectedVersion, payload),
    onSuccess: () => {
      void queryClient.invalidateQueries({
        queryKey: ["sales", tenantId ?? "none", "quotations"],
      });
    },
  });
}

export function useUpdateQuotationLine(quotationId: string) {
  const queryClient = useQueryClient();
  const tenantId = useActiveTenantId();
  return useMutation({
    mutationFn: ({
      lineId,
      payload,
    }: {
      lineId: string;
      payload: QuotationLineUpdatePayload;
    }) => updateQuotationLine(quotationId, lineId, payload),
    onSuccess: () => {
      void queryClient.invalidateQueries({
        queryKey: ["sales", tenantId ?? "none", "quotations"],
      });
    },
  });
}

export function useDeleteQuotationLine(quotationId: string) {
  const queryClient = useQueryClient();
  const tenantId = useActiveTenantId();
  return useMutation({
    mutationFn: ({
      lineId,
      expectedVersion,
    }: {
      lineId: string;
      expectedVersion: number;
    }) => deleteQuotationLine(quotationId, lineId, expectedVersion),
    onSuccess: () => {
      void queryClient.invalidateQueries({
        queryKey: ["sales", tenantId ?? "none", "quotations"],
      });
    },
  });
}

export function useSendQuotation(quotationId: string) {
  const queryClient = useQueryClient();
  const tenantId = useActiveTenantId();
  return useMutation({
    mutationFn: (payload: QuotationVersionActionPayload) =>
      sendQuotation(quotationId, payload),
    onSuccess: () => {
      void queryClient.invalidateQueries({
        queryKey: ["sales", tenantId ?? "none", "quotations"],
      });
    },
  });
}

export function useAcceptQuotation(quotationId: string) {
  const queryClient = useQueryClient();
  const tenantId = useActiveTenantId();
  return useMutation({
    mutationFn: ({
      payload,
      idempotencyKey,
    }: {
      payload: QuotationVersionActionPayload;
      idempotencyKey?: string;
    }) => acceptQuotation(quotationId, payload, idempotencyKey),
    onSuccess: () => {
      void queryClient.invalidateQueries({
        queryKey: ["sales", tenantId ?? "none", "quotations"],
      });
    },
  });
}

export function useRejectQuotation(quotationId: string) {
  const queryClient = useQueryClient();
  const tenantId = useActiveTenantId();
  return useMutation({
    mutationFn: (payload: QuotationRejectPayload) =>
      rejectQuotation(quotationId, payload),
    onSuccess: () => {
      void queryClient.invalidateQueries({
        queryKey: ["sales", tenantId ?? "none", "quotations"],
      });
    },
  });
}

export function useReviseQuotation(quotationId: string) {
  const queryClient = useQueryClient();
  const tenantId = useActiveTenantId();
  return useMutation({
    mutationFn: (payload: QuotationRevisePayload) =>
      reviseQuotation(quotationId, payload),
    onSuccess: () => {
      void queryClient.invalidateQueries({
        queryKey: ["sales", tenantId ?? "none", "quotations"],
      });
    },
  });
}

export function useCancelQuotation(quotationId: string) {
  const queryClient = useQueryClient();
  const tenantId = useActiveTenantId();
  return useMutation({
    mutationFn: (payload: QuotationVersionActionPayload) =>
      cancelQuotation(quotationId, payload),
    onSuccess: () => {
      void queryClient.invalidateQueries({
        queryKey: ["sales", tenantId ?? "none", "quotations"],
      });
    },
  });
}

export function useDeleteQuotation() {
  const queryClient = useQueryClient();
  const tenantId = useActiveTenantId();
  return useMutation({
    mutationFn: (quotationId: string) => deleteQuotation(quotationId),
    onSuccess: () => {
      void queryClient.invalidateQueries({
        queryKey: ["sales", tenantId ?? "none", "quotations"],
      });
    },
  });
}

export function useConvertQuotationToOrder(quotationId: string) {
  const queryClient = useQueryClient();
  const tenantId = useActiveTenantId();
  return useMutation({
    mutationFn: ({
      payload,
      idempotencyKey,
    }: {
      payload: QuotationConvertToOrderPayload;
      idempotencyKey?: string;
    }) => convertQuotationToOrder(quotationId, payload, idempotencyKey),
    onSuccess: () => {
      void queryClient.invalidateQueries({
        queryKey: ["sales", tenantId ?? "none", "quotations"],
      });
      void queryClient.invalidateQueries({
        queryKey: ["sales", tenantId ?? "none", "orders"],
      });
    },
  });
}

// --- Sales Orders Hooks ---

export function useSalesOrders(params: SalesOrderListParams = {}, enabled = true) {
  const tenantId = useActiveTenantId();
  return useQuery({
    queryKey: salesQueryKeys.orders(tenantId, params),
    queryFn: ({ signal }) => listSalesOrders(params, signal),
    enabled: Boolean(tenantId && enabled),
  });
}

export function useSalesOrder(orderId: string, enabled = true) {
  const tenantId = useActiveTenantId();
  return useQuery({
    queryKey: salesQueryKeys.orderDetail(tenantId, orderId),
    queryFn: ({ signal }) => getSalesOrder(orderId, signal),
    enabled: Boolean(tenantId && orderId && enabled),
  });
}

export function useCreateSalesOrder() {
  const queryClient = useQueryClient();
  const tenantId = useActiveTenantId();
  return useMutation({
    mutationFn: ({
      payload,
      idempotencyKey,
    }: {
      payload: SalesOrderCreatePayload;
      idempotencyKey?: string;
    }) => createSalesOrder(payload, idempotencyKey),
    onSuccess: () => {
      void queryClient.invalidateQueries({
        queryKey: ["sales", tenantId ?? "none", "orders"],
      });
    },
  });
}

export function useUpdateSalesOrder(orderId: string) {
  const queryClient = useQueryClient();
  const tenantId = useActiveTenantId();
  return useMutation({
    mutationFn: (payload: SalesOrderUpdatePayload) =>
      updateSalesOrder(orderId, payload),
    onSuccess: () => {
      void queryClient.invalidateQueries({
        queryKey: ["sales", tenantId ?? "none", "orders"],
      });
    },
  });
}

export function useAddSalesOrderLine(orderId: string) {
  const queryClient = useQueryClient();
  const tenantId = useActiveTenantId();
  return useMutation({
    mutationFn: ({
      expectedVersion,
      payload,
    }: {
      expectedVersion: number;
      payload: SalesOrderLineInput;
    }) => addSalesOrderLine(orderId, expectedVersion, payload),
    onSuccess: () => {
      void queryClient.invalidateQueries({
        queryKey: ["sales", tenantId ?? "none", "orders"],
      });
    },
  });
}

export function useUpdateSalesOrderLine(orderId: string) {
  const queryClient = useQueryClient();
  const tenantId = useActiveTenantId();
  return useMutation({
    mutationFn: ({
      lineId,
      payload,
    }: {
      lineId: string;
      payload: SalesOrderLineUpdatePayload;
    }) => updateSalesOrderLine(orderId, lineId, payload),
    onSuccess: () => {
      void queryClient.invalidateQueries({
        queryKey: ["sales", tenantId ?? "none", "orders"],
      });
    },
  });
}

export function useDeleteSalesOrderLine(orderId: string) {
  const queryClient = useQueryClient();
  const tenantId = useActiveTenantId();
  return useMutation({
    mutationFn: ({
      lineId,
      expectedVersion,
    }: {
      lineId: string;
      expectedVersion: number;
    }) => deleteSalesOrderLine(orderId, lineId, expectedVersion),
    onSuccess: () => {
      void queryClient.invalidateQueries({
        queryKey: ["sales", tenantId ?? "none", "orders"],
      });
    },
  });
}

export function useConfirmSalesOrder(orderId: string) {
  const queryClient = useQueryClient();
  const tenantId = useActiveTenantId();
  return useMutation({
    mutationFn: ({
      payload,
      idempotencyKey,
    }: {
      payload: SalesOrderConfirmPayload;
      idempotencyKey?: string;
    }) => confirmSalesOrder(orderId, payload, idempotencyKey),
    onSuccess: () => {
      void queryClient.invalidateQueries({
        queryKey: ["sales", tenantId ?? "none", "orders"],
      });
      void queryClient.invalidateQueries({
        queryKey: ["inventory", tenantId ?? "none"],
      });
    },
  });
}

export function useCancelSalesOrder(orderId: string) {
  const queryClient = useQueryClient();
  const tenantId = useActiveTenantId();
  return useMutation({
    mutationFn: (payload: SalesOrderActionPayload) =>
      cancelSalesOrder(orderId, payload),
    onSuccess: () => {
      void queryClient.invalidateQueries({
        queryKey: ["sales", tenantId ?? "none", "orders"],
      });
      void queryClient.invalidateQueries({
        queryKey: ["inventory", tenantId ?? "none"],
      });
    },
  });
}

export function useHandoffSalesOrderInvoice(orderId: string) {
  const queryClient = useQueryClient();
  const tenantId = useActiveTenantId();
  return useMutation({
    mutationFn: ({
      payload,
      idempotencyKey,
    }: {
      payload: SalesOrderActionPayload;
      idempotencyKey?: string;
    }) => handoffSalesOrderInvoice(orderId, payload, idempotencyKey),
    onSuccess: () => {
      void queryClient.invalidateQueries({
        queryKey: ["sales", tenantId ?? "none", "orders"],
      });
    },
  });
}

export function useDeleteSalesOrder() {
  const queryClient = useQueryClient();
  const tenantId = useActiveTenantId();
  return useMutation({
    mutationFn: (orderId: string) => deleteSalesOrder(orderId),
    onSuccess: () => {
      void queryClient.invalidateQueries({
        queryKey: ["sales", tenantId ?? "none", "orders"],
      });
    },
  });
}

// --- Bulk Ownership Reassignment Hook ---

export function useBulkReassignSalesOwnership() {
  const queryClient = useQueryClient();
  const tenantId = useActiveTenantId();
  return useMutation({
    mutationFn: (payload: SalesOwnershipReassignPayload) =>
      bulkReassignSalesOwnership(payload),
    onSuccess: (_data, variables) => {
      const domain = variables.entity_type === "quotation" ? "quotations" : "orders";
      void queryClient.invalidateQueries({
        queryKey: ["sales", tenantId ?? "none", domain],
      });
    },
  });
}
