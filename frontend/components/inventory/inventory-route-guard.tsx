"use client";

import type { ReactNode } from "react";

import { CrmAccessDenied } from "@/components/crm/access-denied";
import { useAuth } from "@/hooks/use-auth";

export interface InventoryRouteGuardProps {
  permission?: string;
  anyPermissions?: readonly string[];
  title: string;
  children: ReactNode;
}

export function InventoryRouteGuard({
  permission,
  anyPermissions,
  title,
  children,
}: InventoryRouteGuardProps) {
  const { context, hasPermission } = useAuth();
  const hasOrg = Boolean(context?.active_organization?.id);
  const allowed =
    hasOrg &&
    (permission
      ? hasPermission(permission)
      : anyPermissions
        ? anyPermissions.some((code) => hasPermission(code))
        : true);

  if (!allowed) {
    const fallbackLabel =
      permission ??
      (anyPermissions && anyPermissions.length > 0
        ? anyPermissions.join(" or ")
        : "active organization");
    return (
      <CrmAccessDenied
        title={title}
        requiredPermission={
          hasOrg
            ? fallbackLabel
            : `${fallbackLabel} (no active organization selected)`
        }
      />
    );
  }

  return <>{children}</>;
}
