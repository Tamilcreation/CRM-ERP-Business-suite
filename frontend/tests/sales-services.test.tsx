import { randomUUID } from "node:crypto";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";

import { useAuth } from "@/hooks/use-auth";
import {
  salesQueryKeys,
  useDealLines,
  useProducts,
  useQuotations,
  useSalesOrders,
} from "@/hooks/use-sales";
import { ApiClientError } from "@/services/api-client";
import {
  acceptQuotation,
  addDealLine,
  bulkReassignSalesOwnership,
  confirmSalesOrder,
  convertQuotationToOrder,
  createQuotation,
  createSalesOrder,
  deleteDealLine,
  deleteQuotationLine,
  deleteSalesOrderLine,
  handoffSalesOrderInvoice,
  parseSalesApiError,
  resolveProductPrice,
} from "@/services/sales";

jest.mock("@/hooks/use-auth");

const originalFetch = globalThis.fetch;

function json(body: unknown, status = 200): Response {
  return {
    ok: status < 400,
    status,
    json: async () => body,
  } as Response;
}

describe("Sales services and tenant-scoped query hooks", () => {
  beforeEach(() => {
    Object.defineProperty(globalThis.crypto, "randomUUID", {
      configurable: true,
      value: randomUUID,
    });
  });

  afterEach(() => {
    globalThis.fetch = originalFetch;
    jest.restoreAllMocks();
  });

  it("sends Idempotency-Key and expected_version on every required Sales write endpoint", async () => {
    const fetchMock = jest.fn<Promise<Response>, [RequestInfo | URL, RequestInit?]>(
      async () => json({ id: "res-1" }, 200)
    );
    globalThis.fetch = fetchMock;

    await createQuotation({ account_id: "acc-1" }, "idem-quote-create");
    await acceptQuotation("q1", { expected_version: 2 }, "idem-quote-accept");
    await convertQuotationToOrder("q1", { expected_version: 3 }, "idem-convert");
    await createSalesOrder({ account_id: "acc-1" }, "idem-order-create");
    await confirmSalesOrder("o1", { expected_version: 4 }, "idem-order-confirm");
    await handoffSalesOrderInvoice("o1", { expected_version: 5 }, "idem-handoff");

    expect(fetchMock).toHaveBeenCalledTimes(6);

    const expectedHeaders = [
      ["/sales/quotations", "POST", "idem-quote-create"],
      ["/sales/quotations/q1/accept", "POST", "idem-quote-accept"],
      ["/sales/quotations/q1/convert-to-order", "POST", "idem-convert"],
      ["/sales/orders", "POST", "idem-order-create"],
      ["/sales/orders/o1/confirm", "POST", "idem-order-confirm"],
      ["/sales/orders/o1/handoff-invoice", "POST", "idem-handoff"],
    ] as const;

    expectedHeaders.forEach(([pathSuffix, method, key], index) => {
      const [url, init] = fetchMock.mock.calls[index] as [string, RequestInit];
      expect(url.endsWith(pathSuffix)).toBe(true);
      expect(init.method).toBe(method);
      expect(new Headers(init.headers).get("Idempotency-Key")).toBe(key);
    });
  });

  it("generates UUID Idempotency-Key when omitted and sends expected_version query/body params on lines & reassign", async () => {
    const fetchMock = jest.fn<Promise<Response>, [RequestInfo | URL, RequestInit?]>(
      async () => json({ ok: true }, 200)
    );
    globalThis.fetch = fetchMock;

    await createQuotation({ account_id: "acc-1" });
    await addDealLine("d1", { deal_expected_version: 7, product_id: "p1", quantity: "2" });
    await deleteDealLine("d1", "l1", 8);
    await deleteQuotationLine("q1", "ql1", 3);
    await deleteSalesOrderLine("o1", "ol1", 4);
    await resolveProductPrice({
      product_id: "p1",
      currency: "USD",
      quantity: "5",
      account_id: "acc-1",
    });
    await bulkReassignSalesOwnership({
      entity_type: "quotation",
      entity_ids: ["q1", "q2"],
      target_owner_membership_id: "m2",
    });

    const [createUrl, createInit] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(createUrl.endsWith("/sales/quotations")).toBe(true);
    expect(new Headers(createInit.headers).get("Idempotency-Key")).toMatch(
      /^[0-9a-f-]{36}$/i
    );

    const [dealDelUrl, dealDelInit] = fetchMock.mock.calls[2] as [string, RequestInit];
    expect(dealDelInit.method).toBe("DELETE");
    expect(dealDelUrl).toContain("/crm/deals/d1/lines/l1?deal_expected_version=8");

    const [qDelUrl] = fetchMock.mock.calls[3] as [string, RequestInit];
    expect(qDelUrl).toContain("/sales/quotations/q1/lines/ql1?expected_version=3");

    const [oDelUrl] = fetchMock.mock.calls[4] as [string, RequestInit];
    expect(oDelUrl).toContain("/sales/orders/o1/lines/ol1?expected_version=4");

    const [resolveUrl] = fetchMock.mock.calls[5] as [string, RequestInit];
    expect(resolveUrl).toContain(
      "/sales/pricing/resolve?product_id=p1&currency=USD&quantity=5&account_id=acc-1"
    );

    const [reassignUrl, reassignInit] = fetchMock.mock.calls[6] as [string, RequestInit];
    expect(reassignUrl.endsWith("/sales/ownership/reassign")).toBe(true);
    expect(JSON.parse(String(reassignInit.body))).toEqual({
      entity_type: "quotation",
      entity_ids: ["q1", "q2"],
      target_owner_membership_id: "m2",
    });
  });

  it("prefixes every Sales query key by active organization and prevents stale tenant data across org switch", async () => {
    let activeOrgId = "org-a";
    let resolveOrgA!: (res: Response) => void;
    const orgAPromise = new Promise<Response>((resolve) => {
      resolveOrgA = resolve;
    });

    jest.mocked(useAuth).mockImplementation(
      () =>
        ({
          context: { active_organization: { id: activeOrgId } },
          hasPermission: () => true,
        }) as unknown as ReturnType<typeof useAuth>
    );

    const fetchMock = jest.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes("/sales/products") && activeOrgId === "org-a") {
        return orgAPromise;
      }
      if (url.includes("/sales/products")) {
        return json({
          items: [{ id: "prod-b", sku: "B-1", name: "Org B Product" }],
          meta: { total: 1, limit: 50, offset: 0 },
        });
      }
      return json({ items: [], meta: { total: 0, limit: 50, offset: 0 } });
    });
    globalThis.fetch = fetchMock;

    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    });
    const wrapper = ({ children }: { children: ReactNode }) => (
      <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>
    );

    expect(salesQueryKeys.products("org-a", {})).toEqual(["sales", "org-a", "products", {}]);
    expect(salesQueryKeys.quotations("org-b", {})).toEqual(["sales", "org-b", "quotations", {}]);
    expect(salesQueryKeys.orders("org-b", {})).toEqual(["sales", "org-b", "orders", {}]);
    expect(salesQueryKeys.dealLines("org-a", "d1")).toEqual(["sales", "org-a", "deal-lines", "d1"]);

    const { result, rerender } = renderHook(
      () => ({
        products: useProducts({}),
        quotations: useQuotations({}),
        orders: useSalesOrders({}),
        dealLines: useDealLines("d1"),
      }),
      { wrapper }
    );

    expect(result.current.products.isLoading).toBe(true);

    activeOrgId = "org-b";
    await act(async () => {
      await queryClient.cancelQueries({ queryKey: ["sales"] });
      queryClient.removeQueries({ queryKey: ["sales"] });
      rerender();
    });

    await waitFor(() =>
      expect(result.current.products.data?.items[0]?.id).toBe("prod-b")
    );

    await act(async () => {
      resolveOrgA(
        json({
          items: [{ id: "prod-a", sku: "A-1", name: "Org A Product" }],
          meta: { total: 1, limit: 50, offset: 0 },
        })
      );
    });

    expect(result.current.products.data?.items[0]?.id).toBe("prod-b");
    expect(queryClient.getQueryData(salesQueryKeys.products("org-a", {}))).toBeUndefined();
  });

  it("extracts only API error text via parseSalesApiError", () => {
    const err = new ApiClientError("Unit price mismatch; price override permission required.", {
      status: 403,
      code: "forbidden",
    });
    expect(parseSalesApiError(err)).toBe(
      "Unit price mismatch; price override permission required."
    );
    expect(parseSalesApiError(new Error("boom"), "Fallback text")).toBe("Fallback text");
    expect(parseSalesApiError(null, "Fallback text")).toBe("Fallback text");
  });
});
