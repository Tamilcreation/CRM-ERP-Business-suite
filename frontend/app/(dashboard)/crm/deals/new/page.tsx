"use client";

import Link from "next/link";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { CheckCircle2 } from "lucide-react";
import { useRouter } from "next/navigation";
import { useRef } from "react";
import { CrmRouteGuard } from "@/components/crm/crm-route-guard";
import {
  DealEntityFields,
  DealValueFields,
  PipelineFields,
  readDealFields,
} from "@/components/crm/deal-fields";
import { DealFeedback } from "@/components/crm/deal-feedback";
import { PageHeader } from "@/components/layout/page-header";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardFooter, CardHeader, CardTitle } from "@/components/ui/card";
import { useAuth } from "@/hooks/use-auth";
import { crmQueryKeys, useActiveTenantId } from "@/hooks/use-crm";
import { usePipelines } from "@/hooks/use-deals";
import { createDeal, type DealInput } from "@/services/deals";

export default function NewDealPage() {
  const tenant = useActiveTenantId();
  return (
    <CrmRouteGuard permission="crm:deals:create" title="New deal">
      <NewDeal key={tenant} />
    </CrmRouteGuard>
  );
}

function NewDeal() {
  const router = useRouter();
  const cache = useQueryClient();
  const tenant = useActiveTenantId();
  const { hasPermission } = useAuth();
  const canReadDeals = hasPermission("crm:deals:read") || hasPermission("crm:deals:read_all");
  const pipelines = usePipelines(true);
  const intent = useRef<{ signature: string; key: string } | null>(null);

  const create = useMutation({
    mutationFn: (body: DealInput) => {
      const signature = JSON.stringify(body);
      if (signature !== intent.current?.signature) {
        intent.current = { signature, key: crypto.randomUUID() };
      }
      return createDeal(body, intent.current.key);
    },
    onSuccess: async (deal) => {
      await cache.invalidateQueries({ queryKey: crmQueryKeys.tenantRoot(tenant) });
      if (canReadDeals) router.push(`/crm/deals/${deal.id}`);
    },
  });

  return (
    <div className="space-y-6">
      <PageHeader
        breadcrumbs={
          <Breadcrumbs
            items={[
              { label: "CRM", href: "/crm/leads" },
              { label: "Deals", href: "/crm/deals" },
              { label: "New deal" },
            ]}
          />
        }
        title="New deal"
        description="Create an opportunity and place it in an open pipeline stage."
        actions={
          canReadDeals ? (
            <Button asChild variant="outline">
              <Link href="/crm/deals">Back to Deals</Link>
            </Button>
          ) : undefined
        }
      />

      <DealFeedback error={create.error ?? pipelines.error} />

      {create.isSuccess && !canReadDeals ? (
        <Card className="max-w-lg">
          <CardHeader>
            <div className="flex items-center gap-2 text-success-subtle-foreground">
              <CheckCircle2 className="h-5 w-5" aria-hidden="true" />
              <CardTitle>Deal created</CardTitle>
            </div>
            <CardDescription role="status">Deal created.</CardDescription>
          </CardHeader>
          <CardFooter>
            <Button
              onClick={() => {
                intent.current = null;
                create.reset();
              }}
            >
              Create another deal
            </Button>
          </CardFooter>
        </Card>
      ) : (
        <form
          onSubmit={(event) => {
            event.preventDefault();
            if (create.isPending) return;
            const data = new FormData(event.currentTarget);
            create.mutate({
              ...readDealFields(data),
              pipeline_id: String(data.get("pipeline_id")),
              stage_id: String(data.get("stage_id")),
            });
          }}
        >
          <fieldset className="space-y-6" disabled={create.isPending}>
            <Card>
              <CardHeader>
                <CardTitle>Pipeline & stage</CardTitle>
                <CardDescription>Select where this opportunity begins.</CardDescription>
              </CardHeader>
              <CardContent>
                <PipelineFields pipelines={pipelines.data ?? []} />
              </CardContent>
            </Card>

            <Card>
              <CardHeader>
                <CardTitle>Opportunity details</CardTitle>
                <CardDescription>Value, currency, and expected close target.</CardDescription>
              </CardHeader>
              <CardContent>
                <DealValueFields />
              </CardContent>
            </Card>

            <Card>
              <CardHeader>
                <CardTitle>Relationships & owner</CardTitle>
                <CardDescription>Optional company, primary contact, and owner assignment.</CardDescription>
              </CardHeader>
              <CardContent>
                <DealEntityFields
                  canAssign={hasPermission("crm:deals:assign")}
                  canReadAccounts={hasPermission("crm:accounts:read")}
                  canReadContacts={hasPermission("crm:contacts:read")}
                />
              </CardContent>
              <CardFooter className="justify-end">
                {canReadDeals ? (
                  <Button asChild variant="outline">
                    <Link href="/crm/deals">Cancel</Link>
                  </Button>
                ) : null}
                <Button type="submit" disabled={!pipelines.data?.length || create.isPending}>
                  Create deal
                </Button>
              </CardFooter>
            </Card>
          </fieldset>
        </form>
      )}
    </div>
  );
}
