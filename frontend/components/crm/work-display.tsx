import Link from "next/link";

import { Badge } from "@/components/ui/badge";
import { ErrorState } from "@/components/ui/error-state";
import { ApiClientError } from "@/services/api-client";
import type { CrmOwner } from "@/types/crm";
import type { CrmTask, RecordParent, TaskPriority, TaskStatus } from "@/types/crm-work";

export const taskStatuses: Record<TaskStatus, string> = {
  open: "Open", in_progress: "In progress", completed: "Completed", cancelled: "Cancelled",
};

export const taskPriorities: Record<TaskPriority, string> = {
  low: "Low", medium: "Medium", high: "High", urgent: "Urgent",
};

const parentPaths = { lead: "leads", contact: "contacts", account: "accounts", deal: "deals" } as const;
const ownerPermissions = [
  "crm:leads:assign", "crm:leads:read", "crm:deals:assign", "crm:deals:read",
  "crm:deals:read_all", "crm:tasks:read_all", "crm:tasks:assign",
];

export function canReadCrmOwners(hasPermission: (permission: string) => boolean) {
  return ownerPermissions.some(hasPermission);
}

export function memberName(owners: readonly CrmOwner[], id: string | null) {
  return owners.find((owner) => owner.id === id)?.display_name ?? (id ? "Unknown member" : "Unassigned");
}

export function ParentLink({ parent }: { parent: RecordParent }) {
  return (
    <Link
      href={`/crm/${parentPaths[parent.type]}/${parent.id}`}
      className="inline-flex min-h-[44px] max-w-full items-center break-all text-xs text-primary underline-offset-2 hover:underline focus-visible:underline sm:min-h-0"
    >
      {parent.label}
    </Link>
  );
}

export function PriorityBadge({ priority }: { priority: TaskPriority }) {
  const variant = priority === "urgent" ? "danger" : priority === "high" ? "warning" : "outline";
  return <Badge variant={variant}>{taskPriorities[priority]}</Badge>;
}

export function TaskStatusBadges({ task }: { task: CrmTask }) {
  const variant = task.status === "completed" ? "success" : task.status === "in_progress" ? "teal" : "secondary";
  return (
    <div className="flex flex-wrap gap-1.5">
      <Badge variant={variant}>{taskStatuses[task.status]}</Badge>
      {task.is_overdue && <Badge variant="danger">Overdue</Badge>}
    </div>
  );
}

const dateFormat = new Intl.DateTimeFormat("en", { dateStyle: "medium", timeStyle: "short" });

export function WorkDate({ value }: { value: string }) {
  return <time dateTime={value} className="tabular-nums">{dateFormat.format(new Date(value))}</time>;
}

export function WorkError({ error, retry, reload }: { error: unknown; retry?: () => void; reload?: () => void }) {
  if (!error) return null;
  const message = error instanceof ApiClientError ? error.message : "";
  const conflict = error instanceof ApiClientError && error.status === 409 && reload;
  if (!message && !retry) return null;
  return <ErrorState title="" message={message} onRetry={conflict || retry} retryLabel={conflict ? "Reload" : "Retry"} />;
}
