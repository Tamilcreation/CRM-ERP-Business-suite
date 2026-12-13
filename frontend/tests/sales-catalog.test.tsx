import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import type { ReactElement } from "react";

import PriceBookDetailPage from "@/app/(dashboard)/sales/price-books/[id]/page";
import PriceBooksPage from "@/app/(dashboard)/sales/price-books/page";
import ProductsPage from "@/app/(dashboard)/sales/products/page";
import { SALES_PERMS } from "@/components/sales/sales-helpers";
import { useAuth } from "@/hooks/use-auth";

jest.mock("@/hooks/use-auth");
const push = jest.fn();
jest.mock("next/navigation", () => ({
  useRouter: () => ({ push, replace: jest.fn() }),
  useParams: () => ({ id: "pb-1" }),
}));

const originalFetch = globalThis.fetch;

function json(body: unknown, status = 200): Response {
  return {
    ok: status < 400,
    status,
    json: async () => body,
  } as Response;
}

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

const sampleProduct = {
  id: "prod-1",
  sku: "CRM-PRO",
  name: "CRM Pro Seat",
  description: "Annual user subscription",
  product_type: "service",
  unit_of_measure: "seat",
  default_unit_price: "1200.0000",
  currency: "USD",
  is_active: true,
  created_at: "2026-12-13T00:00:00Z",
  updated_at: "2026-12-13T00:00:00Z",
};

const sampleBook = {
  id: "pb-1",
  name: "Enterprise USD Book",
  code: "ENT_USD",
  account_id: null,
  currency: "USD",
  is_default: true,
  is_active: true,
  valid_from: null,
  valid_to: null,
  version: 2,
  created_at: "2026-12-13T00:00:00Z",
  updated_at: "2026-12-13T00:00:00Z",
  entries: [
    {
      id: "entry-1",
      price_book_id: "pb-1",
      product_id: "prod-1",
      product_sku: "CRM-PRO",
      product_name: "CRM Pro Seat",
      min_quantity: "10.0000",
      unit_price: "950.0000",
      max_discount_pct: "15.00",
      is_active: true,
      created_at: "2026-12-13T00:00:00Z",
      updated_at: "2026-12-13T00:00:00Z",
    },
  ],
};

