import type { ReactNode } from "react";

import { cn } from "@/lib/utils";

export interface FilterToolbarProps {
  label?: string;
  children: ReactNode;
  actions?: ReactNode;
  className?: string;
}

export function FilterToolbar({
  label = "Filters",
  children,
  actions,
  className,
}: FilterToolbarProps) {
  return (
    <section
      aria-label={label}
      className={cn(
        "rounded-lg border border-border bg-card p-4 shadow-card",
        className
      )}
    >
      <div className="flex min-w-0 flex-wrap items-end justify-between gap-3 [&>*]:min-w-0">
        <div className="flex min-w-0 flex-1 flex-wrap items-end gap-3">{children}</div>
        {actions ? <div className="flex shrink-0 flex-wrap items-center gap-2">{actions}</div> : null}
      </div>
    </section>
  );
}
