import fs from "node:fs";
import path from "node:path";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";

import {
  ALL_AR_PERMISSION_CODES,
  AR_PERMS,
  ArFeedback,
  checkGstinHint,
  computeArDocumentTotalsExact,
  computeArLineAmountsExact,
  computeGstinCheckChar,
  formatArErrorMessage,
  isArVersionConflictError,
} from "@/components/finance/ar-helpers";
import { FinanceRouteGuard } from "@/components/finance/finance-route-guard";
import { TaxGstPolicyCard } from "@/components/finance/tax-gst-policy-card";
import { useIdempotencyIntent } from "@/components/sales/sales-helpers";
import { arQueryKeys, fetchAllPages } from "@/hooks/use-ar";
import { ApiClientError } from "@/services/api-client";
import type { OrganizationSetting } from "@/types/api";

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

function renderWithQuery(ui: ReactNode) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>{ui}</QueryClientProvider>
  );
}

describe("AR 3D-1 exact BigInt tax & Sec 170 rounding parity", () => {
  test("intra-state 18% exclusive with Sec 170 +0.50 round-off matches backend", () => {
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
    expect(line.valid).toBe(true);
    expect(line.taxableCents.toString()).toBe("10042");
    expect(line.cgstCents.toString()).toBe("904");
    expect(line.sgstCents.toString()).toBe("904");
    expect(line.igstCents.toString()).toBe("0");

    const totals = computeArDocumentTotalsExact([line], "rupee_nearest");
    expect(totals.roundOffAmount).toBe("0.50");
    expect(totals.grandTotal).toBe("119.00");
  });

  test("Sec 170 .49 rounds down (-0.49) and 'none' keeps exact paise", () => {
    const line = computeArLineAmountsExact({
      quantity: "1",
      unit_price: "100.49",
      discount_pct: "0",
      price_mode: "exclusive",
      supply_type: "non_gst",
      tax_regime: "non_gst",
      rate_pct: "0",
      cgst_rate_pct: "0",
      sgst_rate_pct: "0",
      igst_rate_pct: "0",
    });
    const rounded = computeArDocumentTotalsExact([line], "rupee_nearest");
    expect(rounded.roundOffAmount).toBe("-0.49");
    expect(rounded.grandTotal).toBe("100.00");

    const exact = computeArDocumentTotalsExact([line], "none");
    expect(exact.roundOffAmount).toBe("0.00");
    expect(exact.grandTotal).toBe("100.49");
  });

  test("inter-state 5% inclusive extracts exact taxable value 100.00 + IGST 5.00", () => {
    const line = computeArLineAmountsExact({
      quantity: "1",
      unit_price: "105.00",
      discount_pct: "0",
      price_mode: "inclusive",
      supply_type: "inter_state",
      tax_regime: "gst",
      rate_pct: "5.000",
      cgst_rate_pct: "2.500",
      sgst_rate_pct: "2.500",
      igst_rate_pct: "5.000",
    });
    expect(line.taxableCents.toString()).toBe("10000");
    expect(line.igstCents.toString()).toBe("500");
    expect(line.cgstCents.toString()).toBe("0");
    expect(line.sgstCents.toString()).toBe("0");
    expect(line.lineTotalCents.toString()).toBe("10500");
  });

  test("intra-state inclusive odd-paisa split leaves zero 1-paise drift", () => {
    const line = computeArLineAmountsExact({
      quantity: "3",
      unit_price: "33.33",
      discount_pct: "0",
      price_mode: "inclusive",
      supply_type: "intra_state",
      tax_regime: "gst",
      rate_pct: "18.000",
      cgst_rate_pct: "9.000",
      sgst_rate_pct: "9.000",
      igst_rate_pct: "18.000",
    });
    expect(line.cgstCents + line.sgstCents).toBe(line.taxCents);
    expect(line.taxableCents + line.taxCents).toBe(line.lineTotalCents);
    expect(line.lineTotalCents.toString()).toBe("9999");
  });
});