describe("Sales catalog screens (Products & Price Books)", () => {
  afterEach(() => {
    globalThis.fetch = originalFetch;
    jest.restoreAllMocks();
    push.mockClear();
  });

  it("lets a Manager create and delete a product while hiding management controls for Read-Only", async () => {
    const fetchMock = jest.fn<Promise<Response>, [RequestInfo | URL, RequestInit?]>(
      async (input, init) => {
        const url = String(input);
        if (url.includes("/sales/products") && (!init?.method || init.method === "GET")) {
          return json({ items: [sampleProduct], meta: { total: 1, limit: 25, offset: 0 } });
        }
        if (url.endsWith("/sales/products") && init?.method === "POST") {
          return json({ ...sampleProduct, id: "prod-2", sku: "IMP-01" }, 201);
        }
        if (url.endsWith("/sales/products/prod-1") && init?.method === "DELETE") {
          return { ok: true, status: 204, json: async () => null } as Response;
        }
        throw new Error(`Unexpected request ${url}`);
      }
    );
    globalThis.fetch = fetchMock;

    // Read-Only user sees table but no New/Edit/Delete buttons
    const view = setup(<ProductsPage />, [SALES_PERMS.PRODUCTS_READ]);
    expect(await screen.findByText("CRM Pro Seat")).toBeInTheDocument();
    expect(screen.getByText("USD 1,200.0000")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "New product" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Delete CRM Pro Seat/ })).not.toBeInTheDocument();
    view.unmount();

    // Manager can create and delete via ConfirmDialog
    setup(<ProductsPage />, [SALES_PERMS.PRODUCTS_READ, SALES_PERMS.PRODUCTS_MANAGE]);
    await screen.findByText("CRM Pro Seat");

    fireEvent.click(screen.getByRole("button", { name: "New product" }));
    const dialog = screen.getByRole("dialog", { name: "New product" });
    fireEvent.change(within(dialog).getByLabelText("SKU"), { target: { value: "IMP-01" } });
    fireEvent.change(within(dialog).getByLabelText("Product name"), {
      target: { value: "Implementation" },
    });
    fireEvent.change(within(dialog).getByLabelText("Default unit price"), {
      target: { value: "500.0000" },
    });
    fireEvent.click(within(dialog).getByRole("button", { name: "Create product" }));

    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());

    fireEvent.click(screen.getByRole("button", { name: "Delete CRM Pro Seat" }));
    const confirm = screen.getByRole("dialog", { name: "Delete product" });
    fireEvent.click(within(confirm).getByRole("button", { name: "Delete product" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  });

  it("enforces default price book invariants and exposes Reload on 409 conflict", async () => {
    const fetchMock = jest.fn<Promise<Response>, [RequestInfo | URL, RequestInit?]>(
      async (input, init) => {
        const url = String(input);
        if (url.includes("/sales/price-books?") && (!init?.method || init.method === "GET")) {
          return json({ items: [sampleBook], meta: { total: 1, limit: 25, offset: 0 } });
        }
        if (url.endsWith("/sales/price-books/pb-1") && init?.method === "PATCH") {
          return json(
            { error: { code: "conflict", message: "Price book was modified concurrently." } },
            409
          );
        }
        throw new Error(`Unexpected request ${url}`);
      }
    );
    globalThis.fetch = fetchMock;

    setup(<PriceBooksPage />, [SALES_PERMS.PRICE_BOOKS_READ, SALES_PERMS.PRICE_BOOKS_MANAGE]);
    expect(await screen.findByRole("link", { name: "Enterprise USD Book" })).toBeInTheDocument();

    // Verify default toggle disables valid_from and valid_to on create modal
    fireEvent.click(screen.getByRole("button", { name: "New price book" }));
    const createDialog = screen.getByRole("dialog", { name: "New price book" });
    fireEvent.click(within(createDialog).getByLabelText("Tenant default for this currency"));
    expect(within(createDialog).getByLabelText("Valid from")).toBeDisabled();
    expect(within(createDialog).getByLabelText("Valid to")).toBeDisabled();
    fireEvent.click(within(createDialog).getByRole("button", { name: "Cancel" }));

    // Trigger 409 conflict on edit and check Reload button
    fireEvent.click(screen.getByRole("button", { name: "Edit Enterprise USD Book" }));
    const editDialog = screen.getByRole("dialog", { name: "Edit price book" });
    fireEvent.click(within(editDialog).getByRole("button", { name: "Save price book" }));
    expect(await within(editDialog).findByRole("alert")).toHaveTextContent(
      "Price book was modified concurrently."
    );
    expect(within(editDialog).getByRole("button", { name: "Reload" })).toBeInTheDocument();
  });

  it("renders quantity tiers in book currency and adds a tier on PriceBookDetailPage", async () => {
    const fetchMock = jest.fn<Promise<Response>, [RequestInfo | URL, RequestInit?]>(
      async (input, init) => {
        const url = String(input);
        if (url.endsWith("/sales/price-books/pb-1")) {
          return json(sampleBook);
        }
        if (url.includes("/sales/products?")) {
          return json({ items: [sampleProduct], meta: { total: 1, limit: 100, offset: 0 } });
        }
        if (url.endsWith("/sales/price-books/pb-1/entries") && init?.method === "POST") {
          return json(
            {
              ...sampleBook.entries[0],
              id: "entry-2",
              min_quantity: "50.0000",
              unit_price: "800.0000",
            },
            201
          );
        }
        throw new Error(`Unexpected request ${url}`);
      }
    );
    globalThis.fetch = fetchMock;

    setup(<PriceBookDetailPage />, [
      SALES_PERMS.PRICE_BOOKS_READ,
      SALES_PERMS.PRICE_BOOKS_MANAGE,
      SALES_PERMS.PRODUCTS_READ,
    ]);

    expect(await screen.findByText("All pricing tiers inside this book use USD.")).toBeInTheDocument();
    expect(screen.getByText("USD 950.0000")).toBeInTheDocument();
    expect(screen.getByText("15.00%")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Add quantity tier" }));
    const tierDialog = screen.getByRole("dialog", { name: "Add quantity tier" });
    await within(tierDialog).findByRole("option", { name: /CRM Pro Seat/ });
    fireEvent.change(within(tierDialog).getByLabelText("Product"), {
      target: { value: "prod-1" },
    });
    fireEvent.change(within(tierDialog).getByLabelText("Minimum quantity"), {
      target: { value: "50.0000" },
    });
    fireEvent.change(within(tierDialog).getByLabelText("Unit price (USD)"), {
      target: { value: "800.0000" },
    });
    fireEvent.click(within(tierDialog).getByRole("button", { name: "Add tier" }));

    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    const postCall = fetchMock.mock.calls.find(([, init]) => init?.method === "POST");
    expect(JSON.parse(String(postCall?.[1]?.body))).toEqual({
      product_id: "prod-1",
      min_quantity: "50.0000",
      unit_price: "800.0000",
      max_discount_pct: null,
      is_active: true,
    });
  });
});
