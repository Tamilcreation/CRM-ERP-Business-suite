"use client";

import { useId, useRef, type FormEvent, type ReactNode } from "react";

import { taskPriorities, taskStatuses, WorkError } from "@/components/crm/work-display";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Modal } from "@/components/ui/modal";
import { Select } from "@/components/ui/select";
import type { CrmOwner } from "@/types/crm";
import type {
  ActivityFields,
  CrmActivity,
  CrmTask,
  CreateWork,
  ParentPayload,
  TaskFields,
  TaskPriority,
  TaskStatus,
  TimelineKind,
  TimelineRecord,
  WorkMutation,
} from "@/types/crm-work";

export type EditorMode = { action: "create"; kind: TimelineKind } | { action: "update"; entry: TimelineRecord };
export const workLabels = { task: "Task", activity: "Activity", note: "Note" } as const;
const activityTypes = { call: "Call", email: "Email", meeting: "Meeting", demo: "Demo", log: "Log" } as const;

function FormField({ label, children }: { label: string; children: (id: string) => ReactNode }) {
  const id = useId();
  return <div className="min-w-0 space-y-1"><Label htmlFor={id}>{label}</Label>{children(id)}</div>;
}

function localDateTime(value?: string | null) {
  if (!value) return "";
  const date = new Date(value);
  return new Date(date.valueOf() - date.getTimezoneOffset() * 60_000).toISOString().slice(0, 16);
}

function dateValue(value: string, original?: string | null) {
  if (!value) return null;
  return original && value === localDateTime(original) ? original : new Date(value).toISOString();
}

function textField(data: FormData, field: string) {
  return String(data.get(field) ?? "").trim();
}

function TextArea({ id, name, value, required }: { id: string; name: string; value?: string | null; required?: boolean }) {
  return (
    <textarea
      id={id}
      name={name}
      defaultValue={value ?? ""}
      maxLength={10000}
      rows={4}
      required={required}
      className="min-h-[44px] w-full min-w-0 rounded-md border border-border-strong bg-background px-3 py-2 text-sm text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
    />
  );
}

