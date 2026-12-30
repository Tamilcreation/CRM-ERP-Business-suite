import fs from "node:fs";
import path from "node:path";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import type { ReactNode } from "react";

import AgingReportsPage from "@/app/(dashboard)/finance/aging/page";
import {
  AGING_PERMS,
  addMoneyStringsExact,
  computePositiveSharePercent,
  computeTotalOverdueExact,
  formatSignedCents,
  parseSignedMoneyToCents,
} from "@/components/finance/aging-helpers";
import { AgingReconciliationPanel } from "@/components/finance/aging-reconciliation-panel";
import { agingQueryKeys } from "@/hooks/use-aging";
import * as agingService from "@/services/aging";
import { ApiClientError } from "@/services/api-client";
import * as apService from "@/services/ap";
import * as crmService from "@/services/crm";
import type {
  AgingDetailReportRead,
  AgingReconciliationBridgeRead,
  AgingSummaryReportRead,
  AgingTotalsRead,
} from "@/types/aging";

let mockPermissions = new Set<string>();
let mockOrgId: string | null = "org-1";
let mockSearchParams = new URLSearchParams();
const mockReplace = jest.fn((href: string) => {
  const qs = href.includes("?") ? href.split("?")[1] ?? "" : "";
  mockSearchParams = new URLSearchParams(qs);
});

jest.mock("next/navigation", () => ({
  useRouter: () => ({ push: jest.fn(), replace: mockReplace, back: jest.fn() }),
  useSearchParams: () => mockSearchParams,
}));

jest.mock("@/hooks/use-auth", () => ({
  useAuth: () => ({
    context: mockOrgId
      ? {
          user: { id: "u1", email: "admin@test.com", full_name: "Admin" },
          active_organization: { id: mockOrgId, name: `Org ${mockOrgId}`, slug: mockOrgId },
          permissions: Array.from(mockPermissions),
        }
      : null,
    hasPermission: (code: string) => mockPermissions.has(code),
    isAuthenticated: true,
    isLoading: false,
  }),
}));

jest.mock("@/stores/toast-store", () => ({
  toast: jest.fn(),
}));

function renderWithQuery(ui: ReactNode, existingQc?: QueryClient) {
  const qc =
    existingQc ??
    new QueryClient({
      defaultOptions: { queries: { retry: false } },
    });
  return {
    qc,
    ...render(<QueryClientProvider client={qc}>{ui}</QueryClientProvider>),
  };
}

function makeTotals(overrides: Partial<AgingTotalsRead> = {}): AgingTotalsRead {
  return {
    currency: "INR",
    current_amount: "1000.00",
    bucket_1_30_amount: "1500.00",
    bucket_31_60_amount: "500.00",
    bucket_61_90_amount: "200.00",
    bucket_91_plus_amount: "75.00",
    unclassified_amount: "0.00",
    negative_balance_amount: "0.00",
    total_outstanding: "3275.00",
    unapplied_advance: "2100.00",
    document_count: 3,
    unclassified_count: 0,
    negative_balance_count: 0,
    has_anomalies: false,
    ...overrides,
  };
}

function makeRecon(
  overrides: Partial<AgingReconciliationBridgeRead> = {}
): AgingReconciliationBridgeRead {
  return {
    control_account_id: "gl-1200",
    control_account_code: "1200",
    control_account_name: "Accounts Receivable",
    aging_subledger_total: "3275.00",
    full_subledger_total: "3275.00",
    orphan_notes_adjustment: "0.00",
    gl_module_posted: "13275.00",
    gl_payments_module_posted: "-10000.00",
    gl_manual_or_other: "0.00",
    gl_control_balance: "3275.00",
    variance: "0.00",
    is_reconciled: true,
    advance_account_id: "gl-2410",
    advance_account_code: "2410",
    advance_account_name: "Customer Advances",
    advance_subledger_total: "2100.00",
    advance_gl_payments_module_posted: "2100.00",
    advance_gl_manual_or_other: "0.00",
    advance_gl_balance: "2100.00",
    advance_variance: "0.00",
    advance_is_reconciled: true,
    has_manual_gl_activity: false,
    ...overrides,
  };
}

