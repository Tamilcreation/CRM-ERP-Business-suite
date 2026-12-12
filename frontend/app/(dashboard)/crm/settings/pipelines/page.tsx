"use client";

import { ArrowDown, ArrowUp, Layers, Plus, Trash2 } from "lucide-react";
import { type FormEvent, useId, useState } from "react";

import { CrmRouteGuard } from "@/components/crm/crm-route-guard";
import { DealFeedback } from "@/components/crm/deal-feedback";
import { PageHeader } from "@/components/layout/page-header";
import { Badge } from "@/components/ui/badge";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";
import { ErrorState } from "@/components/ui/error-state";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { ConfirmDialog } from "@/components/ui/modal";
import { Select } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { useActiveTenantId } from "@/hooks/use-crm";
import { useCrmWrite, usePipelines } from "@/hooks/use-deals";
import type { Pipeline, Stage } from "@/services/deals";
import { toast } from "@/stores/toast-store";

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

const STAGE_SWATCH_TOKENS: Record<string, string> = {
  slate: "hsl(var(--muted-foreground))",
  sky: "hsl(var(--teal))",
  indigo: "hsl(var(--primary))",
  amber: "hsl(var(--warning))",
  emerald: "hsl(var(--success))",
  rose: "hsl(var(--destructive))",
  blue: "hsl(var(--primary-hover))",
  violet: "hsl(var(--sidebar-accent))",
};

function stageSwatchColor(color?: string | null): string {
  return STAGE_SWATCH_TOKENS[(color ?? "slate").toLowerCase()] ?? "hsl(var(--muted-foreground))";
}

function stageTypeBadge(stage: Stage) {
  if (!stage.is_closed) return { label: "Open", variant: "teal" as const };
  if (stage.is_won) return { label: "Won", variant: "success" as const };
  return { label: "Lost", variant: "danger" as const };
}

