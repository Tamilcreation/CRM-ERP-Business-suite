import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import type { ReactElement } from "react";

import CrmLeadsPage from "@/app/(dashboard)/crm/leads/page";
import { AUTH_QUERY_KEY, useAuth } from "@/hooks/use-auth";
import type { AuthContextResponse } from "@/types/api";
import type { CrmLead } from "@/types/crm";

jest.mock("next/navigation", () => ({
  useRouter: () => ({ replace: jest.fn(), push: jest.fn() }),
  usePathname: () => "/crm/leads",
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
        full_name: "Sales Rep",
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

function renderWithClient(ui: ReactElement, context: AuthContextResponse) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  client.setQueryData(AUTH_QUERY_KEY, context);
  const permSet = new Set(context.permissions);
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

const SAMPLE_LEADS: CrmLead[] = [
  {
    id: "lead-unassigned",
    tenant_id: "org-1",
    source_id: "src-1",
    owner_membership_id: null,
    branch_id: null,
    first_name: "Unassigned",
    last_name: "Prospect",
    email: "open@prospect.test",
    phone: null,
    company_name: "Open Corp",
    job_title: null,
    status: "new",
    estimated_value: "5000.00",
    currency: "USD",
    disqualification_reason: null,
    converted_at: null,
    converted_by_membership_id: null,
    converted_account_id: null,
    converted_contact_id: null,
    created_at: "2026-12-11T00:00:00Z",
    updated_at: "2026-12-11T00:00:00Z",
    duplicate_warnings: [],
  },
  {
    id: "lead-owned",
    tenant_id: "org-1",
    source_id: "src-1",
    owner_membership_id: "mem-1",
    branch_id: null,
    first_name: "Owned",
    last_name: "Lead",
    email: "owned@acme.test",
    phone: null,
    company_name: "Owned LLC",
    job_title: null,
    status: "qualified",
    estimated_value: "12000.00",
    currency: "USD",
    disqualification_reason: null,
    converted_at: null,
    converted_by_membership_id: null,
    converted_account_id: null,
    converted_contact_id: null,
    created_at: "2026-12-11T00:00:00Z",
    updated_at: "2026-12-11T00:00:00Z",
    duplicate_warnings: [],
  },
];

describe("CRM Leads List page", () => {
  const originalFetch = globalThis.fetch;

  afterEach(() => {
    globalThis.fetch = originalFetch;
    document.cookie = "bs_csrf_token=; expires=Thu, 01 Jan 1970 00:00:00 GMT; path=/";
    jest.restoreAllMocks();
  });

  it("gates Export CSV by crm:leads:export and allows claiming unassigned leads with crm:leads:claim", async () => {
    document.cookie = "bs_csrf_token=csrf-123; path=/";
    const fetchMock = jest.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.includes("/crm/lead-sources")) {
        return {
          ok: true,
          status: 200,
          json: async () => [
            {
              id: "src-1",
              tenant_id: "org-1",
              name: "Website",
              code: "website",
              is_active: true,
              created_at: "2026-12-11T00:00:00Z",
              updated_at: "2026-12-11T00:00:00Z",
            },
          ],
        } as Response;
      }
      if (url.includes("/crm/tags")) {
        return { ok: true, status: 200, json: async () => [] } as Response;
      }
      if (url.includes("/crm/owners")) {
        return {
          ok: true,
          status: 200,
          json: async () => [
            { id: "mem-1", display_name: "Sales Rep" },
            { id: "mem-2", display_name: "Account Exec" },
          ],
        } as Response;
      }
      if (url.endsWith("/crm/leads/lead-unassigned/claim") && init?.method === "POST") {
        return {
          ok: true,
          status: 200,
          json: async () => ({ ...SAMPLE_LEADS[0], owner_membership_id: "mem-1" }),
        } as Response;
      }
      if (url.includes("/crm/leads")) {
        return {
          ok: true,
          status: 200,
          json: async () => ({
            items: SAMPLE_LEADS,
            meta: { total: 2, limit: 20, offset: 0 },
          }),
        } as Response;
      }
      throw new Error(`Unexpected URL: ${url}`);
    });
    globalThis.fetch = fetchMock as unknown as typeof fetch;

    renderWithClient(
      <CrmLeadsPage />,
      makeContext(["crm:leads:read", "crm:leads:claim"])
    );

    await waitFor(() => {
      expect(screen.getByText("Unassigned Prospect")).toBeInTheDocument();
    });

    expect(screen.queryByText(/current page/i)).not.toBeInTheDocument();
    expect(
      screen.getByRole("option", { name: "Account Exec" })
    ).toBeInTheDocument();

    fireEvent.click(screen.getByLabelText("Unassigned only"));
    await waitFor(() => {
      const unassignedCall = fetchMock.mock.calls.find(([reqUrl]) =>
        String(reqUrl).includes("unassigned=true")
      );
      expect(unassignedCall).toBeDefined();
    });
    fireEvent.click(screen.getByLabelText("Unassigned only"));

    expect(
      screen.queryByRole("button", { name: /Export CSV/i })
    ).not.toBeInTheDocument();
    expect(screen.getAllByRole("button", { name: /Claim/i })).toHaveLength(1);

    fireEvent.click(screen.getByRole("button", { name: /Claim/i }));

    await waitFor(() => {
      expect(
        screen.getByText("Claimed lead Unassigned Prospect.")
      ).toBeInTheDocument();
    });
  });

  it("shows Export CSV when user has crm:leads:export and renders error state with retry on API failure", async () => {
    const fetchMock = jest.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (
        url.includes("/crm/lead-sources") ||
        url.includes("/crm/tags") ||
        url.includes("/crm/owners")
      ) {
        return { ok: true, status: 200, json: async () => [] } as Response;
      }
      return {
        ok: false,
        status: 500,
        json: async () => ({
          error: { code: "internal_error", message: "Leads backend error" },
        }),
      } as Response;
    });
    globalThis.fetch = fetchMock as unknown as typeof fetch;

    renderWithClient(
      <CrmLeadsPage />,
      makeContext(["crm:leads:read", "crm:leads:export"])
    );

    expect(
      screen.getByRole("button", { name: /Export CSV/i })
    ).toBeInTheDocument();

    await waitFor(() => {
      expect(screen.getByText("Leads backend error")).toBeInTheDocument();
    });
    expect(screen.queryByText("Something went wrong")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Retry/i })).toBeInTheDocument();
  });

  it("renders loading skeleton and empty state with primary Create Lead action", async () => {
    let resolveLeads!: (value: Response) => void;
    const leadsPromise = new Promise<Response>((resolve) => {
      resolveLeads = resolve;
    });

    const fetchMock = jest.fn<Promise<Response>, [RequestInfo | URL, RequestInit?]>(async (input) => {
      const url = String(input);
      if (url.includes("/crm/lead-sources") || url.includes("/crm/tags") || url.includes("/crm/owners")) {
        return { ok: true, status: 200, json: async () => [] } as Response;
      }
      if (url.includes("/crm/leads")) return leadsPromise;
      throw new Error(`Unexpected URL: ${url}`);
    });
    globalThis.fetch = fetchMock as unknown as typeof fetch;

    renderWithClient(<CrmLeadsPage />, makeContext(["crm:leads:read", "crm:leads:create"]));

    expect(screen.getByLabelText("Loading leads")).toHaveAttribute("aria-busy", "true");

    resolveLeads({
      ok: true,
      status: 200,
      json: async () => ({ items: [], meta: { total: 0, limit: 20, offset: 0 } }),
    } as Response);

    expect(await screen.findByText("No matching leads found")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Create Lead" })).toHaveAttribute(
      "href",
      "/crm/leads/new"
    );
  });
});
