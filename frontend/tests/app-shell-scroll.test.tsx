import { fireEvent, render, screen, within } from "@testing-library/react";

import { ALL_FINANCE_PERMISSION_CODES } from "@/components/finance/finance-helpers";
import { AppShell } from "@/components/layout/app-shell";
import { useAuth } from "@/hooks/use-auth";

let mockPathname = "/dashboard";

jest.mock("next/navigation", () => ({
  useRouter: () => ({ replace: jest.fn(), push: jest.fn() }),
  usePathname: () => mockPathname,
}));

jest.mock("next/link", () => {
  return function MockLink({
    href,
    onClick,
    children,
    ...rest
  }: React.AnchorHTMLAttributes<HTMLAnchorElement> & { href: string }) {
    return (
      <a
        href={href}
        onClick={(event) => {
          event.preventDefault();
          onClick?.(event);
        }}
        {...rest}
      >
        {children}
      </a>
    );
  };
});

jest.mock("@/hooks/use-auth", () => {
  const actual = jest.requireActual("@/hooks/use-auth");
  return {
    ...actual,
    useAuth: jest.fn(),
  };
});

const mockedUseAuth = useAuth as jest.MockedFunction<typeof useAuth>;

function mockAuth(orgId = "org-1", permissions: readonly string[] = ALL_FINANCE_PERMISSION_CODES) {
  const permSet = new Set(permissions);
  mockedUseAuth.mockReturnValue({
    context: {
      user: {
        id: "u1",
        email: "admin@acme.test",
        status: "active",
        is_email_verified: true,
        last_login_at: null,
        created_at: "2026-12-20T00:00:00Z",
        profile: {
          id: "p1",
          user_id: "u1",
          full_name: "Admin User",
          display_name: null,
          phone: null,
          job_title: null,
          avatar_url: null,
          preferences: {},
        },
      },
      session_id: "s1",
      active_organization: {
        id: orgId,
        name: "Acme Org",
        slug: "acme",
        status: "active",
        industry: null,
        membership_id: "m1",
        membership_status: "active",
        is_default: true,
      },
      organizations: [],
      permissions: [...permissions],
    },
    hasPermission: (code: string) => permSet.has(code),
    switchOrganization: jest.fn(),
    isSwitchingOrganization: false,
    logout: jest.fn(),
    isLoggingOut: false,
  } as unknown as ReturnType<typeof useAuth>);
}

