"use client";

import { useParams } from "next/navigation";

import { CrmRouteGuard } from "@/components/crm/crm-route-guard";
import { LeadForm } from "@/components/crm/lead-form";
import { PageHeader } from "@/components/layout/page-header";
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

  return (
    <div className="space-y-6">
      <PageHeader
        title="Edit Lead"
        description="Update prospect details, status, or owner assignment."
      />
      {leadQuery.isLoading ? (
        <div className="crm-surface text-sm text-muted-foreground" aria-busy="true">
          Loading lead details...
        </div>
      ) : leadQuery.isError || !leadQuery.data ? (
        <div className="crm-alert-danger text-sm" role="alert">
          {parseCrmApiError(leadQuery.error, "Lead not found.").summary}
        </div>
      ) : (
        <LeadForm mode="edit" initialLead={leadQuery.data} />
      )}
    </div>
  );
}
