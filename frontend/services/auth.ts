import { apiRequest } from "@/services/api-client";
import type { AuthContextResponse, AuthSession, User } from "@/types/api";

export function registerAccount(payload: {
  email: string;
  password: string;
  full_name: string;
}): Promise<User> {
  return apiRequest<User>("/auth/register", {
    method: "POST",
    body: payload,
  });
}

export function loginAccount(payload: {
  email: string;
  password: string;
  organization_id?: string | null;
}): Promise<AuthContextResponse> {
  return apiRequest<AuthContextResponse>("/auth/login", {
    method: "POST",
    body: payload,
  });
}

export function logoutAccount(): Promise<void> {
  return apiRequest<void>("/auth/logout", {
    method: "POST",
  });
}

export function refreshAuthSession(): Promise<AuthContextResponse> {
  return apiRequest<AuthContextResponse>("/auth/refresh", {
    method: "POST",
  });
}

export function fetchCurrentAuthContext(): Promise<AuthContextResponse> {
  return apiRequest<AuthContextResponse>("/auth/me", {
    cache: "no-store",
  });
}

export function switchActiveOrganization(
  organizationId: string
): Promise<AuthContextResponse> {
  return apiRequest<AuthContextResponse>("/auth/switch-organization", {
    method: "POST",
    body: { organization_id: organizationId },
  });
}

export function listMySessions(): Promise<AuthSession[]> {
  return apiRequest<AuthSession[]>("/auth/sessions", {
    cache: "no-store",
  });
}

export function revokeMySession(sessionId: string): Promise<AuthSession> {
  return apiRequest<AuthSession>(`/auth/sessions/${sessionId}/revoke`, {
    method: "POST",
  });
}
