"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { crmQueryKeys, useActiveTenantId } from "@/hooks/use-crm";
import { getWorkRecord, listActivities, listNotes, listTasks, listTimeline, mutateCrmWork } from "@/services/crm-work";
import type {
  ActivityListParams,
  NoteListParams,
  TaskListParams,
  TimelineKind,
  TimelineParams,
  WorkMutation,
} from "@/types/crm-work";

const root = (orgId: string | null) => crmQueryKeys.tenantRoot(orgId);

export const crmWorkKeys = {
  tasks: (orgId: string | null) => [...root(orgId), "tasks"] as const,
  activities: (orgId: string | null) => [...root(orgId), "activities"] as const,
  notes: (orgId: string | null) => [...root(orgId), "notes"] as const,
  timeline: (orgId: string | null) => [...root(orgId), "timeline"] as const,
};

export function useTasks(params: TaskListParams) {
  const orgId = useActiveTenantId();
  return useQuery({
    queryKey: [...crmWorkKeys.tasks(orgId), params],
    queryFn: ({ signal }) => listTasks(orgId!, params, signal),
    enabled: Boolean(orgId),
  });
}

export function useActivities(params: ActivityListParams, enabled = true) {
  const orgId = useActiveTenantId();
  return useQuery({
    queryKey: [...crmWorkKeys.activities(orgId), params],
    queryFn: ({ signal }) => listActivities(orgId!, params, signal),
    enabled: Boolean(orgId && enabled),
  });
}

export function useNotes(params: NoteListParams, enabled = true) {
  const orgId = useActiveTenantId();
  return useQuery({
    queryKey: [...crmWorkKeys.notes(orgId), params],
    queryFn: ({ signal }) => listNotes(orgId!, params, signal),
    enabled: Boolean(orgId && enabled),
  });
}

export function useWorkRecord<K extends TimelineKind>(kind: K, id: string, enabled = true) {
  const orgId = useActiveTenantId();
  const collection = { task: crmWorkKeys.tasks, note: crmWorkKeys.notes, activity: crmWorkKeys.activities }[kind];
  return useQuery({
    queryKey: [...collection(orgId), id],
    queryFn: ({ signal }) => getWorkRecord(orgId!, kind, id, signal),
    enabled: Boolean(orgId && id && enabled),
  });
}

export function useTimeline(params: TimelineParams) {
  const orgId = useActiveTenantId();
  return useQuery({
    queryKey: [...crmWorkKeys.timeline(orgId), params.entity_type, params.entity_id, params],
    queryFn: ({ signal }) => listTimeline(orgId!, params, signal),
    enabled: Boolean(orgId && params.entity_id),
  });
}

export function useCrmWorkMutation() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({ tenantId, mutation }: { tenantId: string; mutation: WorkMutation }) =>
      mutateCrmWork(tenantId, mutation),
    onSuccess: async (_, { tenantId, mutation }) => {
      const collection = { task: crmWorkKeys.tasks, note: crmWorkKeys.notes, activity: crmWorkKeys.activities }[mutation.kind];
      await Promise.all([
        client.invalidateQueries({ queryKey: collection(tenantId) }),
        client.invalidateQueries({ queryKey: crmWorkKeys.timeline(tenantId) }),
      ]);
    },
  });
}