function PipelineSettings() {
  const query = usePipelines();
  const write = useCrmWrite();
  const pipelineSelectId = useId();
  const addSlugId = useId();

  const [selected, select] = useState("");
  const [confirmArchive, setConfirmArchive] = useState(false);
  const [confirmStage, setConfirmStage] = useState<Stage | null>(null);
  const [statusMessage, setStatusMessage] = useState("");

  const current = query.data?.find((pipeline) => pipeline.id === selected);
  const base = `/pipelines/${selected}`;

  function notifySuccess(message: string) {
    setStatusMessage(message);
    toast({ title: message, variant: "success" });
  }

  async function savePipeline(event: FormEvent<HTMLFormElement>, pipeline?: Pipeline) {
    event.preventDefault();
    const form = event.currentTarget;
    const data = new FormData(form);
    const body = {
      name: field(data, "name"),
      description: field(data, "description") || null,
      ...(data.has("default") ? { is_default: true } : {}),
    };
    try {
      await write.mutateAsync({
        path: pipeline ? base : "/pipelines",
        method: pipeline ? "PATCH" : "POST",
        body,
      });
      if (!pipeline) form.reset();
      notifySuccess(pipeline ? "Pipeline updated." : "Pipeline created.");
    } catch {
      // The API response is displayed by DealFeedback.
    }
  }

  async function togglePipelineActive(isActive: boolean) {
    try {
      await write.mutateAsync({ path: base, method: "PATCH", body: { is_active: isActive } });
      notifySuccess(isActive ? "Pipeline activated." : "Pipeline archived.");
    } catch {
      // The API response is displayed by DealFeedback.
    } finally {
      setConfirmArchive(false);
    }
  }

  async function saveStage(event: FormEvent<HTMLFormElement>, stage?: Stage) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    const outcome = field(data, "outcome");
    const body = {
      name: field(data, "name"),
      color: field(data, "color"),
      probability_pct: Number(field(data, "probability")),
      is_closed: outcome !== "open",
      is_won: outcome === "won",
      ...(stage ? {} : { slug: field(data, "slug"), position: Number(field(data, "position")) }),
    };
    try {
      await write.mutateAsync({
        path: stage ? `${base}/stages/${stage.id}` : `${base}/stages`,
        method: stage ? "PATCH" : "POST",
        body,
      });
      notifySuccess(stage ? `Updated stage "${body.name}".` : `Added stage "${body.name}".`);
    } catch {
      // The API response is displayed by DealFeedback.
    }
  }

  async function reorder(index: number, step: number) {
    const ids = current?.stages.map((stage) => stage.id) ?? [];
    const first = ids[index];
    const second = ids[index + step];
    if (!first || !second) return;
    ids[index] = second;
    ids[index + step] = first;
    try {
      await write.mutateAsync({ path: `${base}/stages/reorder`, method: "POST", body: { stage_ids: ids } });
      notifySuccess("Stage order updated.");
    } catch {
      // The API response is displayed by DealFeedback.
    }
  }

  async function deleteStageConfirmed() {
    if (!confirmStage) return;
    const deletedName = confirmStage.name;
    try {
      await write.mutateAsync({ path: `${base}/stages/${confirmStage.id}`, method: "DELETE" });
      notifySuccess(`Deleted stage "${deletedName}".`);
    } catch {
      // The API response (e.g. 409 guard) is displayed by DealFeedback.
    } finally {
      setConfirmStage(null);
    }
  }

  const occupied = new Set(current?.stages.map((stage) => stage.position));
  const availablePosition = Array.from({ length: 1001 }, (_, position) => position)
    .find((position) => !occupied.has(position));

  return (
    <div className="space-y-6">
      <PageHeader
        breadcrumbs={
          <Breadcrumbs
            items={[
              { label: "CRM", href: "/crm/leads" },
              { label: "Pipelines" },
            ]}
          />
        }
        title="Pipelines & Stages"
        description="Manage sales pipelines and their stages."
      />

      {statusMessage ? (
        <p className="sr-only" role="status">
          {statusMessage}
        </p>
      ) : null}

      {query.isError ? (
        <ErrorState
          title=""
          message={query.error instanceof Error ? query.error.message : "Failed to load pipelines."}
          onRetry={() => {
            write.reset();
            void query.refetch();
          }}
          retryLabel="Retry"
        />
      ) : null}

      <DealFeedback error={write.error} reload={() => { write.reset(); void query.refetch(); }} />

      {query.isLoading ? (
        <Card aria-busy="true" aria-label="Loading pipelines">
          <CardHeader>
            <Skeleton className="h-5 w-40" />
            <Skeleton className="h-4 w-64" />
          </CardHeader>
          <CardContent className="space-y-3">
            <p className="sr-only">Loading pipelines…</p>
            <Skeleton className="h-10 w-full max-w-sm" />
            <Skeleton className="h-24 w-full" />
          </CardContent>
        </Card>
      ) : (
        <>
          {!query.isError && (query.data?.length ?? 0) === 0 ? (
            <EmptyState
              title="No pipelines defined"
              description="Create your first sales pipeline below to track deal stages."
              icon={<Layers className="h-5 w-5" />}
            />
          ) : null}

          <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
            <Card className="lg:col-span-5">
              <CardHeader>
                <CardTitle>Create pipeline</CardTitle>
                <CardDescription>Add a new deal pipeline for your organization.</CardDescription>
              </CardHeader>
              <CardContent>
                <form
                  aria-label="Create pipeline"
                  className="space-y-4"
                  onSubmit={(event) => void savePipeline(event)}
                >
                  <PipelineFields />
                  <Button type="submit" disabled={write.isPending}>
                    <Plus className="h-4 w-4" aria-hidden="true" />
                    <span>Create pipeline</span>
                  </Button>
                </form>
              </CardContent>
            </Card>

            <Card className="lg:col-span-7">
              <CardHeader>
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <CardTitle>Select pipeline</CardTitle>
                    <CardDescription>Choose a pipeline to configure its settings and stage workflow.</CardDescription>
                  </div>
                  {current ? (
                    <div className="flex flex-wrap items-center gap-2">
                      <Badge variant={current.is_active ? "success" : "secondary"}>
                        {current.is_active ? "Active" : "Archived"}
                      </Badge>
                      {current.is_default ? <Badge variant="default">Default</Badge> : null}
                    </div>
                  ) : null}
                </div>
              </CardHeader>
              <CardContent className="space-y-5">
                <div className="space-y-1.5">
                  <Label htmlFor={pipelineSelectId}>Pipeline</Label>
                  <Select
                    id={pipelineSelectId}
                    value={selected}
                    onChange={(event) => {
                      select(event.target.value);
                      write.reset();
                    }}
                  >
                    <option value="">Choose a pipeline</option>
                    {query.data?.map((p) => (
                      <option key={p.id} value={p.id}>
                        {p.name}
                        {p.is_active ? "" : " (Archived)"}
                      </option>
                    ))}
                  </Select>
                </div>

                {current ? (
                  <section
                    key={current.id}
                    aria-label="Pipeline configuration"
                    className="space-y-4 border-t border-border pt-4"
                  >
                    <form
                      key={JSON.stringify([current.name, current.description, current.is_default])}
                      aria-label="Edit pipeline"
                      className="space-y-4"
                      onSubmit={(event) => void savePipeline(event, current)}
                    >
                      <PipelineFields pipeline={current} />
                      <div className="flex flex-wrap gap-2">
                        <Button type="submit" disabled={write.isPending}>
                          Save pipeline
                        </Button>
                        {current.is_active ? (
                          <Button
                            type="button"
                            variant="outline"
                            disabled={write.isPending}
                            onClick={() => setConfirmArchive(true)}
                          >
                            Archive pipeline
                          </Button>
                        ) : (
                          <Button
                            type="button"
                            variant="outline"
                            disabled={write.isPending}
                            onClick={() => void togglePipelineActive(true)}
                          >
                            Activate pipeline
                          </Button>
                        )}
                      </div>
                    </form>
                  </section>
                ) : (
                  <p className="type-supporting">Select a pipeline above to inspect or edit its stages.</p>
                )}
              </CardContent>
            </Card>
          </div>

          {current ? (
            <Card>
              <CardHeader>
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <CardTitle>Stages</CardTitle>
                    <CardDescription>
                      Configure probabilities, closed outcomes, display color swatches, and order.
                    </CardDescription>
                  </div>
                  <Badge variant="outline">{current.stages.length} stages</Badge>
                </div>
              </CardHeader>
              <CardContent className="space-y-4">
                {current.stages.length === 0 ? (
                  <EmptyState
                    title="No stages in this pipeline"
                    description="Add at least one stage below before moving deals into this pipeline."
                  />
                ) : (
                  <div className="space-y-3">
                    {current.stages.map((stage, index) => {
                      const badge = stageTypeBadge(stage);
                      return (
                        <form
                          key={JSON.stringify(stage)}
                          aria-label={`Edit ${stage.name}`}
                          className="space-y-3 rounded-lg border border-border bg-surface-subtle p-4"
                          onSubmit={(event) => void saveStage(event, stage)}
                        >
                          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border pb-2.5">
                            <div className="flex min-w-0 items-center gap-2">
                              <span
                                className="h-3 w-3 shrink-0 rounded-full border border-border"
                                style={{ backgroundColor: stageSwatchColor(stage.color) }}
                                aria-hidden="true"
                              />
                              <span className="truncate text-sm font-semibold text-foreground">
                                {stage.name}
                              </span>
                              <Badge variant={badge.variant}>{badge.label}</Badge>
                            </div>
                            <span className="type-supporting tabular-nums">
                              {stage.probability_pct}% win probability
                            </span>
                          </div>

                          <StageFields stage={stage} />

                          <div className="flex flex-wrap items-center gap-2 pt-1">
                            <Button type="submit" size="sm" disabled={write.isPending}>
                              Save stage
                            </Button>
                            <Button
                              type="button"
                              variant="outline"
                              size="sm"
                              disabled={write.isPending || index === 0}
                              onClick={() => void reorder(index, -1)}
                            >
                              <ArrowUp className="h-3.5 w-3.5" aria-hidden="true" />
                              <span>Move up</span>
                            </Button>
                            <Button
                              type="button"
                              variant="outline"
                              size="sm"
                              disabled={write.isPending || index === current.stages.length - 1}
                              onClick={() => void reorder(index, 1)}
                            >
                              <ArrowDown className="h-3.5 w-3.5" aria-hidden="true" />
                              <span>Move down</span>
                            </Button>
                            <Button
                              type="button"
                              variant="danger"
                              size="sm"
                              disabled={write.isPending}
                              onClick={() => setConfirmStage(stage)}
                            >
                              <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                              <span>Delete stage</span>
                            </Button>
                          </div>
                        </form>
                      );
                    })}
                  </div>
                )}

                <form
                  key={JSON.stringify(current.stages.map((stage) => stage.id))}
                  aria-label="Add stage"
                  className="space-y-4 rounded-lg border border-border bg-card p-4"
                  onSubmit={(event) => void saveStage(event)}
                >
                  <div className="flex items-center justify-between gap-2">
                    <h3 className="type-card-title">Add stage</h3>
                    <span className="type-supporting">Next position: {availablePosition ?? "Full"}</span>
                  </div>
                  <StageFields />
                  <div className="max-w-xs space-y-1.5">
                    <Label htmlFor={addSlugId}>Slug</Label>
                    <Input
                      id={addSlugId}
                      name="slug"
                      minLength={2}
                      maxLength={40}
                      pattern="[a-z0-9][a-z0-9_]*"
                      placeholder="qualified_review"
                      required
                    />
                  </div>
                  <input type="hidden" name="position" value={availablePosition ?? ""} />
                  <Button type="submit" disabled={write.isPending || availablePosition === undefined}>
                    <Plus className="h-4 w-4" aria-hidden="true" />
                    <span>Add stage</span>
                  </Button>
                </form>
              </CardContent>
            </Card>
          ) : null}
        </>
      )}

      <ConfirmDialog
        open={confirmArchive}
        onClose={() => setConfirmArchive(false)}
        onConfirm={() => void togglePipelineActive(false)}
        title="Archive pipeline"
        description={`Archive "${current?.name ?? "this pipeline"}"? Archived pipelines cannot receive new deals, and default pipelines are protected from archiving.`}
        confirmLabel="Archive pipeline"
        variant="danger"
        loading={write.isPending}
      />

      <ConfirmDialog
        open={Boolean(confirmStage)}
        onClose={() => setConfirmStage(null)}
        onConfirm={() => void deleteStageConfirmed()}
        title="Delete stage"
        description={`Delete stage "${confirmStage?.name ?? ""}"? Stages with deals assigned to them cannot be deleted.`}
        confirmLabel="Delete stage"
        variant="danger"
        loading={write.isPending}
      />
    </div>
  );
}

