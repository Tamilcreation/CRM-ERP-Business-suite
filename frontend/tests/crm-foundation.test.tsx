import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render, screen, waitFor } from "@testing-library/react";

import { AUTH_QUERY_KEY, useAuth } from "@/hooks/use-auth";
import { crmQueryKeys, useLeads } from "@/hooks/use-crm";
import { hasAnyPermission, hasPermission } from "@/lib/permissions";
import {
  convertLead,
  detachTagFromEntity,
  exportLeadsCsv,
  listCrmOwners,
  listLeads,
} from "@/services/crm";
import type { AuthContextResponse } from "@/types/api";

function makeAuthContext(orgId: string, permissions: string[]): AuthContextResponse {
  return {
    user: {
      id: "user-1",
      email: "user@acme.test",
      status: "active",
      is_email_verified: true,
      last_login_at: null,
      created_at: "2026-12-11T00:00:00Z",
      profile: {
        id: "prof-1",
        user_id: "user-1",
        full_name: "Test User",
        display_name: null,
        phone: null,
        job_title: null,
        avatar_url: null,
        preferences: {},
      },
    },
    session_id: "sess-1",
    active_organization: {
      id: orgId,
      name: `Org ${orgId}`,
      slug: `org-${orgId}`,
      status: "active",
      industry: null,
      membership_id: `mem-${orgId}`,
      membership_status: "active",
      is_default: true,
    },
    organizations: [],
    permissions,
  };
}

