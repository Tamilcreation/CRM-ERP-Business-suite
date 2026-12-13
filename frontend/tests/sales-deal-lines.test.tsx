import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import type { ReactElement } from "react";

import DealPage from "@/app/(dashboard)/crm/deals/[id]/page";
import { SALES_PERMS } from "@/components/sales/sales-helpers";
import { useAuth } from "@/hooks/use-auth";

jest.mock("@/hooks/use-auth");
jest.mock("next/navigation", () => ({
  useRouter: () => ({ push: jest.fn(), replace: jest.fn() }),
  useParams: () => ({ id: "d1" }),
}));

const originalFetch = globalThis.fetch;

function json(body: unknown, status = 200): Response {
  return {
    ok: status < 400,
    status,
    json: async () => body,
  } as Response;
}

const baseDeal = {
  id: "d1",
  title: "Platform rollout",
  version: 4,
  pipeline_id: "p1",
  stage_id: "s1",
  currency: "USD",
  amount: "1900.00",
  closed_at: null,
  win_loss_reason: null,
  account_id: "acc-1",
  primary_contact_id: null,
  owner_membership_id: "m1",
  expected_close_date: null,
};

const sampleLine = {
  id: "dl-1",
  deal_id: "d1",
  product_id: "prod-1",
  product_sku: "CRM-PRO",
  product_name: "CRM Pro Seat",
  price_book_entry_id: "entry-1",
  line_number: 1,
  description: "Annual seats",
  quantity: "2.0000",
  unit_price: "950.0000",
  discount_pct: "0.00",
  line_total: "1900.00",
  currency: "USD",
  created_at: "2026-12-13T00:00:00Z",
  updated_at: "2026-12-13T00:00:00Z",
};

function setup(page: ReactElement, permissions: string[]) {
  const permSet = new Set(permissions);
  jest.mocked(useAuth).mockReturnValue({
    context: {
      active_organization: { id: "org-1", name: "Acme" },
    },
    hasPermission: (code: string) => permSet.has(code),
  } as unknown as ReturnType<typeof useAuth>);
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(<QueryClientProvider client={client}>{page}</QueryClientProvider>);
}

