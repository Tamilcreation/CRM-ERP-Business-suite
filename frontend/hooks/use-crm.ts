"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { useAuth } from "@/hooks/use-auth";
import {
  attachTagToEntity,
  bulkReassignOwnership,
  claimLead,
  convertLead,
  createAccount,
  createContact,
  createLead,
  createLeadSource,
  createTag,
  deleteAccount,
  deleteContact,
  deleteLead,
  deleteLeadSource,
  deleteTag,
  detachTagFromEntity,
  getAccount,
  getContact,
  getLead,
  listAccounts,
  listContacts,
  listCrmOwners,
  listEntityTags,
  listLeadSources,
  listLeads,
  listTags,
  updateAccount,
  updateContact,
  updateLead,
  updateLeadSource,
} from "@/services/crm";
import type {
  AccountCreatePayload,
  AccountListParams,
  AccountUpdatePayload,
  BulkOwnershipReassignPayload,
  ContactCreatePayload,
  ContactListParams,
  ContactUpdatePayload,
  CrmTagEntityType,
  LeadConvertPayload,
  LeadCreatePayload,
  LeadListParams,
  LeadSourceCreatePayload,
  LeadSourceUpdatePayload,
  LeadUpdatePayload,
  TagAttachPayload,
  TagCreatePayload,
} from "@/types/crm";

export const crmQueryKeys = {
  tenantRoot: (tenantId: string | null | undefined) =>
    ["crm", tenantId ?? "none"] as const,
  leadSources: (tenantId: string | null | undefined, includeInactive = false) =>
    ["crm", tenantId ?? "none", "lead-sources", includeInactive] as const,
  leads: (tenantId: string | null | undefined, params: LeadListParams = {}) =>
    ["crm", tenantId ?? "none", "leads", "list", params] as const,
  leadDetail: (tenantId: string | null | undefined, leadId: string) =>
    ["crm", tenantId ?? "none", "leads", "detail", leadId] as const,
  accounts: (tenantId: string | null | undefined, params: AccountListParams = {}) =>
    ["crm", tenantId ?? "none", "accounts", "list", params] as const,
  accountDetail: (tenantId: string | null | undefined, accountId: string) =>
    ["crm", tenantId ?? "none", "accounts", "detail", accountId] as const,
  contacts: (tenantId: string | null | undefined, params: ContactListParams = {}) =>
    ["crm", tenantId ?? "none", "contacts", "list", params] as const,
  contactDetail: (tenantId: string | null | undefined, contactId: string) =>
    ["crm", tenantId ?? "none", "contacts", "detail", contactId] as const,
  tags: (tenantId: string | null | undefined) =>
    ["crm", tenantId ?? "none", "tags", "list"] as const,
  entityTags: (
    tenantId: string | null | undefined,
    entityType: CrmTagEntityType,
    entityId: string
  ) => ["crm", tenantId ?? "none", "tags", "entity", entityType, entityId] as const,
  owners: (tenantId: string | null | undefined) =>
    ["crm", tenantId ?? "none", "owners"] as const,
};

export function useActiveTenantId(): string | null {
  const { context } = useAuth();
  return context?.active_organization?.id ?? null;
}

// --- Lead Sources ---

export function useLeadSources(includeInactive = false, enabled = true) {
  const tenantId = useActiveTenantId();
  return useQuery({
    queryKey: crmQueryKeys.leadSources(tenantId, includeInactive),
    queryFn: () => listLeadSources(includeInactive),
    enabled: Boolean(tenantId && enabled),
  });
}

export function useCreateLeadSource() {
  const queryClient = useQueryClient();
  const tenantId = useActiveTenantId();
  return useMutation({
    mutationFn: (payload: LeadSourceCreatePayload) => createLeadSource(payload),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: crmQueryKeys.tenantRoot(tenantId) });
    },
  });
}

export function useUpdateLeadSource() {
  const queryClient = useQueryClient();
  const tenantId = useActiveTenantId();
  return useMutation({
    mutationFn: ({ sourceId, payload }: { sourceId: string; payload: LeadSourceUpdatePayload }) =>
      updateLeadSource(sourceId, payload),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: crmQueryKeys.tenantRoot(tenantId) });
    },
  });
}

export function useDeleteLeadSource() {
  const queryClient = useQueryClient();
  const tenantId = useActiveTenantId();
  return useMutation({
    mutationFn: (sourceId: string) => deleteLeadSource(sourceId),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: crmQueryKeys.tenantRoot(tenantId) });
    },
  });
}

// --- Leads ---

