"use client";

import { CrmRouteGuard } from "@/components/crm/crm-route-guard";
import { PageHeader } from "@/components/layout/page-header";

export default function CrmLeadsPage() {
  return (
    <CrmRouteGuard permission="crm:leads:read" title="CRM Leads">
      <div className="space-y-6">
        <PageHeader
          title="CRM Leads"
          description="Inbound and outbound prospect pipeline for the active organization."
        />
        <div className="crm-surface text-sm text-muted-foreground">
          Leads workspace ready.
        </div>
      </div>
    </CrmRouteGuard>
  );
}
