import { ApiClientError, apiRequest } from "@/services/api-client";
import type { PaginatedResponse } from "@/types/api";
import type {
  AccountCreatePayload,
  AccountListParams,
  AccountUpdatePayload,
  BulkOwnershipReassignPayload,
  BulkOwnershipReassignResponse,
  ContactCreatePayload,
  ContactListParams,
  ContactUpdatePayload,
  CrmAccount,
  CrmContact,
  CrmLead,
  CrmOwner,
  CrmTag,
  CrmTagEntityType,
  DuplicateWarning,
  LeadConvertPayload,
  LeadConvertResponse,
  LeadCreatePayload,
  LeadListParams,
  LeadSource,
  LeadSourceCreatePayload,
  LeadSourceUpdatePayload,
  LeadUpdatePayload,
  TagAttachPayload,
  TagCreatePayload,
} from "@/types/crm";

function buildQueryString(params: Record<string, string | number | boolean | undefined>): string {
  const sp = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value === undefined || value === "") continue;
    sp.set(key, String(value));
  }
  const encoded = sp.toString();
  return encoded ? `?${encoded}` : "";
}

export interface ParsedApiFormError {
  summary: string;
  fieldErrors: Record<string, string>;
}

/**
 * Extract field-level validation errors (422) and readable error messages from API errors.
 */
export function parseCrmApiError(error: unknown, fallback = "Request failed."): ParsedApiFormError {
  if (!(error instanceof ApiClientError)) {
    return { summary: fallback, fieldErrors: {} };
  }

  const fieldErrors: Record<string, string> = {};
  if (error.status === 422 && Array.isArray(error.details)) {
    const messages: string[] = [];
    for (const item of error.details) {
      if (!item || typeof item !== "object") continue;
      const record = item as { loc?: unknown; msg?: unknown };
      const msg =
        typeof record.msg === "string"
          ? record.msg.replace(/^Value error,\s*/i, "")
          : null;
      if (!msg) continue;

      let field = "";
      if (Array.isArray(record.loc)) {
        const stringParts = record.loc.filter((part): part is string => typeof part === "string");
        field = stringParts[stringParts.length - 1] ?? "";
      }
      if (field && !(field in fieldErrors)) {
        fieldErrors[field] = msg;
      }
      messages.push(field ? `${field}: ${msg}` : msg);
    }
    if (messages.length > 0) {
      return { summary: messages.join(" "), fieldErrors };
    }
  }

  if (error.status === 400 && Array.isArray(error.details)) {
    const parts = error.details.filter(
      (item): item is string => typeof item === "string" && item.length > 0
    );
    if (parts.length > 0) {
      return { summary: parts.join(" "), fieldErrors };
    }
  }

  return { summary: error.message || fallback, fieldErrors };
}

// --- Lead Sources ---

export function listLeadSources(includeInactive = false, signal?: AbortSignal): Promise<LeadSource[]> {
  const qs = buildQueryString({ include_inactive: includeInactive });
  return apiRequest<LeadSource[]>(`/crm/lead-sources${qs}`, signal ? { signal } : undefined);
}

export function createLeadSource(payload: LeadSourceCreatePayload): Promise<LeadSource> {
  return apiRequest<LeadSource>("/crm/lead-sources", {
    method: "POST",
    body: payload,
  });
}

export function updateLeadSource(
  sourceId: string,
  payload: LeadSourceUpdatePayload
): Promise<LeadSource> {
  return apiRequest<LeadSource>(`/crm/lead-sources/${sourceId}`, {
    method: "PATCH",
    body: payload,
  });
}

export function deleteLeadSource(sourceId: string): Promise<void> {
  return apiRequest<void>(`/crm/lead-sources/${sourceId}`, {
    method: "DELETE",
  });
}

// --- Leads ---

export function listLeads(params: LeadListParams = {}): Promise<PaginatedResponse<CrmLead>> {
  const qs = buildQueryString({
    status: params.status,
    source_id: params.source_id,
    owner_membership_id: params.owner_membership_id,
    unassigned: params.unassigned,
    tag_id: params.tag_id,
    q: params.q,
    sort_by: params.sort_by,
    sort_dir: params.sort_dir,
    limit: params.limit,
    offset: params.offset,
  });
  return apiRequest<PaginatedResponse<CrmLead>>(`/crm/leads${qs}`);
}

export function checkLeadDuplicates(params: {
  email?: string;
  phone?: string;
  company_name?: string;
}): Promise<DuplicateWarning[]> {
  const qs = buildQueryString({
    email: params.email,
    phone: params.phone,
    company_name: params.company_name,
  });
  return apiRequest<DuplicateWarning[]>(`/crm/leads/duplicates${qs}`);
}

export function exportLeadsCsv(params: LeadListParams = {}): Promise<string> {
  const qs = buildQueryString({
    status: params.status,
    source_id: params.source_id,
    owner_membership_id: params.owner_membership_id,
    unassigned: params.unassigned,
    tag_id: params.tag_id,
    q: params.q,
  });
  return apiRequest<string>(`/crm/leads/export${qs}`, { responseType: "text" });
}

export function createLead(payload: LeadCreatePayload): Promise<CrmLead> {
  return apiRequest<CrmLead>("/crm/leads", {
    method: "POST",
    body: payload,
  });
}