function PipelineFields({ pipeline }: { pipeline?: Pipeline }) {
  const nameId = useId();
  const descriptionId = useId();
  const defaultId = useId();

  return (
    <div className="space-y-3">
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
        <div className="min-w-0 space-y-1.5">
          <Label htmlFor={nameId}>Name</Label>
          <Input
            id={nameId}
            name="name"
            defaultValue={pipeline?.name}
            minLength={2}
            maxLength={80}
            required
          />
        </div>
        <div className="min-w-0 space-y-1.5">
          <Label htmlFor={descriptionId}>Description</Label>
          <Input
            id={descriptionId}
            name="description"
            defaultValue={pipeline?.description ?? ""}
            maxLength={255}
          />
        </div>
      </div>
      {pipeline?.is_default ? (
        <span className="type-supporting block">Default pipeline</span>
      ) : (
        <label htmlFor={defaultId} className="inline-flex items-center gap-2 text-sm text-foreground">
          <input
            id={defaultId}
            type="checkbox"
            name="default"
            className="h-4 w-4 rounded border border-border-strong accent-primary"
          />
          <span>Make default</span>
        </label>
      )}
    </div>
  );
}

function StageFields({ stage }: { stage?: Stage }) {
  const nameId = useId();
  const probabilityId = useId();
  const outcomeId = useId();
  const colorId = useId();
  const initialColor = stage?.color ?? "slate";
  const [previewColor, setPreviewColor] = useState(initialColor);

  return (
    <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
      <div className="min-w-0 space-y-1.5">
        <Label htmlFor={nameId}>Name</Label>
        <Input
          id={nameId}
          name="name"
          defaultValue={stage?.name}
          minLength={2}
          maxLength={80}
          required
        />
      </div>
      <div className="min-w-0 space-y-1.5">
        <Label htmlFor={probabilityId}>Probability (%)</Label>
        <Input
          id={probabilityId}
          name="probability"
          type="number"
          defaultValue={stage?.probability_pct ?? 0}
          min={0}
          max={100}
          required
          className="tabular-nums"
        />
      </div>
      <div className="min-w-0 space-y-1.5">
        <Label htmlFor={outcomeId}>Outcome</Label>
        <Select
          id={outcomeId}
          name="outcome"
          defaultValue={stage?.is_closed ? (stage.is_won ? "won" : "lost") : "open"}
        >
          <option value="open">Open</option>
          <option value="won">Won</option>
          <option value="lost">Lost</option>
        </Select>
      </div>
      <div className="min-w-0 space-y-1.5">
        <Label htmlFor={colorId}>Color</Label>
        <div className="flex items-center gap-2">
          <span
            className="h-4 w-4 shrink-0 rounded-full border border-border"
            style={{ backgroundColor: stageSwatchColor(previewColor) }}
            aria-hidden="true"
          />
          <Select
            id={colorId}
            name="color"
            value={previewColor}
            onChange={(event) => setPreviewColor(event.target.value)}
          >
            {!STAGE_COLORS.some((preset) => preset === initialColor) && (
              <option value={initialColor}>{initialColor}</option>
            )}
            {STAGE_COLORS.map((preset) => (
              <option key={preset} value={preset}>
                {preset}
              </option>
            ))}
          </Select>
        </div>
      </div>
    </div>
  );
}
