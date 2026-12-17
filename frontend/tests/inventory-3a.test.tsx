import { randomUUID } from "node:crypto";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import type { ReactElement } from "react";

import InventoryLedgerPage from "@/app/(dashboard)/inventory/ledger/page";
import InventoryStockPage from "@/app/(dashboard)/inventory/page";
import InventoryReservationsPage from "@/app/(dashboard)/inventory/reservations/page";
import InventoryTransferDetailPage from "@/app/(dashboard)/inventory/transfers/[id]/page";
import InventoryTransfersPage from "@/app/(dashboard)/inventory/transfers/page";
import InventoryWarehousesPage from "@/app/(dashboard)/inventory/warehouses/page";
import SalesOrderDetailPage from "@/app/(dashboard)/sales/orders/[id]/page";
import OrganizationsSettingsPage from "@/app/(dashboard)/settings/organizations/page";
import {
  ALL_INVENTORY_PERMISSION_CODES,
  INVENTORY_PERMS,
} from "@/components/inventory/inventory-helpers";
import { AppShell } from "@/components/layout/app-shell";
import { SALES_PERMS } from "@/components/sales/sales-helpers";
import { useAuth } from "@/hooks/use-auth";

jest.mock("next/navigation", () => ({
  useRouter: () => ({ push: jest.fn(), replace: jest.fn() }),
  usePathname: () => "/inventory",
  useParams: () => ({ id: "rec-1" }),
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

function renderWithAuth(page: ReactElement, permissions: string[], orgId = "org-1") {
  const permSet = new Set(permissions);
  mockedUseAuth.mockReturnValue({
    context: {
      user: {
        id: "u1",
        email: "user@acme.test",
        status: "active",
        is_email_verified: true,
        last_login_at: null,
        created_at: "2026-12-14T00:00:00Z",
        profile: {
          id: "p1",
          user_id: "u1",
          full_name: "Inventory User",
          display_name: null,
          phone: null,
          job_title: null,
          avatar_url: null,
          preferences: {},
        },
      },
      session_id: "s1",
      active_organization: {
        id: orgId,
        name: "Acme Org",
        slug: "acme-org",
        status: "active",
        industry: null,
        membership_id: "m1",
        membership_status: "active",
        is_default: true,
      },
      organizations: [
        {
          id: orgId,
          name: "Acme Org",
          slug: "acme-org",
          status: "active",
          industry: null,
          membership_id: "m1",
          membership_status: "active",
          is_default: true,
        },
      ],
      permissions,
    },
    hasPermission: (code: string) => permSet.has(code),
    switchOrganization: jest.fn(),
    isSwitchingOrganization: false,
    logout: jest.fn(),
    isLoggingOut: false,
  } as unknown as ReturnType<typeof useAuth>);

  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <QueryClientProvider client={client}>{page}</QueryClientProvider>
  );
}

const mainWarehouse = {
  id: "wh-main",
  code: "MAIN",
  name: "Main Warehouse",
  branch_id: null,
  address: { line1: "HQ" },
  is_default: true,
  is_active: true,
  version: 1,
  created_at: "2026-12-14T00:00:00Z",
  updated_at: "2026-12-14T00:00:00Z",
};

const sampleStockRow = {
  id: "bal-1",
  warehouse_id: "wh-main",
  warehouse_code: "MAIN",
  warehouse_name: "Main Warehouse",
  product_id: "prod-1",
  sku: "SKU-WIDGET",
  product_name: "Steel Widget",
  unit_of_measure: "unit",
  on_hand_qty: "10.0000",
  reserved_qty: "2.0000",
  available_qty: "8.0000",
  reorder_point: "5.0000",
  is_low_stock: false,
  last_movement_at: "2026-12-14T00:00:00Z",
  version: 1,
  updated_at: "2026-12-14T00:00:00Z",
};

describe("Phase 3A Inventory UI, RBAC gating, concurrency & shortage table", () => {
  beforeEach(() => {
    Object.defineProperty(globalThis.crypto, "randomUUID", {
      configurable: true,
      value: randomUUID,
    });
  });

  afterEach(() => {
    globalThis.fetch = originalFetch;
    jest.restoreAllMocks();
  });

  it("exports all 12 Phase 3A inventory permission codes", () => {
    expect(new Set(ALL_INVENTORY_PERMISSION_CODES).size).toBe(12);
  });

  it("hides Inventory sidebar links without permission and scopes Sales Rep links", () => {
    const emptyView = renderWithAuth(
      <AppShell>
        <div>Body</div>
      </AppShell>,
      []
    );
    expect(screen.queryByText("Inventory")).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Stock Balances" })).not.toBeInTheDocument();
    emptyView.unmount();

    renderWithAuth(
      <AppShell>
        <div>Body</div>
      </AppShell>,
      [
        INVENTORY_PERMS.WAREHOUSES_READ,
        INVENTORY_PERMS.STOCK_READ,
        INVENTORY_PERMS.RESERVATIONS_READ,
      ]
    );
    expect(screen.getByText("Inventory")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Stock Balances" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Warehouses" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Stock Ledger" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Reservations" })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Transfers" })).not.toBeInTheDocument();
  });

  it("gates stock adjustment, reorder edit, and CSV export buttons by role", async () => {
    globalThis.fetch = jest.fn(async (input) => {
      const url = String(input);
      if (url.includes("/inventory/stock")) {
        return json({ items: [sampleStockRow], meta: { total: 1, limit: 20, offset: 0 } });
      }
      if (url.includes("/inventory/warehouses")) {
        return json({ items: [mainWarehouse], meta: { total: 1, limit: 100, offset: 0 } });
      }
      if (url.includes("/inventory/ledger")) {
        return json({ items: [], meta: { total: 0, limit: 25, offset: 0 } });
      }
      if (url.includes("/inventory/reservations")) {
        return json({ items: [], meta: { total: 0, limit: 20, offset: 0 } });
      }
      throw new Error(`Unexpected fetch ${url}`);
    }) as typeof fetch;

    // Sales Rep: sees aggregate quantities only, NO adjust / reorder / export buttons
    const repStock = renderWithAuth(<InventoryStockPage />, [
      INVENTORY_PERMS.STOCK_READ,
      INVENTORY_PERMS.WAREHOUSES_READ,
    ]);
    expect(await screen.findByText("SKU-WIDGET")).toBeInTheDocument();
    expect(screen.getByText("10.0000")).toBeInTheDocument();
    expect(screen.getByText("2.0000")).toBeInTheDocument();
    expect(screen.getByText("8.0000")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Adjust Stock" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Export CSV" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Reorder" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Adjust" })).not.toBeInTheDocument();
    repStock.unmount();

    // Rep on Ledger: sees no Export CSV
    const repLedger = renderWithAuth(<InventoryLedgerPage />, [
      INVENTORY_PERMS.STOCK_READ,
    ]);
    await screen.findByText("No stock movements recorded");
    expect(screen.queryByRole("button", { name: "Export CSV" })).not.toBeInTheDocument();
    repLedger.unmount();

    // Rep on Reservations: sees no Release button
    const repRes = renderWithAuth(<InventoryReservationsPage />, [
      INVENTORY_PERMS.RESERVATIONS_READ,
    ]);
    await screen.findByText("No stock reservations found");
    expect(screen.queryByRole("button", { name: "Release" })).not.toBeInTheDocument();
    repRes.unmount();

    // Manager with adjust + export: sees all controls
    renderWithAuth(<InventoryStockPage />, [
      INVENTORY_PERMS.STOCK_READ,
      INVENTORY_PERMS.STOCK_ADJUST,
      INVENTORY_PERMS.STOCK_EXPORT,
      INVENTORY_PERMS.WAREHOUSES_READ,
    ]);
    expect(await screen.findByRole("button", { name: "Reorder" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Adjust Stock" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Export CSV" })).toBeInTheDocument();
  });

  it("sends only one POST /inventory/adjustments with Idempotency-Key on rapid double-click", async () => {
    let resolvePost!: (res: Response) => void;
    const postPromise = new Promise<Response>((resolve) => {
      resolvePost = resolve;
    });
    const adjustmentCalls: Array<{ headers: Headers; body: string }> = [];

    globalThis.fetch = jest.fn(async (input, init) => {
      const url = String(input);
      if (url.includes("/inventory/stock")) {
        return json({ items: [sampleStockRow], meta: { total: 1, limit: 20, offset: 0 } });
      }
      if (url.includes("/inventory/warehouses")) {
        return json({ items: [mainWarehouse], meta: { total: 1, limit: 100, offset: 0 } });
      }
      if (url.includes("/sales/products")) {
        return json({
          items: [
            {
              id: "prod-1",
              sku: "SKU-WIDGET",
              name: "Steel Widget",
              product_type: "good",
              unit_of_measure: "unit",
              default_unit_price: "25.0000",
              currency: "USD",
              is_active: true,
            },
          ],
          meta: { total: 1, limit: 100, offset: 0 },
        });
      }
      if (url.endsWith("/inventory/adjustments") && init?.method === "POST") {
        adjustmentCalls.push({
          headers: new Headers(init.headers),
          body: String(init.body ?? ""),
        });
        return postPromise;
      }
      throw new Error(`Unexpected fetch ${url}`);
    }) as typeof fetch;

    renderWithAuth(<InventoryStockPage />, [
      INVENTORY_PERMS.STOCK_READ,
      INVENTORY_PERMS.STOCK_ADJUST,
      INVENTORY_PERMS.WAREHOUSES_READ,
      SALES_PERMS.PRODUCTS_READ,
    ]);

    expect(await screen.findByText("SKU-WIDGET")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Adjust Stock" }));

    const dialog = await screen.findByRole("dialog", { name: "Post stock adjustment" });
    fireEvent.change(within(dialog).getByLabelText("Product (goods only)"), {
      target: { value: "prod-1" },
    });
    fireEvent.change(within(dialog).getByLabelText("Movement type"), {
      target: { value: "opening_balance" },
    });
    fireEvent.change(within(dialog).getByLabelText("Quantity"), {
      target: { value: "25.0000" },
    });
    fireEvent.change(within(dialog).getByLabelText("Unit cost"), {
      target: { value: "12.5000" },
    });
    fireEvent.change(within(dialog).getByLabelText("Reason"), {
      target: { value: "Initial opening stock" },
    });

    const form = dialog.querySelector("form") as HTMLFormElement;
    fireEvent.submit(form);
    fireEvent.submit(form);

    await waitFor(() => expect(adjustmentCalls).toHaveLength(1));
    expect(adjustmentCalls[0]?.headers.get("Idempotency-Key")).toBeTruthy();

    await act(async () => {
      resolvePost(
        json({
          balance: { ...sampleStockRow, on_hand_qty: "25.0000", available_qty: "23.0000" },
          ledger_entry: {
            id: "led-1",
            warehouse_id: "wh-main",
            warehouse_code: "MAIN",
            product_id: "prod-1",
            sku: "SKU-WIDGET",
            product_name: "Steel Widget",
            movement_type: "opening_balance",
            quantity_delta: "25.0000",
            balance_after: "25.0000",
            unit_cost: "12.5000",
            currency: "USD",
            reference_type: "adjustment",
            reference_id: null,
            reference_number: null,
            reason: "Initial opening stock",
            actor_membership_id: "m1",
            occurred_at: "2026-12-14T00:00:00Z",
            created_at: "2026-12-14T00:00:00Z",
          },
        })
      );
    });

    await waitFor(() =>
      expect(screen.queryByRole("dialog", { name: "Post stock adjustment" })).not.toBeInTheDocument()
    );
  });

  it("displays clear 422 validation messages on stock adjustment form", async () => {
    globalThis.fetch = jest.fn(async (input, init) => {
      const url = String(input);
      if (url.includes("/inventory/stock")) {
        return json({ items: [sampleStockRow], meta: { total: 1, limit: 20, offset: 0 } });
      }
      if (url.includes("/inventory/warehouses")) {
        return json({ items: [mainWarehouse], meta: { total: 1, limit: 100, offset: 0 } });
      }
      if (url.includes("/sales/products")) {
        return json({
          items: [
            {
              id: "prod-1",
              sku: "SKU-WIDGET",
              name: "Steel Widget",
              product_type: "good",
              unit_of_measure: "unit",
              default_unit_price: "25.0000",
              currency: "USD",
              is_active: true,
            },
          ],
          meta: { total: 1, limit: 100, offset: 0 },
        });
      }
      if (url.endsWith("/inventory/adjustments") && init?.method === "POST") {
        return json(
          {
            error: {
              code: "validation_error",
              message: "Stock adjustment validation failed.",
              details: [
                { loc: ["body", "quantity"], msg: "Quantity must be greater than zero." },
                { loc: ["body", "unit_cost"], msg: "Unit cost cannot be negative." },
              ],
            },
          },
          422
        );
      }
      throw new Error(`Unexpected fetch ${url}`);
    }) as typeof fetch;

    renderWithAuth(<InventoryStockPage />, [
      INVENTORY_PERMS.STOCK_READ,
      INVENTORY_PERMS.STOCK_ADJUST,
      INVENTORY_PERMS.WAREHOUSES_READ,
      SALES_PERMS.PRODUCTS_READ,
    ]);

    expect(await screen.findByText("SKU-WIDGET")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Adjust Stock" }));

    const dialog = await screen.findByRole("dialog", { name: "Post stock adjustment" });
    fireEvent.change(within(dialog).getByLabelText("Product (goods only)"), {
      target: { value: "prod-1" },
    });
    fireEvent.change(within(dialog).getByLabelText("Quantity"), {
      target: { value: "0" },
    });
    fireEvent.change(within(dialog).getByLabelText("Reason"), {
      target: { value: "Check 422 message" },
    });

    const form = dialog.querySelector("form") as HTMLFormElement;
    fireEvent.submit(form);

    expect(await within(dialog).findByRole("alert")).toHaveTextContent(
      "quantity: Quantity must be greater than zero."
    );
    expect(
      within(dialog).getByText("Quantity must be greater than zero.")
    ).toBeInTheDocument();
    expect(
      within(dialog).getByText("Unit cost cannot be negative.")
    ).toBeInTheDocument();
  });

  it("shows 409 reload banner on transfer edit and resets stale draft state on Reload", async () => {
    let getCalls = 0;
    globalThis.fetch = jest.fn(async (input, init) => {
      const url = String(input);
      const method = init?.method ?? "GET";
      if (url.endsWith("/inventory/transfers/rec-1") && method === "GET") {
        getCalls += 1;
        return json({
          id: "rec-1",
          transfer_number: "TRN-2026-0001",
          source_warehouse_id: "wh-main",
          source_warehouse_code: "MAIN",
          source_warehouse_name: "Main Warehouse",
          destination_warehouse_id: "wh-east",
          destination_warehouse_code: "EAST",
          destination_warehouse_name: "East Hub",
          status: "draft",
          notes: getCalls === 1 ? "Initial transfer" : "Server updated transfer v2",
          dispatched_at: null,
          dispatched_by_membership_id: null,
          received_at: null,
          received_by_membership_id: null,
          version: getCalls === 1 ? 1 : 2,
          created_at: "2026-12-14T00:00:00Z",
          updated_at: "2026-12-14T00:00:00Z",
          lines: [
            {
              id: "tl-1",
              transfer_id: "rec-1",
              product_id: "prod-1",
              sku: "SKU-WIDGET",
              product_name: "Steel Widget",
              unit_of_measure: "unit",
              line_number: 1,
              quantity: "5.0000",
            },
          ],
        });
      }
      if (url.endsWith("/inventory/transfers/rec-1") && method === "PATCH") {
        return json(
          { error: { code: "conflict", message: "Transfer version mismatch." } },
          409
        );
      }
      throw new Error(`Unexpected request ${method} ${url}`);
    }) as typeof fetch;

    renderWithAuth(<InventoryTransferDetailPage />, [
      INVENTORY_PERMS.TRANSFERS_READ,
      INVENTORY_PERMS.TRANSFERS_CREATE,
      INVENTORY_PERMS.TRANSFERS_DISPATCH,
    ]);

    expect(
      await screen.findByRole("heading", { name: "TRN-2026-0001" })
    ).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Edit draft" }));

    const notesInput = screen.getByLabelText("Notes");
    fireEvent.change(notesInput, { target: { value: "Stale local note" } });
    fireEvent.click(screen.getByRole("button", { name: "Save changes" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Transfer version mismatch."
    );
    fireEvent.click(screen.getByRole("button", { name: "Reload" }));

    await waitFor(() =>
      expect(screen.getByText("Server updated transfer v2")).toBeInTheDocument()
    );
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("preselects default warehouse on Sales Order confirm and renders clean 409 shortage table", async () => {
    const confirmPayloads: string[] = [];
    globalThis.fetch = jest.fn(async (input, init) => {
      const url = String(input);
      if (url.endsWith("/sales/orders/rec-1")) {
        return json({
          id: "rec-1",
          order_number: "ORD-2026-0009",
          quotation_id: null,
          quotation_version_id: null,
          deal_id: null,
          account_id: "acc-1",
          contact_id: null,
          owner_membership_id: "m1",
          status: "draft",
          invoicing_status: "not_ready",
          fulfillment_status: "pending",
          currency: "USD",
          subtotal_amount: "250.00",
          discount_total: "0.00",
          grand_total: "250.00",
          confirmed_at: null,
          confirmed_by_membership_id: null,
          invoicing_handoff_at: null,
          external_invoice_ref: null,
          notes: null,
          version: 1,
          created_at: "2026-12-14T00:00:00Z",
          updated_at: "2026-12-14T00:00:00Z",
          lines: [
            {
              id: "ol-1",
              order_id: "rec-1",
              quotation_line_id: null,
              product_id: "prod-1",
              price_book_entry_id: null,
              line_number: 1,
              sku_snapshot: "SKU-WIDGET",
              name_snapshot: "Steel Widget",
              description_snapshot: null,
              unit_of_measure: "unit",
              quantity: "10.0000",
              unit_price: "25.0000",
              discount_pct: "0.00",
              line_total: "250.00",
              currency: "USD",
            },
          ],
        });
      }
      if (url.includes("/inventory/warehouses")) {
        return json({
          items: [
            { ...mainWarehouse, id: "wh-alt", code: "ALT", name: "Alt Warehouse", is_default: false },
            mainWarehouse,
          ],
          meta: { total: 2, limit: 100, offset: 0 },
        });
      }
      if (url.includes("/inventory/reservations")) {
        return json({ items: [], meta: { total: 0, limit: 100, offset: 0 } });
      }
      if (url.endsWith("/sales/orders/rec-1/confirm") && init?.method === "POST") {
        confirmPayloads.push(String(init.body ?? ""));
        return json(
          {
            error: {
              code: "conflict",
              message: "Insufficient stock for one or more lines.",
              details: {
                shortages: [
                  {
                    product_id: "prod-1",
                    sku: "SKU-WIDGET",
                    warehouse_code: "MAIN",
                    required_qty: "10.0000",
                    available_qty: "4.0000",
                    shortfall_qty: "6.0000",
                  },
                ],
              },
            },
          },
          409
        );
      }
      throw new Error(`Unexpected request ${url}`);
    }) as typeof fetch;

    renderWithAuth(<SalesOrderDetailPage />, [
      SALES_PERMS.ORDERS_READ_ALL,
      SALES_PERMS.ORDERS_CONFIRM,
      INVENTORY_PERMS.WAREHOUSES_READ,
      INVENTORY_PERMS.RESERVATIONS_READ,
    ]);

    expect(
      await screen.findByRole("button", { name: "Confirm order" })
    ).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Confirm order" }));

    const dialog = await screen.findByRole("dialog", { name: "Confirm sales order" });
    const whSelect = within(dialog).getByLabelText("Reservation warehouse") as HTMLSelectElement;
    expect(whSelect.value).toBe("wh-main");

    fireEvent.click(within(dialog).getByRole("button", { name: "Confirm order" }));

    await waitFor(() => expect(confirmPayloads).toHaveLength(1));
    expect(JSON.parse(confirmPayloads[0] ?? "{}")).toEqual({
      expected_version: 1,
      warehouse_id: "wh-main",
    });

    const alert = await screen.findByRole("alert");
    const shortageTable = within(alert).getByRole("table", {
      name: "Insufficient stock shortage details",
    });
    expect(within(shortageTable).getByText("SKU-WIDGET")).toBeInTheDocument();
    expect(within(shortageTable).getByText("10.0000")).toBeInTheDocument();
    expect(within(shortageTable).getByText("4.0000")).toBeInTheDocument();
    expect(within(shortageTable).getByText("6.0000")).toBeInTheDocument();
    // No warehouse or other detail exposed inside the shortage table
    expect(within(shortageTable).queryByText("MAIN")).not.toBeInTheDocument();
  });

  it("allows cancelling a confirmed order that has zero reservation rows (pre-3A order)", async () => {
    let status: "confirmed" | "cancelled" = "confirmed";
    globalThis.fetch = jest.fn(async (input, init) => {
      const url = String(input);
      if (url.endsWith("/sales/orders/rec-1") && (!init?.method || init.method === "GET")) {
        return json({
          id: "rec-1",
          order_number: "ORD-2025-0001",
          quotation_id: null,
          quotation_version_id: null,
          deal_id: null,
          account_id: "acc-1",
          contact_id: null,
          owner_membership_id: "m1",
          status,
          invoicing_status: "not_ready",
          fulfillment_status: "pending",
          currency: "USD",
          subtotal_amount: "100.00",
          discount_total: "0.00",
          grand_total: "100.00",
          confirmed_at: "2025-12-01T00:00:00Z",
          confirmed_by_membership_id: "m1",
          invoicing_handoff_at: null,
          external_invoice_ref: null,
          notes: null,
          version: status === "confirmed" ? 2 : 3,
          created_at: "2025-12-01T00:00:00Z",
          updated_at: "2025-12-01T00:00:00Z",
          lines: [],
        });
      }
      if (url.includes("/inventory/reservations")) {
        return json({ items: [], meta: { total: 0, limit: 100, offset: 0 } });
      }
      if (url.endsWith("/sales/orders/rec-1/cancel") && init?.method === "POST") {
        status = "cancelled";
        return json({
          id: "rec-1",
          order_number: "ORD-2025-0001",
          quotation_id: null,
          quotation_version_id: null,
          deal_id: null,
          account_id: "acc-1",
          contact_id: null,
          owner_membership_id: "m1",
          status: "cancelled",
          invoicing_status: "not_ready",
          fulfillment_status: "pending",
          currency: "USD",
          subtotal_amount: "100.00",
          discount_total: "0.00",
          grand_total: "100.00",
          confirmed_at: "2025-12-01T00:00:00Z",
          confirmed_by_membership_id: "m1",
          invoicing_handoff_at: null,
          external_invoice_ref: null,
          notes: null,
          version: 3,
          created_at: "2025-12-01T00:00:00Z",
          updated_at: "2026-12-14T00:00:00Z",
          lines: [],
        });
      }
      throw new Error(`Unexpected request ${url}`);
    }) as typeof fetch;

    renderWithAuth(<SalesOrderDetailPage />, [
      SALES_PERMS.ORDERS_READ_ALL,
      SALES_PERMS.ORDERS_CANCEL,
      INVENTORY_PERMS.RESERVATIONS_READ,
    ]);

    expect(await screen.findByText("No stock reservations")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Cancel order" }));
    const cancelDialog = await screen.findByRole("dialog", { name: "Cancel sales order" });
    fireEvent.click(within(cancelDialog).getByRole("button", { name: "Cancel order" }));

    await waitFor(() =>
      expect(screen.getByText(/ORD-2025-0001 is cancelled/)).toBeInTheDocument()
    );
  });

  it("gates allow_negative_stock toggle strictly to organizations:settings:update", async () => {
    let allowNegative = false;
    globalThis.fetch = jest.fn(async (input, init) => {
      const url = String(input);
      const method = init?.method ?? "GET";
      if (url.endsWith("/organizations/current/branches")) {
        return json({ items: [], meta: { total: 0, limit: 50, offset: 0 } });
      }
      if (url.endsWith("/organizations/current/settings") && method === "GET") {
        return json({
          id: "set-1",
          tenant_id: "org-1",
          default_currency: "USD",
          timezone: "UTC",
          locale: "en-US",
          date_format: "YYYY-MM-DD",
          feature_flags: {},
          security_settings: {},
          allow_negative_stock: allowNegative,
          updated_at: "2026-12-14T00:00:00Z",
        });
      }
      if (url.endsWith("/organizations/current/settings") && method === "PATCH") {
        allowNegative = true;
        return json({
          id: "set-1",
          tenant_id: "org-1",
          default_currency: "USD",
          timezone: "UTC",
          locale: "en-US",
          date_format: "YYYY-MM-DD",
          feature_flags: {},
          security_settings: {},
          allow_negative_stock: true,
          updated_at: "2026-12-14T00:00:00Z",
        });
      }
      throw new Error(`Unexpected request ${method} ${url}`);
    }) as typeof fetch;

    // Non-admin role (reads branches/settings only): toggle MUST be hidden
    const nonAdmin = renderWithAuth(<OrganizationsSettingsPage />, [
      "organizations:branches:read",
      "organizations:settings:read",
    ]);
    await screen.findByText("Organizations & Branches");
    expect(screen.queryByRole("switch")).not.toBeInTheDocument();
    expect(screen.queryByText(/Allow negative stock/i)).not.toBeInTheDocument();
    nonAdmin.unmount();

    // Organization Admin: sees warning + toggle switch
    renderWithAuth(<OrganizationsSettingsPage />, [
      "organizations:branches:read",
      "organizations:settings:read",
      "organizations:settings:update",
    ]);
    const toggle = await screen.findByRole("switch", {
      name: /negative stock/i,
    });
    expect(toggle).toHaveAttribute("aria-checked", "false");
    expect(screen.getByText(/oversell inventory/i)).toBeInTheDocument();

    fireEvent.click(toggle);
    await waitFor(() => expect(toggle).toHaveAttribute("aria-checked", "true"));
  });

  it("renders warehouse address objects safely, posts dict address on create, and avoids 'undefined' in transfer views", async () => {
    const warehouseCreateBodies: string[] = [];
    globalThis.fetch = jest.fn(async (input, init) => {
      const url = String(input);
      const method = init?.method ?? "GET";
      if (url.includes("/inventory/warehouses") && method === "GET") {
        return json({
          items: [
            {
              ...mainWarehouse,
              address: { line1: "100 Harbor Way", city: "Seattle" },
            },
          ],
          meta: { total: 1, limit: 20, offset: 0 },
        });
      }
      if (url.endsWith("/inventory/warehouses") && method === "POST") {
        warehouseCreateBodies.push(String(init?.body ?? ""));
        return json(
          {
            ...mainWarehouse,
            id: "wh-east",
            code: "EAST",
            name: "East Hub",
            address: { line1: "Dock 2" },
            is_default: false,
          },
          201
        );
      }
      if (url.includes("/inventory/transfers") && method === "GET") {
        return json({
          items: [
            {
              id: "tr-1",
              transfer_number: "TRN-2026-0001",
              source_warehouse_id: "wh-main",
              source_warehouse_code: "MAIN",
              destination_warehouse_id: "wh-east",
              destination_warehouse_code: "EAST",
              status: "draft",
              notes: null,
              dispatched_at: null,
              received_at: null,
              cancelled_at: null,
              version: 1,
              created_at: "2026-12-15T00:00:00Z",
              updated_at: "2026-12-15T00:00:00Z",
            },
          ],
          meta: { total: 1, limit: 20, offset: 0 },
        });
      }
      throw new Error(`Unexpected request ${method} ${url}`);
    }) as typeof fetch;

    const whView = renderWithAuth(<InventoryWarehousesPage />, [
      INVENTORY_PERMS.WAREHOUSES_READ,
      INVENTORY_PERMS.WAREHOUSES_MANAGE,
    ]);
    expect(await screen.findByText("100 Harbor Way, Seattle")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "New Warehouse" }));
    const dlg = await screen.findByRole("dialog", { name: "Create warehouse" });
    fireEvent.change(within(dlg).getByLabelText("Code"), {
      target: { value: "EAST" },
    });
    fireEvent.change(within(dlg).getByLabelText("Name"), {
      target: { value: "East Hub" },
    });
    fireEvent.change(within(dlg).getByLabelText("Address"), {
      target: { value: "Dock 2" },
    });
    fireEvent.click(within(dlg).getByRole("button", { name: "Create warehouse" }));

    await waitFor(() => expect(warehouseCreateBodies).toHaveLength(1));
    expect(JSON.parse(warehouseCreateBodies[0] ?? "{}")).toMatchObject({
      code: "EAST",
      name: "East Hub",
      address: { line1: "Dock 2" },
    });
    whView.unmount();

    renderWithAuth(<InventoryTransfersPage />, [
      INVENTORY_PERMS.TRANSFERS_READ,
    ]);
    expect(await screen.findByText("TRN-2026-0001")).toBeInTheDocument();
    expect(screen.queryByText(/undefined/i)).not.toBeInTheDocument();
  });
});
