"use client";

import Link from "next/link";
import { CrmRouteGuard } from "@/components/crm/crm-route-guard";
import { LeadForm } from "@/components/crm/lead-form";
import { PageHeader } from "@/components/layout/page-header";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { Button } from "@/components/ui/button";
import { useAuth } from "@/hooks/use-auth";

export default function NewLeadPage() {
  const { hasPermission } = useAuth();
  const canReadLeads = hasPermission("crm:leads:read");

  return (
    <CrmRouteGuard permission="crm:leads:create" title="New Lead">
      <div className="space-y-6">
        <PageHeader
          breadcrumbs={
            <Breadcrumbs
              items={[
                { label: "CRM", href: "/crm/deals" },
                { label: "Leads", href: "/crm/leads" },
                { label: "Create Lead" },
              ]}
            />
          }
          title="Create Lead"
          description="Register a new CRM lead with duplicate verification."
          actions={
            canReadLeads ? (
              <Button asChild variant="outline" size="sm">
                <Link href="/crm/leads">Back to Leads</Link>
              </Button>
            ) : undefined
          }
        />
        <LeadForm mode="create" />
      </div>
    </CrmRouteGuard>
  );
}
