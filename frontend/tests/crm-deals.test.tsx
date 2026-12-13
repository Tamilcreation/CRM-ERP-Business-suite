import { randomUUID } from "node:crypto";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import type { ReactElement } from "react";
import DealsPage from "@/app/(dashboard)/crm/deals/page";
import DealPage from "@/app/(dashboard)/crm/deals/[id]/page";
import NewDealPage from "@/app/(dashboard)/crm/deals/new/page";
import PipelinePage from "@/app/(dashboard)/crm/settings/pipelines/page";
import { useAuth } from "@/hooks/use-auth";

jest.mock("@/hooks/use-auth");
const push = jest.fn();
jest.mock("next/navigation", () => ({
  useRouter: () => ({ push }),
  useParams: () => ({ id: "d1" }),
}));

const stages = [
  { id: "s1", name: "Discovery", is_closed: false, is_won: false, probability_pct: 10 },
  { id: "s2", name: "Proposal", is_closed: false, is_won: false, probability_pct: 50 },
  { id: "s3", name: "Won", is_closed: true, is_won: true, probability_pct: 100 },
  { id: "s4", name: "Lost", is_closed: true, is_won: false, probability_pct: 0 },
];
const pipeline = { id: "p1", name: "Sales", is_active: true, stages };
const deal = {
  id: "d1", title: "Enterprise renewal", version: 3, pipeline_id: "p1", stage_id: "s1",
  currency: "USD", amount: "100.00", closed_at: null, win_loss_reason: null,
  account_id: null, primary_contact_id: null, owner_membership_id: "m1", expected_close_date: null,
};
const permissions = ["crm:deals:read", "crm:deals:create", "crm:deals:update", "crm:deals:close", "crm:deals:move_stage"];
const originalFetch = globalThis.fetch;

function json(body: unknown, status = 200) {
  return { ok: status < 400, status, json: async () => body } as Response;
}

function setup(page: ReactElement, extra: string[] = [], basePermissions = permissions) {
  const allowed = [...basePermissions, ...extra];
  jest.mocked(useAuth).mockReturnValue({
    context: { active_organization: { id: "org-a" } },
    hasPermission: (name: string) => allowed.includes(name),
  } as ReturnType<typeof useAuth>);
  const cache = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={cache}>{page}</QueryClientProvider>);
}

function mockApi(handler: (url: string, init?: RequestInit) => Response | undefined) {
  const request = jest.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    const response = handler(url, init);
    if (response) return response;
    if (url.includes("/crm/pipelines?")) return json([pipeline]);
    if (url.includes("/crm/owners")) return json([{ id: "m1", display_name: "Deal owner" }]);
    if (url.includes("/crm/tags")) return json([]);
    if (url.endsWith("/lines")) return json({ deal_id: "d1", deal_version: 3, currency: "USD", deal_amount: "100.00", items: [] });
    throw new Error(`Unexpected request ${url}`);
  });
  globalThis.fetch = request;
  return request;
}

afterEach(() => {
  globalThis.fetch = originalFetch;
  jest.restoreAllMocks();
  push.mockClear();
});

it("renders stages and totals, loads more deals, and sends a keyboard move with the expected version", async () => {
  const request = mockApi((url) => {
    if (url.includes("/kanban")) return json({ pipeline, columns: stages.map((stage, index) => ({
      stage, deals: index === 0 ? [deal] : [], total_count: index === 0 ? 21 : 0,
      totals_by_currency: index === 0 ? [{ currency: "USD", total_amount: "100.00" }] : [],
    })) });
    if (url.includes("offset=20")) return json({ items: [{ ...deal, id: "d2", title: "Later deal" }], meta: {total: 21, limit: 20, offset: 20} });
    if (url.endsWith("/move-stage")) return json({error: {code: "conflict", message: "Deal was modified concurrently; refresh and retry."}}, 409);
  });
  setup(<DealsPage />);
  const discovery = await screen.findByRole("region", { name: "Discovery" });
  expect(within(discovery).getAllByText("USD 100.00")).toHaveLength(2);
  expect(screen.getByText("10% · 21 deals")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Export CSV" })).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Load more (20)" }));
  expect(await screen.findByText("Later deal")).toBeInTheDocument();
  fireEvent.change(screen.getByRole("combobox", { name: "Move Enterprise renewal to stage" }), { target: { value: "s2" } });
  expect(await screen.findByRole("alert")).toHaveTextContent("Deal was modified concurrently; refresh and retry.");
  expect(screen.getByRole("button", {name: "Reload"})).toBeInTheDocument();
  const move = request.mock.calls.find(([url]) => String(url).endsWith("/move-stage"));
  expect(JSON.parse(String(move?.[1]?.body))).toEqual({ target_stage_id: "s2", expected_version: 3 });
});

