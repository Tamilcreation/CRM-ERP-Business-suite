import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";

import CrmReportsPage from "@/app/(dashboard)/crm/page";
import { AppShell } from "@/components/layout/app-shell";
import { AUTH_QUERY_KEY } from "@/hooks/use-auth";
import { ApiClientError, apiRequest } from "@/services/api-client";
import { fetchCurrentAuthContext, switchActiveOrganization } from "@/services/auth";
import { exportCrmReport } from "@/services/crm-reports";
import type { AuthContextResponse, OrganizationSummary } from "@/types/api";
import type { OverviewReport } from "@/types/crm-reports";

jest.mock("next/navigation", () => ({
  useRouter: () => ({ replace: jest.fn() }),
  usePathname: () => mockPath,
}));
jest.mock("@/services/api-client", () => ({ ...jest.requireActual("@/services/api-client"), apiRequest: jest.fn() }));
jest.mock("@/services/auth", () => ({
  fetchCurrentAuthContext: jest.fn(),
  switchActiveOrganization: jest.fn(),
  logoutAccount: jest.fn(),
}));

const request = jest.mocked(apiRequest);
const read = "crm:reports:read";
const dealRead = "crm:deals:read";
const leadRead = "crm:leads:read";
const csv = "crm:reports:export";
const org = (id: string): OrganizationSummary => ({
  id, name: `Organization ${id}`, slug: id, status: "active", industry: null,
  membership_id: `member-${id}`, membership_status: "active", is_default: false,
});
const clock = {
  start_date: "2026-11-01",
  end_date_exclusive: "2026-12-01",
  as_of: "2026-12-11T00:00:00Z",
};
const zeroLeads = { lead_count: 0, converted_count: 0, conversion_rate_pct: null };
const zeroDeals = { deal_count: 0, open_count: 0, won_count: 0, lost_count: 0, win_rate_pct: null, amounts: [] };
const pilot = { id: "primary", name: "Primary pipeline", is_default: true, is_active: true };
let mockPath = "/crm";
let overview: OverviewReport;

function auth(permissions: string[], id = "a"): AuthContextResponse {
  return {
    user: { id: "u", email: "qa@example.com", status: "active", is_email_verified: true,
      last_login_at: null, created_at: clock.as_of, profile: null },
    session_id: "s",
    active_organization: org(id),
    organizations: [org("a"), org("b")],
    permissions,
  };
}

function renderReports(permissions: string[], shell = false) {
  const context = auth(permissions);
  jest.mocked(fetchCurrentAuthContext).mockResolvedValue(context);
  const client = new QueryClient({ defaultOptions: { queries: { staleTime: Infinity, retry: false } } });
  client.setQueryData(AUTH_QUERY_KEY, context);
  const page = <CrmReportsPage />;
  render(<QueryClientProvider client={client}>{shell ? <AppShell>{page}</AppShell> : page}</QueryClientProvider>);
  return client;
}

beforeEach(() => {
  jest.resetAllMocks();
  mockPath = "/crm";
  overview = { ...clock, leads: zeroLeads, deals: zeroDeals };
  request.mockImplementation(async (path) => {
    if (path.startsWith("/crm/reports/overview?")) return overview;
    if (path.startsWith("/crm/pipelines?")) return [pilot, { ...pilot, id: "archived", name: "Earlier", is_active: false }];
    if (path.startsWith("/crm/reports/pipeline-funnel?")) return { ...clock, archived: false, stages: [] };
    if (path.startsWith("/crm/lead-sources?")) return [{ id: "web", name: "Website", is_active: false }];
    if (path.startsWith("/crm/reports/lead-sources?")) return { ...clock, items: [], meta: { total: 0, limit: 25, offset: 0 } };
    if (path.startsWith("/crm/reports/engagement?")) return { ...clock, tasks: { completed_count: 0, open_now_count: 0, overdue_now_count: 0 }, activities: null };
    throw new Error(`Unexpected API request: ${path}`);
  });
});

test.each([
  ["default Sales Rep", [dealRead, leadRead, "crm:tasks:read", "crm:activities:read"]],
  ["report permission alone", [read]],
])("%s cannot see the Reports link or fetch the route", (_, permissions) => {
  renderReports(permissions, true);
  expect(screen.queryByRole("link", { name: "Reports" })).not.toBeInTheDocument();
  expect(screen.getByText("You do not have access to this CRM view")).toBeInTheDocument();
  expect(request).not.toHaveBeenCalled();
});

