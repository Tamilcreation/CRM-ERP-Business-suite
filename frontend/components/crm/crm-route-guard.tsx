"use client";

import type { ReactNode } from "react";

import { CrmAccessDenied } from "@/components/crm/access-denied";
import { useAuth } from "@/hooks/use-auth";

export function CrmRouteGuard({
  permission,
  title,
  children,
}: {
  permission: string;
  title: string;
  children: ReactNode;
}) {
  const { context, hasPermission } = useAuth();

  if (!context?.active_organization) {
    return (
      <CrmAccessDenied
        title={title}
        requiredPermission={`${permission} (no active organization selected)`}
      />
    );
  }

  if (!hasPermission(permission)) {
    return <CrmAccessDenied title={title} requiredPermission={permission} />;
  }

  return <>{children}</>;
}
