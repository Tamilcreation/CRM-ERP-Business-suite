import { randomUUID } from "node:crypto";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import type { ReactElement } from "react";

import SalesOrderDetailPage from "@/app/(dashboard)/sales/orders/[id]/page";
import NewSalesOrderPage from "@/app/(dashboard)/sales/orders/new/page";
import SalesOrdersPage from "@/app/(dashboard)/sales/orders/page";
import { SALES_PERMS } from "@/components/sales/sales-helpers";
import { useAuth } from "@/hooks/use-auth";
import type { SalesOrderDetail } from "@/types/sales";

jest.mock("@/hooks/use-auth");
const push = jest.fn();
jest.mock("next/navigation", () => ({
  useRouter: () => ({ push, replace: jest.fn() }),
  useParams: () => ({ id: "ord-1" }),
}));

const originalFetch = globalThis.fetch;

function json(body: unknown, status = 200): Response {
  return {
    ok: status < 400,
    status,
    json: async () => body,
  } as Response;
}

const sampleLine = {
  id: "ol-1",
  order_id: "ord-1",
  quotation_line_id: "ql-1",
  product_id: "prod-1",
  price_book_entry_id: null,
  line_number: 1,
  sku_snapshot: "CRM-PRO",
  name_snapshot: "CRM Pro Seat",
  description_snapshot: "Annual plan",
  unit_of_measure: "seat",
  quantity: "3.0000",
  unit_price: "400.0000",
  discount_pct: "0.00",
  line_total: "1200.00",
  currency: "USD",
};

const draftOrder = {
  id: "ord-1",
  order_number: "ORD-2026-0001",
  quotation_id: "q1",
  quotation_version_id: "qv-1",
  deal_id: "d1",
  account_id: "acc-1",
  contact_id: null,
  owner_membership_id: "m1",
  status: "draft",
  invoicing_status: "not_ready",
  fulfillment_status: "pending",
  currency: "USD",
  subtotal_amount: "1200.00",
  discount_total: "0.00",
  grand_total: "1200.00",
  confirmed_at: null,
  confirmed_by_membership_id: null,
  invoicing_handoff_at: null,
  external_invoice_ref: null,
  notes: "Initial order",
  version: 1,
  created_at: "2026-12-13T00:00:00Z",
  updated_at: "2026-12-13T00:00:00Z",
  lines: [sampleLine],
};

function setup(page: ReactElement, permissions: string[]) {
  const permSet = new Set(permissions);
  jest.mocked(useAuth).mockReturnValue({
    context: { active_organization: { id: "org-1", name: "Acme" } },
    hasPermission: (code: string) => permSet.has(code),
  } as unknown as ReturnType<typeof useAuth>);

  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(<QueryClientProvider client={client}>{page}</QueryClientProvider>);
}

