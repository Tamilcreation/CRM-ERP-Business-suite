"use client";

import { CalendarCheck, ClipboardList, MessageSquareText, Plus } from "lucide-react";
import { useState } from "react";

import { TaskRowActions, WorkDialogs, useWorkActions, type WorkActions } from "@/components/crm/work-actions";
import { canReadCrmOwners, memberName, PriorityBadge, TaskStatusBadges, WorkDate, WorkError } from "@/components/crm/work-display";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";
import { Pagination } from "@/components/ui/pagination";
import { SegmentedControl } from "@/components/ui/segmented-control";
import { Skeleton } from "@/components/ui/skeleton";
import { useAuth } from "@/hooks/use-auth";
import { useCrmOwners } from "@/hooks/use-crm";
import { useTimeline } from "@/hooks/use-crm-work";
import type { AuthContextResponse } from "@/types/api";
import type { CrmOwner } from "@/types/crm";
import type { RecordType, TimelineEntry, TimelineKind } from "@/types/crm-work";

const PAGE_SIZE = 25;
const kinds = {
  activity: { label: "Activities", labelSingular: "Activity", createLabel: "Log Activity", icon: CalendarCheck, permission: "crm:activities" },
  note: { label: "Notes", labelSingular: "Note", createLabel: "Add Note", icon: MessageSquareText, permission: "crm:notes" },
  task: { label: "Tasks", labelSingular: "Task", createLabel: "New Task", icon: ClipboardList, permission: "crm:tasks" },
} as const;
const kindNames = Object.keys(kinds) as TimelineKind[];
type HasPermission = (permission: string) => boolean;

export interface RecordTimelinePanelProps {
  entityType: RecordType;
  entityId: string;
  convertedLead?: boolean;
}

function readable(kind: TimelineKind, permission: HasPermission) {
  return permission(`${kinds[kind].permission}:read`) || (kind === "task" && permission("crm:tasks:read_all"));
}

const parentReadAll: Record<RecordType, string> = {
  lead: "crm:leads:read_all", account: "crm:accounts:read_all",
  contact: "crm:contacts:read_all", deal: "crm:deals:read_all",
};

const relativeFormatter = new Intl.RelativeTimeFormat("en", { numeric: "auto" });

function relativeTime(value: string) {
  const minutes = Math.round((new Date(value).valueOf() - Date.now()) / 60_000);
  if (Math.abs(minutes) < 60) return relativeFormatter.format(minutes, "minute");
  const hours = Math.round(minutes / 60);
  if (Math.abs(hours) < 24) return relativeFormatter.format(hours, "hour");
  return relativeFormatter.format(Math.round(hours / 24), "day");
}

function TimelineCard({
  item, actions, owners, membershipId, canModerate, hasPermission,
}: {
  item: TimelineEntry;
  actions: WorkActions;
  owners: readonly CrmOwner[];
  membershipId: string;
  canModerate: boolean;
  hasPermission: HasPermission;
}) {
  const { kind } = item;
  const { icon: Icon, permission, labelSingular } = kinds[kind];
  const authorId = item.kind === "task" ? item.record.created_by_membership_id
    : item.kind === "note" ? item.record.author_membership_id : item.record.actor_membership_id;
  const author = authorId ? memberName(owners, authorId) : "Unknown member";
  const subject = item.kind === "task" ? item.record.title
    : item.kind === "activity" ? item.record.subject : null;
  const content = item.kind === "note" ? item.record.body
    : item.kind === "activity" ? item.record.summary : item.record.description;
  const canManage = kind === "task" || canModerate || authorId === membershipId;
  const canUpdate = canManage && hasPermission(`${permission}:update`);
  const canDelete = canManage && hasPermission(`${permission}:delete`);
  return (
    <article className="min-w-0 space-y-3 rounded-lg border border-border bg-card p-4 shadow-card">
      <div className="flex min-w-0 flex-wrap items-center justify-between gap-2">
        <div className="flex min-w-0 flex-wrap items-center gap-2">
          <Icon aria-hidden="true" className="h-4 w-4 shrink-0 text-primary" />
          <Badge variant="outline">{labelSingular}</Badge>
          {item.kind === "activity" && <span className="text-xs capitalize text-muted-foreground">{item.record.activity_type}</span>}
          {item.kind === "task" && <><PriorityBadge priority={item.record.priority} /><TaskStatusBadges task={item.record} /></>}
        </div>
        <div className="flex min-w-0 flex-wrap gap-x-2 gap-y-1 text-xs text-muted-foreground">
          <span className="[overflow-wrap:anywhere]">{author}</span>
          <WorkDate value={item.event_at} />
          <span>{relativeTime(item.event_at)}</span>
        </div>
      </div>
      {subject && <h3 className="type-card-title [overflow-wrap:anywhere]">{subject}</h3>}
      {content && <p className="whitespace-pre-wrap text-sm [overflow-wrap:anywhere]">{content}</p>}
      {item.kind === "activity" && (item.record.outcome || item.record.duration_minutes !== null) && (
        <div className="flex flex-wrap gap-x-3 text-xs text-muted-foreground [overflow-wrap:anywhere]">
          {item.record.outcome && <span>Outcome: {item.record.outcome}</span>}
          {item.record.duration_minutes !== null && <span>{item.record.duration_minutes} min</span>}
        </div>
      )}
      {item.kind === "task" && item.record.due_at && (
        <p className="text-xs text-muted-foreground">Due <WorkDate value={item.record.due_at} /></p>
      )}
      {item.kind === "task" ? (
        <TaskRowActions task={item.record} actions={actions} canUpdate={canUpdate} canDelete={canDelete} />
      ) : (canUpdate || canDelete) && (
        <div className="flex flex-wrap gap-1" role="group" aria-label={`${labelSingular} actions`}>
          {canUpdate && <Button size="sm" variant="outline" disabled={actions.pending} onClick={() => actions.startEdit(item)}>Edit</Button>}
          {canDelete && <Button size="sm" variant="ghost" disabled={actions.pending} onClick={() => actions.requestDelete(item)}>Delete</Button>}
        </div>
      )}
    </article>
  );
}

