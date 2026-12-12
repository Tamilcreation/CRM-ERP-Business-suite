import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";

import TasksPage from "@/app/(dashboard)/crm/tasks/page";
import { useAuth } from "@/hooks/use-auth";
import { ApiClientError } from "@/services/api-client";
import { listCrmOwners } from "@/services/crm";
import { listTasks, mutateCrmWork } from "@/services/crm-work";
import type { CrmTask } from "@/types/crm-work";

jest.mock("@/hooks/use-auth");
jest.mock("@/services/crm-work");
jest.mock("@/services/crm", () => ({ listCrmOwners: jest.fn() }));

const tasks = jest.mocked(listTasks);
const owners = jest.mocked(listCrmOwners);
const write = jest.mocked(mutateCrmWork);
const read = ["crm:tasks:read", "crm:leads:read"];
const rep = [...read, "crm:tasks:create", "crm:tasks:update"];
const manager = [...rep, "crm:tasks:delete", "crm:tasks:assign", "crm:tasks:read_all"];

const task = {
  id: "task-a",
  title: "Call client",
  status: "open",
  priority: "high",
  is_overdue: true,
  version: 3,
  assigned_to_membership_id: "member-1",
  parent: { type: "account", id: "company", label: "Alder Company" },
  due_at: "2026-12-11T10:00:00Z",
} as CrmTask;

function response(items: CrmTask[]) {
  return { items, meta: { total: items.length, limit: 25, offset: 0 } };
}

function renderTasks(permissions: string[]) {
  jest.mocked(useAuth).mockReturnValue({
    context: { active_organization: { id: "tenant", membership_id: "member-1" } },
    hasPermission: (permission: string) => permissions.includes(permission),
  } as ReturnType<typeof useAuth>);
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={client}><TasksPage /></QueryClientProvider>);
}

beforeEach(() => {
  jest.resetAllMocks();
  tasks.mockResolvedValue(response([task]));
  owners.mockResolvedValue([{ id: "member-1", display_name: "Ava Rep" }]);
  write.mockResolvedValue(undefined);
});

test("guards the route and avoids task requests without access", () => {
  renderTasks([]);
  expect(screen.getByText("You do not have access to this CRM view")).toBeInTheDocument();
  expect(tasks).not.toHaveBeenCalled();
});

test("distinguishes initial loading, no tasks, and no filter results", async () => {
  tasks.mockResolvedValue(response([]));
  let resolve!: (value: ReturnType<typeof response>) => void;
  tasks.mockImplementationOnce(() => new Promise((done) => { resolve = done; }));
  renderTasks(read);
  expect(screen.getByRole("table", { name: "Tasks" }).closest("[aria-busy]")).toHaveAttribute("aria-busy", "true");
  await waitFor(() => expect(tasks).toHaveBeenCalled());
  resolve(response([]));
  await screen.findByText("No tasks yet");
  fireEvent.change(screen.getByRole("searchbox", { name: "Search tasks" }), { target: { value: "missing" } });
  await screen.findByText("No tasks match your filters");
  fireEvent.click(screen.getByRole("button", { name: "Clear" }));
  await screen.findByText("No tasks yet");
});

test("shows only the API error and retries failed reads", async () => {
  tasks.mockRejectedValueOnce(new ApiClientError("Task lookup unavailable.", { status: 503, code: "offline" }));
  renderTasks(read);
  expect(await screen.findByRole("alert")).toHaveTextContent("Task lookup unavailable.");
  fireEvent.click(screen.getByRole("button", { name: "Retry" }));
  expect(await screen.findByText("Call client")).toBeInTheDocument();
});

test("shows parent and badges to Read-Only without mutation controls", async () => {
  renderTasks(read);
  expect(await screen.findByRole("link", { name: "Alder Company" })).toHaveAttribute("href", "/crm/accounts/company");
  expect(screen.getAllByText("Overdue").length).toBeGreaterThan(0);
  expect(screen.getAllByText("Ava Rep").length).toBeGreaterThan(0);
  for (const label of ["New Task", "Complete", "Reopen", "Edit", "Delete"]) {
    expect(screen.queryByRole("button", { name: label })).not.toBeInTheDocument();
  }
});

test("Sales Rep can complete and reopen but has no delete, assign, or unassigned filter", async () => {
  tasks.mockResolvedValue(response([task, { ...task, id: "task-b", title: "Closed item", status: "completed" }]));
  renderTasks(rep);
  await screen.findByText("Closed item");
  expect(screen.getAllByRole("button", { name: "Complete" }).length).toBeGreaterThan(0);
  expect(screen.getAllByRole("button", { name: "Reopen" }).length).toBeGreaterThan(0);
  expect(screen.queryByRole("button", { name: "Delete" })).not.toBeInTheDocument();
  expect(screen.queryByRole("checkbox", { name: "Unassigned only" })).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "New Task" }));
  expect(within(screen.getByRole("dialog")).queryByLabelText("Assignee")).not.toBeInTheDocument();
});

test("Manager can assign and use the unassigned filter and delete confirmation", async () => {
  renderTasks(manager);
  await screen.findByText("Call client");
  fireEvent.click(screen.getByRole("checkbox", { name: "Unassigned only" }));
  await waitFor(() => expect(tasks).toHaveBeenLastCalledWith("tenant", expect.objectContaining({ unassigned: true }), expect.any(AbortSignal)));
  fireEvent.change(screen.getByLabelText("Assignee"), { target: { value: "member-1" } });
  await waitFor(() => expect(tasks).toHaveBeenLastCalledWith("tenant", expect.objectContaining({ assigned_to_membership_id: "member-1", unassigned: undefined }), expect.any(AbortSignal)));
  await screen.findByText("Call client");
  fireEvent.click(screen.getByRole("button", { name: "New Task" }));
  expect(within(screen.getByRole("dialog")).getByLabelText("Assignee")).toBeInTheDocument();
  fireEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Cancel" }));
  fireEvent.click(screen.getAllByRole("button", { name: "Delete" })[0]!);
  fireEvent.click(within(screen.getByRole("dialog", { name: "Delete Task" })).getByRole("button", { name: "Delete" }));
  await waitFor(() => expect(write).toHaveBeenCalledWith("tenant", { action: "delete", kind: "task", id: task.id }));
});

test("displays the exact version conflict with Reload", async () => {
  const message = "Task was updated by another user; refresh and try again.";
  write.mockRejectedValueOnce(new ApiClientError(message, { status: 409, code: "conflict" }));
  renderTasks(rep);
  await screen.findByText("Call client");
  fireEvent.click(screen.getAllByRole("button", { name: "Complete" })[0]!);
  const alert = await screen.findByRole("alert");
  expect(within(alert).getByText(message)).toBeInTheDocument();
  expect(write).toHaveBeenCalledWith("tenant", { action: "complete", kind: "task", id: task.id, version: 3 });
  fireEvent.click(within(alert).getByRole("button", { name: "Reload" }));
  await waitFor(() => expect(tasks).toHaveBeenCalledTimes(2));
});
