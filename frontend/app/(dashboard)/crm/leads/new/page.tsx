"use client";

import { CrmRouteGuard } from "@/components/crm/crm-route-guard";
import { LeadForm } from "@/components/crm/lead-form";
import { PageHeader } from "@/components/layout/page-header";

export default function NewLeadPage() {
  return (
    <CrmRouteGuard permission="crm:leads:create" title="New Lead">
      <div className="space-y-6">
        <PageHeader
          title="Create Lead"
          description="Register a new CRM lead with duplicate verification."
        />
        <LeadForm mode="create" />
      </div>
    </CrmRouteGuard>
  );
}