function TaskEditorFields({ task, owners, canAssign }: { task?: CrmTask; owners: readonly CrmOwner[]; canAssign: boolean }) {
  const statuses = task ? (["open", "in_progress", "cancelled"] as const) : (["open", "in_progress"] as const);
  const assigned = task?.assigned_to_membership_id;
  return (
    <>
      <FormField label="Title">{(id) => <Input id={id} name="title" required maxLength={200} defaultValue={task?.title} />}</FormField>
      <FormField label="Description">{(id) => <TextArea id={id} name="description" value={task?.description} />}</FormField>
      <div className="grid gap-3 sm:grid-cols-2">
        <FormField label="Priority">{(id) => (
          <Select id={id} name="priority" defaultValue={task?.priority ?? "medium"}>
            {Object.entries(taskPriorities).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
          </Select>
        )}</FormField>
        <FormField label="Status">{(id) => (
          <Select id={id} name="status" defaultValue={task?.status ?? "open"}>
            {statuses.map((status) => <option key={status} value={status}>{taskStatuses[status]}</option>)}
          </Select>
        )}</FormField>
        <FormField label="Due date and time">{(id) => (
          <Input className="min-w-0" id={id} name="due_at" type="datetime-local" defaultValue={localDateTime(task?.due_at)} />
        )}</FormField>
        {canAssign && <FormField label="Assignee">{(id) => (
          <Select id={id} name="assignee" defaultValue={task ? (assigned ?? "") : "self"}>
            {!task && <option value="self">Assign to me</option>}
            <option value="">Unassigned</option>
            {assigned && !owners.some((owner) => owner.id === assigned) && <option value={assigned}>Current assignee</option>}
            {owners.map((owner) => <option key={owner.id} value={owner.id}>{owner.display_name}</option>)}
          </Select>
        )}</FormField>}
      </div>
    </>
  );
}

function ActivityEditorFields({ activity }: { activity?: CrmActivity }) {
  return (
    <>
      <div className="grid gap-3 sm:grid-cols-2">
        <FormField label="Activity type">{(id) => (
          <Select id={id} name="activity_type" defaultValue={activity?.activity_type ?? "call"}>
            {Object.entries(activityTypes).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
          </Select>
        )}</FormField>
        <FormField label="Occurred at">{(id) => (
          <Input className="min-w-0" id={id} name="occurred_at" type="datetime-local" required={Boolean(activity)} defaultValue={localDateTime(activity?.occurred_at)} />
        )}</FormField>
      </div>
      <FormField label="Subject">{(id) => <Input id={id} name="subject" required maxLength={200} defaultValue={activity?.subject} />}</FormField>
      <FormField label="Summary">{(id) => <TextArea id={id} name="summary" value={activity?.summary} />}</FormField>
      <div className="grid gap-3 sm:grid-cols-2">
        <FormField label="Outcome">{(id) => <Input id={id} name="outcome" maxLength={120} defaultValue={activity?.outcome ?? ""} />}</FormField>
        <FormField label="Duration (minutes)">{(id) => (
          <Input id={id} name="duration_minutes" type="number" min={0} max={1440} defaultValue={activity?.duration_minutes ?? ""} />
        )}</FormField>
      </div>
    </>
  );
}

function assigneeField(data: FormData) {
  const value = data.get("assignee");
  return value === null || value === "self" ? {} : { assigned_to_membership_id: String(value) || null };
}

function taskFields(data: FormData, task?: CrmTask): Omit<TaskFields, "status"> {
  return {
    title: textField(data, "title"),
    description: textField(data, "description") || null,
    due_at: dateValue(textField(data, "due_at"), task?.due_at),
    priority: textField(data, "priority") as TaskPriority,
    ...assigneeField(data),
  };
}

function activityFields(data: FormData, activity?: CrmActivity): ActivityFields {
  const occurred = dateValue(textField(data, "occurred_at"), activity?.occurred_at);
  const duration = textField(data, "duration_minutes");
  return {
    activity_type: textField(data, "activity_type") as ActivityFields["activity_type"],
    subject: textField(data, "subject"),
    summary: textField(data, "summary") || null,
    outcome: textField(data, "outcome") || null,
    duration_minutes: duration ? Number(duration) : null,
    ...(occurred ? { occurred_at: occurred } : {}),
  };
}

function createWork(data: FormData, kind: TimelineKind, parent?: ParentPayload): CreateWork | undefined {
  if (kind === "task") {
    const fields = { ...taskFields(data), status: textField(data, "status") as TaskFields["status"] };
    return { kind, payload: parent ? { ...fields, ...parent } : fields };
  }
  if (!parent) return;
  return kind === "activity"
    ? { kind, payload: { ...activityFields(data), ...parent } }
    : { kind, payload: { body: textField(data, "body"), ...parent } };
}

function updateWork(data: FormData, entry: TimelineRecord): WorkMutation {
  const { id, version } = entry.record;
  const common = { action: "update", id, version } as const;
  switch (entry.kind) {
    case "task": return { ...common, kind: entry.kind, payload: { ...taskFields(data, entry.record), status: textField(data, "status") as Exclude<TaskStatus, "completed"> } };
    case "activity": return { ...common, kind: entry.kind, payload: activityFields(data, entry.record) };
    case "note": return { ...common, kind: entry.kind, payload: { body: textField(data, "body") } };
  }
}

export function WorkEditor({
  mode, parent, owners, canAssign, pending, error, onSave, onClose, onReload,
}: {
  mode: EditorMode;
  parent?: ParentPayload;
  owners: readonly CrmOwner[];
  canAssign: boolean;
  pending: boolean;
  error: unknown;
  onSave: (mutation: WorkMutation) => void;
  onClose: () => void;
  onReload: () => void;
}) {
  const id = useId();
  const intent = useRef<{ payload: string; key: string } | null>(null);
  const entry = mode.action === "update" ? mode.entry : undefined;
  const kind = mode.action === "update" ? mode.entry.kind : mode.kind;
  const title = entry ? `Edit ${workLabels[kind]}` : { task: "New Task", activity: "Log Activity", note: "Add Note" }[kind];

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (pending) return;
    const data = new FormData(event.currentTarget);
    if (entry) {
      onSave(updateWork(data, entry));
      return;
    }
    const created = createWork(data, kind, parent);
    if (!created) return;
    const payload = JSON.stringify(created);
    if (intent.current?.payload !== payload) intent.current = { payload, key: crypto.randomUUID() };
    onSave({ ...created, action: "create", key: intent.current.key });
  }

  return (
    <Modal
      open
      onClose={onClose}
      title={title}
      className="max-h-[calc(100dvh-2rem)] overflow-y-auto"
      footer={<><Button type="button" variant="outline" onClick={onClose} disabled={pending}>Cancel</Button><Button type="submit" form={id} disabled={pending}>{pending ? "Saving…" : "Save"}</Button></>}
    >
      <form id={id} onSubmit={submit} className="space-y-3">
        <WorkError error={error} reload={entry ? onReload : undefined} />
        {kind === "task" && <TaskEditorFields task={entry?.kind === "task" ? entry.record : undefined} owners={owners} canAssign={canAssign} />}
        {kind === "activity" && <ActivityEditorFields activity={entry?.kind === "activity" ? entry.record : undefined} />}
        {kind === "note" && <FormField label="Note">{(fieldId) => <TextArea id={fieldId} name="body" value={entry?.kind === "note" ? entry.record.body : undefined} required />}</FormField>}
      </form>
    </Modal>
  );
}
