"use client";

import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { RecordTimelinePanel } from "@/components/crm/record-timeline-panel";
import { useQuery } from "@tanstack/react-query";
import { Trash2, X } from "lucide-react";
import { useId, useState } from "react";
import { CrmRouteGuard } from "@/components/crm/crm-route-guard";
import { DealClose } from "@/components/crm/deal-close";
import {
  DealEntityFields,
  DealValueFields,
  PipelineFields,
  readDealFields,
} from "@/components/crm/deal-fields";
import { DealFeedback } from "@/components/crm/deal-feedback";
import { PageHeader } from "@/components/layout/page-header";
import { Badge } from "@/components/ui/badge";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardFooter, CardHeader, CardTitle } from "@/components/ui/card";
import { Label } from "@/components/ui/label";
import { ConfirmDialog } from "@/components/ui/modal";
import { Select } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { useAuth } from "@/hooks/use-auth";
import { useActiveTenantId, useCrmTags, useEntityTags } from "@/hooks/use-crm";
import { useCrmWrite, usePipelines } from "@/hooks/use-deals";
import { useDealLines } from "@/hooks/use-sales";
import { DealLinesPanel } from "@/components/sales/deal-lines-panel";
import { apiRequest } from "@/services/api-client";
import type { Deal } from "@/services/deals";

