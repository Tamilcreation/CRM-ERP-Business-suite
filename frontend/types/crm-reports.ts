import type { ActivityType } from "@/types/crm-work";

export interface ReportDates {
  start_date: string;
  end_date_exclusive: string;
}

interface ReportRead extends ReportDates {
  as_of: string;
}

export type DealOutcome = "open" | "won" | "lost";

export interface CurrencyAmount {
  currency: string;
  deal_count: number;
  amount: string;
}

export interface OverviewReport extends ReportRead {
  leads: {
    lead_count: number;
    converted_count: number;
    conversion_rate_pct: string | null;
  } | null;
  deals: {
    deal_count: number;
    open_count: number;
    won_count: number;
    lost_count: number;
    win_rate_pct: string | null;
    amounts: (CurrencyAmount & { outcome: DealOutcome })[];
  } | null;
}

export interface FunnelStage {
  stage_id: string;
  stage_label: string;
  position: number;
  outcome: DealOutcome;
  deal_count: number;
  amounts: CurrencyAmount[];
}

export interface FunnelReport extends ReportRead {
  pipeline_id: string;
  pipeline_label: string;
  archived: boolean;
  stages: FunnelStage[];
}

export interface SourceBucket {
  source_id: string | null;
  bucket: "source" | "no_source" | "unavailable_source";
  source_label: string;
  lead_count: number;
  converted_count: number;
  conversion_rate_pct: string | null;
}

export interface SourcesReport extends ReportRead {
  items: SourceBucket[];
  meta: { limit: number; offset: number; total: number };
}

export interface EngagementReport extends ReportRead {
  tasks: {
    completed_count: number;
    open_now_count: number;
    overdue_now_count: number;
  } | null;
  activities: {
    activity_count: number;
    by_type: { activity_type: ActivityType; count: number }[];
  } | null;
}

export interface ReportExportFilters {
  overview: ReportDates;
  "pipeline-funnel": ReportDates & { pipeline_id: string; currency?: string };
  "lead-sources": ReportDates & { source_id?: string };
  engagement: ReportDates;
}

export interface ReportFilters extends ReportExportFilters {
  "lead-sources": ReportExportFilters["lead-sources"] & { limit: number; offset: number };
}

export interface Reports {
  overview: OverviewReport;
  "pipeline-funnel": FunnelReport;
  "lead-sources": SourcesReport;
  engagement: EngagementReport;
}

export type ReportKind = keyof Reports;
