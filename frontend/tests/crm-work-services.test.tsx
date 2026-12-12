import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";

import { useAuth } from "@/hooks/use-auth";
import { crmWorkKeys, useTasks } from "@/hooks/use-crm-work";
import { fetchCurrentAuthContext, switchActiveOrganization } from "@/services/auth";
import { apiRequest } from "@/services/api-client";
import { mutateCrmWork } from "@/services/crm-work";
import type { AuthContextResponse } from "@/types/api";

jest.mock("@/services/auth");
jest.mock("@/services/api-client");

const request = jest.mocked(apiRequest);
const auth = (id: string) => ({
  active_organization: { id, name: id },
  permissions: ["crm:tasks:read"],
}) as AuthContextResponse;

beforeEach(() => jest.resetAllMocks());

test("forwards create idempotency keys and versions only on guarded mutations", async () => {
  request.mockResolvedValue({});
  const parent = { entity_type: "deal" as const, entity_id: "parent" };
  await mutateCrmWork("org", { action: "create", kind: "task", key: "task-key", payload: { title: "Call" } });
  await mutateCrmWork("org", { action: "create", kind: "note", key: "note-key", payload: { ...parent, body: "Agreed" } });
  await mutateCrmWork("org", { action: "create", kind: "activity", key: "activity-key", payload: { ...parent, activity_type: "call", subject: "Call" } });
  expect(request.mock.calls.map(([, options]) => (options?.headers as Record<string, string>)["Idempotency-Key"]))
    .toEqual(["task-key", "note-key", "activity-key"]);
  await mutateCrmWork("org", { action: "update", kind: "note", id: "n", version: 3, payload: { body: "Changed" } });
  await mutateCrmWork("org", { action: "complete", kind: "task", id: "t", version: 2 });
  await mutateCrmWork("org", { action: "reopen", kind: "task", id: "t", version: 3 });
  await mutateCrmWork("org", { action: "delete", kind: "task", id: "t" });
  expect(request.mock.calls.slice(3)).toEqual([
    ["/crm/notes/n", { tenantId: "org", method: "PATCH", body: { body: "Changed", expected_version: 3 } }],
    ["/crm/tasks/t/complete", { tenantId: "org", method: "POST", body: { expected_version: 2 } }],
    ["/crm/tasks/t/reopen", { tenantId: "org", method: "POST", body: { expected_version: 3 } }],
    ["/crm/tasks/t", { tenantId: "org", method: "DELETE" }],
  ]);
});

test("org switch removes old work queries and requests the next tenant", async () => {
  jest.mocked(fetchCurrentAuthContext).mockResolvedValue(auth("first"));
  jest.mocked(switchActiveOrganization).mockResolvedValue(auth("second"));
  request.mockImplementation(async (_, options) => ({
    items: [{ id: options?.tenantId }],
    meta: { total: 1, limit: 25, offset: 0 },
  }) as never);
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: Infinity } } });
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={client}>{children}</QueryClientProvider>
  );
  const { result } = renderHook(() => ({ auth: useAuth(), tasks: useTasks({ limit: 25 }) }), { wrapper });
  await waitFor(() => expect(result.current.tasks.data?.items[0]?.id).toBe("first"));
  client.setQueryData([...crmWorkKeys.timeline("first"), "lead", "l", {}], ["first-private"]);
  await act(async () => { await result.current.auth.switchOrganization("second"); });
  await waitFor(() => expect(result.current.tasks.data?.items[0]?.id).toBe("second"));
  for (const prefix of [crmWorkKeys.tasks("first"), crmWorkKeys.timeline("first")]) {
    expect(client.getQueriesData({ queryKey: prefix })).toHaveLength(0);
  }
});
