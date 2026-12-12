import { apiRequest } from "@/services/api-client";
import type { PaginatedResponse } from "@/types/api";
import type {
  ActivityListParams,
  CrmActivity,
  CrmNote,
  CrmTask,
  NoteListParams,
  TaskListParams,
  TimelineEntry,
  TimelineKind,
  TimelineParams,
  WorkMutation,
} from "@/types/crm-work";

const paths = { task: "tasks", note: "notes", activity: "activities" } as const;
type WorkDto = { task: CrmTask; note: CrmNote; activity: CrmActivity };
type TimelineDto = {
  kind: TimelineKind;
  event_at: string;
  task: CrmTask | null;
  note: CrmNote | null;
  activity: CrmActivity | null;
};

function search(params: object) {
  const query = new URLSearchParams();
  for (const [field, value] of Object.entries(params)) {
    if (value !== undefined && value !== "") query.set(field, String(value));
  }
  return query.toString();
}

export function listTasks(tenantId: string, params: TaskListParams, signal?: AbortSignal) {
  return apiRequest<PaginatedResponse<CrmTask>>(`/crm/tasks?${search(params)}`, { tenantId, signal });
}

export function listActivities(tenantId: string, params: ActivityListParams, signal?: AbortSignal) {
  return apiRequest<PaginatedResponse<CrmActivity>>(`/crm/activities?${search(params)}`, { tenantId, signal });
}

export function listNotes(tenantId: string, params: NoteListParams, signal?: AbortSignal) {
  return apiRequest<PaginatedResponse<CrmNote>>(`/crm/notes?${search(params)}`, { tenantId, signal });
}

export function getWorkRecord<K extends TimelineKind>(tenantId: string, kind: K, id: string, signal?: AbortSignal) {
  return apiRequest<WorkDto[K]>(`/crm/${paths[kind]}/${id}`, { tenantId, signal });
}

export async function listTimeline(tenantId: string, params: TimelineParams, signal?: AbortSignal) {
  const response = await apiRequest<PaginatedResponse<TimelineDto>>(
    `/crm/timeline?${search(params)}`, { tenantId, signal },
  );
  const items = response.items.flatMap((entry): TimelineEntry[] => {
    const { kind, event_at } = entry;
    switch (kind) {
      case "task": return entry.task ? [{ kind, event_at, record: entry.task }] : [];
      case "activity": return entry.activity ? [{ kind, event_at, record: entry.activity }] : [];
      case "note": return entry.note ? [{ kind, event_at, record: entry.note }] : [];
    }
  });
  return { items, meta: response.meta };
}

export async function mutateCrmWork(tenantId: string, mutation: WorkMutation) {
  const path = `/crm/${paths[mutation.kind]}`;
  if (mutation.action === "create") {
    return apiRequest<WorkDto[TimelineKind]>(path, {
      tenantId,
      method: "POST",
      body: mutation.payload,
      headers: { "Idempotency-Key": mutation.key },
    });
  }

  const itemPath = `${path}/${mutation.id}`;
  switch (mutation.action) {
    case "delete":
      return apiRequest<void>(itemPath, { tenantId, method: "DELETE" });
    case "update":
      return apiRequest<WorkDto[TimelineKind]>(itemPath, {
        tenantId,
        method: "PATCH",
        body: { ...mutation.payload, expected_version: mutation.version },
      });
    case "complete":
    case "reopen":
      return apiRequest<CrmTask>(`${itemPath}/${mutation.action}`, {
        tenantId,
        method: "POST",
        body: { expected_version: mutation.version },
      });
  }
}
