import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import type { ReactElement } from "react";

import CrmLeadDetailPage from "@/app/(dashboard)/crm/leads/[id]/page";
import { AUTH_QUERY_KEY, useAuth } from "@/hooks/use-auth";
import type { AuthContextResponse } from "@/types/api";
import type { CrmLead } from "@/types/crm";

const mockPush = jest.fn();

jest.mock("next/navigation", () => ({
  useRouter: () => ({ replace: jest.fn(), push: mockPush }),
  usePathname: () => "/crm/leads/lead-1",
  useParams: () => ({ id: "lead-1" }),
}));

jest.mock("@/hooks/use-auth", () => {
  const actual = jest.requireActual("@/hooks/use-auth");
  return {
    ...actual,
    useAuth: jest.fn(),
  };
});

const mockedUseAuth = useAuth as jest.MockedFunction<typeof useAuth>;

function makeContext(permissions: string[]): AuthContextResponse {
  return {
    user: {
      id: "u1",
      email: "rep@acme.test",
      status: "active",
      is_email_verified: true,
      last_login_at: null,
      created_at: "2026-12-11T00:00:00Z",
      profile: {
        id: "p1",
        user_id: "u1",
        full_name: "Rep",
        display_name: null,
        phone: null,
        job_title: null,
        avatar_url: null,
        preferences: {},
      },
    },
    session_id: "s1",
    active_organization: {
      id: "org-1",
      name: "Acme",
      slug: "acme",
      status: "active",
      industry: null,
      membership_id: "mem-1",
      membership_status: "active",
      is_default: true,
    },
    organizations: [],
    permissions,
  };
}

function renderWithClient(ui: ReactElement, permissions: string[]) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  const context = makeContext(permissions);
  client.setQueryData(AUTH_QUERY_KEY, context);
  const permSet = new Set(permissions);
  mockedUseAuth.mockReturnValue({
    context,
    hasPermission: (code: string) => permSet.has(code),
    switchOrganization: jest.fn(),
    isSwitchingOrganization: false,
    logout: jest.fn(),
    isLoggingOut: false,
  } as unknown as ReturnType<typeof useAuth>);

  return render(<QueryClientProvider client={client}>{ui}</QueryClientProvider>);
}

const LEAD_QUALIFIED: CrmLead = {
  id: "lead-1",
  tenant_id: "org-1",
  source_id: null,
  owner_membership_id: "mem-1",
  branch_id: null,
  first_name: "Taylor",
  last_name: "Reed",
  email: "taylor@reed.test",
  phone: null,
  company_name: "Reed Ventures",
  job_title: "CTO",
  status: "qualified",
  estimated_value: "15000.00",
  currency: "USD",
  disqualification_reason: null,
  converted_at: null,
  converted_by_membership_id: null,
  converted_account_id: null,
  converted_contact_id: null,
  created_at: "2026-12-11T00:00:00Z",
  updated_at: "2026-12-11T00:00:00Z",
  duplicate_warnings: [],
};

