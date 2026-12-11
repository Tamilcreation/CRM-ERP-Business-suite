"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { crmQueryKeys, useActiveTenantId } from "@/hooks/use-crm";
import { apiRequest } from "@/services/api-client";
import { listPipelines } from "@/services/deals";

export function usePipelines(activeOnly = false, enabled = true) {
  const tenant = useActiveTenantId();
  return useQuery({
    queryKey: [...crmQueryKeys.tenantRoot(tenant), "pipelines", activeOnly],
    queryFn: ({ signal }) => listPipelines(activeOnly, signal),
    enabled: Boolean(tenant && enabled),
  });
}

export function useCrmWrite() {
  const tenant = useActiveTenantId();
  const cache = useQueryClient();
  return useMutation({
    mutationFn: ({ path, method, body }: {path: string; method: string; body?: unknown}) =>
      apiRequest<void>(`/crm${path}`, { method, body }),
    onSuccess: () => cache.invalidateQueries({ queryKey: crmQueryKeys.tenantRoot(tenant) }),
  });
}

