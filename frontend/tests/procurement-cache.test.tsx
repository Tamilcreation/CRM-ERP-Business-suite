import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";

import { useAuth } from "@/hooks/use-auth";
import { procurementQueryKeys, useSuppliers } from "@/hooks/use-procurement";

const originalFetch = globalThis.fetch;

function json(body: unknown, status = 200): Response {
  return {
    ok: status < 400,
    status,
    json: async () => body,
    text: async () => JSON.stringify(body),
  } as Response;
}

function ProcurementCacheProbe() {
  const { context, switchOrganization } = useAuth();
  const activeOrgId = context?.active_organization?.id ?? "none";
  const suppliersQuery = useSuppliers();

  return (
    <div>
      <span data-testid="active-org">{activeOrgId}</span>
      <ul data-testid="supplier-codes">
        {(suppliersQuery.data?.items ?? []).map((item) => (
          <li key={item.id}>{item.code}</li>
        ))}
      </ul>
      <button type="button" onClick={() => void switchOrganization("org-b")}>
        Switch to Org B
      </button>
    </div>
  );
}

describe("Procurement 3B cache tenant isolation on organization switch", () => {
  afterEach(() => {
    globalThis.fetch = originalFetch;
    jest.restoreAllMocks();
  });

  it("scopes procurementQueryKeys per tenant and clears cached Org A records on org switch", async () => {
    expect(procurementQueryKeys.suppliers("org-a", {})).toEqual([
      "procurement",
      "org-a",
      "suppliers",
      {},
    ]);
    expect(procurementQueryKeys.orders("org-b", {})).toEqual([
      "procurement",
      "org-b",
      "orders",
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
            created_at: "2026-12-16T00:00:00Z",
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
          permissions: ["procurement:suppliers:read"],
        });
      }

      if (url.endsWith("/auth/switch-organization") && init?.method === "POST") {
        currentOrg = "org-b";
        return json({ active_organization: { id: "org-b" } });
      }

      if (url.includes("/procurement/suppliers")) {
        return json({
          items: [
            {
              id: currentOrg === "org-a" ? "sup-a" : "sup-b",
              code: currentOrg === "org-a" ? "SUP-ORGA" : "SUP-ORGB",
              name: currentOrg === "org-a" ? "Alpha Supply" : "Beta Supply",
              legal_name: null,
              email: null,
              phone: null,
              website: null,
              contact_name: null,
              contact_email: null,
              contact_phone: null,
              address: null,
              payment_terms_days: 30,
              payment_terms_label: null,
              currency: "USD",
              tax_id: null,
              tax_registration_type: null,
              country_code: null,
              state_code: null,
              notes: null,
              is_active: true,
              version: 1,
              created_at: "2026-12-16T00:00:00Z",
              updated_at: "2026-12-16T00:00:00Z",
            },
          ],
          meta: { total: 1, limit: 20, offset: 0 },
        });
      }

      throw new Error(`Unexpected fetch: ${url}`);
    }) as typeof fetch;

    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
    });

    render(
      <QueryClientProvider client={queryClient}>
        <ProcurementCacheProbe />
      </QueryClientProvider>
    );

    await waitFor(() =>
      expect(screen.getByTestId("active-org")).toHaveTextContent("org-a")
    );
    await waitFor(() =>
      expect(screen.getByTestId("supplier-codes")).toHaveTextContent("SUP-ORGA")
    );

    fireEvent.click(screen.getByRole("button", { name: "Switch to Org B" }));

    await waitFor(() =>
      expect(screen.getByTestId("active-org")).toHaveTextContent("org-b")
    );
    await waitFor(() =>
      expect(screen.getByTestId("supplier-codes")).toHaveTextContent("SUP-ORGB")
    );
    expect(screen.getByTestId("supplier-codes")).not.toHaveTextContent("SUP-ORGA");
  });
});
