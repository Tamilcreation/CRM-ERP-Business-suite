"use client";

import { type FormEvent, useState } from "react";
import { CrmRouteGuard } from "@/components/crm/crm-route-guard";
import { DealFeedback } from "@/components/crm/deal-feedback";
import { PageHeader } from "@/components/layout/page-header";
import { Button } from "@/components/ui/button";
import { useActiveTenantId } from "@/hooks/use-crm";
import { useCrmWrite, usePipelines } from "@/hooks/use-deals";
import type { Pipeline, Stage } from "@/services/deals";

export default function PipelineSettingsPage() {
  const tenant = useActiveTenantId();
  return (
    <CrmRouteGuard permission="crm:pipelines:manage" title="Pipelines & Stages">
      <PipelineSettings key={tenant} />
    </CrmRouteGuard>
  );
}

function field(data: FormData, name: string) {
  return String(data.get(name) ?? "").trim();
}

const STAGE_COLORS = [
  "slate", "sky", "indigo", "amber", "emerald", "rose", "blue", "violet",
] as const;

function PipelineSettings() {
  const query = usePipelines();
  const write = useCrmWrite();
  const [selected, select] = useState("");
  const current = query.data?.find((pipeline) => pipeline.id === selected);
  const base = `/pipelines/${selected}`;

  async function savePipeline(event: FormEvent<HTMLFormElement>, pipeline?: Pipeline) {
    event.preventDefault();
    const form = event.currentTarget;
    const data = new FormData(form);
    const body = {
      name: field(data, "name"), description: field(data, "description") || null,
      ...(data.has("default") ? { is_default: true } : {}),
    };
    try {
      await write.mutateAsync({ path: pipeline ? base : "/pipelines", method: pipeline ? "PATCH" : "POST", body });
      if (!pipeline) form.reset();
    } catch {
      // The API response is displayed by DealFeedback.
    }
  }

  function saveStage(event: FormEvent<HTMLFormElement>, stage?: Stage) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    const outcome = field(data, "outcome");
    const body = {
      name: field(data, "name"), color: field(data, "color"),
      probability_pct: Number(field(data, "probability")),
      is_closed: outcome !== "open", is_won: outcome === "won",
      ...(stage ? {} : { slug: field(data, "slug"), position: Number(field(data, "position")) }),
    };
    write.mutate({ path: stage ? `${base}/stages/${stage.id}` : `${base}/stages`, method: stage ? "PATCH" : "POST", body });
  }

  function reorder(index: number, step: number) {
    const ids = current?.stages.map((stage) => stage.id) ?? [];
    const first = ids[index];
    const second = ids[index + step];
    if (!first || !second) return;
    ids[index] = second;
    ids[index + step] = first;
    write.mutate({ path: `${base}/stages/reorder`, method: "POST", body: { stage_ids: ids } });
  }

  const occupied = new Set(current?.stages.map((stage) => stage.position));
  const availablePosition = Array.from({ length: 1001 }, (_, position) => position)
    .find((position) => !occupied.has(position));
  return (
    <div className="space-y-4">
      <PageHeader title="Pipelines & Stages" description="Manage sales pipelines and their stages." />
      <DealFeedback error={write.error ?? query.error} reload={() => { write.reset(); void query.refetch(); }} />
      <form aria-label="Create pipeline" className="crm-surface max-w-4xl space-y-3" onSubmit={(event) => void savePipeline(event)}>
        <PipelineFields />
        <Button disabled={write.isPending}>Create pipeline</Button>
      </form>
      <label className="crm-surface block max-w-4xl space-y-2">Pipeline
        <select className="crm-select block w-full sm:w-auto" value={selected} onChange={(event) => { select(event.target.value); write.reset(); }}>
          <option value="">Choose a pipeline</option>
          {query.data?.map((p) => <option key={p.id} value={p.id}>{p.name}{p.is_active ? "" : " (Archived)"}</option>)}
        </select>
      </label>
      {current && <section className="crm-surface max-w-4xl space-y-4" key={current.id} aria-label="Pipeline configuration">
        <form key={JSON.stringify([current.name, current.description, current.is_default])} aria-label="Edit pipeline" className="space-y-3" onSubmit={(event) => void savePipeline(event, current)}>
          <PipelineFields pipeline={current} />
          <div className="flex flex-wrap gap-2">
            <Button disabled={write.isPending}>Save pipeline</Button>
            <Button type="button" variant="outline" disabled={write.isPending} onClick={() => write.mutate({ path: base, method: "PATCH", body: { is_active: !current.is_active } })}>
              {current.is_active ? "Archive pipeline" : "Activate pipeline"}
            </Button>
          </div>
        </form>
        <h2 className="font-semibold">Stages</h2>
        {current.stages.map((stage, index) => (
          <form className="crm-panel space-y-3" key={JSON.stringify(stage)} aria-label={`Edit ${stage.name}`} onSubmit={(event) => saveStage(event, stage)}>
            <StageFields stage={stage} />
            <div className="flex flex-wrap gap-2">
              <Button disabled={write.isPending}>Save stage</Button>
              <Button type="button" variant="outline" disabled={write.isPending || index === 0} onClick={() => reorder(index, -1)}>Move up</Button>
              <Button type="button" variant="outline" disabled={write.isPending || index === current.stages.length - 1} onClick={() => reorder(index, 1)}>Move down</Button>
              <Button type="button" variant="outline" disabled={write.isPending} onClick={() => write.mutate({ path: `${base}/stages/${stage.id}`, method: "DELETE" })}>Delete stage</Button>
            </div>
          </form>
        ))}
        <form className="crm-panel space-y-3" key={JSON.stringify(current.stages.map((stage) => stage.id))} aria-label="Add stage" onSubmit={saveStage}>
          <StageFields />
          <label className="block max-w-xs space-y-1">Slug <input className="crm-select block w-full" name="slug" minLength={2} maxLength={40} pattern="[a-z0-9][a-z0-9_]*" required /></label>
          <input type="hidden" name="position" value={availablePosition ?? ""} />
          <Button disabled={write.isPending || availablePosition === undefined}>Add stage</Button>
        </form>
      </section>}
    </div>
  );
}

