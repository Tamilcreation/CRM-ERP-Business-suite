import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import type { ReactElement } from "react";

import CrmAccountsPage from "@/app/(dashboard)/crm/accounts/page";
import CrmContactsPage from "@/app/(dashboard)/crm/contacts/page";
import { AUTH_QUERY_KEY, useAuth } from "@/hooks/use-auth";
import type { AuthContextResponse } from "@/types/api";
import type { CrmContact } from "@/types/crm";

jest.mock("next/navigation", () => ({
  useRouter: () => ({ replace: jest.fn(), push: jest.fn() }),
  usePathname: () => "/crm/accounts",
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
      email: "admin@acme.test",
      status: "active",
      is_email_verified: true,
      last_login_at: null,
      created_at: "2026-12-11T00:00:00Z",
      profile: {
        id: "p1",
        user_id: "u1",
        full_name: "Admin",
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

describe("CRM Companies and Contacts pages", () => {
  const originalFetch = globalThis.fetch;

  afterEach(() => {
    globalThis.fetch = originalFetch;
    document.cookie = "bs_csrf_token=; expires=Thu, 01 Jan 1970 00:00:00 GMT; path=/";
    jest.restoreAllMocks();
  });

  it("displays blocking contacts/deals message on 409 when deleting a company", async () => {
    document.cookie = "bs_csrf_token=csrf-acc; path=/";
    const fetchMock = jest.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.includes("/crm/tags")) {
        return { ok: true, status: 200, json: async () => [] } as Response;
      }
      if (url.endsWith("/crm/accounts/acc-1") && init?.method === "DELETE") {
        return {
          ok: false,
          status: 409,
          json: async () => ({
            error: {
              code: "conflict",
              message: "Cannot delete account while it has 2 active contact(s).",
            },
          }),
        } as Response;
      }
      if (url.includes("/crm/accounts")) {
        return {
          ok: true,
          status: 200,
          json: async () => ({
            items: [
              {
                id: "acc-1",
                tenant_id: "org-1",
                owner_membership_id: "mem-1",
                branch_id: null,
                name: "Northwind Corp",
                industry: "Logistics",
                website: null,
                phone: null,
                billing_address: {},
                annual_revenue: null,
                currency: "USD",
                status: "active",
                created_at: "2026-12-11T00:00:00Z",
                updated_at: "2026-12-11T00:00:00Z",
              },
            ],
            meta: { total: 1, limit: 20, offset: 0 },
          }),
        } as Response;
      }
      throw new Error(`Unexpected URL: ${url}`);
    });
    globalThis.fetch = fetchMock as unknown as typeof fetch;

    renderWithClient(<CrmAccountsPage />, [
      "crm:accounts:read",
      "crm:accounts:delete",
    ]);

    await waitFor(() => {
      expect(screen.getByText("Northwind Corp")).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole("button", { name: "Delete Northwind Corp" }));
    const dialog = screen.getByRole("dialog", { name: "Delete company" });
    fireEvent.click(within(dialog).getByRole("button", { name: "Delete" }));

    await waitFor(() => {
      expect(
        screen.getByText("Cannot delete account while it has 2 active contact(s).")
      ).toBeInTheDocument();
    });
  });

  it("lists contacts and allows creating a new contact", async () => {
    document.cookie = "bs_csrf_token=csrf-con; path=/";
    const contacts: CrmContact[] = [
      {
        id: "con-1",
        tenant_id: "org-1",
        account_id: "acc-1",
        owner_membership_id: "mem-1",
        first_name: "Casey",
        last_name: "Jones",
        email: "casey@northwind.test",
        phone: null,
        job_title: "VP Sales",
        is_primary: true,
        created_at: "2026-12-11T00:00:00Z",
        updated_at: "2026-12-11T00:00:00Z",
      },
    ];

    const fetchMock = jest.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.includes("/crm/tags")) {
        return { ok: true, status: 200, json: async () => [] } as Response;
      }
      if (url.includes("/crm/accounts")) {
        return {
          ok: true,
          status: 200,
          json: async () => ({
            items: [{ id: "acc-1", name: "Northwind Corp" }],
            meta: { total: 1, limit: 100, offset: 0 },
          }),
        } as Response;
      }
      if (url.endsWith("/crm/contacts") && init?.method === "POST") {
        const created = {
          id: "con-2",
          tenant_id: "org-1",
          account_id: null,
          owner_membership_id: "mem-1",
          first_name: "Dana",
          last_name: "Scully",
          email: "dana@northwind.test",
          phone: null,
          job_title: null,
          is_primary: false,
          created_at: "2026-12-11T00:00:00Z",
          updated_at: "2026-12-11T00:00:00Z",
        };
        contacts.push(created);
        return { ok: true, status: 201, json: async () => created } as Response;
      }
      if (url.includes("/crm/contacts")) {
        return {
          ok: true,
          status: 200,
          json: async () => ({
            items: contacts,
            meta: { total: contacts.length, limit: 20, offset: 0 },
          }),
        } as Response;
      }
      throw new Error(`Unexpected URL: ${url}`);
    });
    globalThis.fetch = fetchMock as unknown as typeof fetch;

    renderWithClient(<CrmContactsPage />, [
      "crm:contacts:read",
      "crm:contacts:create",
      "crm:accounts:read",
    ]);

    await waitFor(() => {
      expect(screen.getByText("Casey Jones")).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole("button", { name: "New Contact" }));
    fireEvent.change(screen.getByLabelText("First Name *"), {
      target: { value: "Dana" },
    });
    fireEvent.change(screen.getByLabelText("Last Name *"), {
      target: { value: "Scully" },
    });
    fireEvent.change(screen.getByLabelText("Email"), {
      target: { value: "dana@northwind.test" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Save Contact" }));

    await waitFor(() => {
      expect(screen.getByText("Contact created.")).toBeInTheDocument();
    });
  });

  it("renders Contacts loading skeleton, empty state with New Contact action, error Retry, and ConfirmDialog delete", async () => {
    document.cookie = "bs_csrf_token=csrf-con-del; path=/";
    let phase: "error" | "empty" | "populated" = "error";
    let resolveInitial!: (value: Response) => void;
    const initialPromise = new Promise<Response>((resolve) => {
      resolveInitial = resolve;
    });

    const fetchMock = jest.fn<Promise<Response>, [RequestInfo | URL, RequestInit?]>(async (input, init) => {
      const url = String(input);
      if (url.includes("/crm/tags")) {
        return { ok: true, status: 200, json: async () => [] } as Response;
      }
      if (url.includes("/crm/accounts")) {
        return { ok: true, status: 200, json: async () => ({ items: [], meta: { total: 0 } }) } as Response;
      }
      if (url.endsWith("/crm/contacts/con-9") && init?.method === "DELETE") {
        return { ok: true, status: 204, json: async () => null } as Response;
      }
      if (url.includes("/crm/contacts")) {
        if (fetchMock.mock.calls.filter(([u]) => String(u).includes("/crm/contacts")).length === 1) {
          return initialPromise;
        }
        if (phase === "error") {
          return {
            ok: false,
            status: 500,
            json: async () => ({ error: { code: "error", message: "Contacts backend unavailable" } }),
          } as Response;
        }
        if (phase === "empty") {
          return { ok: true, status: 200, json: async () => ({ items: [], meta: { total: 0, limit: 20, offset: 0 } }) } as Response;
        }
        return {
          ok: true,
          status: 200,
          json: async () => ({
            items: [
              {
                id: "con-9",
                tenant_id: "org-1",
                account_id: null,
                owner_membership_id: "mem-1",
                first_name: "Sam",
                last_name: "Rivera",
                email: "sam@rivera.test",
                phone: null,
                job_title: null,
                is_primary: false,
                created_at: "2026-12-11T00:00:00Z",
                updated_at: "2026-12-11T00:00:00Z",
              },
            ],
            meta: { total: 1, limit: 20, offset: 0 },
          }),
        } as Response;
      }
      throw new Error(`Unexpected URL: ${url}`);
    });
    globalThis.fetch = fetchMock as unknown as typeof fetch;

    renderWithClient(<CrmContactsPage />, [
      "crm:contacts:read",
      "crm:contacts:create",
      "crm:contacts:delete",
    ]);

    expect(screen.getByLabelText("Loading contacts")).toHaveAttribute("aria-busy", "true");

    resolveInitial({
      ok: false,
      status: 500,
      json: async () => ({ error: { code: "error", message: "Contacts backend unavailable" } }),
    } as Response);

    expect(await screen.findByText("Contacts backend unavailable")).toBeInTheDocument();
    expect(screen.queryByText("Something went wrong")).not.toBeInTheDocument();

    phase = "empty";
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(await screen.findByText("No contacts found")).toBeInTheDocument();
    expect(screen.getAllByRole("button", { name: "New Contact" }).length).toBeGreaterThanOrEqual(1);

    phase = "populated";
    fireEvent.change(screen.getByLabelText("Search Contacts"), { target: { value: "Sam" } });
    fireEvent.click(screen.getByRole("button", { name: "Search contacts" }));
    expect(await screen.findByText("Sam Rivera")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Delete Sam Rivera" }));
    const confirmModal = screen.getByRole("dialog", { name: "Delete contact" });
    fireEvent.click(within(confirmModal).getByRole("button", { name: "Cancel" }));
    expect(fetchMock.mock.calls.some(([, init]) => init?.method === "DELETE")).toBe(false);

    fireEvent.click(screen.getByRole("button", { name: "Delete Sam Rivera" }));
    fireEvent.click(within(screen.getByRole("dialog", { name: "Delete contact" })).getByRole("button", { name: "Delete" }));
    expect(await screen.findByText('Deleted contact "Sam Rivera".')).toBeInTheDocument();
  });

  it("renders Companies loading skeleton, empty state with New Company action, and error state with Retry", async () => {
    let phase: "error" | "empty" = "error";
    let resolveInitial!: (value: Response) => void;
    const initialPromise = new Promise<Response>((resolve) => {
      resolveInitial = resolve;
    });

    const fetchMock = jest.fn<Promise<Response>, [RequestInfo | URL, RequestInit?]>(async (input) => {
      const url = String(input);
      if (url.includes("/crm/tags")) return { ok: true, status: 200, json: async () => [] } as Response;
      if (url.includes("/crm/accounts")) {
        if (fetchMock.mock.calls.filter(([u]) => String(u).includes("/crm/accounts")).length === 1) {
          return initialPromise;
        }
        if (phase === "error") {
          return {
            ok: false,
            status: 500,
            json: async () => ({ error: { code: "error", message: "Companies service unreachable" } }),
          } as Response;
        }
        return { ok: true, status: 200, json: async () => ({ items: [], meta: { total: 0, limit: 20, offset: 0 } }) } as Response;
      }
      throw new Error(`Unexpected URL: ${url}`);
    });
    globalThis.fetch = fetchMock as unknown as typeof fetch;

    renderWithClient(<CrmAccountsPage />, ["crm:accounts:read", "crm:accounts:create"]);

    expect(screen.getByLabelText("Loading companies")).toHaveAttribute("aria-busy", "true");
    resolveInitial({
      ok: false,
      status: 500,
      json: async () => ({ error: { code: "error", message: "Companies service unreachable" } }),
    } as Response);

    expect(await screen.findByText("Companies service unreachable")).toBeInTheDocument();
    expect(screen.queryByText("Something went wrong")).not.toBeInTheDocument();

    phase = "empty";
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(await screen.findByText("No companies found")).toBeInTheDocument();
    expect(screen.getAllByRole("button", { name: "New Company" }).length).toBeGreaterThanOrEqual(1);
  });
});