export function getLead(leadId: string): Promise<CrmLead> {
  return apiRequest<CrmLead>(`/crm/leads/${leadId}`);
}

export function updateLead(leadId: string, payload: LeadUpdatePayload): Promise<CrmLead> {
  return apiRequest<CrmLead>(`/crm/leads/${leadId}`, {
    method: "PATCH",
    body: payload,
  });
}

export function deleteLead(leadId: string): Promise<void> {
  return apiRequest<void>(`/crm/leads/${leadId}`, {
    method: "DELETE",
  });
}

export function claimLead(leadId: string): Promise<CrmLead> {
  return apiRequest<CrmLead>(`/crm/leads/${leadId}/claim`, {
    method: "POST",
  });
}

export function convertLead(
  leadId: string,
  payload: LeadConvertPayload,
  idempotencyKey: string
): Promise<LeadConvertResponse> {
  return apiRequest<LeadConvertResponse>(`/crm/leads/${leadId}/convert`, {
    method: "POST",
    body: payload,
    headers: {
      "Idempotency-Key": idempotencyKey,
    },
  });
}

// --- Accounts (Companies) ---

export function listAccounts(
  params: AccountListParams = {}
): Promise<PaginatedResponse<CrmAccount>> {
  const qs = buildQueryString({
    q: params.q,
    status: params.status,
    tag_id: params.tag_id,
    limit: params.limit,
    offset: params.offset,
  });
  return apiRequest<PaginatedResponse<CrmAccount>>(`/crm/accounts${qs}`);
}

export function createAccount(payload: AccountCreatePayload): Promise<CrmAccount> {
  return apiRequest<CrmAccount>("/crm/accounts", {
    method: "POST",
    body: payload,
  });
}

export function getAccount(accountId: string): Promise<CrmAccount> {
  return apiRequest<CrmAccount>(`/crm/accounts/${accountId}`);
}

export function updateAccount(
  accountId: string,
  payload: AccountUpdatePayload
): Promise<CrmAccount> {
  return apiRequest<CrmAccount>(`/crm/accounts/${accountId}`, {
    method: "PATCH",
    body: payload,
  });
}

export function deleteAccount(accountId: string): Promise<void> {
  return apiRequest<void>(`/crm/accounts/${accountId}`, {
    method: "DELETE",
  });
}

// --- Contacts ---

export function listContacts(
  params: ContactListParams = {}
): Promise<PaginatedResponse<CrmContact>> {
  const qs = buildQueryString({
    account_id: params.account_id,
    q: params.q,
    tag_id: params.tag_id,
    limit: params.limit,
    offset: params.offset,
  });
  return apiRequest<PaginatedResponse<CrmContact>>(`/crm/contacts${qs}`);
}

export function createContact(payload: ContactCreatePayload): Promise<CrmContact> {
  return apiRequest<CrmContact>("/crm/contacts", {
    method: "POST",
    body: payload,
  });
}

export function getContact(contactId: string): Promise<CrmContact> {
  return apiRequest<CrmContact>(`/crm/contacts/${contactId}`);
}

export function updateContact(
  contactId: string,
  payload: ContactUpdatePayload
): Promise<CrmContact> {
  return apiRequest<CrmContact>(`/crm/contacts/${contactId}`, {
    method: "PATCH",
    body: payload,
  });
}

export function deleteContact(contactId: string): Promise<void> {
  return apiRequest<void>(`/crm/contacts/${contactId}`, {
    method: "DELETE",
  });
}

// --- Tags & Bulk Ownership ---

export function listTags(): Promise<CrmTag[]> {
  return apiRequest<CrmTag[]>("/crm/tags");
}

export function createTag(payload: TagCreatePayload): Promise<CrmTag> {
  return apiRequest<CrmTag>("/crm/tags", {
    method: "POST",
    body: payload,
  });
}

export function deleteTag(tagId: string): Promise<void> {
  return apiRequest<void>(`/crm/tags/${tagId}`, {
    method: "DELETE",
  });
}

export function attachTagToEntity(payload: TagAttachPayload): Promise<void> {
  return apiRequest<void>("/crm/tags/attach", {
    method: "POST",
    body: payload,
  });
}

export function detachTagFromEntity(payload: TagAttachPayload): Promise<void> {
  const qs = buildQueryString({
    entity_type: payload.entity_type,
    entity_id: payload.entity_id,
    tag_id: payload.tag_id,
  });
  return apiRequest<void>(`/crm/tags/attach${qs}`, {
    method: "DELETE",
  });
}

export function listCrmOwners(): Promise<CrmOwner[]> {
  return apiRequest<CrmOwner[]>("/crm/owners");
}

export function listEntityTags(
  entityType: CrmTagEntityType,
  entityId: string
): Promise<CrmTag[]> {
  const qs = buildQueryString({
    entity_type: entityType,
    entity_id: entityId,
  });
  return apiRequest<CrmTag[]>(`/crm/tags/entity${qs}`);
}

export function bulkReassignOwnership(
  payload: BulkOwnershipReassignPayload
): Promise<BulkOwnershipReassignResponse> {
  return apiRequest<BulkOwnershipReassignResponse>("/crm/ownership/reassign", {
    method: "POST",
    body: payload,
  });
}
