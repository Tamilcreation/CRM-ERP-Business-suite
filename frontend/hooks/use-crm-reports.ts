"use client";

import { useIsMutating, useQuery } from "@tanstack/react-query";

import { SWITCH_ORGANIZATION_KEY } from "@/hooks/use-auth";
import { crmQueryKeys } from "@/hooks/use-crm";
import { listLeadSources } from "@/services/crm";
import { getCrmReport } from "@/services/crm-reports";
import { listPipelines } from "@/services/deals";
import type { ReportFilters, ReportKind } from "@/types/crm-reports";

export interface ReportScope {
  organizationId: string;
  membershipId: string;
  sessionId: string;
}

const options = {
  staleTime: 0,
  gcTime: 60_000,
  retry: false,
  refetchOnWindowFocus: false,
  refetchOnReconnect: false,
  refetchInterval: false,
} as const;

function reportRoot(scope: ReportScope) {
  return [
    ...crmQueryKeys.tenantRoot(scope.organizationId), "reports", scope.membershipId, scope.sessionId,
  ] as const;
}

export function useReportOrganizationSwitch() {
  return useIsMutating({ mutationKey: SWITCH_ORGANIZATION_KEY, exact: true }) > 0;
}

export function useCrmReport<K extends ReportKind>(
  scope: ReportScope,
  kind: K,
  filters: ReportFilters[K],
  enabled: boolean,
) {
  return useQuery({
    ...options,
    queryKey: [...reportRoot(scope), kind, filters],
    queryFn: ({ signal }) => getCrmReport(kind, filters, signal),
    enabled,
  });
}

export function useReportPipelines(scope: ReportScope, enabled: boolean) {
  return useQuery({
    ...options,
    queryKey: [...reportRoot(scope), "pipeline-definitions"],
    queryFn: ({ signal }) => listPipelines(false, signal),
    enabled,
  });
}

export function useReportSources(scope: ReportScope, enabled: boolean) {
  return useQuery({
    ...options,
    queryKey: [...reportRoot(scope), "source-definitions"],
    queryFn: ({ signal }) => listLeadSources(true, signal),
    enabled,
  });
}
