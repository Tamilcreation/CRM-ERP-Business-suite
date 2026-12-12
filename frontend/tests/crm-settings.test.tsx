import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import type { ReactElement } from "react";

import CrmSettingsPage from "@/app/(dashboard)/crm/settings/page";
import { AUTH_QUERY_KEY, useAuth } from "@/hooks/use-auth";
import type { AuthContextResponse } from "@/types/api";

jest.mock("next/navigation", () => ({
  useRouter: () => ({ replace: jest.fn(), push: jest.fn() }),
  usePathname: () => "/crm/settings",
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
      email: "mgr@acme.test",
      status: "active",
      is_email_verified: true,
      last_login_at: null,
      created_at: "2026-12-11T00:00:00Z",
      profile: {
        id: "p1",
        user_id: "u1",
        full_name: "Manager",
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

describe("CRM Lead Sources & Tags management page", () => {
  const originalFetch = globalThis.fetch;

  afterEach(() => {
    globalThis.fetch = originalFetch;
    document.cookie = "bs_csrf_token=; expires=Thu, 01 Jan 1970 00:00:00 GMT; path=/";
    jest.restoreAllMocks();
  });

  it("denies access when user has neither crm:lead_sources:manage nor crm:tags:manage", () => {
    renderWithClient(<CrmSettingsPage />, ["crm:leads:read"]);
    expect(
      screen.getByText("You do not have access to this CRM view")
    ).toBeInTheDocument();
  });

  it("manages lead sources and tags when permitted", async () => {
    document.cookie = "bs_csrf_token=csrf-set; path=/";
    const sources = [
      {
        id: "src-1",
        tenant_id: "org-1",
        name: "Website",
        code: "website",
        is_active: true,
        created_at: "2026-12-11T00:00:00Z",
        updated_at: "2026-12-11T00:00:00Z",
      },
    ];
    const tags = [
      {
        id: "tag-1",
        tenant_id: "org-1",
        name: "VIP",
        color: "emerald",
        created_at: "2026-12-11T00:00:00Z",
      },
    ];

    const fetchMock = jest.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.endsWith("/crm/lead-sources") && init?.method === "POST") {
        const created = {
          id: "src-2",
          tenant_id: "org-1",
          name: "Partner",
          code: "partner",
          is_active: true,
          created_at: "2026-12-11T00:00:00Z",
          updated_at: "2026-12-11T00:00:00Z",
        };
        sources.push(created);
        return { ok: true, status: 201, json: async () => created } as Response;
      }
      if (url.includes("/crm/lead-sources")) {
        return { ok: true, status: 200, json: async () => sources } as Response;
      }
      if (url.endsWith("/crm/tags") && init?.method === "POST") {
        const created = {
          id: "tag-2",
          tenant_id: "org-1",
          name: "Enterprise",
          color: "blue",
          created_at: "2026-12-11T00:00:00Z",
        };
        tags.push(created);
        return { ok: true, status: 201, json: async () => created } as Response;
      }
      if (url.includes("/crm/tags")) {
        return { ok: true, status: 200, json: async () => tags } as Response;
      }
      throw new Error(`Unexpected URL: ${url}`);
    });
    globalThis.fetch = fetchMock as unknown as typeof fetch;

    renderWithClient(<CrmSettingsPage />, [
      "crm:lead_sources:manage",
      "crm:tags:manage",
    ]);

    await waitFor(() => {
      expect(screen.getByText("Website")).toBeInTheDocument();
      expect(screen.getByText("VIP")).toBeInTheDocument();
    });

    fireEvent.change(screen.getByLabelText("Name *"), {
      target: { value: "Partner" },
    });
    fireEvent.change(screen.getByLabelText("Code *"), {
      target: { value: "partner" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Add Source" }));

    await waitFor(() => {
      expect(screen.getByText("Lead source created.")).toBeInTheDocument();
    });

    fireEvent.change(screen.getByLabelText("Tag Name *"), {
      target: { value: "Enterprise" },
    });
    fireEvent.change(screen.getByLabelText("Color"), {
      target: { value: "blue" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Add Tag" }));

    await waitFor(() => {
      expect(screen.getByText("CRM tag created.")).toBeInTheDocument();
    });
  });

  it("renders Lead Sources and CRM Tags loading, error Retry, and empty states", async () => {
    let resolveSources!: (value: Response) => void;
    let resolveTags!: (value: Response) => void;
    let sourceAttempt = 0;
    let tagAttempt = 0;

    globalThis.fetch = jest.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes("/crm/lead-sources")) {
        sourceAttempt += 1;
        if (sourceAttempt === 1) {
          return new Promise<Response>((resolve) => {
            resolveSources = resolve;
          });
        }
        return { ok: true, status: 200, json: async () => [] } as Response;
      }
      if (url.includes("/crm/tags")) {
        tagAttempt += 1;
        if (tagAttempt === 1) {
          return new Promise<Response>((resolve) => {
            resolveTags = resolve;
          });
        }
        return { ok: true, status: 200, json: async () => [] } as Response;
      }
      throw new Error(`Unexpected URL: ${url}`);
    }) as unknown as typeof fetch;

    renderWithClient(<CrmSettingsPage />, ["crm:lead_sources:manage", "crm:tags:manage"]);
    expect(screen.getByLabelText("Loading lead sources")).toHaveAttribute("aria-busy", "true");
    expect(screen.getByLabelText("Loading CRM tags")).toHaveAttribute("aria-busy", "true");

    resolveSources({
      ok: false,
      status: 500,
      json: async () => ({ error: { message: "Lead sources unavailable." } }),
    } as Response);
    resolveTags({
      ok: false,
      status: 500,
      json: async () => ({ error: { message: "Tags service unavailable." } }),
    } as Response);

    expect(await screen.findByText("Lead sources unavailable.")).toBeInTheDocument();
    expect(await screen.findByText("Tags service unavailable.")).toBeInTheDocument();

    const retries = screen.getAllByRole("button", { name: "Retry" });
    retries.forEach((button) => fireEvent.click(button));

    expect(await screen.findByText("No lead sources defined")).toBeInTheDocument();
    expect(await screen.findByText("No CRM tags created yet")).toBeInTheDocument();
  });

  it("confirms Lead Source deactivate/delete and CRM Tag delete via ConfirmDialog", async () => {
    document.cookie = "bs_csrf_token=csrf-set; path=/";
    const sources = [
      {
        id: "src-1",
        tenant_id: "org-1",
        name: "Website",
        code: "website",
        is_active: true,
        created_at: "2026-12-11T00:00:00Z",
        updated_at: "2026-12-11T00:00:00Z",
      },
    ];
    const tags = [
      {
        id: "tag-1",
        tenant_id: "org-1",
        name: "VIP",
        color: "emerald",
        created_at: "2026-12-11T00:00:00Z",
      },
    ];

    const fetchMock = jest.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.endsWith("/crm/lead-sources/src-1") && init?.method === "PATCH") {
        const current = sources[0];
        if (!current) throw new Error("Missing mock source");
        sources[0] = { ...current, is_active: false };
        return { ok: true, status: 200, json: async () => sources[0] } as Response;
      }
      if (url.endsWith("/crm/lead-sources/src-1") && init?.method === "DELETE") {
        sources.splice(0, 1);
        return { ok: true, status: 204, json: async () => null } as Response;
      }
      if (url.endsWith("/crm/tags/tag-1") && init?.method === "DELETE") {
        tags.splice(0, 1);
        return { ok: true, status: 204, json: async () => null } as Response;
      }
      if (url.includes("/crm/lead-sources")) {
        return { ok: true, status: 200, json: async () => sources } as Response;
      }
      if (url.includes("/crm/tags")) {
        return { ok: true, status: 200, json: async () => tags } as Response;
      }
      throw new Error(`Unexpected URL: ${url}`);
    });
    globalThis.fetch = fetchMock as unknown as typeof fetch;

    renderWithClient(<CrmSettingsPage />, ["crm:lead_sources:manage", "crm:tags:manage"]);
    await screen.findByText("Website");

    fireEvent.click(screen.getByRole("button", { name: "Deactivate" }));
    const deactivateDialog = screen.getByRole("dialog", { name: "Deactivate lead source" });
    fireEvent.click(within(deactivateDialog).getByRole("button", { name: "Deactivate" }));
    await waitFor(() => {
      expect(screen.getByText("Lead source status updated.")).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole("button", { name: "Delete source Website" }));
    const deleteSourceDialog = screen.getByRole("dialog", { name: "Delete lead source" });
    fireEvent.click(within(deleteSourceDialog).getByRole("button", { name: "Delete source" }));
    await waitFor(() => {
      expect(screen.getByText('Deleted lead source "Website".')).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole("button", { name: "Delete tag VIP" }));
    const deleteTagDialog = screen.getByRole("dialog", { name: "Delete CRM tag" });
    fireEvent.click(within(deleteTagDialog).getByRole("button", { name: "Delete tag" }));
    await waitFor(() => {
      expect(screen.getByText('Deleted tag "VIP".')).toBeInTheDocument();
    });
  });

  it("uses a v-mode safe lead source code pattern matching backend validation", async () => {
    globalThis.fetch = jest.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes("/crm/lead-sources") || url.includes("/crm/tags")) {
        return { ok: true, status: 200, json: async () => [] } as Response;
      }
      throw new Error(`Unexpected URL: ${url}`);
    }) as unknown as typeof fetch;

    renderWithClient(<CrmSettingsPage />, ["crm:lead_sources:manage"]);
    const input = await screen.findByLabelText("Code *") as HTMLInputElement;
    expect(input.pattern).toBe("[a-z0-9][a-z0-9_\\-]*");
    expect(input.pattern).not.toContain("\\\\-");
    expect(input).toHaveAttribute("minlength", "2");
    expect(input).toHaveAttribute("maxlength", "40");

    const regex = new RegExp(`^${input.pattern}$`, "v");
    expect(regex.test("partner-referral")).toBe(true);
    expect(regex.test("inbound_2")).toBe(true);
    expect(regex.test("-bad")).toBe(false);
    expect(regex.test("UPPER")).toBe(false);
    expect(regex.test("bad code")).toBe(false);
  });
});