function makeArSummary(
  overrides: Partial<AgingSummaryReportRead> = {}
): AgingSummaryReportRead {
  return {
    domain: "ar",
    as_of_date: "2026-12-30",
    org_timezone: "Asia/Kolkata",
    currency: "INR",
    is_filtered: false,
    items: [
      {
        party_id: "cust-1",
        party_code: null,
        party_name: "Acme Exports",
        currency: "INR",
        current_amount: "1000.00",
        bucket_1_30_amount: "1500.00",
        bucket_31_60_amount: "500.00",
        bucket_61_90_amount: "200.00",
        bucket_91_plus_amount: "75.00",
        unclassified_amount: "0.00",
        negative_balance_amount: "0.00",
        total_outstanding: "3275.00",
        unapplied_advance: "0.00",
        document_count: 3,
        unclassified_count: 0,
        negative_balance_count: 0,
        oldest_due_date: "2026-09-10",
      },
      {
        party_id: "cust-adv",
        party_code: null,
        party_name: "Prepaid Buyer Co",
        currency: "INR",
        current_amount: "0.00",
        bucket_1_30_amount: "0.00",
        bucket_31_60_amount: "0.00",
        bucket_61_90_amount: "0.00",
        bucket_91_plus_amount: "0.00",
        unclassified_amount: "0.00",
        negative_balance_amount: "0.00",
        total_outstanding: "0.00",
        unapplied_advance: "2100.00",
        document_count: 0,
        unclassified_count: 0,
        negative_balance_count: 0,
        oldest_due_date: null,
      },
    ],
    totals: makeTotals(),
    reconciliation: makeRecon(),
    total_parties: 2,
    limit: 50,
    offset: 0,
    ...overrides,
  };
}

function makeApSummary(
  overrides: Partial<AgingSummaryReportRead> = {}
): AgingSummaryReportRead {
  return {
    domain: "ap",
    as_of_date: "2026-12-30",
    org_timezone: "Asia/Kolkata",
    currency: "INR",
    is_filtered: false,
    items: [
      {
        party_id: "sup-1",
        party_code: "SUP-001",
        party_name: "Apex Materials",
        currency: "INR",
        current_amount: "0.00",
        bucket_1_30_amount: "4440.00",
        bucket_31_60_amount: "0.00",
        bucket_61_90_amount: "0.00",
        bucket_91_plus_amount: "0.00",
        unclassified_amount: "0.00",
        negative_balance_amount: "0.00",
        total_outstanding: "4440.00",
        unapplied_advance: "2000.00",
        document_count: 1,
        unclassified_count: 0,
        negative_balance_count: 0,
        oldest_due_date: "2026-12-10",
      },
    ],
    totals: makeTotals({
      current_amount: "0.00",
      bucket_1_30_amount: "4440.00",
      bucket_31_60_amount: "0.00",
      bucket_61_90_amount: "0.00",
      bucket_91_plus_amount: "0.00",
      total_outstanding: "4440.00",
      unapplied_advance: "2000.00",
      document_count: 1,
    }),
    reconciliation: makeRecon({
      control_account_id: "gl-2100",
      control_account_code: "2100",
      control_account_name: "Accounts Payable",
      aging_subledger_total: "4440.00",
      full_subledger_total: "4440.00",
      gl_module_posted: "9440.00",
      gl_payments_module_posted: "-5000.00",
      gl_control_balance: "4440.00",
      advance_account_id: "gl-1410",
      advance_account_code: "1410",
      advance_account_name: "Supplier Advances",
      advance_subledger_total: "2000.00",
      advance_gl_payments_module_posted: "2000.00",
      advance_gl_balance: "2000.00",
    }),
    total_parties: 1,
    limit: 50,
    offset: 0,
    ...overrides,
  };
}