it("lets a rep close with a required reason and hides Reopen and pipeline settings", async () => {
  let current: Omit<typeof deal, "closed_at"> & { closed_at: string | null } = deal;
  if (!HTMLDialogElement.prototype.showModal) {
    Object.defineProperty(HTMLDialogElement.prototype, "showModal", { configurable: true, value: function (this: HTMLDialogElement) { this.setAttribute("open",""); } });
    Object.defineProperty(HTMLDialogElement.prototype, "close", { configurable: true, value: function (this: HTMLDialogElement) { this.removeAttribute("open"); } });
  }
  const request = mockApi((url) => {
    if (url.endsWith("/deals/d1")) return json(current);
    if (url.endsWith("/close")) {
      current = { ...deal, closed_at: "2026-12-11", stage_id: "s3", version: 4 };
      return json(current);
    }
  });
  setup(<><DealPage /><PipelinePage /></>);
  expect(await screen.findByRole("heading", {name: "Enterprise renewal"})).toBeInTheDocument();
  expect(screen.queryByRole("button", {name: "Create pipeline"})).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", {name: "Close Won"}));
  const dialog = screen.getByRole("dialog", {name: "Close Won"});
  const submit = within(dialog).getByRole("button", {name: "Close Won"});
  expect(submit).toBeDisabled();
  fireEvent.change(within(dialog).getByLabelText("Win/loss reason"), {target: {value: "Contract signed"}});
  fireEvent.click(submit);
  await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  const close = request.mock.calls.find(([url]) => String(url).endsWith("/close"));
  expect(JSON.parse(String(close?.[1]?.body))).toEqual({target_stage_id: "s3", expected_version: 3, win_loss_reason: "Contract signed"});
  expect(screen.queryByRole("button", {name: "Reopen"})).not.toBeInTheDocument();
});

it("reuses the creation key for a retry of the same intent", async () => {
  Object.defineProperty(globalThis.crypto, "randomUUID", { configurable: true, value: randomUUID });
  const keys: (string | null)[] = [];
  mockApi((url, init) => {
    if (url.endsWith("/crm/deals")) {
      keys.push(new Headers(init?.headers).get("Idempotency-Key"));
      return keys.length === 1 ? json({error: {message: "Try again."}}, 409) : json(deal, 201);
    }
  });
  setup(<NewDealPage />);
  await screen.findByRole("option", {name: "Discovery"});
  fireEvent.change(screen.getByLabelText("Stage"), {target: {value: "s1"}});
  fireEvent.change(screen.getByLabelText("Deal title"), {target: {value: "Enterprise renewal"}});
  fireEvent.click(screen.getByRole("button", {name: "Create deal"}));
  expect(await screen.findByRole("alert")).toHaveTextContent("Try again.");
  fireEvent.click(screen.getByRole("button", {name: "Create deal"}));
  await waitFor(() => expect(push).toHaveBeenCalledWith("/crm/deals/d1"));
  expect(keys).toHaveLength(2);
  expect(keys[0]).toMatch(/^[0-9a-f-]{36}$/i);
  expect(keys[0]).toBe(keys[1]);
});

it("clears optional fields with explicit JSON nulls", async () => {
  const request = mockApi((url, init) => url.endsWith("/deals/d1")
    ? json(init?.method === "PATCH" ? { ...deal, version: 4 } : { ...deal, expected_close_date: "2026-12-11" })
    : undefined);
  setup(<DealPage />, ["crm:deals:assign"]);
  await screen.findByRole("option", {name: "Deal owner"});
  fireEvent.change(screen.getByLabelText("Expected close date"), {target: {value: ""}});
  fireEvent.change(screen.getByLabelText("Owner"), {target: {value: ""}});
  fireEvent.click(screen.getByRole("button", {name: "Save deal"}));
  await waitFor(() => {
    const patch = request.mock.calls.find(([, init]) => init?.method === "PATCH");
    expect(JSON.parse(String(patch?.[1]?.body))).toMatchObject({
      expected_close_date: null, owner_membership_id: null, expected_version: 3,
    });
  });
});



