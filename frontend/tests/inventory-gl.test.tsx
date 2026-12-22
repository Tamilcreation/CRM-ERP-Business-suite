import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { InventoryGlCutoverCard } from "@/components/finance/inventory-gl-cutover";
import { InventoryControlPanel } from "@/components/finance/inventory-control-panel";
import { activateInventoryGl, getCutoverPreview, getInventoryControl } from "@/services/inventory-gl";
import { ApiClientError } from "@/services/api-client";
import { formatFinanceErrorMessage } from "@/components/finance/finance-helpers";
import type { InventoryGlCutoverPreviewRead } from "@/types/inventory-gl";

let tenant = "org-a";
let permissions: string[] = [];
jest.mock("@/hooks/use-auth", () => ({
  useAuth: () => ({ context: { active_organization: { id: tenant } }, hasPermission: (code: string) => permissions.includes(code) }),
}));
jest.mock("@/services/inventory-gl", () => ({
  ...jest.requireActual("@/services/inventory-gl"),
  getCutoverPreview: jest.fn(),
  activateInventoryGl: jest.fn(),
  getInventoryControl: jest.fn(),
}));
const read = "finance:inventory_gl:read";
const manage = "finance:inventory_gl:manage";
const preview: InventoryGlCutoverPreviewRead = {
  inventory_gl_enabled: false, inventory_gl_cutover_date: null, inventory_gl_cutover_at: null,
  org_timezone: "UTC", expected_cutover_date: "2026-12-22", functional_currency: "INR",
  can_activate: true, blockers: [], accounts: {
    grni: { account_id: "grni", account_code: "2150", account_name: "GRNI", current_gl_balance: "1.00", target_value: "0.00", delta_amount: "-1.00" },
  },
  opening_balance_equity_delta: "1.00", positive_balance_count: 0, in_transit_line_count: 0,
  future_dated_journal_count: 0, future_dated_journal_ids: [],
  pre_cutover_grn_lines: Array.from({ length: 101 }, (_, i) => ({
    grn_id: "grn", grn_line_id: String(i), grn_number: "GRN-" + i, sku: "SKU", po_number: "PO",
    net_received_qty: "2.0000", unit_cost: "1.2345", currency: "INR", line_value: "2.47",
  })),
};

function setup(element = <InventoryGlCutoverCard />) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } });
  const wrapper = ({ children }: { children: React.ReactNode }) => <QueryClientProvider client={client}>{children}</QueryClientProvider>;
  return render(element, { wrapper });
}

beforeEach(() => {
  jest.clearAllMocks();
  tenant = "org-a";
  permissions = [read, manage];
  jest.mocked(getCutoverPreview).mockResolvedValue(preview);
});

test("permission denial avoids preview and activation requests", () => {
  permissions = [];
  setup();
  expect(getCutoverPreview).not.toHaveBeenCalled();
  expect(screen.queryByText("Inventory-to-GL cutover")).not.toBeInTheDocument();
});

test("read-only users see all 101 lines without activation controls", async () => {
  permissions = [read];
  setup();
  expect(await screen.findByText(/GRN-100/)).toBeInTheDocument();
  expect(screen.getAllByRole("checkbox")).toHaveLength(101);
  expect(screen.getAllByRole("checkbox")[100]).toBeDisabled();
});

test("selection invalidates preview, double click is locked, conflict preserves input and retry key", async () => {
  let rejectAttempt: (reason: unknown) => void = () => {};
  jest.mocked(activateInventoryGl).mockImplementationOnce(() => new Promise((_, reject) => { rejectAttempt = reject; }));
  jest.mocked(activateInventoryGl).mockRejectedValueOnce(new Error("Retry failed"));
  setup();
  await screen.findByText(/GRN-100/);
  fireEvent.click(screen.getAllByRole("checkbox")[100]!);
  const review = () => fireEvent.click(screen.getByRole("button", { name: "Review selected cutover preview" }));
  review();
  expect(screen.getByText("2.47")).toBeInTheDocument();
  fireEvent.change(screen.getByLabelText("Quantity"), { target: { value: "1.0000" } });
  expect(screen.queryByText("2.47")).not.toBeInTheDocument();
  review();
  expect(screen.getByText("1.23")).toBeInTheDocument();
  fireEvent.change(screen.getByLabelText(/Type ACTIVATE/), { target: { value: "ACTIVATE" } });
  const button = screen.getByRole("button", { name: "Activate inventory GL" });
  expect(button).toHaveClass("min-h-[44px]");
  fireEvent.click(button);
  fireEvent.click(button);
  expect(activateInventoryGl).toHaveBeenCalledTimes(1);
  await act(async () => rejectAttempt(new ApiClientError("Stock changed", { status: 409, code: "incomplete_wac_exists" })));
  expect(screen.getByLabelText("Quantity")).toHaveValue("1.0000");
  review();
  fireEvent.change(screen.getByLabelText(/Type ACTIVATE/), { target: { value: "ACTIVATE" } });
  fireEvent.click(screen.getByRole("button", { name: "Activate inventory GL" }));
  await waitFor(() => expect(activateInventoryGl).toHaveBeenCalledTimes(2));
  expect(jest.mocked(activateInventoryGl).mock.calls[0]).toEqual(jest.mocked(activateInventoryGl).mock.calls[1]);
});