describe("GSTIN checksum & active state code validation", () => {
  test("accepts valid computed GSTIN and rejects bad checksum, mismatch, and 25/28", () => {
    const check = computeGstinCheckChar("27AAPFU0939F1Z");
    const valid = `27AAPFU0939F1Z${check}`;
    expect(checkGstinHint(valid, "27").valid).toBe(true);
    expect(checkGstinHint(valid, "29").valid).toBe(false);
    expect(checkGstinHint("27AAPFU0939F1Z0", "27").valid).toBe(false);

    const old25 = `25AAPFU0939F1Z${computeGstinCheckChar("25AAPFU0939F1Z")}`;
    const old28 = `28AAPFU0939F1Z${computeGstinCheckChar("28AAPFU0939F1Z")}`;
    expect(checkGstinHint(old25).valid).toBe(false);
    expect(checkGstinHint(old28).valid).toBe(false);
  });
});

describe("AR 3D-1 error distinction (Rule #2: stale-version 409 vs business-rule 409)", () => {
  test("treats only version-conflict 409s as reloadable conflicts", () => {
    const stale = new ApiClientError(
      "AR invoice was modified concurrently. Reload and retry.",
      { status: 409, code: "conflict" }
    );
    expect(isArVersionConflictError(stale)).toBe(true);

    const bizCodes = [
      "einvoice_required_not_supported",
      "einvoice_applicability_unknown",
      "void_outside_original_period",
      "over_invoicing_blocked",
      "order_invoiced_externally",
      "invoice_date_before_last_issued",
      "invoice_has_active_notes",
      "invoice_has_payments",
      "period_closed",
    ];
    for (const code of bizCodes) {
      const err = new ApiClientError("Business rule blocked (reload not needed)", {
        status: 409,
        code,
      });
      expect(isArVersionConflictError(err)).toBe(false);
    }

    const voidErr = new ApiClientError("Outside period", {
      status: 409,
      code: "void_outside_original_period",
    });
    expect(formatArErrorMessage(voidErr, "fallback")).toMatch(/Credit Note/i);

    const sodErr = new ApiClientError("SoD blocked", {
      status: 403,
      code: "segregation_of_duties_violation",
    });
    expect(formatArErrorMessage(sodErr, "fallback")).toMatch(/allow_self_issue_invoice/i);
  });
});

