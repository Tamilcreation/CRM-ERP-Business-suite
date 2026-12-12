"use client";

import { ListChecks, Plus } from "lucide-react";
import { useState, type ReactNode } from "react";

import { CrmRouteGuard } from "@/components/crm/crm-route-guard";
import { TaskRowActions, WorkDialogs, useWorkActions } from "@/components/crm/work-actions";
import {
  canReadCrmOwners, memberName, ParentLink, PriorityBadge, taskPriorities, taskStatuses, TaskStatusBadges, WorkDate, WorkError,
} from "@/components/crm/work-display";
import { PageHeader } from "@/components/layout/page-header";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { Button } from "@/components/ui/button";
import { DataTable, type DataTableColumn } from "@/components/ui/data-table";
import { EmptyState } from "@/components/ui/empty-state";
import { FilterToolbar } from "@/components/ui/filter-toolbar";
import { Label } from "@/components/ui/label";
import { Pagination } from "@/components/ui/pagination";
import { SearchField } from "@/components/ui/search-field";
import { Select } from "@/components/ui/select";
import { useAuth } from "@/hooks/use-auth";
import { useCrmOwners } from "@/hooks/use-crm";
import { useTasks } from "@/hooks/use-crm-work";
import type { CrmTask, TaskListParams, TaskPriority, TaskStatus } from "@/types/crm-work";

const PAGE_SIZE = 25;
const crumbItems = [{ label: "Overview", href: "/dashboard" }, { label: "Tasks" }];

function FilterField({ id, label, children }: { id: string; label: string; children: ReactNode }) {
  return <div className="w-full min-w-0 space-y-1 sm:w-36"><Label htmlFor={id}>{label}</Label>{children}</div>;
}

