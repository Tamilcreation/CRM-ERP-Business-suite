"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import { useRef } from "react";
import { CrmRouteGuard } from "@/components/crm/crm-route-guard";
import { DealEntityFields, DealValueFields, PipelineFields, readDealFields } from "@/components/crm/deal-fields";
import { DealFeedback } from "@/components/crm/deal-feedback";
import { PageHeader } from "@/components/layout/page-header";
import { Button } from "@/components/ui/button";
import { useAuth } from "@/hooks/use-auth";
import { crmQueryKeys, useActiveTenantId } from "@/hooks/use-crm";
import { usePipelines } from "@/hooks/use-deals";
import { createDeal, type DealInput } from "@/services/deals";

export default function NewDealPage() {
  const tenant = useActiveTenantId();
  return <CrmRouteGuard permission="crm:deals:create" title="New deal"><NewDeal key={tenant} /></CrmRouteGuard>;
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
      if (signature !== intent.current?.signature) intent.current = { signature, key: crypto.randomUUID() };
      return createDeal(body, intent.current.key);
    },
    onSuccess: async (deal) => {
      await cache.invalidateQueries({ queryKey: crmQueryKeys.tenantRoot(tenant) });
      if (canReadDeals) router.push(`/crm/deals/${deal.id}`);
    },
  });
  return <div className="space-y-4">
    <PageHeader title="New deal" />
    <DealFeedback error={create.error ?? pipelines.error} />
    {create.isSuccess && !canReadDeals ? (
      <section className="crm-surface space-y-3">
        <p role="status">Deal created.</p>
        <Button onClick={() => { intent.current = null; create.reset(); }}>Create another deal</Button>
      </section>
    ) : <form className="crm-surface space-y-4" onSubmit={(event) => {
      event.preventDefault();
      if (create.isPending) return;
      const data = new FormData(event.currentTarget);
      create.mutate({
        ...readDealFields(data),
        pipeline_id: String(data.get("pipeline_id")),
        stage_id: String(data.get("stage_id")),
      });
    }}>
      <fieldset className="space-y-4" disabled={create.isPending}>
        <PipelineFields pipelines={pipelines.data ?? []} />
        <DealValueFields />
        <DealEntityFields canAssign={hasPermission("crm:deals:assign")} canReadAccounts={hasPermission("crm:accounts:read")}
          canReadContacts={hasPermission("crm:contacts:read")} />
        <Button disabled={!pipelines.data?.length}>Create deal</Button>
      </fieldset>
    </form>}
  </div>;
}

