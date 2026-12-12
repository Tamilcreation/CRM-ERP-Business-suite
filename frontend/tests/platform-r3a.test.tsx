import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import type { ReactElement } from "react";

import DashboardPage from "@/app/(dashboard)/dashboard/page";
import OrganizationsSettingsPage from "@/app/(dashboard)/settings/organizations/page";
import ProfileAndSessionsPage from "@/app/(dashboard)/settings/profile/page";
import { AUTH_QUERY_KEY, useAuth } from "@/hooks/use-auth";
import type { AuthContextResponse, AuthSession } from "@/types/api";

jest.mock("next/navigation", () => ({
  useRouter: () => ({ replace: jest.fn(), push: jest.fn() }),
  usePathname: () => "/dashboard",
}));

jest.mock("@/hooks/use-auth", () => {
  const actual = jest.requireActual("@/hooks/use-auth");
  return {
    ...actual,
    useAuth: jest.fn(),
  };
});

const mockedUseAuth = useAuth as jest.MockedFunction<typeof useAuth>;

function makeContext(overrides: Partial<AuthContextResponse> = {}): AuthContextResponse {
  return {
    user: {
      id: "u1",
      email: "owner@acme.test",
      status: "active",
      is_email_verified: true,
      last_login_at: null,
      created_at: "2026-12-11T00:00:00Z",
      profile: {
        id: "p1",
        user_id: "u1",
        full_name: "Owner User",
        display_name: null,
        phone: null,
        job_title: "Architect",
        avatar_url: null,
        preferences: {},
      },
    },
    session_id: "sess-current",
    active_organization: {
      id: "org-1",
      name: "Acme Corp",
      slug: "acme-corp",
      status: "active",
      industry: "SaaS",
      membership_id: "mem-1",
      membership_status: "active",
      is_default: true,
    },
    organizations: [
      {
        id: "org-1",
        name: "Acme Corp",
        slug: "acme-corp",
        status: "active",
        industry: "SaaS",
        membership_id: "mem-1",
        membership_status: "active",
        is_default: true,
      },
    ],
    permissions: [
      "organizations:branches:read",
      "organizations:branches:manage",
      "crm:leads:read",
      "crm:deals:read",
    ],
    ...overrides,
  };
}

function renderWithQuery(ui: ReactElement, context?: AuthContextResponse | null) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  if (context) {
    client.setQueryData(AUTH_QUERY_KEY, context);
  }
  return render(<QueryClientProvider client={client}>{ui}</QueryClientProvider>);
}