test("report read plus deal read enables the pipeline filter without pipeline management", async () => {
  overview.leads = null;
  renderReports([read, dealRead], true);
  const nav = screen.getByRole("navigation", { name: "Workspace Navigation" });
  expect(within(nav).getByRole("link", { name: "Reports" })).toHaveAttribute("aria-current", "page");
  expect(within(nav).queryByRole("link", { name: "Pipelines" })).not.toBeInTheDocument();
  await screen.findByRole("option", { name: "Earlier (archived)" });
  fireEvent.change(screen.getByLabelText("Pipeline"), { target: { value: "archived" } });
  await waitFor(() => expect(request.mock.calls.some(([path]) => path.includes("pipeline_id=archived"))).toBe(true));
  expect(request.mock.calls.some(([path]) => path.startsWith("/crm/lead-sources"))).toBe(false);
  expect(screen.queryByRole("button", { name: /Export CSV/ })).not.toBeInTheDocument();
});

test("reports navigation is inactive on existing CRM routes", async () => {
  mockPath = "/crm/leads";
  renderReports([read, leadRead], true);
  expect(screen.getByRole("link", { name: "Reports" })).not.toHaveAttribute("aria-current");
  expect(screen.getByRole("link", { name: "Leads" })).toHaveAttribute("aria-current", "page");
  await screen.findByText("No leads in this date range");
});

test("hides null sections and preserves exact amounts in separate currencies", async () => {
  overview.leads = null;
  overview.deals = {
    ...zeroDeals, deal_count: 2, open_count: 2,
    amounts: [
      { outcome: "open", currency: "EUR", deal_count: 1, amount: "0.29" },
      { outcome: "open", currency: "USD", deal_count: 1, amount: "999999999999999999.99" },
    ],
  };
  renderReports([read, dealRead]);
  const table = await screen.findByRole("table", { name: "Deal values by outcome and currency" });
  expect(within(table).getByText("EUR 0.29")).toBeInTheDocument();
  expect(within(table).getByText("USD 999999999999999999.99")).toBeInTheDocument();
  expect(screen.getByText("N/A")).toBeInTheDocument();
  expect(screen.queryByRole("region", { name: "Leads" })).not.toBeInTheDocument();
  expect(screen.queryByText("Cohort conversion rate")).not.toBeInTheDocument();
});

test("uses an inclusive Through date, preserves filters on Retry, and shows only API text", async () => {
  overview.deals = null;
  renderReports([read, leadRead]);
  expect(await screen.findByText("No leads in this date range")).toBeInTheDocument();
  fireEvent.change(screen.getByLabelText("From"), { target: { value: "2024-02-01" } });
  fireEvent.change(screen.getByLabelText("Through"), { target: { value: "2024-02-29" } });
  const respond = request.getMockImplementation()!;
  let fails = true;
  request.mockImplementation((url, options) => {
    if (fails && url.startsWith("/crm/reports/overview?start_date=2024-02-01&")) {
      fails = false;
      return Promise.reject(new ApiClientError("Report temporarily unavailable.", { status: 503, code: "offline" }));
    }
    return respond(url, options);
  });
  fireEvent.click(screen.getByRole("button", { name: "Apply dates" }));
  const panel = screen.getByRole("region", { name: "Overview" });
  expect(await within(panel).findByRole("alert")).toHaveTextContent("Report temporarily unavailable.");
  expect(within(panel).queryByText("Something went wrong")).not.toBeInTheDocument();
  fireEvent.click(within(panel).getByRole("button", { name: "Retry" }));
  await within(panel).findByText("No leads in this date range");
  const calls = request.mock.calls.filter(([url]) => url.startsWith("/crm/reports/overview?"));
  expect(calls.slice(-2).map(([url]) => url)).toEqual(
    Array(2).fill("/crm/reports/overview?start_date=2024-02-01&end_date_exclusive=2024-03-01"),
  );
});

test.each([
  [400, "Export exceeds the 5000-row limit. Narrow filters."],
  [429, "Too many CRM report export requests. Please try again later."],
  [503, "The report export is temporarily unavailable."],
])("shows API export text for %s", async (status, message) => {
  renderReports([read, leadRead, csv]);
  await screen.findByText("No leads in this date range");
  request.mockRejectedValueOnce(new ApiClientError(message, { status, code: "export_error" }));
  fireEvent.click(screen.getByRole("button", { name: "Export CSV: Overview" }));
  expect(await screen.findByRole("alert")).toHaveTextContent(message);
  expect(screen.queryByText("Something went wrong")).not.toBeInTheDocument();
});

