import type { ReactNode } from "react";

import { Skeleton } from "@/components/ui/skeleton";
import { cn } from "@/lib/utils";

export interface DataTableColumn<T> {
  key: string;
  header: string;
  align?: "left" | "right";
  className?: string;
  cell: (row: T) => ReactNode;
}

export interface DataTableProps<T> {
  ariaLabel: string;
  scrollRegionLabel?: string;
  columns: readonly DataTableColumn<T>[];
  rows: readonly T[];
  rowKey: (row: T) => string;
  loading?: boolean;
  emptyState?: ReactNode;
  footer?: ReactNode;
  minWidthClassName?: string;
  className?: string;
}

export function DataTable<T>({
  ariaLabel,
  scrollRegionLabel,
  columns,
  rows,
  rowKey,
  loading = false,
  emptyState,
  footer,
  minWidthClassName = "min-w-[40rem]",
  className,
}: DataTableProps<T>) {
  if (!loading && rows.length === 0 && emptyState) {
    return <>{emptyState}</>;
  }

  return (
    <div
      className={cn(
        "overflow-hidden rounded-lg border border-border bg-card shadow-card",
        className
      )}
    >
      <div
        className="overflow-x-auto"
        role="region"
        aria-label={scrollRegionLabel ?? `${ariaLabel} table`}
        tabIndex={0}
      >
        <table className={cn("w-full text-left text-sm", minWidthClassName)} aria-label={ariaLabel}>
          <thead className="border-b border-border bg-surface-subtle">
            <tr>
              {columns.map((column) => (
                <th
                  key={column.key}
                  scope="col"
                  className={cn(
                    "type-table-header px-4 py-2.5",
                    column.align === "right" ? "text-right" : "text-left",
                    column.className
                  )}
                >
                  {column.header}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {loading
              ? Array.from({ length: 4 }, (_, index) => (
                  <tr key={`skeleton-${index}`} className="border-b border-border last:border-b-0">
                    {columns.map((column) => (
                      <td key={column.key} className="px-4 py-3">
                        <Skeleton className="h-4 w-full max-w-[10rem]" />
                      </td>
                    ))}
                  </tr>
                ))
              : rows.map((row) => (
                  <tr
                    key={rowKey(row)}
                    className="border-b border-border transition-colors duration-150 last:border-b-0 hover:bg-surface-hover"
                  >
                    {columns.map((column) => (
                      <td
                        key={column.key}
                        className={cn(
                          "px-4 py-2.5 align-middle",
                          column.align === "right" ? "text-right" : "text-left",
                          column.className
                        )}
                      >
                        {column.cell(row)}
                      </td>
                    ))}
                  </tr>
                ))}
          </tbody>
        </table>
      </div>
      {footer}
    </div>
  );
}
