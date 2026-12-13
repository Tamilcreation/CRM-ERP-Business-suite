"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect } from "react";

import { hasPermission } from "@/lib/permissions";
import {
  fetchCurrentAuthContext,
  logoutAccount,
  switchActiveOrganization,
} from "@/services/auth";
import { useWorkspaceStore } from "@/stores/workspace-store";

export const AUTH_QUERY_KEY = ["auth", "me"] as const;
export const SWITCH_ORGANIZATION_KEY = ["auth", "switch-organization"] as const;

export function useAuth() {
  const queryClient = useQueryClient();
  const { setActiveTenant } = useWorkspaceStore();

  const authQuery = useQuery({
    queryKey: AUTH_QUERY_KEY,
    queryFn: fetchCurrentAuthContext,
    retry: false,
  });

  useEffect(() => {
    if (authQuery.data) {
      const active = authQuery.data.active_organization;
      setActiveTenant(active?.id ?? null, active?.name ?? "No Active Organization");
    } else if (authQuery.isError) {
      setActiveTenant(null, "Unauthenticated");
    }
  }, [authQuery.data, authQuery.isError, setActiveTenant]);

  const switchOrgMutation = useMutation({
    mutationKey: SWITCH_ORGANIZATION_KEY,
    mutationFn: (orgId: string) => switchActiveOrganization(orgId),
    onMutate: () => queryClient.cancelQueries({
      predicate: (query) => query.queryKey[0] !== "auth",
    }),
    onSuccess: (updated) => {
      queryClient.removeQueries({
        predicate: (query) => query.queryKey[0] !== "auth",
      });
      queryClient.setQueryData(AUTH_QUERY_KEY, updated);
    },
  });

  const logoutMutation = useMutation({
    mutationFn: logoutAccount,
    onSuccess: () => {
      queryClient.clear();
      setActiveTenant(null, "Signed Out");
    },
  });

  return {
    ...authQuery,
    context: authQuery.data ?? null,
    hasPermission: (code: string) => hasPermission(authQuery.data, code),
    switchOrganization: switchOrgMutation.mutateAsync,
    isSwitchingOrganization: switchOrgMutation.isPending,
    logout: logoutMutation.mutateAsync,
    isLoggingOut: logoutMutation.isPending,
  };
}
