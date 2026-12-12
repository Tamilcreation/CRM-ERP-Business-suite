import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";

import { RecordTimelinePanel } from "@/components/crm/record-timeline-panel";
import { useAuth } from "@/hooks/use-auth";
import { ApiClientError } from "@/services/api-client";
import { listCrmOwners } from "@/services/crm";
import { listTimeline, mutateCrmWork } from "@/services/crm-work";
import type { CrmNote, TimelineEntry } from "@/types/crm-work";

jest.mock("@/hooks/use-auth");
jest.mock("@/services/crm-work");
jest.mock("@/services/crm", () => ({ listCrmOwners: jest.fn() }));

const timeline = jest.mocked(listTimeline);
const mutate = jest.mocked(mutateCrmWork);
const owners = jest.mocked(listCrmOwners);
const readers = ["crm:activities:read", "crm:notes:read", "crm:tasks:read", "crm:leads:read"];
const writer = [...readers, "crm:notes:create", "crm:tasks:create", "crm:activities:create"];
const mod = [...writer, "crm:notes:update", "crm:notes:delete"];
const when = "2026-12-08T10:00:00Z";

function renderPanel(permissions: string[], convertedLead = false) {
  jest.mocked(useAuth).mockReturnValue({
    context: { active_organization: { id: "tenant", membership_id: "self" }, user: { email: "rep@example.com" } },
    hasPermission: (permission: string) => permissions.includes(permission),
  } as ReturnType<typeof useAuth>);
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <RecordTimelinePanel entityType="lead" entityId="lead" convertedLead={convertedLead} />
    </QueryClientProvider>,
  );
}

function note(id: string, author: string, body: string): TimelineEntry {
  return { kind: "note", event_at: when, record: { id, author_membership_id: author, body, version: 5 } as CrmNote };
}

beforeEach(() => {
  jest.resetAllMocks();
  timeline.mockResolvedValue({ items: [], meta: { total: 0, limit: 25, offset: 0 } });
  owners.mockResolvedValue([{ id: "self", display_name: "Ava Rep" }, { id: "other", display_name: "Gia Manager" }]);
  mutate.mockResolvedValue(undefined);
});

test("the whole panel and its queries are hidden without kind read access", () => {
  const result = renderPanel(["crm:leads:read", "crm:notes:create"]);
  expect(result.container).toBeEmptyDOMElement();
  expect(timeline).not.toHaveBeenCalled();
  expect(owners).not.toHaveBeenCalled();
});

test("converted leads allow only adding notes, while activity and task filters remain", async () => {
  renderPanel(writer, true);
  await screen.findByText("No timeline entries");
  expect(screen.getByRole("button", { name: "Add Note" })).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Log Activity" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "New Task" })).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Activities" }));
  await waitFor(() => expect(timeline).toHaveBeenLastCalledWith(
    "tenant", { entity_type: "lead", entity_id: "lead", kinds: "activity", offset: 0, limit: 25 }, expect.any(AbortSignal),
  ));
});

test("Read-Only can read author and content without write controls", async () => {
  timeline.mockResolvedValue({ items: [note("n", "other", "Visible note")], meta: { total: 1, limit: 25, offset: 0 } });
  renderPanel(readers);
  await screen.findByText("Visible note");
  expect(screen.getByText("Gia Manager")).toBeInTheDocument();
  for (const name of ["Add Note", "Log Activity", "New Task", "Edit", "Delete"]) {
    expect(screen.queryByRole("button", { name })).not.toBeInTheDocument();
  }
});

test.each([
  { role: "Sales Rep", permissions: mod, othersEditable: false },
  { role: "Sales Manager", permissions: [...mod, "crm:leads:read_all"], othersEditable: true },
])("$role ownership scope gates edit and delete", async ({ permissions, othersEditable }) => {
  timeline.mockResolvedValue({
    items: [note("mine", "self", "My note"), note("theirs", "other", "Someone else's note")],
    meta: { total: 2, limit: 25, offset: 0 },
  });
  renderPanel(permissions);
  const mine = within((await screen.findByText("My note")).closest("article")!);
  const other = within(screen.getByText("Someone else's note").closest("article")!);
  for (const label of ["Edit", "Delete"]) {
    expect(mine.getByRole("button", { name: label })).toBeInTheDocument();
    expect(Boolean(other.queryByRole("button", { name: label }))).toBe(othersEditable);
  }
});

test("create retries reuse a UUID for the same intent and show the API claim message", async () => {
  const original = Object.getOwnPropertyDescriptor(crypto, "randomUUID");
  const randomUUID = jest.fn()
    .mockReturnValueOnce("11111111-1111-4111-8111-111111111111")
    .mockReturnValueOnce("22222222-2222-4222-8222-222222222222");
  Object.defineProperty(crypto, "randomUUID", { configurable: true, value: randomUUID });
  const message = "Claim this lead before adding CRM records.";
  mutate.mockRejectedValue(new ApiClientError(message, { status: 409, code: "conflict" }));
  renderPanel(writer);
  fireEvent.click(screen.getByRole("button", { name: "Add Note" }));
  const dialog = within(screen.getByRole("dialog", { name: "Add Note" }));
  fireEvent.change(dialog.getByLabelText("Note"), { target: { value: "First note" } });
  fireEvent.click(dialog.getByRole("button", { name: "Save" }));
  expect(await dialog.findByRole("alert")).toHaveTextContent(message);
  fireEvent.click(dialog.getByRole("button", { name: "Save" }));
  await waitFor(() => expect(mutate).toHaveBeenCalledTimes(2));
  expect(mutate.mock.calls[0]).toEqual(mutate.mock.calls[1]);
  await waitFor(() => expect(dialog.getByRole("button", { name: "Save" })).toBeEnabled());
  fireEvent.change(dialog.getByLabelText("Note"), { target: { value: "Different note" } });
  fireEvent.click(dialog.getByRole("button", { name: "Save" }));
  await waitFor(() => expect(mutate).toHaveBeenCalledTimes(3));
  expect(mutate.mock.calls[2]?.[1]).toMatchObject({
    action: "create", key: "22222222-2222-4222-8222-222222222222",
    payload: { body: "Different note", entity_type: "lead", entity_id: "lead" },
  });
  expect(randomUUID).toHaveBeenCalledTimes(2);
  if (original) Object.defineProperty(crypto, "randomUUID", original);
  else Reflect.deleteProperty(crypto, "randomUUID");
});
