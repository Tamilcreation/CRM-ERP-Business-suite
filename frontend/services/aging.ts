import { apiRequest } from "@/services/api-client";
import { buildQueryString } from "@/services/sales";
import type {
  AgingBucket,
  AgingDetailReportRead,
  AgingSummaryReportRead,
} from "@/types/aging";

export interface ArAgingQueryParams {
  as_of_date?: string;
  customer_id?: string;
  bucket?: AgingBucket;
  overdue_only?: boolean;
  q?: string;
  limit?: number;
  offset?: number;
}

export interface ArAgingExportParams {
  as_of_date?: string;
  customer_id?: string;
  bucket?: AgingBucket;
  overdue_only?: boolean;
  q?: string;
}

export interface ApAgingQueryParams {
  as_of_date?: string;
  supplier_id?: string;
  bucket?: AgingBucket;
  overdue_only?: boolean;
  q?: string;
  limit?: number;
  offset?: number;
}

export interface ApAgingExportParams {
  as_of_date?: string;
  supplier_id?: string;
  bucket?: AgingBucket;
  overdue_only?: boolean;
  q?: string;
}

export function getArAgingSummary(
  params: ArAgingQueryParams = {},
  signal?: AbortSignal
): Promise<AgingSummaryReportRead> {
  const qs = buildQueryString(params);
  return apiRequest<AgingSummaryReportRead>(`/finance/reports/ar-aging${qs}`, {
    signal,
  });
}

export function getArAgingDetails(
  params: ArAgingQueryParams = {},
  signal?: AbortSignal
): Promise<AgingDetailReportRead> {
  const qs = buildQueryString(params);
  return apiRequest<AgingDetailReportRead>(
    `/finance/reports/ar-aging/details${qs}`,
    { signal }
  );
}

export function exportArAgingCsv(
  params: ArAgingExportParams = {},
  signal?: AbortSignal
): Promise<string> {
  const qs = buildQueryString(params);
  return apiRequest<string>(`/finance/reports/ar-aging/export${qs}`, {
    signal,
  });
}

export function getApAgingSummary(
  params: ApAgingQueryParams = {},
  signal?: AbortSignal
): Promise<AgingSummaryReportRead> {
  const qs = buildQueryString(params);
  return apiRequest<AgingSummaryReportRead>(`/finance/reports/ap-aging${qs}`, {
    signal,
  });
}

export function getApAgingDetails(
  params: ApAgingQueryParams = {},
  signal?: AbortSignal
): Promise<AgingDetailReportRead> {
  const qs = buildQueryString(params);
  return apiRequest<AgingDetailReportRead>(
    `/finance/reports/ap-aging/details${qs}`,
    { signal }
  );
}

export function exportApAgingCsv(
  params: ApAgingExportParams = {},
  signal?: AbortSignal
): Promise<string> {
  const qs = buildQueryString(params);
  return apiRequest<string>(`/finance/reports/ap-aging/export${qs}`, {
    signal,
  });
}
