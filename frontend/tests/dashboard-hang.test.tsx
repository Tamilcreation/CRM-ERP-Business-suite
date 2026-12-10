import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import type { ReactElement } from "react";

import DashboardLayout from "@/app/(dashboard)/layout";
import { useAuth } from "@/hooks/use-auth";

const mockReplace = jest.fn();

jest.mock("next/navigation", () => ({
  useRouter: () => ({ replace: mockReplace, push: jest.fn() }),
  usePathname: () => "/dashboard",
}));

function renderWithQuery(ui: ReactElement) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(<QueryClientProvider client={client}>{ui}</QueryClientProvider>);
}

// Harness: real useAuth (exposes state) + real DashboardLayout (the component with the bug).
function TestHarness() {
  const { isLoading, isError, context } = useAuth();
  return (
    <div>
      <span data-testid="is-loading">{String(isLoading)}</span>
      <span data-testid="is-error">{String(isError)}</span>
      <span data-testid="has-context">{String(!!context)}</span>
      <DashboardLayout>
        <div data-testid="shell-content">Shell Content</div>
      </DashboardLayout>
    </div>
  );
}

describe("Dashboard session verification (no cookies)", () => {
  const originalFetch = globalThis.fetch;

  beforeEach(() => {
    jest.clearAllMocks();
    mockReplace.mockReset();
    document.cookie = "";
  });

  afterEach(() => {
    globalThis.fetch = originalFetch;
  });

  it("transitions to isError and redirects to /login when /auth/me is 401 and /auth/refresh is 403", async () => {
    const fetchMock = jest.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.endsWith("/auth/me")) {
        return {
          ok: false,
          status: 401,
          json: async () => ({
            error: { code: "unauthorized", message: "Authentication required." },
          }),
        } as Response;
      }
      if (url.endsWith("/auth/refresh")) {
        return {
          ok: false,
          status: 403,
          json: async () => ({
            error: { code: "forbidden", message: "CSRF token missing or invalid." },
          }),
        } as Response;
      }
      throw new Error(`Unexpected fetch URL: ${url}`);
    });
    globalThis.fetch = fetchMock as unknown as typeof fetch;

    renderWithQuery(<TestHarness />);

    // Starts in the loading state (the "Verifying..." screen).
    expect(screen.getByTestId("is-loading")).toHaveTextContent("true");
    expect(screen.getByTestId("is-error")).toHaveTextContent("false");
    expect(screen.getByText("Verifying authenticated session...")).toBeInTheDocument();

    // The query must settle: isLoading flips to false, isError to true.
    await waitFor(() => {
      expect(screen.getByTestId("is-loading")).toHaveTextContent("false");
    }, { timeout: 5000 });

    expect(screen.getByTestId("is-error")).toHaveTextContent("true");
    expect(screen.getByTestId("has-context")).toHaveTextContent("false");

    // The "Verifying..." screen must be replaced (layout returned null or the shell).
    expect(screen.queryByText("Verifying authenticated session...")).not.toBeInTheDocument();

    // The layout must redirect unauthenticated users to /login.
    expect(mockReplace).toHaveBeenCalledWith("/login");
  });
});
