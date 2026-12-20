import { ShieldAlert } from "lucide-react";
import Link from "next/link";

import { PageHeader } from "@/components/layout/page-header";
import { Button } from "@/components/ui/button";

export function CrmAccessDenied({
  title = "Access Restricted",
  requiredPermission,
  moduleLabel = "CRM",
}: {
  title?: string;
  requiredPermission: string;
  moduleLabel?: string;
}) {
  return (
    <div className="space-y-6">
      <PageHeader title={title} description="Permission verification failed for the active organization." />
      <section className="crm-surface space-y-4" role="alert" aria-live="polite">
        <div className="flex items-start gap-3">
          <ShieldAlert className="mt-0.5 h-5 w-5 text-destructive" aria-hidden="true" />
          <div className="space-y-1">
            <h2 className="text-base font-semibold">
              You do not have access to this {moduleLabel} view
            </h2>
            <p className="text-sm text-muted-foreground">
              The active organization requires the{" "}
              <code className="rounded bg-muted px-1.5 py-0.5 font-mono text-xs">
                {requiredPermission}
              </code>{" "}
              permission to open this page.
            </p>
          </div>
        </div>
        <div>
          <Button asChild variant="outline" size="sm">
            <Link href="/dashboard">Return to Overview</Link>
          </Button>
        </div>
      </section>
    </div>
  );
}
