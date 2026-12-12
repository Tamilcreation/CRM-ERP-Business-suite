"use client";

import { useQuery } from "@tanstack/react-query";
import { Activity, Building2, KeyRound, UserCheck } from "lucide-react";
import Link from "next/link";

import { PageHeader } from "@/components/layout/page-header";
import { Badge } from "@/components/ui/badge";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { ErrorState } from "@/components/ui/error-state";
import { Skeleton } from "@/components/ui/skeleton";
import { useAuth } from "@/hooks/use-auth";
import { fetchBackendReadiness } from "@/services/api-client";

export default function DashboardPage() {
  const { context, isLoading: authLoading, isError: authError, error: authErrObj, refetch: refetchAuth } = useAuth();
  const healthQuery = useQuery({
    queryKey: ["backend-readiness"],
    queryFn: fetchBackendReadiness,
    retry: false,
  });

  const summaryGridClass = "grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4";

  return (
    <div className="space-y-6">
      <PageHeader
        breadcrumbs={<Breadcrumbs items={[{ label: "Overview" }]} />}
        title="Platform Overview"
        description="Workspace overview, active organization, and platform readiness."
        actions={
          <Button variant="outline" size="sm" asChild>
            <Link href="/settings/organizations">Manage Organizations</Link>
          </Button>
        }
      />

      {authError ? (
        <ErrorState
          title=""
          message={
            authErrObj instanceof Error ? authErrObj.message : "Unable to load workspace context."
          }
          onRetry={() => void refetchAuth()}
          retryLabel="Retry"
        />
      ) : null}

      {healthQuery.isError ? (
        <ErrorState
          title=""
          message={
            healthQuery.error instanceof Error
              ? healthQuery.error.message
              : "Backend health check unavailable."
          }
          onRetry={() => void healthQuery.refetch()}
          retryLabel="Retry"
        />
      ) : null}

      {authLoading ? (
        <div
          className={summaryGridClass}
          aria-busy="true"
          aria-label="Loading overview metrics"
        >
          <p className="sr-only">Loading workspace overview…</p>
          {[0, 1, 2, 3].map((slot) => (
            <Card key={slot}>
              <CardHeader className="space-y-2">
                <Skeleton className="h-4 w-32" />
                <Skeleton className="h-3.5 w-44" />
              </CardHeader>
              <CardContent className="space-y-2">
                <Skeleton className="h-7 w-24" />
                <Skeleton className="h-3.5 w-36" />
              </CardContent>
            </Card>
          ))}
        </div>
      ) : (
        <div className={summaryGridClass}>
          <Card>
            <CardHeader className="space-y-1.5">
              <div className="flex items-center justify-between gap-2">
                <CardTitle>Authenticated User</CardTitle>
                <UserCheck className="h-4 w-4 shrink-0 text-muted-foreground" aria-hidden="true" />
              </div>
              <CardDescription className="truncate">{context?.user.email ?? "—"}</CardDescription>
            </CardHeader>
            <CardContent className="space-y-2 text-sm text-muted-foreground">
              <p className="truncate font-medium text-foreground">
                {context?.user.profile?.full_name ?? "—"}
              </p>
              <div className="flex items-center justify-between gap-2">
                <span>Account status</span>
                <Badge variant={context?.user.status === "active" ? "success" : "secondary"}>
                  {context?.user.status ?? "unknown"}
                </Badge>
              </div>
            </CardContent>
          </Card>

          <Card>
            <CardHeader className="space-y-1.5">
              <div className="flex items-center justify-between gap-2">
                <CardTitle>Active Organization</CardTitle>
                <Building2 className="h-4 w-4 shrink-0 text-muted-foreground" aria-hidden="true" />
              </div>
              <CardDescription className="truncate">
                {context?.active_organization?.slug ?? "None selected"}
              </CardDescription>
            </CardHeader>
            <CardContent className="space-y-2 text-sm text-muted-foreground">
              <p className="truncate font-medium text-foreground">
                {context?.active_organization?.name ?? "Create or accept an invitation."}
              </p>
              <div className="flex items-center justify-between gap-2">
                <span>Workspace status</span>
                <Badge variant={context?.active_organization ? "teal" : "outline"}>
                  {context?.active_organization?.status ?? "Unselected"}
                </Badge>
              </div>
            </CardContent>
          </Card>

          <Card>
            <CardHeader className="space-y-1.5">
              <div className="flex items-center justify-between gap-2">
                <CardTitle>Effective Permissions</CardTitle>
                <KeyRound className="h-4 w-4 shrink-0 text-muted-foreground" aria-hidden="true" />
              </div>
              <CardDescription>RBAC scope for the active organization</CardDescription>
            </CardHeader>
            <CardContent className="space-y-1.5">
              <p className="type-kpi text-foreground">{context?.permissions.length ?? 0}</p>
              <p className="type-supporting">
                Active permissions granted across {(context?.organizations ?? []).length} membership
                {(context?.organizations ?? []).length === 1 ? "" : "s"}.
              </p>
            </CardContent>
          </Card>

          <Card>
            <CardHeader className="space-y-1.5">
              <div className="flex items-center justify-between gap-2">
                <CardTitle>Backend Readiness</CardTitle>
                <Activity className="h-4 w-4 shrink-0 text-muted-foreground" aria-hidden="true" />
              </div>
              <CardDescription>Live PostgreSQL + Redis readiness</CardDescription>
            </CardHeader>
            <CardContent className="space-y-2 text-sm text-muted-foreground">
              <div className="flex items-center justify-between gap-2">
                <span>Service state</span>
                {healthQuery.isLoading ? (
                  <Badge variant="secondary">Checking...</Badge>
                ) : healthQuery.isSuccess && healthQuery.data.status === "ok" ? (
                  <Badge variant="success">Healthy</Badge>
                ) : (
                  <Badge variant="warning">Degraded</Badge>
                )}
              </div>
              {healthQuery.isLoading ? (
                <Skeleton className="h-4 w-36" />
              ) : (
                <p className="truncate">
                  {healthQuery.isSuccess
                    ? `${healthQuery.data.service} (${healthQuery.data.environment})`
                    : "Backend health check unavailable."}
                </p>
              )}
            </CardContent>
          </Card>
        </div>
      )}
    </div>
  );
}