describe("Deal line items integration on Deal detail", () => {
  afterEach(() => {
    globalThis.fetch = originalFetch;
    jest.restoreAllMocks();
  });

  it("locks manual deal amount/currency when lines exist, hides price override for Reps, and omits locked fields on deal PATCH", async () => {
    const fetchMock = jest.fn<Promise<Response>, [RequestInfo | URL, RequestInit?]>(
      async (input, init) => {
        const url = String(input);
        if (url.endsWith("/crm/deals/d1") && (!init?.method || init.method === "GET")) {
          return json(baseDeal);
        }
        if (url.endsWith("/crm/deals/d1") && init?.method === "PATCH") {
          return json({ ...baseDeal, version: 5 });
        }
        if (url.endsWith("/crm/deals/d1/lines") && (!init?.method || init.method === "GET")) {
          return json({
            deal_id: "d1",
            deal_version: 4,
            currency: "USD",
            deal_amount: "1900.00",
            items: [sampleLine],
          });
        }
        if (url.endsWith("/crm/deals/d1/lines") && init?.method === "POST") {
          return json({
            line: sampleLine,
            deal_id: "d1",
            deal_version: 5,
            currency: "USD",
            deal_amount: "2850.00",
          });
        }
        if (url.includes("/crm/pipelines?")) {
          return json([
            {
              id: "p1",
              name: "Sales",
              is_active: true,
              stages: [{ id: "s1", name: "Discovery", is_closed: false, is_won: false }],
            },
          ]);
        }
        if (url.includes("/crm/tags")) return json([]);
        if (url.includes("/sales/products?")) {
          return json({
            items: [
              {
                id: "prod-1",
                sku: "CRM-PRO",
                name: "CRM Pro Seat",
                currency: "USD",
                default_unit_price: "1200.0000",
              },
            ],
            meta: { total: 1, limit: 100, offset: 0 },
          });
        }
        if (url.includes("/sales/price-books?")) {
          return json({ items: [], meta: { total: 0, limit: 100, offset: 0 } });
        }
        if (url.includes("/sales/pricing/resolve?")) {
          return json({
            product_id: "prod-1",
            sku: "CRM-PRO",
            name: "CRM Pro Seat",
            description: null,
            unit_of_measure: "seat",
            product_type: "service",
            price_book_id: "pb-1",
            price_book_entry_id: "entry-1",
            source: "default_book",
            currency: "USD",
            unit_price: "950.0000",
            max_discount_pct: "10.00",
          });
        }
        throw new Error(`Unexpected request ${url}`);
      }
    );
    globalThis.fetch = fetchMock;

    // Sales Rep permissions: has crm:deals:update + sales:products:read + sales:price_books:read + sales:quotations:create, NO override_price
    setup(<DealPage />, [
      "crm:deals:read",
      "crm:deals:update",
      SALES_PERMS.PRODUCTS_READ,
      SALES_PERMS.PRICE_BOOKS_READ,
      SALES_PERMS.QUOTATIONS_CREATE,
    ]);

    expect(
      await screen.findByText(/Manual deal amount and currency edits are locked/)
    ).toBeInTheDocument();
    expect(screen.getByText("Synced deal total: USD 1,900.00")).toBeInTheDocument();
    expect(screen.getByLabelText("Amount")).toBeDisabled();
    expect(screen.getByLabelText("Currency")).toBeDisabled();

    // Save deal PATCH omits amount and currency while locked
    fireEvent.change(screen.getByLabelText("Deal title"), {
      target: { value: "Platform rollout Q1" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Save deal" }));
    await waitFor(() => {
      const patchCall = fetchMock.mock.calls.find(
        ([url, init]) => String(url).endsWith("/crm/deals/d1") && init?.method === "PATCH"
      );
      expect(patchCall).toBeDefined();
      const body = JSON.parse(String(patchCall?.[1]?.body));
      expect(body.title).toBe("Platform rollout Q1");
      expect(body.amount).toBeUndefined();
      expect(body.currency).toBeUndefined();
    });

    // Create quotation shortcut carries dealId & accountId
    expect(screen.getByRole("link", { name: "Create quotation" })).toHaveAttribute(
      "href",
      "/sales/quotations/new?dealId=d1&accountId=acc-1"
    );

    // Add line modal resolves price & hides unit_price override input for Sales Rep
    fireEvent.click(screen.getByRole("button", { name: "Add line item" }));
    const dialog = screen.getByRole("dialog", { name: "Add deal line" });
    await within(dialog).findByRole("option", { name: /CRM Pro Seat/ });
    expect(within(dialog).queryByLabelText(/Override unit price/)).not.toBeInTheDocument();

    fireEvent.change(within(dialog).getByLabelText("Product"), {
      target: { value: "prod-1" },
    });
    expect(await within(dialog).findByText(/USD 950.0000/)).toBeInTheDocument();
    expect(within(dialog).getByText(/max 10.00%/)).toBeInTheDocument();

    fireEvent.click(within(dialog).getByRole("button", { name: "Add line" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  });

  it("shows Override unit price for Managers, surfaces 409 Reload on conflict, and sends deal_expected_version on DELETE", async () => {
    const fetchMock = jest.fn<Promise<Response>, [RequestInfo | URL, RequestInit?]>(
      async (input, init) => {
        const url = String(input);
        if (url.endsWith("/crm/deals/d1")) return json(baseDeal);
        if (url.endsWith("/crm/deals/d1/lines") && (!init?.method || init.method === "GET")) {
          return json({
            deal_id: "d1",
            deal_version: 4,
            currency: "USD",
            deal_amount: "1900.00",
            items: [sampleLine],
          });
        }
        if (url.includes("/crm/deals/d1/lines/dl-1") && init?.method === "PATCH") {
          return json({ error: { code: "conflict", message: "Deal version is stale." } }, 409);
        }
        if (url.includes("/crm/deals/d1/lines/dl-1") && init?.method === "DELETE") {
          return json({
            deal_id: "d1",
            deal_version: 5,
            currency: "USD",
            deal_amount: "0.00",
            items: [],
          });
        }
        if (url.includes("/crm/pipelines?")) return json([]);
        if (url.includes("/crm/tags")) return json([]);
        if (url.includes("/sales/products?")) {
          return json({
            items: [{ id: "prod-1", sku: "CRM-PRO", name: "CRM Pro Seat", currency: "USD" }],
            meta: { total: 1, limit: 100, offset: 0 },
          });
        }
        if (url.includes("/sales/price-books?")) return json({ items: [], meta: { total: 0 } });
        if (url.includes("/sales/pricing/resolve?")) {
          return json({
            product_id: "prod-1",
            sku: "CRM-PRO",
            name: "CRM Pro Seat",
            description: null,
            unit_of_measure: "seat",
            product_type: "service",
            price_book_id: null,
            price_book_entry_id: null,
            source: "product_default",
            currency: "USD",
            unit_price: "1200.0000",
            max_discount_pct: null,
          });
        }
        throw new Error(`Unexpected request ${url}`);
      }
    );
    globalThis.fetch = fetchMock;

    setup(<DealPage />, [
      "crm:deals:read",
      "crm:deals:update",
      SALES_PERMS.PRODUCTS_READ,
      SALES_PERMS.QUOTATIONS_OVERRIDE_PRICE,
    ]);

    expect(await screen.findByText("Synced deal total: USD 1,900.00")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Edit line 1" }));
    const editDialog = screen.getByRole("dialog", { name: "Edit deal line" });
    await within(editDialog).findByRole("option", { name: /CRM Pro Seat/ });
    const overrideInput = within(editDialog).getByLabelText("Override unit price (USD)");
    fireEvent.change(overrideInput, { target: { value: "888.0000" } });
    fireEvent.click(within(editDialog).getByRole("button", { name: "Save line" }));

    expect(await within(editDialog).findByRole("alert")).toHaveTextContent("Deal version is stale.");
    expect(within(editDialog).getByRole("button", { name: "Reload" })).toBeInTheDocument();
    fireEvent.click(within(editDialog).getByRole("button", { name: "Cancel" }));

    fireEvent.click(screen.getByRole("button", { name: "Remove line 1" }));
    const confirm = screen.getByRole("dialog", { name: "Remove deal line item" });
    fireEvent.click(within(confirm).getByRole("button", { name: "Remove line" }));

    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    const delCall = fetchMock.mock.calls.find(
      ([url, init]) => String(url).includes("/dl-1") && init?.method === "DELETE"
    );
    expect(String(delCall?.[0])).toContain("deal_expected_version=4");
  });
});