test("organization switch clears selections and requests a tenant-scoped preview", async () => {
  const view = setup();
  await screen.findByText(/GRN-100/);
  fireEvent.click(screen.getAllByRole("checkbox")[100]!);
  tenant = "org-b";
  view.rerender(<InventoryGlCutoverCard />);
  await waitFor(() => expect(getCutoverPreview).toHaveBeenCalledWith("org-b", expect.anything()));
  expect((await screen.findAllByRole("checkbox"))[100]).not.toBeChecked();
});

test("reconciliation error is visible and controlled journal conflict is explicit", async () => {
  jest.mocked(getCutoverPreview).mockResolvedValue({ ...preview, inventory_gl_enabled: true });
  jest.mocked(getInventoryControl).mockRejectedValue(new ApiClientError("Before cutover", { status: 409, code: "date_before_inventory_cutover" }));
  setup(<InventoryControlPanel />);
  expect(await screen.findByRole("alert")).toHaveTextContent("Before cutover");
  expect(formatFinanceErrorMessage(new ApiClientError("blocked", { status: 409, code: "controlled_account_manual_posting_blocked" }), "")).toContain("1300, 1310 and 2150");
});

test("inactive organization reconciliation explains the cutover requirement without a conflicting request", async () => {
  setup(<InventoryControlPanel />);
  expect(await screen.findByText("Inventory GL posting is not enabled for this organization.")).toBeInTheDocument();
  expect(getCutoverPreview).toHaveBeenCalledWith("org-a", expect.anything());
  expect(getInventoryControl).not.toHaveBeenCalled();
  expect(screen.queryByLabelText("As-of date")).not.toBeInTheDocument();
});

test("incomplete valuation hides subledger and variance rather than displaying zero", async () => {
  jest.mocked(getCutoverPreview).mockResolvedValue({ ...preview, inventory_gl_enabled: true });
  jest.mocked(getInventoryControl).mockResolvedValue({
    as_of_date: "2026-12-22", cutover_date: "2026-12-22", currency: "INR",
    inventory_account_id: "a", inventory_account_code: "1300", in_transit_account_id: "b", in_transit_account_code: "1310",
    opening_on_hand_value: "0.00", post_cutover_on_hand_delta: "0.00", subledger_on_hand_value: "0.00",
    gl_on_hand_balance: "5.00", gl_on_hand_system_posted: "5.00", gl_on_hand_manual_or_other: "0.00", variance_on_hand: "-5.00",
    opening_in_transit_value: "0.00", post_cutover_in_transit_delta: "0.00", subledger_in_transit_value: "0.00",
    gl_in_transit_balance: "0.00", gl_in_transit_system_posted: "0.00", gl_in_transit_manual_or_other: "0.00", variance_in_transit: "0.00",
    is_reconciled: false, valuation_complete: false,
    incomplete_balances: [{ warehouse_id: "w1", product_id: "p1", on_hand_qty: "2.0000", wac_status: "incomplete" }],
  });
  setup(<InventoryControlPanel />);
  expect(await screen.findByText("Valuation incomplete")).toBeInTheDocument();
  expect(screen.getAllByText("Unavailable")).toHaveLength(8);
  expect(screen.getByText(/Warehouse w1, product p1/)).toBeInTheDocument();
  expect(screen.getByLabelText("As-of date")).toHaveClass("min-h-[44px]");
});
test("a blocked cutover displays the reason and never offers activation", async () => {
  jest.mocked(getCutoverPreview).mockResolvedValue({
    ...preview,
    can_activate: false,
    blockers: [{ code: "incomplete_wac_exists", message: "Incomplete WAC exists", details: null }],
  });
  setup();
  expect(await screen.findByText("Incomplete WAC exists")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Review selected cutover preview" }));
  expect(screen.getAllByText("Unavailable")).toHaveLength(2);
  expect(screen.queryByRole("button", { name: "Activate inventory GL" })).not.toBeInTheDocument();
});

test("activation service sends the exact tenant and idempotency key", async () => {
  const real = jest.requireActual<typeof import("@/services/inventory-gl")>("@/services/inventory-gl");
  const originalFetch = globalThis.fetch;
  const fetchMock = jest.fn<ReturnType<typeof fetch>, Parameters<typeof fetch>>().mockResolvedValue({
    ok: true, status: 200, json: async () => ({ inventory_gl_enabled: true }),
  } as Response);
  globalThis.fetch = fetchMock;
  try {
    const body = { cutover_date: "2026-12-22", opening_grn_lines: [] };
    await real.activateInventoryGl("org-a", body, "stable-key");
    const options = fetchMock.mock.calls[0]?.[1];
    const headers = new Headers(options?.headers);
    expect(headers.get("Idempotency-Key")).toBe("stable-key");
    expect(headers.get("X-Tenant-ID")).toBe("org-a");
    expect(options?.body).toBe(JSON.stringify(body));
  } finally {
    globalThis.fetch = originalFetch;
  }
});