describe("CRM 2A foundation", () => {
  const originalFetch = globalThis.fetch;

  afterEach(() => {
    globalThis.fetch = originalFetch;
    document.cookie = "bs_csrf_token=; expires=Thu, 01 Jan 1970 00:00:00 GMT; path=/";
    jest.restoreAllMocks();
  });

  it("evaluates permission helpers safely", () => {
    const ctx = makeAuthContext("org-a", ["crm:leads:read", "crm:leads:claim"]);
    expect(hasPermission(ctx, "crm:leads:read")).toBe(true);
    expect(hasPermission(ctx, "crm:leads:export")).toBe(false);
    expect(hasPermission(null, "crm:leads:read")).toBe(false);
    expect(hasAnyPermission(ctx, ["crm:accounts:read", "crm:leads:claim"])).toBe(true);
    expect(hasAnyPermission(ctx, ["crm:accounts:read", "crm:tags:manage"])).toBe(false);
  });

  it("prefixes every CRM query key with the active organization id", () => {
    expect(crmQueryKeys.tenantRoot("org-1")).toEqual(["crm", "org-1"]);
    expect(crmQueryKeys.leads("org-1", { status: "new" })).toEqual([
      "crm",
      "org-1",
      "leads",
      "list",
      { status: "new" },
    ]);
    expect(crmQueryKeys.leadDetail("org-2", "lead-9")).toEqual([
      "crm",
      "org-2",
      "leads",
      "detail",
      "lead-9",
    ]);
  });

  it("isolates and clears cached CRM data when switching organizations", async () => {
    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    });

    const orgAContext = makeAuthContext("org-a", ["crm:leads:read"]);
    const orgBContext = makeAuthContext("org-b", ["crm:leads:read"]);

    queryClient.setQueryData(AUTH_QUERY_KEY, orgAContext);
    const oldDealKey = ["crm", "org-a", "deals", "old-deal"];
    const oldBoardKey = ["crm", "org-a", "kanban", "old-pipeline"];
    queryClient.setQueryData(oldDealKey, { title: "Old tenant deal" });
    queryClient.setQueryData(oldBoardKey, { columns: [{ deals: ["Old tenant deal"] }] });
    document.cookie = "bs_csrf_token=csrf-123; path=/";

    const fetchMock = jest.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.endsWith("/auth/me")) {
        return {
          ok: true,
          status: 200,
          json: async () => orgAContext,
        } as Response;
      }
      if (url.endsWith("/auth/switch-organization") && init?.method === "POST") {
        return {
          ok: true,
          status: 200,
          json: async () => orgBContext,
        } as Response;
      }
      if (url.includes("/crm/leads")) {
        const auth = queryClient.getQueryData<AuthContextResponse>(AUTH_QUERY_KEY);
        const org = auth?.active_organization?.id;
        return {
          ok: true,
          status: 200,
          json: async () => ({
            items: [{ id: `lead-${org}`, first_name: `LeadIn${org}`, last_name: "Test", status: "new", currency: "USD", duplicate_warnings: [] }],
            meta: { total: 1, limit: 50, offset: 0 },
          }),
        } as Response;
      }
      throw new Error(`Unexpected URL: ${url}`);
    });
    globalThis.fetch = fetchMock as unknown as typeof fetch;

    let triggerSwitch: ((id: string) => Promise<AuthContextResponse>) | null = null;

    function TenantProbe() {
      const { context, switchOrganization } = useAuth();
      triggerSwitch = switchOrganization;
      const leads = useLeads({}, Boolean(context?.active_organization?.id));
      return (
        <div>
          <span data-testid="active-org">{context?.active_organization?.id ?? "none"}</span>
          <span data-testid="lead-name">
            {leads.data?.items[0]?.first_name ?? "loading"}
          </span>
        </div>
      );
    }

    render(
      <QueryClientProvider client={queryClient}>
        <TenantProbe />
      </QueryClientProvider>
    );

    await waitFor(() => {
      expect(screen.getByTestId("lead-name")).toHaveTextContent("LeadInorg-a");
    });

    await act(async () => {
      await triggerSwitch?.("org-b");
    });

    await waitFor(() => {
      expect(screen.getByTestId("active-org")).toHaveTextContent("org-b");
      expect(screen.getByTestId("lead-name")).toHaveTextContent("LeadInorg-b");
    });
    expect(queryClient.getQueryData(oldDealKey)).toBeUndefined();
    expect(queryClient.getQueryData(oldBoardKey)).toBeUndefined();
    expect(queryClient.getQueryData(crmQueryKeys.leads("org-a", {}))).toBeUndefined();
  });

  it("attaches Idempotency-Key header on convertLead and query strings on listLeads/exportLeadsCsv", async () => {
    document.cookie = "bs_csrf_token=csrf-abc; path=/";
    const fetchMock = jest.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      void init;
      const url = String(input);
      if (url.includes("/crm/leads/export")) {
        return {
          ok: true,
          status: 200,
          text: async () => "id,email\n1,test@example.com\n",
        } as Response;
      }
      return {
        ok: true,
        status: 200,
        json: async () => ({ items: [], meta: { total: 0, limit: 50, offset: 0 } }),
      } as Response;
    });
    globalThis.fetch = fetchMock as unknown as typeof fetch;

    await listLeads({
      status: "qualified",
      q: "acme",
      unassigned: true,
      limit: 20,
      offset: 20,
    });
    const [listUrl] = fetchMock.mock.calls[0] as [string, RequestInit | undefined];
    expect(listUrl).toContain("status=qualified");
    expect(listUrl).toContain("q=acme");
    expect(listUrl).toContain("unassigned=true");
    expect(listUrl).toContain("limit=20");
    expect(listUrl).toContain("offset=20");

    await convertLead("lead-1", { contact_is_primary: true }, "idem-key-123");
    const [, convertInit] = fetchMock.mock.calls[1] as [string, RequestInit | undefined];
    const headers = convertInit?.headers as Headers;
    expect(headers.get("Idempotency-Key")).toBe("idem-key-123");
    expect(headers.get("X-CSRF-Token")).toBe("csrf-abc");

    const csv = await exportLeadsCsv({ status: "new", unassigned: true });
    const [exportUrl] = fetchMock.mock.calls[2] as [string, RequestInit | undefined];
    expect(exportUrl).toContain("unassigned=true");
    expect(csv).toContain("id,email");

    await listCrmOwners();
    const [ownersUrl] = fetchMock.mock.calls[3] as [string, RequestInit | undefined];
    expect(ownersUrl).toContain("/crm/owners");

    await detachTagFromEntity({
      entity_type: "lead",
      entity_id: "lead-1",
      tag_id: "tag-9",
    });
    const [detachUrl, detachInit] = fetchMock.mock.calls[4] as [
      string,
      RequestInit | undefined,
    ];
    expect(detachUrl).toContain("/crm/tags/attach");
    expect(detachUrl).toContain("entity_type=lead");
    expect(detachUrl).toContain("entity_id=lead-1");
    expect(detachUrl).toContain("tag_id=tag-9");
    expect(detachInit?.method).toBe("DELETE");
    const detachHeaders = detachInit?.headers as Headers;
    expect(detachHeaders.get("X-CSRF-Token")).toBe("csrf-abc");
  });
});