function TimelineWorkspace({
  entityType, entityId, convertedLead, organization, user, hasPermission,
}: RecordTimelinePanelProps & {
  organization: NonNullable<AuthContextResponse["active_organization"]>;
  user: AuthContextResponse["user"];
  hasPermission: HasPermission;
}) {
  const [filter, setFilter] = useState<TimelineKind | "all">("all");
  const [offset, setOffset] = useState(0);
  const visibleKinds = kindNames.filter((kind) => readable(kind, hasPermission));
  const selected = filter === "all" || visibleKinds.includes(filter) ? filter : "all";
  const parent = { entity_type: entityType, entity_id: entityId };
  const timeline = useTimeline({ ...parent, kinds: selected === "all" ? undefined : selected, offset, limit: PAGE_SIZE });
  const ownersQuery = useCrmOwners(canReadCrmOwners(hasPermission));
  const displayName = user?.profile?.display_name || user?.profile?.full_name || user?.email;
  const owners = ownersQuery.data ?? [];
  const displayOwners = displayName && !owners.some((owner) => owner.id === organization.membership_id)
    ? [...owners, { id: organization.membership_id, display_name: displayName }] : owners;
  const actions = useWorkActions(organization.id, () => void timeline.refetch());
  const total = timeline.data?.meta.total ?? 0;
  const items = timeline.data?.items ?? [];
  const canModerate = hasPermission(parentReadAll[entityType]);

  return (
    <Card className="min-w-0">
      <CardHeader className="gap-3">
        <CardTitle>Timeline</CardTitle>
        <div className="flex min-w-0 flex-wrap items-center justify-between gap-3">
          <SegmentedControl
            label="Timeline kind"
            className="max-w-full flex-wrap"
            value={selected}
            options={[{ label: "All", value: "all" }, ...visibleKinds.map((kind) => ({ label: kinds[kind].label, value: kind }))]}
            onValueChange={(next) => { setFilter(next); setOffset(0); }}
          />
          <div className="flex flex-wrap gap-2">
            {kindNames.filter((kind) =>
              (!convertedLead || kind === "note") && hasPermission(`${kinds[kind].permission}:create`)
            ).map((kind) => (
              <Button key={kind} type="button" variant="outline" size="sm" onClick={() => actions.startCreate(kind)}>
                <Plus className="h-4 w-4" aria-hidden="true" /> {kinds[kind].createLabel}
              </Button>
            ))}
          </div>
        </div>
      </CardHeader>
      <CardContent className="min-w-0 space-y-3">
        <WorkDialogs actions={actions} parent={parent} owners={owners} canAssign={hasPermission("crm:tasks:assign")} />
        {timeline.isPending ? (
          <div aria-busy="true" aria-label="Loading timeline" className="space-y-3">
            <Skeleton className="h-24 w-full" /><Skeleton className="h-24 w-full" />
          </div>
        ) : timeline.isError ? (
          <WorkError error={timeline.error} retry={() => void timeline.refetch()} />
        ) : items.length === 0 && offset === 0 ? (
          <EmptyState title="No timeline entries" />
        ) : (
          items.map((item) => (
            <TimelineCard key={`${item.kind}-${item.record.id}`} item={item} actions={actions} owners={displayOwners}
              membershipId={organization.membership_id} canModerate={canModerate} hasPermission={hasPermission} />
          ))
        )}
        {!timeline.isError && !timeline.isPending && (total > PAGE_SIZE || offset > 0) && (
          <Pagination total={total} offset={offset} limit={PAGE_SIZE} visibleCount={items.length} itemLabel="entries" onOffsetChange={setOffset} />
        )}
      </CardContent>
    </Card>
  );
}

export function RecordTimelinePanel(props: RecordTimelinePanelProps) {
  const { context, hasPermission } = useAuth();
  const organization = context?.active_organization;
  if (!context || !organization || !kindNames.some((kind) => readable(kind, hasPermission))) return null;
  return (
    <TimelineWorkspace key={`${organization.id}:${props.entityType}:${props.entityId}`}
      {...props} organization={organization} user={context.user} hasPermission={hasPermission} />
  );
}