function PipelineFields({ pipeline }: { pipeline?: Pipeline }) {
  return (
    <div className="grid gap-3 sm:grid-cols-2">
      <label className="min-w-0 space-y-1">Name
        <input className="crm-select block w-full" name="name" defaultValue={pipeline?.name} minLength={2} maxLength={80} required />
      </label>
      <label className="min-w-0 space-y-1">Description
        <input className="crm-select block w-full" name="description" defaultValue={pipeline?.description ?? ""} maxLength={255} />
      </label>
      {pipeline?.is_default ? <span>Default pipeline</span> : <label><input type="checkbox" name="default" /> Make default</label>}
    </div>
  );
}

function StageFields({ stage }: { stage?: Stage }) {
  const color = stage?.color ?? "slate";

  return (
    <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
      <label className="min-w-0 space-y-1">Name
        <input className="crm-select block w-full" name="name" defaultValue={stage?.name} minLength={2} maxLength={80} required />
      </label>
      <label className="min-w-0 space-y-1">Probability (%)
        <input className="crm-select block w-full" name="probability" type="number" defaultValue={stage?.probability_pct ?? 0} min={0} max={100} required />
      </label>
      <label className="min-w-0 space-y-1">Outcome
        <select className="crm-select block w-full" name="outcome" defaultValue={stage?.is_closed ? stage.is_won ? "won" : "lost" : "open"}>
          <option value="open">Open</option>
          <option value="won">Won</option>
          <option value="lost">Lost</option>
        </select>
      </label>
      <label className="min-w-0 space-y-1">Color
        <select className="crm-select block w-full" name="color" defaultValue={color}>
          {!STAGE_COLORS.some((preset) => preset === color) && <option value={color}>{color}</option>}
          {STAGE_COLORS.map((preset) => <option key={preset} value={preset}>{preset}</option>)}
        </select>
      </label>
    </div>
  );
}
