"use client";

import type { ReactNode } from "react";

import { CrmAccessDenied } from "@/components/crm/access-denied";
import { useAuth } from "@/hooks/use-auth";

export function SalesRouteGuard({
  permissions,
  requireAll = false,
  title,
  children,
}: {
  permissions: readonly string[];
  requireAll?: boolean;
  title: string;
  children: ReactNode;
}) {
  const { context, hasPermission } = useAuth();

  if (!context?.active_organization) {
    return (
      <CrmAccessDenied
        title={title}
        requiredPermission={`${permissions.join(" / ")} (no active organization selected)`}
      />
    );
  }

  const allowed = requireAll
    ? permissions.every((code) => hasPermission(code))
    : permissions.some((code) => hasPermission(code));

  if (!allowed) {
    return (
      <CrmAccessDenied
        title={title}
        requiredPermission={permissions.join(requireAll ? " + " : " or ")}
      />
    );
  }

  return <>{children}</>;
}
