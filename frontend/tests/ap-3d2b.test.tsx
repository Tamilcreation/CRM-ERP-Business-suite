import fs from "node:fs";
import path from "node:path";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";

import {
  computeArDocumentTotalsExact,
  computeArLineAmountsExact,
} from "@/components/finance/ar-helpers";
import { ApBillLinesEditor, createEmptyApBillLine } from "@/components/finance/ap-bill-lines-editor";
import {
  ALL_AP_PERMISSION_CODES,
  AP_PERMS,
  ApFeedback,
  ApNoteDirectionBadge,
  RETURN_ATTRIBUTION_OPTIONS,
  formatApErrorMessage,
  formatApValueOrUnavailable,
  isApSoDError,
  isApVersionConflictError,
} from "@/components/finance/ap-helpers";
import { ApMatchDetailsPanel } from "@/components/finance/ap-match-details-panel";
import {
  ApControlPanel,
  GrniControlPanel,
} from "@/components/finance/ap-reconciliation-panels";
import { FinanceRouteGuard } from "@/components/finance/finance-route-guard";
import { useIdempotencyIntent } from "@/components/sales/sales-helpers";
import { apQueryKeys, fetchAllApPages } from "@/hooks/use-ap";
import { ApiClientError } from "@/services/api-client";
import * as apService from "@/services/ap";
import type { AccountRead } from "@/types/finance";
import type { ApBillMatchDetailsRead } from "@/types/ap";

let mockPermissions = new Set<string>();
let mockOrgId: string | null = "org-1";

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

beforeEach(() => {
  mockPermissions = new Set(ALL_AP_PERMISSION_CODES);
  mockOrgId = "org-1";
  jest.restoreAllMocks();
});

describe("AP 3D-2b permissions, route guards & navigation", () => {
  test("defines exactly 14 AP permission codes", () => {
    expect(ALL_AP_PERMISSION_CODES).toHaveLength(14);
    expect(new Set(ALL_AP_PERMISSION_CODES).size).toBe(14);
  });

  test("FinanceRouteGuard blocks users missing AP permission", () => {
    mockPermissions = new Set(["procurement:receipts:read"]);
    renderWithQuery(
      <FinanceRouteGuard permission={AP_PERMS.BILLS_READ} title="Supplier Bills">
        <div>SECRET_AP_CONTENT</div>
      </FinanceRouteGuard>
    );
    expect(screen.queryByText("SECRET_AP_CONTENT")).not.toBeInTheDocument();
    expect(
      screen.getByText(/You do not have access to this Finance view/i)
    ).toBeInTheDocument();
    expect(screen.getByText("finance:ap_bills:read")).toBeInTheDocument();
  });

  test("AppShell wires all AP routes behind exact backend permission codes", () => {
    const appShellPath = path.resolve(
      __dirname,
      "../components/layout/app-shell.tsx"
    );
    const src = fs.readFileSync(appShellPath, "utf-8");
    expect(src).toContain('href: "/finance/bills"');
    expect(src).toContain('requiredPermission: "finance:ap_bills:read"');
    expect(src).toContain('href: "/finance/ap-notes"');
    expect(src).toContain('requiredPermission: "finance:ap_notes:read"');
    expect(src).toContain('"finance:ap_reconciliation:read"');
  });
});

describe("AP 3D-2b tenant-scoped query keys & >100 pagination", () => {
  test("apQueryKeys isolate cache entries per organization", () => {
    const k1 = apQueryKeys.bills("org-a", { status: "posted" });
    const k2 = apQueryKeys.bills("org-b", { status: "posted" });
    expect(k1).not.toEqual(k2);
    expect(apQueryKeys.billMatchDetails("org-a", "bill-1")).not.toEqual(
      apQueryKeys.billMatchDetails("org-b", "bill-1")
    );
    expect(apQueryKeys.supplierOutstanding("org-a", "sup-1", "2026-12-01")).not.toEqual(
      apQueryKeys.supplierOutstanding("org-b", "sup-1", "2026-12-01")
    );
  });

  test("fetchAllApPages retrieves >100 records across multiple pages", async () => {
    const allItems = Array.from({ length: 235 }, (_, i) => ({ id: `item-${i}` }));
    const spy = jest.fn(async (limit: number, offset: number) => ({
      items: allItems.slice(offset, offset + limit),
      total: allItems.length,
      limit,
      offset,
    }));

    const res = await fetchAllApPages(spy);
    expect(spy).toHaveBeenCalledTimes(3);
    expect(res.items).toHaveLength(235);
    expect(res.total).toBe(235);
  });
});

