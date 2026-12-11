import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";

import CrmLeadsPage from "@/app/(dashboard)/crm/leads/page";
import { CrmStatusBadge, CrmTagChip } from "@/components/crm/status-badge";
import { AUTH_QUERY_KEY, useAuth } from "@/hooks/use-auth";
import type { AuthContextResponse } from "@/types/api";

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
      email: "qa@acme.test",
      status: "active",
      is_email_verified: true,
      last_login_at: null,
      created_at: "2026-12-11T00:00:00Z",
      profile: {
        id: "p1",
        user_id: "u1",
        full_name: "QA Engineer",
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

describe("CRM 2A accessibility and client quality guarantees", () => {
  const originalFetch = globalThis.fetch;

  afterEach(() => {
    globalThis.fetch = originalFetch;
    localStorage.clear();
    sessionStorage.clear();
    jest.restoreAllMocks();
  });

  it("exposes accessible aria-label metadata on status badges and tag chips", () => {
    render(
      <div>
        <CrmStatusBadge status="qualified" context="Lead" />
        <CrmStatusBadge status="active" context="Company" />
        <CrmTagChip
          tag={{
            id: "tag-1",
            tenant_id: "org-1",
            name: "Priority",
            color: "rose",
            created_at: "2026-12-11T00:00:00Z",
          }}
        />
      </div>
    );

    expect(screen.getByLabelText("Lead status: qualified")).toBeInTheDocument();
    expect(screen.getByLabelText("Company status: active")).toBeInTheDocument();
    expect(screen.getByLabelText("Tag: Priority")).toBeInTheDocument();
  });

  it("renders accessible table semantics, never stores tokens/PII in web storage, and emits zero console errors", async () => {
    const errorSpy = jest.spyOn(console, "error").mockImplementation(() => {});
    const warnSpy = jest.spyOn(console, "warn").mockImplementation(() => {});

    const fetchMock = jest.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (
        url.includes("/crm/lead-sources") ||
        url.includes("/crm/tags") ||
        url.includes("/crm/owners")
      ) {
        return { ok: true, status: 200, json: async () => [] } as Response;
      }
      if (url.includes("/crm/leads")) {
        return {
          ok: true,
          status: 200,
          json: async () => ({
            items: [
              {
                id: "lead-a11y",
                tenant_id: "org-1",
                source_id: null,
                owner_membership_id: null,
                branch_id: null,
                first_name: "Accessible",
                last_name: "Lead",
                email: "a11y@acme.test",
                phone: null,
                company_name: "A11y Corp",
                job_title: null,
                status: "new",
                estimated_value: "1000.00",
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
            ],
            meta: { total: 1, limit: 20, offset: 0 },
          }),
        } as Response;
      }
      throw new Error(`Unexpected URL: ${url}`);
    });
    globalThis.fetch = fetchMock as unknown as typeof fetch;

    const client = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    });
    const context = makeContext(["crm:leads:read", "crm:leads:claim"]);
    client.setQueryData(AUTH_QUERY_KEY, context);
    mockedUseAuth.mockReturnValue({
      context,
      hasPermission: (code: string) => context.permissions.includes(code),
      switchOrganization: jest.fn(),
      isSwitchingOrganization: false,
      logout: jest.fn(),
      isLoggingOut: false,
    } as unknown as ReturnType<typeof useAuth>);

    render(
      <QueryClientProvider client={client}>
        <CrmLeadsPage />
      </QueryClientProvider>
    );

    await waitFor(() => {
      expect(screen.getByRole("table", { name: "CRM Leads" })).toBeInTheDocument();
    });

    expect(screen.getAllByRole("columnheader").length).toBeGreaterThanOrEqual(6);
    expect(screen.getByLabelText("Lead status: new")).toBeInTheDocument();
    expect(screen.getByLabelText("Search")).toBeInTheDocument();
    expect(screen.getByLabelText("Status")).toBeInTheDocument();
    expect(localStorage.length).toBe(0);
    expect(sessionStorage.length).toBe(0);
    expect(errorSpy).not.toHaveBeenCalled();
    expect(warnSpy).not.toHaveBeenCalled();
  });
});
