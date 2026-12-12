import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen } from "@testing-library/react";
import type { ReactElement } from "react";

import LoginPage from "@/app/(auth)/login/page";
import OrganizationsSettingsPage from "@/app/(dashboard)/settings/organizations/page";
import RolesSettingsPage from "@/app/(dashboard)/settings/roles/page";
import { AppShell } from "@/components/layout/app-shell";
import { useAuth } from "@/hooks/use-auth";

const mockReplace = jest.fn();

jest.mock("next/navigation", () => ({
  useRouter: () => ({ replace: mockReplace, push: jest.fn() }),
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

function renderWithQuery(ui: ReactElement) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(<QueryClientProvider client={client}>{ui}</QueryClientProvider>);
}

describe("Phase 1 authentication and shell UI", () => {
  beforeEach(() => {
    jest.clearAllMocks();
  });

  it("renders login form and toggles to registration mode", () => {
    renderWithQuery(<LoginPage />);

    expect(
      screen.getByText("Sign in to Business Suite")
    ).toBeInTheDocument();
    expect(screen.getByLabelText("Work Email")).toBeInTheDocument();
    expect(screen.getByLabelText("Password")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Sign In" })).toBeInTheDocument();

    fireEvent.click(
      screen.getByRole("button", { name: "Need an account? Register here" })
    );

    expect(screen.getByText("Create your account")).toBeInTheDocument();
    expect(screen.getByLabelText("Full Name")).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Create Account" })
    ).toBeInTheDocument();
  });

  it("renders organization switcher and RBAC-filtered navigation in AppShell", () => {
    const switchOrganization = jest.fn();
    const logout = jest.fn();

    mockedUseAuth.mockReturnValue({
      context: {
        user: {
          id: "u1",
          email: "owner@acme.test",
          status: "active",
          email_verified: true,
          profile: {
            full_name: "Owner User",
            job_title: "Platform Architect",
            phone: null,
            timezone: "UTC",
            locale: "en-US",
          },
        },
        active_organization: {
          id: "org-1",
          name: "Org Alpha",
          slug: "org-alpha",
          status: "active",
          membership_id: "mem-1",
          membership_status: "active",
        },
        organizations: [
          {
            id: "org-1",
            name: "Org Alpha",
            slug: "org-alpha",
            status: "active",
            membership_id: "mem-1",
            membership_status: "active",
          },
          {
            id: "org-2",
            name: "Org Beta",
            slug: "org-beta",
            status: "active",
            membership_id: "mem-2",
            membership_status: "active",
          },
        ],
        roles: ["Organization Admin"],
        permissions: ["users:membership:read", "rbac:role:read"],
      },
      hasPermission: (code: string) =>
        ["users:membership:read", "rbac:role:read"].includes(code),
      switchOrganization,
      isSwitchingOrganization: false,
      logout,
      isLoggingOut: false,
    } as unknown as ReturnType<typeof useAuth>);

    render(
      <AppShell>
        <div>Dashboard Content</div>
      </AppShell>
    );

    const orgSelect = screen.getByLabelText("Active Organization");
    expect(orgSelect).toHaveValue("org-1");
    expect(
      screen.getByRole("option", { name: "Org Alpha (active)" })
    ).toBeInTheDocument();
    expect(
      screen.getByRole("option", { name: "Org Beta (active)" })
    ).toBeInTheDocument();

    expect(screen.getByText("Users & Invites")).toBeInTheDocument();
    expect(screen.getByText("Roles & RBAC")).toBeInTheDocument();
    expect(screen.queryByText("Audit Logs")).not.toBeInTheDocument();

    fireEvent.change(orgSelect, { target: { value: "org-2" } });
    expect(switchOrganization).toHaveBeenCalledWith("org-2");
    expect(screen.getByRole("button", { name: "Sign Out" })).toBeInTheDocument();
  });
});


it("uses a browser-compatible organization slug pattern and reports invalid input", () => {
  mockedUseAuth.mockReturnValue({
    context: null,
    hasPermission: () => false,
  } as unknown as ReturnType<typeof useAuth>);
  renderWithQuery(<OrganizationsSettingsPage />);

  const input = screen.getByLabelText("Slug") as HTMLInputElement;
  expect(input.pattern).toBe("[a-z0-9][a-z0-9\\-]*");
  expect(input.pattern).not.toContain("\\\\-");
  const pattern = new RegExp(`^${input.pattern}$`, "v");
  expect(pattern.test("qa-org-2")).toBe(true);
  expect(pattern.test("2-org")).toBe(true);
  expect(pattern.test("-invalid")).toBe(false);
  expect(pattern.test("UPPER_CASE")).toBe(false);
  expect(input).toHaveAttribute("minlength", "2");
  expect(input).toHaveAttribute("maxlength", "100");

  fireEvent.change(input, { target: { value: "UPPER_CASE" } });
  fireEvent.invalid(input);
  expect(screen.getByRole("alert")).toHaveTextContent("Start with a letter or digit.");
  expect(input).toHaveAttribute("aria-invalid", "true");

  fireEvent.change(input, { target: { value: "qa-org-2" } });
  expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  expect(input).toHaveAttribute("aria-invalid", "false");
});

it("uses a v-mode safe role slug pattern matching backend validation", () => {
  mockedUseAuth.mockReturnValue({
    context: {
      active_organization: { id: "org-1", name: "Acme", slug: "acme" },
    },
    hasPermission: () => true,
  } as unknown as ReturnType<typeof useAuth>);
  renderWithQuery(<RolesSettingsPage />);

  const input = screen.getByLabelText("Role Slug") as HTMLInputElement;
  expect(input.pattern).toBe("[a-z0-9][a-z0-9_\\-]*");
  expect(input.pattern).not.toContain("\\\\-");
  expect(input).toHaveAttribute("minlength", "2");
  expect(input).toHaveAttribute("maxlength", "80");

  const regex = new RegExp(`^${input.pattern}$`, "v");
  expect(regex.test("sales-rep")).toBe(true);
  expect(regex.test("auditor_1")).toBe(true);
  expect(regex.test("-invalid")).toBe(false);
  expect(regex.test("AdminRole")).toBe(false);
  expect(regex.test("role space")).toBe(false);
});
