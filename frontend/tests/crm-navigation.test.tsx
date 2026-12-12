import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, within } from "@testing-library/react";

import CrmLeadsPage from "@/app/(dashboard)/crm/leads/page";
import { AppShell } from "@/components/layout/app-shell";
import { useAuth } from "@/hooks/use-auth";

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

function mockPermissions(permissions: string[]) {
  const permSet = new Set(permissions);
  mockedUseAuth.mockReturnValue({
    context: {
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
        membership_id: "m1",
        membership_status: "active",
        is_default: true,
      },
      organizations: [
        {
          id: "org-1",
          name: "Acme",
          slug: "acme",
          status: "active",
          industry: null,
          membership_id: "m1",
          membership_status: "active",
          is_default: true,
        },
      ],
      permissions,
    },
    hasPermission: (code: string) => permSet.has(code),
    switchOrganization: jest.fn(),
    isSwitchingOrganization: false,
    logout: jest.fn(),
    isLoggingOut: false,
  } as unknown as ReturnType<typeof useAuth>);
}

describe("Permission-aware CRM navigation and direct access guards", () => {
  beforeEach(() => {
    jest.clearAllMocks();
  });

  it("hides CRM section completely when user has no CRM read permissions", () => {
    mockPermissions([]);

    render(
      <AppShell>
        <div>Body</div>
      </AppShell>
    );

    expect(screen.queryByText("CRM")).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Leads" })).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Contacts" })).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Companies" })).not.toBeInTheDocument();
  });

  it("renders only permitted CRM navigation links", () => {
    mockPermissions(["crm:leads:read", "crm:accounts:read"]);

    render(
      <AppShell>
        <div>Body</div>
      </AppShell>
    );

    expect(screen.getByText("CRM")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Leads" })).toHaveAttribute(
      "href",
      "/crm/leads"
    );
    expect(screen.getByRole("link", { name: "Companies" })).toHaveAttribute(
      "href",
      "/crm/accounts"
    );
    expect(screen.queryByRole("link", { name: "Contacts" })).not.toBeInTheDocument();
  });

  it("shows deals and hides pipeline settings for a Sales Rep", () => {
    mockPermissions(["crm:deals:read", "crm:deals:close"]);
    render(<AppShell><div>Body</div></AppShell>);
    expect(screen.getByRole("link", { name: "Deals" })).toHaveAttribute("href", "/crm/deals");
    expect(screen.queryByRole("link", { name: "Pipelines" })).not.toBeInTheDocument();
  });

  it("shows explicit access-restricted message on direct URL access without permission", () => {
    mockPermissions(["crm:contacts:read"]);
    const client = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    });

    render(
      <QueryClientProvider client={client}>
        <CrmLeadsPage />
      </QueryClientProvider>
    );

    expect(screen.getByRole("alert")).toBeInTheDocument();
    expect(
      screen.getByText("You do not have access to this CRM view")
    ).toBeInTheDocument();
    expect(screen.getByText("crm:leads:read")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Return to Overview" })).toHaveAttribute(
      "href",
      "/dashboard"
    );
  });
});


it("opens and closes the mobile drawer with the same permitted navigation", () => {
  mockPermissions(["crm:deals:read"]);
  render(<AppShell><p>Content</p></AppShell>);

  const open = screen.getByRole("button", { name: "Open navigation sidebar" });
  expect(open).toHaveAttribute("aria-expanded", "false");
  expect(screen.queryByRole("dialog", { name: "Navigation sidebar" })).not.toBeInTheDocument();

  const dialog = document.getElementById("mobile-navigation") as HTMLDialogElement;
  dialog.showModal = () => dialog.setAttribute("open", "");
  dialog.close = () => {
    dialog.removeAttribute("open");
    fireEvent(dialog, new Event("close"));
  };

  fireEvent.click(open);
  expect(open).toHaveAttribute("aria-expanded", "true");
  const drawer = within(screen.getByRole("dialog", { name: "Navigation sidebar" }));
  expect(drawer.getByRole("link", { name: "Deals" })).toBeInTheDocument();
  expect(drawer.queryByRole("link", { name: "Pipelines" })).not.toBeInTheDocument();

  fireEvent.click(drawer.getByRole("button", { name: "Close navigation sidebar" }));
  expect(open).toHaveAttribute("aria-expanded", "false");
  expect(screen.queryByRole("dialog", { name: "Navigation sidebar" })).not.toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Sign Out" })).toBeInTheDocument();
});
