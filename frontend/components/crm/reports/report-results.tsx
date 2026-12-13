import type { ReactNode } from "react";

import { Badge } from "@/components/ui/badge";
import { DataTable } from "@/components/ui/data-table";
import { EmptyState } from "@/components/ui/empty-state";
import type {
  CurrencyAmount,
  DealOutcome,
  EngagementReport,
  FunnelReport,
  FunnelStage,
  OverviewReport,
  SourceBucket,
} from "@/types/crm-reports";

const outcomeLabels: Record<DealOutcome, string> = {
  open: "Open",
  won: "Closed won",
  lost: "Closed lost",
};
const number = new Intl.NumberFormat("en");

function percent(value: string | null) {
  return value === null ? "N/A" : `${value}%`;
}

function Metrics({ values }: { values: [string, number | string][] }) {
  return (
    <dl className="grid grid-cols-2 gap-px overflow-hidden rounded-md border border-border bg-border sm:grid-cols-[repeat(auto-fit,minmax(9rem,1fr))]">
      {values.map(([label, value]) => (
        <div key={label} className="min-w-0 bg-surface-subtle p-3">
          <dt className="type-supporting">{label}</dt>
          <dd className="type-kpi mt-0.5 break-words">{typeof value === "number" ? number.format(value) : value}</dd>
        </div>
      ))}
    </dl>
  );
}

function ReportSection({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section aria-label={title} className="space-y-3">
      <h3 className="type-card-title">{title}</h3>
      {children}
    </section>
  );
}

function Money({ amount, currency }: CurrencyAmount) {
  return <span className="break-all tabular-nums">{currency} {amount}</span>;
}

export function OverviewResults({ report }: { report: OverviewReport }) {
  const { leads, deals } = report;
  return (
    <div className="space-y-5">
      {leads ? (
        <ReportSection title="Leads">
          <Metrics values={[
            ["Leads created in range", leads.lead_count],
            ["Cohort conversions by cutoff", leads.converted_count],
            ["Cohort conversion rate", percent(leads.conversion_rate_pct)],
          ]} />
          {leads.lead_count === 0 ? <EmptyState title="No leads in this date range" /> : null}
        </ReportSection>
      ) : null}
      {deals ? (
        <ReportSection title="Deals">
          <Metrics values={[
            ["Deals created in range", deals.deal_count],
            ["Still open from this range", deals.open_count],
            ["Won in range", deals.won_count],
            ["Lost in range", deals.lost_count],
            ["Win rate", percent(deals.win_rate_pct)],
          ]} />
          {deals.deal_count + deals.won_count + deals.lost_count === 0 ? (
            <EmptyState title="No deals created or closed in this date range" />
          ) : null}
          {deals.amounts.length ? (
            <DataTable
              ariaLabel="Deal values by outcome and currency"
              minWidthClassName="min-w-[19rem]"
              rows={deals.amounts}
              rowKey={(row) => `${row.outcome}:${row.currency}`}
              columns={[
                { key: "outcome", header: "Outcome", cell: (row) => outcomeLabels[row.outcome] },
                { key: "deals", header: "Deals", align: "right", cell: (row) => number.format(row.deal_count) },
                { key: "value", header: "Deal value", align: "right", cell: (row) => <Money {...row} /> },
              ]}
            />
          ) : null}
        </ReportSection>
      ) : null}
    </div>
  );
}

function CountBar({ count, max }: { count: number; max: number }) {
  return (
    <div className="min-w-[4.5rem] space-y-1 text-right tabular-nums">
      <span>{number.format(count)}</span>
      <div className="h-2 overflow-hidden rounded-full bg-surface-hover" aria-hidden="true">
        <div className="h-full rounded-full bg-teal" style={{ width: `${(count / max) * 100}%` }} />
      </div>
    </div>
  );
}

const outcomeVariants = { open: "secondary", won: "success", lost: "danger" } as const;

