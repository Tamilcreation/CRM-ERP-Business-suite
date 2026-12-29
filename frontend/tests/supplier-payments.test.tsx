import fs from "node:fs";
import path from "node:path";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";

import ReceiptSettingsPage from "@/app/(dashboard)/finance/receipts/settings/page";
import SupplierPaymentDetailPage from "@/app/(dashboard)/finance/supplier-payments/[id]/page";
import SupplierPaymentsPage from "@/app/(dashboard)/finance/supplier-payments/page";
import SupplierPaymentSettingsPage from "@/app/(dashboard)/finance/supplier-payments/settings/page";
import { formatApErrorMessage, isApVersionConflictError } from "@/components/finance/ap-helpers";
import { FinanceRouteGuard } from "@/components/finance/finance-route-guard";
import {
  ALL_SUPPLIER_PAYMENTS_PERMISSION_CODES,
  SUPPLIER_PAYMENTS_PERMS,
  SupplierPaymentsFeedback,
  computeSupplierAllocationSummary,
  isSupplierPaymentVersionConflictError,
} from "@/components/finance/supplier-payments-helpers";
import {
  SupplierAdvancesPanel,
  SupplierOutstandingPanel,
} from "@/components/finance/supplier-payments-reconciliation-panels";
import { useIdempotencyIntent } from "@/components/sales/sales-helpers";
import { supplierPaymentsQueryKeys } from "@/hooks/use-supplier-payments";
import { ApiClientError } from "@/services/api-client";
import * as apService from "@/services/ap";
import * as financeService from "@/services/finance";
import * as paymentsService from "@/services/payments";
import * as procurementService from "@/services/procurement";
import * as spService from "@/services/supplier-payments";
import type { SupplierPaymentDetailRead } from "@/types/supplier-payments";

let mockPermissions = new Set<string>();
let mockOrgId: string | null = "org-1";

jest.mock("next/navigation", () => ({
  useParams: () => ({ id: "sp-1" }),
  useRouter: () => ({ push: jest.fn(), replace: jest.fn(), back: jest.fn() }),
  useSearchParams: () => new URLSearchParams(),
}));