describe("AP 3D-2b error classification, SoD & buyer-perspective notes", () => {
  test("distinguishes stale-version 409 from business-rule 409s", () => {
    const stale = new ApiClientError("Bill was modified concurrently. Reload and retry.", {
      status: 409,
      code: "conflict",
    });
    expect(isApVersionConflictError(stale)).toBe(true);

    const onReload = jest.fn();
    renderWithQuery(
      <ApFeedback error={stale} fallback="Failed" onReload={onReload} />
    );
    fireEvent.click(screen.getByRole("button", { name: /Reload latest/i }));
    expect(onReload).toHaveBeenCalledTimes(1);

    const bizCodes = [
      "duplicate_supplier_invoice",
      "duplicate_supplier_note",
      "over_billing_blocked",
      "match_tolerance_exceeded",
      "bill_has_billed_returns",
      "legacy_unposted_grn_blocked",
      "historical_grni_reconciliation_mismatch",
      "controlled_account_manual_posting_blocked",
    ];
    for (const code of bizCodes) {
      const err = new ApiClientError(`msg for ${code}`, { status: 409, code });
      expect(isApVersionConflictError(err)).toBe(false);
    }
  });

  test("formats unsupported RCM, blocked ITC, and SoD errors clearly", () => {
    const rcm = new ApiClientError("rcm", {
      status: 422,
      code: "unsupported_rcm_scenario",
    });
    expect(formatApErrorMessage(rcm, "x")).toMatch(/deferred.*CA review/i);

    const itc = new ApiClientError("itc", {
      status: 422,
      code: "blocked_itc_capitalization_review_required",
    });
    expect(formatApErrorMessage(itc, "x")).toMatch(/capitalization review/i);

    const sod = new ApiClientError(
      "Segregation of duties violation: creator cannot post.",
      { status: 403, code: "forbidden" }
    );
    expect(isApSoDError(sod)).toBe(true);
    expect(formatApErrorMessage(sod, "x")).toMatch(/ap_allow_self_issue_bill/i);
  });

  test("buyer-perspective AP note badges and default RTS attribution", () => {
    render(
      <div>
        <ApNoteDirectionBadge noteType="debit_note" />
        <ApNoteDirectionBadge noteType="credit_note" />
      </div>
    );
    expect(screen.getByText("Debit Note (↓ AP)")).toBeInTheDocument();
    expect(screen.getByText("Credit Note (↑ AP)")).toBeInTheDocument();
    expect(RETURN_ATTRIBUTION_OPTIONS[0]?.value).toBe("auto");
    expect(RETURN_ATTRIBUTION_OPTIONS.map((o) => o.value)).toEqual([
      "auto",
      "unseeded",
      "opening_seeded",
      "already_billed",
    ]);
  });

  test("formatApValueOrUnavailable never coerces null to zero", () => {
    expect(formatApValueOrUnavailable(null)).toBe("Unavailable");
    expect(formatApValueOrUnavailable(undefined)).toBe("Unavailable");
    expect(formatApValueOrUnavailable("")).toBe("Unavailable");
    expect(formatApValueOrUnavailable("0.00")).toBe("0.00");
  });
});

