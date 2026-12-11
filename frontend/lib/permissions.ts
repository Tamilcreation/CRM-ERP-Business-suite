import type { AuthContextResponse } from "@/types/api";

/**
 * Return true when the active organization context grants `permission`.
 * Pure helper usable outside React hooks (SSR/tests/utilities) and inside `useAuth`.
 */
export function hasPermission(
  context: AuthContextResponse | null | undefined,
  permission: string
): boolean {
  if (!context || !Array.isArray(context.permissions)) {
    return false;
  }
  return context.permissions.includes(permission);
}

/**
 * Return true when the active organization context grants at least one listed permission.
 */
export function hasAnyPermission(
  context: AuthContextResponse | null | undefined,
  permissions: readonly string[]
): boolean {
  if (!context || !Array.isArray(context.permissions)) {
    return false;
  }
  const granted = new Set(context.permissions);
  return permissions.some((code) => granted.has(code));
}