describe("AppShell independent scrolling and route scroll behavior", () => {
  beforeEach(() => {
    mockPathname = "/dashboard";
    mockAuth("org-1");
    HTMLDialogElement.prototype.showModal = jest.fn(function (this: HTMLDialogElement) {
      this.open = true;
    });
    HTMLDialogElement.prototype.close = jest.fn(function (this: HTMLDialogElement) {
      this.open = false;
      this.dispatchEvent(new Event("close"));
    });
  });

  afterEach(() => {
    jest.clearAllMocks();
  });

  it("renders independent vertical scroll containers for sidebar nav and main content with pinned header", () => {
    const { container } = render(
      <AppShell>
        <div>Page body</div>
      </AppShell>
    );

    const root = container.firstElementChild as HTMLElement;
    expect(root.className).toContain("h-dvh");
    expect(root.className).toContain("overflow-hidden");

    const aside = screen.getByLabelText("Primary Sidebar");
    expect(aside.className).toContain("h-full");
    expect(aside.className).toContain("min-h-0");

    const nav = within(aside).getByLabelText("Workspace Navigation");
    expect(nav.className).toContain("min-h-0");
    expect(nav.className).toContain("overflow-y-auto");
    expect(nav.className).toContain("overscroll-y-contain");

    const header = container.querySelector("header") as HTMLElement;
    expect(header.className).toContain("shrink-0");
    expect(header.className).toContain("z-30");

    const main = container.querySelector("main") as HTMLElement;
    expect(main.className).toContain("min-h-0");
    expect(main.className).toContain("overflow-y-auto");
    expect(main.className).toContain("overscroll-y-contain");
  });

  it("resets main scroll to top on sidebar navigation while preserving desktop sidebar scroll position", () => {
    const { container, rerender } = render(
      <AppShell>
        <div>Dashboard</div>
      </AppShell>
    );

    const aside = screen.getByLabelText("Primary Sidebar");
    const nav = within(aside).getByLabelText("Workspace Navigation");
    const main = container.querySelector("main") as HTMLElement;

    // Simulate scrolled sidebar and scrolled main content.
    nav.scrollTop = 620;
    main.scrollTop = 480;
    fireEvent.scroll(main);

    const financeLink = within(aside).getByRole("link", { name: "Overview & Setup" });
    fireEvent.click(financeLink);

    mockPathname = "/finance";
    rerender(
      <AppShell>
        <div>Finance Overview</div>
      </AppShell>
    );

    expect(main.scrollTop).toBe(0);
    expect(nav.scrollTop).toBe(620);
  });

  it("resets main scroll to top when clicking the already-active sidebar link", () => {
    mockPathname = "/finance";
    const { container } = render(
      <AppShell>
        <div>Finance Overview</div>
      </AppShell>
    );

    const aside = screen.getByLabelText("Primary Sidebar");
    const main = container.querySelector("main") as HTMLElement;
    main.scrollTop = 310;
    fireEvent.scroll(main);

    fireEvent.click(within(aside).getByRole("link", { name: "Overview & Setup" }));
    expect(main.scrollTop).toBe(0);
  });

  it("restores saved main scroll offset on browser back/forward (popstate) and isolates by organization", () => {
    const { container, rerender } = render(
      <AppShell>
        <div>Dashboard</div>
      </AppShell>
    );

    const main = container.querySelector("main") as HTMLElement;
    main.scrollTop = 420;
    fireEvent.scroll(main);

    // Navigate forward via sidebar click.
    fireEvent.click(
      within(screen.getByLabelText("Primary Sidebar")).getByRole("link", {
        name: "Overview & Setup",
      })
    );
    mockPathname = "/finance";
    rerender(
      <AppShell>
        <div>Finance</div>
      </AppShell>
    );
    expect(main.scrollTop).toBe(0);

    // Navigate back via browser popstate -> restores saved offset for org-1:/dashboard.
    fireEvent(window, new PopStateEvent("popstate"));
    mockPathname = "/dashboard";
    rerender(
      <AppShell>
        <div>Dashboard</div>
      </AppShell>
    );
    expect(main.scrollTop).toBe(420);

    // Switching organization must not restore org-1's scroll position.
    mockAuth("org-2");
    rerender(
      <AppShell>
        <div>Dashboard Org 2</div>
      </AppShell>
    );
    const org2Main = container.querySelector("main") as HTMLElement;
    expect(org2Main.scrollTop).toBe(0);
  });

  it("closes mobile drawer and resets main scroll when navigating from mobile drawer", () => {
    const { container, rerender } = render(
      <AppShell>
        <div>Dashboard</div>
      </AppShell>
    );

    const main = container.querySelector("main") as HTMLElement;
    main.scrollTop = 550;
    fireEvent.scroll(main);

    fireEvent.click(screen.getByRole("button", { name: "Open navigation sidebar" }));
    const drawer = screen.getByLabelText("Navigation sidebar") as HTMLDialogElement;
    expect(drawer.open).toBe(true);

    fireEvent.click(within(drawer).getByRole("link", { name: "Overview & Setup" }));
    expect(drawer.open).toBe(false);

    mockPathname = "/finance";
    rerender(
      <AppShell>
        <div>Finance</div>
      </AppShell>
    );
    expect(main.scrollTop).toBe(0);
  });

  it("scrolls off-screen active sidebar item into view minimally without jumping already-visible items", () => {
    const scrollIntoViewMock = jest.fn();
    const { rerender } = render(
      <AppShell>
        <div>Dashboard</div>
      </AppShell>
    );

    const aside = screen.getByLabelText("Primary Sidebar");
    const nav = within(aside).getByLabelText("Workspace Navigation");

    // Mock nav viewport [100, 500].
    jest.spyOn(nav, "getBoundingClientRect").mockReturnValue({
      top: 100,
      bottom: 500,
      left: 0,
      right: 256,
      width: 256,
      height: 400,
      x: 0,
      y: 100,
      toJSON: () => ({}),
    });

    const financeLink = within(aside).getByRole("link", { name: "Overview & Setup" });
    financeLink.scrollIntoView = scrollIntoViewMock;

    // Off-screen below the fold -> calls scrollIntoView({ block: "nearest" }).
    jest.spyOn(financeLink, "getBoundingClientRect").mockReturnValue({
      top: 600,
      bottom: 640,
      left: 0,
      right: 240,
      width: 240,
      height: 40,
      x: 0,
      y: 600,
      toJSON: () => ({}),
    });

    mockPathname = "/finance";
    rerender(
      <AppShell>
        <div>Finance</div>
      </AppShell>
    );
    expect(scrollIntoViewMock).toHaveBeenCalledWith({ block: "nearest" });

    // Already visible -> does NOT call scrollIntoView again.
    scrollIntoViewMock.mockClear();
    const reportsLink = within(aside).getByRole("link", { name: "Financial Reports" });
    reportsLink.scrollIntoView = scrollIntoViewMock;
    jest.spyOn(reportsLink, "getBoundingClientRect").mockReturnValue({
      top: 220,
      bottom: 260,
      left: 0,
      right: 240,
      width: 240,
      height: 40,
      x: 0,
      y: 220,
      toJSON: () => ({}),
    });

    mockPathname = "/finance/reports";
    rerender(
      <AppShell>
        <div>Reports</div>
      </AppShell>
    );
    expect(scrollIntoViewMock).not.toHaveBeenCalled();
  });

  it("preserves saved scroll offset on back navigation even if DOM shrink fires scroll=0 before route change completes", () => {
    mockPathname = "/finance/coa";
    const { container, rerender } = render(
      <AppShell>
        <div>Chart of Accounts</div>
      </AppShell>
    );

    const main = container.querySelector("main") as HTMLElement;
    main.scrollTop = 600;
    fireEvent.scroll(main);

    // Click Overview & Setup; simulate browser clamping scrollTop to 0 during transition before routeKey updates.
    fireEvent.click(
      within(screen.getByLabelText("Primary Sidebar")).getByRole("link", {
        name: "Overview & Setup",
      })
    );
    main.scrollTop = 0;
    fireEvent.scroll(main);

    mockPathname = "/finance";
    rerender(
      <AppShell>
        <div>Finance Overview</div>
      </AppShell>
    );
    expect(main.scrollTop).toBe(0);

    // Navigate back via popstate -> must still restore 600, NOT clobbered 0.
    fireEvent(window, new PopStateEvent("popstate"));
    mockPathname = "/finance/coa";
    rerender(
      <AppShell>
        <div>Chart of Accounts</div>
      </AppShell>
    );
    expect(main.scrollTop).toBe(600);
  });

  it("restores saved scroll offset even when Next.js updates pathname before popstate fires", () => {
    const rafCallbacks: FrameRequestCallback[] = [];
    const origRaf = window.requestAnimationFrame;
    window.requestAnimationFrame = ((cb: FrameRequestCallback) => {
      rafCallbacks.push(cb);
      return rafCallbacks.length;
    }) as typeof window.requestAnimationFrame;

    try {
      mockPathname = "/finance/coa";
      const { container, rerender } = render(
        <AppShell>
          <div>Chart of Accounts</div>
        </AppShell>
      );
      const main = container.querySelector("main") as HTMLElement;
      main.scrollTop = 600;
      fireEvent.scroll(main);

      fireEvent.click(
        within(screen.getByLabelText("Primary Sidebar")).getByRole("link", {
          name: "Overview & Setup",
        })
      );
      mockPathname = "/finance";
      rerender(
        <AppShell>
          <div>Finance Overview</div>
        </AppShell>
      );
      rafCallbacks.splice(0).forEach((cb) => cb(0));

      // Simulate Next.js updating pathname before popstate listener runs
      window.history.pushState({}, "", "/finance/coa");
      mockPathname = "/finance/coa";
      rerender(
        <AppShell>
          <div>Chart of Accounts</div>
        </AppShell>
      );
      fireEvent(window, new PopStateEvent("popstate"));
      rafCallbacks.splice(0).forEach((cb) => cb(0));
      expect(main.scrollTop).toBe(600);
    } finally {
      window.requestAnimationFrame = origRaf;
    }
  });
});
