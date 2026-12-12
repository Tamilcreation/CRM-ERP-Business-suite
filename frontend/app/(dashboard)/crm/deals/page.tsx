"use client";

import Link from "next/link";
import { useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { ArrowDown, ArrowUp, Briefcase, Download, Plus } from "lucide-react";
import { useId, useState } from "react";
import { CrmRouteGuard } from "@/components/crm/crm-route-guard";
import {
  DealAnalyticsStrip,
  getStageColorBarClass,
} from "@/components/crm/deal-analytics-strip";
import { DealClose } from "@/components/crm/deal-close";
import { DealFeedback } from "@/components/crm/deal-feedback";
import { PageHeader } from "@/components/layout/page-header";
import { Badge } from "@/components/ui/badge";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { Button } from "@/components/ui/button";
import { DataTable, type DataTableColumn } from "@/components/ui/data-table";
import { EmptyState } from "@/components/ui/empty-state";
import { FilterToolbar } from "@/components/ui/filter-toolbar";
import { Label } from "@/components/ui/label";
import { Pagination } from "@/components/ui/pagination";
import { SearchField } from "@/components/ui/search-field";
import { SegmentedControl } from "@/components/ui/segmented-control";
import { Select } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { useAuth } from "@/hooks/use-auth";
import { useAccount, useActiveTenantId, useCrmOwners, useCrmTags, useEntityTags } from "@/hooks/use-crm";
import { useCrmWrite, usePipelines } from "@/hooks/use-deals";
import { cn } from "@/lib/utils";
import { exportDeals, getBoard, listDeals, type Deal, type DealColumn, type DealFilters } from "@/services/deals";

const PAGE_SIZE = 25;
const BOARD_SIZE = 20;

export default function DealsPage() {
  const tenant = useActiveTenantId();
  return (
    <CrmRouteGuard
      title="Deals"
      permission="crm:deals:read"
      alternativePermission="crm:deals:read_all"
    >
      <Deals key={tenant} />
    </CrmRouteGuard>
  );
}

function Deals() {
  const tenant = useActiveTenantId();
  const { hasPermission } = useAuth();
  const pipelines = usePipelines();
  const owners = useCrmOwners();
  const tags = useCrmTags();
  const write = useCrmWrite();
  const [view, setView] = useState<"board" | "list">("board");
  const [picked, setPicked] = useState("");
  const [filters, setFilters] = useState<DealFilters>({});
  const [offset, setOffset] = useState(0);
  const [exportError, setExportError] = useState<unknown>(null);
  const [dragging, setDragging] = useState<Deal | null>(null);
  const [notice, setNotice] = useState("");
  const [closing, setClosing] = useState<{ deal: Deal; outcome: "won" | "lost" } | null>(null);
  const [optimistic, setOptimistic] = useState<{
    deal: Deal;
    target: string;
    before?: string;
    after?: string;
  } | null>(null);

  const pipelineIdAttr = useId();
  const stageIdAttr = useId();
  const searchIdAttr = useId();
  const ownerIdAttr = useId();
  const tagIdAttr = useId();
  const statusIdAttr = useId();

  const pipeline = pipelines.data?.find((p) => p.id === picked) ?? pipelines.data?.[0];
  const params = {
    ...filters,
    pipeline_id: view === "list" && picked === "all" ? undefined : pipeline?.id,
  };
  const { stage_id: stageFilter, status: statusFilter, ...boardFilters } = filters;

  const list = useQuery({
    queryKey: ["crm", tenant, "deals", params, offset],
    queryFn: ({ signal }) => listDeals({ ...params, offset, limit: PAGE_SIZE }, signal),
    enabled: Boolean(tenant && view === "list"),
  });

  const board = useQuery({
    queryKey: ["crm", tenant, "kanban", pipeline?.id, boardFilters],
    queryFn: ({ signal }) =>
      getBoard(pipeline!.id, { ...boardFilters, per_stage_limit: BOARD_SIZE }, signal),
    enabled: Boolean(tenant && pipeline && view === "board"),
  });

  const columns = board.data?.columns.filter(({ stage }) => {
    const outcome = stage.is_closed ? (stage.is_won ? "won" : "lost") : "open";
    return (!stageFilter || stage.id === stageFilter) && (!statusFilter || outcome === statusFilter);
  });

  function filter(key: string, value: string) {
    setOffset(0);
    setFilters((current) => ({
      ...current,
      [key]: value || undefined,
      ...(key === "owner_membership_id" ? { unassigned: undefined } : {}),
      ...(key === "unassigned" ? { owner_membership_id: undefined } : {}),
    }));
  }

  async function move(deal: Deal, target: string, before?: string, after?: string) {
    const destination = board.data?.columns.find((column) => column.stage.id === target)?.stage;
    if (
      !destination ||
      destination.is_closed ||
      deal.closed_at ||
      write.isPending ||
      !hasPermission("crm:deals:move_stage")
    ) {
      return;
    }
    setOptimistic({ deal, target, before, after });
    try {
      await write.mutateAsync({
        path: `/deals/${deal.id}/move-stage`,
        method: "POST",
        body: {
          target_stage_id: target,
          expected_version: deal.version,
          before_deal_id: before,
          after_deal_id: after,
        },
      });
      setNotice(`${deal.title} moved to ${destination.name}.`);
    } catch {
      setNotice("");
    } finally {
      setOptimistic(null);
    }
  }

  async function download() {
    setExportError(null);
    try {
      const contents = await exportDeals(params);
      const url = URL.createObjectURL(new Blob([contents], { type: "text/csv;charset=utf-8" }));
      const link = document.createElement("a");
      link.href = url;
      link.download = "crm_deals.csv";
      link.click();
      URL.revokeObjectURL(url);
    } catch (error) {
      setExportError(error);
    }
  }

  const listColumns: DataTableColumn<Deal>[] = [
    {
      key: "deal",
      header: "Deal",
      cell: (deal) => (
        <Link className="font-medium text-primary hover:underline" href={`/crm/deals/${deal.id}`}>
          {deal.title}
        </Link>
      ),
    },
    {
      key: "stage",
      header: "Stage",
      cell: (deal) => {
        const matchedStage = pipelines.data
          ?.find((p) => p.id === deal.pipeline_id)
          ?.stages.find((stage) => stage.id === deal.stage_id);
        const variant = matchedStage?.is_closed
          ? matchedStage.is_won
            ? "success"
            : "danger"
          : "secondary";
        return matchedStage ? <Badge variant={variant}>{matchedStage.name}</Badge> : "—";
      },
    },
    {
      key: "amount",
      header: "Amount",
      align: "right",
      className: "tabular-nums whitespace-nowrap",
      cell: (deal) => (
        <span className="font-medium text-foreground">
          {deal.currency} {deal.amount}
        </span>
      ),
    },
    {
      key: "expected_close",
      header: "Expected close",
      className: "tabular-nums whitespace-nowrap text-muted-foreground",
      cell: (deal) => deal.expected_close_date ?? "—",
    },
  ];

  return (
    <div className="space-y-4">
      <PageHeader
        breadcrumbs={
          <Breadcrumbs items={[{ label: "CRM", href: "/crm/leads" }, { label: "Deals" }]} />
        }
        title="Deals"
        description="Track opportunities across your sales pipeline."
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <SegmentedControl
              label="Deal view"
              value={view}
              options={[
                { value: "board", label: "Board" },
                { value: "list", label: "List" },
              ]}
              onValueChange={(nextView) => {
                setView(nextView);
                if (nextView === "board" && picked === "all") {
                  filter("stage_id", "");
                }
              }}
            />
            {hasPermission("crm:deals:create") && (
              <Button asChild>
                <Link href="/crm/deals/new">
                  <Plus className="h-4 w-4" aria-hidden="true" />
                  <span>New deal</span>
                </Link>
              </Button>
            )}
            {hasPermission("crm:deals:export") && (
              <Button variant="outline" onClick={() => void download()}>
                <Download className="h-4 w-4" aria-hidden="true" />
                <span>Export CSV</span>
              </Button>
            )}
          </div>
        }
      />

      <FilterToolbar label="Deal filters">
        <div className="w-full space-y-1 sm:w-48">
          <Label htmlFor={pipelineIdAttr}>Pipeline</Label>
          <Select
            id={pipelineIdAttr}
            value={view === "list" && picked === "all" ? "all" : pipeline?.id ?? ""}
            onChange={(event) => {
              setPicked(event.target.value);
              filter("stage_id", "");
            }}
          >
            {view === "list" && <option value="all">All pipelines</option>}
            {!pipelines.data?.length && <option value="">No pipelines</option>}
            {pipelines.data?.map((p) => (
              <option key={p.id} value={p.id}>
                {p.name}
              </option>
            ))}
          </Select>
        </div>

        <div className="w-full space-y-1 sm:w-44">
          <Label htmlFor={stageIdAttr}>Stage</Label>
          <Select
            id={stageIdAttr}
            value={stageFilter ?? ""}
            onChange={(event) => filter("stage_id", event.target.value)}
          >
            <option value="">All stages</option>
            {(view === "list" && picked === "all"
              ? pipelines.data?.flatMap((p) => p.stages)
              : pipeline?.stages
            )?.map((stage) => (
              <option key={stage.id} value={stage.id}>
                {stage.name}
              </option>
            ))}
          </Select>
        </div>

        <div className="w-full space-y-1 sm:w-52">
          <Label htmlFor={searchIdAttr}>Search</Label>
          <SearchField
            id={searchIdAttr}
            placeholder="Search deals..."
            value={filters.q ?? ""}
            onChange={(event) => filter("q", event.target.value)}
            onClear={filters.q ? () => filter("q", "") : undefined}
          />
        </div>

        <div className="w-full space-y-1 sm:w-44">
          <Label htmlFor={ownerIdAttr}>Owner</Label>
          <Select
            id={ownerIdAttr}
            value={filters.owner_membership_id ?? ""}
            onChange={(event) => filter("owner_membership_id", event.target.value)}
          >
            <option value="">All owners</option>
            {owners.data?.map((owner) => (
              <option key={owner.id} value={owner.id}>
                {owner.display_name}
              </option>
            ))}
          </Select>
        </div>

        {hasPermission("crm:deals:read_all") && (
          <label className="inline-flex min-h-[44px] cursor-pointer items-center gap-2 rounded-md border border-border bg-surface-subtle px-3 text-sm font-medium text-foreground sm:h-9 sm:min-h-0">
            <input
              type="checkbox"
              checked={filters.unassigned === "true"}
              onChange={(event) => filter("unassigned", event.target.checked ? "true" : "")}
              className="h-4 w-4 rounded border-border-strong accent-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
            />
            <span>Unassigned</span>
          </label>
        )}

        <div className="w-full space-y-1 sm:w-40">
          <Label htmlFor={tagIdAttr}>Tag</Label>
          <Select
            id={tagIdAttr}
            value={filters.tag_id ?? ""}
            onChange={(event) => filter("tag_id", event.target.value)}
          >
            <option value="">All tags</option>
            {tags.data?.map((tag) => (
              <option key={tag.id} value={tag.id}>
                {tag.name}
              </option>
            ))}
          </Select>
        </div>

        <div className="w-full space-y-1 sm:w-40">
          <Label htmlFor={statusIdAttr}>Status</Label>
          <Select
            id={statusIdAttr}
            value={statusFilter ?? ""}
            onChange={(event) => filter("status", event.target.value)}
          >
            <option value="">All statuses</option>
            <option value="open">Open</option>
            <option value="won">Won</option>
            <option value="lost">Lost</option>
          </Select>
        </div>
      </FilterToolbar>

      <DealFeedback
        error={
          write.error ??
          exportError ??
          pipelines.error ??
          owners.error ??
          tags.error ??
          (view === "board" ? board.error : list.error)
        }
        reload={() => {
          write.reset();
          void board.refetch();
        }}
      />

      <div role="status" className="sr-only">
        {notice}
      </div>

      {view === "board" && !board.isLoading && columns && columns.length > 0 && (
        <DealAnalyticsStrip columns={columns} />
      )}

      {view === "list" && (
        <section className="space-y-3" aria-label="Deal list">
          <DataTable
            ariaLabel="Deals"
            scrollRegionLabel="Deals list table"
            columns={listColumns}
            rows={list.data?.items ?? []}
            rowKey={(deal) => deal.id}
            loading={list.isLoading}
            emptyState={
              <EmptyState
                icon={<Briefcase className="h-5 w-5" />}
                title="No deals found."
                description="Adjust your active filters or add a new opportunity."
                action={
                  hasPermission("crm:deals:create") ? (
                    <Button asChild size="sm">
                      <Link href="/crm/deals/new">New deal</Link>
                    </Button>
                  ) : undefined
                }
              />
            }
            footer={
              list.data && list.data.meta.total > 0 ? (
                <Pagination
                  total={list.data.meta.total}
                  offset={offset}
                  limit={PAGE_SIZE}
                  visibleCount={list.data.items.length}
                  itemLabel="deals"
                  onOffsetChange={setOffset}
                />
              ) : undefined
            }
          />
        </section>
      )}

      {view === "board" && board.isLoading && (
        <div
          className="flex w-full min-w-0 items-start gap-3 overflow-x-auto pb-3"
          aria-label="Loading Kanban board"
        >
          {Array.from({ length: 4 }, (_, index) => (
            <div
              key={index}
              className="w-72 shrink-0 space-y-3 rounded-lg border border-border bg-card p-3.5 shadow-card"
            >
              <Skeleton className="h-5 w-28" />
              <Skeleton className="h-4 w-36" />
              <Skeleton className="h-24 w-full" />
              <Skeleton className="h-24 w-full" />
            </div>
          ))}
        </div>
      )}

      {view === "board" && !board.isLoading && (
        <div
          className="flex w-full min-w-0 items-start gap-3 overflow-x-auto pb-3"
          role="region"
          aria-label="Kanban board"
          tabIndex={0}
        >
          {columns?.map((column) => (
            <BoardColumn
              key={JSON.stringify([column.stage.id, boardFilters, board.dataUpdatedAt])}
              column={column}
              tenant={tenant}
              pipeline={pipeline!.id}
              filters={boardFilters}
              revision={board.dataUpdatedAt}
              optimistic={optimistic}
              stages={pipeline!.stages}
              dragging={dragging}
              setDragging={setDragging}
              canMove={hasPermission("crm:deals:move_stage")}
              canClose={hasPermission("crm:deals:close")}
              pending={write.isPending}
              move={move}
              close={(deal, outcome) => setClosing({ deal, outcome })}
            />
          ))}
        </div>
      )}

      {closing && pipeline && (
        <DealClose
          deal={closing.deal}
          stages={pipeline.stages}
          outcome={closing.outcome}
          pending={write.isPending}
          close={() => setClosing(null)}
          submit={async (stage, reason) => {
            try {
              await write.mutateAsync({
                path: `/deals/${closing.deal.id}/close`,
                method: "POST",
                body: {
                  target_stage_id: stage,
                  expected_version: closing.deal.version,
                  win_loss_reason: reason,
                },
              });
            } catch {
              // DealFeedback displays the API response.
            } finally {
              setClosing(null);
            }
          }}
        />
      )}
    </div>
  );
}

