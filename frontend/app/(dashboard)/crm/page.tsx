"use client";

import { useId, useState, type FormEvent, type ReactNode } from "react";

import { CrmAccessDenied } from "@/components/crm/access-denied";
import { ReportPanel, ReportSkeleton } from "@/components/crm/reports/report-panel";
import {
  EngagementResults, FunnelResults, OverviewResults, SourceResults,
} from "@/components/crm/reports/report-results";
import { PageHeader } from "@/components/layout/page-header";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { DateInput } from "@/components/ui/date-input";
import { EmptyState } from "@/components/ui/empty-state";
import { ErrorState } from "@/components/ui/error-state";
import { FilterToolbar } from "@/components/ui/filter-toolbar";
import { Label } from "@/components/ui/label";
import { Pagination } from "@/components/ui/pagination";
import { Select } from "@/components/ui/select";
import { useAuth } from "@/hooks/use-auth";
import {
  useCrmReport, useReportOrganizationSwitch, useReportPipelines, useReportSources, type ReportScope,
} from "@/hooks/use-crm-reports";
import {
  defaultReportDates, reportAccess, REPORT_READ, reportWindow, shiftUtcDate, type ReportDateSelection,
} from "@/lib/crm-reports";
import type { ReportDates } from "@/types/crm-reports";

const PAGE_SIZE = 25;

function ReportsHeader() {
  return (
    <PageHeader
      title="CRM Reports"
      breadcrumbs={<Breadcrumbs items={[{ label: "CRM" }, { label: "Reports" }]} />}
    />
  );
}

function ReportRange({ initial, onApply }: {
  initial: ReportDateSelection;
  onApply: (selection: ReportDateSelection) => void;
}) {
  const [draft, setDraft] = useState(initial);
  const today = new Date().toISOString().slice(0, 10);
  function apply(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    onApply(draft);
  }
  const lastInRange = /^\d{4}-\d{2}-\d{2}$/.test(draft.from) ? shiftUtcDate(draft.from, 365) : today;
  const throughMax = lastInRange < today ? lastInRange : today;
  return (
    <form onSubmit={apply}>
      <FilterToolbar label="Report date filters" actions={<Button type="submit">Apply dates</Button>}>
        <label className="type-label flex flex-[1_1_9rem] flex-col gap-1.5">
          From
          <DateInput value={draft.from} required max={today}
            aria-describedby="report-utc-note" onChange={(event) => setDraft({ ...draft, from: event.target.value })} />
        </label>
        <label className="type-label flex flex-[1_1_9rem] flex-col gap-1.5">
          Through
          <DateInput value={draft.through} required min={draft.from || undefined} max={throughMax}
            aria-describedby="report-utc-note" onChange={(event) => setDraft({ ...draft, through: event.target.value })} />
        </label>
        <p id="report-utc-note" className="type-supporting flex-[1_1_10rem] self-center">
          Dates are UTC. The Through date is included. Select up to 366 days.
        </p>
      </FilterToolbar>
    </form>
  );
}

function DefinitionSelect({ label, value, onChange, disabled, children }: {
  label: string;
  value: string;
  onChange: (value: string) => void;
  disabled: boolean;
  children: ReactNode;
}) {
  const id = useId();
  return (
    <div className="w-full space-y-1.5 sm:w-60">
      <Label htmlFor={id}>{label}</Label>
      <Select id={id} value={value} disabled={disabled} onChange={(event) => onChange(event.target.value)}>
        {children}
      </Select>
    </div>
  );
}

type ReportContext = { scope: ReportScope; dates: ReportDates; canExport: boolean };

function PipelinePanel({ scope, dates, canExport }: ReportContext) {
  const definitions = useReportPipelines(scope, true);
  const pipelines = definitions.data ?? [];
  const [selected, setSelected] = useState("");
  const pipeline = pipelines.find((item) => item.id === selected)
    ?? pipelines.find((item) => item.is_default) ?? pipelines[0];
  const filters = { ...dates, pipeline_id: pipeline?.id ?? "" };
  const query = useCrmReport(scope, "pipeline-funnel", filters, Boolean(pipeline));
  const unavailable = definitions.isError ? (
    <ErrorState title="" message={definitions.error.message} onRetry={() => void definitions.refetch()} />
  ) : !definitions.data ? <ReportSkeleton title="pipelines" /> : !pipeline ? (
    <EmptyState title="No pipelines available" />
  ) : null;
  return (
    <ReportPanel
      scope={scope}
      kind="pipeline-funnel"
      title="Pipeline funnel"
      query={query}
      csvFilters={canExport && pipeline ? filters : undefined}
      unavailable={unavailable}
      controls={<DefinitionSelect label="Pipeline" value={filters.pipeline_id} onChange={setSelected} disabled={!pipeline || definitions.isError}>
        {!pipeline ? <option value="">Select a pipeline</option> : null}
        {pipelines.map((item) => <option key={item.id} value={item.id}>{item.name}{item.is_active ? "" : " (archived)"}</option>)}
      </DefinitionSelect>}
    >
      {(report) => <FunnelResults report={report} />}
    </ReportPanel>
  );
}