export default function DealPage() {
  const { id } = useParams<{ id: string }>();
  const tenant = useActiveTenantId();
  return (
    <CrmRouteGuard
      permission="crm:deals:read"
      alternativePermission="crm:deals:read_all"
      title="Deal"
    >
      <DealDetail key={`${tenant}:${id}`} id={id} />
    </CrmRouteGuard>
  );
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
  const dealLinesQuery = useDealLines(id, Boolean(tenant));
  const attached = useEntityTags("deal", id);
  const canEdit = hasPermission("crm:deals:update");
  const tags = useCrmTags(canEdit);
  const write = useCrmWrite();

  const [closing, setClosing] = useState<"won" | "lost" | null>(null);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [tag, setTag] = useState("");

  const moveStageFieldId = useId();
  const reopenStageFieldId = useId();
  const attachTagFieldId = useId();

  const deal = query.isError ? undefined : query.data;
  const hasActiveLines = (dealLinesQuery.data?.items.length ?? 0) > 0;
  const pipeline = pipelines.data?.find((p) => p.id === deal?.pipeline_id);
  const stage = pipeline?.stages.find((s) => s.id === deal?.stage_id);
  const openStages = pipeline?.stages.filter((s) => !s.is_closed) ?? [];
  const canReadAccounts = hasPermission("crm:accounts:read");
  const canReadContacts = hasPermission("crm:contacts:read");

  const reload = () => {
    write.reset();
    void query.refetch();
    void pipelines.refetch();
    void dealLinesQuery.refetch();
  };

  const statusBadgeVariant = deal?.closed_at
    ? stage?.is_won
      ? "success"
      : "danger"
    : "teal";
  const statusLabel = deal?.closed_at ? (stage?.is_won ? "Won" : "Lost") : "Open";

  return (
    <div className="space-y-6">
      <PageHeader
        breadcrumbs={
          <Breadcrumbs
            items={[
              { label: "CRM", href: "/crm/leads" },
              { label: "Deals", href: "/crm/deals" },
              { label: deal?.title ?? "Deal" },
            ]}
          />
        }
        title={deal?.title ?? "Deal"}
        description={stage ? `${pipeline?.name ?? "Pipeline"} · ${stage.name}` : undefined}
        actions={
          deal ? (
            <div className="flex flex-wrap items-center gap-2">
              <Badge variant={statusBadgeVariant}>{statusLabel}</Badge>
              {!deal.closed_at && hasPermission("crm:deals:close") && (
                <>
                  {pipeline?.stages.some((s) => s.is_closed && s.is_won) && (
                    <Button disabled={write.isPending} onClick={() => setClosing("won")}>
                      Close Won
                    </Button>
                  )}
                  {pipeline?.stages.some((s) => s.is_closed && !s.is_won) && (
                    <Button
                      variant="outline"
                      disabled={write.isPending}
                      onClick={() => setClosing("lost")}
                    >
                      Close Lost
                    </Button>
                  )}
                </>
              )}
            </div>
          ) : undefined
        }
      />

      <DealFeedback
        error={write.error ?? query.error ?? pipelines.error ?? attached.error ?? tags.error}
        reload={reload}
      />

      {query.isLoading && (
        <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
          <p className="sr-only">Loading deal…</p>
          <Card className="lg:col-span-8">
            <CardHeader>
              <Skeleton className="h-5 w-40" />
            </CardHeader>
            <CardContent className="space-y-3">
              <Skeleton className="h-8 w-56" />
              <Skeleton className="h-24 w-full" />
            </CardContent>
          </Card>
          <Card className="lg:col-span-4">
            <CardHeader>
              <Skeleton className="h-5 w-24" />
            </CardHeader>
            <CardContent>
              <Skeleton className="h-20 w-full" />
            </CardContent>
          </Card>
        </div>
      )}

      {deal && (
        <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
          <div className="min-w-0 space-y-6 lg:col-span-8">
            <Card>
              <CardHeader>
                <CardTitle>Summary & stage progression</CardTitle>
                <CardDescription>
                  Current opportunity value and lifecycle state.
                </CardDescription>
              </CardHeader>
              <CardContent className="space-y-4">
                <div className="grid grid-cols-1 gap-4 rounded-md border border-border bg-surface-subtle p-4 sm:grid-cols-3">
                  <div>
                    <p className="type-supporting">Value</p>
                    <p className="type-kpi mt-1">
                      {deal.currency} {deal.amount}
                    </p>
                  </div>
                  <div>
                    <p className="type-supporting">Stage</p>
                    <p className="mt-1 text-sm font-semibold text-foreground">
                      {stage?.name ?? "—"}
                    </p>
                  </div>
                  <div>
                    <p className="type-supporting">Expected close</p>
                    <p className="mt-1 text-sm font-medium tabular-nums text-foreground">
                      {deal.expected_close_date ?? "Not set"}
                    </p>
                  </div>
                </div>

                {deal.win_loss_reason ? (
                  <div className="rounded-md border border-border bg-surface-subtle p-3">
                    <p className="type-supporting">Win/loss reason</p>
                    <p className="type-body mt-1">{deal.win_loss_reason}</p>
                  </div>
                ) : null}

                {(deal.account_id && canReadAccounts) || (deal.primary_contact_id && canReadContacts) ? (
                  <div className="flex flex-wrap gap-3 text-sm">
                    {deal.account_id && canReadAccounts && (
                      <Link
                        className="font-medium text-primary hover:underline"
                        href={`/crm/accounts/${deal.account_id}`}
                      >
                        View company
                      </Link>
                    )}
                    {deal.primary_contact_id && canReadContacts && (
                      <Link
                        className="font-medium text-primary hover:underline"
                        href={`/crm/contacts/${deal.primary_contact_id}`}
                      >
                        View contact
                      </Link>
                    )}
                  </div>
                ) : null}

                {!deal.closed_at && hasPermission("crm:deals:move_stage") && openStages.length > 1 && (
                  <form
                    className="flex flex-wrap items-end gap-3 border-t border-border pt-4"
                    onSubmit={(event) => {
                      event.preventDefault();
                      const data = new FormData(event.currentTarget);
                      write.mutate({
                        path: `${path}/move-stage`,
                        method: "POST",
                        body: {
                          target_stage_id: data.get("stage"),
                          expected_version: deal.version,
                        },
                      });
                    }}
                  >
                    <div className="w-full space-y-1.5 sm:w-64">
                      <Label htmlFor={moveStageFieldId}>Move to stage</Label>
                      <Select id={moveStageFieldId} name="stage" required>
                        <option value="">Choose a stage</option>
                        {openStages
                          .filter((s) => s.id !== deal.stage_id)
                          .map((s) => (
                            <option key={s.id} value={s.id}>
                              {s.name}
                            </option>
                          ))}
                      </Select>
                    </div>
                    <Button type="submit" variant="outline" disabled={write.isPending}>
                      Move
                    </Button>
                  </form>
                )}

                {deal.closed_at && hasPermission("crm:deals:reopen") && (
                  <form
                    className="flex flex-wrap items-end gap-3 border-t border-border pt-4"
                    onSubmit={(event) => {
                      event.preventDefault();
                      const data = new FormData(event.currentTarget);
                      write.mutate({
                        path: `${path}/reopen`,
                        method: "POST",
                        body: {
                          target_stage_id: data.get("stage"),
                          expected_version: deal.version,
                        },
                      });
                    }}
                  >
                    <div className="w-full space-y-1.5 sm:w-64">
                      <Label htmlFor={reopenStageFieldId}>Open stage</Label>
                      <Select id={reopenStageFieldId} name="stage" required>
                        <option value="">Choose a stage</option>
                        {openStages.map((s) => (
                          <option key={s.id} value={s.id}>
                            {s.name}
                          </option>
                        ))}
                      </Select>
                    </div>
                    <Button type="submit" disabled={write.isPending}>
                      Reopen
                    </Button>
                  </form>
                )}
              </CardContent>
            </Card>

            {!deal.closed_at && canEdit && (
              <Card>
                <form
                  key={deal.version}
                  onSubmit={(event) => {
                    event.preventDefault();
                    const data = new FormData(event.currentTarget);
                    const body: Partial<Deal> = readDealFields(data);
                    if (!canReadAccounts) delete body.account_id;
                    if (!canReadContacts && (!canReadAccounts || body.account_id === deal.account_id)) {
                      delete body.primary_contact_id;
                    }
                    write.mutate({
                      path,
                      method: "PATCH",
                      body: { ...body, expected_version: deal.version },
                    });
                  }}
                >
                  <CardHeader>
                    <CardTitle>Edit deal</CardTitle>
                    <CardDescription>Update value, close target, company, contact, or owner.</CardDescription>
                  </CardHeader>
                  <CardContent className="space-y-4">
                    <DealValueFields deal={deal} amountLocked={hasActiveLines} />
                    <DealEntityFields
                      deal={deal}
                      canAssign={hasPermission("crm:deals:assign")}
                      canReadAccounts={canReadAccounts}
                      canReadContacts={canReadContacts}
                    />
                  </CardContent>
                  <CardFooter className="justify-end">
                    <Button type="submit" disabled={write.isPending}>
                      Save deal
                    </Button>
                  </CardFooter>
                </form>
              </Card>
            )}

            {!deal.closed_at && canEdit && (
              <Card>
                <form
                  onSubmit={(event) => {
                    event.preventDefault();
                    const data = new FormData(event.currentTarget);
                    write.mutate({
                      path,
                      method: "PATCH",
                      body: {
                        pipeline_id: data.get("pipeline_id"),
                        stage_id: data.get("stage_id"),
                        expected_version: deal.version,
                      },
                    });
                  }}
                >
                  <CardHeader>
                    <CardTitle>Transfer pipeline</CardTitle>
                    <CardDescription>Move this open opportunity to another active pipeline.</CardDescription>
                  </CardHeader>
                  <CardContent>
                    <PipelineFields
                      pipelines={
                        pipelines.data?.filter((p) => p.is_active && p.id !== deal.pipeline_id) ?? []
                      }
                    />
                  </CardContent>
                  <CardFooter className="justify-end">
                    <Button type="submit" variant="outline" disabled={write.isPending}>
                      Transfer
                    </Button>
                  </CardFooter>
                </form>
              </Card>
            )}
          </div>

          <div className="min-w-0 space-y-6 lg:col-span-4">
            <Card>
              <CardHeader>
                <CardTitle>Tags</CardTitle>
                <CardDescription>Categorize this deal for team filtering.</CardDescription>
              </CardHeader>
              <CardContent className="space-y-4">
                <div className="flex flex-wrap gap-2">
                  {attached.data?.length ? (
                    attached.data.map((item) => (
                      <Badge key={item.id} variant="outline" className="gap-1.5 pr-1.5">
                        <span>{item.name}</span>
                        {canEdit && (
                          <button
                            type="button"
                            aria-label={`Remove ${item.name}`}
                            disabled={write.isPending}
                            onClick={() =>
                              write.mutate({
                                path: `/tags/attach?${new URLSearchParams({
                                  entity_type: "deal",
                                  entity_id: id,
                                  tag_id: item.id,
                                })}`,
                                method: "DELETE",
                              })
                            }
                            className="inline-flex h-4 w-4 items-center justify-center rounded-full hover:bg-surface-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-50"
                          >
                            <X className="h-3 w-3" aria-hidden="true" />
                          </button>
                        )}
                      </Badge>
                    ))
                  ) : (
                    <p className="type-supporting">No tags attached.</p>
                  )}
                </div>

                {canEdit && (
                  <form
                    className="space-y-3 border-t border-border pt-3"
                    onSubmit={(event) => {
                      event.preventDefault();
                      write.mutate(
                        {
                          path: "/tags/attach",
                          method: "POST",
                          body: { entity_type: "deal", entity_id: id, tag_id: tag },
                        },
                        { onSuccess: () => setTag("") }
                      );
                    }}
                  >
                    <div className="space-y-1.5">
                      <Label htmlFor={attachTagFieldId}>Tag</Label>
                      <Select
                        id={attachTagFieldId}
                        value={tag}
                        onChange={(event) => setTag(event.target.value)}
                        required
                      >
                        <option value="">Choose a tag</option>
                        {tags.data
                          ?.filter((item) => !attached.data?.some((active) => active.id === item.id))
                          .map((item) => (
                            <option key={item.id} value={item.id}>
                              {item.name}
                            </option>
                          ))}
                      </Select>
                    </div>
                    <Button type="submit" variant="outline" size="sm" disabled={write.isPending}>
                      Attach tag
                    </Button>
                  </form>
                )}
              </CardContent>
            </Card>

            {hasPermission("crm:deals:delete") && (
              <Card>
                <CardHeader>
                  <CardTitle>Danger zone</CardTitle>
                  <CardDescription>Soft-delete this deal from active pipelines.</CardDescription>
                </CardHeader>
                <CardFooter>
                  <Button
                    type="button"
                    variant="danger"
                    disabled={write.isPending}
                    onClick={() => setConfirmDelete(true)}
                  >
                    <Trash2 className="h-4 w-4" aria-hidden="true" />
                    <span>Delete deal</span>
                  </Button>
                </CardFooter>
              </Card>
            )}
          </div>
        </div>
      )}

      {deal && (
        <DealLinesPanel
          deal={deal}
          dealLinesQuery={dealLinesQuery}
          onReloadDeal={reload}
        />
      )}

      {deal && <RecordTimelinePanel entityType="deal" entityId={deal.id} />}

      {closing && pipeline && deal && (
        <DealClose
          deal={deal}
          stages={pipeline.stages}
          outcome={closing}
          pending={write.isPending}
          close={() => setClosing(null)}
          submit={async (target, reason) => {
            await write
              .mutateAsync({
                path: `${path}/close`,
                method: "POST",
                body: {
                  target_stage_id: target,
                  expected_version: deal.version,
                  win_loss_reason: reason,
                },
              })
              .catch(() => undefined);
            setClosing(null);
          }}
        />
      )}

      <ConfirmDialog
        open={confirmDelete}
        onClose={() => setConfirmDelete(false)}
        title="Delete deal"
        description="Are you sure you want to delete this deal? It will be removed from active views."
        confirmLabel="Delete deal"
        variant="danger"
        loading={write.isPending}
        onConfirm={() => {
          write.mutate(
            { path, method: "DELETE" },
            {
              onSuccess: () => {
                setConfirmDelete(false);
                router.push("/crm/deals");
              },
            }
          );
        }}
      />
    </div>
  );
}
