"use client";

import { CrmRouteGuard } from "@/components/crm/crm-route-guard";
import { PageHeader } from "@/components/layout/page-header";

export default function CrmContactsPage() {
  return (
    <CrmRouteGuard permission="crm:contacts:read" title="CRM Contacts">
      <div className="space-y-6">
        <PageHeader
          title="CRM Contacts"
          description="Customer contact directory scoped to the active organization."
        />
        <div className="crm-surface text-sm text-muted-foreground">
          Contacts workspace ready.
        </div>
      </div>
    </CrmRouteGuard>
  );
}
