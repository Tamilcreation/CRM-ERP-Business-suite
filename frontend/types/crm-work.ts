import type { CrmTagEntityType } from "@/types/crm";

export type RecordType = CrmTagEntityType;
export type TimelineKind = "activity" | "note" | "task";
export type TaskStatus = "open" | "in_progress" | "completed" | "cancelled";
export type TaskPriority = "low" | "medium" | "high" | "urgent";
export type ActivityType = "call" | "email" | "meeting" | "demo" | "log";

export interface RecordParent {
  type: RecordType;
  id: string;
  label: string;
}

export interface ParentPayload {
  entity_type: RecordType;
  entity_id: string;
}

interface VersionedRecord {
  id: string;
  tenant_id: string;
  lead_id: string | null;
  account_id: string | null;
  contact_id: string | null;
  deal_id: string | null;
  version: number;
  parent: RecordParent | null;
  created_at: string;
  updated_at: string;
}

export interface CrmTask extends VersionedRecord {
  assigned_to_membership_id: string | null;
  created_by_membership_id: string | null;
  completed_by_membership_id: string | null;
  title: string;
  description: string | null;
  status: TaskStatus;
  priority: TaskPriority;
  due_at: string | null;
  completed_at: string | null;
  is_overdue: boolean;
}

export interface CrmNote extends VersionedRecord {
  author_membership_id: string | null;
  body: string;
}

export interface CrmActivity extends VersionedRecord {
  actor_membership_id: string | null;
  activity_type: ActivityType;
  subject: string;
  summary: string | null;
  outcome: string | null;
  occurred_at: string;
  duration_minutes: number | null;
}

export type TimelineRecord =
  | { kind: "task"; record: CrmTask }
  | { kind: "note"; record: CrmNote }
  | { kind: "activity"; record: CrmActivity };

export type TimelineEntry = TimelineRecord & { event_at: string };

export type TaskFields = {
  title: string;
  description?: string | null;
  status?: Exclude<TaskStatus, "completed" | "cancelled">;
  priority?: TaskPriority;
  due_at?: string | null;
  assigned_to_membership_id?: string | null;
};

export type ActivityFields = {
  activity_type: ActivityType;
  subject: string;
  occurred_at?: string;
  duration_minutes?: number | null;
  summary?: string | null;
  outcome?: string | null;
};

export type CreateWork =
  | { kind: "task"; payload: TaskFields & (ParentPayload | { entity_type?: never; entity_id?: never }) }
  | { kind: "activity"; payload: ActivityFields & ParentPayload }
  | { kind: "note"; payload: { body: string } & ParentPayload };

export type UpdateWork =
  | { kind: "task"; payload: Partial<Omit<TaskFields, "status">> & { status?: Exclude<TaskStatus, "completed"> } }
  | { kind: "activity"; payload: Partial<ActivityFields> }
  | { kind: "note"; payload: { body?: string } };

export type WorkMutation =
  | (CreateWork & { action: "create"; key: string })
  | (UpdateWork & { action: "update"; id: string; version: number })
  | { action: "delete"; kind: TimelineKind; id: string }
  | { action: "complete" | "reopen"; kind: "task"; id: string; version: number };

export interface WorkPageParams {
  entity_type?: RecordType;
  entity_id?: string;
  q?: string;
  limit?: number;
  offset?: number;
}

export interface TaskListParams extends WorkPageParams {
  status?: TaskStatus;
  priority?: TaskPriority;
  assigned_to_membership_id?: string;
  overdue?: boolean;
  unassigned?: boolean;
}

export interface ActivityListParams extends WorkPageParams {
  activity_type?: ActivityType;
  actor_membership_id?: string;
  date_from?: string;
  date_to?: string;
}

export interface NoteListParams extends WorkPageParams {
  author_membership_id?: string;
}

export type TimelineParams = ParentPayload & { kinds?: TimelineKind; limit: number; offset: number };