describe("Phase R3a platform pages", () => {
  const originalFetch = globalThis.fetch;

  beforeEach(() => {
    jest.clearAllMocks();
    document.cookie = "bs_csrf_token=csrf-r3a; path=/";
  });

  afterEach(() => {
    globalThis.fetch = originalFetch;
    document.cookie = "bs_csrf_token=; expires=Thu, 01 Jan 1970 00:00:00 GMT; path=/";
    jest.restoreAllMocks();
  });

  it("renders Dashboard loading skeleton, error Retry recovery, and summary cards", async () => {
    const refetch = jest.fn();
    mockedUseAuth.mockReturnValue({
      context: null,
      isLoading: true,
      isError: false,
      error: null,
      refetch,
      hasPermission: () => false,
    } as unknown as ReturnType<typeof useAuth>);

    globalThis.fetch = jest.fn(async () => ({
      ok: false,
      status: 503,
      json: async () => ({ error: { message: "Readiness probe failed." } }),
    }) as Response) as unknown as typeof fetch;

    const { unmount } = renderWithQuery(<DashboardPage />);
    expect(screen.getByLabelText("Loading overview metrics")).toHaveAttribute("aria-busy", "true");
    expect(screen.getByText("Loading workspace overview…")).toBeInTheDocument();
    unmount();

    const ctx = makeContext();
    mockedUseAuth.mockReturnValue({
      context: ctx,
      isLoading: false,
      isError: true,
      error: new Error("Session fetch failed."),
      refetch,
      hasPermission: (code: string) => ctx.permissions.includes(code),
    } as unknown as ReturnType<typeof useAuth>);

    let healthAttempt = 0;
    globalThis.fetch = jest.fn(async () => {
      healthAttempt += 1;
      if (healthAttempt === 1) {
        return {
          ok: false,
          status: 503,
          json: async () => ({ error: { message: "Readiness probe failed." } }),
        } as Response;
      }
      return {
        ok: true,
        status: 200,
        json: async () => ({
          status: "ok",
          service: "business-suite-api",
          environment: "test",
          checks: { database: "ok", redis: "ok" },
        }),
      } as Response;
    }) as unknown as typeof fetch;

    renderWithQuery(<DashboardPage />, ctx);

    expect(await screen.findByText("Session fetch failed.")).toBeInTheDocument();
    expect(await screen.findByText("Readiness probe failed.")).toBeInTheDocument();

    const retries = screen.getAllByRole("button", { name: "Retry" });
    fireEvent.click(retries[0]!);
    expect(refetch).toHaveBeenCalledTimes(1);

    fireEvent.click(retries[1]!);
    expect(await screen.findByText("Healthy")).toBeInTheDocument();
    expect(screen.getByText("business-suite-api (test)")).toBeInTheDocument();
    expect(screen.getByText("4")).toBeInTheDocument();
  });

  it("renders Organizations empty membership/branch states and branches error Retry", async () => {
    const emptyCtx = makeContext({ active_organization: null, organizations: [] });
    mockedUseAuth.mockReturnValue({
      context: emptyCtx,
      hasPermission: () => false,
    } as unknown as ReturnType<typeof useAuth>);

    const { rerender } = renderWithQuery(<OrganizationsSettingsPage />, emptyCtx);
    expect(screen.getByText("No active organization memberships yet")).toBeInTheDocument();

    const activeCtx = makeContext();
    mockedUseAuth.mockReturnValue({
      context: activeCtx,
      hasPermission: (code: string) => activeCtx.permissions.includes(code),
    } as unknown as ReturnType<typeof useAuth>);

    let branchAttempts = 0;
    globalThis.fetch = jest.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes("/organizations/current/branches")) {
        branchAttempts += 1;
        if (branchAttempts === 1) {
          return {
            ok: false,
            status: 500,
            json: async () => ({ error: { message: "Branches directory unavailable." } }),
          } as Response;
        }
        return {
          ok: true,
          status: 200,
          json: async () => ({ items: [], meta: { total: 0, limit: 50, offset: 0 } }),
        } as Response;
      }
      throw new Error(`Unexpected URL: ${url}`);
    }) as unknown as typeof fetch;

    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    rerender(
      <QueryClientProvider client={client}>
        <OrganizationsSettingsPage />
      </QueryClientProvider>
    );

    expect(await screen.findByText("Branches directory unavailable.")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(await screen.findByText("No branches defined")).toBeInTheDocument();
  });

  it("renders Profile & Sessions states and confirms session revoke via ConfirmDialog", async () => {
    const ctx = makeContext();
    mockedUseAuth.mockReturnValue({
      context: ctx,
      hasPermission: () => true,
    } as unknown as ReturnType<typeof useAuth>);

    const sessions: AuthSession[] = [
      {
        id: "sess-current",
        user_id: "u1",
        active_organization_id: "org-1",
        ip_address: "127.0.0.1",
        user_agent: "Chromium",
        expires_at: "2026-12-19T00:00:00Z",
        last_refreshed_at: null,
        revoked_at: null,
        revoke_reason: null,
        created_at: "2026-12-12T00:00:00Z",
      },
      {
        id: "sess-other",
        user_id: "u1",
        active_organization_id: "org-1",
        ip_address: "10.0.0.5",
        user_agent: "Firefox",
        expires_at: "2026-12-19T00:00:00Z",
        last_refreshed_at: null,
        revoked_at: null,
        revoke_reason: null,
        created_at: "2026-12-12T00:00:00Z",
      },
    ];

    const fetchMock = jest.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.endsWith("/auth/sessions")) {
        return { ok: true, status: 200, json: async () => sessions } as Response;
      }
      if (url.endsWith("/auth/sessions/sess-other/revoke") && init?.method === "POST") {
        sessions[1] = { ...sessions[1]!, revoked_at: "2026-12-12T12:00:00Z" };
        return { ok: true, status: 200, json: async () => sessions[1] } as Response;
      }
      throw new Error(`Unexpected URL: ${url}`);
    });
    globalThis.fetch = fetchMock as unknown as typeof fetch;

    renderWithQuery(<ProfileAndSessionsPage />, ctx);
    expect(await screen.findByText("Current Session")).toBeInTheDocument();
    expect(screen.getByText("sess-other")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Revoke" }));
    const cancelDialog = screen.getByRole("dialog", { name: "Revoke authentication session" });
    fireEvent.click(within(cancelDialog).getByRole("button", { name: "Cancel" }));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(
      fetchMock.mock.calls.some(([url]) => String(url).includes("/revoke"))
    ).toBe(false);

    fireEvent.click(screen.getByRole("button", { name: "Revoke" }));
    const confirmDialog = screen.getByRole("dialog", { name: "Revoke authentication session" });
    fireEvent.click(within(confirmDialog).getByRole("button", { name: "Revoke Session" }));

    await waitFor(() => {
      expect(screen.getByText("Session revoked.")).toBeInTheDocument();
    });
    expect(screen.getByText("Revoked")).toBeInTheDocument();
  });
});
