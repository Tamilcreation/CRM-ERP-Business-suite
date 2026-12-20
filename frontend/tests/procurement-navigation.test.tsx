import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import type { ReactElement } from "react";

import ProcurementOrdersPage from "@/app/(dashboard)/procurement/orders/page";
import ProcurementReceiptsPage from "@/app/(dashboard)/procurement/receipts/page";
import ProcurementRequisitionsPage from "@/app/(dashboard)/procurement/requisitions/page";
import ProcurementSuppliersPage from "@/app/(dashboard)/procurement/suppliers/page";
import OrganizationsSettingsPage from "@/app/(dashboard)/settings/organizations/page";
import { AppShell } from "@/components/layout/app-shell";
import {
  ALL_PROCUREMENT_PERMISSION_CODES,
  PROCUREMENT_PERMS,
} from "@/components/procurement/procurement-helpers";
import { ProcurementRouteGuard } from "@/components/procurement/procurement-route-guard";
import { useAuth } from "@/hooks/use-auth";

jest.mock("next/navigation", () => ({
  useRouter: () => ({ replace: jest.fn(), push: jest.fn() }),
  usePathname: () => "/procurement/requisitions",
  useSearchParams: () => new URLSearchParams(),
}));

jest.mock("@/hooks/use-auth", () => {
  const actual = jest.requireActual("@/hooks/use-auth");
  return {
    ...actual,
    useAuth: jest.fn(),
  };
});

const mockedUseAuth = useAuth as jest.MockedFunction<typeof useAuth>;
const originalFetch = globalThis.fetch;

function json(body: unknown, status = 200): Response {
  return {
    ok: status < 400,
    status,
    json: async () => body,
    text: async () => JSON.stringify(body),
  } as Response;
}

function renderWithPermissions(
  element: ReactElement,
  permissions: string[],
  withOrg = true
) {
  const permSet = new Set(permissions);
  mockedUseAuth.mockReturnValue({
    context: {
      user: {
        id: "u1",
        email: "user@acme.test",
        status: "active",
        is_email_verified: true,
        last_login_at: null,
        created_at: "2026-12-16T00:00:00Z",
        profile: {
          id: "p1",
          user_id: "u1",
          full_name: "Procurement User",
          display_name: null,
          phone: null,
          job_title: null,
          avatar_url: null,
          preferences: {},
        },
      },
      session_id: "s1",
      active_organization: withOrg
        ? {
            id: "org-1",
            name: "Acme Org",
            slug: "acme",
            status: "active",
            industry: null,
            membership_id: "mem-1",
            membership_status: "active",
            is_default: true,
          }
        : null,
      organizations: [],
      permissions,
    },
    hasPermission: (code: string) => permSet.has(code),
    switchOrganization: jest.fn(),
    isSwitchingOrganization: false,
    logout: jest.fn(),
    isLoggingOut: false,
  } as unknown as ReturnType<typeof useAuth>);

  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return render(
    <QueryClientProvider client={client}>{element}</QueryClientProvider>
  );
}

