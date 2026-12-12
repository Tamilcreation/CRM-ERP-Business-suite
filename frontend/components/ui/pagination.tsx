import type { ReactNode } from "react";

import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";

export interface PaginationProps {
  total: number;
  offset: number;
  limit: number;
  visibleCount: number;
  itemLabel?: string;
  onOffsetChange: (nextOffset: number) => void;
  extra?: ReactNode;
  className?: string;
}

export function Pagination({
  total,
  offset,
  limit,
  visibleCount,
  itemLabel = "items",
  onOffsetChange,
  extra,
  className,
}: PaginationProps) {
  const startRow = total === 0 || visibleCount === 0 ? 0 : offset + 1;
  const endRow = Math.min(offset + visibleCount, total);

  return (
    <div
      className={cn(
        "flex flex-wrap items-center justify-between gap-3 border-t border-border px-4 py-3 text-xs text-muted-foreground",
        className
      )}
    >
      <div className="flex flex-wrap items-center gap-3">
        <span className="tabular-nums">
          Showing {startRow}–{endRow} of {total} {itemLabel}
        </span>
        {extra}
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <Button
          type="button"
          variant="outline"
          size="sm"
          disabled={offset === 0}
          onClick={() => onOffsetChange(Math.max(0, offset - limit))}
        >
          Previous
        </Button>
        <Button
          type="button"
          variant="outline"
          size="sm"
          disabled={offset + limit >= total}
          onClick={() => onOffsetChange(offset + limit)}
        >
          Next
        </Button>
      </div>
    </div>
  );
}
