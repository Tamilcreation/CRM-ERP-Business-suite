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
import { SUITE_MODULES } from "@/modules/dashboard/module-catalog";
import { fetchBackendReadiness } from "@/services/api-client";

export default function DashboardPage() {
  const healthQuery = useQuery({
    queryKey: ["backend-readiness"],
    queryFn: fetchBackendReadiness,
    retry: false,
  });

  return (
    <div className="space-y-6">
      <PageHeader
        title="Platform Overview"
        description="Modular ERP + CRM workspace foundation aligned with FastAPI, PostgreSQL RLS, Redis, and Celery."
        actions={
          <Button variant="outline" size="sm" asChild>
            <Link href="/login">Auth Preview</Link>
          </Button>
        }
      />

      <Card>
        <CardHeader>
          <div className="flex items-center justify-between">
            <CardTitle>Backend API Readiness</CardTitle>
            {healthQuery.isLoading ? (
              <Badge variant="secondary">Checking...</Badge>
            ) : healthQuery.isSuccess && healthQuery.data.status === "ok" ? (
              <Badge variant="success">Healthy</Badge>
            ) : (
              <Badge variant="warning">Backend Offline / Degraded</Badge>
            )}
          </div>
          <CardDescription>
            Live probe against <code>/api/v1/health/ready</code> (PostgreSQL + Redis).
          </CardDescription>
        </CardHeader>
        <CardContent className="text-sm text-muted-foreground">
          {healthQuery.isSuccess ? (
            <div className="flex flex-wrap gap-3">
              <span>Service: {healthQuery.data.service}</span>
              <span>Version: {healthQuery.data.version}</span>
              <span>Environment: {healthQuery.data.environment}</span>
            </div>
          ) : (
            <span>
              Start the FastAPI backend server to inspect live database and Redis readiness.
            </span>
          )}
        </CardContent>
      </Card>

      <div className="grid gap-4 md:grid-cols-2 lg:grid-cols-3">
        {SUITE_MODULES.map((mod) => (
          <Card key={mod.name}>
            <CardHeader>
              <div className="flex items-center justify-between gap-2">
                <CardTitle>{mod.name}</CardTitle>
                <Badge variant="outline">{mod.phase}</Badge>
              </div>
              <CardDescription>{mod.domain}</CardDescription>
            </CardHeader>
            <CardContent>
              <p className="text-sm text-muted-foreground">{mod.summary}</p>
            </CardContent>
          </Card>
        ))}
      </div>
    </div>
  );
}
