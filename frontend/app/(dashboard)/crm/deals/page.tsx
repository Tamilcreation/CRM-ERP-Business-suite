"use client";

import Link from "next/link";
import { useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { CrmRouteGuard } from "@/components/crm/crm-route-guard";
import { DealClose } from "@/components/crm/deal-close";
import { DealFeedback } from "@/components/crm/deal-feedback";
import { PageHeader } from "@/components/layout/page-header";
import { Button } from "@/components/ui/button";
import { useAuth } from "@/hooks/use-auth";
import { useAccount, useActiveTenantId, useCrmOwners, useCrmTags, useEntityTags } from "@/hooks/use-crm";
import { useCrmWrite, usePipelines } from "@/hooks/use-deals";
import { exportDeals, getBoard, listDeals, type Deal, type DealColumn, type DealFilters } from "@/services/deals";

const PAGE_SIZE = 25;
const BOARD_SIZE = 20;

export default function DealsPage() {
  const tenant = useActiveTenantId();
  return <CrmRouteGuard title="Deals" permission="crm:deals:read" alternativePermission="crm:deals:read_all">
    <Deals key={tenant} />
  </CrmRouteGuard>;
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
  const pipeline = pipelines.data?.find((p) => p.id === picked) ?? pipelines.data?.[0];
  const params = { ...filters, pipeline_id: view === "list" && picked === "all" ? undefined : pipeline?.id };
  const { stage_id: stageFilter, status: statusFilter, ...boardFilters } = filters;
  const list = useQuery({
    queryKey: ["crm", tenant, "deals", params, offset],
    queryFn: ({ signal }) => listDeals({ ...params, offset, limit: PAGE_SIZE }, signal),
    enabled: Boolean(tenant && view === "list"),
  });
  const board = useQuery({
    queryKey: ["crm", tenant, "kanban", pipeline?.id, boardFilters],
    queryFn: ({ signal }) => getBoard(pipeline!.id, { ...boardFilters, per_stage_limit: BOARD_SIZE }, signal),
    enabled: Boolean(tenant && pipeline && view === "board"),
  });
  const columns = board.data?.columns.filter(({ stage }) => {
    const outcome = stage.is_closed ? stage.is_won ? "won" : "lost" : "open";
    return (!stageFilter || stage.id === stageFilter) && (!statusFilter || outcome === statusFilter);
  });
  const [optimistic, setOptimistic] = useState<{ deal: Deal; target: string; before?: string; after?: string } | null>(null);

  function filter(key: string, value: string) {
    setOffset(0);
    setFilters((current) => ({ ...current, [key]: value || undefined,
      ...(key === "owner_membership_id" ? { unassigned: undefined } : {}),
      ...(key === "unassigned" ? { owner_membership_id: undefined } : {}),
    }));
  }

  async function move(deal: Deal, target: string, before?: string, after?: string) {
    const destination = board.data?.columns.find((column) => column.stage.id === target)?.stage;
    if (!destination || destination.is_closed || deal.closed_at || write.isPending || !hasPermission("crm:deals:move_stage")) return;
    setOptimistic({ deal, target, before, after });
    try {
      await write.mutateAsync({ path: `/deals/${deal.id}/move-stage`, method: "POST", body: {
        target_stage_id: target, expected_version: deal.version, before_deal_id: before, after_deal_id: after,
      } });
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

  return <div className="space-y-4">
    <PageHeader title="Deals" description="Track opportunities across your sales pipeline." />
    <div className="flex flex-wrap gap-2">
      <div role="group" aria-label="Deal view" className="inline-flex items-center gap-0.5 rounded-md border bg-muted p-0.5">
        <Button size="sm" variant="ghost" aria-pressed={view === "board"}
          className="aria-pressed:bg-background aria-pressed:text-foreground aria-pressed:shadow-sm"
          onClick={() => { setView("board"); if (picked === "all") filter("stage_id", ""); }}>Board</Button>
        <Button size="sm" variant="ghost" aria-pressed={view === "list"}
          className="aria-pressed:bg-background aria-pressed:text-foreground aria-pressed:shadow-sm"
          onClick={() => setView("list")}>List</Button>
      </div>
      {hasPermission("crm:deals:create") && <Button asChild><Link href="/crm/deals/new">New deal</Link></Button>}
      {hasPermission("crm:deals:export") && <Button variant="outline" onClick={() => void download()}>Export CSV</Button>}
    </div>
    <div className="crm-surface flex min-w-0 flex-wrap items-end gap-3 [&_input[type=search]]:max-w-full [&_label]:min-w-0 [&_label]:max-w-full [&_select]:max-w-full">
      <label>Pipeline <select className="crm-select" value={view === "list" && picked === "all" ? "all" : pipeline?.id ?? ""} onChange={(event) => { setPicked(event.target.value); filter("stage_id", ""); }}>
        {view === "list" && <option value="all">All pipelines</option>}
        {!pipelines.data?.length && <option value="">No pipelines</option>}
        {pipelines.data?.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
      </select></label>
      <label>Stage <select className="crm-select" value={stageFilter ?? ""} onChange={(event) => filter("stage_id", event.target.value)}>
        <option value="">All stages</option>
        {(view === "list" && picked === "all" ? pipelines.data?.flatMap((p) => p.stages) : pipeline?.stages)?.map((stage) => <option key={stage.id} value={stage.id}>{stage.name}</option>)}
      </select></label>
      <label>Search <input className="crm-select" type="search" value={filters.q ?? ""} onChange={(event) => filter("q", event.target.value)} /></label>
      <label>Owner <select className="crm-select" value={filters.owner_membership_id ?? ""} onChange={(event) => filter("owner_membership_id", event.target.value)}>
        <option value="">All owners</option>
        {owners.data?.map((owner) => <option key={owner.id} value={owner.id}>{owner.display_name}</option>)}
      </select></label>
      {hasPermission("crm:deals:read_all") && <label><input type="checkbox" checked={filters.unassigned === "true"} onChange={(event) => filter("unassigned", event.target.checked ? "true" : "")} /> Unassigned</label>}
      <label>Tag <select className="crm-select" value={filters.tag_id ?? ""} onChange={(event) => filter("tag_id", event.target.value)}>
        <option value="">All tags</option>
        {tags.data?.map((tag) => <option key={tag.id} value={tag.id}>{tag.name}</option>)}
      </select></label>
      <label>Status <select className="crm-select" value={statusFilter ?? ""} onChange={(event) => filter("status", event.target.value)}>
        <option value="">All statuses</option><option value="open">Open</option><option value="won">Won</option><option value="lost">Lost</option>
      </select></label>
    </div>
    <DealFeedback error={write.error ?? exportError ?? pipelines.error ?? owners.error ?? tags.error ?? (view === "board" ? board.error : list.error)}
      reload={() => { write.reset(); void board.refetch(); }} />
    <div role="status" className="sr-only">{notice}</div>
    {view === "list" && <section className="crm-surface space-y-3" aria-label="Deal list">
      <div className="overflow-x-auto">
        <table className="w-full min-w-[36rem] text-left">
          <thead><tr><th>Deal</th><th>Stage</th><th>Amount</th><th>Expected close</th></tr></thead>
          <tbody>{list.data?.items.map((deal) => <tr key={deal.id}>
            <td><Link className="underline" href={`/crm/deals/${deal.id}`}>{deal.title}</Link></td>
            <td>{pipelines.data?.find((p) => p.id === deal.pipeline_id)?.stages.find((stage) => stage.id === deal.stage_id)?.name}</td>
            <td>{deal.currency} {deal.amount}</td><td>{deal.expected_close_date}</td>
          </tr>)}</tbody>
        </table>
      </div>
      {list.isLoading ? <p>Loading deals…</p> : list.data?.meta.total === 0 && <p>No deals found.</p>}
      <Button variant="outline" disabled={offset === 0} onClick={() => setOffset(offset - PAGE_SIZE)}>Previous</Button>{" "}
      <Button variant="outline" disabled={offset + PAGE_SIZE >= (list.data?.meta.total ?? 0)} onClick={() => setOffset(offset + PAGE_SIZE)}>Next</Button>
    </section>}
    {view === "board" && board.isLoading && <p>Loading deals…</p>}
    {view === "board" && <div className="flex w-full min-w-0 items-start gap-3 overflow-x-auto pb-3" role="region" aria-label="Kanban board" tabIndex={0}>
      {columns?.map((column) => <BoardColumn key={JSON.stringify([column.stage.id, boardFilters, board.dataUpdatedAt])}
        column={column} tenant={tenant} pipeline={pipeline!.id} filters={boardFilters} revision={board.dataUpdatedAt} optimistic={optimistic}
        stages={pipeline!.stages} dragging={dragging} setDragging={setDragging}
        canMove={hasPermission("crm:deals:move_stage")} canClose={hasPermission("crm:deals:close")}
        pending={write.isPending} move={move} close={(deal, outcome) => setClosing({deal, outcome})} />)}
    </div>}
    {closing && pipeline && <DealClose deal={closing.deal} stages={pipeline.stages} outcome={closing.outcome} pending={write.isPending}
      close={() => setClosing(null)} submit={async (stage, reason) => {
        try {
          await write.mutateAsync({ path: `/deals/${closing.deal.id}/close`, method: "POST", body: {
            target_stage_id: stage, expected_version: closing.deal.version, win_loss_reason: reason,
          } });
        } catch {
          // DealFeedback displays the API response.
        } finally {
          setClosing(null);
        }
      }} />}
  </div>;
}

function BoardColumn({ column, tenant, pipeline, filters, revision, stages, dragging, setDragging, canMove, canClose, pending, optimistic, move, close }: {
  column: DealColumn; tenant: string | null; pipeline: string; filters: DealFilters; revision: number;
  stages: DealColumn["stage"][]; dragging: Deal | null; setDragging: (deal: Deal | null) => void;
  canMove: boolean; canClose: boolean; pending: boolean;
  optimistic: { deal: Deal; target: string; before?: string; after?: string } | null;
  move: (deal: Deal, target: string, before?: string, after?: string) => Promise<void>;
  close: (deal: Deal, outcome: "won" | "lost") => void;
}) {
  const { stage } = column;
  const extra = useInfiniteQuery({
    queryKey: ["crm", tenant, "deals", "stage", pipeline, stage.id, filters, revision],
    queryFn: ({ signal, pageParam }) => listDeals({
      ...filters, pipeline_id: pipeline, stage_id: stage.id, sort_by: "kanban_rank",
      sort_dir: "asc", offset: pageParam, limit: BOARD_SIZE,
    }, signal),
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
    cards.splice(index < 0 ? cards.length : index + (optimistic.after ? 1 : 0), 0, optimistic.deal);
  }

  const canDrop = canMove && !stage.is_closed && !!dragging && !pending;
  return <section aria-label={stage.name} className="crm-surface w-72 shrink-0 space-y-3"
    onDragOver={(event) => { if (canDrop) event.preventDefault(); }}
    onDrop={(event) => { if (canDrop && dragging) { event.preventDefault(); void move(dragging, stage.id); setDragging(null); } }}>
    <h2 className="font-semibold">{stage.name}</h2>
    <div className="text-sm">{stage.probability_pct}% · {column.total_count} {column.total_count === 1 ? "deal" : "deals"}</div>
    {column.totals_by_currency.map((total) => <p key={total.currency} className="text-sm">{total.currency} {total.total_amount}</p>)}
    {cards.map((deal, index) => <article key={deal.id} className="crm-panel space-y-2" draggable={canMove && !deal.closed_at && !pending}
      onDragStart={(event) => { event.dataTransfer.setData("text/plain", deal.id); setDragging(deal); }}
      onDragEnd={() => setDragging(null)}
      onDrop={(event) => { if (canDrop && dragging && dragging.id !== deal.id) {
        event.preventDefault(); event.stopPropagation(); void move(dragging, stage.id, deal.id); setDragging(null);
      } }}>
      <Link className="break-words font-medium underline" href={`/crm/deals/${deal.id}`}>{deal.title}</Link>
      <p className="text-sm">{deal.currency} {deal.amount}{deal.expected_close_date && ` · ${deal.expected_close_date}`}</p>
      <CardReferences deal={deal} />
      {canMove && !deal.closed_at && <div className="space-y-1">
        <select className="crm-select w-full" aria-label={`Move ${deal.title} to stage`} value="" disabled={pending}
          onChange={(event) => void move(deal, event.target.value)}>
          <option value="">Move to stage…</option>
          {stages.filter((candidate) => !candidate.is_closed && candidate.id !== stage.id).map((candidate) =>
            <option key={candidate.id} value={candidate.id}>{candidate.name}</option>)}
        </select>
        <Button size="sm" variant="outline" disabled={pending || index === 0} onClick={() => void move(deal, stage.id, cards[index - 1]?.id)}>Move up</Button>{" "}
        <Button size="sm" variant="outline" disabled={pending || index === cards.length - 1} onClick={() => void move(deal, stage.id, undefined, cards[index + 1]?.id)}>Move down</Button>
      </div>}
      {canClose && !deal.closed_at && <div className="flex flex-wrap gap-2">
        {stages.some((s) => s.is_closed && s.is_won) && <Button size="sm" variant="outline" disabled={pending} onClick={() => close(deal, "won")}>Close Won</Button>}
        {stages.some((s) => s.is_closed && !s.is_won) && <Button size="sm" variant="outline" disabled={pending} onClick={() => close(deal, "lost")}>Close Lost</Button>}
      </div>}
    </article>)}
    <DealFeedback error={extra.error} />
    {all.length < column.total_count && (!extra.data || extra.hasNextPage) && <Button variant="outline" disabled={extra.isFetching} onClick={() => void extra.fetchNextPage()}>Load more ({column.total_count - all.length})</Button>}
  </section>;
}



function CardReferences({ deal }: { deal: Deal }) {
  const { hasPermission } = useAuth();
  const account = useAccount(deal.account_id ?? "",
    hasPermission("crm:accounts:read"));
  const owners = useCrmOwners();
  const tags = useEntityTags("deal", deal.id);
  const owner = owners.data?.find((item) => item.id === deal.owner_membership_id);
  return <>
    {account.data && <p className="text-sm">{account.data.name}</p>}
    {owner && <p className="text-sm">{owner.display_name}</p>}
    {!!tags.data?.length && <ul aria-label="Tags" className="flex flex-wrap gap-1">
      {tags.data.map((tag) => <li key={tag.id} className="rounded border px-1 text-xs">{tag.name}</li>)}
    </ul>}
  </>;
}
