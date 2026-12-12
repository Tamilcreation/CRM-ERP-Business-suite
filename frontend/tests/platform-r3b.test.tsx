import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import type { ReactElement } from "react";

import AuditLogsPage from "@/app/(dashboard)/settings/audit-logs/page";
import RolesAndRbacPage from "@/app/(dashboard)/settings/roles/page";
import UsersAndMembershipsPage from "@/app/(dashboard)/settings/users/page";
import { AUTH_QUERY_KEY, useAuth } from "@/hooks/use-auth";
import type {
  AuditLogItem,
  AuthContextResponse,
  PermissionItem,
  RoleItem,
} from "@/types/api";

jest.mock("next/navigation", () => ({
  useRouter: () => ({ replace: jest.fn(), push: jest.fn() }),
  usePathname: () => "/settings/users",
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
      "users:membership:read",
      "users:membership:manage",
      "users:invitation:read",
      "users:invitation:create",
      "users:invitation:manage",
      "rbac:role:read",
      "rbac:role:manage",
      "rbac:assignment:manage",
      "audit:log:read",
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

function makePermissionItems(): PermissionItem[] {
  return [
    {
      id: "perm-1",
      code: "crm:leads:read",
      module: "crm",
      resource: "leads",
      action: "read",
      description: "Read CRM leads",
    },
    {
      id: "perm-2",
      code: "crm:deals:create",
      module: "crm",
      resource: "deals",
      action: "create",
      description: "Create CRM deals",
    },
    {
      id: "perm-3",
      code: "users:membership:read",
      module: "users",
      resource: "membership",
      action: "read",
      description: "View organization members",
    },
    {
      id: "perm-4",
      code: "audit:log:read",
      module: "audit",
      resource: "log",
      action: "read",
      description: "View audit log events",
    },
  ];
}

describe("Phase R3b platform pages", () => {
  const originalFetch = globalThis.fetch;

  beforeEach(() => {
    jest.clearAllMocks();
    document.cookie = "bs_csrf_token=csrf-r3b; path=/";
  });

  afterEach(() => {
    globalThis.fetch = originalFetch;
    document.cookie = "bs_csrf_token=; expires=Thu, 01 Jan 1970 00:00:00 GMT; path=/";
    jest.restoreAllMocks();
  });

  it("renders Users & Invites empty states, error Retry recovery, and destructive ConfirmDialogs", async () => {
    const ctx = makeContext();
    mockedUseAuth.mockReturnValue({
      context: ctx,
      hasPermission: (code: string) => ctx.permissions.includes(code),
    } as unknown as ReturnType<typeof useAuth>);

    let membersFail = true;
    let invitesFail = true;

    globalThis.fetch = jest.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.endsWith("/memberships")) {
        if (membersFail) {
          membersFail = false;
          return {
            ok: false,
            status: 500,
            json: async () => ({ error: { message: "Members directory unavailable." } }),
          } as Response;
        }
        return {
          ok: true,
          status: 200,
          json: async () => ({ items: [], meta: { total: 0, limit: 50, offset: 0 } }),
        } as Response;
      }
      if (url.endsWith("/invitations")) {
        if (invitesFail) {
          invitesFail = false;
          return {
            ok: false,
            status: 503,
            json: async () => ({ error: { message: "Invitation feed offline." } }),
          } as Response;
        }
        return {
          ok: true,
          status: 200,
          json: async () => ({ items: [], meta: { total: 0, limit: 50, offset: 0 } }),
        } as Response;
      }
      if (url.endsWith("/roles")) {
        return {
          ok: true,
          status: 200,
          json: async () => ({ items: [], meta: { total: 0, limit: 50, offset: 0 } }),
        } as Response;
      }
      return { ok: true, status: 200, json: async () => ({}) } as Response;
    }) as unknown as typeof fetch;

    renderWithQuery(<UsersAndMembershipsPage />, ctx);

    expect(await screen.findByText("Members directory unavailable.")).toBeInTheDocument();
    expect(await screen.findByText("Invitation feed offline.")).toBeInTheDocument();

    const retries = screen.getAllByRole("button", { name: "Retry" });
    fireEvent.click(retries[0]!);
    fireEvent.click(retries[1]!);

    expect(await screen.findByText("No organization members")).toBeInTheDocument();
    expect(await screen.findByText("No invitations yet")).toBeInTheDocument();
  });

  it("opens ConfirmDialog on role replacement and invitation revocation in Users & Invites", async () => {
    const ctx = makeContext();
    mockedUseAuth.mockReturnValue({
      context: ctx,
      hasPermission: (code: string) => ctx.permissions.includes(code),
    } as unknown as ReturnType<typeof useAuth>);

    let revokedId: string | null = null;
    let rolePutBody: unknown = null;

    const roles: RoleItem[] = [
      {
        id: "role-admin",
        tenant_id: "org-1",
        name: "Organization Admin",
        slug: "organization-admin",
        description: null,
        is_system: true,
        permissions: ["users:membership:read"],
        created_at: "2026-12-11T00:00:00Z",
        updated_at: "2026-12-11T00:00:00Z",
      },
      {
        id: "role-rep",
        tenant_id: "org-1",
        name: "Sales Rep",
        slug: "sales-rep",
        description: null,
        is_system: true,
        permissions: ["crm:leads:read"],
        created_at: "2026-12-11T00:00:00Z",
        updated_at: "2026-12-11T00:00:00Z",
      },
    ];

    globalThis.fetch = jest.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.endsWith("/memberships")) {
        return {
          ok: true,
          status: 200,
          json: async () => ({
            items: [
              {
                id: "mem-2",
                tenant_id: "org-1",
                user_id: "u2",
                email: "alice@acme.test",
                full_name: "Alice Rep",
                user_status: "active",
                status: "active",
                is_default: false,
                joined_at: "2026-12-11T00:00:00Z",
                role_ids: ["role-rep"],
                role_names: ["Sales Rep"],
              },
            ],
            meta: { total: 1, limit: 50, offset: 0 },
          }),
        } as Response;
      }
      if (url.endsWith("/invitations")) {
        return {
          ok: true,
          status: 200,
          json: async () => ({
            items: [
              {
                id: "inv-1",
                tenant_id: "org-1",
                email: "pending@acme.test",
                role_id: "role-rep",
                status: revokedId === "inv-1" ? "revoked" : "pending",
                expires_at: "2026-12-20T00:00:00Z",
                accepted_at: null,
                revoked_at: revokedId ? "2026-12-12T00:00:00Z" : null,
                created_at: "2026-12-11T00:00:00Z",
              },
            ],
            meta: { total: 1, limit: 50, offset: 0 },
          }),
        } as Response;
      }
      if (url.endsWith("/memberships/mem-2/roles")) {
        rolePutBody = JSON.parse(String(init?.body ?? "{}"));
        return {
          ok: true,
          status: 200,
          json: async () => ({
            membership_id: "mem-2",
            tenant_id: "org-1",
            role_ids: ["role-admin"],
            role_slugs: ["organization-admin"],
            effective_permissions: ["users:membership:read"],
          }),
        } as Response;
      }
      if (url.endsWith("/roles")) {
        return {
          ok: true,
          status: 200,
          json: async () => ({ items: roles, meta: { total: 2, limit: 50, offset: 0 } }),
        } as Response;
      }
      if (url.endsWith("/invitations/inv-1/revoke")) {
        revokedId = "inv-1";
        return {
          ok: true,
          status: 200,
          json: async () => ({
            id: "inv-1",
            tenant_id: "org-1",
            email: "pending@acme.test",
            role_id: "role-rep",
            status: "revoked",
            expires_at: "2026-12-20T00:00:00Z",
            accepted_at: null,
            revoked_at: "2026-12-12T00:00:00Z",
            created_at: "2026-12-11T00:00:00Z",
          }),
        } as Response;
      }
      return { ok: true, status: 200, json: async () => ({}) } as Response;
    }) as unknown as typeof fetch;

    renderWithQuery(<UsersAndMembershipsPage />, ctx);

    const roleSelect = await screen.findByLabelText("Assign role for alice@acme.test");
    fireEvent.change(roleSelect, { target: { value: "role-admin" } });

    const roleDialog = await screen.findByRole("dialog");
    expect(within(roleDialog).getByText("Change member role")).toBeInTheDocument();
    fireEvent.click(within(roleDialog).getByRole("button", { name: "Confirm Role Change" }));
    await waitFor(() => {
      expect(rolePutBody).toEqual({ role_ids: ["role-admin"] });
    });

    const revokeBtn = await screen.findByRole("button", { name: "Revoke" });
    fireEvent.click(revokeBtn);

    const revokeDialog = await screen.findByRole("dialog");
    expect(within(revokeDialog).getByText("Revoke pending invitation")).toBeInTheDocument();
    fireEvent.click(within(revokeDialog).getByRole("button", { name: "Revoke Invitation" }));
    await waitFor(() => {
      expect(revokedId).toBe("inv-1");
    });
  });

  it("groups role chips by module with collapsible keyboard toggles, filters checklist, and validates role creation", async () => {
    const ctx = makeContext();
    mockedUseAuth.mockReturnValue({
      context: ctx,
      hasPermission: (code: string) => ctx.permissions.includes(code),
    } as unknown as ReturnType<typeof useAuth>);

    const roles: RoleItem[] = [
      {
        id: "role-1",
        tenant_id: "org-1",
        name: "Organization Admin",
        slug: "organization-admin",
        description: null,
        is_system: true,
        permissions: ["crm:leads:read", "crm:deals:create", "audit:log:read"],
        created_at: "2026-12-11T00:00:00Z",
        updated_at: "2026-12-11T00:00:00Z",
      },
    ];
    const perms = makePermissionItems();

    globalThis.fetch = jest.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.endsWith("/roles")) {
        return {
          ok: true,
          status: 200,
          json: async () => ({ items: roles, meta: { total: 1, limit: 50, offset: 0 } }),
        } as Response;
      }
      if (url.endsWith("/permissions")) {
        return {
          ok: true,
          status: 200,
          json: async () => ({ items: perms, meta: { total: 4, limit: 100, offset: 0 } }),
        } as Response;
      }
      return { ok: true, status: 200, json: async () => ({}) } as Response;
    }) as unknown as typeof fetch;

    renderWithQuery(<RolesAndRbacPage />, ctx);

    const roleCard = await screen.findByLabelText("Role Organization Admin");
    expect(within(roleCard).getByText("System")).toBeInTheDocument();

    const crmToggle = within(roleCard).getByRole("button", { name: /crm\s*2/i });
    expect(crmToggle).toHaveAttribute("aria-expanded", "true");
    expect(within(roleCard).getByText("crm:leads:read")).toBeInTheDocument();

    fireEvent.click(crmToggle);
    expect(crmToggle).toHaveAttribute("aria-expanded", "false");
    expect(within(roleCard).queryByText("crm:leads:read")).not.toBeInTheDocument();

    fireEvent.click(crmToggle);
    expect(crmToggle).toHaveAttribute("aria-expanded", "true");

    const searchInput = await screen.findByLabelText("Filter permissions");
    await waitFor(() => {
      expect(screen.getAllByText("users:membership:read").length).toBeGreaterThanOrEqual(1);
    });

    fireEvent.change(searchInput, { target: { value: "deals" } });
    expect(screen.queryByText("users:membership:read")).not.toBeInTheDocument();

    fireEvent.change(searchInput, { target: { value: "nonexistent-perm" } });
    expect(await screen.findByText("No matching permissions")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Clear filter" }));
    expect(searchInput).toHaveValue("");

    const slugInput = screen.getByLabelText("Role Slug") as HTMLInputElement;
    fireEvent.change(slugInput, { target: { value: "Bad Slug!" } });
    fireEvent.invalid(slugInput);
    expect(screen.getByRole("alert")).toHaveTextContent(
      "Use lowercase letters, numbers, underscores, or hyphens. Start with a letter or digit."
    );
    expect(slugInput).toHaveAttribute("aria-invalid", "true");
  });

  it("renders Audit Logs loading, empty, error Retry, data rows, and API-only detail Modal", async () => {
    const ctx = makeContext();
    mockedUseAuth.mockReturnValue({
      context: ctx,
      hasPermission: (code: string) => ctx.permissions.includes(code),
    } as unknown as ReturnType<typeof useAuth>);

    let phase: "error" | "empty" | "populated" = "error";
    const sampleLog: AuditLogItem = {
      id: "log-1",
      tenant_id: "org-1",
      actor_user_id: "u1",
      actor_membership_id: "mem-1",
      action: "users.invitation.created",
      resource_type: "organization_invitation",
      resource_id: "inv-42",
      request_id: "req-99",
      ip_address: "127.0.0.1",
      user_agent: "JestTest/1.0",
      metadata_json: { role_slug: "sales-rep" },
      created_at: "2026-12-12T10:00:00Z",
    };

    let resolvePending: ((res: Response) => void) | null = null;
    globalThis.fetch = jest.fn(() => {
      if (phase === "error") {
        return new Promise<Response>((resolve) => {
          resolvePending = resolve;
        });
      }
      if (phase === "empty") {
        return Promise.resolve({
          ok: true,
          status: 200,
          json: async () => ({ items: [], meta: { total: 0, limit: 25, offset: 0 } }),
        } as Response);
      }
      return Promise.resolve({
        ok: true,
        status: 200,
        json: async () => ({
          items: [sampleLog],
          meta: { total: 1, limit: 25, offset: 0 },
        }),
      } as Response);
    }) as unknown as typeof fetch;

    const { container } = renderWithQuery(<AuditLogsPage />, ctx);

    await waitFor(() => {
      expect(resolvePending).not.toBeNull();
    });
    expect(container.querySelector(".animate-pulse")).toBeInTheDocument();

    resolvePending!({
      ok: false,
      status: 500,
      json: async () => ({ error: { message: "Audit trail temporarily unavailable." } }),
    } as Response);

    expect(await screen.findByText("Audit trail temporarily unavailable.")).toBeInTheDocument();

    phase = "empty";
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(await screen.findByText("No audit events recorded")).toBeInTheDocument();

    phase = "populated";
    fireEvent.change(screen.getByLabelText("Action"), {
      target: { value: "users.invitation.created" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Apply Filters" }));

    expect(await screen.findByText("users.invitation.created")).toBeInTheDocument();
    expect(screen.getByText("organization_invitation")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Details" }));
    const detailModal = await screen.findByRole("dialog");
    expect(within(detailModal).getByText("Audit Event Details")).toBeInTheDocument();
    expect(within(detailModal).getByText("req-99")).toBeInTheDocument();
    expect(within(detailModal).getByText("127.0.0.1")).toBeInTheDocument();
    expect(within(detailModal).getByText(/"role_slug": "sales-rep"/)).toBeInTheDocument();
  });

  it("denies Roles & RBAC and Audit Logs views cleanly for Sales Rep without firing protected fetches", () => {
    const repCtx = makeContext({
      permissions: ["crm:leads:read", "crm:deals:read"],
    });
    mockedUseAuth.mockReturnValue({
      context: repCtx,
      hasPermission: (code: string) => repCtx.permissions.includes(code),
    } as unknown as ReturnType<typeof useAuth>);

    const fetchSpy = jest.fn();
    globalThis.fetch = fetchSpy as unknown as typeof fetch;

    const { unmount } = renderWithQuery(<RolesAndRbacPage />, repCtx);
    expect(screen.getByText("You do not have access to Roles & RBAC")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Create Role" })).not.toBeInTheDocument();
    unmount();

    renderWithQuery(<AuditLogsPage />, repCtx);
    expect(screen.getByText("You do not have access to Audit Logs")).toBeInTheDocument();
    expect(
      screen.getByText("You lack the audit:log:read permission for the active organization.")
    ).toBeInTheDocument();
    expect(fetchSpy).not.toHaveBeenCalled();
  });
});
