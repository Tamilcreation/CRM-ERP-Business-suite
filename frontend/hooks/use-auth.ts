"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect } from "react";

import {
  fetchCurrentAuthContext,
  logoutAccount,
  switchActiveOrganization,
} from "@/services/auth";
import { useWorkspaceStore } from "@/stores/workspace-store";

export const AUTH_QUERY_KEY = ["auth", "me"] as const;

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
    mutationFn: (orgId: string) => switchActiveOrganization(orgId),
    onSuccess: (updated) => {
      queryClient.setQueryData(AUTH_QUERY_KEY, updated);
      void queryClient.invalidateQueries({
        predicate: (query) => query.queryKey[0] !== "auth",
      });
    },
  });

  const logoutMutation = useMutation({
    mutationFn: logoutAccount,
    onSuccess: () => {
      queryClient.clear();
      setActiveTenant(null, "Signed Out");
    },
  });

  const permissions = new Set(authQuery.data?.permissions ?? []);

  return {
    ...authQuery,
    context: authQuery.data ?? null,
    hasPermission: (code: string) => permissions.has(code),
    switchOrganization: switchOrgMutation.mutateAsync,
    isSwitchingOrganization: switchOrgMutation.isPending,
    logout: logoutMutation.mutateAsync,
    isLoggingOut: logoutMutation.isPending,
  };
}
