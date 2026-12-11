"use client";

import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { CrmRouteGuard } from "@/components/crm/crm-route-guard";
import { DealClose } from "@/components/crm/deal-close";
import { DealEntityFields, DealValueFields, PipelineFields, readDealFields } from "@/components/crm/deal-fields";
import { DealFeedback } from "@/components/crm/deal-feedback";
import { PageHeader } from "@/components/layout/page-header";
import { Button } from "@/components/ui/button";
import { useAuth } from "@/hooks/use-auth";
import { useActiveTenantId, useCrmTags, useEntityTags } from "@/hooks/use-crm";
import { useCrmWrite, usePipelines } from "@/hooks/use-deals";
import { apiRequest } from "@/services/api-client";
import type { Deal } from "@/services/deals";

export default function DealPage() {
  const { id } = useParams<{ id: string }>();
  const tenant = useActiveTenantId();
  return <CrmRouteGuard permission="crm:deals:read" alternativePermission="crm:deals:read_all" title="Deal">
    <DealDetail key={`${tenant}:${id}`} id={id} />
  </CrmRouteGuard>;
}

function DealDetail({ id }: { id: string }) {
  const tenant = useActiveTenantId();
  const { hasPermission } = useAuth();
  const router = useRouter();
  const path = `/deals/${id}`;
  const query = useQuery({
    queryKey: ["crm", tenant, "deals", id],
    queryFn: ({ signal }) => apiRequest<Deal>(`/crm${path}`, { signal }),
    enabled: !!tenant,
  });
  const pipelines = usePipelines();
  const attached = useEntityTags("deal", id);
  const canEdit = hasPermission("crm:deals:update");
  const canAttachTag = canEdit && hasPermission("crm:tags:manage");
  const tags = useCrmTags(canAttachTag);
  const write = useCrmWrite();
  const [closing, setClosing] = useState<"won" | "lost" | null>(null);
  const [tag, setTag] = useState("");
  const deal = query.isError ? undefined : query.data;
  const pipeline = pipelines.data?.find((p) => p.id === deal?.pipeline_id);
  const stage = pipeline?.stages.find((s) => s.id === deal?.stage_id);
  const openStages = pipeline?.stages.filter((s) => !s.is_closed) ?? [];
  const canReadAccounts = hasPermission("crm:accounts:read") || hasPermission("crm:accounts:read_all");
  const canReadContacts = hasPermission("crm:contacts:read") || hasPermission("crm:contacts:read_all");
  const reload = () => { write.reset(); void query.refetch(); void pipelines.refetch(); };
  return <div className="space-y-4">
    <PageHeader title={deal?.title ?? "Deal"} description={stage?.name} />
    <DealFeedback error={write.error ?? query.error ?? pipelines.error ?? attached.error ?? tags.error} reload={reload} />
    {query.isLoading && <p>Loading deal…</p>}
    {deal && <>
      <section className="crm-surface space-y-3">
        <p>{deal.currency} {deal.amount}</p>
        {deal.expected_close_date && <p>Expected close {deal.expected_close_date}</p>}
        {deal.win_loss_reason && <p>{deal.win_loss_reason}</p>}
        <div className="flex gap-3">
          {deal.account_id && canReadAccounts && <Link className="underline" href={`/crm/accounts/${deal.account_id}`}>View company</Link>}
          {deal.primary_contact_id && canReadContacts && <Link className="underline" href={`/crm/contacts/${deal.primary_contact_id}`}>View contact</Link>}
        </div>
        {!deal.closed_at && hasPermission("crm:deals:close") && <div className="flex gap-2">
          {pipeline?.stages.some((s) => s.is_closed && s.is_won) && <Button disabled={write.isPending} onClick={() => setClosing("won")}>Close Won</Button>}
          {pipeline?.stages.some((s) => s.is_closed && !s.is_won) && <Button disabled={write.isPending} onClick={() => setClosing("lost")}>Close Lost</Button>}
        </div>}
        {!deal.closed_at && hasPermission("crm:deals:move_stage") && openStages.length > 1 && <form onSubmit={(event) => {
          event.preventDefault();
          const data = new FormData(event.currentTarget);
          write.mutate({ path: `${path}/move-stage`, method: "POST", body: { target_stage_id: data.get("stage"), expected_version: deal.version } });
        }}>
          <label>Move to stage <select className="crm-select" name="stage" required>
            <option value="">Choose a stage</option>
            {openStages.filter((s) => s.id !== deal.stage_id).map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
          </select></label>{" "}
          <Button disabled={write.isPending}>Move</Button>
        </form>}
        {deal.closed_at && hasPermission("crm:deals:reopen") && <form onSubmit={(event) => {
          event.preventDefault();
          const data = new FormData(event.currentTarget);
          write.mutate({ path: `${path}/reopen`, method: "POST", body: { target_stage_id: data.get("stage"), expected_version: deal.version } });
        }}>
          <label>Open stage <select className="crm-select" name="stage" required>
            <option value="">Choose a stage</option>
            {openStages.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
          </select></label>{" "}
          <Button disabled={write.isPending}>Reopen</Button>
        </form>}
      </section>
      {!deal.closed_at && canEdit && <form className="crm-surface space-y-3" key={deal.version} onSubmit={(event) => {
        event.preventDefault();
        const data = new FormData(event.currentTarget);
        const body: Partial<Deal> = readDealFields(data);
        if (!canReadAccounts) delete body.account_id;
        if (!canReadContacts && (!canReadAccounts || body.account_id === deal.account_id)) delete body.primary_contact_id;
        write.mutate({ path, method: "PATCH", body: { ...body, expected_version: deal.version } });
      }}>
        <h2 className="font-semibold">Edit deal</h2>
        <DealValueFields deal={deal} />
        <DealEntityFields deal={deal} canAssign={hasPermission("crm:deals:assign")} canReadAccounts={canReadAccounts} canReadContacts={canReadContacts} />
        <Button disabled={write.isPending}>Save deal</Button>
      </form>}
      {!deal.closed_at && canEdit && <form className="crm-surface space-y-3" onSubmit={(event) => {
        event.preventDefault();
        const data = new FormData(event.currentTarget);
        write.mutate({ path, method: "PATCH", body: {
          pipeline_id: data.get("pipeline_id"), stage_id: data.get("stage_id"), expected_version: deal.version,
        } });
      }}>
        <h2 className="font-semibold">Transfer pipeline</h2>
        <PipelineFields pipelines={pipelines.data?.filter((p) => p.is_active && p.id !== deal.pipeline_id) ?? []} />
        <Button disabled={write.isPending}>Transfer</Button>
      </form>}
      <section className="crm-surface space-y-3">
        <h2 className="font-semibold">Tags</h2>
        <div className="flex flex-wrap gap-2">
          {attached.data?.map((item) => <span className="crm-panel" key={item.id}>{item.name}{" "}
            {canEdit && <button type="button" aria-label={`Remove ${item.name}`} disabled={write.isPending}
              onClick={() => write.mutate({ path: `/tags/attach?${new URLSearchParams({ entity_type: "deal", entity_id: id, tag_id: item.id })}`, method: "DELETE" })}>×</button>}
          </span>)}
        </div>
        {canAttachTag && <form onSubmit={(event) => {
          event.preventDefault();
          write.mutate({ path: "/tags/attach", method: "POST", body: { entity_type: "deal", entity_id: id, tag_id: tag } }, { onSuccess: () => setTag("") });
        }}>
          <label>Tag <select className="crm-select" value={tag} onChange={(event) => setTag(event.target.value)} required>
            <option value="">Choose a tag</option>
            {tags.data?.filter((item) => !attached.data?.some((active) => active.id === item.id)).map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
          </select></label>{" "}
          <Button disabled={write.isPending}>Attach tag</Button>
        </form>}
      </section>
      {hasPermission("crm:deals:delete") && <Button variant="destructive" disabled={write.isPending} onClick={() => {
        if (window.confirm("Delete this deal?")) write.mutate({ path, method: "DELETE" }, { onSuccess: () => router.push("/crm/deals") });
      }}>Delete deal</Button>}
      {closing && pipeline && <DealClose deal={deal} stages={pipeline.stages} outcome={closing} pending={write.isPending}
        close={() => setClosing(null)} submit={async (target, reason) => {
          await write.mutateAsync({ path: `${path}/close`, method: "POST", body: {
            target_stage_id: target, expected_version: deal.version, win_loss_reason: reason,
          } }).catch(() => undefined);
          setClosing(null);
        }} />}
    </>}
  </div>;
}

