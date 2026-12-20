import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import type { ReactElement } from "react";

import FinanceOverviewPage from "@/app/(dashboard)/finance/page";
import ChartOfAccountsPage from "@/app/(dashboard)/finance/coa/page";
import JournalDetailPage from "@/app/(dashboard)/finance/journals/[id]/page";
import JournalsPage from "@/app/(dashboard)/finance/journals/page";
import FiscalPeriodsPage from "@/app/(dashboard)/finance/periods/page";
import FinancialReportsPage from "@/app/(dashboard)/finance/reports/page";
import OrganizationsSettingsPage from "@/app/(dashboard)/settings/organizations/page";
import {
  ALL_FINANCE_PERMISSION_CODES,
  computeJournalTotalsExact,
  FINANCE_PERMS,
  formatCents,
  MAX_JOURNAL_TOTAL_CENTS,
  MAX_LINE_AMOUNT_CENTS,
  parseMoneyToCents,
} from "@/components/finance/finance-helpers";
import { FinanceRouteGuard } from "@/components/finance/finance-route-guard";
import { AppShell } from "@/components/layout/app-shell";
import { useAuth } from "@/hooks/use-auth";
import { financeQueryKeys } from "@/hooks/use-finance";
import fixtures from "@/tests/fixtures/finance-3c-payloads.json";
import type { JournalEntryDetailRead } from "@/types/finance";

const mockPush = jest.fn();
const mockReplace = jest.fn();
let mockParams: Record<string, string> = { id: "je-draft-1" };

