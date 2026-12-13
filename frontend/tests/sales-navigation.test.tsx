import { render, screen } from "@testing-library/react";

import { AppShell } from "@/components/layout/app-shell";
import {
  ALL_SALES_PERMISSION_CODES,
  SALES_PERMS,
  computeDecimalLineTotal,
  formatMoney,
  groupTotalsByCurrency,
} from "@/components/sales/sales-helpers";
import { SalesRouteGuard } from "@/components/sales/sales-route-guard";
import { useAuth } from "@/hooks/use-auth";

jest.mock("next/navigation", () => ({
  useRouter: () => ({ replace: jest.fn(), push: jest.fn() }),
  usePathname: () => "/sales/quotations",
}));

jest.mock("@/hooks/use-auth", () => {
  const actual = jest.requireActual("@/hooks/use-auth");
  return {
    ...actual,
    useAuth: jest.fn(),
  };
});

const mockedUseAuth = useAuth as jest.MockedFunction<typeof useAuth>;

function mockUser(permissions: string[], withOrg = true) {
  const permSet = new Set(permissions);
  mockedUseAuth.mockReturnValue({
    context: {
      user: {
        id: "u1",
        email: "user@acme.test",
        status: "active",
        is_email_verified: true,
        last_login_at: null,
        created_at: "2026-12-13T00:00:00Z",
        profile: {
          id: "p1",
          user_id: "u1",
          full_name: "Test User",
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
            name: "Acme",
            slug: "acme",
            status: "active",
            industry: null,
            membership_id: "m1",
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
}

describe("Sales navigation, route guard, permissions, and decimal money helpers", () => {
  afterEach(() => {
    jest.clearAllMocks();
  });

  it("exports all 23 Sales 2E permissions", () => {
    expect(new Set(ALL_SALES_PERMISSION_CODES).size).toBe(23);
  });

  it("hides the Sales section completely when the role has zero Sales permissions", () => {
    mockUser([]);
    render(
      <AppShell>
        <div>Body</div>
      </AppShell>
    );
    expect(screen.queryByText("Sales")).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Products" })).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Price Books" })).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Quotations" })).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Sales Orders" })).not.toBeInTheDocument();
  });

  it("renders Quotations and Orders via read_all as well as read permissions", () => {
    mockUser([SALES_PERMS.QUOTATIONS_READ_ALL, SALES_PERMS.ORDERS_READ_ALL]);
    render(
      <AppShell>
        <div>Body</div>
      </AppShell>
    );
    expect(screen.getByText("Sales")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Quotations" })).toHaveAttribute("href", "/sales/quotations");
    expect(screen.getByRole("link", { name: "Sales Orders" })).toHaveAttribute("href", "/sales/orders");
    expect(screen.queryByRole("link", { name: "Products" })).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Price Books" })).not.toBeInTheDocument();
  });

  it("renders all 4 Sales links for Read-Only, Sales Rep, Manager, and Admin", () => {
    mockUser([
      SALES_PERMS.PRODUCTS_READ,
      SALES_PERMS.PRICE_BOOKS_READ,
      SALES_PERMS.QUOTATIONS_READ,
      SALES_PERMS.ORDERS_READ,
    ]);
    render(
      <AppShell>
        <div>Body</div>
      </AppShell>
    );
    expect(screen.getByRole("link", { name: "Products" })).toHaveAttribute("href", "/sales/products");
    expect(screen.getByRole("link", { name: "Price Books" })).toHaveAttribute("href", "/sales/price-books");
    expect(screen.getByRole("link", { name: "Quotations" })).toHaveAttribute("href", "/sales/quotations");
    expect(screen.getByRole("link", { name: "Sales Orders" })).toHaveAttribute("href", "/sales/orders");
  });

  it("blocks direct route access with SalesRouteGuard when permission or active org is missing", () => {
    mockUser([SALES_PERMS.PRODUCTS_READ]);
    const { rerender } = render(
      <SalesRouteGuard permissions={[SALES_PERMS.QUOTATIONS_READ, SALES_PERMS.QUOTATIONS_READ_ALL]} title="Quotations">
        <div>Secret Quotations</div>
      </SalesRouteGuard>
    );
    expect(screen.queryByText("Secret Quotations")).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Return to Overview" })).toHaveAttribute("href", "/dashboard");

    mockUser([SALES_PERMS.QUOTATIONS_READ], false);
    rerender(
      <SalesRouteGuard permissions={[SALES_PERMS.QUOTATIONS_READ]} title="Quotations">
        <div>Secret Quotations</div>
      </SalesRouteGuard>
    );
    expect(screen.queryByText("Secret Quotations")).not.toBeInTheDocument();

    mockUser([SALES_PERMS.QUOTATIONS_READ], true);
    rerender(
      <SalesRouteGuard permissions={[SALES_PERMS.QUOTATIONS_READ]} title="Quotations">
        <div>Visible Quotations</div>
      </SalesRouteGuard>
    );
    expect(screen.getByText("Visible Quotations")).toBeInTheDocument();
  });

  it("formats exact decimal money, matches server two-step ROUND_HALF_UP rounding, and groups totals strictly per currency", () => {
    expect(formatMoney("12500.50", "usd")).toBe("USD 12,500.50");
    expect(formatMoney("99.1250", "EUR")).toBe("EUR 99.1250");
    expect(computeDecimalLineTotal("3", "19.99", "10")).toBe("53.97");
    expect(computeDecimalLineTotal("2.5", "100.0000", "0")).toBe("250.00");

    // Backend two-step ROUND_HALF_UP parity cases:
    // gross = round(3.3333 * 19.9950, 2) = 66.65; disc = round(66.65 * 12.50 / 100, 2) = 8.33; total = 58.32
    expect(computeDecimalLineTotal("3.3333", "19.9950", "12.50")).toBe("58.32");
    // Boundary where two-step differs from single-step: gross = 10.01; disc = round(5.005, 2) = 5.01; total = 5.00
    expect(computeDecimalLineTotal("1.0000", "10.0100", "50.00")).toBe("5.00");
    // Exact half-cent boundaries on gross: 0.3333 * 0.0150 = 0.0049995 -> 0.00; 0.3334 * 0.0150 = 0.005001 -> 0.01
    expect(computeDecimalLineTotal("0.3333", "0.0150", "0.00")).toBe("0.00");
    expect(computeDecimalLineTotal("0.3334", "0.0150", "0.00")).toBe("0.01");
    // Awkward fractional repeats: 7.7777 * 12.3456 = 96.02037312 -> 96.02; disc = round(96.02 * 33.33 / 100, 2) = 32.00; total = 64.02
    expect(computeDecimalLineTotal("7.7777", "12.3456", "33.33")).toBe("64.02");
    // Full precision input half-up tie on line discount: 1 * 0.01 -> gross 0.01; disc = round(0.01 * 50 / 100, 2) = 0.01; total = 0.00
    expect(computeDecimalLineTotal("1", "0.01", "50")).toBe("0.00");

    const grouped = groupTotalsByCurrency([
      { currency: "USD", amount: "100.25" },
      { currency: "EUR", amount: "250.00" },
      { currency: "USD", amount: "49.75" },
    ]);
    expect(grouped).toEqual([
      { currency: "EUR", totalAmount: "250.00", count: 1 },
      { currency: "USD", totalAmount: "150.00", count: 2 },
    ]);
  });
});
