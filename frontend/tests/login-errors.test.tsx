import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import type { ReactElement } from "react";

import LoginPage from "@/app/(auth)/login/page";
import { ApiClientError } from "@/services/api-client";
import { loginAccount, registerAccount } from "@/services/auth";

jest.mock("next/navigation", () => ({
  useRouter: () => ({ replace: jest.fn(), push: jest.fn() }),
  usePathname: () => "/login",
}));

jest.mock("@/services/auth", () => ({
  loginAccount: jest.fn(),
  registerAccount: jest.fn(),
}));

const mockedRegister = registerAccount as jest.MockedFunction<typeof registerAccount>;
const mockedLogin = loginAccount as jest.MockedFunction<typeof loginAccount>;

function renderWithQuery(ui: ReactElement) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(<QueryClientProvider client={client}>{ui}</QueryClientProvider>);
}

function switchToRegisterMode() {
  fireEvent.click(
    screen.getByRole("button", { name: "Need an account? Register here" })
  );
  fireEvent.change(screen.getByLabelText("Full Name"), {
    target: { value: "Alex Morgan" },
  });
  fireEvent.change(screen.getByLabelText("Work Email"), {
    target: { value: "alex@example.com" },
  });
  fireEvent.change(screen.getByLabelText("Password"), {
    target: { value: "short" },
  });
}

describe("LoginPage authentication error handling", () => {
  beforeEach(() => {
    jest.clearAllMocks();
  });

  it("displays password policy hint in registration mode and shows field-level 422 errors", async () => {
    mockedRegister.mockRejectedValueOnce(
      new ApiClientError("Request validation failed.", {
        status: 422,
        code: "validation_error",
        details: [
          {
            loc: ["body", "password"],
            msg: "Password must be at least 12 characters long and include an uppercase letter and a digit",
          },
        ],
      })
    );

    renderWithQuery(<LoginPage />);
    switchToRegisterMode();

    expect(
      screen.getByText(
        "Must be at least 12 characters and include uppercase, lowercase, a digit, and a special character."
      )
    ).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Create Account" }));

    await waitFor(() => {
      expect(
        screen.getByText(
          "Password must be at least 12 characters long and include an uppercase letter and a digit"
        )
      ).toBeInTheDocument();
    });
    expect(
      screen.queryByText("Unable to reach authentication service.")
    ).not.toBeInTheDocument();
  });

  it("displays specific conflict message for HTTP 409 on registration", async () => {
    mockedRegister.mockRejectedValueOnce(
      new ApiClientError("An account with this email already exists.", {
        status: 409,
        code: "conflict",
      })
    );

    renderWithQuery(<LoginPage />);
    switchToRegisterMode();
    fireEvent.click(screen.getByRole("button", { name: "Create Account" }));

    await waitFor(() => {
      expect(
        screen.getByText("An account with this email already exists.")
      ).toBeInTheDocument();
    });
  });

  it("displays server error with request ID for HTTP 5xx instead of network-unreachable copy", async () => {
    mockedLogin.mockRejectedValueOnce(
      new ApiClientError("An unexpected error occurred.", {
        status: 500,
        code: "internal_error",
        requestId: "req-abc-123",
      })
    );

    renderWithQuery(<LoginPage />);
    fireEvent.change(screen.getByLabelText("Work Email"), {
      target: { value: "alex@example.com" },
    });
    fireEvent.change(screen.getByLabelText("Password"), {
      target: { value: "Enterprise#Pass2026!" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Sign In" }));

    await waitFor(() => {
      expect(
        screen.getByText(
          "Authentication service encountered an unexpected error (HTTP 500, request ID: req-abc-123)."
        )
      ).toBeInTheDocument();
    });
    expect(
      screen.queryByText("Unable to reach authentication service.")
    ).not.toBeInTheDocument();
  });

  it("displays unreachable message only for real network failures", async () => {
    mockedLogin.mockRejectedValueOnce(new TypeError("Failed to fetch"));

    renderWithQuery(<LoginPage />);
    fireEvent.change(screen.getByLabelText("Work Email"), {
      target: { value: "alex@example.com" },
    });
    fireEvent.change(screen.getByLabelText("Password"), {
      target: { value: "Enterprise#Pass2026!" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Sign In" }));

    await waitFor(() => {
      expect(
        screen.getByText("Unable to reach authentication service.")
      ).toBeInTheDocument();
    });
  });

  it("displays 401 API error on login and clears error state when toggling to registration", async () => {
    mockedLogin.mockRejectedValueOnce(
      new ApiClientError("Invalid email or password.", {
        status: 401,
        code: "unauthorized",
      })
    );

    renderWithQuery(<LoginPage />);
    fireEvent.change(screen.getByLabelText("Work Email"), {
      target: { value: "alex@example.com" },
    });
    fireEvent.change(screen.getByLabelText("Password"), {
      target: { value: "Wrong#Pass2026!" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Sign In" }));

    expect(await screen.findByText("Invalid email or password.")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Need an account? Register here" }));
    expect(screen.queryByText("Invalid email or password.")).not.toBeInTheDocument();
  });
});