jest.mock("next/navigation", () => ({
  useRouter: () => ({ replace: mockReplace, push: mockPush }),
  usePathname: () => "/finance",
  useSearchParams: () => new URLSearchParams(),
  useParams: () => mockParams,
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

function jsonResponse(body: unknown, status = 200): Response {
  return {
    ok: status < 400,
    status,
    headers: new Headers({ "content-type": "application/json" }),
    json: async () => body,
    text: async () => JSON.stringify(body),
  } as Response;
}

function csvResponse(csvText: string, status = 200): Response {
  return {
    ok: status < 400,
    status,
    headers: new Headers({ "content-type": "text/csv" }),
    json: async () => {
      throw new Error("not json");
    },
    text: async () => csvText,
  } as unknown as Response;
}

function renderWithAuth(
  element: ReactElement,
  permissions: string[],
  options: { orgId?: string | null; membershipId?: string } = {}
) {
  const orgId = options.orgId === undefined ? "org-1" : options.orgId;
  const membershipId = options.membershipId ?? "mem-admin-1";
  const permSet = new Set(permissions);
  mockedUseAuth.mockReturnValue({
    context: {
      user: {
        id: "u1",
        email: "finance@acme.test",
        status: "active",
        is_email_verified: true,
        last_login_at: null,
        created_at: "2026-12-16T00:00:00Z",
        profile: {
          id: "p1",
          user_id: "u1",
          full_name: "Finance User",
          display_name: null,
          phone: null,
          job_title: null,
          avatar_url: null,
          preferences: {},
        },
      },
      session_id: "s1",
      active_organization: orgId
        ? {
            id: orgId,
            name: "Acme Org",
            slug: "acme",
            status: "active",
            industry: null,
            membership_id: membershipId,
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
  return {
    client,
    ...render(<QueryClientProvider client={client}>{element}</QueryClientProvider>),
  };
}

function makeDraftJournal(overrides: Partial<JournalEntryDetailRead> = {}): JournalEntryDetailRead {
  return {
    id: "je-draft-1",
    entry_number: "JE-2026-000010",
    fiscal_period_id: "p-2026-04",
    fiscal_period_code: "2026-04",
    posting_date: "2026-04-15",
    status: "draft",
    currency: "INR",
    total_debit: "100.00",
    total_credit: "100.00",
    is_balanced: true,
    line_count: 2,
    description: "Office supplies purchase",
    reference: "REF-10",
    source_module: "manual",
    source_type: null,
    source_id: null,
    source_event: null,
    creator_membership_id: "mem-other-creator",
    posted_at: null,
    posted_by_membership_id: null,
    reverses_entry_id: null,
    reversed_by_entry_id: null,
    closed_period_override_reason: null,
    notes: "Initial draft note",
    version: 1,
    created_at: "2026-12-20T00:00:00Z",
    updated_at: "2026-12-20T00:00:00Z",
    lines: [
      {
        id: "l1",
        line_number: 1,
        account_id: "acc-5900",
        account_code: "5900",
        account_name: "Miscellaneous Expense",
        account_type: "expense",
        branch_id: null,
        currency: "INR",
        debit_amount: "100.00",
        credit_amount: "0.00",
        memo: "Pens",
        partner_type: null,
        partner_id: null,
      },
      {
        id: "l2",
        line_number: 2,
        account_id: "acc-1110",
        account_code: "1110",
        account_name: "Cash on Hand",
        account_type: "asset",
        branch_id: null,
        currency: "INR",
        debit_amount: "0.00",
        credit_amount: "100.00",
        memo: "Paid cash",
        partner_type: null,
        partner_id: null,
      },
    ],
    ...overrides,
  };
}

const LEAF_ACCOUNTS_RESPONSE = {
  items: [
    {
      ...fixtures.AccountList.items[2],
      id: "acc-1110",
      code: "1110",
      name: "Cash on Hand",
    },
    {
      ...fixtures.AccountList.items[fixtures.AccountList.items.length - 1],
      id: "acc-5900",
      code: "5900",
      name: "Miscellaneous Expense",
    },
  ],
  meta: { total: 2, limit: 200, offset: 0 },
};

describe("Finance 3C frontend workflows, RBAC, exact math, and isolation", () => {
  beforeEach(() => {
    mockParams = { id: "je-draft-1" };
    jest.clearAllMocks();
  });

  afterEach(() => {
    globalThis.fetch = originalFetch;
  });

  // 1. Exact decimal arithmetic & overflow bounds
  describe("exact BigInt minor-unit decimal arithmetic", () => {
    it("avoids floating-point drift on 0.10 + 0.20 = 0.30", () => {
      const summary = computeJournalTotalsExact([
        { debit_amount: "0.10", credit_amount: "0.00" },
        { debit_amount: "0.20", credit_amount: "0.00" },
        { debit_amount: "0.00", credit_amount: "0.30" },
      ]);
      expect(summary.totalDebit).toBe("0.30");
      expect(summary.totalCredit).toBe("0.30");
      expect(summary.difference).toBe("0.00");
      expect(summary.isBalanced).toBe(true);
      expect(summary.hasInvalidAmount).toBe(false);
      expect(summary.hasLineOverflow).toBe(false);
      expect(summary.hasTotalOverflow).toBe(false);
      expect(summary.hasDualOrZeroLine).toBe(false);
    });

    it("detects line amount overflow, journal total overflow, invalid decimals, and dual/zero lines", () => {
      expect(parseMoneyToCents("12.345")).toBeNull();
      expect(parseMoneyToCents("-5.00")).toBeNull();
      expect(parseMoneyToCents("abc")).toBeNull();
      expect(formatCents(BigInt(-150))).toBe("-1.50");

      const lineOverflow = computeJournalTotalsExact([
        { debit_amount: "10000000000000.00", credit_amount: "0" },
        { debit_amount: "0", credit_amount: "10000000000000.00" },
      ]);
      expect(lineOverflow.hasLineOverflow).toBe(true);
      expect(lineOverflow.isBalanced).toBe(false);

      const overTotalLines = Array.from({ length: 101 }, () => ({
        debit_amount: "9999999999999.99",
        credit_amount: "0",
      }));
      const totalOverflow = computeJournalTotalsExact(overTotalLines);
      expect(totalOverflow.totalDebitCents > MAX_JOURNAL_TOTAL_CENTS).toBe(true);
      expect(totalOverflow.hasTotalOverflow).toBe(true);
      expect(totalOverflow.hasLineOverflow).toBe(false);
      expect(MAX_LINE_AMOUNT_CENTS < MAX_JOURNAL_TOTAL_CENTS).toBe(true);

      const dualLine = computeJournalTotalsExact([
        { debit_amount: "10.00", credit_amount: "10.00" },
        { debit_amount: "0", credit_amount: "0" },
      ]);
      expect(dualLine.hasDualOrZeroLine).toBe(true);
      expect(dualLine.isBalanced).toBe(false);

      const invalidLine = computeJournalTotalsExact([
        { debit_amount: "10.123", credit_amount: "0" },
        { debit_amount: "0", credit_amount: "10.123" },
      ]);
      expect(invalidLine.hasInvalidAmount).toBe(true);
      expect(invalidLine.isBalanced).toBe(false);
    });
  });

  // 2. RBAC & default role denial + custom roles
  describe("RBAC sidebar gating and route guards", () => {
    it("exports exactly 16 distinct Finance 3C permission codes", () => {
      expect(new Set(ALL_FINANCE_PERMISSION_CODES).size).toBe(16);
    });

    it.each([
      ["Sales Manager", ["crm:accounts:read", "sales:orders:read", "sales:orders:approve"]],
      ["Sales Rep", ["crm:leads:read", "sales:orders:create"]],
      ["Read-Only", ["crm:accounts:read", "inventory:stock:read", "procurement:orders:read"]],
      ["Member", []],
    ])("denies all Finance navigation and routes for default %s role", (_role, perms) => {
      renderWithAuth(
        <AppShell>
          <FinanceRouteGuard
            anyPermissions={ALL_FINANCE_PERMISSION_CODES}
            title="Finance Overview"
          >
            <div>Secret GL</div>
          </FinanceRouteGuard>
        </AppShell>,
        perms
      );
      expect(screen.queryByRole("link", { name: "Chart of Accounts" })).not.toBeInTheDocument();
      expect(screen.queryByRole("link", { name: "Journal Entries" })).not.toBeInTheDocument();
      expect(screen.queryByRole("link", { name: "Financial Reports" })).not.toBeInTheDocument();
      expect(screen.queryByText("Secret GL")).not.toBeInTheDocument();
      expect(screen.getByText(/you do not have access to this finance view/i)).toBeInTheDocument();
      expect(screen.queryByText(/crm view/i)).not.toBeInTheDocument();
    });

    it("supports custom roles with finance:reports:read only", () => {
      renderWithAuth(
        <AppShell>
          <div>Body</div>
        </AppShell>,
        [FINANCE_PERMS.REPORTS_READ]
      );
      expect(screen.getByRole("link", { name: "Financial Reports" })).toBeInTheDocument();
      expect(screen.queryByRole("link", { name: "Chart of Accounts" })).not.toBeInTheDocument();
      expect(screen.queryByRole("link", { name: "Fiscal Periods" })).not.toBeInTheDocument();
      expect(screen.queryByRole("link", { name: "Journal Entries" })).not.toBeInTheDocument();
    });

    it("supports custom roles with finance:journals:read and create (no post/export/settings)", () => {
      renderWithAuth(
        <AppShell>
          <div>Body</div>
        </AppShell>,
        [FINANCE_PERMS.JOURNALS_READ, FINANCE_PERMS.JOURNALS_CREATE]
      );
      expect(screen.getByRole("link", { name: "Journal Entries" })).toBeInTheDocument();
      expect(screen.queryByRole("link", { name: "Financial Reports" })).not.toBeInTheDocument();
    });
  });

  // 3. Tenant-scoped query keys
  describe("tenant-scoped query key isolation", () => {
    it("roots every finance query key under ['finance', tenantId, ...]", () => {
      const a = financeQueryKeys.journals("org-a", { status: "draft" });
      const b = financeQueryKeys.journals("org-b", { status: "draft" });
      expect(a[0]).toBe("finance");
      expect(a[1]).toBe("org-a");
      expect(b[1]).toBe("org-b");
      expect(a).not.toEqual(b);

      expect(financeQueryKeys.settings(null)).toEqual(["finance", "none", "settings"]);
      expect(financeQueryKeys.accounts("org-a")[1]).toBe("org-a");
      expect(financeQueryKeys.fiscalYears("org-a")[1]).toBe("org-a");
      expect(financeQueryKeys.periods("org-a")[1]).toBe("org-a");
      expect(financeQueryKeys.journalDetail("org-a", "je-1")[1]).toBe("org-a");
      expect(financeQueryKeys.trialBalance("org-a", { to_date: "2026-04-30" })[1]).toBe("org-a");
      expect(
        financeQueryKeys.generalLedger("org-a", {
          account_id: "a1",
          from_date: "2026-04-01",
          to_date: "2026-04-30",
        })[1]
      ).toBe("org-a");
      expect(
        financeQueryKeys.profitAndLoss("org-a", {
          from_date: "2026-04-01",
          to_date: "2026-04-30",
        })[1]
      ).toBe("org-a");
      expect(financeQueryKeys.balanceSheet("org-a", "2026-04-30")[1]).toBe("org-a");
    });
  });

  // 4. Initialization Wizard & Finance Policy Card
  describe("initialization wizard and Organization Settings Finance Policy", () => {
    it("initializes Finance with INR, April start, SMB COA checkbox, ConfirmDialog, and Idempotency-Key", async () => {
      const calls: Array<{ url: string; method: string; headers: Headers; body: string | null }> = [];
      globalThis.fetch = jest.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        const method = init?.method ?? "GET";
        const headers = new Headers(init?.headers);
        calls.push({ url, method, headers, body: init?.body ? String(init.body) : null });

        if (url.includes("/finance/settings") && method === "GET") {
          return jsonResponse({
            gl_functional_currency: null,
            gl_initialized_at: null,
            gl_posting_enabled: false,
            allow_self_posting_journal: false,
            fiscal_year_start_month: 1,
            accounting_basis: "accrual",
            has_fiscal_years: false,
            has_posted_journals: false,
          });
        }
        if (url.includes("/finance/initialize") && method === "POST") {
          return jsonResponse(fixtures.FinanceInitializeResponse, 201);
        }
        return jsonResponse({});
      }) as typeof fetch;

      renderWithAuth(<FinanceOverviewPage />, [
        FINANCE_PERMS.SETTINGS_READ,
        FINANCE_PERMS.ACCOUNTS_MANAGE,
        FINANCE_PERMS.PERIODS_MANAGE,
      ]);

      await waitFor(() => {
        expect(screen.getByText(/no automatic historical postings/i)).toBeInTheDocument();
      });

      fireEvent.change(screen.getByLabelText("Functional GL Currency"), {
        target: { value: "INR" },
      });
      fireEvent.change(screen.getByLabelText("Fiscal Year Start Month"), {
        target: { value: "4" },
      });
      fireEvent.change(screen.getByLabelText("Initial Fiscal Year"), {
        target: { value: "2026" },
      });
      fireEvent.click(screen.getByRole("button", { name: "Initialize Finance GL" }));

      const dialog = await screen.findByRole("dialog");
      fireEvent.click(within(dialog).getByRole("button", { name: /initialize/i }));

      await waitFor(() => {
        const postCall = calls.find((c) => c.url.includes("/finance/initialize") && c.method === "POST");
        expect(postCall).toBeDefined();
        expect(postCall?.headers.get("Idempotency-Key")).toBeTruthy();
        expect(JSON.parse(postCall?.body ?? "{}")).toMatchObject({
          functional_currency: "INR",
          fiscal_year_start_month: 4,
          initial_fiscal_year_start_year: 2026,
          seed_coa_template: true,
        });
      });
    });

    it("renders Finance Policy card with locked currency/FY month post-init and self-posting confirmation warning", async () => {
      const patchBodies: Array<Record<string, unknown>> = [];
      globalThis.fetch = jest.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        const method = init?.method ?? "GET";
        if (url.includes("/organizations/current/settings") && method === "GET") {
          return jsonResponse({
            organization_id: "org-1",
            allow_negative_stock: false,
            allow_self_approval_procurement: false,
            default_over_receipt_tolerance_pct: "0.00",
            gl_functional_currency: "INR",
            gl_initialized_at: "2026-12-20T00:00:00Z",
            gl_posting_enabled: true,
            allow_self_posting_journal: false,
            fiscal_year_start_month: 4,
            accounting_basis: "accrual",
          });
        }
        if (url.includes("/organizations/current/settings") && method === "PATCH") {
          const body = JSON.parse(String(init?.body ?? "{}")) as Record<string, unknown>;
          patchBodies.push(body);
          return jsonResponse({
            organization_id: "org-1",
            allow_negative_stock: false,
            allow_self_approval_procurement: false,
            default_over_receipt_tolerance_pct: "0.00",
            gl_functional_currency: "INR",
            gl_initialized_at: "2026-12-20T00:00:00Z",
            gl_posting_enabled: true,
            allow_self_posting_journal: Boolean(body.allow_self_posting_journal),
            fiscal_year_start_month: 4,
            accounting_basis: "accrual",
          });
        }
        return jsonResponse({ items: [], meta: { total: 0, limit: 50, offset: 0 } });
      }) as typeof fetch;

      renderWithAuth(<OrganizationsSettingsPage />, ["organizations:settings:update"]);

      await waitFor(() => {
        expect(screen.getByText("Finance Policy")).toBeInTheDocument();
        expect(screen.getByText("INR")).toBeInTheDocument();
      });
      expect(screen.getByLabelText("Fiscal year start month")).toBeDisabled();
      expect(screen.getByRole("button", { name: "Save month" })).toBeDisabled();
      expect(screen.getByText(/accrual only/i)).toBeInTheDocument();

      fireEvent.click(screen.getByRole("switch", { name: "Enable self-posting" }));
      const dialog = await screen.findByRole("dialog");
      expect(within(dialog).getByText("Enable journal self-posting?")).toBeInTheDocument();
      fireEvent.click(within(dialog).getByRole("button", { name: "Enable self-posting" }));

      await waitFor(() => {
        expect(patchBodies).toContainEqual({ allow_self_posting_journal: true });
      });
    });
  });

  // 5. Journals: unbalanced blocking, SoD, immutability, reversal link, 409 reload/reset
  describe("Journal entry lifecycle, SoD, immutability, and 409 recovery", () => {
    it("disables Post Entry when draft journal is unbalanced", async () => {
      const unbalanced = makeDraftJournal({
        total_debit: "100.00",
        total_credit: "80.00",
        is_balanced: false,
        lines: [
          {
            ...makeDraftJournal().lines[0]!,
            debit_amount: "100.00",
            credit_amount: "0.00",
          },
          {
            ...makeDraftJournal().lines[1]!,
            debit_amount: "0.00",
            credit_amount: "80.00",
          },
        ],
      });
      globalThis.fetch = jest.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url.includes("/finance/journals/je-draft-1")) return jsonResponse(unbalanced);
        if (url.includes("/finance/accounts")) return jsonResponse(LEAF_ACCOUNTS_RESPONSE);
        if (url.includes("/finance/settings")) return jsonResponse(fixtures.FinanceSettingsRead);
        return jsonResponse({});
      }) as typeof fetch;

      renderWithAuth(<JournalDetailPage />, [
        FINANCE_PERMS.JOURNALS_READ,
        FINANCE_PERMS.JOURNALS_UPDATE,
        FINANCE_PERMS.JOURNALS_POST,
        FINANCE_PERMS.ACCOUNTS_READ,
        FINANCE_PERMS.SETTINGS_READ,
      ]);

      await waitFor(() => {
        expect(screen.getByRole("button", { name: "Post Entry" })).toBeDisabled();
      });
      expect(screen.getByText(/Unbalanced/i)).toBeInTheDocument();
    });

    it("blocks self-posting in UI when creator matches actor and allow_self_posting_journal is false", async () => {
      const selfCreated = makeDraftJournal({ creator_membership_id: "mem-admin-1" });
      globalThis.fetch = jest.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url.includes("/finance/journals/je-draft-1")) return jsonResponse(selfCreated);
        if (url.includes("/finance/accounts")) return jsonResponse(LEAF_ACCOUNTS_RESPONSE);
        if (url.includes("/finance/settings")) {
          return jsonResponse({
            ...fixtures.FinanceSettingsRead,
            allow_self_posting_journal: false,
          });
        }
        return jsonResponse({});
      }) as typeof fetch;

      renderWithAuth(
        <JournalDetailPage />,
        [
          FINANCE_PERMS.JOURNALS_READ,
          FINANCE_PERMS.JOURNALS_POST,
          FINANCE_PERMS.ACCOUNTS_READ,
          FINANCE_PERMS.SETTINGS_READ,
        ],
        { membershipId: "mem-admin-1" }
      );

      await waitFor(() => {
        expect(screen.getByText(/you created this draft and cannot post it yourself/i)).toBeInTheDocument();
      });
      expect(screen.getByRole("button", { name: "Post Entry" })).toBeDisabled();
    });

    it("renders immutable banner and reciprocal reversal link for reversed journal without edit/delete controls", async () => {
      mockParams = { id: "b7787223-85d0-40c9-a92e-7f75c479ee68" };
      const reversedEntry: JournalEntryDetailRead = {
        ...(fixtures.JournalEntryDetailRead as unknown as JournalEntryDetailRead),
        id: "b7787223-85d0-40c9-a92e-7f75c479ee68",
        entry_number: "JE-2026-000001",
        status: "reversed",
        reverses_entry_id: null,
        reversed_by_entry_id: "9c408c0b-f2a1-4aa3-81f2-f08beb678746",
      };
      globalThis.fetch = jest.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url.includes("/finance/journals/b7787223")) return jsonResponse(reversedEntry);
        if (url.includes("/finance/accounts")) return jsonResponse(LEAF_ACCOUNTS_RESPONSE);
        if (url.includes("/finance/settings")) return jsonResponse(fixtures.FinanceSettingsRead);
        return jsonResponse({});
      }) as typeof fetch;

      renderWithAuth(<JournalDetailPage />, ALL_FINANCE_PERMISSION_CODES as string[]);

      await waitFor(() => {
        expect(screen.getByText(/permanently immutable/i)).toBeInTheDocument();
      });
      expect(screen.getByRole("link", { name: "View reversal entry" })).toHaveAttribute(
        "href",
        "/finance/journals/9c408c0b-f2a1-4aa3-81f2-f08beb678746"
      );
      expect(screen.queryByRole("button", { name: "Delete Draft" })).not.toBeInTheDocument();
      expect(screen.queryByRole("button", { name: "Save Draft" })).not.toBeInTheDocument();
      expect(screen.queryByRole("button", { name: "Post Entry" })).not.toBeInTheDocument();
      expect(screen.queryByRole("button", { name: "Reverse Entry" })).not.toBeInTheDocument();
    });

    it("clears stale local draft edits and reloads latest version after 409 conflict", async () => {
      let currentDetail = makeDraftJournal({ version: 1, description: "Original description" });
      globalThis.fetch = jest.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        const method = init?.method ?? "GET";
        if (url.includes("/finance/journals/je-draft-1") && method === "GET") {
          return jsonResponse(currentDetail);
        }
        if (url.includes("/finance/journals/je-draft-1") && method === "PATCH") {
          // Simulate concurrent server update before returning 409.
          currentDetail = makeDraftJournal({
            version: 2,
            description: "Server updated description",
          });
          return jsonResponse(
            {
              error: {
                code: "conflict",
                message: "Journal entry was modified concurrently; please reload.",
              },
            },
            409
          );
        }
        if (url.includes("/finance/accounts")) return jsonResponse(LEAF_ACCOUNTS_RESPONSE);
        if (url.includes("/finance/settings")) return jsonResponse(fixtures.FinanceSettingsRead);
        return jsonResponse({});
      }) as typeof fetch;

      renderWithAuth(<JournalDetailPage />, [
        FINANCE_PERMS.JOURNALS_READ,
        FINANCE_PERMS.JOURNALS_UPDATE,
        FINANCE_PERMS.ACCOUNTS_READ,
        FINANCE_PERMS.SETTINGS_READ,
      ]);

      const descInput = await screen.findByLabelText("Description");
      fireEvent.change(descInput, { target: { value: "Stale local edit" } });
      fireEvent.click(screen.getByRole("button", { name: "Save Draft" }));

      const reloadBtn = await screen.findByRole("button", { name: /reload latest/i });
      fireEvent.click(reloadBtn);

      await waitFor(() => {
        expect(screen.getByLabelText("Description")).toHaveValue("Server updated description");
      });
      expect(screen.getByText(/· v2/)).toBeInTheDocument();
    });

    it("shows Journals list CSV export only when finance:journals:export is granted", async () => {
      globalThis.fetch = jest.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url.includes("/finance/journals")) return jsonResponse(fixtures.JournalEntryList);
        if (url.includes("/finance/accounts")) return jsonResponse(LEAF_ACCOUNTS_RESPONSE);
        return jsonResponse({});
      }) as typeof fetch;

      renderWithAuth(<JournalsPage />, [FINANCE_PERMS.JOURNALS_READ]);
      await waitFor(() => {
        expect(screen.getByText("JE-2026-000001")).toBeInTheDocument();
      });
      expect(screen.queryByRole("button", { name: /export csv/i })).not.toBeInTheDocument();
    });
  });

  // 6. Period close conflicts & COA contra/system state
  describe("Fiscal Periods conflicts and Chart of Accounts", () => {
    it("displays 409 period_has_draft_journals error when hard-closing a period with drafts", async () => {
      globalThis.fetch = jest.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        const method = init?.method ?? "GET";
        if (url.includes("/finance/fiscal-years") && method === "GET") {
          return jsonResponse([fixtures.FiscalYearRead]);
        }
        if (url.includes("/hard-close") && method === "POST") {
          return jsonResponse(
            {
              error: {
                code: "period_has_draft_journals",
                message: "Cannot hard-close period while draft journals exist.",
              },
            },
            409
          );
        }
        return jsonResponse({});
      }) as typeof fetch;

      renderWithAuth(<FiscalPeriodsPage />, [
        FINANCE_PERMS.PERIODS_READ,
        FINANCE_PERMS.PERIODS_CLOSE,
      ]);

      await waitFor(() => {
        expect(screen.getByText("April 2026")).toBeInTheDocument();
      });

      const hardCloseButtons = screen.getAllByRole("button", { name: "Hard Close" });
      fireEvent.click(hardCloseButtons[0]!);
      const dialog = await screen.findByRole("dialog");
      fireEvent.click(within(dialog).getByRole("button", { name: /hard close/i }));

      await waitFor(() => {
        expect(screen.getByRole("alert")).toHaveTextContent(/draft journals exist/i);
      });
    });

    it("renders COA hierarchy badges including group, contra, and system accounts", async () => {
      globalThis.fetch = jest.fn(async () => jsonResponse(fixtures.AccountList)) as typeof fetch;

      renderWithAuth(<ChartOfAccountsPage />, [FINANCE_PERMS.ACCOUNTS_READ]);

      await waitFor(() => {
        expect(screen.getByText("Accumulated Depreciation")).toBeInTheDocument();
      });
      expect(screen.getAllByText("Group").length).toBeGreaterThan(0);
      expect(screen.getAllByText("Contra").length).toBeGreaterThan(0);
      expect(screen.getAllByText("System").length).toBeGreaterThan(0);
    });
  });

  // 7. Financial Reports tabs & permission-gated CSV export
  describe("Financial Reports (TB, GL, P&L, Balance Sheet) and CSV export", () => {
    it("renders all 4 report tabs with API-authoritative totals and hides CSV export without finance:reports:export", async () => {
      globalThis.fetch = jest.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url.includes("/finance/reports/trial-balance/export")) {
          return csvResponse("account_code,account_name\n1110,Cash on Hand\n");
        }
        if (url.includes("/finance/reports/trial-balance")) {
          return jsonResponse(fixtures.TrialBalanceReport);
        }
        if (url.includes("/finance/reports/general-ledger")) {
          return jsonResponse(fixtures.GeneralLedgerReport);
        }
        if (url.includes("/finance/reports/profit-and-loss")) {
          return jsonResponse(fixtures.ProfitAndLossReport);
        }
        if (url.includes("/finance/reports/balance-sheet")) {
          return jsonResponse(fixtures.BalanceSheetReport);
        }
        if (url.includes("/finance/accounts")) {
          return jsonResponse(fixtures.AccountList);
        }
        return jsonResponse({});
      }) as typeof fetch;

      renderWithAuth(<FinancialReportsPage />, [
        FINANCE_PERMS.REPORTS_READ,
        FINANCE_PERMS.ACCOUNTS_READ,
      ]);

      await waitFor(() => {
        expect(screen.getByText("Cash on Hand")).toBeInTheDocument();
      });
      expect(screen.queryByRole("button", { name: /export csv/i })).not.toBeInTheDocument();
      expect(screen.getByText(/balanced/i)).toBeInTheDocument();

      // Switch to General Ledger and select an account
      fireEvent.click(screen.getByRole("button", { name: "General Ledger" }));
      const accountSelect = await screen.findByLabelText("GL Account");
      await waitFor(() => {
        expect(within(accountSelect).getByText(/1110/)).toBeInTheDocument();
      });
      fireEvent.change(accountSelect, {
        target: { value: "e09028ae-7f0b-4bd5-80da-cfa046d03c70" },
      });
      await waitFor(() => {
        expect(screen.getByText("JE-2026-000001")).toBeInTheDocument();
      });

      // Switch to Profit & Loss
      fireEvent.click(screen.getByRole("button", { name: "Profit & Loss" }));
      await waitFor(() => {
        expect(screen.getByText("Net Income")).toBeInTheDocument();
      });

      // Switch to Balance Sheet
      fireEvent.click(screen.getByRole("button", { name: "Balance Sheet" }));
      await waitFor(() => {
        expect(screen.getByText(/Prior Years Unclosed Earnings/i)).toBeInTheDocument();
      });
      expect(screen.getByText(/Current Year Net Income/i)).toBeInTheDocument();
    });

    it("shows CSV export button when finance:reports:export is granted", async () => {
      globalThis.fetch = jest.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url.includes("/finance/reports/trial-balance")) {
          return jsonResponse(fixtures.TrialBalanceReport);
        }
        if (url.includes("/finance/accounts")) {
          return jsonResponse(fixtures.AccountList);
        }
        return jsonResponse({});
      }) as typeof fetch;

      renderWithAuth(<FinancialReportsPage />, [
        FINANCE_PERMS.REPORTS_READ,
        FINANCE_PERMS.REPORTS_EXPORT,
        FINANCE_PERMS.ACCOUNTS_READ,
      ]);

      await waitFor(() => {
        expect(screen.getByRole("button", { name: /export csv/i })).toBeInTheDocument();
      });
    });
  });
});
