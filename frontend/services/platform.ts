import { apiRequest } from "@/services/api-client";
import type {
  AuditLogItem,
  Branch,
  Invitation,
  MembershipMember,
  Organization,
  OrganizationSetting,
  OrganizationSettingUpdatePayload,
  PaginatedResponse,
  PermissionItem,
  RoleItem,
  User,
} from "@/types/api";

export function createOrganization(payload: {
  name: string;
  slug: string;
  industry?: string | null;
  default_currency?: string;
}): Promise<Organization> {
  return apiRequest<Organization>("/organizations", {
    method: "POST",
    body: payload,
  });
}

export function updateCurrentOrganization(payload: {
  name?: string;
  industry?: string | null;
  status?: "active" | "suspended" | "archived";
}): Promise<Organization> {
  return apiRequest<Organization>("/organizations/current", {
    method: "PATCH",
    body: payload,
  });
}

export function listBranches(): Promise<PaginatedResponse<Branch>> {
  return apiRequest<PaginatedResponse<Branch>>("/organizations/current/branches");
}

export function createBranch(payload: {
  code: string;
  name: string;
  is_headquarters?: boolean;
}): Promise<Branch> {
  return apiRequest<Branch>("/organizations/current/branches", {
    method: "POST",
    body: payload,
  });
}

export function getOrganizationSettings(): Promise<OrganizationSetting> {
  return apiRequest<OrganizationSetting>("/organizations/current/settings");
}

export function updateOrganizationSettings(
  payload: OrganizationSettingUpdatePayload
): Promise<OrganizationSetting> {
  return apiRequest<OrganizationSetting>("/organizations/current/settings", {
    method: "PATCH",
    body: payload,
  });
}

export function updateMyProfile(payload: {
  full_name?: string;
  display_name?: string;
  phone?: string;
  job_title?: string;
}): Promise<User> {
  return apiRequest<User>("/users/me", {
    method: "PATCH",
    body: payload,
  });
}

export function listMemberships(): Promise<PaginatedResponse<MembershipMember>> {
  return apiRequest<PaginatedResponse<MembershipMember>>("/memberships");
}

export function updateMembershipStatus(
  membershipId: string,
  status: "active" | "suspended" | "revoked"
): Promise<{ membership_id: string; tenant_id: string; status: string }> {
  return apiRequest<{ membership_id: string; tenant_id: string; status: string }>(
    `/memberships/${membershipId}`,
    {
      method: "PATCH",
      body: { status },
    }
  );
}

export function listInvitations(): Promise<PaginatedResponse<Invitation>> {
  return apiRequest<PaginatedResponse<Invitation>>("/invitations");
}

export function createInvitation(payload: {
  email: string;
  role_id?: string | null;
}): Promise<Invitation> {
  return apiRequest<Invitation>("/invitations", {
    method: "POST",
    body: payload,
  });
}

export function revokeInvitation(invitationId: string): Promise<Invitation> {
  return apiRequest<Invitation>(`/invitations/${invitationId}/revoke`, {
    method: "POST",
  });
}

export function acceptInvitationToken(token: string): Promise<{
  membership_id: string;
  tenant_id: string;
  status: string;
}> {
  return apiRequest<{ membership_id: string; tenant_id: string; status: string }>(
    "/invitations/accept",
    {
      method: "POST",
      body: { token },
    }
  );
}

export function listPermissions(): Promise<PaginatedResponse<PermissionItem>> {
  return apiRequest<PaginatedResponse<PermissionItem>>("/permissions");
}

export function listRoles(): Promise<PaginatedResponse<RoleItem>> {
  return apiRequest<PaginatedResponse<RoleItem>>("/roles");
}

export function createRole(payload: {
  name: string;
  slug: string;
  description?: string | null;
  permission_codes: string[];
}): Promise<RoleItem> {
  return apiRequest<RoleItem>("/roles", {
    method: "POST",
    body: payload,
  });
}

export function assignMembershipRoles(
  membershipId: string,
  roleIds: string[]
): Promise<{
  membership_id: string;
  tenant_id: string;
  role_ids: string[];
  role_slugs: string[];
  effective_permissions: string[];
}> {
  return apiRequest(`/memberships/${membershipId}/roles`, {
    method: "PUT",
    body: { role_ids: roleIds },
  });
}

export interface ListAuditLogsParams {
  limit?: number;
  offset?: number;
  action?: string;
  resource_type?: string;
  actor_user_id?: string;
}

export function listAuditLogs(
  params?: ListAuditLogsParams
): Promise<PaginatedResponse<AuditLogItem>> {
  const search = new URLSearchParams();
  if (params?.limit !== undefined) search.set("limit", String(params.limit));
  if (params?.offset !== undefined) search.set("offset", String(params.offset));
  if (params?.action?.trim()) search.set("action", params.action.trim());
  if (params?.resource_type?.trim()) search.set("resource_type", params.resource_type.trim());
  if (params?.actor_user_id?.trim()) search.set("actor_user_id", params.actor_user_id.trim());
  const qs = search.toString();
  return apiRequest<PaginatedResponse<AuditLogItem>>(qs ? `/audit-logs?${qs}` : "/audit-logs");
}
