import { randomUUID } from "node:crypto";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import type { ReactElement } from "react";

import QuotationDetailPage from "@/app/(dashboard)/sales/quotations/[id]/page";
import NewQuotationPage from "@/app/(dashboard)/sales/quotations/new/page";
import QuotationsPage from "@/app/(dashboard)/sales/quotations/page";
import { SALES_PERMS } from "@/components/sales/sales-helpers";
import { useAuth } from "@/hooks/use-auth";

jest.mock("@/hooks/use-auth");
const push = jest.fn();
let mockSearchParams = new URLSearchParams();
jest.mock("next/navigation", () => ({
  useRouter: () => ({ push, replace: jest.fn() }),
  useParams: () => ({ id: "q1" }),
  useSearchParams: () => mockSearchParams,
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
  id: "ql-1",
  quotation_version_id: "qv-1",
  product_id: "prod-1",
  price_book_entry_id: null,
  line_number: 1,
  sku_snapshot: "CRM-PRO",
  name_snapshot: "CRM Pro Seat",
  description_snapshot: "Annual plan",
  unit_of_measure: "seat",
  quantity: "2.0000",
  unit_price: "500.0000",
  discount_pct: "0.00",
  line_total: "1000.00",
  currency: "USD",
};

const draftQuotation = {
  id: "q1",
  quote_number: "QUO-2026-0001",
  deal_id: "d1",
  account_id: "acc-1",
  contact_id: null,
  owner_membership_id: "m1",
  price_book_id: null,
  status: "draft",
  current_version_number: 1,
  currency: "USD",
  valid_until: "2026-12-31",
  subtotal_amount: "1000.00",
  discount_total: "0.00",
  grand_total: "1000.00",
  sent_at: null,
  accepted_at: null,
  rejected_at: null,
  rejection_reason: null,
  notes: "Initial draft",
  version: 2,
  created_at: "2026-12-13T00:00:00Z",
  updated_at: "2026-12-13T00:00:00Z",
  versions: [
    {
      id: "qv-1",
      version_number: 1,
      status: "draft",
      currency: "USD",
      subtotal_amount: "1000.00",
      discount_total: "0.00",
      grand_total: "1000.00",
      terms_text: "Net 30",
      issued_at: null,
      created_at: "2026-12-13T00:00:00Z",
      updated_at: "2026-12-13T00:00:00Z",
    },
  ],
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

describe("Quotations pages (list, create, detail, lifecycle, convert)", () => {
  beforeEach(() => {
    Object.defineProperty(globalThis.crypto, "randomUUID", {
      configurable: true,
      value: randomUUID,
    });
    mockSearchParams = new URLSearchParams();
  });

  afterEach(() => {
    globalThis.fetch = originalFetch;
    jest.restoreAllMocks();
    push.mockClear();
  });

  it("renders per-currency totals on Quotations list without summing across currencies and gates New/Reassign buttons", async () => {
    const fetchMock = jest.fn<Promise<Response>, [RequestInfo | URL, RequestInit?]>(
      async (input) => {
        const url = String(input);
        if (url.includes("/sales/quotations?")) {
          return json({
            items: [
              { ...draftQuotation, id: "q1", quote_number: "QUO-USD", currency: "USD", grand_total: "1000.00" },
              { ...draftQuotation, id: "q2", quote_number: "QUO-EUR", currency: "EUR", grand_total: "500.00" },
            ],
            meta: { total: 2, limit: 25, offset: 0 },
          });
        }
        throw new Error(`Unexpected request ${url}`);
      }
    );
    globalThis.fetch = fetchMock;

    setup(<QuotationsPage />, [SALES_PERMS.QUOTATIONS_READ]);
    expect(await screen.findByText("QUO-USD")).toBeInTheDocument();
    const summary = screen.getByRole("region", {
      name: "Visible quotation totals by currency",
    });
    expect(within(summary).getByText("USD 1,000.00")).toBeInTheDocument();
    expect(within(summary).getByText("EUR 500.00")).toBeInTheDocument();
    expect(within(summary).queryByText("1,500.00")).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "New quotation" })).not.toBeInTheDocument();
  });

  it("prefills New Quotation from ?dealId&accountId and reuses UUID Idempotency-Key across retry", async () => {
    mockSearchParams = new URLSearchParams({ dealId: "d1", accountId: "acc-1" });
    const keys: (string | null)[] = [];

    const fetchMock = jest.fn<Promise<Response>, [RequestInfo | URL, RequestInit?]>(
      async (input, init) => {
        const url = String(input);
        if (url.endsWith("/sales/quotations") && init?.method === "POST") {
          keys.push(new Headers(init.headers).get("Idempotency-Key"));
          return keys.length === 1
            ? json({ error: { message: "Temporary conflict, retry." } }, 409)
            : json(draftQuotation, 201);
        }
        throw new Error(`Unexpected request ${url}`);
      }
    );
    globalThis.fetch = fetchMock;

    setup(<NewQuotationPage />, [SALES_PERMS.QUOTATIONS_CREATE, SALES_PERMS.QUOTATIONS_READ]);

    expect(screen.getByLabelText("Company")).toHaveValue("acc-1");
    expect(screen.getByLabelText("Linked deal (optional)")).toHaveValue("d1");
    expect(
      screen.getByLabelText(/Copy active line items from linked deal/)
    ).toBeChecked();

    fireEvent.click(screen.getByRole("button", { name: "Create quotation" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Temporary conflict, retry.");

    fireEvent.click(screen.getByRole("button", { name: "Create quotation" }));
    await waitFor(() => expect(push).toHaveBeenCalledWith("/sales/quotations/q1"));

    expect(keys).toHaveLength(2);
    expect(keys[0]).toMatch(/^[0-9a-f-]{36}$/i);
    expect(keys[0]).toBe(keys[1]);
  });

  it("enforces Rep vs Manager action gating and locks accepted quotations completely", async () => {
    let currentState = { ...draftQuotation };

    const fetchMock = jest.fn<Promise<Response>, [RequestInfo | URL, RequestInit?]>(
      async (input, init) => {
        const url = String(input);
        if (url.endsWith("/sales/quotations/q1") && (!init?.method || init.method === "GET")) {
          return json(currentState);
        }
        if (url.endsWith("/sales/quotations/q1/send")) {
          currentState = { ...currentState, status: "sent", version: 3 };
          return json(currentState);
        }
        if (url.endsWith("/sales/quotations/q1/accept")) {
          expect(new Headers(init?.headers).get("Idempotency-Key")).toMatch(
            /^[0-9a-f-]{36}$/i
          );
          currentState = { ...currentState, status: "accepted", version: 4 };
          return json(currentState);
        }
        if (url.endsWith("/sales/quotations/q1/convert-to-order")) {
          expect(new Headers(init?.headers).get("Idempotency-Key")).toMatch(
            /^[0-9a-f-]{36}$/i
          );
          return json({ id: "ord-1", order_number: "ORD-2026-0001" }, 201);
        }
        throw new Error(`Unexpected request ${url}`);
      }
    );
    globalThis.fetch = fetchMock;

    // 1. Sales Rep sends draft quotation; sees no Accept/Reject/Cancel/Convert buttons
    const repView = setup(<QuotationDetailPage />, [
      SALES_PERMS.QUOTATIONS_READ,
      SALES_PERMS.QUOTATIONS_UPDATE,
      SALES_PERMS.QUOTATIONS_SEND,
    ]);
    expect(
      await screen.findByRole("heading", { name: "QUO-2026-0001" })
    ).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Add line" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Cancel quotation" })).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Send quotation" }));
    await waitFor(() =>
      expect(screen.getByText(/is sent; header and line edits are locked/)).toBeInTheDocument()
    );
    expect(screen.queryByRole("button", { name: "Add line" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Accept" })).not.toBeInTheDocument();
    repView.unmount();

    // 2. Manager accepts sent quotation, confirms immutable UI, and converts to order
    setup(<QuotationDetailPage />, [
      SALES_PERMS.QUOTATIONS_READ_ALL,
      SALES_PERMS.QUOTATIONS_UPDATE,
      SALES_PERMS.QUOTATIONS_ACCEPT,
      SALES_PERMS.QUOTATIONS_REJECT,
      SALES_PERMS.ORDERS_CREATE,
    ]);
    expect(await screen.findByRole("button", { name: "Accept" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Accept" }));

    await waitFor(() =>
      expect(
        screen.getByText(/is accepted and immutable/)
      ).toBeInTheDocument()
    );
    expect(screen.queryByRole("button", { name: "Add line" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Save details" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Create revision" })).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Convert to Sales Order" }));
    const convertDialog = screen.getByRole("dialog", {
      name: "Convert quotation to Sales Order",
    });
    fireEvent.click(
      within(convertDialog).getByRole("button", { name: "Convert to Sales Order" })
    );
    await waitFor(() => expect(push).toHaveBeenCalledWith("/sales/orders/ord-1"));
  });

  it("requires 3+ characters to reject a sent quotation and surfaces 409 Reload conflicts", async () => {
    const fetchMock = jest.fn<Promise<Response>, [RequestInfo | URL, RequestInit?]>(
      async (input, init) => {
        const url = String(input);
        if (url.endsWith("/sales/quotations/q1") && (!init?.method || init.method === "GET")) {
          return json({ ...draftQuotation, status: "sent" });
        }
        if (url.endsWith("/sales/quotations/q1/reject")) {
          return json({ error: { code: "conflict", message: "Stale quotation version." } }, 409);
        }
        throw new Error(`Unexpected request ${url}`);
      }
    );
    globalThis.fetch = fetchMock;

    setup(<QuotationDetailPage />, [
      SALES_PERMS.QUOTATIONS_READ_ALL,
      SALES_PERMS.QUOTATIONS_REJECT,
    ]);

    expect(await screen.findByRole("button", { name: "Reject" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Reject" }));
    const rejectDialog = screen.getByRole("dialog", { name: "Reject quotation" });
    const confirmBtn = within(rejectDialog).getByRole("button", { name: "Confirm reject" });
    expect(confirmBtn).toBeDisabled();

    fireEvent.change(within(rejectDialog).getByLabelText("Rejection reason"), {
      target: { value: "Budget postponed" },
    });
    expect(confirmBtn).toBeEnabled();
    fireEvent.click(confirmBtn);

    expect(await screen.findByRole("alert")).toHaveTextContent("Stale quotation version.");
    expect(screen.getByRole("button", { name: "Reload" })).toBeInTheDocument();
  });

  it("clears unsaved stale draft edits when Reload is clicked after a 409 conflict", async () => {
    let getCalls = 0;
    const fetchMock = jest.fn<Promise<Response>, [RequestInfo | URL, RequestInit?]>(
      async (input, init) => {
        const url = String(input);
        const method = init?.method ?? "GET";
        if (url.endsWith("/sales/quotations/q1") && method === "GET") {
          getCalls += 1;
          return json({
            ...draftQuotation,
            version: getCalls === 1 ? 2 : 3,
            notes: getCalls === 1 ? "Initial draft" : "Tab 1 updated v2",
          });
        }
        if (url.endsWith("/sales/quotations/q1") && method === "PATCH") {
          return json(
            { error: { code: "conflict", message: "Stale quotation version." } },
            409
          );
        }
        throw new Error(`Unexpected request ${method} ${url}`);
      }
    );
    globalThis.fetch = fetchMock;

    setup(<QuotationDetailPage />, [
      SALES_PERMS.QUOTATIONS_READ_ALL,
      SALES_PERMS.QUOTATIONS_UPDATE,
    ]);

    const notesInput = (await screen.findByLabelText("Internal notes")) as HTMLTextAreaElement;
    expect(notesInput.value).toBe("Initial draft");

    fireEvent.change(notesInput, { target: { value: "Stale tab edit" } });
    expect(notesInput.value).toBe("Stale tab edit");

    fireEvent.click(screen.getByRole("button", { name: "Save details" }));
    const reloadBtn = await screen.findByRole("button", { name: "Reload" });
    fireEvent.click(reloadBtn);

    await waitFor(() => expect(notesInput.value).toBe("Tab 1 updated v2"));
  });

  it("suppresses synchronous rapid double-clicks on Accept and Convert while keeping Idempotency-Key across failure retries", async () => {
    let acceptCalls = 0;
    let resolveAccept!: (res: Response) => void;
    let convertCalls = 0;
    let failFirstConvert = true;
    const convertKeys: string[] = [];

    const fetchMock = jest.fn<Promise<Response>, [RequestInfo | URL, RequestInit?]>(
      async (input, init) => {
        const url = String(input);
        if (url.endsWith("/sales/quotations/q1") && (!init?.method || init.method === "GET")) {
          return json({
            ...draftQuotation,
            status: acceptCalls > 0 ? "accepted" : "sent",
          });
        }
        if (url.endsWith("/sales/quotations/q1/accept")) {
          acceptCalls += 1;
          return new Promise<Response>((resolve) => {
            resolveAccept = resolve;
          });
        }
        if (url.endsWith("/sales/quotations/q1/convert-to-order")) {
          convertCalls += 1;
          const headers = new Headers(init?.headers);
          convertKeys.push(headers.get("Idempotency-Key") ?? "");
          if (failFirstConvert) {
            failFirstConvert = false;
            return json({ error: { code: "conflict", message: "Retry transient conflict." } }, 409);
          }
          return json({ id: "ord-1", order_number: "ORD-2026-0001" }, 201);
        }
        throw new Error(`Unexpected request ${url}`);
      }
    );
    globalThis.fetch = fetchMock;

    setup(<QuotationDetailPage />, [
      SALES_PERMS.QUOTATIONS_READ_ALL,
      SALES_PERMS.QUOTATIONS_ACCEPT,
      SALES_PERMS.ORDERS_CREATE,
    ]);

    const acceptBtn = await screen.findByRole("button", { name: "Accept" });
    act(() => {
      acceptBtn.click();
      acceptBtn.click();
    });

    await waitFor(() => expect(acceptCalls).toBe(1));
    await act(async () => {
      resolveAccept(json({ ...draftQuotation, status: "accepted", version: 3 }));
    });

    const openConvertBtn = await screen.findByRole("button", { name: "Convert to Sales Order" });
    fireEvent.click(openConvertBtn);
    const convertDialog = screen.getByRole("dialog", { name: "Convert quotation to Sales Order" });
    const submitConvert = within(convertDialog).getByRole("button", { name: "Convert to Sales Order" });

    act(() => {
      submitConvert.click();
      submitConvert.click();
    });
    await waitFor(() => expect(convertCalls).toBe(1));
    await screen.findAllByRole("alert");

    // Explicit retry after error must reuse the exact same Idempotency-Key
    fireEvent.click(submitConvert);
    await waitFor(() => expect(convertCalls).toBe(2));
    expect(convertKeys[0]).not.toBe("");
    expect(convertKeys[1]).toBe(convertKeys[0]);
  });
});