describe("AP 3D-2b controlled accounts & blocked ITC editor guards", () => {
  test("excludes 1300/1310/2150 from standalone debit account dropdown and warns on blocked ITC", () => {
    const accounts: AccountRead[] = [
      {
        id: "a-1300",
        code: "1300",
        name: "Inventory",
        account_type: "asset",
        account_subtype: null,
        normal_balance: "debit",
        is_contra: false,
        is_group: false,
        is_system: true,
        parent_account_id: null,
        parent_account_code: null,
        parent_account_name: null,
        currency: null,
        description: null,
        is_active: true,
        has_postings: false,
        version: 1,
        created_at: "2026-01-01T00:00:00Z",
        updated_at: "2026-01-01T00:00:00Z",
      },
      {
        id: "a-1310",
        code: "1310",
        name: "Stock In Transit",
        account_type: "asset",
        account_subtype: null,
        normal_balance: "debit",
        is_contra: false,
        is_group: false,
        is_system: true,
        parent_account_id: null,
        parent_account_code: null,
        parent_account_name: null,
        currency: null,
        description: null,
        is_active: true,
        has_postings: false,
        version: 1,
        created_at: "2026-01-01T00:00:00Z",
        updated_at: "2026-01-01T00:00:00Z",
      },
      {
        id: "a-2150",
        code: "2150",
        name: "GRNI",
        account_type: "asset",
        account_subtype: null,
        normal_balance: "credit",
        is_contra: false,
        is_group: false,
        is_system: true,
        parent_account_id: null,
        parent_account_code: null,
        parent_account_name: null,
        currency: null,
        description: null,
        is_active: true,
        has_postings: false,
        version: 1,
        created_at: "2026-01-01T00:00:00Z",
        updated_at: "2026-01-01T00:00:00Z",
      },
      {
        id: "a-5200",
        code: "5200",
        name: "Office Expense",
        account_type: "expense",
        account_subtype: null,
        normal_balance: "debit",
        is_contra: false,
        is_group: false,
        is_system: false,
        parent_account_id: null,
        parent_account_code: null,
        parent_account_name: null,
        currency: null,
        description: null,
        is_active: true,
        has_postings: false,
        version: 1,
        created_at: "2026-01-01T00:00:00Z",
        updated_at: "2026-01-01T00:00:00Z",
      },
    ];

    renderWithQuery(
      <ApBillLinesEditor
        billKind="standalone"
        standaloneClassification="legacy_pre_cutover_goods"
        priceMode="exclusive"
        supplyType="intra_state"
        roundingMode="none"
        currency="INR"
        lines={[{ ...createEmptyApBillLine(1), itc_eligibility: "ineligible" }]}
        onChange={jest.fn()}
        accounts={accounts}
        taxRates={[]}
      />
    );

    expect(screen.queryByRole("option", { name: /1300/ })).not.toBeInTheDocument();
    expect(screen.queryByRole("option", { name: /1310/ })).not.toBeInTheDocument();
    expect(screen.queryByRole("option", { name: /2150/ })).not.toBeInTheDocument();
    expect(screen.getByRole("option", { name: /5200/ })).toBeInTheDocument();
    expect(screen.getByRole("alert")).toHaveTextContent(/Blocked ITC/i);
  });
});

