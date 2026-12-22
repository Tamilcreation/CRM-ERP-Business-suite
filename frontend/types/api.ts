export interface ApiErrorDetail {
  code: string;
  message: string;
  details?: unknown;
  request_id?: string | null;
}

export interface ApiErrorEnvelope {
  error: ApiErrorDetail;
}

export interface HealthCheckComponent {
  status: "ok" | "unavailable";
  detail: string;
}

export interface HealthResponse {
  status: "ok" | "degraded";
  service: string;
  version: string;
  environment: string;
  checks: Record<string, HealthCheckComponent>;
}

export interface PaginatedMeta {
  total: number;
  limit: number;
  offset: number;
}

export interface PaginatedResponse<T> {
  items: T[];
  meta: PaginatedMeta;
}

export interface UserProfile {
  id: string;
  user_id: string;
  full_name: string;
  display_name: string | null;
  phone: string | null;
  job_title: string | null;
  avatar_url: string | null;
  preferences: Record<string, unknown>;
}

export interface User {
  id: string;
  email: string;
  status: string;
  is_email_verified: boolean;
  last_login_at: string | null;
  created_at: string;
  profile: UserProfile | null;
}

export interface OrganizationSummary {
  id: string;
  name: string;
  slug: string;
  status: string;
  industry: string | null;
  membership_id: string;
  membership_status: string;
  is_default: boolean;
}

export interface Organization {
  id: string;
  name: string;
  slug: string;
  status: string;
  industry: string | null;
  created_at: string;
  updated_at: string;
}

export interface Branch {
  id: string;
  tenant_id: string;
  code: string;
  name: string;
  is_headquarters: boolean;
  is_active: boolean;
  address: Record<string, unknown>;
  created_at: string;
  updated_at: string;
}

export interface OrganizationSetting {
  id: string;
  tenant_id: string;
  default_currency: string;
  timezone: string;
  locale: string;
  date_format: string;
  feature_flags: Record<string, unknown>;
  security_settings: Record<string, unknown>;
  allow_negative_stock: boolean;
  allow_self_approval_procurement: boolean;
  default_over_receipt_tolerance_pct: string;
  gl_functional_currency: string | null;
  gl_initialized_at: string | null;
  gl_posting_enabled: boolean;
  allow_self_posting_journal: boolean;
  fiscal_year_start_month: number;
  accounting_basis: string;
  gst_registered: boolean;
  is_composition_scheme: boolean;
  gstin: string | null;
  gst_state_code: string | null;
  annual_turnover_over_5cr: boolean;
  einvoice_applicability: string;
  tax_inclusive_pricing_default: boolean;
  invoice_rounding_mode: string;
  allow_self_issue_invoice: boolean;
  default_invoice_series_prefix: string;
  ar_control_account_id: string | null;
  default_sales_revenue_account_id: string | null;
  default_service_revenue_account_id: string | null;
  sales_contra_account_id: string | null;
  round_off_income_account_id: string | null;
  round_off_expense_account_id: string | null;
  inventory_gl_enabled: boolean;
  inventory_gl_cutover_date: string | null;
  inventory_gl_cutover_at: string | null;
  inventory_account_id: string | null;
  inventory_in_transit_account_id: string | null;
  inventory_adjustment_account_id: string | null;
  grni_account_id: string | null;
  ppv_account_id: string | null;
  opening_balance_equity_account_id: string | null;
  updated_at: string;
}

export interface OrganizationSettingUpdatePayload {
  default_currency?: string | null;
  timezone?: string | null;
  locale?: string | null;
  date_format?: string | null;
  feature_flags?: Record<string, unknown> | null;
  security_settings?: Record<string, unknown> | null;
  allow_negative_stock?: boolean | null;
  allow_self_approval_procurement?: boolean | null;
  default_over_receipt_tolerance_pct?: string | number | null;
  allow_self_posting_journal?: boolean | null;
  fiscal_year_start_month?: number | null;
  accounting_basis?: "accrual" | null;
  gst_registered?: boolean | null;
  is_composition_scheme?: boolean | null;
  gstin?: string | null;
  gst_state_code?: string | null;
  annual_turnover_over_5cr?: boolean | null;
  einvoice_applicability?: "unknown" | "applicable" | "not_applicable" | null;
  tax_inclusive_pricing_default?: boolean | null;
  invoice_rounding_mode?: "none" | "rupee_nearest" | null;
  allow_self_issue_invoice?: boolean | null;
  default_invoice_series_prefix?: string | null;
  ar_control_account_id?: string | null;
  default_sales_revenue_account_id?: string | null;
  default_service_revenue_account_id?: string | null;
  sales_contra_account_id?: string | null;
  round_off_income_account_id?: string | null;
  round_off_expense_account_id?: string | null;
  inventory_account_id?: string | null;
  inventory_in_transit_account_id?: string | null;
  inventory_adjustment_account_id?: string | null;
  grni_account_id?: string | null;
  ppv_account_id?: string | null;
  opening_balance_equity_account_id?: string | null;
}

export interface AuthContextResponse {
  user: User;
  session_id: string;
  active_organization: OrganizationSummary | null;
  organizations: OrganizationSummary[];
  permissions: string[];
}

export interface AuthSession {
  id: string;
  user_id: string;
  active_organization_id: string | null;
  ip_address: string | null;
  user_agent: string | null;
  expires_at: string;
  last_refreshed_at: string | null;
  revoked_at: string | null;
  revoke_reason: string | null;
  created_at: string;
}

export interface MembershipMember {
  id: string;
  tenant_id: string;
  user_id: string;
  email: string;
  full_name: string;
  user_status: string;
  status: string;
  is_default: boolean;
  joined_at: string | null;
  role_ids: string[];
  role_names: string[];
}

export interface Invitation {
  id: string;
  tenant_id: string;
  email: string;
  role_id: string | null;
  status: string;
  expires_at: string;
  accepted_at: string | null;
  revoked_at: string | null;
  created_at: string;
  delivery_status?: string;
}

export interface PermissionItem {
  id: string;
  code: string;
  module: string;
  resource: string;
  action: string;
  description: string;
}

export interface RoleItem {
  id: string;
  tenant_id: string;
  name: string;
  slug: string;
  description: string | null;
  is_system: boolean;
  permissions: string[];
  created_at: string;
  updated_at: string;
}

export interface AuditLogItem {
  id: string;
  tenant_id: string;
  actor_user_id: string | null;
  actor_membership_id: string | null;
  action: string;
  resource_type: string;
  resource_id: string | null;
  request_id: string | null;
  ip_address: string | null;
  user_agent: string | null;
  metadata_json: Record<string, unknown>;
  created_at: string;
}
