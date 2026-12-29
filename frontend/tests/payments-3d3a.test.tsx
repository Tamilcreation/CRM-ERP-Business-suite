import fs from "node:fs";
import path from "node:path";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";

import ReceiptDetailPage from "@/app/(dashboard)/finance/receipts/[id]/page";
import { FinanceRouteGuard } from "@/components/finance/finance-route-guard";
import {
  ALL_RECEIPTS_PERMISSION_CODES,
  PaymentsFeedback,
  RECEIPTS_PERMS,
  computeAllocationSummary,
  formatSignedCents,
  isPaymentVersionConflictError,
} from "@/components/finance/payments-helpers";
import {
  CustomerAdvancesPanel,
  CustomerOutstandingPanel,
} from "@/components/finance/payments-reconciliation-panels";
import { useIdempotencyIntent } from "@/components/sales/sales-helpers";
import { paymentsQueryKeys } from "@/hooks/use-payments";
import { ApiClientError } from "@/services/api-client";
import * as crmService from "@/services/crm";
import * as paymentsService from "@/services/payments";
import type {
  CustomerAdvancesReconciliationRead,
  CustomerOutstandingRead,
  ReceiptDetailRead,
} from "@/types/payments";

let mockPermissions = new Set<string>();
let mockOrgId: string | null = "org-1";

jest.mock("next/navigation", () => ({
  useParams: () => ({ id: "rcpt-1" }),
  useRouter: () => ({ push: jest.fn(), replace: jest.fn(), back: jest.fn() }),
  useSearchParams: () => new URLSearchParams(),
}));