describe("Procurement 3B RBAC navigation, permissions and settings policy", () => {
  afterEach(() => {
    globalThis.fetch = originalFetch;
    jest.clearAllMocks();
  });

  it("exports all 25 Procurement 3B permissions", () => {
    expect(new Set(ALL_PROCUREMENT_PERMISSION_CODES).size).toBe(25);
  });

  it("hides the Procurement section completely for Member role (zero procurement permissions)", () => {
    renderWithPermissions(
      <AppShell>
        <div>Body</div>
      </AppShell>,
      []
    );
    expect(screen.queryByText("Procurement")).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Suppliers" })).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Requisitions" })).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Purchase Orders" })).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Goods Receipts" })).not.toBeInTheDocument();
  });

  it("shows Sales Rep only Suppliers and Requisitions links, hiding Purchase Orders and Goods Receipts", () => {
    const salesRepPerms = [
      PROCUREMENT_PERMS.SUPPLIERS_READ,
      PROCUREMENT_PERMS.REQUISITIONS_READ,
      PROCUREMENT_PERMS.REQUISITIONS_CREATE,
      PROCUREMENT_PERMS.REQUISITIONS_UPDATE,
      PROCUREMENT_PERMS.REQUISITIONS_SUBMIT,
    ];
    renderWithPermissions(
      <AppShell>
        <div>Body</div>
      </AppShell>,
      salesRepPerms
    );

    expect(screen.getByText("Procurement")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Suppliers" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Requisitions" })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Purchase Orders" })).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Goods Receipts" })).not.toBeInTheDocument();
  });

  it("renders Sales Rep Requisitions page with own-record notice, New Requisition button >=44px mobile touch target, and zero approve/export controls", async () => {
    globalThis.fetch = jest.fn(async () =>
      json({
        items: [
          {
            id: "pr-1",
            pr_number: "PR-2026-000001",
            requester_membership_id: "mem-1",
            requester_name: "Rep User",
            warehouse_id: null,
            warehouse_code: null,
            warehouse_name: null,
            status: "draft",
            currency: "USD",
            needed_by_date: "2026-12-30",
            justification: "Own PR",
            estimated_total: "250.00",
            submitted_at: null,
            approved_at: null,
            approved_by_membership_id: null,
            approver_name: null,
            rejected_at: null,
            rejected_by_membership_id: null,
            rejecter_name: null,
            rejection_reason: null,
            converted_at: null,
            version: 1,
            created_at: "2026-12-16T00:00:00Z",
            updated_at: "2026-12-16T00:00:00Z",
          },
        ],
        meta: { total: 1, limit: 20, offset: 0 },
      })
    ) as typeof fetch;

    renderWithPermissions(<ProcurementRequisitionsPage />, [
      PROCUREMENT_PERMS.REQUISITIONS_READ,
      PROCUREMENT_PERMS.REQUISITIONS_CREATE,
      PROCUREMENT_PERMS.REQUISITIONS_UPDATE,
      PROCUREMENT_PERMS.REQUISITIONS_SUBMIT,
    ]);

    expect(await screen.findByText("PR-2026-000001")).toBeInTheDocument();
    expect(
      screen.getByText(/Showing only your own purchase requisitions/i)
    ).toBeInTheDocument();
    const newBtn = screen.getByRole("button", { name: /New Requisition/i });
    expect(newBtn.className).toContain("min-h-[44px]");
    expect(screen.queryByRole("button", { name: /Approve/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Export CSV/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Receive/i })).not.toBeInTheDocument();
  });

  it("hides create, edit, and export controls across Read-Only role views", async () => {
    globalThis.fetch = jest.fn(async (input) => {
      const url = String(input);
      if (url.includes("/procurement/suppliers")) {
        return json({ items: [], meta: { total: 0, limit: 20, offset: 0 } });
      }
      if (url.includes("/procurement/orders")) {
        return json({ items: [], meta: { total: 0, limit: 20, offset: 0 } });
      }
      return json({ items: [], meta: { total: 0, limit: 20, offset: 0 } });
    }) as typeof fetch;

    const readOnlyPerms = [
      PROCUREMENT_PERMS.SUPPLIERS_READ,
      PROCUREMENT_PERMS.REQUISITIONS_READ,
      PROCUREMENT_PERMS.REQUISITIONS_READ_ALL,
      PROCUREMENT_PERMS.ORDERS_READ,
      PROCUREMENT_PERMS.ORDERS_READ_ALL,
      PROCUREMENT_PERMS.RECEIPTS_READ,
    ];

    const sup = renderWithPermissions(<ProcurementSuppliersPage />, readOnlyPerms);
    await screen.findByText("No suppliers yet");
    expect(screen.queryByRole("button", { name: /New Supplier/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Export CSV/i })).not.toBeInTheDocument();
    sup.unmount();

    const po = renderWithPermissions(<ProcurementOrdersPage />, readOnlyPerms);
    await screen.findByText("No purchase orders");
    expect(screen.queryByRole("button", { name: /New Purchase Order/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Export CSV/i })).not.toBeInTheDocument();
    po.unmount();

    renderWithPermissions(<ProcurementReceiptsPage />, readOnlyPerms);
    await screen.findByText("No goods receipts yet");
    expect(screen.queryByRole("button", { name: /New Goods Receipt/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Export CSV/i })).not.toBeInTheDocument();
  });

  it("blocks protected routes when permission is missing", () => {
    renderWithPermissions(
      <ProcurementRouteGuard permission={PROCUREMENT_PERMS.ORDERS_READ} title="POs">
        <div>Secret PO UI</div>
      </ProcurementRouteGuard>,
      [PROCUREMENT_PERMS.REQUISITIONS_READ]
    );
    expect(screen.queryByText("Secret PO UI")).not.toBeInTheDocument();
    expect(screen.getByText(/do not have access/i)).toBeInTheDocument();
  });

  it("gates Procurement Policy card to admins and confirms before enabling allow_self_approval_procurement", async () => {
    let selfApproval = false;
    globalThis.fetch = jest.fn(async (input, init) => {
      const url = String(input);
      const method = init?.method ?? "GET";
      if (url.endsWith("/organizations/branches")) {
        return json({ items: [] });
      }
      if (url.endsWith("/organizations/current/settings") && method === "GET") {
        return json({
          id: "set-1",
          tenant_id: "org-1",
          default_currency: "USD",
          timezone: "UTC",
          locale: "en-US",
          date_format: "YYYY-MM-DD",
          feature_flags: {},
          security_settings: {},
          allow_negative_stock: false,
          allow_self_approval_procurement: selfApproval,
          default_over_receipt_tolerance_pct: "5.00",
          gl_functional_currency: null,
          gl_initialized_at: null,
          gl_posting_enabled: false,
          allow_self_posting_journal: false,
          fiscal_year_start_month: 1,
          accounting_basis: "accrual",
          updated_at: "2026-12-16T00:00:00Z",
        });
      }
      if (url.endsWith("/organizations/current/settings") && method === "PATCH") {
        selfApproval = true;
        return json({
          id: "set-1",
          tenant_id: "org-1",
          default_currency: "USD",
          timezone: "UTC",
          locale: "en-US",
          date_format: "YYYY-MM-DD",
          feature_flags: {},
          security_settings: {},
          allow_negative_stock: false,
          allow_self_approval_procurement: true,
          default_over_receipt_tolerance_pct: "5.00",
          gl_functional_currency: null,
          gl_initialized_at: null,
          gl_posting_enabled: false,
          allow_self_posting_journal: false,
          fiscal_year_start_month: 1,
          accounting_basis: "accrual",
          updated_at: "2026-12-16T00:00:00Z",
        });
      }
      throw new Error(`Unexpected fetch ${method} ${url}`);
    }) as typeof fetch;

    renderWithPermissions(<OrganizationsSettingsPage />, [
      "organizations:branches:read",
      "organizations:settings:read",
      "organizations:settings:update",
    ]);

    const toggle = await screen.findByRole("switch", {
      name: /self-approval/i,
    });
    expect(toggle).toHaveAttribute("aria-checked", "false");
    expect(screen.getByText(/Segregation enforced/i)).toBeInTheDocument();

    fireEvent.click(toggle);
    expect(
      await screen.findByText(/Enable procurement self-approval\?/i)
    ).toBeInTheDocument();
    const confirmBtn = screen.getByRole("button", { name: "Enable self-approval" });
    fireEvent.click(confirmBtn);

    await waitFor(() => expect(toggle).toHaveAttribute("aria-checked", "true"));
  });
});
