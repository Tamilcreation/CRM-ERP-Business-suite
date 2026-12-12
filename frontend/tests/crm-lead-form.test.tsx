import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import type { ReactElement } from "react";

import NewLeadPage from "@/app/(dashboard)/crm/leads/new/page";
import { LeadForm } from "@/components/crm/lead-form";
import { AUTH_QUERY_KEY, useAuth } from "@/hooks/use-auth";
import type { AuthContextResponse } from "@/types/api";
import type { CrmLead } from "@/types/crm";

const mockPush = jest.fn();

jest.mock("next/navigation", () => ({
  useRouter: () => ({ replace: jest.fn(), push: mockPush }),
  usePathname: () => "/crm/leads/new",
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

function renderWithAuth(ui: ReactElement, permissions: string[]) {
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

describe("CRM Lead form 409 duplicate and validation handling", () => {
  const originalFetch = globalThis.fetch;

  beforeEach(() => {
    mockPush.mockReset();
  });

  afterEach(() => {
    globalThis.fetch = originalFetch;
    document.cookie = "bs_csrf_token=; expires=Thu, 01 Jan 1970 00:00:00 GMT; path=/";
    jest.restoreAllMocks();
  });

  it("handles 409 exact-email duplicate conflict and resends with allow_duplicate=true when user clicks Create anyway", async () => {
    document.cookie = "bs_csrf_token=csrf-dup; path=/";
    const postedBodies: Array<Record<string, unknown>> = [];

    const fetchMock = jest.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.includes("/crm/lead-sources")) {
        return { ok: true, status: 200, json: async () => [] } as Response;
      }
      if (url.includes("/crm/owners")) {
        return {
          ok: true,
          status: 200,
          json: async () => [{ id: "mem-1", display_name: "Rep Owner" }],
        } as Response;
      }
      if (url.endsWith("/crm/leads") && init?.method === "POST") {
        const body = JSON.parse(String(init.body)) as Record<string, unknown>;
        postedBodies.push(body);
        if (!body.allow_duplicate) {
          return {
            ok: false,
            status: 409,
            json: async () => ({
              error: {
                code: "conflict",
                message:
                  "A visible lead with this email already exists. Pass allow_duplicate=true to override.",
              },
            }),
          } as Response;
        }
        return {
          ok: true,
          status: 201,
          json: async () => ({
            id: "lead-created-99",
            tenant_id: "org-1",
            source_id: null,
            owner_membership_id: "mem-1",
            branch_id: null,
            first_name: "Jamie",
            last_name: "Lee",
            email: "jamie@dup.test",
            phone: "555-0100",
            company_name: "Dup Co",
            job_title: null,
            status: "new",
            estimated_value: null,
            currency: "USD",
            disqualification_reason: null,
            converted_at: null,
            converted_by_membership_id: null,
            converted_account_id: null,
            converted_contact_id: null,
            created_at: "2026-12-11T00:00:00Z",
            updated_at: "2026-12-11T00:00:00Z",
            duplicate_warnings: [
              {
                entity_type: "account",
                entity_id: "acc-7",
                match_field: "company_name",
                display_name: "Dup Co",
              },
            ],
          }),
        } as Response;
      }
      throw new Error(`Unexpected URL: ${url}`);
    });
    globalThis.fetch = fetchMock as unknown as typeof fetch;

    renderWithAuth(<NewLeadPage />, ["crm:leads:create", "crm:leads:read"]);

    expect(screen.queryByLabelText("Assign Owner")).not.toBeInTheDocument();

    fireEvent.change(screen.getByLabelText("First Name *"), {
      target: { value: "Jamie" },
    });
    fireEvent.change(screen.getByLabelText("Last Name *"), {
      target: { value: "Lee" },
    });
    fireEvent.change(screen.getByLabelText("Email"), {
      target: { value: "jamie@dup.test" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Create Lead" }));

    await waitFor(() => {
      expect(
        screen.getByText(/A visible lead with this email already exists/i)
      ).toBeInTheDocument();
    });

    const overrideButton = screen.getByRole("button", { name: "Create anyway" });
    fireEvent.click(overrideButton);

    await waitFor(() => {
      expect(
        screen.getByText("Lead created with potential duplicate warnings")
      ).toBeInTheDocument();
    });

    expect(postedBodies).toHaveLength(2);
    expect(postedBodies[0]?.allow_duplicate).toBe(false);
    expect(postedBodies[1]?.allow_duplicate).toBe(true);
    expect(screen.getByText(/Dup Co/)).toBeInTheDocument();
    expect(
      screen.getByRole("link", { name: "Open Created Lead" })
    ).toHaveAttribute("href", "/crm/leads/lead-created-99");
  });

  it("renders owner assignment field when user has crm:leads:assign and displays 422 field errors", async () => {
    document.cookie = "bs_csrf_token=csrf-val; path=/";
    const fetchMock = jest.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.includes("/crm/lead-sources")) {
        return { ok: true, status: 200, json: async () => [] } as Response;
      }
      if (url.includes("/crm/owners")) {
        return {
          ok: true,
          status: 200,
          json: async () => [{ id: "mem-1", display_name: "Rep Owner" }],
        } as Response;
      }
      if (url.endsWith("/crm/leads") && init?.method === "POST") {
        return {
          ok: false,
          status: 422,
          json: async () => ({
            error: {
              code: "validation_error",
              message: "Request validation failed.",
              details: [
                {
                  loc: ["body", "first_name"],
                  msg: "String should have at least 1 character",
                },
              ],
            },
          }),
        } as Response;
      }
      throw new Error(`Unexpected URL: ${url}`);
    });
    globalThis.fetch = fetchMock as unknown as typeof fetch;

    renderWithAuth(<NewLeadPage />, ["crm:leads:create", "crm:leads:assign", "crm:leads:read"]);

    expect(screen.getByLabelText("Assign Owner")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Create Lead" }));

    await waitFor(() => {
      expect(
        screen.getAllByText(/String should have at least 1 character/i).length
      ).toBeGreaterThanOrEqual(1);
    });
  });

  it("loads CRM owners and sends explicit null for cleared optional fields on PATCH edit", async () => {
    document.cookie = "bs_csrf_token=csrf-edit; path=/";
    const patchBodies: Array<Record<string, unknown>> = [];

    const initialLead: CrmLead = {
      id: "lead-edit-1",
      tenant_id: "org-1",
      source_id: null,
      owner_membership_id: "mem-1",
      branch_id: null,
      first_name: "Morgan",
      last_name: "Vance",
      email: "morgan@vance.test",
      phone: "555-0199",
      company_name: "Vance Co",
      job_title: "Director",
      status: "contacted",
      estimated_value: "2500.00",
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

    const fetchMock = jest.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.includes("/crm/lead-sources")) {
        return { ok: true, status: 200, json: async () => [] } as Response;
      }
      if (url.includes("/crm/owners")) {
        return {
          ok: true,
          status: 200,
          json: async () => [
            { id: "mem-1", display_name: "Rep Owner" },
            { id: "mem-2", display_name: "Manager Owner" },
          ],
        } as Response;
      }
      if (url.endsWith("/crm/leads/lead-edit-1") && init?.method === "PATCH") {
        patchBodies.push(JSON.parse(String(init.body)) as Record<string, unknown>);
        return {
          ok: true,
          status: 200,
          json: async () => ({
            ...initialLead,
            email: null,
            phone: null,
            company_name: null,
          }),
        } as Response;
      }
      throw new Error(`Unexpected URL: ${url}`);
    });
    globalThis.fetch = fetchMock as unknown as typeof fetch;

    renderWithAuth(<LeadForm mode="edit" initialLead={initialLead} />, [
      "crm:leads:update", "crm:leads:read",
      "crm:leads:assign",
    ]);

    await waitFor(() => {
      expect(
        screen.getByRole("option", { name: "Manager Owner" })
      ).toBeInTheDocument();
    });

    fireEvent.change(screen.getByLabelText("Email"), { target: { value: "" } });
    fireEvent.change(screen.getByLabelText("Phone"), { target: { value: "" } });
    fireEvent.change(screen.getByLabelText("Company Name"), {
      target: { value: "" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Save Changes" }));

    await waitFor(() => {
      expect(mockPush).toHaveBeenCalledWith("/crm/leads/lead-edit-1");
    });

    expect(patchBodies).toHaveLength(1);
    expect(patchBodies[0]?.email).toBeNull();
    expect(patchBodies[0]?.phone).toBeNull();
    expect(patchBodies[0]?.company_name).toBeNull();
  });
});
