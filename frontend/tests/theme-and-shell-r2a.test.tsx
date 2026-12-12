import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";

import { AppShell } from "@/components/layout/app-shell";
import { ThemeProvider, useTheme } from "@/components/theme-provider";
import { useAuth } from "@/hooks/use-auth";
import {
  THEME_COOKIE_NAME,
  THEME_INIT_SCRIPT,
  THEME_STORAGE_KEY,
  readThemePreference,
} from "@/lib/theme";
import { SIDEBAR_STORAGE_KEY, useWorkspaceStore } from "@/stores/workspace-store";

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

function mockMediaQuery(initialMatches: boolean) {
  let matches = initialMatches;
  const listeners = new Set<(event: MediaQueryListEvent) => void>();

  const mql = {
    get matches() {
      return matches;
    },
    media: "(prefers-color-scheme: dark)",
    addEventListener: (_: string, cb: (event: MediaQueryListEvent) => void) => listeners.add(cb),
    removeEventListener: (_: string, cb: (event: MediaQueryListEvent) => void) => listeners.delete(cb),
    dispatchChange: (next: boolean) => {
      matches = next;
      const evt = { matches: next } as MediaQueryListEvent;
      for (const cb of listeners) cb(evt);
    },
  };

  Object.defineProperty(window, "matchMedia", {
    writable: true,
    configurable: true,
    value: jest.fn(() => mql),
  });

  return mql;
}

describe("R2a theme system, persistence, and shell chrome", () => {
  beforeEach(() => {
    localStorage.clear();
    document.cookie = `${THEME_COOKIE_NAME}=; Max-Age=0; path=/`;
    document.documentElement.classList.remove("dark");
    delete document.documentElement.dataset.theme;
    document.documentElement.style.colorScheme = "";
    useWorkspaceStore.setState({ sidebarCollapsed: false });
    jest.restoreAllMocks();
  });

  it("switches Light, Dark, and System modes and tracks OS changes in System mode", () => {
    const media = mockMediaQuery(false);

    function Harness() {
      const { theme, resolvedTheme, setTheme } = useTheme();
      return (
        <div>
          <span data-testid="state">{`${theme}:${resolvedTheme}`}</span>
          <button type="button" onClick={() => setTheme("dark")}>Set Dark</button>
          <button type="button" onClick={() => setTheme("light")}>Set Light</button>
          <button type="button" onClick={() => setTheme("system")}>Set System</button>
        </div>
      );
    }

    render(
      <ThemeProvider>
        <Harness />
      </ThemeProvider>
    );

    expect(screen.getByTestId("state")).toHaveTextContent("system:light");
    expect(document.documentElement).not.toHaveClass("dark");

    fireEvent.click(screen.getByRole("button", { name: "Set Dark" }));
    expect(screen.getByTestId("state")).toHaveTextContent("dark:dark");
    expect(document.documentElement).toHaveClass("dark");
    expect(localStorage.getItem(THEME_STORAGE_KEY)).toBe("dark");
    expect(document.cookie).toContain(`${THEME_COOKIE_NAME}=dark`);

    fireEvent.click(screen.getByRole("button", { name: "Set Light" }));
    expect(screen.getByTestId("state")).toHaveTextContent("light:light");
    expect(document.documentElement).not.toHaveClass("dark");

    fireEvent.click(screen.getByRole("button", { name: "Set System" }));
    expect(screen.getByTestId("state")).toHaveTextContent("system:light");

    act(() => {
      media.dispatchChange(true);
    });
    expect(document.documentElement).toHaveClass("dark");
  });

  it("applies THEME_INIT_SCRIPT synchronously and falls back safely when localStorage throws", () => {
    mockMediaQuery(true);
    document.cookie = `${THEME_COOKIE_NAME}=dark; path=/`;

    const getSpy = jest.spyOn(Storage.prototype, "getItem").mockImplementation(() => {
      throw new Error("SecurityError");
    });

    expect(readThemePreference()).toBe("dark");
    window.eval(THEME_INIT_SCRIPT);
    expect(document.documentElement).toHaveClass("dark");
    expect(document.documentElement.dataset.theme).toBe("dark");
    getSpy.mockRestore();
  });

  it("persists sidebar collapsed state in localStorage with try/catch safety", () => {
    expect(useWorkspaceStore.getState().sidebarCollapsed).toBe(false);
    useWorkspaceStore.getState().toggleSidebar();
    expect(useWorkspaceStore.getState().sidebarCollapsed).toBe(true);
    expect(localStorage.getItem(SIDEBAR_STORAGE_KEY)).toBe("true");

    useWorkspaceStore.setState({ sidebarCollapsed: false });
    useWorkspaceStore.getState().hydrateSidebar();
    expect(useWorkspaceStore.getState().sidebarCollapsed).toBe(true);

    jest.spyOn(Storage.prototype, "getItem").mockImplementation(() => {
      throw new Error("Blocked");
    });
    jest.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new Error("Blocked");
    });

    expect(() => useWorkspaceStore.getState().hydrateSidebar()).not.toThrow();
    expect(() => useWorkspaceStore.getState().toggleSidebar()).not.toThrow();
  });

  it("renders AppShell Theme menu, keeps org switching, and omits placeholder search/notifications", async () => {
    mockMediaQuery(false);
    const switchOrganization = jest.fn();

    mockedUseAuth.mockReturnValue({
      context: {
        user: {
          id: "u1",
          email: "admin@acme.test",
          status: "active",
          is_email_verified: true,
          last_login_at: null,
          created_at: "2026-12-12T00:00:00Z",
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
          {
            id: "org-2",
            name: "Beta",
            slug: "beta",
            status: "active",
            industry: null,
            membership_id: "m2",
            membership_status: "active",
            is_default: false,
          },
        ],
        permissions: [],
      },
      hasPermission: () => false,
      switchOrganization,
      isSwitchingOrganization: false,
      logout: jest.fn(),
      isLoggingOut: false,
    } as unknown as ReturnType<typeof useAuth>);

    render(
      <ThemeProvider>
        <AppShell>
          <div>Workspace Body</div>
        </AppShell>
      </ThemeProvider>
    );

    expect(screen.queryByRole("searchbox")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /notifications/i })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Sign Out" })).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Theme" }));
    fireEvent.click(screen.getByRole("menuitem", { name: "Dark" }));

    await waitFor(() => {
      expect(document.documentElement).toHaveClass("dark");
    });

    fireEvent.change(screen.getByLabelText("Active Organization"), { target: { value: "org-2" } });
    expect(switchOrganization).toHaveBeenCalledWith("org-2");
  });
});