export function FunnelResults({ report }: { report: FunnelReport }) {
  const max = report.stages.reduce((highest, row) => Math.max(highest, row.deal_count), 0);
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        <h3 className="type-card-title break-words">Current stage distribution</h3>
        {report.archived ? <Badge variant="outline">Archived pipeline</Badge> : null}
      </div>
      {max === 0 ? (
        <EmptyState title="No deals in this pipeline for the selected date range" />
      ) : null}
      {report.stages.length ? (
        <DataTable<FunnelStage>
          ariaLabel="Deal count by current stage"
          minWidthClassName="min-w-[32rem]"
          rows={report.stages}
          rowKey={(stage) => stage.stage_id}
          columns={[
            { key: "stage", header: "Stage", cell: (stage) => <span className="break-words">{stage.stage_label}</span> },
            {
              key: "outcome", header: "Outcome",
              cell: (stage) => <Badge variant={outcomeVariants[stage.outcome]}>{outcomeLabels[stage.outcome]}</Badge>,
            },
            { key: "count", header: "Deal count", align: "right", cell: (stage) => <CountBar count={stage.deal_count} max={Math.max(max, 1)} /> },
            {
              key: "amounts", header: "Deal value by currency", align: "right",
              cell: (stage) => stage.amounts.length ? (
                <ul className="space-y-1">
                  {stage.amounts.map((amount) => <li key={amount.currency}><Money {...amount} /></li>)}
                </ul>
              ) : <span aria-label="No deal value">—</span>,
            },
          ]}
        />
      ) : null}
    </div>
  );
}

export function SourceResults({ items }: { items: SourceBucket[] }) {
  const max = items.reduce((highest, row) => Math.max(highest, row.lead_count), 1);
  return (
    <DataTable
      ariaLabel="Lead count and conversions by acquisition source"
      minWidthClassName="min-w-[26rem]"
      rows={items}
      rowKey={(row) => row.source_id ?? row.bucket}
      emptyState={<EmptyState title="No lead sources match the current filters" />}
      columns={[
        { key: "source", header: "Source", cell: (row) => <span className="break-words">{row.source_label}</span> },
        { key: "count", header: "Leads", align: "right", cell: (row) => <CountBar count={row.lead_count} max={max} /> },
        { key: "converted", header: "Converted by cutoff", align: "right", cell: (row) => number.format(row.converted_count) },
        { key: "rate", header: "Conversion rate", align: "right", cell: (row) => percent(row.conversion_rate_pct) },
      ]}
    />
  );
}

const activityLabels = { call: "Calls", email: "Emails", meeting: "Meetings", demo: "Demos", log: "Other logs" };

export function EngagementResults({ report }: { report: EngagementReport }) {
  const { tasks, activities } = report;
  return (
    <div className="space-y-5">
      {tasks ? (
        <ReportSection title="Tasks">
          <Metrics values={[
            ["Completed in range", tasks.completed_count],
            ["Open now", tasks.open_now_count],
            ["Overdue now", tasks.overdue_now_count],
          ]} />
          {tasks.completed_count + tasks.open_now_count === 0 ? <EmptyState title="No tasks to report" /> : null}
        </ReportSection>
      ) : null}
      {activities ? (
        <ReportSection title="Logged activities">
          {activities.activity_count === 0 ? <EmptyState title="No activities logged in this date range" /> : (
            <>
              <Metrics values={[["Activities logged in range", activities.activity_count]]} />
              <DataTable
                ariaLabel="Logged activities by type"
                minWidthClassName="min-w-0"
                rows={activities.by_type}
                rowKey={(row) => row.activity_type}
                columns={[
                  { key: "type", header: "Activity type", cell: (row) => activityLabels[row.activity_type] },
                  { key: "count", header: "Logged in range", align: "right", cell: (row) => number.format(row.count) },
                ]}
              />
            </>
          )}
        </ReportSection>
      ) : null}
    </div>
  );
}
