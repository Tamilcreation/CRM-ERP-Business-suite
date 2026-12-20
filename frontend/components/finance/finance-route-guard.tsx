"use client";

import type { ReactNode } from "react";

import { CrmAccessDenied } from "@/components/crm/access-denied";
import { useAuth } from "@/hooks/use-auth";

export interface FinanceRouteGuardProps {
  permission?: string;
  allPermissions?: readonly string[];
  anyPermissions?: readonly string[];
  title: string;
  children: ReactNode;
}

export function FinanceRouteGuard({
  permission,
  allPermissions,
  anyPermissions,
  title,
  children,
}: FinanceRouteGuardProps) {
  const { context, hasPermission } = useAuth();
  const hasOrg = Boolean(context?.active_organization?.id);
  const allowed =
    hasOrg &&
    (permission
      ? hasPermission(permission)
      : allPermissions
        ? allPermissions.every((code) => hasPermission(code))
        : anyPermissions
          ? anyPermissions.some((code) => hasPermission(code))
          : true);

  if (!allowed) {
    const label =
      permission ??
      (allPermissions && allPermissions.length > 0
        ? allPermissions.join(" and ")
        : anyPermissions && anyPermissions.length > 0
          ? anyPermissions.join(" or ")
          : "active organization");
    return (
      <CrmAccessDenied
        title={title}
        moduleLabel="Finance"
        requiredPermission={
          hasOrg ? label : `${label} (no active organization selected)`
        }
      />
    );
  }

  return <>{children}</>;
}