jest.mock("@/hooks/use-auth", () => ({
  useAuth: () => ({
    context: mockOrgId
      ? {
          user: { id: "u1", email: "admin@test.com", full_name: "Admin" },
          active_organization: { id: mockOrgId, name: "Org 1", slug: "org-1" },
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

function renderWithQuery(ui: ReactNode) {
  const qc = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(<QueryClientProvider client={qc}>{ui}</QueryClientProvider>);
}

const SAMPLE_POSTED_RECEIPT: ReceiptDetailRead = {
  id: "rcpt-1",
  direction: "receipt",
  payment_number: "RCP-2026-000001",
  fy_code: "FY2026-27",
  crm_account_id: "cust-1",
  payment_account_id: "pa-1",
  advance_account_id: "gl-2410",
  currency: "INR",
  gross_amount: "900.00",
  allocated_amount: "600.00",
  available_advance: "300.00",
  effective_date: "2026-12-26",
  method: "bank_transfer",
  raw_reference: "UTR123456",
  canonical_transaction_id: "UTR123456",
  cash_voucher_no: null,
  evidence_ref: "EV-01",
  memo: "Initial receipt",
  status: "posted",
  version: 3,
  posted_at: "2026-12-26T10:00:00Z",
  reversed_at: null,
  created_at: "2026-12-26T09:00:00Z",
  updated_at: "2026-12-26T10:00:00Z",
  maker_membership_id: "m-maker",
  last_editor_membership_id: "m-maker",
  submitted_by_membership_id: "m-maker",
  submitted_at: "2026-12-26T09:30:00Z",
  rejection_reason: null,
  posted_by_membership_id: "m-poster",
  reversed_by_membership_id: null,
  reversal_date: null,
  reversal_reason: null,
  bank_movement_id: "bm-1",
  pending_initial_allocations: [],
  events: [
    {
      id: "ev-1",
      event_kind: "post",
      batch_id: "b-1",
      batch_ordinal: 1,
      payment_sequence: 1,
      effective_date: "2026-12-26",
      advance_delta: "900.00",
      journal_entry_id: "je-1",
      original_event_id: null,
      reason: null,
      actor_membership_id: "m-poster",
      created_at: "2026-12-26T10:00:00Z",
    },
  ],
  allocations: [
    {
      id: "alloc-1",
      event_id: "ev-2",
      payment_id: "rcpt-1",
      allocation_kind: "apply",
      invoice_id: "inv-1",
      amount: "600.00",
      original_allocation_id: null,
      is_unapplied: false,
      effective_date: "2026-12-26",
      journal_entry_id: "je-2",
      created_at: "2026-12-26T10:00:00Z",
    },
  ],
};

beforeEach(() => {
  mockPermissions = new Set([
    ...ALL_RECEIPTS_PERMISSION_CODES,
    "finance:reconciliation:read",
    "crm:accounts:read",
  ]);
  mockOrgId = "org-1";
  jest.restoreAllMocks();
});

describe("Payments 3D-3a permissions, route guards & navigation", () => {
  test("defines exactly 10 customer receipt permission codes", () => {
    expect(ALL_RECEIPTS_PERMISSION_CODES).toHaveLength(10);
    expect(new Set(ALL_RECEIPTS_PERMISSION_CODES).size).toBe(10);
  });

  test("FinanceRouteGuard blocks users missing receipt permissions", () => {
    mockPermissions = new Set(["finance:invoices:read"]);
    renderWithQuery(
      <FinanceRouteGuard permission={RECEIPTS_PERMS.READ} title="Customer Receipts">
        <div>SECRET_RECEIPTS_CONTENT</div>
      </FinanceRouteGuard>
    );
    expect(screen.queryByText("SECRET_RECEIPTS_CONTENT")).not.toBeInTheDocument();
    expect(screen.getByText(/You do not have access to this Finance view/i)).toBeInTheDocument();
    expect(screen.getByText("finance:receipts:read")).toBeInTheDocument();
  });

  test("AppShell wires customer receipt routes behind exact backend permissions", () => {
    const appShellPath = path.resolve(__dirname, "../components/layout/app-shell.tsx");
    const src = fs.readFileSync(appShellPath, "utf-8");
    expect(src).toContain('href: "/finance/receipts"');
    expect(src).toContain('requiredPermission: "finance:receipts:read"');
    expect(src).toContain('href: "/finance/receipts/settings"');
    expect(src).toContain('requiredPermission: "finance:receipts:manage_settings"');
    expect(src).toContain('"finance:receipts:read"');
  });
});

describe("Payments 3D-3a tenant-scoped query keys", () => {
  test("isolates every receipt query key by organization ID", () => {
    expect(paymentsQueryKeys.settings("org-a")).not.toEqual(
      paymentsQueryKeys.settings("org-b")
    );
    expect(paymentsQueryKeys.accounts("org-a", true)).not.toEqual(
      paymentsQueryKeys.accounts("org-b", true)
    );
    expect(paymentsQueryKeys.receipts("org-a", { status: "posted" })).not.toEqual(
      paymentsQueryKeys.receipts("org-b", { status: "posted" })
    );
    expect(paymentsQueryKeys.receiptDetail("org-a", "rcpt-1")).not.toEqual(
      paymentsQueryKeys.receiptDetail("org-b", "rcpt-1")
    );
    expect(paymentsQueryKeys.openItems("org-a", "2026-12-26", "cust-1")).not.toEqual(
      paymentsQueryKeys.openItems("org-b", "2026-12-26", "cust-1")
    );
    expect(
      paymentsQueryKeys.customerOutstanding("org-a", "cust-1", "2026-12-26")
    ).not.toEqual(
      paymentsQueryKeys.customerOutstanding("org-b", "cust-1", "2026-12-26")
    );
    expect(paymentsQueryKeys.advancesRecon("org-a", "2026-12-26")).not.toEqual(
      paymentsQueryKeys.advancesRecon("org-b", "2026-12-26")
    );
  });
});

describe("Payments 3D-3a exact BigInt money & allocation math", () => {
  test("calculates partial & multi-invoice allocations with exact unallocated advance", () => {
    const res = computeAllocationSummary("1000.00", [
      { amount: "354.12", maxAmount: "472.00" },
      { amount: "224.88", maxAmount: "224.88" },
      { amount: "" },
    ]);
    expect(res.hasInvalid).toBe(false);
    expect(res.hasOverAllocation).toBe(false);
    expect(res.hasLineOverInvoice).toBe(false);
    expect(res.formattedAllocated).toBe("579.00");
    expect(res.formattedAdvance).toBe("421.00");
  });

  test("full allocation leaves zero advance", () => {
    const res = computeAllocationSummary("472.00", [
      { amount: "472.00", maxAmount: "472.00" },
    ]);
    expect(res.hasInvalid).toBe(false);
    expect(res.hasOverAllocation).toBe(false);
    expect(res.formattedAdvance).toBe("0.00");
  });

  test("flags over-allocation and line-over-invoice cleanly", () => {
    const overReceipt = computeAllocationSummary("500.00", [
      { amount: "300.00", maxAmount: "400.00" },
      { amount: "250.00", maxAmount: "400.00" },
    ]);
    expect(overReceipt.hasOverAllocation).toBe(true);
    expect(overReceipt.advanceCents).toBeNull();
    expect(overReceipt.formattedAdvance).toBeNull();

    const overLine = computeAllocationSummary("1000.00", [
      { amount: "200.01", maxAmount: "200.00" },
    ]);
    expect(overLine.hasLineOverInvoice).toBe(true);
    expect(overLine.hasOverAllocation).toBe(false);
  });

  test("rejects negative, zero gross, and excess precision (>2dp)", () => {
    expect(computeAllocationSummary("0.00", []).hasInvalid).toBe(true);
    expect(computeAllocationSummary("100.123", []).hasInvalid).toBe(true);
    expect(computeAllocationSummary("100.00", [{ amount: "-5.00" }]).hasInvalid).toBe(true);
    expect(computeAllocationSummary("100.00", [{ amount: "10.999" }]).hasInvalid).toBe(true);
  });

  test("formatSignedCents parses positive, negative, zero, and rejects invalid", () => {
    expect(formatSignedCents("123.45")?.toString()).toBe("12345");
    expect(formatSignedCents("-0.50")?.toString()).toBe("-50");
    expect(formatSignedCents("0.00")?.toString()).toBe("0");
    expect(formatSignedCents("")).toBeNull();
    expect(formatSignedCents("abc")).toBeNull();
  });
});

describe("Payments 3D-3a error handling & idempotency retry", () => {
  test("stale version 409 shows Reload latest; business-rule 409 preserves input without Reload", () => {
    const stale = new ApiClientError(
      "Receipt was modified concurrently. Please reload and retry.",
      { status: 409, code: "conflict" }
    );
    const biz = new ApiClientError(
      "UTR already claimed",
      { status: 409, code: "duplicate_bank_movement" }
    );
    expect(isPaymentVersionConflictError(stale)).toBe(true);
    expect(isPaymentVersionConflictError(biz)).toBe(false);

    const onReload = jest.fn();
    const { rerender } = render(
      <PaymentsFeedback error={stale} fallback="Fallback" onReload={onReload} />
    );
    expect(screen.getByText(/Your inputs have been preserved/i)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Reload latest/i }));
    expect(onReload).toHaveBeenCalledTimes(1);

    rerender(<PaymentsFeedback error={biz} fallback="Fallback" onReload={onReload} />);
    expect(
      screen.getByText(/physical bank transaction ID has already been claimed/i)
    ).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Reload latest/i })).not.toBeInTheDocument();
  });

  test("useIdempotencyIntent.runOnce blocks duplicate clicks and reuses key on retry", async () => {
    const keys: string[] = [];
    let callCount = 0;
    let shouldFail = true;
    let resolvePending: (() => void) | null = null;

    function TestHarness() {
      const intent = useIdempotencyIntent();
      return (
        <button
          type="button"
          onClick={() => {
            void intent.runOnce(async (key) => {
              keys.push(key);
              callCount += 1;
              await new Promise<void>((res) => {
                resolvePending = res;
              });
              if (shouldFail) {
                throw new Error("Network error");
              }
            }).catch(() => {});
          }}
        >
          Post
        </button>
      );
    }

    render(<TestHarness />);
    const btn = screen.getByRole("button", { name: "Post" });
    fireEvent.click(btn);
    fireEvent.click(btn); // ignored while in-flight
    expect(callCount).toBe(1);

    resolvePending!();
    await waitFor(() => expect(keys).toHaveLength(1));

    // Retry reuses exact same Idempotency-Key
    shouldFail = false;
    fireEvent.click(btn);
    resolvePending!();
    await waitFor(() => expect(keys).toHaveLength(2));
    expect(keys[0]).toBe(keys[1]);
  });
});

describe("Payments 3D-3a reconciliation panels", () => {
  test("hides panels when permissions are missing", () => {
    mockPermissions = new Set();
    const { container } = renderWithQuery(
      <>
        <CustomerAdvancesPanel />
        <CustomerOutstandingPanel />
      </>
    );
    expect(container.textContent).toBe("");
  });

  test("never renders unavailable values as zero when Customer Advances fails", async () => {
    jest
      .spyOn(paymentsService, "getCustomerAdvancesReconciliation")
      .mockRejectedValue(new Error("Boom"));

    renderWithQuery(<CustomerAdvancesPanel />);
    await waitFor(() =>
      expect(
        screen.getByText(/Customer Advances reconciliation is unavailable/i)
      ).toBeInTheDocument()
    );
    expect(screen.queryByText(/0\.00/)).not.toBeInTheDocument();
  });

  test("renders reconciled and variance states for Customer Advances 2410", async () => {
    const data: CustomerAdvancesReconciliationRead = {
      as_of_date: "2026-12-26",
      currency: "INR",
      advance_account_id: "gl-2410",
      advance_account_code: "2410",
      gross_effective_receipts: "900.00",
      net_applied_allocations: "600.00",
      subledger_advance_balance: "300.00",
      gl_payments_module_posted: "300.00",
      gl_manual_or_other: "0.00",
      gl_advance_balance: "300.00",
      variance: "0.00",
      is_reconciled: true,
    };
    jest
      .spyOn(paymentsService, "getCustomerAdvancesReconciliation")
      .mockResolvedValue(data);

    renderWithQuery(<CustomerAdvancesPanel />);
    await waitFor(() =>
      expect(screen.getByText(/Reconciled \(0\.00\)/i)).toBeInTheDocument()
    );
    expect(screen.getByText("INR 900.00")).toBeInTheDocument();
    expect(screen.getByText("INR 600.00")).toBeInTheDocument();
    expect(
      screen.queryByText(/Supplier payment writes remain disabled/i)
    ).not.toBeInTheDocument();
    expect(
      screen.getByText(/Qualified CA review and Delivery\/COGS remain required/i)
    ).toBeInTheDocument();
  });

  test("CustomerOutstandingPanel shows prompt, values, and unavailable state", async () => {
    jest.spyOn(crmService, "listAccounts").mockResolvedValue({
      items: [{ id: "cust-1", name: "Acme Corp" } as never],
      meta: { total: 1, limit: 100, offset: 0 },
    });
    const out: CustomerOutstandingRead = {
      crm_account_id: "cust-1",
      as_of_date: "2026-12-26",
      currency: "INR",
      issued_invoices_total: "1100.00",
      issued_debit_notes_total: "100.00",
      issued_credit_notes_total: "50.00",
      net_applied_receipts: "600.00",
      outstanding_receivable: "550.00",
      available_customer_advance: "300.00",
    };
    jest.spyOn(paymentsService, "getCustomerOutstanding").mockResolvedValue(out);

    renderWithQuery(<CustomerOutstandingPanel />);
    expect(
      screen.getByText(/Select a customer to view dated receivable and advance balances/i)
    ).toBeInTheDocument();

    const select = await screen.findByLabelText(/Customer/i);
    await waitFor(() =>
      expect(screen.getByRole("option", { name: "Acme Corp" })).toBeInTheDocument()
    );
    fireEvent.change(select, { target: { value: "cust-1" } });

    await waitFor(() => expect(screen.getByText("INR 550.00")).toBeInTheDocument());
    expect(screen.getByText(/Advance \(2410\): INR 300\.00/i)).toBeInTheDocument();
  });
});

describe("Payments 3D-3a posted receipt immutability & RBAC", () => {
  test("posted receipt locks financial fields and hides mutation actions without grants", async () => {
    jest.spyOn(paymentsService, "getReceipt").mockResolvedValue(SAMPLE_POSTED_RECEIPT);
    mockPermissions = new Set([RECEIPTS_PERMS.READ]);

    renderWithQuery(<ReceiptDetailPage />);
    await waitFor(() =>
      expect(screen.getByRole("heading", { name: "RCP-2026-000001" })).toBeInTheDocument()
    );
    expect(screen.getByText(/Immutable posted receipt:/i)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Apply Advance/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Reverse Receipt/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Unapply/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Save Draft/i })).not.toBeInTheDocument();
  });

  test("posted receipt exposes Apply Advance, Unapply & Reverse when authorized", async () => {
    jest.spyOn(paymentsService, "getReceipt").mockResolvedValue(SAMPLE_POSTED_RECEIPT);

    renderWithQuery(<ReceiptDetailPage />);
    await waitFor(() =>
      expect(screen.getByRole("heading", { name: "RCP-2026-000001" })).toBeInTheDocument()
    );
    expect(screen.getByRole("button", { name: /Apply Advance/i })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Reverse Receipt/i })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Unapply/i })).toBeInTheDocument();
  });

  test("receipt pages enforce 44px mobile touch targets on interactive controls", () => {
    const pages = [
      "../app/(dashboard)/finance/receipts/page.tsx",
      "../app/(dashboard)/finance/receipts/new/page.tsx",
      "../app/(dashboard)/finance/receipts/[id]/page.tsx",
      "../app/(dashboard)/finance/receipts/settings/page.tsx",
    ];
    for (const rel of pages) {
      const src = fs.readFileSync(path.resolve(__dirname, rel), "utf-8");
      expect(src).toContain("min-h-[44px]");
    }
  });

  test("invoice receipt link explicitly states customer-wide scope (not invoice-only)", () => {
    const invSrc = fs.readFileSync(
      path.resolve(__dirname, "../app/(dashboard)/finance/invoices/[id]/page.tsx"),
      "utf-8"
    );
    expect(invSrc).toContain("All Customer Receipts");
    expect(invSrc).toContain("not filtered to this invoice only");

    const listSrc = fs.readFileSync(
      path.resolve(__dirname, "../app/(dashboard)/finance/receipts/page.tsx"),
      "utf-8"
    );
    expect(listSrc).toContain("customer-wide, not filtered to a single invoice");
  });
});