test("source export omits aggregate pagination", async () => {
  request.mockResolvedValueOnce("start_date,source_label");
  const paged = { start_date: "2026-11-01", end_date_exclusive: "2026-12-01", source_id: "web", limit: 25, offset: 25 };
  await exportCrmReport("lead-sources", paged);
  expect(request).toHaveBeenCalledWith(
    "/crm/reports/lead-sources/export?start_date=2026-11-01&end_date_exclusive=2026-12-01&source_id=web",
    expect.objectContaining({ responseType: "text" }),
  );
});

test("paginates visible source buckets and resets the offset when a source is selected", async () => {
  const respond = request.getMockImplementation()!;
  request.mockImplementation((url, options) => {
    if (url.startsWith("/crm/reports/lead-sources?")) {
      const filters = new URL(url, "http://example.test").searchParams;
      const offset = Number(filters.get("offset"));
      return Promise.resolve({
        ...clock,
        items: [{
          source_id: "web", bucket: "source", source_label: offset ? "Later page" : "First page",
          lead_count: 1, converted_count: 0, conversion_rate_pct: "0.00",
        }],
        meta: { total: filters.has("source_id") ? 1 : 26, offset, limit: 25 },
      });
    }
    return respond(url, options);
  });
  renderReports([read, leadRead]);
  await screen.findByRole("cell", { name: "First page" });
  fireEvent.click(screen.getByRole("button", { name: "Next" }));
  await screen.findByRole("cell", { name: "Later page" });
  fireEvent.change(screen.getByLabelText("Lead source"), { target: { value: "web" } });
  await screen.findByRole("cell", { name: "First page" });
  expect(request.mock.calls.some(([url]) => url.includes("source_id=web&limit=25&offset=0"))).toBe(true);
});

test("a task read-all grant opens only Engagement and hides the denied activity section", async () => {
  renderReports([read, "crm:tasks:read_all"]);
  expect(await screen.findByText("No tasks to report")).toBeInTheDocument();
  expect(screen.queryByRole("region", { name: "Logged activities" })).not.toBeInTheDocument();
  expect(request.mock.calls.map(([url]) => url.split("?")[0])).toEqual(["/crm/reports/engagement"]);
});

test("a response finishing during an organization switch never renders or repopulates the old cache", async () => {
  let finishOld!: (value: OverviewReport) => void;
  let finishSwitch!: (value: AuthContextResponse) => void;
  const respond = request.getMockImplementation()!;
  let started = false;
  request.mockImplementation((url, options) => {
    if (!started && url.startsWith("/crm/reports/overview?")) {
      started = true;
      return new Promise((resolve) => { finishOld = resolve; });
    }
    return respond(url, options);
  });
  jest.mocked(switchActiveOrganization).mockImplementationOnce(() => new Promise((resolve) => { finishSwitch = resolve; }));
  overview = { ...clock, leads: { ...zeroLeads, lead_count: 8 }, deals: null };
  const client = renderReports([read, leadRead], true);
  await waitFor(() => expect(finishOld).toBeDefined());
  const signal = request.mock.calls.find(([url]) => url.startsWith("/crm/reports/overview?"))![1]?.signal;
  fireEvent.change(screen.getByRole("combobox", { name: "Active Organization" }), { target: { value: "b" } });
  await waitFor(() => expect(finishSwitch).toBeDefined());
  await waitFor(() => expect(signal?.aborted).toBe(true));
  await act(async () => finishOld({ ...overview, leads: { ...zeroLeads, lead_count: 913 } }));
  expect(screen.queryByText("913")).not.toBeInTheDocument();
  await act(async () => finishSwitch(auth([read, leadRead], "b")));
  const panel = await screen.findByRole("region", { name: "Overview" });
  expect(await within(panel).findByText("8")).toBeInTheDocument();
  expect(screen.queryByText("913")).not.toBeInTheDocument();
  expect(client.getQueriesData({ queryKey: ["crm", "a"] })).toHaveLength(0);
  expect(client.getQueriesData({ queryKey: ["crm", "b", "reports"] }).length).toBeGreaterThan(0);
});
