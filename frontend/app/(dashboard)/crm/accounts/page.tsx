"use client";

import { CrmRouteGuard } from "@/components/crm/crm-route-guard";
import { PageHeader } from "@/components/layout/page-header";

export default function CrmAccountsPage() {
  return (
    <CrmRouteGuard permission="crm:accounts:read" title="CRM Companies">
      <div className="space-y-6">
        <PageHeader
          title="CRM Companies"
          description="Customer and prospect organizations in the active tenant."
        />
        <div className="crm-surface text-sm text-muted-foreground">
          Companies workspace ready.
        </div>
      </div>
    </CrmRouteGuard>
  );
}