it("shows the API guard when a manager archives a default pipeline", async () => {
  const message = "Cannot archive the default pipeline. Assign another default first.";
  mockApi((url, init) => {
    if (url.includes("/crm/pipelines?")) return json([{ ...pipeline, is_default: true }]);
    if (url.endsWith("/crm/pipelines/p1") && init?.method === "PATCH") {
      return json({ error: { code: "conflict", message } }, 409);
    }
  });
  setup(<PipelinePage />, ["crm:pipelines:manage"]);
  await screen.findByRole("option", {name: "Sales"});
  fireEvent.change(screen.getByLabelText("Pipeline"), { target: { value: "p1" } });
  fireEvent.click(screen.getByRole("button", { name: "Archive pipeline" }));
  fireEvent.click(
    within(screen.getByRole("dialog", { name: "Archive pipeline" })).getByRole("button", {
      name: "Archive pipeline",
    })
  );
  expect(await screen.findByText(message)).toBeInTheDocument();
});


it("creates a deal with only deal-create permission and stays on the confirmation", async () => {
  Object.defineProperty(globalThis.crypto, "randomUUID", { configurable: true, value: randomUUID });
  const request = mockApi((url, init) => url.endsWith("/crm/deals") && init?.method === "POST"
    ? json(deal, 201) : undefined);
  setup(<NewDealPage />, [], ["crm:deals:create"]);
  expect(await screen.findByRole("option", {name: "Discovery"})).toBeInTheDocument();
  expect(screen.queryByRole("combobox", {name: "Owner"})).not.toBeInTheDocument();
  fireEvent.change(screen.getByLabelText("Stage"), {target: {value: "s1"}});
  fireEvent.change(screen.getByLabelText("Deal title"), {target: {value: deal.title}});
  fireEvent.click(screen.getByRole("button", {name: "Create deal"}));
  expect(await screen.findByText("Deal created.")).toBeInTheDocument();
  expect(push).not.toHaveBeenCalled();
  expect(request.mock.calls.some(([url]) => String(url).includes("/crm/owners"))).toBe(false);
});

it("filters deals by owner with only the deal read-all permission", async () => {
  const request = mockApi((url) => {
    if (url.includes("/kanban")) return json({ pipeline, columns: [] });
    if (url.includes("/crm/deals?")) return json({ items: [], meta: {total: 0, offset: 0, limit: 25} });
  });
  setup(<DealsPage />, [], ["crm:deals:read_all"]);
  expect(await screen.findByRole("option", {name: "Deal owner"})).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", {name: "List"}));
  fireEvent.change(screen.getByLabelText("Owner"), {target: {value: "m1"}});
  await waitFor(() => expect(request.mock.calls.some(([url]) => {
    const endpoint = new URL(String(url), "http://localhost");
    return endpoint.pathname.endsWith("/crm/deals") && endpoint.searchParams.get("owner_membership_id") === "m1";
  })).toBe(true));
  expect(screen.queryByRole("button", {name: "New deal"})).not.toBeInTheDocument();
});

it("attaches an existing deal tag with record update permission", async () => {
  const request = mockApi((url, init) => {
    if (url.endsWith("/deals/d1")) return json(deal);
    if (url.endsWith("/crm/tags/attach") && init?.method === "POST") return json(null, 204);
    if (url.endsWith("/crm/tags")) return json([{id: "t1", name: "Priority"}]);
  });
  setup(<DealPage />);
  await screen.findByRole("option", {name: "Priority"});
  fireEvent.change(screen.getByLabelText("Tag"), {target: {value: "t1"}});
  fireEvent.click(screen.getByRole("button", {name: "Attach tag"}));
  await waitFor(() => {
    const attach = request.mock.calls.find(([url, init]) =>
      String(url).endsWith("/crm/tags/attach") && init?.method === "POST");
    expect(JSON.parse(String(attach?.[1]?.body))).toEqual({entity_type: "deal", entity_id: "d1", tag_id: "t1"});
  });
});


it("shows which deal view is selected", () => {
  mockApi((url) => {
    if (url.includes("/kanban")) return json({ pipeline, columns: [] });
    if (url.includes("/crm/deals?")) return json({ items: [], meta: { total: 0 } });
  });
  setup(<DealsPage />);

  const toggle = within(screen.getByRole("group", { name: "Deal view" }));
  const board = toggle.getByRole("button", { name: "Board" });
  const list = toggle.getByRole("button", { name: "List" });
  expect(board).toHaveAttribute("aria-pressed", "true");
  expect(list).toHaveAttribute("aria-pressed", "false");
  fireEvent.click(list);
  expect(board).toHaveAttribute("aria-pressed", "false");
  expect(list).toHaveAttribute("aria-pressed", "true");
  expect(screen.getByRole("link", { name: "New deal" })).toBeInTheDocument();
  expect(toggle.queryByRole("link", { name: "New deal" })).not.toBeInTheDocument();
});

