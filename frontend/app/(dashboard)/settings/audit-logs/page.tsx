"use client";

import { useQuery } from "@tanstack/react-query";
import { Lock, ScrollText } from "lucide-react";
import { useMemo, useState, type FormEvent } from "react";

import { PageHeader } from "@/components/layout/page-header";
import { Badge } from "@/components/ui/badge";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { Button } from "@/components/ui/button";
import { DataTable, type DataTableColumn } from "@/components/ui/data-table";
import { EmptyState } from "@/components/ui/empty-state";
import { ErrorState } from "@/components/ui/error-state";
import { FilterToolbar } from "@/components/ui/filter-toolbar";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Modal } from "@/components/ui/modal";
import { Pagination } from "@/components/ui/pagination";
import { useAuth } from "@/hooks/use-auth";
import { ApiClientError } from "@/services/api-client";
import { listAuditLogs } from "@/services/platform";
import type { AuditLogItem } from "@/types/api";

const PAGE_SIZE = 25;

interface AuditFilterState {
  action: string;
  resource_type: string;
  actor_user_id: string;
}

const EMPTY_FILTERS: AuditFilterState = {
  action: "",
  resource_type: "",
  actor_user_id: "",
};

function getErrorMessage(error: unknown, fallback: string): string {
  return error instanceof ApiClientError ? error.message : fallback;
}

