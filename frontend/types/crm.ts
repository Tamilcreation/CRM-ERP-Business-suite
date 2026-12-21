export type LeadStatus =
  | "new"
  | "contacted"
  | "qualified"
  | "unqualified"
  | "converted";

export type AccountStatus = "active" | "inactive";

export type CrmTagEntityType = "lead" | "account" | "contact" | "deal";

export interface LeadSource {
  id: string;
  tenant_id: string;
  name: string;
  code: string;
  is_active: boolean;
  created_at: string;
  updated_at: string;
}

export interface LeadSourceCreatePayload {
  name: string;
  code: string;
  is_active?: boolean;
}

export interface LeadSourceUpdatePayload {
  name?: string;
  is_active?: boolean;
}

export interface CrmAccount {
  id: string;
  tenant_id: string;
  owner_membership_id: string | null;
  branch_id: string | null;
  name: string;
  industry: string | null;
  website: string | null;
  phone: string | null;
  billing_address: Record<string, unknown>;
  annual_revenue: string | null;
  currency: string;
  status: AccountStatus | string;
  tax_id?: string | null;
  tax_registration_type?: string | null;
  country_code?: string | null;
  state_code?: string | null;
  created_at: string;
  updated_at: string;
}

export interface AccountCreatePayload {
  name: string;
  industry?: string | null;
  website?: string | null;
  phone?: string | null;
  billing_address?: Record<string, unknown>;
  annual_revenue?: string | number | null;
  currency?: string | null;
  branch_id?: string | null;
  owner_membership_id?: string | null;
  tax_id?: string | null;
  tax_registration_type?: "registered" | "unregistered" | "composition" | "sez" | "overseas" | null;
  country_code?: string | null;
  state_code?: string | null;
}

export interface AccountUpdatePayload {
  name?: string;
  industry?: string | null;
  website?: string | null;
  phone?: string | null;
  billing_address?: Record<string, unknown>;
  annual_revenue?: string | number | null;
  currency?: string | null;
  status?: AccountStatus;
  branch_id?: string | null;
  tax_id?: string | null;
  tax_registration_type?: "registered" | "unregistered" | "composition" | "sez" | "overseas" | null;
  country_code?: string | null;
  state_code?: string | null;
}

export interface CrmContact {
  id: string;
  tenant_id: string;
  account_id: string | null;
  owner_membership_id: string | null;
  first_name: string;
  last_name: string;
  email: string | null;
  phone: string | null;
  job_title: string | null;
  is_primary: boolean;
  created_at: string;
  updated_at: string;
}

export interface ContactCreatePayload {
  first_name: string;
  last_name: string;
  email?: string | null;
  phone?: string | null;
  job_title?: string | null;
  account_id?: string | null;
  is_primary?: boolean;
  owner_membership_id?: string | null;
}

export interface ContactUpdatePayload {
  first_name?: string;
  last_name?: string;
  email?: string | null;
  phone?: string | null;
  job_title?: string | null;
  account_id?: string | null;
  is_primary?: boolean;
}

export interface DuplicateWarning {
  entity_type: CrmTagEntityType;
  entity_id: string;
  match_field: "email" | "phone" | "company_name";
  display_name: string;
}

export interface CrmLead {
  id: string;
  tenant_id: string;
  source_id: string | null;
  owner_membership_id: string | null;
  branch_id: string | null;
  first_name: string;
  last_name: string;
  email: string | null;
  phone: string | null;
  company_name: string | null;
  job_title: string | null;
  status: LeadStatus | string;
  estimated_value: string | null;
  currency: string;
  disqualification_reason: string | null;
  converted_at: string | null;
  converted_by_membership_id: string | null;
  converted_account_id: string | null;
  converted_contact_id: string | null;
  converted_deal_id?: string | null;
  created_at: string;
  updated_at: string;
  duplicate_warnings: DuplicateWarning[];
}

export interface LeadCreatePayload {
  first_name: string;
  last_name: string;
  email?: string | null;
  phone?: string | null;
  company_name?: string | null;
  job_title?: string | null;
  source_id?: string | null;
  branch_id?: string | null;
  owner_membership_id?: string | null;
  estimated_value?: string | number | null;
  currency?: string | null;
  allow_duplicate?: boolean;
}

export interface LeadUpdatePayload {
  first_name?: string;
  last_name?: string;
  email?: string | null;
  phone?: string | null;
  company_name?: string | null;
  job_title?: string | null;
  source_id?: string | null;
  branch_id?: string | null;
  status?: LeadStatus;
  estimated_value?: string | number | null;
  currency?: string | null;
  disqualification_reason?: string | null;
}

export interface LeadConvertPayload {
  existing_account_id?: string | null;
  account_name?: string | null;
  existing_contact_id?: string | null;
  contact_is_primary?: boolean;
  create_deal?: boolean;
  deal?: {
    title?: string;
    pipeline_id?: string;
    stage_id?: string;
    amount?: string;
    currency?: string;
    expected_close_date?: string;
  };
}

export interface LeadConvertResponse {
  lead: CrmLead;
  account: CrmAccount;
  contact: CrmContact;
  created_account: boolean;
  created_contact: boolean;
  deal?: import("@/services/deals").Deal | null;
  created_deal?: boolean;
}

export interface CrmTag {
  id: string;
  tenant_id: string;
  name: string;
  color: string;
  created_at: string;
}

export interface TagCreatePayload {
  name: string;
  color?: string;
}

export interface TagAttachPayload {
  entity_type: CrmTagEntityType;
  entity_id: string;
  tag_id: string;
}

export interface BulkOwnershipReassignPayload {
  entity_type: CrmTagEntityType;
  entity_ids: string[];
  target_owner_membership_id: string;
}

export interface BulkOwnershipReassignResponse {
  entity_type: string;
  updated_count: number;
  target_owner_membership_id: string;
}

export interface LeadListParams {
  status?: LeadStatus | "";
  source_id?: string;
  owner_membership_id?: string;
  unassigned?: boolean;
  tag_id?: string;
  q?: string;
  sort_by?: "created_at" | "updated_at" | "estimated_value";
  sort_dir?: "asc" | "desc";
  limit?: number;
  offset?: number;
}

export interface CrmOwner {
  id: string;
  display_name: string;
}

export interface AccountListParams {
  q?: string;
  status?: AccountStatus | "";
  tag_id?: string;
  limit?: number;
  offset?: number;
}

export interface ContactListParams {
  account_id?: string;
  q?: string;
  tag_id?: string;
  limit?: number;
  offset?: number;
}