it("keeps the close deal modal open and submits cleanly while account lookups are still pending", async () => {
  let resolveAccounts!: (value: Response) => void;
  const accountsPromise = new Promise<Response>((resolve) => {
    resolveAccounts = resolve;
  });
  let current: Omit<typeof deal, "closed_at"> & { closed_at: string | null } = deal;

  const request = jest.fn<Promise<Response>, [RequestInfo | URL, RequestInit?]>(async (input) => {
    const url = String(input);
    if (url.includes("/crm/accounts")) return accountsPromise;
    if (url.endsWith("/deals/d1")) return json(current);
    if (url.endsWith("/close")) {
      current = { ...deal, closed_at: "2026-12-12", stage_id: "s3", version: 4 };
      return json(current);
    }
    if (url.includes("/crm/pipelines?")) return json([pipeline]);
    if (url.includes("/crm/owners")) return json([{ id: "m1", display_name: "Deal owner" }]);
    if (url.includes("/crm/tags")) return json([]);
    if (url.endsWith("/lines")) return json({ deal_id: "d1", deal_version: 3, currency: "USD", deal_amount: "100.00", items: [] });
    throw new Error(`Unexpected request ${url}`);
  });
  globalThis.fetch = request;

  setup(<DealPage />, ["crm:accounts:read"]);
  expect(await screen.findByRole("heading", { name: "Enterprise renewal" })).toBeInTheDocument();

  // Open Close Won while GET /crm/accounts is still pending.
  fireEvent.click(screen.getByRole("button", { name: "Close Won" }));
  const dialog = screen.getByRole("dialog", { name: "Close Won" });
  expect(dialog).toBeInTheDocument();

  // Resolve the pending accounts lookup while the modal is open and verify it stays mounted.
  resolveAccounts(json({ items: [{ id: "acc-1", name: "Alder Co" }], meta: { total: 1, offset: 0, limit: 100 } }));
  await waitFor(() => expect(screen.getByRole("option", { name: "Alder Co" })).toBeInTheDocument());
  expect(screen.getByRole("dialog", { name: "Close Won" })).toBe(dialog);

  fireEvent.change(within(dialog).getByLabelText("Win/loss reason"), { target: { value: "Rep win" } });
  fireEvent.click(within(dialog).getByRole("button", { name: "Close Won" }));
  await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());

  const closeCall = request.mock.calls.find(([url]) => String(url).endsWith("/close"));
  expect(JSON.parse(String(closeCall?.[1]?.body))).toEqual({
    target_stage_id: "s3",
    expected_version: 3,
    win_loss_reason: "Rep win",
  });
});

it("renders the Board analytics strip per currency labelled visible to you, omits weighted value, and hides it on List view", async () => {
  mockApi((url) => {
    if (url.includes("/kanban")) {
      return json({
        pipeline,
        columns: [
          {
            stage: stages[0],
            deals: [deal],
            total_count: 2,
            has_more: false,
            totals_by_currency: [
              { currency: "USD", total_amount: "1000.50", deal_count: 1 },
              { currency: "EUR", total_amount: "500.25", deal_count: 1 },
            ],
          },
          {
            stage: stages[1],
            deals: [],
            total_count: 1,
            has_more: false,
            totals_by_currency: [
              { currency: "USD", total_amount: "250.50", deal_count: 1 },
            ],
          },
          { stage: stages[2], deals: [], total_count: 0, has_more: false, totals_by_currency: [] },
          { stage: stages[3], deals: [], total_count: 0, has_more: false, totals_by_currency: [] },
        ],
      });
    }
    if (url.includes("/crm/deals?")) {
      return json({ items: [deal], meta: { total: 1, offset: 0, limit: 25 } });
    }
  });

  setup(<DealsPage />);
  const strip = await screen.findByRole("region", { name: "Board summary visible to you" });
  expect(within(strip).getByText("Deals visible to you")).toBeInTheDocument();
  expect(within(strip).getByText("3")).toBeInTheDocument();
  expect(within(strip).getByText("USD visible to you")).toBeInTheDocument();
  expect(within(strip).getByText("USD 1,251.00")).toBeInTheDocument();
  expect(within(strip).getByText("EUR visible to you")).toBeInTheDocument();
  expect(within(strip).getByText("EUR 500.25")).toBeInTheDocument();
  expect(screen.queryByText(/weighted/i)).not.toBeInTheDocument();

  fireEvent.click(screen.getByRole("button", { name: "List" }));
  expect(screen.queryByRole("region", { name: "Board summary visible to you" })).not.toBeInTheDocument();
  expect(await screen.findByRole("table", { name: "Deals" })).toBeInTheDocument();
});

