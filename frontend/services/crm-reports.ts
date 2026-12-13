import { apiRequest } from "@/services/api-client";
import type {
  ReportExportFilters,
  ReportFilters,
  ReportKind,
  Reports,
} from "@/types/crm-reports";

function reportPath(
  kind: ReportKind,
  filters: ReportFilters[ReportKind] | ReportExportFilters[ReportKind],
  csv = false,
) {
  const search = new URLSearchParams();
  for (const [name, value] of Object.entries(filters)) {
    if (value !== undefined && value !== "" && !(csv && (name === "limit" || name === "offset"))) {
      search.set(name, String(value));
    }
  }
  return `/crm/reports/${kind}${csv ? "/export" : ""}?${search}`;
}

export function getCrmReport<K extends ReportKind>(
  kind: K,
  filters: ReportFilters[K],
  signal?: AbortSignal,
) {
  return apiRequest<Reports[K]>(reportPath(kind, filters), { signal, cache: "no-store" });
}

export function exportCrmReport<K extends ReportKind>(
  kind: K,
  filters: ReportExportFilters[K],
  signal?: AbortSignal,
) {
  return apiRequest<string>(reportPath(kind, filters, true), {
    signal,
    cache: "no-store",
    responseType: "text",
  });
}
