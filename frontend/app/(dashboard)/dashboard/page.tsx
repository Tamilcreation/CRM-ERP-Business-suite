"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";

import { PageHeader } from "@/components/layout/page-header";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { useAuth } from "@/hooks/use-auth";
import { fetchBackendReadiness } from "@/services/api-client";

export default function DashboardPage() {
  const { context } = useAuth();
  const healthQuery = useQuery({
    queryKey: ["backend-readiness"],
    queryFn: fetchBackendReadiness,
    retry: false,
  });

  return (
    <div className="space-y-6">
      <PageHeader
        title="Platform Overview"
        description="Workspace overview, active organization, and platform readiness."
        actions={
          <Button variant="outline" size="sm" asChild>
            <Link href="/settings/organizations">Manage Organizations</Link>
          </Button>
        }
      />

      <div className="grid gap-4 md:grid-cols-3">
        <Card>
          <CardHeader>
            <CardTitle>Authenticated User</CardTitle>
            <CardDescription>{context?.user.email}</CardDescription>
          </CardHeader>
          <CardContent className="text-sm text-muted-foreground">
            <p>Name: {context?.user.profile?.full_name ?? "—"}</p>
            <p>Status: {context?.user.status}</p>
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Active Organization</CardTitle>
            <CardDescription>
              {context?.active_organization?.slug ?? "None selected"}
            </CardDescription>
          </CardHeader>
          <CardContent className="text-sm text-muted-foreground">
            <p>{context?.active_organization?.name ?? "Create or accept an invitation."}</p>
            <p>Effective Permissions: {context?.permissions.length ?? 0}</p>
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <div className="flex items-center justify-between">
              <CardTitle>Backend Readiness</CardTitle>
              {healthQuery.isLoading ? (
                <Badge variant="secondary">Checking...</Badge>
              ) : healthQuery.isSuccess && healthQuery.data.status === "ok" ? (
                <Badge variant="success">Healthy</Badge>
              ) : (
                <Badge variant="warning">Degraded</Badge>
              )}
            </div>
            <CardDescription>Live PostgreSQL + Redis readiness</CardDescription>
          </CardHeader>
          <CardContent className="text-sm text-muted-foreground">
            {healthQuery.isSuccess
              ? `${healthQuery.data.service} (${healthQuery.data.environment})`
              : "Backend health check unavailable."}
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