export default function AuditLogsPage() {
  const { context, hasPermission } = useAuth();
  const orgId = context?.active_organization?.id;
  const canReadAudit = hasPermission("audit:log:read");

  const [draftFilters, setDraftFilters] = useState<AuditFilterState>(EMPTY_FILTERS);
  const [appliedFilters, setAppliedFilters] = useState<AuditFilterState>(EMPTY_FILTERS);
  const [offset, setOffset] = useState(0);
  const [selectedLog, setSelectedLog] = useState<AuditLogItem | null>(null);

  const hasActiveFilters = Boolean(
    appliedFilters.action || appliedFilters.resource_type || appliedFilters.actor_user_id
  );

  const auditQuery = useQuery({
    queryKey: [
      "audit-logs",
      orgId,
      {
        limit: PAGE_SIZE,
        offset,
        action: appliedFilters.action,
        resource_type: appliedFilters.resource_type,
        actor_user_id: appliedFilters.actor_user_id,
      },
    ],
    queryFn: () =>
      listAuditLogs({
        limit: PAGE_SIZE,
        offset,
        action: appliedFilters.action || undefined,
        resource_type: appliedFilters.resource_type || undefined,
        actor_user_id: appliedFilters.actor_user_id || undefined,
      }),
    enabled: Boolean(orgId && canReadAudit),
  });

  function handleApplyFilters(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setOffset(0);
    setAppliedFilters({
      action: draftFilters.action.trim(),
      resource_type: draftFilters.resource_type.trim(),
      actor_user_id: draftFilters.actor_user_id.trim(),
    });
  }

  function handleResetFilters() {
    setDraftFilters(EMPTY_FILTERS);
    setAppliedFilters(EMPTY_FILTERS);
    setOffset(0);
  }

  const columns = useMemo<readonly DataTableColumn<AuditLogItem>[]>(
    () => [
      {
        key: "created_at",
        header: "Timestamp",
        cell: (log) => (
          <span className="whitespace-nowrap text-xs tabular-nums text-foreground">
            {new Date(log.created_at).toLocaleString()}
          </span>
        ),
      },
      {
        key: "actor",
        header: "Actor",
        cell: (log) => (
          <span className="font-mono text-xs text-muted-foreground">
            {log.actor_user_id ?? "System"}
          </span>
        ),
      },
      {
        key: "action",
        header: "Action",
        cell: (log) => (
          <Badge variant="outline" className="font-mono text-[11px]">
            {log.action}
          </Badge>
        ),
      },
      {
        key: "entity",
        header: "Entity",
        cell: (log) => (
          <div className="min-w-0">
            <span className="text-xs font-medium text-foreground">{log.resource_type}</span>
            {log.resource_id ? (
              <p className="truncate font-mono text-[11px] text-muted-foreground">
                {log.resource_id}
              </p>
            ) : null}
          </div>
        ),
      },
      {
        key: "details",
        header: "Details",
        align: "right",
        cell: (log) => (
          <Button
            type="button"
            size="sm"
            variant="outline"
            onClick={() => setSelectedLog(log)}
          >
            Details
          </Button>
        ),
      },
    ],
    []
  );

  const rows = auditQuery.data?.items ?? [];
  const total = auditQuery.data?.meta.total ?? 0;

  return (
    <div className="space-y-6">
      <PageHeader
        breadcrumbs={
          <Breadcrumbs
            items={[
              { label: "Overview", href: "/dashboard" },
              { label: "Audit Logs" },
            ]}
          />
        }
        title="Audit Logs"
        description="Append-only security and operational audit trail scoped to the active organization."
      />

      {!canReadAudit ? (
        <EmptyState
          title="You do not have access to Audit Logs"
          description="You lack the audit:log:read permission for the active organization."
          icon={<Lock className="h-5 w-5" />}
        />
      ) : (
        <>
          <form onSubmit={handleApplyFilters}>
            <FilterToolbar
              label="Audit log filters"
              actions={
                <>
                  {hasActiveFilters ||
                  draftFilters.action ||
                  draftFilters.resource_type ||
                  draftFilters.actor_user_id ? (
                    <Button type="button" variant="outline" onClick={handleResetFilters}>
                      Clear
                    </Button>
                  ) : null}
                  <Button type="submit">Apply Filters</Button>
                </>
              }
            >
              <div className="min-w-[12rem] flex-1 space-y-1">
                <Label htmlFor="auditActionFilter">Action</Label>
                <Input
                  id="auditActionFilter"
                  value={draftFilters.action}
                  onChange={(e) =>
                    setDraftFilters((prev) => ({ ...prev, action: e.target.value }))
                  }
                  placeholder="e.g. users.invitation.created"
                />
              </div>
              <div className="min-w-[12rem] flex-1 space-y-1">
                <Label htmlFor="auditResourceFilter">Resource Type</Label>
                <Input
                  id="auditResourceFilter"
                  value={draftFilters.resource_type}
                  onChange={(e) =>
                    setDraftFilters((prev) => ({ ...prev, resource_type: e.target.value }))
                  }
                  placeholder="e.g. organization_invitation"
                />
              </div>
              <div className="min-w-[12rem] flex-1 space-y-1">
                <Label htmlFor="auditActorFilter">Actor User ID</Label>
                <Input
                  id="auditActorFilter"
                  value={draftFilters.actor_user_id}
                  onChange={(e) =>
                    setDraftFilters((prev) => ({ ...prev, actor_user_id: e.target.value }))
                  }
                  placeholder="UUID (optional)"
                />
              </div>
            </FilterToolbar>
          </form>

          {auditQuery.isError ? (
            <ErrorState
              title="Unable to load audit logs"
              message={getErrorMessage(auditQuery.error, "Unable to load audit logs.")}
              onRetry={() => void auditQuery.refetch()}
            />
          ) : (
            <DataTable
              ariaLabel="Audit logs table"
              columns={columns}
              rows={rows}
              rowKey={(log) => log.id}
              loading={auditQuery.isLoading}
              emptyState={
                <EmptyState
                  title="No audit events recorded"
                  description={
                    hasActiveFilters
                      ? "No audit events match the current filter criteria."
                      : "No audit events have been recorded yet for this organization."
                  }
                  icon={<ScrollText className="h-5 w-5" />}
                  action={
                    hasActiveFilters ? (
                      <Button type="button" variant="outline" onClick={handleResetFilters}>
                        Clear Filters
                      </Button>
                    ) : undefined
                  }
                />
              }
              footer={
                !auditQuery.isLoading && total > 0 ? (
                  <Pagination
                    total={total}
                    offset={offset}
                    limit={PAGE_SIZE}
                    visibleCount={rows.length}
                    itemLabel="events"
                    onOffsetChange={setOffset}
                  />
                ) : undefined
              }
            />
          )}
        </>
      )}

      <Modal
        open={Boolean(selectedLog)}
        onClose={() => setSelectedLog(null)}
        title="Audit Event Details"
        description={selectedLog ? selectedLog.action : undefined}
        className="max-w-2xl"
        footer={
          <Button type="button" variant="outline" onClick={() => setSelectedLog(null)}>
            Close
          </Button>
        }
      >
        {selectedLog ? (
          <div className="space-y-4">
            <dl className="grid gap-3 text-xs sm:grid-cols-2">
              <div className="space-y-0.5">
                <dt className="font-medium text-muted-foreground">Event ID</dt>
                <dd className="break-all font-mono text-foreground">{selectedLog.id}</dd>
              </div>
              <div className="space-y-0.5">
                <dt className="font-medium text-muted-foreground">Timestamp</dt>
                <dd className="tabular-nums text-foreground">
                  {new Date(selectedLog.created_at).toLocaleString()}
                </dd>
              </div>
              <div className="space-y-0.5">
                <dt className="font-medium text-muted-foreground">Resource Type</dt>
                <dd className="font-mono text-foreground">{selectedLog.resource_type}</dd>
              </div>
              <div className="space-y-0.5">
                <dt className="font-medium text-muted-foreground">Resource ID</dt>
                <dd className="break-all font-mono text-foreground">
                  {selectedLog.resource_id ?? "—"}
                </dd>
              </div>
              <div className="space-y-0.5">
                <dt className="font-medium text-muted-foreground">Actor User ID</dt>
                <dd className="break-all font-mono text-foreground">
                  {selectedLog.actor_user_id ?? "—"}
                </dd>
              </div>
              <div className="space-y-0.5">
                <dt className="font-medium text-muted-foreground">Actor Membership ID</dt>
                <dd className="break-all font-mono text-foreground">
                  {selectedLog.actor_membership_id ?? "—"}
                </dd>
              </div>
              <div className="space-y-0.5">
                <dt className="font-medium text-muted-foreground">Tenant ID</dt>
                <dd className="break-all font-mono text-foreground">{selectedLog.tenant_id}</dd>
              </div>
              <div className="space-y-0.5">
                <dt className="font-medium text-muted-foreground">Request ID</dt>
                <dd className="break-all font-mono text-foreground">
                  {selectedLog.request_id ?? "—"}
                </dd>
              </div>
              <div className="space-y-0.5">
                <dt className="font-medium text-muted-foreground">IP Address</dt>
                <dd className="font-mono text-foreground">{selectedLog.ip_address ?? "—"}</dd>
              </div>
              <div className="space-y-0.5">
                <dt className="font-medium text-muted-foreground">User Agent</dt>
                <dd className="break-all text-foreground">{selectedLog.user_agent ?? "—"}</dd>
              </div>
            </dl>
            <div className="space-y-1.5">
              <p className="text-xs font-medium text-muted-foreground">Metadata</p>
              <pre className="max-h-56 overflow-auto rounded-md border border-border bg-surface-subtle p-3 font-mono text-xs text-foreground">
                {JSON.stringify(selectedLog.metadata_json, null, 2)}
              </pre>
            </div>
          </div>
        ) : null}
      </Modal>
    </div>
  );
}