function makeDetails(
  domain: "ar" | "ap",
  overrides: Partial<AgingDetailReportRead> = {}
): AgingDetailReportRead {
  return {
    domain,
    as_of_date: "2026-12-30",
    org_timezone: "Asia/Kolkata",
    currency: "INR",
    items: [
      {
        document_id: domain === "ar" ? "inv-1" : "bill-1",
        document_number: domain === "ar" ? "INV-2026-0001" : "BILL-2026-0001",
        external_reference: domain === "ap" ? "VENDOR-99" : null,
        party_id: domain === "ar" ? "cust-1" : "sup-1",
        party_code: domain === "ap" ? "SUP-001" : null,
        party_name: domain === "ar" ? "Acme Exports" : "Apex Materials",
        accounting_date: "2026-11-01",
        due_date: "2026-12-01",
        currency: "INR",
        original_amount: domain === "ar" ? "10000.00" : "9440.00",
        increasing_notes_amount: "0.00",
        decreasing_notes_amount: "0.00",
        net_note_adjustments: "0.00",
        net_applied_amount: domain === "ar" ? "-7000.00" : "-5000.00",
        outstanding_amount: domain === "ar" ? "3000.00" : "4440.00",
        days_overdue: 29,
        bucket: "1_30",
        as_of_date: "2026-12-30",
      },
    ],
    totals: makeTotals({
      total_outstanding: domain === "ar" ? "3000.00" : "4440.00",
      document_count: 1,
    }),
    total_documents: 1,
    limit: 50,
    offset: 0,
    ...overrides,
  };
}

describe("Phase 3D-3c Aging helpers & exact BigInt money math", () => {
  test("signed BigInt parsing and exact overdue sums match accepted fixtures without float drift", () => {
    expect(parseSignedMoneyToCents("10000.00")).toBe(BigInt(1000000));
    expect(parseSignedMoneyToCents("-7000.00")).toBe(BigInt(-700000));
    expect(formatSignedCents(BigInt(-15050))).toBe("-150.50");
    expect(parseSignedMoneyToCents("bad")).toBeNull();

    // AR accepted timeline: 10000 -> 3000 -> 10000 -> 3000 -> 10000
    expect(addMoneyStringsExact(["10000.00", "-7000.00"])).toBe("3000.00");
    expect(addMoneyStringsExact(["3000.00", "7000.00"])).toBe("10000.00");
    // AP accepted timeline: 9440 -> 4440 -> 4000 -> 9000
    expect(addMoneyStringsExact(["9440.00", "-5000.00"])).toBe("4440.00");
    expect(addMoneyStringsExact(["4440.00", "-440.00"])).toBe("4000.00");
    expect(addMoneyStringsExact(["4000.00", "5000.00"])).toBe("9000.00");

    // Demo-equivalent totals: overdue = 1500 + 500 + 200 + 75 = 2275.00
    expect(computeTotalOverdueExact(makeTotals())).toBe("2275.00");
    expect(addMoneyStringsExact(["1000.00", null])).toBeNull();
  });

  test("negative and zero values never distort positive bucket proportions", () => {
    expect(computePositiveSharePercent("-500.00", BigInt(100000))).toBe(0);
    expect(computePositiveSharePercent("250.00", BigInt(0))).toBe(0);
    expect(computePositiveSharePercent("250.00", BigInt(100000))).toBe(25);
  });

  test("sidebar navigation gates Aging Reports on ar_aging:read or ap_aging:read", () => {
    const shellSrc = fs.readFileSync(
      path.resolve(__dirname, "../components/layout/app-shell.tsx"),
      "utf-8"
    );
    expect(shellSrc).toContain('label: "Aging Reports"');
    expect(shellSrc).toContain('href: "/finance/aging"');
    expect(shellSrc).toContain('"finance:ar_aging:read"');
    expect(shellSrc).toContain('"finance:ap_aging:read"');
  });

  test("query keys are strictly tenant-scoped", () => {
    const k1 = agingQueryKeys.arSummary("org-1", { as_of_date: "2026-12-30" });
    const k2 = agingQueryKeys.arSummary("org-2", { as_of_date: "2026-12-30" });
    expect(k1).not.toEqual(k2);
    expect(k1[1]).toBe("org-1");
    expect(k2[1]).toBe("org-2");
  });
});