describe("Sales Orders pages (list, create, detail, confirm, invoicing handoff)", () => {
  beforeEach(() => {
    Object.defineProperty(globalThis.crypto, "randomUUID", {
      configurable: true,
      value: randomUUID,
    });
  });

  afterEach(() => {
    globalThis.fetch = originalFetch;
    jest.restoreAllMocks();
    push.mockClear();
  });

  it("displays per-currency totals on Sales Orders list and gates bulk reassign by sales:orders:assign", async () => {
    const fetchMock = jest.fn<Promise<Response>, [RequestInfo | URL, RequestInit?]>(
      async (input, init) => {
        const url = String(input);
        if (url.includes("/sales/orders?")) {
          return json({
            items: [
              { ...draftOrder, id: "ord-1", order_number: "ORD-USD", currency: "USD", grand_total: "1200.00" },
              { ...draftOrder, id: "ord-2", order_number: "ORD-GBP", currency: "GBP", grand_total: "300.00" },
            ],
            meta: { total: 2, limit: 25, offset: 0 },
          });
        }
        if (url.endsWith("/sales/ownership/reassign") && init?.method === "POST") {
          return json({
            entity_type: "order",
            updated_count: 1,
            target_owner_membership_id: "m2",
          });
        }
        throw new Error(`Unexpected request ${url}`);
      }
    );
    globalThis.fetch = fetchMock;

    setup(<SalesOrdersPage />, [SALES_PERMS.ORDERS_READ, SALES_PERMS.ORDERS_ASSIGN]);
    expect(await screen.findByText("ORD-USD")).toBeInTheDocument();

    const summary = screen.getByRole("region", {
      name: "Visible sales order totals by currency",
    });
    expect(within(summary).getByText("USD 1,200.00")).toBeInTheDocument();
    expect(within(summary).getByText("GBP 300.00")).toBeInTheDocument();
    expect(within(summary).queryByText("1,500.00")).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("checkbox", { name: "Select sales order ORD-USD" }));
    fireEvent.click(screen.getByRole("button", { name: "Reassign selected (1)" }));
    const modal = screen.getByRole("dialog", { name: /Reassign 1 sales orders/ });
    fireEvent.change(within(modal).getByLabelText("Target owner"), {
      target: { value: "m2" },
    });
    fireEvent.click(within(modal).getByRole("button", { name: "Reassign ownership" }));

    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  });

  it("sends Idempotency-Key on NewSalesOrderPage and navigates on create", async () => {
    const keys: (string | null)[] = [];
    const fetchMock = jest.fn<Promise<Response>, [RequestInfo | URL, RequestInit?]>(
      async (input, init) => {
        const url = String(input);
        if (url.endsWith("/sales/orders") && init?.method === "POST") {
          keys.push(new Headers(init.headers).get("Idempotency-Key"));
          return json(draftOrder, 201);
        }
        throw new Error(`Unexpected request ${url}`);
      }
    );
    globalThis.fetch = fetchMock;

    setup(<NewSalesOrderPage />, [SALES_PERMS.ORDERS_CREATE, SALES_PERMS.ORDERS_READ]);
    fireEvent.change(screen.getByLabelText("Company"), { target: { value: "acc-1" } });
    fireEvent.click(screen.getByRole("button", { name: "Create sales order" }));

    await waitFor(() => expect(push).toHaveBeenCalledWith("/sales/orders/ord-1"));
    expect(keys[0]).toMatch(/^[0-9a-f-]{36}$/i);
  });

  it("hides Confirm/Cancel/Handoff from Reps, enforces confirmed immutability, and executes invoicing handoff for Managers", async () => {
    let state: SalesOrderDetail = { ...draftOrder };

    const fetchMock = jest.fn<Promise<Response>, [RequestInfo | URL, RequestInit?]>(
      async (input, init) => {
        const url = String(input);
        if (url.endsWith("/sales/orders/ord-1") && (!init?.method || init.method === "GET")) {
          return json(state);
        }
        if (url.endsWith("/sales/orders/ord-1/confirm")) {
          expect(new Headers(init?.headers).get("Idempotency-Key")).toMatch(
            /^[0-9a-f-]{36}$/i
          );
          state = {
            ...state,
            status: "confirmed",
            invoicing_status: "ready_for_invoicing",
            fulfillment_status: "ready_for_reservation",
            confirmed_at: "2026-12-13T18:50:00Z",
            version: 2,
          };
          return json(state);
        }
        if (url.endsWith("/sales/orders/ord-1/handoff-invoice")) {
          expect(new Headers(init?.headers).get("Idempotency-Key")).toMatch(
            /^[0-9a-f-]{36}$/i
          );
          state = {
            ...state,
            invoicing_status: "handed_off",
            invoicing_handoff_at: "2026-12-13T18:55:00Z",
            version: 3,
          };
          return json({
            order_id: state.id,
            order_number: state.order_number,
            account_id: state.account_id,
            deal_id: state.deal_id,
            contact_id: state.contact_id,
            currency: state.currency,
            subtotal_amount: state.subtotal_amount,
            discount_total: state.discount_total,
            grand_total: state.grand_total,
            status: "confirmed",
            invoicing_status: "handed_off",
            invoicing_handoff_at: "2026-12-13T18:55:00Z",
            version: 3,
            lines: state.lines,
          });
        }
        throw new Error(`Unexpected request ${url}`);
      }
    );
    globalThis.fetch = fetchMock;

    // 1. Rep cannot see Confirm, Cancel, or Handoff on draft order
    const repView = setup(<SalesOrderDetailPage />, [
      SALES_PERMS.ORDERS_READ,
      SALES_PERMS.ORDERS_UPDATE,
    ]);
    expect(
      await screen.findByRole("heading", { name: "ORD-2026-0001" })
    ).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Add line" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Confirm order" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Cancel order" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Handoff for invoicing" })).not.toBeInTheDocument();
    repView.unmount();

    // 2. Manager confirms draft order -> line editor locks -> hands off for invoicing
    setup(<SalesOrderDetailPage />, [
      SALES_PERMS.ORDERS_READ_ALL,
      SALES_PERMS.ORDERS_UPDATE,
      SALES_PERMS.ORDERS_CONFIRM,
      SALES_PERMS.ORDERS_CANCEL,
      SALES_PERMS.ORDERS_HANDOFF_INVOICE,
    ]);

    expect(
      await screen.findByRole("button", { name: "Confirm order" })
    ).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Confirm order" }));
    const confirmDialog = screen.getByRole("dialog", { name: "Confirm sales order" });
    fireEvent.click(within(confirmDialog).getByRole("button", { name: "Confirm order" }));

    await waitFor(() =>
      expect(
        screen.getByText(/is confirmed and immutable; header and line items cannot be altered/)
      ).toBeInTheDocument()
    );
    expect(screen.queryByRole("button", { name: "Add line" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Save details" })).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Handoff for invoicing" }));
    expect(
      await screen.findByText("Finance invoicing handoff snapshot")
    ).toBeInTheDocument();
  });

  it("shows Reload recovery when confirming encounters 409 conflict", async () => {
    const fetchMock = jest.fn<Promise<Response>, [RequestInfo | URL, RequestInit?]>(
      async (input) => {
        const url = String(input);
        if (url.endsWith("/sales/orders/ord-1")) return json(draftOrder);
        if (url.endsWith("/sales/orders/ord-1/confirm")) {
          return json({ error: { code: "conflict", message: "Order version conflict." } }, 409);
        }
        throw new Error(`Unexpected request ${url}`);
      }
    );
    globalThis.fetch = fetchMock;

    setup(<SalesOrderDetailPage />, [
      SALES_PERMS.ORDERS_READ_ALL,
      SALES_PERMS.ORDERS_CONFIRM,
    ]);

    expect(
      await screen.findByRole("button", { name: "Confirm order" })
    ).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Confirm order" }));
    const confirmDialog = screen.getByRole("dialog", { name: "Confirm sales order" });
    fireEvent.click(within(confirmDialog).getByRole("button", { name: "Confirm order" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("Order version conflict.");
    expect(screen.getByRole("button", { name: "Reload" })).toBeInTheDocument();
  });

  it("clears unsaved stale draft order notes when Reload is clicked after a 409 conflict", async () => {
    let getCalls = 0;
    const fetchMock = jest.fn<Promise<Response>, [RequestInfo | URL, RequestInit?]>(
      async (input, init) => {
        const url = String(input);
        const method = init?.method ?? "GET";
        if (url.endsWith("/sales/orders/ord-1") && method === "GET") {
          getCalls += 1;
          return json({
            ...draftOrder,
            version: getCalls === 1 ? 1 : 2,
            notes: getCalls === 1 ? "Initial order" : "Server updated order v2",
          });
        }
        if (url.endsWith("/sales/orders/ord-1") && method === "PATCH") {
          return json(
            { error: { code: "conflict", message: "Order version conflict." } },
            409
          );
        }
        throw new Error(`Unexpected request ${method} ${url}`);
      }
    );
    globalThis.fetch = fetchMock;

    setup(<SalesOrderDetailPage />, [
      SALES_PERMS.ORDERS_READ_ALL,
      SALES_PERMS.ORDERS_UPDATE,
    ]);

    const notesInput = (await screen.findByLabelText("Notes")) as HTMLTextAreaElement;
    expect(notesInput.value).toBe("Initial order");

    fireEvent.change(notesInput, { target: { value: "Stale order tab edit" } });
    fireEvent.click(screen.getByRole("button", { name: "Save details" }));
    const reloadBtn = await screen.findByRole("button", { name: "Reload" });
    fireEvent.click(reloadBtn);

    await waitFor(() => expect(notesInput.value).toBe("Server updated order v2"));
  });

  it("suppresses synchronous rapid double-clicks on Confirm order and Handoff for invoicing", async () => {
    let confirmCalls = 0;
    let resolveConfirm!: (res: Response) => void;
    let handoffCalls = 0;
    let resolveHandoff!: (res: Response) => void;

    const fetchMock = jest.fn<Promise<Response>, [RequestInfo | URL, RequestInit?]>(
      async (input) => {
        const url = String(input);
        if (url.endsWith("/sales/orders/ord-1")) {
          return json({
            ...draftOrder,
            status: confirmCalls > 0 ? "confirmed" : "draft",
            invoicing_status: handoffCalls > 0 ? "handed_off" : "not_ready",
          });
        }
        if (url.endsWith("/sales/orders/ord-1/confirm")) {
          confirmCalls += 1;
          return new Promise<Response>((resolve) => {
            resolveConfirm = resolve;
          });
        }
        if (url.endsWith("/sales/orders/ord-1/handoff-invoice")) {
          handoffCalls += 1;
          return new Promise<Response>((resolve) => {
            resolveHandoff = resolve;
          });
        }
        throw new Error(`Unexpected request ${url}`);
      }
    );
    globalThis.fetch = fetchMock;

    setup(<SalesOrderDetailPage />, [
      SALES_PERMS.ORDERS_READ_ALL,
      SALES_PERMS.ORDERS_CONFIRM,
      SALES_PERMS.ORDERS_HANDOFF_INVOICE,
    ]);

    fireEvent.click(await screen.findByRole("button", { name: "Confirm order" }));
    const confirmDialog = screen.getByRole("dialog", { name: "Confirm sales order" });
    const confirmBtn = within(confirmDialog).getByRole("button", { name: "Confirm order" });
    act(() => {
      confirmBtn.click();
      confirmBtn.click();
    });
    await waitFor(() => expect(confirmCalls).toBe(1));

    await act(async () => {
      resolveConfirm(
        json({
          ...draftOrder,
          status: "confirmed",
          invoicing_status: "ready_for_invoicing",
          fulfillment_status: "ready_for_reservation",
          version: 2,
        })
      );
    });

    const handoffBtn = await screen.findByRole("button", { name: "Handoff for invoicing" });
    act(() => {
      handoffBtn.click();
      handoffBtn.click();
    });
    await waitFor(() => expect(handoffCalls).toBe(1));

    await act(async () => {
      resolveHandoff(
        json({
          id: "ord-1",
          order_number: "ORD-2026-0001",
          account_id: "acc-1",
          deal_id: "d1",
          quotation_id: "q1",
          status: "confirmed",
          invoicing_status: "handed_off",
          invoicing_handoff_at: "2026-12-13T12:00:00Z",
          currency: "USD",
          subtotal_amount: "1200.00",
          discount_total: "0.00",
          grand_total: "1200.00",
          lines: [sampleLine],
        })
      );
    });
    expect(await screen.findByText("Finance invoicing handoff snapshot")).toBeInTheDocument();
  });
});