function TasksWorkspace({ tenantId }: { tenantId: string }) {
  const { hasPermission } = useAuth();
  const canCreate = hasPermission("crm:tasks:create");
  const canUpdate = hasPermission("crm:tasks:update");
  const canDelete = hasPermission("crm:tasks:delete");
  const canAssign = hasPermission("crm:tasks:assign");
  const canFilterUnassigned = hasPermission("crm:tasks:read_all");
  const showOwners = canReadCrmOwners(hasPermission);
  const ownersQuery = useCrmOwners(showOwners);
  const owners = ownersQuery.data ?? [];
  const [filters, setFilters] = useState<TaskListParams>({});
  const [offset, setOffset] = useState(0);
  const tasks = useTasks({ ...filters, q: filters.q?.trim(), limit: PAGE_SIZE, offset });
  const rows = tasks.data?.items ?? [];
  const total = tasks.data?.meta.total ?? 0;
  const actions = useWorkActions(tenantId, () => void tasks.refetch());
  const filtered = Object.values(filters).some(Boolean);

  function filter<K extends keyof TaskListParams>(name: K, value: TaskListParams[K]) {
    setOffset(0);
    setFilters((old) => ({
      ...old,
      [name]: value || undefined,
      ...(name === "unassigned" && value ? { assigned_to_membership_id: undefined } : {}),
      ...(name === "assigned_to_membership_id" && value ? { unassigned: undefined } : {}),
    }));
  }

  function clear() {
    setOffset(0);
    setFilters({});
  }

  const rowActions = (task: CrmTask) => <TaskRowActions task={task} actions={actions} canUpdate={canUpdate} canDelete={canDelete} />;
  const desktop = "hidden md:table-cell";
  const columns: DataTableColumn<CrmTask>[] = [
    { key: "task", header: "Task", cell: (task) => (
      <div className="space-y-1">
        <p className="font-medium [overflow-wrap:anywhere]">{task.title}</p>
        {task.parent && <ParentLink parent={task.parent} />}
        <div className="space-y-2 md:hidden">
          <div className="flex flex-wrap items-center gap-1.5">
            <PriorityBadge priority={task.priority} />
            <TaskStatusBadges task={task} />
          </div>
          <div className="space-y-1 text-xs text-muted-foreground">
            {task.due_at && <p>Due <WorkDate value={task.due_at} /></p>}
            <p>{memberName(owners, task.assigned_to_membership_id)}</p>
          </div>
          {rowActions(task)}
        </div>
      </div>
    ) },
    { key: "priority", header: "Priority", className: desktop, cell: (task) => <PriorityBadge priority={task.priority} /> },
    { key: "status", header: "Status", className: desktop, cell: (task) => <TaskStatusBadges task={task} /> },
    { key: "due", header: "Due", className: desktop, cell: (task) => task.due_at ? <WorkDate value={task.due_at} /> : "—" },
    { key: "assignee", header: "Assignee", className: desktop, cell: (task) => memberName(owners, task.assigned_to_membership_id) },
  ];
  if (canUpdate || canDelete) columns.push({ key: "actions", header: "Actions", className: desktop, cell: rowActions });

  return (
    <div className="min-w-0 space-y-4">
      <PageHeader
        title="Tasks"
        breadcrumbs={<Breadcrumbs items={crumbItems} />}
        actions={canCreate && (
          <Button onClick={() => actions.startCreate("task")}><Plus className="h-4 w-4" aria-hidden="true" /> New Task</Button>
        )}
      />
      <FilterToolbar
        label="Task filters"
        actions={<Button type="button" size="sm" variant="outline" onClick={clear} disabled={!filtered}>Clear</Button>}
      >
        <div className="w-full min-w-0 space-y-1 sm:w-56">
          <Label htmlFor="task-search">Search tasks</Label>
          <SearchField id="task-search" maxLength={200} value={filters.q ?? ""} onChange={(event) => filter("q", event.target.value)} />
        </div>
        <FilterField id="task-status" label="Status">
          <Select id="task-status" value={filters.status ?? ""} onChange={(event) => filter("status", event.target.value as TaskStatus)}>
            <option value="">All statuses</option>
            {Object.entries(taskStatuses).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
          </Select>
        </FilterField>
        <FilterField id="task-priority" label="Priority">
          <Select id="task-priority" value={filters.priority ?? ""} onChange={(event) => filter("priority", event.target.value as TaskPriority)}>
            <option value="">All priorities</option>
            {Object.entries(taskPriorities).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
          </Select>
        </FilterField>
        {showOwners && (
          <FilterField id="task-assignee" label="Assignee">
            <Select id="task-assignee" value={filters.assigned_to_membership_id ?? ""} onChange={(event) => filter("assigned_to_membership_id", event.target.value)}>
              <option value="">All assignees</option>
              {owners.map((owner) => <option key={owner.id} value={owner.id}>{owner.display_name}</option>)}
            </Select>
          </FilterField>
        )}
        <label className="inline-flex min-h-[44px] items-center gap-2 text-sm">
          <input type="checkbox" checked={Boolean(filters.overdue)} onChange={(event) => filter("overdue", event.target.checked)} />
          Overdue only
        </label>
        {canFilterUnassigned && (
          <label className="inline-flex min-h-[44px] items-center gap-2 text-sm">
            <input type="checkbox" checked={Boolean(filters.unassigned)} onChange={(event) => filter("unassigned", event.target.checked)} />
            Unassigned only
          </label>
        )}
      </FilterToolbar>
      {showOwners && <WorkError error={ownersQuery.error} retry={() => void ownersQuery.refetch()} />}
      <WorkDialogs actions={actions} owners={owners} canAssign={canAssign} />
      {tasks.isError ? (
        <WorkError error={tasks.error} retry={() => void tasks.refetch()} />
      ) : (
        <div aria-busy={tasks.isPending}>
          <DataTable
            ariaLabel="Tasks"
            columns={columns}
            rows={rows}
            rowKey={(task) => task.id}
            loading={tasks.isPending}
            minWidthClassName="table-fixed md:table-auto"
            emptyState={offset === 0 ? (
              <EmptyState icon={<ListChecks className="h-5 w-5" />} title={filtered ? "No tasks match your filters" : "No tasks yet"} />
            ) : undefined}
            footer={tasks.data && (total > PAGE_SIZE || offset > 0) ? (
              <Pagination total={total} offset={offset} limit={PAGE_SIZE} visibleCount={rows.length} itemLabel="tasks" onOffsetChange={setOffset} />
            ) : undefined}
          />
        </div>
      )}
    </div>
  );
}

export default function TasksPage() {
  const { context } = useAuth();
  const tenantId = context?.active_organization?.id;
  return (
    <CrmRouteGuard permission="crm:tasks:read" title="Tasks">
      {tenantId && <TasksWorkspace key={tenantId} tenantId={tenantId} />}
    </CrmRouteGuard>
  );
}