function BoardColumn({
  column,
  tenant,
  pipeline,
  filters,
  revision,
  stages,
  dragging,
  setDragging,
  canMove,
  canClose,
  pending,
  optimistic,
  move,
  close,
}: {
  column: DealColumn;
  tenant: string | null;
  pipeline: string;
  filters: DealFilters;
  revision: number;
  stages: DealColumn["stage"][];
  dragging: Deal | null;
  setDragging: (deal: Deal | null) => void;
  canMove: boolean;
  canClose: boolean;
  pending: boolean;
  optimistic: { deal: Deal; target: string; before?: string; after?: string } | null;
  move: (deal: Deal, target: string, before?: string, after?: string) => Promise<void>;
  close: (deal: Deal, outcome: "won" | "lost") => void;
}) {
  const { stage } = column;
  const extra = useInfiniteQuery({
    queryKey: ["crm", tenant, "deals", "stage", pipeline, stage.id, filters, revision],
    queryFn: ({ signal, pageParam }) =>
      listDeals(
        {
          ...filters,
          pipeline_id: pipeline,
          stage_id: stage.id,
          sort_by: "kanban_rank",
          sort_dir: "asc",
          offset: pageParam,
          limit: BOARD_SIZE,
        },
        signal
      ),
    initialPageParam: BOARD_SIZE,
    getNextPageParam: (last, _pages, offset) =>
      offset + BOARD_SIZE < last.meta.total ? offset + BOARD_SIZE : undefined,
    enabled: false,
  });

  const loaded = extra.data?.pages.flatMap((page) => page.items) ?? [];
  const all = [...new Map([...column.deals, ...loaded].map((deal) => [deal.id, deal])).values()];
  const cards = optimistic ? all.filter((deal) => deal.id !== optimistic.deal.id) : all;
  if (optimistic?.target === stage.id) {
    const anchor = optimistic.before ?? optimistic.after;
    const index = cards.findIndex((deal) => deal.id === anchor);
    cards.splice(
      index < 0 ? cards.length : index + (optimistic.after ? 1 : 0),
      0,
      optimistic.deal
    );
  }

  const canDrop = canMove && !stage.is_closed && !!dragging && !pending;
  const accentBar = getStageColorBarClass(stage.color, stage.is_closed, stage.is_won);

  return (
    <section
      aria-label={stage.name}
      className={cn(
        "w-72 shrink-0 space-y-3 rounded-lg border border-border bg-card p-3.5 shadow-card transition-colors duration-150",
        canDrop ? "ring-1 ring-primary/40" : undefined
      )}
      onDragOver={(event) => {
        if (canDrop) event.preventDefault();
      }}
      onDrop={(event) => {
        if (canDrop && dragging) {
          event.preventDefault();
          void move(dragging, stage.id);
          setDragging(null);
        }
      }}
    >
      <div className="space-y-1 border-b border-border pb-2.5">
        <div className="flex items-center justify-between gap-2">
          <div className="flex min-w-0 items-center gap-2">
            <span aria-hidden="true" className={cn("h-2.5 w-2.5 shrink-0 rounded-full", accentBar)} />
            <h2 className="type-card-title truncate">{stage.name}</h2>
          </div>
          {stage.is_closed ? (
            <Badge variant={stage.is_won ? "success" : "danger"}>
              {stage.is_won ? "Won" : "Lost"}
            </Badge>
          ) : null}
        </div>
        <div className="type-supporting tabular-nums">
          {stage.probability_pct}% · {column.total_count} {column.total_count === 1 ? "deal" : "deals"}
        </div>
        {column.totals_by_currency.map((total) => (
          <p key={total.currency} className="text-sm font-medium tabular-nums text-foreground">
            {total.currency} {total.total_amount}
          </p>
        ))}
      </div>

      {cards.length === 0 ? (
        <p className="rounded-md border border-dashed border-border bg-surface-subtle px-3 py-4 text-center text-xs text-muted-foreground">
          No deals in this stage
        </p>
      ) : null}

      <div className="space-y-2.5">
        {cards.map((deal, index) => (
          <article
            key={deal.id}
            className="space-y-2.5 rounded-md border border-border bg-surface-subtle p-3 shadow-card transition-[border-color,box-shadow] duration-150 hover:border-border-strong"
            draggable={canMove && !deal.closed_at && !pending}
            onDragStart={(event) => {
              event.dataTransfer.setData("text/plain", deal.id);
              setDragging(deal);
            }}
            onDragEnd={() => setDragging(null)}
            onDrop={(event) => {
              if (canDrop && dragging && dragging.id !== deal.id) {
                event.preventDefault();
                event.stopPropagation();
                void move(dragging, stage.id, deal.id);
                setDragging(null);
              }
            }}
          >
            <div className="space-y-1">
              <Link
                className="block break-words text-sm font-medium text-primary hover:underline"
                href={`/crm/deals/${deal.id}`}
              >
                {deal.title}
              </Link>
              <p className="text-sm font-medium tabular-nums text-foreground">
                {deal.currency} {deal.amount}
                {deal.expected_close_date ? (
                  <span className="font-normal text-muted-foreground">
                    {" "}
                    · {deal.expected_close_date}
                  </span>
                ) : null}
              </p>
            </div>

            <CardReferences deal={deal} />

            {canMove && !deal.closed_at && (
              <div className="space-y-1.5 border-t border-border pt-2">
                <Select
                  aria-label={`Move ${deal.title} to stage`}
                  value=""
                  disabled={pending}
                  onChange={(event) => void move(deal, event.target.value)}
                >
                  <option value="">Move to stage…</option>
                  {stages
                    .filter((candidate) => !candidate.is_closed && candidate.id !== stage.id)
                    .map((candidate) => (
                      <option key={candidate.id} value={candidate.id}>
                        {candidate.name}
                      </option>
                    ))}
                </Select>
                <div className="flex flex-wrap gap-1.5">
                  <Button
                    size="sm"
                    variant="outline"
                    disabled={pending || index === 0}
                    onClick={() => void move(deal, stage.id, cards[index - 1]?.id)}
                    className="flex-1"
                  >
                    <ArrowUp className="h-3.5 w-3.5" aria-hidden="true" />
                    <span>Move up</span>
                  </Button>
                  <Button
                    size="sm"
                    variant="outline"
                    disabled={pending || index === cards.length - 1}
                    onClick={() => void move(deal, stage.id, undefined, cards[index + 1]?.id)}
                    className="flex-1"
                  >
                    <ArrowDown className="h-3.5 w-3.5" aria-hidden="true" />
                    <span>Move down</span>
                  </Button>
                </div>
              </div>
            )}

            {canClose && !deal.closed_at && (
              <div className="flex flex-wrap gap-1.5">
                {stages.some((s) => s.is_closed && s.is_won) && (
                  <Button
                    size="sm"
                    variant="outline"
                    disabled={pending}
                    onClick={() => close(deal, "won")}
                    className="flex-1"
                  >
                    Close Won
                  </Button>
                )}
                {stages.some((s) => s.is_closed && !s.is_won) && (
                  <Button
                    size="sm"
                    variant="outline"
                    disabled={pending}
                    onClick={() => close(deal, "lost")}
                    className="flex-1"
                  >
                    Close Lost
                  </Button>
                )}
              </div>
            )}
          </article>
        ))}
      </div>

      <DealFeedback error={extra.error} />

      {all.length < column.total_count && (!extra.data || extra.hasNextPage) && (
        <Button
          variant="outline"
          size="sm"
          className="w-full"
          disabled={extra.isFetching}
          onClick={() => void extra.fetchNextPage()}
        >
          Load more ({column.total_count - all.length})
        </Button>
      )}
    </section>
  );
}

function CardReferences({ deal }: { deal: Deal }) {
  const { hasPermission } = useAuth();
  const account = useAccount(deal.account_id ?? "", hasPermission("crm:accounts:read"));
  const owners = useCrmOwners();
  const tags = useEntityTags("deal", deal.id);
  const owner = owners.data?.find((item) => item.id === deal.owner_membership_id);

  if (!account.data && !owner && !tags.data?.length) return null;

  return (
    <div className="space-y-1 text-xs text-muted-foreground">
      {account.data && <p className="truncate font-medium text-foreground">{account.data.name}</p>}
      {owner && <p className="truncate">{owner.display_name}</p>}
      {!!tags.data?.length && (
        <ul aria-label="Tags" className="flex flex-wrap gap-1 pt-0.5">
          {tags.data.map((tag) => (
            <li key={tag.id}>
              <Badge variant="outline" className="px-2 py-0 text-[11px]">
                {tag.name}
              </Badge>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