describe("AP 3D-2b Three-Way Match panel", () => {
  const baseMatch: ApBillMatchDetailsRead = {
    bill_id: "b-1",
    bill_number: null,
    bill_kind: "po_grn",
    bill_status: "draft",
    purchase_order_id: "po-1",
    po_number: "PO-001",
    currency: "INR",
    match_status: "mismatch_pending_override",
    match_override_reason: null,
    match_override_by_membership_id: null,
    match_override_at: null,
    price_tolerance_pct: "0.00",
    lines: [
      {
        bill_line_id: "bl-1",
        line_number: 1,
        description: "Widget",
        po_line_id: "pl-1",
        grn_line_id: "gl-1",
        current_bill_qty: "5.0000",
        bill_unit_price: "110.0000",
        bill_discount_pct: "0.00",
        bill_effective_unit_price: "110.0000",
        stored_expected_unit_cost: "100.0000",
        stored_grni_source: "post_cutover",
        stored_grni_amount: "500.00",
        stored_ppv_amount: "50.00",
        availability_status: "available",
        availability_message: null,
        po_qty: "10.0000",
        po_effective_unit_cost: "100.0000",
        grn_id: "grn-1",
        grn_number: "GRN-001",
        grn_qty_received: "5.0000",
        grn_returned_qty: "0.0000",
        grni_pool_kind: "post_cutover",
        grni_credit_amount: "500.00",
        previously_billed_qty: "0.0000",
        current_draft_qty: "5.0000",
        remaining_billable_qty: "5.0000",
        pending_credit_qty: "0.0000",
        over_billed_qty: "0.0000",
        price_variance_per_unit: "10.0000",
        price_variance_pct: "10.00",
        price_within_tolerance: false,
        qty_within_limit: true,
      },
    ],
  };

  test("hard-blocks override approval button when overbilling is detected", async () => {
    jest.spyOn(apService, "getApBillMatchDetails").mockResolvedValue({
      ...baseMatch,
      lines: [
        {
          ...baseMatch.lines[0]!,
          qty_within_limit: false,
          over_billed_qty: "2.0000",
          remaining_billable_qty: "0.0000",
        },
      ],
    });

    renderWithQuery(
      <ApMatchDetailsPanel
        billId="b-1"
        billVersion={1}
        canOverrideMatch
        isDraft
      />
    );

    expect(await screen.findByText(/cannot/i)).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: /Approve Price Override/i })
    ).not.toBeInTheDocument();
  });

  test("shows historical_mismatch explicitly instead of zero", async () => {
    jest.spyOn(apService, "getApBillMatchDetails").mockResolvedValue({
      ...baseMatch,
      lines: [
        {
          ...baseMatch.lines[0]!,
          availability_status: "historical_mismatch",
          availability_message: "Reconciliation residual found on GRN line.",
          remaining_billable_qty: null,
          previously_billed_qty: null,
        },
      ],
    });

    renderWithQuery(
      <ApMatchDetailsPanel
        billId="b-1"
        billVersion={1}
        canOverrideMatch
        isDraft
      />
    );

    expect(await screen.findByText("historical_mismatch")).toBeInTheDocument();
    expect(
      screen.getByText(/Reconciliation residual found on GRN line\./i)
    ).toBeInTheDocument();
  });

  test("submits override with justification and idempotency key", async () => {
    jest.spyOn(apService, "getApBillMatchDetails").mockResolvedValue(baseMatch);
    const approveSpy = jest
      .spyOn(apService, "approveApBillMatchOverride")
      .mockResolvedValue({} as never);

    renderWithQuery(
      <ApMatchDetailsPanel
        billId="b-1"
        billVersion={3}
        canOverrideMatch
        isDraft
      />
    );

    const openBtn = await screen.findByRole("button", {
      name: /Approve Price Override/i,
    });
    expect(openBtn.className).toContain("min-h-[44px]");
    fireEvent.click(openBtn);
    fireEvent.change(screen.getByLabelText(/Mandatory Justification/i), {
      target: { value: "Approved freight surcharge" },
    });
    fireEvent.click(
      screen.getByRole("button", { name: /Confirm Override Approval/i })
    );

    await waitFor(() => expect(approveSpy).toHaveBeenCalledTimes(1));
    expect(approveSpy).toHaveBeenCalledWith(
      "b-1",
      { expected_version: 3, reason: "Approved freight surcharge" },
      expect.any(String)
    );
  });
});

describe("AP 3D-2b reconciliation panels & idempotency retry", () => {
  test("AP reconciliation error state never displays zero", async () => {
    jest
      .spyOn(apService, "getApControlReconciliation")
      .mockRejectedValue(new Error("boom"));

    renderWithQuery(<ApControlPanel />);
    expect(
      await screen.findByText(/never displayed as zero/i)
    ).toBeInTheDocument();
  });

  test("GRNI reconciliation renders unexplained residuals prominently", async () => {
    jest.spyOn(apService, "getGrniControlReconciliation").mockResolvedValue({
      as_of_date: "2026-12-25",
      currency: "INR",
      grni_account_id: "acct-2150",
      grni_account_code: "2150",
      opening_seeded_grni: "100.00",
      post_cutover_grn_credits: "200.00",
      unbilled_rts_debits: "0.00",
      billed_rts_pending_debits: "0.00",
      posted_bill_grni_debits: "150.00",
      posted_return_note_credits: "0.00",
      subledger_grni_balance: "150.00",
      gl_procurement_ap_posted: "145.00",
      gl_manual_or_other: "0.00",
      gl_grni_balance: "145.00",
      variance: "5.00",
      unexplained_residuals: ["GRN-001 line 1 residual of 5.00"],
      is_reconciled: false,
    });

    renderWithQuery(<GrniControlPanel />);
    expect(
      await screen.findByText(/Unexplained historical GRNI residuals detected/i)
    ).toBeInTheDocument();
    expect(
      screen.getByText("GRN-001 line 1 residual of 5.00")
    ).toBeInTheDocument();
    expect(screen.getByText(/Attention required/i)).toBeInTheDocument();
  });

  test("useIdempotencyIntent reuses key across retries and blocks duplicate clicks", async () => {
    const keys: string[] = [];
    function Harness() {
      const intent = useIdempotencyIntent();
      return (
        <button
          type="button"
          onClick={() => {
            void intent
              .runOnce(async (k) => {
                keys.push(k);
                if (keys.length === 1) throw new Error("retry");
                return "ok";
              })
              .catch(() => {});
          }}
        >
          Submit
        </button>
      );
    }

    render(<Harness />);
    const btn = screen.getByRole("button", { name: "Submit" });
    fireEvent.click(btn);
    await waitFor(() => expect(keys).toHaveLength(1));
    fireEvent.click(btn);
    await waitFor(() => expect(keys).toHaveLength(2));
    expect(keys[0]).toBe(keys[1]);
  });
});

