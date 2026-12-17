import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import type { ReactElement } from "react";

import ProcurementOrdersPage from "@/app/(dashboard)/procurement/orders/page";
import ProcurementOrderDetailPage from "@/app/(dashboard)/procurement/orders/[id]/page";
import ProcurementReceiptsPage from "@/app/(dashboard)/procurement/receipts/page";
import ProcurementRequisitionDetailPage from "@/app/(dashboard)/procurement/requisitions/[id]/page";
import ProcurementSuppliersPage from "@/app/(dashboard)/procurement/suppliers/page";
import { ALL_PROCUREMENT_PERMISSION_CODES } from "@/components/procurement/procurement-helpers";
import { useAuth } from "@/hooks/use-auth";

let mockedParamsId = "doc-1";

jest.mock("next/navigation", () => ({
  useRouter: () => ({ replace: jest.fn(), push: jest.fn() }),
  usePathname: () => "/procurement/suppliers",
  useParams: () => ({ id: mockedParamsId }),
  useSearchParams: () => new URLSearchParams(),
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

function json(body: unknown, status = 200): Response {
  return {
    ok: status < 400,
    status,
    json: async () => body,
    text: async () => JSON.stringify(body),
  } as Response;
}

function renderWithAdminAuth(
  element: ReactElement,
  permissions: readonly string[] = [
    ...ALL_PROCUREMENT_PERMISSION_CODES,
    "sales:products:read",
    "inventory:warehouses:read",
  ]
) {
  const permSet = new Set(permissions);
  mockedUseAuth.mockReturnValue({
    context: {
      user: {
        id: "u1",
        email: "admin@acme.test",
        status: "active",
        is_email_verified: true,
        last_login_at: null,
        created_at: "2026-12-16T00:00:00Z",
        profile: null,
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
      permissions: [...permissions],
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
  return render(<QueryClientProvider client={client}>{element}</QueryClientProvider>);
}

describe("Procurement 3B UI workflows: idempotency, 409 reset, SoD 403, over-receipts & exports", () => {
  afterEach(() => {
    globalThis.fetch = originalFetch;
    jest.clearAllMocks();
  });

  it("sends exactly one POST request when double-clicking New Supplier create", async () => {
    const postKeys: string[] = [];
    const deferred = { release: () => {} };

    globalThis.fetch = jest.fn(async (input, init) => {
      const url = String(input);
      const method = init?.method ?? "GET";
      if (url.includes("/procurement/suppliers") && method === "GET") {
        return json({ items: [], meta: { total: 0, limit: 20, offset: 0 } });
      }
      if (url.endsWith("/procurement/suppliers") && method === "POST") {
        const headers = new Headers(init?.headers);
        postKeys.push(headers.get("Idempotency-Key") ?? "");
        await new Promise<void>((resolve) => {
          deferred.release = resolve;
        });
        return json(
          {
            id: "sup-1",
            code: "SUP-001",
            name: "Acme Components",
            legal_name: null,
            email: null,
            phone: null,
            website: null,
            contact_name: null,
            contact_email: null,
            contact_phone: null,
            address: null,
            payment_terms_days: 30,
            payment_terms_label: null,
            currency: "USD",
            tax_id: null,
            tax_registration_type: null,
            country_code: null,
            state_code: null,
            notes: null,
            is_active: true,
            version: 1,
            created_at: "2026-12-16T00:00:00Z",
            updated_at: "2026-12-16T00:00:00Z",
          },
          201
        );
      }
      throw new Error(`Unexpected fetch ${method} ${url}`);
    }) as typeof fetch;

    renderWithAdminAuth(<ProcurementSuppliersPage />);
    fireEvent.click(await screen.findByRole("button", { name: /New Supplier/i }));

    fireEvent.change(screen.getByLabelText(/^Code \*/i), { target: { value: "SUP-001" } });
    fireEvent.change(screen.getByLabelText(/^Supplier Name \*/i), {
      target: { value: "Acme Components" },
    });

    const submitBtn = screen.getByRole("button", { name: "Create supplier" });
    fireEvent.click(submitBtn);
    fireEvent.click(submitBtn);

    await waitFor(() => expect(postKeys).toHaveLength(1));
    expect(postKeys[0]).toBeTruthy();

    deferred.release();
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  });

  it("resets stale local draft edit state when clicking Reload after a 409 conflict", async () => {
    mockedParamsId = "pr-1";
    let version = 1;
    let serverJustification = "Initial Justification";

    globalThis.fetch = jest.fn(async (input, init) => {
      const url = String(input);
      const method = init?.method ?? "GET";
      if (url.endsWith("/procurement/requisitions/pr-1") && method === "GET") {
        return json({
          id: "pr-1",
          pr_number: "PR-2026-000010",
          requester_membership_id: "mem-1",
          requester_name: "Alice",
          warehouse_id: null,
          warehouse_code: null,
          warehouse_name: null,
          status: "draft",
          currency: "USD",
          needed_by_date: null,
          justification: serverJustification,
          estimated_total: "100.00",
          submitted_at: null,
          approved_at: null,
          approved_by_membership_id: null,
          approver_name: null,
          rejected_at: null,
          rejected_by_membership_id: null,
          rejecter_name: null,
          rejection_reason: null,
          converted_at: null,
          version,
          created_at: "2026-12-16T00:00:00Z",
          updated_at: "2026-12-16T00:00:00Z",
          lines: [
            {
              id: "prl-1",
              requisition_id: "pr-1",
              product_id: "prod-1",
              suggested_supplier_id: null,
              suggested_supplier_name: null,
              line_number: 1,
              sku: "WIDGET-1",
              product_name: "Widget",
              product_type: "good",
              unit_of_measure: "EA",
              quantity: "2.0000",
              estimated_unit_cost: "50.00",
              line_total: "100.00",
              currency: "USD",
              notes: null,
            },
          ],
        });
      }
      if (url.includes("/procurement/suppliers") && method === "GET") {
        return json({ items: [], meta: { total: 0, limit: 100, offset: 0 } });
      }
      if (url.includes("/sales/products") && method === "GET") {
        return json({
          items: [
            {
              id: "prod-1",
              sku: "WIDGET-1",
              name: "Widget",
              product_type: "good",
              unit_of_measure: "EA",
              is_active: true,
            },
          ],
          meta: { total: 1, limit: 100, offset: 0 },
        });
      }
      if (url.includes("/inventory/warehouses") && method === "GET") {
        return json({ items: [], meta: { total: 0, limit: 100, offset: 0 } });
      }
      if (url.endsWith("/procurement/requisitions/pr-1") && method === "PATCH") {
        version = 2;
        serverJustification = "Latest Server Justification";
        return json(
          { error: { code: "version_conflict", message: "Stale expected_version." } },
          409
        );
      }
      throw new Error(`Unexpected fetch ${method} ${url}`);
    }) as typeof fetch;

    renderWithAdminAuth(<ProcurementRequisitionDetailPage />);
    fireEvent.click(await screen.findByRole("button", { name: /Edit draft/i }));
    await screen.findByText(/WIDGET-1 — Widget/i);

    const justInput = screen.getByLabelText("Justification");
    fireEvent.change(justInput, { target: { value: "Stale Local Edit" } });
    fireEvent.click(screen.getByRole("button", { name: "Save draft" }));

    const reloadBtn = await screen.findByRole("button", { name: "Reload" });
    fireEvent.click(reloadBtn);

    await waitFor(() =>
      expect(screen.getByText("Latest Server Justification")).toBeInTheDocument()
    );
    expect(screen.queryByDisplayValue("Stale Local Edit")).not.toBeInTheDocument();
  });

  it("shows explicit Segregation of Duties message when approving own PO returns 403", async () => {
    mockedParamsId = "po-1";
    globalThis.fetch = jest.fn(async (input, init) => {
      const url = String(input);
      const method = init?.method ?? "GET";
      if (url.endsWith("/procurement/orders/po-1") && method === "GET") {
        return json({
          id: "po-1",
          po_number: "PO-2026-000012",
          supplier_id: "sup-1",
          supplier_code: "SUP-1",
          supplier_name: "Acme Supplier",
          requisition_id: null,
          warehouse_id: "wh-1",
          warehouse_code: "MAIN",
          warehouse_name: "Main Warehouse",
          creator_membership_id: "mem-1",
          creator_name: "Admin User",
          status: "draft",
          currency: "USD",
          payment_terms_days: 30,
          expected_delivery_date: null,
          subtotal_amount: "500.00",
          discount_total: "0.00",
          grand_total: "500.00",
          approved_at: null,
          approved_by_membership_id: null,
          approver_name: null,
          sent_at: null,
          closed_at: null,
          closed_reason: null,
          cancelled_at: null,
          cancellation_reason: null,
          notes: null,
          version: 1,
          created_at: "2026-12-16T00:00:00Z",
          updated_at: "2026-12-16T00:00:00Z",
          lines: [],
        });
      }
      if (url.endsWith("/procurement/orders/po-1/approve") && method === "POST") {
        return json(
          {
            error: {
              code: "segregation_of_duties_violation",
              message: "Creator cannot approve own PO",
            },
          },
          403
        );
      }
      throw new Error(`Unexpected fetch ${method} ${url}`);
    }) as typeof fetch;

    renderWithAdminAuth(<ProcurementOrderDetailPage />);
    fireEvent.click(await screen.findByRole("button", { name: "Approve" }));
    fireEvent.click(await screen.findByRole("button", { name: "Approve PO" }));

    expect(
      await screen.findByText(/Segregation of Duties: You cannot approve a document/i)
    ).toBeInTheDocument();
  });

  it("displays Service non-receivable badge, per-line over-receipt errors, and gates Export CSV with per-currency display", async () => {
    globalThis.fetch = jest.fn(async (input, init) => {
      const url = String(input);
      const method = init?.method ?? "GET";
      if (url.includes("/procurement/receipts") && method === "GET") {
        return json({ items: [], meta: { total: 0, limit: 20, offset: 0 } });
      }
      if (url.includes("/procurement/orders/") && method === "GET") {
        return json({
          id: "po-1",
          po_number: "PO-2026-000099",
          supplier_id: "sup-1",
          supplier_code: "SUP-1",
          supplier_name: "Vendor One",
          requisition_id: null,
          warehouse_id: "wh-1",
          warehouse_code: "MAIN",
          warehouse_name: "Main",
          creator_membership_id: "mem-2",
          creator_name: "Buyer",
          status: "sent",
          currency: "EUR",
          payment_terms_days: 30,
          expected_delivery_date: null,
          subtotal_amount: "1200.00",
          discount_total: "0.00",
          grand_total: "1200.00",
          approved_at: null,
          approved_by_membership_id: "mem-1",
          approver_name: "Admin",
          sent_at: "2026-12-16T01:00:00Z",
          closed_at: null,
          closed_reason: null,
          cancelled_at: null,
          cancellation_reason: null,
          notes: null,
          version: 3,
          created_at: "2026-12-16T00:00:00Z",
          updated_at: "2026-12-16T00:00:00Z",
          lines: [
            {
              id: "pol-good",
              purchase_order_id: "po-1",
              requisition_line_id: null,
              product_id: "prod-1",
              line_number: 1,
              sku: "WIDGET-1",
              product_name: "Steel Widget",
              product_type: "good",
              unit_of_measure: "EA",
              quantity: "10.0000",
              received_qty: "0.0000",
              over_receipt_tolerance_pct: "5.00",
              unit_cost: "100.00",
              discount_pct: "0.00",
              line_total: "1000.00",
              currency: "EUR",
            },
            {
              id: "pol-svc",
              purchase_order_id: "po-1",
              requisition_line_id: null,
              product_id: "prod-2",
              line_number: 2,
              sku: "CONSULT-1",
              product_name: "Installation Fee",
              product_type: "service",
              unit_of_measure: "HR",
              quantity: "2.0000",
              received_qty: "0.0000",
              over_receipt_tolerance_pct: "0.00",
              unit_cost: "100.00",
              discount_pct: "0.00",
              line_total: "200.00",
              currency: "EUR",
            },
          ],
        });
      }
      if (url.includes("/procurement/orders") && method === "GET") {
        return json({
          items: [
            {
              id: "po-1",
              po_number: "PO-2026-000099",
              supplier_id: "sup-1",
              supplier_code: "SUP-1",
              supplier_name: "Vendor One",
              requisition_id: null,
              warehouse_id: "wh-1",
              warehouse_code: "MAIN",
              warehouse_name: "Main",
              creator_membership_id: "mem-2",
              creator_name: "Buyer",
              status: "sent",
              currency: "EUR",
              payment_terms_days: 30,
              expected_delivery_date: null,
              subtotal_amount: "1200.00",
              discount_total: "0.00",
              grand_total: "1200.00",
              approved_at: null,
              approved_by_membership_id: "mem-1",
              approver_name: "Admin",
              sent_at: "2026-12-16T01:00:00Z",
              closed_at: null,
              closed_reason: null,
              cancelled_at: null,
              cancellation_reason: null,
              notes: null,
              version: 3,
              created_at: "2026-12-16T00:00:00Z",
              updated_at: "2026-12-16T00:00:00Z",
            },
          ],
          meta: { total: 1, limit: 100, offset: 0 },
        });
      }
      if (url.endsWith("/procurement/receipts") && method === "POST") {
        return json(
          {
            error: {
              code: "over_receipt_exceeded",
              message:
                "Over-receipt tolerance exceeded for product 'WIDGET-1': cumulative 15.0000 exceeds max 10.5000.",
            },
          },
          409
        );
      }
      throw new Error(`Unexpected fetch ${method} ${url}`);
    }) as typeof fetch;

    const receiptsView = renderWithAdminAuth(<ProcurementReceiptsPage />);
    fireEvent.click(await screen.findByRole("button", { name: /New Goods Receipt/i }));

    await screen.findByText(/PO-2026-000099/i);
    fireEvent.change(screen.getByLabelText(/Purchase Order \*/i), {
      target: { value: "po-1" },
    });

    expect(await screen.findByText("Service — Not receivable")).toBeInTheDocument();
    expect(screen.getByText(/Max allowed \(5\.00% tol\): 10\.5000/i)).toBeInTheDocument();

    const qtyInput = screen.getByLabelText("Receive quantity for WIDGET-1");
    fireEvent.change(qtyInput, { target: { value: "15" } });
    fireEvent.click(screen.getByRole("button", { name: "Create draft receipt" }));

    await waitFor(() =>
      expect(
        screen.getAllByText(/Over-receipt tolerance exceeded for product 'WIDGET-1'/i).length
      ).toBeGreaterThanOrEqual(1)
    );
    receiptsView.unmount();

    // Per-currency display and export gating on Purchase Orders list
    const ordersView = renderWithAdminAuth(<ProcurementOrdersPage />, [
      "procurement:orders:read",
    ]);
    expect(await screen.findByText("EUR 1,200.00")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Export CSV/i })).not.toBeInTheDocument();
    ordersView.unmount();
  });
});