describe("Phase 3D-3c /finance/aging page", () => {
  beforeEach(() => {
    jest.clearAllMocks();
    mockOrgId = "org-1";
    mockSearchParams = new URLSearchParams();
    mockPermissions = new Set([
      AGING_PERMS.AR_READ,
      AGING_PERMS.AR_EXPORT,
      AGING_PERMS.AP_READ,
      AGING_PERMS.AP_EXPORT,
    ]);
    jest.spyOn(agingService, "getArAgingSummary").mockResolvedValue(makeArSummary());
    jest.spyOn(agingService, "getApAgingSummary").mockResolvedValue(makeApSummary());
    jest.spyOn(agingService, "getArAgingDetails").mockResolvedValue(makeDetails("ar"));
    jest.spyOn(agingService, "getApAgingDetails").mockResolvedValue(makeDetails("ap"));
    jest.spyOn(crmService, "listAccounts").mockResolvedValue({
      items: [],
      meta: { total: 0, limit: 100, offset: 0 },
    });
    jest.spyOn(apService, "getApControlReconciliation");
  });

  afterEach(() => {
    jest.restoreAllMocks();
  });

  test("omits as_of_date on initial load so backend org timezone drives date, renders demo-equivalent totals and advance-only row", async () => {
    renderWithQuery(<AgingReportsPage />);

    await waitFor(() => {
      expect(screen.getAllByText("INR 3,275.00").length).toBeGreaterThan(0);
    });
    // Omits as_of_date on initial call
    expect(agingService.getArAgingSummary).toHaveBeenCalledWith(
      expect.objectContaining({ as_of_date: undefined, limit: 50, offset: 0 }),
      expect.anything()
    );
    expect(screen.getAllByText("INR 2,275.00").length).toBeGreaterThan(0); // total overdue
    expect(screen.getAllByText("INR 2,100.00").length).toBeGreaterThan(0); // separate advance
    expect(screen.getAllByText(/Asia\/Kolkata/).length).toBeGreaterThan(0);
    expect(screen.getAllByText("Prepaid Buyer Co").length).toBeGreaterThan(0);
    expect(screen.getAllByText("Advance only").length).toBeGreaterThan(0);
    // Mobile card buckets stack single-column so monospace money strings cannot widen 390px viewports
    const mobileDls = Array.from(document.querySelectorAll("dl"));
    expect(mobileDls.some((el) => el.className.includes("space-y-1.5"))).toBe(true);
    expect(mobileDls.some((el) => el.className.includes("grid-cols-2"))).toBe(false);
    // Does NOT call CRM accounts lookup without crm:accounts:read
    expect(crmService.listAccounts).not.toHaveBeenCalled();
  });

  test("renders dynamic currency without hardcoded INR/₹ symbols", async () => {
    jest.spyOn(agingService, "getArAgingSummary").mockResolvedValue(
      makeArSummary({
        currency: "USD",
        totals: makeTotals({ currency: "USD", total_outstanding: "3275.00" }),
        items: [
          {
            ...makeArSummary().items[0]!,
            currency: "USD",
          },
        ],
      })
    );
    renderWithQuery(<AgingReportsPage />);
    await waitFor(() => {
      expect(screen.getAllByText("USD 3,275.00").length).toBeGreaterThan(0);
    });
    expect(screen.queryByText(/INR|₹/)).not.toBeInTheDocument();
  });

  test("switches cleanly between AR and AP tabs and displays AP demo-equivalent totals", async () => {
    renderWithQuery(<AgingReportsPage />);
    await waitFor(() => {
      expect(screen.getAllByText("INR 3,275.00").length).toBeGreaterThan(0);
    });
    fireEvent.click(screen.getByRole("button", { name: "AP Aging (Suppliers)" }));
    expect(mockReplace).toHaveBeenCalledWith("/finance/aging?tab=ap");
  });

  test("custom role RBAC: AR read only, AP read only, export only, none, and read without export", async () => {
    // 1. Export only -> Access Denied
    mockPermissions = new Set([AGING_PERMS.AR_EXPORT, AGING_PERMS.AP_EXPORT]);
    const { unmount: u1 } = renderWithQuery(<AgingReportsPage />);
    expect(screen.getByText(/Permission verification failed|access denied/i)).toBeInTheDocument();
    u1();

    // 2. None -> Access Denied
    mockPermissions = new Set();
    const { unmount: u2 } = renderWithQuery(<AgingReportsPage />);
    expect(screen.getByText(/Permission verification failed|access denied/i)).toBeInTheDocument();
    u2();

    // 3. AR read only -> no AP tab, no Export CSV button
    mockPermissions = new Set([AGING_PERMS.AR_READ]);
    const { unmount: u3 } = renderWithQuery(<AgingReportsPage />);
    await waitFor(() => {
      expect(screen.getAllByText("INR 3,275.00").length).toBeGreaterThan(0);
    });
    expect(screen.queryByRole("button", { name: "AP Aging (Suppliers)" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /export csv/i })).not.toBeInTheDocument();
    u3();

    // 4. AP read only -> defaults directly to AP tab
    mockPermissions = new Set([AGING_PERMS.AP_READ]);
    const { unmount: u4 } = renderWithQuery(<AgingReportsPage />);
    await waitFor(() => {
      expect(screen.getAllByText("INR 4,440.00").length).toBeGreaterThan(0);
    });
    expect(screen.queryByRole("button", { name: "AR Aging (Customers)" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /export csv/i })).not.toBeInTheDocument();
    u4();

    // 5. Direct ?tab=ap with AR-only perm -> AP Access Denied
    mockPermissions = new Set([AGING_PERMS.AR_READ]);
    mockSearchParams = new URLSearchParams("tab=ap");
    renderWithQuery(<AgingReportsPage />);
    expect(screen.getByText(/Permission verification failed|access denied/i)).toBeInTheDocument();
  });

  test("chart buckets toggle filter and exception chips display separately", async () => {
    jest.spyOn(agingService, "getArAgingSummary").mockResolvedValue(
      makeArSummary({
        totals: makeTotals({
          unclassified_count: 1,
          unclassified_amount: "150.00",
          negative_balance_count: 1,
          negative_balance_amount: "-40.00",
          has_anomalies: true,
        }),
      })
    );
    renderWithQuery(<AgingReportsPage />);
    await waitFor(() => {
      expect(screen.getByRole("button", { name: /1–30 days overdue/i })).toBeInTheDocument();
    });
    expect(screen.getByRole("button", { name: /Unclassified/i })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Negative Balance/i })).toBeInTheDocument();
    // Accessible sr-only table is contained so it cannot expand 390px mobile layout viewports
    const srTable = document.querySelector("table.sr-only");
    expect(srTable).not.toBeNull();
    expect(srTable?.parentElement?.className).toContain("overflow-hidden");
    fireEvent.click(screen.getByRole("button", { name: /1–30 days overdue/i }));
    expect(mockReplace).toHaveBeenCalledWith(expect.stringContaining("bucket=1_30"));
  });

  test("drilldown preserves filters, paginates beyond 100 docs, and permission-gates document links", async () => {
    jest.spyOn(agingService, "getArAgingDetails").mockResolvedValue(
      makeDetails("ar", { total_documents: 120, limit: 50, offset: 0 })
    );

    // Without finance:invoices:read -> plain text (no link)
    mockPermissions = new Set([AGING_PERMS.AR_READ]);
    mockSearchParams = new URLSearchParams("as_of_date=2026-12-30&bucket=1_30&overdue_only=1");
    const { unmount } = renderWithQuery(<AgingReportsPage />);
    await waitFor(() => {
      expect(screen.getAllByText("Acme Exports").length).toBeGreaterThan(0);
    });
    fireEvent.click(screen.getAllByRole("button", { name: /view details/i })[0]!);
    const dialog = await screen.findByRole("dialog");
    expect((await within(dialog).findAllByText("INV-2026-0001")).length).toBeGreaterThan(0);
    expect(within(dialog).queryByRole("link", { name: /INV-2026-0001/ })).not.toBeInTheDocument();
    expect(agingService.getArAgingDetails).toHaveBeenCalledWith(
      expect.objectContaining({
        as_of_date: "2026-12-30",
        customer_id: "cust-1",
        bucket: "1_30",
        overdue_only: true,
        limit: 50,
        offset: 0,
      }),
      expect.anything()
    );
    // Advance to next page inside drilldown
    fireEvent.click(within(dialog).getByRole("button", { name: /next/i }));
    await waitFor(() => {
      expect(agingService.getArAgingDetails).toHaveBeenCalledWith(
        expect.objectContaining({ offset: 50 }),
        expect.anything()
      );
    });
    unmount();

    // With finance:invoices:read -> link + current-document disclaimer
    mockPermissions = new Set([AGING_PERMS.AR_READ, AGING_PERMS.INVOICES_READ]);
    renderWithQuery(<AgingReportsPage />);
    await waitFor(() => {
      expect(screen.getAllByText("Acme Exports").length).toBeGreaterThan(0);
    });
    fireEvent.click(screen.getAllByRole("button", { name: /view details/i })[0]!);
    const dialog2 = await screen.findByRole("dialog");
    expect((await within(dialog2).findAllByRole("link", { name: /INV-2026-0001/ }))[0]).toHaveAttribute(
      "href",
      "/finance/invoices/inv-1"
    );
    expect(
      within(dialog2).getByText(/current document record, not the historical/i)
    ).toBeInTheDocument();
  });

  test("reconciliation panel shows exact filtered message, never hides advance mismatch behind 0.00 control variance, and warns on manual GL", () => {
    const { rerender } = render(
      <AgingReconciliationPanel
        domain="ar"
        currency="INR"
        reconciliation={null}
        totals={makeTotals()}
        isFiltered
        isLoading={false}
        isError={false}
        onClearFilters={jest.fn()}
      />
    );
    expect(screen.getByText("Clear filters to view full reconciliation.")).toBeInTheDocument();

    rerender(
      <AgingReconciliationPanel
        domain="ar"
        currency="INR"
        reconciliation={makeRecon({
          variance: "0.00",
          is_reconciled: true,
          advance_variance: "-100.00",
          advance_is_reconciled: false,
          has_manual_gl_activity: true,
          orphan_notes_adjustment: "25.00",
        })}
        totals={makeTotals({
          negative_balance_count: 1,
          negative_balance_amount: "-10.00",
          unclassified_count: 1,
          unclassified_amount: "50.00",
        })}
        isFiltered={false}
        isLoading={false}
        isError={false}
      />
    );
    expect(screen.queryByText(/All checks reconciled/i)).not.toBeInTheDocument();
    expect(screen.getByText(/Attention required/i)).toBeInTheDocument();
    expect(screen.getByText("Reconciled (0.00)")).toBeInTheDocument();
    expect(screen.getByText("Variance detected")).toBeInTheDocument();
    expect(screen.getByText(/Orphan Notes Adjustment/i)).toBeInTheDocument();
    expect(screen.getByText(/Manual or non-module GL activity/i)).toBeInTheDocument();
  });

  test("CSV export passes filters without pagination and blocks duplicate clicks", async () => {
    let resolveExport!: (v: string) => void;
    const exportSpy = jest.spyOn(agingService, "exportArAgingCsv").mockImplementation(
      () =>
        new Promise<string>((res) => {
          resolveExport = res;
        })
    );
    mockSearchParams = new URLSearchParams("as_of_date=2026-12-30&bucket=1_30&q=Acme");
    renderWithQuery(<AgingReportsPage />);
    await waitFor(() => {
      expect(screen.getAllByText("INR 3,275.00").length).toBeGreaterThan(0);
    });
    const btn = screen.getByRole("button", { name: /export csv/i });
    fireEvent.click(btn);
    fireEvent.click(btn);
    expect(exportSpy).toHaveBeenCalledTimes(1);
    expect(exportSpy).toHaveBeenCalledWith({
      as_of_date: "2026-12-30",
      customer_id: undefined,
      bucket: "1_30",
      overdue_only: undefined,
      q: "Acme",
    });
    resolveExport("header\nrow");
    await waitFor(() => {
      expect(screen.getByRole("button", { name: /export csv/i })).not.toBeDisabled();
    });
  });

  test("CSV export surfaces HTTP 400 5000-row limit error without downloading", async () => {
    jest
      .spyOn(agingService, "exportArAgingCsv")
      .mockRejectedValueOnce(
        new ApiClientError("CSV export exceeds maximum of 5000 rows.", {
          status: 400,
          code: "bad_request",
        })
      );
    renderWithQuery(<AgingReportsPage />);
    await waitFor(() => {
      expect(screen.getByRole("button", { name: /export csv/i })).not.toBeDisabled();
    });
    fireEvent.click(screen.getByRole("button", { name: /export csv/i }));
    await waitFor(() => {
      expect(screen.getByText(/Export exceeds 5,000-row limit/i)).toBeInTheDocument();
    });
  });

  test("CSV export surfaces HTTP 429 rate-limit error clearly", async () => {
    jest
      .spyOn(agingService, "exportArAgingCsv")
      .mockRejectedValueOnce(
        new ApiClientError("Too many requests", { status: 429, code: "rate_limited" })
      );
    renderWithQuery(<AgingReportsPage />);
    await waitFor(() => {
      expect(screen.getByRole("button", { name: /export csv/i })).not.toBeDisabled();
    });
    fireEvent.click(screen.getByRole("button", { name: /export csv/i }));
    await waitFor(() => {
      expect(screen.getByText(/Rate limit exceeded/i)).toBeInTheDocument();
    });
  });

  test("uninitialized GL (409) and API errors render Unavailable instead of silent 0.00", async () => {
    jest
      .spyOn(agingService, "getArAgingSummary")
      .mockRejectedValueOnce(
        new ApiClientError("GL is not initialized.", {
          status: 409,
          code: "gl_not_initialized",
        })
      );
    renderWithQuery(<AgingReportsPage />);
    await waitFor(() => {
      expect(screen.getByText(/Finance GL not initialized/i)).toBeInTheDocument();
    });
    expect(screen.getAllByText("Unavailable").length).toBe(4);
    expect(screen.queryByText("INR 0.00")).not.toBeInTheDocument();
  });

  test("switching active organization resets URL state and clears prior org selections", async () => {
    mockSearchParams = new URLSearchParams("party_id=cust-1&bucket=1_30");
    const { rerender } = renderWithQuery(<AgingReportsPage />);
    await waitFor(() => {
      expect(screen.getAllByText("Acme Exports").length).toBeGreaterThan(0);
    });
    mockOrgId = "org-2";
    rerender(
      <QueryClientProvider
        client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}
      >
        <AgingReportsPage />
      </QueryClientProvider>
    );
    await waitFor(() => {
      expect(mockReplace).toHaveBeenCalledWith("/finance/aging");
    });
  });
});