export function useLeads(params: LeadListParams = {}, enabled = true) {
  const tenantId = useActiveTenantId();
  return useQuery({
    queryKey: crmQueryKeys.leads(tenantId, params),
    queryFn: () => listLeads(params),
    enabled: Boolean(tenantId && enabled),
  });
}

export function useLead(leadId: string, enabled = true) {
  const tenantId = useActiveTenantId();
  return useQuery({
    queryKey: crmQueryKeys.leadDetail(tenantId, leadId),
    queryFn: () => getLead(leadId),
    enabled: Boolean(tenantId && leadId && enabled),
  });
}

export function useCreateLead() {
  const queryClient = useQueryClient();
  const tenantId = useActiveTenantId();
  return useMutation({
    mutationFn: (payload: LeadCreatePayload) => createLead(payload),
    onSuccess: async () => {
      await queryClient.invalidateQueries({
        queryKey: ["crm", tenantId ?? "none", "leads"],
      });
    },
  });
}

export function useUpdateLead(leadId: string) {
  const queryClient = useQueryClient();
  const tenantId = useActiveTenantId();
  return useMutation({
    mutationFn: (payload: LeadUpdatePayload) => updateLead(leadId, payload),
    onSuccess: async (updated) => {
      queryClient.setQueryData(crmQueryKeys.leadDetail(tenantId, leadId), updated);
      await queryClient.invalidateQueries({
        queryKey: ["crm", tenantId ?? "none", "leads", "list"],
      });
    },
  });
}

export function useDeleteLead() {
  const queryClient = useQueryClient();
  const tenantId = useActiveTenantId();
  return useMutation({
    mutationFn: (leadId: string) => deleteLead(leadId),
    onSuccess: async () => {
      await queryClient.invalidateQueries({
        queryKey: ["crm", tenantId ?? "none", "leads"],
      });
    },
  });
}

export function useClaimLead() {
  const queryClient = useQueryClient();
  const tenantId = useActiveTenantId();
  return useMutation({
    mutationFn: (leadId: string) => claimLead(leadId),
    onSuccess: async (updated) => {
      queryClient.setQueryData(crmQueryKeys.leadDetail(tenantId, updated.id), updated);
      await queryClient.invalidateQueries({
        queryKey: ["crm", tenantId ?? "none", "leads", "list"],
      });
    },
  });
}

export function useConvertLead(leadId: string) {
  const queryClient = useQueryClient();
  const tenantId = useActiveTenantId();
  return useMutation({
    mutationFn: ({
      payload,
      idempotencyKey,
    }: {
      payload: LeadConvertPayload;
      idempotencyKey: string;
    }) => convertLead(leadId, payload, idempotencyKey),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: crmQueryKeys.tenantRoot(tenantId) });
    },
  });
}

// --- Accounts ---

export function useAccounts(params: AccountListParams = {}, enabled = true) {
  const tenantId = useActiveTenantId();
  return useQuery({
    queryKey: crmQueryKeys.accounts(tenantId, params),
    queryFn: () => listAccounts(params),
    enabled: Boolean(tenantId && enabled),
  });
}

export function useAccount(accountId: string, enabled = true) {
  const tenantId = useActiveTenantId();
  return useQuery({
    queryKey: crmQueryKeys.accountDetail(tenantId, accountId),
    queryFn: () => getAccount(accountId),
    enabled: Boolean(tenantId && accountId && enabled),
  });
}

export function useCreateAccount() {
  const queryClient = useQueryClient();
  const tenantId = useActiveTenantId();
  return useMutation({
    mutationFn: (payload: AccountCreatePayload) => createAccount(payload),
    onSuccess: async () => {
      await queryClient.invalidateQueries({
        queryKey: ["crm", tenantId ?? "none", "accounts"],
      });
    },
  });
}

export function useUpdateAccount(accountId: string) {
  const queryClient = useQueryClient();
  const tenantId = useActiveTenantId();
  return useMutation({
    mutationFn: (payload: AccountUpdatePayload) => updateAccount(accountId, payload),
    onSuccess: async (updated) => {
      queryClient.setQueryData(crmQueryKeys.accountDetail(tenantId, accountId), updated);
      await queryClient.invalidateQueries({
        queryKey: ["crm", tenantId ?? "none", "accounts", "list"],
      });
    },
  });
}

export function useDeleteAccount() {
  const queryClient = useQueryClient();
  const tenantId = useActiveTenantId();
  return useMutation({
    mutationFn: (accountId: string) => deleteAccount(accountId),
    onSuccess: async () => {
      await queryClient.invalidateQueries({
        queryKey: ["crm", tenantId ?? "none", "accounts"],
      });
    },
  });
}

// --- Contacts ---

