import type { ReactNode } from "react";

import { cn } from "@/lib/utils";

export interface EmptyStateProps {
  title: string;
  description?: string;
  icon?: ReactNode;
  action?: ReactNode;
  className?: string;
}

export function EmptyState({
  title,
  description,
  icon,
  action,
  className,
}: EmptyStateProps) {
  return (
    <section
      className={cn(
        "flex flex-col items-center justify-center gap-3 rounded-lg border border-border bg-card px-6 py-10 text-center shadow-card",
        className
      )}
    >
      {icon ? (
        <div
          className="flex h-10 w-10 items-center justify-center rounded-full bg-surface-subtle text-muted-foreground"
          aria-hidden="true"
        >
          {icon}
        </div>
      ) : null}
      <div className="max-w-md space-y-1">
        <h2 className="type-section-heading">{title}</h2>
        {description ? (
          <p className="type-body text-muted-foreground">{description}</p>
        ) : null}
      </div>
      {action ? <div className="flex flex-wrap justify-center gap-2 pt-1">{action}</div> : null}
    </section>
  );
}
