"use client";

import { useQuery } from "@tanstack/react-query";

import { useActiveTenantId } from "@/hooks/use-crm";
import {
  getApAgingDetails,
  getApAgingSummary,
  getArAgingDetails,
  getArAgingSummary,
  type ApAgingQueryParams,
  type ArAgingQueryParams,
} from "@/services/aging";
import type { AgingDomain } from "@/types/aging";

export const agingQueryKeys = {
  tenantRoot: (tenantId: string | null) =>
    ["finance", tenantId ?? "none", "aging"] as const,
  arSummary: (tenantId: string | null, params: ArAgingQueryParams = {}) =>
    ["finance", tenantId ?? "none", "aging", "ar", "summary", params] as const,
  arDetails: (tenantId: string | null, params: ArAgingQueryParams = {}) =>
    ["finance", tenantId ?? "none", "aging", "ar", "details", params] as const,
  apSummary: (tenantId: string | null, params: ApAgingQueryParams = {}) =>
    ["finance", tenantId ?? "none", "aging", "ap", "summary", params] as const,
  apDetails: (tenantId: string | null, params: ApAgingQueryParams = {}) =>
    ["finance", tenantId ?? "none", "aging", "ap", "details", params] as const,
};

export function useAgingSummary(
  domain: AgingDomain,
  params: ArAgingQueryParams & ApAgingQueryParams,
  enabled = true
) {
  const tenantId = useActiveTenantId();
  return useQuery({
    queryKey:
      domain === "ar"
        ? agingQueryKeys.arSummary(tenantId, params)
        : agingQueryKeys.apSummary(tenantId, params),
    queryFn: ({ signal }) =>
      domain === "ar"
        ? getArAgingSummary(params, signal)
        : getApAgingSummary(params, signal),
    enabled: Boolean(tenantId && enabled),
    // Never carry data across tenants or stale filter contexts; keep UI honest on errors.
    placeholderData: undefined,
  });
}

export function useAgingDetails(
  domain: AgingDomain,
  params: ArAgingQueryParams & ApAgingQueryParams,
  enabled = true
) {
  const tenantId = useActiveTenantId();
  return useQuery({
    queryKey:
      domain === "ar"
        ? agingQueryKeys.arDetails(tenantId, params)
        : agingQueryKeys.apDetails(tenantId, params),
    queryFn: ({ signal }) =>
      domain === "ar"
        ? getArAgingDetails(params, signal)
        : getApAgingDetails(params, signal),
    enabled: Boolean(tenantId && enabled),
    placeholderData: undefined,
  });
}