export function useContacts(params: ContactListParams = {}, enabled = true) {
  const tenantId = useActiveTenantId();
  return useQuery({
    queryKey: crmQueryKeys.contacts(tenantId, params),
    queryFn: () => listContacts(params),
    enabled: Boolean(tenantId && enabled),
  });
}

export function useContact(contactId: string, enabled = true) {
  const tenantId = useActiveTenantId();
  return useQuery({
    queryKey: crmQueryKeys.contactDetail(tenantId, contactId),
    queryFn: () => getContact(contactId),
    enabled: Boolean(tenantId && contactId && enabled),
  });
}

export function useCreateContact() {
  const queryClient = useQueryClient();
  const tenantId = useActiveTenantId();
  return useMutation({
    mutationFn: (payload: ContactCreatePayload) => createContact(payload),
    onSuccess: async () => {
      await queryClient.invalidateQueries({
        queryKey: ["crm", tenantId ?? "none", "contacts"],
      });
    },
  });
}

export function useUpdateContact(contactId: string) {
  const queryClient = useQueryClient();
  const tenantId = useActiveTenantId();
  return useMutation({
    mutationFn: (payload: ContactUpdatePayload) => updateContact(contactId, payload),
    onSuccess: async (updated) => {
      queryClient.setQueryData(crmQueryKeys.contactDetail(tenantId, contactId), updated);
      await queryClient.invalidateQueries({
        queryKey: ["crm", tenantId ?? "none", "contacts", "list"],
      });
    },
  });
}

export function useDeleteContact() {
  const queryClient = useQueryClient();
  const tenantId = useActiveTenantId();
  return useMutation({
    mutationFn: (contactId: string) => deleteContact(contactId),
    onSuccess: async () => {
      await queryClient.invalidateQueries({
        queryKey: ["crm", tenantId ?? "none", "contacts"],
      });
    },
  });
}

// --- Tags & Ownership ---

export function useCrmTags(enabled = true) {
  const tenantId = useActiveTenantId();
  return useQuery({
    queryKey: crmQueryKeys.tags(tenantId),
    queryFn: listTags,
    enabled: Boolean(tenantId && enabled),
  });
}

export function useCreateTag() {
  const queryClient = useQueryClient();
  const tenantId = useActiveTenantId();
  return useMutation({
    mutationFn: (payload: TagCreatePayload) => createTag(payload),
    onSuccess: async () => {
      await queryClient.invalidateQueries({
        queryKey: ["crm", tenantId ?? "none", "tags"],
      });
    },
  });
}

export function useDeleteTag() {
  const queryClient = useQueryClient();
  const tenantId = useActiveTenantId();
  return useMutation({
    mutationFn: (tagId: string) => deleteTag(tagId),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: crmQueryKeys.tenantRoot(tenantId) });
    },
  });
}

export function useEntityTags(
  entityType: CrmTagEntityType,
  entityId: string,
  enabled = true
) {
  const tenantId = useActiveTenantId();
  return useQuery({
    queryKey: crmQueryKeys.entityTags(tenantId, entityType, entityId),
    queryFn: () => listEntityTags(entityType, entityId),
    enabled: Boolean(tenantId && entityId && enabled),
  });
}

export function useAttachTag() {
  const queryClient = useQueryClient();
  const tenantId = useActiveTenantId();
  return useMutation({
    mutationFn: (payload: TagAttachPayload) => attachTagToEntity(payload),
    onSuccess: async (_data, variables) => {
      await queryClient.invalidateQueries({
        queryKey: crmQueryKeys.entityTags(
          tenantId,
          variables.entity_type,
          variables.entity_id
        ),
      });
    },
  });
}

export function useDetachTag() {
  const queryClient = useQueryClient();
  const tenantId = useActiveTenantId();
  return useMutation({
    mutationFn: (payload: TagAttachPayload) => detachTagFromEntity(payload),
    onSuccess: async (_data, variables) => {
      await queryClient.invalidateQueries({
        queryKey: crmQueryKeys.entityTags(
          tenantId,
          variables.entity_type,
          variables.entity_id
        ),
      });
    },
  });
}

export function useCrmOwners(enabled = true) {
  const tenantId = useActiveTenantId();
  return useQuery({
    queryKey: crmQueryKeys.owners(tenantId),
    queryFn: listCrmOwners,
    enabled: Boolean(tenantId && enabled),
  });
}

export function useBulkReassignOwnership() {
  const queryClient = useQueryClient();
  const tenantId = useActiveTenantId();
  return useMutation({
    mutationFn: (payload: BulkOwnershipReassignPayload) => bulkReassignOwnership(payload),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: crmQueryKeys.tenantRoot(tenantId) });
    },
  });
}
