"use client";

import Link from "next/link";
import { useParams } from "next/navigation";

import { CrmRouteGuard } from "@/components/crm/crm-route-guard";
import { LeadForm } from "@/components/crm/lead-form";
import { PageHeader } from "@/components/layout/page-header";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import { ErrorState } from "@/components/ui/error-state";
import { Skeleton } from "@/components/ui/skeleton";
import { useLead } from "@/hooks/use-crm";
import { parseCrmApiError } from "@/services/crm";

export default function EditLeadPage() {
  return (
    <CrmRouteGuard permission="crm:leads:update" title="Edit Lead">
      <CrmRouteGuard permission="crm:leads:read" title="Edit Lead">
        <EditLead />
      </CrmRouteGuard>
    </CrmRouteGuard>
  );
}

function EditLead() {
  const params = useParams<{ id: string }>();
  const leadId = typeof params?.id === "string" ? params.id : "";
  const leadQuery = useLead(leadId, Boolean(leadId));

  const leadName = leadQuery.data
    ? `${leadQuery.data.first_name} ${leadQuery.data.last_name}`
    : "Lead";

  return (
    <div className="space-y-6">
      <PageHeader
        breadcrumbs={
          <Breadcrumbs
            items={[
              { label: "CRM", href: "/crm/deals" },
              { label: "Leads", href: "/crm/leads" },
              { label: leadName, href: leadId ? `/crm/leads/${leadId}` : "/crm/leads" },
              { label: "Edit Lead" },
            ]}
          />
        }
        title="Edit Lead"
        description="Update prospect details, status, or owner assignment."
        actions={
          <Button asChild variant="outline" size="sm">
            <Link href={leadId ? `/crm/leads/${leadId}` : "/crm/leads"}>Back to Lead</Link>
          </Button>
        }
      />
      {leadQuery.isLoading ? (
        <Card aria-busy="true" aria-label="Loading lead details">
          <p className="sr-only">Loading lead details...</p>
          <CardHeader>
            <Skeleton className="h-5 w-44" />
          </CardHeader>
          <CardContent className="grid gap-4 md:grid-cols-2">
            <Skeleton className="h-9 w-full" />
            <Skeleton className="h-9 w-full" />
            <Skeleton className="h-9 w-full" />
            <Skeleton className="h-9 w-full" />
          </CardContent>
        </Card>
      ) : leadQuery.isError || !leadQuery.data ? (
        <ErrorState
          title=""
          message={parseCrmApiError(leadQuery.error, "Lead not found.").summary}
          onRetry={() => void leadQuery.refetch()}
          retryLabel="Retry"
        />
      ) : (
        <LeadForm mode="edit" initialLead={leadQuery.data} />
      )}
    </div>
  );
}