it("confirms soft-deletion of a deal via ConfirmDialog modal", async () => {
  const request = mockApi((url, init) => {
    if (url.endsWith("/deals/d1") && init?.method === "DELETE") return json(null, 204);
    if (url.endsWith("/deals/d1")) return json(deal);
  });

  setup(<DealPage />, ["crm:deals:delete"]);
  expect(await screen.findByRole("heading", { name: "Enterprise renewal" })).toBeInTheDocument();

  fireEvent.click(screen.getByRole("button", { name: "Delete deal" }));
  const confirmModal = screen.getByRole("dialog", { name: "Delete deal" });
  expect(confirmModal).toBeInTheDocument();

  fireEvent.click(within(confirmModal).getByRole("button", { name: "Delete deal" }));
  await waitFor(() => expect(push).toHaveBeenCalledWith("/crm/deals"));
  expect(
    request.mock.calls.some(([url, init]) => String(url).endsWith("/deals/d1") && init?.method === "DELETE")
  ).toBe(true);
});

it("renders Pipelines loading, empty, and error Retry states", async () => {
  let resolveInitial!: (value: Response) => void;
  let attempts = 0;
  globalThis.fetch = jest.fn(async (input: RequestInfo | URL) => {
    const url = String(input);
    if (!url.includes("/crm/pipelines")) throw new Error(`Unexpected request ${url}`);
    attempts += 1;
    if (attempts === 1) {
      return new Promise<Response>((resolve) => {
        resolveInitial = resolve;
      });
    }
    return json([]);
  });

  setup(<PipelinePage />, ["crm:pipelines:manage"]);
  expect(screen.getByLabelText("Loading pipelines")).toHaveAttribute("aria-busy", "true");
  expect(screen.getByText("Loading pipelines…")).toBeInTheDocument();

  resolveInitial(json({ error: { message: "Pipelines service unavailable." } }, 500));
  expect(await screen.findByText("Pipelines service unavailable.")).toBeInTheDocument();

  fireEvent.click(screen.getByRole("button", { name: "Retry" }));
  expect(await screen.findByText("No pipelines defined")).toBeInTheDocument();
});

it("confirms stage deletion via ConfirmDialog and surfaces 409 guard text", async () => {
  const message = "Cannot delete stage with existing deals.";
  const request = mockApi((url, init) => {
    if (url.endsWith("/crm/pipelines/p1/stages/s1") && init?.method === "DELETE") {
      return json({ error: { code: "conflict", message } }, 409);
    }
  });

  setup(<PipelinePage />, ["crm:pipelines:manage"]);
  await screen.findByRole("option", { name: "Sales" });
  fireEvent.change(screen.getByLabelText("Pipeline"), { target: { value: "p1" } });

  const stageForm = await screen.findByRole("form", { name: "Edit Discovery" });
  fireEvent.click(within(stageForm).getByRole("button", { name: "Delete stage" }));

  const dialog = screen.getByRole("dialog", { name: "Delete stage" });
  fireEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  expect(request.mock.calls.some(([, init]) => init?.method === "DELETE")).toBe(false);

  fireEvent.click(within(stageForm).getByRole("button", { name: "Delete stage" }));
  const confirmDialog = screen.getByRole("dialog", { name: "Delete stage" });
  fireEvent.click(within(confirmDialog).getByRole("button", { name: "Delete stage" }));

  expect(await screen.findByText(message)).toBeInTheDocument();
  expect(request.mock.calls.some(([, init]) => init?.method === "DELETE")).toBe(true);
});

it("denies Pipelines settings access to a Sales Rep without crm:pipelines:manage", () => {
  mockApi(() => undefined);
  setup(<PipelinePage />, [], ["crm:leads:read", "crm:deals:read"]);
  expect(screen.getByText("You do not have access to this CRM view")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Create pipeline" })).not.toBeInTheDocument();
});