describe("CRM Lead detail and idempotent conversion", () => {
  const originalFetch = globalThis.fetch;

  afterEach(() => {
    globalThis.fetch = originalFetch;
    document.cookie = "bs_csrf_token=; expires=Thu, 01 Jan 1970 00:00:00 GMT; path=/";
    mockPush.mockClear();
    jest.restoreAllMocks();
  });

  it.each([false, true])("reuses the conversion key on retry (with deal: %s)", async (withDeal) => {
    document.cookie = "bs_csrf_token=csrf-conv; path=/";
    let currentLead: CrmLead = { ...LEAD_QUALIFIED };
    let convertAttempt = 0;
    const sentIdempotencyKeys: string[] = [];

    const fetchMock = jest.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.includes("/crm/pipelines")) return {
        ok: true, status: 200, json: async () => [{id: "p1", name: "Sales", stages: [
          {id: "s1", name: "Open", is_closed: false},
        ]}],
      } as Response;
      if (
        url.includes("/crm/lead-sources") ||
        url.includes("/crm/tags") ||
        url.includes("/crm/owners")
      ) {
        return { ok: true, status: 200, json: async () => [] } as Response;
      }
      if (url.endsWith("/crm/leads/lead-1") && (!init?.method || init.method === "GET")) {
        return { ok: true, status: 200, json: async () => currentLead } as Response;
      }
      if (url.endsWith("/crm/leads/lead-1/convert") && init?.method === "POST") {
        convertAttempt += 1;
        if (withDeal) expect(JSON.parse(String(init.body))).toMatchObject({
          create_deal: true, deal: { title: "Opportunity", pipeline_id: "p1", stage_id: "s1" },
        });
        const headers = init.headers as Headers;
        sentIdempotencyKeys.push(headers.get("Idempotency-Key") ?? "");
        if (convertAttempt === 1) {
          return {
            ok: false,
            status: 409,
            json: async () => ({
              error: {
                code: "conflict",
                message: "Operation is currently in progress for this Idempotency-Key.",
              },
            }),
          } as Response;
        }
        currentLead = {
          ...currentLead,
          status: "converted",
          converted_at: "2026-12-11T01:00:00Z",
          converted_account_id: "acc-55",
          converted_contact_id: "con-77",
          converted_deal_id: withDeal ? "deal-1" : null,
        };
        return {
          ok: true,
          status: 200,
          json: async () => ({
            lead: currentLead,
            account: {
              id: "acc-55",
              tenant_id: "org-1",
              owner_membership_id: "mem-1",
              branch_id: null,
              name: "Reed Ventures",
              industry: null,
              website: null,
              phone: null,
              billing_address: {},
              annual_revenue: null,
              currency: "USD",
              status: "active",
              created_at: "2026-12-11T01:00:00Z",
              updated_at: "2026-12-11T01:00:00Z",
            },
            contact: {
              id: "con-77",
              tenant_id: "org-1",
              account_id: "acc-55",
              owner_membership_id: "mem-1",
              first_name: "Taylor",
              last_name: "Reed",
              email: "taylor@reed.test",
              phone: null,
              job_title: "CTO",
              is_primary: true,
              created_at: "2026-12-11T01:00:00Z",
              updated_at: "2026-12-11T01:00:00Z",
            },
            created_account: true,
            created_contact: true,
          }),
        } as Response;
      }
      throw new Error(`Unexpected URL: ${url}`);
    });
    globalThis.fetch = fetchMock as unknown as typeof fetch;

    renderWithClient(<CrmLeadDetailPage />, [
      "crm:leads:read",
      "crm:leads:update",
      "crm:leads:convert",
      ...(withDeal ? ["crm:deals:create", "crm:deals:read"] : []),
    ]);

    await waitFor(() => {
      expect(screen.getByText("Taylor Reed")).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole("button", { name: "Convert Lead" }));
    const dialog = screen.getByRole("dialog", { name: "Convert Lead" });

    if (withDeal) {
      fireEvent.click(within(dialog).getByRole("checkbox", {name: "Also create a deal"}));
      await within(dialog).findByRole("option", {name: "Sales"});
      fireEvent.change(within(dialog).getByLabelText("Pipeline"), {target: {value: "p1"}});
      fireEvent.change(within(dialog).getByLabelText("Stage"), {target: {value: "s1"}});
      fireEvent.change(within(dialog).getByLabelText("Deal title"), {target: {value: "Opportunity"}});
    }
    fireEvent.click(within(dialog).getByRole("button", { name: "Convert Lead" }));

    await waitFor(() => {
      expect(
        within(dialog).getByText(/Operation is currently in progress/i)
      ).toBeInTheDocument();
    });

    const retryButton = within(dialog).getByRole("button", { name: "Retry Conversion" });
    fireEvent.click(retryButton);

    await waitFor(() => {
      expect(screen.getByText("Converted (Read-Only)")).toBeInTheDocument();
    });

    if (withDeal) expect(screen.getByRole("link", {name: "View Converted Deal"}))
      .toHaveAttribute("href", "/crm/deals/deal-1");
    expect(sentIdempotencyKeys).toHaveLength(2);
    expect(sentIdempotencyKeys[0]).not.toBe("");
    expect(sentIdempotencyKeys[0]).toBe(sentIdempotencyKeys[1]);

    expect(
      screen.getByRole("link", { name: "View Converted Company" })
    ).toHaveAttribute("href", "/crm/accounts/acc-55");
    expect(
      screen.getByRole("link", { name: "View Converted Contact" })
    ).toHaveAttribute("href", "/crm/contacts/con-77");
    expect(
      screen.queryByRole("link", { name: "Edit Lead" })
    ).not.toBeInTheDocument();
  });

  it("handles 422 idempotency payload mismatch and allows resetting the key", async () => {
    document.cookie = "bs_csrf_token=csrf-422; path=/";
    const fetchMock = jest.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (
        url.includes("/crm/lead-sources") ||
        url.includes("/crm/tags") ||
        url.includes("/crm/owners")
      ) {
        return { ok: true, status: 200, json: async () => [] } as Response;
      }
      if (url.endsWith("/crm/leads/lead-1") && (!init?.method || init.method === "GET")) {
        return { ok: true, status: 200, json: async () => LEAD_QUALIFIED } as Response;
      }
      if (url.endsWith("/crm/leads/lead-1/convert")) {
        return {
          ok: false,
          status: 422,
          json: async () => ({
            error: {
              code: "unprocessable",
              message: "Idempotency-Key reused with different request payload.",
            },
          }),
        } as Response;
      }
      throw new Error(`Unexpected URL: ${url}`);
    });
    globalThis.fetch = fetchMock as unknown as typeof fetch;

    renderWithClient(<CrmLeadDetailPage />, [
      "crm:leads:read",
      "crm:leads:convert",
    ]);

    await waitFor(() => {
      expect(screen.getByText("Taylor Reed")).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole("button", { name: "Convert Lead" }));
    const dialog = screen.getByRole("dialog", { name: "Convert Lead" });
    fireEvent.click(within(dialog).getByRole("button", { name: "Convert Lead" }));

    await waitFor(() => {
      expect(
        within(dialog).getByRole("button", { name: "Reset Idempotency Key" })
      ).toBeInTheDocument();
    });

    fireEvent.click(within(dialog).getByRole("button", { name: "Reset Idempotency Key" }));
    expect(within(dialog).getByRole("button", { name: "Convert Lead" })).toBeInTheDocument();
  });

  it("detaches an attached tag via DELETE /crm/tags/attach when crm:leads:update is present", async () => {
    document.cookie = "bs_csrf_token=csrf-tag; path=/";
    let detachedTagId: string | null = null;
    let entityTags = [
      {
        id: "tag-1",
        tenant_id: "org-1",
        name: "VIP",
        color: "amber",
        created_at: "2026-12-11T00:00:00Z",
      },
    ];

    const fetchMock = jest.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.includes("/crm/lead-sources") || url.includes("/crm/owners")) {
        return { ok: true, status: 200, json: async () => [] } as Response;
      }
      if (url.includes("/crm/tags/entity")) {
        return { ok: true, status: 200, json: async () => entityTags } as Response;
      }
      if (url.includes("/crm/tags/attach") && init?.method === "DELETE") {
        detachedTagId = new URL(url, "http://localhost").searchParams.get("tag_id");
        entityTags = [];
        return { ok: true, status: 204, json: async () => null } as Response;
      }
      if (url.includes("/crm/tags")) {
        return { ok: true, status: 200, json: async () => entityTags } as Response;
      }
      if (url.endsWith("/crm/leads/lead-1")) {
        return { ok: true, status: 200, json: async () => LEAD_QUALIFIED } as Response;
      }
      throw new Error(`Unexpected URL: ${url}`);
    });
    globalThis.fetch = fetchMock as unknown as typeof fetch;

    renderWithClient(<CrmLeadDetailPage />, [
      "crm:leads:read",
      "crm:leads:update",
    ]);

    await waitFor(() => {
      expect(
        screen.getByRole("button", { name: "Remove tag VIP" })
      ).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole("button", { name: "Remove tag VIP" }));

    await waitFor(() => {
      expect(detachedTagId).toBe("tag-1");
      expect(screen.getByText("Tag removed from lead.")).toBeInTheDocument();
    });
  });

  it("keeps Convert Lead modal open while company lookups are pending and submits cleanly once resolved", async () => {
    document.cookie = "bs_csrf_token=csrf-pending; path=/";
    let resolveAccounts!: (value: Response) => void;
    const accountsPromise = new Promise<Response>((resolve) => {
      resolveAccounts = resolve;
    });
    let currentLead: CrmLead = { ...LEAD_QUALIFIED };

    const fetchMock = jest.fn<Promise<Response>, [RequestInfo | URL, RequestInit?]>(async (input, init) => {
      const url = String(input);
      if (url.includes("/crm/accounts")) return accountsPromise;
      if (url.includes("/crm/lead-sources") || url.includes("/crm/tags") || url.includes("/crm/owners")) {
        return { ok: true, status: 200, json: async () => [] } as Response;
      }
      if (url.endsWith("/crm/leads/lead-1") && (!init?.method || init.method === "GET")) {
        return { ok: true, status: 200, json: async () => currentLead } as Response;
      }
      if (url.endsWith("/crm/leads/lead-1/convert") && init?.method === "POST") {
        expect(JSON.parse(String(init.body))).toMatchObject({ existing_account_id: "acc-1" });
        currentLead = { ...currentLead, status: "converted", converted_account_id: "acc-1", converted_contact_id: "con-1" };
        return {
          ok: true,
          status: 200,
          json: async () => ({
            lead: currentLead,
            account: { id: "acc-1", name: "Pending Lookup Co" },
            contact: { id: "con-1", first_name: "Taylor", last_name: "Reed" },
            created_account: false,
            created_contact: true,
          }),
        } as Response;
      }
      throw new Error(`Unexpected URL: ${url}`);
    });
    globalThis.fetch = fetchMock as unknown as typeof fetch;

    renderWithClient(<CrmLeadDetailPage />, ["crm:leads:read", "crm:leads:convert", "crm:accounts:read"]);
    expect(await screen.findByRole("heading", { name: "Taylor Reed" })).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Convert Lead" }));
    const dialog = screen.getByRole("dialog", { name: "Convert Lead" });
    expect(within(dialog).getByRole("option", { name: "Loading companies..." })).toBeInTheDocument();

    resolveAccounts({
      ok: true,
      status: 200,
      json: async () => ({ items: [{ id: "acc-1", name: "Pending Lookup Co" }], meta: { total: 1, limit: 100, offset: 0 } }),
    } as Response);

    expect(await within(dialog).findByRole("option", { name: "Pending Lookup Co" })).toBeInTheDocument();
    expect(screen.getByRole("dialog", { name: "Convert Lead" })).toBe(dialog);

    fireEvent.change(within(dialog).getByLabelText("Link Existing Company (optional)"), { target: { value: "acc-1" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Convert Lead" }));

    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(screen.getByRole("link", { name: "View Converted Company" })).toHaveAttribute("href", "/crm/accounts/acc-1");
  });

  it("gates Sales Rep vs Manager lead actions and deletes lead through ConfirmDialog", async () => {
    document.cookie = "bs_csrf_token=csrf-rbac; path=/";
    const unassignedLead: CrmLead = { ...LEAD_QUALIFIED, owner_membership_id: null };

    const fetchMock = jest.fn<Promise<Response>, [RequestInfo | URL, RequestInit?]>(async (input, init) => {
      const url = String(input);
      if (url.includes("/crm/lead-sources") || url.includes("/crm/tags")) {
        return { ok: true, status: 200, json: async () => [] } as Response;
      }
      if (url.includes("/crm/owners")) {
        return { ok: true, status: 200, json: async () => [{ id: "m2", display_name: "Manager One" }] } as Response;
      }
      if (url.endsWith("/crm/leads/lead-1") && init?.method === "DELETE") {
        return { ok: true, status: 204, json: async () => null } as Response;
      }
      if (url.endsWith("/crm/leads/lead-1")) {
        return { ok: true, status: 200, json: async () => unassignedLead } as Response;
      }
      throw new Error(`Unexpected URL: ${url}`);
    });
    globalThis.fetch = fetchMock as unknown as typeof fetch;

    const { unmount } = renderWithClient(<CrmLeadDetailPage />, [
      "crm:leads:read",
      "crm:leads:claim",
      "crm:leads:update",
      "crm:leads:convert",
    ]);

    expect(await screen.findByRole("heading", { name: "Taylor Reed" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Claim Lead" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Edit Lead" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Convert Lead" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Assign Lead" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Delete" })).not.toBeInTheDocument();

    unmount();

    renderWithClient(<CrmLeadDetailPage />, [
      "crm:leads:read",
      "crm:leads:assign",
      "crm:leads:delete",
    ]);

    expect(await screen.findByRole("button", { name: "Assign Lead" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Claim Lead" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Convert Lead" })).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Delete" }));
    const confirmModal = screen.getByRole("dialog", { name: "Delete lead" });
    fireEvent.click(within(confirmModal).getByRole("button", { name: "Delete" }));

    await waitFor(() => expect(mockPush).toHaveBeenCalledWith("/crm/leads"));
    expect(
      fetchMock.mock.calls.some(([url, init]) => String(url).endsWith("/crm/leads/lead-1") && init?.method === "DELETE")
    ).toBe(true);
  });

  it("renders Lead detail loading skeleton and error state with Retry", async () => {
    let attempt = 0;
    let resolveSecond!: (value: Response) => void;
    const secondPromise = new Promise<Response>((resolve) => {
      resolveSecond = resolve;
    });

    const fetchMock = jest.fn<Promise<Response>, [RequestInfo | URL, RequestInit?]>(async (input) => {
      const url = String(input);
      if (url.includes("/crm/lead-sources") || url.includes("/crm/tags") || url.includes("/crm/owners")) {
        return { ok: true, status: 200, json: async () => [] } as Response;
      }
      if (url.endsWith("/crm/leads/lead-1")) {
        attempt += 1;
        if (attempt === 1) {
          return {
            ok: false,
            status: 500,
            json: async () => ({ error: { code: "error", message: "Lead lookup failed" } }),
          } as Response;
        }
        return secondPromise;
      }
      throw new Error(`Unexpected URL: ${url}`);
    });
    globalThis.fetch = fetchMock as unknown as typeof fetch;

    renderWithClient(<CrmLeadDetailPage />, ["crm:leads:read"]);
    expect(screen.getByLabelText("Loading lead record")).toHaveAttribute("aria-busy", "true");

    expect(await screen.findByText("Lead lookup failed")).toBeInTheDocument();
    expect(screen.queryByText("Something went wrong")).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    resolveSecond({ ok: true, status: 200, json: async () => LEAD_QUALIFIED } as Response);

    expect(await screen.findByRole("heading", { name: "Taylor Reed" })).toBeInTheDocument();
  });
});
