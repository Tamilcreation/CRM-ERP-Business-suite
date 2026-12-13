import { hasAnyPermission, hasPermission } from "@/lib/permissions";
import type { AuthContextResponse } from "@/types/api";
import type { ReportDates } from "@/types/crm-reports";

const leadReads = ["crm:leads:read", "crm:leads:read_all"];
const dealReads = ["crm:deals:read", "crm:deals:read_all"];
const taskReads = ["crm:tasks:read", "crm:tasks:read_all"];
const activityReads = ["crm:activities:read"];

export const REPORT_READ = "crm:reports:read";
export const REPORT_EXPORT = "crm:reports:export";
export const REPORT_DOMAIN_READS = [...leadReads, ...dealReads, ...taskReads, ...activityReads];

export function reportAccess(context: AuthContextResponse | null) {
  return {
    allowed: Boolean(
      context?.active_organization &&
      hasPermission(context, REPORT_READ) &&
      hasAnyPermission(context, REPORT_DOMAIN_READS),
    ),
    leads: hasAnyPermission(context, leadReads),
    deals: hasAnyPermission(context, dealReads),
    engagement: hasAnyPermission(context, [...taskReads, ...activityReads]),
    canExport: hasPermission(context, REPORT_EXPORT),
  };
}

export interface ReportDateSelection {
  from: string;
  through: string;
}

export function shiftUtcDate(value: string, days: number): string {
  const date = new Date(`${value}T00:00:00Z`);
  date.setUTCDate(date.getUTCDate() + days);
  return date.toISOString().slice(0, 10);
}

export function defaultReportDates(): ReportDateSelection {
  const today = new Date().toISOString().slice(0, 10);
  return { from: shiftUtcDate(today, -29), through: today };
}

export function reportWindow(selection: ReportDateSelection): ReportDates {
  return { start_date: selection.from, end_date_exclusive: shiftUtcDate(selection.through, 1) };
}