describe("AP 3D-2b live QA regression fixes", () => {
  test("never truncates posted GRNs to 20 per PO on bill or AP note pages", () => {
    const pages = [
      "../app/(dashboard)/finance/bills/new/page.tsx",
      "../app/(dashboard)/finance/bills/[id]/page.tsx",
      "../app/(dashboard)/finance/ap-notes/new/page.tsx",
    ];
    for (const rel of pages) {
      const src = fs.readFileSync(path.resolve(__dirname, rel), "utf-8");
      expect(src).not.toMatch(/MAX_PO_GRN_DETAILS/);
      expect(src).not.toMatch(/\.slice\(\s*0\s*,\s*20\s*\)/);
    }
  });

  test("bill preview reads organization invoice_rounding_mode and gst_state_code", () => {
    for (const rel of [
      "../app/(dashboard)/finance/bills/new/page.tsx",
      "../app/(dashboard)/finance/bills/[id]/page.tsx",
    ]) {
      const src = fs.readFileSync(path.resolve(__dirname, rel), "utf-8");
      expect(src).toContain("useOrganizationSettings");
      expect(src).toContain("invoice_rounding_mode");
      expect(src).not.toMatch(/const roundingMode:\s*InvoiceRoundingMode\s*=\s*"none"/);
    }
    const line = computeArLineAmountsExact({
      quantity: "1",
      unit_price: "100.42",
      discount_pct: "0",
      price_mode: "exclusive",
      supply_type: "intra_state",
      tax_regime: "gst",
      rate_pct: "18.000",
      cgst_rate_pct: "9.000",
      sgst_rate_pct: "9.000",
      igst_rate_pct: "18.000",
    });
    const totals = computeArDocumentTotalsExact([line], "rupee_nearest");
    expect(totals.roundOffAmount).toBe("0.50");
    expect(totals.grandTotal).toBe("119.00");
  });

  test("does not render duplicate 'FY FY2026-27' prefixes", () => {
    for (const rel of [
      "../app/(dashboard)/finance/bills/page.tsx",
      "../app/(dashboard)/finance/bills/[id]/page.tsx",
      "../app/(dashboard)/finance/ap-notes/page.tsx",
      "../app/(dashboard)/finance/ap-notes/[id]/page.tsx",
    ]) {
      const src = fs.readFileSync(path.resolve(__dirname, rel), "utf-8");
      expect(src).not.toMatch(/FY\s+\$\{[^}]*fy_code\}/);
      expect(src).not.toMatch(/FY\s+\{[^}]*fy_code\}/);
    }
  });

  test("AP note detail checks line-level is_quantity_settlement for RTS subtitle", () => {
    const src = fs.readFileSync(
      path.resolve(__dirname, "../app/(dashboard)/finance/ap-notes/[id]/page.tsx"),
      "utf-8"
    );
    expect(src).toContain("note.lines.some((ln) => ln.is_quantity_settlement)");
  });
});
