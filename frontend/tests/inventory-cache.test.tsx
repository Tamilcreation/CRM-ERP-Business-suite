import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";

import { useAuth } from "@/hooks/use-auth";
import { inventoryQueryKeys, useStockBalances } from "@/hooks/use-inventory";

const originalFetch = globalThis.fetch;

function json(body: unknown, status = 200): Response {
  return {
    ok: status < 400,
    status,
    json: async () => body,
  } as Response;
}

function StockCacheProbe() {
  const { context, switchOrganization } = useAuth();
  const activeOrgId = context?.active_organization?.id ?? "none";
  const stockQuery = useStockBalances();

  return (
    <div>
      <span data-testid="active-org">{activeOrgId}</span>
      <ul data-testid="stock-skus">
        {(stockQuery.data?.items ?? []).map((item) => (
          <li key={item.id}>{item.sku}</li>
        ))}
      </ul>
      <button
        type="button"
        onClick={() => void switchOrganization("org-b")}
      >
        Switch to Org B
      </button>
    </div>
  );
}

describe("Inventory cache tenant isolation on organization switch", () => {
  afterEach(() => {
    globalThis.fetch = originalFetch;
    jest.restoreAllMocks();
  });

  it("scopes inventoryQueryKeys per tenant and clears prior org stock on switch", async () => {
    expect(inventoryQueryKeys.stock("org-a", {})).toEqual([
      "inventory",
      "org-a",
      "stock",
      {},
    ]);
    expect(inventoryQueryKeys.stock("org-b", {})).toEqual([
      "inventory",
      "org-b",
      "stock",
      {},
    ]);

    let currentOrg: "org-a" | "org-b" = "org-a";

    globalThis.fetch = jest.fn(async (input, init) => {
      const url = String(input);
      if (url.endsWith("/auth/me")) {
        return json({
          user: {
            id: "u1",
            email: "admin@acme.test",
            status: "active",
            is_email_verified: true,
            last_login_at: null,
            created_at: "2026-12-14T00:00:00Z",
            profile: null,
          },
          session_id: "sess-1",
          active_organization: {
            id: currentOrg,
            name: currentOrg === "org-a" ? "Org A" : "Org B",
            slug: currentOrg,
            status: "active",
            industry: null,
            membership_id: `m-${currentOrg}`,
            membership_status: "active",
            is_default: currentOrg === "org-a",
          },
          organizations: [
            {
              id: "org-a",
              name: "Org A",
              slug: "org-a",
              status: "active",
              industry: null,
              membership_id: "m-org-a",
              membership_status: "active",
              is_default: true,
            },
            {
              id: "org-b",
              name: "Org B",
              slug: "org-b",
              status: "active",
              industry: null,
              membership_id: "m-org-b",
              membership_status: "active",
              is_default: false,
            },
          ],
          permissions: ["inventory:stock:read"],
        });
      }
      if (url.endsWith("/auth/switch-organization") && init?.method === "POST") {
        currentOrg = "org-b";
        return json({ active_organization: { id: "org-b" } });
      }
      if (url.includes("/inventory/stock")) {
        return json({
          items: [
            {
              id: `bal-${currentOrg}`,
              warehouse_id: `wh-${currentOrg}`,
              warehouse_code: "MAIN",
              warehouse_name: "Main Warehouse",
              product_id: `prod-${currentOrg}`,
              sku: currentOrg === "org-a" ? "ORG-A-SKU" : "ORG-B-SKU",
              product_name:
                currentOrg === "org-a" ? "Org A Widget" : "Org B Gadget",
              unit_of_measure: "unit",
              on_hand_qty: "5.0000",
              reserved_qty: "0.0000",
              available_qty: "5.0000",
              reorder_point: null,
              is_low_stock: false,
              last_movement_at: null,
              version: 1,
              updated_at: "2026-12-14T00:00:00Z",
            },
          ],
          meta: { total: 1, limit: 20, offset: 0 },
        });
      }
      throw new Error(`Unexpected request ${url}`);
    }) as typeof fetch;

    const client = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    });

    render(
      <QueryClientProvider client={client}>
        <StockCacheProbe />
      </QueryClientProvider>
    );

    expect(await screen.findByText("ORG-A-SKU")).toBeInTheDocument();
    expect(
      client.getQueryData(inventoryQueryKeys.stock("org-a", {}))
    ).toBeDefined();

    fireEvent.click(screen.getByRole("button", { name: "Switch to Org B" }));

    await waitFor(() =>
      expect(screen.getByTestId("active-org")).toHaveTextContent("org-b")
    );
    expect(await screen.findByText("ORG-B-SKU")).toBeInTheDocument();
    expect(screen.queryByText("ORG-A-SKU")).not.toBeInTheDocument();
    expect(
      client.getQueryData(inventoryQueryKeys.stock("org-a", {}))
    ).toBeUndefined();
  });
});