jest.mock("@/hooks/use-auth", () => ({
  useAuth: () => ({
    context: mockOrgId
      ? {
          user: { id: "u1", email: "admin@test.com", full_name: "Admin" },
          active_organization: { id: mockOrgId, name: "Org", slug: "org" },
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

const POSTED_SP: SupplierPaymentDetailRead = {
  id: "sp-1",
  direction: "supplier_payment",
  payment_number: "PAY-FY2026-000001",
  fy_code: "FY2026",
  supplier_id: "sup-1",
  payment_account_id: "pa-1",
  advance_account_id: "gl-1410",
  currency: "INR",
  gross_amount: "10000.00",
  allocated_amount: "7000.00",
  available_advance: "3000.00",
  effective_date: "2026-12-28",
  method: "bank_transfer",
  raw_reference: "SP-UTR-1",
  canonical_transaction_id: "SP-UTR-1",
  cash_voucher_no: null,
  evidence_ref: "EV-SP-1",
  memo: "Advance + partial settle",
  status: "posted",
  version: 3,
  posted_at: "2026-12-28T10:00:00Z",
  reversed_at: null,
  created_at: "2026-12-28T09:00:00Z",
  updated_at: "2026-12-28T10:00:00Z",
  maker_membership_id: "m-1",
  last_editor_membership_id: "m-1",
  submitted_by_membership_id: "m-1",
  submitted_at: "2026-12-28T09:30:00Z",
  rejection_reason: null,
  posted_by_membership_id: "m-2",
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
      effective_date: "2026-12-28",
      advance_delta: "10000.00",
      journal_entry_id: "je-post",
      original_event_id: null,
      reason: null,
      actor_membership_id: "m-2",
      created_at: "2026-12-28T10:00:00Z",
    },
    {
      id: "ev-2",
      event_kind: "apply",
      batch_id: "b-1",
      batch_ordinal: 2,
      payment_sequence: 2,
      effective_date: "2026-12-28",
      advance_delta: "-7000.00",
      journal_entry_id: "je-apply",
      original_event_id: null,
      reason: null,
      actor_membership_id: "m-2",
      created_at: "2026-12-28T10:00:00Z",
    },
  ],
  allocations: [
    {
      id: "alloc-1",
      event_id: "ev-2",
      payment_id: "sp-1",
      allocation_kind: "apply",
      bill_id: "bill-1",
      amount: "7000.00",
      original_allocation_id: null,
      is_unapplied: false,
      effective_date: "2026-12-28",
      journal_entry_id: "je-apply",
      created_at: "2026-12-28T10:00:00Z",
    },
  ],
};

beforeEach(() => {
  jest.clearAllMocks();
  mockPermissions = new Set<string>(ALL_SUPPLIER_PAYMENTS_PERMISSION_CODES);
  mockOrgId = "org-1";
});

describe("Phase 3D-3b Supplier Payments Frontend", () => {
  test("exact BigInt minor-unit allocation validation", () => {
    const ok = computeSupplierAllocationSummary("10000.00", [
      { amount: "7000.00", maxAmount: "7000.00" },
    ]);
    expect(ok.hasInvalid).toBe(false);
    expect(ok.hasOverAllocation).toBe(false);
    expect(ok.hasLineOverBill).toBe(false);
    expect(ok.formattedAllocated).toBe("7000.00");
    expect(ok.formattedAdvance).toBe("3000.00");

    const overLine = computeSupplierAllocationSummary("1000.00", [
      { amount: "600.00", maxAmount: "500.00" },
    ]);
    expect(overLine.hasLineOverBill).toBe(true);

    const overTotal = computeSupplierAllocationSummary("100.00", [
      { amount: "60.00" },
      { amount: "40.01" },
    ]);
    expect(overTotal.hasOverAllocation).toBe(true);
    expect(overTotal.formattedAdvance).toBeNull();
  });

  test("stale-version 409 shows Reload latest; business-rule 409 does not", () => {
    const staleErr = new ApiClientError(
      "Payment was modified concurrently. Please reload and retry.",
      { status: 409, code: "conflict" }
    );
    const bizErr = new ApiClientError(
      "Bank transaction ID already claimed on this physical account.",
      { status: 409, code: "duplicate_bank_movement" }
    );

    expect(isSupplierPaymentVersionConflictError(staleErr)).toBe(true);
    expect(isSupplierPaymentVersionConflictError(bizErr)).toBe(false);

    const onReload = jest.fn();
    const { rerender } = render(
      <SupplierPaymentsFeedback error={staleErr} fallback="err" onReload={onReload} />
    );
    fireEvent.click(screen.getByRole("button", { name: /reload latest/i }));
    expect(onReload).toHaveBeenCalledTimes(1);

    rerender(
      <SupplierPaymentsFeedback error={bizErr} fallback="err" onReload={onReload} />
    );
    expect(screen.queryByRole("button", { name: /reload latest/i })).toBeNull();
    expect(screen.getByText(/already claimed on this physical account/i)).toBeTruthy();
    expect(screen.getByText(/code: duplicate_bank_movement/i)).toBeTruthy();
  });

  test("AP bill void errors classify bill_has_payments and void_before_settlement_event as business-rule 409s", () => {
    const err = new ApiClientError(
      "Cannot void bill with applied payments.",
      { status: 409, code: "bill_has_payments" }
    );
    expect(isApVersionConflictError(err)).toBe(false);
    expect(formatApErrorMessage(err, "fail")).toMatch(/full-unapply/i);

    const dtErr = new ApiClientError(
      "Void date earlier than payment event.",
      { status: 409, code: "void_before_settlement_event" }
    );
    expect(isApVersionConflictError(dtErr)).toBe(false);
    expect(formatApErrorMessage(dtErr, "fail")).toMatch(/settlement event date/i);
  });

  test("role gating: read-only hides Export CSV / New Payment / Settings; no-perm denied", async () => {
    jest.spyOn(spService, "listSupplierPayments").mockResolvedValue({
      items: [POSTED_SP],
      total: 1,
      limit: 25,
      offset: 0,
    });
    jest.spyOn(procurementService, "listSuppliers").mockResolvedValue({
      items: [],
      meta: { total: 0, limit: 100, offset: 0 },
    });

    // Admin sees all buttons
    const { unmount } = renderWithQuery(<SupplierPaymentsPage />);
    await waitFor(() =>
      expect(screen.getByText("PAY-FY2026-000001")).toBeTruthy()
    );
    expect(screen.getByRole("button", { name: /export csv/i })).toBeTruthy();
    expect(screen.getByRole("button", { name: /new payment/i })).toBeTruthy();
    expect(screen.getByRole("button", { name: /settings/i })).toBeTruthy();
    unmount();

    // Read-only sees list only
    mockPermissions = new Set([SUPPLIER_PAYMENTS_PERMS.READ]);
    const ro = renderWithQuery(<SupplierPaymentsPage />);
    await waitFor(() =>
      expect(screen.getByText("PAY-FY2026-000001")).toBeTruthy()
    );
    expect(screen.queryByRole("button", { name: /export csv/i })).toBeNull();
    expect(screen.queryByRole("button", { name: /new payment/i })).toBeNull();
    expect(screen.queryByRole("button", { name: /settings/i })).toBeNull();
    ro.unmount();

    // Zero permissions denied
    mockPermissions = new Set();
    renderWithQuery(
      <FinanceRouteGuard
        permission={SUPPLIER_PAYMENTS_PERMS.READ}
        title="Supplier Payments"
      >
        <div>Secret</div>
      </FinanceRouteGuard>
    );
    expect(screen.queryByText("Secret")).toBeNull();
    expect(screen.getByText(/do not have access/i)).toBeTruthy();
  });

  test("full unapply and allocate modals pass stable Idempotency-Key and show SoD error", async () => {
    jest.spyOn(spService, "getSupplierPayment").mockResolvedValue(POSTED_SP);
    jest.spyOn(spService, "getApOpenItems").mockResolvedValue({
      as_of_date: "2026-12-28",
      total: 1,
      items: [
        {
          bill_id: "bill-2",
          bill_number: "BILL-FY2026-000002",
          supplier_id: "sup-1",
          supplier_invoice_number: "SINV-2",
          posting_date: "2026-12-28",
          due_date: "2027-01-10",
          currency: "INR",
          gross_total: "3000.00",
          credit_notes_total: "0.00",
          debit_notes_total: "0.00",
          net_applied_payments: "0.00",
          outstanding_amount: "3000.00",
          settlement_version: 0,
        },
      ],
    });
    const allocSpy = jest
      .spyOn(spService, "allocateSupplierPayment")
      .mockResolvedValue(POSTED_SP);
    const unapplySpy = jest
      .spyOn(spService, "unapplySupplierPaymentAllocation")
      .mockRejectedValueOnce(
        new ApiClientError(
          "Segregation of duties violation: maker cannot post own payment.",
          { status: 403, code: "forbidden" }
        )
      )
      .mockResolvedValueOnce({ ...POSTED_SP, available_advance: "10000.00", allocated_amount: "0.00" });

    renderWithQuery(<SupplierPaymentDetailPage />);
    await waitFor(() =>
      expect(screen.getByText("Immutable Payment Snapshot")).toBeTruthy()
    );

    // Allocate modal
    fireEvent.click(screen.getByRole("button", { name: /allocate advance/i }));
    await waitFor(() =>
      expect(screen.getByText("BILL-FY2026-000002")).toBeTruthy()
    );
    fireEvent.change(
      screen.getByLabelText(/allocate to bill-fy2026-000002/i),
      { target: { value: "3000.00" } }
    );
    fireEvent.click(screen.getByRole("button", { name: /apply allocation/i }));
    await waitFor(() => expect(allocSpy).toHaveBeenCalledTimes(1));
    expect(allocSpy.mock.calls[0]?.[2]).toBeTruthy(); // Idempotency-Key present

    // Full unapply modal shows SoD error from backend verbatim
    fireEvent.click(screen.getByRole("button", { name: /full unapply/i }));
    fireEvent.change(screen.getByLabelText(/reason \(required\)/i), {
      target: { value: "Wrong bill" },
    });
    fireEvent.click(screen.getByRole("button", { name: /confirm full unapply/i }));
    await waitFor(() =>
      expect(screen.getByText(/segregation of duties violation/i)).toBeTruthy()
    );
    expect(unapplySpy).toHaveBeenCalledTimes(1);
    expect(unapplySpy.mock.calls[0]?.[3]).toBeTruthy();
  });

  test("useIdempotencyIntent prevents double-click duplicate POST and reuses key on retry", async () => {
    const keys: string[] = [];
    let calls = 0;

    function Probe() {
      const intent = useIdempotencyIntent();
      return (
        <button
          type="button"
          onClick={() => {
            void intent
              .runOnce(async (k) => {
                keys.push(k);
                calls += 1;
                if (calls === 1) {
                  await new Promise((r) => setTimeout(r, 20));
                  throw new Error("transient");
                }
                return "ok";
              })
              .catch(() => {});
          }}
        >
          Submit
        </button>
      );
    }

    render(<Probe />);
    const btn = screen.getByRole("button", { name: "Submit" });
    await act(async () => {
      fireEvent.click(btn);
      fireEvent.click(btn);
      await new Promise((r) => setTimeout(r, 40));
    });
    expect(calls).toBe(1);
    await act(async () => {
      fireEvent.click(btn);
      await new Promise((r) => setTimeout(r, 10));
    });
    expect(calls).toBe(2);
    expect(keys[0]).toBe(keys[1]);
  });

  test("Supplier Payment Settings & Receipt Settings show readable GL names (no raw UUIDs) and read-only self-post", async () => {
    mockPermissions = new Set([
      ...ALL_SUPPLIER_PAYMENTS_PERMISSION_CODES,
      "finance:receipts:manage_settings",
      "finance:accounts:read",
    ]);
    jest.spyOn(financeService, "listAccounts").mockResolvedValue({
      items: [
        {
          id: "11111111-2222-3333-4444-555555555555",
          code: "1410",
          name: "Supplier Advances",
          account_type: "asset",
          account_subtype: "supplier_advances",
          normal_balance: "debit",
          is_group: false,
          is_contra: false,
          is_system: true,
          is_active: true,
          currency: "INR",
          parent_account_id: null,
          parent_account_code: null,
          parent_account_name: null,
          has_postings: false,
          description: null,
          version: 1,
          created_at: "",
          updated_at: "",
        },
        {
          id: "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
          code: "2410",
          name: "Customer Advances",
          account_type: "liability",
          account_subtype: "customer_advances",
          normal_balance: "credit",
          is_group: false,
          is_contra: false,
          is_system: true,
          is_active: true,
          currency: "INR",
          parent_account_id: null,
          parent_account_code: null,
          parent_account_name: null,
          has_postings: false,
          description: null,
          version: 1,
          created_at: "",
          updated_at: "",
        },
      ],
      meta: { total: 2, limit: 100, offset: 0 },
    });
    jest.spyOn(paymentsService, "listPaymentAccounts").mockResolvedValue({
      items: [],
      total: 0,
    });
    jest.spyOn(spService, "getSupplierPaymentsSettings").mockResolvedValue({
      supplier_payments_enabled: true,
      supplier_payments_activated_at: "2026-12-28T10:00:00Z",
      supplier_payments_default_advance_account_id:
        "11111111-2222-3333-4444-555555555555",
      supplier_payments_allow_self_post: false,
      functional_currency: "INR",
      receipts_enabled: true,
    });
    jest.spyOn(paymentsService, "getReceiptsSettings").mockResolvedValue({
      receipts_enabled: true,
      receipts_activated_at: "2026-12-28T10:00:00Z",
      receipts_default_advance_account_id:
        "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
      receipts_allow_self_post: false,
      functional_currency: "INR",
      supplier_payments_enabled: true,
    });

    const spView = renderWithQuery(<SupplierPaymentSettingsPage />);
    await waitFor(() =>
      expect(screen.getByText("1410 — Supplier Advances")).toBeTruthy()
    );
    expect(
      screen.queryByText("11111111-2222-3333-4444-555555555555")
    ).toBeNull();
    expect(screen.getByText(/read-only/i)).toBeTruthy();
    spView.unmount();

    renderWithQuery(<ReceiptSettingsPage />);
    await waitFor(() =>
      expect(screen.getByText("2410 — Customer Advances")).toBeTruthy()
    );
    expect(
      screen.queryByText("aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee")
    ).toBeNull();
  });

  test("tenant-scoped query keys isolate cache across org switches", () => {
    const k1 = supplierPaymentsQueryKeys.list("org-a", {});
    const k2 = supplierPaymentsQueryKeys.list("org-b", {});
    expect(k1[1]).toBe("org-a");
    expect(k2[1]).toBe("org-b");
    expect(k1).not.toEqual(k2);
  });

  test("reconciliation panels render 1410 advances and supplier outstanding advance without fabricating zeros", async () => {
    mockPermissions = new Set([
      "finance:ap_reconciliation:read",
      "procurement:suppliers:read",
    ]);
    jest.spyOn(spService, "getSupplierAdvancesReconciliation").mockResolvedValue({
      as_of_date: "2026-12-28",
      currency: "INR",
      advance_account_id: "gl-1410",
      advance_account_code: "1410",
      gross_effective_payments: "10000.00",
      net_applied_allocations: "7000.00",
      subledger_advance_balance: "3000.00",
      gl_payments_module_posted: "3000.00",
      gl_manual_or_other: "0.00",
      gl_advance_balance: "3000.00",
      variance: "0.00",
      is_reconciled: true,
    });
    jest.spyOn(procurementService, "listSuppliers").mockResolvedValue({
      items: [],
      meta: { total: 0, limit: 100, offset: 0 },
    });
    jest.spyOn(apService, "getSupplierOutstanding").mockRejectedValue(
      new Error("unavailable")
    );

    const view = renderWithQuery(<SupplierAdvancesPanel />);
    await waitFor(() =>
      expect(screen.getAllByText(/INR 3000\.00/).length).toBeGreaterThanOrEqual(2)
    );
    view.unmount();

    renderWithQuery(<SupplierOutstandingPanel />);
    expect(
      screen.getByText(/choose a supplier to inspect payable balance/i)
    ).toBeTruthy();
  });

  test("AP bill detail labels supplier-wide link as 'All Supplier Payments' with disclaimer", () => {
    const src = fs.readFileSync(
      path.resolve(
        __dirname,
        "../app/(dashboard)/finance/bills/[id]/page.tsx"
      ),
      "utf-8"
    );
    expect(src).toContain("All Supplier Payments");
    expect(src).toMatch(/filters by supplier only and is not limited to this bill/i);
  });
});
