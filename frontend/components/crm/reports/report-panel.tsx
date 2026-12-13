"use client";

import type { UseQueryResult } from "@tanstack/react-query";
import { useQueryClient } from "@tanstack/react-query";
import { Download, RefreshCw } from "lucide-react";
import { useEffect, useRef, useState, type ReactNode } from "react";

import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import { ErrorState } from "@/components/ui/error-state";
import { Skeleton } from "@/components/ui/skeleton";
import { AUTH_QUERY_KEY, SWITCH_ORGANIZATION_KEY } from "@/hooks/use-auth";
import type { ReportScope } from "@/hooks/use-crm-reports";
import { reportAccess } from "@/lib/crm-reports";
import { exportCrmReport } from "@/services/crm-reports";
import type { AuthContextResponse } from "@/types/api";
import type { ReportExportFilters, ReportKind, Reports } from "@/types/crm-reports";

const utcTime = new Intl.DateTimeFormat("en", {
  dateStyle: "medium",
  timeStyle: "medium",
  timeZone: "UTC",
});

function CsvButton<K extends ReportKind>({ scope, kind, filters, title }: {
  scope: ReportScope;
  kind: K;
  filters: ReportExportFilters[K];
  title: string;
}) {
  const client = useQueryClient();
  const request = useRef<AbortController | null>(null);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<Error | null>(null);
  useEffect(() => () => request.current?.abort(), []);

  function canDownload() {
    const auth = client.getQueryData<AuthContextResponse>(AUTH_QUERY_KEY) ?? null;
    const access = reportAccess(auth);
    return (
      auth?.session_id === scope.sessionId &&
      auth.active_organization?.id === scope.organizationId &&
      auth.active_organization.membership_id === scope.membershipId &&
      access.allowed && access.canExport &&
      !client.isMutating({ mutationKey: SWITCH_ORGANIZATION_KEY, exact: true })
    );
  }

  async function download() {
    if (request.current || !canDownload()) return;
    const controller = new AbortController();
    request.current = controller;
    setPending(true);
    setError(null);
    try {
      const csv = await exportCrmReport(kind, filters, controller.signal);
      if (controller.signal.aborted || !canDownload()) return;
      const url = URL.createObjectURL(new Blob([csv], { type: "text/csv;charset=utf-8" }));
      const link = document.createElement("a");
      link.href = url;
      link.download = `crm-${kind}.csv`;
      link.click();
      setTimeout(() => URL.revokeObjectURL(url), 0);
    } catch (failure) {
      if (!controller.signal.aborted && canDownload() && failure instanceof Error) {
        setError(failure);
      }
    } finally {
      request.current = null;
      if (!controller.signal.aborted) setPending(false);
    }
  }

  return (
    <>
      <Button type="button" variant="outline" size="sm" aria-label={`Export CSV: ${title}`} disabled={pending} onClick={() => void download()}>
        <Download className="h-4 w-4" aria-hidden="true" />
        {pending ? "Exporting…" : "Export CSV"}
      </Button>
      {error ? <ErrorState title="" message={error.message} className="w-full break-words" /> : null}
    </>
  );
}

export function ReportPanel<K extends ReportKind>({
  scope, kind, title, query, csvFilters, controls, unavailable, children,
}: {
  scope: ReportScope;
  kind: K;
  title: string;
  query: UseQueryResult<Reports[K]>;
  csvFilters?: ReportExportFilters[K];
  controls?: ReactNode;
  unavailable?: ReactNode;
  children: (report: Reports[K]) => ReactNode;
}) {
  const heading = `report-${kind}`;
  const data = query.data;
  const cutoff = data ? Math.min(Date.parse(data.as_of), Date.parse(data.end_date_exclusive)) : null;
  return (
    <section className="min-w-0" aria-labelledby={heading}>
      <Card>
        <CardHeader className="gap-3 space-y-0">
          <h2 id={heading} className="type-section-heading">{title}</h2>
          <div className="flex min-w-0 flex-wrap items-end gap-2">
            {controls}
            {!unavailable ? (
              <Button type="button" variant="ghost" size="sm" aria-label={`Refresh ${title}`} disabled={query.isFetching} onClick={() => void query.refetch()}>
                <RefreshCw className="h-4 w-4" aria-hidden="true" />
                Refresh
              </Button>
            ) : null}
            {csvFilters && !unavailable ? (
              <CsvButton key={JSON.stringify(csvFilters)} scope={scope} kind={kind} filters={csvFilters} title={title} />
            ) : null}
          </div>
        </CardHeader>
        <CardContent className="min-w-0 space-y-4">
          {unavailable || (
            query.isError ? (
              <ErrorState title="" message={query.error.message} onRetry={() => void query.refetch()} />
            ) : data ? (
              <>
                <p className="type-supporting">
                  Range cutoff {utcTime.format(cutoff!)} UTC
                  {cutoff !== Date.parse(data.as_of) ? ` · As of ${utcTime.format(new Date(data.as_of))} UTC` : null}
                </p>
                {children(data)}
              </>
            ) : <ReportSkeleton title={title} />
          )}
        </CardContent>
      </Card>
    </section>
  );
}

export function ReportSkeleton({ title }: { title: string }) {
  return (
    <div className="grid grid-cols-2 gap-3 sm:grid-cols-3" role="status" aria-label={`Loading ${title}`}>
      <Skeleton className="h-12" />
      <Skeleton className="h-12" />
      <Skeleton className="col-span-2 h-12 sm:col-span-1" />
    </div>
  );
}