describe("AR 3D-1 role gating, org-switch cache isolation, and double-click idempotency", () => {
  beforeEach(() => {
    mockPermissions = new Set();
    mockOrgId = "org-1";
  });

  test("denies all 14 AR permissions by default (non-Admin roles)", () => {
    expect(ALL_AR_PERMISSION_CODES).toHaveLength(14);
    for (const perm of ALL_AR_PERMISSION_CODES) {
      const { unmount } = renderWithQuery(
        <FinanceRouteGuard permission={perm} title="Restricted AR">
          <div>SECRET AR CONTENT</div>
        </FinanceRouteGuard>
      );
      expect(screen.queryByText("SECRET AR CONTENT")).not.toBeInTheDocument();
      expect(
        screen.getByRole("heading", {
          name: /You do not have access to this Finance view/i,
        })
      ).toBeInTheDocument();
      unmount();
    }
  });

  test("grants access when exact AR permission is present", () => {
    mockPermissions = new Set([AR_PERMS.INVOICES_READ]);
    renderWithQuery(
      <FinanceRouteGuard permission={AR_PERMS.INVOICES_READ} title="AR Invoices">
        <div>AR INVOICES ALLOWED</div>
      </FinanceRouteGuard>
    );
    expect(screen.getByText("AR INVOICES ALLOWED")).toBeInTheDocument();
  });

  test("query keys strictly isolate tenant caches under ['finance', tenantId, ...]", () => {
    expect(arQueryKeys.invoices("org-A", {})).toEqual([
      "finance",
      "org-A",
      "invoices",
      {},
    ]);
    expect(arQueryKeys.invoices("org-B", {})).toEqual([
      "finance",
      "org-B",
      "invoices",
      {},
    ]);
    expect(arQueryKeys.reconciliation("org-A", "2026-04-30")).not.toEqual(
      arQueryKeys.reconciliation("org-B", "2026-04-30")
    );
  });

  test("useIdempotencyIntent.runOnce guarantees a single POST on rapid double-click", async () => {
    const fn = jest.fn(async (key: string) => {
      await new Promise((resolve) => setTimeout(resolve, 40));
      return key;
    });
    function DoubleClickButton() {
      const intent = useIdempotencyIntent();
      return (
        <button
          type="button"
          onClick={() => {
            void intent.runOnce(fn);
          }}
        >
          Issue
        </button>
      );
    }
    render(<DoubleClickButton />);
    const btn = screen.getByRole("button", { name: "Issue" });
    fireEvent.click(btn);
    fireEvent.click(btn);
    await waitFor(() => expect(fn).toHaveBeenCalledTimes(1));
  });

  test("TaxGstPolicyCard renders 44px mobile touch targets and warns on SoD toggle", async () => {
    const settings = {
      id: "s1",
      tenant_id: "org-1",
      default_currency: "INR",
      timezone: "Asia/Kolkata",
      locale: "en-IN",
      date_format: "YYYY-MM-DD",
      feature_flags: {},
      security_settings: {},
      allow_negative_stock: false,
      allow_self_approval_procurement: false,
      default_over_receipt_tolerance_pct: "0.00",
      gl_functional_currency: "INR",
      gl_initialized_at: "2026-04-01T00:00:00Z",
      gl_posting_enabled: true,
      allow_self_posting_journal: false,
      fiscal_year_start_month: 4,
      accounting_basis: "accrual",
      gst_registered: true,
      is_composition_scheme: false,
      gstin: `27AAPFU0939F1Z${computeGstinCheckChar("27AAPFU0939F1Z")}`,
      gst_state_code: "27",
      annual_turnover_over_5cr: false,
      einvoice_applicability: "not_applicable",
      tax_inclusive_pricing_default: false,
      invoice_rounding_mode: "rupee_nearest",
      allow_self_issue_invoice: false,
      default_invoice_series_prefix: "INV",
      ar_control_account_id: null,
      default_sales_revenue_account_id: null,
      default_service_revenue_account_id: null,
      sales_contra_account_id: null,
      round_off_income_account_id: null,
      round_off_expense_account_id: null,
      inventory_gl_enabled: false,
      inventory_gl_cutover_date: null,
      inventory_gl_cutover_at: null,
      inventory_account_id: null,
      inventory_in_transit_account_id: null,
      inventory_adjustment_account_id: null,
      grni_account_id: null,
      ppv_account_id: null,
      opening_balance_equity_account_id: null,
      created_at: "2026-04-01T00:00:00Z",
      updated_at: "2026-04-01T00:00:00Z",
    } as OrganizationSetting;

    const onUpdate = jest.fn(async () => settings);
    render(
      <TaxGstPolicyCard settings={settings} saving={false} onUpdate={onUpdate} />
    );

    const saveBtn = screen.getByRole("button", { name: /Save Tax & GST Policy/i });
    expect(saveBtn.className).toContain("min-h-[44px]");

    const sodSwitch = screen.getByRole("switch");
    expect(sodSwitch.className).toContain("min-h-[44px]");
    fireEvent.click(sodSwitch);
    expect(screen.getByText(/Enable AR invoice self-issuance\?/i)).toBeInTheDocument();
  });

  test("ArFeedback renders Reload button only for stale-version 409, not business-rule 409", () => {
    const onReload = jest.fn();
    const staleErr = new ApiClientError(
      "AR invoice was modified concurrently. Reload and retry.",
      { status: 409, code: "conflict" }
    );
    const { rerender } = render(
      <ArFeedback error={staleErr} fallback="failed" onReload={onReload} />
    );
    const reloadBtn = screen.getByRole("button", { name: /Reload latest/i });
    expect(reloadBtn.className).toContain("min-h-[44px]");
    fireEvent.click(reloadBtn);
    expect(onReload).toHaveBeenCalledTimes(1);

    const bizErr = new ApiClientError("Blocked by e-invoice policy", {
      status: 409,
      code: "einvoice_required_not_supported",
    });
    rerender(<ArFeedback error={bizErr} fallback="failed" onReload={onReload} />);
    expect(screen.queryByRole("button", { name: /Reload latest/i })).not.toBeInTheDocument();
  });

  test("AR pages never pass limit > 100 to /finance/accounts or /crm/accounts", () => {
    const files = [
      "../app/(dashboard)/finance/taxes/page.tsx",
      "../app/(dashboard)/finance/invoices/new/page.tsx",
      "../app/(dashboard)/finance/invoices/[id]/page.tsx",
    ];
    for (const rel of files) {
      const src = fs.readFileSync(path.resolve(__dirname, rel), "utf-8");
      const matches = src.matchAll(/(useFinanceAccounts|useAccounts)\([^)]*limit:\s*(\d+)/g);
      for (const m of matches) {
        expect(Number(m[2])).toBeLessThanOrEqual(100);
      }
    }
  });

  test("AR account selectors paginate beyond 100 eligible accounts and filter liability server-side", async () => {
    const mockFetch = jest.fn(async (limit: number, offset: number) => {
      const total = 125;
      const count = Math.max(0, Math.min(limit, total - offset));
      return {
        items: Array.from({ length: count }, (_, idx) => ({ id: `acct-${offset + idx}` })),
        meta: { total, limit, offset },
      };
    });
    const combined = await fetchAllPages(mockFetch);
    expect(mockFetch).toHaveBeenCalledTimes(2);
    expect(mockFetch).toHaveBeenNthCalledWith(1, 100, 0, undefined);
    expect(mockFetch).toHaveBeenNthCalledWith(2, 100, 100, undefined);
    expect(combined.items).toHaveLength(125);
    expect(combined.items[124]?.id).toBe("acct-124");

    const taxesSrc = fs.readFileSync(
      path.resolve(__dirname, "../app/(dashboard)/finance/taxes/page.tsx"),
      "utf-8"
    );
    expect(taxesSrc).toContain("useAllFinanceAccounts");
    expect(taxesSrc).toMatch(/useAllFinanceAccounts\(\s*\{[^}]*account_type:\s*"liability"/);

    const newInvSrc = fs.readFileSync(
      path.resolve(__dirname, "../app/(dashboard)/finance/invoices/new/page.tsx"),
      "utf-8"
    );
    expect(newInvSrc).toContain("useAllCrmAccounts");
    expect(newInvSrc).toContain("useAllFinanceAccounts");

    const detailInvSrc = fs.readFileSync(
      path.resolve(__dirname, "../app/(dashboard)/finance/invoices/[id]/page.tsx"),
      "utf-8"
    );
    expect(detailInvSrc).toContain("useAllFinanceAccounts");
  });

  test("draft invoice editor treats auto-resolved PoS as empty override unless override reason exists", () => {
    const detailInvSrc = fs.readFileSync(
      path.resolve(__dirname, "../app/(dashboard)/finance/invoices/[id]/page.tsx"),
      "utf-8"
    );
    expect(detailInvSrc).not.toMatch(
      /setEditPosState\((invoice|refreshed\.data)\.place_of_supply_state_code\s*\?\?\s*""\)/
    );
    expect(detailInvSrc).toMatch(
      /invoice\.place_of_supply_override_reason\s*\?\s*\(invoice\.place_of_supply_state_code/
    );
    expect(detailInvSrc).toMatch(
      /refreshed\.data\.place_of_supply_override_reason\s*\?\s*\(refreshed\.data\.place_of_supply_state_code/
    );
  });
});