function SourcesPanel({ scope, dates, canExport, offset, setOffset }: ReportContext & {
  offset: number;
  setOffset: (offset: number) => void;
}) {
  const definitions = useReportSources(scope, true);
  const [source, setSource] = useState("");
  const filters = { ...dates, source_id: source || undefined };
  const query = useCrmReport(scope, "lead-sources", { ...filters, limit: PAGE_SIZE, offset }, true);
  return (
    <ReportPanel
      scope={scope}
      kind="lead-sources"
      title="Lead sources"
      query={query}
      csvFilters={canExport ? filters : undefined}
      controls={<>
        <DefinitionSelect
          label="Lead source"
          value={source}
          onChange={(value) => { setSource(value); setOffset(0); }}
          disabled={!definitions.data || definitions.isError}
        >
          <option value="">All sources</option>
          {definitions.data?.map((item) => <option key={item.id} value={item.id}>{item.name}{item.is_active ? "" : " (inactive)"}</option>)}
        </DefinitionSelect>
        {definitions.isError ? (
          <ErrorState title="" message={definitions.error.message} onRetry={() => void definitions.refetch()} className="w-full" />
        ) : null}
      </>}
    >
      {(report) => <>
        <SourceResults items={report.items} />
        {report.meta.total > report.meta.limit || report.meta.offset > 0 ? (
          <Pagination
            total={report.meta.total}
            offset={report.meta.offset}
            limit={report.meta.limit}
            visibleCount={report.items.length}
            itemLabel="source buckets"
            onOffsetChange={setOffset}
          />
        ) : null}
      </>}
    </ReportPanel>
  );
}

function ReportsWorkspace({ scope, access }: { scope: ReportScope; access: ReturnType<typeof reportAccess> }) {
  const [dates, setDates] = useState(defaultReportDates);
  const [offset, setOffset] = useState(0);
  const filters = reportWindow(dates);
  const overview = useCrmReport(scope, "overview", filters, access.leads || access.deals);
  const engagement = useCrmReport(scope, "engagement", filters, access.engagement);
  const panel = { scope, dates: filters, canExport: access.canExport };
  return (
    <div className="min-w-0 space-y-5">
      <ReportsHeader />
      <ReportRange initial={dates} onApply={(selection) => { setDates(selection); setOffset(0); }} />
      {access.leads || access.deals ? (
        <ReportPanel scope={scope} kind="overview" title="Overview" query={overview}
          csvFilters={access.canExport ? filters : undefined}>
          {(report) => <OverviewResults report={report} />}
        </ReportPanel>
      ) : null}
      {access.deals ? <PipelinePanel {...panel} /> : null}
      {access.leads ? <SourcesPanel {...panel} offset={offset} setOffset={setOffset} /> : null}
      {access.engagement ? (
        <ReportPanel scope={scope} kind="engagement" title="Engagement" query={engagement}
          csvFilters={access.canExport ? filters : undefined}>
          {(report) => <EngagementResults report={report} />}
        </ReportPanel>
      ) : null}
    </div>
  );
}

export default function CrmReportsPage() {
  const { context, isLoading } = useAuth();
  const switching = useReportOrganizationSwitch();
  const organization = context?.active_organization;
  const access = reportAccess(context);
  if (switching || isLoading) {
    return <div className="space-y-5"><ReportsHeader /><Card className="p-5"><ReportSkeleton title="reports" /></Card></div>;
  }
  if (!context || !organization || !access.allowed) {
    return <CrmAccessDenied title="CRM Reports" requiredPermission={`${REPORT_READ} + a CRM reporting domain read`} />;
  }
  const scope = {
    organizationId: organization.id,
    membershipId: organization.membership_id,
    sessionId: context.session_id,
  };
  return <ReportsWorkspace key={`${scope.sessionId}:${scope.organizationId}:${scope.membershipId}`} scope={scope} access={access} />;
}
