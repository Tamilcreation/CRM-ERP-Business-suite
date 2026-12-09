"use client";

import { useQuery } from "@tanstack/react-query";

import { PageHeader } from "@/components/layout/page-header";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { useAuth } from "@/hooks/use-auth";
import { listAuditLogs } from "@/services/platform";

export default function AuditLogsPage() {
  const { context, hasPermission } = useAuth();
  const orgId = context?.active_organization?.id;
  const canReadAudit = hasPermission("audit:log:read");

  const auditQuery = useQuery({
    queryKey: ["audit-logs", orgId],
    queryFn: listAuditLogs,
    enabled: Boolean(orgId && canReadAudit),
  });

  return (
    <div className="space-y-6">
      <PageHeader
        title="Audit Logs"
        description="Append-only security and operational audit trail scoped to the active organization."
      />

      <Card>
        <CardHeader>
          <CardTitle>Recent Events</CardTitle>
        </CardHeader>
        <CardContent className="space-y-2">
          {!canReadAudit ? (
            <p className="text-sm text-muted-foreground">
              You lack the <code>audit:log:read</code> permission for the active organization.
            </p>
          ) : (auditQuery.data?.items ?? []).length === 0 ? (
            <p className="text-sm text-muted-foreground">No audit events recorded yet.</p>
          ) : (
            auditQuery.data?.items.map((log) => (
              <div
                key={log.id}
                className="flex flex-col gap-1 rounded-md border p-3 text-xs sm:flex-row sm:items-center sm:justify-between"
              >
                <div className="space-y-0.5">
                  <div className="flex items-center gap-2">
                    <Badge variant="outline" className="font-mono">
                      {log.action}
                    </Badge>
                    <span className="text-muted-foreground">
                      {log.resource_type} {log.resource_id ?? ""}
                    </span>
                  </div>
                  <p className="text-muted-foreground">
                    Request ID: {log.request_id ?? "—"}
                  </p>
                </div>
                <span className="text-muted-foreground">
                  {new Date(log.created_at).toLocaleString()}
                </span>
              </div>
            ))
          )}
        </CardContent>
      </Card>
    </div>
  );
}
